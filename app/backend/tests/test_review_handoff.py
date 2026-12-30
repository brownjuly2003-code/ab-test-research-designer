from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from scripts.run_synthetic_export import run_export

ROOT = Path(__file__).resolve().parents[3]
MODULE = "app.backend.app.evidence.review_handoff"


@pytest.fixture(scope="module")
def plain_review(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("review") / "plain"
    run_export(directory, modelled_hold_review=True)
    return directory


@pytest.fixture(scope="module")
def guardrail_review(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("review") / "guardrails"
    run_export(directory, modelled_hold_review=True, example="synthetic-guardrails")
    return directory


def _handoff(source: Path) -> bytes:
    from app.backend.app.evidence.review_handoff import create_review_handoff

    return create_review_handoff(source / "synthetic.tmk", source / "decision.tmk")


def _verify(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", MODULE, str(directory)],
        cwd=directory,
        env={
            **os.environ,
            "AB_DATABASE_URL": "postgresql://invalid.invalid/unused",
            "PYTHONPATH": str(ROOT),
        },
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_handoff_delivers_linked_bundles_and_readable_guardrail_review(
    guardrail_review: Path, tmp_path: Path
) -> None:
    archive = zipfile.ZipFile(io.BytesIO(_handoff(guardrail_review)))
    with archive:
        assert set(archive.namelist()) == {"analysis.tmk", "decision.tmk", "review.md"}
        assert archive.read("analysis.tmk") == (guardrail_review / "synthetic.tmk").read_bytes()
        assert archive.read("decision.tmk") == (guardrail_review / "decision.tmk").read_bytes()
        report = archive.read("review.md").decode("utf-8")
        archive.extractall(tmp_path)

    source_report = json.loads((guardrail_review / "report.json").read_bytes())
    for expected in (
        "MODELLED", "Control conversion 12%", "Treatment conversion 13.5%",
        "+1.5 percentage points", "95% CI −0.57 to +3.57 percentage points",
        "Refund rate (`REFUND_HARM`) at 2%, limit 0.5%", "**breached**",
        "Support contact rate (`SUPPORT_CONTACT_HARM`) at 5.5%, limit 5%", "**warning**",
        "absolute treatment rates", "**hold**", "defer rollout pending denominator review",
        "simulation-reviewer", "unsigned", "authenticate",
        source_report["review"]["analysis_bundle_id"], source_report["review"]["decision_bundle_id"],
        f"python -m {MODULE}",
    ):
        assert expected in report

    completed = _verify(tmp_path)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result == {
        "valid": True,
        "analysis_bundle_id": source_report["review"]["analysis_bundle_id"],
        "decision_bundle_id": source_report["review"]["decision_bundle_id"],
    }


def test_handoff_without_guardrails(plain_review: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(_handoff(plain_review))) as archive:
        report = archive.read("review.md").decode("utf-8")
    assert "Control conversion 12%" in report
    assert "Treatment conversion 13.5%" in report
    assert "+1.5 percentage points" in report
    assert "No guardrails were declared." in report


@pytest.mark.parametrize("problem", ["missing parent", "mismatched parent", "edited report"])
def test_offline_verification_rejects_changes(
    problem: str, guardrail_review: Path, plain_review: Path, tmp_path: Path
) -> None:
    with zipfile.ZipFile(io.BytesIO(_handoff(guardrail_review))) as archive:
        archive.extractall(tmp_path)
    if problem == "missing parent":
        (tmp_path / "analysis.tmk").unlink()
        expected = "analysis.tmk"
    elif problem == "mismatched parent":
        (tmp_path / "analysis.tmk").write_bytes((plain_review / "synthetic.tmk").read_bytes())
        expected = "parent"
    else:
        report = tmp_path / "review.md"
        report.write_bytes(report.read_bytes().replace(b"**hold**", b"**ship**"))
        expected = "review.md"
    completed = _verify(tmp_path)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is False
    assert expected in result["error"]


def test_creation_rejects_a_decision_for_a_different_parent(
    guardrail_review: Path, plain_review: Path
) -> None:
    from app.backend.app.evidence.review_handoff import create_review_handoff

    with pytest.raises(ValueError, match="parent"):
        create_review_handoff(plain_review / "synthetic.tmk", guardrail_review / "decision.tmk")


def test_creation_requires_replay_for_both_bundles(guardrail_review: Path) -> None:
    from app.backend.app.evidence.abx import verify_bundle
    from app.backend.app.evidence.review_handoff import create_review_handoff

    edited = ROOT / "conformance/abx/0.1/additional/replay-edited.tmk"
    assert verify_bundle(edited)["valid"] is True
    with pytest.raises(ValueError, match=r"analysis\.tmk failed statistical_replay"):
        create_review_handoff(edited, guardrail_review / "decision.tmk")
    with pytest.raises(ValueError, match=r"decision\.tmk failed statistical_replay"):
        create_review_handoff(guardrail_review / "synthetic.tmk", edited)


@pytest.mark.parametrize("change", [None, "review.md", "parent"])
def test_standalone_verifies_review_zip(
    change: str | None, guardrail_review: Path, plain_review: Path, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.backend.app.evidence.verifier_cli import main

    path = tmp_path / "download.zip"
    data = _handoff(guardrail_review)
    if change:
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(path, "w") as output:
            for name in source.namelist():
                contents = source.read(name)
                if change == "parent" and name == "analysis.tmk":
                    contents = (plain_review / "synthetic.tmk").read_bytes()
                if change == "review.md" and name == change:
                    contents = contents.replace(b"**hold**", b"**ship**")
                output.writestr(name, contents)
    else:
        path.write_bytes(data)

    result = main(["--review", str(path)])
    message = json.loads(capsys.readouterr().out)
    if change:
        assert result == 1
        assert message["valid"] is False and change in message["error"]
        assert "decision_bundle_id" not in message
    else:
        expected = json.loads((guardrail_review / "report.json").read_bytes())["review"]
        assert result == 0 and message["valid"] is True
        assert message["declared_reviewer"] == "simulation-reviewer"
        assert message["guardrails"][0]["rate"] == "2%"
        for field in ("analysis_bundle_id", "decision_bundle_id"):
            assert message[field] == expected[field]
    assert list(tmp_path.iterdir()) == [path]
