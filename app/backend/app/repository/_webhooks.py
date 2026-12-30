"""Webhook subscriptions and their delivery attempts."""

import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

from app.backend.app.constants import WEBHOOK_RESPONSE_PREVIEW_CHARS
from app.backend.app.errors import ApiError
from app.backend.app.repository._core import _BackendCore
from app.backend.app.repository._rows import (
    webhook_delivery_row_to_record,
    webhook_subscription_row_to_record,
)
from app.backend.app.repository._utils import JsonParam, _parse_iso

_SUBSCRIPTION_COLUMNS = """
    id, name, target_url, secret, format, event_filter, scope, api_key_id,
    created_at, updated_at, last_delivered_at, last_error_at, enabled
"""

# Concurrent edits and deliveries can finish in a different order from their timestamps.
_KEEP_LATEST_UPDATE = "updated_at = CASE WHEN updated_at > ? THEN updated_at ELSE ? END"

# Older successful deliveries recorded only delivered_at. Expose the same
# attempt time that history ordering and retention use, without rewriting rows.
_DELIVERY_COLUMNS = """
    id,
    subscription_id,
    event_id,
    status,
    attempt_count,
    COALESCE(last_attempt_at, delivered_at) AS last_attempt_at,
    delivered_at,
    response_code,
    response_body,
    error_message,
    next_attempt_at,
    lease_expires_at
"""


class _WebhooksMixin(_BackendCore):
    def create_webhook_subscription(
        self,
        *,
        name: str,
        target_url: str,
        secret: str,
        format: str,
        event_filter: list[str],
        scope: str,
        api_key_id: str | None = None,
    ) -> dict[str, Any]:
        if scope == "api_key" and not api_key_id:
            raise ApiError("api_key_id is required for api_key scope", error_code="webhook_api_key_required")
        if scope == "global" and api_key_id is not None:
            raise ApiError("api_key_id is not allowed for global scope", error_code="webhook_scope_invalid")

        subscription_id = str(uuid.uuid4())
        timestamp = datetime.now(UTC).isoformat()
        normalized_event_filter = [value for value in event_filter if value]
        params = [
            subscription_id, name, target_url, secret, format, JsonParam(normalized_event_filter),
            scope, api_key_id, timestamp, timestamp,
        ]
        # A missing key produces no subscription. Protect the reference until
        # commit if a concurrent request is deleting the key.
        source = ""
        if api_key_id is not None:
            source = "FROM api_keys WHERE id = ?"
            if self.backend_name == "postgres":
                source += " FOR KEY SHARE"
            params.append(api_key_id)

        with self._transaction() as connection:
            row = connection.execute(
                f"""
                INSERT INTO webhook_subscriptions (
                    id,
                    name,
                    target_url,
                    secret,
                    format,
                    event_filter,
                    scope,
                    api_key_id,
                    created_at,
                    updated_at,
                    last_delivered_at,
                    last_error_at,
                    enabled
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 1
                {source}
                RETURNING {_SUBSCRIPTION_COLUMNS}
                """,
                params,
            ).fetchone()

        if row is None:
            if api_key_id is not None:
                raise ApiError("API key not found", error_code="api_key_not_found", status_code=404)
            raise ApiError("Webhook subscription not found", error_code="webhook_not_found", status_code=404)
        return webhook_subscription_row_to_record(row, include_secret=True)

    def list_webhook_subscriptions(self, *, include_secret: bool = False) -> dict[str, Any]:
        with self._read_connection() as connection:
            rows = connection.execute(
                """
                SELECT
                    id,
                    name,
                    target_url,
                    secret,
                    format,
                    event_filter,
                    scope,
                    api_key_id,
                    created_at,
                    updated_at,
                    last_delivered_at,
                    last_error_at,
                    enabled
                FROM webhook_subscriptions
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()

        subscriptions = [
            webhook_subscription_row_to_record(row, include_secret=include_secret)
            for row in rows
        ]
        return {
            "subscriptions": subscriptions,
            "total": len(subscriptions),
        }

    def get_webhook_subscription(
        self, subscription_id: str, *, include_secret: bool = False, for_delivery: bool = False,
    ) -> dict[str, Any] | None:
        lock = "FOR KEY SHARE" if for_delivery and self.backend_name == "postgres" else ""
        with self._read_connection() as connection:
            row = connection.execute(
                f"""
                SELECT {_SUBSCRIPTION_COLUMNS}
                FROM webhook_subscriptions
                WHERE id = ?
                {lock}
                """,
                (subscription_id,),
            ).fetchone()

        if row is None:
            return None
        return webhook_subscription_row_to_record(row, include_secret=include_secret)

    def update_webhook_subscription(
        self,
        subscription_id: str,
        *,
        target_url: str | None = None,
        event_filter: list[str] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = []
        params: list[Any] = []

        if target_url is not None:
            updates.append("target_url = ?")
            params.append(target_url)
        if event_filter is not None:
            updates.append("event_filter = ?")
            params.append(JsonParam([value for value in event_filter if value]))
        if enabled is not None:
            updates.append("enabled = ?")
            params.append(1 if enabled else 0)

        if not updates:
            return self.get_webhook_subscription(subscription_id)

        timestamp = datetime.now(UTC).isoformat()
        updates.append(_KEEP_LATEST_UPDATE)
        params.extend((timestamp, timestamp, subscription_id))

        with self._transaction() as connection:
            row = connection.execute(
                f"""
                UPDATE webhook_subscriptions
                SET {", ".join(updates)}
                WHERE id = ?
                RETURNING {_SUBSCRIPTION_COLUMNS}
                """,
                params,
            ).fetchone()
        return webhook_subscription_row_to_record(row) if row is not None else None

    def delete_webhook_subscription(self, subscription_id: str) -> dict[str, Any] | None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM webhook_subscriptions WHERE id = ?",
                (subscription_id,),
            )

        if cursor.rowcount == 0:
            return None
        return {"id": subscription_id, "deleted": True}

    def list_matching_webhook_subscriptions(
        self,
        *,
        event_type: str,
        key_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._read_connection() as connection:
            rows = self._matching_webhook_rows(connection, event_type=event_type, key_id=key_id, for_delivery=False)
        return [webhook_subscription_row_to_record(row, include_secret=True) for row in rows]

    def _matching_webhook_rows(
        self,
        connection: sqlite3.Connection,
        *,
        event_type: str,
        key_id: str | None,
        for_delivery: bool,
    ) -> list[sqlite3.Row]:
        # Match in SQL so an enqueue protects only its recipients from concurrent
        # deletion until the FK insert commits. SQLite already holds the writer lock.
        columns = "id" if for_delivery else _SUBSCRIPTION_COLUMNS
        if self.backend_name == "postgres":
            matches_event = "event_filter = '[]'::jsonb OR jsonb_exists(event_filter, ?)"
            lock = "FOR KEY SHARE" if for_delivery else ""
        else:
            matches_event = "json_array_length(event_filter) = 0 OR ? IN (SELECT value FROM json_each(event_filter))"
            lock = ""
        return connection.execute(
            f"""
            SELECT {columns}
            FROM webhook_subscriptions
            WHERE enabled = 1
              AND (scope <> 'api_key' OR api_key_id = ?)
              AND ({matches_event})
            ORDER BY created_at ASC, id ASC
            {lock}
            """,
            (key_id, event_type),
        ).fetchall()

    def _insert_webhook_delivery(
        self,
        connection: sqlite3.Connection,
        *,
        subscription_id: str,
        event_id: int,
        status: str,
        next_attempt_at: str | None,
    ) -> sqlite3.Row:
        """Insert an outbox row on an existing connection (transactional enqueue)."""
        delivery_id = str(uuid.uuid4())
        row: sqlite3.Row | None = connection.execute(
            f"""
            INSERT INTO webhook_deliveries (
                id,
                subscription_id,
                event_id,
                status,
                attempt_count,
                last_attempt_at,
                delivered_at,
                response_code,
                response_body,
                error_message,
                next_attempt_at,
                lease_expires_at
            )
            VALUES (?, ?, ?, ?, 0, NULL, NULL, NULL, NULL, NULL, ?, NULL)
            RETURNING {_DELIVERY_COLUMNS}
            """,
            (delivery_id, subscription_id, event_id, status, next_attempt_at),
        ).fetchone()
        if row is None:
            raise ApiError("Webhook delivery not found", error_code="webhook_delivery_not_found", status_code=404)
        return row

    def create_webhook_delivery(
        self,
        *,
        subscription_id: str,
        event_id: int,
        status: str = "pending",
        next_attempt_at: str | None = None,
        enqueue: bool = True,
    ) -> dict[str, Any]:
        """Create a delivery row; with ``enqueue=False`` the row keeps a NULL
        next_attempt_at, so the outbox worker can never claim it (synchronous
        test deliveries own their single attempt)."""
        if next_attempt_at is None and enqueue:
            next_attempt_at = datetime.now(UTC).isoformat()
        with self._transaction() as connection:
            row = self._insert_webhook_delivery(
                connection,
                subscription_id=subscription_id,
                event_id=event_id,
                status=status,
                next_attempt_at=next_attempt_at,
            )

        return webhook_delivery_row_to_record(row)

    def get_webhook_delivery(self, delivery_id: str) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            row = connection.execute(
                f"""
                SELECT {_DELIVERY_COLUMNS}
                FROM webhook_deliveries
                WHERE id = ?
                """,
                (delivery_id,),
            ).fetchone()

        if row is None:
            return None
        return webhook_delivery_row_to_record(row)

    def claim_due_webhook_deliveries(
        self,
        *,
        now: str,
        lease_expires_at: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Lease the earliest available deliveries, including expired claims."""
        due = """
            status IN ('pending', 'retrying')
            AND next_attempt_at <= ?
            AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
        """
        lock = "FOR UPDATE SKIP LOCKED" if self.backend_name == "postgres" else ""
        with self._transaction() as connection:
            if self.backend_name == "sqlite":
                # Even an empty UPDATE needs SQLite's only writer slot. Keep
                # idle polls read-only and recheck eligibility in the UPDATE.
                ready = connection.execute(
                    f"SELECT 1 FROM webhook_deliveries WHERE {due} LIMIT 1", (now, now),
                ).fetchone()
                if ready is None:
                    return []
            rows = connection.execute(
                f"""
                UPDATE webhook_deliveries
                SET lease_expires_at = ?
                WHERE id IN (
                    SELECT id
                    FROM webhook_deliveries
                    WHERE {due}
                    ORDER BY next_attempt_at, id
                    LIMIT ? {lock}
                )
                RETURNING {_DELIVERY_COLUMNS}
                """,
                (lease_expires_at, now, now, max(1, int(limit))),
            ).fetchall()
        # RETURNING does not guarantee the order of the selected rows.
        rows.sort(key=lambda row: (row["next_attempt_at"], row["id"]))
        return [webhook_delivery_row_to_record(row) for row in rows]

    def get_webhook_queue_stats(self) -> dict[str, Any]:
        """Report scheduled work, completed deliveries and the oldest due time."""
        now = datetime.now(UTC)
        with self.read_snapshot() as connection:
            # Interrupted manual tests can stay pending or retrying in history
            # without ever giving the worker anything to send.
            rows = connection.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM webhook_deliveries
                WHERE next_attempt_at IS NOT NULL OR status IN ('delivered', 'failed')
                GROUP BY status
                """
            ).fetchall()
            oldest_due = connection.execute(
                """
                SELECT MIN(next_attempt_at) AS oldest
                FROM webhook_deliveries
                WHERE status IN ('pending', 'retrying') AND next_attempt_at IS NOT NULL
                """
            ).fetchone()

        counts = {str(row["status"]): int(row["n"]) for row in rows}
        oldest_due_age_seconds: float | None = None
        due_at = _parse_iso(oldest_due["oldest"]) if oldest_due is not None else None
        if due_at is not None:
            oldest_due_age_seconds = max(0.0, round((now - due_at).total_seconds(), 3))
        return {
            "pending": counts.get("pending", 0),
            "retrying": counts.get("retrying", 0),
            "delivered": counts.get("delivered", 0),
            "failed": counts.get("failed", 0),
            "oldest_due_age_seconds": oldest_due_age_seconds,
        }

    def update_webhook_delivery(
        self,
        delivery_id: str,
        *,
        subscription_id: str,
        status: str,
        response_code: int | None = None,
        response_body: str | None = None,
        error_message: str | None = None,
        next_attempt_at: str | None = None,
        expected_lease_expires_at: str | None = None,
    ) -> dict[str, Any] | None:
        timestamp = datetime.now(UTC).isoformat()
        truncated_body = response_body[:WEBHOOK_RESPONSE_PREVIEW_CHARS] if response_body else None

        with self._transaction() as connection:
            if self.backend_name == "postgres":
                # Match the lock order of ON DELETE CASCADE: subscription before delivery.
                parent = connection.execute(
                    "SELECT id FROM webhook_subscriptions WHERE id = ? FOR KEY SHARE", (subscription_id,),
                ).fetchone()
                if parent is None:
                    return None
            # Only the current owner can release a lease or change subscription
            # timestamps. Synchronous test requests own rows without a lease.
            row = connection.execute(
                f"""
                UPDATE webhook_deliveries
                SET
                    status = ?,
                    attempt_count = attempt_count + 1,
                    last_attempt_at = ?,
                    delivered_at = ?,
                    response_code = ?,
                    response_body = ?,
                    error_message = ?,
                    next_attempt_at = ?,
                    lease_expires_at = NULL
                WHERE id = ? AND subscription_id = ? AND lease_expires_at IS NOT DISTINCT FROM ?
                RETURNING {_DELIVERY_COLUMNS}
                """,
                (
                    status,
                    timestamp,
                    timestamp if status == "delivered" else None,
                    response_code,
                    truncated_body,
                    error_message,
                    next_attempt_at,
                    delivery_id,
                    subscription_id,
                    expected_lease_expires_at,
                ),
            ).fetchone()
            if row is None:
                return None
            if status in {"delivered", "failed", "retrying"}:
                field = "last_delivered_at" if status == "delivered" else "last_error_at"
                connection.execute(
                    f"""
                    UPDATE webhook_subscriptions
                    SET {field} = CASE WHEN {field} > ? THEN {field} ELSE ? END,
                        {_KEEP_LATEST_UPDATE}
                    WHERE id = ?
                    """,
                    (timestamp, timestamp, timestamp, timestamp, subscription_id),
                )

        return webhook_delivery_row_to_record(row)

    def update_webhook_response_body(
        self, delivery_id: str, *, attempt_count: int, response_body: str,
    ) -> None:
        """Attach the preview only while this is still the latest completed attempt."""
        with self._transaction() as connection:
            connection.execute(
                """
                UPDATE webhook_deliveries
                SET response_body = ?
                WHERE id = ? AND attempt_count = ? AND lease_expires_at IS NULL
                """,
                (response_body[:WEBHOOK_RESPONSE_PREVIEW_CHARS], delivery_id, attempt_count),
            )

    def list_webhook_deliveries(
        self,
        subscription_id: str,
        *,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, Any]:
        normalized_limit = max(1, min(int(limit), 200))
        where_clauses = ["subscription_id = ?"]
        params: list[Any] = [subscription_id]
        if status:
            where_clauses.append("status = ?")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(where_clauses)}"

        with self.read_snapshot() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM webhook_deliveries {where_sql}",
                    params,
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT {_DELIVERY_COLUMNS}
                FROM webhook_deliveries
                {where_sql}
                ORDER BY last_attempt_at DESC NULLS LAST, event_id DESC, id DESC
                LIMIT ?
                """,
                [*params, normalized_limit],
            ).fetchall()

        deliveries = [webhook_delivery_row_to_record(row) for row in rows]
        return {
            "deliveries": deliveries,
            "total": total,
        }
