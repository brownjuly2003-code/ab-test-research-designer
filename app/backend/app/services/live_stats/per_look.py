"""Read-local legacy OBF and fixed-horizon policy from the R2-02 holdout."""
from __future__ import annotations

from typing import Any

from app.backend.app.constants import DECISION_FIXED_HORIZON_READ_FRACTION

DOMAIN = "per-look-floor-v1"
REPORT_SHA256 = "a46da9042e3c410406cb82ea7cdf6a5c20746aeed5e21cc782a3d875fc1fa0e0"

# Each subject has its own confirmed entries, in balanced / unequal order.
CONFIRMED_FLOORS = {
    "obf": {
        "binary_rare": (1000, 500),
        "binary_common": (200, 50),
        "symmetric": (100, 100),
        "heavy_tail": (200, 2000),
        "ratio": (200, 200),
    },
    "fixed_horizon": {
        "binary_rare": (1000, 500),
        "binary_common": (200, 50),
        "symmetric": (100, 100),
        "heavy_tail": (200, 2000),
        "ratio": (200, 200),
    },
}


def _classify_outcome(metric: str | None, baseline: float | None) -> tuple[str | None, str]:
    if metric == "binary":
        if baseline is None:
            return "binary_unknown", "conservative_binary_default"
        return {0.01: "binary_rare", 0.10: "binary_common"}.get(baseline), "design_baseline"
    if metric == "continuous":
        # Legacy designs do not store an independently verified distribution class.
        return "heavy_tail", "conservative_continuous_default"
    if metric == "ratio":
        return "ratio", "design_metric"
    return None, "unavailable"


def _required_floor(subject: str, outcome: str | None, band: str | None) -> int | None:
    if band is None or outcome is None:
        return None
    column = 0 if band == "balanced" else 1
    classes = CONFIRMED_FLOORS[subject]
    required = ("binary_rare", "binary_common") if outcome == "binary_unknown" else (outcome,)
    if any(key not in classes for key in required):
        return None
    return max(classes[key][column] for key in required)


def _events(n: float, successes: float) -> dict[str, float]:
    return {"successes": successes, "failures": n - successes}


def per_look_applicability(
    project: dict[str, Any], sequential: dict[str, Any], comparison: dict[str, Any],
    shares: list[float], *, counts_available: bool,
) -> dict[str, Any]:
    setup, metrics = project.get("setup", {}), project.get("metrics", {})
    looks = sequential["n_looks"]
    subject = "fixed_horizon" if looks == 1 else "obf"
    metric, baseline = metrics.get("metric_type"), metrics.get("baseline_value")
    outcome, provenance = _classify_outcome(metric, baseline)
    pair = shares if len(shares) == setup.get("variants_count") == 2 else None
    smaller = min(pair) if pair else None
    band = None
    if smaller == 0.5:
        band = "balanced"
    elif smaller is not None and 0.2 <= smaller < 0.5:
        band = "unequal"
    floor = _required_floor(subject, outcome, band)
    arms = [comparison["control"], comparison["treatment"]]
    counts = [arm["exposed_users"] for arm in arms] if counts_available else None
    actual = expected = required_events = None
    if metric == "binary" and counts is not None:
        actual = [_events(arm["exposed_users"], arm["converted_users"]) for arm in arms]
        if baseline is not None:
            expected = [_events(n, n * baseline) for n in counts]
    if outcome == "binary_rare" and floor is not None:
        required_events = _events(floor, floor * 0.01)

    issues = []
    if setup.get("variants_count", 2) != 2:
        issues.append("arm_count")
    if smaller is not None and smaller < 0.2:
        issues.append("allocation")
    if metric not in (None, "binary", "continuous", "ratio"):
        issues.append("metric_type")
    if (metric == "binary" and baseline is not None and outcome is None) or (
        metric == "ratio" and baseline not in (None, 0.10)
    ):
        issues.append("baseline")
    if metrics.get("alpha", 0.05) != 0.05:
        issues.append("alpha")
    if setup.get("randomization_unit") not in (None, "user"):
        issues.append("randomization_unit")
    if looks not in (1, 5, 20):
        issues.append("look_count")

    planned_per_arm = sequential.get("planned_sample_size_per_variant")
    fraction = sequential.get("information_fraction")
    planned_total = None
    if subject == "fixed_horizon":
        if planned_per_arm and pair:
            planned_total = 2 * planned_per_arm
        if fraction is not None and fraction < DECISION_FIXED_HORIZON_READ_FRACTION:
            issues.append("early_fixed_horizon")
    elif sequential.get("current_boundary_z") is not None:
        planned_total = sequential["total_exposed"]  # exact scheduled cumulative look
    elif sequential.get("status") == "active":
        issues.append("between_looks")

    reasons = []
    user_shortfall = counts is not None and floor is not None and min(counts) < floor
    event_shortfall = expected is not None and required_events is not None and any(
        events[key] < limit for events in expected for key, limit in required_events.items()
    )
    if provenance.startswith("conservative_"):
        reasons.append("OUTCOME_CLASS_UNVERIFIED")
    # Legacy fixed-horizon decisions use the planned-read rule when sizing is
    # unavailable. An OBF read, however, must have an actual scheduled boundary.
    if issues:
        status, action = "unsupported", "warn"
        reasons.append("PER_LOOK_DOMAIN_UNSUPPORTED")
    elif counts is None or floor is None or (subject == "obf" and planned_total is None):
        status, action = "unverified", "warn"
        reasons.append("PER_LOOK_FLOOR_UNCONFIRMED")
    elif user_shortfall or event_shortfall:
        status, action = "below_floor", "block"
        if user_shortfall:
            reasons.append("PER_LOOK_N_BELOW_FLOOR")
        if event_shortfall:
            reasons.append("PER_LOOK_EXPECTED_EVENTS_BELOW_FLOOR")
    elif reasons:
        status, action = "unverified", "warn"
    else:
        status, action = "within_range", "allow"

    return {
        "subject": subject,
        "status": status,
        "action": action,
        "reason_codes": reasons,
        "domain": DOMAIN,
        "report_sha256": REPORT_SHA256,
        "domain_issues": issues,
        "outcome_class": outcome,
        "class_provenance": provenance,
        "baseline": baseline,
        "baseline_source": "design" if baseline is not None else "unavailable",
        "band": band,
        "allocation_band_assumption": band == "unequal" and smaller != 0.2,
        "planned_shares": pair,
        "planned_counts": [share * planned_total for share in pair] if pair and planned_total else None,
        "achieved_counts": counts,
        "required_floor": floor,
        "required_events_per_arm": required_events,
        "expected_events": expected,
        "actual_events": actual,
    }
