"""Workspace backup bundles: export, integrity/signature, validation, import."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from pydantic import ValidationError

from app.backend.app.errors import ApiError
from app.backend.app.repository._core import _BackendCore
from app.backend.app.repository._rows import (
    analysis_row_to_workspace_record,
    export_row_to_record,
    project_row_to_workspace_record,
    revision_row_to_record,
)
from app.backend.app.repository._utils import JsonParam
from app.backend.app.schemas.api import ExperimentInput, WorkspaceBundle


def _legacy_design_record(record: dict[str, Any]) -> dict[str, Any]:
    try:
        payload = ExperimentInput.model_validate(record.get("payload")).model_dump()
    except ValidationError:
        return record
    return {**record, "payload": payload}


def _restore_archived_guardrail_names(archive: dict[str, Any], fields: dict[str, Any]) -> bool:
    """Keep the archived names in the typed copy used to check an old browser download."""
    restored = False
    for section in ("projects", "project_revisions"):
        for raw, typed in zip(archive.get(section, []), fields.get(section, []), strict=True):
            for i, metric in enumerate(raw["payload"]["metrics"].get("guardrail_metrics", [])):
                if isinstance(metric, str):
                    typed["payload"]["metrics"]["guardrail_metrics"][i] = metric
                    restored = True
    return restored


def _remap_history_ids(records: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    # History uses the ID to break timestamp ties. Preserve the old IDs' relative order.
    ordered_records = sorted(records, key=lambda record: record.get("id", ""))
    ordered_ids = sorted(str(uuid.uuid4()) for _ in records)
    return list(zip(ordered_records, ordered_ids, strict=True))


class _WorkspaceMixin(_BackendCore):
    # sqlite3 does not start a read transaction for SELECT on its own.
    _workspace_snapshot_sql = "BEGIN"

    def export_workspace(self, *, api_format: bool = False) -> dict[str, Any]:
        with self._transaction() as connection:
            connection.execute(self._workspace_snapshot_sql)
            project_rows = connection.execute(
                f"""
                SELECT {self.project_select_columns}
                FROM projects
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()
            analysis_rows = connection.execute(
                """
                SELECT id, project_id, analysis_json, created_at
                FROM analysis_runs
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()
            export_rows = connection.execute(
                """
                SELECT id, project_id, analysis_run_id, format, created_at
                FROM export_events
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()
            revision_rows = connection.execute(
                """
                SELECT id, project_id, payload_json, source, created_at
                FROM project_revisions
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()

        bundle = {
            "schema_version": self.workspace_schema_version,
            "generated_at": datetime.now(UTC).isoformat(),
            "projects": [project_row_to_workspace_record(row) for row in project_rows],
            "analysis_runs": [analysis_row_to_workspace_record(row) for row in analysis_rows],
            "export_events": [export_row_to_record(row) for row in export_rows],
            "project_revisions": [revision_row_to_record(row) for row in revision_rows],
        }
        if api_format:
            # Include the HTTP schema's defaults before checksumming the outgoing document.
            bundle = WorkspaceBundle.model_validate(bundle).model_dump(exclude={"integrity"})
        bundle["integrity"] = self._build_workspace_integrity(bundle)
        return bundle

    @staticmethod
    def _workspace_integrity_source(bundle: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": bundle.get("schema_version"),
            "generated_at": bundle.get("generated_at"),
            "projects": bundle.get("projects", []),
            "analysis_runs": bundle.get("analysis_runs", []),
            "export_events": bundle.get("export_events", []),
            "project_revisions": bundle.get("project_revisions", []),
        }

    @classmethod
    def _workspace_counts(cls, bundle: dict[str, Any]) -> dict[str, int]:
        source = cls._workspace_integrity_source(bundle)
        return {
            "projects": len(source["projects"]),
            "analysis_runs": len(source["analysis_runs"]),
            "export_events": len(source["export_events"]),
            "project_revisions": len(source["project_revisions"]),
        }

    @classmethod
    def _workspace_checksum(cls, bundle: dict[str, Any]) -> str:
        serialized = json.dumps(
            cls._workspace_integrity_source(bundle),
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @classmethod
    def _workspace_signature(cls, bundle: dict[str, Any], signing_key: str) -> str:
        serialized = json.dumps(
            cls._workspace_integrity_source(bundle),
            sort_keys=True,
            separators=(",", ":"),
        )
        return hmac.new(signing_key.encode("utf-8"), serialized.encode("utf-8"), hashlib.sha256).hexdigest()

    def _build_workspace_integrity(self, bundle: dict[str, Any]) -> dict[str, Any]:
        integrity = {
            "counts": self._workspace_counts(bundle),
            "checksum_sha256": self._workspace_checksum(bundle),
        }
        if self.workspace_signing_key:
            integrity["signature_hmac_sha256"] = self._workspace_signature(bundle, self.workspace_signing_key)
        return integrity

    def _checksummed_source(
        self, bundle: dict[str, Any], archive: dict[str, Any] | None, checksum: str,
    ) -> dict[str, Any]:
        source = archive if archive is not None else bundle
        if self._workspace_checksum(source) == checksum:
            return source
        has_legacy_names = False
        if archive is not None:
            # Old browser downloads wrote 5000.0 as 5000. Restore typed numbers
            # without adding fields which did not exist when the file was signed.
            present_fields = WorkspaceBundle.model_validate(archive).model_dump(exclude_unset=True)
            if present_fields.get("schema_version") in (1, 2):
                has_legacy_names = _restore_archived_guardrail_names(archive, present_fields)
            if self._workspace_checksum(present_fields) == checksum:
                return present_fields

        # Earlier repository exports checksummed normalized payloads. An archive with
        # guardrail names could never have been signed with their migrated baselines.
        if not has_legacy_names:
            source = dict(bundle)
            for section in ("projects", "project_revisions"):
                source[section] = [_legacy_design_record(row) for row in bundle.get(section, [])]
            if self._workspace_checksum(source) == checksum:
                return source
        raise ApiError("Workspace bundle checksum mismatch", error_code="workspace_integrity_checksum_mismatch")

    def _validate_workspace_bundle(
        self, bundle: dict[str, Any], archive: dict[str, Any] | None,
    ) -> tuple[str, bool]:
        schema_version = int(bundle.get("schema_version", 1))
        if schema_version not in {1, 2, 3}:
            raise ApiError(
                "Unsupported workspace bundle schema_version",
                error_code="workspace_schema_unsupported",
            )

        integrity = bundle.get("integrity")
        if integrity is None:
            if schema_version >= 2:
                raise ApiError(
                    "Workspace bundle integrity block is required for schema_version 2 or later",
                    error_code="workspace_integrity_required",
                )
            return self._workspace_checksum(bundle), False

        actual_counts = self._workspace_counts(bundle)
        expected_counts = integrity.get("counts", {})
        if {
            "projects": int(expected_counts.get("projects", -1)),
            "analysis_runs": int(expected_counts.get("analysis_runs", -1)),
            "export_events": int(expected_counts.get("export_events", -1)),
            "project_revisions": int(expected_counts.get("project_revisions", -1)),
        } != actual_counts:
            raise ApiError(
                "Workspace bundle integrity counts mismatch",
                error_code="workspace_integrity_counts_mismatch",
            )

        expected_checksum = str(integrity.get("checksum_sha256") or "").strip()
        if not expected_checksum:
            raise ApiError(
                "Workspace bundle checksum is missing",
                error_code="workspace_integrity_checksum_missing",
            )
        source = self._checksummed_source(bundle, archive, expected_checksum)

        expected_signature = str(integrity.get("signature_hmac_sha256") or "").strip()
        if self.workspace_signing_key:
            if not expected_signature:
                raise ApiError(
                    "Workspace bundle signature is required on this runtime",
                    error_code="workspace_signature_required",
                )
            actual_signature = self._workspace_signature(source, self.workspace_signing_key)
            if not hmac.compare_digest(expected_signature, actual_signature):
                raise ApiError(
                    "Workspace bundle signature mismatch",
                    error_code="workspace_signature_mismatch",
                )
            signature_verified = True
        else:
            if expected_signature:
                raise ApiError(
                    "Workspace bundle signature cannot be verified on this runtime",
                    error_code="workspace_signature_verification_unavailable",
                )
            signature_verified = False

        return expected_checksum, signature_verified

    def validate_workspace_bundle(
        self, bundle: dict[str, Any], *, archive: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        checksum, signature_verified = self._validate_workspace_bundle(bundle, archive)
        imported_projects = bundle.get("projects", [])
        imported_analysis_runs = bundle.get("analysis_runs", [])
        imported_export_events = bundle.get("export_events", [])
        imported_project_revisions = bundle.get("project_revisions", [])

        for label, records in (
            ("project", imported_projects),
            ("analysis_run", imported_analysis_runs),
            ("project_revision", imported_project_revisions),
            ("export_event", imported_export_events),
        ):
            identifiers = [row["id"] for row in records if "id" in row]
            if len(identifiers) != len(set(identifiers)):
                raise ApiError(
                    f"Workspace bundle contains duplicate {label} ids",
                    error_code=f"workspace_duplicate_{label}_id",
                )

        project_ids = {project["id"] for project in imported_projects}
        run_projects = {run["id"]: run["project_id"] for run in imported_analysis_runs}

        for analysis_run in imported_analysis_runs:
            if analysis_run["project_id"] not in project_ids:
                raise ApiError(
                    "Workspace bundle references an unknown project in analysis_runs",
                    error_code="workspace_analysis_unknown_project",
                )

        for project in imported_projects:
            run_id = project.get("last_analysis_run_id")
            if run_id and run_projects.get(run_id) != project["id"]:
                raise ApiError(
                    "The project's last_analysis_run_id must refer to an analysis run from the same project",
                    error_code="workspace_project_unknown_analysis_run",
                )

        for export_event in imported_export_events:
            if export_event["project_id"] not in project_ids:
                raise ApiError(
                    "Workspace bundle references an unknown project in export_events",
                    error_code="workspace_export_unknown_project",
                )
            analysis_run_id = export_event.get("analysis_run_id")
            if analysis_run_id and run_projects.get(analysis_run_id) != export_event["project_id"]:
                raise ApiError(
                    "The export event's analysis_run_id must refer to an analysis run from the same project",
                    error_code="workspace_export_unknown_analysis_run",
                )

        for revision in imported_project_revisions:
            if revision["project_id"] not in project_ids:
                raise ApiError(
                    "Workspace bundle references an unknown project in project_revisions",
                    error_code="workspace_revision_unknown_project",
                )

        return {
            "status": "valid",
            "schema_version": int(bundle.get("schema_version", 1)),
            "counts": self._workspace_counts(bundle),
            "checksum_sha256": checksum,
            "signature_verified": signature_verified,
        }

    def import_workspace(
        self, bundle: dict[str, Any], *, archive: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.validate_workspace_bundle(bundle, archive=archive)
        imported_projects = bundle.get("projects", [])
        imported_analysis_runs = bundle.get("analysis_runs", [])
        imported_export_events = bundle.get("export_events", [])
        imported_project_revisions = bundle.get("project_revisions", [])

        project_id_map = {
            project["id"]: str(uuid.uuid4())
            for project in imported_projects
        }
        analysis_runs_with_ids = _remap_history_ids(imported_analysis_runs)
        analysis_run_id_map = {analysis_run["id"]: new_id for analysis_run, new_id in analysis_runs_with_ids}
        export_events_with_ids = _remap_history_ids(imported_export_events)
        revisions_with_ids = _remap_history_ids(imported_project_revisions)
        projects_with_imported_revisions = {
            revision["project_id"]
            for revision in imported_project_revisions
        }
        imported_revision_count = 0

        with self._transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for project in imported_projects:
                old_project_id = project["id"]
                connection.execute(
                    """
                    INSERT INTO projects (
                        id,
                        project_name,
                        payload_json,
                        payload_schema_version,
                        archived_at,
                        last_analysis_at,
                        last_analysis_run_id,
                        last_exported_at,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id_map[old_project_id],
                        project["project_name"],
                        JsonParam(project["payload"]),
                        int(project.get("payload_schema_version", self.payload_schema_version)),
                        project.get("archived_at"),
                        project.get("last_analysis_at"),
                        analysis_run_id_map.get(project.get("last_analysis_run_id") or None),
                        project.get("last_exported_at"),
                        project["created_at"],
                        project["updated_at"],
                    ),
                )
                if old_project_id not in projects_with_imported_revisions:
                    self._create_revision(
                        connection,
                        project_id_map[old_project_id],
                        project["payload"],
                        "workspace_import",
                        project.get("updated_at") or project["created_at"],
                    )
                    imported_revision_count += 1

            for analysis_run, analysis_run_id in analysis_runs_with_ids:
                new_project_id = project_id_map.get(analysis_run["project_id"])
                connection.execute(
                    """
                    INSERT INTO analysis_runs (id, project_id, analysis_json, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        analysis_run_id,
                        new_project_id,
                        JsonParam(analysis_run["analysis"]),
                        analysis_run["created_at"],
                    ),
                )

            for export_event, export_event_id in export_events_with_ids:
                new_project_id = project_id_map.get(export_event["project_id"])
                old_analysis_run_id = export_event.get("analysis_run_id")
                new_analysis_run_id = analysis_run_id_map.get(old_analysis_run_id) if old_analysis_run_id else None
                connection.execute(
                    """
                    INSERT INTO export_events (id, project_id, analysis_run_id, format, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        export_event_id,
                        new_project_id,
                        new_analysis_run_id,
                        export_event["format"],
                        export_event["created_at"],
                    ),
                )

            for revision, revision_id in revisions_with_ids:
                # Revisions in a valid bundle always reference an imported project,
                # so the lookup resolves to a freshly minted project id.
                new_project_id = cast("str", project_id_map.get(revision["project_id"]))
                self._create_revision(
                    connection,
                    new_project_id,
                    revision["payload"],
                    revision["source"],
                    revision["created_at"],
                    revision_id=revision_id,
                )
                imported_revision_count += 1

        return {
            "status": "imported",
            "imported_projects": len(imported_projects),
            "imported_analysis_runs": len(imported_analysis_runs),
            "imported_export_events": len(imported_export_events),
            "imported_project_revisions": imported_revision_count,
        }
