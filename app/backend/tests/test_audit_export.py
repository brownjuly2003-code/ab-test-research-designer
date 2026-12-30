import csv
import json
import tempfile
from contextlib import closing, contextmanager
from io import StringIO

from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.app.repository._utils import JsonParam


@contextmanager
def _audit_app(database_url, monkeypatch):
    monkeypatch.setenv("AB_DATABASE_URL", database_url)
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    get_settings.cache_clear()
    try:
        yield create_app()
    finally:
        get_settings.cache_clear()


def check_complete_audit_export(database_url, monkeypatch):
    filters = {"project_id": "checkout", "key_id": "operator", "action": "project.update"}
    name = 'Касса, "мобильная"\nверсия'
    diff = {"traffic": [10, 20], "name": ["Checkout", name]}
    # The newest event has the lowest ID. The other timestamps tie across page boundaries.
    with closing(ProjectRepository(database_url)) as repo, repo._transaction() as connection:
        for index in range(1001):
            connection.execute(
                """
                INSERT INTO audit_log (ts, project_id, key_id, action, request_id, project_name, payload_diff)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "2026-12-23T12:00:00Z" if index == 0 else "2026-12-22T12:00:00Z",
                    "checkout", "operator", "project.update", f"req-{index}", name, JsonParam(diff),
                ),
            )
        for field in filters:
            other = {**filters, field: "other"}
            connection.execute(
                "INSERT INTO audit_log (ts, project_id, key_id, action) VALUES (?, ?, ?, ?)",
                ("2026-12-24T12:00:00Z", other["project_id"], other["key_id"], other["action"]),
            )

    with _audit_app(database_url, monkeypatch) as app, TestClient(app) as client:
        page = client.get("/api/v1/audit", params=filters)
        export = client.get("/api/v1/audit/export", params=filters)
        empty = client.get("/api/v1/audit/export", params={"project_id": "absent"})

    assert page.status_code == 200
    assert page.json()["total"] == 1001
    assert len(page.json()["entries"]) == 500
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert export.headers["content-disposition"] == 'attachment; filename="audit-log.csv"'
    header = "ts,action,project_id,project_name,actor,key_id,request_id,payload_diff,ip_address\n"
    assert empty.status_code == 200
    assert empty.text == header
    assert export.text.startswith(header)
    rows = list(csv.DictReader(StringIO(export.text, newline="")))
    assert len(rows) == 1001
    assert [row["request_id"] for row in rows] == ["req-0", *(f"req-{i}" for i in range(1000, 0, -1))]
    assert all(all(row[key] == value for key, value in filters.items()) for row in rows)
    assert rows[-1]["project_name"] == name
    assert json.loads(rows[-1]["payload_diff"]) == diff

    # Commit an older event on a second connection after the first row has been read.
    # It sorts last and belongs only to the next export.
    with closing(ProjectRepository(database_url)) as repo:
        class InterleavedExport(StringIO):
            def write(self, text):
                if "req-0" in text:
                    repo.log_audit_entry(
                        **filters, actor="late", request_id="late", ip_address=None, ts="2026-12-01T12:00:00Z"
                    )
                return super().write(text)

        output = InterleavedExport()
        repo.write_audit_entries_csv(output, **filters)
        assert output.getvalue() == export.text
        updated = list(csv.DictReader(StringIO(repo.export_audit_entries_csv(**filters))))
        assert len(updated) == 1002
        assert updated[-1]["request_id"] == "late"


def test_sqlite_audit_csv_includes_all_matching_events(tmp_path, monkeypatch):
    check_complete_audit_export(str(tmp_path / "audit.sqlite3"), monkeypatch)


def test_large_audit_csv_is_sent_in_chunks_without_changing_the_bytes(tmp_path, monkeypatch):
    database = str(tmp_path / "large.sqlite3")
    with closing(ProjectRepository(database)) as repo:
        with repo._transaction() as connection:
            connection.executemany(
                "INSERT INTO audit_log (ts, action, request_id, payload_diff) VALUES (?, ?, ?, ?)",
                [
                    ("2026-12-23T12:00:00Z", "project.update", f"запрос-{i}", JsonParam({"note": ["", "x" * 4096]}))
                    for i in range(300)
                ],
            )
        expected = repo.export_audit_entries_csv().encode("utf-8")

    sizes = []
    with _audit_app(database, monkeypatch) as app:
        # TestClient joins ASGI chunks before returning the response.
        async def track_chunks(scope, receive, send):
            async def record(message):
                if message["type"] == "http.response.body" and message.get("body"):
                    sizes.append(len(message["body"]))
                await send(message)

            await app(scope, receive, record)

        with TestClient(track_chunks) as client:
            response = client.get("/api/v1/audit/export")
    assert response.status_code == 200
    assert response.content == expected
    assert int(response.headers["content-length"]) == len(expected) > 1024 * 1024
    assert len(sizes) > 1
    assert max(sizes) <= 64 * 1024


def test_audit_csv_spool_failure_does_not_send_a_partial_download(tmp_path, monkeypatch):
    database = str(tmp_path / "spill.sqlite3")
    with closing(ProjectRepository(database)) as repo:
        repo.log_audit_entry(
            action="project.update",
            actor="operator",
            request_id="large-event",
            ip_address=None,
            payload_diff={"note": ["", "x" * (1024 * 1024)]},
        )

    with _audit_app(database, monkeypatch) as app, TestClient(app, raise_server_exceptions=False) as client:
        with monkeypatch.context() as patch:
            patch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
            failed = client.get("/api/v1/audit/export")
        retry = client.get("/api/v1/audit/export")

    assert failed.status_code == 500
    assert failed.headers["content-type"].startswith("application/json")
    assert "content-disposition" not in failed.headers
    assert retry.status_code == 200
    assert len(retry.content) > 1024 * 1024
    assert b"large-event" in retry.content
