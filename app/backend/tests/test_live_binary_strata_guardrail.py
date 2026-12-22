"""Binary live monitoring retains information when conversion rates round to 1."""

from fractions import Fraction
from itertools import permutations
from math import erfc, sqrt
from statistics import NormalDist

import pytest

from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.services.live_stats_service import build_live_stats

N = 2**60
ALPHA = 0.05


def _binary_arm(index: int, users: int, conversions: int) -> dict:
    return {
        "variation_index": index,
        "exposed_users": users,
        "converted_users": conversions,
        "value_sum": 0.0,
        "value_sq_sum": 0.0,
    }


def _rate_variance(conversions: int, users: int) -> Fraction:
    return Fraction(conversions * (users - conversions), users**3)


def test_stratified_effect_preserves_one_conversion_regardless_of_stratum_order() -> None:
    # Two opposite effects cancel. A third stratum contributes one extra conversion.
    counts = [(0, N), (0, 1), (N, 0)]
    strata = [
        {"stratum": str(index), "variations": [_binary_arm(0, N, control), _binary_arm(1, N, treatment)]}
        for index, (control, treatment) in enumerate(counts)
    ]
    pooled = [_binary_arm(0, 3 * N, N), _binary_arm(1, 3 * N, N + 1)]
    for order in permutations(strata):
        result = build_live_stats(
            "e", {"metrics": {"alpha": ALPHA}}, {"variations": pooled},
            stratified_aggregates={"strata": list(order)},
        )
        comparison = result["stratified"]["comparisons"][0]
        assert comparison["effect"] == pytest.approx(1 / (3 * N), rel=1e-14, abs=0)
        assert comparison["test_statistic"] == pytest.approx(1.0)


@pytest.mark.parametrize("complement", [False, True])
def test_stratified_inference_for_rare_binary_outcomes(complement: bool) -> None:
    counts = [(N, 1, 2 * N, 40), (2 * N, 4, N, 10)]
    strata = [
        {
            "stratum": str(index),
            "variations": [
                _binary_arm(0, control_n, control_n - control_x if complement else control_x),
                _binary_arm(1, treatment_n, treatment_n - treatment_x if complement else treatment_x),
            ],
        }
        for index, (control_n, control_x, treatment_n, treatment_x) in enumerate(counts)
    ]
    pooled = [
        _binary_arm(
            index,
            3 * N,
            sum(stratum["variations"][index]["converted_users"] for stratum in strata),
        )
        for index in range(2)
    ]
    result = build_live_stats(
        "e", {"metrics": {"alpha": ALPHA}}, {"variations": pooled},
        stratified_aggregates={"strata": strata},
    )
    comparison = result["stratified"]["comparisons"][0]

    # Both strata contain 3N users. Complementing every outcome reverses the effect.
    sign = -1 if complement else 1
    deltas = [Fraction(sign * 19, N), Fraction(sign * 8, N)]
    effect = float(sum(deltas) / 2)
    variance = sum(
        _rate_variance(control_x, control_n) + _rate_variance(treatment_x, treatment_n)
        for control_n, control_x, treatment_n, treatment_x in counts
    ) / 4
    pooled_variance = _rate_variance(5, 3 * N) + _rate_variance(50, 3 * N)
    se = sqrt(variance)
    z = effect / se
    ci_half_width = NormalDist().inv_cdf(1 - ALPHA / 2) * se
    assert comparison["status"] == "ok"
    assert comparison["num_strata"] == 2
    assert [row["effect"] for row in comparison["strata"]] == pytest.approx(
        [float(delta) for delta in deltas], rel=1e-12, abs=0
    )
    assert comparison["effect"] == pytest.approx(effect, rel=1e-12, abs=0)
    assert comparison["standard_error"] == pytest.approx(se, rel=1e-12, abs=0)
    assert comparison["test_statistic"] == pytest.approx(z, rel=1e-12, abs=0)
    assert comparison["p_value"] == pytest.approx(erfc(abs(z) / sqrt(2)), rel=1e-12, abs=0)
    assert comparison["ci_lower"] == pytest.approx(effect - ci_half_width, rel=1e-12, abs=0)
    assert comparison["ci_upper"] == pytest.approx(effect + ci_half_width, rel=1e-12, abs=0)
    assert comparison["variance_reduction_pct"] == round(float(100 * (1 - variance / pooled_variance)), 4)
    assert comparison["is_significant"] is True


@pytest.mark.parametrize("complement", [False, True])
def test_guardrail_veto_for_rare_binary_outcomes(complement: bool) -> None:
    direction = "decrease_is_bad" if complement else "increase_is_bad"
    design = {
        "metrics": {
            "alpha": ALPHA,
            "guardrail_metrics": [{"name": "protected", "metric_type": "binary", "direction": direction}],
        },
        "setup": {"traffic_split": [50, 50]},
    }
    guardrail_arms = [
        _binary_arm(index, N, N - conversions if complement else conversions)
        for index, conversions in enumerate((1, 10))
    ]
    result = build_live_stats(
        "e", design, {"variations": [_binary_arm(0, N, 0), _binary_arm(1, N, 0)]},
        guardrail_aggregates={"protected": {"variations": guardrail_arms}},
    )
    block = result["guardrail"]
    comparison = block["metrics"][0]["comparisons"][0]
    harm = 9 / N
    se = sqrt(_rate_variance(1, N) + _rate_variance(10, N))
    assert block["status"] == comparison["status"] == "breached"
    assert block["any_breached"] is comparison["is_breached"] is True
    assert comparison["effect"] == pytest.approx(-harm if complement else harm, rel=1e-12, abs=0)
    assert comparison["harm"] == pytest.approx(harm, rel=1e-12, abs=0)
    assert comparison["harm_lower_bound"] == pytest.approx(
        harm + NormalDist().inv_cdf(ALPHA) * se, rel=1e-12, abs=0
    )
    assert comparison["p_value"] == pytest.approx(erfc(harm / se / sqrt(2)) / 2, rel=1e-12, abs=0)
    decision = synthesize_decision(result, project_payload=design)
    assert decision["verdict"] == "no_ship"
    assert decision["blockers"] == [{"code": "guardrail_breach", "params": {"metric": "protected", "arms": [1]}}]
