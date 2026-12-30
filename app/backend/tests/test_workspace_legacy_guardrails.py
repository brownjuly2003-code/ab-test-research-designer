import hashlib
import hmac
import json
from contextlib import closing
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.errors import ApiError
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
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


@pytest.mark.parametrize("signed", [False, True])
def test_v2_browser_backup_preserves_text_versions_during_verification(client, signed) -> None:
    archive = _archive(version="2.0")
    archive["projects"][0]["payload_schema_version"] = "9007199254740993.00"
    _seal(archive, signed)
    # Older browsers dropped .0 from numeric traffic but preserved both strings.
    archive["analysis_runs"][0]["analysis"]["calculations"]["results"]["effective_daily_traffic"] = 5000

    changed = deepcopy(archive)
    changed["projects"][0]["payload_schema_version"] = "9007199254740993.0"
    for endpoint in ("validate", "import"):
        rejected = client.post(f"/api/v1/workspace/{endpoint}", json=changed)
        assert rejected.status_code == 400
        assert rejected.json()["error_code"] == "workspace_integrity_checksum_mismatch"
    assert client.get("/api/v1/projects").json()["total"] == 0

    validated = client.post("/api/v1/workspace/validate", json=archive)
    assert validated.status_code == 200, validated.text
    assert validated.json()["signature_verified"] is signed
    assert validated.json()["schema_version"] == 2
    assert validated.json()["checksum_sha256"] == archive["integrity"]["checksum_sha256"]
    restored = client.post("/api/v1/workspace/import", json=archive)
    assert restored.status_code == 200, restored.text
    project, = client.get("/api/v1/workspace/export").json()["projects"]
    assert project["payload_schema_version"] == 9007199254740993


@pytest.mark.parametrize("signed", [False, True])
def test_local_restore_verifies_browser_numbers_without_changing_saved_fields(tmp_path, signed) -> None:
    archive = _archive(guardrail=KNOWN, version="3.0")
    archive["projects"][0]["payload_schema_version"] = "9007199254740993.00"
    _seal(archive, signed)
    results = archive["analysis_runs"][0]["analysis"]["calculations"]["results"]
    assert type(results["effective_daily_traffic"]) is float
    results["effective_daily_traffic"] = 5000  # JSON.stringify(5000.0)
    original = deepcopy(archive)

    target = ProjectRepository(str(tmp_path / "restore.sqlite3"), workspace_signing_key=KEY if signed else None)
    with closing(target) as repo:
        for section, changes in (
            ("results", {"effective_daily_traffic": "5000"}),
            ("results", {"total_sample_size": 241}),
            ("results", {"extra": 1}),
            ("advice", {"available": 0}),
        ):
            changed = deepcopy(archive)
            analysis = changed["analysis_runs"][0]["analysis"]
            (analysis["calculations"] if section == "results" else analysis)[section].update(changes)
            with pytest.raises(ApiError) as rejected:
                repo.import_workspace(changed)
            assert rejected.value.error_code == "workspace_integrity_checksum_mismatch"
        assert repo.get_diagnostics_summary()["projects_total"] == 0
        validated = repo.validate_workspace_bundle(archive)
        assert validated["signature_verified"] is signed
        assert validated["checksum_sha256"] == archive["integrity"]["checksum_sha256"]
        assert repo.import_workspace(archive)["imported_analysis_runs"] == 1
        restored = repo.export_workspace()
    assert archive == original
    assert restored["projects"][0]["payload_schema_version"] == 9007199254740993
    assert restored["projects"][0]["last_analysis_run_id"] == restored["analysis_runs"][0]["id"]
    assert restored["analysis_runs"][0]["analysis"] == archive["analysis_runs"][0]["analysis"]


@pytest.mark.parametrize("signed", [False, True])
@pytest.mark.parametrize("with_run", [False, True], ids=["text-version", "historical-run"])
def test_repository_backup_verifies_defaults_only_in_saved_designs(client, signed, with_run) -> None:
    archive = _archive(guardrail=KNOWN, version=3)
    project, = archive["projects"]
    project.update(archived_at=None, last_exported_at=None)
    if not with_run:
        project.update(payload_schema_version="9007199254740993.00", last_analysis_run_id=None, last_analysis_at=None)
        archive["analysis_runs"] = []

    # Earlier repository exports filled in design defaults only for the checksum
    # and signature. They kept the project version and stored analysis unchanged.
    normalized = deepcopy(archive)
    for row in [*normalized["projects"], *normalized["project_revisions"]]:
        row["payload"] = ExperimentInput.model_validate(row["payload"]).model_dump()
    _seal(normalized, signed)
    archive["integrity"] = normalized["integrity"]

    changed = deepcopy(archive)
    if with_run:
        changed["analysis_runs"][0]["analysis"]["calculations"]["results"]["total_sample_size"] += 1
    else:
        changed["projects"][0]["payload_schema_version"] = "9007199254740993.0"
    for endpoint in ("validate", "import"):
        rejected = client.post(f"/api/v1/workspace/{endpoint}", json=changed)
        assert rejected.status_code == 400
        assert rejected.json()["error_code"] == "workspace_integrity_checksum_mismatch"
    assert client.get("/api/v1/projects").json()["total"] == 0

    validated = client.post("/api/v1/workspace/validate", json=archive)
    assert validated.status_code == 200, validated.text
    assert validated.json()["signature_verified"] is signed
    assert validated.json()["checksum_sha256"] == archive["integrity"]["checksum_sha256"]
    restored = client.post("/api/v1/workspace/import", json=archive)
    assert restored.status_code == 200, restored.text
    saved = client.get("/api/v1/workspace/export").json()
    assert saved["projects"][0]["payload_schema_version"] == (1 if with_run else 9007199254740993)
    assert saved["integrity"]["counts"] == archive["integrity"]["counts"]
    if with_run:
        run, = saved["analysis_runs"]
        assert run["id"] == saved["projects"][0]["last_analysis_run_id"]
        assert run["analysis"]["calculations"]["results"]["total_sample_size"] == 240


@pytest.mark.parametrize("signed", [False, True])
@pytest.mark.parametrize("holdout", [False, True], ids=["original-v3", "v3-with-holdout"])
def test_v3_repository_backup_uses_the_design_defaults_at_export(client, signed, holdout) -> None:
    archive = _archive(guardrail=KNOWN, version=3)
    if holdout:
        archive["projects"][0]["payload"]["constraints"]["holdout_fraction"] = 0.1

    # The first version 3 producer (8413328e) added these defaults to the
    # integrity source. Holdout settings arrived in 847f80b0.
    normalized = deepcopy(archive)
    for row in [*normalized["projects"], *normalized["project_revisions"]]:
        design = row["payload"]
        design["additional_context"] = {"llm_context": "", "observed_results": None}
        design["constraints"].update(n_looks=1, analysis_mode="frequentist", desired_precision=None, credibility=0.95)
        design["metrics"].update(cuped_pre_experiment_std=None, cuped_correlation=None)
        design["metrics"]["guardrail_metrics"][0].update(baseline_mean=None, std_dev=None)
        if holdout:
            design["constraints"].setdefault("holdout_fraction", None)
            design["constraints"]["mutually_exclusive_experiments"] = None
    _seal(normalized, signed)
    archive["integrity"] = normalized["integrity"]

    changed = deepcopy(archive)
    changed["project_revisions"][0]["payload"]["metrics"]["guardrail_metrics"][0]["direction"] = "decrease_is_bad"
    explicit_null = deepcopy(archive)
    explicit_null["projects"][0]["payload"]["setup"]["namespace"] = None
    for invalid in (changed, explicit_null):
        rejected = client.post("/api/v1/workspace/import", json=invalid)
        assert rejected.status_code == 400
        assert rejected.json()["error_code"] == "workspace_integrity_checksum_mismatch"
    assert client.get("/api/v1/projects").json()["total"] == 0

    validated = client.post("/api/v1/workspace/validate", json=archive)
    assert validated.status_code == 200, validated.text
    assert validated.json()["signature_verified"] is signed
    restored = client.post("/api/v1/workspace/import", json=archive)
    assert restored.status_code == 200, restored.text
    saved = client.get("/api/v1/workspace/export").json()
    assert saved["integrity"]["counts"] == archive["integrity"]["counts"]
    assert saved["projects"][0]["payload"]["constraints"]["holdout_fraction"] == (0.1 if holdout else None)


def test_local_v3_backup_preserves_an_unrecognized_revision_without_adding_defaults(tmp_path) -> None:
    archive = _archive(guardrail=KNOWN, version=3)
    archive["projects"][0]["payload"]["metrics"]["guardrail_metrics"] = []
    archive["project_revisions"][0]["payload"] = {"project": {"project_name": "First draft"}}
    # The producer before cluster sizing could normalize the project but not the draft.
    normalized = deepcopy(archive)
    project, = normalized["projects"]
    project["payload"] = ExperimentInput.model_validate(project["payload"]).model_dump(
        exclude={"setup": {"avg_cluster_size", "icc"}},
    )
    _seal(normalized, signed=True)
    archive["integrity"] = normalized["integrity"]

    with closing(ProjectRepository(str(tmp_path / "local.sqlite3"), workspace_signing_key=KEY)) as repo:
        # Version 2 checksummed records as written and never used the v3 defaults.
        older = {**normalized, "schema_version": 2}
        _seal(older, signed=True)
        changed = deepcopy(archive)
        changed["project_revisions"][0]["payload"]["project"]["project_name"] = "Altered draft"
        for invalid in (changed, {**archive, "schema_version": 2, "integrity": older["integrity"]}):
            with pytest.raises(ApiError) as rejected:
                repo.import_workspace(invalid)
            assert rejected.value.error_code == "workspace_integrity_checksum_mismatch"
        assert repo.get_diagnostics_summary()["projects_total"] == 0
        assert repo.validate_workspace_bundle(archive)["signature_verified"] is True
        assert repo.import_workspace(archive)["imported_project_revisions"] == 1
        restored = repo.export_workspace()
    revision, = restored["project_revisions"]
    assert revision["payload"] == archive["project_revisions"][0]["payload"]
    assert revision["project_id"] == restored["projects"][0]["id"]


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
@pytest.mark.parametrize("damaged,error_code", [
    (False, "workspace_signature_required"),
    (True, "workspace_signature_mismatch"),
], ids=["unsigned", "invalid-characters"])
def test_v1_restore_requires_a_valid_signature_before_writing(
    client: TestClient, signed: bool, damaged: bool, error_code: str,
) -> None:
    archive = _archive(version=1)
    if damaged:
        _seal(archive, signed)
        archive["integrity"]["signature_hmac_sha256"] = "я" * 64

    for endpoint in ("validate", "import"):
        response = client.post(f"/api/v1/workspace/{endpoint}", json=archive)
        assert response.status_code == 400
        assert response.json()["error_code"] == error_code
    assert client.get("/api/v1/projects").json()["total"] == 0

    _seal(archive, signed)
    validated = client.post("/api/v1/workspace/validate", json=archive)
    assert validated.status_code == 200
    assert validated.json()["signature_verified"] is True
    restored = client.post("/api/v1/workspace/import", json=archive)
    assert restored.status_code == 200
    assert restored.json()["imported_projects"] == 1


@pytest.mark.parametrize("signed", [True])
def test_v2_import_verifies_the_original_guardrail_representation(client, signed) -> None:
    original = _archive(guardrail=KNOWN)
    archive = WorkspaceBundle.model_validate(original).model_dump(exclude={"integrity"})
    _seal(archive, signed)
    # The API used to verify the whole document with schema defaults applied.
    validated = client.post("/api/v1/workspace/validate", json={**original, "integrity": archive["integrity"]})
    assert validated.status_code == 200, validated.text
    assert validated.json()["signature_verified"] is True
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
