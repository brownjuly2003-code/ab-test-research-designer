import math
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.main import create_app
from app.backend.app.stats.sequential import (
    obrien_fleming_boundaries,
    sequential_sample_size_inflation,
)


def test_single_look_is_standard_z() -> None:
    boundaries = obrien_fleming_boundaries(1, alpha=0.05)

    assert len(boundaries) == 1
    assert abs(boundaries[0]["z_boundary"] - 1.96) < 0.01


def test_five_looks_final_boundary() -> None:
    boundaries = obrien_fleming_boundaries(5, alpha=0.05)

    assert len(boundaries) == 5
    assert abs(boundaries[-1]["z_boundary"] - 2.04) < 0.1


# Two-sided Lan-DeMets O'Brien-Fleming final-look z-boundaries obtained by
# numerically inverting the same cumulative spending function reported by the
# API. These regression values keep the spending and boundary construction from
# drifting apart again.
COHERENT_OBF_FINAL_Z = {
    (2, 0.05): 1.97931134,
    (3, 0.05): 2.01524672,
    (4, 0.05): 2.04263849,
    (5, 0.05): 2.06350110,
    (4, 0.01): 2.61484153,
    (4, 0.10): 1.76566203,
}


def test_final_boundary_matches_coherent_obf_references() -> None:
    for (n_looks, alpha), expected_z in COHERENT_OBF_FINAL_Z.items():
        final_z = obrien_fleming_boundaries(n_looks, alpha=alpha)[-1]["z_boundary"]
        assert abs(final_z - expected_z) < 2e-4, (
            f"OBF final z for {n_looks} looks / alpha={alpha}: got {final_z}, expected {expected_z}"
        )


def test_reported_spending_and_boundaries_use_one_construction() -> None:
    boundaries = obrien_fleming_boundaries(4, alpha=0.05)

    assert boundaries[0]["p_boundary"] == boundaries[0]["incremental_alpha"]
    assert math.isclose(
        sum(boundary["incremental_alpha"] for boundary in boundaries),
        0.05,
        rel_tol=0.0,
        abs_tol=5e-6,
    )


def test_boundaries_monotone_decreasing() -> None:
    boundaries = obrien_fleming_boundaries(5, alpha=0.05)
    z_values = [entry["z_boundary"] for entry in boundaries]

    assert all(z_values[index] >= z_values[index + 1] for index in range(len(z_values) - 1))


def test_inflation_increases_with_looks() -> None:
    factors = [sequential_sample_size_inflation(looks) for looks in range(1, 6)]

    assert all(factors[index] <= factors[index + 1] for index in range(len(factors) - 1))
    assert factors[0] == 1.0


# Independent SciPy 128-point transition integration + brentq in
# scripts/run_statistical_oracle.py, alpha=.05, directional power=.80.
@pytest.mark.parametrize("looks, expected", [
    (2, 1.0086659085112748), (3, 1.0221334437098772),
    (4, 1.0312791425043475), (5, 1.037729654564364),
    (10, 1.0534227541334553), (20, 1.0631527280067259),
])
def test_inflation_matches_independent_reference(looks: int, expected: float) -> None:
    assert sequential_sample_size_inflation(looks) == pytest.approx(expected, abs=2e-8, rel=0)


def test_inflation_depends_on_alpha_and_power() -> None:
    default = sequential_sample_size_inflation(5, 0.05, 0.8)
    assert abs(default - sequential_sample_size_inflation(5, 0.01, 0.8)) > 0.01
    assert abs(default - sequential_sample_size_inflation(5, 0.05, 0.9)) > 0.001


@pytest.mark.parametrize("looks", [1, 5])
@pytest.mark.parametrize("power", [0.01, 0.025])
def test_inflation_rejects_nonpositive_fixed_drift(looks: int, power: float) -> None:
    with pytest.raises(ValueError, match="power"):
        sequential_sample_size_inflation(looks, 0.05, power)


# Independent SciPy reference (scripts/run_statistical_oracle.py,
# _reference_sequential_inflation, 128 nodes, xtol 1e-12), run 2026-11-20 at
# the edges of the validated sizing domain; printed to 10 decimals.
@pytest.mark.parametrize("alpha,power,expected", [
    (1e-4, 0.8, 1.0141655708),
    (1e-4, 0.999999, 1.0101826614),
    (0.05, 0.999999, 1.0399966942),
])
def test_inflation_matches_reference_at_validated_domain_edges(
    alpha: float, power: float, expected: float,
) -> None:
    assert sequential_sample_size_inflation(20, alpha, power) == pytest.approx(
        expected, abs=2e-8, rel=0,
    )


# Outside the validated domain the stdlib quadrature drifts from the reference
# (K=20: 2.6e-4 at alpha'=1e-6/power=.999999, factors below 1 at alpha'=1e-10
# or power=1-1e-16), so the function refuses instead of returning a number.
@pytest.mark.parametrize("looks", [1, 20])
@pytest.mark.parametrize("alpha,power,match", [
    (9.9e-5, 0.8, "per-comparison alpha"),
    (1e-10, 0.8, "per-comparison alpha"),
    (0.05, 0.9999991, "power up to"),
    (0.05, 1 - 1e-16, "power up to"),
])
def test_inflation_rejects_inputs_outside_validated_domain(
    looks: int, alpha: float, power: float, match: str,
) -> None:
    with pytest.raises(ValueError, match=match):
        sequential_sample_size_inflation(looks, alpha, power)


@pytest.fixture(scope="module")
def sequential_client() -> TestClient:
    return TestClient(create_app())


def _sequential_payload(metric_type: str = "binary", **overrides: object) -> dict[str, object]:
    return {
        "metric_type": metric_type,
        "baseline_value": 0.042 if metric_type == "binary" else 10,
        "std_dev": 5 if metric_type in ("continuous", "ratio") else None,
        "mde_pct": 5,
        "alpha": 0.05,
        "power": 0.8,
        "expected_daily_traffic": 12000,
        "audience_share_in_test": 0.6,
        "traffic_split": [50, 50],
        "variants_count": 2,
        "n_looks": 5,
        **overrides,
    }


@pytest.mark.parametrize("metric_type", ["binary", "continuous", "ratio", "count"])
@pytest.mark.parametrize("alpha,power,expected", [
    (0.05, 0.8, 1.037729654564364),
    (0.01, 0.8, 1.0174949390984795),
    (0.05, 0.9, 1.0351126224084293),
])
def test_calculator_adjusted_sample_size_uses_independent_factor(
    sequential_client: TestClient, metric_type: str, alpha: float, power: float, expected: float,
) -> None:
    response = sequential_client.post(
        "/api/v1/calculate", json=_sequential_payload(metric_type, alpha=alpha, power=power),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["sequential_inflation_factor"] == round(expected, 4)
    assert result["sequential_adjusted_sample_size"] == math.ceil(
        result["results"]["sample_size_per_variant"] * expected
    )


@pytest.mark.parametrize("metric_type", ["binary", "continuous"])
@pytest.mark.parametrize("power", [0.01, 0.025])
def test_calculator_nonpositive_drift_is_validation_error(
    sequential_client: TestClient, metric_type: str, power: float,
) -> None:
    payload = _sequential_payload(metric_type, power=power)
    fixed = sequential_client.post("/api/v1/calculate", json={**payload, "n_looks": 1})
    assert fixed.status_code == 200, fixed.text
    response = sequential_client.post("/api/v1/calculate", json=payload)
    assert response.status_code == 422, response.text
    assert "positive fixed-design drift" in response.text


@pytest.mark.parametrize("overrides,message", [
    # .0008/9 is outside only after Bonferroni; .00091/9 is just inside.
    (
        {"alpha": 0.0008, "variants_count": 10, "traffic_split": [10] * 10},
        "per-comparison alpha",
    ),
    ({"power": 0.9999995}, "power up to"),
])
def test_calculator_outside_validated_domain_is_validation_error(
    sequential_client: TestClient, overrides: dict[str, object], message: str,
) -> None:
    payload = _sequential_payload("continuous", **overrides)
    fixed = sequential_client.post("/api/v1/calculate", json={**payload, "n_looks": 1})
    assert fixed.status_code == 200, fixed.text
    response = sequential_client.post("/api/v1/calculate", json=payload)
    assert response.status_code == 422, response.text
    assert message in response.text
    inside = sequential_client.post(
        "/api/v1/calculate", json={**payload, "alpha": 0.00091, "power": 0.999999},
    )
    assert inside.status_code == 200, inside.text


def test_calculator_more_looks_than_sizing_supports_is_validation_error(
    sequential_client: TestClient,
) -> None:
    # Codex audit 2026-11-20: the field allows 100 looks (stored projects keep loading), the
    # sizing 20; K=21 passed the schema and the service's ValueError became a 400.
    payload = _sequential_payload("continuous", n_looks=20)
    assert sequential_client.post("/api/v1/calculate", json=payload).status_code == 200
    response = sequential_client.post("/api/v1/calculate", json={**payload, "n_looks": 21})
    assert response.status_code == 422, response.text
    assert "n_looks must be between 1 and 20, got 21" in response.text


@pytest.mark.parametrize("metric_type", ["binary", "continuous", "ratio", "count"])
@pytest.mark.parametrize("power,expected", [
    (0.02, 1.0475275891551246),
    (0.8, 1.0264603391794243),
    (0.9, 1.0247162343828842),
])
def test_calculator_inflation_uses_bonferroni_alpha(
    sequential_client: TestClient, metric_type: str, power: float, expected: float,
) -> None:
    # Independent oracle: K=5, alpha'=.025. Power .02 is valid at alpha'
    # although it would be outside the domain at the nominal alpha=.05.
    response = sequential_client.post("/api/v1/calculate", json=_sequential_payload(
        metric_type, power=power, variants_count=3, traffic_split=[34, 33, 33],
    ))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["sequential_inflation_factor"] == round(expected, 4)
    assert result["sequential_adjusted_sample_size"] == math.ceil(
        result["results"]["sample_size_per_variant"] * expected
    )
    # Boundaries spend the same per-comparison alpha' the size was computed for (owner-delegated
    # decision 2026-11-20). With the nominal .05 the final z was 2.0635 and a plan sized for
    # 80% power at alpha'=.025 was monitored at a looser, per-comparison .05.
    final = result["sequential_boundaries"][-1]
    assert final["cumulative_alpha_spent"] == 0.025
    assert final["z_boundary"] == 2.3183


@pytest.mark.parametrize("alpha,power,expected", [
    (0.05, 0.0251, 1.0688118069907127),
    (0.05, 0.1, 1.0578191402652815),
    (0.05, 0.25, 1.0503556501772358),
    (0.05, 0.5, 1.0438998798333037),
    (0.9, 0.46, 3.103011378088771),
])
def test_low_directional_power_matches_independent_reference(
    sequential_client: TestClient, alpha: float, power: float, expected: float,
) -> None:
    assert sequential_sample_size_inflation(5, alpha, power) == pytest.approx(
        expected, abs=2e-8, rel=0,
    )
    response = sequential_client.post("/api/v1/calculate", json=_sequential_payload(
        "continuous", alpha=alpha, power=power,
    ))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["sequential_inflation_factor"] == round(expected, 4)
    assert result["sequential_adjusted_sample_size"] == math.ceil(
        result["results"]["sample_size_per_variant"] * expected
    )


@pytest.mark.parametrize("alpha,power,expected_limit", [
    (0.05, 0.025000000000001, 1.0688441329864),
    (0.5, math.nextafter(0.25, 1.0), 1.4307997490765),
])
def test_positive_drift_near_zero_has_finite_correct_inflation(
    sequential_client: TestClient, alpha: float, power: float, expected_limit: float,
) -> None:
    # Independent 256-node SciPy transitions: differentiate upper-exit power
    # at zero (five-point central differences with Richardson extrapolation).
    # Steps .02/.01/.005 give these limiting ratios within 8e-13.
    assert sequential_sample_size_inflation(5, alpha, power) == pytest.approx(
        expected_limit, abs=2e-8, rel=0,
    )
    response = sequential_client.post("/api/v1/calculate", json=_sequential_payload(
        "continuous", alpha=alpha, power=power,
    ))
    assert response.status_code == 200, response.text
    assert response.json()["sequential_inflation_factor"] == round(expected_limit, 4)


# Published rounded output of HEAD c80bb72af5956f47ee651cecbc6c8ad356b657ad,
# generated from git show HEAD:app/backend/app/stats/sequential.py, not new code.
# Fields: information fraction, cumulative spend, incremental spend, z, nominal p.
@pytest.mark.parametrize("alpha,rows", [
    (0.1, [(1.0, 0.1, 0.1, 1.6449, 0.1)]),
    (0.05, [
        (0.3333, 0.000687, 0.000687, 3.3948, 0.000687),
        (0.6667, 0.016375, 0.015688, 2.4067, 0.016096),
        (1.0, 0.05, 0.033625, 2.0152, 0.043879),
    ]),
    (0.01, [
        (0.05, 0.0, 0.0, 11.5195, 0.0),
        (0.10, 0.0, 0.0, 8.1455, 0.0),
        (0.15, 0.0, 0.0, 6.6508, 0.0),
        (0.20, 0.0, 0.0, 5.76, 0.0),
        (0.25, 0.0, 0.0, 5.154, 0.0),
        (0.30, 0.000003, 0.000002, 4.7104, 0.000002),
        (0.35, 0.000013, 0.000011, 4.3695, 0.000012),
        (0.40, 0.000046, 0.000033, 4.0978, 0.000042),
        (0.45, 0.000123, 0.000077, 3.8752, 0.000107),
        (0.50, 0.000270, 0.000147, 3.6887, 0.000225),
        (0.55, 0.000514, 0.000244, 3.5298, 0.000416),
        (0.60, 0.000883, 0.000369, 3.3924, 0.000693),
        (0.65, 0.001399, 0.000516, 3.2722, 0.001067),
        (0.70, 0.002079, 0.000680, 3.1659, 0.001546),
        (0.75, 0.002936, 0.000857, 3.0711, 0.002132),
        (0.80, 0.003978, 0.001042, 2.9860, 0.002827),
        (0.85, 0.005208, 0.001230, 2.9090, 0.003626),
        (0.90, 0.006624, 0.001416, 2.8390, 0.004526),
        (0.95, 0.008224, 0.001599, 2.7749, 0.005521),
        (1.00, 0.010000, 0.001776, 2.7162, 0.006604),
    ]),
])
def test_rounded_boundaries_preserve_published_output(alpha: float, rows: list[tuple]) -> None:
    keys = ("info_fraction", "cumulative_alpha_spent", "incremental_alpha", "z_boundary", "p_boundary")
    expected = [
        {**dict(zip(keys, row, strict=True)), "look": index, "is_final": index == len(rows)}
        for index, row in enumerate(rows, 1)
    ]
    assert obrien_fleming_boundaries(len(rows), alpha) == expected


def test_calculate_endpoint_returns_sequential_boundaries_and_warning() -> None:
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
            "n_looks": 5,
        },
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["sequential_boundaries"] is not None
    assert len(payload["sequential_boundaries"]) == 5
    assert payload["sequential_adjusted_sample_size"] > payload["results"]["sample_size_per_variant"]
    assert payload["sequential_inflation_factor"] > 1.0
    assert any(
        warning["code"] == "INTERIM_LOOKS_INCREASE_SAMPLE"
        for warning in payload["warnings"]
    )


def test_calculate_endpoint_keeps_fixed_horizon_response_when_n_looks_is_one() -> None:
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
            "n_looks": 1,
        },
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["sequential_boundaries"] is None
    assert payload["sequential_adjusted_sample_size"] is None
    assert payload["sequential_inflation_factor"] is None


def test_analyze_endpoint_propagates_n_looks_from_constraints() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/analyze",
        json={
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
                "n_looks": 5,
            },
            "additional_context": {
                "llm_context": "Previous tests showed mixed results.",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["calculations"]["sequential_boundaries"] is not None
    assert len(payload["calculations"]["sequential_boundaries"]) == 5
    assert payload["calculations"]["sequential_adjusted_sample_size"] > payload["calculations"]["results"]["sample_size_per_variant"]

    # Codex audit 2026-11-20 (major, design_service.py:129): the report quoted the fixed-horizon
    # size and duration while live monitoring places its looks on the sequential maximum.
    calculations = payload["calculations"]
    report = payload["report"]
    sequential_n = calculations["sequential_adjusted_sample_size"]
    assert calculations["sequential_total_sample_size"] == sequential_n * 2
    assert calculations["sequential_duration_days"] >= calculations["results"]["estimated_duration_days"]
    assert report["calculations"]["sample_size_per_variant"] == sequential_n
    assert report["calculations"]["total_sample_size"] == sequential_n * 2
    assert report["calculations"]["estimated_duration_days"] == calculations["sequential_duration_days"]
    assert report["experiment_design"]["recommended_duration_days"] == calculations["sequential_duration_days"]
    assert f"with {sequential_n} users per variant" in report["executive_summary"]
    assert f"estimates {calculations['sequential_duration_days']} days" in report["executive_summary"]
    note = report["calculations"]["assumptions"][-1]
    assert "Group-sequential plan with 5 looks" in note
    assert f"{calculations['results']['sample_size_per_variant']:,} users per variant" in note
    assert f"({calculations['results']['estimated_duration_days']} days)" in note


def test_calculator_reports_the_sequential_total_and_duration(sequential_client: TestClient) -> None:
    payload = _sequential_payload(
        baseline_value=0.1, mde_pct=10, expected_daily_traffic=10000, audience_share_in_test=1.0,
    )
    response = sequential_client.post("/api/v1/calculate", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    # The fixed-horizon design is unchanged: 14751 per variant, 29502 in total, 3 days.
    assert result["results"]["sample_size_per_variant"] == 14751
    assert result["results"]["total_sample_size"] == 29502
    assert result["results"]["estimated_duration_days"] == 3
    # 14751 * 1.0377296... -> 15308 per variant; 30616 / 10000 per day -> 4 days.
    assert result["sequential_adjusted_sample_size"] == 15308
    assert result["sequential_total_sample_size"] == 30616
    assert result["sequential_duration_days"] == 4

    fixed = sequential_client.post("/api/v1/calculate", json={**payload, "n_looks": 1}).json()
    assert fixed["sequential_total_sample_size"] is None
    assert fixed["sequential_duration_days"] is None


def test_duration_warning_judges_the_sequential_maximum(sequential_client: TestClient) -> None:
    # 540 users a day: the fixed-horizon 29502 takes 55 days, the sequential 30616 takes 57,
    # past the 56-day recommendation. The plan may run that long, so it is warned about.
    payload = _sequential_payload(
        baseline_value=0.1, mde_pct=10, expected_daily_traffic=540, audience_share_in_test=1.0,
    )
    sequential = sequential_client.post("/api/v1/calculate", json=payload).json()
    assert sequential["results"]["estimated_duration_days"] == 55
    assert sequential["sequential_duration_days"] == 57
    assert "LONG_DURATION" in [warning["code"] for warning in sequential["warnings"]]

    fixed = sequential_client.post("/api/v1/calculate", json={**payload, "n_looks": 1}).json()
    assert "LONG_DURATION" not in [warning["code"] for warning in fixed["warnings"]]


def test_planned_design_size_keeps_one_design_for_an_older_stored_analysis() -> None:
    from app.backend.app.services.calculations_service import planned_design_size

    results = {"sample_size_per_variant": 100, "total_sample_size": 200, "estimated_duration_days": 7}
    # Stored before the sequential total and duration existed: no mixing of the two designs.
    stored = {"results": results, "sequential_adjusted_sample_size": 104}
    assert planned_design_size(stored) == {
        "sequential": False, **results, "clusters_per_variant": None,
    }
    current = {
        **stored, "sequential_total_sample_size": 208, "sequential_duration_days": 8,
    }
    assert planned_design_size(current) == {
        "sequential": True, "sample_size_per_variant": 104, "total_sample_size": 208,
        "estimated_duration_days": 8, "clusters_per_variant": None,
    }


def test_tiny_alpha_early_boundary_matches_its_marginal_spend() -> None:
    # Codex audit 2026-11-20: before exact sizing (parent of 4c859b9a), K=20, alpha=1e-4,
    # look 6 displayed 6.9680, whose two-sided tail (3.2e-12) is 2.7 times the 1.21e-12 spent
    # there. The earlier looks hold negligible crossing mass, so the boundary's marginal tail
    # must match the increment.
    assert obrien_fleming_boundaries(20, alpha=1e-4)[5]["z_boundary"] == 7.1035
    from app.backend.app.stats.sequential import _obf_design

    design_look = _obf_design(20, 1e-4)[5]
    assert math.erfc(design_look.z / math.sqrt(2)) == pytest.approx(design_look.incremental_spent, rel=1e-2)


@pytest.mark.parametrize("alpha,limit", [(1e-4, 1.007767578621), (0.05, 1.068844129601)])
def test_power_domain_is_checked_on_the_inputs_not_the_rounded_quantile_sum(alpha: float, limit: float) -> None:
    # Codex audit 2026-11-20: the rounded z_(1-alpha/2) + z_power accepted power == alpha/2
    # (alpha'=1e-4 -> N=2) and rejected nextafter(alpha/2, 1) at alpha'=.05.
    with pytest.raises(ValueError, match="power > alpha / 2"):
        sequential_sample_size_inflation(5, alpha, alpha / 2)
    # Just above alpha/2 the drift is ~1e-17: R is its zero-drift limit. ``limit`` is the
    # independent SciPy gain-form reference at drift 1e-7 (K=5), good to ~1e-8 there.
    assert sequential_sample_size_inflation(5, alpha, math.nextafter(alpha / 2, 1)) == pytest.approx(limit, abs=2e-8)


@pytest.mark.parametrize("power,expected", [
    # alpha'=5e-4, K=20 at fixed drift 1e-5 (the audit point; 6.7e-7 off before), 0.0499 and 0.0501,
    # either side of the gain-form switch. Expected: independent SciPy gain-form reference,
    # 128-node transition quadrature, brentq rtol 1e-14 (2026-11-20); production is within 2e-10.
    (0.00025000933328241993, 1.0337208156918),
    (0.00030083950399627143, 1.0334209440232),
    (0.0003010613734976257, 1.0334197519997),
])
def test_inflation_near_null_power_matches_gain_form_reference(power: float, expected: float) -> None:
    assert sequential_sample_size_inflation(20, 5e-4, power) == pytest.approx(expected, abs=1e-9)
