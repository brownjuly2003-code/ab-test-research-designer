from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.evidence.review_handoff import verify_review_handoff
from app.backend.tests.evidence_run_fixtures import create_workbench_app

_BINARY = {"example": "synthetic", "unit": "assigned_users", "csv_row": "2000,240,2000,340"}
_HOLD = {"verdict": "hold", "rationale": "Investigate excess refunds before rollout."}


@pytest.fixture
def workbench(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    try:
        with TestClient(create_workbench_app(monkeypatch, tmp_path / "runs.sqlite3")) as client:
            yield client
    finally:
        get_settings.cache_clear()


def test_changed_example_cannot_run_under_the_original_design(tmp_path: Path) -> None:
    from app.backend.app.evidence.modelled import load_modelled_example

    path = Path("synthetic/protocol.yaml")
    source = Path(__file__).resolve().parents[3] / "examples" / path
    altered = source.read_text(encoding="utf-8").replace("horizon: P14D", "horizon: P28D")
    (tmp_path / path.parent).mkdir()
    (tmp_path / path).write_text(altered, encoding="utf-8")
    with pytest.raises(ValueError, match="revision"):
        load_modelled_example("synthetic", root=tmp_path)


def test_review_inspection_requires_auth_before_opening_zip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    try:
        app = create_workbench_app(monkeypatch, tmp_path / "inspect.sqlite3", admin_token="test-review")
        with TestClient(app) as client:
            headers = {"Content-Type": "application/octet-stream"}
            path = "/api/v2/runs:verify-review"
            assert client.post(path, content=b"bad", headers=headers).status_code == 401
            for scope, status in (("read", 403), ("write", 422)):
                key = client.post(
                    "/api/v1/keys", json={"name": f"review-{scope}", "scope": scope},
                    headers={"Authorization": "Bearer test-review"},
                ).json()["plaintext_key"]
                headers["Authorization"] = f"Bearer {key}"
                assert client.post(path, content=b"bad", headers=headers).status_code == status
    finally:
        get_settings.cache_clear()


def test_start_and_reopen_fixed_binary(workbench: TestClient) -> None:
    response = workbench.post("/api/v2/runs", json=_BINARY)
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["protocol"]["protocol"]["protocol_id"] == "synthetic-checkout"
    assert run["protocol"]["estimand"]["horizon"] == "P14D"
    assert run["protocol"]["population"]["randomization_unit"] == "user"
    assert [item["allocation"] for item in run["protocol"]["interventions"]] == ["0.5", "0.5"]
    assert run["estimates"][0]["point_estimate"] == pytest.approx(0.05)
    assert run["decisions"][0]["state"] == "proposed"
    assert workbench.get(f"/api/v2/runs/{run['run_id']}").json() == run


def test_decision_retry_returns_the_original_run_without_changing_the_review(workbench: TestClient) -> None:
    parent = workbench.post("/api/v2/runs", json=_BINARY).json()
    path = f"/api/v2/runs/{parent['run_id']}/decisions"
    request = {**_HOLD, "idempotency_key": uuid4().hex}
    response = workbench.post(path, json=request)
    assert response.status_code == 201, response.text
    child = response.json()
    before = workbench.get("/api/v2/runs").json()
    review = workbench.get(f"/api/v2/runs/{child['run_id']}:review")
    assert review.status_code == 200
    assert request["idempotency_key"] not in response.text

    retry = workbench.post(path, json={**request, "rationale": f"  {_HOLD['rationale']}  "})
    assert retry.status_code == 201, retry.text
    assert retry.json() == child
    repeated = workbench.get(f"/api/v2/runs/{child['run_id']}:review")
    assert repeated.status_code == 200
    with ZipFile(BytesIO(review.content)) as original, ZipFile(BytesIO(repeated.content)) as restored:
        for name in ("analysis.tmk", "decision.tmk", "review.md"):
            assert original.read(name) == restored.read(name)
    for change in ({"verdict": "ship"}, {"rationale": "Review a different set of risks first."}):
        assert workbench.post(path, json={**request, **change}).status_code == 409
    assert workbench.get("/api/v2/runs").json() == before
    assert workbench.get(f"/api/v2/runs/{parent['run_id']}").json() == parent

    # A separate submission and legacy clients can still append independent decisions.
    ids = {child["run_id"]}
    for payload in ({**_HOLD, "idempotency_key": uuid4().hex}, _HOLD, _HOLD):
        saved = workbench.post(path, json=payload)
        assert saved.status_code == 201, saved.text
        ids.add(saved.json()["run_id"])
    assert len(ids) == 4


def test_decision_retry_rejects_invalid_keys_and_is_scoped_to_the_parent(workbench: TestClient) -> None:
    request = {**_HOLD, "idempotency_key": uuid4().hex}
    for row in ("2000,240,2000,340", "2000,240,2000,320"):
        parent = workbench.post("/api/v2/runs", json={**_BINARY, "csv_row": row}).json()
        path = f"/api/v2/runs/{parent['run_id']}/decisions"
        for key in ("", "x" * 32, "1" * 33, "1" * 31):
            assert workbench.post(path, json={**request, "idempotency_key": key}).status_code == 422
        saved = workbench.post(path, json=request)
        assert saved.status_code == 201, saved.text
        assert saved.json()["run"]["parent_run_id"] == parent["run_id"]
    assert len(workbench.get("/api/v2/runs").json()["runs"]) == 4


def test_concurrent_decision_retries_commit_once(workbench: TestClient) -> None:
    parent = workbench.post("/api/v2/runs", json=_BINARY).json()
    path = f"/api/v2/runs/{parent['run_id']}/decisions"
    request = {**_HOLD, "idempotency_key": uuid4().hex}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: workbench.post(path, json=request), range(2)))
    assert {result.status_code for result in responses} <= {201, 409}
    committed = workbench.post(path, json=request)
    assert committed.status_code == 201, committed.text
    successful = [result.json() for result in responses if result.status_code == 201]
    assert successful and all(child == committed.json() for child in successful)
    assert len(workbench.get("/api/v2/runs").json()["runs"]) == 2


def test_incompatible_units_and_bad_rows_do_not_create_runs(workbench: TestClient) -> None:
    for unit in ["orders", "revenue", "unknown"]:
        result = workbench.post("/api/v2/runs", json={**_BINARY, "unit": unit})
        assert result.status_code == 422
        assert "unique assigned users" in result.text
    for invalid in [
        {"actor": "another-user"}, {"example": "../other"}, {"csv_row": "1,0,1,0\n1,0,1,0"},
        {"csv_row": "1,0,1"}, {"csv_row": "2,3,1,0"}, {"csv_row": "1,-1,1,0"},
        {"csv_row": "1,0,1,email"}, {"csv_row": "2,0,1,0,1,1,1,0"},
    ]:
        assert workbench.post("/api/v2/runs", json={**_BINARY, **invalid}).status_code == 422
    assert workbench.get("/api/v2/runs").json()["runs"] == []


def test_srm_report_has_no_human_decision(workbench: TestClient) -> None:
    payload = {**_BINARY, "csv_row": "2000,240,1000,170"}
    response = workbench.post("/api/v2/runs", json=payload)
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["estimates"] == []
    assert workbench.post(f"/api/v2/runs/{run['run_id']}/decisions", json=_HOLD).status_code == 409


def test_review_preserves_small_differences(workbench: TestClient) -> None:
    payload = {**_BINARY, "csv_row": "25000,3000,25000,3001"}
    parent = workbench.post("/api/v2/runs", json=payload).json()
    child = workbench.post(f"/api/v2/runs/{parent['run_id']}/decisions", json=_HOLD).json()
    download = workbench.get(f"/api/v2/runs/{child['run_id']}:review")
    with ZipFile(BytesIO(download.content)) as archive:
        report = archive.read("review.md").decode("utf-8")
    assert "+0.004 percentage points" in report
    assert "Unique assigned users" in report and "14 days" in report and "50/50" in report


def test_download_modelled_review_for_recorded_decision_only(
    workbench: TestClient, tmp_path: Path,
) -> None:
    payload = {**_BINARY, "example": "synthetic-guardrails", "csv_row": "2000,240,2000,270,10,40,100,110"}
    response = workbench.post("/api/v2/runs", json=payload)
    assert response.status_code == 201, response.text
    parent = response.json()
    path = f"/api/v2/runs/{parent['run_id']}"
    assert workbench.get(f"{path}:review").status_code == 409
    decision = workbench.post(f"{path}/decisions", json=_HOLD)
    assert decision.status_code == 201, decision.text
    child = decision.json()
    download = workbench.get(f"/api/v2/runs/{child['run_id']}:review")
    assert download.status_code == 200, download.content[:200]
    assert download.headers["content-type"] == "application/zip"
    assert download.headers["cache-control"] == "no-store"
    recipient = tmp_path / "recipient"
    with ZipFile(BytesIO(download.content)) as archive:
        assert set(archive.namelist()) == {"analysis.tmk", "decision.tmk", "review.md"}
        archive.extractall(recipient)
    assert verify_review_handoff(recipient) == {
        "analysis_bundle_id": parent["bundle"]["bundle_id"],
        "decision_bundle_id": child["bundle"]["bundle_id"],
    }
    assert _HOLD["rationale"] in (recipient / "review.md").read_text(encoding="utf-8")

    before = workbench.get("/api/v2/runs").json()
    endpoint = "/api/v2/runs:verify-review"
    headers = {"Content-Type": "application/octet-stream"}
    verified = workbench.post(endpoint, content=download.content, headers=headers)
    assert verified.status_code == 200, verified.text
    assert verified.headers["cache-control"] == "no-store"
    result = verified.json()
    assert result["analysis_bundle_id"] == parent["bundle"]["bundle_id"]
    assert result["decision_bundle_id"] == child["bundle"]["bundle_id"]
    assert result["human_verdict"] == _HOLD["verdict"]
    assert result["rationale"] == _HOLD["rationale"]
    assert result["estimate_count"] == 3
    assert result["effect"] == "+1.5 pp (95% CI −0.57 to +3.57 pp)"
    assert result["guardrails"] == [
        {"name": "Refund rate", "status": "breached", "rate": "2%", "limit": "0.5%"},
        {"name": "Support contact rate", "status": "warning", "rate": "5.5%", "limit": "5%"},
    ]
    assert result["declared_reviewer"] == "local-operator"
    assert result["signature_present"] is False

    damaged = BytesIO()
    with ZipFile(damaged, "w") as archive:
        archive.write(recipient / "analysis.tmk", "analysis.tmk")
        archive.write(recipient / "decision.tmk", "decision.tmk")
        archive.writestr("review.md", "Ship.")
    rejected = workbench.post(endpoint, content=damaged.getvalue(), headers=headers)
    assert rejected.status_code == 422
    assert "review.md" in rejected.text and _HOLD["rationale"] not in rejected.text
    assert workbench.get("/api/v2/runs").json() == before
