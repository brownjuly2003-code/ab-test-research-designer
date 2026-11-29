"""Coverage reports the expected objects, independently of the executed walk."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.backend.app.evidence.abx import pack_bundle, verify_bundle
from app.backend.app.evidence.abx.verify import verify_logical_bundle
from app.backend.app.evidence.cli import main as cli_main
from app.backend.app.evidence.verifier_cli import main as verifier_main
from app.backend.tests.test_abx_cli import _make_decision_statement_bundle_directory
from scripts.build_abx_conformance import _read_members

CORPUS = Path(__file__).resolve().parents[3] / "conformance/abx/0.1"
ASOS = CORPUS / "valid/asos.tmk"


def _logical(path: Path = ASOS) -> tuple[bytes, tuple[tuple[str, bytes], ...]]:
    members = _read_members(path)
    manifest = json.loads(members["manifest.json"])
    return members["manifest.json"], tuple((entry["path"], members[entry["path"]]) for entry in manifest["entries"])


def _assert_counts(result: dict[str, Any]) -> None:
    coverage = result["coverage"]
    assert set(coverage) == set(result["verdicts"]) | set(result["additional_checks"])
    for row in coverage.values():
        assert row["checked"] + len(row["gaps"]) == row["in_scope"]
        assert bool(row["empty_reason"]) == (row["in_scope"] == 0)
        assert row["gaps"] == sorted(row["gaps"], key=lambda gap: gap["path"])


def test_corpus_counts_and_transport_parity() -> None:
    payload, members = _logical()
    result = verify_bundle(ASOS)
    _assert_counts(result)
    assert result["valid"]
    assert result["coverage"] == verify_logical_bundle(payload, members)["coverage"]
    for dimension in ("integrity", "schema_conformance", "privacy_policy"):
        assert result["coverage"][dimension]["in_scope"] == len(members) + 1
        assert result["coverage"][dimension]["checked"] == len(members) + 1
    assert result["coverage"]["statistical_validity"]["checked"] == 0
    assert result["coverage"]["statistical_validity"]["in_scope"] == 1


def test_skipped_estimate_keeps_denominator(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.backend.app.evidence.abx import verify as verifier

    baseline = verify_bundle(ASOS)
    original = verifier._check_references
    skipped: list[str] = []

    def skip_one(manifest: Any, roles: Any, entries: Any, result: Any) -> None:
        skipped.append(roles["estimate"][0][0]["path"])
        original(manifest, {**roles, "estimate": roles["estimate"][1:]}, entries, result)

    monkeypatch.setattr(verifier, "_check_references", skip_one)
    result = verify_bundle(ASOS)
    for dimension in ("reference_integrity", "lineage"):
        before, after = baseline["coverage"][dimension], result["coverage"][dimension]
        assert after["in_scope"] == before["in_scope"]
        assert after["checked"] == before["checked"] - 1
        assert {"path": skipped[0], "reason": "not_checked"} in after["gaps"]


def test_empty_and_unavailable_scopes(tmp_path: Path) -> None:
    result = verify_bundle(ASOS)
    row = result["coverage"]["signature"]
    assert row == {"checked": 0, "in_scope": 0, "gaps": [],
                   "empty_reason": "no_decision_statements", "scope_status": "complete"}
    broken = tmp_path / "unreadable.tmk"
    broken.write_bytes(b"not an archive")
    result = verify_bundle(broken)
    _assert_counts(result)
    assert all(row["scope_status"] == "unavailable" for row in result["coverage"].values())


@pytest.mark.parametrize("main,args", [(cli_main, ["verify", str(ASOS)]), (verifier_main, [str(ASOS)])])
def test_both_clis_emit_coverage(main: Any, args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    _assert_counts(result)
    assert result["coverage"] == verify_bundle(ASOS)["coverage"]


@pytest.mark.parametrize("signed", [False, True])
def test_signature_coverage_requires_policy_evaluation(tmp_path: Path, signed: bool) -> None:
    from app.backend.app.evidence.bundle_trust import evaluate_bundle_trust
    from app.backend.app.evidence.trust_policy import load_decision_trust_policy

    source, archive = tmp_path / "logical", tmp_path / "modelled.tmk"
    _, policy = _make_decision_statement_bundle_directory(source, signed=signed)
    pack_bundle(source, archive)
    result = verify_bundle(archive)
    row = result["coverage"]["signature"]
    assert row["in_scope"] == 1 and row["checked"] == 0
    assert row["gaps"] == [{"path": "decision/statement.dsse.json", "reason": "trust_policy_not_supplied"}]
    checked = evaluate_bundle_trust(archive, result,
                                   policy=load_decision_trust_policy(json.dumps(policy).encode()),
                                   verification_time=datetime(2026, 11, 17, tzinfo=UTC))
    assert checked["verdicts"]["signature"] == ("pass" if signed else "fail")
    assert checked["coverage"]["signature"]["checked"] == 1
    assert checked["coverage"]["signature"]["gaps"] == []


@pytest.mark.parametrize("path", sorted(CORPUS.rglob("*.tmk")), ids=lambda path: path.stem)
def test_every_corpus_result_has_consistent_counts(path: Path) -> None:
    _assert_counts(verify_bundle(path))


@pytest.mark.parametrize("transport", ["zip", "logical"])
def test_missing_member_stays_in_scope(tmp_path: Path, transport: str) -> None:
    from scripts.build_abx_conformance import _archive_bytes

    payload, members = _logical()
    missing = next(path for path, _ in members if path.startswith("estimates/"))
    remaining = tuple((path, data) for path, data in members if path != missing)
    if transport == "zip":
        archive = tmp_path / "missing.tmk"
        archive.write_bytes(_archive_bytes({"manifest.json": payload, **dict(remaining)}))
        result = verify_bundle(archive)
    else:
        result = verify_logical_bundle(payload, remaining)
    baseline = verify_bundle(ASOS)
    assert not result["valid"]
    _assert_counts(result)
    for dimension in ("integrity", "schema_conformance", "privacy_policy", "reference_integrity", "lineage"):
        row = result["coverage"][dimension]
        assert row["in_scope"] == baseline["coverage"][dimension]["in_scope"]
        assert row["checked"] == baseline["coverage"][dimension]["checked"] - 1
        assert {"path": missing, "reason": "not_checked"} in row["gaps"]


def test_unreadable_protocol_does_not_claim_complete_scope() -> None:
    payload, members = _logical()
    result = verify_logical_bundle(payload, tuple((path, b"{" if path == "protocol/protocol.json" else data)
                                                 for path, data in members))
    _assert_counts(result)
    assert not result["valid"]
    for dimension in ("reference_integrity", "lineage"):
        row = result["coverage"][dimension]
        assert row["scope_status"] == "unavailable"
        assert {"path": "protocol/protocol.json", "reason": "protocol_scope_unavailable"} in row["gaps"]


@pytest.mark.parametrize("name,checked,reason", [
    ("replay-control", 1, None), ("replay-edited", 1, None),
    ("replay-ambiguous", 0, "aggregate_counts_not_unique"),
])
def test_replay_coverage_distinguishes_rejection_from_unavailability(name: str, checked: int, reason: str | None) -> None:
    result = verify_bundle(CORPUS / "additional" / f"{name}.tmk")
    row = result["coverage"]["statistical_replay"]
    assert row["in_scope"] == 1 and row["checked"] == checked
    assert [gap["reason"] for gap in row["gaps"]] == ([] if reason is None else [reason])


def test_skipped_replay_is_not_reported_as_base_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.backend.app.evidence.abx import verify as verifier

    original = verifier.check_statistical_replay

    def skip_estimates(roles: Any) -> Any:
        return original({**roles, "estimate": []})

    monkeypatch.setattr(verifier, "check_statistical_replay", skip_estimates)
    result = verify_bundle(CORPUS / "additional/replay-control.tmk")
    assert result["valid"]
    row = result["coverage"]["statistical_replay"]
    assert row["in_scope"] == 1 and row["checked"] == 0
    assert row["gaps"][0]["reason"] == "not_checked"


def test_unbound_definitions_leave_coverage_gaps(tmp_path: Path) -> None:
    from app.backend.tests.test_evidence_abx_content_binding import (
        _dump_json_member,
        _iter_metric_paths,
        _load_json_member,
        _rebind_estimate_metric_digests,
        _rebind_manifest,
        _write_members,
    )

    members = _read_members(ASOS)
    paths = list(_iter_metric_paths(members))
    for path in paths:
        metric = _load_json_member(members, path)
        metric["extensions"] = {}
        _dump_json_member(members, path, metric)
    _rebind_estimate_metric_digests(members)
    _rebind_manifest(members)
    archive = tmp_path / "unbound.tmk"
    _write_members(archive, members, tmp_path)
    result = verify_bundle(archive)
    assert result["valid"]
    row = result["coverage"]["lineage"]
    assert row["in_scope"] == verify_bundle(ASOS)["coverage"]["lineage"]["in_scope"]
    assert len(row["gaps"]) == len(paths) * 2
    assert {gap["reason"] for gap in row["gaps"]} == {"metric_definition_missing"}
    assert set(paths) <= {gap["path"] for gap in row["gaps"]}
