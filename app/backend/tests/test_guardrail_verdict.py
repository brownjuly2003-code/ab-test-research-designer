from __future__ import annotations

import math
import zipfile
from pathlib import Path
from statistics import NormalDist
from typing import Literal

import pytest

from app.backend.app.evidence._common import load_ijson_object
from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.run_abx import publish_completed_run_abx
from app.backend.app.evidence.stats_kernel_abx import compute_guardrail_harm_verdict
from app.backend.tests.test_guardrail_metrics_pipeline import (
    MemoryEvidenceRunStore,
    _run,
    _two_guardrail_protocol,
    _write_guardrail_source,
)

GuardrailOperator = Literal["lt", "lte", "gt", "gte"]

_WILSON_REFERENCE_CASES = (
    (0, 50, 0.05),
    (50, 50, 0.05),
    (0, 80, 0.001),
    (80, 80, 0.1),
    (1, 2000, 0.05),
    (40, 2000, 0.05),
    (2, 200, 0.05),
    (7, 20, 0.001),
    (13, 13, 0.1),
)


def _independent_wilson_interval(
    conversions: int, users: int, two_sided_alpha: float
) -> tuple[float, float]:
    """Two-sided Wilson score interval from the score equation, not production code.

    Solve ``n·(p̂ − p)² = z²·p·(1 − p)`` for ``p`` with the quadratic formula.
    ``z = Φ⁻¹(1 − two_sided_alpha / 2)``. One-sided (1 − alpha) bounds are the
    matching endpoints of the two-sided (1 − 2·alpha) interval.
    """

    z = NormalDist().inv_cdf(1.0 - two_sided_alpha / 2.0)
    n = float(users)
    p_hat = conversions / n
    z_sq = z * z
    a = n + z_sq
    b = -(2.0 * n * p_hat + z_sq)
    c = n * p_hat * p_hat
    root = math.sqrt(b * b - 4.0 * a * c)
    lower = (-b - root) / (2.0 * a)
    upper = (-b + root) / (2.0 * a)
    return min(1.0, max(0.0, lower)), min(1.0, max(0.0, upper))


def _comparison_holds(
    operator: GuardrailOperator, value: float, threshold: float
) -> bool:
    if operator == "gt":
        return value > threshold
    if operator == "gte":
        return value >= threshold
    if operator == "lt":
        return value < threshold
    return value <= threshold


def _independent_verdict(
    conversions: int,
    users: int,
    operator: GuardrailOperator,
    threshold: float,
    alpha: float,
) -> tuple[float, str]:
    lower, upper = _independent_wilson_interval(conversions, users, 2.0 * alpha)
    bound = lower if operator in ("gt", "gte") else upper
    rate = conversions / users
    if _comparison_holds(operator, bound, threshold):
        status: str = "breached"
    elif _comparison_holds(operator, rate, threshold):
        status = "warning"
    else:
        status = "ok"
    return bound, status


def test_clear_breach_is_breached() -> None:
    verdict = compute_guardrail_harm_verdict(
        conversions=40,
        users=2000,
        operator="gt",
        threshold=0.005,
        alpha=0.05,
    )
    assert verdict.status == "breached"
    assert verdict.bound > 0.005


def test_unproven_excess_is_warning() -> None:
    verdict = compute_guardrail_harm_verdict(
        conversions=2,
        users=200,
        operator="gt",
        threshold=0.005,
        alpha=0.05,
    )
    assert verdict.status == "warning"
    assert 2 / 200 > 0.005
    assert verdict.bound <= 0.005


def test_rate_below_threshold_is_ok() -> None:
    verdict = compute_guardrail_harm_verdict(
        conversions=1,
        users=2000,
        operator="gt",
        threshold=0.005,
        alpha=0.05,
    )
    assert verdict.status == "ok"


def test_zero_conversions_have_a_defined_upper_bound() -> None:
    verdict = compute_guardrail_harm_verdict(
        conversions=0,
        users=50,
        operator="lt",
        threshold=0.3,
        alpha=0.05,
    )
    assert math.isfinite(verdict.bound)
    assert verdict.bound < 0.3
    assert verdict.status == "breached"


def test_wilson_bounds_match_independent_reference() -> None:
    for conversions, users, alpha in _WILSON_REFERENCE_CASES:
        independent_lower, independent_upper = _independent_wilson_interval(
            conversions, users, 2.0 * alpha
        )
        lower = compute_guardrail_harm_verdict(
            conversions, users, "gt", 0.0, alpha
        ).bound
        upper = compute_guardrail_harm_verdict(
            conversions, users, "lt", 1.0, alpha
        ).bound
        assert lower == pytest.approx(independent_lower, abs=1e-12)
        assert upper == pytest.approx(independent_upper, abs=1e-12)


def test_published_verdict_recomputes_from_bundle_values(tmp_path: Path) -> None:
    protocol = _two_guardrail_protocol()
    source = _write_guardrail_source(tmp_path / "aggregate.csv")
    store = MemoryEvidenceRunStore()
    run = _run(protocol, source, store)
    destination = tmp_path / "guardrails.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=destination)
    report = verify_bundle(destination)
    assert report["valid"] is True

    with zipfile.ZipFile(destination) as archive:
        estimates = [
            load_ijson_object(archive.read(name))
            for name in archive.namelist()
            if name.startswith("estimates/") and name.endswith(".json")
        ]
    guardrail_estimates = [
        document
        for document in estimates
        if "trialmark.guardrail" in document.get("extensions", {})
    ]
    assert len(estimates) == 3
    assert len(guardrail_estimates) == 2
    for document in guardrail_estimates:
        recorded = document["extensions"]["trialmark.guardrail"]
        bound, status = _independent_verdict(
            conversions=int(recorded["conversions"]),
            users=int(recorded["users"]),
            operator=recorded["operator"],
            threshold=float(recorded["threshold"]),
            alpha=float(recorded["alpha"]),
        )
        assert recorded["bound"] == pytest.approx(bound, abs=1e-12)
        assert recorded["status"] == status
        assert set(recorded) == {
            "code",
            "operator",
            "threshold",
            "alpha",
            "conversions",
            "users",
            "bound",
            "status",
        }
