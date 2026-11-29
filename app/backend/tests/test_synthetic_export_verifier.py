from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.backend.app.evidence.interop import export_openlineage, export_ro_crate

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/verify_synthetic_export.py"


@pytest.fixture(scope="module", params=[False, True], ids=["analysis", "hold"])
def exported(request, tmp_path_factory):
    output = tmp_path_factory.mktemp("synthetic-transfer") / "export"
    arguments = [
        sys.executable, str(ROOT / "scripts/run_synthetic_export.py"),
        "--output-dir", str(output),
    ]
    if request.param:
        arguments.append("--modelled-hold-review")
    completed = subprocess.run(arguments, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return output


def _copy_delivery(exported, tmp_path):
    report = json.loads((exported / "report.json").read_text(encoding="utf-8"))
    for name in ["report.json", *report["artifacts"]]:
        shutil.copyfile(exported / name, tmp_path / name)
    return report


def _verify(directory):
    environment = os.environ.copy()
    environment["AB_DATABASE_URL"] = "postgresql://invalid.invalid/unused"
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(directory)],
        cwd=directory, env=environment, capture_output=True, text=True, timeout=20,
    )


def test_transferred_files_verify_without_database_or_artifact_store(exported, tmp_path):
    report = _copy_delivery(exported, tmp_path)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    completed = _verify(tmp_path)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is True
    assert result["evidence_kind"] == "SIMULATED / MODELLED"
    assert result["review"] == ("hold" if "review" in report else "not_present")
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def _prepare_delivery(source, destination, cwd):
    environment = os.environ.copy()
    environment["AB_DATABASE_URL"] = "postgresql://invalid.invalid/unused"
    return subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/prepare_synthetic_delivery.py"),
            str(source), "--output-dir", str(destination),
        ],
        cwd=cwd, env=environment, capture_output=True, text=True, timeout=20,
    )


def test_prepared_delivery_contains_only_verified_portable_files(exported, tmp_path):
    destination = tmp_path / "delivery"
    before = {path.name: path.read_bytes() for path in exported.iterdir() if path.is_file()}
    completed = _prepare_delivery(exported, destination, tmp_path)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["valid"] is True
    report = json.loads((destination / "report.json").read_text(encoding="utf-8"))
    assert {path.name for path in destination.iterdir()} == {"report.json", *report["artifacts"]}
    assert all(path.is_file() for path in destination.iterdir())
    for path in destination.iterdir():
        assert path.read_bytes() == before[path.name]
    assert {path.name: path.read_bytes() for path in exported.iterdir() if path.is_file()} == before
    verified = _verify(destination)
    assert verified.returncode == 0, verified.stdout + verified.stderr


def test_delivery_refuses_existing_destination(exported, tmp_path):
    destination = tmp_path / "delivery"
    destination.mkdir()
    marker = destination / "report.json"
    marker.write_bytes(b"user-owned")
    completed = _prepare_delivery(exported, destination, tmp_path)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["valid"] is False
    assert list(destination.iterdir()) == [marker]
    assert marker.read_bytes() == b"user-owned"


def test_delivery_rejects_corruption_before_creating_destination(exported, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    _copy_delivery(exported, source)
    (source / "openlineage.json").write_bytes(b"corrupted")
    destination = tmp_path / "delivery"
    completed = _prepare_delivery(source, destination, tmp_path)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["valid"] is False
    assert not destination.exists()


@pytest.mark.parametrize("mutation", [
    "missing", "hash", "archive_rehashed", "mapping_rehashed", "outer_mapping_rehashed",
    "crate_rehashed", "label", "path", "duplicate", "omitted_hash", "benchmark",
])
def test_transfer_corruption_is_rejected(exported, tmp_path, mutation):
    report = _copy_delivery(exported, tmp_path)
    if mutation == "missing":
        (tmp_path / "openlineage.json").unlink()
    elif mutation == "hash":
        (tmp_path / "ro-crate-metadata.json").write_bytes(b"changed")
    elif mutation == "archive_rehashed":
        archive = tmp_path / "synthetic.tmk"
        archive.write_bytes(archive.read_bytes() + b"trailing corruption")
        report["artifacts"][archive.name] = hashlib.sha256(archive.read_bytes()).hexdigest()
    elif mutation in {"mapping_rehashed", "outer_mapping_rehashed"}:
        path = tmp_path / "openlineage.json"
        mapping = json.loads(path.read_text(encoding="utf-8"))
        if mutation == "mapping_rehashed":
            bindings = mapping["run"]["facets"]["trialmark_abx"]["contentBindings"]
            bindings["bundle"]["bundle_id"] = "sha256:" + "0" * 64
        else:
            mapping["outputs"][0]["name"] = "sha256:" + "0" * 64
        path.write_text(json.dumps(mapping), encoding="utf-8")
        report["artifacts"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    elif mutation == "crate_rehashed":
        path = tmp_path / "ro-crate-metadata.json"
        mapping = json.loads(path.read_text(encoding="utf-8"))
        mapping["@graph"][1]["identifier"] = "sha256:" + "0" * 64
        path.write_text(json.dumps(mapping), encoding="utf-8")
        report["artifacts"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    elif mutation == "omitted_hash":
        del report["artifacts"]["synthetic.tmk"]
    elif mutation == "benchmark":
        path = tmp_path / "synthetic.tmk"
        shutil.copyfile(
            ROOT / "app/backend/tests/fixtures/evidence/asos/bundles/d53f0e.tmk", path,
        )
        report["artifacts"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    elif mutation == "label":
        report["evidence_kind"] = "observed"
    elif mutation == "path":
        report["artifacts"]["../foreign.txt"] = "0" * 64
    if mutation == "duplicate":
        payload = json.dumps(report).replace('"valid": true', '"valid": true, "valid": true')
    else:
        payload = json.dumps(report)
    (tmp_path / "report.json").write_text(payload, encoding="utf-8")
    completed = _verify(tmp_path)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["valid"] is False
    if mutation == "benchmark":
        assert "synthetic source and run provenance" in json.loads(completed.stdout)["error"]


def test_review_cannot_claim_a_different_parent(exported, tmp_path):
    report = _copy_delivery(exported, tmp_path)
    if "review" not in report:
        report["review"] = {}
    else:
        report["review"]["analysis_bundle_id"] = "sha256:" + "0" * 64
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    completed = _verify(tmp_path)
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["valid"] is False


def test_decision_cannot_masquerade_as_an_analysis_only_delivery(tmp_path):
    original = tmp_path / "original"
    completed = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/run_synthetic_export.py"),
            "--output-dir", str(original), "--modelled-hold-review",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    archive = delivery / "synthetic.tmk"
    shutil.copyfile(original / "decision.tmk", archive)
    (delivery / "openlineage.json").write_bytes(export_openlineage(archive))
    (delivery / "ro-crate-metadata.json").write_bytes(export_ro_crate(archive))
    report = json.loads(completed.stdout)
    del report["review"]
    report["artifacts"] = {
        name: hashlib.sha256((delivery / name).read_bytes()).hexdigest()
        for name in ("synthetic.tmk", "openlineage.json", "ro-crate-metadata.json")
    }
    (delivery / "report.json").write_text(json.dumps(report), encoding="utf-8")
    verification = _verify(delivery)
    assert verification.returncode == 1, verification.stdout + verification.stderr
    assert "analysis" in json.loads(verification.stdout)["error"]
