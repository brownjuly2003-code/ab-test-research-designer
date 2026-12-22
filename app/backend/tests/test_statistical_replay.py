"""MODELLED aggregate inputs and re-sealed statistical mutations."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from app.backend.app.evidence._common import canonical_digest
from app.backend.app.evidence.abx import manifest_bundle_id, verify_bundle
from app.backend.app.evidence.abx.verify import verify_logical_bundle
from app.backend.app.evidence.cli import main as cli_main
from app.backend.app.evidence.pipeline import run_protocol
from app.backend.app.evidence.protocol_io import freeze
from app.backend.app.evidence.run_abx import publish_completed_run_abx
from app.backend.app.evidence.stats_kernel_abx import (
    materialize_stats_kernel_abx_estimate,
)
from app.backend.app.evidence.verifier_cli import main as verifier_main
from app.backend.tests.test_binary_aggregate_pipeline import (
    TEST_BUILD,
    MemoryEvidenceRunStore,
    _protocol,
    _write_aggregate,
)
from app.backend.tests.test_evidence_stats_kernel_abx import _context, _result
from scripts.build_abx_conformance import _archive_bytes, _json_bytes, _read_members

EXTENSION = "trialmark.stats-kernel"


@pytest.fixture
def binary_archive(tmp_path: Path) -> Path:
    protocol = _protocol()
    protocol["protocol"]["title"] = "MODELLED statistical replay"
    protocol["extensions"]["trialmark.aggregate-binary"].update(
        evidence_type="synthetic", partner_approved=False
    )
    store = MemoryEvidenceRunStore()
    with patch("app.backend.app.evidence.pipeline.load_stats_kernel_build", return_value=TEST_BUILD):
        run = run_protocol(freeze(protocol), _write_aggregate(tmp_path / "counts.csv"),
                           principal="simulation-operator", out_store=store)
    assert run.kind == "analysis"
    archive = tmp_path / "modelled.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=archive)
    return archive


def _reseal(archive: Path, mutate: Callable[[dict[str, Any]], None]) -> None:
    members = _read_members(archive)
    manifest = json.loads(members["manifest.json"])
    for entry in manifest["entries"]:
        if entry["role"] == "estimate":
            doc = json.loads(members[entry["path"]])
            mutate(doc)
            doc["content_digest"] = canonical_digest({k: v for k, v in doc.items() if k != "content_digest"})
            members[entry["path"]] = _json_bytes(doc)
        entry["size"] = len(members[entry["path"]])
        entry["digest"] = "sha256:" + hashlib.sha256(members[entry["path"]]).hexdigest()
    manifest["bundle_id"] = manifest_bundle_id(manifest)
    members["manifest.json"] = _json_bytes(manifest)
    archive.write_bytes(_archive_bytes(members))


def _check(archive: Path) -> dict[str, Any]:
    result = verify_bundle(archive)
    assert result["valid"], result["errors"]
    assert result["errors"] == []
    assert result["verdicts"]["statistical_validity"] == "not_asserted"
    return result["additional_checks"]["statistical_replay"]


def test_exact_counts_survive_materialization() -> None:
    result = _result(control_conversions=1_234_567, control_users=10_000_000,
                     treatment_conversions=1_234_568, treatment_users=10_000_000)
    doc = materialize_stats_kernel_abx_estimate(result, _context()).model_dump(mode="json")
    assert doc["extensions"][EXTENSION]["input_aggregates"] == {
        "control": {"intervention_id": "control", "conversions": 1_234_567, "users": 10_000_000},
        "treatment": {"intervention_id": "treatment", "conversions": 1_234_568, "users": 10_000_000},
    }


def test_rare_failures_agree_in_the_kernel_and_statistical_replay() -> None:
    from app.backend.app.evidence.abx.replay import _replay_estimate

    users = 4_000_000_000_000_000
    result = _result(
        control_users=users, control_conversions=users - 17,
        treatment_users=users, treatment_conversions=users,
    )
    # For 17 failures in one of two equally sized arms, z² = 17 / (1 - 17/(2n)).
    assert result.diagnostics.test_statistic == 4.1231
    assert result.estimate.uncertainty.p_value == 0.000037
    document = materialize_stats_kernel_abx_estimate(result, _context()).model_dump(mode="json")
    record, findings = _replay_estimate(document, "rare-failures.json", 0.05)
    assert record["status"] == "pass", findings


@pytest.mark.parametrize("field", [None, "point_estimate", "lower", "upper", "p_value", "level", "tolerances"])
def test_resealed_statistics(binary_archive: Path, field: str | None) -> None:
    def mutate(doc: dict[str, Any]) -> None:
        if field == "point_estimate":
            doc[field] += 0.01
        elif field == "level":
            doc["uncertainty"][field] = "0.90"
        elif field == "tolerances":
            doc["uncertainty"]["p_value"] = 0.9
            doc["extensions"][EXTENSION]["numeric_tolerances"] = {"p_value": 1.0}
        elif field:
            doc["uncertainty"][field] += 0.01
    _reseal(binary_archive, mutate)
    check = _check(binary_archive)
    assert check["status"] == ("pass" if field is None else "fail")
    assert {item["code"] for item in check["findings"]} == (set() if field is None else {"REPLAY_NUMERIC_MISMATCH"})


@pytest.mark.parametrize("case,reason", [
    ("recover", None), ("missing", "aggregate_digests_missing"),
    ("wrong_digest", "aggregate_counts_not_unique"), ("bounded", "count_recovery_limit"),
])
def test_historical_count_recovery(binary_archive: Path, case: str, reason: str | None) -> None:
    def mutate(doc: dict[str, Any]) -> None:
        ext = doc["extensions"][EXTENSION]
        ext.pop("input_aggregates", None)
        if case == "missing":
            ext.pop("input_aggregate_digests")
        elif case == "wrong_digest":
            ext["input_aggregate_digests"] = [canonical_digest("unknown"), canonical_digest("unknown2")]
        elif case == "bounded":
            doc["sample_size"] = {"total": 20_000_000_000, "groups": {"control": 10_000_000_000, "treatment": 10_000_000_000}}
    _reseal(binary_archive, mutate)
    check = _check(binary_archive)
    assert check["status"] == ("pass" if reason is None else "not_applicable")
    assert check["estimates"][0]["reason"] == reason
    if reason is None:
        assert check["estimates"][0]["count_source"] == "recovered"


@pytest.mark.parametrize("case", ["bool", "negative", "over_users", "swapped", "digest", "null"])
def test_invalid_exact_inputs_fail(binary_archive: Path, case: str) -> None:
    def mutate(doc: dict[str, Any]) -> None:
        ext = doc["extensions"][EXTENSION]
        # Explicit counts also make this test meaningful before the writer changes.
        ext["input_aggregates"] = {
            "control": {"intervention_id": "control", "conversions": 100, "users": 1000},
            "treatment": {"intervention_id": "treatment", "conversions": 144, "users": 1200},
        }
        arms = ext["input_aggregates"]
        if case in {"bool", "negative", "over_users"}:
            arms["control"]["conversions"] = {"bool": True, "negative": -1, "over_users": 1001}[case]
        elif case == "swapped":
            arms["control"], arms["treatment"] = arms["treatment"], arms["control"]
        elif case == "digest":
            arms["control"]["conversions"] += 1
        else:
            ext["input_aggregates"] = None
    _reseal(binary_archive, mutate)
    check = _check(binary_archive)
    assert check["status"] == "fail"
    assert check["findings"][0]["code"] in {"REPLAY_INPUT_INVALID", "REPLAY_AGGREGATE_MISMATCH"}


def test_both_transports(binary_archive: Path) -> None:
    members = _read_members(binary_archive)
    manifest = members.pop("manifest.json")
    logical = verify_logical_bundle(manifest, tuple((e["path"], members[e["path"]]) for e in json.loads(manifest)["entries"]))
    assert logical["valid"]
    assert logical["additional_checks"]["statistical_replay"] == _check(binary_archive)
    binary_archive.write_bytes(b"MODELLED invalid ZIP")
    check = verify_bundle(binary_archive)["additional_checks"]["statistical_replay"]
    assert check == {"status": "not_checked", "reason": "base_verification_failed", "findings": [], "estimates": []}


@pytest.mark.parametrize("case,reason", [("p_value", "statistics_missing"), ("credible", "unsupported_uncertainty")])
def test_incomplete_statistics_preserve_base_verdict(binary_archive: Path, case: str, reason: str) -> None:
    def mutate(doc: dict[str, Any]) -> None:
        if case == "p_value":
            doc["uncertainty"].pop("p_value")
        else:
            doc["uncertainty"]["kind"] = "credible_interval"
    _reseal(binary_archive, mutate)
    check = _check(binary_archive)
    assert check["status"] == "not_applicable"
    assert check["estimates"][0]["reason"] == reason


@pytest.mark.parametrize("conversions,users", [(0, 1000), (1000, 1000), (1_234_567, 10_000_000), (5, 10_000_000)])
def test_rounded_candidates_need_digest_match(conversions: int, users: int) -> None:
    from app.backend.app.evidence.abx.replay import _replay_estimate

    result = _result(control_conversions=conversions, control_users=users,
                     treatment_conversions=conversions, treatment_users=users)
    doc = materialize_stats_kernel_abx_estimate(result, _context()).model_dump(mode="json")
    doc["extensions"][EXTENSION].pop("input_aggregates")
    record, findings = _replay_estimate(doc, "modelled.json", 0.05)
    assert record["status"] == "pass"
    assert record["count_source"] == "recovered"
    assert findings == []


def test_mixed_estimates_cannot_report_pass(binary_archive: Path) -> None:
    from copy import deepcopy

    from app.backend.app.evidence.abx.replay import check_statistical_replay

    members = _read_members(binary_archive)
    roles: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for entry in json.loads(members["manifest.json"])["entries"]:
        if entry["role"] in {"run", "protocol", "estimate"}:
            roles.setdefault(entry["role"], []).append((entry, json.loads(members[entry["path"]])))
    entry, second = deepcopy(roles["estimate"][0])
    entry["path"] = "estimates/second.json"
    second["extensions"].pop(EXTENSION)
    roles["estimate"].append((entry, second))
    check = check_statistical_replay(roles)
    assert check["status"] == "not_applicable"
    assert [row["status"] for row in check["estimates"]] == ["pass", "not_applicable"]
    roles["estimate"][0][1]["point_estimate"] = 0.4
    assert check_statistical_replay(roles)["status"] == "fail"
    roles["run"][0][1]["kind"] = "preflight"
    assert check_statistical_replay(roles)["reason"] == "no_analysis"


@pytest.mark.parametrize("alpha", [0.0, 1.0, 0.0001, 0.2])
def test_unadmitted_alpha_has_no_replay(alpha: float) -> None:
    from app.backend.app.evidence.abx.replay import _replay_estimate

    doc = materialize_stats_kernel_abx_estimate(_result(), _context()).model_dump(mode="json")
    record, findings = _replay_estimate(doc, "modelled.json", alpha)
    assert record["status"] == "not_applicable"
    assert record["reason"] == "unsupported_alpha"
    assert findings == []


def test_tolerance_comes_from_trusted_schema() -> None:
    from app.backend.app.evidence.abx.replay import _NUMBER_TOLERANCE, _replay_estimate

    schema_path = Path(__file__).resolve().parents[1] / "app/evidence/contracts/schemas/abx/0.1/method-profile.schema.json"
    rounding = json.loads(schema_path.read_text(encoding="utf-8"))["properties"]["numeric_contract"]["properties"]["rounding"]["properties"]
    assert _NUMBER_TOLERANCE == 10 ** -rounding["risk_difference_decimal_places"]["const"]
    assert _NUMBER_TOLERANCE == 10 ** -rounding["p_value_decimal_places"]["const"]
    doc = materialize_stats_kernel_abx_estimate(_result(), _context()).model_dump(mode="json")
    # This fixture has exactly 0.03 effect; test both sides of the tolerance.
    doc["point_estimate"] = 0.03 + 0.99e-6
    assert _replay_estimate(doc, "modelled.json", 0.05)[0]["status"] == "pass"
    doc["point_estimate"] = 0.03 + 1.01e-6
    assert _replay_estimate(doc, "modelled.json", 0.05)[0]["status"] == "fail"


def test_contrast_requires_two_distinct_arms() -> None:
    from app.backend.app.evidence.abx.replay import _replay_estimate

    result = _result(treatment_conversions=100)
    doc = materialize_stats_kernel_abx_estimate(result, _context()).model_dump(mode="json")
    extension = doc["extensions"][EXTENSION]
    doc["contrast"]["comparison_intervention_id"] = "control"
    doc["sample_size"]["groups"] = {"control": 1000}
    extension["arm_rates"]["comparison"]["intervention_id"] = "control"
    arm = extension["input_aggregates"]["treatment"]
    arm["intervention_id"] = "control"
    extension["input_aggregate_digests"][1] = canonical_digest({"role": "treatment", **arm})
    record, findings = _replay_estimate(doc, "modelled.json", 0.05)
    assert record["status"] == "fail"
    assert record["reason"] == "contrast_arms_not_distinct"
    assert findings[0]["code"] == "REPLAY_INPUT_INVALID"


@pytest.mark.parametrize("standalone", [False, True])
def test_cli_does_not_accept_unavailable_replay(binary_archive: Path, capsys: pytest.CaptureFixture[str], standalone: bool) -> None:
    _reseal(binary_archive, lambda doc: doc["extensions"].pop(EXTENSION))
    main = verifier_main if standalone else cli_main
    args = [str(binary_archive)] if standalone else ["verify", str(binary_archive)]
    assert main([*args, "--require-statistical-replay"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["valid"] is True
    assert result["additional_policy"]["status"] == "fail"


@pytest.mark.parametrize("signed", [False, True])
def test_replay_policy_preserves_trust_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str], signed: bool) -> None:
    from app.backend.app.evidence.abx import pack_bundle
    from app.backend.tests.test_abx_cli import _make_decision_statement_bundle_directory

    source = tmp_path / "decision"
    _, policy = _make_decision_statement_bundle_directory(source, signed=signed)
    archive = tmp_path / "decision.tmk"
    policy_path = tmp_path / "trust.json"
    policy_path.write_bytes(_json_bytes(policy))
    pack_bundle(source, archive)
    args = ["verify", str(archive), "--trust-policy", str(policy_path)]
    assert cli_main(args) == (0 if signed else 1)
    original = json.loads(capsys.readouterr().out)
    assert cli_main([*args, "--require-statistical-replay", "--require-design-conformance"]) == 1
    combined = json.loads(capsys.readouterr().out)
    assert combined["valid"] is original["valid"]
    assert combined["verdicts"]["signature"] == original["verdicts"]["signature"]
    assert combined["errors"] == original["errors"]
    assert combined["additional_policy"]["status"] == "fail"


@pytest.mark.parametrize("standalone", [False, True])
@pytest.mark.parametrize("tamper", [False, True])
def test_cli_replay_policy(binary_archive: Path, capsys: pytest.CaptureFixture[str], standalone: bool, tamper: bool) -> None:
    if tamper:
        _reseal(binary_archive, lambda doc: doc.update(point_estimate=0.4))
    main = verifier_main if standalone else cli_main
    args = [str(binary_archive)] if standalone else ["verify", str(binary_archive), "--policy", "strict"]
    assert main(args) == 0
    original = json.loads(capsys.readouterr().out)
    assert "additional_policy" not in original
    for flags, checks in [(["--require-statistical-replay"], ["statistical_replay"]),
                          (["--require-statistical-replay", "--require-design-conformance"], ["design_conformance", "statistical_replay"])]:
        assert main([*args, *flags]) == int(tamper)
        result = json.loads(capsys.readouterr().out)
        assert result["valid"] is True
        assert result["additional_policy"] == {"required_checks": checks, "status": "fail" if tamper else "pass"}
