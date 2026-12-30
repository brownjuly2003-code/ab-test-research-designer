"""Optional retention purge for high-volume operational tables (audit F-12).

Cutoffs are exclusive upper bounds. A delivery retains its audit event until
the delivery itself expires, including when several recipients share an event.
"""

from __future__ import annotations

from app.backend.app.repository._core import _BackendCore

# Use the same timestamp as delivery history, including older success records.
_EXPIRED_DELIVERY = "status IN ('delivered', 'failed') AND COALESCE(last_attempt_at, delivered_at) < ?"


class _RetentionMixin(_BackendCore):
    def purge_retention_data(
        self,
        *,
        exposures_before: str | None = None,
        conversions_before: str | None = None,
        audit_before: str | None = None,
        webhook_deliveries_before: str | None = None,
        dry_run: bool = True,
    ) -> dict[str, int]:
        """Delete (or count) rows older than the given ISO cutoffs.

        Returns a map of table → affected row count. Empty cutoffs are no-ops.
        """
        counts: dict[str, int] = {
            "exposures": 0,
            "conversions": 0,
            "audit_log": 0,
            "webhook_deliveries": 0,
        }

        with (self.read_snapshot() if dry_run else self._transaction()) as connection:
            def purge(table: str, where: str, *params: str) -> int:
                # Table names and predicates are internal. Bind only the cutoffs.
                if dry_run:
                    row = connection.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {where}", params).fetchone()
                    return int(row["n"])
                return connection.execute(f"DELETE FROM {table} WHERE {where}", params).rowcount

            if exposures_before:
                counts["exposures"] = purge("exposures", "created_at < ?", exposures_before)
            if conversions_before:
                counts["conversions"] = purge("conversions", "created_at < ?", conversions_before)
            if webhook_deliveries_before:
                counts["webhook_deliveries"] = purge(
                    "webhook_deliveries", _EXPIRED_DELIVERY, webhook_deliveries_before,
                )
            if audit_before:
                # SQLite cascades audit deletion to deliveries. On PostgreSQL
                # the worker would find a delivery without its event instead.
                retained = "event_id = audit_log.id"
                cutoffs = [audit_before]
                if dry_run and webhook_deliveries_before:
                    # Simulate the preceding DELETE. Undated rows are retained.
                    retained += f" AND ({_EXPIRED_DELIVERY}) IS NOT TRUE"
                    cutoffs.append(webhook_deliveries_before)
                counts["audit_log"] = purge(
                    "audit_log",
                    f"ts < ? AND NOT EXISTS (SELECT 1 FROM webhook_deliveries WHERE {retained})",
                    *cutoffs,
                )

        return counts
