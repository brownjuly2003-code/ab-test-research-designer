from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkstemp
from typing import Any

from pydantic import ValidationError

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.backend.app.config import Settings, get_settings
from app.backend.app.errors import ApiError
from app.backend.app.repository import ProjectRepository
from app.backend.app.schemas.api import WorkspaceBundle

SQLITE_SIDECARS = ("-wal", "-shm", "-journal")


def build_repository(db_path: Path, settings: Settings) -> ProjectRepository:
    return ProjectRepository(
        str(db_path),
        busy_timeout_ms=settings.sqlite_busy_timeout_ms,
        journal_mode=settings.sqlite_journal_mode,
        synchronous=settings.sqlite_synchronous,
        workspace_signing_key=settings.workspace_signing_key,
    )


def check_output_path(output_path: Path, source_db: Path) -> None:
    resolved_output = output_path.resolve()
    if resolved_output.is_dir():
        raise SystemExit(f"Workspace backup verification failed: expected an output file, got a directory: {output_path}")
    for database_path in {source_db.absolute(), source_db.resolve()}:
        for suffix in ("", *SQLITE_SIDECARS):
            protected_path = database_path.with_name(database_path.name + suffix)
            if resolved_output == protected_path.resolve() or (
                resolved_output.exists() and protected_path.exists() and resolved_output.samefile(protected_path)
            ):
                raise SystemExit(
                    f"Workspace backup verification failed: output path refers to the source database "
                    f"or one of its SQLite sidecars: {output_path}"
                )

    # The destination can belong to a different workspace, even during a fixture run.
    candidates = [resolved_output]
    for suffix in SQLITE_SIDECARS:
        if resolved_output.name.lower().endswith(suffix):
            candidates.insert(0, resolved_output.parent / resolved_output.name[:-len(suffix)])
    for candidate in candidates:
        if candidate.is_file():
            try:
                with candidate.open("rb") as stream:
                    header = stream.read(16)
            except OSError as exc:
                raise SystemExit(
                    f"Workspace backup verification failed: cannot inspect {candidate}: {exc.strerror}. "
                    "Close any program using the file and check read permissions."
                ) from None
            if header == b"SQLite format 3\x00":
                raise SystemExit(
                    "Workspace backup verification failed: output path refers to a SQLite database "
                    f"or one of its sidecars: {output_path}"
                )


def export_existing_workspace(source_db: Path, settings: Settings) -> dict[str, Any]:
    # The repository initializes and migrates its database on open.
    with TemporaryDirectory(prefix="verify-workspace-backup-") as temporary_dir:
        snapshot_path = Path(temporary_dir) / "source.sqlite3"
        source_uri = source_db.resolve().as_uri() + "?mode=ro"
        try:
            with closing(
                sqlite3.connect(source_uri, uri=True, timeout=settings.sqlite_busy_timeout_ms / 1000)
            ) as source:
                source.execute("BEGIN")
                project_columns = {column[1].lower() for column in source.execute("PRAGMA table_info(projects)")}
                if not {"id", "project_name", "payload_json", "created_at", "updated_at"} <= project_columns:
                    raise SystemExit(
                        f"Workspace backup verification failed: expected an existing workspace SQLite database "
                        f"with a projects table: {source_db}"
                    )
                with closing(sqlite3.connect(snapshot_path)) as snapshot:
                    source.backup(snapshot)
        except sqlite3.Error as exc:
            raise SystemExit(
                f"Workspace backup verification failed: cannot read an existing workspace SQLite database "
                f"at {source_db}: {exc}"
            ) from exc

        try:
            bundle: dict[str, Any] = build_repository(snapshot_path, settings).export_workspace()
        except UnicodeDecodeError:
            raise SystemExit(
                "Workspace backup verification failed: a saved project or its history contains invalid UTF-8. "
                "Keep the source database and inspect a copy."
            ) from None
        except ApiError as exc:
            raise SystemExit(f"Workspace backup verification failed: {exc.detail}") from None
        return bundle


def seed_fixture(repository: ProjectRepository) -> None:
    # Use the offline demo builders so both revisions and the analysis can be
    # imported through the same API that accepts a downloaded workspace.
    from app.backend.app.services.template_service import load_built_in_templates
    from app.backend.app.startup_seed import (
        _build_analysis_payload,
        _build_seed_payload,
    )

    templates = {item["id"]: item["payload"] for item in load_built_in_templates()}
    checkout = _build_seed_payload(templates["checkout_conversion"], "Fixture checkout")
    first_project = repository.create_project(checkout)
    checkout["project"]["project_name"] = "Fixture checkout v2"
    checkout["hypothesis"]["change_description"] = "Simplify checkout further"
    repository.update_project(first_project["id"], checkout)
    analyzed_project = repository.record_analysis(first_project["id"], _build_analysis_payload(checkout))
    if analyzed_project is None:
        raise RuntimeError("Failed to seed analysis history for fixture project")
    repository.record_export(
        first_project["id"],
        "markdown",
        analyzed_project["last_analysis_run_id"],
    )
    repository.create_project(_build_seed_payload(templates["pricing_sensitivity"], "Fixture pricing"))


def bundle_counts(bundle: dict[str, Any]) -> dict[str, int]:
    return {
        "projects": len(bundle.get("projects", [])),
        "analysis_runs": len(bundle.get("analysis_runs", [])),
        "export_events": len(bundle.get("export_events", [])),
        "project_revisions": len(bundle.get("project_revisions", [])),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    source_options = parser.add_mutually_exclusive_group()
    source_options.add_argument("--db-path", help="Existing SQLite database to export and verify.")
    source_options.add_argument(
        "--fixture",
        action="store_true",
        help="Use an ephemeral seeded SQLite fixture instead of an existing DB.",
    )
    parser.add_argument("--output", help="Optional path to write the exported workspace bundle JSON.")
    args = parser.parse_args()
    if args.db_path == "":
        parser.error("--db-path cannot be empty")
    if args.output == "":
        parser.error("--output cannot be empty")

    settings = get_settings()

    artifact_dir = (
        ROOT_DIR
        / "archive"
        / "verify-workspace-backup"
        / f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    )
    artifact_dir.mkdir(parents=True, exist_ok=True)

    use_fixture = args.db_path is None
    source_db = artifact_dir / "source.sqlite3" if use_fixture else Path(args.db_path)
    output_path = Path(args.output) if args.output is not None else artifact_dir / "workspace-backup.json"
    check_output_path(output_path, source_db)

    if use_fixture:
        source_repository = build_repository(source_db, settings)
        seed_fixture(source_repository)
        bundle: dict[str, Any] = source_repository.export_workspace(api_format=True)
    else:
        bundle = export_existing_workspace(source_db, settings)

    counts = bundle_counts(bundle)
    integrity = bundle.get("integrity")

    if not isinstance(integrity, dict):
        raise SystemExit("Workspace backup verification failed: integrity block is missing")
    if integrity.get("counts") != counts:
        raise SystemExit(
            f"Workspace backup verification failed: integrity counts mismatch {integrity.get('counts')} vs {counts}"
        )
    checksum = str(integrity.get("checksum_sha256") or "")
    if len(checksum) != 64:
        raise SystemExit("Workspace backup verification failed: checksum is missing or malformed")
    signature = str(integrity.get("signature_hmac_sha256") or "")
    if signature and len(signature) != 64:
        raise SystemExit("Workspace backup verification failed: signature is malformed")

    # Restore the serialized backup before replacing the last known good copy.
    # A sibling temporary file keeps the final rename on the same filesystem.
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = mkstemp(prefix=".workspace-", suffix=".tmp", dir=output_path.parent)
    except OSError as exc:
        raise SystemExit(
            f"Workspace backup verification failed: cannot create a file for {output_path}: {exc.strerror}"
        ) from None
    candidate = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            try:
                json.dump(bundle, stream, indent=2, allow_nan=False)
            except ValueError:
                raise SystemExit(
                    "Workspace backup verification failed: a saved project or its history contains a non-finite number. "
                    "Keep the source database and inspect a copy."
                ) from None
            stream.flush()
            os.fsync(stream.fileno())
        del bundle
        with candidate.open(encoding="utf-8") as stream:
            bundle = json.load(stream)

        target_repository = build_repository(artifact_dir / "restored.sqlite3", settings)
        validation = target_repository.validate_workspace_bundle(bundle)
        import_summary = target_repository.import_workspace(bundle)
        restored_summary = target_repository.get_diagnostics_summary()

        expected_import_summary = {
            "status": "imported",
            "imported_projects": counts["projects"],
            "imported_analysis_runs": counts["analysis_runs"],
            "imported_export_events": counts["export_events"],
            "imported_project_revisions": counts["project_revisions"],
        }
        if import_summary != expected_import_summary:
            raise SystemExit(
                f"Workspace import summary mismatch: expected {expected_import_summary}, got {import_summary}"
            )

        restored_counts = {
            "projects": restored_summary["projects_total"] + restored_summary["archived_projects_total"],
            "analysis_runs": restored_summary["analysis_runs_total"],
            "export_events": restored_summary["export_events_total"],
            "project_revisions": restored_summary["project_revisions_total"],
        }
        if restored_counts != counts:
            raise SystemExit(f"Workspace backup verification failed: expected {counts}, got {restored_counts}")

        # Older SQLite projects can restore locally but lack required API fields.
        try:
            WorkspaceBundle.model_validate(bundle)
        except ValidationError:
            api_schema_valid = False
        else:
            api_schema_valid = True
        # A long restore can outlive a change of destination.
        check_output_path(output_path, source_db)
        try:
            candidate.replace(output_path)
        except OSError as exc:
            raise SystemExit(
                f"Workspace backup verification failed: cannot replace {output_path}: {exc.strerror}. "
                "Close any program using the file and check write permissions."
            ) from None
    except RecursionError:
        # The indented writer can reach its recursion limit on JSON that the
        # decoder and compact checksum serializer both accepted.
        raise SystemExit(
            "Workspace backup verification failed: a saved project or its history exceeds the JSON limit for nesting. "
            "Keep the source database and inspect a copy."
        ) from None
    except ApiError as exc:
        raise SystemExit(
            f"Workspace backup verification failed: {exc.detail}. Keep the source database and inspect a copy."
        ) from None
    finally:
        candidate.unlink(missing_ok=True)

    if not api_schema_valid:
        print(
            "Warning: SQLite restore succeeded, but the backup does not match the current API schema. "
            "The app and API cannot import this file. Keep the source database.",
            file=sys.stderr,
        )
    print(
        "Workspace backup verification passed:",
        json.dumps(
            {
                "artifacts": str(artifact_dir),
                "source_db": str(source_db),
                "counts": counts,
                "checksum_sha256": checksum,
                "signature_hmac_sha256": signature or None,
                "signature_verified": validation["signature_verified"],
                "api_schema_valid": api_schema_valid,
            },
            ensure_ascii=True,
            sort_keys=True,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
