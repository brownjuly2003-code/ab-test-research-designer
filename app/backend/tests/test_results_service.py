import math
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.main import create_app
from app.backend.app.schemas.api._results import ResultsLineageDisclosure


def _project_payload(name: str) -> dict:
    return {
        "project": {
            "project_name": name,
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "We want to test a simplified checkout flow.",
        },
        "hypothesis": {
            "change_description": "Reduce checkout from 4 steps to 2",
            "target_audience": "new users on web",
            "business_problem": "checkout abandonment is high",
            "hypothesis_statement": "If we simplify checkout, conversion will increase.",
            "what_to_validate": "impact on conversion",
            "desired_result": "statistically meaningful uplift",
        },
        "setup": {
            "experiment_type": "ab",
            "randomization_unit": "user",
            "traffic_split": [50, 50],
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "variants_count": 2,
            "inclusion_criteria": "new users only",
            "exclusion_criteria": "internal staff",
        },
        "metrics": {
            "primary_metric_name": "purchase_conversion",
            "metric_type": "binary",
            "baseline_value": 0.042,
            "expected_uplift_pct": 8,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": None,
            "secondary_metrics": ["add_to_cart_rate"],
            "guardrail_metrics": [],
        },
        "constraints": {
            "seasonality_present": True,
            "active_campaigns_present": False,
            "returning_users_present": True,
            "interference_risk": "medium",
            "technical_constraints": "legacy event logging",
            "legal_or_ethics_constraints": "none",
            "known_risks": "tracking quality",
            "deadline_pressure": "medium",
            "long_test_possible": True,
        },
        "additional_context": {
            "llm_context": "",
        },
    }


def test_results_endpoint_binary_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": 1750,
                "control_users": 50000,
                "treatment_conversions": 2000,
                "treatment_users": 50000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is True
    assert payload["p_value"] < 0.05
    assert payload["observed_effect"] == pytest.approx(0.5, abs=0.01)
    assert payload["lineage"] == {
        "status": "partial",
        "origin": "legacy_results",
        "is_verifiable_evidence": False,
        "available_references": [],
        "missing_references": ["protocol", "metric", "query", "source", "runner"],
    }


@pytest.mark.parametrize(
    "override",
    [
        {"available_references": ("runner",)},
        {"missing_references": ("protocol", "metric", "query", "source")},
    ],
)
def test_legacy_results_lineage_rejects_claims_beyond_available_provenance(
    override: dict[str, tuple[str, ...]],
) -> None:
    with pytest.raises(ValueError):
        ResultsLineageDisclosure(**override)


def test_results_endpoint_binary_interpretation_reflects_custom_alpha() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": 1750,
                "control_users": 50000,
                "treatment_conversions": 2000,
                "treatment_users": 50000,
                "alpha": 0.01,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ci_level"] == pytest.approx(0.99)
    assert "99.0% CI" in payload["interpretation"]
    assert "95.0% CI" not in payload["interpretation"]


_EVENT_ARM = {"durations": [1], "events_observed": [True]}
_CENSORED_ARM = {"durations": [2], "events_observed": [False]}


@pytest.mark.parametrize(
    "endpoint,payload,expected_p",
    [
        # Both categorical statistics have 2 df: Pearson's X² = 20 and G = 40 log(2).
        ("categorical", {"test_type": "chi_square", "table": [[0, 5, 10], [10, 5, 0]]}, math.exp(-10)),
        ("categorical", {"test_type": "g_test", "table": [[0, 5, 10], [10, 5, 0]]}, 2**-20),
        # Welch's F(2, 4) = 18/7 has upper-tail probability (7/16)².
        ("omnibus", {"test_type": "welch_anova", "groups": [[1, 2, 3], [2, 3, 4], [3, 4, 5]]}, (7 / 16) ** 2),
        # A single event across two or three equal risk sets gives χ² = 1 or 2 respectively.
        ("survival", {"control_arm": _EVENT_ARM, "treatment_arm": _CENSORED_ARM}, math.erfc(math.sqrt(0.5))),
        ("survival", {"test_type": "fleming_harrington", "control_arm": _EVENT_ARM, "treatment_arm": _CENSORED_ARM,
                      "additional_arms": [_CENSORED_ARM]}, math.exp(-1)),
    ],
)
def test_results_endpoint_localizes_upper_tail_p_value(endpoint, payload, expected_p) -> None:
    client = TestClient(create_app())
    for language, tail in {
        "en": "upper-tail", "ru": "правому хвосту", "de": "rechtsseitig",
        "es": "cola derecha", "fr": "queue droite", "zh": "右尾", "ar": "الذيل الأيمن",
    }.items():
        response = client.post(f"/api/v1/results/{endpoint}", json=payload, headers={"Accept-Language": language})
        assert response.status_code == 200
        result = response.json()
        assert result["p_value"] == pytest.approx(expected_p, rel=1e-8)
        assert tail in result["interpretation"].casefold(), language


def test_results_endpoint_localizes_verdict_via_accept_language() -> None:
    client = TestClient(create_app())
    body = {
        "metric_type": "binary",
        "binary": {
            "control_conversions": 100,
            "control_users": 1000,
            "treatment_conversions": 130,
            "treatment_users": 1000,
        },
    }

    english = client.post("/api/v1/results", json=body)
    russian = client.post("/api/v1/results", json=body, headers={"Accept-Language": "ru"})

    assert english.status_code == 200 and russian.status_code == 200
    en_payload = english.json()
    ru_payload = russian.json()

    # English stays byte-identical to the historical wording.
    assert en_payload["verdict"] == "Statistically significant uplift at alpha=0.050"
    # Russian is localized but conveys the same significant-uplift verdict.
    assert ru_payload["verdict"] != en_payload["verdict"]
    assert "alpha=0.050" in ru_payload["verdict"]
    assert "значим" in ru_payload["verdict"]
    # Numbers are language-independent.
    assert ru_payload["test_statistic"] == en_payload["test_statistic"]
    assert ru_payload["p_value"] == en_payload["p_value"]
    assert ru_payload["ci_lower"] == en_payload["ci_lower"]
    assert ru_payload["ci_upper"] == en_payload["ci_upper"]


def test_results_endpoint_binary_not_significant_and_ci_crosses_zero() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": 100,
                "control_users": 1000,
                "treatment_conversions": 105,
                "treatment_users": 1000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is False
    assert payload["ci_lower"] <= 0 <= payload["ci_upper"]


def test_results_endpoint_binary_reports_newcombe_interval() -> None:
    # The binary risk-difference interval is Newcombe's hybrid-score method, not the Wald interval.
    # Frozen 95% CI for treatment 130/1000 vs control 100/1000 (statsmodels method="newcomb"):
    # (0.0020023, 0.0580705) on the proportion scale -> (0.2002, 5.8070) percentage points. The
    # interval is asymmetric about the +3.00 pp point effect, which the symmetric Wald interval is not.
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": 100,
                "control_users": 1000,
                "treatment_conversions": 130,
                "treatment_users": 1000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["observed_effect"] == pytest.approx(3.0, abs=1e-4)
    assert payload["ci_lower"] == pytest.approx(0.2002, abs=1e-3)
    assert payload["ci_upper"] == pytest.approx(5.8070, abs=1e-3)
    # The Wald interval would put the lower limit at ~0.2067 pp (0.03 ± z·SE); Newcombe's 0.2002 pp is
    # distinct, confirming the score construction is the one wired through, not the normal approximation.


@pytest.mark.parametrize("swap", (False, True), ids=("uplift", "decline"))
@pytest.mark.parametrize("control_users,control_failures,expected_ci", [
    (2**58, 8, (8.648619693925712e-16, 5.477444812318572e-15)),
    (2**55, 1, (1.2975536829392e-16, 1.5723351137084043e-14)),
])
def test_results_endpoint_binary_rare_failures_near_one(
    results_client: TestClient, swap: bool, control_users: int, control_failures: int,
    expected_ci: tuple[float, float],
) -> None:
    # Newcombe bounds from an 80-digit Decimal evaluation on the success scale.
    control = (control_users - control_failures, control_users)
    treatment = (2**58, 2**58)
    if swap:
        control, treatment = treatment, control
        expected_ci = (-expected_ci[1], -expected_ci[0])
    sign = -1 if swap else 1
    response = results_client.post("/api/v1/results", json={"metric_type": "binary", "binary": {
        "control_conversions": control[0], "control_users": control[1],
        "treatment_conversions": treatment[0], "treatment_users": treatment[1],
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == pytest.approx(sign * 100 * control_failures / control_users, rel=1e-12, abs=0)
    assert result["test_statistic"] == pytest.approx(sign * math.sqrt(8), rel=1e-14)
    assert round(result["test_statistic"], 4) == sign * 2.8284
    assert result["observed_effect_relative"] == pytest.approx(
        sign * 100 * control_failures / (control_users if swap else control_users - control_failures),
        rel=1e-12, abs=0,
    )
    assert result["p_value"] == pytest.approx(0.004677734981047265, rel=1e-12, abs=0)
    assert result["is_significant"] is True
    assert (result["ci_lower"], result["ci_upper"]) == pytest.approx(expected_ci, rel=1e-12, abs=0)


def test_results_endpoint_binary_all_successes_with_large_samples(results_client: TestClient) -> None:
    users = 2**58
    response = results_client.post("/api/v1/results", json={"metric_type": "binary", "binary": {
        "control_conversions": users, "control_users": users,
        "treatment_conversions": users, "treatment_users": users,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == 0
    assert result["p_value"] == 1
    bound = 1.3327737596512561e-15
    assert (result["ci_lower"], result["ci_upper"]) == pytest.approx((-bound, bound), rel=1e-12, abs=0)


@pytest.mark.parametrize("conversions", (0, 100))
def test_results_endpoint_binary_degenerate_reports_newcombe_interval(
    conversions: int,
) -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": conversions,
                "control_users": 100,
                "treatment_conversions": conversions,
                "treatment_users": 100,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["observed_effect"] == 0.0
    if conversions == 0:
        assert payload["observed_effect_relative"] is None
    else:
        assert payload["observed_effect_relative"] == 0.0
    assert payload["ci_lower"] == pytest.approx(-3.6993, abs=1e-4)
    assert payload["ci_upper"] == pytest.approx(3.6993, abs=1e-4)
    assert payload["p_value"] == 1.0
    assert payload["test_statistic"] == 0.0
    assert payload["is_significant"] is False


def test_results_endpoint_binary_zero_control_reports_undefined_relative_lift() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "binary",
            "binary": {
                "control_conversions": 0,
                "control_users": 1000,
                "treatment_conversions": 10,
                "treatment_users": 1000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["observed_effect"] == pytest.approx(1.0, abs=1e-4)
    assert payload["observed_effect_relative"] is None
    assert payload["ci_lower"] == pytest.approx(0.4048, abs=1e-4)
    assert payload["ci_upper"] == pytest.approx(1.8309, abs=1e-4)


@pytest.fixture(scope="module")
def results_client() -> TestClient:
    return TestClient(create_app())


@pytest.mark.parametrize("metric_type", [
    "binary", "fisher_exact", "boschloo_exact", "barnard_exact", "continuous",
    "mann_whitney", "bootstrap", "quantile", "trimmed_t", "count",
])
def test_observed_power_at_zero_effect_matches_custom_alpha(results_client: TestClient, metric_type: str) -> None:
    alpha = 0.04321
    if metric_type == "continuous":
        data = {"continuous": {"control_mean": 1, "control_std": 2, "control_n": 20,
                               "treatment_mean": 1, "treatment_std": 2, "treatment_n": 20, "alpha": alpha}}
    elif metric_type == "count":
        data = {"count": {"control_events": 4, "control_exposure": 20,
                          "treatment_events": 4, "treatment_exposure": 20, "alpha": alpha}}
    elif metric_type in ("mann_whitney", "bootstrap", "quantile", "trimmed_t"):
        values = list(range(10))
        data = {"ranked": {"control_values": values, "treatment_values": values, "alpha": alpha}}
    else:
        data = {"binary": {"control_conversions": 3, "control_users": 10,
                           "treatment_conversions": 3, "treatment_users": 10, "alpha": alpha}}
    response = results_client.post("/api/v1/results", json={"metric_type": metric_type, **data})
    assert response.status_code == 200
    assert response.json()["power_achieved"] == pytest.approx(alpha, rel=1e-8)


def test_observed_power_close_to_zero(results_client: TestClient) -> None:
    # df=2, SE=1. For t(2), P(-h < T < h) = h / sqrt(h² + 2).
    margin = 2.9201
    h = margin - math.sqrt(2 * 0.9**2 / (1 - 0.9**2))
    tost = results_client.post("/api/v1/results", json={"metric_type": "equivalence", "continuous": {
        "control_mean": 0, "control_std": 1, "control_n": 2, "equivalence_margin": margin,
        "treatment_mean": 0, "treatment_std": 1, "treatment_n": 2,
    }})
    assert tost.status_code == 200
    assert tost.json()["power_achieved"] == pytest.approx(h / math.sqrt(h * h + 2), abs=1e-9)


def test_observed_power_close_to_one(results_client: TestClient) -> None:
    ranked = results_client.post("/api/v1/results", json={"metric_type": "mann_whitney", "ranked": {
        "control_values": list(range(25)), "treatment_values": list(range(25, 50)),
    }})
    assert ranked.status_code == 200
    assert 0.9995 < ranked.json()["power_achieved"] < 1


def test_observed_welch_small_statistic(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "continuous", "continuous": {
        "control_mean": 0, "control_std": 1, "control_n": 2,
        "treatment_mean": 1e-6, "treatment_std": 1, "treatment_n": 2,
    }})
    assert response.status_code == 200
    assert response.json()["test_statistic"] == pytest.approx(1e-6, rel=1e-12)


def test_observed_binary_small_lift(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "binary", "binary": {
        "control_conversions": 4_000_000, "control_users": 10_000_000,
        "treatment_conversions": 4_000_001, "treatment_users": 10_000_000,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect_relative"] == pytest.approx(0.000025, rel=1e-12)
    assert f"Treatment conversion {result['treatment_rate']}% vs control {result['control_rate']}%" in result["interpretation"]


def test_observed_count_small_lift(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "count", "count": {
        "control_events": 1, "control_exposure": 100_000,
        "treatment_events": 1, "treatment_exposure": 100_001,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect_relative"] == pytest.approx(-100 / 100_001, rel=1e-10)
    assert "Rate ratio 0.99999" in result["interpretation"]
    assert "0.000010 vs control 0.000010" not in result["interpretation"]


@pytest.mark.parametrize("exponent", [-1074, -600, -350, 0, 350, 600, 1020])
def test_welch_summary_measurement_units(results_client: TestClient, exponent: int) -> None:
    unit = math.ldexp(1.0, exponent)
    response = results_client.post("/api/v1/results", json={"metric_type": "continuous", "continuous": {
        "control_mean": 3 * unit, "control_std": unit, "control_n": 5,
        "treatment_mean": 6 * unit, "treatment_std": 2 * unit, "treatment_n": 5, "alpha": 0.01,
    }})
    assert response.status_code == 200
    result = response.json()
    # SE = one unit and Welch df = 100/17. Tail and 99% bounds from scipy.stats.t.
    assert result["test_statistic"] == 3
    assert result["p_value"] == pytest.approx(0.02459746937823494, abs=1e-8)
    assert result["is_significant"] is False
    assert result["observed_effect"] == 3 * unit
    assert result["ci_lower"] == pytest.approx(-0.7380719559954096 * unit, rel=1e-7, abs=0)
    assert result["ci_upper"] == pytest.approx(6.73807195599541 * unit, rel=1e-7, abs=0)


@pytest.mark.parametrize("metric_type", ["binary", "continuous"])
@pytest.mark.parametrize("swap", [False, True], ids=["uplift", "decline"])
def test_observed_results_at_adjacent_significance_levels(results_client: TestClient, metric_type: str, swap: bool) -> None:
    if metric_type == "binary":
        observations = {"control_conversions": 130 if swap else 100, "control_users": 1000,
                        "treatment_conversions": 100 if swap else 130, "treatment_users": 1000}
        z = 0.03 / math.sqrt(0.115 * 0.885 * 2 / 1000)
        reference = math.erfc(z / math.sqrt(2))
    else:
        observations = {"control_mean": 4 if swap else 0, "control_std": 1, "control_n": 2,
                        "treatment_mean": 0 if swap else 4, "treatment_std": 1, "treatment_n": 2}
        # Two-sided Student tail with 2 df at |t| = 4.
        reference = 1 - 4 / math.sqrt(18)

    payload = {"metric_type": metric_type, metric_type: observations}
    initial = results_client.post("/api/v1/results", json=payload)
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    assert p_value == pytest.approx(reference, rel=1e-8)
    for alpha in (math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)):
        response = results_client.post("/api/v1/results", json={**payload, metric_type: {**observations, "alpha": alpha}})
        assert response.status_code == 200
        result = response.json()
        assert result["p_value"] == p_value
        assert result["ci_level"] == 1 - alpha
        assert result["is_significant"] is (p_value < alpha)
        shown = re.search(r"Two-sided p-value ([\d.eE+-]+)", result["interpretation"])
        assert shown and (float(shown[1].rstrip(".")) < alpha) is result["is_significant"]
        if metric_type == "continuous":
            # This inversion applies to Welch. The binary CI uses Newcombe's method.
            endpoint = -result["ci_upper"] if swap else result["ci_lower"]
            assert (endpoint > 0) == (p_value < alpha)
            assert (endpoint < 0) == (p_value > alpha)


@pytest.mark.parametrize("metric_type,observations", [
    ("binary", {"control_conversions": 0, "control_users": 100_000_000,
                "treatment_conversions": 8, "treatment_users": 100_000_000}),
    ("continuous", {"control_mean": 0, "control_std": 1e-6, "control_n": 2,
                    "treatment_mean": 5e-6, "treatment_std": 1e-6, "treatment_n": 2}),
])
def test_observed_small_effect_and_confidence_bounds(results_client: TestClient, metric_type: str, observations: dict) -> None:
    alpha = 0.05004
    response = results_client.post("/api/v1/results", json={"metric_type": metric_type, metric_type: {**observations, "alpha": alpha}})
    assert response.status_code == 200
    result = response.json()
    assert result["is_significant"]
    assert 0 < result["ci_lower"] < result["observed_effect"] < result["ci_upper"] < 0.00005
    assert result["ci_level"] == 1 - alpha
    assert "94.996% CI" in result["interpretation"]
    for bound in ("ci_lower", "ci_upper"):
        assert str(result[bound]) in result["interpretation"]


def test_degenerate_binary_retains_confidence_level_and_interval(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "binary", "binary": {
        "control_conversions": 0, "control_users": 100_000_000,
        "treatment_conversions": 0, "treatment_users": 100_000_000, "alpha": 0.05004,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["ci_level"] == 1 - 0.05004
    assert result["ci_lower"] < 0 < result["ci_upper"]


@pytest.mark.parametrize("method", ["paired", "ratio"])
@pytest.mark.parametrize("swap", [False, True], ids=["uplift", "decline"])
def test_confidence_bound_at_adjacent_significance_levels(results_client: TestClient, method: str, swap: bool) -> None:
    if method == "paired":
        before, after = [20, 22, 19, 25, 21, 24, 18, 23, 20, 22], [22, 22, 21, 24, 23, 26, 20, 23, 22, 25]
        payload = {"test_type": "paired_t", "control_values": after if swap else before, "treatment_values": before if swap else after}
    else:
        control = {"numerators": [1, 3], "denominators": [1, 1]}
        treatment = {"numerators": [4, 6], "denominators": [1, 1]}
        payload = {"control_arm": treatment if swap else control, "treatment_arm": control if swap else treatment}
    endpoint = f"/api/v1/results/{method}"
    initial = results_client.post(endpoint, json=payload)
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    for alpha in [math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)]:
        response = results_client.post(endpoint, json={**payload, "alpha": alpha})
        assert response.status_code == 200
        result = response.json()
        assert result["is_significant"] is (p_value < alpha)
        near_zero = -result["ci_upper"] if swap else result["ci_lower"]
        assert (near_zero > 0) == (alpha > p_value)
        assert (near_zero < 0) == (alpha < p_value)


@pytest.mark.parametrize("metric_type", ["continuous", "equivalence", "mann_whitney", "bootstrap", "quantile", "trimmed_t"])
@pytest.mark.parametrize("control,shift,relative", [(0, 3, None), (0, -3, None), (4, 0, 0.0), (-4, 3, -75.0)])
def test_location_relative_change(results_client: TestClient, metric_type: str, control: int, shift: int, relative: float | None) -> None:
    if metric_type in {"continuous", "equivalence"}:
        observations = {"continuous": {
            "control_mean": control, "control_std": 1, "control_n": 20,
            "treatment_mean": control + shift, "treatment_std": 1, "treatment_n": 20,
            "equivalence_margin": 1,
        }}
    else:
        values = list(range(control - 2, control + 3))
        observations = {"ranked": {"control_values": values, "treatment_values": [v + shift for v in values]}}
    response = results_client.post("/api/v1/results", json={"metric_type": metric_type, **observations})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == pytest.approx(shift)
    assert result["observed_effect_relative"] == relative


@pytest.mark.parametrize("metric_type", ["mann_whitney", "trimmed_t"])
@pytest.mark.parametrize("constant,relative", [(0, None), (5, 0.0)])
def test_tied_location_relative_change(results_client: TestClient, metric_type: str, constant: int, relative: float | None) -> None:
    response = results_client.post("/api/v1/results", json={
        "metric_type": metric_type, "ranked": {"control_values": [constant] * 5, "treatment_values": [constant] * 5},
    })
    assert response.status_code == 200
    assert response.json()["observed_effect_relative"] == relative


def test_trimmed_relative_change_when_only_outliers_differ(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={
        "metric_type": "trimmed_t",
        "ranked": {"control_values": [-20, 5, 5, 5, 20], "treatment_values": [-10, 5, 5, 5, 10]},
    })
    assert response.status_code == 200
    assert response.json()["observed_effect_relative"] == 0.0


@pytest.mark.parametrize(("control", "treatment", "trim", "effect", "relative"), [
    ([5] * 5, [8] * 5, 0.2, 3, 60),
    ([0] * 5, [3] * 5, 0.2, 3, None),
    ([-90, 5, 5, 5, 99], [-9, 3, 3, 3, 40], 0.2, -2, -40),
    ([0.1] * 3, [0.2] * 3, 0.2, 0.1, 100),
    pytest.param([123456789012345.1] * 3, [123456789012345.1] * 2, 0, 0, 0, id="equal-large-means"),
    ([1, 5, 20], [0, 7, 9, 15], 0.4, 3, 60),
])
def test_trimmed_effect_without_inference(
    results_client: TestClient, control: list[float], treatment: list[float],
    trim: float, effect: float, relative: float | None,
) -> None:
    response = results_client.post("/api/v1/results", json={
        "metric_type": "trimmed_t",
        "ranked": {"control_values": control, "treatment_values": treatment, "trim": trim},
    })
    assert response.status_code == 200
    analysis = response.json()
    assert analysis["observed_effect"] == pytest.approx(effect)
    assert analysis["observed_effect_relative"] == relative
    for field in ("ci_lower", "ci_upper", "p_value", "test_statistic", "power_achieved", "is_significant"):
        assert analysis[field] is None, field


def test_results_endpoint_continuous_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "continuous",
            "continuous": {
                "control_mean": 45.0,
                "control_std": 12.0,
                "control_n": 5000,
                "treatment_mean": 47.5,
                "treatment_std": 12.5,
                "treatment_n": 5000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is True
    assert payload["observed_effect"] == pytest.approx(2.5, abs=0.01)


def test_results_endpoint_continuous_uses_student_t_for_small_samples() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "continuous",
            "continuous": {
                "control_mean": 10.0,
                "control_std": 2.0,
                "control_n": 10,
                "treatment_mean": 11.5,
                "treatment_std": 2.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["test_statistic"] == pytest.approx(1.6771, abs=0.001)
    assert payload["p_value"] == pytest.approx(0.110812, abs=1e-4)
    assert payload["is_significant"] is False

    ci_half = (payload["ci_upper"] - payload["ci_lower"]) / 2
    assert ci_half == pytest.approx(1.879122, abs=1e-3)

    assert payload["p_value"] > 0.10
    assert ci_half > 1.80

    assert payload["power_achieved"] == pytest.approx(0.339, abs=0.01)


def test_results_endpoint_continuous_converges_to_normal_for_large_samples() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "continuous",
            "continuous": {
                "control_mean": 100.0,
                "control_std": 15.0,
                "control_n": 50000,
                "treatment_mean": 100.5,
                "treatment_std": 15.0,
                "treatment_n": 50000,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is True
    assert payload["p_value"] < 1e-5


def test_project_update_can_persist_saved_observed_results() -> None:
    client = TestClient(create_app())
    create_response = client.post("/api/v1/projects", json=_project_payload("Observed results"))

    assert create_response.status_code == 200
    project_id = create_response.json()["id"]

    results_request = {
        "metric_type": "binary",
        "binary": {
            "control_conversions": 1750,
            "control_users": 50000,
            "treatment_conversions": 2000,
            "treatment_users": 50000,
        },
    }
    results_response = client.post("/api/v1/results", json=results_request)

    assert results_response.status_code == 200

    legacy_analysis = results_response.json()
    legacy_analysis.pop("lineage")

    updated_payload = _project_payload("Observed results")
    updated_payload["additional_context"]["observed_results"] = {
        "request": results_request,
        "analysis": legacy_analysis,
    }

    update_response = client.put(f"/api/v1/projects/{project_id}", json=updated_payload)

    assert update_response.status_code == 200
    assert update_response.json()["payload"]["additional_context"]["observed_results"]["analysis"]["is_significant"] is True

    get_response = client.get(f"/api/v1/projects/{project_id}")

    assert get_response.status_code == 200
    assert get_response.json()["payload"]["additional_context"]["observed_results"]["request"]["metric_type"] == "binary"
    restored_analysis = get_response.json()["payload"]["additional_context"]["observed_results"]["analysis"]
    assert restored_analysis["lineage"] == {
        "status": "partial",
        "origin": "legacy_results",
        "is_verifiable_evidence": False,
        "available_references": [],
        "missing_references": ["protocol", "metric", "query", "source", "runner"],
    }


# --- Mann–Whitney (non-parametric, raw-sample) endpoint --------------------------------------


def test_results_endpoint_mann_whitney_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                "treatment_values": [6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "mann_whitney"
    assert payload["is_significant"] is True
    # Hodges–Lehmann shift of a clean +5 location difference, CI excludes zero.
    assert payload["observed_effect"] == pytest.approx(5.0, abs=0.5)
    assert payload["ci_lower"] > 0
    # Rank-biserial effect size is surfaced with its localized label.
    assert payload["effect_size"] is not None
    assert payload["effect_size_label"]
    assert "Mann" in payload["interpretation"]


@pytest.mark.parametrize("metric_type,reference,alpha,confidence", [
    ("mann_whitney", 2 / 70, 0.02857142, "97.142858"),
    ("bootstrap", 2 / 70, 0.02857142, "97.142858"),
    ("quantile", 4 / 70, 0.05714286, "94.285714"),
    ("trimmed_t", 0.0046592149435383, 0.00465921, "99.534079"),
])
def test_ranked_results_preserve_threshold_and_small_shift(
    results_client: TestClient, metric_type: str, reference: float, alpha: float, confidence: str,
) -> None:
    # The power-of-two scale keeps the sample ranks and binary differences exact.
    unit = 2.0 ** -32
    response = results_client.post("/api/v1/results", json={"metric_type": metric_type, "ranked": {
        "control_values": [1 + k * unit for k in range(1, 5)],
        "treatment_values": [1 + k * unit for k in range(5, 9)], "alpha": alpha,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["p_value"] == pytest.approx(reference, rel=1e-11, abs=0)
    assert result["is_significant"] is (reference < alpha)
    assert result["ci_level"] == 1 - alpha
    assert result["observed_effect"] == 4 * unit
    assert result["observed_effect_relative"] == (4 * unit) / (1 + 2.5 * unit) * 100
    assert 0 < result["ci_upper"] < 10 * unit
    assert result["ci_lower"] < result["ci_upper"]
    report = result["interpretation"]
    assert f"{confidence}%" in report
    assert str(1 + 2.5 * unit) in report
    assert str(1 + 6.5 * unit) in report
    assert f"{4 * unit:+}" in report
    shown = re.search(r"p-value ([\d.eE+-]+)", report)
    assert shown and (float(shown[1]) < alpha) is result["is_significant"]


def test_descriptive_trimmed_result_preserves_small_decline(results_client: TestClient) -> None:
    delta = 2.0 ** -32
    response = results_client.post("/api/v1/results", json={"metric_type": "trimmed_t", "ranked": {
        "control_values": [1.0, 1.0], "treatment_values": [1 - delta, 1 - delta], "alpha": 0.02857142,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["p_value"] is result["ci_lower"] is result["ci_upper"] is None
    assert result["observed_effect"] == -delta
    assert result["observed_effect_relative"] == -delta * 100
    assert result["ci_level"] == 1 - 0.02857142
    assert str(-delta) in result["interpretation"]


@pytest.mark.parametrize("swap", [False, True])
def test_trimmed_interval_at_adjacent_alpha(results_client: TestClient, swap: bool) -> None:
    first, second = [1, 2, 3, 4], [5, 6, 7, 8]
    ranked = {"control_values": second if swap else first, "treatment_values": first if swap else second}
    payload = {"metric_type": "trimmed_t", "ranked": ranked}
    initial = results_client.post("/api/v1/results", json=payload)
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    for alpha in (math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)):
        response = results_client.post("/api/v1/results", json={**payload, "ranked": {**ranked, "alpha": alpha}})
        assert response.status_code == 200
        result = response.json()
        assert result["is_significant"] is (p_value < alpha)
        bound = -result["ci_upper"] if swap else result["ci_lower"]
        assert (bound < 0) == (p_value > alpha)
        assert (bound > 0) == (p_value < alpha)


@pytest.mark.parametrize(("control", "treatment", "relative"), [
    (1e308, 1.1e308, 10.0),
    (0.0, 1e308, None),
    (0.0, -1e308, None),
])
def test_mann_whitney_large_finite_medians_and_shifts(
    results_client: TestClient, control: float, treatment: float, relative: float | None,
) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "mann_whitney", "ranked": {
        "control_values": [control] * 2, "treatment_values": [treatment] * 2,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == result["ci_lower"] == result["ci_upper"] == treatment - control
    assert result["observed_effect_relative"] == (None if relative is None else pytest.approx(relative))
    assert "inf" not in result["interpretation"].lower()


def test_mann_whitney_rejects_an_interval_larger_than_float(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "mann_whitney", "ranked": {
        "control_values": [-1e308, 0.0], "treatment_values": [1.0, 1e308],
    }})
    assert response.status_code == 400


def test_results_endpoint_mann_whitney_not_significant_ci_crosses_zero() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [4, 5, 6, 5, 4, 6, 5, 4, 6, 5],
                "treatment_values": [5, 4, 6, 5, 6, 4, 5, 6, 4, 5],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is False
    assert payload["ci_lower"] <= 0 <= payload["ci_upper"]


def test_results_endpoint_mann_whitney_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [1, 2, 3, 4, 5],
                "treatment_values": [7, 8, 9, 10, 11],
            },
        },
    )

    assert response.status_code == 200
    # Russian interpretation keeps the technical term but localizes the prose.
    assert "Медиана" in response.json()["interpretation"]


def test_results_endpoint_mann_whitney_exact_for_small_tie_free_sample() -> None:
    client = TestClient(create_app())

    # Small, tie-free (disjoint) arms -> the exact p-value path; the interpretation names the method.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [1, 2, 3, 4],
                "treatment_values": [5, 6, 7, 8],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is True
    # Exact two-sided p for complete separation of 4 vs 4 is 2 / C(8,4) = 2/70.
    assert payload["p_value"] == pytest.approx(2 / 70, abs=1e-6)
    assert "(exact)" in payload["interpretation"]


def test_results_endpoint_mann_whitney_asymptotic_when_ties_present() -> None:
    client = TestClient(create_app())

    # Overlapping arms share values -> ties -> the corrected normal approximation, named as such.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                "treatment_values": [6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
            },
        },
    )

    assert response.status_code == 200
    assert "(normal approximation)" in response.json()["interpretation"]


@pytest.mark.parametrize("language", ["en", "ru", "de", "fr", "es", "zh", "ar"])
def test_mann_whitney_explains_half_credit_for_ties(results_client: TestClient, language: str) -> None:
    # Two wins, one tie and one loss. U / 4 is 62.5%, whereas strict wins are only 50%.
    response = results_client.post("/api/v1/results", headers={"Accept-Language": language}, json={
        "metric_type": "mann_whitney", "ranked": {"control_values": [1, 2], "treatment_values": [1, 3]},
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["effect_size"] == 0.25
    assert re.search(r"\+ ½ P\([^()]+ = [^()]+\)", payload["interpretation"])
    expected = "62,5\u00a0%" if language == "ru" else "62.5%"
    assert expected in payload["interpretation"]


@pytest.mark.parametrize(("control", "treatment", "percentage"), [
    ([0] * 49 + [2], [1] + [3] * 49, "99.96%"),
    ([1] + [3] * 49, [0] * 49 + [2], "0.04%"),
    ([0] * 25 + [2] + [3] * 24, [1] * 49 + [2.5], "50.04%"),
])
def test_mann_whitney_distinguishes_nearby_win_probabilities(
    results_client: TestClient, control: list[int], treatment: list[float], percentage: str,
) -> None:
    response = results_client.post("/api/v1/results", json={
        "metric_type": "mann_whitney", "ranked": {"control_values": control, "treatment_values": treatment},
    })
    assert response.status_code == 200
    assert percentage in response.json()["interpretation"]


def test_results_endpoint_mann_whitney_requires_ranked_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "continuous": {
                "control_mean": 1.0,
                "control_std": 1.0,
                "control_n": 10,
                "treatment_mean": 2.0,
                "treatment_std": 1.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_mann_whitney_rejects_oversized_sample() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "mann_whitney",
            "ranked": {
                "control_values": [float(i) for i in range(1001)],
                "treatment_values": [1.0, 2.0],
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_bootstrap_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "bootstrap",
            "ranked": {
                "control_values": [float(i) for i in range(30)],
                "treatment_values": [float(i) + 6.0 for i in range(30)],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "bootstrap"
    assert payload["is_significant"] is True
    # Mean difference of a clean +6 location shift; the percentile bootstrap CI excludes zero.
    assert payload["observed_effect"] == pytest.approx(6.0, abs=0.5)
    assert payload["ci_lower"] > 0
    # Cohen's d effect size is surfaced with its localized label.
    assert payload["effect_size"] is not None
    assert payload["effect_size_label"]
    assert "bootstrap" in payload["interpretation"].lower()


def test_results_endpoint_bootstrap_not_significant_ci_crosses_zero() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "bootstrap",
            "ranked": {
                "control_values": [4, 5, 6, 5, 4, 6, 5, 4, 6, 5],
                "treatment_values": [5, 4, 6, 5, 6, 4, 5, 6, 4, 5],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is False
    assert payload["ci_lower"] <= 0 <= payload["ci_upper"]


def test_results_endpoint_bootstrap_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "bootstrap",
            "ranked": {
                "control_values": [1, 2, 3, 4, 5],
                "treatment_values": [7, 8, 9, 10, 11],
            },
        },
    )

    assert response.status_code == 200
    # Russian interpretation localizes the prose (the mean-difference phrasing).
    assert "средних" in response.json()["interpretation"]


def test_results_endpoint_bootstrap_requires_ranked_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "bootstrap",
            "continuous": {
                "control_mean": 1.0,
                "control_std": 1.0,
                "control_n": 10,
                "treatment_mean": 2.0,
                "treatment_std": 1.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_quantile_significant() -> None:
    client = TestClient(create_app())

    # Two tight clusters a constant apart: the median shift is unambiguous.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [1.0] * 15 + [2.0] * 15,
                "treatment_values": [11.0] * 15 + [12.0] * 15,
                "quantile": 0.5,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "quantile"
    assert payload["is_significant"] is True
    assert payload["observed_effect"] == pytest.approx(10.0, abs=0.5)
    assert payload["ci_lower"] > 0
    # The chosen quantile is surfaced in the localized interpretation as a percentile.
    assert "P50" in payload["interpretation"]
    assert "quantile" in payload["interpretation"].lower()


def test_results_endpoint_quantile_p90_targets_upper_tail() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [float(i) for i in range(1, 101)],
                "treatment_values": [float(i) + 10.0 for i in range(1, 101)],
                "quantile": 0.9,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "quantile"
    assert payload["observed_effect"] == pytest.approx(10.0, abs=1.0)
    assert "P90" in payload["interpretation"]


def test_results_endpoint_quantile_not_significant_ci_crosses_zero() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [4, 5, 6, 5, 4, 6, 5, 4, 6, 5],
                "treatment_values": [5, 4, 6, 5, 6, 4, 5, 6, 4, 5],
                "quantile": 0.5,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["is_significant"] is False
    assert payload["ci_lower"] <= 0 <= payload["ci_upper"]


def test_results_endpoint_quantile_defaults_to_median() -> None:
    client = TestClient(create_app())

    # With the quantile omitted the schema default (0.5 = median) applies.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0, 4.0],
                "treatment_values": [5.0, 6.0, 7.0, 8.0],
            },
        },
    )

    assert response.status_code == 200
    assert "P50" in response.json()["interpretation"]


def test_results_endpoint_quantile_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [1, 2, 3, 4, 5],
                "treatment_values": [7, 8, 9, 10, 11],
                "quantile": 0.5,
            },
        },
    )

    assert response.status_code == 200
    # Russian interpretation localizes the prose (the quantile phrasing).
    assert "квантил" in response.json()["interpretation"]


def test_results_endpoint_quantile_requires_ranked_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "continuous": {
                "control_mean": 1.0,
                "control_std": 1.0,
                "control_n": 10,
                "treatment_mean": 2.0,
                "treatment_std": 1.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_quantile_rejects_out_of_range_quantile() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "quantile",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0],
                "treatment_values": [4.0, 5.0, 6.0],
                "quantile": 1.5,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_trimmed_t_robust_to_outlier() -> None:
    client = TestClient(create_app())

    # A tight +3 shift, but one extreme outlier in the treatment arm that would drag the ordinary
    # mean test to a null (even negative) effect. The 20%-trimmed test removes the tail and recovers
    # the real, significant shift.
    control = [round(10 + i * 0.1, 4) for i in range(30)]
    treatment = [round(value + 3.0, 4) for value in control]
    treatment[0] = -500.0
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "trimmed_t",
            "ranked": {
                "control_values": control,
                "treatment_values": treatment,
                "trim": 0.2,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "trimmed_t"
    assert payload["is_significant"] is True
    assert payload["observed_effect"] == pytest.approx(3.0, abs=0.5)
    assert payload["ci_lower"] > 0
    assert "20%" in payload["interpretation"]


def test_results_endpoint_trimmed_t_defaults_to_twenty_percent() -> None:
    client = TestClient(create_app())

    # With trim omitted the schema default (0.2 = 20% per tail) applies.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "trimmed_t",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
                "treatment_values": [3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0],
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "trimmed_t"
    assert "20%" in payload["interpretation"]


def test_results_endpoint_trimmed_t_requires_ranked_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "trimmed_t",
            "continuous": {
                "control_mean": 1.0,
                "control_std": 1.0,
                "control_n": 10,
                "treatment_mean": 2.0,
                "treatment_std": 1.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_trimmed_t_rejects_out_of_range_trim() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "trimmed_t",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0],
                "treatment_values": [4.0, 5.0, 6.0],
                "trim": 0.5,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_trimmed_t_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "trimmed_t",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
                "treatment_values": [4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0],
            },
        },
    )

    assert response.status_code == 200
    # Russian interpretation localizes the prose (the Yuen–Welch trimmed-mean phrasing).
    assert "Юэна" in response.json()["interpretation"]


def test_results_endpoint_fisher_exact_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "fisher_exact",
            "binary": {
                "control_conversions": 8,
                "control_users": 10,
                "treatment_conversions": 1,
                "treatment_users": 6,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "fisher_exact"
    assert payload["is_significant"] is True
    # Exact two-sided p-value for [[8,2],[1,5]] (== scipy) and the sample odds ratio surfaced.
    assert payload["p_value"] == pytest.approx(0.034965, abs=1e-5)
    assert payload["effect_size"] == pytest.approx(20.0)
    assert payload["effect_size_label"]
    assert "Fisher" in payload["interpretation"]
    # Mid-p conditional exact CI for the odds ratio (frozen vs scipy.nchypergeom_fisher). It brackets
    # the sample odds ratio 20 and is reported in the interpretation prose.
    assert payload["effect_size_ci_lower"] == pytest.approx(1.342, rel=1e-3)
    assert payload["effect_size_ci_upper"] == pytest.approx(526.3952, rel=1e-3)
    assert payload["effect_size_ci_lower"] < 20.0 < payload["effect_size_ci_upper"]
    assert "mid-p" in payload["interpretation"]


@pytest.mark.parametrize("metric_type", ["fisher_exact", "barnard_exact", "boschloo_exact"])
@pytest.mark.parametrize("control,treatment,relative", [(0, 8, None), (0, 0, None), (8, 8, 0.0), (4, 8, 100.0)])
def test_exact_binary_relative_effect(metric_type: str, control: int, treatment: int, relative: float | None) -> None:
    response = TestClient(create_app()).post("/api/v1/results", json={
        "metric_type": metric_type,
        "binary": {"control_conversions": control, "control_users": 20,
                   "treatment_conversions": treatment, "treatment_users": 20},
    })
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == pytest.approx(100 * (treatment - control) / 20)
    assert result["observed_effect_relative"] == relative


@pytest.mark.parametrize("metric_type,reference", [
    ("fisher_exact", 0.06977852), ("boschloo_exact", 0.04138947), ("barnard_exact", 0.04138947),
])
def test_exact_binary_reports_significance_threshold(
    results_client: TestClient, metric_type: str, reference: float,
) -> None:
    observations = {"control_conversions": 3, "control_users": 10, "treatment_conversions": 8, "treatment_users": 10}
    request = {"metric_type": metric_type, "binary": observations}
    initial = results_client.post("/api/v1/results", json=request)
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    # Independent SciPy references for this table, to eight decimal places.
    assert p_value == pytest.approx(reference, abs=5e-9, rel=0)
    for alpha in (math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)):
        response = results_client.post("/api/v1/results", json={**request, "binary": {**observations, "alpha": alpha}})
        assert response.status_code == 200
        result = response.json()
        assert result["p_value"] == p_value
        assert result["is_significant"] is (p_value < alpha)
        assert result["ci_level"] == 1 - alpha
        shown = re.search(r"two-sided p-value ([\d.eE+-]+)", result["interpretation"])
        assert shown and (float(shown[1]) < alpha) is result["is_significant"]


@pytest.mark.parametrize("swap", [False, True])
def test_exact_binary_midp_interval_near_one(results_client: TestClient, swap: bool) -> None:
    control, treatment = ((1, 6), (8, 10)) if swap else ((8, 10), (1, 6))
    # At OR=1 the two-sided mid-p tail is 203/8008 for this table.
    # This alpha puts the bound just above 1 (just below 1 when the arms are swapped).
    response = results_client.post("/api/v1/results", json={"metric_type": "fisher_exact", "binary": {
        "control_conversions": control[0], "control_users": control[1],
        "treatment_conversions": treatment[0], "treatment_users": treatment[1], "alpha": 0.02534975,
    }})
    assert response.status_code == 200
    result = response.json()
    interval = re.search(r"mid-p 97\.465025% CI \[([\d.eE+-]+), ([\d.eE+-]+)\]", result["interpretation"])
    assert interval
    bound = result["effect_size_ci_upper" if swap else "effect_size_ci_lower"]
    shown = float(interval[2 if swap else 1])
    if swap:
        assert 0.99999 < bound < 1 and 0.99999 < shown < 1
    else:
        assert 1 < bound < 1.00001 and 1 < shown < 1.00001


def test_exact_binary_preserves_small_effects(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "fisher_exact", "binary": {
        "control_conversions": 1, "control_users": 200000, "treatment_conversions": 1, "treatment_users": 200001,
    }})
    assert response.status_code == 200
    result = response.json()
    assert result["treatment_rate"] < result["control_rate"]
    assert result["observed_effect"] < 0 and result["observed_effect_relative"] < 0
    assert result["test_statistic"] == result["effect_size"] == 200000 / 199999
    shown = re.search(r"Odds ratio ([\d.eE+-]+)\. Fisher", result["interpretation"])
    assert shown and float(shown[1]) > 1
    shown_effect = re.search(r"Absolute effect ([\d.eE+-]+) pp", result["interpretation"])
    assert shown_effect and float(shown_effect[1]) < 0
    assert f"Treatment conversion {result['treatment_rate']}% vs control {result['control_rate']}%" in result["interpretation"]


def test_results_endpoint_fisher_exact_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "fisher_exact",
            "binary": {
                "control_conversions": 8,
                "control_users": 10,
                "treatment_conversions": 1,
                "treatment_users": 6,
            },
        },
    )

    assert response.status_code == 200
    # Russian interpretation keeps the technical term but localizes the prose.
    assert "Фишера" in response.json()["interpretation"]


def test_results_endpoint_fisher_exact_infinite_odds_ratio() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "fisher_exact",
            "binary": {
                "control_conversions": 10,
                "control_users": 10,
                "treatment_conversions": 3,
                "treatment_users": 8,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    # The odds ratio and upper limit are infinite, encoded as null in JSON.
    assert payload["effect_size"] is None
    assert 0.0 <= payload["p_value"] <= 1.0
    assert payload["effect_size_ci_lower"] == pytest.approx(2.358171, rel=1e-3)
    assert payload["effect_size_ci_upper"] is None
    assert "Odds ratio ∞." in payload["interpretation"]
    assert ", ∞]" in payload["interpretation"]


def test_results_endpoint_fisher_exact_requires_binary_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "fisher_exact",
            "ranked": {
                "control_values": [1, 2, 3],
                "treatment_values": [4, 5, 6],
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_fisher_exact_rejects_oversized_table() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "fisher_exact",
            "binary": {
                "control_conversions": 150_000,
                "control_users": 300_000,
                "treatment_conversions": 160_000,
                "treatment_users": 300_000,
            },
        },
    )

    # Exact enumeration is capped: the table exceeds MAX_FISHER_EXACT_TOTAL and is rejected with a
    # clear message (a service-level ValueError -> 400) directing the caller to the binary test.
    assert response.status_code == 400


def test_results_endpoint_boschloo_exact_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "boschloo_exact",
            "binary": {
                "control_conversions": 3,
                "control_users": 10,
                "treatment_conversions": 8,
                "treatment_users": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "boschloo_exact"
    # Frozen two-sided Boschloo p-value for the 3/10-vs-8/10 table (== scipy 0.04138947).
    assert payload["p_value"] == pytest.approx(0.041389, abs=1e-5)
    assert payload["is_significant"] is True
    # Sample odds ratio (3*2)/(7*8) surfaced as the effect size, same as the Fisher card.
    assert payload["effect_size"] == pytest.approx((3 * 2) / (7 * 8), rel=1e-3)
    assert "Boschloo" in payload["interpretation"]


def test_results_endpoint_boschloo_exact_beats_fisher_on_same_table() -> None:
    """Boschloo's unconditional p-value is <= Fisher's on the same data (strictly < here)."""
    client = TestClient(create_app())
    body = {
        "binary": {
            "control_conversions": 3,
            "control_users": 10,
            "treatment_conversions": 8,
            "treatment_users": 10,
        }
    }
    boschloo = client.post("/api/v1/results", json={**body, "metric_type": "boschloo_exact"}).json()
    fisher = client.post("/api/v1/results", json={**body, "metric_type": "fisher_exact"}).json()
    assert boschloo["p_value"] < fisher["p_value"]


def test_results_endpoint_boschloo_exact_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "boschloo_exact",
            "binary": {
                "control_conversions": 3,
                "control_users": 10,
                "treatment_conversions": 8,
                "treatment_users": 10,
            },
        },
    )

    assert response.status_code == 200
    assert "Бошлоо" in response.json()["interpretation"]


def test_results_endpoint_boschloo_exact_requires_binary_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "boschloo_exact",
            "ranked": {"control_values": [1, 2, 3], "treatment_values": [4, 5, 6]},
        },
    )

    assert response.status_code == 422


def test_results_endpoint_boschloo_exact_rejects_oversized_table() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "boschloo_exact",
            "binary": {
                "control_conversions": 50,
                "control_users": 150,
                "treatment_conversions": 60,
                "treatment_users": 150,
            },
        },
    )

    # The unconditional grid-search is capped at MAX_UNCONDITIONAL_EXACT_TOTAL (200); a 300-user table
    # is rejected with a service-level ValueError -> 400, redirecting to Fisher's exact / the z-test.
    assert response.status_code == 400


def test_results_endpoint_barnard_exact_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "barnard_exact",
            "binary": {
                "control_conversions": 3,
                "control_users": 10,
                "treatment_conversions": 8,
                "treatment_users": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "barnard_exact"
    # Frozen two-sided Barnard p-value for the 3/10-vs-8/10 table (== scipy 0.04138947).
    assert payload["p_value"] == pytest.approx(0.041389, abs=1e-5)
    assert payload["is_significant"] is True
    # Same test-agnostic card layout as Fisher / Boschloo: the sample odds ratio is the effect size.
    assert payload["effect_size"] == pytest.approx((3 * 2) / (7 * 8), rel=1e-3)
    assert "Barnard" in payload["interpretation"]


def test_results_endpoint_barnard_differs_from_boschloo_on_asymmetric_table() -> None:
    """The discriminating table from the freeze: the pooled-Wald ordering (Barnard) and the Fisher-p
    ordering (Boschloo) genuinely disagree — the endpoint exposes two different analyzers."""
    client = TestClient(create_app())
    body = {
        "binary": {
            "control_conversions": 2,
            "control_users": 8,
            "treatment_conversions": 11,
            "treatment_users": 25,
        }
    }
    barnard = client.post("/api/v1/results", json={**body, "metric_type": "barnard_exact"}).json()
    boschloo = client.post("/api/v1/results", json={**body, "metric_type": "boschloo_exact"}).json()
    assert barnard["p_value"] == pytest.approx(0.371643, abs=1e-5)
    assert boschloo["p_value"] == pytest.approx(0.379091, abs=1e-5)


def test_results_endpoint_barnard_exact_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "barnard_exact",
            "binary": {
                "control_conversions": 3,
                "control_users": 10,
                "treatment_conversions": 8,
                "treatment_users": 10,
            },
        },
    )

    assert response.status_code == 200
    assert "Барнарда" in response.json()["interpretation"]


def test_results_endpoint_barnard_exact_requires_binary_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "barnard_exact",
            "ranked": {"control_values": [1, 2, 3], "treatment_values": [4, 5, 6]},
        },
    )

    assert response.status_code == 422


def test_results_endpoint_barnard_exact_rejects_oversized_table() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "barnard_exact",
            "binary": {
                "control_conversions": 50,
                "control_users": 150,
                "treatment_conversions": 60,
                "treatment_users": 150,
            },
        },
    )

    # Barnard shares MAX_UNCONDITIONAL_EXACT_TOTAL with Boschloo — same 400 redirect above the cap.
    assert response.status_code == 400


@pytest.mark.parametrize("control,treatment,relative", [(0, 0, None), (0, 5, None), (5, 5, 0.0), (5, 10, 100.0)])
def test_count_relative_change(results_client: TestClient, control: int, treatment: int, relative: float | None) -> None:
    response = results_client.post("/api/v1/results", json={
        "metric_type": "count", "count": {"control_events": control, "control_exposure": 10,
                                         "treatment_events": treatment, "treatment_exposure": 10},
    })
    assert response.status_code == 200
    result = response.json()
    assert result["observed_effect"] == pytest.approx((treatment - control) / 10)
    assert result["observed_effect_relative"] == relative


def test_results_endpoint_count_significant() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "count",
            "count": {
                "control_events": 10,
                "control_exposure": 100,
                "treatment_events": 25,
                "treatment_exposure": 100,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "count"
    assert payload["is_significant"] is True
    # Conditional binomial exact p for (10 vs 25, equal exposure) and the rate ratio surfaced.
    assert payload["p_value"] == pytest.approx(0.016674, abs=1e-5)
    assert payload["effect_size"] == pytest.approx(2.5)
    assert payload["effect_size_label"]
    assert "Poisson" in payload["interpretation"]


def test_count_reports_exact_tail_at_fractional_alpha(results_client: TestClient) -> None:
    observations = {"control_events": 10, "control_exposure": 1e12, "treatment_events": 25,
                    "treatment_exposure": 1e12}
    reference = 2 * sum(math.comb(35, k) for k in range(11)) / 2**35
    initial = results_client.post("/api/v1/results", json={"metric_type": "count", "count": observations})
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    assert p_value == pytest.approx(reference, rel=1e-13)
    for alpha in (math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)):
        response = results_client.post("/api/v1/results", json={
            "metric_type": "count", "count": {**observations, "alpha": alpha},
        })
        assert response.status_code == 200
        result = response.json()
        assert result["p_value"] == p_value
        assert result["is_significant"] is (p_value < alpha)
        assert result["ci_level"] == 1 - alpha
        assert result["observed_effect"] == pytest.approx(1.5e-11, rel=1e-13, abs=0)
        assert 0 < result["ci_lower"] < result["observed_effect"] < result["ci_upper"]
        shown = re.search(r"two-sided p-value ([\d.eE+-]+)", result["interpretation"])
        assert shown and (float(shown[1]) < alpha) == result["is_significant"]
        assert str(result["ci_lower"]) in result["interpretation"]


@pytest.mark.parametrize(("treatment_exposure", "expected"), [(3.3, 0.0), (3.3000000000000003, -3e-16 / 3.63)])
def test_count_compares_decimal_exposures_before_rounding(
    results_client: TestClient, treatment_exposure: float, expected: float,
) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "count", "count": {
        "control_events": 1, "control_exposure": 1.1,
        "treatment_events": 3, "treatment_exposure": treatment_exposure,
    }})
    assert response.status_code == 200
    analysis = response.json()
    assert analysis["observed_effect"] == pytest.approx(expected, rel=1e-14, abs=0)
    assert analysis["observed_effect_relative"] == pytest.approx(expected * 110, rel=1e-14, abs=0)
    assert (analysis["effect_size"] < 1) == (expected < 0)
    assert analysis["p_value"] == 1


def test_count_exposure_outside_representable_results(results_client: TestClient) -> None:
    response = results_client.post("/api/v1/results", json={"metric_type": "count", "count": {
        "control_events": 10, "control_exposure": 1e-310, "treatment_events": 25, "treatment_exposure": 1e-310,
    }})
    assert response.status_code == 400


def test_results_endpoint_count_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "count",
            "count": {
                "control_events": 10,
                "control_exposure": 100,
                "treatment_events": 25,
                "treatment_exposure": 100,
            },
        },
    )

    assert response.status_code == 200
    assert "Пуассона" in response.json()["interpretation"]


def test_results_endpoint_count_degenerate_when_no_events() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "count",
            "count": {
                "control_events": 0,
                "control_exposure": 100,
                "treatment_events": 0,
                "treatment_exposure": 100,
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["is_significant"] is False


def test_results_endpoint_count_requires_count_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "count",
            "binary": {
                "control_conversions": 1,
                "control_users": 10,
                "treatment_conversions": 2,
                "treatment_users": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_equivalence_demonstrated() -> None:
    client = TestClient(create_app())

    # Means 0.1 apart with tight, well-powered arms inside a margin of 0.5: equivalence is concluded.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "equivalence",
            "continuous": {
                "control_mean": 0.0,
                "control_std": 1.0,
                "control_n": 100,
                "treatment_mean": 0.1,
                "treatment_std": 1.0,
                "treatment_n": 100,
                "equivalence_margin": 0.5,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "equivalence"
    assert payload["is_significant"] is True  # "significant" == equivalence demonstrated here
    assert payload["observed_effect"] == pytest.approx(0.1, abs=1e-6)
    # The reported interval is the 90% (1 - 2*alpha) TOST decision interval, fully inside ±0.5.
    assert payload["ci_level"] == pytest.approx(0.90, abs=1e-9)
    assert -0.5 < payload["ci_lower"] and payload["ci_upper"] < 0.5
    assert "equivalence" in payload["interpretation"].lower()


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("margin", [4.0, 0.00004, 0.123456])
def test_tost_report_preserves_equivalence_thresholds(results_client: TestClient, direction: int, margin: float) -> None:
    scale = margin / 4
    observations = {"control_mean": 0, "control_std": scale, "control_n": 2,
                    "treatment_mean": direction * scale, "treatment_std": scale, "treatment_n": 2,
                    "equivalence_margin": margin}
    initial = results_client.post("/api/v1/results", json={"metric_type": "equivalence", "continuous": observations})
    assert initial.status_code == 200
    p_value = initial.json()["p_value"]
    assert p_value == pytest.approx((1 - 3 / math.sqrt(11)) / 2, rel=1e-9)
    for alpha in (math.nextafter(p_value, 0), p_value, math.nextafter(p_value, 1)):
        response = results_client.post("/api/v1/results", json={
            "metric_type": "equivalence", "continuous": {**observations, "alpha": alpha},
        })
        assert response.status_code == 200
        result = response.json()
        assert result["is_significant"] is (p_value < alpha)
        assert result["observed_effect"] == direction * scale
        assert result["ci_level"] == 1 - 2 * alpha
        assert f"alpha={alpha}" in result["verdict"]
        report = result["interpretation"]
        shown_margin = re.search(r"margin of ±([^:]+):", report)
        interval = re.search(r"interval \[([^,]+), ([^\]]+)\]", report)
        shown_p = re.search(r"p-value (\S+)\.$", report)
        assert shown_margin and float(shown_margin[1]) == margin
        assert shown_p and (float(shown_p[1]) < alpha) == result["is_significant"]
        assert interval
        for lo, hi in ((result["ci_lower"], result["ci_upper"]), (float(interval[1]), float(interval[2]))):
            boundary = hi if direction > 0 else -lo
            assert (boundary < margin) == (p_value < alpha)
            assert (boundary == margin) == (p_value == alpha)


def test_results_endpoint_equivalence_not_demonstrated_when_effect_exceeds_margin() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "equivalence",
            "continuous": {
                "control_mean": 10.0,
                "control_std": 2.0,
                "control_n": 50,
                "treatment_mean": 12.0,
                "treatment_std": 2.1,
                "treatment_n": 50,
                "equivalence_margin": 1.0,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_type"] == "equivalence"
    assert payload["is_significant"] is False
    assert payload["p_value"] == pytest.approx(0.991719, abs=1e-5)


def test_results_endpoint_equivalence_localizes_via_accept_language() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        headers={"Accept-Language": "ru"},
        json={
            "metric_type": "equivalence",
            "continuous": {
                "control_mean": 0.0,
                "control_std": 1.0,
                "control_n": 80,
                "treatment_mean": 0.05,
                "treatment_std": 1.0,
                "treatment_n": 80,
                "equivalence_margin": 0.5,
            },
        },
    )

    assert response.status_code == 200
    assert "эквивалентность" in response.json()["interpretation"].lower()


def test_results_endpoint_equivalence_requires_margin() -> None:
    client = TestClient(create_app())

    # The equivalence margin is mandatory for the TOST analysis.
    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "equivalence",
            "continuous": {
                "control_mean": 0.0,
                "control_std": 1.0,
                "control_n": 10,
                "treatment_mean": 0.1,
                "treatment_std": 1.0,
                "treatment_n": 10,
            },
        },
    )

    assert response.status_code == 422


def test_results_endpoint_equivalence_requires_continuous_data() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/results",
        json={
            "metric_type": "equivalence",
            "ranked": {
                "control_values": [1.0, 2.0, 3.0],
                "treatment_values": [4.0, 5.0, 6.0],
            },
        },
    )

    assert response.status_code == 422
