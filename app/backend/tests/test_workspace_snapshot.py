import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.errors import ApiError
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository, _workspace
from app.backend.tests.test_projects_api import _analysis_payload, _payload


def check_export_during_project_creation(repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    original = repo.create_project(_payload("Before the backup"))
    backend = repo._backend
    transaction = backend._transaction
    created_during_read: list[str] = []

    @contextmanager
    def interleaved_transaction() -> Iterator[SimpleNamespace]:
        with transaction() as connection:
            def execute(sql: str, *args: object) -> Any:
                if sql.lstrip().startswith("SELECT id, project_id, analysis_json, created_at") and not created_during_read:
                    # The project list has been fetched. Commit a real project and
                    # its first revision on another connection before reading history.
                    created_during_read.append(repo.create_project(_payload("During the backup"))["id"])
                return connection.execute(sql, *args)

            yield SimpleNamespace(execute=execute)

    with monkeypatch.context() as scoped:
        # Restore the instance dictionary exactly. Restoring a bound method with
        # setattr shadows the class method for later users of this shared backend.
        scoped.setitem(vars(backend), "_transaction", interleaved_transaction)
        bundle = repo.export_workspace()

    (new_id,) = created_during_read
    assert repo.get_project(new_id) is not None
    project_ids = {row["id"] for row in bundle["projects"]}
    assert original["id"] in project_ids
    assert new_id not in project_ids
    assert new_id not in {row["project_id"] for row in bundle["project_revisions"]}
    assert repo.validate_workspace_bundle(bundle)["status"] == "valid"


def test_sqlite_workspace_export_reads_one_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = ProjectRepository(f"sqlite:///{tmp_path / 'snapshot.sqlite3'}")
    check_export_during_project_creation(repo, monkeypatch)


def check_restore_preserves_tied_project_pages(source: ProjectRepository, target: ProjectRepository) -> None:
    for index in range(12):
        project = source.create_project(_payload(f"Restored design {index}"))
        if index % 3 == 0:
            source.archive_project(project["id"])
    timestamp = "2026-12-05T10:00:00+00:00"
    with source._backend._transaction() as connection:
        connection.execute("UPDATE projects SET created_at = ?, updated_at = ?", (timestamp, timestamp))

    bundle = source.export_workspace(api_format=True)
    assert target.import_workspace(bundle)["imported_projects"] == 12
    restored = target.export_workspace(api_format=True)
    assert {row["id"] for row in restored["projects"]}.isdisjoint(row["id"] for row in bundle["projects"])

    for offset in (0, 4, 8):
        page = {"status": "all", "sort_by": "created_at", "limit": 4, "offset": offset}
        before = source.query_projects(**page)["projects"]
        after = target.query_projects(**page)["projects"]
        assert [(row["project_name"], row["is_archived"]) for row in after] == [
            (row["project_name"], row["is_archived"]) for row in before
        ]


def test_workspace_restore_preserves_tied_project_pages(tmp_path: Path) -> None:
    source = ProjectRepository(str(tmp_path / "source.sqlite3"))
    target = ProjectRepository(str(tmp_path / "restored.sqlite3"))
    check_restore_preserves_tied_project_pages(source, target)


def check_restore_preserves_tied_history(
    source: ProjectRepository, target: ProjectRepository, monkeypatch: pytest.MonkeyPatch, legacy_link: bool,
) -> None:
    project_id = source.create_project(_payload("Before editing"))["id"]
    source.update_project(project_id, _payload("After editing"))
    for duration, export_format in [(7, "markdown"), (14, "html"), (21, "pdf")]:
        analysis = _analysis_payload(
            total_sample_size=duration * 1000,
            estimated_duration_days=duration,
            executive_summary=f"Plan for {duration} days",
            warning_codes=[],
        )
        run_id = source.record_analysis(project_id, analysis)["last_analysis_run_id"]
        source.record_export(project_id, export_format, run_id)

    timestamp = "2026-12-05T10:00:00+00:00"
    with source._backend._transaction() as connection:
        for table in ("analysis_runs", "export_events", "project_revisions"):
            connection.execute(f"UPDATE {table} SET created_at = ? WHERE project_id = ?", (timestamp, project_id))
        connection.execute(
            "UPDATE projects SET last_analysis_at = ?, last_analysis_run_id = ? WHERE id = ?",
            (timestamp, None if legacy_link else run_id, project_id),
        )

    original_history = source.get_project_history(project_id)
    original_revisions = source.get_project_revisions(project_id)["revisions"]
    original_latest = source.get_latest_analysis_run(project_id)
    bundle = source.export_workspace(api_format=True)

    # Unsorted fresh IDs would reverse each tied group's order deterministically.
    fresh_ids = iter(UUID(int=value) for value in range(16, 0, -1))
    monkeypatch.setattr(_workspace, "uuid", SimpleNamespace(uuid4=lambda: next(fresh_ids)))
    assert target.import_workspace(bundle)["status"] == "imported"

    restored_project, = target.list_projects()
    restored_id = restored_project["id"]
    restored_history = target.get_project_history(restored_id)
    restored_revisions = target.get_project_revisions(restored_id)["revisions"]
    restored_latest = target.get_latest_analysis_run(restored_id)
    assert restored_id != project_id
    assert restored_latest["summary"] == original_latest["summary"]
    assert restored_project["last_analysis_run_id"] == (None if legacy_link else restored_latest["id"])

    for history_key, original_rows, restored_rows in (
        ("summary", original_history["analysis_runs"], restored_history["analysis_runs"]),
        ("source", original_revisions, restored_revisions),
        ("format", original_history["export_events"], restored_history["export_events"]),
    ):
        assert [row[history_key] for row in restored_rows] == [row[history_key] for row in original_rows]
        assert {row["created_at"] for row in restored_rows} == {timestamp}
        assert {row["project_id"] for row in restored_rows} == {restored_id}
        assert {row["id"] for row in restored_rows}.isdisjoint(row["id"] for row in original_rows)

    run_ids = {
        old["id"]: new["id"]
        for old, new in zip(original_history["analysis_runs"], restored_history["analysis_runs"], strict=True)
    }
    assert [event["analysis_run_id"] for event in restored_history["export_events"]] == [
        run_ids[event["analysis_run_id"]] for event in original_history["export_events"]
    ]

    reexported = target.export_workspace(api_format=True)
    for section, data_key in (("analysis_runs", "analysis"), ("project_revisions", "payload")):
        assert [row[data_key] for row in reexported[section]] == [row[data_key] for row in bundle[section]]


@pytest.mark.parametrize("legacy_link", [False, True], ids=["linked", "legacy"])
def test_workspace_restore_preserves_tied_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy_link: bool,
) -> None:
    source = ProjectRepository(f"sqlite:///{tmp_path / 'source.sqlite3'}")
    target = ProjectRepository(f"sqlite:///{tmp_path / 'restored.sqlite3'}")
    check_restore_preserves_tied_history(source, target, monkeypatch, legacy_link)


type WorkspaceImportCase = tuple[ProjectRepository, dict[str, Any], TestClient]


@pytest.fixture
def workspace_import_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[WorkspaceImportCase]:
    source = ProjectRepository(str(tmp_path / "source.sqlite3"))
    project_id = source.create_project(_payload("Analyzed"))["id"]
    source.create_project(_payload("No analysis"))
    analysis = _analysis_payload(
        total_sample_size=120, estimated_duration_days=4, executive_summary="Saved report", warning_codes=[],
    )
    run_id = source.record_analysis(project_id, analysis)["last_analysis_run_id"]
    source.record_export(project_id, "pdf", run_id)
    bundle = source.export_workspace(api_format=True)
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "target.sqlite3"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            yield source, bundle, client
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("section,field,value", [
    ("projects", "payload", None),
    ("analysis_runs", "analysis", "private result"),
    ("project_revisions", "payload", ["private result"]),
])
def test_workspace_rejects_non_object_records_before_writing(
    workspace_import_case: WorkspaceImportCase, section: str, field: str, value: object,
) -> None:
    _, bundle, _ = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    bundle["schema_version"] = 1
    del bundle["integrity"]
    bundle[section][0][field] = value

    for operation in (repository.validate_workspace_bundle, repository.import_workspace):
        with pytest.raises(ApiError, match=section) as failure:
            operation(bundle)
        assert "private result" not in failure.value.detail
    assert repository.get_diagnostics_summary()["projects_total"] == 0


def test_workspace_export_keeps_legacy_payload_out_of_errors_and_logs(
    workspace_import_case: WorkspaceImportCase, caplog: pytest.LogCaptureFixture,
) -> None:
    _, _, client = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    repository.create_project({"project": {"project_name": "Private legacy title"}})

    response = client.get("/api/v1/workspace/export")

    assert "Private legacy title" not in response.text
    assert response.status_code == 409
    assert response.json()["error_code"] == "workspace_export_incompatible"
    assert "source database" in response.json()["detail"]
    events = [getattr(record, "fields", {}) for record in caplog.records]
    assert any(event.get("error_code") == "workspace_export_incompatible" for event in events)
    assert "Private legacy title" not in str(events)
    assert repository.export_workspace()["projects"][0]["project_name"] == "Private legacy title"


@pytest.mark.parametrize("table,column", [
    ("projects", "payload_json"),
    ("project_revisions", "payload_json"),
    ("analysis_runs", "analysis_json"),
])
@pytest.mark.parametrize("malformed", [
    '{"private":"unfinished record',
    '{"unfinished record":' + "9" * (sys.get_int_max_str_digits() + 1) + "}",
    '{"unfinished record":' + "[" * 4000 + "0" + "]" * 4000 + "}",
], ids=["truncated", "oversized-integer", "deeply-nested"])
def test_workspace_export_rejects_malformed_stored_json(
    workspace_import_case: WorkspaceImportCase, table: str, column: str, malformed: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, bundle, client = workspace_import_case
    assert client.post("/api/v1/workspace/import", json=bundle).status_code == 200
    repository = ProjectRepository(get_settings().db_path)
    with repository._transaction() as connection:
        row = connection.execute(f"SELECT id, {column} FROM {table} LIMIT 1").fetchone()
        update = f"UPDATE {table} SET {column} = ? WHERE id = ?"
        connection.execute(update, (malformed, row["id"]))

    response = client.get("/api/v1/workspace/export")

    assert response.status_code == 409, response.text
    assert response.headers["X-Error-Code"] == "workspace_export_incompatible"
    assert "source database" in response.json()["detail"]
    assert "unfinished record" not in response.text
    assert "unfinished record" not in caplog.text
    assert "unfinished record" not in str([getattr(record, "fields", {}) for record in caplog.records])
    # Startup also decodes designs when checking for legacy guardrails.
    repository.close()
    repository = ProjectRepository(get_settings().db_path)
    with repository._transaction() as connection:
        saved = connection.execute(f"SELECT {column} FROM {table} WHERE id = ?", (row["id"],)).fetchone()
        assert saved[column] == malformed
        connection.execute(update, (row[column], row["id"]))
    recovered = client.get("/api/v1/workspace/export")
    assert recovered.status_code == 200
    assert recovered.json()["integrity"]["counts"] == bundle["integrity"]["counts"]


@pytest.mark.parametrize("table,column,storage", [
    ("projects", "project_name", "TEXT"),
    ("project_revisions", "payload_json", "TEXT"),
    ("analysis_runs", "analysis_json", "TEXT"),
    ("export_events", "format", "TEXT"),
    ("projects", "project_name", "BLOB"),
])
def test_workspace_export_keeps_invalid_sqlite_text_out_of_logs(
    workspace_import_case: WorkspaceImportCase, table: str, column: str, storage: str, caplog: pytest.LogCaptureFixture,
) -> None:
    _, bundle, client = workspace_import_case
    assert client.post("/api/v1/workspace/import", json=bundle).status_code == 200
    repository = ProjectRepository(get_settings().db_path)
    # Even a BLOB that happens to decode as UTF-8 must not silently become a string.
    damaged = b"unfinished record\xff" if storage == "TEXT" else b"unfinished record"
    with repository._transaction() as connection:
        row = connection.execute(f"SELECT id, {column} FROM {table} LIMIT 1").fetchone()
        update = f"UPDATE {table} SET {column} = ? WHERE id = ?"
        connection.execute(f"UPDATE {table} SET {column} = CAST(? AS {storage}) WHERE id = ?", (damaged, row["id"]))

    response = client.get("/api/v1/workspace/export")

    assert response.status_code == 409
    assert response.headers["X-Error-Code"] == "workspace_export_incompatible"
    assert "unfinished record" not in response.text
    assert "unfinished record" not in caplog.text
    assert "unfinished record" not in str([getattr(record, "fields", {}) for record in caplog.records])
    with repository._transaction() as connection:
        saved = connection.execute(f"SELECT CAST({column} AS BLOB) FROM {table} WHERE id = ?", (row["id"],)).fetchone()
        assert saved[0] == damaged
        connection.execute(update, (row[column], row["id"]))
    recovered = client.get("/api/v1/workspace/export")
    assert recovered.status_code == 200
    assert recovered.json()["integrity"]["counts"] == bundle["integrity"]["counts"]


@pytest.mark.parametrize("value", [float("nan"), "1e309"], ids=["nan", "overflow-string"])
def test_workspace_export_never_replaces_nonfinite_numbers_with_null(
    workspace_import_case: WorkspaceImportCase, value: float | str,
) -> None:
    _, bundle, client = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    project = repository.create_project(_payload("Private project"))
    analysis = bundle["analysis_runs"][0]["analysis"]
    analysis["calculations"]["calculation_summary"]["baseline_value"] = value
    repository.record_analysis(project["id"], analysis)
    with repository._transaction() as connection:
        original = connection.execute("SELECT analysis_json FROM analysis_runs").fetchone()[0]

    response = client.get("/api/v1/workspace/export")

    assert response.status_code == 409
    assert response.headers["X-Error-Code"] == "workspace_export_incompatible"
    assert "Private project" not in response.text
    with repository._transaction() as connection:
        saved = connection.execute("SELECT analysis_json FROM analysis_runs").fetchone()[0]
    assert saved == original


@pytest.mark.parametrize("update,error_code", [
    (
        "UPDATE projects SET last_analysis_run_id = 'missing' WHERE last_analysis_run_id IS NOT NULL",
        "workspace_project_unknown_analysis_run",
    ),
    (
        "UPDATE export_events SET project_id = (SELECT id FROM projects WHERE last_analysis_run_id IS NULL)",
        "workspace_export_unknown_analysis_run",
    ),
    (
        "UPDATE projects SET payload_schema_version = '0-1' WHERE last_analysis_run_id IS NOT NULL",
        "workspace_export_incompatible",
    ),
], ids=["missing-run", "export-from-another-project", "invalid-version-text"])
def test_workspace_export_rejects_history_that_cannot_be_restored(
    workspace_import_case: WorkspaceImportCase, update: str, error_code: str,
) -> None:
    _, bundle, client = workspace_import_case
    assert client.post("/api/v1/workspace/import", json=bundle).status_code == 200
    repository = ProjectRepository(get_settings().db_path)
    with repository._transaction() as connection:
        assert connection.execute(update).rowcount == 1

    response = client.get("/api/v1/workspace/export")

    assert response.status_code == 409
    assert response.json()["error_code"] == error_code
    assert "projects" not in response.json()
    assert repository.export_workspace()["integrity"]["counts"] == {
        "projects": 2, "analysis_runs": 1, "export_events": 1, "project_revisions": 2,
    }


def assert_rejected_before_restore(client: TestClient, bundle: dict[str, Any], error_code: str) -> None:
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)
        assert response.status_code == 400, response.text
        assert response.json()["error_code"] == error_code
    assert client.get("/api/v1/projects").json()["total"] == 0


def check_workspace_project_version_bounds(source: ProjectRepository, client: TestClient, bits: int) -> None:
    bundle = source.export_workspace(api_format=True)
    first, second = bundle["projects"]
    limit = 1 << (bits - 1)
    for version in (-limit - 1, limit):
        second["payload_schema_version"] = version
        bundle["integrity"] = source._build_workspace_integrity(bundle)
        assert_rejected_before_restore(client, bundle, "workspace_project_version_invalid")

    first["payload_schema_version"] = -limit
    second["payload_schema_version"] = limit - 1
    bundle["integrity"] = source._build_workspace_integrity(bundle)
    assert client.post("/api/v1/workspace/validate", json=bundle).status_code == 200
    assert client.post("/api/v1/workspace/import", json=bundle).status_code == 200
    restored = client.get("/api/v1/workspace/export").json()
    assert sorted(p["payload_schema_version"] for p in restored["projects"]) == [-limit, limit - 1]


def test_sqlite_workspace_project_version_bounds(workspace_import_case: WorkspaceImportCase) -> None:
    source, _, client = workspace_import_case
    check_workspace_project_version_bounds(source, client, 64)


@pytest.mark.parametrize("invalid", [None, True, 1.5, "private result", "1.0000000000000001", "1 .0", 2**63])
def test_local_workspace_project_versions_preserve_legacy_defaults(
    workspace_import_case: WorkspaceImportCase, invalid: object,
) -> None:
    _, bundle, _ = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    bundle["schema_version"] = 1
    del bundle["integrity"]
    first, second = bundle["projects"]
    del first["payload_schema_version"]
    second["payload_schema_version"] = invalid
    for operation in (repository.validate_workspace_bundle, repository.import_workspace):
        with pytest.raises(ApiError, match="payload_schema_version") as failure:
            operation(bundle)
        assert failure.value.error_code == "workspace_project_version_invalid"
        assert "private result" not in failure.value.detail
    assert repository.get_diagnostics_summary()["projects_total"] == 0
    second["payload_schema_version"] = "2"
    repository.import_workspace(bundle)
    restored = repository.export_workspace()
    assert sorted(p["payload_schema_version"] for p in restored["projects"]) == [1, 2]


def test_workspace_rejects_boolean_project_version_before_coercion(workspace_import_case: WorkspaceImportCase) -> None:
    source, bundle, client = workspace_import_case
    bundle["projects"][0]["payload_schema_version"] = True
    bundle["integrity"] = source._build_workspace_integrity(bundle)
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", "projects", 0, "payload_schema_version"]
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("field", ["schema_version", "projects", "analysis_runs", "export_events", "project_revisions"])
def test_workspace_rejects_boolean_metadata(workspace_import_case: WorkspaceImportCase, field: str) -> None:
    _, bundle, client = workspace_import_case
    if field == "schema_version":
        bundle[field] = True
        del bundle["integrity"]
        location = ["body", field]
    else:
        bundle["integrity"]["counts"][field] = True
        location = ["body", "integrity", "counts", field]
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == location
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("field,code", [
    ("schema_version", "workspace_schema_unsupported"),
    ("analysis_runs", "workspace_integrity_counts_mismatch"),
])
@pytest.mark.parametrize("invalid", [True, 1.5, None, "private value"])
def test_local_workspace_rejects_inexact_metadata(
    workspace_import_case: WorkspaceImportCase, field: str, code: str, invalid: object,
) -> None:
    _, bundle, _ = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    if field == "schema_version":
        bundle[field] = invalid
        del bundle["integrity"]
    else:
        assert bundle["integrity"]["counts"][field] == 1
        bundle["integrity"]["counts"][field] = invalid
    for operation in (repository.validate_workspace_bundle, repository.import_workspace):
        with pytest.raises(ApiError) as failure:
            operation(bundle)
        assert failure.value.error_code == code
        assert "private value" not in failure.value.detail
    assert repository.get_diagnostics_summary()["projects_total"] == 0


@pytest.mark.parametrize("field,code", [
    ("integrity", "workspace_integrity_required"),
    ("counts", "workspace_integrity_counts_mismatch"),
])
def test_local_workspace_rejects_malformed_integrity_blocks(
    workspace_import_case: WorkspaceImportCase, field: str, code: str,
) -> None:
    _, bundle, _ = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    if field == "integrity":
        bundle["integrity"] = []
    else:
        bundle["integrity"]["counts"] = None
    with pytest.raises(ApiError) as failure:
        repository.import_workspace(bundle)
    assert failure.value.error_code == code
    assert repository.get_diagnostics_summary()["projects_total"] == 0


@pytest.mark.parametrize("path,token", [
    (("schema_version",), "1.0000000000000001"),
    (("projects", 1, "payload_schema_version"), "9007199254740993.0"),
    (("projects", 1, "payload_schema_version"), "1.0000000000000001"),
    (("projects", 1, "payload_schema_version"), "1e-400"),
    (("projects", 1, "payload_schema_version"), "1e-99999999999999999999"),
    (("integrity", "counts", "analysis_runs"), "1.0000000000000001"),
])
def test_workspace_rejects_metadata_rounded_to_integers_by_json(
    workspace_import_case: WorkspaceImportCase, path: tuple[str | int, ...], token: str,
) -> None:
    _, bundle, client = workspace_import_case
    if path[0] != "integrity":
        bundle["schema_version"] = 1
        del bundle["integrity"]
    target: Any = bundle
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = "numeric-token"
    raw = json.dumps(bundle).replace('"numeric-token"', token)
    for endpoint in ("validate", "import"):
        response = client.post(
            f"/api/v1/workspace/{endpoint}", content=raw, headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422
        assert response.headers["X-Error-Code"] == "validation_error"
        error, = response.json()["detail"]
        assert error["loc"] == ["body", *path]
        assert "input" not in error and token not in response.text
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("path,value", [
    (("schema_version",), "0__3"),
    (("projects", 1, "payload_schema_version"), "0-1"),
    (("projects", 1, "payload_schema_version"), "+00-2.0"),
    (("integrity", "counts", "projects"), "0__2"),
])
def test_workspace_rejects_malformed_integer_strings(
    workspace_import_case: WorkspaceImportCase, path: tuple[str | int, ...], value: str,
) -> None:
    source, bundle, client = workspace_import_case
    target: Any = bundle
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    if path[0] != "integrity":
        bundle["integrity"] = source._build_workspace_integrity(bundle)
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)
        assert response.status_code == 422
        error, = response.json()["detail"]
        assert error["loc"] == ["body", *path]
        assert "input" not in error and value not in response.text
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("schema,version,project_count", [
    ("3", 2.0, "2"),
    ("3.0", "+2.00", "2.0"),
])
def test_workspace_accepts_legacy_integer_metadata(
    workspace_import_case: WorkspaceImportCase, schema: str, version: float | str, project_count: str,
) -> None:
    source, bundle, client = workspace_import_case
    bundle["schema_version"] = schema
    bundle["projects"][0]["payload_schema_version"] = version
    bundle["integrity"] = source._build_workspace_integrity(bundle)
    bundle["integrity"]["counts"].update(projects=project_count, analysis_runs=1.0)
    assert source.validate_workspace_bundle(bundle)["schema_version"] == 3
    assert client.post("/api/v1/workspace/validate", json=bundle).status_code == 200
    restored = client.post("/api/v1/workspace/import", json=bundle)
    assert restored.status_code == 200
    assert restored.json()["imported_projects"] == 2
    projects = client.get("/api/v1/workspace/export").json()["projects"]
    assert sorted(project["payload_schema_version"] for project in projects) == [1, 2]


def test_workspace_requires_a_checksum_even_with_legacy_counts(workspace_import_case: WorkspaceImportCase) -> None:
    _, bundle, client = workspace_import_case
    bundle["integrity"]["counts"]["projects"] = "2.0"
    bundle["integrity"]["checksum_sha256"] = "  "
    assert_rejected_before_restore(client, bundle, "workspace_integrity_checksum_missing")


def test_workspace_rejects_unserializable_archive_before_restore(workspace_import_case: WorkspaceImportCase) -> None:
    _, bundle, _ = workspace_import_case
    repository = ProjectRepository(get_settings().db_path)
    # Build the raw field directly so the test reaches the checksum even on
    # runtimes whose JSON decoder has a lower nesting limit than the encoder.
    nested: object = "Private input"
    for _ in range(100_000):
        nested = [nested]
    archive = {**bundle, "projects": [{**row, "extra": nested} for row in bundle["projects"]]}

    for operation in (repository.validate_workspace_bundle, repository.import_workspace):
        with pytest.raises(ApiError, match="nesting") as failure:
            operation(bundle, archive=archive)
        assert failure.value.status_code == 400
        assert failure.value.error_code == "workspace_invalid_record"
        assert "Private input" not in failure.value.detail
    assert repository.get_diagnostics_summary()["projects_total"] == 0


def test_workspace_rejects_deep_raw_json_without_writing_or_echoing_it(
    workspace_import_case: WorkspaceImportCase, caplog: pytest.LogCaptureFixture,
) -> None:
    source, bundle, client = workspace_import_case
    # An unknown field is ignored by the schema but still included in the
    # original archive checksum. Some runtimes reject it during body parsing.
    bundle["projects"][0]["extra"] = "nested-field"
    bundle["integrity"]["checksum_sha256"] = "0" * 64
    nested = "[" * 11_000 + '"Private input"' + "]" * 11_000
    raw = json.dumps(bundle).replace('"nested-field"', nested)
    for endpoint in ("validate", "import"):
        response = client.post(
            f"/api/v1/workspace/{endpoint}", content=raw, headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 400
        assert "Private input" not in response.text
    assert "Private input" not in caplog.text
    assert client.get("/api/v1/projects").json()["total"] == 0
    assert client.post("/api/v1/workspace/import", json=source.export_workspace(api_format=True)).status_code == 200


@pytest.mark.parametrize("value", [
    b"[" * 100_000 + b"0" + b"]" * 100_000,
    # The outer object plus 128 list/object pairs still decode on both CI platforms.
    b'[{"nested":' * 128 + b"0" + b"}]" * 128,
    b"9" * (sys.get_int_max_str_digits() + 1),
    b'"\xff"',
], ids=["nesting", "decoded-nesting", "integer", "encoding"])
def test_workspace_decoder_errors_identify_the_invalid_backup_only_on_workspace_routes(
    workspace_import_case: WorkspaceImportCase, value: bytes, caplog: pytest.LogCaptureFixture,
) -> None:
    _, _, client = workspace_import_case
    body = b'{"Private input":' + value + b"}"
    headers = {"Content-Type": "application/json"}
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", content=body, headers=headers)
        assert response.status_code == 400
        assert response.json()["error_code"] == response.headers["X-Error-Code"] == "workspace_invalid_record"
        assert "Private input" not in response.text
    assert "Private input" not in caplog.text
    assert client.get("/api/v1/projects").json()["total"] == 0

    other = client.post("/api/v1/projects", content=body, headers=headers)
    assert other.status_code == 400
    assert "X-Error-Code" not in other.headers
    assert "Private input" not in other.text


def test_workspace_shallow_enough_for_field_errors_ignores_brackets_in_text(
    workspace_import_case: WorkspaceImportCase,
) -> None:
    _, _, client = workspace_import_case
    # 256 containers including the outer object. Quoted text adds no depth.
    body = b'{"extra":' + b"[" * 255 + b'"Private input[[[{{{"' + b"]" * 255 + b"}"
    response = client.post(
        "/api/v1/workspace/validate", content=body, headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["error_code"] == "validation_error"
    assert "Private input" not in response.text


@pytest.mark.parametrize("endpoint", ["validate", "import"])
def test_workspace_schema_errors_keep_field_locations_without_echoing_the_backup(
    workspace_import_case: WorkspaceImportCase, endpoint: str,
) -> None:
    _, bundle, client = workspace_import_case
    del bundle["generated_at"]
    bundle["projects"][0]["project_name"] = "Private experiment title"
    bundle["projects"][0]["payload_schema_version"] = "private version label"

    response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)

    assert response.status_code == 422
    assert response.json()["error_code"] == "validation_error"
    errors = response.json()["detail"]
    assert {tuple(error["loc"]) for error in errors} == {
        ("body", "generated_at"),
        ("body", "projects", 0, "payload_schema_version"),
    }
    assert all(error["type"] and error["msg"] and "input" not in error for error in errors)
    assert "Private experiment title" not in response.text
    assert "private version label" not in response.text
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("section,token", [
    ("projects", "1e309"),
    ("project_revisions", '"-Infinity"'),
    ("analysis_runs", "NaN"),
    ("analysis_runs", '"1e309"'),
])
def test_workspace_rejects_nonfinite_numbers_before_restore(
    workspace_import_case: WorkspaceImportCase, section: str, token: str,
) -> None:
    _, bundle, client = workspace_import_case
    bundle["schema_version"] = 1
    del bundle["integrity"]
    record = bundle[section][0]
    if section == "analysis_runs":
        record["analysis"]["calculations"]["calculation_summary"]["baseline_value"] = "invalid-number"
    else:
        record["payload"]["metrics"]["expected_uplift_pct"] = "invalid-number"
    body = json.dumps(bundle).replace('"invalid-number"', token)

    for endpoint in ("validate", "import"):
        response = client.post(
            f"/api/v1/workspace/{endpoint}", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422
        assert response.headers["X-Error-Code"] == "validation_error"
        error, = response.json()["detail"]
        assert error["loc"][:3] == ["body", section, 0]
        assert "input" not in error and "Saved report" not in response.text
    assert client.get("/api/v1/projects").json()["total"] == 0


def test_workspace_preserves_finite_extremes_and_numeric_text(workspace_import_case: WorkspaceImportCase) -> None:
    _, bundle, client = workspace_import_case
    bundle["schema_version"] = 1
    del bundle["integrity"]
    analysis = bundle["analysis_runs"][0]["analysis"]
    analysis["report"]["executive_summary"] = "NaN and 1e309 are labels here"
    values = {"baseline_value": 1.7976931348623157e308, "mde_absolute": 5e-324, "mde_pct": -0.0}
    analysis["calculations"]["calculation_summary"].update(values)

    assert client.post("/api/v1/workspace/import", json=bundle).status_code == 200
    response = client.get("/api/v1/workspace/export")

    assert response.status_code == 200
    restored = response.json()["analysis_runs"][0]["analysis"]
    assert restored["report"]["executive_summary"] == analysis["report"]["executive_summary"]
    for key, value in values.items():
        assert restored["calculations"]["calculation_summary"][key].hex() == value.hex()
    assert client.post("/api/v1/workspace/validate", json=response.json()).status_code == 200


@pytest.mark.parametrize("section,error_code", [
    ("analysis_runs", "workspace_analysis_unknown_project"),
    ("export_events", "workspace_export_unknown_project"),
    ("project_revisions", "workspace_revision_unknown_project"),
])
def test_workspace_rejects_history_for_a_missing_project(
    workspace_import_case: WorkspaceImportCase, section: str, error_code: str,
) -> None:
    source, bundle, client = workspace_import_case
    bundle[section][0]["project_id"] = "missing"
    bundle["integrity"] = source._build_workspace_integrity(bundle)
    assert_rejected_before_restore(client, bundle, error_code)


@pytest.mark.parametrize("section,field,error_code", [
    ("projects", "last_analysis_run_id", "workspace_project_unknown_analysis_run"),
    ("export_events", "analysis_run_id", "workspace_export_unknown_analysis_run"),
])
@pytest.mark.parametrize("missing", [False, True], ids=["another-project", "missing-run"])
def test_workspace_requires_project_scoped_analysis_links(
    workspace_import_case: WorkspaceImportCase, section: str, field: str, error_code: str, missing: bool,
) -> None:
    source, bundle, client = workspace_import_case
    run, = bundle["analysis_runs"]
    other = next(project for project in bundle["projects"] if project["id"] != run["project_id"])
    if section == "projects":
        record = other
    else:
        record, = bundle["export_events"]
        record["project_id"] = other["id"]
    record[field] = "missing" if missing else run["id"]
    bundle["integrity"] = source._build_workspace_integrity(bundle)
    assert_rejected_before_restore(client, bundle, error_code)


@pytest.mark.parametrize("section,label,version", [
    ("projects", "project", 1),
    ("analysis_runs", "analysis_run", 1),
    ("project_revisions", "project_revision", 1),
    ("export_events", "export_event", 1),
    ("export_events", "export_event", 3),
])
def test_workspace_requires_unique_record_ids(
    workspace_import_case: WorkspaceImportCase, section: str, label: str, version: int,
) -> None:
    source, bundle, client = workspace_import_case
    bundle[section].append(bundle[section][0].copy())
    bundle["schema_version"] = version
    if version == 1:
        del bundle["integrity"]
    else:
        bundle["integrity"] = source._build_workspace_integrity(bundle)
    assert_rejected_before_restore(client, bundle, f"workspace_duplicate_{label}_id")


def test_workspace_restores_empty_legacy_links_as_unlinked(workspace_import_case: WorkspaceImportCase) -> None:
    _, bundle, client = workspace_import_case
    bundle["schema_version"] = 1
    del bundle["integrity"]
    run, = bundle["analysis_runs"]
    project = next(record for record in bundle["projects"] if record["id"] == run["project_id"])
    project["last_analysis_run_id"] = ""
    bundle["export_events"][0]["analysis_run_id"] = ""
    restored = client.post("/api/v1/workspace/import", json=bundle)
    assert restored.status_code == 200, restored.text
    exported = client.get("/api/v1/workspace/export").json()
    assert len(exported["analysis_runs"]) == 1
    assert all(row["last_analysis_run_id"] is None for row in exported["projects"])
    assert exported["export_events"][0]["analysis_run_id"] is None
