"""MODELLED declarations, including internally consistent unsupported designs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.backend.app.evidence._common import canonical_digest
from app.backend.app.evidence.abx import manifest_bundle_id, verify_bundle
from app.backend.app.evidence.abx.verify import verify_logical_bundle
from app.backend.app.evidence.cli import main as cli_main
from app.backend.app.evidence.preflight import preflight_protocol
from app.backend.app.evidence.stats_kernel import AnalysisPlan, StatsKernelBuild
from app.backend.app.evidence.stats_kernel_abx import (
    materialize_method_guarantee_profile,
)
from app.backend.app.evidence.verifier_cli import main as verifier_main
from scripts.build_abx_conformance import _archive_bytes, _json_bytes, _read_members

ROOT = Path(__file__).resolve().parents[3]
CASES = [
    ("control", None),
    ("group_sequential", "DESIGN_STOPPING_UNSUPPORTED"),
    ("always_valid", "DESIGN_STOPPING_UNSUPPORTED"),
    ("multiple_looks", "DESIGN_LOOK_COUNT_UNSUPPORTED"),
    ("holm", "DESIGN_MULTIPLICITY_UNSUPPORTED"),
    ("benjamini_hochberg", "DESIGN_MULTIPLICITY_UNSUPPORTED"),
    ("dunnett", "DESIGN_MULTIPLICITY_UNSUPPORTED"),
    ("cuped", "DESIGN_VARIANCE_REDUCTION_UNSUPPORTED"),
    ("stratification", "DESIGN_VARIANCE_REDUCTION_UNSUPPORTED"),
]


def _declare(protocol: dict[str, Any], case: str) -> None:
    analysis = protocol["analysis"]
    if case in {"group_sequential", "always_valid"}:
        analysis["stopping"] = {"mode": case, "look_count": 2}
    elif case == "multiple_looks":
        analysis["stopping"]["look_count"] = 2
    elif case in {"holm", "benjamini_hochberg", "dunnett"}:
        analysis["multiplicity"] = {
            "method": case,
            "family_ids": [ref["metric_id"] for group in protocol["metrics"].values()
                           for ref in group],
        }
        assert len(analysis["multiplicity"]["family_ids"]) >= 2
    elif case in {"cuped", "stratification"}:
        covariates = protocol["metrics"]["guardrails"] or protocol["metrics"]["secondary"]
        analysis["variance_reduction"] = {
            "method": case,
            "covariate_metric_ids": [covariates[0]["metric_id"]],
        }
    elif case == "combined":
        for dimension in ("group_sequential", "holm", "cuped"):
            _declare(protocol, dimension)


@pytest.mark.parametrize(("case", "expected"), CASES)
def test_declared_design_matrix(case: str, expected: str | None) -> None:
    protocol = json.loads((ROOT / "app/backend/tests/fixtures/evidence/healthy_protocol.json")
                          .read_text(encoding="utf-8"))
    _declare(protocol, case)
    report = preflight_protocol(protocol)
    assert [finding.code for finding in report.findings] == ([] if expected is None else [expected])
    assert report.ready is (expected is None)
    assert all(finding.blocking for finding in report.findings)


def _modelled_archive(tmp_path: Path, case: str) -> Path:
    """Add an explicit method to a constructed copy, then bind every changed byte."""
    import hashlib

    members = _read_members(ROOT / "conformance/abx/0.1/valid/asos.tmk")
    manifest = json.loads(members["manifest.json"])
    protocol = json.loads(members["protocol/protocol.json"])
    protocol["protocol"]["title"] = "MODELLED design-conformance mutation"
    protocol["analysis"]["method"] = {
        "method_id": "binary_pooled_z_newcombe", "method_version": "binary_pooled_z_newcombe_v1"
    }
    _declare(protocol, case)
    revision = canonical_digest(protocol)
    members["protocol/protocol.json"] = _json_bytes(protocol)
    runner = json.loads(members["run/run.json"])["runner"]
    profile = materialize_method_guarantee_profile(
        StatsKernelBuild(
            git_commit="1" * 40,
            build_digest=runner["build_digest"],
            dependency_lock_digest=runner["dependency_lock_digest"],
        ),
        AnalysisPlan(alpha=float(protocol["analysis"]["alpha"])),
    )
    if case != "missing_method":
        members["methods/profile.json"] = _json_bytes(profile.model_dump(mode="json"))
        manifest["entries"].append({
            "path": "methods/profile.json", "role": "method", "media_type": "application/json",
            "schema_id": "urn:evidenceos:abx:schema:0.1:method-profile",
        })
    for entry in manifest["entries"]:
        path = entry["path"]
        if entry["role"] in {"run", "estimate"}:
            document = json.loads(members[path])
            target = document if entry["role"] == "run" else document["lineage"]
            target["protocol_revision_id"] = revision
            members[path] = _json_bytes(document)
        entry["size"] = len(members[path])
        entry["digest"] = "sha256:" + hashlib.sha256(members[path]).hexdigest()
    manifest["protocol_revision_id"] = revision
    manifest["bundle_id"] = manifest_bundle_id(manifest)
    members["manifest.json"] = _json_bytes(manifest)
    destination = tmp_path / f"{case}.tmk"
    destination.write_bytes(_archive_bytes(members))
    return destination


@pytest.mark.parametrize(("case", "expected"), CASES)
def test_resealed_design_matrix(tmp_path: Path, case: str, expected: str | None) -> None:
    result = verify_bundle(_modelled_archive(tmp_path, case))
    assert result["valid"], result["errors"]
    assert result["errors"] == []
    assert result["verdicts"]["statistical_validity"] == "not_asserted"
    check = result["additional_checks"]["design_conformance"]
    assert check["status"] == ("pass" if expected is None else "fail")
    assert [finding["code"] for finding in check["findings"]] == (
        [] if expected is None else [expected]
    )


@pytest.mark.parametrize("case", ["missing_method", "invalid_archive"])
def test_uncheckable_design_has_a_reason(tmp_path: Path, case: str) -> None:
    archive = _modelled_archive(tmp_path, case)
    if case == "invalid_archive":
        archive.write_bytes(b"MODELLED unreadable archive")
    result = verify_bundle(archive)
    check = result["additional_checks"]["design_conformance"]
    assert check == {
        "status": "not_applicable" if case == "missing_method" else "not_checked",
        "reason": "method_profile_missing" if case == "missing_method" else "base_verification_failed",
        "findings": [],
    }


def test_multiple_dimensions_agree_across_preflight_and_transports(tmp_path: Path) -> None:
    archive = _modelled_archive(tmp_path, "combined")
    members = _read_members(archive)
    manifest = members.pop("manifest.json")
    logical = verify_logical_bundle(
        manifest, tuple((entry["path"], members[entry["path"]])
                        for entry in json.loads(manifest)["entries"]),
    )
    zipped = verify_bundle(archive)
    assert logical["valid"] and zipped["valid"]
    assert logical["additional_checks"] == zipped["additional_checks"]
    findings = zipped["additional_checks"]["design_conformance"]["findings"]
    assert {item["code"] for item in findings} == {
        "DESIGN_STOPPING_UNSUPPORTED", "DESIGN_MULTIPLICITY_UNSUPPORTED",
        "DESIGN_VARIANCE_REDUCTION_UNSUPPORTED",
    }
    report = preflight_protocol(json.loads(members["protocol/protocol.json"]))
    assert [item.model_dump(include={"code", "json_pointer", "message"})
            for item in report.findings] == findings


@pytest.mark.parametrize("standalone", [False, True])
@pytest.mark.parametrize("case", ["control", "group_sequential", "missing_method", "invalid_archive"])
def test_both_clis_apply_only_explicit_design_policy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], standalone: bool, case: str
) -> None:
    archive = _modelled_archive(tmp_path, case)
    if case == "invalid_archive":
        archive.write_bytes(b"MODELLED unreadable archive")
    main = verifier_main if standalone else cli_main
    args = [str(archive)] if standalone else ["verify", str(archive), "--policy", "strict"]
    assert main(args) == (1 if case == "invalid_archive" else 0)
    original = json.loads(capsys.readouterr().out)
    assert "additional_policy" not in original
    assert main([*args, "--require-design-conformance"]) == (0 if case == "control" else 1)
    required = json.loads(capsys.readouterr().out)
    assert required["valid"] is original["valid"]
    assert required["errors"] == original["errors"]
    assert required["additional_policy"] == {
        "required_checks": ["design_conformance"], "status": "pass" if case == "control" else "fail"
    }
