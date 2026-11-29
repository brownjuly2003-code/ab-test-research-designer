import math
import sys
from pathlib import Path
from time import perf_counter

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.main import create_app
from app.backend.app.services.monte_carlo_service import (
    beta_probability_treatment_beats_control,
    simulate_comparison,
    simulate_thompson_sampling,
    simulate_uplift_distribution,
)
from app.backend.tests.test_api_routes import _create_saved_project


def test_simulate_uplift_distribution_is_deterministic_with_seed() -> None:
    first = simulate_uplift_distribution(
        baseline_conversion=0.041,
        observed_conversion_a=0.0472,
        sample_size_a=10020,
        observed_conversion_b=0.0472,
        sample_size_b=10020,
        num_simulations=2000,
        seed=42,
    )
    second = simulate_uplift_distribution(
        baseline_conversion=0.041,
        observed_conversion_a=0.0472,
        sample_size_a=10020,
        observed_conversion_b=0.0472,
        sample_size_b=10020,
        num_simulations=2000,
        seed=42,
    )

    assert first["percentiles"] == second["percentiles"]
    assert first["simulated_uplifts"] == second["simulated_uplifts"]


def test_simulate_uplift_distribution_is_stochastic_without_seed() -> None:
    first = simulate_uplift_distribution(
        baseline_conversion=0.041,
        observed_conversion_a=0.0472,
        sample_size_a=10020,
        observed_conversion_b=0.0472,
        sample_size_b=10020,
        num_simulations=2000,
        seed=None,
    )
    second = simulate_uplift_distribution(
        baseline_conversion=0.041,
        observed_conversion_a=0.0472,
        sample_size_a=10020,
        observed_conversion_b=0.0472,
        sample_size_b=10020,
        num_simulations=2000,
        seed=None,
    )

    assert first["percentiles"] != second["percentiles"]
    assert first["simulated_uplifts"] != second["simulated_uplifts"]


def test_simulate_uplift_distribution_stays_near_coin_flip_for_equal_rates() -> None:
    result = simulate_uplift_distribution(
        baseline_conversion=0.041,
        observed_conversion_a=0.041,
        sample_size_a=10000,
        observed_conversion_b=0.041,
        sample_size_b=10000,
        num_simulations=10000,
        seed=42,
    )

    assert 0.45 <= result["probability_uplift_positive"] <= 0.55


def test_simulate_uplift_distribution_is_wide_for_tiny_samples() -> None:
    result = simulate_uplift_distribution(
        baseline_conversion=0.1,
        observed_conversion_a=0.2,
        sample_size_a=10,
        observed_conversion_b=0.2,
        sample_size_b=10,
        num_simulations=10000,
        seed=42,
    )

    width = result["percentiles"]["95"] - result["percentiles"]["5"]
    assert width > 0.3


@pytest.mark.parametrize(
    (
        "control_users",
        "control_conversions",
        "treatment_users",
        "treatment_conversions",
    ),
    (
        (1000, 100, 1000, 123),
        (30000, 17300, 25000, 14591),
    ),
)
def test_beta_probability_matches_seeded_monte_carlo_cross_check(
    control_users: int,
    control_conversions: int,
    treatment_users: int,
    treatment_conversions: int,
) -> None:
    num_simulations = 200_000
    probability = beta_probability_treatment_beats_control(
        control_users=control_users,
        control_conversions=control_conversions,
        treatment_users=treatment_users,
        treatment_conversions=treatment_conversions,
    )
    simulation = simulate_uplift_distribution(
        baseline_conversion=control_conversions / control_users,
        observed_conversion_a=control_conversions / control_users,
        sample_size_a=control_users,
        observed_conversion_b=treatment_conversions / treatment_users,
        sample_size_b=treatment_users,
        num_simulations=num_simulations,
        seed=7107,
    )
    monte_carlo_probability = simulation["probability_uplift_positive"]
    monte_carlo_standard_error = math.sqrt(
        probability * (1.0 - probability) / num_simulations
    )

    assert monte_carlo_probability == pytest.approx(
        probability,
        abs=3.0 * monte_carlo_standard_error,
    )


def test_simulate_comparison_finishes_quickly_for_three_projects() -> None:
    projects = [
        {
            "id": "p-1",
            "metric_type": "binary",
            "observed_results": {
                "metric_type": "binary",
                "control_rate": 0.041,
                "treatment_rate": 0.0472,
            },
            "observed_sample_sizes": {"control": 10000, "treatment": 10020},
        },
        {
            "id": "p-2",
            "metric_type": "binary",
            "observed_results": {
                "metric_type": "binary",
                "control_rate": 0.041,
                "treatment_rate": 0.05,
            },
            "observed_sample_sizes": {"control": 10000, "treatment": 10010},
        },
        {
            "id": "p-3",
            "metric_type": "binary",
            "observed_results": {
                "metric_type": "binary",
                "control_rate": 0.041,
                "treatment_rate": 0.045,
            },
            "observed_sample_sizes": {"control": 10000, "treatment": 10040},
        },
    ]

    started_at = perf_counter()
    result = simulate_comparison(projects, num_simulations=10000)
    elapsed = perf_counter() - started_at

    assert set(result) == {"p-1", "p-2", "p-3"}
    assert elapsed < 0.5


def test_compare_projects_omits_monte_carlo_by_default() -> None:
    client = TestClient(create_app())
    project_ids = [
        _create_saved_project(client, "Project A")["id"],
        _create_saved_project(client, "Project B")["id"],
        _create_saved_project(client, "Project C")["id"],
    ]

    response = client.post("/api/v1/projects/compare", json={"project_ids": project_ids})

    assert response.status_code == 200
    assert "monte_carlo_distribution" not in response.json()


def test_compare_projects_includes_monte_carlo_when_requested() -> None:
    client = TestClient(create_app())
    project_ids = [
        _create_saved_project(client, "Project A")["id"],
        _create_saved_project(client, "Project B")["id"],
        _create_saved_project(client, "Project C")["id"],
    ]

    response = client.post(
        "/api/v1/projects/compare?include_monte_carlo=true&monte_carlo_simulations=10000",
        json={"project_ids": project_ids},
    )

    assert response.status_code == 200
    payload = response.json()
    assert set(payload["monte_carlo_distribution"]) == set(project_ids)
    assert all(
        len(project_result["simulated_uplifts"]) == 10000
        for project_result in payload["monte_carlo_distribution"].values()
    )


def test_thompson_sampling_is_deterministic_with_seed() -> None:
    first = simulate_thompson_sampling([0.05, 0.12], horizon=300, num_simulations=150, seed=11)
    second = simulate_thompson_sampling([0.05, 0.12], horizon=300, num_simulations=150, seed=11)

    assert first == second


def test_thompson_sampling_is_stochastic_without_seed() -> None:
    first = simulate_thompson_sampling([0.05, 0.12], horizon=300, num_simulations=150, seed=None)
    second = simulate_thompson_sampling([0.05, 0.12], horizon=300, num_simulations=150, seed=None)

    assert first["arm_allocation"] != second["arm_allocation"]


def test_thompson_sampling_concentrates_on_dominant_arm_as_horizon_grows() -> None:
    short = simulate_thompson_sampling([0.05, 0.30], horizon=200, num_simulations=200, seed=3)
    long = simulate_thompson_sampling([0.05, 0.30], horizon=2000, num_simulations=200, seed=3)

    assert short["best_arm_index"] == 1
    assert long["best_arm_index"] == 1
    # Allocation to the dominant arm increases with the horizon and approaches 1.
    assert long["best_arm_allocation"] > short["best_arm_allocation"]
    assert long["best_arm_allocation"] > 0.85
    assert long["probability_best_arm"] > 0.9


def test_thompson_sampling_regret_is_monotonic_and_beats_uniform() -> None:
    result = simulate_thompson_sampling([0.05, 0.10, 0.20], horizon=1000, num_simulations=200, seed=5)

    curve = result["regret_curve"]
    steps = [point["step"] for point in curve]
    bandit = [point["bandit_cumulative_regret"] for point in curve]
    uniform = [point["uniform_cumulative_regret"] for point in curve]

    assert steps == sorted(steps)
    assert curve[-1]["step"] == 1000
    # Cumulative regret never decreases.
    assert all(later >= earlier for earlier, later in zip(bandit, bandit[1:], strict=False))
    assert all(later >= earlier for earlier, later in zip(uniform, uniform[1:], strict=False))
    # Thompson sampling accrues less regret than a uniform random split.
    assert result["final_bandit_regret"] < result["final_uniform_regret"]
    assert sum(result["arm_allocation"]) == pytest.approx(1.0)


def test_thompson_sampling_handles_equal_arms_without_regret() -> None:
    result = simulate_thompson_sampling([0.2, 0.2], horizon=200, num_simulations=100, seed=9)

    assert result["final_bandit_regret"] == pytest.approx(0.0)
    assert result["final_uniform_regret"] == pytest.approx(0.0)
    assert sum(result["arm_allocation"]) == pytest.approx(1.0)


def test_thompson_sampling_counts_every_equally_optimal_arm() -> None:
    result = simulate_thompson_sampling([0.1, 0.1, 0.1], horizon=10, num_simulations=400, seed=42)

    assert result["probability_best_arm"] == 1.0
    assert result["best_arm_index"] == 0
    assert result["best_arm_allocation"] == result["arm_allocation"][0]
    assert result["final_uniform_regret"] == result["final_bandit_regret"] == 0.0
    assert all(point["uniform_cumulative_regret"] == 0.0 for point in result["regret_curve"])


def test_thompson_sampling_splits_credit_between_tied_traffic_leaders() -> None:
    result = simulate_thompson_sampling([0.1, 0.4], horizon=10, num_simulations=1, seed=3)

    assert result["arm_allocation"] == [0.5, 0.5]
    assert result["probability_best_arm"] == 0.5
