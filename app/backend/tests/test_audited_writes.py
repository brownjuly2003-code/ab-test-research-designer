"""A failed delivery enqueue must not leave the API mutation committed."""

import sqlite3
from contextlib import closing, contextmanager

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.tests.test_api_routes import _full_payload, _saved_analysis_payload
from app.backend.tests.test_read_snapshots import commit_before_sql
from app.backend.tests.test_webhook_service import _create_subscription, _deliveries

AUDITED_WRITES = [
    "workspace_imported", "project.create", "project.update", "project.archive", "project.restore",
    "project.delete", "analysis_run_created", "export_created", "api_key_created", "api_key_revoked",
    "api_key_deleted", "webhook.test",
]


def _prepare_request(repo, action):
    if action == "api_key_created":
        return "POST", "/keys", {"name": "Partner", "scope": "write"}
    if action in ("api_key_revoked", "api_key_deleted"):
        key_id = repo.create_api_key(name="Partner", scope="write")["id"]
        if action == "api_key_revoked":
            return "POST", f"/keys/{key_id}/revoke", None
        repo.revoke_api_key(key_id)
        return "DELETE", f"/keys/{key_id}", None
    payload = _full_payload()
    if action == "project.create":
        return "POST", "/projects", payload
    project_id = repo.create_project(payload)["id"]
    path = f"/projects/{project_id}"
    if action == "workspace_imported":
        run = repo.record_analysis(project_id, _saved_analysis_payload())
        repo.record_export(project_id, "pdf", run["last_analysis_run_id"])
        return "POST", "/workspace/import", repo.export_workspace(api_format=True)
    if action == "project.restore":
        repo.archive_project(project_id)
    payload["project"]["project_name"] = "Changed name"
    return {
        "project.update": ("PUT", path, payload),
        "project.archive": ("POST", path + "/archive", None),
        "project.restore": ("POST", path + "/restore", None),
        "project.delete": ("DELETE", path, None),
        "analysis_run_created": ("POST", path + "/analysis", _saved_analysis_payload()),
        "export_created": ("POST", path + "/exports", {"format": "pdf"}),
    }[action]


@contextmanager
def _reject_insert(repo, table):
    # Fail the last insert of the request using a real constraint on the disposable database.
    if repo.backend_name == "postgres":
        from psycopg.errors import CheckViolation

        error = CheckViolation
        reject = f"ALTER TABLE {table} ADD CONSTRAINT reject_insert CHECK (false) NOT VALID"
        release = f"ALTER TABLE {table} DROP CONSTRAINT reject_insert"
    else:
        error = sqlite3.IntegrityError
        reject = f"""
            CREATE TRIGGER reject_insert BEFORE INSERT ON {table}
            BEGIN SELECT RAISE(ABORT, 'reject_insert'); END
        """
        release = "DROP TRIGGER reject_insert"
    with repo._transaction() as connection:
        connection.execute(reject)
    try:
        with pytest.raises(error, match="reject_insert"):
            yield
    finally:
        with repo._transaction() as connection:
            connection.execute(release)


def _stored_data(repo):
    bundle = repo.export_workspace()
    return (
        repo.list_api_keys(), bundle["projects"], bundle["project_revisions"],
        bundle["analysis_runs"], bundle["export_events"],
    )


def check_audited_write(database_url, monkeypatch, action):
    monkeypatch.setenv("AB_DATABASE_URL", database_url)
    monkeypatch.setenv("AB_DB_POOL_SIZE", "1")
    monkeypatch.setenv("AB_ENV", "test")
    monkeypatch.setenv("AB_ADMIN_TOKEN", "audit-test-admin")
    monkeypatch.setenv("AB_API_TOKEN", "audit-test-writer")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()
    try:
        with closing(ProjectRepository(database_url, pool_size=1)) as repo, TestClient(create_app()) as client:
            subscription = _create_subscription(repo, target_url="https://127.0.0.1/hook", event_filter=[action])
            if action == "webhook.test":
                method, path, body = "POST", f"/webhooks/{subscription['id']}/test", None
            else:
                method, path, body = _prepare_request(repo, action)
            token = "audit-test-admin" if path.startswith(("/keys", "/webhooks")) else "audit-test-writer"
            headers = {"Authorization": f"Bearer {token}"}
            before = _stored_data(repo)
            events = repo.list_audit_entries(action=action)
            with _reject_insert(repo, "webhook_deliveries"):
                result = client.request(method, "/api/v1" + path, headers=headers, json=body)
                pytest.fail(f"Expected the delivery constraint to reject the write, got HTTP {result.status_code}")
            assert repo.list_audit_entries(action=action) == events
            assert _deliveries(repo, subscription["id"]) == []
            assert _stored_data(repo) == before

            retried = client.request(method, "/api/v1" + path, headers=headers, json=body)
            assert retried.status_code == 200, retried.text
            if action == "webhook.test":
                assert _stored_data(repo) == before
                assert retried.json()["status"] == "failed"  # The test target is private.
            else:
                assert _stored_data(repo) != before
            after = repo.list_audit_entries(action=action)
            assert after["total"] == events["total"] + 1
            (delivery,) = _deliveries(repo, subscription["id"])
            assert delivery["event_id"] == after["entries"][0]["id"]
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("action", AUDITED_WRITES)
def test_sqlite_audited_write_rolls_back_with_delivery(tmp_path, monkeypatch, action):
    check_audited_write(str(tmp_path / "audit-write.sqlite3"), monkeypatch, action)


def revoke_before_use(repo, monkeypatch):
    key = repo.create_api_key(name="Concurrent revocation", scope="read")
    with commit_before_sql(repo, monkeypatch, lambda: repo.revoke_api_key(key["id"]), "UPDATE api_keys SET last_used_at"):
        authenticated = repo.authenticate_api_key(key["plaintext_key"])
    assert authenticated is None
    stored = next(row for row in repo.list_api_keys()["keys"] if row["id"] == key["id"])
    assert stored["revoked_at"] and stored["last_used_at"] is None


def delete_revoked_key(repo, monkeypatch):
    key = repo.create_api_key(name="Concurrent deletion", scope="read")
    repo.revoke_api_key(key["id"])
    with commit_before_sql(repo, monkeypatch, lambda: repo.delete_api_key(key["id"]), "DELETE FROM api_keys"):
        assert repo.delete_api_key(key["id"]) is None


def normalize_legacy_key(repo, monkeypatch):
    key = repo.create_api_key(name="Legacy", scope="write")
    with repo._transaction() as connection:
        connection.execute("UPDATE api_keys SET scope = 'admin' WHERE id = ?", (key["id"],))
    with _reject_insert(repo, "audit_log"):
        repo.normalize_legacy_admin_api_key_scopes()
    with repo._transaction() as connection:
        assert connection.execute("SELECT scope FROM api_keys WHERE id = ?", (key["id"],)).fetchone()[0] == "admin"
    assert repo.normalize_legacy_admin_api_key_scopes() == 1
    assert repo.normalize_legacy_admin_api_key_scopes() == 0
    assert repo.list_audit_entries(action="api_key_scope_normalized", key_id=key["id"])["total"] == 1


KEY_WRITES = [revoke_before_use, delete_revoked_key, normalize_legacy_key]


@pytest.mark.parametrize("scenario", KEY_WRITES)
def test_sqlite_key_write(tmp_path, monkeypatch, scenario):
    with closing(ProjectRepository(str(tmp_path / "keys.sqlite3"))) as repo:
        scenario(repo, monkeypatch)
