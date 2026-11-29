"""Additive verification of achieved binary-method applicability."""
from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.backend.app.evidence.abx.replay import _inputs, _Invalid, _Unavailable
from app.backend.app.evidence.applicability import (
    ApplicabilityEvidence,
    achieved_applicability,
)

_EXTENSION = "trialmark.stats-kernel"
_POINTER = f"/extensions/{_EXTENSION}/applicability"


def _finding(path: str, code: str, message: str) -> dict[str, str]:
    return {"path": path, "code": code, "message": message, "json_pointer": _POINTER}


def _check_estimate(estimate: dict[str, Any], path: str, has_method: bool) -> tuple[dict[str, Any], list[dict[str, str]]]:
    record: dict[str, Any] = {"path": path, "status": "not_applicable", "reason": None,
                              "count_source": None, "recomputed": None}
    runner = estimate["lineage"]["runner"]
    extension = estimate.get("extensions", {}).get(_EXTENSION)
    if not has_method:
        record["reason"] = "method_profile_missing"
    elif (estimate["effect_measure"] != "risk_difference"
          or runner.get("analyzer_version") != "binary_pooled_z_newcombe_v1"
          or runner.get("policy_version") != "fixed_horizon_two_sided_v1"):
        record["reason"] = "unsupported_method"
    elif not isinstance(extension, dict):
        record["reason"] = "kernel_extension_missing"
    elif extension.get("adapter_version") != "0.1.0" or extension.get("materializer_version") != "0.1.0":
        record["reason"] = "unsupported_extension_version"
    if record["reason"]:
        return record, []
    assert isinstance(extension, dict)
    try:
        (control, treatment), source = _inputs(estimate, extension)
    except _Unavailable as error:
        record["reason"] = str(error)
        return record, []
    except _Invalid as error:
        record.update(status="fail", reason=str(error))
        return record, [_finding(path, "APPLICABILITY_INPUT_INVALID", str(error))]
    expected = achieved_applicability(control["users"], treatment["users"],
                                     control["conversions"], treatment["conversions"])
    record.update(count_source=source, recomputed=expected.model_dump(mode="json"))
    findings = []
    if expected.status == "outside_range":
        findings.append(_finding(path, "APPLICABILITY_OUTSIDE_RANGE", "Achieved sample is outside the declared method floors."))
    if "applicability" in extension:
        try:
            supplied = ApplicabilityEvidence.model_validate(extension["applicability"])
            if supplied != expected:
                findings.append(_finding(path, "APPLICABILITY_EVIDENCE_MISMATCH", "Stored applicability does not follow from bound counts."))
        except ValidationError:
            findings.append(_finding(path, "APPLICABILITY_EVIDENCE_INVALID", "Stored applicability does not satisfy the version 1 contract."))
    record.update(status="fail" if findings else "pass", reason="applicability_failed" if findings else None)
    return record, findings


def check_method_applicability(role_documents: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]]) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "not_applicable", "reason": "no_analysis", "findings": [], "estimates": []}
    if role_documents["run"][0][1]["kind"] != "analysis":
        return result
    for entry, estimate in role_documents.get("estimate", []):
        record, findings = _check_estimate(estimate, entry["path"], bool(role_documents.get("method")))
        result["estimates"].append(record)
        result["findings"].extend(findings)
    statuses = {record["status"] for record in result["estimates"]}
    if "fail" in statuses:
        result.update(status="fail", reason="estimate_applicability_failed")
    elif statuses == {"pass"}:
        result.update(status="pass", reason=None)
    else:
        result["reason"] = "estimates_not_checkable" if statuses else "no_estimates"
    return result
