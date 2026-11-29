"""Expected verification objects, inventoried separately from the check walks."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.backend.app.evidence.abx._core import (
    VERDICT_DIMENSIONS,
    _load_json_bytes,
    _schema_errors,
)
from app.backend.app.evidence.decision_statement import DECISION_STATEMENT_SCHEMA_ID

_EMPTY_REASONS = {
    **dict.fromkeys(VERDICT_DIMENSIONS, "no_matching_objects"),
    "signature": "no_decision_statements",
    "statistical_validity": "no_protocols",
    "design_conformance": "no_protocols",
    "statistical_replay": "no_estimates",
    "method_applicability": "no_estimates",
}
_REFERENCE_ROLES = frozenset({"protocol", "run", "source", "metric", "query", "method",
                              "amendments", "estimate", "finding", "decision"})
_LINEAGE_ROLES = _REFERENCE_ROLES - {"source", "amendments"}


def empty_coverage() -> dict[str, Any]:
    coverage = {dimension: {"checked": 0, "in_scope": 0, "gaps": [],
                           "empty_reason": "manifest_unavailable", "scope_status": "unavailable"}
                for dimension in _EMPTY_REASONS}
    for dimension in ("integrity", "schema_conformance", "privacy_policy"):
        _expect({"coverage": coverage}, dimension, "manifest.json", "manifest_unavailable")
    return coverage


def _expect(result: dict[str, Any], dimension: str, path: str, reason: str = "not_checked") -> None:
    row = result["coverage"][dimension]
    if any(gap["path"] == path for gap in row["gaps"]):
        return
    row["gaps"].append({"path": path, "reason": reason})
    row["in_scope"] += 1
    row["empty_reason"] = None


def record_checked(result: dict[str, Any], dimension: str, path: str) -> None:
    """Credit only an inventoried object, once, at the site of its actual check."""
    row = result.get("coverage", {}).get(dimension)
    if row is None:
        return
    for index, gap in enumerate(row["gaps"]):
        if gap["path"] == path:
            row["gaps"].pop(index)
            row["checked"] += 1
            return


def record_gap(result: dict[str, Any], dimension: str, path: str, reason: str) -> None:
    for gap in result.get("coverage", {}).get(dimension, {}).get("gaps", []):
        if gap["path"] == path:
            gap["reason"] = reason


def initialize_coverage(
    result: dict[str, Any], manifest: dict[str, Any], read: Callable[[str], bytes],
) -> None:
    """Use the validated manifest and independent bounded protocol reads.

    The reader returns b'' for an unavailable member. No execution result or
    collected role_documents map determines this inventory.
    """
    for dimension, row in result["coverage"].items():
        row.update(scope_status="complete",
                   empty_reason=None if row["in_scope"] else _EMPTY_REASONS[dimension])
    for dimension in ("integrity", "schema_conformance", "privacy_policy"):
        record_gap(result, dimension, "manifest.json", "not_checked")
    for entry in manifest["entries"]:
        path, role = entry["path"], entry["role"]
        for dimension in ("integrity", "schema_conformance", "privacy_policy"):
            if path != "manifest.json":
                _expect(result, dimension, path)
        if role in _REFERENCE_ROLES:
            _expect(result, "reference_integrity", path)
        if role in _LINEAGE_ROLES:
            _expect(result, "lineage", path)
        if role == "decision" and entry["schema_id"] == DECISION_STATEMENT_SCHEMA_ID:
            _expect(result, "signature", path, "trust_policy_not_supplied")
        if role == "estimate":
            _expect(result, "statistical_replay", path, "base_verification_failed")
            _expect(result, "method_applicability", path, "base_verification_failed")
        if role == "protocol":
            _expect(result, "design_conformance", path, "base_verification_failed")
            _expect(result, "statistical_validity", path, "not_asserted")
            _inventory_protocol(result, entry, read(path))
    for row in result["coverage"].values():
        row["gaps"].sort(key=lambda gap: gap["path"])


def _inventory_protocol(result: dict[str, Any], entry: dict[str, Any], payload: bytes) -> None:
    path = entry["path"]
    try:
        protocol = _load_json_bytes(payload, path)
        if _schema_errors(protocol, entry["schema_id"]):
            raise ValueError("invalid protocol")
    except ValueError:
        for dimension in ("reference_integrity", "lineage"):
            result["coverage"][dimension]["scope_status"] = "unavailable"
            record_gap(result, dimension, path, "protocol_scope_unavailable")
        return
    for group in ("primary", "secondary", "guardrails"):
        for index, _ in enumerate(protocol["metrics"][group]):
            reference_path = f"{path}/metrics/{group}/{index}"
            for dimension in ("reference_integrity", "lineage"):
                _expect(result, dimension, reference_path)


def record_additional_coverage(result: dict[str, Any], protocol_paths: list[str]) -> None:
    for dimension in ("design_conformance", "statistical_replay", "method_applicability"):
        for gap in result["coverage"][dimension]["gaps"]:
            gap["reason"] = "not_checked"
    design = result["additional_checks"]["design_conformance"]
    for path in protocol_paths:
        if design["status"] in {"pass", "fail"}:
            record_checked(result, "design_conformance", path)
        else:
            record_gap(result, "design_conformance", path, design["reason"])
    for dimension in ("statistical_replay", "method_applicability"):
        for record in result["additional_checks"][dimension]["estimates"]:
            if record["status"] in {"pass", "fail"}:
                record_checked(result, dimension, record["path"])
            else:
                record_gap(result, dimension, record["path"], record["reason"])
