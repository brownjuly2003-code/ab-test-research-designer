"""Tests for the post-hoc ratio analyzer (``analyze_ratio_results`` + ``POST /api/v1/results/ratio``).

The delta-method math itself is covered by ``test_ratio.py`` (including a bootstrap verification of
the variance); this file covers the new *input path* — raw per-user (numerator, denominator) pairs
reduced to sufficient statistics — against reference numbers frozen from an independent numpy/scipy
computation (``scratchpad/verify_ratio_posthoc.py``, run before implementation), plus the schema
guards and the HTTP contract.
"""

from math import erfc, sqrt, ulp
from statistics import NormalDist

import pytest
from fastapi.testclient import TestClient

from app.backend.app.main import create_app
from app.backend.app.schemas.api import RatioArm, RatioResultsRequest
from app.backend.app.services.results_service import analyze_ratio_results

# Hand-pinned per-user pairs (a revenue-per-session-style metric); frozen against an independent
# numpy delta-method computation: control R = 0.4361702128, treatment R = 0.5380000000,
# effect = 0.1018297872, SE = 0.0116452917, z = 8.7442882237, CI (0.0790054349, 0.1246541396).
CONTROL_DEN = [3, 5, 2, 8, 4, 6, 3, 7, 5, 4, 2, 6, 5, 3, 9, 4, 5, 6, 3, 4]
CONTROL_NUM = [1.2, 2.1, 0.7, 3.9, 1.5, 2.8, 1.1, 3.2, 2.4, 1.6, 0.9, 2.5, 2.2, 1.0, 4.4, 1.8, 2.0, 2.7, 1.3, 1.7]
TREATMENT_DEN = [4, 6, 3, 7, 5, 5, 2, 8, 6, 4, 3, 7, 4, 5, 8, 3, 6, 5, 4, 5]
TREATMENT_NUM = [2.0, 3.1, 1.4, 3.8, 2.6, 2.9, 1.0, 4.5, 3.3, 2.1, 1.5, 3.9, 2.2, 2.7, 4.6, 1.6, 3.2, 2.8, 2.0, 2.6]

# Weak variant (treatment numerators shifted down by 0.09 per denominator unit): treatment
# R = 0.4480000000, effect = 0.0118297872, z = 1.0158429278, p = 0.3097041902 — not significant.
TREATMENT_NUM_WEAK = [y - 0.09 * x for x, y in zip(TREATMENT_DEN, TREATMENT_NUM, strict=True)]


def _request(treatment_num: list[float], alpha: float = 0.05) -> RatioResultsRequest:
    return RatioResultsRequest(
        control_arm=RatioArm(numerators=CONTROL_NUM, denominators=CONTROL_DEN),
        treatment_arm=RatioArm(numerators=treatment_num, denominators=TREATMENT_DEN),
        alpha=alpha,
    )


def _payload(treatment_num: list[float]) -> dict[str, object]:
    return {
        "control_arm": {"numerators": CONTROL_NUM, "denominators": CONTROL_DEN},
        "treatment_arm": {"numerators": treatment_num, "denominators": TREATMENT_DEN},
        "alpha": 0.05,
    }


def test_service_matches_frozen_numpy_reference() -> None:
    response = analyze_ratio_results(_request(TREATMENT_NUM))
    assert response.metric_type == "ratio"
    assert response.observed_effect == pytest.approx(0.101830, abs=1e-6)
    assert response.test_statistic == pytest.approx(8.7443, abs=1e-4)
    assert response.ci_lower == pytest.approx(0.079005, abs=1e-6)
    assert response.ci_upper == pytest.approx(0.124654, abs=1e-6)
    assert response.p_value == pytest.approx(0.0, abs=1e-6)
    assert response.is_significant is True
    # A ratio is not a percentage rate; the two-proportion fields stay empty.
    assert response.control_rate is None and response.treatment_rate is None


def test_service_weak_effect_not_significant() -> None:
    response = analyze_ratio_results(_request(TREATMENT_NUM_WEAK))
    assert response.observed_effect == pytest.approx(0.011830, abs=1e-6)
    assert response.test_statistic == pytest.approx(1.0158, abs=1e-4)
    assert response.p_value == pytest.approx(0.309704, abs=1e-6)
    assert response.is_significant is False


def test_posthoc_ratio_large_mean_preserves_delta_variance() -> None:
    mean = 1e9
    denominators = [mean + delta for delta in (-2.0, -1.0, 0.0, 1.0, 2.0)]
    numerator_offsets = (-2.0, 0.0, 1.0, -1.0, 2.0)
    control = [mean + delta for delta in numerator_offsets]
    treatment = [mean + 3.0 + delta for delta in numerator_offsets]
    response = analyze_ratio_results(
        RatioResultsRequest(
            control_arm=RatioArm(numerators=control, denominators=denominators),
            treatment_arm=RatioArm(numerators=treatment, denominators=denominators),
        )
    )
    assert response.test_statistic > 3.0
    assert response.p_value < 0.001
    assert response.is_significant is True


def test_service_agrees_with_live_ratio_path_by_construction() -> None:
    """Compare a post-hoc readout using residuals to a legacy live aggregate of raw sums."""
    from app.backend.app.services.results_service import build_ratio_results_response
    from app.backend.app.stats.ratio import compare_ratios

    live = compare_ratios(
        {
            "n": len(CONTROL_DEN),
            "sum_x": sum(CONTROL_DEN),
            "sum_x2": sum(x * x for x in CONTROL_DEN),
            "sum_y": sum(CONTROL_NUM),
            "sum_y2": sum(y * y for y in CONTROL_NUM),
            "sum_xy": sum(x * y for x, y in zip(CONTROL_DEN, CONTROL_NUM, strict=True)),
        },
        {
            "n": len(TREATMENT_DEN),
            "sum_x": sum(TREATMENT_DEN),
            "sum_x2": sum(x * x for x in TREATMENT_DEN),
            "sum_y": sum(TREATMENT_NUM),
            "sum_y2": sum(y * y for y in TREATMENT_NUM),
            "sum_xy": sum(x * y for x, y in zip(TREATMENT_DEN, TREATMENT_NUM, strict=True)),
        },
        0.05,
    )
    assert live is not None
    posthoc_response = analyze_ratio_results(_request(TREATMENT_NUM))
    live_response = build_ratio_results_response(live, 0.05)
    # The aggregate already rounded its sums. Compare the full-precision numeric fields
    # within that error and retain exact agreement for the displayed interpretation and verdict.
    numeric = {"p_value", "observed_effect", "observed_effect_relative", "ci_lower", "ci_upper",
               "test_statistic", "power_achieved"}
    assert posthoc_response.model_dump(include=numeric) == pytest.approx(
        live_response.model_dump(include=numeric), rel=1e-12, abs=0,
    )
    assert posthoc_response.model_dump(exclude=numeric) == live_response.model_dump(exclude=numeric)


def test_service_degenerate_zero_denominator_raises() -> None:
    request = RatioResultsRequest(
        control_arm=RatioArm(numerators=[1.0, 2.0, 3.0], denominators=[0.0, 0.0, 0.0]),
        treatment_arm=RatioArm(numerators=TREATMENT_NUM, denominators=TREATMENT_DEN),
    )
    with pytest.raises(ValueError):
        analyze_ratio_results(request)


def test_service_degenerate_zero_variance_raises() -> None:
    constant = RatioArm(numerators=[1.0, 1.0, 1.0], denominators=[2.0, 2.0, 2.0])
    with pytest.raises(ValueError):
        analyze_ratio_results(RatioResultsRequest(control_arm=constant, treatment_arm=constant))


def test_arm_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        RatioArm(numerators=[1.0, 2.0, 3.0], denominators=[1.0, 2.0])


def test_arm_rejects_non_finite_values() -> None:
    with pytest.raises(ValueError):
        RatioArm(numerators=[1.0, float("nan"), 3.0], denominators=[1.0, 2.0, 3.0])


def test_endpoint_ratio_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/ratio", json=_payload(TREATMENT_NUM))
    assert response.status_code == 200
    body = response.json()
    assert body["metric_type"] == "ratio"
    assert body["observed_effect"] == pytest.approx(0.101830, abs=1e-6)
    assert body["test_statistic"] == pytest.approx(8.7443, abs=1e-4)
    assert body["is_significant"] is True


@pytest.mark.parametrize(("x_unit", "y_unit"), [
    (1, 1e-9), (1, 1e-200), (1, 1e200), (1e-200, 1e-200), (1e200, 1e200),
    (1, ulp(0.0)),
])
def test_ratio_endpoint_inference_across_units(x_unit: float, y_unit: float) -> None:
    response = TestClient(create_app(), raise_server_exceptions=False).post("/api/v1/results/ratio", json={
        "control_arm": {"numerators": [i * y_unit for i in (1, 2, 3, 4)], "denominators": [x_unit] * 4},
        "treatment_arm": {"numerators": [i * y_unit for i in (4, 5, 6, 7)], "denominators": [x_unit] * 4},
    })
    assert response.status_code == 200
    result = response.json()
    # Both arms have sample variance 5/3 and four users, in unscaled units.
    unit = y_unit / x_unit
    se = sqrt(5 / 6)
    z = 3 / se
    critical = NormalDist().inv_cdf(0.975)
    power = NormalDist().cdf(z - critical) + NormalDist().cdf(-z - critical)
    for field, expected in {
        "observed_effect": 3 * unit, "observed_effect_relative": 120, "test_statistic": z,
        "p_value": erfc(z / sqrt(2)), "ci_lower": (3 - critical * se) * unit,
        "ci_upper": (3 + critical * se) * unit, "power_achieved": power,
    }.items():
        assert result[field] == pytest.approx(expected, rel=1e-13, abs=0), field
    assert result["is_significant"] is True
    assert "Absolute effect +0.000000 " not in result["interpretation"]


def test_ratio_nearly_proportional_pairs_keep_residual_variance() -> None:
    base = 2**40
    xs = [i * base for i in (1, 2, 3, 4)]
    response = TestClient(create_app()).post("/api/v1/results/ratio", json={
        "control_arm": {"denominators": xs, "numerators": [*xs[:-1], xs[-1] + 1]},
        "treatment_arm": {"denominators": xs, "numerators": [*xs[:-1], xs[-1] + 3]},
    })
    assert response.status_code == 200
    result = response.json()
    # Residuals in control are (-.1, -.2, -.3, .6); treatment residuals are three times larger.
    assert result["observed_effect"] == pytest.approx(2 / (10 * base), rel=1e-14, abs=0)
    assert result["test_statistic"] == pytest.approx(2 / sqrt(20 / 3), rel=1e-14)
    assert result["observed_effect_relative"] == pytest.approx(200 / (10 * base + 1), rel=1e-14, abs=0)


def test_ratio_contrast_survives_equal_rounded_arm_ratios() -> None:
    base = 2**53
    response = TestClient(create_app()).post("/api/v1/results/ratio", json={
        "control_arm": {"denominators": [1] * 4, "numerators": [base] * 4},
        "treatment_arm": {"denominators": [1] * 4, "numerators": [base, base, base, base + 2]},
    })
    assert response.status_code == 200
    assert response.json()["observed_effect"] == 0.5
    assert response.json()["test_statistic"] == 1


def test_ratio_unrepresentable_confidence_interval_returns_400() -> None:
    arm = {"denominators": [1, 1], "numerators": [-1e308, 1e308]}
    response = TestClient(create_app(), raise_server_exceptions=False).post(
        "/api/v1/results/ratio", json={"control_arm": arm, "treatment_arm": arm},
    )
    assert response.status_code == 400
    assert "finite" in response.json()["detail"]


@pytest.mark.parametrize(("shift", "alpha", "ci_percent"), [
    (3, 0.03389487, "96.610513"),
    (3, 0.03389484, "96.610516"),
    (12, 0.05, "95"),
])
def test_ratio_endpoint_reports_the_tested_threshold(shift: int, alpha: float, ci_percent: str) -> None:
    response = TestClient(create_app()).post("/api/v1/results/ratio", json={
        "control_arm": {"numerators": [1, 3], "denominators": [1, 1]},
        "treatment_arm": {"numerators": [1 + shift, 3 + shift], "denominators": [1, 1]},
        "alpha": alpha,
    })
    assert response.status_code == 200
    result = response.json()
    # Each arm has variance 1 for its estimated ratio, hence p = erfc(shift / 2).
    p_value = erfc(shift / 2)
    assert result["p_value"] == pytest.approx(p_value, rel=1e-12, abs=0)
    assert result["is_significant"] is (p_value < alpha)
    assert result["ci_level"] == 1 - alpha
    assert f"alpha={alpha}" in result["verdict"]
    assert f"{ci_percent}% CI" in result["interpretation"]
    text_p = float(result["interpretation"].split("p-value ")[1].split()[0])
    assert text_p > 0
    assert (text_p < alpha) == result["is_significant"]
    assert (result["ci_lower"] > 0) == result["is_significant"]
    text_lower = float(result["interpretation"].split("CI [")[1].split(",")[0])
    assert text_lower != 0 and (text_lower > 0) == result["is_significant"]


@pytest.mark.parametrize("control,treatment,relative", [(0, 3, None), (0, 0, None), (4, 4, 0.0), (-4, -1, -75.0)])
def test_ratio_relative_change(control: int, treatment: int, relative: float | None) -> None:
    response = TestClient(create_app()).post("/api/v1/results/ratio", json={
        "control_arm": {"numerators": [control - 1, control + 1], "denominators": [1, 1]},
        "treatment_arm": {"numerators": [treatment - 1, treatment + 1], "denominators": [1, 1]},
    })
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == pytest.approx(treatment - control)
    assert result["observed_effect_relative"] == relative


def test_endpoint_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    english = client.post("/api/v1/results/ratio", json=_payload(TREATMENT_NUM))
    russian = client.post(
        "/api/v1/results/ratio", json=_payload(TREATMENT_NUM), headers={"Accept-Language": "ru"}
    )
    assert english.status_code == 200 and russian.status_code == 200
    en, ru = english.json(), russian.json()
    assert ru["verdict"] != en["verdict"]
    # Numbers are language-independent.
    assert ru["p_value"] == en["p_value"]
    assert ru["observed_effect"] == en["observed_effect"]


def test_endpoint_degenerate_returns_400() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"numerators": [1.0, 1.0, 1.0], "denominators": [2.0, 2.0, 2.0]},
        "treatment_arm": {"numerators": [1.0, 1.0, 1.0], "denominators": [2.0, 2.0, 2.0]},
    }
    response = client.post("/api/v1/results/ratio", json=payload)
    assert response.status_code == 400


def test_endpoint_length_mismatch_returns_422() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"numerators": [1.0, 2.0, 3.0], "denominators": [1.0, 2.0]},
        "treatment_arm": {"numerators": TREATMENT_NUM, "denominators": TREATMENT_DEN},
    }
    response = client.post("/api/v1/results/ratio", json=payload)
    assert response.status_code == 422


def test_endpoint_single_user_arm_returns_422() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"numerators": [1.0], "denominators": [2.0]},
        "treatment_arm": {"numerators": TREATMENT_NUM, "denominators": TREATMENT_DEN},
    }
    response = client.post("/api/v1/results/ratio", json=payload)
    assert response.status_code == 422
