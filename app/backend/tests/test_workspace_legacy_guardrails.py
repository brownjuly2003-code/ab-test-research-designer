import hashlib
import hmac
import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.schemas.api import (
    AnalysisResponse,
    ExperimentInput,
    WorkspaceBundle,
)
from app.backend.tests.test_projects_api import _analysis_payload, _payload

KEY = "synthetic-legacy-guardrail-signing-key"
KNOWN = {"name": "Payment error rate", "metric_type": "binary", "baseline_rate": 2.4}


def _seal(bundle, signed):
    encoded = json.dumps({k: v for k, v in bundle.items() if k != "integrity"}, sort_keys=True, separators=(",", ":")).encode()
    bundle["integrity"] = {
        "counts": {k: len(bundle[k]) for k in ("projects", "project_revisions", "analysis_runs", "export_events")},
        "checksum_sha256": hashlib.sha256(encoded).hexdigest(),
        "signature_hmac_sha256": hmac.digest(KEY.encode(), encoded, "sha256").hex() if signed else None,
    }


def _archive(guardrail="payment_error_rate", version=2):
    payload = ExperimentInput.model_validate(_payload("Historical checkout")).model_dump(exclude_unset=True)
    payload["metrics"]["guardrail_metrics"] = [guardrail]
    analysis = AnalysisResponse.model_validate(_analysis_payload(
        total_sample_size=240, estimated_duration_days=12, executive_summary="Historical report", warning_codes=[],
    )).model_dump(exclude_unset=True)
    timestamp = "2026-01-10T10:00:00+00:00"
    return {
        "schema_version": version, "generated_at": timestamp,
        "projects": [{"id": "project", "project_name": "Historical checkout", "payload_schema_version": 1,
                      "last_analysis_run_id": "run", "last_analysis_at": timestamp, "created_at": timestamp,
                      "updated_at": timestamp, "payload": payload}],
        "analysis_runs": [{"id": "run", "project_id": "project", "created_at": timestamp, "analysis": analysis}],
        "project_revisions": [{"id": "revision", "project_id": "project", "source": "create",
                               "created_at": timestamp, "payload": deepcopy(payload)}],
        "export_events": [],
    }


@pytest.fixture
def client(monkeypatch, tmp_path, signed):
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "guardrails.sqlite3"))
    if signed:
        monkeypatch.setenv("AB_WORKSPACE_SIGNING_KEY", KEY)
    else:
        monkeypatch.delenv("AB_WORKSPACE_SIGNING_KEY", raising=False)
    get_settings.cache_clear()
    with TestClient(create_app()) as api:
        yield api
    get_settings.cache_clear()


@pytest.mark.parametrize("signed", [False, True])
@pytest.mark.parametrize("browser", [False, True])
def test_v2_named_guardrail_backup_restores_projects_and_revisions(client, signed, browser) -> None:
    archive = _archive()
    _seal(archive, signed)
    if browser:
        archive["analysis_runs"][0]["analysis"]["calculations"]["results"]["effective_daily_traffic"] = 5000
    original = deepcopy(archive)
    validated = client.post("/api/v1/workspace/validate", json=archive)
    assert validated.status_code == 200, validated.text
    assert validated.json()["signature_verified"] is signed
    assert validated.json()["checksum_sha256"] == archive["integrity"]["checksum_sha256"]
    assert WorkspaceBundle.model_validate(archive).projects[0].payload.metrics.guardrail_metrics[0].baseline_rate == 2.4
    assert archive == original
    restored = client.post("/api/v1/workspace/import", json=archive)
    assert restored.status_code == 200, restored.text
    record, = client.get("/api/v1/projects").json()["projects"]
    project_url = f"/api/v1/projects/{record['id']}"
    revision, = client.get(f"{project_url}/revisions").json()["revisions"]
    for payload in (client.get(project_url).json()["payload"], revision["payload"]):
        metric, = payload["metrics"]["guardrail_metrics"]
        assert {k: metric[k] for k in KNOWN} == KNOWN
    run, = client.get(f"{project_url}/history").json()["analysis_runs"]
    assert run["summary"]["total_sample_size"] == 240


@pytest.mark.parametrize("signed", [False])
def test_only_legacy_archives_accept_the_known_guardrail(client, signed) -> None:
    version_one = _archive(version=1)
    assert client.post("/api/v1/workspace/validate", json=version_one).status_code == 200
    for guardrail, version in [("unrecorded_rate", 2), ("payment_error_rate", 3)]:
        archive = _archive(guardrail, version)
        _seal(archive, signed)
        for endpoint in ("validate", "import"):
            response = client.post(f"/api/v1/workspace/{endpoint}", json=archive)
            assert response.status_code == 422 and "guardrail_metrics" in response.text
    design = version_one["projects"][0]["payload"]
    assert client.post("/api/v1/projects", json=design).status_code == 422
    assert client.get("/api/v1/projects").json()["total"] == 0


@pytest.mark.parametrize("signed", [True])
def test_v2_import_verifies_the_original_guardrail_representation(client, signed) -> None:
    archive = WorkspaceBundle.model_validate(_archive(guardrail=KNOWN)).model_dump(exclude={"integrity"})
    _seal(archive, signed)
    for record in [*archive["projects"], *archive["project_revisions"]]:
        record["payload"]["metrics"]["guardrail_metrics"] = ["payment_error_rate"]
    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=archive)
        assert response.json()["error_code"] == "workspace_integrity_checksum_mismatch"
    _seal(archive, signed)
    archive["integrity"]["signature_hmac_sha256"] = "0" * 64
    response = client.post("/api/v1/workspace/import", json=archive)
    assert response.json()["error_code"] == "workspace_signature_mismatch"
    assert client.get("/api/v1/projects").json()["total"] == 0
