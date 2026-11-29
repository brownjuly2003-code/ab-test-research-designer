"""Declared binary-method floors for planned and achieved samples."""
from __future__ import annotations

from fractions import Fraction
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_PLAN_EXTENSION = "trialmark.applicability"
_MAX_COUNT = 9_007_199_254_740_991
_Size = Annotated[int, Field(strict=True, ge=1, le=_MAX_COUNT)]
ApplicabilityFindingCode = Literal[
    "APPLICABILITY_PLAN_INVALID", "APPLICABILITY_N_BELOW_MIN",
    "APPLICABILITY_EXPECTED_COUNT_BELOW_MIN",
]


class ApplicabilityFinding(TypedDict):
    code: ApplicabilityFindingCode
    json_pointer: str
    message: str


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True,
                              allow_inf_nan=False, hide_input_in_errors=True)


class _PlannedMetric(_FrozenModel):
    control_users: _Size
    treatment_users: _Size
    baseline_rate: float = Field(strict=True, ge=0.0, le=1.0)


class _PlannedApplicability(_FrozenModel):
    version: Literal["1"]
    metrics: dict[str, _PlannedMetric]


class ExpectedCounts(_FrozenModel):
    successes: float = Field(ge=0.0)
    failures: float = Field(ge=0.0)


class ApplicabilityEvidence(_FrozenModel):
    version: Literal["1"] = "1"
    basis: Literal["achieved_pooled_null"] = "achieved_pooled_null"
    min_n_per_arm: Literal[30] = 30
    min_expected_count: Literal[5] = 5
    control_users: _Size
    treatment_users: _Size
    pooled_users: int = Field(ge=2, le=2 * _MAX_COUNT)
    pooled_conversions: int = Field(ge=0, le=2 * _MAX_COUNT)
    control_expected: ExpectedCounts
    treatment_expected: ExpectedCounts
    n_floor_met: bool
    expected_count_floor_met: bool
    status: Literal["within_range", "outside_range"]


def achieved_applicability(nc: int, nt: int, xc: int, xt: int) -> ApplicabilityEvidence:
    """Use exact integer comparisons for pooled-null expected cells."""
    if any(type(n) is not int or not 1 <= n <= _MAX_COUNT for n in (nc, nt)):
        raise ValueError("invalid applicability sample sizes")
    if any(type(x) is not int or not 0 <= x <= n for x, n in ((xc, nc), (xt, nt))):
        raise ValueError("invalid applicability conversion counts")
    total, events = nc + nt, xc + xt
    n_met = min(nc, nt) >= 30
    e_met = all(n * count >= 5 * total for n in (nc, nt) for count in (events, total - events))
    return ApplicabilityEvidence(
        control_users=nc, treatment_users=nt, pooled_users=total, pooled_conversions=events,
        control_expected=ExpectedCounts(successes=nc * events / total, failures=nc * (total - events) / total),
        treatment_expected=ExpectedCounts(successes=nt * events / total, failures=nt * (total - events) / total),
        n_floor_met=n_met, expected_count_floor_met=e_met,
        status="within_range" if n_met and e_met else "outside_range",
    )


def planned_applicability_findings(protocol: dict[str, Any]) -> list[ApplicabilityFinding]:
    extensions = protocol.get("extensions", {})
    if _PLAN_EXTENSION not in extensions:
        return []
    pointer = f"/extensions/{_PLAN_EXTENSION}"
    known = {metric["metric_id"] for group in protocol["metrics"].values() for metric in group}
    try:
        plan = _PlannedApplicability.model_validate(extensions[_PLAN_EXTENSION])
        if plan.metrics.keys() - known:
            raise ValueError("undeclared metric")
    except (ValidationError, ValueError):
        return [{"code": "APPLICABILITY_PLAN_INVALID", "json_pointer": pointer,
                 "message": "Applicability planning inputs must be version 1, complete and refer to declared metrics."}]
    findings: list[ApplicabilityFinding] = []
    for identifier, metric in sorted(plan.metrics.items()):
        metric_pointer = f"{pointer}/metrics/{identifier.replace('~', '~0').replace('/', '~1')}"
        if min(metric.control_users, metric.treatment_users) < 30:
            findings.append({"code": "APPLICABILITY_N_BELOW_MIN", "json_pointer": metric_pointer,
                             "message": "Planned sample size must be at least 30 users in each arm."})
        p = Fraction(str(metric.baseline_rate))
        if any(n * rate < 5 for n in (metric.control_users, metric.treatment_users) for rate in (p, 1 - p)):
            findings.append({"code": "APPLICABILITY_EXPECTED_COUNT_BELOW_MIN", "json_pointer": metric_pointer,
                             "message": "Planned null expected successes and failures must each be at least 5 in each arm."})
    return findings
