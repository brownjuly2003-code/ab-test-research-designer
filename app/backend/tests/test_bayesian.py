import math
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.config import get_settings
from app.backend.app.llm.adapter import LocalOrchestratorAdapter
from app.backend.app.main import create_app
from app.backend.app.services.calculations_service import calculate_experiment_metrics
from app.backend.app.stats.bayesian import (
    bayesian_sample_size_binary,
    bayesian_sample_size_continuous,
)


def _full_payload() -> dict:
    return {
        "project": {
            "project_name": "Checkout redesign",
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
            "baseline_value": 0.035,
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
            "analysis_mode": "bayesian",
            "desired_precision": 0.5,
            "credibility": 0.95,
        },
        "additional_context": {
            "llm_context": "Previous tests showed mixed results.",
        },
    }


def test_binary_bayesian_precision() -> None:
    n = bayesian_sample_size_binary(0.035, desired_precision=0.005)

    assert 10000 < n < 11000


def test_binary_bayesian_larger_precision_needs_fewer_users() -> None:
    n_precise = bayesian_sample_size_binary(0.035, desired_precision=0.005)
    n_relaxed = bayesian_sample_size_binary(0.035, desired_precision=0.01)

    assert n_relaxed < n_precise


def test_continuous_bayesian_precision() -> None:
    n = bayesian_sample_size_continuous(std_dev=12.0, desired_precision=2.0)

    assert 250 < n < 300


@pytest.mark.parametrize("scale", [1e-300, 1e308])
def test_bayesian_mean_precision_is_independent_of_measurement_units(scale: float) -> None:
    # ceil(2 * (10 * 1.959963984540054)^2)
    assert bayesian_sample_size_continuous(scale, scale / 10) == 769


def test_bayesian_precision_preserves_rare_event_variance() -> None:
    # p / precision^2 = 1e20, even though (z / precision)^2 alone overflows.
    size = bayesian_sample_size_binary(1e-300, 1e-160)
    assert size == pytest.approx(2 * 1.959963984540054**2 * 1e20, rel=2e-15)


def test_bayesian_precision_requires_at_least_one_user_per_arm() -> None:
    assert bayesian_sample_size_continuous(1, 1e200) == 1
    assert bayesian_sample_size_binary(0.1, 1e200) == 1


@pytest.mark.parametrize("metric", ["continuous", "ratio", "binary"])
def test_calculate_endpoint_handles_extreme_bayesian_precision(bayesian_client, metric: str) -> None:
    payload = {
        "metric_type": metric, "baseline_value": 0.1 if metric == "binary" else 1e308,
        "std_dev": None if metric == "binary" else 1e308,
        "mde_pct": 5, "alpha": 0.05, "power": 0.8, "expected_daily_traffic": 1000,
        "audience_share_in_test": 1, "variants_count": 2, "traffic_split": [1, 1],
        "analysis_mode": "bayesian", "desired_precision": 1e307,
    }
    response = bayesian_client.post("/api/v1/calculate", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["bayesian_sample_size_per_variant"] == (1 if metric == "binary" else 769)

    payload["desired_precision"] = 1e-200
    response = bayesian_client.post("/api/v1/calculate", json=payload)
    assert response.status_code == 400, response.text
    assert "sample size" in response.text


def test_calculation_service_returns_bayesian_fields_for_binary_mode() -> None:
    result = calculate_experiment_metrics(
        {
            "metric_type": "binary",
            "baseline_value": 0.035,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "analysis_mode": "bayesian",
            "desired_precision": 0.5,
            "credibility": 0.95,
        }
    )

    assert result["results"]["sample_size_per_variant"] > 0
    assert 10000 < result["bayesian_sample_size_per_variant"] < 11000
    assert result["bayesian_credibility"] == pytest.approx(0.95)
    assert result["bayesian_desired_precision"] == 0.5
    assert "credible interval" in result["bayesian_note"]


def test_calculate_endpoint_requires_precision_in_bayesian_mode() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.035,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "analysis_mode": "bayesian",
        },
    )

    assert response.status_code == 422
    assert "desired_precision" in str(response.json()["detail"])


@pytest.fixture
def bayesian_client(monkeypatch, tmp_path):
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "bayesian.sqlite3"))
    monkeypatch.setattr(
        LocalOrchestratorAdapter,
        "request_advice",
        lambda self, payload: {
            "available": False,
            "provider": "local_orchestrator",
            "model": "offline",
            "advice": None,
            "raw_text": None,
            "error": "offline",
            "error_code": "request_error",
        },
    )
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            yield client
    finally:
        get_settings.cache_clear()


def test_analyze_endpoint_propagates_bayesian_calculation(bayesian_client) -> None:
    response = bayesian_client.post("/api/v1/analyze", json=_full_payload())
    assert response.status_code == 200
    calculations = response.json()["calculations"]
    assert 10000 < calculations["bayesian_sample_size_per_variant"] < 11000
    assert calculations["bayesian_credibility"] == pytest.approx(0.95)
    assert "95% credible interval half-width <= 0.5 pp" in calculations["bayesian_note"]


@pytest.mark.parametrize(("metric_type", "unit"), [("binary", "pp"), ("continuous", "units"), ("ratio", "units")])
@pytest.mark.parametrize(
    ("credibility", "credibility_label"),
    [(0.999975, "99.9975"), (math.nextafter(1.0, 0.0), "99.99999999999999")],
)
def test_analyze_and_saved_run_preserve_bayesian_calculation(
    bayesian_client, metric_type, unit, credibility, credibility_label,
) -> None:
    design = _full_payload()
    if metric_type != "binary":
        design["metrics"].update(metric_type=metric_type, baseline_value=40, std_dev=12)
    if metric_type == "ratio":
        design["metrics"].update(numerator_metric_name="revenue", denominator_metric_name="orders")
    desired_precision = 0.123456789
    design["constraints"].update(credibility=credibility, desired_precision=desired_precision)

    response = bayesian_client.post("/api/v1/analyze", json=design)
    assert response.status_code == 200, response.text
    analysis = response.json()
    created = bayesian_client.post("/api/v1/projects", json=design)
    assert created.status_code == 200, created.text
    path = f"/api/v1/projects/{created.json()['id']}/analysis"
    saved = bayesian_client.post(path, json=analysis)
    assert saved.status_code == 200, saved.text
    loaded = bayesian_client.get(f"{path}/{saved.json()['last_analysis_run_id']}")
    assert loaded.status_code == 200, loaded.text

    legacy = {**analysis, "calculations": analysis["calculations"].copy()}
    legacy["calculations"].pop("bayesian_desired_precision", None)
    saved_legacy = bayesian_client.post(path, json=legacy)
    assert saved_legacy.status_code == 200, saved_legacy.text
    loaded_legacy = bayesian_client.get(f"{path}/{saved_legacy.json()['last_analysis_run_id']}")
    assert loaded_legacy.status_code == 200, loaded_legacy.text

    calculations = analysis["calculations"]
    assert f"{credibility_label}% credible interval half-width <= {desired_precision} {unit}" in calculations["bayesian_note"]
    assert calculations["bayesian_credibility"] == credibility
    assert calculations["bayesian_desired_precision"] == desired_precision
    if metric_type == "binary":
        baseline = design["metrics"]["baseline_value"]
        variance = baseline * (1 - baseline)
        half_width = desired_precision / 100
    else:
        variance = design["metrics"]["std_dev"] ** 2
        half_width = desired_precision
    sample_size = calculations["bayesian_sample_size_per_variant"]
    # The two-sided normal tail must reach the target, and one fewer user must miss it.
    assert math.erfc(half_width * math.sqrt(sample_size / (4 * variance))) <= 1 - credibility
    assert math.erfc(half_width * math.sqrt((sample_size - 1) / (4 * variance))) > 1 - credibility
    assert loaded.json()["analysis"]["calculations"] == calculations
    assert loaded_legacy.json()["analysis"]["calculations"]["bayesian_desired_precision"] is None
