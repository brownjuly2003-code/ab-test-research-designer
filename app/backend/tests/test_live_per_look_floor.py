"""R2-02 legacy decisions on synthetic data and their confirmed calibration source."""
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.services.live_stats.builder import build_live_stats
from app.backend.app.services.live_stats.per_look import (
    CONFIRMED_FLOORS,
    DOMAIN,
    REPORT_SHA256,
)
from app.backend.app.services.live_stats.primary import _monitoring_plan_inputs
from app.backend.tests.test_api_routes import _full_payload
from app.backend.tests.test_execution_live_stats import (
    _aggregates,
    _arm,
    _cuped_arm,
    _ratio_aggregates,
)


@pytest.mark.parametrize("looks,mde,planned_per_arm", [(1, 99.8046875, 200), (5, 41.58935546875, 1000)])
@pytest.mark.parametrize("arm_sizes", [(199, 201), (200, 200)])
def test_live_decision_at_confirmed_binary_floor(monkeypatch, tmp_path, looks, mde, planned_per_arm, arm_sizes):
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "floor.sqlite3"))
    get_settings.cache_clear()
    payload = _full_payload()
    payload["metrics"].update(baseline_value=0.10, mde_pct=mde, guardrail_metrics=[])
    payload["constraints"]["n_looks"] = looks
    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=payload)
        assert created.status_code == 200, created.text
        root = f"/api/v1/experiments/{created.json()['id']}"
        exposures = [
            {"user_id": f"arm{arm}-{i}", "variation_index": arm}
            for arm, size in enumerate(arm_sizes) for i in range(size)
        ]
        conversions = [
            {"user_id": f"arm{arm}-{i}", "metric": payload["metrics"]["primary_metric_name"]}
            for arm, converted in enumerate((20, 120)) for i in range(converted)
        ]
        for endpoint, events in (("exposures", exposures), ("conversions", conversions)):
            result = client.post(f"{root}/{endpoint}", json={endpoint: events})
            assert result.status_code == 200, result.text
        live = client.get(f"{root}/live-stats")
        decision = client.get(f"{root}/decision")
        assert live.status_code == decision.status_code == 200
        repeated = client.get(f"{root}/decision")
        assert repeated.status_code == 200 and repeated.json() == decision.json()
        if min(arm_sizes) == 199:
            # Advance the same experiment. The first new user is between OBF looks.
            next_events = [{"user_id": "next-c", "variation_index": 0}]
            res = client.post(f"{root}/exposures", json={"exposures": next_events})
            assert res.status_code == 200
            if looks > 1:
                between = client.get(f"{root}/live-stats").json()
                assert between["sequential"]["current_boundary_z"] is None
                between_cmp = between["comparisons"][0]
                assert between_cmp["per_look_applicability"]["domain_issues"] == ["between_looks"]
                assert between_cmp["sequential_significant"] is None
                assert client.get(f"{root}/decision").json()["verdict"] == "keep_running"
                next_events = [
                    {"user_id": f"next-{arm}-{i}", "variation_index": arm}
                    for arm, size in enumerate((200, 199)) for i in range(size)
                ]
                assert client.post(f"{root}/exposures", json={"exposures": next_events}).status_code == 200
            later = client.get(f"{root}/live-stats").json()
            assert later["sequential"]["plan_stored"]
            assert later["sequential"]["planned_sample_size_per_variant"] == planned_per_arm
            assert later["comparisons"][0]["per_look_applicability"]["action"] == "allow"
            if looks > 1:
                assert later["sequential"]["current_boundary_z"] < live.json()["sequential"]["current_boundary_z"]
            assert client.get(f"{root}/decision").json()["verdict"] == "ship"
    get_settings.cache_clear()

    stats, read = live.json(), decision.json()
    schedule = stats["sequential"]
    comparison = stats["comparisons"][0]
    assert stats["srm"]["is_srm"] is False
    assert schedule["plan_stored"] and schedule["planned_sample_size_per_variant"] == planned_per_arm
    assert schedule["information_fraction"] == 1 / looks
    assert comparison["analysis"]["is_significant"] is True
    assert comparison["always_valid"]["is_significant"] is True
    assert tuple(comparison[arm]["exposed_users"] for arm in ("control", "treatment")) == arm_sizes
    winners = [w["arm"] for w in read["evidence"]["winning_arms"]]
    applicability = comparison["per_look_applicability"]
    assert applicability["subject"] == ("obf" if looks > 1 else "fixed_horizon")
    assert applicability["planned_counts"] == [200, 200]
    assert applicability["required_floor"] == 200
    assert applicability["achieved_counts"] == list(arm_sizes)
    if min(arm_sizes) < 200:
        assert (read["verdict"], read["confidence"], winners) == ("keep_running", "low", [])
        assert applicability["action"] == "block"
        assert read["decision_status"] == "not_evaluable"
        assert "PER_LOOK_N_BELOW_FLOOR" in [r["code"] for r in read["reasons"] + read["blockers"]]
        assert comparison["sequential_significant"] is None
    else:
        assert applicability["action"] == "allow"
        assert read["verdict"] == "ship" and winners == [1]
        if looks > 1:
            assert comparison["sequential_significant"] is True


def test_runtime_floors_match_the_reserved_holdout():
    path = Path(__file__).resolve().parents[3] / "docs/calibration/r2-02-confirmation-2026-11-27.json"
    report = path.read_bytes()
    assert hashlib.sha256(report).hexdigest() == REPORT_SHA256
    confirmation = json.loads(report)["floor_confirmation"]
    assert confirmation["status"] == "CONFIRMED"
    source = {(r["subject"], r["class"], r["band"]): r["floor"] for r in confirmation["floors"]
              if r["subject"] in ("obf", "fixed_horizon") and r["confirmed"] and r["domain"] == DOMAIN}
    actual = {(subject, outcome, band): floor for subject, classes in CONFIRMED_FLOORS.items()
              for outcome, floors in classes.items() for band, floor in zip(("balanced", "unequal"), floors, strict=True)}
    assert len(actual) == 20 and actual == source


def _live(counts=(199, 201), *, split=(50, 50), metric="binary", baseline=0.1,
          looks=1, planned=200, ratio=None, alpha=0.05, mde=5):
    design = _full_payload()
    design["metrics"].update(metric_type=metric, baseline_value=baseline, alpha=alpha, mde_pct=mde, guardrail_metrics=[])
    design["setup"].update(traffic_split=list(split), variants_count=len(counts))
    design["constraints"]["n_looks"] = looks
    arms = [_arm(i, n, n // (10 if i == 0 else 2), value_sum=n, value_sq_sum=n * 2)
            for i, n in enumerate(counts)]
    plan = None
    if planned:
        plan = {"inputs": _monitoring_plan_inputs(design), "n_looks": looks,
                "planned_sample_size_per_variant": planned,
                "boundaries": [{"z_boundary": 2.0}] * looks if looks > 1 else []}
    return build_live_stats("floor", design, _aggregates(*arms), monitoring_plan=plan, ratio_aggregates=ratio)


@pytest.mark.parametrize("split,counts,assumption", [
    ((20, 80), (50, 200), False), ((65, 35), (205, 49), True), ((35, 65), (50, 200), True),
])
def test_unequal_band_comes_from_design_and_uses_smaller_achieved_arm(split, counts, assumption):
    live = _live(counts, split=split, planned=125)
    app = live["comparisons"][0]["per_look_applicability"]
    assert (app["band"], app["allocation_band_assumption"], app["required_floor"]) == ("unequal", assumption, 50)
    assert app["action"] == ("allow" if min(counts) >= 50 else "block")


@pytest.mark.parametrize("n,action", [(499, "block"), (500, "allow")])
def test_rare_event_threshold_uses_the_design_baseline(n, action):
    live = _live((n, 2500 - n), split=(20, 80), baseline=0.01, planned=1250)
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["action"] == action
    assert app["required_events_per_arm"] == {"successes": 5, "failures": 495}
    assert app["expected_events"][0]["successes"] == pytest.approx(n * 0.01)
    assert app["actual_events"][0]["successes"] == n // 10
    assert ("PER_LOOK_EXPECTED_EVENTS_BELOW_FLOOR" in app["reason_codes"]) == (n == 499)


def test_observed_rare_events_do_not_gate_an_adequate_read():
    design = _full_payload()
    design["metrics"]["baseline_value"] = 0.01
    plan = {"inputs": _monitoring_plan_inputs(design), "n_looks": 1, "planned_sample_size_per_variant": 1000}
    live = build_live_stats("rare", design, _aggregates(_arm(0, 1000, 0), _arm(1, 1000, 5)), monitoring_plan=plan)
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["actual_events"][0]["successes"] == 0
    assert app["expected_events"][0]["successes"] == 10 and app["action"] == "allow"


@pytest.mark.parametrize("metric,baseline,n,floor,action", [
    ("binary", None, 499, 500, "block"), ("binary", None, 500, 500, "warn"),
    ("continuous", 45.0, 1999, 2000, "block"), ("continuous", 45.0, 2000, 2000, "warn"),
])
def test_conservative_defaults(metric, baseline, n, floor, action):
    live = _live((n, 4 * n), split=(20, 80), metric=metric, baseline=baseline, planned=2*n)
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["required_floor"] == floor and app["action"] == action
    assert "OUTCOME_CLASS_UNVERIFIED" in app["reason_codes"]
    assert app["expected_events"] is None


@pytest.mark.parametrize("kwargs,issue", [
    ({"split": (10, 90)}, "allocation"), ({"baseline": 0.02}, "baseline"),
    ({"metric": "ratio", "baseline": 0.2}, "baseline"), ({"metric": "count"}, "metric_type"),
    ({"counts": (1, 2, 3), "split": (20, 30, 50)}, "arm_count"), ({"looks": 2}, "look_count"),
    ({"alpha": 0.01}, "alpha"),
])
def test_outside_domain_warns_even_below_reference_floor(kwargs, issue):
    live = _live(**kwargs)
    app = live["comparisons"][0]["per_look_applicability"]
    assert (app["status"], app["action"]) == ("unsupported", "warn")
    assert issue in app["domain_issues"]
    decision = synthesize_decision(live)
    for comparison in live["comparisons"]:
        comparison.pop("per_look_applicability")
    assert synthesize_decision(live) == decision


def test_ratio_uses_comparison_users_and_distinguishes_missing_aggregates():
    ratio = _ratio_aggregates(*[_cuped_arm(i, [10.0, 20.0, 30.0], [2.0, 4.0, 5.0]) for i in (0, 1)])
    live = _live(metric="ratio", ratio=ratio)
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["achieved_counts"] == [3, 3] and app["required_floor"] == 200 and app["action"] == "block"
    missing = _live(metric="ratio")["comparisons"][0]["per_look_applicability"]
    assert missing["achieved_counts"] is None and missing["action"] == "warn"


def test_missing_allocation_warns():
    app = _live(split=())["comparisons"][0]["per_look_applicability"]
    assert app["band"] is None and app["required_floor"] is None and app["action"] == "warn"


def test_unconfirmed_fixed_floor_does_not_borrow_obf_floor(monkeypatch):
    monkeypatch.delitem(CONFIRMED_FLOORS["fixed_horizon"], "binary_common")
    app = _live()["comparisons"][0]["per_look_applicability"]
    assert app["required_floor"] is None and app["action"] == "warn"
    assert app["reason_codes"] == ["PER_LOOK_FLOOR_UNCONFIRMED"]


def test_unplaceable_obf_look_does_not_gate_msprt():
    live = _live(looks=5, baseline=None, planned=None)
    assert live["sequential"]["status"] == "insufficient_data"
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["required_floor"] == 1000 and app["action"] == "warn"
    assert synthesize_decision(live)["verdict"] == "ship"


def test_unsized_fixed_horizon_uses_the_conservative_floor_when_baseline_is_missing():
    live = _live(baseline=None, planned=None)
    assert live["sequential"]["information_fraction"] is None
    app = live["comparisons"][0]["per_look_applicability"]
    assert app["planned_counts"] is None and app["required_floor"] == 1000
    assert app["action"] == "block" and synthesize_decision(live)["verdict"] == "keep_running"


@pytest.mark.parametrize("counts,action,verdict", [((189, 190), "warn", "ship"), ((190, 190), "block", "keep_running")])
def test_existing_early_msprt_policy_ends_at_the_fixed_horizon_cutoff(counts, action, verdict):
    live = _live(counts, mde=99.8046875)
    cmp = live["comparisons"][0]
    assert cmp["always_valid"]["is_significant"] and cmp["analysis"]["is_significant"]
    assert cmp["per_look_applicability"]["action"] == action
    assert synthesize_decision(live)["verdict"] == verdict


@pytest.mark.parametrize("blocker,counts", [("srm_mismatch", (150, 250)), ("guardrail_breach", (199, 201))])
def test_independent_blocker_vetoes_a_below_floor_read(blocker, counts):
    live = _live(counts)
    if blocker == "guardrail_breach":
        live["guardrail"] = {"metrics": [{"name": "errors", "status": "breached"}]}
    decision = synthesize_decision(live)
    assert decision["verdict"] == "no_ship" and decision["evidence"]["winning_arms"] == []
    assert blocker in [r["code"] for r in decision["blockers"]]
    assert "PER_LOOK_N_BELOW_FLOOR" in [r["code"] for r in decision["reasons"]]
