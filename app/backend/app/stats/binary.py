from collections.abc import Sequence
from math import ceil, erfc, exp, fma, hypot, isclose, isfinite, log, pi, sqrt
from statistics import NormalDist
from typing import Any

from app.backend.app.constants import MAX_SUPPORTED_VARIANTS


def normal_ppf(probability: float) -> float:
    return NormalDist().inv_cdf(probability)


def _normal_tail_hazard(z: float) -> float:
    # Laplace's continued fraction for density/SF. For z > 37, six terms
    # suffice for double precision, even when the density itself underflows.
    hazard = z
    for order in range(6, 0, -1):
        hazard = z + order / hazard
    return hazard


# Scale by exp(700) while evaluating extreme tails so that only the final
# product rounds to subnormal precision. exp(-700) is still a normal float.
_TAIL_SCALE_INVERSE = exp(-700.0)


def _scaled_normal_tail(z: float) -> float:
    if z >= 55.0:  # Even exp(700) * SF(55) is below the smallest subnormal.
        return 0.0
    return exp(fma(-0.5 * z, z, 700.0)) / (sqrt(2 * pi) * _normal_tail_hazard(z))


def two_sided_normal_critical(alpha: float) -> float:
    """Normal critical value with total rejection probability alpha in both tails."""
    tail = alpha / 2
    if tail * 2 == alpha:
        return -normal_ppf(tail)

    # Halving an odd subnormal rounds, possibly to zero. Start at the one-sided
    # critical value, then solve log(SF(z)) = log(alpha) - log(2) by Newton.
    z = -normal_ppf(alpha)
    log_tail = log(alpha) - log(2)
    for _ in range(3):
        hazard = _normal_tail_hazard(z)
        log_sf = -0.5 * z * z - 0.5 * log(2 * pi) - log(hazard)
        z += (log_sf - log_tail) / hazard
    return z


def standard_normal_cdf(value: float) -> float:
    return NormalDist().cdf(value)


def standard_normal_sf(value: float) -> float:
    """Upper tail P(Z > value), computed without subtracting the CDF from one.

    ``1 - cdf(z)`` cancels: at z = 2.2 it discards about two significant
    digits, at z = 8 it is 7% wrong, and above z = 8.3 it returns exactly 0.0
    because cdf(z) has already rounded to 1.0. The complementary error
    function carries the tail directly. For a two-sided p-value, use
    ``erfc(abs(z) / sqrt(2))`` to keep the last subnormal bit.
    """
    if value > 37.0:
        return _scaled_normal_tail(value) * _TAIL_SCALE_INVERSE
    return 0.5 * erfc(value / sqrt(2.0))


def two_sided_normal_power(abs_z: float, critical: float) -> float:
    """Probability of rejecting in either tail at the given standardized effect."""
    near, far = critical - abs_z, critical + abs_z
    if near > 37.0:
        return (_scaled_normal_tail(near) + _scaled_normal_tail(far)) * _TAIL_SCALE_INVERSE
    return standard_normal_sf(near) + standard_normal_sf(far)


def _wilson_terms(successes: int, n: int, alpha: float) -> tuple[float, float, float]:
    """Rate on the rarer outcome, z²/n and Wilson half-width."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")

    z = two_sided_normal_critical(alpha)
    rate = min(successes, n - successes) / n
    z_sq_over_n = z * z / n
    half_width = (z / (1 + z_sq_over_n)) * sqrt(rate * (1 - rate) / n + z * z / (4 * n * n))
    return rate, z_sq_over_n, half_width


def wilson_score_interval(successes: int, n: int, alpha: float) -> tuple[float, float]:
    """Wilson (1927) score interval for a single binomial proportion.

    Unlike the Wald interval ``p̂ ± z·√(p̂(1−p̂)/n)``, the score interval inverts the score test, so it
    is bounded inside ``[0, 1]``, never degenerates to a point at ``p̂ ∈ {0, 1}``, and holds its nominal
    coverage far better at small ``n`` or extreme rates — exactly the regime where the Wald interval
    collapses. Source (verified numerically against ``statsmodels.stats.proportion.proportion_confint(
    method="wilson")`` at implementation time, not from memory): E. B. Wilson, *JASA* 22 (1927), 209–212;
    Agresti & Coull, *The American Statistician* 52 (1998).

    Returns ``(lower, upper)`` on the proportion scale. The endpoints are analytically within ``[0, 1]``
    (at ``successes = 0`` the lower endpoint is exactly 0; at ``successes = n`` the upper is exactly 1).
    """
    # Wilson intervals for failures and successes are reflections of each other.
    # Compute on the rarer outcome so rounding near one cannot erase failures.
    rate, z_sq_over_n, half_width = _wilson_terms(successes, n, alpha)
    center = (rate + z_sq_over_n / 2) / (1 + z_sq_over_n)
    lower = 0.0 if rate == 0 else center - half_width
    upper = center + half_width
    if successes > n - successes:
        return 1.0 - upper, 1.0 - lower
    return lower, upper


def binomial_proportion_difference(successes1: int, n1: int, successes2: int, n2: int) -> float:
    """Subtract the exact count ratios before rounding their difference to a float."""
    return (successes1 * n2 - successes2 * n1) / (n1 * n2)


def binomial_rate_variance(successes: int, n: int) -> float:
    """Variance of the observed rate, p(1−p)/n, from integer successes and failures."""
    return successes * (n - successes) / n**3


def binomial_difference_variance(
    treatment_successes: int, treatment_n: int, control_successes: int, control_n: int,
) -> tuple[float, float]:
    """Treatment minus control risk difference and its unpooled variance."""
    effect = binomial_proportion_difference(treatment_successes, treatment_n, control_successes, control_n)
    variance = binomial_rate_variance(treatment_successes, treatment_n) + binomial_rate_variance(
        control_successes, control_n
    )
    return effect, variance


def _wilson_score_distances(successes: int, n: int, alpha: float) -> tuple[float, float]:
    rate, z_sq_over_n, half_width = _wilson_terms(successes, n, alpha)
    # Wilson center minus the observed rate, without first rounding the center.
    offset = z_sq_over_n * (0.5 - rate) / (1 + z_sq_over_n)
    below = 0.0 if rate == 0 else half_width - offset
    above = half_width + offset
    return (above, below) if successes > n - successes else (below, above)


def newcombe_difference_interval(
    successes1: int,
    n1: int,
    successes2: int,
    n2: int,
    alpha: float,
) -> tuple[float, float]:
    """Newcombe (1998) "Method 10" hybrid-score interval for the difference ``p1 − p2``.

    A MOVER (method of variance estimates recovery) combination of the two single-proportion Wilson
    intervals ``(l_i, u_i)``::

        lower = (p̂1 − p̂2) − √((p̂1 − l1)² + (u2 − p̂2)²)
        upper = (p̂1 − p̂2) + √((u1 − p̂1)² + (p̂2 − l2)²)

    It inherits Wilson's small-sample coverage and boundary behaviour, so it replaces the Wald
    difference interval that mis-covers when a cell count is tiny or a rate is near 0 / 1. Source
    (verified numerically against ``statsmodels.stats.proportion.confint_proportions_2indep(
    method="newcomb", compare="diff")`` to 1e-9 at implementation time, not from memory): R. G.
    Newcombe, *Statistics in Medicine* 17 (1998), 873–890, method 10; the worked example 56/70 vs
    48/80 reproduces his published 95 % interval (0.0524, 0.3339). The construction is antisymmetric:
    swapping the two groups negates and reverses the interval.
    """
    below1, above1 = _wilson_score_distances(successes1, n1, alpha)
    below2, above2 = _wilson_score_distances(successes2, n2, alpha)
    difference = binomial_proportion_difference(successes1, n1, successes2, n2)
    lower = difference - hypot(below1, above2)
    upper = difference + hypot(above1, below2)
    return lower, upper


def _two_proportion_detection_threshold(
    control_rate: float, treatment_rate: float, control_size: float, treatment_size: float,
    z_alpha: float, z_power: float,
) -> float:
    control_sd = sqrt(control_rate * (1 - control_rate))
    treatment_sd = sqrt(treatment_rate * (1 - treatment_rate))
    control_root_n, treatment_root_n = sqrt(control_size), sqrt(treatment_size)
    # Expanding pooled_p * (1 - pooled_p) * (1/n_c + 1/n_t) gives
    # var_c/n_t + var_t/n_c + (p_c - p_t)^2/(n_c + n_t).
    pooled_se = hypot(
        control_sd / treatment_root_n,
        treatment_sd / control_root_n,
        (control_rate - treatment_rate) / hypot(control_root_n, treatment_root_n),
    )
    alternative_se = hypot(control_sd / control_root_n, treatment_sd / treatment_root_n)
    return z_alpha * pooled_se + z_power * alternative_se


def calculate_detectable_mde_binary(
    n: float,
    baseline_rate: float,
    alpha: float,
    power: float,
    *,
    treatment_n: float | None = None,
    decrease: bool = False,
) -> float | None:
    """Invert the planning approximation for the specified arm sizes and direction."""
    treatment_n = n if treatment_n is None else treatment_n
    if n <= 0 or treatment_n <= 0:
        raise ValueError("n must be positive")
    if not 0 < baseline_rate < 1:
        raise ValueError("baseline_rate must be between 0 and 1 for binary metrics")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")

    z_alpha = two_sided_normal_critical(alpha)
    z_power = NormalDist().inv_cdf(power)
    if z_alpha + z_power <= 0:
        return 0.0
    # A change in successes is the opposite change in failures. Keep the
    # smaller baseline directly so a candidate rate near one retains its gap.
    if baseline_rate > 0.5:
        baseline_rate = 1 - baseline_rate
        decrease = not decrease
    low = 0.0
    high = baseline_rate if decrease else 1 - baseline_rate
    boundary = 0.0 if decrease else 1.0
    if high < _two_proportion_detection_threshold(baseline_rate, boundary, n, treatment_n, z_alpha, z_power):
        return None

    while True:
        delta = (low + high) / 2
        if delta == low or delta == high:
            return high
        variant_rate = baseline_rate - delta if decrease else baseline_rate + delta
        if delta >= _two_proportion_detection_threshold(baseline_rate, variant_rate, n, treatment_n, z_alpha, z_power):
            high = delta
        else:
            low = delta


def binary_planning_rates(baseline_rate: float, mde_absolute: float) -> tuple[float, float]:
    """Use failure rates above 50% so an uplift cannot round away the remaining failures."""
    if baseline_rate > 0.5:
        failures = 1 - baseline_rate
        return failures, failures - mde_absolute
    return baseline_rate, baseline_rate + mde_absolute


def calculate_binary_sample_size(
    baseline_rate: float,
    mde_pct: float,
    alpha: float,
    power: float,
    variants_count: int = 2,
    traffic_split: Sequence[float] | None = None,
) -> dict[str, Any]:
    if not 0 < baseline_rate < 1:
        raise ValueError("baseline_rate must be between 0 and 1 for binary metrics")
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

    mde_absolute = baseline_rate * (mde_pct / 100)
    control_rate, variant_rate = binary_planning_rates(baseline_rate, mde_absolute)
    if not 0 < variant_rate < 1:
        raise ValueError("baseline_rate and mde_pct imply an invalid variant rate")
    if mde_absolute == 0:
        raise ValueError("binary sample size is too large to be finite")

    comparison_count = max(1, variants_count - 1)
    adjusted_alpha = alpha / comparison_count
    z_alpha = two_sided_normal_critical(adjusted_alpha)
    z_power = NormalDist().inv_cdf(power)
    control_weight = allocation_weights[0]
    total_sample_size_estimate = 0.0

    for treatment_weight in allocation_weights[1:]:
        threshold = _two_proportion_detection_threshold(
            control_rate, variant_rate, control_weight, treatment_weight, z_alpha, z_power,
        )
        # The planning inequality already holds when the threshold is nonpositive.
        root_sample_size = max(0.0, threshold) / mde_absolute
        total_sample_size_estimate = max(total_sample_size_estimate, root_sample_size * root_sample_size)

    if not isfinite(total_sample_size_estimate):
        raise ValueError("binary sample size is too large to be finite")
    sample_size_per_variant = max(1, ceil(total_sample_size_estimate / variants_count))
    total_sample_size = sample_size_per_variant * variants_count
    allocation_is_equal = all(
        isclose(weight, 1 / variants_count, rel_tol=0.0, abs_tol=1e-12)
        for weight in allocation_weights
    )

    return {
        "metric_type": "binary",
        "baseline_value": baseline_rate,
        "mde_pct": mde_pct,
        "mde_absolute": mde_absolute,
        "alpha": alpha,
        "adjusted_alpha": adjusted_alpha,
        "power": power,
        "sample_size_per_variant": sample_size_per_variant,
        "total_sample_size": total_sample_size,
        "assumptions": [
            (
                "Two-sided fixed-horizon test with equal variance approximation."
                if allocation_is_equal
                else "Two-sided fixed-horizon test sized for the planned traffic allocation; "
                "sample_size_per_variant is the average required size across variants."
            ),
            "MDE is interpreted as a relative uplift over the baseline rate.",
            (
                f"Bonferroni-adjusted alpha is {adjusted_alpha:.6g} across {comparison_count} "
                "treatment-vs-control comparisons. This is conservative for multi-variant designs."
                if variants_count > 2
                else "Nominal alpha is used for a single treatment-vs-control comparison."
            ),
        ],
    }
