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
from app.backend.app.schemas.api._workspace import parse_workspace_integer_text


def _workspace_json_error(exc: ValueError | RecursionError) -> ApiError:
    if isinstance(exc, json.JSONDecodeError):
        reason = "contains invalid JSON"
    elif isinstance(exc, RecursionError):
        reason = "exceeds the JSON limit for nesting"
    else:
        # json.loads raises a plain ValueError for an oversized integer.
        reason = "exceeds the JSON limit for integer digits"
    return ApiError(
        f"A saved project or its history {reason}. Keep the source database and inspect a copy.",
        error_code="workspace_export_incompatible",
        status_code=409,
    )


def _workspace_integer(value: object) -> int | None:
    """Accept legacy integer strings and integral floats without truncation or bool coercion."""
    if type(value) is int:
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        return parse_workspace_integer_text(value)
    return None


def _legacy_design_record(record: dict[str, Any]) -> dict[str, Any]:
    try:
        payload = ExperimentInput.model_validate(record.get("payload")).model_dump()
    except ValidationError:
        return record
    return {**record, "payload": payload}


# ExperimentInput additions while v3 exports signed normalized designs, newest
# first. Each group was introduced together and applies to the entire backup.
_V3_DESIGN_ADDITIONS = (
    ("setup", ("avg_cluster_size", "icc")),  # 51385dd8
    ("metrics", ("exposure_per_user",)),  # 140bd46a
    ("metrics", ("planned_test", "equivalence_margin_pct")),  # 57fa95ed
    ("guardrail_metrics", ("direction", "non_inferiority_margin_pct")),  # 57087331
    ("metrics", ("numerator_metric_name", "denominator_metric_name")),  # f4e6909e
    ("setup", ("targeting_rules",)),  # 71343ffe
    ("setup", ("namespace",)),  # 7398a970
    ("constraints", ("holdout_fraction", "mutually_exclusive_experiments")),  # 847f80b0
)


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


def _matches_browser_output(raw: Any, typed: Any) -> bool:
    """Local imports store the file itself. Only allow loss of a float's trailing .0."""
    if type(raw) is not type(typed):
        return type(raw) is int and isinstance(typed, float) and raw == typed
    if isinstance(raw, dict):
        return raw.keys() == typed.keys() and all(_matches_browser_output(v, typed[k]) for k, v in raw.items())
    if isinstance(raw, list):
        return len(raw) == len(typed) and all(_matches_browser_output(v, typed[i]) for i, v in enumerate(raw))
    return bool(raw == typed)


def _remap_ordered_ids(records: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    # Project lists and history use the ID to break timestamp ties.
    ordered_records = sorted(records, key=lambda record: record.get("id", ""))
    ordered_ids = sorted(str(uuid.uuid4()) for _ in records)
    return list(zip(ordered_records, ordered_ids, strict=True))


class _WorkspaceMixin(_BackendCore):
    def export_workspace(self, *, api_format: bool = False) -> dict[str, Any]:
        with self.read_snapshot() as connection:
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

        # SQLite can store a BLOB in a TEXT column. Check before schema validation
        # can coerce bytes to a string, or the raw export reaches JSON serialization.
        if self.backend_name == "sqlite" and any(
            isinstance(value, bytes)
            for rows in (project_rows, analysis_rows, export_rows, revision_rows)
            for row in rows
            for value in row
        ):
            raise ApiError(
                "A saved project or its history contains binary data in a text field. "
                "Keep the source database and inspect a copy.",
                error_code="workspace_export_incompatible",
                status_code=409,
            )

        try:
            bundle = {
                "schema_version": self.workspace_schema_version,
                "generated_at": datetime.now(UTC).isoformat(),
                "projects": [project_row_to_workspace_record(row) for row in project_rows],
                "analysis_runs": [analysis_row_to_workspace_record(row) for row in analysis_rows],
                "export_events": [export_row_to_record(row) for row in export_rows],
                "project_revisions": [revision_row_to_record(row) for row in revision_rows],
            }
        except (ValueError, RecursionError) as exc:
            raise _workspace_json_error(exc) from None
        if api_format:
            # Include the HTTP schema's defaults before checksumming the outgoing document.
            bundle = WorkspaceBundle.model_validate(bundle).model_dump(exclude={"integrity"})
            # Check the same snapshot we will send, before issuing an unrestorable backup.
            try:
                self._validate_workspace_records(bundle)
            except ApiError as exc:
                raise ApiError(exc.detail, error_code=exc.error_code, status_code=409) from exc
        try:
            bundle["integrity"] = self._build_workspace_integrity(bundle)
        except RecursionError as exc:
            # The enclosing bundle adds depth to records that decoded successfully.
            raise _workspace_json_error(exc) from None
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

    @classmethod
    def _legacy_design_source(cls, source: dict[str, Any], checksum: str) -> dict[str, Any] | None:
        # Earlier repository exports normalized only the designs. Keep the
        # original version strings and analysis fields from the file.
        normalized = dict(source)
        for section in ("projects", "project_revisions"):
            normalized[section] = [_legacy_design_record(row) for row in source.get(section, [])]
        if cls._workspace_checksum(normalized) == checksum:
            return normalized
        if _workspace_integer(source.get("schema_version")) != 3:
            return None

        # Walk back through the historical defaults on the private copy. An
        # explicit field, even null, rules out every producer predating it.
        groups: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {
            key: [] for key, _ in _V3_DESIGN_ADDITIONS
        }
        for section in ("projects", "project_revisions"):
            for raw, typed in zip(source.get(section, []), normalized[section], strict=True):
                if raw is typed:  # The producer left an unrecognized design alone.
                    continue
                old, full = raw["payload"], typed["payload"]
                for key in ("setup", "metrics", "constraints"):
                    groups[key].append((old[key], full[key]))
                groups["guardrail_metrics"].extend(zip(
                    old["metrics"].get("guardrail_metrics", []), full["metrics"]["guardrail_metrics"], strict=True,
                ))
        for key, fields in _V3_DESIGN_ADDITIONS:
            if not groups[key]:
                continue
            for original, design in groups[key]:
                for field in fields:
                    if field in original:
                        return None
                    del design[field]
            if cls._workspace_checksum(normalized) == checksum:
                return normalized
        return None

    def _checksummed_source(
        self, bundle: dict[str, Any], archive: dict[str, Any] | None, checksum: str,
    ) -> dict[str, Any]:
        source = archive if archive is not None else bundle
        if self._workspace_checksum(source) == checksum:
            return source
        has_legacy_names = False
        try:
            # Old browser downloads wrote 5000.0 as 5000. Restore typed numbers
            # without adding fields which did not exist when the file was signed.
            present_fields = WorkspaceBundle.model_validate(source).model_dump(exclude_unset=True)
        except ValidationError:
            pass  # Local repository backups can predate required API fields.
        else:
            if present_fields.get("schema_version") in (1, 2):
                has_legacy_names = _restore_archived_guardrail_names(source, present_fields)
            # The browser kept version strings verbatim, including trailing zeros.
            if isinstance(source.get("schema_version"), str):
                present_fields["schema_version"] = source["schema_version"]
            for raw, typed in zip(source["projects"], present_fields["projects"], strict=True):
                if isinstance(raw["payload_schema_version"], str):
                    typed["payload_schema_version"] = raw["payload_schema_version"]
            if self._workspace_checksum(present_fields) == checksum:
                if archive is not None or _matches_browser_output(
                    self._workspace_integrity_source(source), self._workspace_integrity_source(present_fields),
                ):
                    return present_fields

        # A named guardrail could never have been signed with its migrated baseline.
        if not has_legacy_names:
            if archive is not None and self._workspace_checksum(bundle) == checksum:
                return bundle
            if legacy := self._legacy_design_source(source, checksum):
                return legacy
        raise ApiError("Workspace bundle checksum mismatch", error_code="workspace_integrity_checksum_mismatch")

    def _validate_workspace_bundle(
        self, bundle: dict[str, Any], archive: dict[str, Any] | None,
    ) -> tuple[int, str, bool]:
        schema_version = _workspace_integer(bundle.get("schema_version", 1))
        if schema_version is None or schema_version not in {1, 2, 3}:
            raise ApiError(
                "Unsupported workspace bundle schema_version",
                error_code="workspace_schema_unsupported",
            )

        integrity = bundle.get("integrity")
        if integrity is None and schema_version == 1:
            # Version 1 permits a missing integrity block, but the runtime can still require a signature.
            verified = self._verify_workspace_signature(bundle, "")
            return schema_version, self._workspace_checksum(bundle), verified
        if not isinstance(integrity, dict):
            raise ApiError(
                "Workspace bundle requires a valid integrity block",
                error_code="workspace_integrity_required",
            )

        expected_counts = integrity.get("counts")
        if not isinstance(expected_counts, dict) or any(
            _workspace_integer(expected_counts.get(section)) != count
            for section, count in self._workspace_counts(bundle).items()
        ):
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
        return schema_version, expected_checksum, self._verify_workspace_signature(source, expected_signature)

    def _verify_workspace_signature(self, source: dict[str, Any], expected_signature: str) -> bool:
        if self.workspace_signing_key:
            if not expected_signature:
                raise ApiError(
                    "Workspace bundle signature is required on this runtime",
                    error_code="workspace_signature_required",
                )
            actual_signature = self._workspace_signature(source, self.workspace_signing_key)
            if not expected_signature.isascii() or not hmac.compare_digest(expected_signature, actual_signature):
                raise ApiError(
                    "Workspace bundle signature mismatch",
                    error_code="workspace_signature_mismatch",
                )
            return True
        if expected_signature:
            raise ApiError(
                "Workspace bundle signature cannot be verified on this runtime",
                error_code="workspace_signature_verification_unavailable",
            )
        return False

    def validate_workspace_bundle(
        self, bundle: dict[str, Any], *, archive: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            schema_version, checksum, signature_verified = self._validate_workspace_bundle(bundle, archive)
        except RecursionError:
            # The original archive can contain fields omitted by the API model.
            # Never fall back to a normalized copy if the original cannot be serialized.
            raise ApiError(
                "Workspace bundle exceeds the JSON limit for nesting.",
                error_code="workspace_invalid_record",
            ) from None
        self._validate_workspace_records(bundle)
        return {
            "status": "valid",
            "schema_version": schema_version,
            "counts": self._workspace_counts(bundle),
            "checksum_sha256": checksum,
            "signature_verified": signature_verified,
        }

    def _workspace_project_version(self, project: dict[str, Any]) -> int:
        value = _workspace_integer(project.get("payload_schema_version", self.payload_schema_version))
        # The same INTEGER declaration has different widths on the two backends.
        bits = 32 if self.backend_name == "postgres" else 64
        limit = 1 << (bits - 1)
        if value is None or not -limit <= value < limit:
            raise ApiError(
                f"projects.payload_schema_version must be a signed {bits}-bit integer for this database",
                error_code="workspace_project_version_invalid",
            )
        return value

    def _validate_workspace_records(self, bundle: dict[str, Any]) -> None:
        imported_projects = bundle.get("projects", [])
        imported_analysis_runs = bundle.get("analysis_runs", [])
        imported_export_events = bundle.get("export_events", [])
        imported_project_revisions = bundle.get("project_revisions", [])

        # Local restores accept legacy objects without the current API fields.
        # A scalar or array cannot be read as a design or analysis. In particular,
        # JsonParam would store a decoded string as already serialized JSON.
        for section, field in (("projects", "payload"), ("analysis_runs", "analysis"), ("project_revisions", "payload")):
            if any(not isinstance(row.get(field), dict) for row in bundle.get(section, [])):
                raise ApiError(
                    f"Workspace bundle requires a JSON object in {section}.{field}",
                    error_code="workspace_invalid_record",
                )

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
            self._workspace_project_version(project)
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

    def import_workspace(
        self, bundle: dict[str, Any], *, archive: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.validate_workspace_bundle(bundle, archive=archive)
        imported_projects = bundle.get("projects", [])
        imported_analysis_runs = bundle.get("analysis_runs", [])
        imported_export_events = bundle.get("export_events", [])
        imported_project_revisions = bundle.get("project_revisions", [])

        project_id_map = {project["id"]: new_id for project, new_id in _remap_ordered_ids(imported_projects)}
        analysis_runs_with_ids = _remap_ordered_ids(imported_analysis_runs)
        analysis_run_id_map = {analysis_run["id"]: new_id for analysis_run, new_id in analysis_runs_with_ids}
        export_events_with_ids = _remap_ordered_ids(imported_export_events)
        revisions_with_ids = _remap_ordered_ids(imported_project_revisions)
        projects_with_imported_revisions = {
            revision["project_id"]
            for revision in imported_project_revisions
        }
        imported_revision_count = 0

        with self.audited_write() as connection:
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
                        self._workspace_project_version(project),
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
