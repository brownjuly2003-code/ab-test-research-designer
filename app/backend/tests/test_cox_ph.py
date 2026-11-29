"""Tests for the Cox proportional-hazards treatment-effect analyzer (``stats/cox_ph.py``) and its
service / endpoint wiring inside the survival section.

The fit is frozen against BOTH ``statsmodels 0.14.6`` ``PHReg(ties="efron")`` (agreement ≤1e-10) and
``lifelines 0.30.3`` ``CoxPHFitter`` (≤3e-7) in ``scratchpad/verify_cox_ph.py`` (neither is a runtime
dependency): on the Freireich data with x = 1 for 6-MP, β = −1.5721251488, SE = 0.4123967177,
HR = 0.207604 with 95% CI (0.092513, 0.465873), Wald z = −3.812167, p = 0.0001377538. Also covered:
the degenerate guards (all censored; monotone likelihood where every event sits in one arm), the
structural guards (validation, observation cap), the service response shape (Wald χ² in
``chi_square``, HR effect-size fields, log-rank descriptive expected counts) and the HTTP layer
(round-trip, RU localization, Cox-with-additional-arms → 422, degenerate → 400).
"""

import math
from statistics import NormalDist

import pytest
from fastapi.testclient import TestClient

from app.backend.app.main import create_app
from app.backend.app.schemas.api import SurvivalArm, SurvivalResultsRequest
from app.backend.app.services.results_service import analyze_survival_results
from app.backend.app.stats.cox_ph import cox_ph_treatment_effect
from app.backend.app.stats.survival import MAX_SURVIVAL_TOTAL

# Freireich et al. (1963), same arms the survival tests pin (control = placebo, treatment = 6-MP).
PLACEBO_DURATIONS = [1.0, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23]
PLACEBO_EVENTS = [True] * 21
MP6_RAW = [
    (6, True), (6, True), (6, True), (6, False), (7, True), (9, False), (10, True), (10, False),
    (11, False), (13, True), (16, True), (17, False), (19, False), (20, False), (22, True),
    (23, True), (25, False), (32, False), (32, False), (34, False), (35, False),
]
MP6_DURATIONS = [float(t) for t, _ in MP6_RAW]
MP6_EVENTS = [e for _, e in MP6_RAW]


def _freireich_fit() -> dict:
    result = cox_ph_treatment_effect(
        PLACEBO_DURATIONS, PLACEBO_EVENTS, MP6_DURATIONS, MP6_EVENTS
    )
    assert result is not None
    return result


def test_matches_frozen_statsmodels_and_lifelines_reference() -> None:
    result = _freireich_fit()
    assert result["log_hazard_ratio"] == pytest.approx(-1.5721251488, abs=1e-9)
    assert result["standard_error"] == pytest.approx(0.4123967177, abs=1e-9)
    assert result["hazard_ratio"] == pytest.approx(0.207604, abs=1e-6)
    assert result["hr_ci_lower"] == pytest.approx(0.092513, abs=1e-6)
    assert result["hr_ci_upper"] == pytest.approx(0.465873, abs=1e-6)
    assert result["z_statistic"] == pytest.approx(-3.812167, abs=1e-6)
    assert result["p_value"] == pytest.approx(0.0001377538, abs=1e-9)
    assert result["is_significant"] is True


def test_arm_swap_inverts_the_hazard_ratio() -> None:
    """Swapping control and treatment flips the sign of β, so the HR inverts — the fit is a directed
    effect (treatment vs control), unlike the symmetric log-rank χ²."""
    forward = _freireich_fit()
    reversed_ = cox_ph_treatment_effect(
        MP6_DURATIONS, MP6_EVENTS, PLACEBO_DURATIONS, PLACEBO_EVENTS
    )
    assert reversed_ is not None
    assert reversed_["log_hazard_ratio"] == pytest.approx(
        -forward["log_hazard_ratio"], abs=1e-8
    )
    assert reversed_["hazard_ratio"] == pytest.approx(1.0 / forward["hazard_ratio"], rel=1e-6)


def test_all_censored_returns_none() -> None:
    assert (
        cox_ph_treatment_effect([1.0, 2.0], [False, False], [1.5, 2.5], [False, False]) is None
    )


@pytest.mark.parametrize("control_size,treatment_size", [(2, 5000), (5000, 2)])
def test_equal_event_fractions_in_unequal_tied_risk_sets(control_size: int, treatment_size: int) -> None:
    # Exactly half of each arm has an event at time 1, so the Efron score at beta=0 is zero.
    def arm(size: int) -> tuple[list[float], list[bool]]:
        half = size // 2
        return [1.0] * half + [2.0] * half, [True] * half + [False] * half

    result = cox_ph_treatment_effect(*arm(control_size), *arm(treatment_size))
    assert result is not None
    assert result["hazard_ratio"] == pytest.approx(1.0, abs=1e-12)
    assert result["p_value"] == pytest.approx(1.0, abs=1e-12)


def test_monotone_likelihood_returns_none() -> None:
    # Every event in the control arm while the treatment arm outlives them all: β̂ → −∞.
    assert (
        cox_ph_treatment_effect(
            [1.0, 2.0, 3.0], [True, True, True], [10.0, 11.0, 12.0], [False, False, False]
        )
        is None
    )


def test_rejects_structurally_invalid_arms() -> None:
    with pytest.raises(ValueError):
        cox_ph_treatment_effect([1.0, -2.0], [True, True], [1.0], [True])


def test_rejects_over_cap() -> None:
    half = MAX_SURVIVAL_TOTAL // 2 + 1
    with pytest.raises(ValueError, match="cap"):
        cox_ph_treatment_effect([1.0] * half, [True] * half, [1.0] * half, [True] * half)


def test_p_value_in_unit_interval_and_ci_brackets_hr() -> None:
    result = _freireich_fit()
    assert 0.0 <= result["p_value"] <= 1.0
    assert result["hr_ci_lower"] < result["hazard_ratio"] < result["hr_ci_upper"]


# --- service layer -------------------------------------------------------------------------------


def _cox_request() -> SurvivalResultsRequest:
    return SurvivalResultsRequest(
        control_arm=SurvivalArm(durations=PLACEBO_DURATIONS, events_observed=PLACEBO_EVENTS),
        treatment_arm=SurvivalArm(durations=MP6_DURATIONS, events_observed=MP6_EVENTS),
        test_type="cox",
    )


def test_service_populates_hazard_ratio_fields() -> None:
    response = analyze_survival_results(_cox_request())
    assert response.test_type == "cox"
    assert response.hazard_ratio == pytest.approx(0.2076, abs=1e-4)
    assert response.hazard_ratio_ci_lower == pytest.approx(0.0925, abs=1e-4)
    assert response.hazard_ratio_ci_upper == pytest.approx(0.4659, abs=1e-4)
    assert response.log_hazard_ratio == pytest.approx(-1.572125, abs=1e-6)
    assert response.log_hazard_ratio_se == pytest.approx(0.412397, abs=1e-6)
    # chi_square carries the Wald z² on 1 df for the Cox branch.
    assert response.chi_square == pytest.approx(14.5326, abs=1e-4)
    assert response.degrees_of_freedom == 1
    assert response.p_value == pytest.approx(0.0001377538, abs=1e-9)
    assert response.fh_rho is None and response.fh_gamma is None


def test_service_cox_keeps_descriptive_log_rank_expected_counts() -> None:
    """The per-arm expected counts are the test-agnostic risk-set expectations (same numbers the
    log-rank branch reports for the same data), so the readout stays comparable across branches."""
    response = analyze_survival_results(_cox_request())
    assert len(response.arm_summaries) == 2
    assert response.observed_control == 21
    assert response.expected_control == pytest.approx(10.7495, abs=1e-3)
    assert response.observed_treatment == 9
    assert response.expected_treatment == pytest.approx(19.2505, abs=1e-3)
    # Kaplan-Meier curves render exactly as on the log-rank branch.
    assert len(response.treatment_curve) == 7
    assert response.additional_arm_curves == []


def test_service_cox_degenerate_raises() -> None:
    request = SurvivalResultsRequest(
        control_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[False, False]),
        treatment_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[False, False]),
        test_type="cox",
    )
    with pytest.raises(ValueError):
        analyze_survival_results(request)


def test_schema_rejects_cox_with_additional_arms() -> None:
    with pytest.raises(ValueError):
        SurvivalResultsRequest(
            control_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[True, True]),
            treatment_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[True, True]),
            additional_arms=[SurvivalArm(durations=[1.0, 2.0], events_observed=[True, True])],
            test_type="cox",
        )


# --- HTTP endpoint -------------------------------------------------------------------------------


def _cox_payload() -> dict:
    return {
        "control_arm": {"durations": PLACEBO_DURATIONS, "events_observed": PLACEBO_EVENTS},
        "treatment_arm": {"durations": MP6_DURATIONS, "events_observed": MP6_EVENTS},
        "test_type": "cox",
    }


def test_endpoint_cox_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/survival", json=_cox_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["test_type"] == "cox"
    assert body["hazard_ratio"] == pytest.approx(0.2076, abs=1e-4)
    assert body["hazard_ratio_ci_lower"] == pytest.approx(0.0925, abs=1e-4)
    assert body["hazard_ratio_ci_upper"] == pytest.approx(0.4659, abs=1e-4)
    assert body["chi_square"] == pytest.approx(14.5326, abs=1e-4)
    assert body["is_significant"] is True
    assert "hazard ratio" in body["interpretation"].lower()
    assert "two-sided p-value" in body["interpretation"].lower()


@pytest.mark.parametrize(("alpha", "level"), [
    (0.0646, "93.54"),
    (0.012345678901234567, "98.7654321098765433"),
    (0.001, "99.9"),
    (0.1, "90"),
])
def test_endpoint_cox_confidence_level_matches_requested_alpha(alpha: float, level: str) -> None:
    response = TestClient(create_app()).post("/api/v1/results/survival", json={**_cox_payload(), "alpha": alpha})
    assert response.status_code == 200
    assert f"({level}% CI " in response.json()["interpretation"]


@pytest.mark.parametrize("swap_arms", [False, True])
def test_endpoint_cox_unequal_risk_sets_have_finite_estimate(swap_arms: bool) -> None:
    # At the two event times the risk sets have sizes (200, 2) and (100, 1).
    # One event per arm gives score 1 - 2*HR/(100 + HR), with information 1/2 at HR=100.
    control = {
        "durations": [1] * 100 + [2] + [3] * 99,
        "events_observed": [False] * 100 + [True] + [False] * 99,
    }
    treatment = {"durations": [1, 3], "events_observed": [True, False]}
    if swap_arms:
        control, treatment = treatment, control
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": "cox", "control_arm": control, "treatment_arm": treatment,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["hazard_ratio"] == pytest.approx(0.01 if swap_arms else 100.0, rel=1e-10)
    assert body["log_hazard_ratio_se"] == pytest.approx(math.sqrt(2), abs=1e-6)
    assert body["p_value"] == pytest.approx(math.erfc(math.log(100) / 2), rel=1e-10)


@pytest.mark.parametrize("alpha,level,significant", [
    (0.0600475, "93.99525", False),
    (0.06004852, "93.995148", False),
    (0.0600495, "93.99505", True),
])
@pytest.mark.parametrize("swap_arms", [False, True])
def test_endpoint_cox_interval_near_one(alpha, level, significant, swap_arms) -> None:
    # Five tied events versus one. Swapping the arms moves the near-null limit
    # from the upper end to the lower end of the interval.
    control = {"durations": [1] * 5 + [2], "events_observed": [True] * 5 + [False]}
    treatment = {"durations": [1] + [2] * 5, "events_observed": [True] + [False] * 5}
    if swap_arms:
        control, treatment = treatment, control
    fit = cox_ph_treatment_effect(
        control["durations"], control["events_observed"],
        treatment["durations"], treatment["events_observed"], alpha=alpha,
    )
    assert fit is not None
    response = TestClient(create_app()).post(
        "/api/v1/results/survival",
        json={"test_type": "cox", "control_arm": control, "treatment_arm": treatment, "alpha": alpha},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_significant"] is significant
    assert body["hazard_ratio_ci_lower"] == fit["hr_ci_lower"]
    assert body["hazard_ratio_ci_upper"] == fit["hr_ci_upper"]
    assert body["hazard_ratio"] == fit["hazard_ratio"]
    beta = body["log_hazard_ratio"]
    margin = -NormalDist().inv_cdf(alpha / 2) * body["log_hazard_ratio_se"]
    interval = [math.exp(beta - margin), math.exp(beta + margin)]
    assert (interval[0] < 1 < interval[1]) is (not significant)
    assert interval == pytest.approx([body["hazard_ratio_ci_lower"], body["hazard_ratio_ci_upper"]], rel=1e-13)
    assert f"({level}% CI " in body["interpretation"]
    limits = body["interpretation"].split("% CI ")[1].split(")")[0].split(" – ")
    lower, upper = map(float, limits)
    assert lower != 1 and upper != 1
    assert (lower < 1 < upper) is (not significant)
    if significant:
        assert (lower > 1) is swap_arms


@pytest.mark.parametrize(("alpha", "expected_significant", "expected_upper"), [
    (0.0600485664658116, False, 1.0000000000000002),
    (0.06004856646581168, True, 0.9999999999999996),
])
def test_endpoint_cox_wald_threshold_is_invariant_to_arm_order(
    alpha: float, expected_significant: bool, expected_upper: float,
) -> None:
    # At time 1 the Efron risk weights before applying HR are 36-5j and 36-j, j=0..5.
    # Solving the score at 60 decimal digits gives p=0.06004856646581162946132.
    control = {"durations": [1] * 5 + [2], "events_observed": [True] * 5 + [False]}
    treatment = {"durations": [1] + [2] * 5, "events_observed": [True] + [False] * 5}
    client = TestClient(create_app())
    fits = []
    for first, second in [(control, treatment), (treatment, control)]:
        response = client.post("/api/v1/results/survival", json={
            "test_type": "cox", "control_arm": first, "treatment_arm": second, "alpha": alpha,
        })
        assert response.status_code == 200
        fits.append(response.json())
    forward, reverse = fits
    assert forward["p_value"] == reverse["p_value"]
    assert forward["p_value"] == pytest.approx(0.06004856646581163, rel=0, abs=3e-17)
    assert forward["is_significant"] is reverse["is_significant"] is expected_significant
    assert forward["chi_square_unrounded"] == reverse["chi_square_unrounded"]
    assert forward["log_hazard_ratio"] == -reverse["log_hazard_ratio"]
    assert forward["log_hazard_ratio_se"] == reverse["log_hazard_ratio_se"]
    upper = forward["hazard_ratio_ci_upper"]
    lower = reverse["hazard_ratio_ci_lower"]
    assert upper == pytest.approx(expected_upper, rel=0, abs=math.ulp(1.0))
    assert lower == pytest.approx(1 / expected_upper, rel=0, abs=math.ulp(1.0))
    assert upper != 1 and lower != 1
    assert (upper < 1) is (lower > 1) is expected_significant


@pytest.mark.parametrize("size,expected_hr", [(100, 1.0000255089), (1000, 1.0000002505008765)])
@pytest.mark.parametrize("swap_arms", [False, True])
def test_endpoint_cox_point_estimate_near_one(size: int, expected_hr: float, swap_arms: bool) -> None:
    # Two events per arm, at slightly different positions in nearly equal risk sets.
    censored = size - 2
    events = [True, True] + [False] * censored
    control = {"durations": [1, 4] + [5] * censored, "events_observed": events}
    treatment = {"durations": [2, 3] + [5] * censored, "events_observed": events}
    if swap_arms:
        control, treatment = treatment, control
        expected_hr = 1 / expected_hr
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": "cox", "control_arm": control, "treatment_arm": treatment,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["hazard_ratio"] == pytest.approx(expected_hr, abs=1e-9)
    assert body["log_hazard_ratio"] == pytest.approx(math.log(body["hazard_ratio"]), rel=0, abs=2e-16)
    shown = body["interpretation"].split("hazard ratio ")[1].split()[0]
    if swap_arms:
        assert 0.99995 < float(shown) < 1
    else:
        assert 1 < float(shown) < 1.00005


def test_endpoint_cox_displays_small_positive_lower_limit() -> None:
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": "cox", "alpha": 0.001,
        "control_arm": {"durations": [1] * 249 + [2], "events_observed": [True] * 249 + [False]},
        "treatment_arm": {"durations": [1] + [2] * 249, "events_observed": [True] + [False] * 249},
    })
    assert response.status_code == 200
    body = response.json()
    shown = body["interpretation"].split("% CI ")[1].split()[0]
    assert 0 < float(shown) < 0.00005
    assert float(shown) == pytest.approx(body["hazard_ratio_ci_lower"], rel=0.001)


def test_endpoint_cox_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/survival", json=_cox_payload(), headers={"Accept-Language": "ru"}
    )
    assert response.status_code == 200
    assert "Кокса" in response.json()["interpretation"]


def test_endpoint_cox_with_additional_arms_returns_422() -> None:
    client = TestClient(create_app())
    payload = _cox_payload()
    payload["additional_arms"] = [{"durations": [1.0, 2.0], "events_observed": [True, True]}]
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 422


def test_endpoint_cox_monotone_likelihood_returns_400() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"durations": [1.0, 2.0, 3.0], "events_observed": [True, True, True]},
        "treatment_arm": {
            "durations": [10.0, 11.0, 12.0],
            "events_observed": [False, False, False],
        },
        "test_type": "cox",
    }
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 400
