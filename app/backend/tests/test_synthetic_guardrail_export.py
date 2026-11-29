from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from scripts.run_synthetic_export import render_guardrail_hold_review
from scripts.verify_synthetic_export import HoldReview, _assert_review_guardrails

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/run_synthetic_export.py"
VERIFY = ROOT / "scripts/verify_synthetic_export.py"

NESTED_SUPPORT_OK = (
    "  - `SUPPORT_CONTACT_HARM` (`metric_support_contact_rate`): "
    "status=ok, bound=0.047200174351617, threshold=0.05"
)
STAR_REFUND_OK = (
    "* `REFUND_HARM` (`metric_refund_rate`): "
    "status=ok, bound=0.015462028820132898, threshold=0.005"
)
PROSE_REFUND_OK = (
    "Reviewer note: `REFUND_HARM` (`metric_refund_rate`) is now status=ok."
)


def _verify(directory: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["AB_DATABASE_URL"] = "postgresql://invalid.invalid/unused"
    return subprocess.run(
        [sys.executable, str(VERIFY), str(directory)],
        cwd=directory,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _export(output: Path, *, hold: bool) -> None:
    arguments = [
        sys.executable,
        str(SCRIPT),
        "--output-dir",
        str(output),
        "--example",
        "synthetic-guardrails",
    ]
    if hold:
        arguments.append("--modelled-hold-review")
    completed = subprocess.run(arguments, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("synthetic-guardrails")
    outputs = {
        "analysis": base / "analysis",
        "hold": base / "hold",
    }
    _export(outputs["analysis"], hold=False)
    _export(outputs["hold"], hold=True)
    for directory in outputs.values():
        completed = _verify(directory)
        assert completed.returncode == 0, completed.stdout + completed.stderr
    return outputs


def _copy_delivery(source: Path, destination: Path) -> dict[str, object]:
    report = json.loads((source / "report.json").read_text(encoding="utf-8"))
    artifacts = report["artifacts"]
    assert isinstance(artifacts, dict)
    for name in ["report.json", *artifacts]:
        shutil.copyfile(source / name, destination / name)
    return report


def _bundle_guardrails(archive: Path) -> list[dict[str, object]]:
    with zipfile.ZipFile(archive) as bundle:
        run = json.loads(bundle.read("run/run.json"))
        items: list[dict[str, object]] = []
        for estimate_id in run["estimate_ids"]:
            document = json.loads(bundle.read(f"estimates/{estimate_id}.json"))
            recorded = document.get("extensions", {}).get("trialmark.guardrail")
            if not isinstance(recorded, dict):
                continue
            items.append(
                {
                    "metric_id": document["lineage"]["metric"]["metric_id"],
                    "code": recorded["code"],
                    "status": recorded["status"],
                    "bound": recorded["bound"],
                    "threshold": recorded["threshold"],
                }
            )
        return items


def _analysis_estimate_ids(archive: Path) -> list[str]:
    with zipfile.ZipFile(archive) as bundle:
        run = json.loads(bundle.read("run/run.json"))
    estimate_ids = run["estimate_ids"]
    assert isinstance(estimate_ids, list)
    return [str(estimate_id) for estimate_id in estimate_ids]


def _decision_estimate_ids(archive: Path) -> list[str]:
    with zipfile.ZipFile(archive) as bundle:
        envelope = json.loads(bundle.read("decision/statement.dsse.json"))
    statement = json.loads(base64.b64decode(envelope["payload"], validate=True))
    estimate_ids = statement["predicate"]["evidence"]["estimate_ids"]
    assert isinstance(estimate_ids, list)
    return [str(estimate_id) for estimate_id in estimate_ids]


def _rewrite_review(directory: Path, text: str) -> None:
    review_path = directory / "review.md"
    review_path.write_text(text, encoding="utf-8", newline="\n")
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    artifacts = report["artifacts"]
    assert isinstance(artifacts, dict)
    artifacts["review.md"] = hashlib.sha256(review_path.read_bytes()).hexdigest()
    (directory / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )


def _insert_after_marker(text: str, marker: str, extra: str) -> str:
    rewritten: list[str] = []
    inserted = False
    for line in text.splitlines():
        rewritten.append(line)
        if not inserted and marker in line:
            rewritten.append(extra)
            inserted = True
    assert inserted, f"review.md has no line containing {marker}"
    return "\n".join(rewritten) + "\n"


def _append_line(text: str, extra: str) -> str:
    if not text.endswith("\n"):
        text += "\n"
    return text + extra + "\n"


def _verify_mutated_review(
    source: Path,
    destination: Path,
    mutate: Callable[[str], str],
    metric_id: str,
) -> None:
    destination.mkdir()
    _copy_delivery(source, destination)
    original = (destination / "review.md").read_text(encoding="utf-8")
    _rewrite_review(destination, mutate(original))
    completed = _verify(destination)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    error = json.loads(completed.stdout)["error"]
    assert metric_id in error, error


def test_hold_review_cites_every_estimate_and_lists_guardrails(
    exported: dict[str, Path],
) -> None:
    hold = exported["hold"]
    analysis_ids = _analysis_estimate_ids(hold / "synthetic.tmk")
    decision_ids = _decision_estimate_ids(hold / "decision.tmk")
    assert decision_ids == analysis_ids
    assert len(decision_ids) == 3

    review = (hold / "review.md").read_text(encoding="utf-8")
    guardrails = _bundle_guardrails(hold / "synthetic.tmk")
    assert {item["metric_id"]: item["status"] for item in guardrails} == {
        "metric_refund_rate": "breached",
        "metric_support_contact_rate": "warning",
    }
    for item in guardrails:
        matching = [
            line
            for line in review.splitlines()
            if str(item["code"]) in line and str(item["metric_id"]) in line
        ]
        assert matching, f"review.md does not list {item['metric_id']}"
        assert f"status={item['status']}" in matching[0]


def test_misstated_guardrail_status_is_rejected(
    exported: dict[str, Path],
    tmp_path: Path,
) -> None:
    hold = exported["hold"]
    guardrails = _bundle_guardrails(hold / "synthetic.tmk")
    target = guardrails[0]
    metric_id = str(target["metric_id"])
    original_status = str(target["status"])
    other_status = "ok" if original_status != "ok" else "warning"

    review_dir = tmp_path / "review-misstate"
    review_dir.mkdir()
    _copy_delivery(hold, review_dir)
    review_path = review_dir / "review.md"
    rewritten: list[str] = []
    replaced = False
    for line in review_path.read_text(encoding="utf-8").splitlines():
        if not replaced and metric_id in line and original_status in line:
            rewritten.append(line.replace(original_status, other_status, 1))
            replaced = True
        else:
            rewritten.append(line)
    assert replaced, f"review.md has no line for {metric_id}"
    _rewrite_review(review_dir, "\n".join(rewritten) + "\n")
    completed = _verify(review_dir)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    error = json.loads(completed.stdout)["error"]
    assert metric_id in error

    support_line = next(
        line
        for line in (hold / "review.md").read_text(encoding="utf-8").splitlines()
        if "SUPPORT_CONTACT_HARM" in line and "status=" in line
    )
    exact_support_ok = support_line.replace(f"status={guardrails[1]['status']}", "status=ok", 1)

    _verify_mutated_review(
        hold,
        tmp_path / "nested-support",
        lambda text: _insert_after_marker(text, "SUPPORT_CONTACT_HARM", NESTED_SUPPORT_OK),
        "metric_support_contact_rate",
    )
    _verify_mutated_review(
        hold,
        tmp_path / "star-refund",
        lambda text: _append_line(text, STAR_REFUND_OK),
        "metric_refund_rate",
    )
    _verify_mutated_review(
        hold,
        tmp_path / "prose-refund",
        lambda text: _append_line(text, PROSE_REFUND_OK),
        "metric_refund_rate",
    )
    _verify_mutated_review(
        hold,
        tmp_path / "extra-support",
        lambda text: _insert_after_marker(text, "SUPPORT_CONTACT_HARM", exact_support_ok),
        "metric_support_contact_rate",
    )
    _verify_mutated_review(
        hold,
        tmp_path / "deleted-refund",
        lambda text: "\n".join(
            line for line in text.splitlines() if "REFUND_HARM" not in line
        )
        + "\n",
        "metric_refund_rate",
    )

    unnamed = tmp_path / "unnamed-prose"
    unnamed.mkdir()
    _copy_delivery(hold, unnamed)
    original = (unnamed / "review.md").read_text(encoding="utf-8")
    _rewrite_review(
        unnamed,
        _append_line(original, "Reviewer note: all guardrails are fine."),
    )
    completed = _verify(unnamed)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    error = json.loads(completed.stdout)["error"]
    assert error == "review.md does not match the modelled guardrail hold review"

    hold_review = HoldReview.model_validate(
        json.loads((hold / "report.json").read_text(encoding="utf-8"))["review"]
    )
    hyphen_guardrails = [
        {
            "metric_id": "METRIC-REFUND.RATE",
            "code": "REFUND_HARM",
            "status": "breached",
            "bound": 0.015462028820132898,
            "threshold": 0.005,
        }
    ]
    hyphen_rendered = render_guardrail_hold_review(
        hold_review.model_dump(), hyphen_guardrails
    )
    for name, extra in (
        ("hyphen-status", "METRIC-REFUND.RATE has status: ok."),
        ("hyphen-sentence", "Refund harm is fine for METRIC-REFUND.RATE."),
    ):
        case_dir = (tmp_path / name).resolve()
        case_dir.mkdir()
        (case_dir / "review.md").write_text(
            hyphen_rendered + extra + "\n", encoding="utf-8", newline="\n"
        )
        with pytest.raises(ValueError) as caught:
            _assert_review_guardrails(case_dir, hyphen_guardrails, hold_review)
        assert "METRIC-REFUND.RATE" in str(caught.value)

    decision_guardrails = [
        {
            "metric_id": "decision",
            "code": "MODELLED",
            "status": "breached",
            "bound": 0.015462028820132898,
            "threshold": 0.005,
        }
    ]
    decision_dir = tmp_path / "decision-modelled"
    decision_dir.mkdir()
    decision_review = render_guardrail_hold_review(
        hold_review.model_dump(), decision_guardrails
    )
    (decision_dir / "review.md").write_text(
        decision_review, encoding="utf-8", newline="\n"
    )
    _assert_review_guardrails(decision_dir, decision_guardrails, hold_review)
    (decision_dir / "review.md").write_text(
        decision_review.replace("status=breached", "status=ok", 1),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError) as caught:
        _assert_review_guardrails(decision_dir, decision_guardrails, hold_review)
    assert str(caught.value) == "review.md misstates guardrail decision"

    report_dir = tmp_path / "report-misstate"
    report_dir.mkdir()
    report = _copy_delivery(hold, report_dir)
    stated = report["guardrails"]
    assert isinstance(stated, list)
    mutated = False
    for item in stated:
        assert isinstance(item, dict)
        if item.get("metric_id") == metric_id:
            item["status"] = other_status
            mutated = True
            break
    assert mutated, f"report.json has no guardrail {metric_id}"
    (report_dir / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    completed = _verify(report_dir)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    error = json.loads(completed.stdout)["error"]
    assert metric_id in error
