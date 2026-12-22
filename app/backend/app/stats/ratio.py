"""
Ratio metrics via the delta method.

A ratio metric ``R = sum(Y) / sum(X)`` is randomized on the *user*, where ``X`` and ``Y`` are
per-user totals of a denominator and a numerator (e.g. click-through rate, where ``X`` = impressions
and ``Y`` = clicks, or revenue-per-session). Because the analysis unit (the denominator events)
differs from the randomization unit (the user), the naive two-sample variance is **wrong**: it
ignores the within-user correlation between numerator and denominator. The delta method linearizes
``R̂ = Ȳ / X̄`` with a first-order Taylor expansion and recovers the correct variance from the
per-user (co)variances.

Source (verified against the literature at implementation time, not from memory): Deng, Knoblich &
Lu, "Applying the Delta Method in Metric Analytics: A Practical Guide with Novel Ideas" (KDD 2018);
Kohavi, Tang & Xu, *Trustworthy Online Controlled Experiments* (ch. on ratio metrics and the delta
method). For per-user pairs ``(X_i, Y_i)`` over ``n`` users with means ``μ_X, μ_Y``, per-user
sample variances ``σ_X², σ_Y²`` and covariance ``σ_XY``,

    R̂ = μ_Y / μ_X
    Var(R̂) = ( σ_Y² − 2·R̂·σ_XY + R̂²·σ_X² ) / ( n · μ_X² )

The ``−2·R̂·σ_XY`` term is exactly the within-user numerator/denominator correlation the naive
estimator drops. For two independent arms the variance of the difference is the sum,

    Δ = R̂_t − R̂_c,   Var(Δ) = Var(R̂_t) + Var(R̂_c),

and ``Δ / sqrt(Var(Δ))`` is a large-sample standard-normal z-statistic — the same normal
approximation the binary/continuous estimators in this package already rely on. This module is
stdlib-only and holds pure functions; assembling the response shape lives in the service layer.
"""

from decimal import Context, Decimal, localcontext
from fractions import Fraction
from math import erfc, isfinite, sqrt
from statistics import NormalDist
from typing import Any

from app.backend.app.stats.binary import two_sided_normal_critical
from app.backend.app.stats.intervals import standardized_bound_near_zero
from app.backend.app.stats.resampling import common_integer_units

_STANDARD_NORMAL = NormalDist()


def _bounded_probability(value: float) -> float:
    return min(1.0, max(0.0, value))


def ratio_sufficient_moments(
    n: int,
    sum_x: float,
    sum_x2: float,
    sum_y: float,
    sum_y2: float,
    sum_xy: float,
    *,
    centered_sxx: float | None = None,
    centered_syy: float | None = None,
    centered_sxy: float | None = None,
) -> dict[str, float] | None:
    """Per-user means and *sample* (co)variances from sufficient statistics.

    ``x`` is the ratio denominator, ``y`` the numerator. Returns ``None`` when ``n < 2`` (a sample
    variance is undefined), which the caller treats as insufficient data. Stable centered products
    are preferred when all three are supplied; callers with only the historical raw moments keep
    the original fallback.
    """
    if n < 2:
        return None
    mean_x = sum_x / n
    mean_y = sum_y / n
    denominator = n - 1
    if centered_sxx is not None and centered_syy is not None and centered_sxy is not None:
        var_x = centered_sxx / denominator
        var_y = centered_syy / denominator
        cov_xy = centered_sxy / denominator
    else:
        var_x = (sum_x2 - n * mean_x * mean_x) / denominator
        var_y = (sum_y2 - n * mean_y * mean_y) / denominator
        cov_xy = (sum_xy - n * mean_x * mean_y) / denominator
    return {
        "n": float(n),
        "mean_x": mean_x,
        "mean_y": mean_y,
        "var_x": var_x,
        "var_y": var_y,
        "cov_xy": cov_xy,
    }


def ratio_estimate(stats: dict[str, Any]) -> dict[str, float] | None:
    """Ratio estimate ``R̂ = μ_Y/μ_X`` and its delta-method variance ``Var(R̂)``.

    ``stats`` carries the historical raw per-arm sufficient statistics ``n, sum_x, sum_x2, sum_y,
    sum_y2, sum_xy`` and may add stable ``centered_sxx, centered_syy, centered_sxy`` products
    (``x`` = denominator, ``y`` = numerator). Returns ``None`` when the estimate is undefined: fewer
    than 2 users (no sample variance) or a zero denominator mean ``μ_X`` (the ratio and its
    linearization blow up).
    """

    n = int(stats["n"])
    sum_x, sum_y = float(stats["sum_x"]), float(stats["sum_y"])
    if n < 2 or not sum_x or not (isfinite(sum_x) and isfinite(sum_y)):
        return None
    keys = ("centered_sxx", "centered_syy", "centered_sxy")
    if any(stats.get(key) is None for key in keys):
        keys = ("sum_x2", "sum_y2", "sum_xy")
    products = [float(stats[key]) for key in keys]
    if not all(map(isfinite, products)):
        return None
    # Residuals Y - R·X have zero sum, so either centered or raw products give their
    # sum of squares. Keep the supplied aggregates exact through the division.
    total_x = Fraction(sum_x)
    ratio = Fraction(sum_y) / total_x
    sxx, syy, sxy = map(Fraction, products)
    residual_ss = syy + ratio * (ratio * sxx - 2 * sxy)
    variance = max(residual_ss, Fraction(0)) * n / ((n - 1) * total_x**2)
    try:
        reported_ratio, reported_variance = float(ratio), float(variance)
    except OverflowError:
        return None
    return {
        "ratio": reported_ratio,
        "variance": reported_variance,
        "n": n,
        "mean_x": sum_x / n,
        "mean_y": sum_y / n,
    }


def compare_ratios(
    control: dict[str, Any],
    treatment: dict[str, Any],
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Two-sample delta-method z-test on the ratio difference ``Δ = R̂_t − R̂_c``.

    ``control`` / ``treatment`` are per-arm sufficient-statistic dicts (see :func:`ratio_estimate`).
    Returns the effect, its confidence interval, z-statistic, p-value, significance verdict and
    achieved power; ``None`` when either arm is degenerate (``n < 2`` or a zero denominator) or the
    pooled variance is zero (no usable signal yet).
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    control_estimate = ratio_estimate(control)
    treatment_estimate = ratio_estimate(treatment)
    if control_estimate is None or treatment_estimate is None:
        return None
    variance = control_estimate["variance"] + treatment_estimate["variance"]
    if variance <= 0 or not isfinite(variance):
        return None
    result = _ratio_inference(
        Fraction(control["sum_y"]) / Fraction(control["sum_x"]),
        Fraction(treatment["sum_y"]) / Fraction(treatment["sum_x"]),
        Fraction(variance), alpha,
    )
    return {**result, "variance": variance, "standard_error": sqrt(variance)}


def _sample_ratio_estimate(numerators: list[float], denominators: list[float]) -> tuple[Fraction, Fraction] | None:
    """Compute the arm ratio and its delta variance from per-user residuals."""
    n = len(numerators)
    if n != len(denominators):
        raise ValueError("ratio samples require a denominator for each numerator")
    if n < 2:
        return None
    # A common unit cancels from the ratio and its variance. The residual sum of
    # squares retains small deviations from proportionality even at large scales.
    values, _ = common_integer_units(numerators + denominators)
    ys, xs = values[:n], values[n:]
    total_x = sum(xs)
    if not total_x:
        return None
    ratio = Fraction(sum(ys), total_x)
    residual_ss = sum(
        (y * ratio.denominator - x * ratio.numerator) ** 2 for y, x in zip(ys, xs, strict=True)
    )
    variance = Fraction(n * residual_ss, (n - 1) * (total_x * ratio.denominator) ** 2)
    return ratio, variance


def compare_ratio_samples(
    *, control_numerators: list[float], control_denominators: list[float],
    treatment_numerators: list[float], treatment_denominators: list[float], alpha: float,
) -> dict[str, Any] | None:
    """Post-hoc comparison using the original pairs before aggregation loses precision."""
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    control = _sample_ratio_estimate(control_numerators, control_denominators)
    treatment = _sample_ratio_estimate(treatment_numerators, treatment_denominators)
    if control is None or treatment is None:
        return None
    variance = control[1] + treatment[1]
    if not variance:
        return None
    return _ratio_inference(control[0], treatment[0], variance, alpha)


def _ratio_inference(
    control_ratio: Fraction, treatment_ratio: Fraction, variance: Fraction, alpha: float,
) -> dict[str, Any]:
    effect = treatment_ratio - control_ratio
    relative_effect = 100 * effect / control_ratio if control_ratio else None
    z_critical = two_sided_normal_critical(alpha)
    with localcontext(Context(prec=40)):
        # The variance can overflow or underflow a float while every reported field is finite.
        standard_error = (Decimal(variance.numerator) / variance.denominator).sqrt()
        difference = Decimal(effect.numerator) / effect.denominator
        test_statistic = float(difference / standard_error)
        p_value = erfc(abs(test_statistic) / sqrt(2))
        margin = Decimal(z_critical) * standard_error
        lower, upper = difference - margin, difference + margin
        bound = standardized_bound_near_zero(p_value, alpha, lambda: _STANDARD_NORMAL.pdf(test_statistic))
        if bound is not None:
            if effect < 0:
                upper = -Decimal(bound) * standard_error
            else:
                lower = Decimal(bound) * standard_error
        ci_lower, ci_upper = float(lower), float(upper)
    if not all(map(isfinite, (test_statistic, ci_lower, ci_upper))):
        raise ValueError("ratio statistic or confidence interval exceeds the finite numeric range")
    try:
        reported_relative = float(relative_effect) if relative_effect is not None else None
        reported_control, reported_treatment = float(control_ratio), float(treatment_ratio)
    except OverflowError as exc:
        raise ValueError("ratio estimate exceeds the finite numeric range") from exc
    # Achieved power of the two-sided z-test at the observed effect (same form as the binary /
    # continuous estimators): P(reject | observed |z|) = Φ(|z|−z_crit) + Φ(−z_crit−|z|).
    power_achieved = _STANDARD_NORMAL.cdf(abs(test_statistic) - z_critical) + _STANDARD_NORMAL.cdf(
        -z_critical - abs(test_statistic)
    )
    return {
        "control_ratio": reported_control,
        "treatment_ratio": reported_treatment,
        "effect": float(effect),
        "test_statistic": test_statistic,
        "p_value": _bounded_probability(p_value),
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "ci_level": 1.0 - alpha,
        "relative_effect": reported_relative,
        "is_significant": p_value < alpha,
        "power_achieved": _bounded_probability(power_achieved),
    }
