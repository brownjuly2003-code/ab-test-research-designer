import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.stats.binary import calculate_binary_sample_size
from app.backend.app.stats.continuous import calculate_continuous_sample_size
from app.backend.app.stats.duration import estimate_experiment_duration_days


@pytest.mark.parametrize(
    ("baseline_rate", "mde_pct"),
    [(0.001, 50), (0.98, 1)],
)
def test_binary_sample_size_handles_extreme_valid_baselines(
    baseline_rate: float,
    mde_pct: float,
) -> None:
    result = calculate_binary_sample_size(
        baseline_rate=baseline_rate,
        mde_pct=mde_pct,
        alpha=0.05,
        power=0.8,
    )

    assert result["sample_size_per_variant"] > 0
    assert result["total_sample_size"] == result["sample_size_per_variant"] * 2


@pytest.mark.parametrize("mde_pct", [0, -5])
def test_binary_sample_size_rejects_non_positive_mde(mde_pct: int) -> None:
    with pytest.raises(ValueError, match="mde_pct must be positive"):
        calculate_binary_sample_size(
            baseline_rate=0.1,
            mde_pct=mde_pct,
            alpha=0.05,
            power=0.8,
        )


def test_binary_sample_size_rejects_invalid_variant_rate() -> None:
    with pytest.raises(ValueError, match="invalid variant rate"):
        calculate_binary_sample_size(
            baseline_rate=0.9,
            mde_pct=15,
            alpha=0.05,
            power=0.8,
        )


def test_binary_sample_size_supports_maximum_variant_count() -> None:
    result = calculate_binary_sample_size(
        baseline_rate=0.1,
        mde_pct=10,
        alpha=0.05,
        power=0.8,
        variants_count=10,
    )

    assert result["sample_size_per_variant"] > 0
    assert result["total_sample_size"] == result["sample_size_per_variant"] * 10
    assert "Bonferroni-adjusted alpha is" in result["assumptions"][2]


def test_binary_sample_size_rejects_single_variant() -> None:
    with pytest.raises(ValueError, match="variants_count must be between 2 and 10"):
        calculate_binary_sample_size(
            baseline_rate=0.1,
            mde_pct=10,
            alpha=0.05,
            power=0.8,
            variants_count=1,
        )


def test_continuous_sample_size_rejects_zero_std_dev() -> None:
    with pytest.raises(ValueError, match="std_dev must be positive"):
        calculate_continuous_sample_size(
            baseline_mean=100,
            std_dev=0,
            mde_pct=5,
            alpha=0.05,
            power=0.8,
        )


def test_continuous_sample_size_rejects_non_positive_baseline_mean() -> None:
    with pytest.raises(ValueError, match="baseline_mean must be positive"):
        calculate_continuous_sample_size(
            baseline_mean=0,
            std_dev=12,
            mde_pct=5,
            alpha=0.05,
            power=0.8,
        )


def test_duration_rejects_zero_daily_traffic() -> None:
    with pytest.raises(ValueError, match="expected_daily_traffic must be positive"):
        estimate_experiment_duration_days(
            sample_size_per_variant=1000,
            expected_daily_traffic=0,
            audience_share_in_test=0.5,
            traffic_split=[50, 50],
        )


@pytest.mark.parametrize("audience_share", [0, -0.1, 1.2])
def test_duration_rejects_invalid_audience_share(audience_share: float) -> None:
    with pytest.raises(ValueError, match="audience_share_in_test must be between 0 and 1"):
        estimate_experiment_duration_days(
            sample_size_per_variant=1000,
            expected_daily_traffic=5000,
            audience_share_in_test=audience_share,
            traffic_split=[50, 50],
        )


def test_duration_rejects_non_positive_traffic_weights() -> None:
    with pytest.raises(ValueError, match="traffic_split must contain positive values"):
        estimate_experiment_duration_days(
            sample_size_per_variant=1000,
            expected_daily_traffic=5000,
            audience_share_in_test=0.5,
            traffic_split=[100, 0],
        )


@pytest.mark.parametrize("total", [None, 58])
def test_duration_rounds_only_after_allocating_the_daily_audience(total: int | None) -> None:
    exact = estimate_experiment_duration_days(29, 100, 0.58, [1, 1], total_sample_size=total)
    short = estimate_experiment_duration_days(
        29, 100, math.nextafter(0.58, 0.0), [1, 1], total_sample_size=total,
    )
    assert exact["estimated_duration_days"] == 1
    assert exact["effective_daily_traffic"] == 58
    assert exact["daily_traffic_smallest_variant"] == 29
    assert short["estimated_duration_days"] == 2


def test_duration_keeps_the_last_user_of_a_large_sample() -> None:
    result = estimate_experiment_duration_days(2**53 + 1, 2**54, 1, [1, 1])
    assert result["estimated_duration_days"] == 2


def test_duration_default_allocation_fraction_is_unchanged() -> None:
    base = estimate_experiment_duration_days(
        sample_size_per_variant=1000,
        expected_daily_traffic=5000,
        audience_share_in_test=0.5,
        traffic_split=[50, 50],
    )
    explicit_full = estimate_experiment_duration_days(
        sample_size_per_variant=1000,
        expected_daily_traffic=5000,
        audience_share_in_test=0.5,
        traffic_split=[50, 50],
        traffic_allocation_fraction=1.0,
    )

    assert base == explicit_full
    assert base["allocated_daily_traffic"] == base["effective_daily_traffic"]


def test_duration_allocation_fraction_extends_duration() -> None:
    full = estimate_experiment_duration_days(
        sample_size_per_variant=1000,
        expected_daily_traffic=5000,
        audience_share_in_test=0.5,
        traffic_split=[50, 50],
        traffic_allocation_fraction=1.0,
    )
    half = estimate_experiment_duration_days(
        sample_size_per_variant=1000,
        expected_daily_traffic=5000,
        audience_share_in_test=0.5,
        traffic_split=[50, 50],
        traffic_allocation_fraction=0.5,
    )

    assert half["allocated_daily_traffic"] == full["allocated_daily_traffic"] / 2
    assert half["effective_daily_traffic"] == full["effective_daily_traffic"]
    assert half["estimated_duration_days"] >= full["estimated_duration_days"] * 2 - 1


@pytest.mark.parametrize("fraction", [0, -0.1, 1.2])
def test_duration_rejects_invalid_allocation_fraction(fraction: float) -> None:
    with pytest.raises(ValueError, match="traffic_allocation_fraction must be between"):
        estimate_experiment_duration_days(
            sample_size_per_variant=1000,
            expected_daily_traffic=5000,
            audience_share_in_test=0.5,
            traffic_split=[50, 50],
            traffic_allocation_fraction=fraction,
        )
