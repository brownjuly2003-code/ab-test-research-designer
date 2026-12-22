from contextlib import contextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository, _workspace
from app.backend.tests.test_projects_api import _analysis_payload, _payload


def check_export_during_project_creation(repo, monkeypatch):
    original = repo.create_project(_payload("Before the backup"))
    backend = repo._backend
    transaction = backend._transaction
    created_during_read = []

    @contextmanager
    def interleaved_transaction():
        with transaction() as connection:
            def execute(sql, *args):
                if sql.lstrip().startswith("SELECT id, project_id, analysis_json, created_at") and not created_during_read:
                    # The project list has been fetched. Commit a real project and
                    # its first revision on another connection before reading history.
                    created_during_read.append(repo.create_project(_payload("During the backup"))["id"])
                return connection.execute(sql, *args)

            yield SimpleNamespace(execute=execute)

    with monkeypatch.context() as scoped:
        scoped.setattr(backend, "_transaction", interleaved_transaction)
        bundle = repo.export_workspace()

    (new_id,) = created_during_read
    assert repo.get_project(new_id) is not None
    project_ids = {row["id"] for row in bundle["projects"]}
    assert original["id"] in project_ids
    assert new_id not in project_ids
    assert new_id not in {row["project_id"] for row in bundle["project_revisions"]}
    assert repo.validate_workspace_bundle(bundle)["status"] == "valid"


def test_sqlite_workspace_export_reads_one_snapshot(tmp_path, monkeypatch):
    repo = ProjectRepository(f"sqlite:///{tmp_path / 'snapshot.sqlite3'}")
    check_export_during_project_creation(repo, monkeypatch)


def check_restore_preserves_tied_history(source, target, monkeypatch, legacy_link):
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
def test_workspace_restore_preserves_tied_history(tmp_path, monkeypatch, legacy_link):
    source = ProjectRepository(f"sqlite:///{tmp_path / 'source.sqlite3'}")
    target = ProjectRepository(f"sqlite:///{tmp_path / 'restored.sqlite3'}")
    check_restore_preserves_tied_history(source, target, monkeypatch, legacy_link)


@pytest.fixture
def workspace_import_case(tmp_path, monkeypatch):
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


def assert_rejected_before_restore(client, bundle, error_code):
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=bundle)
        assert response.status_code == 400, response.text
        assert response.json()["error_code"] == error_code
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("section,field,error_code", [
    ("projects", "last_analysis_run_id", "workspace_project_unknown_analysis_run"),
    ("export_events", "analysis_run_id", "workspace_export_unknown_analysis_run"),
])
@pytest.mark.parametrize("missing", [False, True], ids=["another-project", "missing-run"])
def test_workspace_requires_project_scoped_analysis_links(workspace_import_case, section, field, error_code, missing):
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
def test_workspace_requires_unique_record_ids(workspace_import_case, section, label, version):
    source, bundle, client = workspace_import_case
    bundle[section].append(bundle[section][0].copy())
    bundle["schema_version"] = version
    if version == 1:
        del bundle["integrity"]
    else:
        bundle["integrity"] = source._build_workspace_integrity(bundle)
    assert_rejected_before_restore(client, bundle, f"workspace_duplicate_{label}_id")


def test_workspace_restores_empty_legacy_links_as_unlinked(workspace_import_case):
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
