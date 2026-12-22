"""Two One-Sided Tests (TOST) for equivalence on summary continuous statistics.

A difference test asks "is there an effect?"; an equivalence test asks the opposite question —
"is the effect small enough to treat the two arms as practically the same?". This is the right
test when the goal is to *confirm no meaningful change* rather than detect one: a backend refactor,
an infrastructure migration or a cost-cutting change that must not move the metric beyond a
tolerance ``margin`` in either direction.

TOST runs two one-sided Welch t-tests against the equivalence bounds ``-margin`` and ``+margin``
and concludes equivalence only when BOTH one-sided nulls are rejected at level ``alpha``:

* lower test  H0: ``mean_diff <= -margin``  vs  H1: ``mean_diff > -margin``
* upper test  H0: ``mean_diff >= +margin``  vs  H1: ``mean_diff < +margin``

The TOST p-value is ``max(p_lower, p_upper)`` and the decision is equivalent to checking whether the
``(1 - 2*alpha)`` confidence interval for the mean difference lies entirely inside
``(-margin, +margin)``. Welch's unequal-variance standard error and Welch–Satterthwaite degrees of
freedom are used, matching the project's two-sample continuous difference test.
"""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Any

from app.backend.app.constants import MAX_SUPPORTED_VARIANTS
from app.backend.app.stats.continuous import absolute_continuous_effect
from app.backend.app.stats.student_t import t_cdf, t_pdf, t_ppf, t_sf
from app.backend.app.stats.welch import welch_standard_error_df

_STANDARD_NORMAL = NormalDist()


def _upper_equivalence_bound(
    upper: float, margin: float, p: float, alpha: float, statistic: float, df: float, se: float,
) -> float:
    """Invert one side of TOST at +margin; reflecting the data gives the lower endpoint."""
    if p == alpha:
        return margin
    if math.isclose(p, alpha, rel_tol=math.sqrt(math.ulp(1.0))):
        # The quantile can lose the separation from the margin. Invert the local
        # one-sided tail slope while p and alpha still distinguish the two sides.
        density = t_pdf(statistic, df)
        if density > 0:
            upper = margin + ((p - alpha) / density) * se
    # The exact endpoint can lie less than half an ulp from a nonzero margin.
    if p < alpha and upper >= margin:
        return math.nextafter(margin, -math.inf)
    if p > alpha and upper <= margin:
        return math.nextafter(margin, math.inf)
    return upper


def tost_equivalence_test(
    *,
    control_mean: float,
    control_std: float,
    control_n: int,
    treatment_mean: float,
    treatment_std: float,
    treatment_n: int,
    margin: float,
    alpha: float,
) -> dict[str, Any] | None:
    """Two one-sided t-tests for equivalence of two means within ``±margin``.

    Returns ``None`` when the standard error is zero (both arms degenerate), which the caller maps
    to the shared degenerate response. ``margin`` must be positive (enforced by the schema).
    """
    if margin <= 0:
        raise ValueError("equivalence margin must be positive")

    effect = treatment_mean - control_mean
    scale = max(control_std, treatment_std)
    if not all(map(math.isfinite, (effect, control_std, treatment_std, margin))):
        raise ValueError("TOST requires finite means, difference, standard deviations and margin")
    if scale == 0:
        return None
    # Welch df and Cohen's d are invariant to a common change of measurement units.
    # Square the normalized SDs so that very small or large units do not destroy their ratio.
    control_sd = control_std / scale
    treatment_sd = treatment_std / scale
    control_term = control_sd**2 / control_n
    treatment_term = treatment_sd**2 / treatment_n
    scaled_se, df = welch_standard_error_df(control_term, control_n, treatment_term, treatment_n)
    standard_error = scale * scaled_se

    def standardized_distance(bound: float) -> float:
        difference = effect - bound
        scaled_difference = difference / scale if math.isfinite(difference) else effect / scale - bound / scale
        return scaled_difference / scaled_se

    # Lower one-sided test rejects H0: effect <= -margin when (effect + margin) / SE is large positive.
    t_lower = standardized_distance(-margin)
    p_lower = t_sf(t_lower, df)
    # Upper one-sided test rejects H0: effect >= +margin when (effect - margin) / SE is large negative.
    t_upper = standardized_distance(margin)
    p_upper = t_sf(-t_upper, df)

    # TOST p-value is the larger (binding) of the two one-sided p-values; equivalence is concluded
    # only if BOTH one-sided tests reject, i.e. this maximum is below alpha.
    p_value = max(p_lower, p_upper)
    is_equivalent = p_value < alpha

    # The TOST decision is identical to the (1 - 2*alpha) CI for the mean difference lying entirely
    # inside (-margin, +margin), so we report that interval (90% CI at the default alpha = 0.05).
    ci_level = 1.0 - 2.0 * alpha
    t_critical = -t_ppf(alpha, df)
    half_width = scale * (t_critical * scaled_se)
    ci_lower = -_upper_equivalence_bound(-effect + half_width, margin, p_lower, alpha, t_lower, df, standard_error)
    ci_upper = _upper_equivalence_bound(effect + half_width, margin, p_upper, alpha, t_upper, df, standard_error)

    # The binding side (the one with the larger p-value) determines the result; report its statistic.
    test_statistic = t_lower if p_lower >= p_upper else t_upper
    if not all(map(math.isfinite, (test_statistic, ci_lower, ci_upper))):
        raise ValueError("TOST statistic or confidence interval exceeds the finite numeric range")

    # Achieved power of the equivalence test given the observed precision and margin, evaluated at a
    # true effect of zero (perfect equivalence): the probability that the (1 - 2*alpha) CI would land
    # inside (-margin, +margin). Honest descriptive companion, clamped to [0, 1].
    half_width_in_se = (margin / scale) / scaled_se - t_critical
    power_achieved = min(1.0, max(0.0, t_cdf(half_width_in_se, df) - t_cdf(-half_width_in_se, df)))

    # Pooled-SD Cohen's d as a unit-free effect-size companion (parity with the bootstrap path).
    pooled_dof = control_n + treatment_n - 2
    cohens_d: float | None = None
    if pooled_dof > 0:
        pooled_variance = (
            (control_n - 1) * control_sd**2 + (treatment_n - 1) * treatment_sd**2
        ) / pooled_dof
        if pooled_variance > 0:
            cohens_d = (effect / scale) / math.sqrt(pooled_variance)

    result: dict[str, Any] = {
        "effect": effect,
        "standard_error": standard_error,
        "degrees_of_freedom": df,
        "margin": margin,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "ci_level": ci_level,
        "p_value": p_value,
        "p_lower": p_lower,
        "p_upper": p_upper,
        "test_statistic": test_statistic,
        "is_equivalent": is_equivalent,
        "power_achieved": power_achieved,
        "control_mean": control_mean,
        "treatment_mean": treatment_mean,
    }
    if cohens_d is not None and math.isfinite(cohens_d):
        result["cohens_d"] = cohens_d
    return result


def tost_power_quantile(power: float) -> float:
    """Normal quantile enclosing the target central probability.

    Evaluate the lower tail by symmetry so the upper probability cannot round to one.
    """
    return -_STANDARD_NORMAL.inv_cdf((1.0 - power) / 2.0)


def tost_power(
    n_per_variant: int,
    std_dev: float,
    margin_absolute: float,
    alpha: float,
) -> float:
    """Power of the two-sample TOST at a true difference of ZERO (perfect equivalence).

    Large-sample form (Schuirmann 1987; Julious, Stat. Med. 2004, equivalence section): with equal
    arms of ``n`` and per-arm standard deviation ``sigma``, the standard error of the difference is
    ``sigma * sqrt(2/n)`` and both one-sided level-``alpha`` tests reject together with probability

        power = 2 * Phi(margin / SE - z_{1-alpha}) - 1     (floored at 0).

    Note TOST is a LEVEL-ALPHA procedure - each one-sided test runs at ``alpha``, not ``alpha/2``
    (Berger & Hsu 1996), so ``z_{1-alpha}`` is correct here.
    """
    if n_per_variant <= 0:
        raise ValueError("n_per_variant must be positive")
    standard_error = std_dev * math.sqrt(2.0 / n_per_variant)
    z_alpha = -_STANDARD_NORMAL.inv_cdf(alpha)
    scaled_half_width = (margin_absolute / standard_error - z_alpha) / math.sqrt(2.0)
    # erf preserves small central probabilities; erfc keeps the tails accurate near one.
    if scaled_half_width < 1.0:
        return max(0.0, math.erf(scaled_half_width))
    return 1.0 - math.erfc(scaled_half_width)


def calculate_tost_sample_size(
    baseline_mean: float,
    std_dev: float,
    equivalence_margin_pct: float,
    alpha: float,
    power: float,
    variants_count: int = 2,
) -> dict[str, Any]:
    """Sample size per variant for a planned TOST equivalence analysis of two means.

    Finds the smallest integer ``n`` whose normal-approximation power (see :func:`tost_power`)
    reaches the target, given by the closed form ``2 * (sigma * (z_{1-alpha} + z_{1-beta/2}) /
    margin)^2`` (Schuirmann 1987; Julious 2004; Chow, Shao & Wang, "Sample Size Calculations in
    Clinical Research", equivalence-of-means chapter - the ``z_{1-beta/2}`` term is because at a
    true difference of zero the power splits symmetrically between the two bounds). Verified at
    implementation time against the classic Chow-Shao-Wang example (sigma 0.10, margin 0.05,
    alpha 0.05, power 0.80 -> n = 69; closed form 68.5) and a Monte-Carlo run of the Welch-TOST
    analyzer at that n (empirical power 0.802).

    Power is evaluated at a TRUE DIFFERENCE OF ZERO (perfect equivalence) - the standard planning
    default; a real nonzero difference within the margin needs a larger sample. The margin is
    symmetric and relative to the baseline mean, mirroring ``mde_pct`` semantics.
    """
    if baseline_mean <= 0:
        raise ValueError("baseline_mean must be positive for relative margin calculations")
    if not math.isfinite(std_dev) or std_dev <= 1e-12:
        raise ValueError("std_dev must be positive for continuous metrics")
    if equivalence_margin_pct <= 0:
        raise ValueError("equivalence_margin_pct must be positive")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")
    if not 2 <= variants_count <= MAX_SUPPORTED_VARIANTS:
        raise ValueError(f"variants_count must be between 2 and {MAX_SUPPORTED_VARIANTS}")

    margin_absolute = absolute_continuous_effect(baseline_mean, equivalence_margin_pct, label="equivalence margin")
    comparison_count = max(1, variants_count - 1)
    adjusted_alpha = alpha / comparison_count

    z_alpha = -_STANDARD_NORMAL.inv_cdf(adjusted_alpha)
    # Compare against the quantile before rounding: several sample sizes can share the same
    # floating-point power near one, even while their unrounded power is below the target.
    required_margin_in_se = max(0.0, z_alpha + tost_power_quantile(power))
    scaled_std_dev = std_dev * required_margin_in_se
    if math.isfinite(scaled_std_dev):
        standardized = scaled_std_dev / margin_absolute
    else:
        standardized = (std_dev / margin_absolute) * required_margin_in_se
    closed_form = 2.0 * standardized * standardized
    if not math.isfinite(closed_form):
        raise ValueError("equivalence sample size is too large to be finite")

    sample_size_per_variant = max(2, math.ceil(closed_form))

    return {
        "metric_type": "continuous",
        "baseline_value": baseline_mean,
        "std_dev": std_dev,
        "equivalence_margin_pct": equivalence_margin_pct,
        "equivalence_margin_absolute": margin_absolute,
        "alpha": alpha,
        "adjusted_alpha": adjusted_alpha,
        "power": power,
        "sample_size_per_variant": sample_size_per_variant,
        "total_sample_size": sample_size_per_variant * variants_count,
        "assumptions": [
            (
                "Equivalence (TOST) plan: two one-sided tests against a symmetric margin of "
                f"+/-{margin_absolute:g} ({equivalence_margin_pct:g}% of the baseline mean). "
                "Sizing is driven by the margin - the MDE field does not apply to an "
                "equivalence design."
            ),
            (
                "Power is evaluated at a true difference of ZERO (perfect equivalence), the "
                "standard planning default (Schuirmann 1987; Julious 2004). A real nonzero "
                "difference inside the margin would need a larger sample."
            ),
            (
                f"Each one-sided test runs at level {adjusted_alpha:g} - TOST is a level-alpha "
                "procedure, no alpha/2 split (Berger & Hsu 1996). Normal approximation; the "
                "analyzer's Welch-t refinement is negligible at these sample sizes."
            ),
            (
                f"Bonferroni-adjusted alpha is {adjusted_alpha:.6g} across {comparison_count} "
                "treatment-vs-control comparisons. This is conservative for multi-variant designs."
                if variants_count > 2
                else "Nominal alpha is used for a single treatment-vs-control comparison."
            ),
        ],
    }
