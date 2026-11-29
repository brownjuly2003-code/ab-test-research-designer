"""Verify a transferred synthetic export without a database or analysis rerun."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.backend.app.evidence._common import load_ijson_object
from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.decision_statement import (
    DECISION_STATEMENT_SCHEMA_ID,
    parse_decision_artifact,
)
from app.backend.app.evidence.interop import export_openlineage, export_ro_crate
from scripts.run_synthetic_export import (
    _guardrail_review_line,
    analysis_guardrails,
    check_export_owner,
    render_export_owner_line,
    render_guardrail_hold_review,
)

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
BundleId = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
MAX_ARTIFACT_BYTES = 16 * 1024 * 1024


class HoldReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    verdict: Literal["hold"]
    analysis_bundle_id: BundleId
    decision_bundle_id: BundleId
    decision_archive: Literal["decision.tmk"]


class GuardrailExportItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    metric_id: str
    code: str
    status: Literal["ok", "warning", "breached"]
    bound: float
    threshold: float


class ExportReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    valid: Literal[True]
    evidence_kind: Literal["SIMULATED / MODELLED"]
    scope: Literal["Local synthetic export; not adoption evidence or rollout approval."]
    artifacts: dict[str, Digest]
    review: HoldReview | None = None
    guardrails: list[GuardrailExportItem] | None = None
    export_owner: str | None = None


def _read_file(directory: Path, name: str, limit: int = MAX_ARTIFACT_BYTES) -> bytes:
    path = directory / name
    if path.is_symlink() or path.resolve().parent != directory:
        raise ValueError(f"artifact must be a local regular file: {name}")
    if not path.is_file():
        raise ValueError(f"missing artifact: {name}")
    with path.open("rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError(f"artifact exceeds {limit} bytes: {name}")
    return payload


def _first_guardrail_mismatch(
    stated: list[dict[str, Any]],
    expected: list[dict[str, Any]],
) -> str:
    for index, expected_item in enumerate(expected):
        if index >= len(stated) or stated[index] != expected_item:
            return str(expected_item["metric_id"])
    return str(stated[len(expected)]["metric_id"])


def _assert_report_guardrails(
    raw: dict[str, Any],
    report: ExportReport,
    expected: list[dict[str, Any]],
) -> None:
    if not expected:
        if "guardrails" in raw:
            raise ValueError("report must not state guardrails when the analysis bundle has none")
        return
    if "guardrails" not in raw or report.guardrails is None:
        raise ValueError(
            f"stated guardrail {expected[0]['metric_id']} does not match "
            "the verified analysis bundle"
        )
    stated = [item.model_dump(mode="json") for item in report.guardrails]
    if stated != expected:
        name = _first_guardrail_mismatch(stated, expected)
        raise ValueError(f"stated guardrail {name} does not match the verified analysis bundle")


_IDENTIFIER_CONTINUE_LEFT = re.compile(r"[A-Za-z0-9_][.-]*\Z")
_IDENTIFIER_CONTINUE_RIGHT = re.compile(r"[.-]*[A-Za-z0-9_]")


def _contains_guardrail_identifier(line: str, identifier: str) -> bool:
    if not identifier:
        return False
    start = 0
    length = len(identifier)
    while True:
        index = line.find(identifier, start)
        if index < 0:
            return False
        left = line[:index]
        right = line[index + length:]
        if (
            not _IDENTIFIER_CONTINUE_LEFT.search(left)
            and not _IDENTIFIER_CONTINUE_RIGHT.match(right)
        ):
            return True
        start = index + 1


def _named_guardrail_metric(line: str, expected: list[dict[str, Any]]) -> str | None:
    matches: list[tuple[int, str]] = []
    for item in expected:
        metric_id = str(item["metric_id"])
        code = str(item["code"])
        if _contains_guardrail_identifier(line, code):
            matches.append((len(code), metric_id))
        if _contains_guardrail_identifier(line, metric_id):
            matches.append((len(metric_id), metric_id))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def _mismatch_regions(rendered: str, found: str) -> tuple[list[str], list[str]]:
    rendered_lines = rendered.splitlines()
    found_lines = found.splitlines()
    leading = 0
    while (
        leading < len(rendered_lines)
        and leading < len(found_lines)
        and rendered_lines[leading] == found_lines[leading]
    ):
        leading += 1
    rendered_rest = rendered_lines[leading:]
    found_rest = found_lines[leading:]
    trailing = 0
    while (
        trailing < len(rendered_rest)
        and trailing < len(found_rest)
        and rendered_rest[-1 - trailing] == found_rest[-1 - trailing]
    ):
        trailing += 1
    if trailing:
        return rendered_rest[:-trailing], found_rest[:-trailing]
    return rendered_rest, found_rest


def _named_review_mismatch(
    rendered: str,
    found: str,
    expected: list[dict[str, Any]],
) -> str | None:
    rendered_region, file_region = _mismatch_regions(rendered, found)
    for item in expected:
        line = _guardrail_review_line(item)
        if line in rendered_region and line not in file_region:
            return str(item["metric_id"])
    for line in file_region:
        named = _named_guardrail_metric(line, expected)
        if named is not None:
            return named
    return None


def _assert_review_guardrails(
    directory: Path,
    expected: list[dict[str, Any]],
    review: HoldReview,
    *,
    export_owner: str | None = None,
) -> None:
    review_text = _read_file(directory, "review.md").decode("utf-8")
    if not expected:
        if any("status=" in line for line in review_text.splitlines()):
            raise ValueError("review.md contains a guardrail line that is not in the analysis bundle")
        return
    modelled = render_guardrail_hold_review(
        review.model_dump(), expected, export_owner=export_owner,
    )
    if review_text == modelled:
        return
    name = _named_review_mismatch(modelled, review_text, expected)
    if name is not None:
        raise ValueError(f"review.md misstates guardrail {name}")
    raise ValueError("review.md does not match the modelled guardrail hold review")


def _assert_review_owner(directory: Path, export_owner: str | None) -> None:
    review_text = _read_file(directory, "review.md").decode("utf-8")
    stated = [line for line in review_text.split("\n") if line.startswith("Export owner:")]
    declared = [] if export_owner is None else [render_export_owner_line(export_owner).rstrip("\n")]
    if stated != declared:
        raise ValueError("review.md owner lines do not match export_owner in report.json")


def verify_export(directory: Path, *, require_export_owner: bool = False) -> dict[str, Any]:
    directory = directory.resolve()
    raw = load_ijson_object(_read_file(directory, "report.json", 64 * 1024))
    if raw.get("valid") is not True or ("review" in raw and raw["review"] is None) or (
        "guardrails" in raw and raw["guardrails"] is None
    ):
        raise ValueError("report must describe a successful export with an optional hold review")
    if "export_owner" in raw and raw["export_owner"] is None:
        raise ValueError("report export_owner must be a string when present, not null")
    report = ExportReport.model_validate(raw)
    if report.export_owner is not None:
        check_export_owner(report.export_owner)
    elif require_export_owner:
        raise ValueError("report declares no export_owner, but an export owner is required")
    expected = {"synthetic.tmk", "openlineage.json", "ro-crate-metadata.json"}
    if report.review is not None:
        expected.update({"decision.tmk", "review.md"})
    if set(report.artifacts) != expected:
        raise ValueError("report artifact names do not match the selected export mode")
    for name, digest in report.artifacts.items():
        if hashlib.sha256(_read_file(directory, name)).hexdigest() != digest:
            raise ValueError(f"artifact hash mismatch: {name}")
    if report.review is not None:
        _assert_review_owner(directory, report.export_owner)

    analysis_path = directory / "synthetic.tmk"
    analysis = verify_bundle(analysis_path)
    if analysis["valid"] is not True:
        raise ValueError("synthetic analysis bundle failed offline verification")
    analysis_estimate_ids: list[Any] | None = None
    with zipfile.ZipFile(analysis_path) as archive:
        manifest = load_ijson_object(archive.read("manifest.json"))
        if analysis["statement"] is not None or "supersedes" in manifest:
            raise ValueError("synthetic analysis must be an original analysis, not a child decision")
        for entry in manifest["entries"]:
            if entry["role"] not in {"source", "run"}:
                continue
            document = load_ijson_object(archive.read(entry["path"]))
            profile = document.get("extensions", {}).get("trialmark.aggregate-binary", {})
            if not isinstance(profile, dict) or profile.get("evidence_type") != "synthetic":
                raise ValueError("analysis must carry synthetic source and run provenance")
            if entry["role"] == "source" and profile.get("partner_approved") is not False:
                raise ValueError("synthetic source cannot claim partner approval")
            if entry["role"] == "run":
                estimate_ids = document.get("estimate_ids")
                if isinstance(estimate_ids, list):
                    analysis_estimate_ids = estimate_ids

    expected_guardrails = analysis_guardrails(analysis_path)
    _assert_report_guardrails(raw, report, expected_guardrails)

    target = analysis_path
    if report.review is not None:
        target = directory / "decision.tmk"
        decision = verify_bundle(target)
        if decision["valid"] is not True:
            raise ValueError("hold decision bundle failed offline verification")
        with zipfile.ZipFile(target) as archive:
            envelope = load_ijson_object(archive.read("decision/statement.dsse.json"))
        predicate, _statement, subject = parse_decision_artifact(
            envelope, schema_id=DECISION_STATEMENT_SCHEMA_ID,
        )
        if (
            report.review.analysis_bundle_id != analysis["bundle_id"]
            or report.review.decision_bundle_id != decision["bundle_id"]
            or subject != analysis["bundle_id"]
            or predicate.get("cites_bundle_id") != analysis["bundle_id"]
            or predicate.get("human_verdict") != "hold"
            or "SIMULATED / MODELLED" not in predicate.get("rationale", "")
            or envelope["signatures"] != []
        ):
            raise ValueError("modelled hold review does not match its verified analysis and decision")
        evidence = predicate.get("evidence")
        decision_estimate_ids = evidence.get("estimate_ids") if isinstance(evidence, dict) else None
        if decision_estimate_ids != analysis_estimate_ids:
            raise ValueError("hold decision does not cite every analysis estimate")
        _assert_review_guardrails(
            directory, expected_guardrails, report.review, export_owner=report.export_owner,
        )

    if _read_file(directory, "openlineage.json") != export_openlineage(target):
        raise ValueError("OpenLineage mapping does not match the verified target bundle")
    if _read_file(directory, "ro-crate-metadata.json") != export_ro_crate(target):
        raise ValueError("RO-Crate mapping does not match the verified target bundle")
    return {
        "valid": True,
        "evidence_kind": report.evidence_kind,
        "review": "hold" if report.review is not None else "not_present",
        "analysis_bundle_id": analysis["bundle_id"],
        "verified_artifacts": sorted(expected),
        "scope": "File integrity and bundle relationships; not sender authentication or rollout approval.",
        "export_owner": report.export_owner,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--require-export-owner", action="store_true",
        help="Reject an export whose report.json declares no export_owner.",
    )
    args = parser.parse_args()
    try:
        result = verify_export(args.directory, require_export_owner=args.require_export_owner)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
