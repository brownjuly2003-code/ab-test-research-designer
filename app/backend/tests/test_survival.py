"""Tests for the survival analyzers (``stats/survival.py``) and their service / endpoint wiring.

Coverage: the Kaplan–Meier product-limit estimate and Greenwood standard errors, and the two-arm
log-rank (Mantel–Cox) chi-square / p-value, frozen against the canonical **Freireich et al. (1963)**
6-MP-vs-placebo leukemia dataset (published log-rank χ² ≈ 16.79, p ≈ 4.2e-5; the 6-MP Kaplan–Meier
survival estimates match Klein & Moeschberger). The frozen numbers were reproduced from-scratch and
cross-checked with ``scipy.stats.chi2.sf`` in ``scratchpad/verify_logrank_km.py`` (scipy is not a
runtime dependency, so the constants are pinned here to keep the suite stdlib-only and CI-safe). Also
covered: a tiny hand-computable example that pins the censoring / risk-set logic, the degenerate
all-censored guard (V = 0 → ``None`` → service ``ValueError`` → HTTP 400), the schema validation
(mismatched-length arrays / empty arms → 422), the observation cap, and the service + HTTP layer
(rounding, localization, per-arm survival curves in the 200 response).

The weighted k-sample generalization (``weighted_k_sample_log_rank_test``) is frozen against
``lifelines 0.30.3`` ``multivariate_logrank_test`` — cross-checked for the 2-arm G^ρ subfamily with
``statsmodels 0.14.6`` ``survdiff(weight_type="fh")`` — in
``scratchpad/verify_ksample_weighted_logrank.py`` (neither is a runtime dependency): 3-arm unweighted
χ² = 19.389263 (df 2), 2-arm FH(1,0) = 14.457151, FH(0,1) = 13.048449, 3-arm FH(1,0) = 16.701169.
The k = 2 unweighted case is pinned to agree with the legacy ``log_rank_test`` to 1e-12.
"""

import math
from decimal import Decimal
from itertools import permutations
from statistics import NormalDist

import pytest
from fastapi.testclient import TestClient

from app.backend.app.main import create_app
from app.backend.app.schemas.api import SurvivalArm, SurvivalResultsRequest
from app.backend.app.services.results_service import analyze_survival_results
from app.backend.app.stats.survival import (
    MAX_SURVIVAL_TOTAL,
    kaplan_meier_estimate,
    log_rank_test,
    weighted_k_sample_log_rank_test,
)

# --- Freireich et al. (1963) leukemia remission data (arm 1 = 6-MP treatment, arm 2 = placebo) ------
# 6-MP: an event flag of False is a censored observation (still in remission at last follow-up).
PLACEBO_DURATIONS = [1, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23]
PLACEBO_EVENTS = [True] * 21  # every placebo patient relapsed (no censoring)
MP6_RAW = [
    (6, True), (6, True), (6, True), (6, False), (7, True), (9, False), (10, True), (10, False),
    (11, False), (13, True), (16, True), (17, False), (19, False), (20, False), (22, True),
    (23, True), (25, False), (32, False), (32, False), (34, False), (35, False),
]
MP6_DURATIONS = [float(t) for t, _ in MP6_RAW]
MP6_EVENTS = [e for _, e in MP6_RAW]

# A hand-pinned third arm ("half-dose"): intermediate survival, some censoring. Used by the k-sample
# tests; the frozen chi-squares below come from lifelines' multivariate_logrank_test on these arms.
THIRD_RAW = [
    (2, True), (4, True), (5, False), (6, True), (7, True), (9, True), (11, False), (12, True),
    (14, True), (15, False), (18, True), (21, False), (24, True), (26, False), (30, False),
]
THIRD_DURATIONS = [float(t) for t, _ in THIRD_RAW]
THIRD_EVENTS = [e for _, e in THIRD_RAW]


# --- Kaplan–Meier estimator --------------------------------------------------------------------


def test_kaplan_meier_matches_klein_moeschberger_6mp_arm() -> None:
    points = kaplan_meier_estimate(MP6_DURATIONS, MP6_EVENTS)
    # One step point per distinct event time (censoring times do not create steps).
    times = [p["time"] for p in points]
    assert times == [6.0, 7.0, 10.0, 13.0, 16.0, 22.0, 23.0]
    survival = {p["time"]: p["survival"] for p in points}
    # Published 6-MP Kaplan–Meier survival (Klein & Moeschberger, "Survival Analysis").
    assert survival[6.0] == pytest.approx(0.857143, abs=1e-6)
    assert survival[7.0] == pytest.approx(0.806723, abs=1e-6)
    assert survival[10.0] == pytest.approx(0.752941, abs=1e-6)
    assert survival[13.0] == pytest.approx(0.690196, abs=1e-6)
    assert survival[16.0] == pytest.approx(0.627451, abs=1e-6)
    assert survival[22.0] == pytest.approx(0.537815, abs=1e-6)
    assert survival[23.0] == pytest.approx(0.448179, abs=1e-6)
    first = points[0]
    assert first["at_risk"] == 21
    assert first["n_events"] == 3
    # Greenwood standard error at t = 6 (matches the published value).
    assert first["std_error"] == pytest.approx(0.076360, abs=1e-6)
    assert first["ci_lower"] == pytest.approx(0.7075, abs=1e-3)
    assert first["ci_upper"] == pytest.approx(1.0, abs=1e-3)  # clamped to 1


def test_kaplan_meier_placebo_arm_has_no_censoring() -> None:
    points = kaplan_meier_estimate(PLACEBO_DURATIONS, PLACEBO_EVENTS)
    assert points[0]["at_risk"] == 21
    # Final placebo survival collapses toward 0 (everyone relapses); last step is the max time.
    assert points[-1]["time"] == 23.0
    assert points[-1]["survival"] == pytest.approx(0.0, abs=1e-9)


def test_kaplan_meier_confidence_limits_at_minimum_api_alpha() -> None:
    # Six events among twelve at risk give S=1/2 and Greenwood SE=sqrt(1/48).
    # Reference limits use scipy.special.ndtri(0.0005) for the lower normal tail.
    point, = kaplan_meier_estimate([1.0] * 6 + [2.0] * 6, [True] * 6 + [False] * 6, alpha=0.001)
    assert point["ci_lower"] == pytest.approx(0.025053376449373832, rel=0, abs=1e-15)
    assert point["ci_upper"] == pytest.approx(0.9749466235506261, rel=0, abs=1e-15)


def test_kaplan_meier_fully_censored_arm_has_no_steps() -> None:
    assert kaplan_meier_estimate([1.0, 2.0, 3.0], [False, False, False]) == []


def test_kaplan_meier_survival_hits_zero_collapses_ci() -> None:
    # Every at-risk subject has the event at the last time: S(t) = 0, Greenwood variance undefined.
    points = kaplan_meier_estimate([1.0, 2.0, 2.0], [True, True, True])
    last = points[-1]
    assert last["survival"] == pytest.approx(0.0, abs=1e-12)
    assert last["std_error"] == 0.0
    assert last["ci_lower"] == 0.0
    assert last["ci_upper"] == 0.0


def test_kaplan_meier_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        kaplan_meier_estimate([1.0, 2.0], [True])


def test_kaplan_meier_rejects_negative_durations() -> None:
    with pytest.raises(ValueError):
        kaplan_meier_estimate([-1.0, 2.0], [True, True])


# --- log-rank (Mantel–Cox) test ----------------------------------------------------------------


def test_log_rank_matches_freireich_published_chi_square() -> None:
    result = log_rank_test(MP6_DURATIONS, MP6_EVENTS, PLACEBO_DURATIONS, PLACEBO_EVENTS)
    assert result is not None
    # Frozen from scratchpad/verify_logrank_km.py, cross-checked with scipy.stats.chi2.sf(x, 1).
    assert result["chi_square"] == pytest.approx(16.7929409892, abs=1e-9)
    assert result["p_value"] == pytest.approx(4.168809e-05, abs=1e-9)
    assert result["observed1"] == 9
    assert result["expected1"] == pytest.approx(19.2505009480, abs=1e-9)
    assert result["observed2"] == 21
    assert result["expected2"] == pytest.approx(10.7494990520, abs=1e-9)
    assert result["variance"] == pytest.approx(6.2569605737, abs=1e-9)
    assert result["df"] == 1
    assert result["is_significant"] is True


def test_log_rank_is_symmetric_in_arm_order() -> None:
    forward = log_rank_test(MP6_DURATIONS, MP6_EVENTS, PLACEBO_DURATIONS, PLACEBO_EVENTS)
    reversed_ = log_rank_test(PLACEBO_DURATIONS, PLACEBO_EVENTS, MP6_DURATIONS, MP6_EVENTS)
    assert forward is not None and reversed_ is not None
    assert forward["chi_square"] == pytest.approx(reversed_["chi_square"], abs=1e-12)


def test_log_rank_small_hand_computable_example() -> None:
    # Arm1 [(1,event),(3,censored),(5,event)] vs arm2 [(2,event),(4,censored),(6,event)].
    result = log_rank_test([1.0, 3.0, 5.0], [True, False, True], [2.0, 4.0, 6.0], [True, False, True])
    assert result is not None
    assert result["observed1"] == 2
    assert result["expected1"] == pytest.approx(1.4, abs=1e-9)
    assert result["variance"] == pytest.approx(0.74, abs=1e-9)
    assert result["chi_square"] == pytest.approx(0.4864864865, abs=1e-9)
    assert result["p_value"] == pytest.approx(0.4854988026, abs=1e-7)
    assert result["is_significant"] is False


def test_log_rank_all_censored_returns_none() -> None:
    assert log_rank_test([1.0, 2.0], [False, False], [1.0, 2.0], [False, False]) is None


def test_two_arm_log_rank_agrees_in_both_orders_at_tied_events() -> None:
    a = ([1.0] * 2 + [2.0] * 5, [True] * 2 + [False] * 5)
    b = ([1.0] * 4 + [2.0], [True] * 4 + [False])
    statistics = []
    for first, second in [(a, b), (b, a)]:
        classic = log_rank_test(*first, *second)
        omnibus = weighted_k_sample_log_rank_test([first, second])
        assert classic is not None and omnibus is not None
        statistics.extend([classic["chi_square"], omnibus["chi_square"]])
    # Six pooled events: (O-E)^2 / V = (3/2)^2 / (35/44) = 99/35.
    assert statistics[0] == pytest.approx(99 / 35, abs=1e-15, rel=0)
    assert statistics == [statistics[0]] * 4


def test_log_rank_rejects_over_cap() -> None:
    big = [1.0] * (MAX_SURVIVAL_TOTAL + 1)
    with pytest.raises(ValueError):
        log_rank_test(big, [True] * len(big), [1.0, 2.0], [True, True])


# --- schema validation -------------------------------------------------------------------------


def test_survival_arm_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        SurvivalArm(durations=[1.0, 2.0, 3.0], events_observed=[True, False])


def test_survival_arm_rejects_negative_duration() -> None:
    with pytest.raises(ValueError):
        SurvivalArm(durations=[-1.0], events_observed=[True])


# --- service layer -----------------------------------------------------------------------------


def _freireich_request(alpha: float = 0.05) -> SurvivalResultsRequest:
    return SurvivalResultsRequest(
        control_arm=SurvivalArm(durations=PLACEBO_DURATIONS, events_observed=PLACEBO_EVENTS),
        treatment_arm=SurvivalArm(durations=MP6_DURATIONS, events_observed=MP6_EVENTS),
        alpha=alpha,
    )


def test_service_rounds_and_builds_curves() -> None:
    response = analyze_survival_results(_freireich_request())
    assert response.chi_square == 16.7929  # rounded to 4 dp
    assert response.degrees_of_freedom == 1
    assert response.p_value == pytest.approx(4.168809e-05, abs=1e-9)
    assert response.is_significant is True
    # Control here is placebo (all 21 relapse), treatment is 6-MP (9 relapse).
    assert response.observed_control == 21
    assert response.observed_treatment == 9
    assert response.n_control == 21
    assert response.n_treatment == 21
    # 6-MP treatment curve has one step per distinct event time.
    assert len(response.treatment_curve) == 7
    assert response.treatment_curve[0].survival == pytest.approx(0.857143, abs=1e-6)
    assert response.treatment_curve[0].at_risk == 21
    assert "χ²" in response.interpretation or "chi-square" in response.interpretation.lower()


def test_service_degenerate_all_censored_raises() -> None:
    request = SurvivalResultsRequest(
        control_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[False, False]),
        treatment_arm=SurvivalArm(durations=[1.0, 2.0], events_observed=[False, False]),
    )
    with pytest.raises(ValueError):
        analyze_survival_results(request)


# --- HTTP endpoint -----------------------------------------------------------------------------


def _freireich_payload() -> dict:
    return {
        "control_arm": {"durations": PLACEBO_DURATIONS, "events_observed": PLACEBO_EVENTS},
        "treatment_arm": {"durations": MP6_DURATIONS, "events_observed": MP6_EVENTS},
        "alpha": 0.05,
    }


@pytest.mark.parametrize(
    "method,three_arms",
    [("log_rank", False), ("log_rank", True), ("fleming_harrington", False), ("cox", False)],
)
def test_endpoint_survival_p_value_at_alpha(method, three_arms) -> None:
    def arm(events: int) -> dict:
        return {
            "durations": [1] * events + [2] * (6 - events),
            "events_observed": [True] * events + [False] * (6 - events),
        }

    payload = {
        "test_type": method,
        "control_arm": arm(5),
        "treatment_arm": arm(1),
        "additional_arms": [arm(3)] if three_arms else [],
    }
    client = TestClient(create_app())
    initial = client.post("/api/v1/results/survival", json=payload)
    assert initial.status_code == 200
    initial_body = initial.json()
    p = initial_body["p_value"]
    half = initial_body["chi_square_unrounded"] / 2
    reconstructed_p = math.exp(-half) if three_arms else math.erfc(math.sqrt(half))
    assert reconstructed_p == pytest.approx(p, abs=3e-16, rel=0)
    # Reuse the API's reported p as the threshold: equality and its two neighbors must be distinguishable.
    for alpha in (p, math.nextafter(p, 0), math.nextafter(p, 1)):
        response = client.post("/api/v1/results/survival", json={**payload, "alpha": alpha})
        assert response.status_code == 200
        body = response.json()
        assert body["p_value"] == p
        assert body["is_significant"] is (p < alpha)
        assert float(body["verdict"].split("alpha=")[1]) == alpha
        displayed = float(body["interpretation"].split("p-value ")[1].split(";")[0])
        assert (displayed < alpha) == (p < alpha)
        assert (displayed == alpha) == (p == alpha)


@pytest.mark.parametrize("arm_size", [450, 500], ids=["representable-tail", "underflow"])
def test_endpoint_reports_small_positive_log_rank_tail(arm_size: int) -> None:
    censored = {"durations": [2] * arm_size, "events_observed": [False] * arm_size}
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "control_arm": {"durations": [1] * arm_size, "events_observed": [True] * arm_size},
        "treatment_arm": censored,
        "additional_arms": [censored],
        "alpha": 0.001,
    })
    assert response.status_code == 200
    body = response.json()
    # One tied event time, all events in one of three equal arms: χ² = 3n − 1.
    # With two degrees of freedom its upper tail is exactly exp(−χ²/2).
    statistic = 3 * arm_size - 1
    reference = (-Decimal(statistic) / 2).exp()
    assert body["chi_square_unrounded"] == pytest.approx(statistic, abs=1e-10, rel=0)
    assert body["degrees_of_freedom"] == 2
    assert body["is_significant"] is True
    displayed = body["interpretation"].split("p-value ")[1].split(";")[0]
    if float(reference) == 0:
        assert body["p_value"] == 0
        assert displayed == "< 0.001"
    else:
        assert body["p_value"] == pytest.approx(float(reference), abs=0, rel=1e-12)
        assert float(displayed) == pytest.approx(float(reference), abs=0, rel=5e-6)


def test_endpoint_survival_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/survival", json=_freireich_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["chi_square"] == 16.7929
    assert body["degrees_of_freedom"] == 1
    assert body["is_significant"] is True
    assert body["observed_treatment"] == 9
    assert len(body["treatment_curve"]) == 7
    assert body["treatment_curve"][0]["at_risk"] == 21
    assert body["treatment_curve"][0]["survival"] == pytest.approx(0.857143, abs=1e-6)
    assert body["control_curve"][0]["survival"] == pytest.approx(0.904762, abs=1e-6)


def test_endpoint_fleming_harrington_arm_swap_at_five_percent() -> None:
    censored = {"durations": [3] * 5, "events_observed": [False] * 5}
    mixed = {"durations": [1, 1, 1, 2, 3, 3, 3], "events_observed": [True] * 4 + [False] * 3}
    rho = 0.4049776013219173
    weight = 0.75**rho
    # The two risk sets are (5, 7) with three events and (5, 4) with one event.
    statistic = (5 / 4 + weight * 5 / 9) ** 2 / (105 / 176 + weight**2 * 20 / 81)
    expected_p = math.erfc(math.sqrt(statistic / 2))
    assert expected_p > 0.05
    p_values = []
    client = TestClient(create_app())
    for control, treatment in [(censored, mixed), (mixed, censored)]:
        response = client.post("/api/v1/results/survival", json={
            "control_arm": control, "treatment_arm": treatment,
            "test_type": "fleming_harrington", "fh_rho": rho, "alpha": 0.05,
        })
        assert response.status_code == 200
        body = response.json()
        assert body["is_significant"] is False
        assert body["p_value"] == pytest.approx(expected_p, rel=0, abs=1e-16)
        p_values.append(body["p_value"])
    assert p_values[0] == p_values[1]


@pytest.mark.parametrize("rho,expected_p", [
    (0.3300616723050463, 0.049999999999999414),
    (0.3300616723051, 0.050000000000000462),
])
def test_three_arm_fleming_harrington_order_at_five_percent(rho: float, expected_p: float) -> None:
    def arm(size: int, early: int, late: int) -> dict:
        censored = size - early - late
        return {
            "durations": [1] * early + [2] * late + [3] * censored,
            "events_observed": [True] * (early + late) + [False] * censored,
        }

    # Risk sets (2,400,400) and (1,340,340), with weights 1 and (681/802)^rho.
    # The references use the 2x2 covariance inverse and exp(-chi_square/2) at 60-digit precision.
    arms = [arm(2, 1, 0), arm(400, 60, 73), arm(400, 60, 40)]
    client = TestClient(create_app())
    statistics = set()
    for control, treatment, extra in permutations(arms):
        response = client.post("/api/v1/results/survival", json={
            "control_arm": control, "treatment_arm": treatment, "additional_arms": [extra],
            "test_type": "fleming_harrington", "fh_rho": rho, "alpha": 0.05,
        })
        assert response.status_code == 200
        body = response.json()
        assert body["is_significant"] is (expected_p < 0.05)
        assert body["p_value"] == pytest.approx(expected_p, rel=0, abs=2e-16)
        assert [row["observed"] for row in body["arm_summaries"]] == [
            sum(group["events_observed"]) for group in (control, treatment, extra)
        ]
        statistics.add((body["chi_square_unrounded"], body["p_value"]))
    assert len(statistics) == 1


@pytest.mark.parametrize("rho", [2.87719398935, 2.87719399])
def test_four_arm_fleming_harrington_at_five_percent(rho: float) -> None:
    censored = {"durations": [3, 3], "events_observed": [False, False]}
    observed = {"durations": [1, 2, 2], "events_observed": [True, True, True]}
    # The three identical censored arms have zero contrasts with one another.
    # Against their pooled six subjects the event arm has risk sets of 3 and 2.
    weight = (8 / 9) ** rho
    statistic = (2 / 3 + weight * 3 / 2) ** 2 / (2 / 9 + weight**2 * 9 / 28)
    half = statistic / 2
    # Exact three-degree chi-square tail, independent of the gamma implementation.
    expected_p = math.erfc(math.sqrt(half)) + 2 * math.sqrt(half / math.pi) * math.exp(-half)

    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "control_arm": censored, "treatment_arm": observed, "additional_arms": [censored, censored],
        "test_type": "fleming_harrington", "fh_rho": rho, "alpha": 0.05,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["degrees_of_freedom"] == 3
    assert body["is_significant"] is (expected_p < 0.05)
    assert body["p_value"] == pytest.approx(expected_p, rel=0, abs=3e-16)
    assert body["chi_square"] == 7.8147
    reported_half = body["chi_square_unrounded"] / 2
    reported_p = (
        math.erfc(math.sqrt(reported_half))
        + 2 * math.sqrt(reported_half / math.pi) * math.exp(-reported_half)
    )
    assert reported_p == pytest.approx(body["p_value"], rel=0, abs=3e-16)
    assert (reported_p < 0.05) is body["is_significant"]


@pytest.mark.parametrize("rho,gamma", [(2.87719399, 0.0), (0.0, 0.123456789)])
def test_endpoint_reproduces_fleming_harrington_from_displayed_weights(rho: float, gamma: float) -> None:
    censored = {"durations": [3, 3], "events_observed": [False, False]}
    payload = {
        "control_arm": censored,
        "treatment_arm": {"durations": [1, 2, 2], "events_observed": [True, True, True]},
        "additional_arms": [censored, censored],
        "test_type": "fleming_harrington", "fh_rho": rho, "fh_gamma": gamma, "alpha": 0.05,
    }
    client = TestClient(create_app())
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 200
    original = response.json()
    weights = original["interpretation"].split("G(", 1)[1].split(")", 1)[0]
    displayed_rho, displayed_gamma = map(float, weights.split(","))

    replay = client.post("/api/v1/results/survival", json={
        **payload, "fh_rho": displayed_rho, "fh_gamma": displayed_gamma,
    })
    assert replay.status_code == 200
    repeated = replay.json()
    assert repeated["is_significant"] is original["is_significant"]
    assert repeated["p_value"] == original["p_value"]
    assert (displayed_rho, displayed_gamma) == (original["fh_rho"], original["fh_gamma"]) == (rho, gamma)


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
def test_endpoint_expected_events_close_to_observed(method: str) -> None:
    # One pooled event at each time. Risk sets are (100, 101), then (100, 99).
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method,
        "control_arm": {"durations": [2] + [3] * 99, "events_observed": [True] + [False] * 99},
        "treatment_arm": {"durations": [1, 1] + [3] * 99, "events_observed": [True] + [False] * 100},
    })
    assert response.status_code == 200
    body = response.json()
    expected = [body["expected_control"], body["expected_treatment"]]
    assert expected == pytest.approx([1 + 1 / 39999, 1 - 1 / 39999], abs=1e-15, rel=0)
    assert [arm["expected"] for arm in body["arm_summaries"]] == expected
    if method == "log_rank":
        text = body["interpretation"]
        assert float(text.split("observed vs ")[1].split()[0]) > 1
        assert float(text.split("treatment: 1 vs ")[1].split()[0]) < 1


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
def test_endpoint_expected_events_equal_observed_after_ten_event_times(method: str) -> None:
    # One event per time, with the control share always 1/10 and the treatment share 9/10.
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method, "fh_rho": 0, "fh_gamma": 0,
        "control_arm": {"durations": list(range(10)), "events_observed": [True] + [False] * 9},
        "treatment_arm": {
            "durations": [t for t in range(10) for _ in range(9)],
            "events_observed": [t > 0 and i == 0 for t in range(10) for i in range(9)],
        },
    })
    assert response.status_code == 200
    body = response.json()
    assert body["expected_control"] == body["observed_control"] == 1
    assert body["expected_treatment"] == body["observed_treatment"] == 9
    assert body["chi_square"] == 0
    assert body["p_value"] == 1
    if method == "cox":
        assert body["hazard_ratio"] == 1
    if method == "log_rank":
        assert "1 events observed vs 1.0000 expected" in body["interpretation"]
        assert "treatment: 9 vs 9.0000 " in body["interpretation"]


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
@pytest.mark.parametrize("reverse", [False, True])
def test_endpoint_preserves_near_zero_survival_statistics(method: str, reverse: bool) -> None:
    control = {"durations": [2] + [3] * 99, "events_observed": [True] + [False] * 99}
    treatment = {"durations": [1, 1] + [3] * 99, "events_observed": [True] + [False] * 100}
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method, "control_arm": treatment if reverse else control,
        "treatment_arm": control if reverse else treatment,
    })
    assert response.status_code == 200
    body = response.json()
    if method == "cox":
        # One treated event and one control event. At the fit the two treated risk shares sum to one.
        hr = 100 / math.sqrt(101 * 99)
        shares = [n * hr / (100 + n * hr) for n in (101, 99)]
        z = math.log(hr) * math.sqrt(sum(p * (1 - p) for p in shares))
        expected = z * z
        displayed = float(body["interpretation"].split("Wald z ")[1].split(",")[0])
        assert displayed == pytest.approx(-z if reverse else z, rel=0.001, abs=0)
    else:
        # Control risk shares at the two events. FH(1, 0) uses pooled survival just before each event.
        a, b = 100 / 201, 100 / 199
        weight = 200 / 201 if method == "fleming_harrington" else 1.0
        expected = (-a + weight * (1 - b)) ** 2 / (a * (1 - a) + weight**2 * b * (1 - b))
        displayed = float(body["interpretation"].split("chi-square ")[1].split()[0])
        assert displayed == pytest.approx(expected, rel=0.001, abs=0)
    assert body["chi_square"] == pytest.approx(expected, rel=1e-8, abs=0)
    assert body["p_value"] == pytest.approx(math.erfc(math.sqrt(expected / 2)), abs=1e-12, rel=0)


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
def test_endpoint_small_survival_statistic_agrees_with_its_p_value(method: str) -> None:
    # One tied event per arm among 90 controls and 91 treated subjects.
    def arm(size: int) -> dict:
        return {"durations": [1] + [2] * (size - 1), "events_observed": [True] + [False] * (size - 1)}

    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method, "control_arm": arm(90), "treatment_arm": arm(91),
    })
    assert response.status_code == 200
    body = response.json()
    if method == "cox":
        # Efron's two treatment risk shares sum to one at the fit.
        hr = math.sqrt(90 * 89.5 / (91 * 90.5))
        shares = [b * hr / (a + b * hr) for a, b in [(90, 91), (89.5, 90.5)]]
        z = math.log(hr) * math.sqrt(sum(p * (1 - p) for p in shares))
        expected = z**2
        shown = float(body["interpretation"].split("Wald z ")[1].split(",")[0])
        assert shown == pytest.approx(z, rel=5e-4)
    else:
        # Hypergeometric variance for the two events. The first FH(1, 0) weight is one.
        variance = 2 * (90 / 181) * (91 / 181) * (179 / 180)
        expected = (1 / 181) ** 2 / variance
        shown = float(body["interpretation"].split("chi-square ")[1].split()[0])
        assert shown == pytest.approx(expected, rel=5e-4)
    assert body["chi_square"] == pytest.approx(expected, rel=1e-10, abs=0)
    assert math.erfc(math.sqrt(body["chi_square"] / 2)) == pytest.approx(body["p_value"], abs=1e-14, rel=0)


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
def test_endpoint_kaplan_meier_estimates_preserve_product_limit_precision(method: str) -> None:
    def arm(first_events: int, first_censored: int, later_events: int, last_censored: int) -> dict:
        return {
            "durations": [0] * (first_events + first_censored) + [1] * later_events + [2] * last_censored,
            "events_observed": (
                [True] * first_events + [False] * first_censored + [True] * later_events + [False] * last_censored
            ),
        }

    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method,
        "control_arm": arm(4, 1, 2, 44),
        "treatment_arm": arm(1, 2, 1, 13),
    })
    assert response.status_code == 200
    body = response.json()
    # Exact product limits at t=1: (47/51)(44/46) and (16/17)(13/14).
    for key, expected in [("control_curve", 1034 / 1173), ("treatment_curve", 104 / 119)]:
        point = body[key][1]
        assert point["time"] == 1
        assert point["survival"] == pytest.approx(expected, rel=0, abs=2e-16)


def test_endpoint_kaplan_meier_reaches_half_at_the_correct_event() -> None:
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "control_arm": {"durations": list(range(1, 25)), "events_observed": [True] * 24},
        "treatment_arm": {
            "durations": [1] * 15 + [2] * 11 + [3] * 13,
            "events_observed": [True] * 3 + [False] * 12 + [True] * 11 + [False] * 13,
        },
    })
    assert response.status_code == 200
    body = response.json()
    curves = [body["control_curve"], body["treatment_curve"]]
    # Control reaches 12/24 at day 12. With censoring, (36/39)(13/24) = 1/2 at day 2.
    assert [next((p["time"] for p in curve if p["survival"] <= 0.5), None) for curve in curves] == [12, 2]
    assert [p["survival"] for p in curves[0]] == [(24 - day) / 24 for day in range(1, 25)]
    assert [p["survival"] for p in curves[1]] == [36 / 39, 0.5]


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington", "cox"])
def test_endpoint_kaplan_meier_confidence_limits_near_zero_and_one(method: str) -> None:
    def arm(events: int) -> dict:
        return {
            "durations": [1] * events + [2] * (10 - events),
            "events_observed": [True] * events + [False] * (10 - events),
        }

    client = TestClient(create_app())
    payload = {"test_type": method, "control_arm": arm(7), "treatment_arm": arm(3)}
    # With a single event time both Greenwood SEs are sqrt(0.3 * 0.7 / 10).
    # At this alpha, 0.3 - z * SE is positive but smaller than half of 10^-6.
    alpha = 0.03843399
    response = client.post("/api/v1/results/survival", json={**payload, "alpha": alpha})
    assert response.status_code == 200
    body = response.json()
    assert body["control_curve"][0]["ci_lower"] == pytest.approx(9.25197196e-8, abs=2e-15, rel=0)
    assert body["treatment_curve"][0]["ci_upper"] == pytest.approx(0.9999999074802803, abs=2e-15, rel=0)
    critical_value = -NormalDist().inv_cdf(alpha / 2)
    for point in (body["control_curve"][0], body["treatment_curve"][0]):
        margin = critical_value * point["std_error"]
        lower = max(0.0, point["survival"] - margin)
        upper = min(1.0, point["survival"] + margin)
        assert [lower, upper] == pytest.approx([point["ci_lower"], point["ci_upper"]], abs=2e-15, rel=0)
        assert point["std_error"] == pytest.approx(math.sqrt(0.3 * 0.7 / 10), abs=1e-16, rel=0)

    response = client.post("/api/v1/results/survival", json={**payload, "alpha": 0.01})
    assert response.status_code == 200
    body = response.json()
    assert body["control_curve"][0]["ci_lower"] == 0
    assert body["treatment_curve"][0]["ci_upper"] == 1


def test_endpoint_survival_all_censored_returns_400() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"durations": [1, 2], "events_observed": [False, False]},
        "treatment_arm": {"durations": [1, 2], "events_observed": [False, False]},
        "additional_arms": [{"durations": [1, 2], "events_observed": [False, False]}],
    }
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 400
    assert "no events occurred in any arm" in response.json()["detail"]


@pytest.mark.parametrize("last_follow_up", [0, 3], ids=["before-events", "after-events"])
def test_endpoint_survival_arm_without_events(last_follow_up: int) -> None:
    payload = {
        "control_arm": {"durations": [1, 3], "events_observed": [True, False]},
        "treatment_arm": {"durations": [2, 3], "events_observed": [True, False]},
        "additional_arms": [{"durations": [last_follow_up], "events_observed": [False]}],
    }
    response = TestClient(create_app()).post("/api/v1/results/survival", json=payload)
    body = response.json()
    if last_follow_up == 0:
        assert response.status_code == 400
        assert body["error_code"] == "bad_request"
        assert "insufficient information to compare all arms" in body["detail"]
    else:
        assert response.status_code == 200
        assert body["degrees_of_freedom"] == 2
        assert body["arm_summaries"][2]["observed"] == 0
        assert body["arm_summaries"][2]["expected"] == pytest.approx(0.45)


def test_endpoint_survival_mismatched_lengths_returns_422() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"durations": [1, 2, 3], "events_observed": [True, False]},
        "treatment_arm": {"durations": [1, 2], "events_observed": [True, False]},
    }
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 422


def test_endpoint_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    payload = _freireich_payload()
    english = client.post("/api/v1/results/survival", json=payload)
    russian = client.post("/api/v1/results/survival", json=payload, headers={"Accept-Language": "ru"})
    assert english.status_code == 200 and russian.status_code == 200
    assert english.json()["verdict"] != russian.json()["verdict"]
    assert "alpha=0.050" in english.json()["verdict"]


# --- weighted k-sample log-rank (frozen against lifelines / statsmodels, see module docstring) ----

TWO_ARMS = [(MP6_DURATIONS, MP6_EVENTS), (PLACEBO_DURATIONS, PLACEBO_EVENTS)]
THREE_ARMS = [*TWO_ARMS, (THIRD_DURATIONS, THIRD_EVENTS)]


def test_k_sample_two_arm_unweighted_reduces_to_legacy_log_rank() -> None:
    generalized = weighted_k_sample_log_rank_test(TWO_ARMS)
    legacy = log_rank_test(MP6_DURATIONS, MP6_EVENTS, PLACEBO_DURATIONS, PLACEBO_EVENTS)
    assert generalized is not None and legacy is not None
    assert generalized["chi_square"] == pytest.approx(legacy["chi_square"], abs=1e-12)
    assert generalized["df"] == 1
    assert generalized["observed_by_arm"] == [legacy["observed1"], legacy["observed2"]]
    assert generalized["expected_by_arm"][0] == pytest.approx(legacy["expected1"], abs=1e-12)


def test_k_sample_three_arm_matches_lifelines_reference() -> None:
    result = weighted_k_sample_log_rank_test(THREE_ARMS)
    assert result is not None
    assert result["chi_square"] == pytest.approx(19.389263, abs=1e-5)
    assert result["df"] == 2
    assert result["p_value"] == pytest.approx(0.00006161, abs=1e-7)
    assert result["n_by_arm"] == [21, 21, 15]


def test_k_sample_is_invariant_to_arm_order() -> None:
    forward = weighted_k_sample_log_rank_test(THREE_ARMS)
    shuffled = weighted_k_sample_log_rank_test([THREE_ARMS[2], THREE_ARMS[0], THREE_ARMS[1]])
    assert forward is not None and shuffled is not None
    assert forward["chi_square"] == pytest.approx(shuffled["chi_square"], abs=1e-9)


def test_equal_risk_sets_are_invariant_to_arm_and_subject_order() -> None:
    # Only time 2 has positive weight. Each arm has six at risk, with 4, 0, 1 and 1 events.
    arms = [
        ([1.0] * 4 + [2.0] * 4 + [3.0] * 2,
         [True] * early + [False] * (4 - early) + [True] * late + [False] * (6 - late))
        for early, late in [(1, 4), (3, 0), (4, 1), (1, 1)]
    ]
    statistics = set()
    for order in permutations(arms):
        first, *rest = order
        result = weighted_k_sample_log_rank_test([(first[0][::-1], first[1][::-1]), *rest], rho=0.3, gamma=0.2)
        assert result is not None
        assert result["chi_square"] == pytest.approx(23 / 3, rel=1e-15)
        statistics.add(result["chi_square"])
    assert len(statistics) == 1


def test_fleming_harrington_early_weights_match_reference() -> None:
    # FH(1, 0) = the classic G^rho early-difference test; frozen against lifelines AND statsmodels.
    result = weighted_k_sample_log_rank_test(TWO_ARMS, rho=1.0, gamma=0.0)
    assert result is not None
    assert result["chi_square"] == pytest.approx(14.457151, abs=1e-5)
    assert result["df"] == 1
    assert result["rho"] == 1.0 and result["gamma"] == 0.0


def test_fleming_harrington_late_weights_match_reference() -> None:
    result = weighted_k_sample_log_rank_test(TWO_ARMS, rho=0.0, gamma=1.0)
    assert result is not None
    assert result["chi_square"] == pytest.approx(13.048449, abs=1e-5)


def test_fleming_harrington_three_arm_matches_reference() -> None:
    result = weighted_k_sample_log_rank_test(THREE_ARMS, rho=1.0, gamma=0.0)
    assert result is not None
    assert result["chi_square"] == pytest.approx(16.701169, abs=1e-5)
    assert result["df"] == 2


def test_fleming_harrington_zero_exponents_equal_unweighted() -> None:
    weighted = weighted_k_sample_log_rank_test(THREE_ARMS, rho=0.0, gamma=0.0)
    unweighted = weighted_k_sample_log_rank_test(THREE_ARMS)
    assert weighted is not None and unweighted is not None
    assert weighted["chi_square"] == pytest.approx(unweighted["chi_square"], abs=1e-12)


def test_k_sample_all_censored_returns_none() -> None:
    arms = [([1.0, 2.0], [False, False]), ([1.5, 2.5], [False, False])]
    assert weighted_k_sample_log_rank_test(arms) is None


def test_k_sample_rejects_fewer_than_two_arms() -> None:
    with pytest.raises(ValueError, match="at least two arms"):
        weighted_k_sample_log_rank_test([(MP6_DURATIONS, MP6_EVENTS)])


def test_k_sample_rejects_negative_exponents() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        weighted_k_sample_log_rank_test(TWO_ARMS, rho=-1.0)


def test_k_sample_rejects_over_cap() -> None:
    half = MAX_SURVIVAL_TOTAL // 2 + 1
    arms = [([1.0] * half, [True] * half), ([1.0] * half, [True] * half)]
    with pytest.raises(ValueError, match="cap"):
        weighted_k_sample_log_rank_test(arms)


# --- k-sample / weighted service + endpoint ------------------------------------------------------


def _three_arm_payload() -> dict:
    return {
        "control_arm": {"durations": MP6_DURATIONS, "events_observed": MP6_EVENTS},
        "treatment_arm": {"durations": PLACEBO_DURATIONS, "events_observed": PLACEBO_EVENTS},
        "additional_arms": [
            {"durations": THIRD_DURATIONS, "events_observed": THIRD_EVENTS},
        ],
        "alpha": 0.05,
    }


def test_service_legacy_two_arm_payload_unchanged() -> None:
    """A pre-T3 request (no new fields) keeps its exact response: same χ², same detailed
    interpretation, log_rank echoed as the default test_type, no FH exponents."""
    response = analyze_survival_results(_freireich_request())
    assert response.chi_square == 16.7929
    assert response.test_type == "log_rank"
    assert response.fh_rho is None and response.fh_gamma is None
    assert len(response.arm_summaries) == 2
    assert response.arm_summaries[0].observed == response.observed_control
    assert response.additional_arm_curves == []


def test_endpoint_three_arm_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/survival", json=_three_arm_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["chi_square"] == pytest.approx(19.3893, abs=1e-4)
    assert body["degrees_of_freedom"] == 2
    assert body["p_value"] == pytest.approx(0.000062, abs=1e-6)
    assert body["is_significant"] is True
    assert body["test_type"] == "log_rank"
    assert [summary["n"] for summary in body["arm_summaries"]] == [21, 21, 15]
    assert len(body["additional_arm_curves"]) == 1
    assert len(body["additional_arm_curves"][0]) > 0
    # The k-sample interpretation names the test and the number of arms.
    assert "3" in body["interpretation"]


def test_endpoint_fleming_harrington_round_trip() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"durations": MP6_DURATIONS, "events_observed": MP6_EVENTS},
        "treatment_arm": {"durations": PLACEBO_DURATIONS, "events_observed": PLACEBO_EVENTS},
        "test_type": "fleming_harrington",
        "fh_rho": 1.0,
        "fh_gamma": 0.0,
    }
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["chi_square"] == pytest.approx(14.4572, abs=1e-4)
    assert body["degrees_of_freedom"] == 1
    assert body["test_type"] == "fleming_harrington"
    assert body["fh_rho"] == 1.0 and body["fh_gamma"] == 0.0
    assert "Fleming" in body["interpretation"]
    assert "G(1, 0)" in body["interpretation"]


@pytest.mark.parametrize("short_index", [0, 1, 2])
@pytest.mark.parametrize("short_end", [1, 2], ids=["zero-weight-only", "positive-weight-overlap"])
def test_endpoint_late_weights_with_short_follow_up(short_index: int, short_end: int) -> None:
    long_arm = {"durations": [3] * 25 + [4] + [5] * 24, "events_observed": [True] * 26 + [False] * 24}
    short_arm = {"durations": [1] + [short_end] * 50, "events_observed": [True] * 2 + [False] * 49}
    arms = [long_arm, long_arm]
    arms.insert(short_index, short_arm)
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": "fleming_harrington", "fh_rho": 0, "fh_gamma": 4,
        "control_arm": arms[0], "treatment_arm": arms[1], "additional_arms": arms[2:],
    })
    if short_end == 1:
        # The short arm contributes only at the first event time, whose weight is zero.
        assert response.status_code == 400
        return

    # At time 2 each arm has 50 at risk and the short arm has the sole event.
    # Its nonzero weight cancels in (1 - 1/3)^2 / ((1/3)(2/3)) = 2.
    # The two identical long arms have zero contrast throughout.
    assert response.status_code == 200
    body = response.json()
    assert body["degrees_of_freedom"] == 2
    assert body["chi_square"] == 2
    assert body["p_value"] == pytest.approx(math.exp(-1), rel=1e-10)
    assert body["arm_summaries"][short_index]["observed"] == 2


@pytest.mark.parametrize("method", ["log_rank", "fleming_harrington"])
def test_endpoint_interprets_crossing_survival_curves(method: str) -> None:
    response = TestClient(create_app()).post("/api/v1/results/survival", json={
        "test_type": method,
        "control_arm": {"durations": [1] * 5 + [3] * 5, "events_observed": [True] * 5 + [False] * 5},
        "treatment_arm": {"durations": [2] * 10, "events_observed": [True] * 10},
    })
    assert response.status_code == 200
    body = response.json()
    # Control has fewer events than expected, yet reaches its median before treatment.
    assert body["observed_control"] == 5
    assert body["expected_control"] == pytest.approx(35 / 6)
    assert [(p["time"], p["survival"]) for p in body["control_curve"]] == [(1, 0.5)]
    assert [(p["time"], p["survival"]) for p in body["treatment_curve"]] == [(2, 0)]
    interpretation = body["interpretation"]
    assert "surviving longer" not in interpretation
    assert "Kaplan–Meier" in interpretation
    if method == "fleming_harrington":
        assert "unweighted" in interpretation


def test_endpoint_fleming_harrington_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    payload = {
        "control_arm": {"durations": MP6_DURATIONS, "events_observed": MP6_EVENTS},
        "treatment_arm": {"durations": PLACEBO_DURATIONS, "events_observed": PLACEBO_EVENTS},
        "test_type": "fleming_harrington",
    }
    response = client.post(
        "/api/v1/results/survival", json=payload, headers={"Accept-Language": "ru"}
    )
    assert response.status_code == 200
    assert "Флеминга" in response.json()["interpretation"]


def test_endpoint_rejects_too_many_additional_arms() -> None:
    client = TestClient(create_app())
    payload = _three_arm_payload()
    payload["additional_arms"] = [
        {"durations": [1.0, 2.0], "events_observed": [True, True]} for _ in range(9)
    ]
    response = client.post("/api/v1/results/survival", json=payload)
    assert response.status_code == 422
