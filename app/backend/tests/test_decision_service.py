"""Decision Readout — rule coverage for the ship / no-ship / keep-running synthesis.

The synthesizer adds no statistics; it classifies the *existing* live-stats signals. Most cases
drive ``build_live_stats`` over realistic aggregates so the decision is exercised over genuine
frequentist/Bayesian/SRM output; the sequential-crossing and information-fraction branches use a
hand-built live-stats dict where engineering a crossing through the real planner is awkward.
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.services.live_stats_service import build_live_stats

# --- builders -------------------------------------------------------------------------


def _binary_design(
    *, n_looks: int = 1, variants_count: int = 2, traffic_split=None, mde_pct: float = 5
) -> dict:
    # mde_pct drives the planned sample size and therefore the fixed-horizon information fraction:
    # baseline 0.10 with mde 5% plans ~57.8k/arm (so 5k/arm reads as an early peek), while mde 20%
    # plans ~3.8k/arm (so 5k/arm reads as the planned single read).
    return {
        "metrics": {
            "primary_metric_name": "purchase",
            "metric_type": "binary",
            "baseline_value": 0.10,
            "mde_pct": mde_pct,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": None,
        },
        "setup": {
            "traffic_split": traffic_split or [50, 50],
            "variants_count": variants_count,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
        },
        "constraints": {
            "n_looks": n_looks,
            "analysis_mode": "frequentist",
            "seasonality_present": False,
            "active_campaigns_present": False,
            "long_test_possible": True,
            "credibility": 0.95,
        },
    }


def _arm(index: int, exposed: int, converted: int) -> dict:
    return {
        "variation_index": index,
        "exposed_users": exposed,
        "converted_users": converted,
        "value_sum": 0.0,
        "value_sq_sum": 0.0,
    }


def _aggregates(*arms: dict) -> dict:
    return {"experiment_id": "e", "metric_name": "purchase", "variations": list(arms)}


def _decide(design: dict, *arms: dict) -> dict:
    live = build_live_stats("e", design, _aggregates(*arms))
    return synthesize_decision(live, project_payload=design)


def _codes(items: list[dict]) -> list[str]:
    return [item["code"] for item in items]


# --- no usable data -------------------------------------------------------------------


def test_no_exposures_keeps_running() -> None:
    decision = _decide(_binary_design(), _arm(0, 0, 0), _arm(1, 0, 0))
    assert decision["verdict"] == "keep_running"
    assert decision["confidence"] == "low"
    assert "no_exposures" in _codes(decision["reasons"])
    assert decision["blockers"] == []


def test_insufficient_per_arm_keeps_running() -> None:
    decision = _decide(_binary_design(), _arm(0, 1, 0), _arm(1, 1, 1))
    assert decision["verdict"] == "keep_running"
    assert "insufficient_per_arm" in _codes(decision["reasons"])


# --- blockers -------------------------------------------------------------------------


def test_srm_mismatch_is_a_blocker_forcing_no_ship() -> None:
    # 5000 vs 3000 against a planned 50/50 split is a hard sample-ratio mismatch.
    decision = _decide(_binary_design(), _arm(0, 5000, 500), _arm(1, 3000, 360))
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == "low"
    assert "srm_mismatch" in _codes(decision["blockers"])
    assert "blocked_untrustworthy" in _codes(decision["reasons"])


# --- ship -----------------------------------------------------------------------------


def test_clear_positive_result_ships_with_high_confidence() -> None:
    # 10% control vs 14% treatment at n=5000/arm: significant, P(B>A) ~ 1.0, balanced split.
    # mde 20% plans ~3.8k/arm, so 5k/arm is the planned fixed-horizon read (no peeking guard).
    # Absolute MWE is 2.0 pp; observed CI lower clears it (practical_v1).
    decision = _decide(_binary_design(mde_pct=20), _arm(0, 5000, 500), _arm(1, 5000, 700))
    assert decision["verdict"] == "ship"
    assert decision["confidence"] == "high"
    codes = _codes(decision["reasons"])
    assert "significant_win" in codes
    assert "practical_threshold_met" in codes
    assert "practical_threshold_unavailable" not in codes
    assert "bayesian_win" in codes
    assert decision["blockers"] == []
    assert decision["policy"]["version"] == "practical_v1"
    assert decision["evidence"]["power_achieved_not_used"] is True
    win = next(r for r in decision["reasons"] if r["code"] == "significant_win")
    assert win["params"]["arm"] == 1
    assert win["params"]["effect_relative"] is not None


@pytest.mark.parametrize("conversions,verdict", [(200, "ship"), (50, "no_ship")])
def test_zero_control_win_reports_absolute_effect(conversions: int, verdict: str) -> None:
    decision = _decide(_binary_design(mde_pct=20), _arm(0, 5000, 0), _arm(1, 5000, conversions))
    assert decision["verdict"] == verdict
    params = next(r["params"] for r in decision["reasons"] if r["code"] == "significant_win")
    assert params["effect_relative"] is None
    assert params["effect_absolute"] == pytest.approx(100 * conversions / 5000)


def test_ship_reports_a_losing_arm_alongside_the_winner() -> None:
    # mde 20% keeps this a planned read (~4.7k/arm planned at the Bonferroni-adjusted alpha).
    # Arm 1 at 14% clears the 2.0 pp practical MWE; arm 2 is a clear loss.
    design = _binary_design(variants_count=3, traffic_split=[34, 33, 33], mde_pct=20)
    decision = _decide(
        design,
        _arm(0, 5000, 500),  # control 10%
        _arm(1, 5000, 700),  # treatment 14% -> practical win
        _arm(2, 5000, 350),  # treatment 7% -> loss
    )
    assert decision["verdict"] == "ship"
    reasons = decision["reasons"]
    win_arms = [r["params"]["arm"] for r in reasons if r["code"] == "significant_win"]
    loss_arms = [r["params"]["arm"] for r in reasons if r["code"] == "significant_loss"]
    assert 1 in win_arms
    assert loss_arms == [2]


# --- no ship --------------------------------------------------------------------------


def test_significant_negative_result_does_not_ship() -> None:
    # Treatment 8% is significantly worse than control 12% at n=5000/arm (a planned read: mde 20%).
    decision = _decide(_binary_design(mde_pct=20), _arm(0, 5000, 600), _arm(1, 5000, 400))
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == "high"
    assert "significant_loss" in _codes(decision["reasons"])
    assert decision["blockers"] == []


# --- keep running ---------------------------------------------------------------------


def test_inconclusive_ci_keeps_running_under_fixed_horizon() -> None:
    # 50/500 vs 52/500: tiny, non-significant difference -> CI straddles zero.
    decision = _decide(_binary_design(), _arm(0, 500, 50), _arm(1, 500, 52))
    assert decision["verdict"] == "keep_running"
    assert decision["confidence"] == "low"
    assert "inconclusive_ci" in _codes(decision["reasons"])


@pytest.mark.parametrize("control,treatment,split", [
    ((400, 73), (100, 27), [80, 20]),
    ((100, 27), (400, 73), [20, 80]),
])
def test_nonsignificant_primary_test_with_interval_excluding_zero(control, treatment, split) -> None:
    design = _binary_design(traffic_split=split)
    live = build_live_stats("e", design, _aggregates(_arm(0, *control), _arm(1, *treatment)))
    analysis = live["comparisons"][0]["analysis"]
    assert analysis["p_value"] == pytest.approx(0.05039928287148234, abs=1e-14)
    assert not analysis["is_significant"]
    assert analysis["ci_lower"] > 0 or analysis["ci_upper"] < 0

    decision = synthesize_decision(live, project_payload=design)
    assert decision["verdict"] == "keep_running"
    assert {"code": "primary_not_significant", "params": {"arm": 1, "p_value": analysis["p_value"]}} in decision["reasons"]
    assert "inconclusive_ci" not in _codes(decision["reasons"])


def test_sequential_significant_but_boundary_not_crossed_keeps_running() -> None:
    # n_looks=3: the fixed-horizon test is significant, but the O'Brien-Fleming boundary is not
    # crossed at this early information fraction -> do not act on the unconfirmed crossing.
    decision = _decide(_binary_design(n_looks=3), _arm(0, 5000, 500), _arm(1, 5000, 600))
    assert decision["verdict"] == "keep_running"
    assert "sequential_not_crossed" in _codes(decision["reasons"])


# --- fixed-horizon peeking guard (audit 2026-07-02 finding A) ---------------------------


@pytest.mark.parametrize("looks,total,verdict,reason", [
    (1, 37_999, "keep_running", "fixed_horizon_before_planned_read"),
    (1, 38_000, "no_ship", "significant_loss"),
    (5, 39_999, "keep_running", "info_fraction_incomplete"),
    (5, 40_000, "no_ship", "info_fraction_complete_no_effect"),
])
def test_decision_at_last_user_before_sample_threshold(looks, total, verdict, reason) -> None:
    # Both designs size to 20,000/arm. The fixed-horizon loss is significant only
    # on the ordinary test. The five-look design has equal conversions in both arms.
    fixed = looks == 1
    design = _binary_design(n_looks=looks, mde_pct=8.56209 if fixed else 8.72551)
    control_n = total // 2
    live = build_live_stats("e", design, _aggregates(
        _arm(0, control_n, 1900 if fixed else 2000),
        _arm(1, total - control_n, 1777 if fixed else 2000),
    ))
    assert live["sequential"]["planned_sample_size_per_variant"] == 20_000
    decision = synthesize_decision(live, project_payload=design)
    assert decision["verdict"] == verdict
    assert reason in _codes(decision["reasons"])
    assert live["sequential"]["information_fraction"] == total / 40_000
    if fixed:
        comparison = live["comparisons"][0]
        assert comparison["analysis"]["is_significant"] is True
        assert comparison["always_valid"]["is_significant"] is False
        issues = comparison["per_look_applicability"]["domain_issues"]
        assert ("early_fixed_horizon" in issues) == (total < 38_000)


def test_fixed_horizon_early_read_does_not_ship_on_z_alone() -> None:
    # Same significant 10% -> 12% readout as the ship test, but the design plans ~57.8k/arm
    # (mde 5%), so 5k/arm is an early peek at ~8.7% of the planned sample. The z-test alone
    # carries no alpha guarantee there and the anytime-valid view does not confirm the win.
    decision = _decide(_binary_design(), _arm(0, 5000, 500), _arm(1, 5000, 600))
    assert decision["verdict"] == "keep_running"
    assert decision["confidence"] == "low"
    codes = _codes(decision["reasons"])
    assert "fixed_horizon_before_planned_read" in codes
    assert "significant_win" not in codes
    gated = next(r for r in decision["reasons"] if r["code"] == "fixed_horizon_before_planned_read")
    assert 0.0 < gated["params"]["information_fraction"] < 0.95
    fraction = next(r for r in decision["reasons"] if r["code"] == "info_fraction_incomplete")
    assert fraction["params"]["information_fraction"] == gated["params"]["information_fraction"]


def test_fixed_horizon_early_read_ships_when_anytime_valid_confirms() -> None:
    # 10% -> 14% at 5k/arm: still an early read of the mde-5% plan, but the mSPRT confidence
    # sequence already excludes zero, so acting now is exactly what anytime-valid inference is for.
    # Confidence is capped at medium: the sign is confirmed, the early effect size is inflated.
    # Practical MWE is 0.5 pp (mde 5% of baseline 10%); CI lower clears it.
    decision = _decide(_binary_design(), _arm(0, 5000, 500), _arm(1, 5000, 700))
    assert decision["verdict"] == "ship"
    assert decision["confidence"] == "medium"
    codes = _codes(decision["reasons"])
    assert "significant_win" in codes
    assert "anytime_valid_confirmed" in codes
    assert "practical_threshold_met" in codes


def test_fixed_horizon_early_confirmed_loss_is_no_ship() -> None:
    # The mirror image: 13% -> 10% is an anytime-valid-confirmed degradation on an early read.
    decision = _decide(_binary_design(), _arm(0, 5000, 650), _arm(1, 5000, 500))
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == "medium"
    codes = _codes(decision["reasons"])
    assert "significant_loss" in codes
    assert "anytime_valid_confirmed" in codes


def test_fixed_horizon_demo_peek_scenario_keeps_running() -> None:
    # The audit's live-demo finding, verbatim: the stock checkout design plans ~146.6k/arm
    # (baseline 4.2%, mde 5%), the seeded read carries ~2k/arm (~1.4% of plan) with a z-significant
    # 4.3% -> 6.2% uplift while the anytime-valid view still includes zero. The old readout said
    # "ship / high" here; the honest verdict is keep_running.
    design = _binary_design()
    design["metrics"]["baseline_value"] = 0.042
    decision = _decide(design, _arm(0, 2000, 86), _arm(1, 2000, 124))
    assert decision["verdict"] == "keep_running"
    codes = _codes(decision["reasons"])
    assert "fixed_horizon_before_planned_read" in codes
    gated = next(r for r in decision["reasons"] if r["code"] == "fixed_horizon_before_planned_read")
    assert gated["params"]["information_fraction"] < 0.02


def test_fixed_horizon_without_planned_size_is_not_gated() -> None:
    # A stored design whose sizing is unavailable carries no information fraction; the read is
    # then treated as the planned one (the pre-guard behavior) rather than gated blindly.
    decision = synthesize_decision(
        _live_stats(
            comparisons=[_ok_comparison(arm=1, effect=0.02, significant=True, prob=0.99, seq_sig=None)],
            sequential={"status": "fixed_horizon", "n_looks": 1, "information_fraction": None},
        )
    )
    assert decision["verdict"] == "ship"
    assert "fixed_horizon_before_planned_read" not in _codes(decision["reasons"])


# --- sequential branches via a hand-built live-stats payload --------------------------


def _live_stats(*, comparisons: list[dict], sequential: dict, exposures_total: int = 1000, srm=None) -> dict:
    return {
        "experiment_id": "e",
        "metric_type": "binary",
        "primary_metric_name": "purchase",
        "exposures_total": exposures_total,
        "conversions_total": 100,
        "disclaimer": "",
        "srm": srm or {"status": "ok", "is_srm": False, "p_value": 0.9},
        "comparisons": comparisons,
        "sequential": sequential,
        "cuped": {"status": "not_applicable"},
    }


def _ok_comparison(
    *,
    arm: int,
    effect: float,
    significant: bool,
    prob,
    seq_sig,
    effect_relative=0.2,
    p_value=0.01,
    ci_lower: float | None = None,
    ci_upper: float | None = None,
) -> dict:
    # Default CI is well clear of a typical binary MWE when effect is a clear win, so hand-built
    # sequential cases without a design still exercise statistical rules under practical_v1 only
    # when policy inputs are present (otherwise practical gate is off).
    if ci_lower is None:
        ci_lower = effect - 0.001 if effect is not None else None
    if ci_upper is None:
        ci_upper = effect + 0.001 if effect is not None else None
    return {
        "treatment_index": arm,
        "status": "ok",
        "control": {},
        "treatment": {},
        "analysis": {
            "observed_effect": effect,
            "observed_effect_relative": effect_relative,
            "p_value": p_value,
            "is_significant": significant,
            "ci_lower": ci_lower,
            "ci_upper": ci_upper,
        },
        "probability_treatment_beats_control": prob,
        "sequential_significant": seq_sig,
        "note": None,
    }


@pytest.mark.parametrize(("users", "control", "treatment", "probability", "verdict", "confidence"), [
    (11_098, 5966, 5793, 0.009996665739696076, "no_ship", "high"),
    (11_098, 5793, 5966, 0.9900033342603039, "ship", "high"),
    (11_217, 5858, 5981, 0.950002550351797, "ship", "medium"),
    (200_060_554, 100_025_161, 100_001_894, 0.00999999980334683, "no_ship", "high"),
])
def test_large_binary_posteriors_preserve_decision_thresholds(
    users: int, control: int, treatment: int, probability: float, verdict: str, confidence: str,
) -> None:
    # High-precision beta integrals and a hypergeometric sum for the largest sample.
    design = _binary_design(mde_pct=35)
    design["metrics"].update(baseline_value=0.005, alpha=0.2, power=0.6)
    live = build_live_stats("e", design, _aggregates(_arm(0, users, control), _arm(1, users, treatment)))
    decision = synthesize_decision(live, project_payload=design)
    assert (decision["verdict"], decision["confidence"]) == (verdict, confidence)
    assert live["comparisons"][0]["probability_treatment_beats_control"] == pytest.approx(
        probability, rel=0, abs=1e-14,
    )


@pytest.mark.parametrize(("control", "treatment", "confidence"), [
    (2, 21, "high"),
    (110_000_000_000_000, 990_000_000_000_003, "medium"),
])
def test_sparse_binary_loss_keeps_the_exact_probability_and_confidence(
    control: int, treatment: int, confidence: str,
) -> None:
    design = _binary_design(traffic_split=[control, treatment], mde_pct=800)
    live = build_live_stats("e", design, _aggregates(_arm(0, control, 1), _arm(1, treatment, 0)))
    # P(Beta(1, treatment+1) > Beta(2, control)) is E[(1 - control_rate)^(treatment+1)].
    total = control + treatment
    expected = control * (control + 1) / ((total + 1) * (total + 2))
    assert live["comparisons"][0]["probability_treatment_beats_control"] == expected
    decision = synthesize_decision(live, project_payload=design)
    assert decision["verdict"] == "no_ship"
    assert "significant_loss" in _codes(decision["reasons"])
    assert decision["confidence"] == confidence


@pytest.mark.parametrize(("probability", "confidence"), [
    (math.nextafter(0.01, 0.0), "high"),
    (0.01, "high"),
    (math.nextafter(0.01, 1.0), "medium"),
])
def test_loss_confidence_uses_the_inclusive_one_percent_cutoff(probability: float, confidence: str) -> None:
    comparison = _ok_comparison(arm=1, effect=-3.0, significant=True, prob=probability, seq_sig=None)
    decision = synthesize_decision(_live_stats(comparisons=[comparison], sequential={"status": "fixed_horizon"}))
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == confidence


def test_significant_loss_with_undefined_relative_change_reports_absolute_effect() -> None:
    comparison = _ok_comparison(arm=1, effect=-3.0, significant=True, prob=None, seq_sig=None, effect_relative=None)
    stats = _live_stats(comparisons=[comparison], sequential={"status": "fixed_horizon"})
    stats["metric_type"] = "continuous"
    decision = synthesize_decision(stats)
    assert decision["verdict"] == "no_ship"
    loss = next(reason["params"] for reason in decision["reasons"] if reason["code"] == "significant_loss")
    assert loss["effect_relative"] is None
    assert loss["effect_absolute"] == -3.0


def test_sequential_crossing_with_strong_probability_ships() -> None:
    decision = synthesize_decision(
        _live_stats(
            comparisons=[_ok_comparison(arm=1, effect=0.02, significant=True, prob=0.999, seq_sig=True)],
            sequential={"status": "active", "information_fraction": 1.0},
        )
    )
    assert decision["verdict"] == "ship"
    assert decision["confidence"] == "high"
    assert "sequential_crossed" in _codes(decision["reasons"])


def test_sequential_complete_without_effect_is_no_ship() -> None:
    decision = synthesize_decision(
        _live_stats(
            comparisons=[_ok_comparison(arm=1, effect=0.001, significant=False, prob=0.6, seq_sig=False)],
            sequential={"status": "active", "information_fraction": 1.0},
        )
    )
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == "medium"
    assert "info_fraction_complete_no_effect" in _codes(decision["reasons"])


def test_sequential_incomplete_inconclusive_keeps_running_with_fraction_note() -> None:
    decision = synthesize_decision(
        _live_stats(
            comparisons=[_ok_comparison(arm=1, effect=0.001, significant=False, prob=0.6, seq_sig=False)],
            sequential={"status": "active", "information_fraction": 0.4},
        )
    )
    assert decision["verdict"] == "keep_running"
    fraction_reason = next(r for r in decision["reasons"] if r["code"] == "info_fraction_incomplete")
    assert fraction_reason["params"]["information_fraction"] == 0.4


def test_positive_but_weak_probability_does_not_ship() -> None:
    # Frequentist-significant positive effect, but P(B>A) below the ship threshold (0.95) ->
    # not a win; it stays inconclusive and keeps running under a fixed horizon.
    decision = synthesize_decision(
        _live_stats(
            comparisons=[_ok_comparison(arm=1, effect=0.02, significant=True, prob=0.80, seq_sig=None)],
            sequential={"status": "fixed_horizon", "n_looks": 1},
        )
    )
    assert decision["verdict"] == "keep_running"
    assert "ship" not in decision["verdict"]


# --- guardrail breach veto (F4) -------------------------------------------------------


def _guardrail(name: str, *, baseline_rate: float, direction: str = "increase_is_bad") -> dict:
    return {
        "name": name,
        "metric_type": "binary",
        "baseline_rate": baseline_rate,
        "baseline_mean": None,
        "std_dev": None,
        "direction": direction,
        "non_inferiority_margin_pct": None,
    }


def _decide_with_guardrail(
    design: dict, primary: list[dict], guardrail_name: str, guardrail_arms: list[dict]
) -> dict:
    live = build_live_stats(
        "e",
        design,
        _aggregates(*primary),
        guardrail_aggregates={guardrail_name: _aggregates(*guardrail_arms)},
    )
    return synthesize_decision(live, project_payload=design)


def test_guardrail_breach_vetoes_a_primary_win() -> None:
    # The primary is a clear practical win (10% -> 14%), but the error-rate guardrail breaches
    # (2% -> 8%): the data is trustworthy, yet the treatment harms a protected metric, so the win
    # is vetoed. mde 20% keeps the primary read at the planned size so the win is not peeking-gated.
    design = _binary_design(mde_pct=20)
    design["metrics"]["guardrail_metrics"] = [_guardrail("error_rate", baseline_rate=5.0)]
    decision = _decide_with_guardrail(
        design,
        [_arm(0, 5000, 500), _arm(1, 5000, 700)],
        "error_rate",
        [_arm(0, 5000, 100), _arm(1, 5000, 400)],
    )
    assert decision["verdict"] == "no_ship"
    assert decision["confidence"] == "high"
    assert "guardrail_breach" in _codes(decision["blockers"])
    assert "guardrail_vetoed" in _codes(decision["reasons"])
    # The vetoed primary win is still surfaced so the operator sees what the guardrail overrode.
    assert "significant_win" in _codes(decision["reasons"])
    blocker = next(b for b in decision["blockers"] if b["code"] == "guardrail_breach")
    assert blocker["params"]["metric"] == "error_rate"


def test_guardrail_veto_keeps_each_primary_arms_practical_evidence() -> None:
    design = _binary_design(variants_count=4, traffic_split=[25] * 4, mde_pct=20)
    design["metrics"]["guardrail_metrics"] = [_guardrail("error_rate", baseline_rate=5.0)]
    # The primary gains 2, 4 and 1 percentage points against a 2-point threshold.
    decision = _decide_with_guardrail(
        design,
        [_arm(i, 100_000, n) for i, n in enumerate([10_000, 12_000, 14_000, 11_000])],
        "error_rate",
        [_arm(i, 100_000, n) for i, n in enumerate([5_000, 5_000, 5_000, 8_000])],
    )
    assert (decision["verdict"], decision["confidence"]) == ("no_ship", "high")
    assert _codes(decision["blockers"]) == ["guardrail_breach"]
    winners = decision["evidence"]["winning_arms"]
    assert [win["arm"] for win in winners] == [1, 2, 3]
    expected = [
        ("uncertain", "practical_threshold_uncertain", ("ci_lower", "ci_upper")),
        ("met", "practical_threshold_met", ("ci_lower",)),
        ("proven_below", "below_practical_threshold_proven", ("ci_upper",)),
    ]
    for win, (status, code, bounds) in zip(winners, expected, strict=True):
        assessment = win["practical"]
        assert assessment is not None and assessment["status"] == status
        reason = next(item for item in decision["reasons"] if item["code"] == code)
        assert reason["params"]["arm"] == win["arm"]
        assert reason["params"]["mwe"] == assessment["mwe"] == 2.0
        for bound in bounds:
            assert reason["params"][bound] == assessment[bound]


def test_guardrail_warning_does_not_veto_a_win() -> None:
    # A guardrail that only warns (degrades but not significantly) is not a breach: the primary win
    # still ships. Only a breach vetoes.
    design = _binary_design(mde_pct=20)
    design["metrics"]["guardrail_metrics"] = [_guardrail("error_rate", baseline_rate=5.0)]
    decision = _decide_with_guardrail(
        design,
        [_arm(0, 5000, 500), _arm(1, 5000, 700)],
        "error_rate",
        [_arm(0, 1000, 50), _arm(1, 1000, 62)],
    )
    assert decision["verdict"] == "ship"
    assert "guardrail_breach" not in _codes(decision["blockers"])
    assert "guardrail_vetoed" not in _codes(decision["reasons"])


def test_guardrail_blocker_identifies_only_treatments_that_breached() -> None:
    design = _binary_design(variants_count=4, traffic_split=[25] * 4, mde_pct=20)
    design["metrics"]["guardrail_metrics"] = [_guardrail("error_rate", baseline_rate=2)]
    decision = _decide_with_guardrail(
        design, [_arm(i, 5000, 700 if i == 2 else 500) for i in range(4)], "error_rate",
        [_arm(i, 5000, count) for i, count in enumerate([100, 400, 110, 300])],
    )
    # Arm 2 improves the primary and only warns on the guardrail; arms 1 and 3 breach it.
    assert decision["verdict"] == "no_ship"
    assert any(r["code"] == "significant_win" and r["params"]["arm"] == 2 for r in decision["reasons"])
    assert decision["blockers"] == [
        {"code": "guardrail_breach", "params": {"metric": "error_rate", "arms": [1, 3]}},
    ]


# --- practical significance policy (ADR 0001 / audit F-07) ------------------------------------


@pytest.mark.parametrize(
    ("users", "mde_pct", "threshold", "verdict", "reason"),
    [
        (10_000, 31.0108448, 3.10108448, "no_ship", "practical_threshold_uncertain"),
        (5_000, 27.285518, 2.7285518, "ship", "practical_threshold_met"),
    ],
)
def test_decision_compares_the_unrounded_design_threshold(
    users: int, mde_pct: float, threshold: float, verdict: str, reason: str,
) -> None:
    # 10% vs 14%. Rounding the MWE to six places moves it across the Newcombe lower bound.
    decision = _decide(
        _binary_design(mde_pct=mde_pct),
        _arm(0, users, users // 10),
        _arm(1, users, users * 14 // 100),
    )
    assert decision["verdict"] == verdict
    practical = decision["evidence"]["winning_arms"][0]["practical"]
    params = next(item["params"] for item in decision["reasons"] if item["code"] == reason)
    assert decision["policy"]["minimum_worthwhile_effect"] == practical["mwe"] == params["mwe"] == threshold
    assert (params["ci_lower"] >= threshold) == (verdict == "ship")


@pytest.mark.parametrize(
    ("metric_type", "inputs", "threshold"),
    [
        ("continuous", {"baseline_value": 0.00001, "mde_pct": 1}, 1e-7),
        ("binary", {"minimum_worthwhile_effect": 1e-9}, 1e-7),
        ("binary", {"baseline_value": 0.1, "mde_pct": 20}, 2.0),
    ],
)
def test_practical_threshold_stays_active_and_accepts_exact_equality(
    metric_type: str, inputs: dict, threshold: float,
) -> None:
    comparison = _ok_comparison(
        arm=1, effect=threshold * 1.5, significant=True, prob=0.99, seq_sig=None,
        ci_lower=threshold, ci_upper=threshold * 2,
    )
    live = _live_stats(comparisons=[comparison], sequential={"status": "fixed_horizon", "information_fraction": 1.0})
    live["metric_type"] = metric_type
    live["decision_policy_inputs"] = inputs
    met = synthesize_decision(live)
    assert met["policy"]["minimum_worthwhile_effect"] == threshold
    assert met["verdict"] == "ship"
    assert "practical_threshold_met" in _codes(met["reasons"])

    comparison["analysis"]["ci_lower"] = threshold / 2
    uncertain = synthesize_decision(live)
    assert uncertain["verdict"] == "no_ship"
    assert "practical_threshold_uncertain" in _codes(uncertain["reasons"])


def test_trivial_but_significant_effect_does_not_ship() -> None:
    """Golden: significant +2% relative at huge N, mde 5% → proven below MWE → no_ship."""
    # Absolute MWE = 0.5 pp; observed effect is +0.2 pp with CI entirely below 0.5.
    decision = _decide(
        _binary_design(mde_pct=5),
        _arm(0, 200_000, 20_000),
        _arm(1, 200_000, 20_400),
    )
    assert decision["verdict"] == "no_ship"
    codes = _codes(decision["reasons"])
    assert "significant_win" in codes
    assert "below_practical_threshold_proven" in codes
    assert decision["policy"]["require_practical_evidence"] is True
    assert decision["policy"]["minimum_worthwhile_effect"] == 0.5


def test_significant_win_with_ci_crossing_mwe_at_planned_read_is_no_ship() -> None:
    """Golden: CI crosses MWE at complete sample → statistically positive but not practical."""
    # 10% vs 12% at planned read (mde 20% → MWE 2.0 pp); CI lower ~0.77 < 2.0 < CI upper.
    decision = _decide(_binary_design(mde_pct=20), _arm(0, 5000, 500), _arm(1, 5000, 600))
    assert decision["verdict"] == "no_ship"
    codes = _codes(decision["reasons"])
    assert "practical_threshold_uncertain" in codes
    assert "statistically_positive_but_below_practical_threshold" in codes


def test_missing_mde_keeps_statistical_only_ship_compat() -> None:
    """Golden: without policy inputs / usable MDE the statistical ship path remains (compat)."""
    decision = synthesize_decision(
        _live_stats(
            comparisons=[
                _ok_comparison(
                    arm=1,
                    effect=0.2,
                    significant=True,
                    prob=0.99,
                    seq_sig=None,
                    ci_lower=0.05,
                    ci_upper=0.35,
                )
            ],
            sequential={"status": "fixed_horizon", "n_looks": 1, "information_fraction": None},
        )
    )
    assert decision["policy"]["require_practical_evidence"] is False
    assert decision["policy"]["mwe_source"] == "unavailable"
    assert decision["verdict"] == "ship"
    codes = _codes(decision["reasons"])
    assert codes.count("practical_threshold_unavailable") == 1
    assert "practical_threshold_met" not in codes


# --- unavailable sequential boundary (Codex audit 2026-11-20, blocker) -------------------


def test_stored_plan_outside_sizing_domain_does_not_ship_on_z_alone() -> None:
    # A stored K=5 plan with power .9999995 is outside the validated sizing domain, so live
    # stats cannot place the boundary (status insufficient_data). The 10% -> 15% read at
    # 1000/arm is z-significant, but its place in the look schedule is unknown: before the fix
    # it fell through to the fixed-horizon rule and shipped.
    design = _binary_design(n_looks=5)
    design["metrics"]["power"] = 0.9999995
    live = build_live_stats("e", design, _aggregates(_arm(0, 1000, 100), _arm(1, 1000, 150)))
    assert live["sequential"]["status"] == "insufficient_data"
    comparison = live["comparisons"][0]
    assert comparison["analysis"]["is_significant"] is True
    assert (comparison.get("always_valid") or {}).get("is_significant") is not True
    decision = synthesize_decision(live, project_payload=design)
    assert decision["verdict"] == "keep_running"
    codes = _codes(decision["reasons"])
    assert "sequential_boundary_unavailable" in codes
    assert "significant_win" not in codes


def _unavailable_boundary_live_stats(*, effect: float, always_valid: bool) -> dict:
    comparison = _ok_comparison(arm=1, effect=effect, significant=True, prob=0.999 if effect > 0 else 0.001,
                                seq_sig=None)
    comparison["always_valid"] = {"is_significant": always_valid}
    return _live_stats(
        comparisons=[comparison],
        sequential={"status": "insufficient_data", "n_looks": 3, "planned_sample_size_per_variant": None},
    )


def test_unavailable_boundary_keeps_running_without_anytime_valid_confirmation() -> None:
    for effect in (0.02, -0.02):
        decision = synthesize_decision(_unavailable_boundary_live_stats(effect=effect, always_valid=False))
        assert decision["verdict"] == "keep_running"
        assert _codes(decision["reasons"]) == [
            "sequential_boundary_unavailable", "practical_threshold_unavailable",
        ]


def test_unavailable_boundary_accepts_anytime_valid_confirmation_at_medium_confidence() -> None:
    win = synthesize_decision(_unavailable_boundary_live_stats(effect=0.02, always_valid=True))
    assert win["verdict"] == "ship"
    assert win["confidence"] == "medium"
    assert "anytime_valid_confirmed" in _codes(win["reasons"])
    loss = synthesize_decision(_unavailable_boundary_live_stats(effect=-0.02, always_valid=True))
    assert loss["verdict"] == "no_ship"
    assert loss["confidence"] == "medium"
    assert "anytime_valid_confirmed" in _codes(loss["reasons"])
