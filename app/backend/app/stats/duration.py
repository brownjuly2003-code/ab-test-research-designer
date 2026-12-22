from collections.abc import Sequence
from fractions import Fraction
from math import ceil


def estimate_experiment_duration_days(
    sample_size_per_variant: int,
    expected_daily_traffic: float,
    audience_share_in_test: float,
    traffic_split: Sequence[float],
    traffic_allocation_fraction: float | Fraction = 1.0,
    total_sample_size: int | None = None,
) -> dict[str, float]:
    if sample_size_per_variant <= 0:
        raise ValueError("sample_size_per_variant must be positive")
    if expected_daily_traffic <= 0:
        raise ValueError("expected_daily_traffic must be positive")
    if not 0 < audience_share_in_test <= 1:
        raise ValueError("audience_share_in_test must be between 0 and 1")
    if not traffic_split or any(weight <= 0 for weight in traffic_split):
        raise ValueError("traffic_split must contain positive values")
    if not 0 < traffic_allocation_fraction <= 1:
        raise ValueError("traffic_allocation_fraction must be between 0 (exclusive) and 1")
    if total_sample_size is not None and total_sample_size <= 0:
        raise ValueError("total_sample_size must be positive")

    # Carry the entered decimal shares through the final ceiling. For example,
    # 100 * 0.58 in binary floating point is just short of a full 58-user day.
    weights = [Fraction(str(weight)) for weight in traffic_split]
    effective_daily_traffic = Fraction(str(expected_daily_traffic)) * Fraction(str(audience_share_in_test))
    # A global holdout and/or mutually-exclusive experiments reduce the share of
    # effective traffic this experiment actually receives; sample size is unchanged
    # but accrual is slower, so only the duration grows.
    allocated_daily_traffic = effective_daily_traffic * Fraction(str(traffic_allocation_fraction))
    slowest_variant_share = min(weights) / sum(weights)
    daily_traffic_for_smallest_variant = allocated_daily_traffic * slowest_variant_share

    if float(daily_traffic_for_smallest_variant) <= 0:
        raise ValueError("daily traffic for the smallest variant must be positive")

    estimated_duration_days = (
        ceil(total_sample_size / allocated_daily_traffic)
        if total_sample_size is not None
        else ceil(sample_size_per_variant / daily_traffic_for_smallest_variant)
    )

    return {
        "effective_daily_traffic": float(effective_daily_traffic),
        "allocated_daily_traffic": float(allocated_daily_traffic),
        "daily_traffic_smallest_variant": float(daily_traffic_for_smallest_variant),
        "estimated_duration_days": estimated_duration_days,
    }
