import hmac
import json
import sqlite3
import sys
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.errors import ApiError
from app.backend.app.repository import ProjectRepository
from app.backend.app.repository import _projects as projects_module
from app.backend.app.schemas.api import WorkspaceBundle


@pytest.mark.parametrize("updated_at", ["2026-03-07T10:00:00+00:00", "2026-03-07T11:00:00+00:00"])
def test_repository_migrates_legacy_projects_table(tmp_path: Path, updated_at: str) -> None:
    db_path = tmp_path / "legacy-projects.sqlite3"
    created_at = "2026-03-07T10:00:00+00:00"

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO projects (id, project_name, payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "legacy-project",
                "Legacy checkout",
                '{"project":{"project_name":"Legacy checkout"}}',
                created_at,
                updated_at,
            ),
        )

    repository = ProjectRepository(str(db_path))
    project = repository.get_project("legacy-project")
    history = repository.get_project_history("legacy-project")

    assert project is not None
    assert project["payload_schema_version"] == 1
    assert project["revision_count"] == 1
    assert project["last_revision_at"] == updated_at
    revisions = repository.get_project_revisions("legacy-project")["revisions"]
    assert revisions[0]["source"] == ("create" if updated_at == created_at else "update")
    assert repository.get_project_design_at("legacy-project", updated_at) == project["payload"]
    if updated_at != created_at:
        assert repository.get_project_design_at("legacy-project", "2026-03-07T10:30:00+00:00") is None
    assert project["last_analysis_at"] is None
    assert project["last_exported_at"] is None
    assert project["has_analysis_snapshot"] is False
    assert history is not None
    assert history["analysis_runs"] == []
    assert history["export_events"] == []


def test_repository_backfills_legacy_analysis_snapshot_into_history() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                last_analysis_json TEXT,
                last_analysis_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO projects (
                id,
                project_name,
                payload_json,
                last_analysis_json,
                last_analysis_at,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-project",
                "Legacy checkout",
                '{"project":{"project_name":"Legacy checkout"}}',
                '{"calculations":{"calculation_summary":{"metric_type":"binary"},"results":{"sample_size_per_variant":100,"total_sample_size":200,"estimated_duration_days":10},"warnings":[]},"report":{"executive_summary":"summary","calculations":{"sample_size_per_variant":100,"total_sample_size":200,"estimated_duration_days":10,"assumptions":[]},"experiment_design":{"variants":[{"name":"A","description":"current"}],"randomization_unit":"user","traffic_split":[50,50],"target_audience":"new users","inclusion_criteria":"new users","exclusion_criteria":"staff","recommended_duration_days":10,"stopping_conditions":["planned duration reached"]},"metrics_plan":{"primary":["purchase_conversion"],"secondary":[],"guardrail":[],"diagnostic":[]},"risks":{"statistical":[],"product":[],"technical":[],"operational":[]},"recommendations":{"before_launch":[],"during_test":[],"after_test":[]},"open_questions":[]},"advice":{"available":false,"provider":"local_orchestrator","model":"offline","advice":null,"raw_text":null,"error":"offline","error_code":"request_error"}}',
                "2026-03-07T10:30:00+00:00",
                "2026-03-07T10:00:00+00:00",
                "2026-03-07T10:00:00+00:00",
            ),
        )

    repository = ProjectRepository(str(db_path))
    project = repository.get_project("legacy-project")
    history = repository.get_project_history("legacy-project")

    assert project is not None
    assert project["last_analysis_run_id"] is not None
    assert project["has_analysis_snapshot"] is True
    assert history is not None
    assert len(history["analysis_runs"]) == 1
    assert history["analysis_runs"][0]["summary"]["metric_type"] == "binary"
    assert history["analysis_runs"][0]["summary"]["sample_size_per_variant"] == 100


def test_legacy_analysis_backfill_preserves_default_run_across_restart(tmp_path: Path) -> None:
    database = str(tmp_path / "legacy.sqlite3")
    repository = ProjectRepository(database)
    project_id = repository.create_project({"project": {"project_name": "Legacy analysis"}})["id"]
    timestamp = "2026-03-07T10:00:00+00:00"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executemany(
            "INSERT INTO analysis_runs (id, project_id, analysis_json, created_at) VALUES (?, ?, ?, ?)",
            [(run_id, project_id, "{}", timestamp) for run_id in ("run-a", "run-z")],
        )
        connection.execute(
            "UPDATE projects SET last_analysis_json = '{}', last_analysis_at = ? WHERE id = ?",
            (timestamp, project_id),
        )
    assert repository.get_latest_analysis_run(project_id)["id"] == "run-z"
    reopened = ProjectRepository(database)
    assert reopened.get_project(project_id)["last_analysis_run_id"] == "run-z"
    assert reopened.get_latest_analysis_run(project_id)["id"] == "run-z"


def test_repository_migrates_api_keys_table_and_audit_key_id_column() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                action TEXT NOT NULL,
                project_id TEXT,
                project_name TEXT,
                actor TEXT,
                request_id TEXT,
                payload_diff TEXT,
                ip_address TEXT
            )
            """
        )

    ProjectRepository(str(db_path))

    with closing(sqlite3.connect(db_path)) as connection, connection:
        api_key_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(api_keys)").fetchall()
        }
        audit_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(audit_log)").fetchall()
        }

    assert api_key_columns == {
        "id",
        "name",
        "key_hash",
        "scope",
        "role",
        "created_at",
        "last_used_at",
        "revoked_at",
        "rate_limit_requests",
        "rate_limit_window_seconds",
    }
    assert "key_id" in audit_columns


def test_repository_migrates_webhook_tables() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                action TEXT NOT NULL,
                project_id TEXT,
                project_name TEXT,
                actor TEXT,
                request_id TEXT,
                payload_diff TEXT,
                ip_address TEXT
            )
            """
        )
        connection.execute("PRAGMA user_version = 6")

    repository = ProjectRepository(str(db_path))

    with closing(sqlite3.connect(db_path)) as connection, connection:
        webhook_subscription_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(webhook_subscriptions)").fetchall()
        }
        webhook_delivery_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(webhook_deliveries)").fetchall()
        }
        schema_version = connection.execute("PRAGMA user_version").fetchone()[0]

    assert schema_version == repository.schema_version
    assert webhook_subscription_columns == {
        "id",
        "name",
        "target_url",
        "secret",
        "format",
        "event_filter",
        "scope",
        "api_key_id",
        "created_at",
        "updated_at",
        "last_delivered_at",
        "last_error_at",
        "enabled",
    }
    assert webhook_delivery_columns == {
        "id",
        "subscription_id",
        "event_id",
        "status",
        "attempt_count",
        "last_attempt_at",
        "delivered_at",
        "response_code",
        "response_body",
        "error_message",
        "next_attempt_at",
        "lease_expires_at",
    }


def test_repository_normalizes_legacy_guardrail_metric_strings_for_workspace_export() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    legacy_payload = {
        "project": {
            "project_name": "Legacy workspace",
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "Legacy export coverage.",
        },
        "hypothesis": {
            "change_description": "Shorten checkout",
            "target_audience": "new users",
            "business_problem": "checkout abandonment",
            "hypothesis_statement": "If checkout is shorter, conversion will improve.",
            "what_to_validate": "conversion impact",
            "desired_result": "measurable uplift",
        },
        "setup": {
            "experiment_type": "ab",
            "randomization_unit": "user",
            "traffic_split": [50, 50],
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "variants_count": 2,
            "inclusion_criteria": "new users only",
            "exclusion_criteria": "internal staff",
        },
        "metrics": {
            "primary_metric_name": "purchase_conversion",
            "metric_type": "binary",
            "baseline_value": 0.042,
            "expected_uplift_pct": 8,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "secondary_metrics": ["add_to_cart_rate"],
            "guardrail_metrics": ["payment_error_rate"],
        },
        "constraints": {
            "seasonality_present": False,
            "active_campaigns_present": False,
            "returning_users_present": True,
            "interference_risk": "low",
            "technical_constraints": "none",
            "legal_or_ethics_constraints": "none",
            "known_risks": "none",
            "deadline_pressure": "low",
            "long_test_possible": True,
        },
        "additional_context": {
            "llm_context": "",
        },
    }

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_schema_version INTEGER NOT NULL DEFAULT 1,
                archived_at TEXT,
                last_analysis_json TEXT,
                last_analysis_at TEXT,
                last_analysis_run_id TEXT,
                last_exported_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE project_revisions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO projects (
                id,
                project_name,
                payload_json,
                payload_schema_version,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-project",
                "Legacy workspace",
                json.dumps(legacy_payload),
                1,
                "2026-04-21T05:00:00+00:00",
                "2026-04-21T05:00:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO project_revisions (id, project_id, payload_json, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "legacy-revision",
                "legacy-project",
                json.dumps(legacy_payload),
                "create",
                "2026-04-21T05:00:00+00:00",
            ),
        )

    repository = ProjectRepository(str(db_path))
    bundle = WorkspaceBundle.model_validate(repository.export_workspace()).model_dump()

    expected_guardrails = [
        {
            "name": "Payment error rate",
            "metric_type": "binary",
            "baseline_rate": 2.4,
            "baseline_mean": None,
            "std_dev": None,
            # F4 added a harm direction and a non-inferiority margin to the guardrail schema; a
            # legacy guardrail that predates them normalizes to their back-compatible defaults.
            "direction": "increase_is_bad",
            "non_inferiority_margin_pct": None,
        }
    ]
    assert bundle["projects"][0]["payload"]["metrics"]["guardrail_metrics"] == expected_guardrails
    assert bundle["project_revisions"][0]["payload"]["metrics"]["guardrail_metrics"] == expected_guardrails


@pytest.mark.parametrize("operation", ["create", "update"])
def test_project_save_returns_its_own_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    path = str(tmp_path / "project-saves.sqlite3")
    repository = ProjectRepository(path)
    other_client = ProjectRepository(path)
    first_payload = {"project": {"project_name": "First save"}}
    second_payload = {"project": {"project_name": "Second save"}}
    if operation == "update":
        original = repository.create_project({"project": {"project_name": "Original"}})
    transaction = repository._backend._transaction

    @contextmanager
    def save_again_after_commit() -> Iterator[sqlite3.Connection]:
        with transaction() as connection:
            yield connection
        scoped.setattr(repository._backend, "_transaction", transaction)
        persisted, = other_client.list_projects()
        other_client.update_project(persisted["id"], second_payload)

    with monkeypatch.context() as scoped:
        scoped.setattr(repository._backend, "_transaction", save_again_after_commit)
        if operation == "create":
            response = repository.create_project(first_payload)
        else:
            response = repository.update_project(original["id"], first_payload)

    assert response["payload"] == first_payload
    assert response["revision_count"] == (1 if operation == "create" else 2)
    current = other_client.get_project(response["id"])
    assert current["payload"] == second_payload
    assert current["revision_count"] == response["revision_count"] + 1


def test_record_analysis_returns_the_run_from_its_own_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repository = ProjectRepository(str(tmp_path / "two-runs.sqlite3"))
    project = repository.create_project({"project": {"project_name": "Two runs"}})
    project_id = project["id"]
    backend = repository._backend
    transaction = backend._transaction
    second_record: dict[str, object] | None = None

    @contextmanager
    def write_second_run_after_commit() -> Iterator[sqlite3.Connection]:
        nonlocal second_record
        with transaction() as connection:
            yield connection
        # Another client commits a new run between the first commit and its response.
        monkeypatch.setattr(backend, "_transaction", transaction)
        second_record = repository.record_analysis(project_id, {"report": {"executive_summary": "Second"}})

    monkeypatch.setattr(backend, "_transaction", write_second_run_after_commit)
    first_record = repository.record_analysis(project_id, {"report": {"executive_summary": "First"}})

    history = repository.get_project_history(project_id)
    summaries = {run["id"]: run["analysis"]["report"]["executive_summary"] for run in history["analysis_runs"]}
    assert summaries[first_record["last_analysis_run_id"]] == "First"
    assert second_record is not None
    assert summaries[second_record["last_analysis_run_id"]] == "Second"


@pytest.mark.parametrize("operation", ["analysis", "export"])
def test_archiving_before_a_history_write_leaves_no_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    path = str(tmp_path / "archive-before-write.sqlite3")
    repository = ProjectRepository(path)
    other_client = ProjectRepository(path)
    project_id = repository.create_project({"project": {"project_name": "Archived design"}})["id"]
    transaction = repository._backend._transaction

    @contextmanager
    def archive_before_first_write() -> Iterator[SimpleNamespace]:
        connection: sqlite3.Connection
        with transaction() as connection:
            def execute(sql: str, *args: tuple[str, ...]) -> sqlite3.Cursor:
                if sql.lstrip().startswith(("INSERT", "UPDATE")) and not archived:
                    archived.append(other_client.archive_project(project_id))
                return connection.execute(sql, *args)

            yield SimpleNamespace(execute=execute)

    archived: list[dict[str, object]] = []
    with monkeypatch.context() as scoped:
        scoped.setattr(repository._backend, "_transaction", archive_before_first_write)
        with pytest.raises(ApiError) as failure:
            if operation == "analysis":
                repository.record_analysis(project_id, {"report": {"executive_summary": "Late"}})
            else:
                repository.record_export(project_id, "markdown")

    assert archived[0]["archived"]
    assert failure.value.error_code == "project_archived"
    repository.restore_project(project_id)
    history = repository.get_project_history(project_id)
    assert history["analysis_total"] == history["export_total"] == 0


def test_repository_records_analysis_and_export_history() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    project = repository.create_project(
        {
            "project": {"project_name": "Checkout redesign"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )

    recorded_analysis = repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 100,
                    "total_sample_size": 200,
                    "estimated_duration_days": 10,
                },
                "warnings": [{"code": "LONG_DURATION"}],
            },
            "report": {"executive_summary": "Summary"},
            "advice": {"available": False},
        },
    )
    recorded_export = repository.record_export(project["id"], "markdown")
    history = repository.get_project_history(project["id"])

    assert recorded_analysis is not None
    assert recorded_analysis["has_analysis_snapshot"] is True
    assert recorded_analysis["last_analysis_at"] is not None
    assert recorded_analysis["last_analysis_run_id"] is not None
    with closing(sqlite3.connect(db_path)) as connection, connection:
        row = connection.execute(
            "SELECT last_analysis_json, last_analysis_run_id FROM projects WHERE id = ?",
            (project["id"],),
        ).fetchone()
    assert row is not None
    assert row[0] is None
    assert row[1] == recorded_analysis["last_analysis_run_id"]

    assert recorded_export is not None
    assert recorded_export["last_exported_at"] is not None
    assert history is not None
    assert history["analysis_total"] == 1
    assert history["analysis_limit"] == 20
    assert history["analysis_offset"] == 0
    assert history["export_total"] == 1
    assert history["export_limit"] == 20
    assert history["export_offset"] == 0
    assert len(history["analysis_runs"]) == 1
    assert len(history["export_events"]) == 1
    assert history["analysis_runs"][0]["summary"]["warnings_count"] == 1
    assert history["export_events"][0]["format"] == "markdown"
    assert history["export_events"][0]["analysis_run_id"] is None


def test_export_timestamp_follows_history_when_writes_commit_out_of_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(tmp_path / "out-of-order-exports.sqlite3")
    repository = ProjectRepository(path)
    other_client = ProjectRepository(path)
    project_id = repository.create_project({"project": {"project_name": "Checkout redesign"}})["id"]
    run_id = repository.record_analysis(project_id, {})["last_analysis_run_id"]
    earlier = datetime(2026, 1, 1, 12, 0, 0, 100, tzinfo=UTC)
    later = earlier.replace(microsecond=200)
    times = iter([earlier, later])
    transaction = repository._backend._transaction

    @contextmanager
    def commit_later_export_first() -> Iterator[sqlite3.Connection]:
        other_client.record_export(project_id, "pdf", run_id)
        with transaction() as connection:
            yield connection

    with monkeypatch.context() as scoped:
        scoped.setattr(projects_module, "datetime", SimpleNamespace(now=lambda _: next(times)))
        scoped.setattr(repository._backend, "_transaction", commit_later_export_first)
        recorded = repository.record_export(project_id, "markdown")

    history = repository.get_project_history(project_id)["export_events"]
    assert [(row["format"], row["created_at"], row["analysis_run_id"]) for row in history] == [
        ("pdf", later.isoformat(), run_id),
        ("markdown", earlier.isoformat(), None),
    ]
    assert recorded["last_exported_at"] == history[0]["created_at"]
    assert repository.get_project(project_id)["last_exported_at"] == history[0]["created_at"]


def test_export_timestamp_follows_newer_restored_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repository = ProjectRepository(str(tmp_path / "restored-exports.sqlite3"))
    earlier = datetime(2026, 1, 1, 12, tzinfo=UTC)
    later = earlier.replace(day=3).isoformat()
    repository.import_workspace({
        "schema_version": 1,
        "projects": [{
            "id": "source", "project_name": "Restored checkout", "created_at": earlier.isoformat(),
            "updated_at": earlier.isoformat(), "last_exported_at": earlier.isoformat(),
            "payload": {"project": {"project_name": "Restored checkout"}},
        }],
        "export_events": [{"id": "restored-export", "project_id": "source", "format": "pdf", "created_at": later}],
    })
    project_id = repository.list_projects()[0]["id"]
    current = earlier.replace(day=2)
    monkeypatch.setattr(projects_module, "datetime", SimpleNamespace(now=lambda _: current))
    recorded = repository.record_export(project_id, "markdown")

    history = repository.get_project_history(project_id)["export_events"]
    assert [(row["format"], row["created_at"]) for row in history] == [
        ("pdf", later), ("markdown", current.isoformat()),
    ]
    assert recorded["last_exported_at"] == history[0]["created_at"]
    assert repository.get_project(project_id)["last_exported_at"] == history[0]["created_at"]


def test_repository_records_project_revisions_for_create_update_and_history() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    project = repository.create_project(
        {
            "project": {"project_name": "Checkout redesign"},
            "hypothesis": {"change_description": "Simplify flow"},
            "setup": {"variants_count": 2},
            "metrics": {"metric_type": "binary"},
            "constraints": {},
            "additional_context": {},
        }
    )

    updated_project = repository.update_project(
        project["id"],
        {
            "project": {"project_name": "Checkout redesign v2"},
            "hypothesis": {"change_description": "Simplify flow further"},
            "setup": {"variants_count": 2},
            "metrics": {"metric_type": "binary"},
            "constraints": {},
            "additional_context": {},
        },
    )
    revisions = repository.get_project_revisions(project["id"], limit=10, offset=0)

    assert updated_project is not None
    assert updated_project["revision_count"] == 2
    assert updated_project["last_revision_at"] is not None
    assert revisions is not None
    assert revisions["project_id"] == project["id"]
    assert revisions["total"] == 2
    assert revisions["limit"] == 10
    assert revisions["offset"] == 0
    assert revisions["revisions"][0]["source"] == "update"
    assert revisions["revisions"][0]["payload"]["project"]["project_name"] == "Checkout redesign v2"
    assert revisions["revisions"][1]["source"] == "create"
    assert revisions["revisions"][1]["payload"]["project"]["project_name"] == "Checkout redesign"


@pytest.mark.parametrize("error_code", [sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_BUSY], ids=["invalid", "locked"])
def test_repository_releases_database_after_failed_setup(tmp_path: Path, error_code: int) -> None:
    db_path = tmp_path / "projects.sqlite3"
    with ExitStack() as stack:
        if error_code == sqlite3.SQLITE_BUSY:
            writer = stack.enter_context(closing(sqlite3.connect(db_path)))
            writer.execute("CREATE TABLE existing (id INTEGER PRIMARY KEY)")
            writer.execute("BEGIN EXCLUSIVE")
        else:
            db_path.write_bytes(b"This file is not a SQLite database.")
        original = db_path.read_bytes()
        with pytest.raises(sqlite3.DatabaseError) as failure:
            ProjectRepository(str(db_path), busy_timeout_ms=10)

    # On Windows an open connection prevents recovery while the traceback is still alive.
    preserved = db_path.rename(tmp_path / "preserved.sqlite3")
    assert preserved.read_bytes() == original
    assert failure.value.sqlite_errorcode == error_code


def test_repository_reports_sqlite_runtime_and_schema_metadata() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(
        str(db_path),
        busy_timeout_ms=7000,
        journal_mode="WAL",
        synchronous="NORMAL",
    )

    diagnostics = repository.get_diagnostics_summary()

    assert diagnostics["schema_version"] == repository.schema_version
    assert diagnostics["sqlite_user_version"] == repository.schema_version
    assert diagnostics["busy_timeout_ms"] == 7000
    assert diagnostics["journal_mode"] == "WAL"
    assert diagnostics["synchronous"] == "NORMAL"
    assert diagnostics["db_parent_path"] == str(db_path.parent)
    assert diagnostics["db_size_bytes"] >= 0
    assert diagnostics["disk_free_bytes"] > 0
    assert diagnostics["write_probe_ok"] is True
    assert diagnostics["write_probe_detail"] == "BEGIN IMMEDIATE succeeded"
    assert diagnostics["archived_projects_total"] == 0
    assert diagnostics["workspace_bundle_schema_version"] == repository.workspace_schema_version
    assert diagnostics["workspace_signature_enabled"] is False


def test_repository_returns_latest_and_specific_analysis_runs_and_clamps_history_limits() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    project = repository.create_project(
        {
            "project": {"project_name": "Checkout redesign"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )

    repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 100,
                    "total_sample_size": 200,
                    "estimated_duration_days": 10,
                },
                "warnings": [],
            },
            "report": {"executive_summary": "First summary"},
            "advice": {"available": False},
        },
    )
    second_record = repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 120,
                    "total_sample_size": 240,
                    "estimated_duration_days": 12,
                },
                "warnings": [{"code": "LOW_TRAFFIC"}],
            },
            "report": {"executive_summary": "Second summary"},
            "advice": {"available": True},
        },
    )
    third_record = repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 140,
                    "total_sample_size": 280,
                    "estimated_duration_days": 14,
                },
                "warnings": [{"code": "LONG_DURATION"}],
            },
            "report": {"executive_summary": "Third summary"},
            "advice": {"available": True},
        },
    )

    latest_run = repository.get_latest_analysis_run(project["id"])
    specific_run = repository.get_analysis_run(project["id"], second_record["last_analysis_run_id"])
    history = repository.get_project_history(
        project["id"],
        analysis_limit=1,
        analysis_offset=1,
        export_limit=0,
        export_offset=-5,
    )

    assert second_record is not None
    assert third_record is not None
    assert latest_run is not None
    assert latest_run["id"] == third_record["last_analysis_run_id"]
    assert latest_run["analysis"]["report"]["executive_summary"] == "Third summary"
    assert specific_run is not None
    assert specific_run["id"] == second_record["last_analysis_run_id"]
    assert specific_run["analysis"]["report"]["executive_summary"] == "Second summary"
    assert history is not None
    assert history["analysis_total"] == 3
    assert history["analysis_limit"] == 1
    assert history["analysis_offset"] == 1
    assert history["export_total"] == 0
    assert history["export_limit"] == 1
    assert history["export_offset"] == 0
    assert len(history["analysis_runs"]) == 1
    assert history["analysis_runs"][0]["analysis"]["report"]["executive_summary"] == "Second summary"


def test_repository_can_export_and_import_workspace_bundle() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(str(source_db_path))
    project = source_repository.create_project(
        {
            "project": {"project_name": "Checkout redesign"},
            "hypothesis": {"change_description": "Simplify flow"},
            "setup": {"variants_count": 2},
            "metrics": {"metric_type": "binary"},
            "constraints": {},
            "additional_context": {},
        }
    )
    analyzed_project = source_repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 100,
                    "total_sample_size": 200,
                    "estimated_duration_days": 10,
                },
                "warnings": [{"code": "LONG_DURATION"}],
            },
            "report": {"executive_summary": "Summary"},
            "advice": {"available": False},
        },
    )
    assert analyzed_project is not None
    exported_project = source_repository.record_export(
        project["id"],
        "markdown",
        analyzed_project["last_analysis_run_id"],
    )
    assert exported_project is not None

    bundle = source_repository.export_workspace()

    assert bundle["schema_version"] == 3
    assert len(bundle["projects"]) == 1
    assert len(bundle["analysis_runs"]) == 1
    assert len(bundle["export_events"]) == 1
    assert len(bundle["project_revisions"]) == 1
    assert bundle["integrity"]["counts"] == {
        "projects": 1,
        "analysis_runs": 1,
        "export_events": 1,
        "project_revisions": 1,
    }
    assert len(bundle["integrity"]["checksum_sha256"]) == 64
    assert bundle["integrity"].get("signature_hmac_sha256") is None

    target_repository = ProjectRepository(str(target_db_path))
    import_summary = target_repository.import_workspace(bundle)
    imported_projects = target_repository.list_projects()

    assert import_summary == {
        "status": "imported",
        "imported_projects": 1,
        "imported_analysis_runs": 1,
        "imported_export_events": 1,
        "imported_project_revisions": 1,
    }
    assert len(imported_projects) == 1
    assert imported_projects[0]["project_name"] == "Checkout redesign"
    assert imported_projects[0]["id"] != project["id"]
    assert imported_projects[0]["revision_count"] == 1

    imported_project = target_repository.get_project(imported_projects[0]["id"])
    assert imported_project is not None
    assert imported_project["payload"]["project"]["project_name"] == "Checkout redesign"
    assert imported_project["last_analysis_run_id"] is not None

    history = target_repository.get_project_history(imported_project["id"])
    assert history is not None
    assert history["analysis_total"] == 1
    assert history["export_total"] == 1
    assert history["export_events"][0]["analysis_run_id"] == imported_project["last_analysis_run_id"]

    revisions = target_repository.get_project_revisions(imported_project["id"])
    assert revisions is not None
    assert revisions["total"] == 1
    assert revisions["revisions"][0]["source"] == "create"


def test_repository_rejects_workspace_bundle_with_invalid_checksum() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(str(source_db_path))
    source_repository.create_project(
        {
            "project": {"project_name": "Checksum source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()
    bundle["projects"][0]["project_name"] = "Tampered source"

    target_repository = ProjectRepository(str(target_db_path))

    with pytest.raises(ApiError, match="Workspace bundle checksum mismatch") as exc_info:
        target_repository.import_workspace(bundle)
    assert exc_info.value.error_code == "workspace_integrity_checksum_mismatch"


def test_repository_validates_workspace_bundle_without_importing() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(str(source_db_path))
    source_repository.create_project(
        {
            "project": {"project_name": "Validation source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()
    target_repository = ProjectRepository(str(target_db_path))

    validation = target_repository.validate_workspace_bundle(bundle)

    assert validation["status"] == "valid"
    assert validation["schema_version"] == 3
    assert validation["counts"] == {
        "projects": 1,
        "analysis_runs": 0,
        "export_events": 0,
        "project_revisions": 1,
    }
    assert len(validation["checksum_sha256"]) == 64
    assert validation["signature_verified"] is False
    assert target_repository.list_projects() == []


def test_repository_exports_and_validates_signed_workspace_bundles() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"
    signing_key = "0123456789abcdef-signed-backup"

    source_repository = ProjectRepository(
        str(source_db_path),
        workspace_signing_key=signing_key,
    )
    source_repository.create_project(
        {
            "project": {"project_name": "Signed source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()

    assert bundle["schema_version"] == 3
    assert len(bundle["integrity"]["signature_hmac_sha256"]) == 64

    target_repository = ProjectRepository(
        str(target_db_path),
        workspace_signing_key=signing_key,
    )
    validation = target_repository.validate_workspace_bundle(bundle)
    import_summary = target_repository.import_workspace(bundle)

    assert validation["signature_verified"] is True
    assert import_summary["status"] == "imported"
    assert target_repository.get_diagnostics_summary()["workspace_signature_enabled"] is True


def test_repository_rejects_unsigned_workspace_bundle_when_signing_is_required() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(str(source_db_path))
    source_repository.create_project(
        {
            "project": {"project_name": "Unsigned source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()

    target_repository = ProjectRepository(
        str(target_db_path),
        workspace_signing_key="0123456789abcdef-signed-backup",
    )

    with pytest.raises(ApiError, match="signature is required") as exc_info:
        target_repository.validate_workspace_bundle(bundle)
    assert exc_info.value.error_code == "workspace_signature_required"


def test_repository_uses_constant_time_workspace_signature_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"
    signing_key = "0123456789abcdef-signed-backup"

    source_repository = ProjectRepository(
        str(source_db_path),
        workspace_signing_key=signing_key,
    )
    source_repository.create_project(
        {
            "project": {"project_name": "Signed source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()

    compare_digest_calls: list[tuple[str, str]] = []
    original_compare_digest = hmac.compare_digest

    def tracking_compare_digest(expected: str, actual: str) -> bool:
        compare_digest_calls.append((expected, actual))
        return original_compare_digest(expected, actual)

    monkeypatch.setattr(hmac, "compare_digest", tracking_compare_digest)

    target_repository = ProjectRepository(
        str(target_db_path),
        workspace_signing_key=signing_key,
    )
    validation = target_repository.validate_workspace_bundle(bundle)

    assert validation["signature_verified"] is True
    assert compare_digest_calls == [
        (
            str(bundle["integrity"]["signature_hmac_sha256"]),
            target_repository._workspace_signature(bundle, signing_key),
        )
    ]


def test_repository_rejects_signed_workspace_bundle_when_verification_key_is_unavailable() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(
        str(source_db_path),
        workspace_signing_key="0123456789abcdef-signed-backup",
    )
    source_repository.create_project(
        {
            "project": {"project_name": "Signed source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()

    target_repository = ProjectRepository(str(target_db_path))

    with pytest.raises(ApiError, match="cannot be verified") as exc_info:
        target_repository.validate_workspace_bundle(bundle)
    assert exc_info.value.error_code == "workspace_signature_verification_unavailable"


def test_repository_rejects_workspace_bundle_with_duplicate_project_ids() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    source_db_path = temp_dir / f"{uuid.uuid4()}-source.sqlite3"
    target_db_path = temp_dir / f"{uuid.uuid4()}-target.sqlite3"

    source_repository = ProjectRepository(str(source_db_path))
    source_repository.create_project(
        {
            "project": {"project_name": "Duplicate source"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    bundle = source_repository.export_workspace()
    bundle["projects"].append(dict(bundle["projects"][0]))
    bundle["integrity"] = source_repository._build_workspace_integrity(bundle)
    target_repository = ProjectRepository(str(target_db_path))

    with pytest.raises(ApiError, match="duplicate project ids") as exc_info:
        target_repository.validate_workspace_bundle(bundle)
    assert exc_info.value.error_code == "workspace_duplicate_project_id"


def test_repository_archives_and_restores_projects_without_destroying_history() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    project = repository.create_project(
        {
            "project": {"project_name": "Archive me"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )

    archive_result = repository.archive_project(project["id"])

    assert archive_result is not None
    assert archive_result["id"] == project["id"]
    assert archive_result["archived"] is True
    assert archive_result["archived_at"] is not None
    assert repository.get_project(project["id"]) is None
    archived_project = repository.get_project(project["id"], include_archived=True)
    assert archived_project is not None
    assert archived_project["is_archived"] is True
    assert repository.list_projects() == []
    archived_projects = repository.list_projects(include_archived=True)
    assert len(archived_projects) == 1
    assert archived_projects[0]["is_archived"] is True
    diagnostics = repository.get_diagnostics_summary()
    assert diagnostics["projects_total"] == 0
    assert diagnostics["archived_projects_total"] == 1

    with pytest.raises(ApiError, match="Project is archived") as exc_info:
        repository.update_project(
            project["id"],
            {
                "project": {"project_name": "Archived update"},
                "hypothesis": {},
                "setup": {},
                "metrics": {},
                "constraints": {},
                "additional_context": {},
            },
        )
    assert exc_info.value.error_code == "project_archived"

    restored_project = repository.restore_project(project["id"])

    assert restored_project is not None
    assert restored_project["archived_at"] is None
    assert restored_project["is_archived"] is False
    assert len(repository.list_projects()) == 1


def test_repository_hard_deletes_project_and_cascades_history() -> None:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    repository = ProjectRepository(str(db_path))
    project = repository.create_project(
        {
            "project": {"project_name": "Delete me"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )

    repository.record_analysis(
        project["id"],
        {
            "calculations": {
                "calculation_summary": {"metric_type": "binary"},
                "results": {
                    "sample_size_per_variant": 100,
                    "total_sample_size": 200,
                    "estimated_duration_days": 10,
                },
                "warnings": [],
            },
            "report": {"executive_summary": "Summary"},
            "advice": {"available": False},
        },
    )
    repository.record_export(project["id"], "markdown")

    delete_result = repository.delete_project(project["id"])

    assert delete_result == {
        "id": project["id"],
        "deleted": True,
    }
    assert repository.get_project(project["id"], include_archived=True) is None
    assert repository.get_project_history(project["id"]) is None
    assert repository.get_project_revisions(project["id"]) is None


def test_repository_migrates_event_time_occurred_at() -> None:
    """A DB created before occurred_at existed gets the column added on both event tables and
    backfilled to created_at, so legacy events read occurred_at == server-receive time (P4.1)."""
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        # Legacy event tables — the pre-P4.1 shape, without occurred_at.
        connection.execute(
            """
            CREATE TABLE exposures (
                id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                variation_index INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(experiment_id, user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE conversions (
                id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                metric TEXT NOT NULL,
                value REAL NOT NULL DEFAULT 1,
                idempotency_key TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(experiment_id, idempotency_key)
            )
            """
        )
        connection.execute(
            "INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at) "
            "VALUES ('e1', 'exp-legacy', 'u1', 0, '2026-01-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO conversions (id, experiment_id, user_id, metric, value, idempotency_key, created_at) "
            "VALUES ('c1', 'exp-legacy', 'u1', 'purchase', 1, NULL, '2026-01-02T00:00:00+00:00')"
        )
        connection.execute("PRAGMA user_version = 11")

    repository = ProjectRepository(str(db_path))

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        exposure_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(exposures)").fetchall()
        }
        conversion_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(conversions)").fetchall()
        }
        exposure = connection.execute(
            "SELECT created_at, occurred_at FROM exposures WHERE id = 'e1'"
        ).fetchone()
        conversion = connection.execute(
            "SELECT created_at, occurred_at FROM conversions WHERE id = 'c1'"
        ).fetchone()
        schema_version = connection.execute("PRAGMA user_version").fetchone()[0]

    assert "occurred_at" in exposure_columns
    assert "occurred_at" in conversion_columns
    # Legacy rows are backfilled to their server-receive time.
    assert exposure["occurred_at"] == exposure["created_at"] == "2026-01-01T00:00:00+00:00"
    assert conversion["occurred_at"] == conversion["created_at"] == "2026-01-02T00:00:00+00:00"
    assert schema_version == repository.schema_version == 16
