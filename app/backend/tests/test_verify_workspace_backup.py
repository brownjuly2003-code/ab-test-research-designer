import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[3]
SUCCESS_PREFIX = "Workspace backup verification passed: "
SIGNING_KEY = "test-workspace-signing-key"


def run_verification(tmp_path: Path, *args: str, signed: bool = True) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "scripts" / "verify_workspace_backup.py"
    script.parent.mkdir(exist_ok=True)
    copyfile(ROOT_DIR / "scripts" / script.name, script)
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("AB_")}
    env.update(
        PYTHONPATH=str(ROOT_DIR),
        TMPDIR=str(scratch),
        TEMP=str(scratch),
        TMP=str(scratch),
    )
    if signed:
        env["AB_WORKSPACE_SIGNING_KEY"] = SIGNING_KEY
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )


def passed_summary(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(SUCCESS_PREFIX)
    return json.loads(result.stdout.removeprefix(SUCCESS_PREFIX))


def test_no_source_argument_uses_the_fixture(tmp_path: Path) -> None:
    summary = passed_summary(run_verification(tmp_path))

    assert summary["counts"]["projects"] == 2


@pytest.mark.parametrize("signed", [False, True])
def test_fixture_restores_through_workspace_api(tmp_path: Path, monkeypatch, signed: bool) -> None:
    output = tmp_path / "workspace.json"
    summary = passed_summary(run_verification(tmp_path, "--fixture", "--output", str(output), signed=signed))
    archive = output.read_bytes()
    assert summary["signature_verified"] is signed

    for key in list(os.environ):
        if key.startswith("AB_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("AB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    if signed:
        monkeypatch.setenv("AB_WORKSPACE_SIGNING_KEY", SIGNING_KEY)
    from app.backend.app.config import get_settings
    from app.backend.app.main import create_app

    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            headers = {"Content-Type": "application/json"}
            validation = client.post("/api/v1/workspace/validate", content=archive, headers=headers)
            assert validation.status_code == 200
            assert validation.json()["counts"] == summary["counts"]
            assert validation.json()["signature_verified"] is signed
            assert client.get("/api/v1/workspace/export").json()["projects"] == []
            imported = client.post("/api/v1/workspace/import", content=archive, headers=headers)
            assert imported.status_code == 200
            restored = client.get("/api/v1/workspace/export").json()
    finally:
        get_settings.cache_clear()

    assert restored["integrity"]["counts"] == summary["counts"]
    assert {project["project_name"] for project in restored["projects"]} == {"Fixture checkout v2", "Fixture pricing"}
    (run,) = restored["analysis_runs"]
    (event,) = restored["export_events"]
    checkout_revisions = {
        row["payload"]["project"]["project_name"]
        for row in restored["project_revisions"]
        if row["project_id"] == run["project_id"]
    }
    assert checkout_revisions == {"Fixture checkout", "Fixture checkout v2"}
    assert event["analysis_run_id"] == run["id"]
    assert event["project_id"] == run["project_id"]
    assert run["analysis"]["calculations"]["results"]["total_sample_size"] > 0
    assert run["analysis"]["advice"]["available"] is False


def test_explicit_empty_database_path_is_rejected(tmp_path: Path) -> None:
    result = run_verification(tmp_path, "--db-path", "")

    assert result.returncode == 2
    assert "--db-path cannot be empty" in result.stderr


def test_fixture_cannot_override_an_explicit_database_path(tmp_path: Path) -> None:
    source = tmp_path / "workspace.sqlite3"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
    original = source.read_bytes()

    result = run_verification(tmp_path, "--fixture", "--db-path", str(source), "--output", str(source))

    assert result.returncode == 2
    assert "not allowed with argument" in result.stderr
    assert source.read_bytes() == original


def test_missing_database_is_not_created(tmp_path: Path) -> None:
    source = tmp_path / "missing" / "workspace.sqlite3"
    output = tmp_path / "backup.json"

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert "existing workspace SQLite database" in result.stderr
    assert not source.parent.exists()
    assert not output.exists()


@pytest.mark.parametrize("foreign_schema", [False, True], ids=["empty-file", "foreign-database"])
def test_non_workspace_database_is_not_initialized(tmp_path: Path, foreign_schema: bool) -> None:
    source = tmp_path / "workspace.sqlite3"
    source.touch()
    if foreign_schema:
        with closing(sqlite3.connect(source)) as connection, connection:
            connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    original = source.read_bytes()
    output = tmp_path / "backup.json"

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert "existing workspace SQLite database" in result.stderr
    assert source.read_bytes() == original
    assert not output.exists()


@pytest.mark.parametrize("hard_link", [False, True], ids=["same-file", "hard-link"])
def test_output_cannot_overwrite_the_source_database(tmp_path: Path, hard_link: bool) -> None:
    fixture = passed_summary(run_verification(tmp_path, "--fixture"))
    source = Path(fixture["source_db"])
    original = source.read_bytes()
    output = source
    if hard_link:
        output = tmp_path / "source-alias.sqlite3"
        os.link(source, output)

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert "output path refers to the source database" in result.stderr
    assert source.read_bytes() == original
    assert output.read_bytes() == original


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_output_cannot_use_a_source_sidecar_path(tmp_path: Path, suffix: str) -> None:
    source = Path(passed_summary(run_verification(tmp_path, "--fixture"))["source_db"])
    original = source.read_bytes()
    output = source.with_name(source.name + suffix)
    assert not output.exists()

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert "output path refers to the source database" in result.stderr
    assert not output.exists()
    assert source.read_bytes() == original


def test_existing_workspace_preserves_the_fixture_bundle_contract(tmp_path: Path) -> None:
    fixture = passed_summary(run_verification(tmp_path, "--fixture"))
    source = Path(fixture["source_db"])
    original = source.read_bytes()
    output = tmp_path / "backup.json"

    summary = passed_summary(run_verification(tmp_path, "--db-path", str(source), "--output", str(output)))

    assert summary["counts"] == fixture["counts"] == {
        "projects": 2,
        "analysis_runs": 1,
        "export_events": 1,
        "project_revisions": 3,
    }
    assert summary["source_db"] == str(source)
    assert summary["signature_verified"] is True
    assert json.loads(output.read_text(encoding="utf-8"))["integrity"]["counts"] == summary["counts"]
    assert source.read_bytes() == original
    assert list((tmp_path / "scratch").iterdir()) == []


@pytest.mark.parametrize("existing_backup", [True, False])
def test_failed_restore_keeps_the_destination_unchanged(tmp_path: Path, existing_backup: bool) -> None:
    fixture = passed_summary(run_verification(tmp_path, "--fixture"))
    source = Path(fixture["source_db"])
    previous = (Path(fixture["artifacts"]) / "workspace-backup.json").read_bytes()
    output_dir = tmp_path / "backups"
    output_dir.mkdir()
    output = output_dir / "workspace.json"
    if existing_backup:
        output.write_bytes(previous)
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute(
            "UPDATE projects SET last_analysis_run_id='missing-run' WHERE last_analysis_run_id IS NOT NULL"
        )

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert "last_analysis_run_id" in result.stderr
    assert SUCCESS_PREFIX not in result.stdout
    assert list(output_dir.iterdir()) == ([output] if existing_backup else [])
    if existing_backup:
        assert output.read_bytes() == previous


def test_success_replaces_only_the_requested_backup_file(tmp_path: Path) -> None:
    output = tmp_path / "latest.json"
    first = passed_summary(run_verification(tmp_path, "--fixture", "--output", str(output)))
    previous = tmp_path / "previous.json"
    os.link(output, previous)

    second = passed_summary(run_verification(tmp_path, "--fixture", "--output", str(output)))

    assert first["checksum_sha256"] != second["checksum_sha256"]
    assert json.loads(previous.read_bytes())["integrity"]["checksum_sha256"] == first["checksum_sha256"]
    assert json.loads(output.read_bytes())["integrity"]["checksum_sha256"] == second["checksum_sha256"]


def test_existing_legacy_workspace_exports_uncheckpointed_wal(tmp_path: Path) -> None:
    source = tmp_path / "legacy workspace #1.sqlite3"
    with closing(sqlite3.connect(source)) as connection:
        assert connection.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        connection.execute("PRAGMA wal_autocheckpoint = 0")
        with connection:
            connection.execute(
                """CREATE TABLE projects (
                    id TEXT PRIMARY KEY,
                    project_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                "INSERT INTO projects VALUES (?, ?, ?, ?, ?)",
                (
                    "legacy-project",
                    "Legacy checkout",
                    '{"project":{"project_name":"Legacy checkout"}}',
                    "2026-03-07T10:00:00+00:00",
                    "2026-03-07T10:00:00+00:00",
                ),
            )
        wal = source.with_name(source.name + "-wal")
        original = source.read_bytes()
        original_wal = wal.read_bytes()

        summary = passed_summary(run_verification(tmp_path, "--db-path", str(source)))

        assert summary["counts"]["projects"] == 1
        assert summary["counts"]["project_revisions"] == 1
        assert source.read_bytes() == original
        assert wal.read_bytes() == original_wal
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)


def test_initialized_empty_workspace_is_valid(tmp_path: Path) -> None:
    source = Path(passed_summary(run_verification(tmp_path, "--fixture"))["source_db"])
    with closing(sqlite3.connect(source)) as connection, connection:
        for table in ("export_events", "analysis_runs", "project_revisions", "projects"):
            connection.execute(f"DELETE FROM {table}")

    summary = passed_summary(run_verification(tmp_path, "--db-path", str(source)))

    assert summary["counts"] == {"projects": 0, "analysis_runs": 0, "export_events": 0, "project_revisions": 0}
