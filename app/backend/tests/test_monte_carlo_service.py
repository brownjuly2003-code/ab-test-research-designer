import math
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.main import create_app
from app.backend.app.services.monte_carlo_service import (
    beta_probability_treatment_beats_control,
    simulate_comparison,
    simulate_continuous_uplift_distribution,
    simulate_thompson_sampling,
    simulate_uplift_distribution,
)
from app.backend.app.stats.binary import standard_normal_sf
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


@pytest.mark.parametrize("all_converted", [False, True])
def test_beta_probability_preserves_large_cohorts_with_no_outcome_variation(all_converted: bool) -> None:
    control_n, treatment_n = 100_000_000, 130_000_000
    probability = beta_probability_treatment_beats_control(
        control_users=control_n, control_conversions=control_n if all_converted else 0,
        treatment_users=treatment_n, treatment_conversions=treatment_n if all_converted else 0,
    )
    # With no events each rate has distribution Beta(1, n+1). All events mirror that law.
    numerator = treatment_n + 1 if all_converted else control_n + 1
    assert probability == pytest.approx(numerator / (control_n + treatment_n + 2), rel=1e-13)


def test_beta_probability_preserves_tiny_tail_with_sparse_unequal_groups() -> None:
    treatment_n = 1_000_000_000
    probability = beta_probability_treatment_beats_control(
        control_users=5, control_conversions=1,
        treatment_users=treatment_n, treatment_conversions=2,
    )
    # The Beta(2, 5) control CDF is 15x² - 40x³ + 45x⁴ - 24x⁵ + 5x⁶.
    # Integrate the polynomial using the raw moments of the Beta(3, treatment_n-1) treatment.
    expected = math.fsum(
        coefficient * math.prod(range(3, 3 + power)) / math.prod(range(treatment_n + 2, treatment_n + 2 + power))
        for power, coefficient in enumerate((15, -40, 45, -24, 5), start=2)
    )
    assert probability == pytest.approx(expected, rel=1e-12, abs=0)


@pytest.mark.parametrize(("control", "users", "conversions", "cutoff", "direction"), [
    (4999, 1_000_000_000_004_982, 508_223_917_453_733, 0.95, 0.0),
    (4999, 1_000_000_000_006_671, 511_630_456_473_454, 0.99, 0.0),
    (5000, 100_000_000_589_001, 48_837_070_902_067, 0.01, 1.0),
    (5000, 100_000_000_216_859, 50_822_309_635_541, 0.95, 0.0),
    (5000, 100_000_000_589_861, 51_162_929_687_374, 0.99, 0.0),
])
def test_beta_probability_resolves_the_float_next_to_a_decision_cutoff(
    control: int, users: int, conversions: int, cutoff: float, direction: float,
) -> None:
    # Pooled-order sums evaluated with 60 decimal digits on both sides of
    # shape 5000. A tolerance would accept an incorrect decision.
    probability = beta_probability_treatment_beats_control(
        control_users=2 * control, control_conversions=control,
        treatment_users=users, treatment_conversions=conversions,
    )
    assert probability == math.nextafter(cutoff, direction)


@pytest.mark.parametrize(("conversions", "expected"), [
    (483_822, 0.010268442236408335),
    (511_844, 0.9504063076692731),
    (516_811, 0.9902701343760181),
])
def test_beta_probability_resolves_decision_cutoffs_with_unequal_large_arms(
    conversions: int, expected: float,
) -> None:
    # Miller's finite beta sum, evaluated at 60 decimal digits. The smallest shape is 5001.
    probability = beta_probability_treatment_beats_control(
        control_users=1_000_000, control_conversions=5000,
        treatment_users=100_000_000, treatment_conversions=conversions,
    )
    assert probability == expected


@pytest.mark.parametrize(("users", "control", "treatment_users", "treatment", "expected"), [
    (200_060_554, 100_001_894, 200_060_554, 100_025_161, 0.9900000001966531),
    (200_108_568, 100_031_047, 200_108_568, 100_047_500, 0.9500000002512308),
    (1_500_000, 5000, 75_000_000_000, 241_788_748, 0.00909618614775537),
    (160_000_000, 32_000_000, 16_000_000_000, 3_198_817_273, 0.010002332342550407),
    (160_000_000, 32_000_000, 16_000_000_000, 3_200_836_499, 0.9500033998836812),
    (160_000_000, 32_000_000, 16_000_000_000, 3_201_183_111, 0.9900022404306467),
])
def test_beta_probability_keeps_wide_posteriors_on_the_correct_side_of_cutoffs(
    users: int, control: int, treatment_users: int, treatment: int, expected: float,
) -> None:
    # Hypergeometric tails summed with over 40 decimal digits, including a 1:50,000 allocation.
    probability = beta_probability_treatment_beats_control(
        control_users=users, control_conversions=control,
        treatment_users=treatment_users, treatment_conversions=treatment,
    )
    assert probability == expected


@pytest.mark.parametrize(("conversions", "expected"), [
    # One more conversion takes the tilted z from 8.000007 to 7.999849,
    # crossing the boundary between the continued fraction and power series.
    (446_419, 2.0219487068239477e-15),
    (446_420, 2.0244032615967015e-15),
    (445_594, 7.369489196945189e-16),
    (424_954, 2.7959559481136404e-29),
])
def test_beta_probability_keeps_small_tails_in_unequal_large_arms(
    conversions: int, expected: float,
) -> None:
    # Sum the smaller hypergeometric tail directly, starting at the observed count.
    probability = beta_probability_treatment_beats_control(
        control_users=1_000_000, control_conversions=5000,
        treatment_users=100_000_000, treatment_conversions=conversions,
    )
    assert probability == pytest.approx(expected, rel=1e-15, abs=0)


def test_beta_probability_at_the_limit_of_a_known_treatment_rate() -> None:
    # The treatment is effectively fixed at 1/2. The control CDF there is a
    # symmetric binomial tail excluding one central mass.
    probability = beta_probability_treatment_beats_control(
        control_users=11_000, control_conversions=5501,
        treatment_users=10**160, treatment_conversions=10**160 // 2,
    )
    expected = 0.5 - math.comb(11_001, 5501) / 2**11_001
    assert probability == pytest.approx(expected, rel=0, abs=2e-15)


@pytest.mark.parametrize("first", [472_470, 421_729, 398_408])
def test_beta_probability_increases_smoothly_between_tail_approximations(first: int) -> None:
    # One extra conversion must increase the probability even in the far tail.
    before, after = (
        beta_probability_treatment_beats_control(
            control_users=1_000_000, control_conversions=5000,
            treatment_users=100_000_000, treatment_conversions=count,
        )
        for count in (first, first + 1)
    )
    assert 0 < before < after < before * 1.01


def test_beta_probability_preserves_the_large_sample_logit_normal_tail() -> None:
    probability = beta_probability_treatment_beats_control(
        control_users=50_000, control_conversions=29_000,
        treatment_users=50_000, treatment_conversions=26_000,
    )
    # The standardized logit gap from 55-digit digamma and trigamma gives
    # this normal reference. The pooled hypergeometric sum is 29% smaller.
    assert standard_normal_sf(19.057005633117825) == pytest.approx(2.873562450891099e-81, rel=1e-10, abs=0)
    assert probability == pytest.approx(2.0347396638890422e-81, rel=1e-15, abs=0)


@pytest.mark.parametrize(("control_users", "control", "treatment_users", "treatment", "expected"), [
    (46_424, 5000, 550_000, 50_000, 3.1720760454555914e-32),
    (46_423, 5000, 550_000, 50_000, 3.1175406313288725e-32),
    (43_873, 5000, 550_000, 50_000, 5.2822686420941294e-55),
    (43_872, 5000, 550_000, 50_000, 5.1573957711899805e-55),
    (1_000_000, 5000, 100_000_000, 288_000, 1.2153095757483483e-277),
    (31_905, 5000, 550_000, 50_000, 1.1654590430042975e-287),
    (30_791, 5000, 550_000, 50_000, 1e-323),
    (29_972_018, 500_000, 505_000, 5000, 0.0),
])
def test_beta_probability_resolves_skewed_tails_through_underflow(
    control_users: int, control: int, treatment_users: int, treatment: int, expected: float,
) -> None:
    # Integrate the binomial tail of the control order statistic against
    # the treatment beta density. Sum the beta-binomial terms at 80 digits.
    for users_a, k_a, users_b, k_b in (
        (control_users, control, treatment_users, treatment),
        (treatment_users, treatment_users - treatment, control_users, control_users - control),
    ):
        probability = beta_probability_treatment_beats_control(
            control_users=users_a, control_conversions=k_a,
            treatment_users=users_b, treatment_conversions=k_b,
        )
        assert probability == pytest.approx(expected, rel=1e-15, abs=0)


def test_beta_probability_resolves_one_additional_conversion_in_large_groups() -> None:
    probability = beta_probability_treatment_beats_control(
        control_users=2_000_000_000, control_conversions=1_000_000_000,
        treatment_users=2_000_000_000, treatment_conversions=1_000_000_001,
    )
    # The exact logit mean difference is 1/h + 1/(h+1), h = 10**9, by the digamma recurrence.
    assert probability == pytest.approx(0.5000126156626048, rel=0, abs=2e-15)


def test_binary_comparison_preserves_win_probability_for_rare_conversions() -> None:
    users = 2**44
    observations = {
        "control_users": users, "control_conversions": 0,
        "treatment_users": users, "treatment_conversions": 0,
    }
    project = {"id": "rare", "metric_type": "binary", "observed_results_request": {"binary": observations}}
    result = simulate_comparison([project], num_simulations=10000, seed=42)["rare"]

    # The two independent posteriors are identical, even at this scale.
    assert result["probability_uplift_positive"] == pytest.approx(0.5, abs=0.015)
    assert result["percentiles"]["50"] == pytest.approx(0, abs=0.05)


@pytest.mark.parametrize(
    ("control_misses", "treatment_misses", "expected_win"),
    [(0, 0, 0.5), (1, 0, 0.75), (0, 1, 0.25)],
)
def test_binary_comparison_preserves_rare_failures(
    control_misses: int, treatment_misses: int, expected_win: float,
) -> None:
    users = 2**55
    observations = {
        "control_users": users, "control_conversions": users - control_misses,
        "treatment_users": users, "treatment_conversions": users - treatment_misses,
    }
    project = {"id": "high", "metric_type": "binary", "observed_results_request": {"binary": observations}}
    result = simulate_comparison([project], num_simulations=10000, seed=42)["high"]

    # At this n, scaled failure rates with 0 and 1 misses follow the unit-rate
    # exponential and Gamma(2) laws to float precision. P(Gamma(2) > Exp(1)) = 3/4.
    assert result["probability_uplift_positive"] == pytest.approx(expected_win, abs=0.015)
    assert result["percentiles"]["5"] < 0 < result["percentiles"]["95"]


def test_binary_uplift_resolves_the_gap_to_a_fixed_perfect_baseline() -> None:
    users = 2**55 + 1
    result = simulate_uplift_distribution(
        baseline_conversion=1.0, observed_conversion_a=0.5, sample_size_a=1000,
        observed_conversion_b=1.0, sample_size_b=users, num_simulations=10000, seed=42,
    )
    # The failure rate is Beta(1, users+1), and uplift from a fixed 100% is its negative.
    exact_median = math.expm1(math.log(0.5) / (users + 1))
    assert result["percentiles"]["50"] == pytest.approx(exact_median, rel=0.06, abs=0.0)
    assert all(draw < 0.0 for draw in result["simulated_uplifts"])


def test_binary_uplift_keeps_a_distinct_rare_baseline_fixed() -> None:
    users = 2**44
    baseline = 4 / users
    result = simulate_uplift_distribution(
        baseline_conversion=baseline, observed_conversion_a=0.0, sample_size_a=users,
        observed_conversion_b=1 / users, sample_size_b=users, num_simulations=10000, seed=42,
    )
    # For one observed conversion the treatment posterior is Beta(2, users).
    # Its survival function at x is (1-x)**users * (1+users*x).
    cutoff = baseline * 1.05
    expected = math.exp(users * math.log1p(-cutoff)) * (1 + users * cutoff)
    assert result["probability_uplift_above_threshold"]["0.05"] == pytest.approx(expected, abs=0.01)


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


@pytest.mark.parametrize("control_mean", [32.0, -32.0, 0.0])
def test_continuous_comparison_preserves_uplift_when_units_change(control_mean: float) -> None:
    def compare(unit: float) -> dict:
        observations = {
            "control_mean": control_mean * unit, "control_std": 8 * unit, "control_n": 64,
            "treatment_mean": (control_mean + 2) * unit, "treatment_std": 8 * unit, "treatment_n": 64,
        }
        project = {
            "id": "continuous", "metric_type": "continuous",
            "observed_results_request": {"continuous": observations},
        }
        return simulate_comparison([project], num_simulations=1000, seed=42)["continuous"]

    original = compare(1.0)
    scaled = compare(2.0**-50)
    assert scaled["percentiles"] == pytest.approx(original["percentiles"])
    assert scaled["probability_uplift_above_threshold"] == original["probability_uplift_above_threshold"]
    assert scaled["probability_uplift_positive"] == original["probability_uplift_positive"]
    assert scaled["simulated_uplifts"] == pytest.approx(original["simulated_uplifts"])


def test_continuous_comparison_handles_an_exact_zero_control_draw_across_units() -> None:
    # Cancel the first standard normal draw exactly, with a control standard error of one.
    seed = 42
    control_mean = -np.random.default_rng(seed).standard_normal()
    first_uplifts = []
    for unit in (1.0, 2.0**-50):
        result = simulate_continuous_uplift_distribution(
            control_mean=control_mean * unit, control_std=2 * unit, control_n=4,
            treatment_mean=4 * unit, treatment_std=2 * unit, treatment_n=4,
            num_simulations=1000, seed=seed,
        )
        first_uplifts.append(result["simulated_uplifts"][0])

    assert math.isfinite(first_uplifts[0]) and first_uplifts[0] > 0
    assert first_uplifts[1] == pytest.approx(first_uplifts[0])


def test_continuous_uplift_percentiles_stay_finite_across_opposite_float_limits() -> None:
    result = simulate_continuous_uplift_distribution(
        control_mean=1e-310, control_std=1e-312, control_n=4,
        treatment_mean=0.0, treatment_std=2.0, treatment_n=4,
        num_simulations=2, seed=1,
    )
    limit = sys.float_info.max
    assert result["simulated_uplifts"] == [limit, -limit]
    assert result["percentiles"]["50"] == 0.0
    assert result["percentiles"]["95"] == pytest.approx(0.9 * limit)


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
