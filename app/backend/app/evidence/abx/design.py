"""Additive design checks for the closed ABX 0.1 method contract.

Keep this module free of numerical and data-source dependencies: the offline
verifier and protocol preflight must use the same declarations.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

DesignFindingCode = Literal[
    "DESIGN_STOPPING_UNSUPPORTED",
    "DESIGN_LOOK_COUNT_UNSUPPORTED",
    "DESIGN_MULTIPLICITY_UNSUPPORTED",
    "DESIGN_VARIANCE_REDUCTION_UNSUPPORTED",
]


class DesignFinding(TypedDict):
    code: DesignFindingCode
    json_pointer: str
    message: str


def design_findings(protocol: dict[str, Any]) -> list[DesignFinding]:
    """Compare a schema-valid declaration with the only admitted 0.1 design."""
    analysis = protocol["analysis"]
    stopping = analysis["stopping"]
    findings: list[DesignFinding] = []
    if stopping["mode"] != "fixed_horizon":
        findings.append({
            "code": "DESIGN_STOPPING_UNSUPPORTED",
            "json_pointer": "/analysis/stopping/mode",
            "message": "The binary kernel supports fixed_horizon stopping only.",
        })
    elif stopping["look_count"] != 1:
        findings.append({
            "code": "DESIGN_LOOK_COUNT_UNSUPPORTED",
            "json_pointer": "/analysis/stopping/look_count",
            "message": "The fixed-horizon binary kernel supports exactly one look.",
        })
    if analysis["multiplicity"]["method"] != "none":
        findings.append({
            "code": "DESIGN_MULTIPLICITY_UNSUPPORTED",
            "json_pointer": "/analysis/multiplicity/method",
            "message": "The binary kernel does not implement multiplicity adjustment.",
        })
    if analysis["variance_reduction"]["method"] != "none":
        findings.append({
            "code": "DESIGN_VARIANCE_REDUCTION_UNSUPPORTED",
            "json_pointer": "/analysis/variance_reduction/method",
            "message": "The binary kernel does not implement variance reduction.",
        })
    return sorted(findings, key=lambda finding: (finding["json_pointer"], finding["code"]))


def check_design_conformance(
    role_documents: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]],
) -> dict[str, Any]:
    """Evaluate only after all base checks, including the closed method schema."""
    run = role_documents["run"][0][1]
    if run["kind"] != "analysis":
        return {"status": "not_applicable", "reason": "no_analysis", "findings": []}
    if not role_documents.get("method"):
        return {"status": "not_applicable", "reason": "method_profile_missing", "findings": []}
    findings = design_findings(role_documents["protocol"][0][1])
    return {
        "status": "fail" if findings else "pass",
        "reason": "unsupported_design" if findings else None,
        "findings": findings,
    }


def apply_design_policy(result: dict[str, Any], *, required: bool, require_replay: bool = False) -> bool:
    """Return CLI acceptance without changing the existing verification verdict."""
    accepted = bool(result["valid"])
    checks = (["design_conformance"] if required else []) + (["statistical_replay"] if require_replay else [])
    if checks:
        accepted = accepted and all(result["additional_checks"][check]["status"] == "pass" for check in checks)
        result["additional_policy"] = {
            "required_checks": checks,
            "status": "pass" if accepted else "fail",
        }
    return accepted
