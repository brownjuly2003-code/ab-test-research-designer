from collections.abc import Sequence
from fractions import Fraction
from math import ceil, fma, isclose, isfinite, sqrt
from statistics import NormalDist
from sys import float_info
from typing import Any

from app.backend.app.constants import MAX_SUPPORTED_VARIANTS
from app.backend.app.stats.binary import two_sided_normal_critical


def calculate_cuped_variance_reduction(
    outcome_std: float,
    pre_experiment_std: float,
    correlation: float,
) -> tuple[float, float]:
    if abs(correlation) >= 1.0:
        raise ValueError(f"Correlation must be in (-1, 1), got {correlation}")
    if correlation == 0:
        return outcome_std, 0.0

    variance_reduction = correlation**2
    # Round the residual once. Near |rho| = 1, rounding rho² first can change N.
    cuped_std = outcome_std * sqrt(fma(-correlation, correlation, 1.0))

    return cuped_std, variance_reduction


def calculate_cuped_theta(
    outcome_std: float,
    pre_experiment_std: float,
    correlation: float,
) -> float:
    """Optimal CUPED adjustment coefficient theta = cov(Y, X) / var(X).

    With correlation rho and standard deviations of the outcome and the
    pre-experiment covariate, theta = rho * sigma_outcome / sigma_pre.
    This is the coefficient practitioners need to actually apply
    Y_cuped = Y - theta * (X - mean(X)) to their data.
    """
    if abs(correlation) >= 1.0:
        raise ValueError(f"Correlation must be in (-1, 1), got {correlation}")
    if not isfinite(pre_experiment_std) or pre_experiment_std <= 1e-12:
        raise ValueError("pre_experiment_std must be positive for CUPED theta")
    if not isfinite(outcome_std) or outcome_std <= 1e-12:
        raise ValueError("outcome_std must be positive for CUPED theta")

    # A tiny correlation can disappear in the intermediate product even when
    # the final coefficient is representable in the covariate's units.
    try:
        return float(Fraction(correlation) * Fraction(outcome_std) / Fraction(pre_experiment_std))
    except OverflowError as exc:
        raise ValueError("CUPED theta is too large to be finite") from exc


def calculate_detectable_mde_continuous(
    n: float,
    std_dev: float,
    alpha: float,
    power: float,
    *,
    treatment_n: float | None = None,
) -> float:
    treatment_n = n if treatment_n is None else treatment_n
    if n <= 0 or treatment_n <= 0:
        raise ValueError("n must be positive")
    if not isfinite(std_dev) or std_dev <= 1e-12:
        raise ValueError("std_dev must be positive for continuous metrics")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")

    z_alpha = two_sided_normal_critical(alpha)
    z_power = NormalDist().inv_cdf(power)
    drift = max(0.0, z_alpha + z_power)
    sample_size_factor = sqrt(1 / n + 1 / treatment_n)
    scaled_std_dev = drift * std_dev
    if isfinite(scaled_std_dev):
        return scaled_std_dev * sample_size_factor
    return (drift * sample_size_factor) * std_dev


def absolute_continuous_effect(
    baseline_mean: float, percent: float, *, label: str = "continuous absolute MDE",
) -> float:
    """Convert a relative MDE or equivalence margin to the measurement units."""
    fraction = percent / 100
    absolute = baseline_mean * fraction
    if fraction >= float_info.min and float_info.min <= absolute < float_info.max:
        return absolute

    # Near the limits of float precision, round only the final product.
    error_message = f"{label} must be positive and finite"
    try:
        absolute = float(Fraction(baseline_mean) * Fraction(percent) / 100)
    except (OverflowError, ValueError) as exc:
        raise ValueError(error_message) from exc
    if absolute <= 0:
        raise ValueError(error_message)
    return absolute


def calculate_continuous_sample_size(
    baseline_mean: float,
    std_dev: float,
    mde_pct: float,
    alpha: float,
    power: float,
    variants_count: int = 2,
    traffic_split: Sequence[float] | None = None,
    *,
    residual_std_dev: float | None = None,
) -> dict[str, Any]:
    if baseline_mean <= 0:
        raise ValueError("baseline_mean must be positive for relative MDE calculations")
    if not isfinite(std_dev) or std_dev <= 1e-12:
        raise ValueError("std_dev must be positive for continuous metrics")
    # The input floor applies to the measured outcome. A valid CUPED
    # adjustment can leave a smaller positive residual in the same units.
    if residual_std_dev is not None:
        if not 0 < residual_std_dev <= std_dev:
            raise ValueError("residual_std_dev must be positive and no larger than std_dev")
        std_dev = residual_std_dev
    if mde_pct <= 0:
        raise ValueError("mde_pct must be positive")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")
    if not 2 <= variants_count <= MAX_SUPPORTED_VARIANTS:
        raise ValueError(f"variants_count must be between 2 and {MAX_SUPPORTED_VARIANTS}")
    if traffic_split is None:
        allocation_weights = [1 / variants_count] * variants_count
    else:
        if len(traffic_split) != variants_count:
            raise ValueError("traffic_split length must match variants_count")
        if any(not isfinite(weight) or weight <= 0 for weight in traffic_split):
            raise ValueError("traffic_split must contain positive finite values")
        total_weight = sum(traffic_split)
        allocation_weights = [weight / total_weight for weight in traffic_split]

    mde_absolute = absolute_continuous_effect(baseline_mean, mde_pct)

    comparison_count = max(1, variants_count - 1)
    adjusted_alpha = alpha / comparison_count
    z_alpha = two_sided_normal_critical(adjusted_alpha)
    z_power = NormalDist().inv_cdf(power)
    drift = max(0.0, z_alpha + z_power)

    try:
        scaled_std_dev = drift * std_dev
        if isfinite(scaled_std_dev):
            standardized = scaled_std_dev / mde_absolute
        else:
            standardized = drift * (std_dev / mde_absolute)
        common_factor = standardized**2
        control_weight = allocation_weights[0]
        total_sample_size_estimate = max(
            common_factor * (1 / control_weight + 1 / treatment_weight)
            for treatment_weight in allocation_weights[1:]
        )
    except OverflowError as exc:
        raise ValueError("continuous sample size is too large to be finite") from exc
    if not isfinite(total_sample_size_estimate):
        raise ValueError("continuous sample size is too large to be finite")
    sample_size_per_variant = max(1, ceil(total_sample_size_estimate / variants_count))
    total_sample_size = sample_size_per_variant * variants_count
    allocation_is_equal = all(
        isclose(weight, 1 / variants_count, rel_tol=0.0, abs_tol=1e-12)
        for weight in allocation_weights
    )

    return {
        "metric_type": "continuous",
        "baseline_value": baseline_mean,
        "std_dev": std_dev,
        "mde_pct": mde_pct,
        "mde_absolute": mde_absolute,
        "alpha": alpha,
        "adjusted_alpha": adjusted_alpha,
        "power": power,
        "sample_size_per_variant": sample_size_per_variant,
        "total_sample_size": total_sample_size,
        "assumptions": [
            (
                "Two-sample comparison of means with equal-sized variants."
                if allocation_is_equal
                else "Two-sample comparison of means sized for the planned traffic allocation; "
                "sample_size_per_variant is the average required size across variants."
            ),
            "MDE is interpreted as a relative uplift over the baseline mean.",
            (
                f"Bonferroni-adjusted alpha is {adjusted_alpha:.6g} across {comparison_count} "
                "treatment-vs-control comparisons. This is conservative for multi-variant designs."
                if variants_count > 2
                else "Nominal alpha is used for a single treatment-vs-control comparison."
            ),
        ],
    }
