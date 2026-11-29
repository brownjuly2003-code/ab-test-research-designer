"""MODELLED floor boundaries and re-sealed applicability evidence."""
from __future__ import annotations

import json
from decimal import localcontext
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.abx.verify import verify_logical_bundle
from app.backend.app.evidence.pipeline import run_protocol
from app.backend.app.evidence.preflight import preflight_protocol
from app.backend.app.evidence.protocol_io import freeze
from app.backend.app.evidence.run_abx import publish_completed_run_abx
from app.backend.app.evidence.stats_kernel_abx import (
    materialize_stats_kernel_abx_estimate,
)
from app.backend.tests.test_binary_aggregate_pipeline import (
    TEST_BUILD,
    MemoryEvidenceRunStore,
    _protocol,
    _write_aggregate,
)
from app.backend.tests.test_evidence_stats_kernel_abx import _context, _result
from app.backend.tests.test_guardrail_metrics_pipeline import (
    _role_documents,
    _run,
    _two_guardrail_protocol,
    _write_guardrail_source,
)
from app.backend.tests.test_statistical_replay import _reseal
from app.backend.tests.test_statistical_replay import binary_archive as binary_archive
from scripts.build_abx_conformance import _read_members

EXTENSION = "trialmark.stats-kernel"
PLAN = "trialmark.applicability"
ROOT = Path(__file__).resolve().parents[3]


def _planned(nc: int = 50, nt: int = 50, baseline: float = 0.1) -> dict[str, Any]:
    protocol = _protocol()
    protocol["protocol"]["title"] = "MODELLED applicability"
    protocol["extensions"]["trialmark.aggregate-binary"].update(
        evidence_type="synthetic", partner_approved=False,
    )
    protocol["extensions"][PLAN] = {"version": "1", "metrics": {
        "metric_checkout_conversion": {
            "control_users": nc, "treatment_users": nt, "baseline_rate": baseline,
        },
    }}
    return protocol


@pytest.mark.parametrize("nc,nt,p,codes", [
    (29, 30, 0.5, {"APPLICABILITY_N_BELOW_MIN"}),
    (30, 29, 0.5, {"APPLICABILITY_N_BELOW_MIN"}),
    (30, 30, 0.5, set()),
    (40, 50, 0.1, {"APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}),
    (50, 40, 0.9, {"APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}),
    (50, 50, 0.1, set()),
    (50, 100, 0.9, set()),
    (50, 50, 0.0, {"APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}),
    (50, 50, 1.0, {"APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}),
    (20, 20, 0.1, {"APPLICABILITY_N_BELOW_MIN", "APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}),
])
def test_planned_boundaries(nc: int, nt: int, p: float, codes: set[str]) -> None:
    report = preflight_protocol(_planned(nc, nt, p))
    assert {item.code for item in report.findings} == codes
    assert report.ready is (not codes)
    assert all(item.blocking and item.category == "statistics" for item in report.findings)
    assert all(item.json_pointer.startswith("/extensions/trialmark.applicability") for item in report.findings)


@pytest.mark.parametrize("case", ["unknown", "missing", "bool", "fraction", "rate", "version", "extra", "null"])
def test_invalid_planning_inputs_block(case: str) -> None:
    protocol = _planned()
    declaration = protocol["extensions"][PLAN]
    metric = declaration["metrics"]["metric_checkout_conversion"]
    if case == "unknown":
        declaration["metrics"]["unknown"] = metric.copy()
    elif case == "missing":
        metric.pop("baseline_rate")
    elif case == "bool":
        metric["control_users"] = True
    elif case == "fraction":
        metric["treatment_users"] = 50.5
    elif case == "rate":
        metric["baseline_rate"] = 1.1
    elif case == "version":
        declaration["version"] = "2"
    elif case == "extra":
        metric["min_expected_count"] = 0
    else:
        protocol["extensions"][PLAN] = None
    report = preflight_protocol(protocol)
    assert [item.code for item in report.findings] == ["APPLICABILITY_PLAN_INVALID"]
    assert not report.ready


def test_absent_planning_inputs_are_compatible() -> None:
    protocol = _planned()
    protocol["extensions"].pop(PLAN)
    assert preflight_protocol(protocol).ready


def test_planned_boundary_ignores_ambient_decimal_precision() -> None:
    with localcontext() as context:
        context.prec = 2
        report = preflight_protocol(_planned(499, 500, 0.01))
    assert {item.code for item in report.findings} == {"APPLICABILITY_EXPECTED_COUNT_BELOW_MIN"}


@pytest.mark.parametrize("nc,nt,x0,x1,n_met,e_met", [
    (29, 30, 14, 15, False, True),
    (30, 30, 15, 15, True, True),
    (40, 40, 4, 4, True, False),
    (50, 50, 5, 5, True, True),
    (50, 50, 45, 45, True, True),
    (50, 50, 46, 46, True, False),
    (50, 100, 0, 15, True, True),
    (50, 100, 0, 14, True, False),
    (50, 50, 0, 0, True, False),
    (50, 50, 50, 50, True, False),
])
def test_achieved_boundaries(nc: int, nt: int, x0: int, x1: int, n_met: bool, e_met: bool) -> None:
    result = _result(control_users=nc, treatment_users=nt, control_conversions=x0, treatment_conversions=x1)
    doc = materialize_stats_kernel_abx_estimate(result, _context()).model_dump(mode="json")
    evidence = doc["extensions"][EXTENSION]["applicability"]
    assert evidence["version"] == "1"
    assert evidence["basis"] == "achieved_pooled_null"
    assert evidence["min_n_per_arm"] == 30 and evidence["min_expected_count"] == 5
    assert evidence["n_floor_met"] is n_met
    assert evidence["expected_count_floor_met"] is e_met
    assert evidence["status"] == ("within_range" if n_met and e_met else "outside_range")
    assert evidence["control_users"] == nc and evidence["treatment_users"] == nt
    assert evidence["pooled_conversions"] == x0 + x1
    assert evidence["pooled_users"] == nc + nt
    for role, n in (("control", nc), ("treatment", nt)):
        assert evidence[f"{role}_expected"] == {
            "successes": n * (x0 + x1) / (nc + nt),
            "failures": n * (nc + nt - x0 - x1) / (nc + nt),
        }


def test_planned_violation_blocks_run(tmp_path: Path) -> None:
    store = MemoryEvidenceRunStore()
    with patch("app.backend.app.evidence.pipeline.load_stats_kernel_build", return_value=TEST_BUILD):
        run = run_protocol(freeze(_planned(29, 30, 0.5)), _write_aggregate(tmp_path / "modelled.csv"),
                           principal="simulation-operator", out_store=store)
    assert run.kind == "preflight"
    assert not _role_documents(run, "estimate")
    assert [doc["code"] for doc in _role_documents(run, "finding")] == ["APPLICABILITY_N_BELOW_MIN"]
    archive = tmp_path / "blocked.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=archive)
    verified = verify_bundle(archive)
    assert verified["valid"], verified["errors"]
    assert verified["additional_checks"]["method_applicability"]["reason"] == "no_analysis"
    assert verified["coverage"]["method_applicability"] == {
        "checked": 0, "in_scope": 0, "gaps": [], "empty_reason": "no_estimates", "scope_status": "complete",
    }


def test_each_metric_records_achieved_floors(tmp_path: Path) -> None:
    run = _run(_two_guardrail_protocol(), _write_guardrail_source(tmp_path / "modelled.csv"),
               MemoryEvidenceRunStore())
    estimates = _role_documents(run, "estimate")
    assert len(estimates) == 3
    for doc in estimates:
        assert doc["extensions"][EXTENSION]["applicability"]["basis"] == "achieved_pooled_null"


@pytest.mark.parametrize("case,expected", [("valid", "pass"), ("absent", "pass"), ("recover", "pass"),
                                         ("status", "fail"), ("limit", "fail"), ("invalid", "fail"),
                                         ("digest", "fail"), ("missing_counts", "not_applicable"),
                                         ("version", "not_applicable")])
def test_resealed_applicability(binary_archive: Path, case: str, expected: str) -> None:
    def mutate(doc: dict[str, Any]) -> None:
        ext = doc["extensions"][EXTENSION]
        if case in {"absent", "recover", "missing_counts"}:
            ext.pop("applicability", None)
        if case in {"recover", "missing_counts"}:
            ext.pop("input_aggregates")
        if case == "missing_counts":
            ext.pop("input_aggregate_digests")
        elif case == "status":
            ext["applicability"]["n_floor_met"] = False
        elif case == "limit":
            ext["applicability"]["min_n_per_arm"] = 1
        elif case == "invalid":
            ext["applicability"] = None
        elif case == "digest":
            ext["input_aggregates"]["control"]["conversions"] += 1
        elif case == "version":
            ext["materializer_version"] = "future"
    _reseal(binary_archive, mutate)
    result = verify_bundle(binary_archive)
    assert result["valid"], result["errors"]
    check = result["additional_checks"]["method_applicability"]
    assert check["status"] == expected
    record = check["estimates"][0]
    if expected == "pass":
        assert record["recomputed"]["status"] == "within_range"
        assert record["count_source"] == ("recovered" if case == "recover" else "exact")
    coverage = result["coverage"]["method_applicability"]
    assert coverage["in_scope"] == 1
    assert coverage["checked"] == int(expected != "not_applicable")
    members = _read_members(binary_archive)
    manifest = members.pop("manifest.json")
    logical = verify_logical_bundle(manifest, tuple(members.items()))
    assert logical["valid"], logical["errors"]
    assert logical["additional_checks"]["method_applicability"] == check
    assert logical["coverage"]["method_applicability"] == coverage


def test_asos_reports_why_floors_are_unavailable() -> None:
    result = verify_bundle(ROOT / "conformance/abx/0.1/valid/asos.tmk")
    assert result["valid"]
    check = result["additional_checks"]["method_applicability"]
    assert check["status"] == "not_applicable"
    assert {record["reason"] for record in check["estimates"]} == {"method_profile_missing"}
    coverage = result["coverage"]["method_applicability"]
    assert coverage["checked"] == 0 and coverage["in_scope"] > 0
    assert {gap["reason"] for gap in coverage["gaps"]} == {"method_profile_missing"}


def test_outside_range_run_is_retained_and_recomputed(tmp_path: Path) -> None:
    store = MemoryEvidenceRunStore()
    source = tmp_path / "modelled-rare.csv"
    source.write_text("control_users,control_conversions,treatment_users,treatment_conversions\n1000,1,1200,1\n",
                      encoding="utf-8")
    with patch("app.backend.app.evidence.pipeline.load_stats_kernel_build", return_value=TEST_BUILD):
        run = run_protocol(freeze(_planned()), source, principal="simulation-operator", out_store=store)
    assert run.kind == "analysis"
    doc = _role_documents(run, "estimate")[0]
    assert doc["extensions"][EXTENSION]["applicability"]["status"] == "outside_range"
    archive = tmp_path / "rare.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=archive)
    verified = verify_bundle(archive)
    assert verified["valid"], verified["errors"]
    check = verified["additional_checks"]["method_applicability"]
    assert check["status"] == "fail"
    assert {finding["code"] for finding in check["findings"]} == {"APPLICABILITY_OUTSIDE_RANGE"}
    assert verified["additional_checks"]["statistical_replay"]["status"] == "pass"
    assert verified["coverage"]["method_applicability"]["checked"] == 1


def test_skipped_check_keeps_scope(binary_archive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.backend.app.evidence.abx import verify as verifier

    original = verifier.check_method_applicability

    def skip_estimates(roles: Any) -> dict[str, Any]:
        return original({**roles, "estimate": []})

    monkeypatch.setattr(verifier, "check_method_applicability", skip_estimates)
    result = verify_bundle(binary_archive)
    row = result["coverage"]["method_applicability"]
    assert row["in_scope"] == 1 and row["checked"] == 0
    assert len(row["gaps"]) == 1 and row["gaps"][0]["reason"] == "not_checked"


def test_expected_floor_uses_exact_integer_comparison() -> None:
    from app.backend.app.evidence.applicability import achieved_applicability

    # The small arm's expected successes round to 5.0, but are strictly below 5.
    n = 8_000_000_000_000_000
    evidence = achieved_applicability(n, n + 1, 5, 5)
    assert evidence.control_expected.successes == 5.0
    assert not evidence.expected_count_floor_met
    assert evidence.status == "outside_range"


def test_floors_are_bound_to_method_schema() -> None:
    from app.backend.app.evidence.applicability import ApplicabilityEvidence

    schema = json.loads((ROOT / "app/backend/app/evidence/contracts/schemas/abx/0.1/method-profile.schema.json")
                        .read_text(encoding="utf-8"))["properties"]["asymptotics"]["properties"]
    typed = ApplicabilityEvidence.model_json_schema()["properties"]
    for key in ("min_n_per_arm", "min_expected_count"):
        assert typed[key]["const"] == schema[key]["const"]
