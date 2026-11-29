from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts.run_synthetic_export import render_guardrail_review_section, run_export

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/run_synthetic_export.py"
VERIFY = ROOT / "scripts/verify_synthetic_export.py"
DELIVER = ROOT / "scripts/prepare_synthetic_delivery.py"

OWNER = "simulation-export-owner"
OWNER_LINE = "Export owner: `simulation-export-owner`, declared in the unsigned `report.json`."
EXAMPLES = ("synthetic", "synthetic-guardrails")
REPORT_KEYS = {"valid", "evidence_kind", "scope", "artifacts", "review"}
VERIFIER_KEYS = {
    "valid",
    "evidence_kind",
    "review",
    "analysis_bundle_id",
    "verified_artifacts",
    "scope",
}
EXPORTS = {
    "analysis-owned": ("synthetic", False, OWNER),
    "synthetic-hold-owned": ("synthetic", True, OWNER),
    "synthetic-guardrails-hold-owned": ("synthetic-guardrails", True, OWNER),
    "synthetic-hold-ownerless": ("synthetic", True, None),
    "synthetic-guardrails-hold-ownerless": ("synthetic-guardrails", True, None),
}


def _offline_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["AB_DATABASE_URL"] = "postgresql://invalid.invalid/unused"
    return environment


def _export(
    output: Path, *, example: str, hold: bool, owner: str | None
) -> subprocess.CompletedProcess[str]:
    arguments = [
        sys.executable,
        str(SCRIPT),
        "--output-dir",
        str(output),
        "--example",
        example,
    ]
    if hold:
        arguments.append("--modelled-hold-review")
    if owner is not None:
        arguments.extend(["--export-owner", owner])
    return subprocess.run(
        arguments, cwd=output.parent, capture_output=True, text=True, timeout=60
    )


@pytest.fixture(scope="module")
def exports(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, tuple[Path, subprocess.CompletedProcess[str]]]:
    base = tmp_path_factory.mktemp("synthetic-export-owner")
    built: dict[str, tuple[Path, subprocess.CompletedProcess[str]]] = {}
    for key, (example, hold, owner) in EXPORTS.items():
        output = base / key
        built[key] = (output, _export(output, example=example, hold=hold, owner=owner))
    return built


def _exported(
    exports: dict[str, tuple[Path, subprocess.CompletedProcess[str]]], key: str
) -> Path:
    directory, completed = exports[key]
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return directory


def _verify(directory: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VERIFY), *options, str(directory)],
        cwd=directory,
        env=_offline_environment(),
        capture_output=True,
        text=True,
        timeout=20,
    )


def _verified(directory: Path, *options: str) -> dict[str, Any]:
    completed = _verify(directory, *options)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is True
    return result


def _rejection(directory: Path, *options: str) -> str:
    completed = _verify(directory, *options)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is False
    return str(result["error"])


def _read_report(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "report.json").read_text(encoding="utf-8"))


def _write_report(directory: Path, report: dict[str, Any]) -> None:
    (directory / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def _copy_export(source: Path, destination: Path) -> dict[str, Any]:
    destination.mkdir()
    report = _read_report(source)
    for name in ["report.json", *report["artifacts"]]:
        shutil.copyfile(source / name, destination / name)
    return report


def _rewrite_review(directory: Path, text: str) -> None:
    review_path = directory / "review.md"
    review_path.write_text(text, encoding="utf-8", newline="\n")
    report = _read_report(directory)
    report["artifacts"]["review.md"] = hashlib.sha256(review_path.read_bytes()).hexdigest()
    _write_report(directory, report)


def _owner_lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("Export owner:")]


def _without_owner_line(text: str) -> str:
    lines = text.split("\n")
    index = lines.index(OWNER_LINE)
    assert lines[index + 1] == ""
    del lines[index : index + 2]
    return "\n".join(lines)


def _with_repeated_owner_line(text: str) -> str:
    lines = text.split("\n")
    index = lines.index(OWNER_LINE)
    lines.insert(index, OWNER_LINE)
    return "\n".join(lines)


def _with_owner_line_hidden_in_verdict_line(text: str) -> str:
    lines = _without_owner_line(text).split("\n")
    index = next(
        position
        for position, line in enumerate(lines)
        if line.endswith("rollout approval.")
    )
    lines[index] += "\u2028" + OWNER_LINE
    return "\n".join(lines)


def _with_owner_line(text: str) -> str:
    lines = text.split("\n")
    index = next(
        position
        for position, line in enumerate(lines)
        if line.startswith("- [Analysis](synthetic.tmk)")
    )
    lines[index:index] = [OWNER_LINE, ""]
    return "\n".join(lines)


def _pre_capability_review(report: dict[str, Any]) -> str:
    """The hold ``review.md`` renderings of ``scripts/run_synthetic_export.py`` at 005d48fa."""

    review = report["review"]
    guardrails = report.get("guardrails", [])
    analysis_line = f"- [Analysis](synthetic.tmk): `{review['analysis_bundle_id']}`\n"
    decision_line = f"- [Hold decision](decision.tmk): `{review['decision_bundle_id']}`\n"
    mappings = (
        "- [OpenLineage](openlineage.json) and [RO-Crate](ro-crate-metadata.json) "
        "export the hold decision bundle.\n\n"
    )
    if guardrails:
        section = render_guardrail_review_section(guardrails)
        return (
            "# Synthetic hold review\n\n"
            "SIMULATED / MODELLED. The reviewer and decision are constructed.\n\n"
            "Verdict: **hold**. Defer rollout pending denominator review.\n"
            "This modelled guardrail example is not a full experiment decision or rollout approval.\n\n"
            f"{analysis_line}"
            f"{decision_line}"
            f"{mappings}"
            f"{section}"
            "\n"
            "The unsigned decision statement cites the analysis bundle. Offline verification\n"
            "checks integrity and lineage; it does not authenticate a real reviewer or establish\n"
            "source semantics.\n"
        )
    return (
        "# Synthetic hold review\n\n"
        "SIMULATED / MODELLED. The reviewer and decision are constructed.\n\n"
        "Verdict: **hold**. Defer rollout pending denominator review and guardrail evidence.\n"
        "This single-metric example is not a full experiment decision or rollout approval.\n\n"
        f"{analysis_line}"
        f"{decision_line}"
        f"{mappings}"
        "The unsigned decision statement cites the analysis bundle. Offline verification\n"
        "checks integrity and lineage; it does not authenticate a real reviewer, establish\n"
        "source semantics, or supply missing guardrail metrics.\n"
    )


def test_analysis_export_records_the_declared_owner(exports) -> None:
    directory = _exported(exports, "analysis-owned")
    report = _read_report(directory)
    assert report["export_owner"] == OWNER
    assert "review" not in report
    assert _verified(directory)["export_owner"] == OWNER


@pytest.mark.parametrize(
    "owner",
    ["1-team", "team owner", "", "a" * 129],
    ids=["leading-digit", "space", "empty", "129-letters"],
)
def test_owner_outside_the_grammar_is_refused_before_any_output(
    owner: str, tmp_path: Path
) -> None:
    output = tmp_path / "refused"
    completed = _export(output, example="synthetic", hold=False, owner=owner)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is False
    assert repr(owner) in result["error"]
    assert not output.exists()

    in_process = tmp_path / "in-process"
    trailing_newline = "simulation-export-owner\n"
    with pytest.raises(ValueError) as caught:
        run_export(in_process, export_owner=trailing_newline)
    assert "export_owner" in str(caught.value)
    assert repr(trailing_newline) in str(caught.value)
    assert not in_process.exists()


@pytest.mark.parametrize("example", EXAMPLES)
def test_ownerless_hold_export_keeps_its_report_and_review(exports, example: str) -> None:
    directory = _exported(exports, f"{example}-hold-ownerless")
    report = _read_report(directory)
    expected_keys = set(REPORT_KEYS)
    if example == "synthetic-guardrails":
        expected_keys.add("guardrails")
    assert set(report) == expected_keys

    review = (directory / "review.md").read_text(encoding="utf-8")
    assert _owner_lines(review) == []
    assert review == _pre_capability_review(report)

    result = _verified(directory)
    assert "export_owner" in result
    assert result["export_owner"] is None
    assert set(result) - {"export_owner"} == VERIFIER_KEYS


@pytest.mark.parametrize("example", EXAMPLES)
def test_each_hold_review_carries_exactly_one_owner_line(exports, example: str) -> None:
    directory = _exported(exports, f"{example}-hold-owned")
    report = _read_report(directory)
    assert report["export_owner"] == OWNER
    review = (directory / "review.md").read_text(encoding="utf-8")
    assert _owner_lines(review) == [OWNER_LINE]

    lines = review.split("\n")
    index = lines.index(OWNER_LINE)
    assert lines[index - 3].startswith("Verdict: **hold**.")
    assert lines[index - 2] != ""
    assert lines[index - 1] == ""
    assert lines[index + 1] == ""
    assert lines[index + 2].startswith("- [Analysis](synthetic.tmk)")

    assert _without_owner_line(review) == _pre_capability_review(report)
    assert _verified(directory)["export_owner"] == OWNER


@pytest.mark.parametrize(
    "owner",
    [None, 7, "team owner", "simulation-export-owner\n"],
    ids=["null", "number", "space", "trailing-newline"],
)
def test_malformed_owner_in_the_report_is_rejected(
    exports, owner: object, tmp_path: Path
) -> None:
    source = _exported(exports, "analysis-owned")
    copy = tmp_path / "malformed"
    report = _copy_export(source, copy)
    report["export_owner"] = owner
    _write_report(copy, report)
    assert "export_owner" in _rejection(copy)


@pytest.mark.parametrize("example", EXAMPLES)
def test_report_owner_that_disagrees_with_review_is_rejected(
    exports, example: str, tmp_path: Path
) -> None:
    source = _exported(exports, f"{example}-hold-owned")
    copy = tmp_path / "other-owner"
    report = _copy_export(source, copy)
    report["export_owner"] = "other-owner"
    _write_report(copy, report)
    error = _rejection(copy)
    assert "review.md" in error
    assert "export_owner" in error


@pytest.mark.parametrize("mutation", ["removed", "repeated", "hidden-in-verdict-line"])
@pytest.mark.parametrize("example", EXAMPLES)
def test_removed_or_repeated_owner_line_is_rejected_with_a_recomputed_digest(
    exports, example: str, mutation: str, tmp_path: Path
) -> None:
    source = _exported(exports, f"{example}-hold-owned")
    copy = tmp_path / mutation
    _copy_export(source, copy)
    review = (copy / "review.md").read_text(encoding="utf-8")
    if mutation == "removed":
        _rewrite_review(copy, _without_owner_line(review))
    elif mutation == "repeated":
        _rewrite_review(copy, _with_repeated_owner_line(review))
    else:
        _rewrite_review(copy, _with_owner_line_hidden_in_verdict_line(review))
    error = _rejection(copy)
    assert "review.md" in error
    assert "export_owner" in error


@pytest.mark.parametrize("example", EXAMPLES)
def test_owner_line_added_to_an_ownerless_review_is_rejected_with_a_recomputed_digest(
    exports, example: str, tmp_path: Path
) -> None:
    source = _exported(exports, f"{example}-hold-ownerless")
    copy = tmp_path / "added"
    _copy_export(source, copy)
    review = (copy / "review.md").read_text(encoding="utf-8")
    _rewrite_review(copy, _with_owner_line(review))
    error = _rejection(copy)
    assert "review.md" in error
    assert "export_owner" in error


def test_ownerless_export_fails_when_an_owner_is_required(exports) -> None:
    directory = _exported(exports, "synthetic-hold-ownerless")
    assert "export_owner" in _rejection(directory, "--require-export-owner")


def test_declared_owner_satisfies_the_requirement(exports) -> None:
    directory = _exported(exports, "analysis-owned")
    result = _verified(directory, "--require-export-owner")
    assert result["export_owner"] == OWNER


def test_delivered_copy_declares_the_same_owner(exports, tmp_path: Path) -> None:
    source = _exported(exports, "synthetic-hold-owned")
    delivery = tmp_path / "delivery"
    completed = subprocess.run(
        [sys.executable, str(DELIVER), str(source), "--output-dir", str(delivery)],
        cwd=tmp_path,
        env=_offline_environment(),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    delivered = json.loads(completed.stdout)
    assert delivered["valid"] is True
    assert delivered["export_owner"] == OWNER
    assert (delivery / "report.json").read_bytes() == (source / "report.json").read_bytes()

    result = _verified(delivery, "--require-export-owner")
    assert result["export_owner"] == OWNER
