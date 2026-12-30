import csv
import sqlite3
from contextlib import closing
from io import BytesIO, StringIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.tests.test_api_routes import (
    _continuous_full_payload,
    _create_saved_project,
    _full_payload,
    _saved_analysis_payload,
    _saved_observed_results,
)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "comparison.sqlite3"))
    get_settings.cache_clear()
    with TestClient(create_app()) as api:
        yield api
    get_settings.cache_clear()


@pytest.fixture
def comparison_runs(client):
    payload = _full_payload()
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    first = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(total_sample_size=240))
    assert first.status_code == 200, first.text

    draft = _continuous_full_payload()
    draft["additional_context"]["observed_results"] = _saved_observed_results("continuous")
    updated = client.put(project_url, json=draft)
    assert updated.status_code == 200, updated.text
    latest = client.post(
        f"{project_url}/analysis", json=_saved_analysis_payload(metric_type="continuous", total_sample_size=360),
    )
    assert latest.status_code == 200, latest.text
    reference = _create_saved_project(client, "Reference")
    reference_record = client.get(f"/api/v1/projects/{reference['id']}")
    assert reference_record.status_code == 200, reference_record.text
    return (
        project_id,
        first.json()["last_analysis_run_id"],
        latest.json()["last_analysis_run_id"],
        reference["id"],
        reference_record.json()["last_analysis_run_id"],
    )


@pytest.mark.parametrize("missing", ["method", "cluster", "traffic"])
def test_comparison_recovers_sensitivity_inputs_from_the_runs_revision(client, missing) -> None:
    design = _continuous_full_payload()
    design["metrics"].update(planned_test="tost", equivalence_margin_pct=6.0)
    design["setup"].update(randomization_unit="cluster", avg_cluster_size=10, icc=0.15, traffic_split=[4, 1])
    design["constraints"].update(holdout_fraction=0.25, mutually_exclusive_experiments=2)
    created = client.post("/api/v1/projects", json=design)
    assert created.status_code == 200, created.text
    project_url = f"/api/v1/projects/{created.json()['id']}"
    inputs = {key: design["metrics"][key] for key in (
        "metric_type", "baseline_value", "mde_pct", "std_dev", "alpha", "power", "planned_test", "equivalence_margin_pct",
    )}
    inputs.update({key: design["setup"][key] for key in (
        "randomization_unit", "avg_cluster_size", "icc", "traffic_split", "variants_count",
        "expected_daily_traffic", "audience_share_in_test",
    )})
    inputs.update(holdout_fraction=0.25, mutually_exclusive_experiments=2)
    calculation = client.post("/api/v1/calculate", json=inputs)
    report = client.post("/api/v1/design", json=design)
    assert calculation.status_code == 200, calculation.text
    assert report.status_code == 200, report.text
    recorded = calculation.json()
    expected = recorded["results"].copy()
    if missing == "method":
        del recorded["calculation_summary"]["planned_test"]
        del recorded["calculation_summary"]["equivalence_margin_pct"]
    elif missing == "cluster":
        del recorded["avg_cluster_size"]
        del recorded["icc"]
    else:
        del recorded["results"]["holdout_fraction"]
        del recorded["results"]["mutually_exclusive_experiments"]
        del recorded["results"]["allocated_daily_traffic"]
    analysis = _saved_analysis_payload()
    analysis.update(calculations=recorded, report=report.json())
    saved = client.post(f"{project_url}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text

    design["metrics"].update(planned_test="z_test", equivalence_margin_pct=None)
    design["setup"].update(avg_cluster_size=1, icc=0.0)
    design["constraints"].update(holdout_fraction=0.0, mutually_exclusive_experiments=1)
    assert client.put(project_url, json=design).status_code == 200
    reference = _create_saved_project(client, "Reference")
    compared = client.post("/api/v1/projects/compare", json={"project_ids": [created.json()["id"], reference["id"]]})
    assert compared.status_code == 200, compared.text
    grid = compared.json()["projects"][0]["sensitivity"]
    assert grid is not None
    assert grid.get("sample_size_basis") == "per_variant"
    cell, = [c for c in grid["cells"] if c["mde"] == grid["current_mde"] and c["power"] == grid["current_power"]]
    assert (cell["sample_size_per_variant"], cell["duration_days"]) == (
        expected["sample_size_per_variant"], expected["estimated_duration_days"],
    )


def test_compared_curves_distinguish_weighted_and_equal_group_sizes(client) -> None:
    weighted = _create_saved_project(client, "Weighted")
    analysis = _saved_analysis_payload()
    analysis["report"]["experiment_design"]["traffic_split"] = [4, 1]
    saved = client.post(f"/api/v1/projects/{weighted['id']}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text
    equal = _create_saved_project(client, "Equal")
    compared = client.post("/api/v1/projects/compare", json={"project_ids": [weighted["id"], equal["id"]]})
    assert compared.status_code == 200, compared.text
    projects = compared.json()["projects"]
    assert [project["sensitivity"].get("sample_size_basis") for project in projects] == ["average", "per_variant"]


@pytest.mark.parametrize("evidence", ["design_effect", "reported_cluster_count", "unit_effect", "conflicting_unit"])
def test_comparison_keeps_the_recorded_size_when_cluster_sizing_cannot_be_reproduced(client, evidence) -> None:
    project = _create_saved_project(client, "Older cluster experiment")
    analysis = _saved_analysis_payload()
    if evidence == "reported_cluster_count":
        analysis["report"]["calculations"]["clusters_per_variant"] = 10
    else:
        analysis["calculations"]["design_effect"] = 1.0 if evidence == "unit_effect" else 2.0
    analysis["report"]["experiment_design"]["randomization_unit"] = "cluster"
    if evidence == "conflicting_unit":
        analysis["report"]["experiment_design"]["randomization_unit"] = "user"
        analysis["calculations"].update(avg_cluster_size=11, icc=0.1)
    saved = client.post(f"/api/v1/projects/{project['id']}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text
    reference = _create_saved_project(client, "Reference")
    response = client.get("/api/v1/projects/compare", params={"base_id": project["id"], "candidate_id": reference["id"]})
    assert response.status_code == 200, response.text
    base = response.json()["base_project"]
    assert base["sample_size_per_variant"] == analysis["calculations"]["results"]["sample_size_per_variant"]
    assert base["sensitivity"] is None
    assert response.json()["candidate_project"]["sensitivity"]["cells"]


@pytest.mark.parametrize("select_first", [True, False])
def test_multi_comparison_simulates_the_selected_run(client, comparison_runs, select_first) -> None:
    project_id, first, latest, reference_id, reference_run = comparison_runs
    body = {"project_ids": [project_id, reference_id]}
    if select_first:
        body["analysis_run_ids"] = {project_id: first}
    response = client.post(
        "/api/v1/projects/compare",
        params={"include_monte_carlo": True, "monte_carlo_simulations": 1000},
        json=body,
    )
    assert response.status_code == 200, response.text
    comparison = response.json()
    project, reference = comparison["projects"]
    assert project["analysis_run_id"] == (first if select_first else latest)
    assert reference["analysis_run_id"] == reference_run
    assert project["total_sample_size"] == (240 if select_first else 360)
    assert project["observed_results"]["metric_type"] == ("binary" if select_first else "continuous")
    simulation = comparison["monte_carlo_distribution"][project_id]
    assert simulation["num_simulations"] == 1000
    expected_median = (472 / 10020) / (410 / 10000) - 1 if select_first else 47.2 / 45 - 1
    assert simulation["percentiles"]["50"] == pytest.approx(expected_median, abs=0.02)


@pytest.mark.parametrize("select_first", [True, False])
def test_comparison_export_uses_the_selected_run(client, comparison_runs, select_first) -> None:
    project_id, first, _, reference_id, _ = comparison_runs
    body = {"project_ids": [project_id, reference_id], "format": "markdown"}
    if select_first:
        body["analysis_run_ids"] = {project_id: first}
    response = client.post("/api/v1/export/comparison", json=body)
    assert response.status_code == 200, response.text
    content = response.json()["content"]
    assert f"- Metric type: {'binary' if select_first else 'continuous'}\n" in content
    assert f"- Total sample size: {240 if select_first else 360}\n" in content
    assert f"- Total sample size: {360 if select_first else 240}\n" not in content


@pytest.mark.parametrize("path", ["/api/v1/projects/compare", "/api/v1/export/comparison"])
@pytest.mark.parametrize(
    "selection, expected_status", [("unknown-key", 422), ("empty", 422), ("foreign", 404), ("missing", 404)],
)
def test_comparison_rejects_invalid_run_selection(client, comparison_runs, path, selection, expected_status) -> None:
    project_id, first, _, reference_id, _ = comparison_runs
    selections = {
        "unknown-key": {"not-in-project-ids": first},
        "empty": {project_id: " "},
        "foreign": {reference_id: first},
        "missing": {project_id: "not-a-saved-run"},
    }
    body = {"project_ids": [project_id, reference_id], "analysis_run_ids": selections[selection]}
    if path == "/api/v1/export/comparison":
        body["format"] = "markdown"
    response = client.post(path, json=body)
    assert response.status_code == expected_status, response.text


@pytest.mark.parametrize("view", ["history", "comparison"])
@pytest.mark.parametrize("missing", [
    None, "sequential_adjusted_sample_size", "sequential_total_sample_size", "sequential_duration_days",
])
def test_saved_run_uses_one_complete_sample_plan(client, view, missing) -> None:
    project = client.post("/api/v1/projects", json=_full_payload()).json()
    project_url = f"/api/v1/projects/{project['id']}"
    analysis = _saved_analysis_payload(total_sample_size=200, estimated_duration_days=10)
    calculations = analysis["calculations"]
    calculations.update(
        sequential_adjusted_sample_size=130, sequential_total_sample_size=260, sequential_duration_days=13,
    )
    if missing is not None:
        del calculations[missing]
    saved = client.post(f"{project_url}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text

    if view == "history":
        response = client.get(f"{project_url}/history")
        assert response.status_code == 200, response.text
        run, = response.json()["analysis_runs"]
        entry = run["summary"]
    else:
        reference = _create_saved_project(client, "Reference")
        response = client.get("/api/v1/projects/compare", params={
            "base_id": project["id"], "candidate_id": reference["id"],
        })
        assert response.status_code == 200, response.text
        entry = response.json()["base_project"]

    assert (entry["sample_size_per_variant"], entry["total_sample_size"], entry["estimated_duration_days"]) == (
        (130, 260, 13) if missing is None else (100, 200, 10)
    )


@pytest.mark.parametrize("format", ["csv", "xlsx", "pdf"])
def test_saved_report_keeps_sequential_sizes_without_look_details(client, format) -> None:
    created = client.post("/api/v1/projects", json=_full_payload())
    assert created.status_code == 200, created.text
    project_url = f"/api/v1/projects/{created.json()['id']}"
    analysis = _saved_analysis_payload(total_sample_size=200, estimated_duration_days=10)
    analysis["calculations"].update(
        sequential_adjusted_sample_size=130, sequential_total_sample_size=260, sequential_duration_days=13,
    )
    saved = client.post(f"{project_url}/analysis", json=analysis)
    assert saved.status_code == 200, saved.text

    response = client.get(f"{project_url}/report/{format}", params={"analysis_run_id": saved.json()["last_analysis_run_id"]})
    assert response.status_code == 200
    if format == "csv":
        rows = list(csv.reader(StringIO(response.text)))
        assert [(row[1], row[3]) for row in rows[2:4]] == [("130", "13")] * 2
        assert "the sequential maximum" in response.text
    elif format == "xlsx":
        workbook = load_workbook(BytesIO(response.content))
        assert [(row[1], row[3]) for row in list(workbook["Summary"].values)[4:6]] == [(130, 13)] * 2
        assert any("the sequential maximum" in str(row[0]) for row in workbook["Sensitivity"].values)
    else:
        results = PdfReader(BytesIO(response.content)).pages[1].extract_text()
        assert "Control 130" in results
        assert "maximum of the sequential design" in results
        assert "0 looks" not in results


def test_comparison_reads_metric_and_observations_from_the_analyzed_design(client) -> None:
    payload = _full_payload()
    observed = _saved_observed_results()
    payload["additional_context"]["observed_results"] = observed
    payload["metrics"]["primary_metric_name"] = "Checkout conversion"
    project = client.post("/api/v1/projects", json=payload).json()
    project_url = f"/api/v1/projects/{project['id']}"
    analysis = _saved_analysis_payload()
    analysis["report"]["metrics_plan"]["primary"] = []
    run = client.post(f"{project_url}/analysis", json=analysis).json()["last_analysis_run_id"]
    other = _create_saved_project(client, "Reference")

    draft = _continuous_full_payload()
    draft["metrics"]["primary_metric_name"] = "Spend per order"
    assert client.put(project_url, json=draft).status_code == 200
    response = client.post("/api/v1/projects/compare", params={
        "include_monte_carlo": True, "monte_carlo_simulations": 1000,
    }, json={"project_ids": [project["id"], other["id"]]})
    assert response.status_code == 200, response.text
    entry = response.json()["projects"][0]
    assert entry["project_name"] == draft["project"]["project_name"]
    assert entry["primary_metric"] == "Checkout conversion"
    assert entry["observed_results"]["metric_type"] == "binary"
    assert project["id"] in response.json()["monte_carlo_distribution"]

    later = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(metric_type="continuous"))
    assert later.status_code == 200, later.text
    historical = client.get("/api/v1/projects/compare", params={
        "base_id": project["id"], "candidate_id": other["id"], "base_run_id": run,
    })
    assert historical.status_code == 200, historical.text
    old = historical.json()["base_project"]
    assert old["primary_metric"] == "Checkout conversion"
    assert old["observed_results"] == entry["observed_results"]


def test_observations_saved_after_analysis_apply_to_the_latest_matching_run_only(client) -> None:
    payload = _full_payload()
    project = client.post("/api/v1/projects", json=payload).json()
    project_url = f"/api/v1/projects/{project['id']}"
    analysis_url = f"{project_url}/analysis"
    old = client.post(analysis_url, json=_saved_analysis_payload()).json()["last_analysis_run_id"]
    latest = client.post(analysis_url, json=_saved_analysis_payload()).json()["last_analysis_run_id"]
    other = _create_saved_project(client, "Reference")
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    assert client.put(project_url, json=payload).status_code == 200

    for run_id, has_observations in [(latest, True), (old, False)]:
        response = client.get("/api/v1/projects/compare", params={
            "base_id": project["id"], "candidate_id": other["id"], "base_run_id": run_id,
        })
        assert response.status_code == 200, response.text
        assert (response.json()["base_project"]["observed_results"] is not None) == has_observations


@pytest.mark.parametrize("edit", ["carry", "new_observations", "resave_observations", "project_name"])
def test_comparison_uses_observations_saved_for_the_runs_primary_metric(client, edit) -> None:
    payload = _full_payload()
    payload["metrics"]["primary_metric_name"] = "Checkout conversion"
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    analysis_url = f"{project_url}/analysis"
    analysis = _saved_analysis_payload()
    analysis["report"]["metrics_plan"]["primary"] = ["Checkout conversion"]
    first = client.post(analysis_url, json=analysis)
    assert first.status_code == 200, first.text

    if edit != "project_name":
        payload["metrics"]["primary_metric_name"] = "Newsletter signup"
    if edit == "new_observations":
        observations = payload["additional_context"]["observed_results"]
        observations["request"]["binary"]["treatment_conversions"] = 530
        result = client.post("/api/v1/results", json=observations["request"])
        assert result.status_code == 200, result.text
        observations["analysis"] = result.json()
    if edit == "resave_observations":
        payload["additional_context"]["observed_results"]["saved_at"] = "2026-03-08T10:00:00Z"
    updated = client.put(project_url, json=payload)
    assert updated.status_code == 200, updated.text

    payload["project"]["project_name"] = "Updated project title"
    renamed = client.put(project_url, json=payload)
    assert renamed.status_code == 200, renamed.text
    analysis["report"]["metrics_plan"]["primary"] = [payload["metrics"]["primary_metric_name"]]
    latest = client.post(analysis_url, json=analysis)
    assert latest.status_code == 200, latest.text
    reference = _create_saved_project(client, "Reference")

    current_metric = payload["metrics"]["primary_metric_name"]
    current_effect = payload["additional_context"]["observed_results"]["analysis"]["observed_effect"]
    assert renamed.json()["payload"]["additional_context"]["observed_results"]["analysis"]["observed_effect"] == current_effect
    for run, effect in [
        (first, 0.62),
        (latest, None if edit == "carry" else current_effect),
    ]:
        comparison = client.post(
            "/api/v1/projects/compare", params={"include_monte_carlo": True, "monte_carlo_simulations": 1000},
            json={"project_ids": [project_id, reference["id"]], "analysis_run_ids": {project_id: run.json()["last_analysis_run_id"]}},
        )
        assert comparison.status_code == 200, comparison.text
        body = comparison.json()
        project = body["projects"][0]
        assert project["primary_metric"] == ("Checkout conversion" if run is first else current_metric)
        observed = project["observed_results"]
        assert (observed["observed_effect"] if observed else None) == effect
        assert (project_id in body["monte_carlo_distribution"]) == (effect is not None)


@pytest.mark.parametrize("latest_revision_tied", [False, True])
@pytest.mark.parametrize("same_metric", [False, True])
def test_comparison_does_not_guess_the_observation_metric_from_tied_revisions(
    client, tmp_path, latest_revision_tied, same_metric,
) -> None:
    payload = _full_payload()
    payload["metrics"]["primary_metric_name"] = "Checkout conversion"
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    if not same_metric:
        payload["metrics"]["primary_metric_name"] = "Newsletter signup"
    payload["project"]["project_name"] = "First edit"
    edited = client.put(project_url, json=payload)
    assert edited.status_code == 200, edited.text
    if not latest_revision_tied:
        payload["project"]["project_name"] = "Second edit"
        assert client.put(project_url, json=payload).status_code == 200
    saved = client.post(f"{project_url}/analysis", json=_saved_analysis_payload())
    assert saved.status_code == 200, saved.text

    original_id, edited_id = ("first", "second") if latest_revision_tied else ("second", "first")
    tied_at = edited.json()["updated_at"]
    with closing(sqlite3.connect(tmp_path / "comparison.sqlite3")) as db, db:
        db.execute(
            "UPDATE project_revisions SET id = ? WHERE project_id = ? AND created_at = ?",
            (edited_id, project_id, tied_at),
        )
        db.execute(
            "UPDATE project_revisions SET id = ?, created_at = ? WHERE project_id = ? AND created_at = ?",
            (original_id, tied_at, project_id, created.json()["created_at"]),
        )

    reference = _create_saved_project(client, "Reference")
    comparison = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, reference["id"]]})
    assert comparison.status_code == 200, comparison.text
    assert (comparison.json()["projects"][0]["observed_results"] is not None) == same_metric


@pytest.mark.parametrize("later_analysis", [False, True])
def test_comparison_keeps_observations_saved_before_a_design_change(client, later_analysis) -> None:
    payload = _full_payload()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    analysis_url = f"{project_url}/analysis"
    first = client.post(analysis_url, json=_saved_analysis_payload())
    assert first.status_code == 200, first.text
    first_run = first.json()["last_analysis_run_id"]
    other = _create_saved_project(client, "Reference")

    pair_params = {"base_id": project_id, "candidate_id": other["id"], "base_run_id": first_run}
    multi_payload = {"project_ids": [project_id, other["id"]]}
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    assert client.put(project_url, json=payload).status_code == 200
    before = client.get("/api/v1/projects/compare", params=pair_params)
    assert before.status_code == 200, before.text
    original_observations = before.json()["base_project"]["observed_results"]
    assert original_observations["metric_type"] == "binary"

    draft = _continuous_full_payload()
    draft["additional_context"]["observed_results"] = _saved_observed_results("continuous")
    assert client.put(project_url, json=draft).status_code == 200
    current_metric_type = "binary"
    if later_analysis:
        later = client.post(analysis_url, json=_saved_analysis_payload(metric_type="continuous"))
        assert later.status_code == 200, later.text
        current_metric_type = "continuous"

    pair = client.get("/api/v1/projects/compare", params=pair_params)
    assert pair.status_code == 200, pair.text
    assert pair.json()["base_project"]["observed_results"] == original_observations

    multi = client.post("/api/v1/projects/compare", json=multi_payload)
    assert multi.status_code == 200, multi.text
    current = multi.json()["projects"][0]
    assert current["metric_type"] == current_metric_type
    assert current["observed_results"]["metric_type"] == current_metric_type


def test_comparison_excludes_observations_saved_after_reverting_to_the_analyzed_design(client) -> None:
    payload = _full_payload()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    assert client.post(f"{project_url}/analysis", json=_saved_analysis_payload()).status_code == 200
    other = _create_saved_project(client, "Reference")

    assert client.put(project_url, json=_continuous_full_payload()).status_code == 200
    payload["additional_context"]["observed_results"] = _saved_observed_results()
    assert client.put(project_url, json=payload).status_code == 200

    multi = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, other["id"]]})
    assert multi.status_code == 200, multi.text
    assert multi.json()["projects"][0]["observed_results"] is None


@pytest.mark.parametrize("has_last_run_link", [True, False])
def test_saved_runs_with_tied_timestamps_use_the_project_link(client, tmp_path, has_last_run_link) -> None:
    payload = _full_payload()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    first = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(total_sample_size=240))
    second = client.post(f"{project_url}/analysis", json=_saved_analysis_payload(total_sample_size=360))
    assert first.status_code == second.status_code == 200
    first_run_id = f"z-{project_id}"
    last_run_id = second.json()["last_analysis_run_id"]
    with closing(sqlite3.connect(tmp_path / "comparison.sqlite3")) as db, db:
        # Restored runs can have the same timestamp and arbitrary ID order.
        db.execute(
            "UPDATE analysis_runs SET id = ?, created_at = ? WHERE id = ?",
            (first_run_id, second.json()["last_analysis_at"], first.json()["last_analysis_run_id"]),
        )
        if not has_last_run_link:
            db.execute("UPDATE projects SET last_analysis_run_id = NULL WHERE id = ?", (project_id,))

    payload["additional_context"]["observed_results"] = _saved_observed_results()
    assert client.put(project_url, json=payload).status_code == 200
    other = _create_saved_project(client, "Reference")
    multi = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, other["id"]]})
    assert multi.status_code == 200, multi.text
    current = multi.json()["projects"][0]
    assert current["analysis_run_id"] == (last_run_id if has_last_run_link else first_run_id)
    assert current["observed_results"] is None

    history_ids = []
    for offset in (0, 1):
        page = client.get(f"{project_url}/history", params={"analysis_limit": 1, "analysis_offset": offset})
        assert page.status_code == 200, page.text
        history_ids.append(page.json()["analysis_runs"][0]["id"])
    assert history_ids == ([last_run_id, first_run_id] if has_last_run_link else [first_run_id, last_run_id])

    report = client.get(f"{project_url}/report/csv")
    assert report.status_code == 200, report.text
    rows = list(csv.reader(StringIO(report.text)))
    assert [row[1] for row in rows[2:4]] == ["180" if has_last_run_link else "120"] * 2


def test_comparison_excludes_observations_from_ambiguous_revision_timestamps(client, tmp_path) -> None:
    payload = _full_payload()
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_url = f"/api/v1/projects/{project_id}"
    assert client.post(f"{project_url}/analysis", json=_saved_analysis_payload()).status_code == 200
    other = _create_saved_project(client, "Reference")

    payload["additional_context"]["observed_results"] = _saved_observed_results()
    observations = client.put(project_url, json=payload)
    assert observations.status_code == 200, observations.text
    draft = client.put(project_url, json=_continuous_full_payload())
    assert draft.status_code == 200, draft.text
    observed_at = observations.json()["updated_at"]
    with closing(sqlite3.connect(tmp_path / "comparison.sqlite3")) as db, db:
        db.execute(
            "UPDATE project_revisions SET id = ? WHERE project_id = ? AND created_at = ?",
            ("observations", project_id, observed_at),
        )
        db.execute(
            "UPDATE project_revisions SET id = ?, created_at = ? WHERE project_id = ? AND created_at = ?",
            ("updated-design", observed_at, project_id, draft.json()["updated_at"]),
        )

    multi = client.post("/api/v1/projects/compare", json={"project_ids": [project_id, other["id"]]})
    assert multi.status_code == 200, multi.text
    assert multi.json()["projects"][0]["observed_results"] is None


def test_legacy_comparison_uses_current_inputs_only_when_they_predate_the_run(client, tmp_path) -> None:
    project = _create_saved_project(client, "Legacy", metric_type="continuous")
    other = _create_saved_project(client, "Reference")
    analysis = _saved_analysis_payload(metric_type="continuous")
    analysis["report"]["metrics_plan"]["primary"] = []
    assert client.post(f"/api/v1/projects/{project['id']}/analysis", json=analysis).status_code == 200
    with closing(sqlite3.connect(tmp_path / "comparison.sqlite3")) as db, db:
        db.execute("DELETE FROM project_revisions WHERE project_id = ?", (project["id"],))
    params = {"base_id": project["id"], "candidate_id": other["id"]}
    current = client.get("/api/v1/projects/compare", params=params)
    assert current.status_code == 200, current.text
    assert current.json()["base_project"]["observed_results"]["metric_type"] == "continuous"
    assert current.json()["base_project"]["sensitivity"]["cells"]

    assert client.put(f"/api/v1/projects/{project['id']}", json=project["payload"]).status_code == 200
    edited = client.get("/api/v1/projects/compare", params=params)
    assert edited.status_code == 200, edited.text
    assert edited.json()["base_project"]["observed_results"] is None
    assert edited.json()["base_project"]["sensitivity"] is None
    assert edited.json()["base_project"]["primary_metric"] == ""
    assert "primary metric label is unavailable" in edited.json()["metric_alignment_note"]
