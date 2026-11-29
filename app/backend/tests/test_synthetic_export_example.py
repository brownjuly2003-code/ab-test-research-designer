from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.interop import (
    extract_content_bindings,
    read_openlineage_bindings,
    read_ro_crate_bindings,
)

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/run_synthetic_export.py"


def test_synthetic_export_runs_real_cli_outside_repo_with_isolated_storage(tmp_path):
    output = tmp_path / "synthetic export"
    foreign_database = tmp_path / "foreign.sqlite3"
    foreign_database.write_bytes(b"preserve unrelated workspace")
    environment = os.environ.copy()
    environment["AB_DATABASE_URL"] = "postgresql://invalid.invalid/unused"
    environment["AB_DB_PATH"] = str(foreign_database)
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--output-dir", str(output)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report == json.loads(completed.stdout)
    assert report["evidence_kind"] == "SIMULATED / MODELLED"
    assert report["valid"] is True
    assert "review" not in report
    assert not (output / "decision.tmk").exists()
    archive = output / "synthetic.tmk"
    assert verify_bundle(archive)["valid"] is True
    with zipfile.ZipFile(archive) as bundle:
        run = json.loads(bundle.read("run/run.json"))
        assert run["extensions"]["trialmark.aggregate-binary"]["evidence_type"] == "synthetic"
        sources = [name for name in bundle.namelist() if name.startswith("sources/")]
        source = json.loads(bundle.read(sources[0]))
        assert source["extensions"]["trialmark.aggregate-binary"]["partner_approved"] is False
    bindings = extract_content_bindings(archive)
    assert read_openlineage_bindings((output / "openlineage.json").read_bytes()) == bindings
    assert read_ro_crate_bindings((output / "ro-crate-metadata.json").read_bytes()) == bindings
    for name, digest in report["artifacts"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
    assert (output / "workspace.sqlite3").is_file()
    assert foreign_database.read_bytes() == b"preserve unrelated workspace"


def test_synthetic_export_refuses_existing_destination_without_writing(tmp_path):
    output = tmp_path / "existing"
    output.mkdir()
    sentinel = output / "report.json"
    sentinel.write_bytes(b"keep")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--output-dir", str(output)],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert completed.returncode == 1
    assert json.loads(completed.stdout)["valid"] is False
    assert list(output.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"keep"


def test_modelled_hold_review_is_bound_to_analysis_and_exported(tmp_path):
    output = tmp_path / "review"
    completed = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--output-dir", str(output),
            "--modelled-hold-review",
        ],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report == json.loads((output / "report.json").read_text(encoding="utf-8"))
    analysis = verify_bundle(output / "synthetic.tmk")
    decision = verify_bundle(output / "decision.tmk")
    assert analysis["valid"] is True
    assert decision["valid"] is True
    assert report["review"] == {
        "verdict": "hold",
        "analysis_bundle_id": analysis["bundle_id"],
        "decision_bundle_id": decision["bundle_id"],
        "decision_archive": "decision.tmk",
    }
    with zipfile.ZipFile(output / "decision.tmk") as archive:
        envelope = json.loads(archive.read("decision/statement.dsse.json"))
    assert envelope["signatures"] == []
    statement = json.loads(base64.b64decode(envelope["payload"], validate=True))
    assert statement["predicate"]["human_verdict"] == "hold"
    assert statement["predicate"]["cites_bundle_id"] == analysis["bundle_id"]
    assert "SIMULATED / MODELLED" in statement["predicate"]["rationale"]
    bindings = extract_content_bindings(output / "decision.tmk")
    assert read_openlineage_bindings((output / "openlineage.json").read_bytes()) == bindings
    assert read_ro_crate_bindings((output / "ro-crate-metadata.json").read_bytes()) == bindings
    review = (output / "review.md").read_text(encoding="utf-8")
    assert "SIMULATED / MODELLED" in review
    assert "[Analysis](synthetic.tmk)" in review
    assert "[Hold decision](decision.tmk)" in review
    assert analysis["bundle_id"] in review
    assert decision["bundle_id"] in review
    for name, digest in report["artifacts"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
