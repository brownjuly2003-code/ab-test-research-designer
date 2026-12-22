import base64
import re
import sys
import xml.etree.ElementTree as ET
from email.message import Message
from html import escape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.i18n import Language, translate
from app.backend.app.main import create_app
from app.backend.app.services.calculations_service import calculate_experiment_metrics
from app.backend.app.services.design_service import build_experiment_report


def _report_payload() -> dict:
    payload = {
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
    }
    calculation_result = calculate_experiment_metrics(
        {
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "seasonality_present": True,
            "active_campaigns_present": False,
            "long_test_possible": True,
        }
    )
    return build_experiment_report(payload, calculation_result)


def _standalone_payload(**calculation_overrides: object) -> dict:
    report = _report_payload()
    calculation_result = calculate_experiment_metrics(
        {
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "seasonality_present": True,
            "active_campaigns_present": False,
            "long_test_possible": True,
            **calculation_overrides,
        }
    )
    return {
        "project_name": "Checkout redesign",
        "hypothesis": "If we simplify checkout, conversion will increase.",
        "calculation": calculation_result,
        "design": report["experiment_design"],
        "ai_advice": {
            "summary": "Watch guardrail metrics during the first week.",
            "recommendations": ["Validate event quality before launch."],
        },
        "sensitivity": {
            "cells": [
                {"mde": 5, "power": 0.8, "sample_size_per_variant": 11234, "duration_days": 8.4},
                {"mde": 5, "power": 0.9, "sample_size_per_variant": 14456, "duration_days": 10.9},
                {"mde": 7.5, "power": 0.8, "sample_size_per_variant": 6234, "duration_days": 4.8},
            ],
            "current_mde": 5,
            "current_power": 0.8,
        },
        "results": {
            "metric_type": "binary",
            "observed_effect": 0.011,
            "observed_effect_relative": 12.4,
            "control_rate": 0.041,
            "treatment_rate": 0.052,
            "ci_lower": 0.004,
            "ci_upper": 0.018,
            "ci_level": 0.95,
            "p_value": 0.021,
            "test_statistic": 2.31,
            "is_significant": True,
            "power_achieved": 0.83,
            "verdict": "Ship candidate",
            "interpretation": "Treatment beat control within the planned error budget.",
        },
    }


def _comparison_project_payload(name: str, metric_type: str = "binary") -> dict:
    return {
        "project": {
            "project_name": name,
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "Comparison fixture project.",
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
            "primary_metric_name": "avg_order_value" if metric_type == "continuous" else "purchase_conversion",
            "metric_type": metric_type,
            "baseline_value": 45.0 if metric_type == "continuous" else 0.042,
            "expected_uplift_pct": 6 if metric_type == "continuous" else 8,
            "mde_pct": 4.4444444444 if metric_type == "continuous" else 5,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": 12.0 if metric_type == "continuous" else None,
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
        "llm_context": "Saved comparison export fixture",
        "observed_results": {
            "request": (
                {
                    "metric_type": "continuous",
                    "continuous": {
                        "control_mean": 45.0,
                        "control_std": 12.0,
                        "control_n": 200,
                        "treatment_mean": 47.1,
                        "treatment_std": 12.2,
                        "treatment_n": 205,
                        "alpha": 0.05,
                    },
                }
                if metric_type == "continuous"
                else {
                    "metric_type": "binary",
                    "binary": {
                        "control_conversions": 410,
                        "control_users": 10000,
                        "treatment_conversions": 470,
                        "treatment_users": 10020,
                        "alpha": 0.05,
                    },
                }
            ),
            "analysis": (
                {
                    "metric_type": "continuous",
                    "observed_effect": 2.1,
                    "observed_effect_relative": 4.67,
                    "control_rate": None,
                    "treatment_rate": None,
                    "ci_lower": 0.3,
                    "ci_upper": 3.9,
                    "ci_level": 0.95,
                    "p_value": 0.028,
                    "test_statistic": 2.2,
                    "is_significant": True,
                    "power_achieved": 0.7,
                    "verdict": "Ship candidate",
                    "interpretation": "Treatment improved the metric.",
                }
                if metric_type == "continuous"
                else {
                    "metric_type": "binary",
                    "observed_effect": 0.6,
                    "observed_effect_relative": 14.63,
                    "control_rate": 0.041,
                    "treatment_rate": 0.047,
                    "ci_lower": 0.1,
                    "ci_upper": 1.1,
                    "ci_level": 0.95,
                    "p_value": 0.021,
                    "test_statistic": 2.31,
                    "is_significant": True,
                    "power_achieved": 0.82,
                    "verdict": "Ship candidate",
                    "interpretation": "Treatment improved conversion.",
                }
            ),
            "saved_at": "2026-03-07T13:15:00Z",
        },
    }
    }


def _comparison_analysis_payload(
    *,
    metric_type: str = "binary",
    total_sample_size: int = 240,
    estimated_duration_days: int = 9,
) -> dict:
    sample_size_per_variant = total_sample_size // 2
    primary_metric = "purchase_conversion" if metric_type == "binary" else "avg_order_value"
    baseline_value = 0.042 if metric_type == "binary" else 45.0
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
            "assumptions": ["Baseline is stable"],
            "warnings": [
                {
                    "code": "LOW_TRAFFIC",
                    "severity": "medium",
                    "message": "LOW_TRAFFIC may affect the result.",
                    "source": "rules_engine",
                }
            ],
        },
        "report": {
            "executive_summary": f"{primary_metric} summary",
            "calculations": {
                "sample_size_per_variant": sample_size_per_variant,
                "total_sample_size": total_sample_size,
                "estimated_duration_days": estimated_duration_days,
                "assumptions": ["Baseline is stable"],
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
            "guardrail_metrics": [],
            "risks": {
                "statistical": ["Power tradeoff"],
                "product": ["Behavior may differ on mobile."],
                "technical": ["legacy event logging"],
                "operational": ["tracking quality"],
            },
            "recommendations": {
                "before_launch": ["Verify tracking"],
                "during_test": ["Watch SRM"],
                "after_test": ["Segment the result"],
            },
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


def test_export_markdown_endpoint_returns_markdown_document() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/export/markdown", json=_report_payload())

    assert response.status_code == 200
    content = response.json()["content"]
    assert "# Experiment Report" in content
    assert "## Executive Summary" in content


def test_export_markdown_endpoint_localizes_content_for_russian() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "ru"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## Резюме" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_localizes_content_for_german() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "de"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## Zusammenfassung" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_localizes_content_for_spanish() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "es"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## Resumen" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_localizes_content_for_french() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "fr"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## Résumé exécutif" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_localizes_content_for_simplified_chinese() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "zh"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## 执行摘要" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_localizes_content_for_arabic() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "ar"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "## الملخص التنفيذي" in content
    assert "## Executive Summary" not in content


def test_export_markdown_endpoint_falls_back_to_primary_language_for_regional_locales() -> None:
    client = TestClient(create_app())

    fr_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "fr-CA"},
    )
    de_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "de-AT"},
    )
    es_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "es-MX"},
    )
    zh_cn_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "zh-CN"},
    )
    zh_tw_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "zh-TW"},
    )
    ar_sa_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "ar-SA"},
    )
    ar_eg_response = client.post(
        "/api/v1/export/markdown",
        json=_report_payload(),
        headers={"Accept-Language": "ar-EG"},
    )

    assert fr_response.status_code == 200
    assert "## Résumé exécutif" in fr_response.json()["content"]
    assert "## Executive Summary" not in fr_response.json()["content"]

    assert de_response.status_code == 200
    assert "## Zusammenfassung" in de_response.json()["content"]
    assert "## Executive Summary" not in de_response.json()["content"]

    assert es_response.status_code == 200
    assert "## Resumen" in es_response.json()["content"]
    assert "## Executive Summary" not in es_response.json()["content"]

    assert zh_cn_response.status_code == 200
    assert "## 执行摘要" in zh_cn_response.json()["content"]
    assert "## Executive Summary" not in zh_cn_response.json()["content"]

    assert zh_tw_response.status_code == 200
    assert "## 执行摘要" in zh_tw_response.json()["content"]
    assert "## Executive Summary" not in zh_tw_response.json()["content"]

    assert ar_sa_response.status_code == 200
    assert "## الملخص التنفيذي" in ar_sa_response.json()["content"]
    assert "## Executive Summary" not in ar_sa_response.json()["content"]

    assert ar_eg_response.status_code == 200
    assert "## الملخص التنفيذي" in ar_eg_response.json()["content"]
    assert "## Executive Summary" not in ar_eg_response.json()["content"]


def test_export_html_endpoint_returns_html_document() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/export/html", json=_report_payload())

    assert response.status_code == 200
    content = response.json()["content"]
    assert "<!doctype html>" in content.lower()
    assert "<h1>Experiment Report</h1>" in content
    assert "@media print" in content
    assert "Executive Summary" in content


@pytest.mark.parametrize("endpoint", ["markdown", "html"])
@pytest.mark.parametrize("language", ["en", "ru", "de", "es", "fr", "zh", "ar"])
def test_report_exports_show_generated_guardrail_estimates(endpoint: str, language: Language) -> None:
    payload = _report_payload()
    response = TestClient(create_app()).post(
        f"/api/v1/export/{endpoint}", json=payload, headers={"Accept-Language": language},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    binary, continuous = payload["guardrail_metrics"]
    percentage_points = translate("report.guardrails.percentage_points", language=language)
    assert "report.guardrails." not in content
    assert translate("report.guardrails.baseline", language=language) in content
    assert translate("export.project.detectable_mde", language=language) in content
    assert "2.4%" in content
    assert f"{binary['detectable_mde_pp']} {percentage_points}" in content
    if endpoint == "markdown":
        assert f"| Refund value | continuous | 18 | {continuous['detectable_mde_absolute']} |" in content
    else:
        assert (
            "<td>Refund value</td><td>continuous</td><td>18</td>"
            f"<td>{continuous['detectable_mde_absolute']}</td>"
        ) in content
    for item in (binary, continuous):
        assert escape(item["note"]) in content


@pytest.mark.parametrize("endpoint", ["markdown", "html"])
def test_report_exports_preserve_zero_and_escape_guardrail_details(endpoint: str) -> None:
    payload = _report_payload()
    binary, continuous = payload["guardrail_metrics"]
    binary.update(name="*Error* | <b>", baseline=0, detectable_mde_pp=0, note="<script>|x\nnext")
    continuous.update(detectable_mde_absolute=0)
    payload["metrics_plan"]["guardrail"][0] = binary["name"]
    response = TestClient(create_app()).post(f"/api/v1/export/{endpoint}", json=payload)

    assert response.status_code == 200
    content = response.json()["content"]
    if endpoint == "markdown":
        assert r"| \*Error\* \| &lt;b&gt; | binary | 0% | 0 pp | &lt;script&gt;\|x next |" in content
        assert "| Refund value | continuous | 18 | 0 |" in content
    else:
        assert "<tr><td>*Error* | &lt;b&gt;</td><td>binary</td><td>0%</td><td>0 pp</td>" in content
        assert "<td>&lt;script&gt;|x\nnext</td></tr>" in content
        assert "<tr><td>Refund value</td><td>continuous</td><td>18</td><td>0</td>" in content
    assert "<script>" not in content
    assert "<b>" not in content


@pytest.mark.parametrize("endpoint", ["markdown", "html"])
def test_report_exports_keep_historical_guardrail_names(endpoint: str) -> None:
    payload = _report_payload()
    payload.pop("guardrail_metrics")
    response = TestClient(create_app()).post(f"/api/v1/export/{endpoint}", json=payload)

    assert response.status_code == 200
    content = response.json()["content"]
    assert "Payment error rate" in content
    assert "Detectable MDE" not in content


@pytest.mark.parametrize("endpoint", ["markdown", "html"])
def test_report_exports_keep_guardrail_notes_without_a_detectable_mde(endpoint: str) -> None:
    payload = _report_payload()
    payload["guardrail_metrics"][0].update(detectable_mde_pp=None, note="Estimate unavailable")
    response = TestClient(create_app()).post(f"/api/v1/export/{endpoint}", json=payload)

    assert response.status_code == 200
    content = response.json()["content"]
    if endpoint == "markdown":
        assert "| 2.4% | — | Estimate unavailable |" in content
    else:
        assert "<td>2.4%</td><td>—</td><td>Estimate unavailable</td>" in content


@pytest.mark.parametrize(("weights", "method", "cluster", "legacy", "heading"), [
    ([4, 1], "z_test", False, False, "Average n per variant"),
    ([4, 1], "z_test", False, True, "Planned sample n"),
    ([4, 1], "fisher_exact", False, False, None),
    ([4, 1], "z_test", True, False, None),
    ([1, 1], "z_test", False, False, None),
])
def test_text_exports_identify_what_the_planned_sample_measures(
    weights: list[int], method: str, cluster: bool, legacy: bool, heading: str | None,
) -> None:
    client = TestClient(create_app())
    project = _comparison_project_payload("Sample sizes")
    project["setup"]["traffic_split"] = weights
    cluster_params = {"randomization_unit": "cluster", "avg_cluster_size": 20, "icc": 0.1} if cluster else {}
    project["setup"].update(cluster_params)
    metrics = {"baseline_value": 0.25, "mde_pct": 50, "planned_test": method}
    project["metrics"].update(metrics)
    response = client.post("/api/v1/design", json=project)
    assert response.status_code == 200, response.text
    report = response.json()
    standalone = _standalone_payload(traffic_split=weights, **metrics, **cluster_params)
    standalone["design"] = report["experiment_design"]
    if legacy:
        report["calculations"].pop("planned_test", None)
        standalone["calculation"]["calculation_summary"].pop("planned_test")
    size = report["calculations"]["sample_size_per_variant"]

    for endpoint, payload in (("markdown", report), ("html", report), ("html-standalone", standalone)):
        response = client.post(f"/api/v1/export/{endpoint}", json=payload)
        assert response.status_code == 200
        if endpoint == "markdown":
            assert f"- {heading or 'Sample size per variant'}: {size}\n" in response.json()["content"]
        elif endpoint == "html":
            assert f'<div class="summary-label">{heading or "Users / variant"}</div>' in response.json()["content"]
        else:
            assert f'{size:,}</div><div class="metric-label">{heading or "Users / variant"}</div>' in response.text
            assert f'>{heading or "Sample size / variant"}</text>' in response.text


def test_unequal_sequential_report_distinguishes_planned_and_fixed_total_samples() -> None:
    client = TestClient(create_app())
    project = _comparison_project_payload("Sequential allocation")
    project["setup"]["traffic_split"] = [4, 1]
    project["constraints"]["n_looks"] = 3
    response = client.post("/api/v1/design", json=project)
    assert response.status_code == 200, response.text
    report = response.json()
    standalone = _standalone_payload(traffic_split=[4, 1], n_looks=3)
    standalone["design"] = report["experiment_design"]
    calculation = standalone["calculation"]
    fixed_total = calculation["results"]["total_sample_size"]
    assert f"{calculation['sequential_total_sample_size']} users in total" in report["executive_summary"]
    assert any(f"{fixed_total:,} users in total" in note for note in report["calculations"]["assumptions"])
    response = client.post("/api/v1/export/html-standalone", json=standalone)
    assert response.status_code == 200
    assert f"{fixed_total:,} users in total" in response.text


@pytest.mark.parametrize("endpoint", ["markdown", "html", "html-standalone"])
@pytest.mark.parametrize(("weights", "variant_count", "expected"), [
    ([4, 1], 2, "80% / 20%"),
    ([1, 2, 3], 3, "16.67% / 33.33% / 50%"),
    ([1, 31], 2, "3.13% / 96.88%"),
    ([99_999, 1], 2, "99.999% / 0.001%"),
    ([1, 30_000], 2, "0.0033% / 99.9967%"),
    ([4], 2, "—"),
    ([], 2, "—"),
    ([0, 1], 2, "—"),
])
def test_report_exports_display_traffic_weights_as_percentages(
    endpoint: str, weights: list[int], variant_count: int, expected: str,
) -> None:
    standalone = endpoint == "html-standalone"
    payload = _standalone_payload() if standalone else _report_payload()
    design = payload["design" if standalone else "experiment_design"]
    design["traffic_split"] = weights
    if variant_count == 3:
        design["variants"].append({"name": "C", "description": "Third variant"})

    response = TestClient(create_app()).post(f"/api/v1/export/{endpoint}", json=payload)

    assert response.status_code == 200
    content = response.text if standalone else response.json()["content"]
    if endpoint == "markdown":
        assert f"- Traffic split: {expected}\n" in content
    else:
        assert f"<th>Traffic split</th><td>{expected}</td>" in content


@pytest.mark.parametrize("legacy_weights", [None, "4, 1", [4, None], [4, "<script>"]])
def test_standalone_export_leaves_unreadable_traffic_weights_unspecified(legacy_weights: object) -> None:
    payload = _standalone_payload()
    if legacy_weights is None:
        payload["design"].pop("traffic_split")
    else:
        payload["design"]["traffic_split"] = legacy_weights

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert "<th>Traffic split</th><td>—</td>" in response.text


@pytest.mark.parametrize(("weights", "expected"), [
    ([2, 0.5], "80% / 20%"),
    ([1e308, 1e308], "50% / 50%"),
    ([1e308, 1], ">99.99% / 1e-306%"),
])
def test_standalone_export_normalizes_finite_json_numeric_weights(
    weights: list[float], expected: str,
) -> None:
    payload = _standalone_payload()
    payload["design"]["traffic_split"] = weights

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert f"<th>Traffic split</th><td>{escape(expected)}</td>" in response.text


@pytest.mark.parametrize("endpoint", ["html", "html-standalone"])
@pytest.mark.parametrize(("header", "language", "direction"), [
    ("ar-EG", "ar", "rtl"),
    ("ru-RU", "ru", "ltr"),
    ("ja-JP", "en", "ltr"),
])
def test_html_exports_declare_the_resolved_language_and_direction(
    endpoint: str, header: str, language: str, direction: str,
) -> None:
    standalone = endpoint == "html-standalone"
    response = TestClient(create_app()).post(
        f"/api/v1/export/{endpoint}",
        json=_standalone_payload() if standalone else _report_payload(),
        headers={"Accept-Language": header},
    )
    assert response.status_code == 200
    html = response.text if standalone else response.json()["content"]
    assert f'<html lang="{language}" dir="{direction}">' in html


def test_export_html_escapes_user_supplied_content() -> None:
    client = TestClient(create_app())
    payload = _report_payload()
    payload["executive_summary"] = "<script>alert(1)</script>"
    payload["recommendations"]["before_launch"] = ["<img src=x onerror=alert(2)>"]

    response = client.post("/api/v1/export/html", json=payload)

    assert response.status_code == 200
    content = response.json()["content"]
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert "<img src=x onerror=alert(2)>" not in content
    assert "&lt;img src=x onerror=alert(2)&gt;" in content


def test_export_html_standalone_endpoint_returns_self_contained_html_document() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/export/html-standalone", json=_standalone_payload())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Checkout redesign-report.html" in response.headers["content-disposition"]
    assert "@media print" in response.text
    assert "<svg" in response.text
    assert "Sensitivity Table" in response.text
    assert "Checkout redesign" in response.text
    assert "<li>Validate event quality before launch.</li>" in response.text


def test_standalone_html_download_preserves_the_unicode_project_name() -> None:
    payload = _standalone_payload()
    payload["project_name"] = "Тест оплаты 50%"
    origin = "http://127.0.0.1:5173"
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload, headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    exposed = response.headers.get("access-control-expose-headers", "")
    assert "content-disposition" in [name.strip().lower() for name in exposed.split(",")]
    header = Message()
    header["Content-Disposition"] = response.headers["content-disposition"]
    assert header.get_filename() == "Тест оплаты 50%-report.html"
    assert payload["project_name"] in response.text


def test_standalone_html_uses_fixed_metrics_when_an_interim_look_is_incomplete() -> None:
    payload = _standalone_payload(n_looks=3)
    calculation = payload["calculation"]
    fixed = calculation["results"]
    calculation["sequential_boundaries"][1]["info_fraction"] = None

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert re.findall(r'<div class="metric-value">([^<]*)</div>', response.text)[:4] == [
        f"{fixed['sample_size_per_variant']:,}", str(fixed["estimated_duration_days"]),
        f"{fixed['total_sample_size']:,}", "0.05",
    ]
    assert "Fixed-horizon estimates are shown" in response.text
    assert "Power Curve Approximation" in response.text


def test_standalone_html_keeps_readable_assumptions_and_warnings_from_a_partial_calculation() -> None:
    payload = _standalone_payload()
    calculation = payload["calculation"]
    calculation["assumptions"] = [None, "Traffic is stable.", {"state": "pending"}]
    calculation["warnings"] = [
        {},
        {"code": "LOW_TRAFFIC", "severity": "medium", "message": "Review the daily traffic."},
        {"code": None, "severity": ["medium"], "message": "Confirm the traffic source."},
        {"code": "SEASONALITY_PRESENT", "severity": "medium", "message": {"state": "pending"}},
    ]

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert "<li>Traffic is stable.</li>" in response.text
    assert '<div class="warning-medium"><strong>LOW_TRAFFIC</strong>' in response.text
    assert "Review the daily traffic." in response.text
    assert "Confirm the traffic source." in response.text
    assert "SEASONALITY_PRESENT" in response.text
    assert "<li>None</li>" not in response.text
    assert "pending" not in response.text
    assert "<strong>None</strong>" not in response.text
    assert "<strong>warning</strong><div></div>" not in response.text


def test_standalone_html_keeps_metrics_when_the_planned_test_is_unreadable() -> None:
    payload = _standalone_payload(
        metric_type="continuous", baseline_value=25, std_dev=10, planned_test="tost", equivalence_margin_pct=5,
    )
    calculation = payload["calculation"]
    calculation["calculation_summary"]["planned_test"] = {"state": "pending"}

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    n = calculation["results"]["sample_size_per_variant"]
    assert f'<div class="metric-value">{n:,}</div>' in response.text
    assert "Power Curve Approximation" not in response.text
    assert "Sensitivity Table" in response.text


@pytest.mark.parametrize(("metric_type", "planned_test", "has_curve"), [
    ("binary", "tost", False),
    ("unknown", "z_test", False),
    (["binary"], None, False),
    ("binary", None, True),
    (None, "z_test", True),
    (None, None, True),
])
def test_standalone_html_matches_planned_test_to_recorded_metric(
    metric_type: str | list[str] | None, planned_test: str | None, has_curve: bool,
) -> None:
    payload = _standalone_payload()
    summary = payload["calculation"]["calculation_summary"]
    for key, value in (("metric_type", metric_type), ("planned_test", planned_test)):
        if value is None:
            summary.pop(key)
        else:
            summary[key] = value

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert ("Power Curve Approximation" in response.text) == has_curve
    assert '<div class="metric-value">0.05</div><div class="metric-label">Alpha</div>' in response.text


@pytest.mark.parametrize(("language", "nine_days"), [
    ("en", "9d"), ("ru", "9 дн."), ("de", "9 Tg."), ("es", "9 d"),
    ("fr", "9 j"), ("zh", "9天"), ("ar", "9 ي"),
])
def test_standalone_export_localizes_both_charts(language: Language, nine_days: str) -> None:
    response = TestClient(create_app()).post(
        "/api/v1/export/html-standalone", json=_standalone_payload(), headers={"Accept-Language": language},
    )
    assert response.status_code == 200
    curve, grid = [ET.fromstring(svg) for svg in re.findall(r"<svg\b.*?</svg>", response.text, re.DOTALL)]

    def label(key: str) -> str:
        return translate(f"export.standalone.{key}", language=language)

    headings = re.findall(r"<h2>(.*?)</h2>", response.text)
    assert label("power_curve") in headings and label("sensitivity_table") in headings
    assert curve.get("aria-label") == label("power_curve_aria")
    assert grid.get("aria-label") == label("sensitivity_aria")
    curve_text = {node.text for node in curve.iter("text")}
    grid_text = {node.text for node in grid.iter("text")}
    assert {label("power_target"), label("sample_size_per_variant_axis")} <= curve_text
    assert {label("power_target"), label("mde"), label("na"), nine_days, "n=11,234"} <= grid_text
    assert label("duration") not in grid_text  # Rows represent MDE; duration is a cell value.


def test_standalone_curve_recovers_the_equivalence_method_from_the_report() -> None:
    payload = _standalone_payload(metric_type="continuous", baseline_value=45, std_dev=12, planned_test="tost", equivalence_margin_pct=5)
    calculation = payload["calculation"]
    report = _report_payload()["calculations"]
    report["planned_test"] = calculation["calculation_summary"].pop("planned_test")
    payload["report_calculations"] = report
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)
    assert response.status_code == 200, response.text
    title = re.search(r"<title>0\.70 · n=([\d,]+)</title>", response.text)
    assert title is not None
    direct = _standalone_payload(metric_type="continuous", baseline_value=45, std_dev=12, planned_test="tost", equivalence_margin_pct=5, power=0.7)
    assert int(title[1].replace(",", "")) == pytest.approx(direct["calculation"]["results"]["sample_size_per_variant"], abs=2)


@pytest.mark.parametrize("power", [0.79998, 0.80002])
def test_standalone_power_curve_marks_the_exact_configured_sample_size(power: float) -> None:
    payload = _standalone_payload(power=power)
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    curve, _ = [ET.fromstring(svg) for svg in re.findall(r"<svg\b.*?</svg>", response.text, re.DOTALL)]
    tick = next((node for node in curve.iter("text") if node.text == str(power)), None)
    assert tick is not None
    assert len(list(curve.iter("circle"))) == 5
    assert any((node.text or "").startswith("0.80 · n=") for node in curve.iter("title"))
    sample = payload["calculation"]["results"]["sample_size_per_variant"]
    assert any(
        dot.get("cx") == tick.get("x") and group.findtext("text") == f"{sample:,}"
        for group in curve.iter("g")
        if (dot := group.find("circle")) is not None
    )


def test_standalone_sensitivity_grid_distinguishes_close_power_and_mde_labels() -> None:
    payload = _standalone_payload()
    cells = payload["sensitivity"]["cells"]
    cells[1]["power"] = 0.8002
    cells[2]["mde"] = 5.0000001
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    _, grid = [ET.fromstring(svg) for svg in re.findall(r"<svg\b.*?</svg>", response.text, re.DOTALL)]
    labels = {node.text for node in grid.iter("text")}
    assert {"0.80", "0.8002", "5", "5.0000001"} <= labels


@pytest.mark.parametrize("omit_duration", [False, True], ids=["null", "missing"])
def test_standalone_export_preserves_sensitivity_cells_without_duration(omit_duration: bool) -> None:
    payload = _standalone_payload()
    cell = payload["sensitivity"]["cells"][0]
    if omit_duration:
        cell.pop("duration_days")
    else:
        cell["duration_days"] = None

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)

    assert response.status_code == 200
    assert "Power Curve Approximation" in response.text
    assert "Sensitivity Table" in response.text
    grid = ET.fromstring(re.findall(r"<svg\b.*?</svg>", response.text, re.DOTALL)[1])
    labels = [node.text for node in grid.iter("text")]
    assert {"n=11,234", "n=14,456", "11d"} <= set(labels)
    assert labels.count(translate("export.standalone.na", language="en")) == 2


@pytest.mark.parametrize("p_value", [0.049, 0.050001, 0.000002])
def test_standalone_html_preserves_statistical_precision(p_value: float) -> None:
    payload = _standalone_payload()
    payload["calculation"]["calculation_summary"]["alpha"] = 0.001
    payload["results"].update(
        observed_effect=0.0012, ci_lower=-0.0003, ci_upper=0.0027,
        p_value=p_value, observed_effect_relative=None,
    )
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)
    assert response.status_code == 200
    for label, value in [
        ("Alpha", "0.001"), ("Observed effect", "0.0012"), ("p-value", str(p_value)),
        ("Relative change", "—"),
    ]:
        assert f'<div class="metric-value">{value}</div><div class="metric-label">{label}</div>' in response.text
    assert "<th>Confidence interval</th><td>-0.0003 to 0.0027</td>" in response.text


@pytest.mark.parametrize(
    ("control", "treatment", "exposure", "ratio", "ratio_text", "relative"),
    [
        (1, 1, 100_001, 100_000 / 100_001, "0.99999", f"{-100 / 100_001}%"),
        (0, 36, 100_000, None, "undefined (no control events)", "—"),
        (36, 0, 100_000, 0, "0.0000", "-100%"),
    ],
)
def test_poisson_estimates_survive_project_reload_and_standalone_export(
    control: int, treatment: int, exposure: int, ratio: float | None, ratio_text: str, relative: str,
) -> None:
    client = TestClient(create_app())
    request = {"metric_type": "count", "count": {
        "control_events": control, "control_exposure": 100_000,
        "treatment_events": treatment, "treatment_exposure": exposure, "alpha": 0.05,
    }}
    calculated = client.post("/api/v1/results", json=request)
    assert calculated.status_code == 200
    analysis = calculated.json()
    assert analysis["effect_size"] == ratio
    if control == treatment:
        assert analysis["observed_effect"] == -1 / 10_000_100_000
    else:
        assert 0.9999 < analysis["power_achieved"] < 1

    project = _comparison_project_payload("Poisson event rates", "count")
    project["additional_context"]["observed_results"] = {"request": request, "analysis": analysis}
    created = client.post("/api/v1/projects", json=project)
    assert created.status_code == 200
    loaded = client.get(f"/api/v1/projects/{created.json()['id']}")
    assert loaded.status_code == 200
    saved = loaded.json()["payload"]["additional_context"]["observed_results"]
    assert saved["request"]["count"] == request["count"]
    assert saved["analysis"] == analysis

    payload = _standalone_payload(metric_type="count")
    payload["results"] = saved["analysis"]
    exported = client.post("/api/v1/export/html-standalone", json=payload)
    assert exported.status_code == 200
    assert f"Rate ratio {ratio_text}." in exported.text
    for label, value in [
        ("Observed effect", analysis["observed_effect"]), ("Relative change", relative),
        ("Power achieved", analysis["power_achieved"]),
    ]:
        assert f'<div class="metric-value">{value}</div><div class="metric-label">{label}</div>' in exported.text


def test_trimmed_effect_survives_project_reload_and_standalone_export() -> None:
    client = TestClient(create_app())
    request = {"metric_type": "trimmed_t", "ranked": {"control_values": [5] * 5, "treatment_values": [8] * 5}}
    response = client.post("/api/v1/results", json=request)
    assert response.status_code == 200
    analysis = response.json()

    project = _comparison_project_payload("Constant samples", "continuous")
    project["additional_context"]["observed_results"] = {"request": request, "analysis": analysis}
    created = client.post("/api/v1/projects", json=project)
    assert created.status_code == 200
    loaded = client.get(f"/api/v1/projects/{created.json()['id']}")
    assert loaded.status_code == 200
    restored = loaded.json()["payload"]["additional_context"]["observed_results"]["analysis"]
    assert restored == analysis

    payload = _standalone_payload()
    payload["results"] = restored
    exported = client.post("/api/v1/export/html-standalone", json=payload)
    assert exported.status_code == 200
    for label, value in [("Observed effect", "3"), ("Relative change", "60%"), ("p-value", "—")]:
        assert f'<div class="metric-value">{value}</div><div class="metric-label">{label}</div>' in exported.text
    assert "<th>Confidence interval</th><td>—</td>" in exported.text


def test_standalone_html_renders_advice_from_the_analysis_response() -> None:
    client = TestClient(create_app())
    payload = _standalone_payload()
    payload["ai_advice"] = {
        "available": True,
        "provider": "local_orchestrator",
        "model": "offline",
        "advice": {
            "brief_assessment": "Proceed with the A & B design.",
            "key_risks": ["Seasonality"],
            "design_improvements": [],
            "metric_recommendations": [],
            "interpretation_pitfalls": [],
            "additional_checks": [],
        },
        "raw_text": "Provider transcript",
        "error": None,
        "error_code": None,
    }
    response = client.post("/api/v1/export/html-standalone", json=payload)
    assert response.status_code == 200
    assert "<p>Proceed with the A &amp; B design.</p>" in response.text
    assert "<li>Seasonality</li>" in response.text
    assert "Provider transcript" not in response.text
    assert "local_orchestrator" not in response.text


def test_standalone_html_omits_unavailable_advice() -> None:
    payload = _standalone_payload()
    payload["ai_advice"] = {
        "available": False, "provider": "local_orchestrator", "model": "offline",
        "advice": None, "raw_text": None, "error": "Provider unavailable", "error_code": "request_error",
    }
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json=payload)
    assert response.status_code == 200
    assert "Post-experiment Results" in response.text
    assert "AI Recommendations" not in response.text
    assert "Provider unavailable" not in response.text


def test_export_comparison_markdown() -> None:
    client = TestClient(create_app())
    project_ids: list[str] = []

    for index, metric_type in enumerate(("binary", "binary", "continuous"), start=1):
        created = client.post(
            "/api/v1/projects",
            json=_comparison_project_payload(f"Comparison project {index}", metric_type),
        )
        assert created.status_code == 200
        project_ids.append(created.json()["id"])

        analysis = client.post(
            f"/api/v1/projects/{created.json()['id']}/analysis",
            json=_comparison_analysis_payload(
                metric_type=metric_type,
                total_sample_size=220 + (index * 40),
                estimated_duration_days=8 + index,
            ),
        )
        assert analysis.status_code == 200

    response = client.post(
        "/api/v1/export/comparison",
        json={"project_ids": project_ids, "format": "markdown"},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert "# Multi-project comparison" in content
    assert "## Shared insights" in content
    assert "Comparison project 1" in content
    assert "Comparison project 3" in content


def test_export_comparison_pdf() -> None:
    client = TestClient(create_app())
    project_ids: list[str] = []

    for index in range(2):
        created = client.post(
            "/api/v1/projects",
            json=_comparison_project_payload(f"PDF project {index + 1}"),
        )
        assert created.status_code == 200
        project_ids.append(created.json()["id"])

        analysis = client.post(
            f"/api/v1/projects/{created.json()['id']}/analysis",
            json=_comparison_analysis_payload(
                total_sample_size=240 + (index * 40),
                estimated_duration_days=9 + index,
            ),
        )
        assert analysis.status_code == 200

    response = client.post(
        "/api/v1/export/comparison",
        json={"project_ids": project_ids, "format": "pdf"},
    )

    assert response.status_code == 200
    pdf_bytes = base64.b64decode(response.json()["content"])
    assert pdf_bytes.startswith(b"%PDF")
