import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from shutil import copyfile
from typing import Any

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


def passed_summary(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(SUCCESS_PREFIX)
    summary = json.loads(result.stdout.removeprefix(SUCCESS_PREFIX))
    assert isinstance(summary, dict)
    return summary


def test_no_source_argument_uses_the_fixture(tmp_path: Path) -> None:
    summary = passed_summary(run_verification(tmp_path))

    assert summary["counts"]["projects"] == 2


@pytest.mark.parametrize("signed", [False, True])
def test_fixture_restores_through_workspace_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signed: bool) -> None:
    output = tmp_path / "workspace.json"
    result = run_verification(tmp_path, "--fixture", "--output", str(output), signed=signed)
    summary = passed_summary(result)
    archive = output.read_bytes()
    assert summary["signature_verified"] is signed
    assert summary["api_schema_valid"] is True
    assert "API schema" not in result.stderr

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


def test_explicit_empty_output_path_is_rejected(tmp_path: Path) -> None:
    result = run_verification(tmp_path, "--fixture", "--output", "")

    assert result.returncode == 2
    assert "--output cannot be empty" in result.stderr
    assert SUCCESS_PREFIX not in result.stdout
    assert not (tmp_path / "archive").exists()


@pytest.mark.parametrize("directory", [True, False], ids=["directory", "file-as-parent"])
def test_invalid_output_path_preserves_existing_files(tmp_path: Path, directory: bool) -> None:
    folder = tmp_path / "backups"
    folder.mkdir()
    previous = folder / "previous.json"
    previous.write_bytes(b"previous backup")
    output = folder if directory else previous / "next.json"

    result = run_verification(tmp_path, "--fixture", "--output", str(output))

    assert result.returncode == 1
    assert "Workspace backup verification failed" in result.stderr
    assert ("expected an output file" if directory else "cannot create") in result.stderr
    assert str(output) in result.stderr
    assert "Traceback" not in result.stderr
    assert SUCCESS_PREFIX not in result.stdout
    assert previous.read_bytes() == b"previous backup"
    assert list(folder.iterdir()) == [previous]
    assert not list(tmp_path.glob(".workspace-*.tmp"))


@pytest.mark.parametrize("mode", ["rb", "r+b"], ids=["reader", "writer"])
def test_replacing_an_open_backup_preserves_the_original_bytes(tmp_path: Path, mode: str) -> None:
    output = tmp_path / "latest.json"
    output.write_bytes(b"previous backup")
    with output.open(mode) as handle:
        if os.name == "nt" and mode == "r+b":
            import msvcrt

            # A writer can also deny the initial SQLite header check.
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        result = run_verification(tmp_path, "--fixture", "--output", str(output))
        assert handle.read() == b"previous backup"

    # Windows refuses replacement until the other handle closes.
    if os.name == "nt":
        assert result.returncode == 1
        assert "Workspace backup verification failed" in result.stderr
        assert ("cannot inspect" if mode == "r+b" else "cannot replace") in result.stderr
        assert str(output) in result.stderr
        assert "Traceback" not in result.stderr
        assert SUCCESS_PREFIX not in result.stdout
        assert output.read_bytes() == b"previous backup"
        assert not list(tmp_path.glob(".workspace-*.tmp"))
        result = run_verification(tmp_path, "--fixture", "--output", str(output))

    summary = passed_summary(result)
    assert json.loads(output.read_bytes())["integrity"]["checksum_sha256"] == summary["checksum_sha256"]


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


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"], ids=["database", "wal", "shm", "journal"])
def test_fixture_cannot_replace_another_sqlite_database_or_its_sidecars(tmp_path: Path, suffix: str) -> None:
    live = tmp_path / "working copy"
    with closing(sqlite3.connect(live)) as connection, connection:
        connection.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO projects VALUES ('preserve this project')")
    original = live.read_bytes()
    output = live.with_name(live.name + suffix)

    result = run_verification(tmp_path, "--fixture", "--output", str(output))

    assert result.returncode != 0
    assert "SQLite database" in result.stderr
    assert SUCCESS_PREFIX not in result.stdout
    assert live.read_bytes() == original
    if suffix:
        assert not output.exists()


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
    assert summary["api_schema_valid"] is True
    assert json.loads(output.read_text(encoding="utf-8"))["integrity"]["counts"] == summary["counts"]
    assert source.read_bytes() == original
    assert list((tmp_path / "scratch").iterdir()) == []


def test_existing_workspace_restores_archived_and_active_projects(tmp_path: Path) -> None:
    fixture = passed_summary(run_verification(tmp_path, "--fixture"))
    source = Path(fixture["source_db"])
    archived_at = "2026-12-24T10:30:00+00:00"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("UPDATE projects SET archived_at = ? WHERE last_analysis_run_id IS NOT NULL", (archived_at,))

    summary = passed_summary(run_verification(tmp_path, "--db-path", str(source)))

    assert summary["counts"] == fixture["counts"]
    restored = Path(summary["artifacts"]) / "restored.sqlite3"
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("SELECT project_name, archived_at FROM projects ORDER BY project_name").fetchall() == [
            ("Fixture checkout v2", archived_at),
            ("Fixture pricing", None),
        ]


def test_signed_backup_preserves_integral_versions_from_a_text_column(tmp_path: Path) -> None:
    source = Path(passed_summary(run_verification(tmp_path, "--fixture"))["source_db"])
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("ALTER TABLE projects RENAME COLUMN payload_schema_version TO old_version")
        connection.execute("ALTER TABLE projects ADD COLUMN payload_schema_version TEXT NOT NULL DEFAULT '1.0'")
        connection.execute(
            "UPDATE projects SET payload_schema_version='9007199254740993.00' WHERE last_analysis_run_id IS NOT NULL"
        )
    original = source.read_bytes()

    summary = passed_summary(run_verification(tmp_path, "--db-path", str(source)))

    assert summary["signature_verified"] is True
    assert summary["api_schema_valid"] is True
    assert source.read_bytes() == original
    artifacts = Path(summary["artifacts"])
    bundle = json.loads((artifacts / "workspace-backup.json").read_bytes())
    assert sorted(row["payload_schema_version"] for row in bundle["projects"]) == ["1.0", "9007199254740993.00"]
    with closing(sqlite3.connect(artifacts / "restored.sqlite3")) as connection:
        versions = connection.execute("SELECT payload_schema_version FROM projects ORDER BY payload_schema_version")
        assert versions.fetchall() == [(1,), (9007199254740993,)]


@pytest.mark.parametrize("existing_backup", [True, False])
@pytest.mark.parametrize("update,reason", [
    (
        "UPDATE projects SET last_analysis_run_id='missing-run' WHERE last_analysis_run_id IS NOT NULL",
        "last_analysis_run_id",
    ),
    ("""UPDATE analysis_runs SET analysis_json='{"analysis":"private result'""", "invalid JSON"),
    ("""UPDATE analysis_runs SET analysis_json='"private result"'""", "analysis_runs"),
    ("UPDATE projects SET payload_json='null' WHERE last_analysis_run_id IS NOT NULL", "projects"),
    ("""UPDATE project_revisions SET payload_json='["private result"]' WHERE source='update'""", "project_revisions"),
    *[
        (f"UPDATE projects SET payload_schema_version={value} WHERE last_analysis_run_id IS NOT NULL",
         "payload_schema_version")
        for value in ("1.5", "'private result'", "1e20")
    ],
    (
        """UPDATE projects SET payload_json='{"private result":""" + "9" * (sys.get_int_max_str_digits() + 1)
        + "}' WHERE last_analysis_run_id IS NOT NULL",
        "JSON limit",
    ),
    # A record may decode but exceed the encoder's limit once wrapped in the
    # bundle for checksumming. The boundary depends on the Python version.
    *[
        (
            """UPDATE analysis_runs SET analysis_json='{"private result":""" + "[" * depth + "0" + "]" * depth + "}'",
            "JSON limit",
        )
        for depth in (4000, 1100, 2996, 11000)
    ],
    (
        """UPDATE projects SET payload_json='{"metrics":{"guardrail_metrics":["payment_error_rate"]},"private result":"""
        + "[" * 11000 + "0" + "]" * 11000 + "}' WHERE last_analysis_run_id IS NOT NULL",
        "JSON limit",
    ),
    ("""UPDATE analysis_runs SET analysis_json='{"private result":[1e309]}'""", "non-finite"),
    ("UPDATE analysis_runs SET analysis_json = CAST('private result' || X'FF' AS TEXT)", "invalid UTF-8"),
    ("UPDATE analysis_runs SET analysis_json = CAST('private result' AS BLOB)", "binary data"),
    (
        "UPDATE projects SET payload_json = CAST('private result' || X'FF' AS TEXT) WHERE last_analysis_run_id IS NOT NULL",
        "invalid UTF-8",
    ),
], ids=[
    "missing-run", "malformed-json", "string-analysis", "null-project", "array-revision",
    "fractional-version", "text-version", "overflow-version",
    "oversized-integer", "deeply-nested", "nested-serialization", "nested-checksum-313", "nested-checksum-314",
    "nested-migration", "non-finite", "invalid-text", "binary-data", "migration-text",
])
def test_failed_restore_keeps_the_destination_unchanged(
    tmp_path: Path, existing_backup: bool, update: str, reason: str,
) -> None:
    fixture = passed_summary(run_verification(tmp_path, "--fixture"))
    source = Path(fixture["source_db"])
    previous = (Path(fixture["artifacts"]) / "workspace-backup.json").read_bytes()
    output_dir = tmp_path / "backups"
    output_dir.mkdir()
    output = output_dir / "workspace.json"
    if existing_backup:
        output.write_bytes(previous)
    with closing(sqlite3.connect(source)) as connection, connection:
        assert connection.execute(update).rowcount == 1
    original = source.read_bytes()

    result = run_verification(tmp_path, "--db-path", str(source), "--output", str(output))

    assert result.returncode != 0
    assert reason in result.stderr
    assert "Keep the source database" in result.stderr
    assert "Traceback" not in result.stderr
    assert "private result" not in result.stderr
    assert SUCCESS_PREFIX not in result.stdout
    assert source.read_bytes() == original
    assert list(output_dir.iterdir()) == ([output] if existing_backup else [])
    if existing_backup:
        assert output.read_bytes() == previous


def test_deep_legacy_revision_keeps_live_wal_and_signed_backup_intact(tmp_path: Path) -> None:
    output = tmp_path / "latest.json"
    fixture = passed_summary(run_verification(tmp_path, "--fixture", "--output", str(output)))
    source = Path(fixture["source_db"])
    wal = source.with_name(source.name + "-wal")
    arguments = ("--db-path", str(source), "--output", str(output))
    nested = "[" * 11_000 + "0" + "]" * 11_000
    legacy = '{"metrics":{"guardrail_metrics":["payment_error_rate"]},"private result":' + nested + "}"
    with closing(sqlite3.connect(source)) as connection:
        assert connection.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        connection.execute("PRAGMA wal_autocheckpoint = 0")
        original, = connection.execute("SELECT payload_json FROM project_revisions WHERE source='update'").fetchone()
        update = "UPDATE project_revisions SET payload_json = ? WHERE source='update'"
        with connection:
            assert connection.execute(update, (legacy,)).rowcount == 1
        before = source.read_bytes(), wal.read_bytes(), output.read_bytes()

        result = run_verification(tmp_path, *arguments)

        assert result.returncode != 0
        assert "JSON limit for nesting" in result.stderr
        assert "private result" not in result.stderr and "Traceback" not in result.stderr
        assert (source.read_bytes(), wal.read_bytes(), output.read_bytes()) == before
        assert not list(tmp_path.glob(".workspace-*.tmp"))
        with connection:
            connection.execute(update, (original,))
        recovered = passed_summary(run_verification(tmp_path, *arguments))
        assert recovered["signature_verified"] is True
        assert recovered["counts"] == fixture["counts"]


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

        result = run_verification(tmp_path, "--db-path", str(source))
        summary = passed_summary(result)

        assert summary["api_schema_valid"] is False
        assert "API schema" in result.stderr
        assert "Keep the source database" in result.stderr
        assert "Legacy checkout" not in result.stderr
        assert "legacy-project" not in result.stderr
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
