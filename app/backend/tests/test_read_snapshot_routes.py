"""Each composite API read must describe the database at its first SELECT."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.app.services.slack_service import SlackService
from app.backend.tests.test_api_routes import _continuous_full_payload, _full_payload
from app.backend.tests.test_projects_api import _analysis_payload, _payload
from app.backend.tests.test_read_snapshots import _delivery, check_snapshot


def live_stats(repo, client, monkeypatch):
    exp = repo.create_project(_full_payload())["id"]
    repo.record_exposures(exp, [{"user_id": "a", "variation_index": 0}, {"user_id": "b", "variation_index": 1}])

    def counts():
        result = client.get(f"/api/v1/experiments/{exp}/live-stats")
        assert result.status_code == 200, result.text
        stats = result.json()
        return stats["exposures_total"], stats["population"]["treated_users"]

    initial, refreshed = check_snapshot(
        repo, monkeypatch, counts, lambda: repo.record_exclusions(exp, [{"user_id": "a"}]),
        before="SELECT DISTINCT covariate_name",
    )
    assert initial == (2, 2) and refreshed == (1, 1)


def decision(repo, client, monkeypatch):
    design = _continuous_full_payload()
    design["metrics"]["guardrail_metrics"] = [{
        "name": "errors", "metric_type": "binary", "baseline_rate": 5.0, "direction": "increase_is_bad",
    }]
    exp = repo.create_project(design)["id"]
    users = [{"user_id": f"{arm}-{i}", "variation_index": arm} for arm in (0, 1) for i in range(40)]
    repo.record_exposures(exp, users)
    # One commit makes the primary evaluable and causes a guardrail breach.
    batch = [
        {"user_id": user["user_id"], "metric": "avg_order_value", "value": 40.0 + i % 5}
        for i, user in enumerate(users)
    ] + [
        {"user_id": f"{arm}-{i}", "metric": "errors"}
        for arm, count in enumerate([2, 20]) for i in range(count)
    ]

    def verdict():
        result = client.get(f"/api/v1/experiments/{exp}/decision")
        assert result.status_code == 200, result.text
        data = result.json()
        return data["decision_status"], data["verdict"], [item["code"] for item in data["blockers"]]

    initial, refreshed = check_snapshot(
        repo, monkeypatch, verdict, lambda: repo.record_conversions(exp, batch),
        before="SELECT DISTINCT covariate_name",
    )
    assert initial == ("not_evaluable", "keep_running", [])
    assert refreshed == ("evaluable", "no_ship", ["guardrail_breach"])


def monitoring(repo, client, monkeypatch):
    exp = repo.create_project(_full_payload())["id"]

    def plan():
        result = client.get(f"/api/v1/experiments/{exp}/live-stats")
        assert result.status_code == 200, result.text
        stats = result.json()
        return stats["exposures_total"], stats["sequential"]["plan_stored"]

    initial, refreshed = check_snapshot(
        repo, monkeypatch, plan,
        lambda: repo.record_exposures(exp, [{"user_id": "first", "variation_index": 0}]),
        before="SELECT plan_json FROM monitoring_plans",
    )
    assert initial == (0, False) and refreshed == (1, True)


def _saved_project(repo, name):
    project = repo.create_project(_payload(name))
    repo.record_analysis(project["id"], _analysis_payload(
        total_sample_size=200, estimated_duration_days=10, executive_summary=name, warning_codes=[],
    ))
    return project["id"]


def _comparison(repo, client, monkeypatch, method, path):
    base = _saved_project(repo, "Original")
    other = _saved_project(repo, "Candidate")

    def read():
        if method == "GET":
            response = client.get(path, params={"base_id": base, "candidate_id": other})
        else:
            payload = {"project_ids": [base, other]}
            if path.endswith("/comparison"):
                payload["format"] = "markdown"
            response = client.post(path, json=payload)
        return response.status_code, response.json()

    initial, refreshed = check_snapshot(
        repo, monkeypatch, read, lambda: repo.delete_project(base),
        before="SELECT run.id, run.project_id",
    )
    assert initial[0] == 200 and refreshed[0] == 404


def compare_pair(repo, client, monkeypatch):
    _comparison(repo, client, monkeypatch, "GET", "/api/v1/projects/compare")


def compare_many(repo, client, monkeypatch):
    _comparison(repo, client, monkeypatch, "POST", "/api/v1/projects/compare")


def export_comparison(repo, client, monkeypatch):
    _comparison(repo, client, monkeypatch, "POST", "/api/v1/export/comparison")


def csv_report(repo, client, monkeypatch):
    project_id = _saved_project(repo, "Original")
    repo.update_project(project_id, _payload("Edited after analysis"))

    def read():
        result = client.get(f"/api/v1/projects/{project_id}/report/csv")
        return result.status_code, result.headers.get("content-disposition")

    initial, refreshed = check_snapshot(
        repo, monkeypatch, read, lambda: repo.delete_project(project_id),
        before="SELECT payload_json, created_at FROM project_revisions",
    )
    assert initial[0] == 200 and "original-report.csv" in initial[1]
    assert refreshed[0] == 404


def pdf_report(repo, client, monkeypatch):
    project_id = _saved_project(repo, "Original")

    def read():
        result = client.get(f"/api/v1/projects/{project_id}/report/pdf")
        if result.status_code == 404:
            return None
        assert result.status_code == 200, result.text
        pdf = PdfReader(BytesIO(result.content))
        return any("No saved revisions" in page.extract_text() for page in pdf.pages)

    initial, refreshed = check_snapshot(
        repo, monkeypatch, read, lambda: repo.delete_project(project_id),
        before="SELECT 1 FROM projects WHERE id = ?",
    )
    assert initial is False and refreshed is None


def slack_status(repo, client, monkeypatch):
    project_id = _saved_project(repo, "Original")
    service = SlackService(repo)
    initial, refreshed = check_snapshot(
        repo, monkeypatch, lambda: service.build_status_response(project_id), lambda: repo.delete_project(project_id),
        before="SELECT run.id, run.project_id",
    )
    assert "blocks" in initial and "blocks" not in refreshed


def assignment(repo, client, monkeypatch):
    exp = repo.create_project(_full_payload())["id"]
    repo.record_exposures(exp, [{"user_id": "sticky", "variation_index": 1}])

    def read():
        response = client.post(f"/api/v1/experiments/{exp}/assign", json={"user_id": "sticky"})
        return response.status_code, response.json().get("sticky")

    initial, refreshed = check_snapshot(
        repo, monkeypatch, read, lambda: repo.delete_project(exp),
        before="SELECT variation_index, created_at FROM exposures",
    )
    assert initial == (200, True) and refreshed == (404, None)


def webhook_history(repo, client, monkeypatch):
    delivery = _delivery(repo)
    repo.create_webhook_delivery(**delivery, enqueue=False)
    subscription_id = delivery["subscription_id"]

    def read():
        response = client.get(
            f"/api/v1/webhooks/{subscription_id}/deliveries",
            headers={"Authorization": "Bearer snapshot-test-admin"},
        )
        return response.status_code, response.json().get("total")

    initial, refreshed = check_snapshot(
        repo, monkeypatch, read, lambda: repo.delete_webhook_subscription(subscription_id),
        before="SELECT COUNT(*) FROM webhook_deliveries WHERE subscription_id",
    )
    assert initial == (200, 1) and refreshed == (404, None)


def diagnostics(repo, client, monkeypatch):
    key_ids = []

    def read():
        response = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer snapshot-test-reader"})
        assert response.status_code == 200, response.text
        auth = response.json()["auth"]
        return auth["api_keys_enabled"], auth["write_enabled"]

    def issue_key():
        key_ids.append(repo.create_api_key(name="Snapshot", scope="write")["id"])

    try:
        initial, refreshed = check_snapshot(
            repo, monkeypatch, read, issue_key, before="WHERE revoked_at IS NULL AND scope IN",
        )
        assert initial == (False, False) and refreshed == (True, True)
    finally:
        for key_id in key_ids:
            repo.revoke_api_key(key_id)
            repo.delete_api_key(key_id)


def diagnostics_overview(repo, client, monkeypatch):
    delivery = _delivery(repo)
    key_ids = []

    def read():
        response = client.get("/api/v1/diagnostics", headers={"Authorization": "Bearer snapshot-test-reader"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["storage"]["write_probe_ok"]
        return body["storage"]["projects_total"], body["auth"]["api_keys_enabled"], body["webhooks"]["pending"]

    def add_project_and_notify():
        repo.create_project(_payload("Added during diagnostics"))
        key_ids.append(repo.create_api_key(name="Snapshot", scope="write")["id"])
        # Count real queued work without letting the worker claim it during the read.
        future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        repo.create_webhook_delivery(**delivery, next_attempt_at=future)

    try:
        initial, refreshed = check_snapshot(
            repo, monkeypatch, read, add_project_and_notify, before="SELECT MAX(updated_at) AS updated_at FROM projects",
        )
        assert initial[1] is False
        assert refreshed == (initial[0] + 1, True, initial[2] + 1)
    finally:
        for key_id in key_ids:
            repo.revoke_api_key(key_id)
            repo.delete_api_key(key_id)


API_READS = [
    assignment, webhook_history, diagnostics, diagnostics_overview,
    live_stats, decision, monitoring, compare_pair, compare_many, export_comparison, csv_report, pdf_report, slack_status,
]


def check_api_snapshot(database_url, monkeypatch, scenario):
    monkeypatch.setenv("AB_DATABASE_URL", database_url)
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    if scenario is webhook_history:
        monkeypatch.setenv("AB_ADMIN_TOKEN", "snapshot-test-admin")
    if scenario in (diagnostics, diagnostics_overview):
        monkeypatch.setenv("AB_READONLY_API_TOKEN", "snapshot-test-reader")
    # Nested reads must reuse the only connection in the app pool. The writer owns another.
    monkeypatch.setenv("AB_DB_POOL_SIZE", "1")
    get_settings.cache_clear()
    try:
        with closing(ProjectRepository(database_url)) as writer, TestClient(create_app()) as client:
            scenario(writer, client, monkeypatch)
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("scenario", API_READS)
def test_sqlite_api_read_snapshot(tmp_path, monkeypatch, scenario):
    check_api_snapshot(f"sqlite:///{tmp_path / 'reads.sqlite3'}", monkeypatch, scenario)
