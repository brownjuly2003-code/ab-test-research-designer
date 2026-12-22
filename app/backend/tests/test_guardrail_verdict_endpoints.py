from __future__ import annotations

from app.backend.app.evidence.stats_kernel_abx import compute_guardrail_harm_verdict
from app.backend.app.stats.binary import wilson_score_interval

_ENDPOINT_ALPHAS = (0.001, 0.01, 0.05, 0.1)
_ENDPOINT_USERS = range(1, 5001)


def test_zero_conversion_sweep_gt_zero_is_ok() -> None:
    for alpha in _ENDPOINT_ALPHAS:
        for users in _ENDPOINT_USERS:
            verdict = compute_guardrail_harm_verdict(0, users, "gt", 0.0, alpha)
            assert verdict.bound == 0.0
            assert verdict.status == "ok"


def test_all_conversion_sweep_lt_one_is_ok() -> None:
    for alpha in _ENDPOINT_ALPHAS:
        for users in _ENDPOINT_USERS:
            verdict = compute_guardrail_harm_verdict(users, users, "lt", 1.0, alpha)
            assert verdict.bound == 1.0
            assert verdict.status == "ok"


def test_interior_count_gt_zero_keeps_wilson_lower_bound() -> None:
    verdict = compute_guardrail_harm_verdict(1, 2000, "gt", 0.0, 0.05)
    lower, _upper = wilson_score_interval(1, 2000, 0.1)
    expected = min(1.0, max(0.0, lower))
    assert verdict.status == "breached"
    assert verdict.bound == expected
    assert expected > 0.0


def test_single_failure_keeps_the_guardrail_below_the_breach_threshold() -> None:
    users = 4_000_000_000_000_000
    verdict = compute_guardrail_harm_verdict(users - 1, users, "gte", 0.999999999999999, 0.05)
    # The lower root of the Wilson score equation, evaluated at 80-digit precision.
    assert verdict.status == "warning"
    assert verdict.bound == 0.9999999999999989
