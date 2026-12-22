"""Confidence intervals obtained by inverting symmetric two-sided tests."""

import math
from collections.abc import Callable


def standardized_bound_near_zero(p_value: float, alpha: float, density_at_statistic: Callable[[], float]) -> float | None:
    """Endpoint nearest zero in standard-error units for a positive estimate at the decision boundary."""
    if not math.isclose(p_value, alpha, rel_tol=math.sqrt(math.ulp(1.0))):
        return None
    if p_value == alpha:
        return 0.0
    # Invert the local slope of the two-sided tail before the margin cancels
    # the estimate. The quadratic error here is of order machine epsilon.
    density = density_at_statistic()
    if density == 0.0:
        return None
    return (alpha - p_value) / (2 * density)


def symmetric_test_interval(
    estimate: float, standard_error: float, critical: float,
    p_value: float, alpha: float, density: Callable[[float], float],
) -> tuple[float, float]:
    margin = critical * standard_error
    lower, upper = estimate - margin, estimate + margin
    bound = standardized_bound_near_zero(p_value, alpha, lambda: density(abs(estimate / standard_error)))
    if bound is not None:
        near_zero = bound * standard_error
        if estimate < 0:
            upper = -near_zero
        else:
            lower = near_zero
    return lower, upper
