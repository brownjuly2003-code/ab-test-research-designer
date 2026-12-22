import math
import sys
from decimal import Decimal
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.schemas.api import ObservedResultsContinuous, ResultsRequest
from app.backend.app.services.results_service import analyze_results
from app.backend.app.stats.continuous import (
    calculate_continuous_sample_size,
    calculate_cuped_theta,
    calculate_cuped_variance_reduction,
    calculate_detectable_mde_continuous,
)

FINITE_FLOATS = {"allow_nan": False, "allow_infinity": False}


def test_cuped_theta_preserves_a_representable_tiny_correlation() -> None:
    correlation = -math.ulp(0.0)
    assert calculate_cuped_theta(1e-5, 1e-5, correlation) == correlation


def test_cuped_theta_rejects_overflow_before_serialization() -> None:
    with pytest.raises(ValueError, match="CUPED theta"):
        calculate_cuped_theta(1e308, 1e-10, 0.9)


@pytest.mark.parametrize("variants", [2, 3])
def test_fixed_horizon_continuous_sample_size_at_zero_drift(variants: int) -> None:
    # At half the per-comparison alpha the two normal quantiles cancel exactly.
    alpha = 0.05
    result = calculate_continuous_sample_size(
        baseline_mean=10, std_dev=5, mde_pct=5, alpha=alpha,
        power=alpha / (variants - 1) / 2, variants_count=variants,
    )
    assert result["sample_size_per_variant"] == 1
    assert result["total_sample_size"] == variants


@pytest.mark.parametrize(("alpha", "expected"), [
    (math.ulp(0.0), 38.48540833556734),
    (3 * math.ulp(0.0), 38.45687080043705),
])
def test_detectable_effect_when_halving_small_alpha_rounds(alpha: float, expected: float) -> None:
    # With SE=1 and power=1/2 the detectable effect is just the two-sided critical
    # value. References are sqrt(2) * erfinv(1 - alpha) evaluated at 400 decimal places.
    assert calculate_detectable_mde_continuous(2, 1, alpha, 0.5) == pytest.approx(expected, rel=2e-15)


@pytest.mark.parametrize("traffic_split", [None, [90, 10]])
def test_continuous_sample_size_is_invariant_to_large_measurement_units(
    traffic_split: list[float] | None,
) -> None:
    reference = calculate_continuous_sample_size(1, 1, 5, 0.05, 0.8, traffic_split=traffic_split)
    result = calculate_continuous_sample_size(1e308, 1e308, 5, 0.05, 0.8, traffic_split=traffic_split)

    assert result["sample_size_per_variant"] == reference["sample_size_per_variant"]
    assert result["total_sample_size"] == reference["total_sample_size"]
    assert result["mde_absolute"] == pytest.approx(5e306)


def test_fixed_horizon_continuous_power_below_zero_effect_threshold() -> None:
    # Even zero effect meets this power target in the planning approximation.
    plan = calculate_continuous_sample_size(100, 10, 1, 0.05, 0.001)
    assert plan["sample_size_per_variant"] == 1
    assert calculate_detectable_mde_continuous(1000, 10, 0.05, 0.001) == 0.0


def test_continuous_sample_size_when_std_baseline_ratio_overflows() -> None:
    # Absolute MDE is 1e157, so the standardized standard deviation is 1e151.
    normal = NormalDist()
    drift = normal.inv_cdf(0.975) + normal.inv_cdf(0.8)
    result = calculate_continuous_sample_size(0.1, 1e308, 1e160, 0.05, 0.8)

    assert result["sample_size_per_variant"] == pytest.approx(2 * (drift * 1e151)**2, rel=1e-14)


@pytest.mark.parametrize("mde_pct", [1e-322, 1e-320])
def test_continuous_sample_size_with_subnormal_relative_mde(mde_pct: float) -> None:
    baseline_mean = 1e308
    expected_mde = float(Decimal.from_float(baseline_mean) * Decimal.from_float(mde_pct) / 100)
    normal = NormalDist()
    drift = normal.inv_cdf(0.975) + normal.inv_cdf(0.8)
    result = calculate_continuous_sample_size(baseline_mean, 1, mde_pct, 0.05, 0.8)

    assert result["mde_absolute"] == pytest.approx(expected_mde, rel=1e-15, abs=0)
    assert result["sample_size_per_variant"] == pytest.approx(2 * (drift / expected_mde)**2, rel=1e-14)


def test_continuous_sample_size_at_maximum_finite_absolute_mde() -> None:
    result = calculate_continuous_sample_size(1.7285510912137651e308, 1e308, 104, 0.05, 0.8)

    assert result["mde_absolute"] == sys.float_info.max
    assert result["sample_size_per_variant"] == 5


@pytest.mark.parametrize(("baseline_mean", "mde_pct"), [(math.ulp(0.0), 1), (1e308, 200)])
def test_continuous_sample_size_rejects_unrepresentable_absolute_mde(baseline_mean: float, mde_pct: float) -> None:
    with pytest.raises(ValueError, match="absolute MDE must be positive and finite"):
        calculate_continuous_sample_size(baseline_mean, 1, mde_pct, 0.05, 0.8)


def test_continuous_detectable_mde_is_invariant_to_large_measurement_units() -> None:
    reference = calculate_detectable_mde_continuous(90, 1, 0.05, 0.8, treatment_n=10)
    result = calculate_detectable_mde_continuous(90, 1e308, 0.05, 0.8, treatment_n=10)

    assert result == pytest.approx(reference * 1e308, rel=1e-15)


@st.composite
def continuous_sample_params(draw: st.DrawFn) -> dict[str, float | int]:
    return {
        "baseline_mean": draw(st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS)),
        "std_dev": draw(st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS)),
        "mde_pct": draw(st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS)),
        "alpha": draw(st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS)),
        "power": draw(st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS)),
        "variants_count": draw(st.integers(min_value=2, max_value=8)),
    }


@st.composite
def continuous_observations(draw: st.DrawFn) -> dict[str, int | float]:
    return {
        "control_mean": draw(st.floats(min_value=-1_000.0, max_value=1_000.0, **FINITE_FLOATS)),
        "control_std": draw(st.floats(min_value=0.001, max_value=200.0, **FINITE_FLOATS)),
        "control_n": draw(st.integers(min_value=2, max_value=20_000)),
        "treatment_mean": draw(st.floats(min_value=-1_000.0, max_value=1_000.0, **FINITE_FLOATS)),
        "treatment_std": draw(st.floats(min_value=0.001, max_value=200.0, **FINITE_FLOATS)),
        "treatment_n": draw(st.integers(min_value=2, max_value=20_000)),
        "alpha": draw(st.floats(min_value=0.001, max_value=0.1, **FINITE_FLOATS)),
    }


@settings(max_examples=50, deadline=5000)
@given(params=continuous_sample_params())
def test_continuous_sample_size_is_positive_and_finite(params: dict[str, float | int]) -> None:
    summary = calculate_continuous_sample_size(**params)

    assert summary["sample_size_per_variant"] > 0
    assert summary["total_sample_size"] == summary["sample_size_per_variant"] * params["variants_count"]
    assert math.isfinite(summary["mde_absolute"])
    assert 0 < summary["adjusted_alpha"] <= params["alpha"]


def test_continuous_ninety_ten_allocation_achieves_requested_power() -> None:
    summary = calculate_continuous_sample_size(
        baseline_mean=100.0,
        std_dev=20.0,
        mde_pct=5.0,
        alpha=0.05,
        power=0.8,
        traffic_split=[90, 10],
    )
    total_sample_size = summary["total_sample_size"]
    control_n = total_sample_size * 0.9
    treatment_n = total_sample_size * 0.1
    standard_error = 20.0 * math.sqrt(1 / control_n + 1 / treatment_n)
    noncentrality = 5.0 / standard_error

    generator = np.random.Generator(np.random.PCG64(20260902))
    simulated_z = generator.normal(noncentrality, 1.0, size=100_000)
    critical_z = NormalDist().inv_cdf(0.975)
    achieved_power = float(np.mean(np.abs(simulated_z) >= critical_z))

    assert 0.79 <= achieved_power <= 0.81


@settings(max_examples=50, deadline=5000)
@given(
    baseline_mean=st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS),
    std_dev=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    mde_a=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    mde_b=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_continuous_sample_size_decreases_as_mde_increases(
    baseline_mean: float,
    std_dev: float,
    mde_a: float,
    mde_b: float,
    alpha: float,
    power: float,
) -> None:
    small_mde, large_mde = sorted((mde_a, mde_b))
    assume(small_mde < large_mde)

    smaller_effect = calculate_continuous_sample_size(baseline_mean, std_dev, small_mde, alpha, power)
    larger_effect = calculate_continuous_sample_size(baseline_mean, std_dev, large_mde, alpha, power)

    assert smaller_effect["sample_size_per_variant"] >= larger_effect["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_mean=st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS),
    std_dev=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha_a=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    alpha_b=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_continuous_sample_size_decreases_as_alpha_increases(
    baseline_mean: float,
    std_dev: float,
    mde_pct: float,
    alpha_a: float,
    alpha_b: float,
    power: float,
) -> None:
    lower_alpha, higher_alpha = sorted((alpha_a, alpha_b))
    assume(lower_alpha < higher_alpha)

    stricter_alpha = calculate_continuous_sample_size(baseline_mean, std_dev, mde_pct, lower_alpha, power)
    looser_alpha = calculate_continuous_sample_size(baseline_mean, std_dev, mde_pct, higher_alpha, power)

    assert stricter_alpha["sample_size_per_variant"] >= looser_alpha["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_mean=st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS),
    std_dev=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power_a=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
    power_b=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_continuous_sample_size_increases_as_power_increases(
    baseline_mean: float,
    std_dev: float,
    mde_pct: float,
    alpha: float,
    power_a: float,
    power_b: float,
) -> None:
    lower_power, higher_power = sorted((power_a, power_b))
    assume(lower_power < higher_power)

    weaker_power = calculate_continuous_sample_size(baseline_mean, std_dev, mde_pct, alpha, lower_power)
    stronger_power = calculate_continuous_sample_size(baseline_mean, std_dev, mde_pct, alpha, higher_power)

    assert weaker_power["sample_size_per_variant"] <= stronger_power["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_mean=st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS),
    std_dev=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_continuous_detectable_mde_round_trip_matches_requested_effect(
    baseline_mean: float,
    std_dev: float,
    mde_pct: float,
    alpha: float,
    power: float,
) -> None:
    summary = calculate_continuous_sample_size(baseline_mean, std_dev, mde_pct, alpha, power)
    assume(summary["sample_size_per_variant"] >= 10)

    detectable_mde = calculate_detectable_mde_continuous(
        summary["sample_size_per_variant"],
        std_dev,
        alpha,
        power,
    )

    assert math.isclose(detectable_mde, summary["mde_absolute"], rel_tol=0.06, abs_tol=1e-6)


@settings(max_examples=50, deadline=5000)
@given(
    baseline_mean=st.floats(min_value=1.0, max_value=1_000.0, **FINITE_FLOATS),
    std_dev=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
    variants_a=st.integers(min_value=2, max_value=8),
    variants_b=st.integers(min_value=2, max_value=8),
)
def test_continuous_multivariant_bonferroni_increases_sample_size(
    baseline_mean: float,
    std_dev: float,
    mde_pct: float,
    alpha: float,
    power: float,
    variants_a: int,
    variants_b: int,
) -> None:
    fewer_variants, more_variants = sorted((variants_a, variants_b))
    assume(fewer_variants < more_variants)

    smaller_design = calculate_continuous_sample_size(
        baseline_mean,
        std_dev,
        mde_pct,
        alpha,
        power,
        variants_count=fewer_variants,
    )
    larger_design = calculate_continuous_sample_size(
        baseline_mean,
        std_dev,
        mde_pct,
        alpha,
        power,
        variants_count=more_variants,
    )

    assert smaller_design["sample_size_per_variant"] <= larger_design["sample_size_per_variant"]
    assert smaller_design["adjusted_alpha"] >= larger_design["adjusted_alpha"]


@settings(max_examples=50, deadline=5000)
@given(observation=continuous_observations())
def test_continuous_analyze_results_swap_flips_effect_and_preserves_p_value(
    observation: dict[str, int | float],
) -> None:
    original = analyze_results(
        ResultsRequest(metric_type="continuous", continuous=ObservedResultsContinuous(**observation))
    )
    swapped = analyze_results(
        ResultsRequest(
            metric_type="continuous",
            continuous=ObservedResultsContinuous(
                control_mean=observation["treatment_mean"],
                control_std=observation["treatment_std"],
                control_n=observation["treatment_n"],
                treatment_mean=observation["control_mean"],
                treatment_std=observation["control_std"],
                treatment_n=observation["control_n"],
                alpha=observation["alpha"],
            ),
        )
    )

    assert math.isclose(original.observed_effect, -swapped.observed_effect, abs_tol=1e-4)
    assert math.isclose(original.p_value, swapped.p_value, abs_tol=1e-6)
    assert original.is_significant == swapped.is_significant


@settings(max_examples=50, deadline=5000)
@given(observation=continuous_observations())
def test_continuous_analyze_results_outputs_bounded_and_finite_values(
    observation: dict[str, int | float],
) -> None:
    result = analyze_results(
        ResultsRequest(metric_type="continuous", continuous=ObservedResultsContinuous(**observation))
    )

    assert 0.0 <= result.p_value <= 1.0
    assert math.isfinite(result.observed_effect)
    assert math.isfinite(result.ci_lower)
    assert math.isfinite(result.ci_upper)


@settings(max_examples=50, deadline=5000)
@given(
    outcome_std=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    pre_experiment_std=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    correlation_a=st.floats(min_value=-0.99, max_value=0.99, **FINITE_FLOATS),
    correlation_b=st.floats(min_value=-0.99, max_value=0.99, **FINITE_FLOATS),
)
def test_cuped_variance_reduction_stays_bounded_and_grows_with_correlation_magnitude(
    outcome_std: float,
    pre_experiment_std: float,
    correlation_a: float,
    correlation_b: float,
) -> None:
    lower_corr, higher_corr = sorted((abs(correlation_a), abs(correlation_b)))
    lower_std, lower_variance_reduction = calculate_cuped_variance_reduction(
        outcome_std,
        pre_experiment_std,
        lower_corr,
    )
    higher_std, higher_variance_reduction = calculate_cuped_variance_reduction(
        outcome_std,
        pre_experiment_std,
        higher_corr,
    )

    assert 0.0 <= lower_variance_reduction < 1.0
    assert 0.0 <= higher_variance_reduction < 1.0
    assert 0.0 <= lower_std <= outcome_std
    assert 0.0 <= higher_std <= outcome_std
    assert lower_variance_reduction <= higher_variance_reduction
    assert lower_std >= higher_std


@settings(max_examples=50, deadline=5000)
@given(
    outcome_std=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    pre_experiment_std=st.floats(min_value=0.1, max_value=500.0, **FINITE_FLOATS),
    # subnormal correlations underflow theta to +-0.0 and break the sign checks
    correlation=st.floats(min_value=-0.99, max_value=0.99, allow_subnormal=False, **FINITE_FLOATS),
)
def test_cuped_theta_matches_definition_and_sign(
    outcome_std: float,
    pre_experiment_std: float,
    correlation: float,
) -> None:
    theta = calculate_cuped_theta(outcome_std, pre_experiment_std, correlation)

    assert math.isfinite(theta)
    assert theta == pytest.approx(correlation * outcome_std / pre_experiment_std)
    if correlation > 0:
        assert theta > 0
    elif correlation < 0:
        assert theta < 0
    else:
        assert theta == 0.0
