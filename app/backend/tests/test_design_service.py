import sys
from math import sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.i18n import (
    SUPPORTED_LANGUAGES,
    Language,
    reset_current_language,
    set_current_language,
)
from app.backend.app.services.calculations_service import calculate_experiment_metrics
from app.backend.app.services.design_service import (
    build_experiment_report,
    build_guardrail_section,
)
from app.backend.app.stats.binary import calculate_detectable_mde_binary


def _design_payload() -> dict[str, Any]:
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
            "hypothesis_statement": "If we simplify checkout, purchase conversion will increase.",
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

def test_design_service_builds_report_without_llm() -> None:
    payload = _design_payload()
    calculation_result = calculate_experiment_metrics(
        {
            "metric_type": payload["metrics"]["metric_type"],
            "baseline_value": payload["metrics"]["baseline_value"],
            "mde_pct": payload["metrics"]["mde_pct"],
            "alpha": payload["metrics"]["alpha"],
            "power": payload["metrics"]["power"],
            "expected_daily_traffic": payload["setup"]["expected_daily_traffic"],
            "audience_share_in_test": payload["setup"]["audience_share_in_test"],
            "traffic_split": payload["setup"]["traffic_split"],
            "variants_count": payload["setup"]["variants_count"],
            "seasonality_present": payload["constraints"]["seasonality_present"],
            "active_campaigns_present": payload["constraints"]["active_campaigns_present"],
            "long_test_possible": payload["constraints"]["long_test_possible"],
        }
    )

    report = build_experiment_report(payload, calculation_result)

    assert "executive_summary" in report
    assert report["calculations"]["sample_size_per_variant"] > 0
    assert report["experiment_design"]["variants"][0]["name"] == "A"
    assert report["metrics_plan"]["primary"] == ["purchase_conversion"]
    assert report["metrics_plan"]["guardrail"] == ["Payment error rate", "Refund value"]
    assert len(report["guardrail_metrics"]) == 2
    assert "statistical" in report["risks"]
    assert len(report["recommendations"]["before_launch"]) >= 1
    assert len(report["open_questions"]) >= 1


@pytest.mark.parametrize("weights", [[4, 1], [1, 4], [2, 1, 6], [1, 1, 1]])
def test_report_guardrail_sensitivity_matches_the_fixed_horizon_design(weights: list[int]) -> None:
    payload = _design_payload()
    payload["setup"].update(traffic_split=weights, variants_count=len(weights))
    payload["metrics"].update(baseline_value=0.1, mde_pct=20)
    payload["metrics"]["guardrail_metrics"][0]["baseline_rate"] = 10
    calculation = calculate_experiment_metrics({
        **payload["metrics"], **payload["setup"], **payload["constraints"], "n_looks": 3,
    })
    binary, continuous = build_experiment_report(payload, calculation)["guardrail_metrics"]
    # The binary guardrail is identical to the primary metric: inverting its fixed design
    # must recover the original two percentage points, within whole-user rounding.
    assert binary["detectable_mde_pp"] == pytest.approx(2.0, abs=0.003)
    total = calculation["results"]["total_sample_size"]
    group_sizes = [total * weight / sum(weights) for weight in weights]
    alpha = 0.05 / (len(weights) - 1)
    z = NormalDist().inv_cdf(1 - alpha / 2) + NormalDist().inv_cdf(0.8)
    expected = z * 6.5 * sqrt(1 / group_sizes[0] + 1 / min(group_sizes[1:]))
    assert continuous["detectable_mde_absolute"] == pytest.approx(expected, rel=1e-14)
    if len(set(weights)) > 1:
        for row in (binary, continuous):
            assert f"{total:,}" in row["note"]
            assert "fixed-horizon" in row["note"]


@pytest.mark.parametrize("direction", ["increase_is_bad", "decrease_is_bad"])
def test_report_omits_unattainable_binary_harm(direction: str) -> None:
    baseline = 99.99 if direction == "increase_is_bad" else 0.01
    guardrail = {"name": "Quality", "metric_type": "binary", "baseline_rate": baseline, "direction": direction}
    estimate, = build_guardrail_section([guardrail], 1000)
    assert estimate["detectable_mde_pp"] is None
    assert "80%" in estimate["note"] and "cannot" in estimate["note"]


@pytest.mark.parametrize(("weights", "icc"), [([1, 1], 0.02), ([4, 1], 0.02), ([4, 1], 0.0)])
def test_cluster_guardrails_use_effective_arm_sizes(weights: list[int], icc: float) -> None:
    payload = _design_payload()
    payload["metrics"].update(baseline_value=0.1, mde_pct=20)
    payload["metrics"]["guardrail_metrics"][0]["baseline_rate"] = 10
    payload["setup"].update(traffic_split=weights, randomization_unit="cluster", avg_cluster_size=100, icc=icc)
    calculation = calculate_experiment_metrics({**payload["metrics"], **payload["setup"], **payload["constraints"]})
    binary, continuous = build_experiment_report(payload, calculation)["guardrail_metrics"]

    assert binary["detectable_mde_pp"] == pytest.approx(2, abs=0.003)
    design_effect = 1 + 99 * icc
    effective_total = calculation["results"]["total_sample_size"] / design_effect
    control_n, treatment_n = (effective_total * w / sum(weights) for w in weights)
    z = NormalDist().inv_cdf(0.975) + NormalDist().inv_cdf(0.8)
    assert continuous["detectable_mde_absolute"] == pytest.approx(
        z * 6.5 * sqrt(1 / control_n + 1 / treatment_n), rel=1e-14,
    )
    assert all(f"({design_effect:g})" in row["note"] and "guardrail" in row["note"] for row in (binary, continuous))


def test_cluster_guardrails_need_clustering_assumptions_for_power() -> None:
    payload = _design_payload()
    payload["setup"]["randomization_unit"] = "cluster"
    calculation = calculate_experiment_metrics({**payload["metrics"], **payload["setup"], **payload["constraints"]})
    binary, continuous = build_experiment_report(payload, calculation)["guardrail_metrics"]

    assert binary["detectable_mde_pp"] is None and continuous["detectable_mde_absolute"] is None
    assert [binary["baseline"], continuous["baseline"]] == [2.4, 18]
    assert all("cluster size" in row["note"] and "correlation" in row["note"] for row in (binary, continuous))


def test_decreasing_guardrail_matches_increasing_complement() -> None:
    def estimate(baseline: float, direction: str) -> float:
        metric = {"name": "Quality", "metric_type": "binary", "baseline_rate": baseline, "direction": direction}
        return build_guardrail_section([metric], 1000)[0]["detectable_mde_pp"]

    decrease = estimate(15, "decrease_is_bad")
    assert decrease == pytest.approx(estimate(85, "increase_is_bad"), rel=1e-14)
    assert decrease != estimate(15, "increase_is_bad")


def test_guardrail_section_uses_experiment_alpha_and_power() -> None:
    guardrails = [{"name": "Payment error rate", "metric_type": "binary", "baseline_rate": 2.4}]
    primary_n = 45000

    default_section = build_guardrail_section(guardrails, primary_n)
    strict_section = build_guardrail_section(guardrails, primary_n, alpha=0.01, power=0.9)

    expected_strict = calculate_detectable_mde_binary(
        n=primary_n, baseline_rate=0.024, alpha=0.01, power=0.9
    )
    assert strict_section[0]["detectable_mde_pp"] == expected_strict * 100
    # stricter alpha and higher power need a larger detectable effect at the same N
    assert strict_section[0]["detectable_mde_pp"] > default_section[0]["detectable_mde_pp"]


@pytest.mark.parametrize(("guardrail", "key", "expected"), [
    ({"name": "Errors", "metric_type": "binary", "baseline_rate": 10.0}, "detectable_mde_pp", 1.9797016717317528),
    ({"name": "Refund", "metric_type": "continuous", "baseline_mean": 18.0, "std_dev": 6.5},
     "detectable_mde_absolute", 0.41144967857477734),
])
def test_guardrail_mde_at_small_alpha(guardrail: dict, key: str, expected: float) -> None:
    estimate, = build_guardrail_section([guardrail], 45000, alpha=5e-18, power=0.8)
    assert estimate[key] == pytest.approx(expected, rel=1e-14)


def test_small_detectable_changes_survive_in_report_values_and_notes() -> None:
    binary, continuous = build_guardrail_section([
        {"name": "Errors", "metric_type": "binary", "baseline_rate": 1e-5},
        {"name": "Delay", "metric_type": "continuous", "baseline_mean": 1, "std_dev": 1e-6},
    ], 10**12)

    assert binary["detectable_mde_pp"] == pytest.approx(1.2568375211060446e-7, rel=1e-14, abs=0)
    assert continuous["detectable_mde_absolute"] == pytest.approx(3.9620398115993456e-12, rel=1e-14, abs=0)
    assert "1.26e-07" in binary["note"]
    assert "3.962e-12" in continuous["note"]


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_guardrail_notes_quote_the_power_used_for_both_estimates(language: Language) -> None:
    token = set_current_language(language)
    try:
        estimates = build_guardrail_section([
            {"name": "Errors", "metric_type": "binary", "baseline_rate": 2.4},
            {"name": "Refunds", "metric_type": "continuous", "baseline_mean": 18.0, "std_dev": 6.5},
        ], 45000, power=0.875)
    finally:
        reset_current_language(token)

    for estimate in estimates:
        note = estimate["note"].replace(" ", "").replace("\u00a0", "").replace(",", ".")
        assert "87.5%" in note
