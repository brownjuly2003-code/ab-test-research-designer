"""Read models over the append-only history: revisions, analysis runs, exports."""

import sqlite3
from itertools import groupby
from typing import Any, cast

from app.backend.app.repository._core import PROJECT_ANALYSIS_RUN_ID_SQL, _BackendCore
from app.backend.app.repository._rows import (
    analysis_row_to_record,
    export_row_to_record,
    revision_row_to_record,
)
from app.backend.app.repository._utils import decode_json_value


def _without_observations(design: dict[str, Any]) -> dict[str, Any]:
    context = design.get("additional_context", {})
    if not isinstance(context, dict):
        return design
    return {**design, "additional_context": {key: value for key, value in context.items() if key != "observed_results"}}


def _saved_observations(design: dict[str, Any]) -> dict[str, Any] | None:
    context = design.get("additional_context")
    observations = context.get("observed_results") if isinstance(context, dict) else None
    return observations if isinstance(observations, dict) else None


def _primary_metric(design: dict[str, Any]) -> tuple[str | None, str | None]:
    metrics = design.get("metrics")
    return (metrics.get("metric_type"), metrics.get("primary_metric_name")) if isinstance(metrics, dict) else (None, None)


def _observations_match_primary_metric(
    connection: sqlite3.Connection, project_id: str, design: dict[str, Any], design_at: str,
) -> bool:
    observations = _saved_observations(design)
    if observations is None:
        return True

    # Draft saves can carry observations forward. Trace the unchanged observations back to
    # their original metric. Revision IDs cannot order different values at the same timestamp.
    metric = origin = _primary_metric(design)
    revisions = connection.execute(
        """
        SELECT payload_json, created_at FROM project_revisions
        WHERE project_id = ? AND created_at <= ?
        ORDER BY created_at DESC
        """,
        (project_id, design_at),
    )
    for _, revisions_at_time in groupby(iter(revisions.fetchone, None), key=lambda row: row["created_at"]):
        matching_metrics = set()
        different_observations = False
        for row in revisions_at_time:
            earlier = decode_json_value(row["payload_json"])
            if _saved_observations(earlier) == observations:
                matching_metrics.add(_primary_metric(earlier))
            else:
                different_observations = True
        if not matching_metrics:
            break
        if different_observations or len(matching_metrics) != 1:
            return False
        origin = matching_metrics.pop()
    return origin == metric


class _HistoryMixin(_BackendCore):
    def get_comparison_run(self, project_id: str, run_id: str | None = None) -> dict[str, Any] | None:
        with self.read_snapshot() as connection:
            run = self.get_latest_analysis_run(project_id) if run_id is None else self.get_analysis_run(project_id, run_id)
            if run is None:
                return None

            analyzed_revision = self._project_revision_at(connection, project_id, run["created_at"])
            if analyzed_revision is None:
                run["design"] = None
                return run

            design = decode_json_value(analyzed_revision["payload_json"])
            design_at = analyzed_revision["created_at"]
            analyzed_design = _without_observations(design)
            # Later observations belong to this run only while its design and chronology are unambiguous.
            revisions = connection.execute(
                """
                SELECT payload_json, created_at, COUNT(*) OVER (PARTITION BY created_at) AS revision_count
                FROM project_revisions
                WHERE project_id = ? AND created_at > ?
                  AND COALESCE(created_at < (
                      SELECT MIN(created_at) FROM analysis_runs
                      WHERE project_id = ? AND created_at >= ? AND id <> ?
                  ), TRUE)
                ORDER BY created_at
                """,
                (project_id, run["created_at"], project_id, run["created_at"], run["id"]),
            )
            while (row := revisions.fetchone()) is not None:
                if row["revision_count"] != 1:
                    break
                revision = decode_json_value(row["payload_json"])
                if _without_observations(revision) != analyzed_design:
                    break
                design, design_at = revision, row["created_at"]

            if not _observations_match_primary_metric(connection, project_id, design, design_at):
                design = _without_observations(design)

        run["design"] = design
        return run

    @staticmethod
    def _project_revision_at(connection: sqlite3.Connection, project_id: str, timestamp: str) -> sqlite3.Row | None:
        return cast(
            "sqlite3.Row | None",
            connection.execute(
                """
                SELECT payload_json, created_at FROM project_revisions
                WHERE project_id = ? AND created_at <= ?
                ORDER BY created_at DESC, id DESC LIMIT 1
                """,
                (project_id, timestamp),
            ).fetchone(),
        )

    def get_project_design_at(self, project_id: str, timestamp: str) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            row = self._project_revision_at(connection, project_id, timestamp)
        return decode_json_value(row["payload_json"]) if row is not None else None

    def get_project_history(
        self,
        project_id: str,
        *,
        analysis_limit: int = 20,
        analysis_offset: int = 0,
        export_limit: int = 20,
        export_offset: int = 0,
    ) -> dict[str, Any] | None:
        analysis_limit = self._normalize_history_limit(analysis_limit)
        analysis_offset = self._normalize_history_offset(analysis_offset)
        export_limit = self._normalize_history_limit(export_limit)
        export_offset = self._normalize_history_offset(export_offset)

        with self.read_snapshot() as connection:
            project_row = connection.execute(
                "SELECT last_analysis_run_id FROM projects WHERE id = ?",
                (project_id,),
            ).fetchone()
            if project_row is None:
                return None

            analysis_total = connection.execute(
                """
                SELECT COUNT(*)
                FROM analysis_runs
                WHERE project_id = ?
                """,
                (project_id,),
            ).fetchone()[0]
            export_total = connection.execute(
                """
                SELECT COUNT(*)
                FROM export_events
                WHERE project_id = ?
                """,
                (project_id,),
            ).fetchone()[0]
            analysis_rows = connection.execute(
                """
                SELECT id, project_id, analysis_json, created_at
                FROM analysis_runs
                WHERE project_id = ?
                ORDER BY created_at DESC, CASE WHEN id = ? THEN 1 ELSE 0 END DESC, id DESC
                LIMIT ?
                OFFSET ?
                """,
                (project_id, project_row["last_analysis_run_id"], analysis_limit, analysis_offset),
            ).fetchall()
            export_rows = connection.execute(
                """
                SELECT id, project_id, analysis_run_id, format, created_at
                FROM export_events
                WHERE project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                OFFSET ?
                """,
                (project_id, export_limit, export_offset),
            ).fetchall()

        return {
            "project_id": project_id,
            "analysis_total": analysis_total,
            "analysis_limit": analysis_limit,
            "analysis_offset": analysis_offset,
            "export_total": export_total,
            "export_limit": export_limit,
            "export_offset": export_offset,
            "analysis_runs": [analysis_row_to_record(row) for row in analysis_rows],
            "export_events": [export_row_to_record(row) for row in export_rows],
        }

    def get_project_revisions(
        self,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
        as_of: str | None = None,
    ) -> dict[str, Any] | None:
        limit = self._normalize_history_limit(limit)
        offset = self._normalize_history_offset(offset)

        with self.read_snapshot() as connection:
            project_row = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?",
                (project_id,),
            ).fetchone()
            if project_row is None:
                return None

            total = connection.execute(
                """
                SELECT COUNT(*)
                FROM project_revisions
                WHERE project_id = ? AND created_at <= COALESCE(?, created_at)
                """,
                (project_id, as_of),
            ).fetchone()[0]
            revision_rows = connection.execute(
                """
                SELECT id, project_id, payload_json, source, created_at
                FROM project_revisions
                WHERE project_id = ? AND created_at <= COALESCE(?, created_at)
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                OFFSET ?
                """,
                (project_id, as_of, limit, offset),
            ).fetchall()

        return {
            "project_id": project_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "revisions": [revision_row_to_record(row) for row in revision_rows],
        }

    def get_analysis_run(self, project_id: str, analysis_run_id: str) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            row = connection.execute(
                """
                SELECT id, project_id, analysis_json, created_at
                FROM analysis_runs
                WHERE project_id = ? AND id = ?
                """,
                (project_id, analysis_run_id),
            ).fetchone()

        if row is None:
            return None

        return analysis_row_to_record(row)

    def get_latest_analysis_run(self, project_id: str) -> dict[str, Any] | None:
        with self._read_connection() as connection:
            row = connection.execute(
                f"""
                SELECT run.id, run.project_id, run.analysis_json, run.created_at
                FROM projects
                JOIN analysis_runs AS run
                  ON run.project_id = projects.id
                 AND run.id = {PROJECT_ANALYSIS_RUN_ID_SQL}
                WHERE projects.id = ?
                """,
                (project_id,),
            ).fetchone()

        if row is None:
            return None

        return analysis_row_to_record(row)
