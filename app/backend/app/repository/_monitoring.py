"""Monitoring plans share the project writer's transaction and project lock."""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from app.backend.app.repository._core import _BackendCore
from app.backend.app.repository._utils import decode_json_value
from app.backend.app.services.live_stats.primary import resolve_monitoring_plan


class _MonitoringPlansMixin(_BackendCore):
    def _lock_monitoring_project(
        self, connection: sqlite3.Connection, experiment_id: str,
    ) -> sqlite3.Row | None:
        # SQLite's implicit transaction starts at the first DML. Reserve the writer
        # before reading even when this call finds an existing, matching plan.
        if self.backend_name == "sqlite" and self._scope.writer is None:
            connection.execute("BEGIN IMMEDIATE")
        lock = " FOR NO KEY UPDATE" if self.backend_name == "postgres" else ""
        row: sqlite3.Row | None = connection.execute(
            f"SELECT payload_json, archived_at FROM projects WHERE id = ?{lock}", (experiment_id,)
        ).fetchone()
        return row

    def _read_monitoring_plan(
        self, connection: sqlite3.Connection, experiment_id: str, *, for_update: bool = False,
    ) -> dict[str, Any] | None:
        lock = " FOR UPDATE" if for_update and self.backend_name == "postgres" else ""
        row = connection.execute(
            f"SELECT plan_json FROM monitoring_plans WHERE experiment_id = ?{lock}", (experiment_id,)
        ).fetchone()
        plan = json.loads(row["plan_json"]) if row is not None else None
        return plan if isinstance(plan, dict) else None

    def get_monitoring_plan(self, experiment_id: str) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            return self._read_monitoring_plan(connection, experiment_id)

    def _write_monitoring_plan(
        self, connection: sqlite3.Connection, experiment_id: str, plan: dict[str, Any], *, replace: bool,
    ) -> bool:
        timestamp = datetime.now(UTC).isoformat()
        plan_json = json.dumps(plan, sort_keys=True)
        if replace:
            cursor = connection.execute(
                "UPDATE monitoring_plans SET plan_json = ?, updated_at = ? WHERE experiment_id = ?",
                (plan_json, timestamp, experiment_id),
            )
            return cursor.rowcount == 1
        cursor = connection.execute(
            """
            INSERT INTO monitoring_plans (experiment_id, plan_json, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(experiment_id) DO NOTHING
            """,
            (experiment_id, plan_json, timestamp, timestamp),
        )
        return cursor.rowcount == 1

    def save_monitoring_plan(
        self, experiment_id: str, plan: dict[str, Any], replaces: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compare-and-swap for callers that already computed a plan."""
        with self._transaction() as connection:
            self._lock_monitoring_project(connection, experiment_id)
            stored = self._read_monitoring_plan(connection, experiment_id, for_update=True)
            if stored != replaces:
                return stored if stored is not None else plan
            if self._write_monitoring_plan(connection, experiment_id, plan, replace=stored is not None):
                return plan
            return self._read_monitoring_plan(connection, experiment_id) or plan

    def _bind_monitoring_plan(
        self, connection: sqlite3.Connection, experiment_id: str, payload: dict[str, Any],
        *, only_if_bound: bool = False,
    ) -> dict[str, Any] | None:
        """Resolve the plan while the caller holds the project write lock."""
        stored = self._read_monitoring_plan(connection, experiment_id, for_update=True)
        if stored is None and only_if_bound:
            return None
        n_looks = int(payload.get("constraints", {}).get("n_looks", 1))
        if stored is None:
            first, _ = resolve_monitoring_plan(payload, n_looks, None)
            if first is None or self._write_monitoring_plan(connection, experiment_id, first, replace=False):
                return first
            # An older server may insert without taking the project lock. Preserve its
            # sizing when the design matches; otherwise replan the now-locked row.
            stored = self._read_monitoring_plan(connection, experiment_id, for_update=True)
        plan, is_new = resolve_monitoring_plan(payload, n_looks, stored)
        if plan is not None and is_new:
            self._write_monitoring_plan(connection, experiment_id, plan, replace=True)
        return plan

    def bind_monitoring_plan(self, experiment_id: str, *, only_if_bound: bool = False) -> dict[str, Any] | None:
        with self._transaction() as connection:
            project = self._lock_monitoring_project(connection, experiment_id)
            if project is None:
                return None
            return self._bind_monitoring_plan(
                connection, experiment_id, decode_json_value(project["payload_json"]), only_if_bound=only_if_bound,
            )
