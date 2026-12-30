import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.config import get_settings
from app.backend.app.evidence.jobs import (
    EvidenceJob,
    EvidenceJobBudget,
    EvidenceJobInput,
    JobPublication,
    JobStateError,
    claim_evidence_job,
    create_evidence_job,
    succeed_evidence_job,
)
from app.backend.app.evidence.review_handoff import verify_review_handoff
from app.backend.app.evidence.sql_job_store import SqlEvidenceJobStore
from app.backend.app.evidence.sql_run_store import SqlEvidenceRunStore
from app.backend.app.evidence.storage import EvidenceJobCoordinator
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository, create_backend
from app.backend.app.repository._migrations import (
    EXPECTED_POSTGRES_SCHEMA_VERSION,
    MIGRATION_ADVISORY_LOCK_KEY,
    POSTGRES_MIGRATIONS,
    apply_pending_migrations,
)
from app.backend.app.repository._utils import JsonParam
from app.backend.app.routes.system import create_system_router
from app.backend.app.services.webhook_service import WebhookService
from app.backend.tests.evidence_run_fixtures import completed_asos_run
from app.backend.tests.postgres_fixtures import isolated_postgres
from app.backend.tests.test_audit_export import check_complete_audit_export
from app.backend.tests.test_audited_writes import (
    AUDITED_WRITES,
    KEY_WRITES,
    check_audited_write,
)
from app.backend.tests.test_project_list_snapshots import (
    check_legacy_analysis_snapshot_visibility,
    check_listed_analysis_duration,
    check_listed_planned_durations,
    check_tied_project_pages,
)
from app.backend.tests.test_read_snapshot_routes import API_READS, check_api_snapshot
from app.backend.tests.test_read_snapshots import (
    EXECUTION_READS,
    WORKSPACE_READS,
    WRITE_RESULTS,
    check_audit_page_during_insert,
    check_independent_readers,
    check_nested_reads,
)
from app.backend.tests.test_retention_purge import (
    check_audit_retention_preserves_queue,
    check_purge_retention_dry_run_and_delete,
    check_retention_admin_api,
    check_retention_preview_snapshot,
    check_retention_rollback,
    check_webhook_retention,
)
from app.backend.tests.test_webhook_service import (
    WORKER_RACES,
    _create_subscription,
    _deliveries,
    _log_event,
    check_binary_webhook_response,
    check_contended_webhook_claim,
    check_manual_retry_upgrade,
    check_slow_webhook_body,
    check_subscription_timestamps,
    check_trickling_webhook_body,
    check_webhook_batch_handoff,
    check_webhook_history_order,
    check_webhook_lease_per_attempt,
    check_webhook_queue_age_without_timezone,
    check_worker_race,
)
from app.backend.tests.test_workspace_snapshot import (
    check_export_during_project_creation,
    check_restore_preserves_tied_project_pages,
    check_workspace_project_version_bounds,
)


def test_create_backend_uses_sqlite_backend_for_sqlite_urls() -> None:
    expected_backend = SimpleNamespace(backend_name="sqlite")

    with patch("app.backend.app.repository.SQLiteBackend", return_value=expected_backend) as sqlite_backend:
        with patch("app.backend.app.repository.PostgresBackend") as postgres_backend:
            backend = create_backend(
                "sqlite:///D:/AB_TEST/app/backend/data/projects.sqlite3",
                busy_timeout_ms=7000,
                journal_mode="WAL",
                synchronous="NORMAL",
                workspace_signing_key="a" * 16,
                pool_size=12,
            )

    assert backend is expected_backend
    sqlite_backend.assert_called_once()
    postgres_backend.assert_not_called()


def test_create_backend_uses_postgres_backend_for_postgresql_urls() -> None:
    expected_backend = SimpleNamespace(backend_name="postgres")

    with patch("app.backend.app.repository.SQLiteBackend") as sqlite_backend:
        with patch("app.backend.app.repository.PostgresBackend", return_value=expected_backend) as postgres_backend:
            backend = create_backend(
                "postgresql://postgres:postgres@localhost:5432/abtest",
                busy_timeout_ms=7000,
                journal_mode="WAL",
                synchronous="NORMAL",
                workspace_signing_key="a" * 16,
                pool_size=12,
            )

    assert backend is expected_backend
    sqlite_backend.assert_not_called()
    postgres_backend.assert_called_once()


def test_project_repository_delegates_to_selected_backend() -> None:
    backend = SimpleNamespace(
        backend_name="postgres",
        schema_version=7,
        list_projects=lambda include_archived=False: [{"id": "project-1", "include_archived": include_archived}],
    )

    with patch("app.backend.app.repository.create_backend", return_value=backend) as create_backend_mock:
        repository = ProjectRepository(
            "postgresql://postgres:postgres@localhost:5432/abtest",
            pool_size=12,
        )

    assert repository.backend_name == "postgres"
    assert repository.schema_version == 7
    assert repository.list_projects(include_archived=True) == [{"id": "project-1", "include_archived": True}]
    create_backend_mock.assert_called_once()


def _payload(name: str, metric_type: str) -> dict:
    return {
        "project": {"project_name": name},
        "hypothesis": {
            "hypothesis_statement": f"{name} hypothesis",
            "change_description": f"{name} change",
        },
        "metrics": {"metric_type": metric_type},
    }


@pytest.fixture(scope="module")
def postgres_server():
    with isolated_postgres() as url:
        yield url


@pytest.fixture
def postgres_database(postgres_server):
    # Real commits from other connections survive a transaction rollback in the test.
    # Share only the disposable server. Each test gets its own empty workspace.
    import psycopg

    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(postgres_server) as admin:
        admin.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema)))
    return f"{postgres_server}?options=-csearch_path%3D{schema}"


@pytest.fixture
def postgres_repository(postgres_database):
    with closing(ProjectRepository(postgres_database, pool_size=4)) as repository:
        yield repository


def test_postgres_backend_round_trips_project_reads_and_queries() -> None:
    with isolated_postgres() as url, closing(ProjectRepository(url, pool_size=4)) as repository:
        binary_project = repository.create_project(_payload("Binary project", "binary"))
        continuous_project = repository.create_project(_payload("Continuous project", "continuous"))

        assert repository.backend_name == "postgres"
        assert repository.get_project(binary_project["id"])["project_name"] == "Binary project"
        assert repository.query_projects(metric_type="binary")["projects"][0]["id"] == binary_project["id"]
        assert {project["id"] for project in repository.list_projects(include_archived=True)} == {
            binary_project["id"],
            continuous_project["id"],
        }


def test_postgres_replicas_can_initialize_the_same_empty_schema(postgres_database):
    start = Barrier(3)

    def initialize():
        start.wait(timeout=10)
        with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
            return repo.read_applied_schema_version()

    with ThreadPoolExecutor(max_workers=start.parties) as executor:
        replicas = [executor.submit(initialize) for _ in range(start.parties)]
        for replica in replicas:
            assert replica.result() == EXPECTED_POSTGRES_SCHEMA_VERSION


def test_postgres_startup_timeout_closes_the_failed_pool(postgres_database):
    import psycopg

    name = f"startup_{uuid.uuid4().hex}"
    # Append a timeout to the fixture's search_path connection option.
    url = f"{postgres_database}%20-clock_timeout%3D200ms&application_name={name}"
    with psycopg.connect(postgres_database, autocommit=True) as peer:
        with peer.transaction():
            peer.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,))
            # A caller can retain the exception for logging or retry diagnostics.
            with pytest.raises(psycopg.errors.LockNotAvailable) as failure:
                ProjectRepository(url, pool_size=1)

        # The server can take a moment to notice that the client closed the socket.
        deadline = time.monotonic() + 3
        while peer.execute("SELECT 1 FROM pg_stat_activity WHERE application_name = %s", (name,)).fetchone():
            assert time.monotonic() < deadline, "Failed startup left a database connection open"
            time.sleep(0.01)
        assert failure.value.sqlstate == "55P03"
        assert peer.execute("SELECT to_regclass('projects')").fetchone() == (None,)


def test_postgres_backend_handles_concurrent_writes() -> None:
    with isolated_postgres() as url, closing(ProjectRepository(url, pool_size=6)) as repository:
        def create(index: int) -> str:
            created = repository.create_project(_payload(f"Project {index}", "binary"))
            return created["id"]

        with ThreadPoolExecutor(max_workers=4) as executor:
            project_ids = list(executor.map(create, range(8)))

        assert len(project_ids) == 8
        assert len(set(project_ids)) == 8
        assert repository.query_projects(limit=20)["total"] == 8


def test_postgres_workspace_export_reads_one_snapshot(postgres_repository, monkeypatch) -> None:
    check_export_during_project_creation(postgres_repository, monkeypatch)


def test_postgres_workspace_restore_preserves_tied_project_pages(tmp_path, postgres_repository) -> None:
    source = ProjectRepository(str(tmp_path / "source.sqlite3"))
    check_restore_preserves_tied_project_pages(source, postgres_repository)


def test_postgres_workspace_project_version_bounds(tmp_path, postgres_database, monkeypatch) -> None:
    from app.backend.tests.test_projects_api import _payload as project_payload

    monkeypatch.setenv("AB_DATABASE_URL", postgres_database)
    get_settings.cache_clear()
    try:
        with closing(ProjectRepository(str(tmp_path / "source.sqlite3"))) as source, TestClient(create_app()) as client:
            source.create_project(project_payload("First"))
            source.create_project(project_payload("Second"))
            check_workspace_project_version_bounds(source, client, 32)
    finally:
        get_settings.cache_clear()


def test_postgres_backend_workspace_export_import_round_trip(postgres_repository) -> None:
    repo = postgres_repository
    a = repo.create_project(_payload("Workspace A", "binary"))
    b = repo.create_project(_payload("Workspace B", "continuous"))

    bundle = repo.export_workspace()
    assert {p["project_name"] for p in bundle["projects"]} >= {"Workspace A", "Workspace B"}

    repo.delete_project(a["id"])
    repo.delete_project(b["id"])

    result = repo.import_workspace(bundle)
    assert result["imported_projects"] >= 2
    imported_names = {p["project_name"] for p in repo.list_projects(include_archived=True)}
    assert {"Workspace A", "Workspace B"}.issubset(imported_names)


def test_postgres_backend_api_key_lifecycle(postgres_repository) -> None:
    repo = postgres_repository
    created = repo.create_api_key(name="ci-key", scope="read")
    plaintext = created["plaintext_key"]
    assert plaintext.startswith("abk_")
    assert created["scope"] == "read"

    listed = repo.list_api_keys()
    assert any(k["id"] == created["id"] for k in listed["keys"])

    authenticated = repo.authenticate_api_key(plaintext)
    assert authenticated is not None and authenticated["id"] == created["id"]

    revoked = repo.revoke_api_key(created["id"])
    assert revoked is not None and revoked["revoked_at"] is not None
    assert repo.authenticate_api_key(plaintext) is None  # revoked keys do not authenticate

    deleted = repo.delete_api_key(created["id"])
    assert deleted is not None
    assert all(k["id"] != created["id"] for k in repo.list_api_keys()["keys"])


def test_postgres_backend_webhook_subscription_crud(postgres_repository) -> None:
    repo = postgres_repository
    sub = repo.create_webhook_subscription(
        name="ci-webhook",
        target_url="https://example.invalid/hook",
        secret="s" * 32,
        format="generic",
        event_filter=["project_updated"],
        scope="global",
    )
    assert sub["id"]

    listed = repo.list_webhook_subscriptions(include_secret=False)
    assert any(s["id"] == sub["id"] for s in listed["subscriptions"])
    fetched = repo.get_webhook_subscription(sub["id"], include_secret=True)
    assert fetched is not None and fetched["secret"] == "s" * 32

    repo.delete_webhook_subscription(sub["id"])
    assert repo.get_webhook_subscription(sub["id"]) is None


def test_postgres_backend_audit_log_round_trip(postgres_repository) -> None:
    repo = postgres_repository
    project = repo.create_project(_payload("Audit subject", "binary"))
    event = repo.log_audit_entry(
        action="project_updated",
        actor="ci-test",
        request_id="req-ci-1",
        ip_address="127.0.0.1",
        project_id=project["id"],
        project_name=project["project_name"],
        dispatch_webhooks=False,
    )
    assert event["id"]

    listed = repo.list_audit_entries(project_id=project["id"])
    actions = [entry["action"] for entry in listed["entries"]]
    assert "project_updated" in actions


def test_postgres_audit_retention_preserves_queue(postgres_repository):
    check_audit_retention_preserves_queue(postgres_repository)


def test_postgres_webhook_retention(postgres_repository):
    check_webhook_retention(postgres_repository)


def test_postgres_retention_rollback(postgres_repository):
    from psycopg.errors import ForeignKeyViolation

    check_retention_rollback(postgres_repository, ForeignKeyViolation)


def test_postgres_retention_preview_snapshot(postgres_repository, monkeypatch):
    check_retention_preview_snapshot(postgres_repository, monkeypatch)


def test_postgres_purge_retention_dry_run_and_delete(postgres_repository):
    check_purge_retention_dry_run_and_delete(postgres_repository)


def test_postgres_retention_admin_api(postgres_database, monkeypatch):
    check_retention_admin_api(postgres_database, monkeypatch)


@pytest.fixture
def outbox_repository(request, postgres_database):
    with closing(ProjectRepository(postgres_database, pool_size=request.param)) as repo:
        repo._backend._pool.timeout = 1.0
        service = WebhookService(repo, environment="test")
        repo.set_webhook_service(service)
        try:
            yield repo
        finally:
            service.shutdown()


@pytest.mark.parametrize("outbox_repository", [2], indirect=True)
@pytest.mark.parametrize("scenario", WORKER_RACES)
def test_postgres_webhook_worker_race(outbox_repository, monkeypatch, scenario):
    check_worker_race(outbox_repository, monkeypatch, scenario)


@pytest.mark.parametrize("outbox_repository", [2], indirect=True)
def test_postgres_contended_webhook_claim(outbox_repository, monkeypatch):
    check_contended_webhook_claim(outbox_repository, monkeypatch)


@pytest.mark.parametrize("version", [14, 19])
def test_postgres_upgrade_keeps_manual_tests_out_of_the_queue(postgres_repository, version):
    repo = postgres_repository
    sub_id = _create_subscription(repo)["id"]
    # Before the outbox, a crash could leave both deliveries pending with
    # no schedule. Migration 15 scheduled both, including the manual test.
    due = None if version == 14 else "1970-01-01T00:00:00+00:00"
    manual = repo.create_webhook_delivery(
        subscription_id=sub_id, event_id=_log_event(repo, action="webhook.test")["id"],
        next_attempt_at=due, enqueue=False,
    )
    normal = repo.create_webhook_delivery(
        subscription_id=sub_id, event_id=_log_event(repo)["id"], next_attempt_at=due, enqueue=False,
    )
    now = datetime.now(UTC)
    with repo._transaction() as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version > ?", (version,))
        apply_pending_migrations(connection, applied_at=now.isoformat())

    claimed = repo.claim_due_webhook_deliveries(
        now=now.isoformat(), lease_expires_at=(now + timedelta(seconds=60)).isoformat(),
    )
    assert [row["id"] for row in claimed] == [normal["id"]]
    assert repo.get_webhook_delivery(manual["id"]) == {**manual, "next_attempt_at": None}


def test_postgres_upgrade_cancels_only_the_manual_retry_lease(postgres_repository):
    def upgrade(connection):
        connection.execute("DELETE FROM schema_migrations WHERE version > 19")
        apply_pending_migrations(connection, applied_at=datetime.now(UTC).isoformat())

    check_manual_retry_upgrade(postgres_repository, upgrade)


@pytest.fixture
def before_webhook_index(postgres_repository):
    with postgres_repository._transaction() as connection:
        connection.execute("DROP INDEX IF EXISTS idx_webhook_deliveries_ready")
        connection.execute("DELETE FROM schema_migrations WHERE version >= 19")
    return postgres_repository


def _try_migration_lock(connection):
    return connection.execute("SELECT pg_try_advisory_xact_lock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,)).fetchone()[0]


def test_postgres_migration_lock_covers_commit(before_webhook_index):
    import psycopg

    repo = before_webhook_index
    with psycopg.connect(repo.database_url) as peer:
        with repo._transaction() as connection:
            applied = apply_pending_migrations(connection, applied_at=datetime.now(UTC).isoformat())
            assert applied[0] == 19
            # Another replica still sees the old version until the transaction commits.
            assert peer.execute("SELECT MAX(version) FROM schema_migrations").fetchone() == (18,)
            assert not _try_migration_lock(peer)
        assert _try_migration_lock(peer)
        (version,) = peer.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        assert version == EXPECTED_POSTGRES_SCHEMA_VERSION


def test_postgres_migration_timeout_releases_lock_on_rollback(before_webhook_index):
    import psycopg

    repo = before_webhook_index
    with psycopg.connect(repo.database_url) as writer:
        writer.execute("LOCK TABLE webhook_deliveries IN ROW EXCLUSIVE MODE")
        with pytest.raises(psycopg.errors.LockNotAvailable), repo._transaction() as connection:
            connection.execute("SET LOCAL lock_timeout = '100ms'")
            apply_pending_migrations(connection, applied_at=datetime.now(UTC).isoformat())
        # A pooled session may stay open after rollback. It must not block the next migration.
        assert _try_migration_lock(writer)
        assert repo.read_applied_schema_version() == 18
    with closing(ProjectRepository(repo.database_url)) as restarted:
        assert restarted.read_applied_schema_version() == EXPECTED_POSTGRES_SCHEMA_VERSION


def test_postgres_webhook_queue_index_on_upgrade(before_webhook_index):
    postgres_database = before_webhook_index.database_url
    with closing(ProjectRepository(postgres_database)) as repo, repo._transaction() as connection:
        index = connection.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND tablename = 'webhook_deliveries' AND indexname = 'idx_webhook_deliveries_ready'"
        ).fetchone()
        assert index is not None
        assert "(next_attempt_at, id) WHERE" in index["indexdef"]
        assert "pending" in index["indexdef"] and "retrying" in index["indexdef"]


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
def test_postgres_webhook_claim_skips_locked_delivery(outbox_repository):
    import psycopg

    repo = outbox_repository
    subscription = _create_subscription(repo)
    _log_event(repo)
    _log_event(repo)
    rows = sorted(_deliveries(repo, subscription["id"]), key=lambda row: (row["next_attempt_at"], row["id"]))
    now = datetime.now(UTC)

    def claim():
        return repo.claim_due_webhook_deliveries(
            now=now.isoformat(), lease_expires_at=(now + timedelta(seconds=60)).isoformat(), limit=1,
        )

    with psycopg.connect(repo.database_url) as editor:
        editor.execute("SELECT id FROM webhook_deliveries WHERE id = %s FOR UPDATE", (rows[0]["id"],))
        with repo.audited_write() as connection:
            connection.execute("SET LOCAL lock_timeout = '1s'")
            (available,) = claim()
            assert available["id"] == rows[1]["id"]
    (released,) = claim()
    assert released["id"] == rows[0]["id"]


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
def test_postgres_webhook_lease_per_attempt(outbox_repository):
    check_webhook_lease_per_attempt(outbox_repository)


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
@pytest.mark.parametrize("shutdown", [False, True])
def test_postgres_webhook_batch_handoff(outbox_repository, shutdown):
    check_webhook_batch_handoff(outbox_repository, shutdown)


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
@pytest.mark.parametrize("code", [202, 410, 503])
def test_postgres_slow_webhook_body(outbox_repository, code):
    check_slow_webhook_body(outbox_repository, code)


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
@pytest.mark.parametrize(("code", "compressed"), [(202, False), (410, False), (503, True)])
def test_postgres_trickling_webhook_body(outbox_repository, monkeypatch, code, compressed):
    check_trickling_webhook_body(outbox_repository, monkeypatch, code, compressed)


def test_postgres_binary_webhook_response(postgres_repository):
    check_binary_webhook_response(postgres_repository)


def test_postgres_webhook_history_order(postgres_repository):
    check_webhook_history_order(postgres_repository)


def test_postgres_webhook_queue_age_without_timezone(postgres_repository):
    check_webhook_queue_age_without_timezone(postgres_repository)


@pytest.mark.parametrize("outbox_repository", [2], indirect=True)
@pytest.mark.parametrize("status", ["delivered", "failed", "edit"])
def test_postgres_subscription_timestamps(outbox_repository, monkeypatch, status):
    check_subscription_timestamps(outbox_repository, monkeypatch, status)


@pytest.mark.parametrize("outbox_repository", [1], indirect=True)
def test_postgres_audit_and_outbox_share_the_only_connection(outbox_repository) -> None:
    repo = outbox_repository
    first = _log_event(repo, action="workspace_imported")
    match = _create_subscription(repo, event_filter=["workspace_imported"])
    other = _create_subscription(repo, event_filter=["project_updated"])
    second = _log_event(repo, action="workspace_imported")

    assert [row["id"] for row in repo.list_audit_entries()["entries"]] == [second["id"], first["id"]]
    assert _deliveries(repo, other["id"]) == []
    (delivery,) = _deliveries(repo, match["id"])
    assert (delivery["event_id"], delivery["status"]) == (second["id"], "pending")
    with repo.read_snapshot():
        matches = repo.list_matching_webhook_subscriptions(event_type="workspace_imported")
        assert [row["id"] for row in matches] == [match["id"]]


def _wait_for_blocked_writer(editor, pending):
    # Release the first transaction only when PostgreSQL reports the second is waiting on it.
    deadline = time.monotonic() + 5
    while not editor.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted "
        "AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
    ).fetchone()[0]:
        assert not pending.done(), "The write did not wait for the pending transaction"
        assert time.monotonic() < deadline, "No lock contention observed"
        time.sleep(0.01)


@pytest.mark.parametrize("outbox_repository", [2], indirect=True)
def test_postgres_deleting_subscription_during_delivery_outcome(outbox_repository):
    import psycopg

    repo = outbox_repository
    subscription_id = _create_subscription(repo)["id"]
    event = _log_event(repo)
    (delivery,) = _deliveries(repo, subscription_id)
    with ThreadPoolExecutor(max_workers=1) as worker, psycopg.connect(repo.database_url) as editor:
        with editor.transaction():
            # Deletion locks the subscription first, then cascades to its deliveries.
            editor.execute("SELECT id FROM webhook_subscriptions WHERE id = %s FOR UPDATE", (subscription_id,))
            pending = worker.submit(
                repo.update_webhook_delivery, delivery["id"], subscription_id=subscription_id, status="delivered",
            )
            _wait_for_blocked_writer(editor, pending)
            editor.execute("DELETE FROM webhook_subscriptions WHERE id = %s", (subscription_id,))
        assert pending.result(timeout=5) is None

    assert repo.get_webhook_delivery(delivery["id"]) is None
    assert repo.get_audit_entry(event["id"]) == event


@pytest.mark.parametrize("outbox_repository", [2], indirect=True)
def test_postgres_deleting_a_subscription_keeps_audit_and_other_deliveries(outbox_repository) -> None:
    import psycopg

    repo = outbox_repository
    retained = _create_subscription(repo)
    removed = _create_subscription(repo)
    with ThreadPoolExecutor(max_workers=1) as worker, psycopg.connect(repo.database_url) as editor:
        with editor.transaction():
            editor.execute("DELETE FROM webhook_subscriptions WHERE id = %s", (removed["id"],))
            pending = worker.submit(_log_event, repo)
            _wait_for_blocked_writer(editor, pending)
        event = pending.result(timeout=5)

    assert repo.get_audit_entry(event["id"]) == event
    assert _deliveries(repo, removed["id"]) == []
    (delivery,) = _deliveries(repo, retained["id"])
    assert (delivery["event_id"], delivery["status"]) == (event["id"], "pending")


@pytest.mark.parametrize("existing", [0, 1])
def test_postgres_audit_page_reads_one_snapshot(postgres_repository, monkeypatch, existing) -> None:
    check_audit_page_during_insert(postgres_repository, monkeypatch, existing)


@pytest.mark.parametrize("scenario", WRITE_RESULTS)
def test_postgres_write_result(postgres_database, monkeypatch, scenario):
    with closing(ProjectRepository(postgres_database, pool_size=2)) as repo:
        scenario(repo, monkeypatch)


@pytest.mark.parametrize("scenario", KEY_WRITES)
def test_postgres_key_write(postgres_database, monkeypatch, scenario):
    with closing(ProjectRepository(postgres_database, pool_size=2)) as repo:
        scenario(repo, monkeypatch)


@pytest.mark.parametrize("action", AUDITED_WRITES)
def test_postgres_audited_write_rolls_back_with_delivery(postgres_database, monkeypatch, action) -> None:
    check_audited_write(postgres_database, monkeypatch, action)


def test_postgres_nested_reads_use_the_same_snapshot(postgres_database):
    check_nested_reads(postgres_database)


@pytest.mark.parametrize("operation", ["update", "archive", "delete"])
def test_postgres_audit_uses_last_committed_project(postgres_database, monkeypatch, operation):
    import psycopg
    from psycopg.types.json import Jsonb

    from app.backend.tests.test_api_routes import _full_payload

    monkeypatch.setenv("AB_DATABASE_URL", postgres_database)
    monkeypatch.setenv("AB_API_TOKEN", "audit-test-writer")
    monkeypatch.setenv("AB_DB_POOL_SIZE", "1")
    monkeypatch.setenv("AB_ENV", "test")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    get_settings.cache_clear()
    try:
        with (
            closing(ProjectRepository(postgres_database)) as repo,
            TestClient(create_app()) as client,
            ThreadPoolExecutor(max_workers=1) as worker,
            psycopg.connect(postgres_database) as editor,
        ):
            payload = _full_payload()
            project_id = repo.create_project(payload)["id"]
            path = f"/api/v1/projects/{project_id}"
            with editor.transaction():
                payload["project"]["project_name"] = "Committed by first writer"
                editor.execute(
                    "UPDATE projects SET project_name = %s, payload_json = %s WHERE id = %s",
                    (payload["project"]["project_name"], Jsonb(payload), project_id),
                )
                payload["project"]["project_name"] = "Second writer"
                method = {"update": "PUT", "archive": "POST", "delete": "DELETE"}[operation]
                pending = worker.submit(
                    client.request, method, path + ("/archive" if operation == "archive" else ""),
                    headers={"Authorization": "Bearer audit-test-writer"},
                    json=payload if operation == "update" else None,
                )
                _wait_for_blocked_writer(editor, pending)
            response = pending.result(timeout=5)
            assert response.status_code == 200, response.text
            (event,) = repo.list_audit_entries(project_id=project_id, action=f"project.{operation}")["entries"]
            if operation == "update":
                assert event["payload_diff"]["project.project_name"] == ["Committed by first writer", "Second writer"]
            else:
                assert event["project_name"] == "Committed by first writer"
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("after_close", [False, True], ids=["worker", "after-error"])
def test_postgres_independent_readers(postgres_repository, after_close) -> None:
    check_independent_readers(postgres_repository, after_close=after_close)


@pytest.mark.parametrize("scenario", WORKSPACE_READS)
def test_postgres_workspace_read_snapshot(postgres_repository, monkeypatch, scenario) -> None:
    scenario(postgres_repository, monkeypatch)


@pytest.mark.parametrize("scenario", EXECUTION_READS)
def test_postgres_execution_read_snapshot(postgres_repository, monkeypatch, scenario) -> None:
    scenario(postgres_repository, monkeypatch)


def test_postgres_snapshot_rolls_back_and_releases_the_only_connection(postgres_database) -> None:
    import psycopg

    with (
        closing(ProjectRepository(postgres_database, pool_size=1)) as repo,
        psycopg.connect(postgres_database, autocommit=True) as other,
    ):
        with other.transaction():
            other.execute("LOCK TABLE audit_log IN ACCESS EXCLUSIVE MODE")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                with repo.read_snapshot() as connection:
                    connection.execute("SET LOCAL lock_timeout = '200ms'")
                    backend_pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
                    repo.list_audit_entries()
        state = other.execute(
            "SELECT state, xact_start FROM pg_stat_activity WHERE pid = %s", (backend_pid,)
        ).fetchone()
        assert state == ("idle", None)
        repo.log_audit_entry(action="project.update", actor="operator", request_id="after-lock", ip_address=None)
        assert repo.list_audit_entries(limit=1)["entries"][0]["request_id"] == "after-lock"


def test_postgres_write_probe_tracks_the_session_read_only_setting(postgres_database) -> None:
    with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
        with repo._transaction() as connection:
            connection.execute("SET default_transaction_read_only = on")
        with repo.diagnostics_snapshot() as summary:
            assert summary["write_probe_ok"] is False
            assert "read-only" in summary["write_probe_detail"]
        with repo._transaction() as connection:
            connection.execute("SET default_transaction_read_only = off")
        assert repo.get_diagnostics_summary()["write_probe_ok"] is True


def test_postgres_write_probe_detects_a_read_only_role_without_a_read_only_transaction(postgres_database) -> None:
    with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
        with repo._transaction() as connection:
            connection.execute("SET ROLE pg_read_all_data")
            assert connection.execute("SHOW transaction_read_only").fetchone()[0] == "off"
        with repo.diagnostics_snapshot() as summary:
            assert summary["write_probe_ok"] is False
            assert "INSERT" in summary["write_probe_detail"]
        with repo._transaction() as connection:
            connection.execute("RESET ROLE")
        assert repo.get_diagnostics_summary()["write_probe_ok"] is True


def test_postgres_write_probe_respects_project_column_grants(postgres_database) -> None:
    with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
        # All grants are on this test's private projects table.
        with repo._transaction() as connection:
            connection.execute(
                "GRANT INSERT(id, project_name, payload_json, payload_schema_version, created_at, updated_at) "
                "ON projects TO pg_read_all_data"
            )
            connection.execute("GRANT UPDATE(payload_json) ON projects TO pg_read_all_data")
            connection.execute("SET ROLE pg_read_all_data")
        summary = repo.get_diagnostics_summary()
        assert summary["write_probe_ok"] is False
        assert "UPDATE" in summary["write_probe_detail"]

        with repo._transaction() as connection:
            connection.execute("RESET ROLE")
            connection.execute(
                "GRANT UPDATE(project_name, payload_schema_version, updated_at) ON projects TO pg_read_all_data"
            )
            connection.execute("SET ROLE pg_read_all_data")
        assert repo.get_diagnostics_summary()["write_probe_ok"] is True


def test_postgres_diagnostics_leave_unmeasured_disk_space_unknown(postgres_repository) -> None:
    with postgres_repository.diagnostics_snapshot() as summary:
        assert summary["db_size_bytes"] > 0
        assert summary["disk_free_bytes"] is None


def test_postgres_diagnostics_hide_write_probe_connection_details(postgres_repository) -> None:
    # The probe runs before the read snapshot. Its detail also reaches readiness
    # and read-only sessions, where even a credential-free location is private.
    for url in (
        "postgresql://example:fixture@database.invalid:5432/workspace",
        "postgres://database.invalid/workspace?sslpassword=fixture",
        "postgresql://database.invalid/workspace",
    ):
        summary = postgres_repository.get_diagnostics_summary(
            write_probe=(False, f'Could not connect to "{url}" after timeout')
        )
        assert summary["write_probe_ok"] is False
        assert summary["write_probe_detail"] == 'Could not connect to "***" after timeout'


def test_postgres_readiness_hides_database_urls_in_driver_errors(postgres_database) -> None:
    with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
        # Make a real query fail with the fixture URL in PostgreSQL's error text.
        # The view and setting last only for this connection.
        with repo._transaction() as connection:
            connection.execute("SET application_name = 'postgresql://example:fixture@database.invalid/workspace'")
            connection.execute(
                "CREATE TEMP VIEW project_revisions AS "
                "SELECT 1 AS id WHERE current_setting('application_name')::integer = 1"
            )
        app = FastAPI()
        app.include_router(create_system_router(get_settings(), repo, {}, datetime.now(UTC)))
        with TestClient(app) as client:
            response = client.get("/readyz")

        assert response.status_code == 503
        check = next(item for item in response.json()["checks"] if item["name"] == "postgres_storage")
        assert check["ok"] is False
        assert "Storage diagnostics failed" in check["detail"]
        assert "example:fixture" not in response.text
        assert "database.invalid" not in response.text


def test_postgres_diagnostics_report_default_isolation_outside_the_read_snapshot(postgres_database) -> None:
    with closing(ProjectRepository(postgres_database, pool_size=1)) as repo:
        with repo._transaction() as connection:
            connection.execute("SET default_transaction_isolation = 'serializable'")
        with repo.diagnostics_snapshot() as summary:
            assert summary["synchronous"] == "SERIALIZABLE"
            assert summary["write_probe_ok"] is True
            with repo.read_snapshot() as connection:
                assert connection.execute("SHOW transaction_isolation").fetchone()[0] == "repeatable read"


@pytest.mark.parametrize("scenario", API_READS)
def test_postgres_api_read_snapshot(postgres_database, monkeypatch, scenario) -> None:
    check_api_snapshot(postgres_database, monkeypatch, scenario)


def test_postgres_audit_csv_includes_all_matching_events(monkeypatch) -> None:
    with isolated_postgres() as url:
        check_complete_audit_export(url, monkeypatch)


def test_postgres_backend_slack_installation_upsert(postgres_repository) -> None:
    repo = postgres_repository
    repo.upsert_slack_installation(
        team_id="T-CI",
        team_name="CI Workspace",
        bot_token="xoxb-ci-1",
    )
    fetched = repo.get_slack_installation("T-CI")
    assert fetched is not None and fetched["bot_token"] == "xoxb-ci-1"

    repo.upsert_slack_installation(
        team_id="T-CI",
        team_name="CI Workspace",
        bot_token="xoxb-ci-2",
    )
    refreshed = repo.get_slack_installation("T-CI")
    assert refreshed is not None and refreshed["bot_token"] == "xoxb-ci-2"


def test_postgres_backend_query_filters_and_pagination(postgres_repository) -> None:
    repo = postgres_repository
    initial_total = repo.query_projects(limit=1000)["total"]

    binary_a = repo.create_project(_payload("Filter binary A", "binary"))
    binary_b = repo.create_project(_payload("Filter binary B", "binary"))
    repo.create_project(_payload("Filter continuous", "continuous"))
    ratio_project = repo.create_project(_payload("Filter ratio", "ratio"))
    repo.archive_project(binary_b["id"])

    only_binary = repo.query_projects(metric_type="binary", status="active")
    binary_ids = {p["id"] for p in only_binary["projects"]}
    assert binary_a["id"] in binary_ids
    assert binary_b["id"] not in binary_ids

    only_ratio = repo.query_projects(metric_type="ratio", status="active")
    assert {p["id"] for p in only_ratio["projects"]} == {ratio_project["id"]}

    archived = repo.query_projects(status="archived")
    assert binary_b["id"] in {p["id"] for p in archived["projects"]}

    paged = repo.query_projects(limit=1, offset=0)
    assert len(paged["projects"]) == 1
    # +3 created, but binary_b is archived → +2 in default status="active" filter.
    assert paged["total"] >= initial_total + 2


def test_postgres_listed_duration_belongs_to_the_saved_analysis(postgres_repository) -> None:
    check_listed_analysis_duration(postgres_repository)


def test_postgres_legacy_analysis_snapshot_is_visible_in_project_lists_and_details(postgres_repository) -> None:
    check_legacy_analysis_snapshot_visibility(postgres_repository)


def test_postgres_listed_planned_durations_match_history_and_determine_page_order(postgres_repository) -> None:
    check_listed_planned_durations(postgres_repository)


def test_postgres_tied_project_pages_use_a_stable_order(postgres_repository) -> None:
    check_tied_project_pages(postgres_repository)


def test_postgres_duration_sort_pages_put_unanalyzed_projects_last(postgres_repository) -> None:
    repo = postgres_repository
    for suffix, days in (("Long", 18), ("Missing", None), ("Short", 6)):
        project = repo.create_project(_payload(f"Duration page {suffix}", "binary"))
        if days is not None:
            repo.record_analysis(project["id"], {"report": {"calculations": {"estimated_duration_days": days}}})

    for direction, expected in (("asc", [6, 18, None]), ("desc", [18, 6, None])):
        pages = [
            repo.query_projects(q="Duration page", sort_by="duration_days", sort_dir=direction, limit=1, offset=offset)
            for offset in range(3)
        ]
        assert [page["projects"][0]["duration_days"] for page in pages] == expected
        assert [page["has_more"] for page in pages] == [True, True, False]


def test_postgres_backend_cuped_aggregates_round_trip(postgres_repository) -> None:
    # Exercises the E5 pre-period ingestion (ON CONFLICT dedup) and the CUPED sufficient-statistics
    # CTE on a real Postgres, validating the portable dual-backend SQL (translated ? -> %s).
    repo = postgres_repository
    project = repo.create_project(_payload("CUPED PG", "continuous"))
    exp = project["id"]
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 0},  # no covariate -> excluded
            {"user_id": "u4", "variation_index": 1},
            {"user_id": "u5", "variation_index": 1},
            {"user_id": "uH", "variation_index": -1},  # holdout -> excluded
        ],
    )
    assert repo.record_pre_period_values(
        exp,
        [
            {"user_id": "u1", "value": 10.0},
            {"user_id": "u2", "value": 20.0},
            {"user_id": "u4", "value": 40.0},
            {"user_id": "u5", "value": 50.0},
        ],
    ) == {"received": 4, "recorded": 4, "deduplicated": 0}
    # First-write-wins dedup holds on Postgres too.
    assert repo.record_pre_period_values(exp, [{"user_id": "u1", "value": 99.0}])["deduplicated"] == 1
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "aov", "value": 2.0},
            {"user_id": "u2", "metric": "aov", "value": 3.0},
            {"user_id": "u4", "metric": "aov", "value": 5.0},
            # u5 has no conversion -> Y = 0
        ],
    )

    aggregates = repo.get_cuped_aggregates(exp, "aov")
    assert aggregates is not None
    assert aggregates["covariate_names"] == ["__default__"]  # legacy single-covariate ingestion
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}
    assert by_index[0]["n"] == 2  # u1, u2 (u3 has no covariate)
    assert by_index[0]["sum_x"] == [30.0]
    assert by_index[0]["sum_y"] == 5.0
    assert by_index[0]["sum_xy"] == [80.0]  # 10*2 + 20*3
    assert by_index[0]["centered_syy"] == pytest.approx(0.5)
    assert by_index[0]["centered_sxy"] == pytest.approx([5.0])
    assert by_index[0]["centered_sxx"][0] == pytest.approx([50.0])
    assert by_index[1]["n"] == 2  # u4, u5
    assert by_index[1]["sum_y"] == 5.0  # u4: 5.0 + u5: 0
    assert by_index[1]["sum_xy"] == [200.0]  # 40*5 + 50*0
    assert by_index[1]["centered_syy"] == pytest.approx(12.5)
    assert by_index[1]["centered_sxy"] == pytest.approx([-25.0])
    assert by_index[1]["centered_sxx"][0] == pytest.approx([50.0])
    assert -1 not in by_index  # holdout never appears
    assert aggregates["population_policy_version"] == "analytical_population_v1"


def test_postgres_backend_multi_cuped_aggregates_round_trip(postgres_repository) -> None:
    # Exercises the F3a multi-covariate CUPED rollup (covariate discovery + the self-join cross-moment
    # CTEs + the complete-vector HAVING filter) on a real Postgres, validating the portable dual-backend
    # SQL (translated ? -> %s) that cannot be checked on Windows without a Postgres.
    repo = postgres_repository
    project = repo.create_project(_payload("Multi CUPED PG", "continuous"))
    exp = project["id"]
    repo.record_exposures(
        exp,
        [
            {"user_id": "a", "variation_index": 0},
            {"user_id": "b", "variation_index": 0},
            {"user_id": "c", "variation_index": 0},  # only one covariate -> incomplete -> excluded
        ],
    )
    repo.record_pre_period_values(
        exp,
        [
            {"user_id": "a", "covariate_name": "spend", "value": 2.0},
            {"user_id": "a", "covariate_name": "visits", "value": 1.0},
            {"user_id": "b", "covariate_name": "spend", "value": 4.0},
            {"user_id": "b", "covariate_name": "visits", "value": 3.0},
            {"user_id": "c", "covariate_name": "spend", "value": 9.0},  # no "visits"
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "a", "metric": "aov", "value": 10.0},
            {"user_id": "b", "metric": "aov", "value": 20.0},
        ],
    )

    aggregates = repo.get_cuped_aggregates(exp, "aov")
    assert aggregates is not None
    assert aggregates["covariate_names"] == ["spend", "visits"]  # discovered, sorted
    assert aggregates["too_many_covariates"] is False
    arm0 = {arm["variation_index"]: arm for arm in aggregates["variations"]}[0]
    assert arm0["n"] == 2  # a, b (c dropped — incomplete vector)
    assert arm0["sum_x"] == [6.0, 4.0]  # spend 2+4, visits 1+3
    assert arm0["sum_y"] == 30.0 and arm0["sum_y2"] == 500.0
    assert arm0["sum_xx"] == [[20.0, 14.0], [14.0, 10.0]]  # symmetric raw cross-moments
    assert arm0["sum_xy"] == [100.0, 70.0]  # spend*y 20+80, visits*y 10+60
    assert arm0["centered_syy"] == pytest.approx(50.0)
    assert arm0["centered_sxy"] == pytest.approx([10.0, 10.0])
    assert arm0["centered_sxx"][0] == pytest.approx([2.0, 2.0])
    assert arm0["centered_sxx"][1] == pytest.approx([2.0, 2.0])
    assert aggregates["population_policy_version"] == "analytical_population_v1"


def test_postgres_backend_ratio_aggregates_round_trip(postgres_repository) -> None:
    # Exercises the F2 ratio sufficient-statistics CTE (numerator/denominator CASE rollup) on a real
    # Postgres, validating the portable dual-backend SQL (translated ? -> %s). The CTE is independent
    # of the design metric_type — it rolls up two named conversion metrics per exposed user.
    repo = postgres_repository
    project = repo.create_project(_payload("Ratio PG", "binary"))
    exp = project["id"]
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 1},
            {"user_id": "u4", "variation_index": 1},  # exposed, no events -> (x=0, y=0)
            {"user_id": "uH", "variation_index": -1},  # holdout -> excluded
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "clicks", "value": 2.0},
            {"user_id": "u1", "metric": "impressions", "value": 10.0},
            {"user_id": "u2", "metric": "clicks", "value": 1.0},
            {"user_id": "u2", "metric": "impressions", "value": 20.0},
            {"user_id": "u3", "metric": "clicks", "value": 5.0},
            {"user_id": "u3", "metric": "impressions", "value": 50.0},
            {"user_id": "uH", "metric": "clicks", "value": 100.0},  # holdout -> excluded
        ],
    )
    mean = 1e9
    x_offsets = (-2.0, -1.0, 0.0, 1.0, 2.0)
    y_offsets = (-2.0, 0.0, 1.0, -1.0, 2.0)
    large_users = [f"large_{index}" for index in range(len(x_offsets))]
    repo.record_exposures(
        exp,
        [{"user_id": user_id, "variation_index": 2} for user_id in large_users],
    )
    large_conversions: list[dict[str, object]] = []
    for user_id, x_offset, y_offset in zip(
        large_users, x_offsets, y_offsets, strict=True
    ):
        large_conversions.extend(
            [
                {"user_id": user_id, "metric": "impressions", "value": mean + x_offset},
                {"user_id": user_id, "metric": "clicks", "value": mean + y_offset},
            ]
        )
    repo.record_conversions(exp, large_conversions)

    aggregates = repo.get_ratio_aggregates(exp, "clicks", "impressions")
    assert aggregates is not None
    assert aggregates["population_policy_version"] == "analytical_population_v1"
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}
    assert by_index[0]["n"] == 2  # u1, u2
    assert by_index[0]["sum_x"] == 30.0  # impressions 10 + 20
    assert by_index[0]["sum_y"] == 3.0  # clicks 2 + 1
    assert by_index[0]["sum_xy"] == 40.0  # 10*2 + 20*1
    assert by_index[0]["centered_sxx"] == pytest.approx(50.0)
    assert by_index[0]["centered_syy"] == pytest.approx(0.5)
    assert by_index[0]["centered_sxy"] == pytest.approx(-5.0)
    assert "sum_x2" in by_index[0] and "sum_y2" in by_index[0]
    assert by_index[1]["n"] == 2  # u3, u4 (u4 has no events but is still counted)
    assert by_index[1]["sum_x"] == 50.0
    assert by_index[1]["sum_xy"] == 250.0  # 50*5 + 0
    assert by_index[2]["centered_sxx"] == pytest.approx(10.0, abs=1e-6)
    assert by_index[2]["centered_syy"] == pytest.approx(10.0, abs=1e-6)
    assert by_index[2]["centered_sxy"] == pytest.approx(7.0, abs=1e-6)
    assert -1 not in by_index  # holdout never appears


def test_postgres_backend_stratified_aggregates_round_trip(postgres_repository) -> None:
    # Exercises the F3b post-stratification rollup (user_strata inner join + GROUP BY stratum,
    # variation) on a real Postgres, validating the portable dual-backend SQL (translated ? -> %s)
    # and first-write-wins strata dedup that cannot be checked on Windows without a Postgres.
    repo = postgres_repository
    project = repo.create_project(_payload("Stratified PG", "binary"))
    exp = project["id"]
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 1},
            {"user_id": "u4", "variation_index": 1},
            {"user_id": "u5", "variation_index": 0},  # no stratum -> excluded
            {"user_id": "u6", "variation_index": 0},
            {"user_id": "uH", "variation_index": -1},  # holdout -> excluded
        ],
    )
    assert repo.record_strata(
        exp,
        [
            {"user_id": "u1", "stratum": "ios"},
            {"user_id": "u2", "stratum": "android"},
            {"user_id": "u3", "stratum": "ios"},
            {"user_id": "u4", "stratum": "android"},
            {"user_id": "u6", "stratum": "ios"},
        ],
    ) == {"received": 5, "recorded": 5, "deduplicated": 0}
    # First-write-wins dedup holds on Postgres too.
    assert repo.record_strata(exp, [{"user_id": "u1", "stratum": "android"}])["deduplicated"] == 1
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "purchase", "value": 1.0},
            {"user_id": "u3", "metric": "purchase", "value": 1.0},
        ],
    )

    aggregates = repo.get_stratified_aggregates(exp, "purchase")
    assert aggregates is not None
    assert aggregates["num_strata"] == 2
    by_name = {stratum["stratum"]: stratum for stratum in aggregates["strata"]}
    assert sorted(by_name) == ["android", "ios"]
    ios = {arm["variation_index"]: arm for arm in by_name["ios"]["variations"]}
    assert ios[0]["exposed_users"] == 2 and ios[0]["converted_users"] == 1  # u1 + u6
    assert ios[0]["value_centered_ss"] == pytest.approx(0.5)
    assert "value_sq_sum" in ios[0]
    assert ios[1]["exposed_users"] == 1 and ios[1]["converted_users"] == 1  # u3
    android = {arm["variation_index"]: arm for arm in by_name["android"]["variations"]}
    assert android[0]["exposed_users"] == 1 and android[0]["converted_users"] == 0  # u2
    assert android[1]["exposed_users"] == 1 and android[1]["converted_users"] == 0  # u4
    total_users = sum(arm["exposed_users"] for s in aggregates["strata"] for arm in s["variations"])
    assert total_users == 5  # u5 (no stratum) and uH (holdout) never appear


def test_postgres_backend_holdout_aggregates_round_trip(postgres_repository) -> None:
    # Exercises the F5 holdout rollup (variation_index = -1 selection) on a real Postgres, validating
    # the portable dual-backend SQL (translated ? -> %s) and that record_holdout writes the held-back
    # tail as -1 exposures with first-write-wins dedup — neither checkable on Windows without Postgres.
    repo = postgres_repository
    project = repo.create_project(_payload("Holdout PG", "binary"))
    exp = project["id"]
    repo.record_exposures(
        exp,
        [
            {"user_id": "t1", "variation_index": 1},
            {"user_id": "t2", "variation_index": 1},
            {"user_id": "c1", "variation_index": 0},
        ],
    )
    assert repo.record_holdout(
        exp, [{"user_id": "h1"}, {"user_id": "h2"}, {"user_id": "h3"}]
    ) == {"received": 3, "recorded": 3, "deduplicated": 0}
    # A user already exposed to an arm cannot also be held back (first-write-wins on the exposure key).
    assert repo.record_holdout(exp, [{"user_id": "t1"}])["deduplicated"] == 1
    repo.record_conversions(
        exp,
        [
            {"user_id": "t1", "metric": "purchase", "value": 1.0},
            {"user_id": "h1", "metric": "purchase", "value": 1.0},
            {"user_id": "h2", "metric": "purchase", "value": 1.0},
        ],
    )

    holdout = repo.get_holdout_aggregates(exp, "purchase")
    assert holdout is not None
    assert holdout["holdout"]["exposed_users"] == 3  # h1, h2, h3 (t1 stayed in its arm)
    assert holdout["holdout"]["converted_users"] == 2  # h1, h2
    assert holdout["holdout"]["value_sum"] == 2.0
    assert holdout["holdout"]["value_centered_ss"] == pytest.approx(2.0 / 3.0)
    assert "value_sq_sum" in holdout["holdout"]

    # The held-back tail never leaks into the per-arm primary rollup (variation_index >= 0).
    arms = repo.get_experiment_analysis_aggregates(exp, "purchase")
    assert arms is not None
    by_index = {arm["variation_index"]: arm for arm in arms["variations"]}
    assert -1 not in by_index
    assert by_index[1]["exposed_users"] == 2  # t1, t2
    assert by_index[1]["converted_users"] == 1  # t1
    assert by_index[1]["value_centered_ss"] == pytest.approx(0.5)


def test_postgres_backend_event_time_occurred_at_round_trip(postgres_repository) -> None:
    # Exercises the P4.1 event-time column (occurred_at) on a real Postgres: a supplied client event
    # time is stored distinctly from created_at, an omitted one defaults to the server-receive time,
    # and holdout's -1 tail keeps the NOT NULL column populated. None of this is checkable on Windows
    # without a Postgres (the SQLite suite covers the same behaviour on its own backend).
    repo = postgres_repository
    project = repo.create_project(_payload("Event-time PG", "binary"))
    exp = project["id"]
    exposure_time = datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC)
    conversion_time = datetime(2026, 5, 1, 13, 0, 0, tzinfo=UTC)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0, "occurred_at": exposure_time},
            {"user_id": "u2", "variation_index": 1},  # no occurred_at -> defaults to created_at
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "purchase", "occurred_at": conversion_time},
            {"user_id": "u2", "metric": "purchase"},  # no occurred_at -> defaults to created_at
        ],
    )
    repo.record_holdout(exp, [{"user_id": "h1"}])

    with repo._backend._transaction() as connection:  # type: ignore[attr-defined]
        exposures = {
            row["user_id"]: (row["created_at"], row["occurred_at"])
            for row in connection.execute(
                "SELECT user_id, created_at, occurred_at FROM exposures WHERE experiment_id = ?",
                (exp,),
            ).fetchall()
        }
        conversions = {
            row["user_id"]: (row["created_at"], row["occurred_at"])
            for row in connection.execute(
                "SELECT user_id, created_at, occurred_at FROM conversions WHERE experiment_id = ?",
                (exp,),
            ).fetchall()
        }

    # Supplied event time is stored (UTC-normalized), separate from the server-receive time.
    assert exposures["u1"][1] == exposure_time.isoformat()
    assert exposures["u1"][1] != exposures["u1"][0]
    assert conversions["u1"][1] == conversion_time.isoformat()
    # Omitted event time and the holdout tail default to the server-receive time.
    assert exposures["u2"][1] == exposures["u2"][0]
    assert conversions["u2"][1] == conversions["u2"][0]
    assert exposures["h1"][1] == exposures["h1"][0]


def test_postgres_backend_event_timing_summary_round_trip(postgres_repository) -> None:
    # Exercises the P4.2 late / out-of-order classification on a real Postgres: the timing query
    # joins conversions to exposures and the counts come back correctly through the dual-backend SQL.
    # Not checkable on Windows without a Postgres (the SQLite suite covers the same logic).
    repo = postgres_repository
    project = repo.create_project(_payload("Event-timing PG", "binary"))
    exp = project["id"]

    def at(day: int) -> datetime:
        return datetime(2026, 6, day, 12, 0, 0, tzinfo=UTC)

    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0, "occurred_at": at(1)},
            {"user_id": "u2", "variation_index": 1, "occurred_at": at(1)},
            {"user_id": "u3", "variation_index": 0, "occurred_at": at(10)},
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "purchase", "occurred_at": at(2)},  # in-window
            {"user_id": "u2", "metric": "purchase", "occurred_at": at(25)},  # late (+24d > 14)
            {"user_id": "u3", "metric": "purchase", "occurred_at": at(8)},  # out-of-order
        ],
    )
    repo.record_holdout(exp, [{"user_id": "h1"}])
    repo.record_conversions(exp, [{"user_id": "h1", "metric": "purchase", "occurred_at": at(2)}])

    summary = repo.get_event_timing_summary(exp, "purchase", 14.0)
    assert summary is not None
    assert summary["in_window"] == 1
    assert summary["late"] == 1
    assert summary["out_of_order"] == 1
    assert summary["total"] == 3  # holdout conversion excluded


def test_postgres_backend_identity_resolution_round_trip(postgres_repository) -> None:
    # Exercises the P4.3 identity-resolution rollup on a real Postgres: the resolution CTE folds each
    # user's events onto their canonical id (COALESCE + string `||` order key + MIN first-exposure-wins
    # + the EXISTS summary subqueries) — the dual-backend SQL paths most prone to SQLite/Postgres
    # divergence. Not checkable on Windows without a Postgres (the SQLite suite covers the same logic).
    repo = postgres_repository
    project = repo.create_project(_payload("Identity PG", "binary"))
    exp = project["id"]

    def at(day: int) -> datetime:
        return datetime(2026, 6, day, 12, 0, 0, tzinfo=UTC)

    # 'anon' exposed first (arm 0), re-exposed after login as 'user' (arm 1); a conversion lands under
    # 'user'. After linking anon → user the person is one canonical unit in their first arm (0).
    repo.record_exposures(exp, [{"user_id": "anon", "variation_index": 0, "occurred_at": at(1)}])
    repo.record_exposures(exp, [{"user_id": "user", "variation_index": 1, "occurred_at": at(2)}])
    repo.record_conversions(exp, [{"user_id": "user", "metric": "purchase", "occurred_at": at(3)}])
    repo.record_identities(exp, [{"anonymous_id": "anon", "canonical_id": "user"}])

    aggregates = repo.get_experiment_analysis_aggregates(exp, "purchase")
    assert aggregates is not None
    by_index = {v["variation_index"]: v for v in aggregates["variations"]}
    # Collapsed to one canonical user in arm 0 (first-exposure-wins); no SRM inflation.
    assert sum(v["exposed_users"] for v in aggregates["variations"]) == 1
    assert by_index[0]["exposed_users"] == 1
    assert by_index[0]["converted_users"] == 1  # 'user' conversion resolves onto the canonical unit

    summary = repo.get_identity_resolution_summary(exp)
    assert summary is not None
    assert summary["linked_identities"] == 1
    assert summary["canonicalized_events"] == 1  # the 'anon' exposure was re-attributed
    assert summary["merged_users"] == 1

    # First-write-wins canonical + self-link skip behave the same on Postgres.
    assert repo.record_identities(exp, [{"anonymous_id": "anon", "canonical_id": "other"}])["recorded"] == 0
    assert repo.record_identities(exp, [{"anonymous_id": "z", "canonical_id": "z"}]) == {
        "received": 1,
        "recorded": 0,
        "deduplicated": 0,
    }


def test_postgres_backend_exclusion_filter_round_trip(postgres_repository) -> None:
    # Exercises the P4.4 bot / fraud filter on a real Postgres: the rollup's two NOT EXISTS anti-joins
    # (manual deny-list + rate-spike HAVING COUNT) and the exclusion summary's CASE/EXISTS counts — the
    # dual-backend SQL added on top of the resolution CTE. Not checkable on Windows without a Postgres.
    from app.backend.app.constants import BOT_CONVERSION_EVENT_THRESHOLD

    repo = postgres_repository
    project = repo.create_project(_payload("Exclusion PG", "binary"))
    exp = project["id"]

    repo.record_exposures(
        exp,
        [
            {"user_id": "human", "variation_index": 1},
            {"user_id": "manual_bad", "variation_index": 1},
            {"user_id": "bot", "variation_index": 1},
        ],
    )
    repo.record_conversions(exp, [{"user_id": "human", "metric": "purchase"}])
    repo.record_conversions(
        exp,
        [
            {"user_id": "bot", "metric": "purchase", "idempotency_key": f"k{i}"}
            for i in range(BOT_CONVERSION_EVENT_THRESHOLD + 1)
        ],
    )
    repo.record_exclusions(exp, [{"user_id": "manual_bad", "exclusion_reason": "fraud"}])

    aggregates = repo.get_experiment_analysis_aggregates(exp, "purchase")
    assert aggregates is not None
    arm = next(v for v in aggregates["variations"] if v["variation_index"] == 1)
    assert arm["exposed_users"] == 1  # only 'human'; 'manual_bad' + 'bot' removed
    summary = repo.get_exclusion_summary(exp, "purchase")
    assert summary is not None
    assert summary["manual_filtered"] == 1
    assert summary["rate_spike_filtered"] == 1
    assert summary["total_filtered"] == 2
    # First-write-wins on the deny-list behaves the same on Postgres.
    assert repo.record_exclusions(exp, [{"user_id": "manual_bad", "exclusion_reason": "other"}])["recorded"] == 0


def test_postgres_backend_monitoring_plan_round_trip(postgres_repository) -> None:
    # First-plan-wins, compare-and-swap, JSON round trip and cascade on project deletion.
    repo = postgres_repository
    exp = repo.create_project(_payload("Monitoring plan PG", "binary"))["id"]
    assert repo.get_monitoring_plan(exp) is None

    plan = {
        "inputs": {"metric_type": "binary", "alpha": 0.05, "traffic_split": [50, 50], "n_looks": 2},
        "n_looks": 2,
        "planned_sample_size_per_variant": 15308,
        "boundaries": [{"look": 1, "z_boundary": 2.9626}, {"look": 2, "z_boundary": 1.9686}],
    }
    assert repo.save_monitoring_plan(exp, plan) == plan
    assert repo.get_monitoring_plan(exp) == plan

    replanned = {**plan, "planned_sample_size_per_variant": 4000}
    # A second first-writer loses and gets the stored plan back.
    assert repo.save_monitoring_plan(exp, replanned) == plan
    assert repo.save_monitoring_plan(exp, replanned, replaces=replanned) == plan
    assert repo.save_monitoring_plan(exp, replanned, replaces=plan) == replanned
    assert repo.get_monitoring_plan(exp) == replanned

    repo.delete_project(exp)
    assert repo.get_monitoring_plan(exp) is None


def test_postgres_exposures_bind_the_design_committed_by_a_concurrent_editor(postgres_repository) -> None:
    from app.backend.tests.test_api_routes import _full_payload

    repo = postgres_repository
    design = _full_payload()
    exp = repo.create_project(design)["id"]
    design["metrics"]["mde_pct"] = 10
    started = Event()

    def expose():
        started.set()
        return repo.record_exposures(exp, [{"user_id": "u1", "variation_index": 0}])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with repo._transaction() as editor:
            editor.execute("UPDATE projects SET payload_json = ? WHERE id = ?", (JsonParam(design), exp))
            pending = pool.submit(expose)
            assert started.wait(timeout=5)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.1)
        assert pending.result(timeout=5)["recorded"] == 1
    assert repo.get_monitoring_plan(exp)["inputs"]["mde_pct"] == 10
    design["metrics"]["mde_pct"] = 20
    repo.update_project(exp, design)
    assert repo.get_monitoring_plan(exp)["inputs"]["mde_pct"] == 20


def test_postgres_bind_keeps_a_first_plan_from_an_older_writer(postgres_repository) -> None:
    from app.backend.app.services.live_stats.primary import compute_monitoring_plan
    from app.backend.tests.test_api_routes import _full_payload

    repo = postgres_repository
    design = _full_payload()
    exp = repo.create_project(design)["id"]
    plan = compute_monitoring_plan(design, design["constraints"].get("n_looks", 1))
    assert plan is not None
    earlier = {**plan, "planned_sample_size_per_variant": plan["planned_sample_size_per_variant"] + 100}
    started = Event()

    def bind():
        started.set()
        return repo.bind_monitoring_plan(exp)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with repo._transaction() as legacy:
            # The application before the project-lock migration inserted directly. Its
            # winning plan is still uncommitted when the new release starts binding.
            legacy.execute(
                "INSERT INTO monitoring_plans (experiment_id, plan_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (exp, json.dumps(earlier), "2025-01-01", "2025-01-01"),
            )
            pending = pool.submit(bind)
            assert started.wait(timeout=5)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.1)
        assert pending.result(timeout=5) == earlier
    assert repo.get_monitoring_plan(exp) == earlier


def test_readyz_uses_postgres_checks_without_sqlite_regression(monkeypatch) -> None:
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    repository = SimpleNamespace(
        backend_name="postgres",
        schema_version=7,
        has_api_keys=lambda: False,
        set_webhook_service=lambda webhook_service: None,
        get_diagnostics_summary=lambda: {
            "db_path": "postgresql://postgres:postgres@localhost:5432/abtest",
            "db_parent_path": "localhost:5432",
            "db_exists": True,
            "db_size_bytes": 1024,
            "disk_free_bytes": 0,
            "schema_version": 7,
            "sqlite_user_version": 7,
            "busy_timeout_ms": 0,
            "journal_mode": "POSTGRES",
            "synchronous": "READ COMMITTED",
            "write_probe_ok": True,
            "write_probe_detail": "BEGIN succeeded",
            "projects_total": 0,
            "archived_projects_total": 0,
            "analysis_runs_total": 0,
            "export_events_total": 0,
            "project_revisions_total": 0,
            "workspace_bundle_schema_version": 3,
            "workspace_signature_enabled": False,
            "latest_project_updated_at": None,
        },
        close=lambda: None,
    )

    with patch("app.backend.app.main.ProjectRepository", return_value=repository):
        with patch("app.backend.app.main.WebhookService") as webhook_service_cls:
            webhook_service = webhook_service_cls.return_value
            webhook_service.shutdown.return_value = None

            with TestClient(create_app()) as client:
                response = client.get("/readyz")

    assert response.status_code == 200
    checks = response.json()["checks"]
    assert any(check["name"] == "postgres_storage" and check["ok"] is True for check in checks)
    assert any(check["name"] == "postgres_write_probe" and check["ok"] is True for check in checks)
    assert not any(check["name"] == "sqlite_journal_mode" for check in checks)
    get_settings.cache_clear()


# --- F-02: the PostgreSQL upgrade path -------------------------------------------------------
#
# `CREATE TABLE IF NOT EXISTS` is a no-op on a table that already exists, so `occurred_at`
# (added to exposures/conversions on 2026-06-26; both tables created 2026-06-14) never reached
# a database provisioned in that window. These drills prove the migration runner repairs such a
# database without losing rows, and that readiness now refuses to serve one that is behind.


def _legacy_database(connection_url: str) -> None:
    """Rewind a current database to its pre-2026-06-26 shape, keeping the rows.

    Building the old schema by hand would drift from the real one; rewinding the real schema
    cannot. Dropping `schema_migrations` reproduces a database that predates the runner itself.
    """
    import psycopg

    with psycopg.connect(connection_url, autocommit=True) as connection:
        connection.execute("ALTER TABLE exposures DROP COLUMN occurred_at")
        connection.execute("ALTER TABLE conversions DROP COLUMN occurred_at")
        connection.execute("DROP TABLE IF EXISTS schema_migrations")


def _seed_legacy_rows(connection_url: str, project_id: str) -> str:
    import psycopg

    created_at = "2026-06-20T10:00:00+00:00"
    with psycopg.connect(connection_url, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            ("exposure-legacy", project_id, "user-1", 1, created_at),
        )
        connection.execute(
            "INSERT INTO conversions (id, experiment_id, user_id, metric, value, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            ("conversion-legacy", project_id, "user-1", "purchase", 1.0, created_at),
        )
    return created_at


def test_postgres_migrates_a_legacy_database_without_losing_data() -> None:
    import psycopg

    with isolated_postgres() as url:
        repository = ProjectRepository(url, pool_size=2)
        project = repository.create_project(_payload("Legacy project", "binary"))
        repository.close()

        _legacy_database(url)
        created_at = _seed_legacy_rows(url, project["id"])

        # The upgrade: a current build opening an old database.
        migrated = ProjectRepository(url, pool_size=2)

        with psycopg.connect(url, autocommit=True) as connection:
            exposure = connection.execute(
                "SELECT occurred_at, created_at FROM exposures WHERE id = 'exposure-legacy'"
            ).fetchone()
            conversion = connection.execute(
                "SELECT occurred_at, created_at FROM conversions WHERE id = 'conversion-legacy'"
            ).fetchone()
            nullability = connection.execute(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_name = 'exposures' AND column_name = 'occurred_at'"
            ).fetchone()
            recorded_version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()

        # The column is back, backfilled from created_at — and the rows are still there.
        assert exposure == (created_at, created_at)
        assert conversion == (created_at, created_at)
        assert nullability == ("NO",)
        assert recorded_version == (EXPECTED_POSTGRES_SCHEMA_VERSION,)
        assert migrated.get_project(project["id"])["project_name"] == "Legacy project"
        assert migrated.read_applied_schema_version() == EXPECTED_POSTGRES_SCHEMA_VERSION

        migrated.close()


def test_postgres_migrations_are_idempotent_across_restarts() -> None:
    import psycopg

    with isolated_postgres() as url:
        for _ in range(3):
            repository = ProjectRepository(url, pool_size=2)
            repository.close()

        with psycopg.connect(url, autocommit=True) as connection:
            rows = connection.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()

        # Restarting must not re-apply or duplicate a migration.
        assert rows == [(migration.version,) for migration in POSTGRES_MIGRATIONS]


def test_readyz_reports_503_when_the_database_is_behind_the_expected_schema(monkeypatch) -> None:
    """The check that used to compare a constant with itself must now catch a real drift."""
    import psycopg

    with isolated_postgres() as url:
        monkeypatch.setenv("AB_DATABASE_URL", url)
        monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
        monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
        get_settings.cache_clear()
        try:
            with TestClient(create_app()) as client:
                healthy = client.get("/readyz")
                assert healthy.status_code == 200

                # Simulate a deploy whose migration never ran: the code expects N, the database is at 0.
                with psycopg.connect(url, autocommit=True) as connection:
                    connection.execute("DELETE FROM schema_migrations")

                degraded = client.get("/readyz")
                assert degraded.status_code == 503
                checks = {check["name"]: check for check in degraded.json()["checks"]}
                assert checks["postgres_schema_version"]["ok"] is False
                assert "pending migration" in checks["postgres_schema_version"]["detail"]
        finally:
            get_settings.cache_clear()


def test_postgres_evidence_job_store_enforces_the_cas_contract(
    postgres_repository,
) -> None:
    now = datetime(2026, 8, 22, 17, 0, tzinfo=UTC)
    job = create_evidence_job(
        job_id="job_postgres_contract",
        kind="analysis",
        protocol_revision_id="sha256:" + "d" * 64,
        runnable_input=EvidenceJobInput(
            protocol_path="inputs/protocol.json",
            source_path="inputs/aggregate.parquet",
            actor_ref="postgres-operator",
            output_path="bundles/job_postgres_contract.tmk",
        ),
        budget=EvidenceJobBudget(
            max_wall_time_ms=30_000,
            max_memory_bytes=268_435_456,
            max_scan_rows=1_000_000,
            max_output_bytes=16_777_216,
        ),
        created_at=now,
    )
    store = postgres_repository.create_evidence_job_store()

    assert store.create(job) is True
    assert store.create(job) is False
    assert store.get(job.job_id) == job
    coordinator = EvidenceJobCoordinator(store)
    running = coordinator.claim(
        job.job_id,
        lease_token="postgres-worker:lease",
        now=now + timedelta(seconds=1),
        lease_expires_at=now + timedelta(seconds=31),
    )
    with pytest.raises(JobStateError, match="cannot claim"):
        coordinator.claim(
            job.job_id,
            lease_token="postgres-worker:duplicate",
            now=now + timedelta(seconds=2),
            lease_expires_at=now + timedelta(seconds=32),
        )
    with pytest.raises(JobStateError, match="does not own"):
        coordinator.renew_lease(
            job.job_id,
            lease_token="postgres-worker:wrong",
            now=now + timedelta(seconds=2),
            lease_expires_at=now + timedelta(seconds=62),
        )
    running = coordinator.renew_lease(
        job.job_id,
        lease_token="postgres-worker:lease",
        now=now + timedelta(seconds=2),
        lease_expires_at=now + timedelta(seconds=62),
    )
    stale_success = succeed_evidence_job(
        running,
        publication=JobPublication(
            run_id="run_postgres_contract",
            bundle_id="sha256:" + "f" * 64,
            artifact_ref="bundles/run_postgres_contract.tmk",
        ),
        lease_token="postgres-worker:lease",
        now=now + timedelta(seconds=4),
    )

    assert coordinator.request_cancel(
        job.job_id, now=now + timedelta(seconds=3)
    ).status == "cancel_requested"
    assert store.compare_and_swap(
        stale_success, expected_revision=running.revision
    ) is False
    coordinator.recover_unfinished(now=now + timedelta(seconds=63))
    persisted = store.get(job.job_id)
    assert persisted is not None
    assert persisted.status == "cancelled"
    assert persisted.publication is None


def test_postgres_evidence_job_store_serializes_first_init_and_concurrent_cas(
    postgres_repository,
) -> None:
    with postgres_repository._backend._transaction() as connection:  # noqa: SLF001
        connection.execute("DROP TABLE IF EXISTS run_artifacts")
        connection.execute("DROP TABLE IF EXISTS evidence_artifacts")
        connection.execute("DROP TABLE IF EXISTS evidence_run_capabilities")
        connection.execute("DROP TABLE IF EXISTS evidence_runs")
        connection.execute("DROP TABLE IF EXISTS evidence_jobs")
        connection.execute("DROP TABLE IF EXISTS evidence_schema_migrations")
    init_barrier = Barrier(2)

    def initialize(_: int) -> SqlEvidenceJobStore:
        init_barrier.wait(timeout=10)
        return postgres_repository.create_evidence_job_store()

    with ThreadPoolExecutor(max_workers=2) as executor:
        stores = list(executor.map(initialize, range(2)))

    now = datetime(2026, 8, 22, 18, 0, tzinfo=UTC)
    job = create_evidence_job(
        job_id="job_postgres_concurrent",
        kind="preflight",
        protocol_revision_id="sha256:" + "1" * 64,
        request_digest="sha256:" + "2" * 64,
        created_at=now,
    )
    assert stores[0].create(job) is True
    first_claim = claim_evidence_job(
        job,
        lease_token="postgres-worker:first",
        now=now + timedelta(seconds=1),
        lease_expires_at=now + timedelta(seconds=31),
    )
    second_claim = claim_evidence_job(
        job,
        lease_token="postgres-worker:second",
        now=now + timedelta(seconds=1),
        lease_expires_at=now + timedelta(seconds=31),
    )
    cas_barrier = Barrier(2)

    def commit(pair: tuple[SqlEvidenceJobStore, EvidenceJob]) -> bool:
        store, replacement = pair
        cas_barrier.wait(timeout=10)
        return store.compare_and_swap(replacement, expected_revision=0)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                commit,
                ((stores[0], first_claim), (stores[1], second_claim)),
            )
        )

    assert sorted(outcomes) == [False, True]


def test_postgres_evidence_run_store_round_trips_an_append_only_artifact_set(
    postgres_repository,
    tmp_path: Path,
) -> None:
    run = completed_asos_run()
    coordinator = EvidenceJobCoordinator(postgres_repository.create_evidence_job_store())
    started_at = datetime.fromisoformat(run.started_at[:-1] + "+00:00")
    sealed_at = datetime.fromisoformat(run.sealed_at[:-1] + "+00:00")
    coordinator.create(
        create_evidence_job(
            job_id=run.origin_job_id,
            kind=run.kind,
            protocol_revision_id=run.protocol_revision_id,
            request_digest="sha256:" + "a" * 64,
            created_at=started_at - timedelta(seconds=1),
        )
    )
    coordinator.claim(
        run.origin_job_id,
        lease_token="postgres-worker:run-store",
        now=started_at,
        lease_expires_at=sealed_at + timedelta(days=1),
    )
    store = postgres_repository.create_evidence_run_store(tmp_path / "artifacts")

    assert isinstance(store, SqlEvidenceRunStore)
    assert store.create(run) is True
    assert store.create(run) is False
    assert store.get(run.run_id) == run


def test_postgres_modelled_review_survives_restart(
    postgres_database, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    writer, reader = uuid.uuid4().hex, uuid.uuid4().hex
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.setenv("AB_DATABASE_URL", postgres_database)
    monkeypatch.setenv("AB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setenv("AB_API_TOKEN", writer)
    monkeypatch.setenv("AB_READONLY_API_TOKEN", reader)
    monkeypatch.setenv("AB_API_KEYS_ONLY", "false")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    payload = {
        "example": "synthetic-guardrails",
        "unit": "assigned_users",
        "csv_row": "2000,240,2000,270,10,40,100,110",
    }
    get_settings.cache_clear()
    try:
        with TestClient(create_app(), headers={"Authorization": f"Bearer {writer}"}) as client:
            response = client.post("/api/v2/runs", json=payload)
            assert response.status_code == 201, response.text
            parent = response.json()
            path = f"/api/v2/runs/{parent['run_id']}"
            request = {"verdict": "hold", "rationale": "Review the refund breach.", "idempotency_key": uuid.uuid4().hex}
            decision = client.post(f"{path}/decisions", json=request)
            assert decision.status_code == 201, decision.text
            child = decision.json()

        with TestClient(create_app(), headers={"Authorization": f"Bearer {reader}"}) as client:
            assert client.post(f"{path}/decisions", json=request).status_code == 403
            retry = client.post(
                f"{path}/decisions", json=request, headers={"Authorization": f"Bearer {writer}"},
            )
            assert retry.status_code == 201, retry.text
            assert retry.json() == child
            reopened = client.get(path)
            assert reopened.status_code == 200, reopened.text
            assert reopened.json()["decisions"][0]["state"] == "proposed"
            download = client.get(f"/api/v2/runs/{child['run_id']}:review")
            assert download.status_code == 200, download.content[:200]
    finally:
        get_settings.cache_clear()

    recipient = tmp_path / "recipient"
    with ZipFile(BytesIO(download.content)) as archive:
        assert set(archive.namelist()) == {"analysis.tmk", "decision.tmk", "review.md"}
        archive.extractall(recipient)
    assert verify_review_handoff(recipient) == {
        "analysis_bundle_id": parent["bundle"]["bundle_id"],
        "decision_bundle_id": child["bundle"]["bundle_id"],
    }
