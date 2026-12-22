"""Numerical helpers for permutation and bootstrap tests."""

from math import ulp


def common_integer_units(values: list[float]) -> tuple[list[int], int]:
    """Express binary floats exactly in units of their smallest common fraction."""
    ratios = [value.as_integer_ratio() for value in values]
    denominator = max(scale for _, scale in ratios)
    # Each scale is a power of two, so it divides the largest one exactly.
    return [numerator * (denominator // scale) for numerator, scale in ratios], denominator


def permutation_cutoff(observed_numerator: int) -> int:
    """Count numerical ties within 100 machine epsilons of the observed statistic."""
    magnitude = abs(observed_numerator)
    # Decimal measurements converted to floats can differ by a few ulps after
    # a unit conversion. Apply a relative tolerance in the shared integer units.
    numerator, denominator = (100 * ulp(1.0)).as_integer_ratio()
    return magnitude - magnitude * numerator // denominator
