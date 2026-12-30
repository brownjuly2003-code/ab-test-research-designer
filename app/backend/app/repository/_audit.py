"""Append-only audit trail and its CSV export.

Inherits the webhooks mixin: enqueuing a delivery outbox row must share the audit
insert's transaction (F-09), so this domain depends on that one by design.
"""

import csv
import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from io import StringIO
from typing import IO, Any

from app.backend.app.errors import ApiError
from app.backend.app.repository._rows import audit_row_to_record
from app.backend.app.repository._utils import JsonParam
from app.backend.app.repository._webhooks import _WebhooksMixin


def _audit_filter(project_id: str | None, key_id: str | None, action: str | None) -> tuple[str, list[str]]:
    clauses = []
    params = []
    for column, value in (("project_id", project_id), ("key_id", key_id), ("action", action)):
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    return ("WHERE " + " AND ".join(clauses) if clauses else ""), params


def _audit_select(where_sql: str) -> str:
    return f"""
        SELECT id, ts, action, project_id, project_name, key_id, actor, request_id, payload_diff, ip_address
        FROM audit_log
        {where_sql}
        ORDER BY ts DESC, id DESC
    """


class _AuditMixin(_WebhooksMixin):
    def _resolve_audit_timestamp(self, ts: str | None) -> str:
        """Prefer an explicit ts, then the webhook service clock (test injection), else wall clock.

        Outbox claim compares ``next_attempt_at`` to the worker clock. If enqueue stamped wall
        time while tests drive a FakeClock fixed in the past, every due-claim would miss.
        """
        if ts is not None:
            return ts
        service = getattr(self, "webhook_service", None)
        clock = getattr(service, "clock", None) if service is not None else None
        if callable(clock):
            stamped = clock()
            return stamped.isoformat() if isinstance(stamped, datetime) else str(stamped)
        return datetime.now(UTC).isoformat()

    def log_audit_entry(
        self,
        *,
        action: str,
        key_id: str | None = None,
        actor: str,
        request_id: str | None,
        ip_address: str | None,
        project_id: str | None = None,
        project_name: str | None = None,
        payload_diff: dict[str, list[Any]] | None = None,
        ts: str | None = None,
        dispatch_webhooks: bool = True,
    ) -> dict[str, Any]:
        timestamp = self._resolve_audit_timestamp(ts)
        with self.audited_write() as connection:
            row = connection.execute(
                """
                INSERT INTO audit_log (
                    ts,
                    action,
                    project_id,
                    project_name,
                    key_id,
                    actor,
                    request_id,
                    payload_diff,
                    ip_address
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING id, ts, action, project_id, project_name, key_id, actor, request_id, payload_diff, ip_address
                """,
                (
                    timestamp,
                    action,
                    project_id,
                    project_name,
                    key_id,
                    actor,
                    request_id,
                    JsonParam(payload_diff) if payload_diff else None,
                    ip_address,
                ),
            ).fetchone()

            if row is None:
                raise ApiError("Audit event not found", error_code="audit_event_not_found", status_code=500)
            event = audit_row_to_record(row)

            # Durable outbox (F-09): the delivery rows commit with the audit row —
            # a crash right after this transaction leaves claimable pending rows,
            # never a recorded event with no deliveries. The worker is only nudged
            # after commit; without a service (standalone repository) nothing is
            # enqueued, matching the old dispatch behavior.
            if dispatch_webhooks and self.webhook_service is not None:
                subscriptions = self._matching_webhook_rows(
                    connection,
                    event_type=action,
                    key_id=key_id,
                    for_delivery=True,
                )
                for subscription in subscriptions:
                    self._insert_webhook_delivery(
                        connection,
                        subscription_id=str(subscription["id"]),
                        event_id=int(event["id"]),
                        status="pending",
                        next_attempt_at=timestamp,
                    )
                    self._scope.enqueued = True

        return event

    def get_audit_entry(self, event_id: int) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            row = connection.execute(
                """
                SELECT id, ts, action, project_id, project_name, key_id, actor, request_id, payload_diff, ip_address
                FROM audit_log
                WHERE id = ?
                """,
                (event_id,),
            ).fetchone()
        if row is None:
            return None
        return audit_row_to_record(row)

    def list_audit_entries(
        self,
        *,
        project_id: str | None = None,
        key_id: str | None = None,
        action: str | None = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        normalized_limit = max(1, min(int(limit), 500))
        where_sql, params = _audit_filter(project_id, key_id, action)

        with self.read_snapshot() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM audit_log {where_sql}",
                    params,
                ).fetchone()[0]
            )
            rows = connection.execute(
                _audit_select(where_sql) + " LIMIT ?",
                [*params, normalized_limit],
            ).fetchall()

        entries = []
        for row in rows:
            entries.append(audit_row_to_record(row))
        return {
            "entries": entries,
            "total": total,
        }

    @contextmanager
    def _audit_export_rows(self, sql: str, params: list[str]) -> Iterator[Iterable[Any]]:
        # A single SELECT keeps one snapshot, including when new events arrive mid-export.
        with self._read_connection() as connection:
            yield connection.execute(sql, params)

    def write_audit_entries_csv(
        self,
        buffer: IO[str],
        *,
        project_id: str | None = None,
        key_id: str | None = None,
        action: str | None = None,
    ) -> None:
        where_sql, params = _audit_filter(project_id, key_id, action)
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(
            ["ts", "action", "project_id", "project_name", "actor", "key_id", "request_id", "payload_diff", "ip_address"]
        )
        with self._audit_export_rows(_audit_select(where_sql), params) as rows:
            for row in rows:
                entry = audit_row_to_record(row)
                writer.writerow([
                    entry["ts"],
                    entry["action"],
                    entry.get("project_id") or "",
                    entry.get("project_name") or "",
                    entry.get("actor") or "",
                    entry.get("key_id") or "",
                    entry.get("request_id") or "",
                    json.dumps(entry["payload_diff"], sort_keys=True) if entry.get("payload_diff") else "",
                    entry.get("ip_address") or "",
                ])

    def export_audit_entries_csv(
        self,
        *,
        project_id: str | None = None,
        key_id: str | None = None,
        action: str | None = None,
    ) -> str:
        buffer = StringIO()
        self.write_audit_entries_csv(buffer, project_id=project_id, key_id=key_id, action=action)
        return buffer.getvalue()
