"""Retention purge + topology/RED diagnostics (audit F-12)."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.http_runtime import build_runtime_summary, create_runtime_counters
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.tests.test_read_snapshots import check_snapshot
from app.backend.tests.test_webhook_service import (
    _create_subscription,
    _local_receiver,
    _log_event,
)

PURGE_PATH = "/api/v1/admin/retention/purge"


def _repo(tmp_path) -> ProjectRepository:
    db_path = tmp_path / "retention.sqlite3"
    return ProjectRepository(f"sqlite:///{db_path.as_posix()}")


def check_audit_retention_preserves_queue(repo):
    with _local_receiver(repo, status=202, body=b"accepted") as (service, sub_id, clock, received):
        unlinked = repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None, dispatch_webhooks=False,
        )
        queued = _log_event(repo)
        cutoff = (clock() + timedelta(days=1)).isoformat()
        preview = repo.purge_retention_data(audit_before=cutoff)
        applied = repo.purge_retention_data(audit_before=cutoff, dry_run=False)
        assert repo.get_audit_entry(queued["id"]) == queued
        assert repo.get_audit_entry(unlinked["id"]) is None
        assert preview == applied
        assert applied["audit_log"] == 1 and applied["webhook_deliveries"] == 0
        assert service.run_due_deliveries() == 1
        assert [event["event_id"] for event in received] == [str(queued["id"])]

        # With delivery retention off, deleting an audit row must not cascade into history.
        assert repo.purge_retention_data(audit_before=cutoff, dry_run=False)["audit_log"] == 0
        assert repo.list_webhook_deliveries(sub_id)["deliveries"][0]["status"] == "delivered"


def test_sqlite_audit_retention_preserves_queue(tmp_path):
    with closing(_repo(tmp_path)) as repo:
        check_audit_retention_preserves_queue(repo)


def check_webhook_retention(repo):
    old = "2026-06-01T00:00:00+00:00"
    cutoff = "2026-07-01T00:00:00+00:00"
    first = _create_subscription(repo)["id"]
    second = _create_subscription(repo, name="Second receiver")["id"]

    def event(ts=old):
        return repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None, ts=ts,
            dispatch_webhooks=False,
        )["id"]

    def delivery(event_id, status, attempted, recipient=first):
        row = repo.create_webhook_delivery(
            subscription_id=recipient, event_id=event_id, status=status, enqueue=False,
        )
        with repo._transaction() as connection:
            connection.execute(
                "UPDATE webhook_deliveries SET last_attempt_at = ? WHERE id = ?", (attempted, row["id"]),
            )
        return row["id"]

    expired, shared, boundary, undated, pending, recent = event(), event(), event(), event(), event(), event(cutoff)
    remove = [delivery(expired, "delivered", old), delivery(shared, "failed", old)]
    keep = [
        delivery(shared, "retrying", old, second),
        delivery(boundary, "failed", cutoff),
        delivery(undated, "failed", None),
        delivery(pending, "pending", None),
    ]
    windows = {"audit_before": cutoff, "webhook_deliveries_before": cutoff}
    preview = repo.purge_retention_data(**windows)
    assert preview["webhook_deliveries"] == 2 and preview["audit_log"] == 1
    assert all(repo.get_webhook_delivery(item) for item in remove + keep)
    assert repo.get_audit_entry(expired) is not None

    assert repo.purge_retention_data(**windows, dry_run=False) == preview
    assert all(repo.get_webhook_delivery(item) is None for item in remove)
    assert all(repo.get_webhook_delivery(item) for item in keep)
    assert repo.get_audit_entry(expired) is None
    assert all(repo.get_audit_entry(item) for item in (shared, boundary, undated, pending, recent))
    assert not any(repo.purge_retention_data(**windows).values())


def test_sqlite_webhook_retention(tmp_path):
    with closing(_repo(tmp_path)) as repo:
        check_webhook_retention(repo)


def check_retention_rollback(repo, foreign_key_error):
    event = _log_event(repo)
    sub_id = _create_subscription(repo)["id"]
    row = repo.create_webhook_delivery(subscription_id=sub_id, event_id=event["id"], enqueue=False)
    delivery = repo.update_webhook_delivery(row["id"], subscription_id=sub_id, status="delivered", response_code=202)
    assert delivery is not None
    cutoff = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    windows = {"audit_before": cutoff, "webhook_deliveries_before": cutoff}

    # Reject the second DELETE after the first one has removed this event's only delivery.
    with repo._transaction() as connection:
        connection.execute("CREATE TABLE retention_hold (event_id BIGINT REFERENCES audit_log(id) ON DELETE RESTRICT)")
        connection.execute("INSERT INTO retention_hold (event_id) VALUES (?)", (event["id"],))
    preview = repo.purge_retention_data(**windows)
    assert preview["audit_log"] == preview["webhook_deliveries"] == 1
    with pytest.raises(foreign_key_error):
        repo.purge_retention_data(**windows, dry_run=False)
    assert repo.get_audit_entry(event["id"]) == event
    assert repo.get_webhook_delivery(row["id"]) == delivery

    with repo._transaction() as connection:
        connection.execute("DELETE FROM retention_hold WHERE event_id = ?", (event["id"],))
    assert repo.purge_retention_data(**windows, dry_run=False) == preview
    assert repo.get_audit_entry(event["id"]) is None
    assert repo.get_webhook_delivery(row["id"]) is None


def test_sqlite_retention_rollback(tmp_path):
    with closing(_repo(tmp_path)) as repo:
        check_retention_rollback(repo, sqlite3.IntegrityError)


def test_sqlite_retention_indexes_existing_deliveries(tmp_path):
    with closing(_repo(tmp_path)) as repo:
        sub_id = _create_subscription(repo)["id"]
        event = _log_event(repo)
        delivery = repo.create_webhook_delivery(subscription_id=sub_id, event_id=event["id"])
        with repo._transaction() as connection:
            connection.execute("DROP INDEX IF EXISTS idx_webhook_deliveries_event")

    with closing(_repo(tmp_path)) as upgraded:
        with upgraded._transaction() as connection:
            columns = connection.execute("PRAGMA index_info(idx_webhook_deliveries_event)").fetchall()
        assert [row["name"] for row in columns] == ["event_id"]
        assert upgraded.get_webhook_delivery(delivery["id"]) == delivery


def check_retention_preview_snapshot(repo, monkeypatch):
    cutoff = "2026-07-01T00:00:00+00:00"
    check_snapshot(
        repo, monkeypatch,
        lambda: repo.purge_retention_data(exposures_before=cutoff, audit_before=cutoff),
        lambda: repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None,
            ts="2026-06-01T00:00:00+00:00",
        ),
        before="FROM audit_log WHERE",
    )


def test_sqlite_retention_preview_snapshot(tmp_path, monkeypatch):
    with closing(_repo(tmp_path)) as repo:
        check_retention_preview_snapshot(repo, monkeypatch)


def check_purge_retention_dry_run_and_delete(repo):
    now = datetime.now(UTC)
    old = (now - timedelta(days=40)).isoformat()
    recent = (now - timedelta(days=1)).isoformat()

    with repo._transaction() as connection:  # noqa: SLF001 — test fixture
        connection.execute(
            """
            INSERT INTO projects (
                id, project_name, payload_json, payload_schema_version, created_at, updated_at
            )
            VALUES ('exp-1', 'Retention fixture', '{}', 1, ?, ?)
            """,
            (recent, recent),
        )
        connection.execute(
            """
            INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at, occurred_at)
            VALUES ('e-old', 'exp-1', 'u1', 0, ?, ?)
            """,
            (old, old),
        )
        connection.execute(
            """
            INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at, occurred_at)
            VALUES ('e-new', 'exp-1', 'u2', 0, ?, ?)
            """,
            (recent, recent),
        )
        connection.execute(
            """
            INSERT INTO conversions (
                id, experiment_id, user_id, metric, value, idempotency_key, created_at, occurred_at
            )
            VALUES ('c-old', 'exp-1', 'u1', 'primary', 1.0, NULL, ?, ?)
            """,
            (old, old),
        )
    cutoff = (now - timedelta(days=30)).isoformat()
    dry = repo.purge_retention_data(
        exposures_before=cutoff,
        conversions_before=cutoff,
        dry_run=True,
    )
    assert dry["exposures"] == 1
    assert dry["conversions"] == 1

    applied = repo.purge_retention_data(
        exposures_before=cutoff,
        conversions_before=cutoff,
        dry_run=False,
    )
    assert applied["exposures"] == 1
    assert applied["conversions"] == 1

    with repo._transaction() as connection:  # noqa: SLF001
        remaining = connection.execute("SELECT id FROM exposures ORDER BY id").fetchall()
        ids = [row["id"] if "id" in row.keys() else row[0] for row in remaining]
        assert ids == ["e-new"]


def test_purge_retention_dry_run_and_delete(tmp_path) -> None:
    with closing(_repo(tmp_path)) as repo:
        check_purge_retention_dry_run_and_delete(repo)


@contextmanager
def _retention_client(database_url, monkeypatch, **settings):
    for name in ("AB_ADMIN_TOKEN", "AB_API_TOKEN", "AB_READONLY_API_TOKEN", "AB_PUBLIC_DEMO", "AB_API_KEYS_ONLY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AB_DATABASE_URL", database_url)
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    monkeypatch.setenv("AB_RETENTION_AUDIT_DAYS", "30")
    monkeypatch.setenv("AB_RETENTION_WEBHOOK_DELIVERIES_DAYS", "14")
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        with closing(ProjectRepository(database_url)) as repo, TestClient(create_app()) as client:
            yield repo, client
    finally:
        get_settings.cache_clear()


def check_retention_admin_api(database_url, monkeypatch):
    with _retention_client(database_url, monkeypatch, AB_ADMIN_TOKEN="retention-admin") as (repo, client):
        headers = {"Authorization": "Bearer retention-admin"}
        sub = _create_subscription(repo)
        old = (datetime.now(UTC) - timedelta(days=45)).isoformat()
        event = repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None, ts=old, dispatch_webhooks=False,
        )
        row = repo.create_webhook_delivery(
            subscription_id=sub["id"], event_id=event["id"], status="delivered", enqueue=False,
        )
        # Older successful deliveries may only have the completion timestamp.
        with repo._transaction() as connection:
            connection.execute("UPDATE webhook_deliveries SET delivered_at = ? WHERE id = ?", (old, row["id"]))

        preview = client.post(PURGE_PATH, headers=headers)
        assert preview.status_code == 200, preview.text
        assert preview.json()["dry_run"] is True
        expected = {"audit_log": 1, "webhook_deliveries": 1, "exposures": 0, "conversions": 0}
        assert preview.json()["purged"] == expected
        limited = client.post(PURGE_PATH, headers=headers, json={"webhook_deliveries_days": 0, "dry_run": False})
        assert not any(limited.json()["purged"].values())
        assert repo.get_audit_entry(event["id"]) is not None
        assert repo.get_webhook_delivery(row["id"]) is not None

        applied = client.post(PURGE_PATH, headers=headers, json={"dry_run": False})
        assert applied.status_code == 200 and applied.json()["purged"] == expected
        assert repo.get_audit_entry(event["id"]) is None
        assert repo.get_webhook_delivery(row["id"]) is None
        assert client.get("/api/v1/projects", headers=headers).status_code == 401


def test_sqlite_retention_admin_api(tmp_path, monkeypatch):
    check_retention_admin_api(f"sqlite:///{(tmp_path / 'admin.sqlite3').as_posix()}", monkeypatch)


@pytest.mark.parametrize("dry_run", [True, False])
def test_retention_requires_operator_credentials(tmp_path, monkeypatch, dry_run):
    url = f"sqlite:///{(tmp_path / 'access.sqlite3').as_posix()}"
    with _retention_client(
        url, monkeypatch, AB_ADMIN_TOKEN="retention-admin", AB_API_TOKEN="retention-writer",
    ) as (repo, client):
        issued = repo.create_api_key(name="Writer", scope="write")
        event = repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None,
            ts=(datetime.now(UTC) - timedelta(days=45)).isoformat(),
        )
        assert client.post(PURGE_PATH, json={"dry_run": dry_run}).status_code == 401
        for token in ("retention-writer", issued["plaintext_key"]):
            response = client.post(
                PURGE_PATH, headers={"Authorization": f"Bearer {token}"}, json={"dry_run": dry_run},
            )
            assert response.status_code == 403
            assert response.json()["error_code"] == "admin_token_required"
            assert repo.get_audit_entry(event["id"]) is not None


def test_retention_requires_admin_when_only_write_token_is_configured(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'no-admin.sqlite3').as_posix()}"
    with _retention_client(url, monkeypatch, AB_API_TOKEN="retention-writer") as (_, client):
        response = client.post(PURGE_PATH, headers={"Authorization": "Bearer retention-writer"})
        assert response.status_code == 401
        assert response.json()["error_code"] == "admin_token_not_configured"


@pytest.mark.parametrize(
    "override",
    [
        {"audit_day": 0},
        {"audit_days": True},
        {"conversions_days": -1},
        {"exposures_days": 10**20},
        {"webhook_deliveries_days": "0"},
        {"dry_run": 0},
        {"dry_run": "false"},
    ],
)
def test_invalid_retention_override_cannot_apply_configured_windows(tmp_path, monkeypatch, override):
    url = f"sqlite:///{(tmp_path / 'invalid.sqlite3').as_posix()}"
    with _retention_client(url, monkeypatch, AB_ADMIN_TOKEN="retention-admin") as (repo, client):
        event = repo.log_audit_entry(
            action="project.update", actor="admin", request_id=None, ip_address=None,
            ts=(datetime.now(UTC) - timedelta(days=45)).isoformat(),
        )
        response = client.post(
            PURGE_PATH, headers={"Authorization": "Bearer retention-admin"}, json={"dry_run": False, **override},
        )
        assert repo.get_audit_entry(event["id"]) is not None
        assert response.status_code == 422


def test_purge_endpoint_defaults_to_dry_run(tmp_path, monkeypatch) -> None:
    """Safety default (G-12 follow-up): omitting dry_run must never delete rows."""
    db_path = tmp_path / "purge-default.sqlite3"
    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.setenv("AB_RETENTION_EXPOSURES_DAYS", "30")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    from app.backend.app import config as config_module

    config_module.get_settings.cache_clear()
    app = create_app()
    client = TestClient(app)

    repo = ProjectRepository(f"sqlite:///{db_path.as_posix()}")
    now = datetime.now(UTC)
    old = (now - timedelta(days=40)).isoformat()
    with repo._transaction() as connection:  # noqa: SLF001 — test fixture
        connection.execute(
            """
            INSERT INTO projects (
                id, project_name, payload_json, payload_schema_version, created_at, updated_at
            )
            VALUES ('exp-1', 'Retention fixture', '{}', 1, ?, ?)
            """,
            (old, old),
        )
        connection.execute(
            """
            INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at, occurred_at)
            VALUES ('e-old', 'exp-1', 'u1', 0, ?, ?)
            """,
            (old, old),
        )
        connection.commit()

    # No body at all → dry run: counts reported, nothing deleted.
    response = client.post("/api/v1/admin/retention/purge")
    assert response.status_code == 200
    payload = response.json()
    assert payload["dry_run"] is True
    assert payload["purged"]["exposures"] == 1

    # Body without dry_run → still a dry run.
    response = client.post("/api/v1/admin/retention/purge", json={"exposures_days": 30})
    assert response.json()["dry_run"] is True

    with repo._transaction() as connection:  # noqa: SLF001
        count = connection.execute("SELECT COUNT(*) AS n FROM exposures").fetchone()
        assert int(count["n"] if "n" in count.keys() else count[0]) == 1

    # Explicit opt-in is required for real deletion.
    response = client.post("/api/v1/admin/retention/purge", json={"dry_run": False})
    assert response.status_code == 200
    assert response.json()["dry_run"] is False
    with repo._transaction() as connection:  # noqa: SLF001
        count = connection.execute("SELECT COUNT(*) AS n FROM exposures").fetchone()
        assert int(count["n"] if "n" in count.keys() else count[0]) == 0
    config_module.get_settings.cache_clear()


def test_build_runtime_summary_red_fields() -> None:
    counters = create_runtime_counters()
    counters["total_requests"] = 4
    counters["success_responses"] = 3
    counters["client_error_responses"] = 1
    counters["process_time_ms_sum"] = 40.0
    counters["process_time_ms_count"] = 4
    counters["process_time_ms_max"] = 20.0
    summary = build_runtime_summary(counters)
    assert summary["process_time_ms_avg"] == 10.0
    assert summary["process_time_ms_max"] == 20.0
    assert summary["error_rate"] == 0.25


def test_diagnostics_exposes_topology_and_retention(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "diag.sqlite3"
    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.setenv("AB_RETENTION_EXPOSURES_DAYS", "90")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    # Clear cached settings between env mutations.
    from app.backend.app import config as config_module

    config_module.get_settings.cache_clear()
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/v1/diagnostics")
    assert response.status_code == 200
    payload = response.json()
    assert payload["topology"]["supported"] == "single_instance"
    assert payload["topology"]["rate_limit_state"] == "in_process"
    assert payload["retention"]["exposures_days"] == 90
    assert payload["retention"]["auto_purge_enabled"] is True
    assert "does not schedule" in payload["retention"]["notes"]
    assert PURGE_PATH in payload["retention"]["notes"]
    assert "process_time_ms_avg" in payload["runtime"]
    assert "error_rate" in payload["runtime"]
    config_module.get_settings.cache_clear()
