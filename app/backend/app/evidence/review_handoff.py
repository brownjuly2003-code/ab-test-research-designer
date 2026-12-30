"""Export and verify an offline review of the modelled binary examples."""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import shutil
import sys
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from app.backend.app.evidence.abx import (
    ABX_VERSION,
    canonical_json_bytes,
    load_abx_document,
    verify_bundle,
)
from app.backend.app.evidence.abx.replay import _inputs
from app.backend.app.evidence.decision_statement import parse_decision_artifact
from app.backend.app.evidence.modelled import MODELLED_REVISIONS
from app.backend.app.evidence.review_zip import review_files
from app.backend.app.evidence.stats_kernel_abx import (
    GUARDRAIL_ABX_EXTENSION,
    STATS_KERNEL_ABX_EXTENSION,
    compute_guardrail_harm_verdict,
)

_ANALYSIS = "analysis.tmk"
_DECISION = "decision.tmk"
_REPORT = "review.md"
_COMMAND = "python -m app.backend.app.evidence.review_handoff"
_AGGREGATE_EXTENSION = "trialmark.aggregate-binary"
_INPUT_ROLES = {"method", "metric", "protocol", "query", "source"}


@dataclass(frozen=True)
class ReviewGuardrail:
    name: str
    status: str
    rate: str
    limit: str


@dataclass(frozen=True)
class VerifiedReview:
    """Facts from the linked bundles, independent of the supplied Markdown."""

    analysis_bundle_id: str
    decision_bundle_id: str
    human_verdict: str
    rationale: str
    declared_reviewer: str
    signature_present: bool
    estimate_count: int
    effect: str
    guardrails: list[ReviewGuardrail]


@contextmanager
def _snapshot_bundles(analysis: Path, decision: Path) -> Iterator[Path]:
    # Verify, read and export the same bytes even if an input path is replaced.
    with TemporaryDirectory() as directory:
        snapshot = Path(directory)
        for source, name in ((analysis, _ANALYSIS), (decision, _DECISION)):
            try:
                shutil.copyfile(source, snapshot / name)
            except OSError as error:
                raise ValueError(f"{name} is missing or unreadable") from error
        yield snapshot


def _verified_documents(
    path: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, list[dict[str, Any]]]]:
    result = verify_bundle(path)
    if not result["valid"] or result["abx_version"] != ABX_VERSION:
        codes = ", ".join(sorted({error["code"] for error in result["errors"]}))
        raise ValueError(f"{path.name} failed ABX verification ({codes})")
    for check in ("design_conformance", "statistical_replay"):
        verdict = result["additional_checks"][check]
        if verdict["status"] != "pass":
            raise ValueError(f"{path.name} failed {check} ({verdict['reason']})")

    documents: dict[str, list[dict[str, Any]]] = {}
    with zipfile.ZipFile(path) as archive:
        manifest = load_abx_document(archive.read("manifest.json"), label="manifest.json")
        for entry in manifest["entries"]:
            role = entry["role"]
            member = entry["path"]
            if role in {"run", "protocol", "metric", "source", "estimate", "decision"}:
                document = load_abx_document(archive.read(member), label=member)
                if role == "decision":
                    document, _, _ = parse_decision_artifact(document, schema_id=entry["schema_id"])
                documents.setdefault(role, []).append(document)
    return result, manifest, documents


def _metric_key(reference: dict[str, Any]) -> tuple[str, str]:
    return reference["metric_id"], reference["metric_version"]


def _percent(value: float, *, signed: bool = False) -> str:
    scaled = 100 * value
    if 0 < abs(scaled) < 0.01:
        precision = 1 - math.floor(math.log10(abs(scaled)))
        number = f"{scaled:.{precision}f}".rstrip("0")
    else:
        number = f"{scaled:.2f}".rstrip("0").rstrip(".")
    if number == "-0":
        return "0"
    if number.startswith("-"):
        return "−" + number[1:]
    return f"+{number}" if signed and number != "0" else number


def _inline_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]])", r"\\\1", escape(value))


def _replayed_arms(estimate: dict[str, Any]) -> list[dict[str, Any]]:
    arms, _ = _inputs(estimate, estimate["extensions"][STATS_KERNEL_ABX_EXTENSION])
    return arms


def _review_guardrail(
    name: str, estimate: dict[str, Any], rule: dict[str, Any], alpha: float
) -> tuple[ReviewGuardrail, str]:
    _, treatment = _replayed_arms(estimate)
    conversions, users = treatment["conversions"], treatment["users"]
    operator, threshold = rule["operator"], rule["threshold"]
    harm = compute_guardrail_harm_verdict(conversions, users, operator, threshold, alpha)
    expected = {
        "alpha": alpha,
        "code": rule["code"],
        "conversions": conversions,
        "operator": operator,
        "status": harm.status,
        "threshold": threshold,
        "users": users,
    }
    recorded = estimate["extensions"].get(GUARDRAIL_ABX_EXTENSION)
    if not isinstance(recorded, dict):
        raise ValueError(f"Missing guardrail result for {rule['code']}")
    bound = recorded.get("bound")
    if (
        canonical_json_bytes({key: value for key, value in recorded.items() if key != "bound"})
        != canonical_json_bytes(expected)
        or not isinstance(bound, (int, float))
        or isinstance(bound, bool)
        or not math.isclose(bound, harm.bound, rel_tol=0, abs_tol=1e-12)
    ):
        raise ValueError(f"Guardrail result for {rule['code']} does not match the frozen rule and counts")

    signs = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}
    guardrail = ReviewGuardrail(
        name=name, status=harm.status, rate=f"{_percent(conversions / users)}%", limit=f"{_percent(threshold)}%",
    )
    return guardrail, (
        f"- {_inline_text(name)} (`{rule['code']}`) at {guardrail.rate}, "
        f"limit {guardrail.limit} (harm when {signs[operator]} {guardrail.limit}). "
        f"**{harm.status}** with a one-sided Wilson bound of {_percent(harm.bound)}%."
    )


def _is_synthetic(document: dict[str, Any]) -> bool:
    extension = document.get("extensions", {}).get(_AGGREGATE_EXTENSION)
    return isinstance(extension, dict) and extension.get("evidence_type") == "synthetic"


def _inherited_members(manifest: dict[str, Any]) -> dict[str, str]:
    return {
        entry["path"]: entry["digest"]
        for entry in manifest["entries"]
        if entry["role"] in _INPUT_ROLES
    }


def _inherited_estimates(estimates: list[dict[str, Any]]) -> bytes:
    return canonical_json_bytes({
        estimate["estimate_id"]: {
            key: value for key, value in estimate.items() if key not in {"run_id", "content_digest"}
        }
        for estimate in estimates
    })


def _render_review(directory: Path) -> tuple[bytes, VerifiedReview]:
    analysis, parent_manifest, parent = _verified_documents(directory / _ANALYSIS)
    decision, child_manifest, child = _verified_documents(directory / _DECISION)
    parent_run, child_run = parent["run"][0], child["run"][0]
    protocol = parent["protocol"][0]
    sources = parent.get("source", [])
    if (
        parent_run["protocol_revision_id"] not in MODELLED_REVISIONS.values()
        or len(sources) != 1
        or not all(_is_synthetic(document) for document in (protocol, parent_run, child_run, *sources))
    ):
        raise ValueError("Review handoff supports the fixed binary synthetic examples")
    statement = decision["statement"]
    if analysis["statement"] is not None or statement is None or len(child.get("decision", [])) != 1:
        raise ValueError("Review handoff requires an analysis and a human decision statement")
    action = child["decision"][0]
    if (
        child_run.get("parent_run_id") != parent_run["run_id"]
        or statement["subject"] != analysis["bundle_id"]
        or action.get("cites_bundle_id") != analysis["bundle_id"]
    ):
        raise ValueError("Decision does not cite the supplied parent analysis")
    if action["state"] == "proposed" or not action["rationale"].strip():
        raise ValueError("Review handoff requires a recorded human verdict and rationale")

    estimates = parent["estimate"]
    evidence = action["evidence"]
    if (
        _inherited_members(parent_manifest) != _inherited_members(child_manifest)
        or _inherited_estimates(estimates) != _inherited_estimates(child["estimate"])
        or set(evidence["estimate_ids"]) != {item["estimate_id"] for item in estimates}
        or set(evidence["finding_ids"]) != set(parent_run["finding_ids"])
    ):
        raise ValueError("Decision evidence differs from the parent analysis")

    primary, = protocol["metrics"]["primary"]
    guardrails = protocol["metrics"]["guardrails"]
    metrics = {_metric_key(metric): metric for metric in parent["metric"]}
    by_metric = {_metric_key(item["lineage"]["metric"]): item for item in estimates}
    expected_metrics = {_metric_key(reference) for reference in (primary, *guardrails)}
    rules = {rule["metric_id"]: rule for rule in protocol["decision"]["harm_rules"]}
    if (
        len(by_metric) != len(estimates)
        or set(by_metric) != expected_metrics
        or set(rules) != {reference["metric_id"] for reference in guardrails}
        or len(rules) != len(protocol["decision"]["harm_rules"])
    ):
        raise ValueError("Review handoff requires one conversion estimate and one per declared guardrail")

    conversion = by_metric[_metric_key(primary)]
    control, treatment = _replayed_arms(conversion)
    interval = conversion["uncertainty"]
    level = _percent(float(interval["level"]))
    effect = _percent(conversion["point_estimate"], signed=True)
    lower = _percent(interval["lower"], signed=True)
    upper = _percent(interval["upper"], signed=True)
    alpha = float(protocol["analysis"]["alpha"])
    guardrail_lines = []
    risks = []
    for key in map(_metric_key, guardrails):
        risk, line = _review_guardrail(metrics[key]["name"], by_metric[key], rules[key[0]], alpha)
        risks.append(risk)
        guardrail_lines.append(line)
    guardrail_section = (
        ["Guardrails use absolute treatment rates.", "", *guardrail_lines]
        if guardrail_lines
        else ["No guardrails were declared."]
    )

    actor = action["decided_by"]
    role_source = f", role source `{actor['role_source']}`" if "role_source" in actor else ""
    signature = (
        "The decision statement is unsigned."
        if statement["signature_count"] == 0
        else "The decision statement includes a signature whose authenticity was not checked."
    )
    review = VerifiedReview(
        analysis_bundle_id=analysis["bundle_id"],
        decision_bundle_id=decision["bundle_id"],
        human_verdict=action["human_verdict"],
        rationale=action["rationale"],
        declared_reviewer=actor["actor_ref"],
        signature_present=statement["signature_count"] > 0,
        estimate_count=len(estimates),
        effect=f"{effect} pp ({level}% CI {lower} to {upper} pp)",
        guardrails=risks,
    )

    lines = [
        "# Trialmark review",
        "",
        "SIMULATED / MODELLED. The counts and telemetry are synthetic.",
        "Unique assigned users · 14 days · 50/50 split. Assignment and deduplication are assumed.",
        "",
        "## Conversion",
        "",
        f"- Control conversion {_percent(control['conversions'] / control['users'])}% "
        f"({control['conversions']:,}/{control['users']:,}).",
        f"- Treatment conversion {_percent(treatment['conversions'] / treatment['users'])}% "
        f"({treatment['conversions']:,}/{treatment['users']:,}).",
        f"- Treatment minus control **{effect} percentage points** "
        f"({level}% CI {lower} to {upper} percentage points).",
        "",
        "## Guardrails",
        "",
        *guardrail_section,
        "",
        "## Human decision",
        "",
        f"Recorded verdict **{action['human_verdict']}**.",
        "",
        "Rationale",
        "",
        *(f"> {_inline_text(line)}" for line in action["rationale"].splitlines()),
        "",
        f"Declared actor `{actor['actor_ref']}` (role `{actor['role']}`{role_source}).",
        f"{signature} Offline verification cannot authenticate the declared actor or establish source semantics.",
        "",
        "## Offline verification",
        "",
        f"- [Analysis]({_ANALYSIS}) `{review.analysis_bundle_id}` (run `{parent_run['run_id']}`).",
        f"- [Decision]({_DECISION}) `{review.decision_bundle_id}` (run `{child_run['run_id']}`).",
        "",
        "With Trialmark installed, run this command from the extracted directory.",
        "",
        "```text",
        f"{_COMMAND} .",
        "```",
        "",
    ]
    return "\n".join(lines).encode("utf-8"), review


def create_review_handoff(analysis: Path, decision: Path) -> bytes:
    """Package a verified modelled analysis and its decision or raise ValueError."""
    with _snapshot_bundles(analysis, decision) as snapshot:
        review, _ = _render_review(snapshot)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.write(snapshot / _ANALYSIS, _ANALYSIS)
            archive.write(snapshot / _DECISION, _DECISION)
            archive.writestr(_REPORT, review)
    return output.getvalue()


def _verify_files(snapshot: Path, report_path: Path) -> VerifiedReview:
    try:
        expected, review = _render_review(snapshot)
    except (LookupError, TypeError, ArithmeticError, zipfile.BadZipFile) as error:
        raise ValueError("Incomplete or invalid modelled review evidence") from error
    try:
        with report_path.open("rb") as report:
            actual = report.read(len(expected) + 1)
    except OSError as error:
        raise ValueError(f"{_REPORT} is missing or unreadable") from error
    if actual != expected:
        raise ValueError(f"{_REPORT} does not match the verified analysis and decision")
    return review


def verify_review_archive(archive: Path | bytes) -> VerifiedReview:
    """Verify a downloaded ZIP without importing either run."""
    with review_files(archive) as snapshot:
        return _verify_files(snapshot, snapshot / _REPORT)


def verify_review_handoff(directory: Path) -> dict[str, str]:
    """Verify the extracted handoff and return both bundle IDs or raise ValueError."""
    with _snapshot_bundles(directory / _ANALYSIS, directory / _DECISION) as snapshot:
        review = _verify_files(snapshot, directory / _REPORT)
    return {
        "analysis_bundle_id": review.analysis_bundle_id,
        "decision_bundle_id": review.decision_bundle_id,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify an extracted Trialmark review handoff offline.")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        ids = verify_review_handoff(args.directory)
    except ValueError as error:
        print(json.dumps({"valid": False, "error": str(error)}))
        return 1
    print(json.dumps({"valid": True, **ids}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
