import json
import logging
import sys
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.backend.app.main as main_module
from app.backend.app.config import get_settings
from app.backend.app.llm.adapter import LocalOrchestratorAdapter
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.app.routes.system import create_system_router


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
            "baseline_value": 0.042,
            "expected_uplift_pct": 8,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": None,
            "secondary_metrics": ["add_to_cart_rate"],
            "guardrail_metrics": [
                {
                    "name": "Payment error rate",
                    "metric_type": "binary",
                    "baseline_rate": 2.4,
                },
                {
                    "name": "Refund value",
                    "metric_type": "continuous",
                    "baseline_mean": 18.0,
                    "std_dev": 6.5,
                },
            ],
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
            "llm_context": "Previous tests showed mixed results.",
        },
    }


def _continuous_full_payload() -> dict:
    payload = _full_payload()
    payload["metrics"] = {
        "primary_metric_name": "avg_order_value",
        "metric_type": "continuous",
        "baseline_value": 45.0,
        "expected_uplift_pct": 6,
        "mde_pct": 4.4444444444,
        "alpha": 0.05,
        "power": 0.8,
        "std_dev": 12.0,
        "cuped_pre_experiment_std": 12.0,
        "cuped_correlation": 0.5,
        "secondary_metrics": ["revenue_per_user"],
        "guardrail_metrics": [
            {
                "name": "Refund value",
                "metric_type": "continuous",
                "baseline_mean": 18.0,
                "std_dev": 6.5,
            }
        ],
    }
    return payload


def _saved_analysis_payload(
    *,
    metric_type: str = "binary",
    total_sample_size: int = 200,
    estimated_duration_days: int = 10,
    executive_summary: str = "Summary",
    warning_codes: list[str] | None = None,
    assumptions: list[str] | None = None,
    risk_highlights: dict[str, list[str]] | None = None,
    recommendation_highlights: dict[str, list[str]] | None = None,
) -> dict:
    sample_size_per_variant = total_sample_size // 2
    baseline_value = 0.042 if metric_type == "binary" else 45.0
    primary_metric = "purchase_conversion" if metric_type == "binary" else "avg_order_value"
    resolved_warning_codes = warning_codes if warning_codes is not None else ["SEASONALITY_PRESENT"]
    resolved_assumptions = assumptions if assumptions is not None else ["Baseline is stable"]
    resolved_risks = risk_highlights if risk_highlights is not None else {
        "statistical": ["Power tradeoff"],
        "product": ["Expected result depends on user behavior."],
        "technical": ["legacy event logging"],
        "operational": ["tracking quality"],
    }
    resolved_recommendations = recommendation_highlights if recommendation_highlights is not None else {
        "before_launch": ["Verify tracking"],
        "during_test": ["Watch SRM"],
        "after_test": ["Segment the result"],
    }

    return {
        "calculations": {
            "calculation_summary": {
                "metric_type": metric_type,
                "baseline_value": baseline_value,
                "mde_pct": 5,
                "mde_absolute": 0.0021 if metric_type == "binary" else 2.0,
                "alpha": 0.05,
                "power": 0.8,
            },
            "results": {
                "sample_size_per_variant": sample_size_per_variant,
                "total_sample_size": total_sample_size,
                "effective_daily_traffic": 5000,
                "estimated_duration_days": estimated_duration_days,
            },
            "assumptions": resolved_assumptions,
            "warnings": [
                {
                    "code": code,
                    "severity": "medium",
                    "message": f"{code} may affect the result.",
                    "source": "rules_engine",
                }
                for code in resolved_warning_codes
            ],
        },
        "report": {
            "executive_summary": executive_summary,
            "calculations": {
                "sample_size_per_variant": sample_size_per_variant,
                "total_sample_size": total_sample_size,
                "estimated_duration_days": estimated_duration_days,
                "assumptions": resolved_assumptions,
            },
            "experiment_design": {
                "variants": [
                    {"name": "Control", "description": "current"},
                    {"name": "Treatment", "description": "candidate"},
                ],
                "randomization_unit": "user",
                "traffic_split": [50, 50],
                "target_audience": "new users on web",
                "inclusion_criteria": "new users only",
                "exclusion_criteria": "internal staff",
                "recommended_duration_days": estimated_duration_days,
                "stopping_conditions": ["planned duration reached"],
            },
            "metrics_plan": {
                "primary": [primary_metric],
                "secondary": ["add_to_cart_rate"],
                "guardrail": ["payment_error_rate"],
                "diagnostic": ["assignment_rate"],
            },
            "guardrail_metrics": [
                {
                    "name": "Payment error rate",
                    "metric_type": "binary",
                    "baseline": 2.4,
                    "detectable_mde_pp": 0.321,
                    "note": "Can detect a 0.321 pp change",
                }
            ],
            "risks": resolved_risks,
            "recommendations": resolved_recommendations,
            "open_questions": ["Will mobile respond differently?"],
        },
        "advice": {
            "available": True,
            "provider": "local_orchestrator",
            "model": "offline",
            "advice": {
                "brief_assessment": "Feasible with monitoring.",
                "key_risks": ["Tracking quality"],
                "design_improvements": ["Validate assignment logging"],
                "metric_recommendations": ["Track checkout step completion"],
                "interpretation_pitfalls": ["Do not stop early"],
                "additional_checks": ["Verify exposure balance"],
            },
            "raw_text": None,
            "error": None,
            "error_code": None,
        },
    }


def _saved_observed_results(metric_type: str = "binary") -> dict:
    if metric_type == "continuous":
        return {
            "request": {
                "metric_type": "continuous",
                "continuous": {
                    "control_mean": 45.0,
                    "control_std": 12.0,
                    "control_n": 200,
                    "treatment_mean": 47.2,
                    "treatment_std": 12.3,
                    "treatment_n": 205,
                    "alpha": 0.05,
                },
            },
            "analysis": {
                "metric_type": "continuous",
                "observed_effect": 2.2,
                "observed_effect_relative": 4.89,
                "control_rate": None,
                "treatment_rate": None,
                "ci_lower": 0.4,
                "ci_upper": 4.0,
                "ci_level": 0.95,
                "p_value": 0.03,
                "test_statistic": 2.17,
                "is_significant": True,
                "power_achieved": 0.71,
                "verdict": "Ship candidate",
                "interpretation": "Treatment is above control.",
            },
            "saved_at": "2026-03-07T13:15:00Z",
        }

    return {
        "request": {
            "metric_type": "binary",
            "binary": {
                "control_conversions": 410,
                "control_users": 10000,
                "treatment_conversions": 472,
                "treatment_users": 10020,
                "alpha": 0.05,
            },
        },
        "analysis": {
            "metric_type": "binary",
            "observed_effect": 0.62,
            "observed_effect_relative": 15.12,
            "control_rate": 0.041,
            "treatment_rate": 0.0472,
            "ci_lower": 0.12,
            "ci_upper": 1.11,
            "ci_level": 0.95,
            "p_value": 0.018,
            "test_statistic": 2.36,
            "is_significant": True,
            "power_achieved": 0.83,
            "verdict": "Ship candidate",
            "interpretation": "Treatment beat control.",
        },
        "saved_at": "2026-03-07T13:15:00Z",
    }


def _create_saved_project(
    client: TestClient,
    name: str,
    *,
    metric_type: str = "binary",
    total_sample_size: int = 200,
    estimated_duration_days: int = 10,
    warning_codes: list[str] | None = None,
    assumptions: list[str] | None = None,
    risk_highlights: dict[str, list[str]] | None = None,
    recommendation_highlights: dict[str, list[str]] | None = None,
) -> dict:
    payload = _full_payload() if metric_type == "binary" else _continuous_full_payload()
    payload["project"]["project_name"] = name
    payload["additional_context"]["observed_results"] = _saved_observed_results(metric_type)
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200

    analysis = client.post(
        f"/api/v1/projects/{created.json()['id']}/analysis",
        json=_saved_analysis_payload(
            metric_type=metric_type,
            total_sample_size=total_sample_size,
            estimated_duration_days=estimated_duration_days,
            executive_summary=f"{name} summary",
            warning_codes=warning_codes,
            assumptions=assumptions,
            risk_highlights=risk_highlights,
            recommendation_highlights=recommendation_highlights,
        ),
    )
    assert analysis.status_code == 200
    return created.json()


def test_calculate_endpoint_returns_deterministic_payload() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
        },
    )

    assert response.status_code == 200
    assert response.json()["calculation_summary"]["metric_type"] == "binary"
    assert response.json()["bonferroni_note"] is None
    assert response.headers["x-request-id"]
    assert float(response.headers["x-process-time-ms"]) >= 0


@pytest.mark.parametrize(("baseline", "mde_pct", "expected"), [
    (1e-180, 20.0, 6.594044700563715e182),
    (1 - 2**-53, 75 * 2**-53, 2.7383170342771205e17),
])
def test_calculate_rare_binary_outcome_with_unequal_allocation(
    baseline: float, mde_pct: float, expected: float,
) -> None:
    # Pooled z-test sizing evaluated at 260 decimal digits for a 4:1 allocation.
    response = TestClient(create_app()).post("/api/v1/calculate", json=_cluster_calculate_body(
        baseline_value=baseline, mde_pct=mde_pct, traffic_split=[4, 1], randomization_unit="user",
    ))
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert results["sample_size_per_variant"] == pytest.approx(expected, rel=3e-14)
    assert results["total_sample_size"] == 2 * results["sample_size_per_variant"]


def test_calculate_rejects_unrepresentable_binary_sample_size() -> None:
    response = TestClient(create_app()).post("/api/v1/calculate", json=_cluster_calculate_body(
        baseline_value=1e-308, mde_pct=10.0, randomization_unit="user",
    ))
    assert response.status_code == 400
    assert "sample size" in response.text


def test_design_and_exports_preserve_small_guardrail_effects() -> None:
    client = TestClient(create_app())
    project = _full_payload()
    project["metrics"]["mde_pct"] = 0.0001
    binary, continuous = project["metrics"]["guardrail_metrics"]
    binary["baseline_rate"] = 1e-5
    continuous["std_dev"] = 1e-6
    response = client.post("/api/v1/design", json=project, headers={"Accept-Language": "ru"})
    assert response.status_code == 200, response.text
    report = response.json()
    binary, continuous = report["guardrail_metrics"]
    pp = binary["detectable_mde_pp"]
    absolute = continuous["detectable_mde_absolute"]
    assert 0 < pp < 1e-6
    assert 0 < absolute < 1e-10
    assert format(pp, ".3g").replace(".", ",") in binary["note"]
    assert format(absolute, ".4g").replace(".", ",") in continuous["note"]
    for endpoint in ("markdown", "html"):
        exported = client.post(f"/api/v1/export/{endpoint}", json=report)
        assert exported.status_code == 200
        content = exported.json()["content"]
        assert str(pp) in content and str(absolute) in content


def test_calculate_endpoint_warns_for_cluster_randomization_unit() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "randomization_unit": "cluster",
        },
    )

    assert response.status_code == 200
    codes = {warning["code"] for warning in response.json()["warnings"]}
    assert "CLUSTER_RANDOMIZATION" in codes


def _cluster_calculate_body(**overrides: object) -> dict:
    body = {
        "metric_type": "binary",
        "baseline_value": 0.042,
        "mde_pct": 5,
        "alpha": 0.05,
        "power": 0.8,
        "expected_daily_traffic": 12000,
        "audience_share_in_test": 0.6,
        "traffic_split": [50, 50],
        "variants_count": 2,
        "randomization_unit": "cluster",
        "avg_cluster_size": 100,
        "icc": 0.02,
    }
    body.update(overrides)
    return body


def test_calculate_endpoint_inflates_sizing_for_cluster_design() -> None:
    client = TestClient(create_app())

    base = client.post(
        "/api/v1/calculate", json=_cluster_calculate_body(randomization_unit="user")
    ).json()
    response = client.post("/api/v1/calculate", json=_cluster_calculate_body())

    assert response.status_code == 200
    body = response.json()
    assert body["design_effect"] == pytest.approx(2.98, abs=1e-4)
    assert body["avg_cluster_size"] == 100
    assert body["icc"] == 0.02
    assert body["clusters_per_variant"] >= 1
    # DEFF 2.98 inflates the individual-level per-arm size (roughly threefold).
    assert body["results"]["sample_size_per_variant"] > base["results"]["sample_size_per_variant"]
    assert "CLUSTER_RANDOMIZATION" in {w["code"] for w in body["warnings"]}


def test_calculate_cluster_at_exact_day_boundary() -> None:
    # The continuous design needs 100 per arm. DEFF 1.1 gives exactly 55 pairs.
    response = TestClient(create_app()).post(
        "/api/v1/calculate",
        json=_cluster_calculate_body(
            metric_type="continuous", baseline_value=100, std_dev=12.6, mde_pct=5,
            avg_cluster_size=2, icc=0.1, expected_daily_traffic=22, audience_share_in_test=1,
        ),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["results"]["sample_size_per_variant"] == 110
    assert body["results"]["total_sample_size"] == 220
    assert body["clusters_per_variant"] == 55
    assert body["results"]["estimated_duration_days"] == 10


def test_calculate_endpoint_rejects_icc_out_of_range() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/calculate", json=_cluster_calculate_body(icc=1.5))
    assert response.status_code == 422


def test_calculate_endpoint_rejects_cluster_size_below_one() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/calculate", json=_cluster_calculate_body(avg_cluster_size=0.5))
    assert response.status_code == 422


def test_design_endpoint_reports_cluster_design_effect() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["setup"]["randomization_unit"] = "cluster"
    payload["setup"]["avg_cluster_size"] = 50
    payload["setup"]["icc"] = 0.05

    baseline = client.post("/api/v1/design", json=_full_payload()).json()
    response = client.post("/api/v1/design", json=payload)

    assert response.status_code == 200
    calculations = response.json()["calculations"]
    assert calculations["design_effect"] == pytest.approx(3.45, abs=1e-4)
    assert calculations["clusters_per_variant"] >= 1
    assert calculations["sample_size_per_variant"] > baseline["calculations"]["sample_size_per_variant"]


def test_calculate_endpoint_returns_cuped_fields_for_continuous_metric() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "continuous",
            "baseline_value": 45.0,
            "std_dev": 12.0,
            "mde_pct": 4.4444444444,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 10000,
            "audience_share_in_test": 1.0,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "cuped_pre_experiment_std": 12.0,
            "cuped_correlation": 0.5,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["cuped_std"] == 10.3923
    assert payload["cuped_variance_reduction_pct"] == 25.0
    assert payload["cuped_sample_size_per_variant"] < payload["results"]["sample_size_per_variant"]
    assert payload["cuped_duration_days"] <= payload["results"]["estimated_duration_days"]


def test_calculate_preserves_small_cuped_estimates_and_sign() -> None:
    response = TestClient(create_app()).post("/api/v1/calculate", json={
        "metric_type": "continuous", "baseline_value": 1e-4, "std_dev": 1.2e-5,
        "mde_pct": 5, "alpha": 0.05, "power": 0.8, "expected_daily_traffic": 100,
        "audience_share_in_test": 1, "traffic_split": [50, 50], "variants_count": 2,
        "cuped_pre_experiment_std": 12.0, "cuped_correlation": -0.01,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cuped_std"] == pytest.approx(1.2e-5 * 0.9999**0.5, rel=1e-14, abs=0)
    assert body["cuped_theta"] == pytest.approx(-1e-8, rel=1e-14, abs=0)
    assert body["cuped_variance_reduction_pct"] == pytest.approx(0.01)


def _count_calculate_body(exposure_per_user: float) -> dict:
    return {
        "metric_type": "count",
        "baseline_value": 0.3,
        "mde_pct": 20,
        "alpha": 0.05,
        "power": 0.8,
        "exposure_per_user": exposure_per_user,
        "expected_daily_traffic": 12000,
        "audience_share_in_test": 1.0,
        "traffic_split": [50, 50],
        "variants_count": 2,
    }


def test_calculate_endpoint_plans_count_metric_via_poisson() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/calculate", json=_count_calculate_body(1.0))

    assert response.status_code == 200
    payload = response.json()
    assert payload["calculation_summary"]["metric_type"] == "count"
    # Count has one implicit plan: the conditional Poisson rate test resolved at the service.
    assert payload["calculation_summary"]["planned_test"] == "poisson_rate"
    assert payload["results"]["sample_size_per_variant"] > 0
    assert payload["results"]["estimated_duration_days"] > 0


@pytest.mark.parametrize(("baseline", "exposure", "mde", "expected", "description"), [
    (1e308, 1e-308, 20, 431, "4.30909e-306 exposure units"),
    (0.3, 1.0, 1e-14, 5.232586489566059e33, "1/2 + 2.5e-17"),
])
def test_count_plan_preserves_small_exposure_and_effect_in_assumptions(
    baseline: float, exposure: float, mde: float, expected: float, description: str,
) -> None:
    body = {**_count_calculate_body(exposure), "baseline_value": baseline, "mde_pct": mde}
    response = TestClient(create_app()).post("/api/v1/calculate", json=body)
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["results"]["sample_size_per_variant"] == pytest.approx(expected, rel=2e-15)
    assert description in plan["assumptions"][0]


def test_calculate_endpoint_count_exposure_per_user_scales_sample_size() -> None:
    client = TestClient(create_app())

    unit = client.post("/api/v1/calculate", json=_count_calculate_body(1.0)).json()
    doubled = client.post("/api/v1/calculate", json=_count_calculate_body(2.0)).json()

    # Twice the exposure per user halves the required users per variant (same event budget).
    unit_n = unit["results"]["sample_size_per_variant"]
    doubled_n = doubled["results"]["sample_size_per_variant"]
    assert doubled_n == pytest.approx(unit_n / 2, abs=1)


def test_calculate_endpoint_rejects_non_positive_count_baseline() -> None:
    client = TestClient(create_app())
    body = _count_calculate_body(1.0)
    body["baseline_value"] = 0

    response = client.post("/api/v1/calculate", json=body)

    assert response.status_code == 422


def test_compare_multi_two_projects() -> None:
    client = TestClient(create_app())
    first_project = _create_saved_project(
        client,
        "Checkout baseline",
        total_sample_size=220,
        estimated_duration_days=9,
        warning_codes=["SEASONALITY_PRESENT", "LOW_TRAFFIC"],
        assumptions=["Baseline is stable", "Traffic split holds"],
    )
    second_project = _create_saved_project(
        client,
        "Checkout challenger",
        total_sample_size=300,
        estimated_duration_days=12,
        warning_codes=["LOW_TRAFFIC", "LONG_DURATION"],
        assumptions=["Baseline is stable", "New checkout keeps load time"],
        recommendation_highlights={
            "before_launch": ["Verify tracking"],
            "during_test": ["Watch SRM"],
            "after_test": ["Segment by device"],
        },
    )

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": [first_project["id"], second_project["id"]]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert [item["project_name"] for item in payload["projects"]] == [
        "Checkout baseline",
        "Checkout challenger",
    ]
    assert payload["shared_warnings"] == ["LOW_TRAFFIC"]
    assert payload["shared_assumptions"] == ["Baseline is stable"]
    assert payload["sample_size_range"] == {"min": 220, "max": 300, "median": 260.0}
    assert payload["duration_range"] == {"min": 9, "max": 12, "median": 10.5}
    assert payload["metric_types_used"] == ["binary"]
    assert payload["projects"][0]["sensitivity"]["current_power"] == 0.8
    assert payload["projects"][0]["observed_results"]["metric_type"] == "binary"
    assert any("Watch SRM" in item for item in payload["recommendation_highlights"])


def test_compare_multi_three_projects() -> None:
    client = TestClient(create_app())
    first_project = _create_saved_project(
        client,
        "Baseline",
        total_sample_size=200,
        estimated_duration_days=8,
        warning_codes=["LOW_TRAFFIC"],
        assumptions=["Baseline is stable", "Traffic split holds"],
    )
    second_project = _create_saved_project(
        client,
        "Variant A",
        total_sample_size=260,
        estimated_duration_days=10,
        warning_codes=["LOW_TRAFFIC", "LONG_DURATION"],
        assumptions=["Baseline is stable", "Tracking is stable"],
    )
    third_project = _create_saved_project(
        client,
        "Variant B",
        total_sample_size=320,
        estimated_duration_days=13,
        warning_codes=["LOW_TRAFFIC", "METRIC_DRIFT"],
        assumptions=["Baseline is stable", "Audience mix stays stable"],
    )

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": [first_project["id"], second_project["id"], third_project["id"]]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["projects"]) == 3
    assert payload["shared_warnings"] == ["LOW_TRAFFIC"]
    assert payload["shared_assumptions"] == ["Baseline is stable"]
    assert payload["unique_per_project"][third_project["id"]]["warnings"] == ["METRIC_DRIFT"]
    assert payload["unique_per_project"][third_project["id"]]["assumptions"] == ["Audience mix stays stable"]


def test_compare_multi_five_projects() -> None:
    client = TestClient(create_app())
    project_ids = [
        _create_saved_project(
            client,
            f"Project {index + 1}",
            total_sample_size=200 + (index * 40),
            estimated_duration_days=8 + index,
        )["id"]
        for index in range(5)
    ]

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": project_ids},
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["projects"]) == 5
    assert payload["sample_size_range"] == {"min": 200, "max": 360, "median": 280}
    assert payload["duration_range"] == {"min": 8, "max": 12, "median": 10}


def test_compare_multi_six_422() -> None:
    client = TestClient(create_app())
    project_ids = [
        _create_saved_project(client, f"Project {index + 1}")["id"]
        for index in range(6)
    ]

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": project_ids},
    )

    assert response.status_code == 422


def test_compare_multi_single_422() -> None:
    client = TestClient(create_app())
    project_id = _create_saved_project(client, "Only project")["id"]

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": [project_id]},
    )

    assert response.status_code == 422


def test_compare_multi_mixed_metric_types() -> None:
    client = TestClient(create_app())
    binary_project = _create_saved_project(client, "Binary project", metric_type="binary")
    continuous_project = _create_saved_project(
        client,
        "Continuous project",
        metric_type="continuous",
        total_sample_size=420,
        estimated_duration_days=16,
    )

    response = client.post(
        "/api/v1/projects/compare",
        json={"project_ids": [binary_project["id"], continuous_project["id"]]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metric_types_used"] == ["binary", "continuous"]
    assert "Mixed metric types — direct effect comparison not meaningful" in payload["shared_warnings"]
    assert payload["projects"][1]["observed_results"]["metric_type"] == "continuous"


def test_calculate_endpoint_rejects_degenerate_cuped_correlation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "continuous",
            "baseline_value": 45.0,
            "std_dev": 12.0,
            "mde_pct": 4.4444444444,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 10000,
            "audience_share_in_test": 1.0,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "cuped_pre_experiment_std": 12.0,
            "cuped_correlation": 1.0,
        },
    )

    assert response.status_code == 422
    assert "less than 1" in str(response.json()["detail"])


def test_calculate_endpoint_surfaces_bonferroni_note_for_multivariant_design() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [34, 33, 33],
            "variants_count": 3,
        },
    )

    assert response.status_code == 200
    assert response.json()["bonferroni_note"] is not None


def test_sensitivity_binary() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/sensitivity",
        json={
            "metric_type": "binary",
            "baseline_rate": 3.5,
            "mde_values": [0.5, 1.0],
            "power_values": [0.8, 0.9],
            "daily_traffic": 10000,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert len(data["cells"]) == 4
    assert all("sample_size_per_variant" in cell for cell in data["cells"])


def test_sensitivity_ratio() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/sensitivity",
        json={
            "metric_type": "ratio",
            "baseline_mean": 2.5,
            "std_dev": 4.0,
            "mde_values": [0.1, 0.25],
            "power_values": [0.8, 0.9],
            "daily_traffic": 10000,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert len(data["cells"]) == 4
    assert all("sample_size_per_variant" in cell for cell in data["cells"])
    # Ratio sizing reuses the delta-method-linearized continuous formula, so a larger MDE (in the
    # same absolute ratio units) should never need a larger sample than a smaller one at equal power.
    by_mde = {cell["mde"]: cell["sample_size_per_variant"] for cell in data["cells"] if cell["power"] == 0.8}
    assert by_mde[0.25] < by_mde[0.1]


def test_sensitivity_ratio_requires_positive_baseline_mean() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/sensitivity",
        json={"metric_type": "ratio", "baseline_mean": 0, "std_dev": 4.0},
    )

    assert response.status_code == 422


def test_sensitivity_ratio_requires_positive_std_dev() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/sensitivity",
        json={"metric_type": "ratio", "baseline_mean": 2.5, "std_dev": 0},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(("metric", "options", "baseline", "grid_inputs", "grid_mde"), [
    ("binary", {}, 0.2, {"baseline_rate": 20}, 5),
    ("binary", {"planned_test": "fisher_exact"}, 0.2, {"baseline_rate": 20}, 5),
    ("continuous", {"planned_test": "mann_whitney"}, 20, {"baseline_mean": 20, "std_dev": 7}, 1),
    ("continuous", {"planned_test": "tost", "equivalence_margin_pct": 3}, 20,
     {"baseline_mean": 20, "std_dev": 7}, 1),
    ("ratio", {"randomization_unit": "cluster", "avg_cluster_size": 8, "icc": 0.25},
     2.5, {"baseline_mean": 2.5, "std_dev": 4}, 0.125),
    ("count", {"exposure_per_user": 3}, 4, {"baseline_rate": 4}, 5),
])
def test_sensitivity_cell_matches_calculated_design(
    metric: str, options: dict, baseline: float, grid_inputs: dict, grid_mde: float,
) -> None:
    client = TestClient(create_app())
    design = {
        "metric_type": metric, "baseline_value": baseline, "mde_pct": 5, "power": 0.85, "alpha": 0.05,
        "traffic_split": [70, 20, 10], "variants_count": 3, "expected_daily_traffic": 2000,
        "audience_share_in_test": 0.4, "std_dev": grid_inputs.get("std_dev"), **options,
    }
    grid = {
        "metric_type": metric, "power_values": [0.85], "mde_values": [grid_mde], "variants": 3,
        "traffic_split": [0.7, 0.2, 0.1], "daily_traffic": 2000, "audience_share": 0.4,
        **grid_inputs, **options,
    }
    if options:
        allocations = {"holdout_fraction": 0.2, "mutually_exclusive_experiments": 2}
        design.update(allocations)
        grid.update(allocations)
    calculated = client.post("/api/v1/calculate", json=design)
    assert calculated.status_code == 200, calculated.text
    expected = calculated.json()["results"]
    response = client.post("/api/v1/sensitivity", json=grid)
    assert response.status_code == 200, response.text
    assert response.json()["cells"] == [{
        "mde": grid_mde, "power": 0.85,
        "sample_size_per_variant": expected["sample_size_per_variant"],
        "duration_days": expected["estimated_duration_days"],
    }]


def test_simulate_bandit_endpoint_returns_allocation_and_regret_curve() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/simulate/bandit",
        json={"arm_rates": [0.05, 0.12], "horizon": 400, "num_simulations": 200, "seed": 7},
    )

    assert response.status_code == 200
    data = response.json()
    assert len(data["arm_allocation"]) == 2
    assert data["best_arm_index"] == 1
    assert data["horizon"] == 400
    assert data["regret_curve"][-1]["step"] == 400
    # Thompson sampling converges on the better arm and beats a uniform split.
    assert data["best_arm_allocation"] > 0.5
    assert data["final_bandit_regret"] < data["final_uniform_regret"]


def test_simulate_bandit_rejects_out_of_range_rates() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/simulate/bandit",
        json={"arm_rates": [0.5, 1.5], "horizon": 100},
    )

    assert response.status_code == 422


def test_assignment_preview_returns_balanced_distribution() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/assignment/preview",
        json={"seed": "exp-1", "num_variations": 2, "sample_size": 2000},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["sample_size"] == 2000
    assert data["in_experiment_fraction"] == 1.0
    assert sum(bucket["count"] for bucket in data["distribution"]) == 2000
    assert all(0.45 <= bucket["fraction"] <= 0.55 for bucket in data["distribution"])
    assert len(data["sample_assignments"]) == 25


def test_assignment_preview_rejects_single_variation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/assignment/preview",
        json={"seed": "exp-1", "num_variations": 1, "sample_size": 100},
    )

    assert response.status_code == 422


def test_experiment_assign_returns_growthbook_compatible_result() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Assign me")

    response = client.post(
        f"/api/v1/experiments/{project['id']}/assign",
        json={"user_id": "user-99"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["experiment_id"] == project["id"]
    assert data["seed"] == project["id"]
    assert data["num_variations"] == 2
    assert data["weights"] == [0.5, 0.5]
    assert data["coverage"] == 1.0
    assert data["variation_index"] in (0, 1)
    assert data["in_experiment"] is True
    gb = data["growthbook"]
    assert gb["key"] == project["id"]
    assert gb["hashAttribute"] == "id"
    assert gb["hashValue"] == "user-99"
    assert gb["variationId"] == data["variation_index"]


def test_experiment_assign_is_deterministic() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Sticky assign")

    first = client.post(f"/api/v1/experiments/{project['id']}/assign", json={"user_id": "stable"})
    second = client.post(f"/api/v1/experiments/{project['id']}/assign", json={"user_id": "stable"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()


def test_experiment_assign_is_not_sticky_without_a_recorded_exposure() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Fresh assign")

    response = client.post(f"/api/v1/experiments/{project['id']}/assign", json={"user_id": "fresh-user"})

    assert response.status_code == 200
    assert response.json()["sticky"] is False


def test_experiment_assign_is_sticky_to_a_recorded_exposure() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Sticky to exposure")

    # Record an exposure at variation 1; the assignment must then honour it (sticky).
    exposure = client.post(
        f"/api/v1/experiments/{project['id']}/exposures",
        json={"exposures": [{"user_id": "u-sticky", "variation_index": 1}]},
    )
    assert exposure.status_code == 200

    response = client.post(f"/api/v1/experiments/{project['id']}/assign", json={"user_id": "u-sticky"})

    assert response.status_code == 200
    data = response.json()
    assert data["sticky"] is True
    assert data["variation_index"] == 1
    assert data["in_experiment"] is True
    assert data["growthbook"]["variationId"] == 1
    assert data["growthbook"]["inExperiment"] is True


def test_experiment_assign_keeps_a_recorded_holdout_outside_the_experiment() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Recorded holdout")
    experiment = f"/api/v1/experiments/{project['id']}"
    user = {"user_id": "held-back"}
    recorded = client.post(f"{experiment}/holdout", json={"holdout": [user]})
    assert recorded.status_code == 200
    assert recorded.json()["recorded"] == 1

    response = client.post(f"{experiment}/assign", json=user)
    assert response.status_code == 200
    data = response.json()
    assert data["sticky"] is True
    assert data["variation_index"] == -1
    assert data["in_experiment"] is False
    assert data["growthbook"]["inExperiment"] is False
    assert data["growthbook"]["variationId"] == 0


def test_experiment_assign_respects_mutual_exclusion_namespace() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["project"]["project_name"] = "Namespaced exp"
    payload["setup"]["namespace"] = {"id": "checkout", "range_start": 0.0, "range_end": 0.5}
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]

    excluded = 0
    for index in range(80):
        data = client.post(
            f"/api/v1/experiments/{project_id}/assign", json={"user_id": f"ns-{index}"}
        ).json()
        if data["namespace_excluded"]:
            excluded += 1
            assert data["in_experiment"] is False
            assert data["variation_index"] == -1
    assert excluded > 0  # some users fall outside the [0, 0.5) namespace slot


def test_experiment_assign_evaluates_targeting_rules() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["project"]["project_name"] = "Targeted exp"
    payload["setup"]["targeting_rules"] = [{"attribute": "country", "operator": "equals", "value": "US"}]
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]

    matched = client.post(
        f"/api/v1/experiments/{project_id}/assign",
        json={"user_id": "u-1", "attributes": {"country": "US"}},
    ).json()
    assert matched["in_experiment"] is True
    assert matched["targeting_excluded"] is False

    unmatched = client.post(
        f"/api/v1/experiments/{project_id}/assign",
        json={"user_id": "u-1", "attributes": {"country": "CA"}},
    ).json()
    assert unmatched["in_experiment"] is False
    assert unmatched["targeting_excluded"] is True


def test_experiment_assign_returns_404_for_unknown_experiment() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/experiments/does-not-exist/assign",
        json={"user_id": "user-1"},
    )

    assert response.status_code == 404


def test_ingest_exposures_dedups_and_summary_reports_counts() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Ingest exposures")

    exposures = client.post(
        f"/api/v1/experiments/{project['id']}/exposures",
        json={
            "exposures": [
                {"user_id": "u1", "variation_index": 0},
                {"user_id": "u2", "variation_index": 1},
                {"user_id": "u1", "variation_index": 0},
            ]
        },
    )
    assert exposures.status_code == 200
    assert exposures.json() == {"received": 3, "recorded": 2, "deduplicated": 1}

    conversions = client.post(
        f"/api/v1/experiments/{project['id']}/conversions",
        json={
            "conversions": [
                {"user_id": "u1", "metric": "purchase", "value": 1.0, "idempotency_key": "k1"},
                {"user_id": "u1", "metric": "purchase", "value": 1.0, "idempotency_key": "k1"},
            ]
        },
    )
    assert conversions.status_code == 200
    assert conversions.json() == {"received": 2, "recorded": 1, "deduplicated": 1}

    summary = client.get(f"/api/v1/experiments/{project['id']}/ingestion")
    assert summary.status_code == 200
    data = summary.json()
    assert data["exposures_total"] == 2
    assert data["conversions_total"] == 1
    assert {bucket["variation_index"]: bucket["count"] for bucket in data["exposure_counts"]} == {0: 1, 1: 1}


def test_ingest_accepts_event_time_and_rejects_invalid_occurred_at() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Ingest event-time")

    # A client event time (occurred_at) is accepted on both exposures and conversions (P4.1).
    accepted = client.post(
        f"/api/v1/experiments/{project['id']}/exposures",
        json={
            "exposures": [
                {"user_id": "u1", "variation_index": 0, "occurred_at": "2026-05-01T12:00:00+00:00"}
            ]
        },
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"received": 1, "recorded": 1, "deduplicated": 0}

    conversions = client.post(
        f"/api/v1/experiments/{project['id']}/conversions",
        json={
            "conversions": [
                {"user_id": "u1", "metric": "purchase", "occurred_at": "2026-05-01T13:00:00Z"}
            ]
        },
    )
    assert conversions.status_code == 200

    # A non-timestamp occurred_at is rejected at the API boundary.
    rejected = client.post(
        f"/api/v1/experiments/{project['id']}/exposures",
        json={
            "exposures": [
                {"user_id": "u2", "variation_index": 0, "occurred_at": "not-a-timestamp"}
            ]
        },
    )
    assert rejected.status_code == 422


def test_ingest_exposures_returns_404_for_unknown_experiment() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/experiments/missing/exposures",
        json={"exposures": [{"user_id": "u1", "variation_index": 0}]},
    )

    assert response.status_code == 404


def test_ingestion_summary_returns_404_for_unknown_experiment() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/experiments/missing/ingestion")

    assert response.status_code == 404


def test_ingest_exposures_rejects_empty_batch() -> None:
    client = TestClient(create_app())
    project = _create_saved_project(client, "Empty exposures batch")

    response = client.post(
        f"/api/v1/experiments/{project['id']}/exposures",
        json={"exposures": []},
    )

    assert response.status_code == 422


def test_design_endpoint_builds_report_without_llm() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/design", json=_full_payload())

    assert response.status_code == 200
    assert response.json()["metrics_plan"]["primary"] == ["purchase_conversion"]


@pytest.mark.parametrize("endpoint", ["/api/v1/design", "/api/v1/analyze"])
@pytest.mark.parametrize("metrics,setup,message", [
    # alpha'=.0008/9 is below the validated sequential sizing domain.
    ({"alpha": 0.0008}, {"variants_count": 10, "traffic_split": [10] * 10}, "per-comparison alpha"),
    ({"power": 0.9999995}, {}, "power up to"),
])
def test_design_and_analyze_report_sequential_domain_as_validation_error(
    endpoint: str, metrics: dict, setup: dict, message: str,
) -> None:
    # The handlers build CalculationRequest themselves; its cross-field
    # sequential check must surface as the 422 /api/v1/calculate returns, not
    # as the generic 400 "Invalid value" production gives a stray ValueError.
    client = TestClient(create_app())
    payload = _full_payload()
    payload["metrics"].update(metrics)
    payload["setup"].update(setup)
    payload["constraints"]["n_looks"] = 1
    assert client.post("/api/v1/design", json=payload).status_code == 200

    payload["constraints"]["n_looks"] = 3
    response = client.post(endpoint, json=payload)

    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == "validation_error"
    assert message in response.text



@pytest.mark.parametrize("endpoint", ["/api/v1/design", "/api/v1/analyze"])
def test_validation_error_with_non_finite_input_stays_422(endpoint: str) -> None:
    # Codex audit 2026-11-20: Python's JSON parser reads 1e309 as inf and NaN as nan. The
    # rejected input then sits in exc.errors(), which the JSON response refused, so the
    # 422 surfaced as a stray ValueError (400, internal message) instead.
    client = TestClient(create_app())
    payload = _full_payload()
    payload["metrics"]["power"] = 0.9999995
    payload["constraints"]["n_looks"] = 3
    body = json.dumps(payload).replace('"std_dev": null', '"std_dev": 1e309', 1)
    assert '"std_dev": 1e309' in body
    response = client.post(endpoint, content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["input"]["std_dev"] == "inf"

    payload = _full_payload()
    body = json.dumps(payload).replace('"alpha": 0.05', '"alpha": NaN', 1)
    response = client.post(endpoint, content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["input"] == "nan"

def test_design_endpoint_accepts_holdout_and_mutual_exclusion_constraints() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["constraints"]["holdout_fraction"] = 0.25
    payload["constraints"]["mutually_exclusive_experiments"] = 2

    response = client.post("/api/v1/design", json=payload)

    assert response.status_code == 200


def _ratio_full_payload() -> dict:
    payload = _full_payload()
    payload["metrics"] = {
        "primary_metric_name": "ad_ctr",
        "metric_type": "ratio",
        "baseline_value": 0.05,
        "expected_uplift_pct": 6,
        "mde_pct": 5,
        "alpha": 0.05,
        "power": 0.8,
        "std_dev": 0.09,
        "numerator_metric_name": "ad_clicks",
        "denominator_metric_name": "ad_impressions",
        "secondary_metrics": [],
        "guardrail_metrics": [],
    }
    return payload


def test_design_endpoint_sizes_ratio_metric_by_delta_method() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/design", json=_ratio_full_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["metrics_plan"]["primary"] == ["ad_ctr"]
    assert body["calculations"]["sample_size_per_variant"] > 0


def test_design_endpoint_rejects_ratio_without_std_dev() -> None:
    client = TestClient(create_app())
    payload = _ratio_full_payload()
    payload["metrics"]["std_dev"] = None

    response = client.post("/api/v1/design", json=payload)

    assert response.status_code == 422


def _count_full_payload() -> dict:
    payload = _full_payload()
    payload["metrics"] = {
        "primary_metric_name": "errors_per_session",
        "metric_type": "count",
        "baseline_value": 0.3,
        "expected_uplift_pct": 20,
        "mde_pct": 20,
        "alpha": 0.05,
        "power": 0.8,
        "exposure_per_user": 2.0,
        "secondary_metrics": [],
        "guardrail_metrics": [],
    }
    return payload


def test_design_endpoint_plans_count_metric_end_to_end() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/design", json=_count_full_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["metrics_plan"]["primary"] == ["errors_per_session"]
    assert body["calculations"]["sample_size_per_variant"] > 0
    assert body["calculations"]["estimated_duration_days"] > 0


def test_design_endpoint_rejects_non_positive_count_baseline() -> None:
    client = TestClient(create_app())
    payload = _count_full_payload()
    payload["metrics"]["baseline_value"] = 0

    response = client.post("/api/v1/design", json=payload)

    assert response.status_code == 422


def test_analyze_endpoint_honors_holdout_in_constraints(monkeypatch) -> None:
    monkeypatch.setattr(
        LocalOrchestratorAdapter,
        "request_advice",
        lambda self, payload: {
            "available": False,
            "provider": "local_orchestrator",
            "model": "Claude Sonnet 4.6",
            "advice": None,
            "raw_text": None,
            "error": "skipped for test",
            "error_code": "test",
        },
    )
    client = TestClient(create_app())
    held_payload = _full_payload()
    held_payload["constraints"]["holdout_fraction"] = 0.5
    held_payload["constraints"]["mutually_exclusive_experiments"] = 2

    base = client.post("/api/v1/analyze", json=_full_payload())
    held = client.post("/api/v1/analyze", json=held_payload)

    assert base.status_code == 200
    assert held.status_code == 200
    base_results = base.json()["calculations"]["results"]
    held_results = held.json()["calculations"]["results"]
    assert base_results["holdout_fraction"] is None
    assert held_results["holdout_fraction"] == 0.5
    assert held_results["mutually_exclusive_experiments"] == 2
    assert held_results["allocated_daily_traffic"] == pytest.approx(
        base_results["effective_daily_traffic"] * 0.5 / 2
    )
    assert held_results["estimated_duration_days"] > base_results["estimated_duration_days"]


def test_analyze_endpoint_returns_combined_payload(monkeypatch) -> None:
    monkeypatch.setattr(
        LocalOrchestratorAdapter,
        "request_advice",
        lambda self, payload: {
            "available": True,
            "provider": "local_orchestrator",
            "model": "Claude Sonnet 4.6",
            "advice": {
                "brief_assessment": "Combined analysis available.",
                "key_risks": ["Tracking quality"],
                "design_improvements": ["Validate event schema"],
                "metric_recommendations": ["Track checkout step completion"],
                "interpretation_pitfalls": ["Do not stop early"],
                "additional_checks": ["Verify exposure balance"],
            },
            "raw_text": "{\"brief_assessment\": \"Combined analysis available.\"}",
            "error": None,
            "error_code": None,
        },
    )
    client = TestClient(create_app())

    response = client.post("/api/v1/analyze", json=_full_payload())

    assert response.status_code == 200
    payload = response.json()
    assert payload["calculations"]["calculation_summary"]["metric_type"] == "binary"
    assert payload["report"]["metrics_plan"]["primary"] == ["purchase_conversion"]
    assert payload["advice"]["available"] is True
    assert payload["advice"]["advice"]["brief_assessment"] == "Combined analysis available."
    assert len(payload["report"]["guardrail_metrics"]) == 2
    assert payload["report"]["guardrail_metrics"][0]["name"] == "Payment error rate"
    assert "detectable_mde_pp" in payload["report"]["guardrail_metrics"][0]
    assert "detectable_mde_absolute" in payload["report"]["guardrail_metrics"][1]


def test_analyze_endpoint_propagates_cuped_metrics_from_nested_payload(monkeypatch) -> None:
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
    client = TestClient(create_app())

    response = client.post("/api/v1/analyze", json=_continuous_full_payload())

    assert response.status_code == 200
    payload = response.json()["calculations"]
    assert payload["cuped_std"] == 10.3923
    assert payload["cuped_variance_reduction_pct"] == 25.0
    assert payload["cuped_sample_size_per_variant"] < payload["results"]["sample_size_per_variant"]


def test_analyze_endpoint_rejects_guardrail_metric_missing_required_fields() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["metrics"]["guardrail_metrics"] = [
        {
            "name": "Revenue",
            "metric_type": "continuous",
        }
    ]

    response = client.post("/api/v1/analyze", json=payload)

    assert response.status_code == 422
    assert "baseline_mean" in str(response.json()["detail"])


def test_analyze_endpoint_rejects_more_than_three_guardrail_metrics() -> None:
    client = TestClient(create_app())
    payload = _full_payload()
    payload["metrics"]["guardrail_metrics"] = [
        {"name": "Bounce rate", "metric_type": "binary", "baseline_rate": 40.0},
        {"name": "Crash-free sessions", "metric_type": "binary", "baseline_rate": 99.2},
        {"name": "Revenue", "metric_type": "continuous", "baseline_mean": 12.0, "std_dev": 4.0},
        {"name": "Latency", "metric_type": "continuous", "baseline_mean": 280.0, "std_dev": 30.0},
    ]

    response = client.post("/api/v1/analyze", json=payload)

    assert response.status_code == 422
    assert "at most 3 items" in str(response.json()["detail"])


def test_llm_advice_endpoint_returns_graceful_fallback_when_orchestrator_unavailable() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/llm/advice", json={"project_context": {"project_name": "Checkout redesign"}})

    assert response.status_code == 200
    assert response.json()["available"] is False
    assert response.json()["error_code"] is not None


def test_generate_hypotheses_endpoint_returns_candidates(monkeypatch) -> None:
    monkeypatch.setattr(
        LocalOrchestratorAdapter,
        "request_hypotheses",
        lambda self, payload: {
            "available": True,
            "provider": "local_orchestrator",
            "model": "Claude Sonnet 4.6",
            "hypotheses": [
                {
                    "change": "One-page checkout",
                    "rationale": "Fewer steps reduce drop-off",
                    "primary_metric": "purchase_conversion",
                    "expected_direction": "increase",
                }
            ],
            "raw_text": "{}",
            "error": None,
            "error_code": None,
        },
    )
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/hypotheses/generate",
        json={"project_context": {"domain": "e-commerce"}, "count": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["hypotheses"][0]["change"] == "One-page checkout"
    assert body["hypotheses"][0]["expected_direction"] == "increase"


def test_generate_hypotheses_endpoint_passes_through_fallback() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/hypotheses/generate",
        json={"project_context": {"domain": "e-commerce"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["hypotheses"] == []
    assert body["error_code"] is not None


def test_calculate_endpoint_rejects_mismatched_variant_configuration() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 3,
        },
    )

    assert response.status_code == 422
    assert "traffic_split length must match variants_count" in str(response.json()["detail"])
    assert response.json()["error_code"] == "validation_error"
    assert response.json()["status_code"] == 422
    assert response.json()["request_id"]
    assert response.headers["x-error-code"] == "validation_error"


def test_calculate_endpoint_allows_vite_preflight_origin() -> None:
    client = TestClient(create_app())

    response = client.options(
        "/api/v1/calculate",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert response.headers["access-control-allow-methods"] == "GET, POST, PUT, DELETE, OPTIONS"
    assert response.headers["access-control-allow-headers"] == (
        "Accept, Accept-Language, Content-Language, Content-Type, X-AB-LLM-Provider, X-AB-LLM-Token"
    )


def test_calculate_endpoint_rejects_too_many_variants() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [10] * 11,
            "variants_count": 11,
        },
    )

    assert response.status_code == 422
    assert "less than or equal to 10" in str(response.json()["detail"])


def test_calculate_endpoint_rejects_zero_std_dev_for_continuous_metric() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "continuous",
            "baseline_value": 15.0,
            "std_dev": 0,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
        },
    )

    assert response.status_code == 422
    assert "std_dev must be positive for continuous metrics" in str(response.json()["detail"])


def test_design_endpoint_returns_internal_error_for_unexpected_exception(monkeypatch) -> None:
    def explode(*args, **kwargs):
        raise KeyError("missing")

    monkeypatch.setattr(main_module, "build_experiment_report", explode)
    client = TestClient(create_app(), raise_server_exceptions=False)

    response = client.post("/api/v1/design", json=_full_payload())

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert response.json()["error_code"] == "internal_error"
    assert response.json()["status_code"] == 500
    assert response.json()["request_id"]


def test_diagnostics_endpoint_returns_runtime_summary(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_ENV", "test")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    monkeypatch.setenv("AB_LOG_FORMAT", "json")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/api/v1/diagnostics")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["environment"] == "test"
    assert payload["request_timing_headers_enabled"] is True
    assert payload["storage"]["db_path"] == str(db_path)
    assert payload["storage"]["db_parent_path"] == str(db_path.parent)
    assert payload["storage"]["db_size_bytes"] >= 0
    assert payload["storage"]["disk_free_bytes"] > 0
    assert payload["storage"]["schema_version"] == 16
    assert payload["storage"]["sqlite_user_version"] == 16
    assert payload["storage"]["journal_mode"] == "WAL"
    assert payload["storage"]["synchronous"] == "NORMAL"
    assert payload["storage"]["write_probe_ok"] is True
    assert payload["storage"]["write_probe_detail"] == "BEGIN IMMEDIATE succeeded"
    assert payload["storage"]["projects_total"] == 0
    assert payload["storage"]["archived_projects_total"] == 0
    assert payload["storage"]["project_revisions_total"] == 0
    assert payload["frontend"]["serve_frontend_dist"] is False
    assert payload["llm"]["provider"] == "local_orchestrator"
    assert payload["logging"]["format"] == "json"
    assert payload["auth"]["enabled"] is False
    assert payload["auth"]["mode"] == "open"
    assert payload["auth"]["write_enabled"] is False
    assert payload["auth"]["readonly_enabled"] is False
    assert payload["guards"]["security_headers_enabled"] is True
    assert payload["guards"]["rate_limit_enabled"] is True
    assert payload["guards"]["rate_limit_requests"] == 240
    assert payload["guards"]["auth_failure_limit"] == 20
    assert payload["guards"]["max_request_body_bytes"] == 1_048_576
    assert payload["guards"]["max_workspace_body_bytes"] == 8_388_608
    assert payload["network"]["direct_peer"] == "testclient"
    assert payload["network"]["forwarded_for_chain"] == []
    assert payload["network"]["trusted_proxy_hops"] == 0
    assert payload["network"]["trusted_proxies"] == []
    assert payload["network"]["resolved_client"] == "testclient"
    assert payload["network"]["resolved_from"] == "direct_peer"
    assert payload["runtime"]["total_requests"] >= 0
    assert payload["runtime"]["success_responses"] >= 0
    assert payload["runtime"]["auth_rejections"] == 0
    assert payload["runtime"]["rate_limited_responses"] == 0
    assert payload["runtime"]["request_body_rejections"] == 0
    assert response.headers["x-request-id"]
    assert float(response.headers["x-process-time-ms"]) >= 0
    get_settings.cache_clear()


def test_responses_include_security_headers() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["permissions-policy"] == "camera=(), geolocation=(), microphone=()"
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_readyz_returns_degraded_when_frontend_dist_is_missing(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    missing_frontend_dist = temp_dir / f"{uuid.uuid4()}-missing-dist"

    monkeypatch.setenv("AB_FRONTEND_DIST_PATH", str(missing_frontend_dist))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "true")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "degraded"
    assert any(check["name"] == "frontend_dist" and check["ok"] is False for check in payload["checks"])
    assert any(check["name"] == "sqlite_schema_version" and check["ok"] is True for check in payload["checks"])
    assert any(check["name"] == "sqlite_journal_mode" and check["ok"] is True for check in payload["checks"])
    assert any(check["name"] == "sqlite_write_probe" and check["ok"] is True for check in payload["checks"])
    get_settings.cache_clear()


def test_api_token_protects_runtime_and_api_routes(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        health_response = client.get("/health")
        unauthorized_diagnostics = client.get("/api/v1/diagnostics")
        unauthorized_readyz = client.get("/readyz")
        authorized_diagnostics = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": "Bearer super-secret-token"},
        )
        api_key_diagnostics = client.get(
            "/api/v1/diagnostics",
            headers={"X-API-Key": "super-secret-token"},
        )

    assert health_response.status_code == 200
    assert unauthorized_diagnostics.status_code == 401
    assert unauthorized_diagnostics.json()["detail"] == "Unauthorized"
    assert unauthorized_diagnostics.json()["error_code"] == "unauthorized"
    assert unauthorized_readyz.status_code == 401
    assert authorized_diagnostics.status_code == 200
    assert authorized_diagnostics.json()["auth"]["enabled"] is True
    assert authorized_diagnostics.json()["auth"]["mode"] == "token"
    assert authorized_diagnostics.json()["auth"]["write_enabled"] is True
    assert authorized_diagnostics.json()["auth"]["readonly_enabled"] is False
    assert api_key_diagnostics.status_code == 200
    get_settings.cache_clear()


def test_docs_and_openapi_remain_public_when_auth_is_enabled(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        docs_response = client.get("/docs")
        redoc_response = client.get("/redoc")
        openapi_response = client.get("/openapi.json")

    assert docs_response.status_code == 200
    assert "Swagger UI" in docs_response.text
    assert redoc_response.status_code == 200
    assert "AB Test Research Designer API" in redoc_response.text
    assert openapi_response.status_code == 200
    payload = openapi_response.json()
    assert payload["info"]["title"] == "AB Test Research Designer API"
    assert payload["info"]["version"] == "1.3.1"
    assert payload["info"]["description"]
    assert payload["info"]["contact"]
    assert payload["info"]["license"]
    get_settings.cache_clear()


def test_api_rate_limiting_rejects_excess_requests(monkeypatch) -> None:
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("AB_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        first = client.get("/api/v1/diagnostics")
        second = client.get("/api/v1/diagnostics")
        third = client.get("/api/v1/diagnostics")

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.json()["detail"] == "Too many requests"
    assert third.json()["error_code"] == "rate_limited"
    assert int(third.headers["retry-after"]) >= 1
    assert third.headers["x-content-type-options"] == "nosniff"
    get_settings.cache_clear()


def test_api_rate_limiting_exposes_retry_after_to_allowed_cors_origin(monkeypatch, tmp_path: Path) -> None:
    diagnostics_path = "/api/v1/diagnostics"
    allowed_origin = "http://127.0.0.1:5173"
    request_id = "cors-rate-limit-test"
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "cors.sqlite3"))
    monkeypatch.setenv("AB_CORS_ORIGINS", allowed_origin)
    monkeypatch.setenv("AB_CORS_HEADERS", "Accept,Content-Type,X-Request-ID")
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("AB_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    try:
        with TestClient(create_app()) as client:
            preflight = client.options(
                diagnostics_path,
                headers={
                    "Origin": allowed_origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "x-request-id",
                },
            )
            first = client.get(diagnostics_path, headers={"Origin": allowed_origin})
            throttled = client.get(
                diagnostics_path,
                headers={"Origin": allowed_origin, "X-Request-ID": request_id},
            )
            disallowed = client.get(diagnostics_path, headers={"Origin": "https://unlisted.example"})
    finally:
        get_settings.cache_clear()

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == allowed_origin
    assert "x-request-id" in preflight.headers["access-control-allow-headers"].lower()
    assert preflight.headers["x-request-id"]
    assert float(preflight.headers["x-process-time-ms"]) >= 0
    assert first.status_code == 200
    assert disallowed.status_code == 429
    assert "access-control-allow-origin" not in disallowed.headers
    assert throttled.status_code == 429
    assert throttled.headers["x-error-code"] == "rate_limited"
    assert throttled.headers["x-request-id"] == throttled.json()["request_id"] == request_id
    assert float(throttled.headers["x-process-time-ms"]) >= 0
    assert int(throttled.headers["retry-after"]) >= 1
    assert throttled.headers.get("access-control-allow-origin") == allowed_origin
    assert throttled.headers["access-control-allow-credentials"] == "true"
    assert "origin" in throttled.headers["vary"].lower()
    exposed_headers = throttled.headers.get("access-control-expose-headers", "")
    assert {"retry-after", "content-disposition"} <= {header.strip().lower() for header in exposed_headers.split(",")}


def test_heavy_compute_paths_get_a_tighter_rate_limit_bucket(monkeypatch) -> None:
    """Simulation endpoints are capped below the global window (audit 16.07 G-11).

    The global limit stays roomy for CRUD traffic; the dedicated heavy bucket
    rejects the third simulation call while cheap endpoints keep answering.
    """
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "100")
    monkeypatch.setenv("AB_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_HEAVY_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("AB_HEAVY_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    bandit_payload = {"arm_rates": [0.05, 0.12], "horizon": 100, "num_simulations": 50, "seed": 7}
    with TestClient(create_app()) as client:
        first = client.post("/api/v1/simulate/bandit", json=bandit_payload)
        second = client.post("/api/v1/simulate/bandit", json=bandit_payload)
        third = client.post("/api/v1/simulate/bandit", json=bandit_payload)
        cheap_after = client.get("/api/v1/diagnostics")

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.json()["error_code"] == "rate_limited"
    assert int(third.headers["retry-after"]) >= 1
    # The heavy bucket is dedicated: exhausting it must not throttle cheap paths.
    assert cheap_after.status_code == 200
    get_settings.cache_clear()


def test_readonly_api_token_allows_safe_requests_but_blocks_mutations(monkeypatch) -> None:
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "readonly-secret")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        diagnostics_response = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": "Bearer readonly-secret"},
        )
        project_list_response = client.get(
            "/api/v1/projects",
            headers={"Authorization": "Bearer readonly-secret"},
        )
        # Stateless compute is allowed for read scope; repository mutations stay 403.
        allowed_calculation = client.post(
            "/api/v1/calculate",
            headers={"Authorization": "Bearer readonly-secret"},
            json={
                "metric_type": "binary",
                "baseline_value": 0.042,
                "mde_pct": 5,
                "alpha": 0.05,
                "power": 0.8,
                "expected_daily_traffic": 12000,
                "audience_share_in_test": 0.6,
                "traffic_split": [50, 50],
                "variants_count": 2,
            },
        )
        forbidden_mutation = client.post(
            "/api/v1/projects",
            headers={"Authorization": "Bearer readonly-secret"},
            json=_full_payload(),
        )

    assert diagnostics_response.status_code == 200
    assert diagnostics_response.json()["auth"]["mode"] == "readonly"
    assert diagnostics_response.json()["auth"]["write_enabled"] is False
    assert diagnostics_response.json()["auth"]["readonly_enabled"] is True
    assert project_list_response.status_code == 200
    assert allowed_calculation.status_code == 200
    assert allowed_calculation.json()["results"]["sample_size_per_variant"] > 0
    assert forbidden_mutation.status_code == 403
    assert forbidden_mutation.json()["detail"] == "Forbidden"
    assert forbidden_mutation.json()["error_code"] == "forbidden"
    get_settings.cache_clear()


def test_auth_failure_throttling_rejects_repeated_invalid_tokens(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "50")
    monkeypatch.setenv("AB_AUTH_FAILURE_LIMIT", "2")
    monkeypatch.setenv("AB_AUTH_FAILURE_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        first = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer wrong-token"})
        second = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer wrong-token"})
        third = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer wrong-token"})
        authorized = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer super-secret-token"})

    assert first.status_code == 401
    assert second.status_code == 401
    assert first.json()["error_code"] == "unauthorized"
    assert third.status_code == 429
    assert third.json()["detail"] == "Too many unauthorized requests"
    assert third.json()["error_code"] == "auth_rate_limited"
    assert int(third.headers["retry-after"]) >= 1
    assert third.headers["x-frame-options"] == "DENY"
    assert authorized.status_code == 200
    get_settings.cache_clear()


def test_dual_token_auth_mode_reports_both_scopes(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "readonly-secret")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        diagnostics_response = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": "Bearer super-secret-token"},
        )

    assert diagnostics_response.status_code == 200
    assert diagnostics_response.json()["auth"]["mode"] == "dual_token"
    assert diagnostics_response.json()["auth"]["write_enabled"] is True
    assert diagnostics_response.json()["auth"]["readonly_enabled"] is True
    get_settings.cache_clear()


def test_diagnostics_runtime_counters_track_errors_and_auth_rejections(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "readonly-secret")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        client.get("/health")
        client.get("/api/v1/diagnostics")
        client.get("/api/v1/projects", headers={"Authorization": "Bearer readonly-secret"})
        # A repository mutation on a read token is the auth rejection being counted.
        client.post(
            "/api/v1/projects",
            headers={"Authorization": "Bearer readonly-secret"},
            json=_full_payload(),
        )
        diagnostics_response = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": "Bearer super-secret-token"},
        )

    assert diagnostics_response.status_code == 200
    runtime = diagnostics_response.json()["runtime"]
    assert runtime["total_requests"] >= 4
    assert runtime["success_responses"] >= 2
    assert runtime["client_error_responses"] >= 1
    assert runtime["server_error_responses"] == 0
    assert runtime["auth_rejections"] >= 1
    assert runtime["rate_limited_responses"] == 0
    assert runtime["request_body_rejections"] == 0
    assert runtime["last_error_code"] == "forbidden"
    assert runtime["last_error_at"] is not None
    assert runtime["last_request_at"] is not None
    get_settings.cache_clear()


def test_database_api_keys_require_auth_and_enforce_scope(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    write_key = repository.create_api_key(name="Write key", scope="write")["plaintext_key"]
    read_key = repository.create_api_key(name="Read key", scope="read")["plaintext_key"]

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        unauthorized = client.get("/api/v1/diagnostics")
        write_response = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {write_key}"},
        )
        readonly_projects = client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {read_key}"},
        )
        # Stateless compute is allowed for read scope; repository mutations stay 403.
        allowed_calculation = client.post(
            "/api/v1/calculate",
            headers={"Authorization": f"Bearer {read_key}"},
            json={
                "metric_type": "binary",
                "baseline_value": 0.042,
                "mde_pct": 5,
                "alpha": 0.05,
                "power": 0.8,
                "expected_daily_traffic": 12000,
                "audience_share_in_test": 0.6,
                "traffic_split": [50, 50],
                "variants_count": 2,
            },
        )
        forbidden_mutation = client.post(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {read_key}"},
            json=_full_payload(),
        )

    assert unauthorized.status_code == 401
    assert write_response.status_code == 200
    assert write_response.json()["auth"]["session_scope"] == "write"
    assert write_response.json()["auth"]["session_can_write"] is True
    assert readonly_projects.status_code == 200
    assert allowed_calculation.status_code == 200
    assert allowed_calculation.json()["results"]["sample_size_per_variant"] > 0
    assert forbidden_mutation.status_code == 403
    assert forbidden_mutation.json()["error_code"] == "forbidden"
    get_settings.cache_clear()


def test_revoked_database_api_key_is_rejected(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    created = repository.create_api_key(name="Temporary key", scope="write")
    repository.revoke_api_key(created["id"])

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {created['plaintext_key']}"},
        )

    assert response.status_code == 401
    assert response.json()["error_code"] == "unauthorized"
    get_settings.cache_clear()


def test_per_key_rate_limits_use_independent_buckets(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    first_key = repository.create_api_key(name="Partner A", scope="write")
    second_key = repository.create_api_key(name="Partner B", scope="write")

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("AB_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        first_partner_first = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {first_key['plaintext_key']}"},
        )
        second_partner_first = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {second_key['plaintext_key']}"},
        )
        first_partner_second = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {first_key['plaintext_key']}"},
        )

    assert first_partner_first.status_code == 200
    assert second_partner_first.status_code == 200
    assert first_partner_second.status_code == 429
    assert first_partner_second.json()["error_code"] == "rate_limited"
    get_settings.cache_clear()


def test_api_key_usage_events_are_filterable_by_key_id(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    created = repository.create_api_key(name="Audited key", scope="write")

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        diagnostics = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {created['plaintext_key']}"},
        )
        audit = client.get(
            "/api/v1/audit",
            params={"action": "api_key_used", "key_id": created["id"]},
            headers={"Authorization": f"Bearer {created['plaintext_key']}"},
        )

    assert diagnostics.status_code == 200
    assert audit.status_code == 200
    assert audit.json()["entries"]
    assert all(entry["key_id"] == created["id"] for entry in audit.json()["entries"])
    assert any(entry["action"] == "api_key_used" for entry in audit.json()["entries"])
    get_settings.cache_clear()


def test_api_key_used_audit_logged_on_read_scope_post_rejection(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    read_key = repository.create_api_key(name="Read key", scope="read")
    write_key = repository.create_api_key(name="Write auditor", scope="write")

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        forbidden = client.post(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {read_key['plaintext_key']}"},
            json={},
        )
        audit = client.get(
            "/api/v1/audit",
            params={"action": "api_key_used", "key_id": read_key["id"]},
            headers={"Authorization": f"Bearer {write_key['plaintext_key']}"},
        )

    assert forbidden.status_code == 403
    assert audit.status_code == 200
    assert any(entry["key_id"] == read_key["id"] for entry in audit.json()["entries"])
    get_settings.cache_clear()


def test_api_key_used_audit_logged_on_rate_limit_rejection(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    write_key = repository.create_api_key(name="Throttled", scope="write")
    auditor_key = repository.create_api_key(name="Auditor", scope="write")

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("AB_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        first = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {write_key['plaintext_key']}"},
        )
        throttled = client.get(
            "/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {write_key['plaintext_key']}"},
        )
        audit = client.get(
            "/api/v1/audit",
            params={"action": "api_key_used", "key_id": write_key["id"]},
            headers={"Authorization": f"Bearer {auditor_key['plaintext_key']}"},
        )

    assert first.status_code == 200
    assert throttled.status_code == 429
    assert audit.status_code == 200
    api_key_entries = [entry for entry in audit.json()["entries"] if entry["key_id"] == write_key["id"]]
    assert len(api_key_entries) >= 2
    get_settings.cache_clear()


def test_webhook_routes_require_admin_auth(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    write_key = repository.create_api_key(name="Write key", scope="write")["plaintext_key"]

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    payload = {
        "name": "Partner alerts",
        "target_url": "https://example.com/webhook",
        "secret": "top-secret",
        "format": "generic",
        "event_filter": ["api_key_created"],
        "scope": "global",
    }

    with TestClient(create_app()) as client:
        unauthorized = client.get("/api/v1/webhooks")
        forbidden = client.post(
            "/api/v1/webhooks",
            headers={"Authorization": f"Bearer {write_key}"},
            json=payload,
        )
        authorized = client.post(
            "/api/v1/webhooks",
            headers={"Authorization": "Bearer admin-secret-token"},
            json=payload,
        )

    assert unauthorized.status_code == 401
    assert forbidden.status_code == 403
    assert authorized.status_code == 200
    assert authorized.json()["secret"] == "top-secret"
    get_settings.cache_clear()


@pytest.mark.parametrize("method", ["POST", "PATCH"])
def test_webhook_blank_filter_does_not_subscribe_to_all_events(monkeypatch, tmp_path: Path, method: str) -> None:
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "filters.sqlite3"))
    monkeypatch.setenv("AB_ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()
    url = "/api/v1/webhooks"
    payload = {
        "name": "Partner alerts",
        "target_url": "https://example.invalid/webhook",
        "secret": "filter-test-secret",
        "format": "generic",
        "scope": "global",
    }
    blanks = ["", " \t", "\u00a0"]

    try:
        with TestClient(create_app(), headers={"Authorization": "Bearer admin-secret-token"}) as client:
            if method == "POST":
                rejected = client.post(url, json={**payload, "event_filter": blanks})
                assert client.get(url).json()["subscriptions"] == []
                all_events = client.post(url, json=payload)
            else:
                created = client.post(url, json={**payload, "event_filter": [" project.archive ", ""]})
                assert created.json()["event_filter"] == ["project.archive"]
                item = f"{url}/{created.json()['id']}"
                rejected = client.patch(item, json={"event_filter": blanks, "enabled": False})
                existing = client.get(item).json()
                assert existing["event_filter"] == ["project.archive"]
                assert existing["enabled"] is True
                all_events = client.patch(item, json={"event_filter": []})

            assert rejected.status_code == 422
            assert rejected.json()["detail"][0]["loc"] == ["body", "event_filter"]
            assert payload["secret"] not in rejected.text
            assert all_events.status_code == 200
            assert all_events.json()["event_filter"] == []
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("method", ["POST", "PATCH"])
def test_webhook_validation_errors_keep_locations_without_echoing_credentials(
    monkeypatch, tmp_path: Path, method: str
) -> None:
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "validation.sqlite3"))
    monkeypatch.setenv("AB_ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()
    url = "/api/v1/webhooks"
    target = "https://example.invalid/hooks/private-hook-path"
    secret = "private-signing-value"
    try:
        with TestClient(create_app(), headers={"Authorization": "Bearer admin-secret-token"}) as client:
            if method == "POST":
                response = client.post(url, json={
                    "name": "Partner alerts",
                    "target_url": target,
                    "secret": secret,
                    "format": "generic",
                    "scope": "api_key",
                })
                locations = [["body"]]
            else:
                response = client.patch(
                    f"{url}/example", json={"target_url": target + "x" * 2000, "secret": secret}
                )
                locations = [["body", "target_url"], ["body", "secret"]]

            assert response.status_code == 422
            assert response.json()["error_code"] == "validation_error"
            errors = response.json()["detail"]
            assert [error["loc"] for error in errors] == locations
            assert all(error["type"] and error["msg"] for error in errors)
            assert secret not in response.text
            assert target not in response.text
    finally:
        get_settings.cache_clear()


def test_invalid_webhook_target_rejected_before_create_or_update(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "webhook-targets.sqlite3"))
    monkeypatch.setenv("AB_ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()
    url = "/api/v1/webhooks"
    payload = {
        "name": "Partner alerts",
        "target_url": "https://example.invalid:8443/hooks/accepted",
        "secret": "private-signing-value",
        "format": "generic",
        "scope": "global",
    }
    try:
        with TestClient(create_app(), headers={"Authorization": "Bearer admin-secret-token"}) as client:
            created = client.post(url, json=payload)
            assert created.status_code == 200
            item = f"{url}/{created.json()['id']}"
            for authority in ("example.invalid:typo", "example.invalid:65536", "example.invalid:0", ":443"):
                target = f"https://{authority}/private-path"
                for response in (
                    client.post(url, json={**payload, "target_url": target}),
                    client.patch(item, json={"target_url": target, "enabled": False}),
                ):
                    assert response.status_code == 400
                    assert response.json()["error_code"] == "bad_request"
                    assert "private-path" not in response.text and payload["secret"] not in response.text
            assert client.get(url).json()["total"] == 1
            saved = client.get(item).json()
            assert saved["target_url"] == payload["target_url"] and saved["enabled"] is True
    finally:
        get_settings.cache_clear()


def test_webhook_routes_support_crud_and_hide_secret_after_create(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post(
            "/api/v1/webhooks",
            headers={"Authorization": "Bearer admin-secret-token"},
            json={
                "name": "Partner alerts",
                "target_url": "https://example.com/webhook",
                "secret": "top-secret",
                "format": "generic",
                "event_filter": ["api_key_created"],
                "scope": "global",
            },
        )
        assert created.status_code == 200
        webhook_id = created.json()["id"]

        listed = client.get(
            "/api/v1/webhooks",
            headers={"Authorization": "Bearer admin-secret-token"},
        )
        fetched = client.get(
            f"/api/v1/webhooks/{webhook_id}",
            headers={"Authorization": "Bearer admin-secret-token"},
        )
        updated = client.patch(
            f"/api/v1/webhooks/{webhook_id}",
            headers={"Authorization": "Bearer admin-secret-token"},
            json={
                "enabled": False,
                "event_filter": ["api_key_revoked"],
                "target_url": "https://example.com/updated",
            },
        )
        deliveries = client.get(
            f"/api/v1/webhooks/{webhook_id}/deliveries",
            headers={"Authorization": "Bearer admin-secret-token"},
        )
        deleted = client.delete(
            f"/api/v1/webhooks/{webhook_id}",
            headers={"Authorization": "Bearer admin-secret-token"},
        )

    assert listed.status_code == 200
    assert fetched.status_code == 200
    assert updated.status_code == 200
    assert deliveries.status_code == 200
    assert deleted.status_code == 200
    assert listed.json()["subscriptions"][0]["secret"] is None
    assert fetched.json()["secret"] is None
    assert updated.json()["enabled"] is False
    assert updated.json()["event_filter"] == ["api_key_revoked"]
    assert updated.json()["target_url"] == "https://example.com/updated"
    assert deliveries.json()["deliveries"] == []
    assert deleted.json() == {"id": webhook_id, "deleted": True}
    get_settings.cache_clear()

def test_api_token_does_not_break_cors_preflight(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.options(
            "/api/v1/calculate",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    get_settings.cache_clear()


def test_project_report_pdf_endpoint_returns_pdf_document(monkeypatch) -> None:
    from io import BytesIO

    from pypdf import PdfReader

    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200
        project_id = created.json()["id"]

        analysis_saved = client.post(
            f"/api/v1/projects/{project_id}/analysis",
            json=_saved_analysis_payload(
                total_sample_size=320,
                estimated_duration_days=14,
                executive_summary="Checkout summary",
            ),
        )
        assert analysis_saved.status_code == 200

        response = client.get(f"/api/v1/projects/{project_id}/report/pdf")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert "checkout-redesign-report.pdf" in response.headers["content-disposition"]
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 4
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Experiment Summary" in extracted
    assert "Sample Size Results" in extracted
    assert "Power Curve" in extracted
    assert "Warnings & Recommendations" in extracted
    get_settings.cache_clear()


def test_project_report_pdf_endpoint_returns_404_for_missing_project(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/api/v1/projects/missing-project/report/pdf")

    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found"
    get_settings.cache_clear()


def test_project_report_pdf_endpoint_requires_auth(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/api/v1/projects/missing-project/report/pdf")

    assert response.status_code == 401
    assert response.json()["detail"] == "Unauthorized"
    get_settings.cache_clear()


def test_projects_list_endpoint_supports_search_and_metadata(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    hypothesis_match_payload = _full_payload()
    hypothesis_match_payload["project"]["project_name"] = "Pricing experiment"
    hypothesis_match_payload["hypothesis"]["hypothesis_statement"] = "Checkout velocity will improve."
    hypothesis_match_payload["metrics"]["metric_type"] = "continuous"
    hypothesis_match_payload["metrics"]["primary_metric_name"] = "avg_order_value"
    hypothesis_match_payload["metrics"]["baseline_value"] = 45.0
    hypothesis_match_payload["metrics"]["std_dev"] = 12.0

    with TestClient(create_app()) as client:
        created_checkout = client.post("/api/v1/projects", json=_full_payload())
        created_pricing = client.post("/api/v1/projects", json=hypothesis_match_payload)
        assert created_checkout.status_code == 200
        assert created_pricing.status_code == 200

        response = client.get("/api/v1/projects", params={"q": "checkout", "limit": 1, "offset": 0})

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["limit"] == 1
    assert payload["offset"] == 0
    assert payload["has_more"] is True
    assert len(payload["projects"]) == 1
    assert payload["projects"][0]["project_name"] in {"Checkout redesign", "Pricing experiment"}
    get_settings.cache_clear()


def test_projects_list_endpoint_filters_archived_projects(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    archived_payload = _full_payload()
    archived_payload["project"]["project_name"] = "Archived checkout"

    with TestClient(create_app()) as client:
        active_project = client.post("/api/v1/projects", json=_full_payload())
        archived_project = client.post("/api/v1/projects", json=archived_payload)
        assert active_project.status_code == 200
        assert archived_project.status_code == 200
        client.post(f"/api/v1/projects/{archived_project.json()['id']}/archive")

        response = client.get("/api/v1/projects", params={"status": "archived"})

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["projects"][0]["project_name"] == "Archived checkout"
    assert response.json()["projects"][0]["is_archived"] is True
    get_settings.cache_clear()


def test_projects_list_endpoint_filters_and_sorts_by_name(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    alpha_payload = _full_payload()
    alpha_payload["project"]["project_name"] = "Alpha checkout"

    zeta_payload = _full_payload()
    zeta_payload["project"]["project_name"] = "Zeta checkout"

    continuous_payload = _continuous_full_payload()
    continuous_payload["project"]["project_name"] = "Mid pricing"

    with TestClient(create_app()) as client:
        client.post("/api/v1/projects", json=zeta_payload)
        client.post("/api/v1/projects", json=continuous_payload)
        client.post("/api/v1/projects", json=alpha_payload)

        response = client.get(
            "/api/v1/projects",
            params={
                "status": "all",
                "metric_type": "binary",
                "sort_by": "name",
                "sort_dir": "asc",
            },
        )

    assert response.status_code == 200
    names = [project["project_name"] for project in response.json()["projects"]]
    assert names == ["Alpha checkout", "Zeta checkout"]
    get_settings.cache_clear()


def test_projects_list_endpoint_filters_by_ratio_metric_type(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    binary_payload = _full_payload()
    binary_payload["project"]["project_name"] = "Checkout conversion"

    ratio_payload = _ratio_full_payload()
    ratio_payload["project"]["project_name"] = "Feed ad CTR"

    with TestClient(create_app()) as client:
        assert client.post("/api/v1/projects", json=binary_payload).status_code == 200
        assert client.post("/api/v1/projects", json=ratio_payload).status_code == 200

        response = client.get("/api/v1/projects", params={"metric_type": "ratio"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["projects"][0]["project_name"] == "Feed ad CTR"
    get_settings.cache_clear()


def test_projects_list_endpoint_sorts_by_duration_days(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    fast_payload = _full_payload()
    fast_payload["project"]["project_name"] = "Fast checkout"
    slow_payload = _full_payload()
    slow_payload["project"]["project_name"] = "Slow checkout"

    with TestClient(create_app()) as client:
        fast = client.post("/api/v1/projects", json=fast_payload)
        slow = client.post("/api/v1/projects", json=slow_payload)
        assert fast.status_code == 200
        assert slow.status_code == 200

        client.post(
            f"/api/v1/projects/{fast.json()['id']}/analysis",
            json=_saved_analysis_payload(total_sample_size=200, estimated_duration_days=6, executive_summary="Fast"),
        )
        client.post(
            f"/api/v1/projects/{slow.json()['id']}/analysis",
            json=_saved_analysis_payload(total_sample_size=500, estimated_duration_days=18, executive_summary="Slow"),
        )

        response = client.get(
            "/api/v1/projects",
            params={"status": "all", "sort_by": "duration_days", "sort_dir": "asc"},
        )

    assert response.status_code == 200
    projects = response.json()["projects"]
    assert [project["project_name"] for project in projects[:2]] == ["Fast checkout", "Slow checkout"]
    assert projects[0]["duration_days"] == 6
    assert projects[1]["duration_days"] == 18
    get_settings.cache_clear()


def test_audit_log_tracks_create_update_archive_delete_and_sorts_newest_first(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    updated_payload = _full_payload()
    updated_payload["project"]["project_name"] = "Checkout redesign v2"

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200
        project_id = created.json()["id"]

        updated = client.put(f"/api/v1/projects/{project_id}", json=updated_payload)
        assert updated.status_code == 200

        archived = client.post(f"/api/v1/projects/{project_id}/archive")
        assert archived.status_code == 200

        deleted = client.delete(f"/api/v1/projects/{project_id}")
        assert deleted.status_code == 200

        response = client.get("/api/v1/audit")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert [entry["action"] for entry in payload["entries"]] == [
        "project.delete",
        "project.archive",
        "project.update",
        "project.create",
    ]
    get_settings.cache_clear()


def test_audit_log_records_payload_diff_for_project_updates(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    updated_payload = _full_payload()
    updated_payload["hypothesis"]["hypothesis_statement"] = "A shorter checkout will reduce friction."

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200
        project_id = created.json()["id"]

        updated = client.put(f"/api/v1/projects/{project_id}", json=updated_payload)
        assert updated.status_code == 200

        response = client.get("/api/v1/audit", params={"action": "project.update"})

    assert response.status_code == 200
    entries = response.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["action"] == "project.update"
    assert entries[0]["payload_diff"]["hypothesis.hypothesis_statement"] == [
        "If we simplify checkout, conversion will increase.",
        "A shorter checkout will reduce friction.",
    ]
    get_settings.cache_clear()


def test_audit_log_filters_by_project_id(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    second_payload = _full_payload()
    second_payload["project"]["project_name"] = "Pricing test"

    with TestClient(create_app()) as client:
        first = client.post("/api/v1/projects", json=_full_payload())
        second = client.post("/api/v1/projects", json=second_payload)
        assert first.status_code == 200
        assert second.status_code == 200

        response = client.get("/api/v1/audit", params={"project_id": second.json()["id"]})

    assert response.status_code == 200
    entries = response.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["project_id"] == second.json()["id"]
    assert entries[0]["project_name"] == "Pricing test"
    get_settings.cache_clear()


def test_audit_log_export_returns_csv(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200

        response = client.get("/api/v1/audit/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "action,project_id,project_name,actor" in response.text
    assert "project.create" in response.text
    get_settings.cache_clear()


def test_audit_log_requires_auth_and_export_is_forbidden_for_readonly_tokens(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "readonly-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        unauthorized = client.get("/api/v1/audit")
        readonly_list = client.get(
            "/api/v1/audit",
            headers={"Authorization": "Bearer readonly-token"},
        )
        readonly_export = client.get(
            "/api/v1/audit/export",
            headers={"Authorization": "Bearer readonly-token"},
        )

    assert unauthorized.status_code == 401
    assert readonly_list.status_code == 200
    assert readonly_export.status_code == 403
    get_settings.cache_clear()


def test_project_report_csv_endpoint_returns_multisection_csv(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200
        project_id = created.json()["id"]

        analysis_saved = client.post(
            f"/api/v1/projects/{project_id}/analysis",
            json=_saved_analysis_payload(total_sample_size=320, estimated_duration_days=14),
        )
        assert analysis_saved.status_code == 200

        response = client.get(f"/api/v1/projects/{project_id}/report/csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "# Sample Size Results" in response.text
    assert "# Sensitivity Analysis" in response.text
    assert "# Guardrail Metrics" in response.text
    get_settings.cache_clear()


def _save_binary_project_for_sensitivity(client: TestClient, baseline: float, mde: float) -> tuple[str, int]:
    project = _full_payload()
    project["metrics"].update(baseline_value=baseline, mde_pct=mde)
    created = client.post("/api/v1/projects", json=project)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    calculation = client.post(
        "/api/v1/calculate",
        json=_cluster_calculate_body(randomization_unit="user", baseline_value=baseline, mde_pct=mde),
    )
    assert calculation.status_code == 200, calculation.text
    analysis = _saved_analysis_payload()
    analysis["calculations"] = calculation.json()
    saved = client.post(f"/api/v1/projects/{project_id}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text
    return project_id, analysis["calculations"]["results"]["sample_size_per_variant"]


@pytest.mark.parametrize("file_format", ["pdf", "csv", "xlsx"])
def test_saved_report_preserves_power_settings_and_guardrail_precision(monkeypatch, tmp_path, file_format) -> None:
    import csv
    from io import BytesIO, StringIO

    from openpyxl import load_workbook
    from pypdf import PdfReader

    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "reports.sqlite3"))
    get_settings.cache_clear()
    design = _full_payload()
    design["metrics"].update(alpha=0.004, power=0.80002)
    analysis = _saved_analysis_payload()
    analysis["calculations"]["calculation_summary"].update(alpha=0.004, power=0.80002)
    # A saved binary guardrail can already have been rounded to zero by the analysis.
    guardrail = analysis["report"]["guardrail_metrics"][0]
    guardrail.update(detectable_mde_pp=0.0, note="Binary estimate")
    analysis["report"]["guardrail_metrics"].append({
        "name": "Refund value", "metric_type": "continuous", "baseline": 18,
        "detectable_mde_absolute": 0.0045, "note": "Continuous estimate",
    })
    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=design)
        assert created.status_code == 200, created.text
        path = f"/api/v1/projects/{created.json()['id']}"
        saved = client.post(f"{path}/analysis", json=analysis)
        assert saved.status_code == 200, saved.text
        response = client.get(f"{path}/report/{file_format}")
    get_settings.cache_clear()
    assert response.status_code == 200

    if file_format == "pdf":
        page = " ".join(PdfReader(BytesIO(response.content)).pages[1].extract_text().split())
        assert "alpha=0.004, power=0.80002" in page
        assert "Payment error rate 0 pp Tracked" in page
        assert "Refund value 0.0045 Tracked" in page
    elif file_format == "csv":
        rows = {row[0]: row for row in csv.reader(StringIO(response.text)) if row}
        assert float(rows["Payment error rate"][2]) == 0
        assert float(rows["Refund value"][2]) == 0.0045
    else:
        sheet = load_workbook(BytesIO(response.content))["Guardrails"]
        assert [(row[0], row[2]) for row in list(sheet.values)[1:]] == [
            ("Payment error rate", 0), ("Refund value", 0.0045),
        ]


@pytest.mark.parametrize(
    ("baseline", "mde", "effects"),
    [
        (0.1, 10, [5, 10, 15, 20]),
        (0.9, 10, [5, 10]),
        (0.8, 12.5, [6.25, 12.5, 18.75]),  # 25% uplift would reach exactly 100%.
        (0.1, 0.004, [0.004, 0.006, 0.008, 1]),
    ],
)
def test_saved_project_exports_feasible_sensitivity_rows(monkeypatch, tmp_path, baseline, mde, effects) -> None:
    import csv
    from io import BytesIO, StringIO

    from openpyxl import load_workbook
    from pypdf import PdfReader

    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "exports.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        project_id, planned_n = _save_binary_project_for_sensitivity(client, baseline, mde)
        exports = {ext: client.get(f"/api/v1/projects/{project_id}/report/{ext}") for ext in ("csv", "xlsx", "pdf")}
    get_settings.cache_clear()
    assert {ext: res.text for ext, res in exports.items() if res.status_code != 200} == {}

    rows = list(csv.reader(StringIO(exports["csv"].text)))
    start = rows.index(["# Sensitivity Analysis"]) + 2
    grid = rows[start:rows.index([], start)]
    assert [float(row[0]) for row in grid] == effects
    assert int(grid[effects.index(mde)][1]) == planned_n
    sheet = load_workbook(BytesIO(exports["xlsx"].content))["Sensitivity"]
    assert list(sheet.values)[1:] == [
        (float(row[0]), *(int(cell) for cell in row[1:])) for row in grid
    ]

    pages = PdfReader(BytesIO(exports["pdf"].content)).pages
    assert f"MDE: {mde}%" in pages[0].extract_text()
    assert f"MDE={mde}%" in pages[1].extract_text()
    table = pages[2].extract_text()
    for row in grid:
        assert f"{row[0]}%" in table


@pytest.mark.parametrize(("project_factory", "metric_parameter"), [
    (_ratio_full_payload, "std_dev"), (_count_full_payload, "exposure_per_user"),
])
@pytest.mark.parametrize("history", ["revision", "unchanged_without_revision", "edited_without_revision"])
def test_saved_export_sensitivity_uses_the_design_at_analysis_time(
    monkeypatch, tmp_path, project_factory, metric_parameter, history,
) -> None:
    import csv
    import sqlite3
    from io import BytesIO, StringIO

    from openpyxl import load_workbook
    from pypdf import PdfReader

    from app.backend.app.services.calculations_service import (
        calculate_experiment_metrics,
    )

    db_path = tmp_path / "saved-exports.sqlite3"
    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    get_settings.cache_clear()
    project = project_factory()
    project["metrics"].update(baseline_value=4.0, mde_pct=5.0, **{metric_parameter: 3.0})
    project["setup"].update(
        traffic_split=[20, 80], expected_daily_traffic=90, audience_share_in_test=0.5,
        randomization_unit="cluster", avg_cluster_size=10, icc=0.15,
    )
    project["constraints"].update(holdout_fraction=0.25, mutually_exclusive_experiments=2)
    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=project)
        assert created.status_code == 200, created.text
        project_id = created.json()["id"]
        design = client.post("/api/v1/design", json=project)
        assert design.status_code == 200, design.text
        inputs = {**project["metrics"], **project["setup"], **project["constraints"]}
        analysis = _saved_analysis_payload()
        analysis.update(calculations=calculate_experiment_metrics(inputs), report=design.json())
        saved = client.post(f"/api/v1/projects/{project_id}/analysis", json=analysis)
        assert saved.status_code == 200, saved.text

        if history != "unchanged_without_revision":
            project["metrics"][metric_parameter] = 12.0
            project["setup"].update(traffic_split=[50, 50], expected_daily_traffic=1000, avg_cluster_size=50)
            project["constraints"]["holdout_fraction"] = 0.75
            edited = client.put(f"/api/v1/projects/{project_id}", json=project)
            assert edited.status_code == 200, edited.text
        if history != "revision":
            with closing(sqlite3.connect(db_path)) as connection, connection:
                connection.execute("DELETE FROM project_revisions WHERE project_id = ?", (project_id,))

        exports = {ext: client.get(f"/api/v1/projects/{project_id}/report/{ext}") for ext in ("csv", "xlsx", "pdf")}
    get_settings.cache_clear()
    assert {ext: res.text for ext, res in exports.items() if res.status_code != 200} == {}

    csv_rows = list(csv.reader(StringIO(exports["csv"].text)))
    start = csv_rows.index(["# Sensitivity Analysis"]) + 2
    csv_grid = csv_rows[start:csv_rows.index([], start)] if csv_rows[start] else []
    workbook = load_workbook(BytesIO(exports["xlsx"].content))
    xlsx_grid = list(workbook["Sensitivity"].values)[1:]
    pages = PdfReader(BytesIO(exports["pdf"].content)).pages
    pdf_grid = pages[2].extract_text()

    # Of 90 visitors per day, half qualify, a quarter of those are held out,
    # and two mutually exclusive experiments split the remainder.
    daily_traffic = 16.875
    heading = "Daily experiment traffic"
    sample_page = pages[1].extract_text()
    assert csv_rows[1][2] == workbook["Summary"]["C4"].value == heading
    assert heading in sample_page
    assert (
        [float(row[2]) for row in csv_rows[2:4]],
        [workbook["Summary"][cell].value for cell in ("C5", "C6")],
        sample_page.split().count(str(daily_traffic)),
    ) == ([daily_traffic] * 2, [daily_traffic] * 2, 2)

    if history == "edited_without_revision":
        note = "Some sensitivity estimates are unavailable"
        assert len(csv_grid) == 1 and csv_grid[0][0].startswith(f"# {note}")
        assert isinstance(xlsx_grid[-1][0], str) and xlsx_grid[-1][0].startswith(note)
        assert note in pdf_grid
        assert "# Sample Size Results" in exports["csv"].text
        assert workbook["Summary"]["B5"].value == analysis["calculations"]["results"]["sample_size_per_variant"]
        assert "Sample Size Results" in pages[1].extract_text()
        return

    expected_rows = []
    for effect in (2.5, 5.0, 7.5, 10.0):
        expected = [effect]
        for power in (0.8, 0.9):
            result = calculate_experiment_metrics({**inputs, "mde_pct": effect, "power": power})["results"]
            expected.extend((result["sample_size_per_variant"], result["estimated_duration_days"]))
            assert f"{result['sample_size_per_variant']:,}" in pdf_grid
        expected_rows.append(tuple(expected))
    assert [(float(row[0]), *(int(cell) for cell in row[1:])) for row in csv_grid] == expected_rows
    assert xlsx_grid == expected_rows


@pytest.mark.parametrize("public_demo", [False, True])
def test_project_analysis_run_reads_the_requested_snapshot(monkeypatch, tmp_path, public_demo) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "analysis-runs.sqlite3"))
    monkeypatch.setenv("AB_API_TOKEN", "write-token")
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "read-token")
    monkeypatch.setenv("AB_PUBLIC_DEMO", str(public_demo).lower())
    get_settings.cache_clear()
    write_headers = {"Authorization": "Bearer write-token"}
    read_headers = {} if public_demo else {"Authorization": "Bearer read-token"}

    with TestClient(create_app()) as client:
        project = client.post("/api/v1/projects", json=_full_payload(), headers=write_headers)
        other_project = client.post("/api/v1/projects", json=_full_payload(), headers=write_headers)
        assert project.status_code == other_project.status_code == 200
        project_id = project.json()["id"]
        project_url = f"/api/v1/projects/{project_id}"
        older = client.post(
            f"{project_url}/analysis",
            json=_saved_analysis_payload(total_sample_size=468),
            headers=write_headers,
        )
        newer = client.post(
            f"{project_url}/analysis",
            json=_saved_analysis_payload(total_sample_size=1790),
            headers=write_headers,
        )
        assert older.status_code == newer.status_code == 200
        old_id = older.json()["last_analysis_run_id"]
        run_url = f"{project_url}/analysis/{old_id}"

        history = client.get(f"{project_url}/history", params={"analysis_limit": 1}, headers=read_headers)
        assert history.status_code == 200
        assert [run["id"] for run in history.json()["analysis_runs"]] == [newer.json()["last_analysis_run_id"]]

        snapshot = client.get(run_url, headers=read_headers)
        assert snapshot.status_code == 200, snapshot.text
        assert snapshot.json()["id"] == old_id
        assert snapshot.json()["project_id"] == project_id
        assert snapshot.json()["summary"]["total_sample_size"] == 468
        assert snapshot.json()["analysis"]["calculations"]["results"]["total_sample_size"] == 468

        assert client.get(f"{project_url}/analysis/missing-run", headers=read_headers).status_code == 404
        other_url = f"/api/v1/projects/{other_project.json()['id']}/analysis/{old_id}"
        assert client.get(other_url, headers=read_headers).status_code == 404
        if not public_demo:
            assert client.get(run_url).status_code == 401
    get_settings.cache_clear()


@pytest.mark.parametrize("format", ["pdf", "csv", "xlsx"])
def test_saved_report_filename_keeps_unicode_letters_and_marks(monkeypatch, tmp_path, format) -> None:
    from email.message import Message

    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "report-name.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        project = _create_saved_project(client, "Тест/हिन्दी Café")
        response = client.get(f"/api/v1/projects/{project['id']}/report/{format}")
    get_settings.cache_clear()

    assert response.status_code == 200
    header = Message()
    header["Content-Disposition"] = response.headers["content-disposition"]
    assert header.get_filename() == f"тест-हिन्दी-café-report.{format}"


def test_project_report_downloads_use_the_requested_analysis_run(monkeypatch, tmp_path) -> None:
    import csv
    from io import BytesIO, StringIO

    from openpyxl import load_workbook
    from pypdf import PdfReader

    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "historical-reports.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        payload = _full_payload()
        payload["project"]["project_name"] = "Original checkout"
        payload["hypothesis"]["hypothesis_statement"] = "Original checkout changes first purchase conversion."
        created = client.post("/api/v1/projects", json=payload)
        assert created.status_code == 200, created.text
        project_id = created.json()["id"]
        project_url = f"/api/v1/projects/{project_id}"
        older = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(total_sample_size=468))
        assert older.status_code == 200, older.text
        old_id = older.json()["last_analysis_run_id"]

        payload["project"]["project_name"] = "Updated checkout"
        payload["hypothesis"]["hypothesis_statement"] = "Updated checkout changes repeat purchase conversion."
        assert client.put(project_url, json=payload).status_code == 200
        newer = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(total_sample_size=1790))
        assert newer.status_code == 200, newer.text
        foreign = _create_saved_project(client, "Other experiment")
        foreign_analysis = client.post(
            f"/api/v1/projects/{foreign['id']}/analysis", json=_saved_analysis_payload(total_sample_size=468)
        )
        assert foreign_analysis.status_code == 200, foreign_analysis.text
        foreign_id = foreign_analysis.json()["last_analysis_run_id"]
        assert foreign_id and foreign_id != old_id

        for format in ("csv", "xlsx", "pdf"):
            report_url = f"{project_url}/report/{format}"
            historical = client.get(report_url, params={"analysis_run_id": old_id})
            latest = client.get(report_url)
            assert historical.status_code == latest.status_code == 200
            if format == "csv":
                old_rows = list(csv.reader(StringIO(historical.text)))
                new_rows = list(csv.reader(StringIO(latest.text)))
                assert (old_rows[2][1], new_rows[2][1]) == ("234", "895")
            elif format == "xlsx":
                old_workbook = load_workbook(BytesIO(historical.content))
                new_workbook = load_workbook(BytesIO(latest.content))
                assert (old_workbook["Summary"]["B5"].value, new_workbook["Summary"]["B5"].value) == (234, 895)
                assert old_workbook["Summary"]["B1"].value == "Original checkout"
                old_inputs = dict(list(old_workbook["Raw Inputs"].values)[1:])
                assert old_inputs["hypothesis.hypothesis_statement"] == "Original checkout changes first purchase conversion."
            else:
                old_pages = PdfReader(BytesIO(historical.content)).pages
                new_pages = PdfReader(BytesIO(latest.content)).pages
                assert "234" in old_pages[1].extract_text()
                assert "895" in new_pages[1].extract_text()
                assert "Project: Original checkout" in old_pages[0].extract_text()
                assert "Hypothesis: Original checkout changes first purchase conversion." in old_pages[0].extract_text()
                assert all("Updated checkout" not in page.extract_text() for page in old_pages)
            assert f'filename="original-checkout-report.{format}"' in historical.headers["content-disposition"]
            assert f'filename="updated-checkout-report.{format}"' in latest.headers["content-disposition"]
            for run_id in (foreign_id, "missing-run"):
                assert client.get(report_url, params={"analysis_run_id": run_id}).status_code == 404
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("baseline", "mde", "effects"),
    [
        (0.99, 0.1, {0.1, 0.5, 1}),
        (0.1, 0.00004, {0.00004, 0.1, 0.5, 1, 2}),
        (0.9900990099009901, 0.1, {0.1, 0.5, 1}),  # 1% uplift still leaves a positive failure rate.
    ],
)
def test_project_comparison_preserves_feasible_sensitivity_rows(monkeypatch, tmp_path, baseline, mde, effects) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "comparison.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        project_id, planned_n = _save_binary_project_for_sensitivity(client, baseline, mde)
        other = _create_saved_project(client, "Comparison reference")
        comparison = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, other["id"]]})
    get_settings.cache_clear()
    assert comparison.status_code == 200, comparison.text
    grid = comparison.json()["projects"][0]["sensitivity"]
    assert {cell["mde"] for cell in grid["cells"]} == effects
    assert grid["current_mde"] == mde
    assert [
        cell["sample_size_per_variant"] for cell in grid["cells"]
        if cell["mde"] == mde and cell["power"] == grid["current_power"]
    ] == [planned_n]


@pytest.mark.parametrize(
    ("project_factory", "metric_parameter", "current_mde"),
    [(_ratio_full_payload, "std_dev", 0.2), (_count_full_payload, "exposure_per_user", 5.0)],
)
def test_comparison_sizes_ratio_and_count_from_saved_design(
    monkeypatch, tmp_path, project_factory, metric_parameter, current_mde
) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "comparison.sqlite3"))
    get_settings.cache_clear()
    project = project_factory()
    metrics = project["metrics"]
    metrics.update(baseline_value=4.0, mde_pct=5.0)
    metrics[metric_parameter] = 3.0
    project["setup"].update(traffic_split=[20, 80], expected_daily_traffic=90)
    if metrics["metric_type"] == "ratio":
        project["setup"].update(randomization_unit="cluster", avg_cluster_size=10, icc=0.15)
    project["constraints"]["holdout_fraction"] = 0.5
    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=project)
        assert created.status_code == 200, created.text
        project_id = created.json()["id"]
        design = client.post("/api/v1/design", json=project)
        assert design.status_code == 200, design.text
        setup_keys = (
            "traffic_split", "variants_count", "expected_daily_traffic", "audience_share_in_test",
            "randomization_unit", "avg_cluster_size", "icc",
        )
        inputs = {key: metrics[key] for key in ("metric_type", "baseline_value", "mde_pct", "alpha", "power", metric_parameter)}
        inputs.update({key: project["setup"][key] for key in setup_keys if key in project["setup"]})
        inputs["holdout_fraction"] = project["constraints"]["holdout_fraction"]
        calculation = client.post("/api/v1/calculate", json=inputs)
        assert calculation.status_code == 200, calculation.text
        analysis = _saved_analysis_payload()
        analysis.update(calculations=calculation.json(), report=design.json())
        saved = client.post(f"/api/v1/projects/{project_id}/analysis", json=analysis)
        assert saved.status_code == 200, saved.text

        # Compare the saved analysis after the live project has been edited.
        metrics[metric_parameter] = 12.0
        assert client.put(f"/api/v1/projects/{project_id}", json=project).status_code == 200
        other = _create_saved_project(client, "Comparison reference")
        comparison = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, other["id"]]})
        assert comparison.status_code == 200, comparison.text
        grid = comparison.json()["projects"][0]["sensitivity"]
        assert grid is not None
        assert grid["current_mde"] == pytest.approx(current_mde)
        assert len(grid["cells"]) == 20
        for effect, power in [(current_mde, 0.8), (1.0, 0.9)]:
            relative_effect = effect * 100 / inputs["baseline_value"] if metrics["metric_type"] == "ratio" else effect
            reference = client.post("/api/v1/calculate", json={**inputs, "mde_pct": relative_effect, "power": power})
            assert reference.status_code == 200, reference.text
            expected = reference.json()["results"]
            cell, = [c for c in grid["cells"] if c["mde"] == effect and c["power"] == power]
            assert (cell["sample_size_per_variant"], cell["duration_days"]) == (
                expected["sample_size_per_variant"], expected["estimated_duration_days"]
            )


def test_comparison_keeps_a_saved_analysis_with_missing_sizing_inputs(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "legacy.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        project = _create_saved_project(client, "Earlier analysis", metric_type="continuous")
        other = _create_saved_project(client, "Comparison reference")
        analysis = _saved_analysis_payload(metric_type="continuous")
        # The saved-analysis schema accepts a TOST summary without the margin.
        analysis["calculations"]["calculation_summary"]["planned_test"] = "tost"
        saved = client.post(f"/api/v1/projects/{project['id']}/analysis", json=analysis)
        assert saved.status_code == 200, saved.text
        response = client.get("/api/v1/projects/compare", params={
            "base_id": project["id"], "candidate_id": other["id"], "base_run_id": saved.json()["last_analysis_run_id"],
        })
        assert response.status_code == 200, response.text
        assert response.json()["base_project"]["analysis_run_id"] == saved.json()["last_analysis_run_id"]
        assert response.json()["base_project"]["sensitivity"] is None
        assert response.json()["candidate_project"]["sensitivity"]["cells"]


def test_project_report_xlsx_endpoint_returns_workbook_with_four_sheets(monkeypatch) -> None:
    from io import BytesIO

    from openpyxl import load_workbook

    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post("/api/v1/projects", json=_full_payload())
        assert created.status_code == 200
        project_id = created.json()["id"]

        analysis_saved = client.post(
            f"/api/v1/projects/{project_id}/analysis",
            json=_saved_analysis_payload(total_sample_size=320, estimated_duration_days=14),
        )
        assert analysis_saved.status_code == 200

        response = client.get(f"/api/v1/projects/{project_id}/report/xlsx")

    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.content))
    assert workbook.sheetnames == ["Summary", "Sensitivity", "Guardrails", "Raw Inputs"]
    get_settings.cache_clear()


def test_project_report_data_export_returns_404_for_missing_project(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        csv_response = client.get("/api/v1/projects/missing-project/report/csv")
        xlsx_response = client.get("/api/v1/projects/missing-project/report/xlsx")

    assert csv_response.status_code == 404
    assert xlsx_response.status_code == 404
    get_settings.cache_clear()


def test_project_report_data_export_requires_auth(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        csv_response = client.get("/api/v1/projects/missing-project/report/csv")
        xlsx_response = client.get("/api/v1/projects/missing-project/report/xlsx")

    assert csv_response.status_code == 401
    assert xlsx_response.status_code == 401
    get_settings.cache_clear()


def test_templates_list_returns_eleven_builtins_on_fresh_install(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/api/v1/templates")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 11
    assert len(payload["templates"]) == 11
    assert all(template["built_in"] is True for template in payload["templates"])
    get_settings.cache_clear()


def test_template_use_returns_payload_and_increments_usage_count(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        listed = client.get("/api/v1/templates")
        assert listed.status_code == 200
        template_id = listed.json()["templates"][0]["id"]

        used = client.post(f"/api/v1/templates/{template_id}/use")
        assert used.status_code == 200

        refreshed = client.get(f"/api/v1/templates/{template_id}")

    assert refreshed.status_code == 200
    used_payload = used.json()
    assert used_payload["payload"]["project"]["project_name"] == ""
    assert used_payload["usage_count"] == 1
    assert refreshed.json()["usage_count"] == 1
    get_settings.cache_clear()


def test_templates_create_saves_user_defined_template(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    payload = _full_payload()
    payload["project"]["project_name"] = "Saved template draft"

    with TestClient(create_app()) as client:
        response = client.post(
            "/api/v1/templates",
            json={
                "name": "Saved checkout flow",
                "description": "Team template for checkout experiments.",
                "category": "Revenue",
                "tags": ["binary", "checkout"],
                "payload": payload,
            },
        )

    assert response.status_code == 200
    created = response.json()
    assert created["built_in"] is False
    assert created["name"] == "Saved checkout flow"
    assert created["payload"]["project"]["project_name"] == "Saved template draft"
    get_settings.cache_clear()


def test_templates_delete_rejects_builtin_templates(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        listed = client.get("/api/v1/templates")
        assert listed.status_code == 200
        template_id = listed.json()["templates"][0]["id"]
        response = client.delete(f"/api/v1/templates/{template_id}")

    assert response.status_code == 403
    get_settings.cache_clear()


def test_templates_delete_removes_user_template(monkeypatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        created = client.post(
            "/api/v1/templates",
            json={
                "name": "My pricing template",
                "description": "Reusable pricing experiment baseline.",
                "category": "Revenue",
                "tags": ["pricing"],
                "payload": _full_payload(),
            },
        )
        assert created.status_code == 200
        template_id = created.json()["id"]

        deleted = client.delete(f"/api/v1/templates/{template_id}")
        listed = client.get("/api/v1/templates")

    assert deleted.status_code == 200
    assert deleted.json() == {"id": template_id, "deleted": True}
    assert all(template["id"] != template_id for template in listed.json()["templates"])
    get_settings.cache_clear()


def test_multiple_testing_endpoint_applies_benjamini_hochberg() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/multiple-testing",
        json={
            "metrics": [
                {"label": "Checkout conversion", "p_value": 0.001},
                {"label": "Add to cart", "p_value": 0.012},
                {"label": "Revenue per user", "p_value": 0.04},
                {"label": "Bounce rate", "p_value": 0.6},
            ],
            "level": 0.05,
            "method": "bh",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["method"] == "bh"
    assert payload["num_tests"] == 4
    assert payload["results"][0]["label"] == "Checkout conversion"
    # Adjusted p-values are returned per metric in input order and never below the raw p-value.
    for metric in payload["results"]:
        assert metric["adjusted_p_value"] >= metric["p_value"] - 1e-9
    # A metric is rejected exactly when its adjusted p-value clears the level.
    for metric in payload["results"]:
        assert metric["rejected"] == (metric["adjusted_p_value"] <= 0.05)
    assert payload["num_rejected"] == sum(1 for m in payload["results"] if m["rejected"])


@pytest.mark.parametrize("method", ["bh", "holm"])
@pytest.mark.parametrize(
    "first, second, level",
    [(0.0249999, 0.0500004, 0.05), (2e-7, 6e-7, 5e-7)],
)
def test_multiple_testing_endpoint_preserves_precision(
    method: str, first: float, second: float, level: float,
) -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/multiple-testing",
        json={
            "metrics": [{"label": "A", "p_value": first}, {"label": "B", "p_value": second}],
            "method": method,
            "level": level,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert [row["adjusted_p_value"] for row in payload["results"]] == [2 * first, second]
    assert [row["rejected"] for row in payload["results"]] == [True, False]
    assert payload["critical_value"] == first


def test_multiple_testing_endpoint_supports_holm_method() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/multiple-testing",
        json={
            "metrics": [
                {"label": "A", "p_value": 0.001},
                {"label": "B", "p_value": 0.02},
                {"label": "C", "p_value": 0.5},
            ],
            "method": "holm",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["method"] == "holm"
    assert payload["level"] == 0.05  # default applied
    assert payload["results"][0]["rejected"] is True


@pytest.mark.parametrize(
    "body",
    [
        {"metrics": [], "level": 0.05},  # empty battery
        {"metrics": [{"label": "A", "p_value": 1.4}]},  # p-value out of range
        {"metrics": [{"label": "A", "p_value": 0.1}], "level": 0},  # level boundary
        {"metrics": [{"label": "A", "p_value": 0.1}], "method": "bonferroni"},  # unknown method
        {"metrics": [{"label": "", "p_value": 0.1}]},  # empty label
    ],
)
def test_multiple_testing_endpoint_rejects_invalid_input(body: dict[str, object]) -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/multiple-testing", json=body)
    assert response.status_code == 422


# --- planned_test sizing parity (P2.1) --------------------------------------------------------


def _sizing_calculate_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "metric_type": "continuous",
        "baseline_value": 100.0,
        "std_dev": 20.0,
        "mde_pct": 5.0,
        "alpha": 0.05,
        "power": 0.8,
        "expected_daily_traffic": 10000,
        "audience_share_in_test": 1.0,
        "traffic_split": [50, 50],
        "variants_count": 2,
    }
    payload.update(overrides)
    return payload


def test_calculate_endpoint_sizes_mann_whitney_plan() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate", json=_sizing_calculate_payload(planned_test="mann_whitney")
    )

    assert response.status_code == 200
    payload = response.json()
    # Frozen P2.1 references: parametric 252 -> ARE-inflated 264.
    assert payload["results"]["sample_size_per_variant"] == 264
    assert payload["calculation_summary"]["planned_test"] == "mann_whitney"
    assert any("3/pi" in assumption for assumption in payload["assumptions"])


def test_mann_whitney_keeps_the_fractional_part_of_the_are_inflation() -> None:
    # Parametric n = 209,259,755. Multiplying by pi/3 gives 219,136,303.00000000119...
    # The extra participant in each arm also pushes the duration past 31 full days.
    response = TestClient(create_app()).post(
        "/api/v1/calculate",
        json=_sizing_calculate_payload(
            planned_test="mann_whitney", std_dev=3651.10246, mde_pct=1,
            expected_daily_traffic=14_137_826,
        ),
    )
    assert response.status_code == 200
    results = response.json()["results"]
    assert results["sample_size_per_variant"] == 219_136_304
    assert results["total_sample_size"] == 438_272_608
    assert results["estimated_duration_days"] == 32


def test_calculate_endpoint_sizes_tost_plan_with_margin() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json=_sizing_calculate_payload(planned_test="tost", equivalence_margin_pct=2.0),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["results"]["sample_size_per_variant"] == 1713
    assert payload["calculation_summary"]["planned_test"] == "tost"
    assert payload["calculation_summary"]["equivalence_margin_pct"] == pytest.approx(2.0)
    assert payload["calculation_summary"]["equivalence_margin_absolute"] == pytest.approx(2.0)


def test_calculate_endpoint_sizes_fisher_exact_plan() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json=_sizing_calculate_payload(
            metric_type="binary",
            baseline_value=0.20,
            std_dev=None,
            mde_pct=100.0,
            planned_test="fisher_exact",
        ),
    )

    assert response.status_code == 200
    payload = response.json()
    # Frozen P2.1 references: z-approx 82 -> exact 90.
    assert payload["results"]["sample_size_per_variant"] == 90
    assert payload["calculation_summary"]["planned_test"] == "fisher_exact"


def test_calculate_endpoint_defaults_planned_test_to_z_test() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/calculate", json=_sizing_calculate_payload())

    assert response.status_code == 200
    assert response.json()["calculation_summary"]["planned_test"] == "z_test"


def test_calculate_endpoint_rejects_tost_without_margin() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate", json=_sizing_calculate_payload(planned_test="tost")
    )

    assert response.status_code == 422
    assert "equivalence_margin_pct" in response.text


def test_calculate_endpoint_rejects_planned_test_metric_mismatch() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json=_sizing_calculate_payload(
            metric_type="binary", baseline_value=0.2, std_dev=None, planned_test="mann_whitney"
        ),
    )

    assert response.status_code == 422
    assert "planned_test" in response.text


def test_design_endpoint_carries_planned_test_into_the_report() -> None:
    client = TestClient(create_app())
    payload = _continuous_full_payload()
    payload["metrics"]["baseline_value"] = 100.0
    payload["metrics"]["std_dev"] = 20.0
    payload["metrics"]["mde_pct"] = 5.0
    payload["metrics"]["planned_test"] = "mann_whitney"
    # The CUPED companion is defined for the default mean-based plan only (see
    # calculations_service); drop the CUPED inputs so the rank plan is exercised cleanly.
    payload["metrics"]["cuped_pre_experiment_std"] = None
    payload["metrics"]["cuped_correlation"] = None

    response = client.post("/api/v1/design", json=payload)

    assert response.status_code == 200
    calculations = response.json()["calculations"]
    # Frozen P2.1 reference: the full design path sizes exactly like /calculate (264, not 252).
    assert calculations["sample_size_per_variant"] == 264
    assert any("3/pi" in assumption for assumption in calculations["assumptions"])


def _readyz_env(monkeypatch, **overrides: str) -> None:
    """A readiness probe with no ambient auth and no frontend dist to look for."""
    for name in (
        "AB_API_TOKEN",
        "AB_READONLY_API_TOKEN",
        "AB_ADMIN_TOKEN",
        "AB_PUBLIC_DEMO",
        "AB_API_KEYS_ONLY",
        "AB_ALLOW_INSECURE_PRODUCTION",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    for name, value in overrides.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()


def test_readyz_reports_auth_mode_open_when_nothing_gates_a_mutation(monkeypatch) -> None:
    """"ready" and "open" are different answers and an operator needs both.

    A local instance with no token is ready and wide open at the same time, so
    readiness alone cannot tell an operator whether traffic is safe to send.
    """
    _readyz_env(monkeypatch)

    with TestClient(create_app()) as client:
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["auth_mode"] == "open"
    get_settings.cache_clear()


def test_readyz_reports_auth_mode_token_when_a_write_token_is_configured(monkeypatch) -> None:
    _readyz_env(monkeypatch, AB_API_TOKEN="super-secret-token")

    with TestClient(create_app()) as client:
        response = client.get("/readyz", headers={"Authorization": "Bearer super-secret-token"})

    assert response.status_code == 200
    assert response.json()["auth_mode"] == "token"
    get_settings.cache_clear()


class _ReadyzStubRepository:
    """Enough repository for `/readyz`: a storage summary and an API-key answer."""

    backend_name = "sqlite"
    schema_version = 1

    def __init__(self, *, has_keys: bool = False) -> None:
        self._has_keys = has_keys

    def has_api_keys(self) -> bool:
        return self._has_keys

    def get_diagnostics_summary(self) -> dict:
        return {
            "sqlite_user_version": self.schema_version,
            "journal_mode": "WAL",
            "write_probe_ok": True,
            "write_probe_detail": "ok",
        }


def _readyz_auth_mode(monkeypatch, *, has_keys: bool = False, **overrides: str) -> str:
    """Read `auth_mode` off the system router with the app's auth middleware out of the way.

    An admin-only deployment closes `/readyz` to anonymous callers and the admin
    token does not carry read scope, so the mode it reports is unreachable through
    `create_app()`. Mounting the router alone keeps the branch under test.
    """
    _readyz_env(monkeypatch, **overrides)
    settings = get_settings()
    repository = _ReadyzStubRepository(has_keys=has_keys)
    app = FastAPI()
    app.include_router(create_system_router(settings, repository, {}, datetime.now(UTC)))
    with TestClient(app) as client:
        payload = client.get("/readyz").json()
    get_settings.cache_clear()
    assert isinstance(payload["auth_mode"], str)
    return payload["auth_mode"]


@pytest.mark.parametrize(
    ("overrides", "has_keys", "expected"),
    [
        ({}, False, "open"),
        ({"AB_API_TOKEN": "super-secret-token"}, False, "token"),
        ({"AB_READONLY_API_TOKEN": "super-secret-token"}, False, "readonly"),
        (
            {"AB_API_TOKEN": "super-secret-token", "AB_READONLY_API_TOKEN": "another-secret"},
            False,
            "dual_token",
        ),
        ({}, True, "api_keys"),
        ({"AB_API_TOKEN": "super-secret-token"}, True, "hybrid"),
        ({"AB_ADMIN_TOKEN": "super-secret-admin-token"}, False, "admin_only"),
        ({"AB_PUBLIC_DEMO": "true"}, False, "public_demo"),
    ],
)
def test_readyz_reserves_open_for_a_genuinely_open_surface(
    monkeypatch, overrides: dict[str, str], has_keys: bool, expected: str
) -> None:
    """`get_auth_mode` calls the last two cases "open"; `auth_enabled()` disagrees.

    Both modes block anonymous project writes. Admin-only deployments return
    401 and public demos return 403.
    """
    assert _readyz_auth_mode(monkeypatch, has_keys=has_keys, **overrides) == expected


def test_readyz_auth_mode_reports_closed_in_production_with_no_usable_credential(monkeypatch) -> None:
    """I-02 R4: production without the opt-out never reports open.

    With nothing usable left — no static token, no key row — the probe answers with
    the distinct value closed, because auth_enabled() still rejects everyone.
    """
    mode = _readyz_auth_mode(
        monkeypatch,
        has_keys=False,
        AB_ENV="production",
        AB_DATABASE_URL="postgresql://postgres:postgres@localhost:5432/abtest",
        AB_API_KEYS_ONLY="true",
    )

    assert mode == "closed"


def test_readyz_auth_mode_insecure_production_opt_out_still_reports_open(monkeypatch) -> None:
    """I-02 R5: the opt-out keeps today's posture, open included."""
    mode = _readyz_auth_mode(
        monkeypatch,
        has_keys=False,
        AB_ENV="production",
        AB_DATABASE_URL="postgresql://postgres:postgres@localhost:5432/abtest",
        AB_ALLOW_INSECURE_PRODUCTION="true",
    )

    assert mode == "open"


def test_readyz_auth_mode_local_stays_open_without_auth_material(monkeypatch) -> None:
    """I-02 R6: the production branch must not leak into non-production."""
    assert _readyz_auth_mode(monkeypatch, has_keys=False) == "open"


def _startup_warnings(app) -> list[logging.LogRecord]:
    """Warnings the lifespan emits, collected past `configure_logging`.

    `create_app()` calls `logging.basicConfig(force=True)`, which drops every
    handler the root logger has -- caplog's included -- so the handler has to be
    attached after the app is built and before the lifespan runs.
    """
    records: list[logging.LogRecord] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    collector = _Collector(level=logging.WARNING)
    logger = logging.getLogger("app.backend.app.main")
    logger.addHandler(collector)
    try:
        with TestClient(app):
            pass
    finally:
        logger.removeHandler(collector)
    return [record for record in records if record.getMessage().startswith("auth is open")]


def test_startup_warns_once_when_the_auth_surface_is_open(monkeypatch) -> None:
    """The open door is one INFO field among fifteen; it needs its own warning."""
    _readyz_env(monkeypatch)

    open_warnings = _startup_warnings(create_app())

    assert len(open_warnings) == 1
    assert open_warnings[0].fields["event"] == "auth_open"
    get_settings.cache_clear()


def test_startup_does_not_warn_when_a_token_is_configured(monkeypatch) -> None:
    _readyz_env(monkeypatch, AB_API_TOKEN="super-secret-token")

    assert _startup_warnings(create_app()) == []
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("overrides", "expected_mode", "status"),
    [
        ({"AB_ADMIN_TOKEN": "fixture-admin-only"}, "admin_only", 401),
        ({"AB_PUBLIC_DEMO": "true"}, "public_demo", 403),
        ({"AB_API_TOKEN": "fixture-write"}, "token", 401),
    ],
)
def test_startup_and_rejection_logs_match_readiness_auth_mode(
    monkeypatch, caplog, tmp_path: Path, overrides: dict[str, str], expected_mode: str, status: int
) -> None:
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    _readyz_env(monkeypatch, AB_DB_PATH=str(tmp_path / "auth.sqlite3"), AB_LOG_LEVEL="INFO", **overrides)
    app = create_app()
    # create_app reconfigures the root logger, so attach the capture handler afterwards.
    main_module.logger.addHandler(caplog.handler)
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/projects", json=_full_payload())
    finally:
        main_module.logger.removeHandler(caplog.handler)
        get_settings.cache_clear()

    assert response.status_code == status
    events = [getattr(record, "fields", {}) for record in caplog.records]
    assert not any(event.get("event") == "auth_open" for event in events)
    assert [
        (event["event"], event["auth_mode"])
        for event in events
        if event.get("event") in {"startup", "http_request_auth"}
    ] == [("startup", expected_mode), ("http_request_auth", expected_mode)]
