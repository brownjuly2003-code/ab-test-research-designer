"""Webhook outbox behavior (audit F-09).

The clock and DNS resolver are injected, so retry schedules and SSRF verdicts are
asserted without real sleeps or network lookups. Every test drives the public
surface: enqueue via ``log_audit_entry``, delivery via ``run_due_deliveries``.
"""

import gzip
import json
import sys
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.repository import ProjectRepository
from app.backend.app.schemas.api import WebhookDeliveryListResponse, WebhookTestResponse
from app.backend.app.services import webhook_service
from app.backend.app.services.webhook_service import WebhookService
from app.backend.tests.test_read_snapshots import commit_before_sql

PUBLIC_IP = "93.184.216.34"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 7, 12, 12, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def _repository() -> ProjectRepository:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    return ProjectRepository(str(db_path))


def _create_subscription(
    repository: ProjectRepository,
    *,
    name: str = "Partner endpoint",
    target_url: str = "https://example.com/webhook",
    secret: str = "top-secret",
    format: str = "generic",
    event_filter: list[str] | None = None,
    scope: str = "global",
    api_key_id: str | None = None,
) -> dict:
    return repository.create_webhook_subscription(
        name=name,
        target_url=target_url,
        secret=secret,
        format=format,
        event_filter=event_filter or [],
        scope=scope,
        api_key_id=api_key_id,
    )


def _service(
    repository: ProjectRepository,
    handler,
    *,
    environment: str = "production",
    clock: FakeClock | None = None,
    resolver=None,
) -> WebhookService:
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    service = WebhookService(
        repository,
        environment=environment,
        client=client,
        clock=clock,
        resolver=resolver or (lambda host: [PUBLIC_IP]),
    )
    repository.set_webhook_service(service)
    return service


def _log_event(repository: ProjectRepository, *, action: str = "api_key_created", key_id: str | None = None) -> dict:
    return repository.log_audit_entry(
        action=action,
        key_id=key_id,
        actor="admin_token",
        request_id="req-1",
        ip_address="127.0.0.1",
        project_id="project-1",
        project_name="Checkout redesign",
    )


def _deliveries(repository: ProjectRepository, subscription_id: str) -> list[dict]:
    return repository.list_webhook_deliveries(subscription_id, limit=50)["deliveries"]


def test_log_audit_entry_enqueues_pending_outbox_rows() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    _service(repository, lambda request: httpx.Response(200))

    _log_event(repository)

    deliveries = _deliveries(repository, subscription["id"])
    assert len(deliveries) == 1
    row = deliveries[0]
    assert row["status"] == "pending"
    assert row["attempt_count"] == 0
    assert row["next_attempt_at"] is not None
    assert row["lease_expires_at"] is None


WORKER_RACES = ["rescheduled", "late-response", "expired-batch", "expired-claim", "expired-lookup"]


def check_worker_race(repo, monkeypatch, scenario):
    clock = FakeClock()
    subscription = _create_subscription(repo)

    def resolve(host):
        if scenario == "expired-lookup":
            clock.advance(WebhookService.lease_seconds)
            assert replacement.run_due_deliveries() == 1
        return [PUBLIC_IP]

    def respond(request):
        assert scenario not in {"expired-claim", "expired-lookup"}, "Sent after losing the lease"
        if scenario == "rescheduled":
            return httpx.Response(503)
        clock.advance(WebhookService.lease_seconds + 1)
        if scenario == "late-response":
            # A second worker has reclaimed and delivered this row before the old HTTP call returns.
            assert replacement.run_due_deliveries() == 1
            return httpx.Response(503, content=b"obsolete response")
        return httpx.Response(200)

    replacement = _service(repo, lambda request: httpx.Response(200), clock=clock)
    first = _service(repo, respond, clock=clock, resolver=resolve)
    with closing(first.client), closing(replacement.client):
        _log_event(repo)
        if scenario == "rescheduled":
            def reschedule():
                assert first.run_due_deliveries() == 1

            with commit_before_sql(repo, monkeypatch, reschedule, "UPDATE webhook_deliveries SET lease_expires_at"):
                assert replacement.run_due_deliveries() == 0
            clock.advance(first.retry_schedule_seconds[0])
            assert replacement.run_due_deliveries() == 1
        elif scenario == "expired-claim":
            def delay_claim():
                clock.advance(first.lease_seconds)

            with commit_before_sql(repo, monkeypatch, delay_claim, "UPDATE webhook_deliveries SET lease_expires_at"):
                assert first.run_due_deliveries() == 0
            assert replacement.run_due_deliveries() == 1
        elif scenario == "expired-batch":
            _log_event(repo)
            assert first.run_due_deliveries() == 1
            assert replacement.run_due_deliveries() == 1
        else:
            assert first.run_due_deliveries() == 1
            assert repo.get_webhook_subscription(subscription["id"])["last_error_at"] is None

        rows = _deliveries(repo, subscription["id"])
        assert len(rows) == (2 if scenario == "expired-batch" else 1)
        for row in rows:
            assert row["status"] == "delivered" and row["response_code"] == 200
            assert row["response_body"] is None
            assert row["attempt_count"] == (2 if scenario == "rescheduled" else 1)
            assert row["lease_expires_at"] is None and row["next_attempt_at"] is None


@pytest.mark.parametrize("scenario", WORKER_RACES)
def test_sqlite_webhook_worker_race(tmp_path, monkeypatch, scenario):
    with closing(ProjectRepository(str(tmp_path / "worker.sqlite3"))) as repo:
        check_worker_race(repo, monkeypatch, scenario)


def check_contended_webhook_claim(repo, monkeypatch):
    clock = FakeClock()
    subscription = _create_subscription(repo)
    with closing(_service(repo, lambda request: httpx.Response(202), clock=clock).client):
        for _ in range(4):
            _log_event(repo)
        expected = sorted(row["id"] for row in _deliveries(repo, subscription["id"]))

        def claim(limit):
            claimed = repo.claim_due_webhook_deliveries(
                now=clock().isoformat(),
                lease_expires_at=(clock() + timedelta(seconds=60)).isoformat(),
                limit=limit,
            )
            return [row["id"] for row in claimed]

        def take_first():
            assert claim(1) == expected[:1]

        with commit_before_sql(repo, monkeypatch, take_first, "UPDATE webhook_deliveries SET lease_expires_at"):
            assert claim(2) == expected[1:3]
        assert claim(2) == expected[3:]
        assert claim(1) == []


def test_sqlite_contended_webhook_claim(tmp_path, monkeypatch):
    with closing(ProjectRepository(str(tmp_path / "contended.sqlite3"))) as repo:
        check_contended_webhook_claim(repo, monkeypatch)


def test_sqlite_idle_webhook_poll_does_not_wait_for_writer(tmp_path):
    database = str(tmp_path / "idle.sqlite3")
    with closing(ProjectRepository(database)) as writer, closing(ProjectRepository(database, busy_timeout_ms=0)) as reader:
        clock = FakeClock()
        _create_subscription(writer)
        sender = _service(writer, lambda request: httpx.Response(202), clock=clock)
        worker = _service(reader, lambda request: httpx.Response(202), clock=clock)
        with closing(sender.client), closing(worker.client):
            with writer.audited_write():
                _log_event(writer)
                assert worker.run_due_deliveries() == 0
            assert worker.run_due_deliveries() == 1


def test_sqlite_webhook_queue_index_on_upgrade(tmp_path):
    database = str(tmp_path / "upgrade.sqlite3")
    with closing(ProjectRepository(database)) as old, old._transaction() as connection:
        connection.execute("DROP INDEX IF EXISTS idx_webhook_deliveries_ready")

    with closing(ProjectRepository(database)) as repo, repo._transaction() as connection:
        columns = connection.execute("PRAGMA index_info(idx_webhook_deliveries_ready)").fetchall()
        assert [row["name"] for row in columns] == ["next_attempt_at", "id"]
        indexes = connection.execute("PRAGMA index_list(webhook_deliveries)").fetchall()
        assert any(row["name"] == "idx_webhook_deliveries_ready" and row["partial"] for row in indexes)


def check_webhook_lease_per_attempt(repo):
    clock = FakeClock()
    subscription = _create_subscription(repo)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content)["event_id"])
        if len(requests) <= 6:
            clock.advance(9.9)
        elif len(requests) == 7:
            # This request is only a second old when the original minute ends.
            clock.advance(1)
            other.run_due_deliveries()
        return httpx.Response(202)

    first = _service(repo, respond, clock=clock)
    other = _service(repo, respond, clock=clock)
    with closing(first.client), closing(other.client):
        events = []
        for _ in range(7):
            events.append(str(_log_event(repo)["id"]))
            clock.advance(0.01)
        assert first.run_due_deliveries() == len(events)
        assert requests == events
        rows = _deliveries(repo, subscription["id"])
        assert len(rows) == len(events)
        assert all(row["status"] == "delivered" and row["attempt_count"] == 1 for row in rows)


def test_sqlite_webhook_lease_per_attempt(tmp_path):
    with closing(ProjectRepository(str(tmp_path / "lease.sqlite3"))) as repo:
        check_webhook_lease_per_attempt(repo)


def check_webhook_batch_handoff(repo, shutdown):
    clock = FakeClock()
    subscription = _create_subscription(repo)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content)["event_id"])
        if len(requests) == 1:
            if shutdown:
                first.shutdown(wait=False)
            else:
                # A busy worker must not reserve work it has not started.
                assert other.run_due_deliveries() == 1
        return httpx.Response(202)

    first = _service(repo, respond, clock=clock)
    other = _service(repo, respond, clock=clock)
    with closing(first.client), closing(other.client):
        earlier = _log_event(repo)
        clock.advance(0.01)
        later = _log_event(repo)
        assert first.run_due_deliveries() == 1
        if shutdown:
            assert first.run_due_deliveries() == 0
            assert other.run_due_deliveries() == 1
        assert requests == [str(earlier["id"]), str(later["id"])]
        assert all(row["lease_expires_at"] is None for row in _deliveries(repo, subscription["id"]))


@pytest.mark.parametrize("shutdown", [False, True])
def test_sqlite_webhook_batch_handoff(tmp_path, shutdown):
    with closing(ProjectRepository(str(tmp_path / "handoff.sqlite3"))) as repo:
        check_webhook_batch_handoff(repo, shutdown)


def test_webhook_pass_defers_new_events_and_retries_that_become_due(tmp_path):
    clock = FakeClock()
    requests = []

    def respond(request):
        requests.append(json.loads(request.content)["event_id"])
        if len(requests) == 1:
            return httpx.Response(503)
        if len(requests) == 2:
            clock.advance(2)
            events.append(str(_log_event(repo)["id"]))
        return httpx.Response(202)

    with closing(ProjectRepository(str(tmp_path / "cutoff.sqlite3"))) as repo:
        _create_subscription(repo)
        service = _service(repo, respond, clock=clock)
        with closing(service.client):
            events = [str(_log_event(repo)["id"])]
            clock.advance(0.01)
            events.append(str(_log_event(repo)["id"]))
            assert service.run_due_deliveries() == 2
            assert requests == events[:2]
            # The retry was due before the newly enqueued event.
            assert service.run_due_deliveries(limit=1) == 1
            assert requests[-1] == events[0]
            assert service.run_due_deliveries() == 1
            assert requests[-1] == events[2]


def check_slow_webhook_body(repo, code):
    clock = FakeClock()
    subscription = _create_subscription(repo)
    retry = code == 503
    events = []

    def slow_body():
        yield b"first "
        (record,) = _deliveries(repo, subscription["id"])
        assert record["response_code"] == code and record["response_body"] is None
        assert record["attempt_count"] == 1 and record["lease_expires_at"] is None
        assert other.run_due_deliveries() == 0
        # The second worker wakes up while the first is still reading the body.
        clock.advance(first.retry_schedule_seconds[0] if retry else first.lease_seconds + 1)
        assert other.run_due_deliveries() == int(retry)
        yield b"response"

    def respond(request):
        events.append(json.loads(request.content)["event_id"])
        if len(events) == 1:
            return httpx.Response(code, content=slow_body())
        return httpx.Response(202, content=b"second response")

    first = _service(repo, respond, clock=clock)
    other = _service(repo, respond, clock=clock)
    with closing(first.client), closing(other.client):
        event = _log_event(repo)
        assert first.run_due_deliveries() == 1
        clock.advance(first.lease_seconds + 1)
        assert other.run_due_deliveries() == 0
        assert events == [str(event["id"])] * (2 if retry else 1)
        (delivery,) = _deliveries(repo, subscription["id"])
        assert delivery["attempt_count"] == len(events)
        assert delivery["status"] == ("failed" if code == 410 else "delivered")
        assert delivery["response_code"] == (202 if retry else code)
        assert delivery["error_message"] == ("HTTP 410" if code == 410 else None)
        assert delivery["response_body"] == ("second response" if retry else "first response")
        assert delivery["lease_expires_at"] is None and delivery["next_attempt_at"] is None


@pytest.mark.parametrize("code", [202, 410, 503])
def test_sqlite_slow_webhook_body(tmp_path, code):
    with closing(ProjectRepository(str(tmp_path / "slow-body.sqlite3"))) as repo:
        check_slow_webhook_body(repo, code)


def check_subscription_timestamps(repo, monkeypatch, status):
    subscription_id = _create_subscription(repo)["id"]

    def new_attempt():
        event = repo.log_audit_entry(
            action="webhook.test", actor="admin", request_id=None, ip_address=None, dispatch_webhooks=False,
        )
        return repo.create_webhook_delivery(subscription_id=subscription_id, event_id=event["id"], enqueue=False)

    first = new_attempt()
    if status == "edit":
        def deliver():
            repo.update_webhook_delivery(first["id"], subscription_id=subscription_id, status="delivered")

        with commit_before_sql(repo, monkeypatch, deliver, "UPDATE webhook_subscriptions SET enabled"):
            subscription = repo.update_webhook_subscription(subscription_id, enabled=False)
        assert not subscription["enabled"]
        assert subscription["updated_at"] >= subscription["last_delivered_at"]
        return

    second = new_attempt()

    def finish(delivery):
        return repo.update_webhook_delivery(delivery["id"], subscription_id=subscription_id, status=status)

    # The later response commits before the earlier response acquires its delivery row.
    with commit_before_sql(repo, monkeypatch, lambda: finish(second), "UPDATE webhook_deliveries SET status"):
        finish(first)
    attempts = _deliveries(repo, subscription_id)
    assert len(attempts) == 2 and all(row["status"] == status for row in attempts)
    most_recent = max(row["last_attempt_at"] for row in attempts)
    subscription = repo.get_webhook_subscription(subscription_id)
    field = "last_delivered_at" if status == "delivered" else "last_error_at"
    assert subscription[field] == most_recent
    assert subscription["updated_at"] == most_recent


@pytest.mark.parametrize("status", ["delivered", "failed", "edit"])
def test_sqlite_subscription_timestamps(tmp_path, monkeypatch, status):
    with closing(ProjectRepository(str(tmp_path / "timestamps.sqlite3"))) as repo:
        check_subscription_timestamps(repo, monkeypatch, status)


def check_manual_retry_upgrade(repo, migrate):
    sub_id = _create_subscription(repo)["id"]
    now = datetime.now(UTC)
    due = (now - timedelta(minutes=1)).isoformat()
    lease = (now + timedelta(seconds=60)).isoformat()
    manual, pending, normal = [
        repo.create_webhook_delivery(
            subscription_id=sub_id, event_id=_log_event(repo, action=action)["id"], next_attempt_at=due,
        )
        for action in ("webhook.test", "webhook.test", "api_key_created")
    ]
    previous = repo.update_webhook_delivery(
        manual["id"], subscription_id=sub_id, status="retrying", response_code=503, next_attempt_at=due,
    )
    assert len(repo.claim_due_webhook_deliveries(now=now.isoformat(), lease_expires_at=lease)) == 3
    active = repo.get_webhook_delivery(normal["id"])
    with repo._transaction() as connection:
        migrate(connection)

    # A stale worker must not put the manual test back in the queue.
    assert repo.update_webhook_delivery(
        manual["id"], subscription_id=sub_id, status="retrying", response_code=503,
        next_attempt_at=due, expected_lease_expires_at=lease,
    ) is None
    assert repo.get_webhook_delivery(manual["id"]) == {**previous, "next_attempt_at": None}
    assert repo.get_webhook_delivery(pending["id"]) == {**pending, "next_attempt_at": None}
    assert repo.get_webhook_delivery(normal["id"]) == active
    # Both manual tests remain in history. Only the leased regular event is queued.
    assert repo.list_webhook_deliveries(sub_id, status="pending")["total"] == 2
    assert repo.list_webhook_deliveries(sub_id, status="retrying")["total"] == 1
    stats = repo.get_webhook_queue_stats()
    assert (stats["pending"], stats["retrying"]) == (1, 0)
    assert stats["oldest_due_age_seconds"] is not None


def test_sqlite_upgrade_cancels_only_manual_leases(tmp_path):
    from app.backend.app.repository._schema import migrate_db

    with closing(ProjectRepository(str(tmp_path / "manual-upgrade.sqlite3"))) as repo:
        check_manual_retry_upgrade(repo, migrate_db)


def test_startup_during_synchronous_webhook_does_not_enqueue_it(tmp_path):
    database = str(tmp_path / "restart.sqlite3")
    clock = FakeClock()

    def restart(request):
        with closing(ProjectRepository(database)) as other:
            assert other.list_audit_entries(action="webhook.test")["total"] == 1
            assert other.get_webhook_queue_stats()["pending"] == 0
            assert other.claim_due_webhook_deliveries(
                now=clock().isoformat(), lease_expires_at=(clock() + timedelta(seconds=60)).isoformat(),
            ) == []
        return httpx.Response(200)

    with closing(ProjectRepository(database)) as repo:
        subscription = _create_subscription(repo)
        service = _service(repo, restart, clock=clock)
        with closing(service.client):
            result = service.send_test_event(subscription["id"], actor="admin", request_id=None, ip_address=None)
        assert result["status"] == "delivered"
        (delivery,) = _deliveries(repo, subscription["id"])
        assert delivery["attempt_count"] == 1 and delivery["next_attempt_at"] is None


def test_audit_outbox_sees_subscription_changes_in_its_own_transaction() -> None:
    repository = _repository()
    retained = _create_subscription(repository, name="Retained")
    disabled = _create_subscription(repository, name="Disabled")
    with repository._transaction() as connection:
        connection.execute(
            """
            CREATE TRIGGER disable_subscription AFTER INSERT ON audit_log
            BEGIN
                UPDATE webhook_subscriptions SET enabled = 0 WHERE name = 'Disabled';
            END
            """
        )
    service = WebhookService(repository, environment="test")
    repository.set_webhook_service(service)
    try:
        event = _log_event(repository)
    finally:
        service.shutdown()

    assert _deliveries(repository, disabled["id"]) == []
    (delivery,) = _deliveries(repository, retained["id"])
    assert delivery["event_id"] == event["id"]


def test_run_due_deliveries_delivers_and_signs_generic_webhook() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text="ok")

    clock = FakeClock()
    service = _service(repository, handler, clock=clock)
    _log_event(repository)
    clock.advance(0.001)

    processed = service.run_due_deliveries()

    assert processed == 1
    assert len(captured) == 1
    assert captured[0].headers["X-AB-Signature"].startswith("sha256=")
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "delivered"
    assert delivery["response_code"] == 200
    assert delivery["lease_expires_at"] is None


def test_retries_follow_the_schedule_and_dead_letter_after_max_attempts() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(503), clock=clock)
    _log_event(repository)

    for attempt_index in range(WebhookService.max_attempts):
        clock.advance(1800.0)  # beyond the longest backoff step
        assert service.run_due_deliveries() == 1, f"attempt {attempt_index + 1} should be due"

    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "failed"
    assert delivery["attempt_count"] == WebhookService.max_attempts
    assert delivery["next_attempt_at"] is None

    clock.advance(1800.0)
    assert service.run_due_deliveries() == 0, "dead-lettered rows must never be claimed again"


def test_retry_is_not_due_before_its_backoff_elapses() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(500), clock=clock)
    _log_event(repository)
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "retrying"

    # First backoff step is 1s: nothing is due immediately after the failure.
    assert service.run_due_deliveries() == 0
    clock.advance(1.1)
    assert service.run_due_deliveries() == 1


def test_outbox_rows_survive_a_service_restart() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    clock = FakeClock()
    first = _service(repository, lambda request: httpx.Response(500), clock=clock)
    _log_event(repository)
    clock.advance(0.001)
    assert first.run_due_deliveries() == 1
    first.shutdown()

    # A new process: fresh service over the same database picks the retry up.
    second = _service(repository, lambda request: httpx.Response(200), clock=clock)
    clock.advance(2.0)
    assert second.run_due_deliveries() == 1
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "delivered"
    assert delivery["attempt_count"] == 2


def test_lease_blocks_a_second_claim_until_it_expires() -> None:
    repository = _repository()
    _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(200), clock=clock)
    _log_event(repository)
    clock.advance(0.001)

    now = clock().isoformat()
    lease = (clock() + timedelta(seconds=60)).isoformat()
    claimed = repository.claim_due_webhook_deliveries(now=now, lease_expires_at=lease, limit=10)
    assert len(claimed) == 1

    # Same instant: the lease is held, a second worker gets nothing.
    assert repository.claim_due_webhook_deliveries(now=now, lease_expires_at=lease, limit=10) == []

    # A worker that died mid-attempt: after the lease expires the row is claimable.
    clock.advance(61.0)
    later = clock().isoformat()
    reclaimed = repository.claim_due_webhook_deliveries(
        now=later,
        lease_expires_at=(clock() + timedelta(seconds=60)).isoformat(),
        limit=10,
    )
    assert len(reclaimed) == 1
    service.shutdown()


def test_private_target_is_refused_without_retry() -> None:
    repository = _repository()
    subscription = _create_subscription(repository, target_url="https://internal.corp/webhook")
    clock = FakeClock()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    service = _service(repository, handler, clock=clock, resolver=lambda host: ["10.0.0.5"])
    _log_event(repository)
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    assert calls == [], "a non-public target must never be contacted"
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "failed"
    assert "non-public address" in (delivery["error_message"] or "")

    clock.advance(3600.0)
    assert service.run_due_deliveries() == 0, "SSRF refusal is permanent, not retried"


def test_local_environment_allows_loopback_targets() -> None:
    repository = _repository()
    subscription = _create_subscription(repository, target_url="http://127.0.0.1:9999/hook")
    clock = FakeClock()
    service = _service(
        repository,
        lambda request: httpx.Response(200),
        environment="local",
        clock=clock,
        resolver=lambda host: ["127.0.0.1"],
    )
    _log_event(repository)
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "delivered"


def test_demo_environment_keeps_ssrf_guard_active() -> None:
    # The public HF Space runs AB_ENV=demo: only the literal "local" environment
    # may skip the SSRF guard, so a loopback target must be refused here.
    repository = _repository()
    subscription = _create_subscription(repository, target_url="https://internal.example/hook")
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    clock = FakeClock()
    service = _service(
        repository,
        handler,
        environment="demo",
        clock=clock,
        resolver=lambda host: ["127.0.0.1"],
    )
    _log_event(repository)
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    assert calls == [], "a loopback-resolving target must never be contacted outside AB_ENV=local"
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "failed"
    assert "non-public address" in (delivery["error_message"] or "")


def test_4xx_response_fails_without_retry() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(410), clock=clock)
    _log_event(repository)
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "failed"
    assert delivery["attempt_count"] == 1


@contextmanager
def _local_receiver(repo, *, status, body, incomplete=False, client_closed=None):
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if status is None:
                return  # Disconnect before sending any response headers.
            self.send_response(status)
            self.send_header("Content-Length", str(len(body) + (1 if incomplete else 0)))
            self.end_headers()
            self.wfile.write(body)
            if client_closed is not None:
                self.connection.settimeout(3)
                try:
                    if not self.connection.recv(1):
                        client_closed.set()
                except ConnectionResetError:
                    client_closed.set()
                except TimeoutError:
                    pass  # The receiver gave up first.

        def log_message(self, *args):
            pass

    clock = FakeClock()
    with HTTPServer(("127.0.0.1", 0), Receiver) as server, httpx.Client(trust_env=False) as client:
        url = f"http://127.0.0.1:{server.server_port}/hook"
        subscription_id = _create_subscription(repo, target_url=url)["id"]
        service = WebhookService(repo, environment="local", client=client, clock=clock)
        repo.set_webhook_service(service)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield service, subscription_id, clock, received
        finally:
            server.shutdown()
            thread.join()
            service.shutdown()


def check_binary_webhook_response(repo):
    with _local_receiver(repo, status=202, body=b"ok\x00\xff done") as (service, subscription_id, clock, received):
        event = _log_event(repo)
        assert service.run_due_deliveries() == 1
        manual = service.send_test_event(subscription_id, actor="admin", request_id=None, ip_address=None)
        assert manual["status"] == "delivered" and manual["response_code"] == 202
        clock.advance(service.lease_seconds + 1)
        assert service.run_due_deliveries() == 0
        assert [entry["event_type"] for entry in received] == [event["action"], "webhook.test"]
        assert received[0]["event_id"] == str(event["id"])
        deliveries = _deliveries(repo, subscription_id)
        assert len(deliveries) == 2
        for delivery in deliveries:
            assert delivery["status"] == "delivered" and delivery["response_code"] == 202
            assert delivery["response_body"] == "ok\ufffd\ufffd done"
            assert delivery["attempt_count"] == 1
            assert delivery["lease_expires_at"] is None and delivery["next_attempt_at"] is None


def test_sqlite_binary_webhook_response(tmp_path):
    with closing(ProjectRepository(str(tmp_path / "binary.sqlite3"))) as repo:
        check_binary_webhook_response(repo)


def check_webhook_history_order(repo):
    sub_id = _create_subscription(repo)["id"]
    earlier = "2026-06-01T00:00:00+00:00"
    later = "2026-06-01T00:01:00+00:00"
    # Delivery IDs deliberately sort opposite to event order. A legacy
    # success has only delivered_at, and queued events have neither time.
    with repo.audited_write() as connection:
        for delivery_id, status, attempted, delivered in [
            ("e", "retrying", later, None),
            ("d", "delivered", None, earlier),
            ("c", "failed", later, None),
            ("b", "pending", None, None),
            ("a", "pending", None, None),
        ]:
            event = _log_event(repo)
            connection.execute(
                """
                INSERT INTO webhook_deliveries
                    (id, subscription_id, event_id, status, attempt_count, last_attempt_at, delivered_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (delivery_id, sub_id, event["id"], status, int(status != "pending"), attempted, delivered),
            )

    page = repo.list_webhook_deliveries(sub_id, limit=3)
    assert page["total"] == 5
    assert [row["id"] for row in page["deliveries"]] == ["c", "e", "d"]
    assert [row["last_attempt_at"] for row in page["deliveries"]] == [later, later, earlier]
    assert repo.get_webhook_delivery("d")["last_attempt_at"] == earlier
    pending = repo.list_webhook_deliveries(sub_id, status="pending", limit=1)
    assert pending["total"] == 2
    assert [row["id"] for row in pending["deliveries"]] == ["a"]
    assert pending["deliveries"][0]["last_attempt_at"] is None


def test_sqlite_webhook_history_order(tmp_path):
    with closing(ProjectRepository(str(tmp_path / "history.sqlite3"))) as repo:
        check_webhook_history_order(repo)


def test_invalid_saved_target_does_not_interrupt_other_deliveries(tmp_path):
    with (
        closing(ProjectRepository(str(tmp_path / "invalid-target.sqlite3"))) as repo,
        _local_receiver(repo, status=200, body=b"ok") as (service, sub_id, clock, received),
    ):
        # An older version could save this subscription despite the mistyped port.
        invalid = _create_subscription(repo, target_url="http://127.0.0.1:typo/private-path")["id"]
        _log_event(repo)
        assert service.run_due_deliveries() == 2
        assert _deliveries(repo, sub_id)[0]["status"] == "delivered"
        manual = service.send_test_event(invalid, actor="admin", request_id=None, ip_address=None)
        assert manual["status"] == "failed" and manual["response_code"] is None
        failures = _deliveries(repo, invalid)
        assert len(failures) == 2
        for delivery in failures:
            assert delivery["status"] == "failed" and delivery["attempt_count"] == 1
            assert delivery["next_attempt_at"] is None and delivery["lease_expires_at"] is None
            assert "port" in delivery["error_message"] and "private-path" not in delivery["error_message"]
        clock.advance(service.lease_seconds + 1)
        assert service.run_due_deliveries() == 0
        assert len(received) == 1


@pytest.mark.parametrize(
    ("code", "expected"),
    [(200, "delivered"), (410, "failed"), (503, "retrying"), (None, "retrying")],
)
def test_disconnected_webhook_preserves_received_status(tmp_path, code, expected):
    with (
        closing(ProjectRepository(str(tmp_path / "disconnect.sqlite3"))) as repo,
        _local_receiver(repo, status=code, body=b"partial", incomplete=True) as (service, sub_id, clock, received),
    ):
        event = _log_event(repo)
        assert service.run_due_deliveries() == 1
        (delivery,) = _deliveries(repo, sub_id)
        assert delivery["status"] == expected
        assert delivery["response_code"] == code
        assert delivery["attempt_count"] == 1 and delivery["lease_expires_at"] is None
        if code is None:
            assert delivery["response_body"] is None and delivery["error_message"]
        else:
            assert delivery["response_body"] == "partial …[incomplete response]"
            assert delivery["error_message"] == (None if code == 200 else f"HTTP {code}")
        assert service.run_due_deliveries() == 0

        manual = service.send_test_event(sub_id, actor="admin", request_id=None, ip_address=None)
        assert manual["status"] == ("delivered" if code == 200 else "failed")
        assert manual["response_code"] == code
        clock.advance(service.retry_schedule_seconds[0])
        retry = expected == "retrying"
        assert service.run_due_deliveries() == int(retry)
        assert [row["event_type"] for row in received] == (
            [event["action"], "webhook.test"] + ([event["action"]] if retry else [])
        )
        if retry:
            assert received[0]["event_id"] == received[-1]["event_id"]


@pytest.mark.parametrize(("code", "api_code"), [(599, 599), (600, None)])
def test_webhook_api_keeps_history_readable_for_nonstandard_status(tmp_path, code, api_code):
    with (
        closing(ProjectRepository(str(tmp_path / "status.sqlite3"))) as repo,
        _local_receiver(repo, status=code, body=b"diagnostic") as (service, sub_id, clock, received),
    ):
        _log_event(repo)
        assert service.run_due_deliveries() == 1
        manual = service.send_test_event(sub_id, actor="admin", request_id=None, ip_address=None)
        result = WebhookTestResponse.model_validate(manual)
        history = WebhookDeliveryListResponse.model_validate(repo.list_webhook_deliveries(sub_id, limit=50))
        assert result.status == "failed"
        assert sorted(row.status for row in history.deliveries) == ["failed", "retrying"]
        assert [result.response_code, *(row.response_code for row in history.deliveries)] == [api_code] * 3
        for row in history.deliveries:
            assert row.error_message == f"HTTP {code}" and row.response_body == "diagnostic"
        # Old rows retain their original diagnostic, and only the background event retries.
        assert all(row["response_code"] == code for row in _deliveries(repo, sub_id))
        clock.advance(service.retry_schedule_seconds[0])
        assert service.run_due_deliveries() == 1
        assert [entry["event_type"] for entry in received] == ["api_key_created", "webhook.test", "api_key_created"]


@pytest.mark.parametrize(
    ("size", "incomplete", "suffix"),
    [
        (2048, False, ""),
        (2049, False, " …[truncated]"),
        (2048, True, " …[incomplete response]"),
        (32769, False, " …[truncated at 65536 bytes]"),
    ],
)
def test_webhook_history_keeps_response_marker_within_text_limit(tmp_path, size, incomplete, suffix):
    body = "я" * size
    with (
        closing(ProjectRepository(str(tmp_path / "preview.sqlite3"))) as repo,
        _local_receiver(repo, status=200, body=body.encode(), incomplete=incomplete) as (service, sub_id, _, _),
    ):
        _log_event(repo)
        assert service.run_due_deliveries() == 1
        (delivery,) = _deliveries(repo, sub_id)
        assert delivery["status"] == "delivered"
        assert delivery["response_body"] == body[: 2048 - len(suffix)] + suffix


def test_manual_webhook_stops_waiting_for_the_last_byte(tmp_path):
    client_closed = threading.Event()
    with closing(ProjectRepository(str(tmp_path / "stall.sqlite3"))) as repo:
        with _local_receiver(repo, status=503, body=b"part", incomplete=True, client_closed=client_closed) as (
            service, sub_id, _, received,
        ):
            service.response_body_timeout_seconds = 0.25
            result = service.send_test_event(sub_id, actor="admin", request_id=None, ip_address=None)
        assert client_closed.is_set()
        assert len(received) == 1 and result["status"] == "failed"
        (delivery,) = _deliveries(repo, sub_id)
        assert delivery["response_code"] == 503 and delivery["attempt_count"] == 1
        assert delivery["next_attempt_at"] is None and delivery["lease_expires_at"] is None
        assert delivery["response_body"] == "part …[incomplete response]"


def check_trickling_webhook_body(repo, monkeypatch, code, compressed):
    clock = FakeClock()
    monkeypatch.setattr(webhook_service, "monotonic", lambda: clock().timestamp())
    requests = []
    chunks = []

    def trickle():
        # Each read is under ten seconds. Waiting for the whole body would
        # outlive the batch lease. The gzip header produces no decoded text.
        for byte in gzip.compress(b"slow") if compressed else b"abcdefghijkl":
            clock.advance(6)
            chunks.append(byte)
            yield bytes([byte])

    def respond(request):
        requests.append(json.loads(request.content)["event_id"])
        if len(requests) == 1:
            headers = {"Content-Encoding": "gzip"} if compressed else {}
            return httpx.Response(code, headers=headers, content=trickle())
        return httpx.Response(202, headers={"Content-Encoding": "gzip"}, content=iter([gzip.compress(b"ok")]))

    subscription = _create_subscription(repo)
    service = _service(repo, respond, clock=clock)
    with closing(service.client):
        first = _log_event(repo)
        clock.advance(0.1)
        second = _log_event(repo)
        assert service.run_due_deliveries() == 2
        assert requests == [str(first["id"]), str(second["id"])]
        assert len(chunks) == 2
        rows = {row["event_id"]: row for row in _deliveries(repo, subscription["id"])}
        slow, fast = rows[first["id"]], rows[second["id"]]
        assert slow["response_code"] == code and slow["attempt_count"] == 1
        assert slow["status"] == {202: "delivered", 410: "failed", 503: "retrying"}[code]
        assert slow["response_body"] == ("" if compressed else "a") + " …[incomplete response]"
        assert slow["lease_expires_at"] is None
        assert fast["status"] == "delivered" and fast["response_body"] == "ok"
        assert service.run_due_deliveries() == int(code == 503)
        if code == 503:
            assert requests[-1] == str(first["id"])
            retried = repo.get_webhook_delivery(slow["id"])
            assert retried["attempt_count"] == 2 and retried["status"] == "delivered"
            assert retried["response_body"] == "ok" and retried["next_attempt_at"] is None


@pytest.mark.parametrize(("code", "compressed"), [(202, False), (410, False), (503, True)])
def test_trickling_webhook_body_does_not_hold_up_the_batch(tmp_path, monkeypatch, code, compressed):
    with closing(ProjectRepository(str(tmp_path / "trickle.sqlite3"))) as repo:
        check_trickling_webhook_body(repo, monkeypatch, code, compressed)


def test_response_body_read_is_capped_at_the_network_layer(tmp_path) -> None:
    def oversized():
        yield b"x" * (WebhookService.response_body_cap_bytes + 4096)
        pytest.fail("The worker read another chunk past the network cap")

    with closing(ProjectRepository(str(tmp_path / "cap.sqlite3"))) as repo:
        subscription = _create_subscription(repo)
        service = _service(repo, lambda request: httpx.Response(200, content=oversized()), clock=FakeClock())
        with closing(service.client):
            _log_event(repo)
            assert service.run_due_deliveries() == 1
        (delivery,) = _deliveries(repo, subscription["id"])
        assert delivery["response_code"] == 200
        text = delivery["response_body"]
        assert text.endswith(f"…[truncated at {WebhookService.response_body_cap_bytes} bytes]")
        assert len(text) <= 2048


def test_slack_payload_is_built_without_signature() -> None:
    repository = _repository()
    subscription = _create_subscription(
        repository,
        target_url="https://hooks.slack.com/services/test",
        format="slack",
        secret="",
    )
    clock = FakeClock()
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    service = _service(repository, handler, clock=clock)
    repository.log_audit_entry(
        action="project.update", actor="admin_token", request_id=None, ip_address=None,
        project_id="project-1", project_name="R&D <Phase 'A'>",
    )
    clock.advance(0.001)

    assert service.run_due_deliveries() == 1
    assert "X-AB-Signature" not in captured[0].headers
    body = json.loads(captured[0].content)
    summary = "Audit event `project.update` for project *R&amp;D &lt;Phase 'A'&gt;*."
    assert body["text"] == summary
    assert body["blocks"][0]["text"]["text"] == summary
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["status"] == "delivered"


def test_key_scoped_subscription_only_receives_its_key_events() -> None:
    repository = _repository()
    key = repository.create_api_key(name="ci", scope="write")
    scoped = _create_subscription(
        repository,
        name="Scoped",
        scope="api_key",
        api_key_id=key["id"],
    )
    other = _create_subscription(repository, name="Global")
    _service(repository, lambda request: httpx.Response(200))

    _log_event(repository, key_id="some-other-key")

    assert _deliveries(repository, scoped["id"]) == []
    assert len(_deliveries(repository, other["id"])) == 1


@pytest.mark.parametrize(
    ("code", "status", "timestamp_field"),
    [(200, "delivered", "last_delivered_at"), (502, "failed", "last_error_at")],
)
def test_send_test_event_is_synchronous_and_not_claimable_by_the_worker(
    code: int, status: str, timestamp_field: str,
) -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(code), clock=clock)

    result = service.send_test_event(
        subscription["id"],
        actor="admin_token",
        request_id="req-t",
        ip_address="127.0.0.1",
    )

    response = WebhookTestResponse.model_validate(result).model_dump()
    assert response["status"] == status
    assert response["response_code"] == code
    assert repository.get_webhook_queue_stats()[status] == 1
    (delivery,) = _deliveries(repository, subscription["id"])
    assert delivery["next_attempt_at"] is None
    assert delivery["last_attempt_at"] is not None
    updated = repository.get_webhook_subscription(subscription["id"])
    assert updated is not None
    assert response["last_attempt_at"] == delivery["last_attempt_at"] == updated[timestamp_field]

    clock.advance(3600.0)
    assert service.run_due_deliveries() == 0


def test_queue_stats_report_depth_and_oldest_due_age() -> None:
    repository = _repository()
    _create_subscription(repository)
    clock = FakeClock()
    service = _service(repository, lambda request: httpx.Response(500), clock=clock)
    _log_event(repository)
    clock.advance(0.001)
    assert service.run_due_deliveries() == 1  # -> retrying
    _log_event(repository)  # -> pending

    stats = repository.get_webhook_queue_stats()

    assert stats["pending"] == 1
    assert stats["retrying"] == 1
    assert stats["delivered"] == 0
    assert stats["failed"] == 0
    assert stats["oldest_due_age_seconds"] is not None


def check_webhook_queue_age_without_timezone(repo):
    sub_id = _create_subscription(repo)["id"]
    now = datetime.now(UTC)
    repo.create_webhook_delivery(
        subscription_id=sub_id, event_id=_log_event(repo)["id"],
        next_attempt_at=(now + timedelta(days=1)).replace(tzinfo=None).isoformat(),
    )
    assert repo.get_webhook_queue_stats()["oldest_due_age_seconds"] == 0

    due = now - timedelta(minutes=5)
    stored = due.replace(tzinfo=None).isoformat(sep=" ")
    retry = repo.create_webhook_delivery(
        subscription_id=sub_id, event_id=_log_event(repo)["id"], status="retrying", next_attempt_at=stored,
    )
    stats = repo.get_webhook_queue_stats()
    assert stats["pending"] == stats["retrying"] == 1
    assert 300 <= stats["oldest_due_age_seconds"] <= round((datetime.now(UTC) - due).total_seconds(), 3)
    assert repo.get_webhook_delivery(retry["id"])["next_attempt_at"] == stored


def test_sqlite_webhook_queue_age_without_timezone(tmp_path):
    with closing(ProjectRepository(str(tmp_path / "queue-age.sqlite3"))) as repo:
        check_webhook_queue_age_without_timezone(repo)


def test_worker_thread_starts_and_shuts_down_cleanly() -> None:
    repository = _repository()
    service = _service(repository, lambda request: httpx.Response(200))
    service.start_worker()
    worker = service._worker
    assert worker is not None and worker.is_alive()

    service.shutdown(wait=True)

    assert not worker.is_alive()
    assert service._worker is None


def test_legacy_rows_without_next_attempt_at_become_due_after_migration() -> None:
    repository = _repository()
    subscription = _create_subscription(repository)
    service = _service(repository, lambda request: httpx.Response(200))
    event = repository.log_audit_entry(
        action="api_key_created",
        actor="admin_token",
        request_id=None,
        ip_address=None,
        dispatch_webhooks=False,
    )
    # A row written by a pre-outbox build: pending, but with no due time.
    legacy = repository.create_webhook_delivery(
        subscription_id=subscription["id"],
        event_id=int(event["id"]),
        enqueue=False,
    )
    assert service.run_due_deliveries() == 0, "NULL next_attempt_at is invisible to the worker"

    from app.backend.app.repository._schema import migrate_db

    with repository._transaction() as connection:
        migrate_db(connection)

    assert service.run_due_deliveries() == 1
    refreshed = repository.get_webhook_delivery(legacy["id"])
    assert refreshed is not None and refreshed["status"] == "delivered"
