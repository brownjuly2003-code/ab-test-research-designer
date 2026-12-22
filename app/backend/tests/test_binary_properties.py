import math
import sys
from pathlib import Path

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.schemas.api import ObservedResultsBinary, ResultsRequest
from app.backend.app.services.results_service import analyze_results
from app.backend.app.stats.binary import (
    calculate_binary_sample_size,
    calculate_detectable_mde_binary,
    normal_ppf,
)

FINITE_FLOATS = {"allow_nan": False, "allow_infinity": False}


@st.composite
def binary_sample_params(draw: st.DrawFn) -> dict[str, float | int]:
    baseline_rate = draw(st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS))
    mde_pct = draw(st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS))
    assume(baseline_rate * (1 + mde_pct / 100) < 1)
    return {
        "baseline_rate": baseline_rate,
        "mde_pct": mde_pct,
        "alpha": draw(st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS)),
        "power": draw(st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS)),
        "variants_count": draw(st.integers(min_value=2, max_value=8)),
    }


@st.composite
def binary_observations(draw: st.DrawFn) -> dict[str, int | float]:
    control_users = draw(st.integers(min_value=2, max_value=20_000))
    treatment_users = draw(st.integers(min_value=2, max_value=20_000))
    return {
        "control_conversions": draw(st.integers(min_value=0, max_value=control_users)),
        "control_users": control_users,
        "treatment_conversions": draw(st.integers(min_value=0, max_value=treatment_users)),
        "treatment_users": treatment_users,
        "alpha": draw(st.floats(min_value=0.001, max_value=0.1, **FINITE_FLOATS)),
    }


@settings(max_examples=50, deadline=5000)
@given(params=binary_sample_params())
def test_binary_sample_size_is_positive_and_finite(params: dict[str, float | int]) -> None:
    summary = calculate_binary_sample_size(**params)

    assert summary["sample_size_per_variant"] > 0
    assert summary["total_sample_size"] == summary["sample_size_per_variant"] * params["variants_count"]
    assert math.isfinite(summary["mde_absolute"])
    assert 0 < summary["adjusted_alpha"] <= params["alpha"]


@pytest.mark.parametrize(("baseline", "control_n", "treatment_n", "decrease", "expected"), [
    (1e-180, 1e200, 2e200, False, 3.431227127983842e-190),
    (1e-180, 1e200, 2e200, True, 3.4312271273168474e-190),
    (1 - 2**-53, 1e18, 2e18, False, 3.2961482456598574e-17),
    (0.125, 1e308, 1e308, True, 1.310321503253634e-154),
])
def test_binary_detectable_mde_at_extreme_arm_sizes(
    baseline: float, control_n: float, treatment_n: float, decrease: bool, expected: float,
) -> None:
    # Independent bisection of the pooled-null / unpooled-alternative planning
    # equation using 260 decimal digits and inverse-erf normal quantiles.
    effect = calculate_detectable_mde_binary(
        control_n, baseline, 0.05, 0.8, treatment_n=treatment_n, decrease=decrease,
    )
    assert effect == pytest.approx(expected, rel=3e-14, abs=0)


def test_binary_sample_size_keeps_one_user_when_the_planning_quantiles_cancel() -> None:
    plan = calculate_binary_sample_size(0.5, 1e-15, 0.05, 0.025)
    assert plan["sample_size_per_variant"] == 1
    assert plan["total_sample_size"] == 2
    assert calculate_detectable_mde_binary(100, 0.5, 0.05, 0.025) == 0.0


def test_binary_sample_size_when_the_detection_threshold_is_negative() -> None:
    plan = calculate_binary_sample_size(0.5, 1.0, 0.05, 0.001)
    assert plan["sample_size_per_variant"] == 1
    assert calculate_detectable_mde_binary(1000, 0.5, 0.05, 0.001) == 0.0


def test_binary_ninety_ten_allocation_achieves_requested_power() -> None:
    summary = calculate_binary_sample_size(
        baseline_rate=0.1,
        mde_pct=10.0,
        alpha=0.05,
        power=0.8,
        traffic_split=[90, 10],
    )
    total_sample_size = summary["total_sample_size"]
    control_n = round(total_sample_size * 0.9)
    treatment_n = total_sample_size - control_n

    generator = np.random.Generator(np.random.PCG64(20260902))
    control_conversions = generator.binomial(control_n, 0.1, size=100_000)
    treatment_conversions = generator.binomial(treatment_n, 0.11, size=100_000)
    pooled_rate = (control_conversions + treatment_conversions) / total_sample_size
    standard_error = np.sqrt(
        pooled_rate * (1 - pooled_rate) * (1 / control_n + 1 / treatment_n)
    )
    simulated_z = (
        treatment_conversions / treatment_n - control_conversions / control_n
    ) / standard_error
    achieved_power = float(np.mean(np.abs(simulated_z) >= normal_ppf(0.975)))

    assert 0.79 <= achieved_power <= 0.82


@settings(max_examples=50, deadline=5000)
@given(
    baseline_rate=st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS),
    mde_a=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    mde_b=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_binary_sample_size_decreases_as_mde_increases(
    baseline_rate: float,
    mde_a: float,
    mde_b: float,
    alpha: float,
    power: float,
) -> None:
    small_mde, large_mde = sorted((mde_a, mde_b))
    assume(small_mde < large_mde)
    assume(baseline_rate * (1 + large_mde / 100) < 1)

    smaller_effect = calculate_binary_sample_size(baseline_rate, small_mde, alpha, power)
    larger_effect = calculate_binary_sample_size(baseline_rate, large_mde, alpha, power)

    assert smaller_effect["sample_size_per_variant"] >= larger_effect["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_rate=st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha_a=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    alpha_b=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_binary_sample_size_decreases_as_alpha_increases(
    baseline_rate: float,
    mde_pct: float,
    alpha_a: float,
    alpha_b: float,
    power: float,
) -> None:
    lower_alpha, higher_alpha = sorted((alpha_a, alpha_b))
    assume(lower_alpha < higher_alpha)
    assume(baseline_rate * (1 + mde_pct / 100) < 1)

    stricter_alpha = calculate_binary_sample_size(baseline_rate, mde_pct, lower_alpha, power)
    looser_alpha = calculate_binary_sample_size(baseline_rate, mde_pct, higher_alpha, power)

    assert stricter_alpha["sample_size_per_variant"] >= looser_alpha["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_rate=st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power_a=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
    power_b=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_binary_sample_size_increases_as_power_increases(
    baseline_rate: float,
    mde_pct: float,
    alpha: float,
    power_a: float,
    power_b: float,
) -> None:
    lower_power, higher_power = sorted((power_a, power_b))
    assume(lower_power < higher_power)
    assume(baseline_rate * (1 + mde_pct / 100) < 1)

    weaker_power = calculate_binary_sample_size(baseline_rate, mde_pct, alpha, lower_power)
    stronger_power = calculate_binary_sample_size(baseline_rate, mde_pct, alpha, higher_power)

    assert weaker_power["sample_size_per_variant"] <= stronger_power["sample_size_per_variant"]


@settings(max_examples=50, deadline=5000)
@given(
    baseline_rate=st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
)
def test_binary_detectable_mde_round_trip_matches_requested_effect(
    baseline_rate: float,
    mde_pct: float,
    alpha: float,
    power: float,
) -> None:
    assume(baseline_rate * (1 + mde_pct / 100) < 1)

    summary = calculate_binary_sample_size(baseline_rate, mde_pct, alpha, power)
    detectable_mde = calculate_detectable_mde_binary(
        summary["sample_size_per_variant"],
        baseline_rate,
        alpha,
        power,
    )

    assert math.isclose(detectable_mde, summary["mde_absolute"], rel_tol=0.05, abs_tol=1e-6)


@settings(max_examples=50, deadline=5000)
@given(
    baseline_rate=st.floats(min_value=0.01, max_value=0.99, **FINITE_FLOATS),
    mde_pct=st.floats(min_value=0.5, max_value=50.0, **FINITE_FLOATS),
    alpha=st.floats(min_value=0.001, max_value=0.2, **FINITE_FLOATS),
    power=st.floats(min_value=0.5, max_value=0.99, **FINITE_FLOATS),
    variants_a=st.integers(min_value=2, max_value=8),
    variants_b=st.integers(min_value=2, max_value=8),
)
def test_binary_multivariant_bonferroni_increases_sample_size(
    baseline_rate: float,
    mde_pct: float,
    alpha: float,
    power: float,
    variants_a: int,
    variants_b: int,
) -> None:
    fewer_variants, more_variants = sorted((variants_a, variants_b))
    assume(fewer_variants < more_variants)
    assume(baseline_rate * (1 + mde_pct / 100) < 1)

    smaller_design = calculate_binary_sample_size(
        baseline_rate,
        mde_pct,
        alpha,
        power,
        variants_count=fewer_variants,
    )
    larger_design = calculate_binary_sample_size(
        baseline_rate,
        mde_pct,
        alpha,
        power,
        variants_count=more_variants,
    )

    assert smaller_design["sample_size_per_variant"] <= larger_design["sample_size_per_variant"]
    assert smaller_design["adjusted_alpha"] >= larger_design["adjusted_alpha"]


@settings(max_examples=50, deadline=5000)
@given(observation=binary_observations())
def test_binary_analyze_results_swap_flips_effect_and_preserves_p_value(
    observation: dict[str, int | float],
) -> None:
    original = analyze_results(
        ResultsRequest(metric_type="binary", binary=ObservedResultsBinary(**observation))
    )
    swapped = analyze_results(
        ResultsRequest(
            metric_type="binary",
            binary=ObservedResultsBinary(
                control_conversions=observation["treatment_conversions"],
                control_users=observation["treatment_users"],
                treatment_conversions=observation["control_conversions"],
                treatment_users=observation["control_users"],
                alpha=observation["alpha"],
            ),
        )
    )

    assert math.isclose(original.observed_effect, -swapped.observed_effect, abs_tol=1e-4)
    assert math.isclose(original.p_value, swapped.p_value, abs_tol=1e-6)
    assert original.is_significant == swapped.is_significant


@settings(max_examples=50, deadline=5000)
@given(observation=binary_observations())
def test_binary_analyze_results_outputs_bounded_probabilities(
    observation: dict[str, int | float],
) -> None:
    result = analyze_results(ResultsRequest(metric_type="binary", binary=ObservedResultsBinary(**observation)))

    assert 0.0 <= result.p_value <= 1.0
    assert 0.0 <= result.power_achieved <= 1.0
    assert math.isfinite(result.observed_effect)
    assert math.isfinite(result.ci_lower)
    assert math.isfinite(result.ci_upper)
