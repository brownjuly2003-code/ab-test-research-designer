"""Additional ABX 0.1 replay; archive tolerances are never trusted."""
from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any, cast

from app.backend.app.evidence._common import canonical_digest
from app.backend.app.stats.binary import (
    binomial_proportion_difference,
    newcombe_difference_interval,
    standard_normal_sf,
)

_EXTENSION = "trialmark.stats-kernel"
_MAX_COUNT = 9_007_199_254_740_991
_MAX_CANDIDATES = 4096
# Trusted binary_pooled_z_newcombe_v1 rounding, pinned by the local method schema.
_NUMBER_TOLERANCE = 1e-6
_RATE_TOLERANCE = 0.5e-6 + 1e-12


class _Unavailable(ValueError):
    pass


class _Invalid(ValueError):
    def __init__(self, reason: str, code: str = "REPLAY_INPUT_INVALID") -> None:
        super().__init__(reason)
        self.code = code


def _count(value: Any, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= _MAX_COUNT:
        raise _Invalid("invalid_counts")
    return value


def _rate(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise _Invalid("invalid_arm_rates")
    return float(value)


def _digest(role: str, arm: dict[str, Any]) -> str:
    return canonical_digest({"role": role, **arm})


def _recover(role: str, identifier: str, users: int, rate: float, digest: str) -> dict[str, Any]:
    # Decimal bounds avoid losing candidate integers near the safe-integer limit.
    center = Decimal(str(rate))
    radius = Decimal(str(_RATE_TOLERANCE))
    start = max(0, int(((center - radius) * users).to_integral_value(rounding=ROUND_CEILING)))
    end = min(users, int(((center + radius) * users).to_integral_value(rounding=ROUND_FLOOR)))
    if end - start + 1 > _MAX_CANDIDATES:
        raise _Unavailable("count_recovery_limit")
    matches = []
    for conversions in range(start, end + 1):
        arm = {"intervention_id": identifier, "users": users, "conversions": conversions}
        if _digest(role, arm) == digest:
            matches.append(arm)
    if len(matches) != 1:
        raise _Unavailable("aggregate_counts_not_unique")
    return matches[0]


def _inputs(estimate: dict[str, Any], extension: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    contrast = estimate["contrast"]
    if contrast["baseline_intervention_id"] == contrast["comparison_intervention_id"]:
        raise _Invalid("contrast_arms_not_distinct")
    exact = "input_aggregates" in extension
    digests = extension.get("input_aggregate_digests")
    if not isinstance(digests, list) or len(digests) != 2 or not all(isinstance(d, str) for d in digests):
        if exact:
            raise _Invalid("aggregate_digests_missing")
        raise _Unavailable("aggregate_digests_missing")
    aggregates = extension.get("input_aggregates")
    if exact and (not isinstance(aggregates, dict) or set(aggregates) != {"control", "treatment"}):
        raise _Invalid("invalid_counts")
    rates = extension.get("arm_rates")
    if not isinstance(rates, dict):
        if exact:
            raise _Invalid("invalid_arm_rates")
        raise _Unavailable("arm_rates_missing")
    groups = estimate["sample_size"]["groups"]
    arms = []
    for index, (role, contrast) in enumerate((("control", "baseline"), ("treatment", "comparison"))):
        identifier = estimate["contrast"][f"{contrast}_intervention_id"]
        users = _count(groups.get(identifier), 2)
        rate_record = rates.get(contrast)
        if not isinstance(rate_record, dict) or rate_record.get("intervention_id") != identifier:
            raise _Invalid("invalid_arm_rates")
        rate = _rate(rate_record.get("rate"))
        if exact:
            arm = cast(dict[str, Any], aggregates)[role]
            if not isinstance(arm, dict) or set(arm) != {"intervention_id", "conversions", "users"}:
                raise _Invalid("invalid_counts")
            if arm["intervention_id"] != identifier or _count(arm["users"], 2) != users or _count(arm["conversions"]) > users:
                raise _Invalid("counts_do_not_match_sample")
            if _digest(role, arm) != digests[index]:
                raise _Invalid("aggregate_digest_mismatch", "REPLAY_AGGREGATE_MISMATCH")
            if not math.isclose(arm["conversions"] / users, rate, rel_tol=0, abs_tol=_RATE_TOLERANCE):
                raise _Invalid("counts_do_not_match_rates")
        else:
            arm = _recover(role, identifier, users, rate, digests[index])
        arms.append(arm)
    if set(groups) != {a["intervention_id"] for a in arms} or estimate["sample_size"]["total"] != sum(a["users"] for a in arms):
        raise _Invalid("counts_do_not_match_sample")
    return arms, "exact" if exact else "recovered"


def _numbers(arms: list[dict[str, Any]], alpha: float) -> dict[str, float]:
    control, treatment = arms
    nc, nt = control["users"], treatment["users"]
    xc, xt = control["conversions"], treatment["conversions"]
    effect = binomial_proportion_difference(xt, nt, xc, nc)
    events, total = xc + xt, nc + nt
    error = math.sqrt(events * (total - events) / (total * nc * nt))
    p_value = 1.0 if error == 0 else min(1.0, 2 * standard_normal_sf(abs(effect / error)))
    lower, upper = newcombe_difference_interval(xt, nt, xc, nc, alpha)
    return {"/point_estimate": effect, "/uncertainty/lower": lower,
            "/uncertainty/upper": upper, "/uncertainty/p_value": p_value,
            "/uncertainty/level": 1 - alpha}


def _replay_estimate(estimate: dict[str, Any], path: str, alpha: float) -> tuple[dict[str, Any], list[dict[str, str]]]:
    record: dict[str, Any] = {"path": path, "status": "not_applicable", "reason": None, "count_source": None}
    runner = estimate["lineage"]["runner"]
    if not 0.001 <= alpha <= 0.1:
        record["reason"] = "unsupported_alpha"
        return record, []
    if (estimate["effect_measure"] != "risk_difference"
            or runner.get("analyzer_version") != "binary_pooled_z_newcombe_v1"
            or runner.get("policy_version") != "fixed_horizon_two_sided_v1"):
        record["reason"] = "unsupported_method"
        return record, []
    if estimate["uncertainty"]["kind"] != "confidence_interval":
        record["reason"] = "unsupported_uncertainty"
        return record, []
    if "p_value" not in estimate["uncertainty"]:
        record["reason"] = "statistics_missing"
        return record, []
    extension = estimate.get("extensions", {}).get(_EXTENSION)
    if not isinstance(extension, dict):
        record["reason"] = "kernel_extension_missing"
        return record, []
    if extension.get("adapter_version") != "0.1.0" or extension.get("materializer_version") != "0.1.0":
        record["reason"] = "unsupported_extension_version"
        return record, []
    try:
        arms, source = _inputs(estimate, extension)
    except _Unavailable as error:
        record["reason"] = str(error)
        return record, []
    except _Invalid as error:
        record.update(status="fail", reason=str(error))
        return record, [{"code": error.code, "path": path,
                         "json_pointer": "/extensions/trialmark.stats-kernel", "message": str(error)}]
    record["count_source"] = source
    findings = []
    for pointer, expected in _numbers(arms, alpha).items():
        value: Any = estimate
        for key in pointer.strip("/").split("/"):
            value = value[key]
        tolerance = 1e-4 if pointer.endswith("/level") else _NUMBER_TOLERANCE
        if not math.isclose(float(value), expected, rel_tol=0.0, abs_tol=tolerance):
            findings.append({"code": "REPLAY_NUMERIC_MISMATCH", "path": path,
                             "json_pointer": pointer, "message": "Value does not follow from the bound aggregates."})
    record.update(status="fail" if findings else "pass", reason="numeric_mismatch" if findings else None)
    return record, findings


def check_statistical_replay(role_documents: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]]) -> dict[str, Any]:
    """Replay all estimates after the base verifier accepts their structure."""
    result: dict[str, Any] = {"status": "not_applicable", "reason": "no_analysis", "findings": [], "estimates": []}
    if role_documents["run"][0][1]["kind"] != "analysis":
        return result
    alpha = float(role_documents["protocol"][0][1]["analysis"]["alpha"])
    for entry, estimate in role_documents.get("estimate", []):
        record, findings = _replay_estimate(estimate, entry["path"], alpha)
        result["estimates"].append(record)
        result["findings"].extend(findings)
    statuses = {record["status"] for record in result["estimates"]}
    if "fail" in statuses:
        result.update(status="fail", reason="estimate_replay_failed")
    elif statuses == {"pass"}:
        result.update(status="pass", reason=None)
    else:
        result["reason"] = "estimates_not_replayable" if statuses else "no_estimates"
    return result
