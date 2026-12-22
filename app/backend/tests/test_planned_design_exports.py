"""Exports, the history list and the companion numbers quote the planned design.

Codex audit 2026-11-20 of ``a68474f8`` (`.tmp/cc-briefs/audit-delegated-decisions.out`): the
report moved to the sequential maximum, while the standalone HTML, the CSV / XLSX / PDF
project exports and the history list still gave the fixed-horizon size and duration as the
required ones, the cluster count stayed fixed-horizon, and the exported power curve rescaled
a Bonferroni-sized plan with the nominal alpha.
"""

from __future__ import annotations

import csv
import re
from io import BytesIO, StringIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app.backend.app.main import create_app
from app.backend.app.repository._rows import build_analysis_summary
from app.backend.app.schemas.api import StandaloneExportRequest
from app.backend.app.services import pdf_service
from app.backend.app.services.calculations_service import (
    calculate_experiment_metrics,
    planned_design_size,
    sequential_plan_note,
)
from app.backend.app.services.export_service import (
    _render_power_curve_svg,
    build_standalone_html,
    export_project_report_to_csv,
    export_project_report_to_xlsx,
)

FIXED_N, FIXED_DAYS = 14751, 3
PLANNED_N, PLANNED_TOTAL, PLANNED_DAYS = 15308, 30616, 4


def _calculation_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "metric_type": "binary",
        "baseline_value": 0.1,
        "mde_pct": 10,
        "alpha": 0.05,
        "power": 0.8,
        "expected_daily_traffic": 10000,
        "audience_share_in_test": 1.0,
        "traffic_split": [50, 50],
        "variants_count": 2,
        "seasonality_present": False,
        "active_campaigns_present": False,
        "long_test_possible": True,
        "n_looks": 5,
    }
    payload.update(overrides)
    return payload


@pytest.fixture(scope="module")
def sequential_calculation() -> dict[str, Any]:
    calculation = calculate_experiment_metrics(_calculation_payload())
    assert calculation["results"]["sample_size_per_variant"] == FIXED_N
    assert calculation["results"]["estimated_duration_days"] == FIXED_DAYS
    assert planned_design_size(calculation) == {
        "sequential": True,
        "sample_size_per_variant": PLANNED_N,
        "total_sample_size": PLANNED_TOTAL,
        "estimated_duration_days": PLANNED_DAYS,
        "clusters_per_variant": None,
    }
    return calculation


def _project_and_analysis(
    calculation: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    project = {
        "project_name": "Sequential export",
        "created_at": "2026-11-20T00:00:00+00:00",
        "updated_at": "2026-11-20T00:00:00+00:00",
        "payload": {
            "hypothesis": {
                "hypothesis_statement": "A simpler checkout lifts conversion."
            },
            "setup": {
                "traffic_split": [50, 50],
                "variants_count": 2,
                "expected_daily_traffic": 10000,
                "audience_share_in_test": 1.0,
            },
            "metrics": {
                "metric_type": "binary",
                "primary_metric_name": "purchase",
                "baseline_value": 0.1,
            },
        },
    }
    analysis = {
        "calculations": calculation,
        "report": {
            "experiment_design": {
                "variants": [{"name": "Control"}, {"name": "Treatment"}],
                "traffic_split": [50, 50],
            },
            "guardrail_metrics": [],
        },
    }
    return project, analysis


def test_sequential_plan_note_names_the_fixed_horizon_design(
    sequential_calculation: dict[str, Any],
) -> None:
    note = sequential_plan_note(sequential_calculation)
    assert note is not None
    assert (
        "5 looks" in note and f"{FIXED_N:,}" in note and f"({FIXED_DAYS} days)" in note
    )

    fixed = calculate_experiment_metrics(_calculation_payload(n_looks=1))
    assert sequential_plan_note(fixed) is None


def test_cluster_count_follows_the_planned_size() -> None:
    cluster = {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02}
    fixed = calculate_experiment_metrics(_calculation_payload(n_looks=1, **cluster))
    assert (
        planned_design_size(fixed)["clusters_per_variant"]
        == fixed["clusters_per_variant"]
        == 440
    )

    sequential = calculate_experiment_metrics(_calculation_payload(**cluster))
    planned = planned_design_size(sequential)
    assert planned["sample_size_per_variant"] == 45617
    # 440 clusters of 100 hold 44,000 users: fewer than the plan needs.
    assert sequential["clusters_per_variant"] == 440
    assert planned["clusters_per_variant"] == 457


@pytest.mark.parametrize(
    ("std_dev", "size", "sequential_n", "clusters"),
    [(5.6, 1.4, 21, 15), (5.6, 1.3999999999999997, 21, 16), (3.3, 2.6666666666666665, 8, 4)],
)
def test_sequential_cluster_count_uses_the_entered_decimal_size(
    std_dev: float, size: float, sequential_n: int, clusters: int,
) -> None:
    calculation = calculate_experiment_metrics(_calculation_payload(
        metric_type="continuous", baseline_value=100, std_dev=std_dev, mde_pct=5,
        randomization_unit="cluster", avg_cluster_size=size, icc=0,
    ))
    plan = planned_design_size(calculation)
    assert plan["sample_size_per_variant"] == sequential_n
    assert plan["clusters_per_variant"] == clusters
    assert f"about {clusters} clusters per arm" in calculation["assumptions"][-1]


def test_standalone_html_quotes_the_sequential_maximum(
    sequential_calculation: dict[str, Any],
) -> None:
    html = build_standalone_html(
        StandaloneExportRequest(
            project_name="Sequential export",
            calculation=sequential_calculation,
            design={},
        )
    )
    cards = {
        label: value
        for value, label in re.findall(
            r'<div class="metric-value">([^<]*)</div><div class="metric-label">([^<]*)</div>',
            html,
        )
    }
    assert f"{PLANNED_N:,}" in cards.values()
    assert f"{PLANNED_TOTAL:,}" in cards.values()
    assert f"{PLANNED_DAYS}" in cards.values()
    assert f"{FIXED_N:,}" not in cards.values()
    assert "Fixed-horizon estimates are shown" not in html
    # The fixed-horizon design is still named, in the note.
    assert "maximum of the sequential design" in html and f"{FIXED_N:,}" in html


def test_standalone_html_keeps_a_partial_client_calculation_exportable() -> None:
    html = build_standalone_html(
        StandaloneExportRequest(
            project_name="Partial",
            calculation={
                "results": {"sample_size_per_variant": 100},
                "sequential_duration_days": 4,
            },
            design={},
        )
    )
    assert '<div class="metric-value">100</div>' in html


@pytest.mark.parametrize("has_interim_looks", [True, False])
def test_standalone_html_labels_fixed_estimates_when_only_look_boundaries_survive(
    sequential_calculation: dict[str, Any], has_interim_looks: bool,
) -> None:
    calculation = {
        "results": sequential_calculation["results"],
        "sequential_boundaries": sequential_calculation["sequential_boundaries"] if has_interim_looks else [],
    }
    html = build_standalone_html(StandaloneExportRequest(
        project_name="Saved design", calculation=calculation, design={},
    ))
    metrics = html.split("<h2>Key Metrics</h2>", 1)[1].split('<div class="section">', 1)[0]
    assert re.findall(r'<div class="metric-value">([^<]*)</div>', metrics) == [
        f"{FIXED_N:,}", str(FIXED_DAYS), f"{2 * FIXED_N:,}", "—",
    ]
    note = "Fixed-horizon estimates are shown."
    if has_interim_looks:
        assert note in metrics
    else:
        assert note not in html


@pytest.mark.parametrize(
    "override",
    [
        {"sequential_total_sample_size": None},
        {"sequential_adjusted_sample_size": True},
        {"sequential_duration_days": "pending"},
        {"sequential_boundaries": "pending"},
        {"sequential_inflation_factor": False},
    ],
)
def test_standalone_html_uses_one_plan_when_an_interim_field_is_invalid(
    sequential_calculation: dict[str, Any], override: dict[str, Any],
) -> None:
    html = build_standalone_html(StandaloneExportRequest(
        project_name="Partial interim plan", calculation={**sequential_calculation, **override}, design={},
    ))
    assert re.findall(r'<div class="metric-value">([^<]*)</div>', html) == [
        f"{FIXED_N:,}", str(FIXED_DAYS), f"{2 * FIXED_N:,}", "0.05",
    ]
    assert "maximum of the sequential design" not in html
    assert "Fixed-horizon estimates are shown" in html


def test_standalone_html_keeps_valid_metrics_from_partial_fixed_results(
    sequential_calculation: dict[str, Any],
) -> None:
    calculation = {
        **sequential_calculation,
        "calculation_summary": {"alpha": "pending", "power": 0.8},
        "results": {"sample_size_per_variant": "pending", "estimated_duration_days": 3, "total_sample_size": False},
    }
    html = build_standalone_html(StandaloneExportRequest(
        project_name="Partial fixed plan", calculation=calculation, design={},
    ))
    assert re.findall(r'<div class="metric-value">([^<]*)</div>', html) == ["—", "3", "—", "—"]
    assert "Power Curve Approximation" not in html
    assert "maximum of the sequential design" not in html
    assert "Fixed-horizon estimates are shown" in html


def test_csv_and_xlsx_exports_quote_the_sequential_maximum(
    sequential_calculation: dict[str, Any],
) -> None:
    project, analysis = _project_and_analysis(sequential_calculation)
    project["payload"]["setup"].update(expected_daily_traffic=20000, audience_share_in_test=0.5)

    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    assert [float(row[2]) for row in rows[2:4]] == [10000, 10000]
    assert (rows[2][0], rows[2][1], rows[2][3]) == (
        "Control",
        str(PLANNED_N),
        str(PLANNED_DAYS),
    )
    assert (rows[3][0], rows[3][1], rows[3][3]) == (
        "Treatment",
        str(PLANNED_N),
        str(PLANNED_DAYS),
    )
    assert rows[4][0].startswith("# Group-sequential plan with 5 looks")
    assert f"{FIXED_N:,}" in rows[4][0]

    workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
    sheet = [list(row) for row in workbook["Summary"].iter_rows(values_only=True)]
    assert sheet[4][:4] == ["Control", PLANNED_N, 10000, PLANNED_DAYS]
    assert sheet[5][:4] == ["Treatment", PLANNED_N, 10000, PLANNED_DAYS]
    assert str(sheet[7][0]).startswith("Group-sequential plan with 5 looks")


def test_csv_export_of_a_fixed_horizon_plan_is_unchanged() -> None:
    fixed = calculate_experiment_metrics(_calculation_payload(n_looks=1))
    project, analysis = _project_and_analysis(fixed)
    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    assert (rows[2][0], rows[2][1], rows[2][3]) == (
        "Control",
        str(FIXED_N),
        str(FIXED_DAYS),
    )
    assert rows[4] == []


def test_pdf_report_quotes_the_sequential_maximum(
    monkeypatch: pytest.MonkeyPatch, sequential_calculation: dict[str, Any]
) -> None:
    tables: dict[tuple[str, ...], list[list[str]]] = {}
    render_table = pdf_service._render_table

    def recording(
        axis: Any, rows: list[list[str]], headers: list[str], *args: Any, **kwargs: Any
    ) -> Any:
        tables[tuple(headers)] = rows
        return render_table(axis, rows, headers, *args, **kwargs)

    monkeypatch.setattr(pdf_service, "_render_table", recording)
    project, analysis = _project_and_analysis(sequential_calculation)
    project["payload"]["setup"].update(expected_daily_traffic=20000, audience_share_in_test=0.5)
    pdf = pdf_service.generate_report_pdf(project, analysis, [])

    assert pdf.startswith(b"%PDF")
    sample_rows = tables[("Variant", "Required n", "Daily experiment traffic", "Duration (days)")]
    assert [row[1] for row in sample_rows] == [pdf_service._format_value(PLANNED_N)] * 2
    assert [row[2] for row in sample_rows] == ["10,000"] * 2
    assert [row[3] for row in sample_rows] == [
        pdf_service._format_value(PLANNED_DAYS)
    ] * 2


def test_history_summary_quotes_the_plan(
    sequential_calculation: dict[str, Any],
) -> None:
    summary = build_analysis_summary({"calculations": sequential_calculation})
    assert (
        summary["sample_size_per_variant"],
        summary["total_sample_size"],
        summary["estimated_duration_days"],
    ) == (PLANNED_N, PLANNED_TOTAL, PLANNED_DAYS)

    # An analysis stored before the sequential total and duration existed.
    older = {
        **sequential_calculation,
        "sequential_total_sample_size": None,
        "sequential_duration_days": None,
    }
    summary = build_analysis_summary({"calculations": older})
    assert (summary["sample_size_per_variant"], summary["estimated_duration_days"]) == (
        FIXED_N,
        FIXED_DAYS,
    )


def test_power_curve_rescales_with_the_alpha_the_size_was_computed_for() -> None:
    three_variants = {
        "metric_type": "continuous",
        "baseline_value": 100,
        "std_dev": 200,
        "mde_pct": 5,
        "traffic_split": [34, 33, 33],
        "variants_count": 3,
        "n_looks": 1,
    }
    at_80 = calculate_experiment_metrics(_calculation_payload(**three_variants))
    at_90 = calculate_experiment_metrics(
        _calculation_payload(**three_variants, power=0.9)
    )
    assert at_80["calculation_summary"]["alpha"] == 0.05
    assert at_80["calculation_summary"]["adjusted_alpha"] == 0.025
    exact = at_90["results"]["sample_size_per_variant"]
    assert exact == 39528

    svg = _render_power_curve_svg(at_80)
    plotted = {
        int(value.replace(",", ""))
        for value in re.findall(r'font-size="11">([\d,]+)</text>', svg)
    }
    assert at_80["results"]["sample_size_per_variant"] in plotted
    # With the nominal alpha the 90% point was 40,526, a thousand users off the calculator.
    assert min(abs(value - exact) for value in plotted) <= 2

    two_variants = calculate_experiment_metrics(_calculation_payload(n_looks=1))
    assert two_variants["calculation_summary"]["adjusted_alpha"] == 0.05


# Codex audit 2026-11-21 of ``9adadd2b`` (`.tmp/cc-briefs/audit-9adadd2b.out`): the PDF power
# curve was still a two-variant z-test at the nominal alpha, a calculation stored before
# ``adjusted_alpha`` existed kept the nominal-alpha curve in HTML, the fixed-horizon
# sensitivity grid stood unnamed next to the sequential plan in CSV / XLSX, and the cluster
# assumption of a sequential plan quoted the fixed-horizon number of clusters.

_THREE_VARIANTS: dict[str, Any] = {
    "metric_type": "continuous",
    "baseline_value": 100,
    "std_dev": 200,
    "mde_pct": 5,
    "traffic_split": [34, 33, 33],
    "variants_count": 3,
    "n_looks": 1,
}
_EXACT_AT_90 = 39528
_CURVE_LEVELS = [0.7, 0.8, 0.9, 0.95]


def _three_variant_project(
    calculation: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    project, analysis = _project_and_analysis(calculation)
    project["payload"]["setup"].update(traffic_split=[34, 33, 33], variants_count=3)
    project["payload"]["metrics"].update(
        metric_type="continuous", baseline_value=100, std_dev=200
    )
    analysis["report"]["experiment_design"] = {
        "variants": [{"name": "Control"}, {"name": "A"}, {"name": "B"}],
        "traffic_split": [34, 33, 33],
    }
    return project, analysis


def _stored_before_adjusted_alpha(calculation: dict[str, Any]) -> dict[str, Any]:
    summary = {
        key: value
        for key, value in calculation["calculation_summary"].items()
        if key != "adjusted_alpha"
    }
    return {**calculation, "calculation_summary": summary}


def test_pdf_power_curve_passes_through_the_computed_size() -> None:
    at_80 = calculate_experiment_metrics(_calculation_payload(**_THREE_VARIANTS))
    powers, points = pdf_service._build_power_curve_points(at_80)
    assert powers == _CURVE_LEVELS
    assert points[1] == at_80["results"]["sample_size_per_variant"]
    # As a two-variant z-test at the nominal alpha the 90% point was 33,624.
    assert abs(points[2] - _EXACT_AT_90) <= 2
    assert points == sorted(points) and len(set(points)) == 4

    # Whatever the plan was sized with, the curve passes through it.
    for overrides in (
        {"planned_test": "fisher_exact"},
        {"traffic_split": [70, 30]},
        {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02},
        {
            "metric_type": "continuous",
            "baseline_value": 100,
            "std_dev": 200,
            "planned_test": "mann_whitney",
        },
        {"metric_type": "count", "baseline_value": 0.4},
    ):
        calculation = calculate_experiment_metrics(
            _calculation_payload(n_looks=1, **overrides)
        )
        curve = pdf_service._build_power_curve_points(calculation)[1]
        assert curve[1] == calculation["results"]["sample_size_per_variant"], overrides

    # Without a recorded size there are no points to plot.
    assert pdf_service._build_power_curve_points({}) == ([], [])
    assert pdf_service._build_power_curve_points(
        {"results": {"sample_size_per_variant": 0}}
    ) == ([], [])


@pytest.mark.parametrize("power", [0.8654, 0.99999])
def test_exported_power_curves_include_the_configured_design(power: float) -> None:
    project, analysis = _design_export(n_looks=1, power=power, traffic_split=[4, 1])
    calculation = analysis["calculations"]
    size = calculation["results"]["sample_size_per_variant"]
    powers, sizes = pdf_service._build_power_curve_points(calculation)
    assert dict(zip(powers, sizes, strict=True)).get(power) == size
    chart_page = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages[2]
    assert f"Configured power {power:g}: n={size:,}" in " ".join(chart_page.extract_text().split())
    html = build_standalone_html(StandaloneExportRequest(
        project_name="Weighted split", calculation=calculation, design=analysis["report"]["experiment_design"],
    ))
    assert f"<title>{power} · n={size:,}</title>" in html


def test_calculate_endpoint_accepts_tost_power_near_one() -> None:
    power = 0.9999999999999999
    inputs = _calculation_payload(
        metric_type="continuous", baseline_value=45, std_dev=12,
        planned_test="tost", equivalence_margin_pct=5, power=power, n_looks=1,
    )
    response = TestClient(create_app()).post("/api/v1/calculate", json=inputs)
    assert response.status_code == 200, response.text
    calculation = response.json()
    assert calculation["calculation_summary"]["power"] == power
    assert calculation["results"]["sample_size_per_variant"] == 5618


@pytest.mark.parametrize(("metric", "method", "expected_n"), [
    ("binary", "z_test", 169443), ("binary", "fisher_exact", 169643),
    ("continuous", "z_test", 1283), ("continuous", "mann_whitney", 1344),
    ("ratio", "z_test", 1283), ("count", None, 189291),
])
def test_fixed_horizon_endpoint_sizes_small_alpha(metric: str, method: str | None, expected_n: int) -> None:
    # Inverting erfc(z / sqrt(2)) = 5e-18 gives z = 8.653371348921947.
    inputs = _calculation_payload(
        metric_type=metric, planned_test=method, alpha=1e-17, n_looks=1,
        variants_count=3, traffic_split=[1, 1, 1],
    )
    if metric in {"continuous", "ratio"}:
        inputs.update(baseline_value=45, std_dev=12)
    response = TestClient(create_app()).post("/api/v1/calculate", json=inputs)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["calculation_summary"]["adjusted_alpha"] == 5e-18
    assert body["results"]["sample_size_per_variant"] == expected_n


def test_saved_small_alpha_curve_in_pdf_and_html() -> None:
    project, analysis = _design_export(
        metric_type="continuous", baseline_value=45, std_dev=12, n_looks=1,
        variants_count=3, traffic_split=[1, 1, 1],
    )
    calculation = analysis["calculations"]
    calculation["calculation_summary"].update(alpha=1e-17, adjusted_alpha=5e-18)
    calculation["results"].update(sample_size_per_variant=1283, total_sample_size=3849)
    powers, sizes = pdf_service._build_power_curve_points(calculation)
    assert powers == [0.7, 0.8, 0.9, 0.95]
    assert sizes == [1199, 1283, 1405, 1509]
    page = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages[2]
    assert "Configured power 0.8: n=1,283" in " ".join(page.extract_text().split())
    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json={
        "project_name": "Small alpha", "calculation": calculation, "design": analysis["report"]["experiment_design"],
    })
    assert response.status_code == 200, response.text
    assert "<title>0.80 · n=1,283</title>" in response.text


def test_saved_tost_curve_keeps_the_configured_power_near_one() -> None:
    power = 0.9999999999999999
    project, analysis = _design_export(
        metric_type="continuous", baseline_value=45, std_dev=12,
        planned_test="tost", equivalence_margin_pct=5, n_looks=1,
    )
    calculation = analysis["calculations"]
    calculation["calculation_summary"]["power"] = power
    calculation["results"].update(sample_size_per_variant=5618, total_sample_size=11236, estimated_duration_days=2)

    powers, sizes = pdf_service._build_power_curve_points(calculation)
    assert powers == [0.7, 0.8, 0.9, 0.95, power]
    # Rescaling the rounded anchor approximates the independently computed minimum at each power.
    assert sizes == sorted(sizes)
    assert sizes[:-1] == pytest.approx([409, 488, 616, 740], abs=1)
    assert sizes[-1] == 5618
    chart_page = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages[2]
    assert f"Configured power {power}: n=5,618" in " ".join(chart_page.extract_text().split())

    response = TestClient(create_app()).post("/api/v1/export/html-standalone", json={
        "project_name": "Equivalence", "calculation": calculation, "design": analysis["report"]["experiment_design"],
    })
    assert response.status_code == 200, response.text
    assert f"<title>{power} · n=5,618</title>" in response.text


def test_pdf_with_an_unusable_curve_keeps_the_sensitivity_table() -> None:
    project, analysis = _design_export(n_looks=1)
    del analysis["calculations"]["calculation_summary"]["power"]
    chart_page = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages[2]
    chart_text = " ".join(chart_page.extract_text().split())
    assert "Power curve unavailable" in chart_text
    assert "rescaled from the computed size" not in chart_text
    assert "Required n (80% power)" in chart_text


def test_power_curves_of_a_calculation_stored_before_the_adjusted_alpha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    older = _stored_before_adjusted_alpha(
        calculate_experiment_metrics(_calculation_payload(**_THREE_VARIANTS))
    )
    assert "adjusted_alpha" not in older["calculation_summary"]

    # Without the design the nominal alpha is all there is: a thousand users off.
    assert pdf_service._build_power_curve_points(older)[1][2] == 40526
    assert abs(pdf_service._build_power_curve_points(older, 3)[1][2] - _EXACT_AT_90) <= 2
    # Two variants need no correction, and a stored per-comparison alpha is not divided again.
    assert pdf_service._build_power_curve_points(older, 2)[1][2] == 40526
    current = calculate_experiment_metrics(_calculation_payload(**_THREE_VARIANTS))
    assert (
        pdf_service._build_power_curve_points(current, 3)
        == pdf_service._build_power_curve_points(current)
    )

    def plotted_in(svg: str) -> set[int]:
        return {
            int(value.replace(",", ""))
            for value in re.findall(r'font-size="11">([\d,]+)</text>', svg)
        }

    assert 40526 in plotted_in(_render_power_curve_svg(older))
    for design in (
        {"traffic_split": [34, 33, 33]},
        {"variants": [{"name": "Control"}, {"name": "A"}, {"name": "B"}]},
    ):
        html = build_standalone_html(
            StandaloneExportRequest(
                project_name="Older", calculation=older, design=design
            )
        )
        assert min(abs(value - _EXACT_AT_90) for value in plotted_in(html)) <= 2, design

    from matplotlib.axes import Axes

    curves: list[list[int]] = []
    real_plot = Axes.plot

    def plot(self: Any, *args: Any, **kwargs: Any) -> Any:
        if len(args) >= 2 and list(args[0]) == _CURVE_LEVELS:
            curves.append([int(value) for value in args[1]])
        return real_plot(self, *args, **kwargs)

    monkeypatch.setattr(Axes, "plot", plot)
    project, analysis = _three_variant_project(older)
    assert pdf_service.generate_report_pdf(project, analysis, []).startswith(b"%PDF")
    assert len(curves) == 1
    assert curves[0][1] == older["results"]["sample_size_per_variant"]
    assert abs(curves[0][2] - _EXACT_AT_90) <= 2


def test_csv_and_xlsx_name_the_sensitivity_grid_as_fixed_horizon(
    sequential_calculation: dict[str, Any],
) -> None:
    note = "Computed without interim looks (fixed horizon)"
    project, analysis = _project_and_analysis(sequential_calculation)

    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    header = rows.index(["# Sensitivity Analysis"])
    end = rows.index([], header)
    grid = rows[header + 2 : end - 1]
    # The row of the current design quotes the fixed-horizon size beside the plan above.
    assert next(row for row in grid if float(row[0]) == 10.0)[1:3] == [
        str(FIXED_N),
        str(FIXED_DAYS),
    ]
    assert rows[2][1] == str(PLANNED_N)
    assert len(rows[end - 1]) == 1 and rows[end - 1][0].startswith(f"# {note}")

    workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
    sheet = [list(row) for row in workbook["Sensitivity"].iter_rows(values_only=True)]
    assert str(sheet[-1][0]).startswith(note)
    assert sheet[-2] == [None] * 5
    assert [FIXED_N, FIXED_DAYS] in [row[1:3] for row in sheet[1:-2]]

    # A fixed-horizon plan has one design, so nothing to tell apart.
    fixed = calculate_experiment_metrics(_calculation_payload(n_looks=1))
    project, analysis = _project_and_analysis(fixed)
    csv_text = export_project_report_to_csv(project, analysis)
    assert note not in csv_text
    workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
    last = list(workbook["Sensitivity"].iter_rows(values_only=True))[-1]
    assert isinstance(last[1], int)


def test_cluster_assumptions_name_the_planned_number_of_clusters() -> None:
    cluster = {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02}
    fixed = calculate_experiment_metrics(_calculation_payload(n_looks=1, **cluster))
    counted = [note for note in fixed["assumptions"] if "440 clusters" in note]
    assert len(counted) == 1 and "requiring about 440 clusters per arm" in counted[0]
    assert not any("group-sequential maximum" in note for note in fixed["assumptions"])

    sequential = calculate_experiment_metrics(_calculation_payload(**cluster))
    notes = [note for note in sequential["assumptions"] if "440 clusters" in note]
    assert len(notes) == 2
    assert notes[0] == counted[0]
    assert (
        "With 5 looks the experiment is planned for the group-sequential maximum of "
        "45,617 individuals per arm, about 457 clusters per arm; the 440 clusters above "
        "are the fixed-horizon count."
    ) == notes[1]

    # An individually randomized sequential plan has no clusters to count.
    plain = calculate_experiment_metrics(_calculation_payload())
    assert not any("clusters" in note for note in plain["assumptions"])


# Re-audit 2026-11-21 of ``12eab919`` (`.tmp/cc-briefs/audit-12eab919.out`): the shared curve
# rescaled an equivalence plan with the two-sided quantiles (384 users at 70% power where the
# calculator says 409), the PDF called the rescaled curve a power curve without saying it is
# an approximation, a client calculation with an alpha or a power at the edge of the unit
# interval failed the standalone export, and the note that names the sensitivity grid as
# fixed-horizon did not say that the grid is a plain z-test model.

_FIXED_HORIZON = "Computed without interim looks (fixed horizon)"
_EQUIVALENCE = "For equivalence testing, the saved equivalence margin determines the sample size at each power."
_COUNT = {"metric_type": "count", "baseline_value": 0.4}


def _design_export(**overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """A project whose stored design is the calculation payload, with its analysis."""
    payload = _calculation_payload(**overrides)
    project, analysis = _project_and_analysis(calculate_experiment_metrics(payload))
    design = project["payload"]
    for section, keys in {
        "metrics": ("metric_type", "baseline_value", "std_dev", "exposure_per_user", "planned_test", "equivalence_margin_pct"),
        "setup": ("traffic_split", "variants_count", "randomization_unit", "avg_cluster_size", "icc"),
        "constraints": ("holdout_fraction", "mutually_exclusive_experiments"),
    }.items():
        design.setdefault(section, {}).update(
            {key: payload[key] for key in keys if key in payload}
        )
    reported_design = analysis["report"]["experiment_design"]
    reported_design["traffic_split"] = payload["traffic_split"]
    for index in range(len(reported_design["variants"]), payload["variants_count"]):
        reported_design["variants"].append({"name": f"Treatment {index}"})
    return project, analysis


@pytest.mark.parametrize(("case", "spreadsheet_heading", "pdf_heading"), [
    ("z_test", "Average n per variant", "Average n per variant"),
    ("legacy", "Planned sample n", "Planned sample n"),
    ("fisher_exact", "Required N", "Required n"),
    ("cluster", "Required N", "Required n"),
    ("cluster_effect_only", "Required N", "Required n"),
    ("cluster_count_only", "Required N", "Required n"),
    ("report_method", "Average n per variant", "Average n per variant"),
    ("revision_method", "Average n per variant", "Average n per variant"),
    ("other_metric_revision", "Planned sample n", "Planned sample n"),
    ("reported_clusters", "Required N", "Required n"),
])
def test_saved_exports_label_sample_size_and_normalize_split_weights(
    case: str, spreadsheet_heading: str, pdf_heading: str,
) -> None:
    overrides: dict[str, Any] = {"planned_test": "fisher_exact"} if case == "fisher_exact" else {}
    if case.startswith("cluster") or case == "reported_clusters":
        overrides.update(randomization_unit="cluster", avg_cluster_size=20, icc=0.1)
    project, analysis = _design_export(n_looks=1, traffic_split=[4, 1], **overrides)
    calculations = analysis["calculations"]
    if case == "legacy":
        calculations["calculation_summary"].pop("planned_test")
    if case in ("report_method", "revision_method", "other_metric_revision"):
        del calculations["calculation_summary"]["planned_test"]
        project["payload"]["metrics"]["planned_test"] = "z_test"
        if case == "report_method":
            analysis["report"]["calculations"] = {"planned_test": "z_test"}
            project["payload"]["metrics"]["planned_test"] = "fisher_exact"
        if case == "other_metric_revision":
            project["payload"]["metrics"]["metric_type"] = "continuous"
    if case == "reported_clusters":
        analysis["report"]["calculations"] = {"clusters_per_variant": calculations.pop("clusters_per_variant")}
        calculations.pop("design_effect")
    if case == "cluster_effect_only":
        calculations.pop("clusters_per_variant")
    if case == "cluster_count_only":
        calculations.pop("design_effect")
    size = calculations["results"]["sample_size_per_variant"]

    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
    sheet = workbook["Summary"]
    pages = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages
    split_page = " ".join(pages[0].extract_text().split())
    sample_page = " ".join(pages[1].extract_text().split())

    assert [float(row[4]) for row in rows[2:4]] == [80, 20]
    assert [sheet[cell].value for cell in ("E5", "E6")] == [80, 20]
    assert "Control 80 Treatment 20" in split_page
    assert rows[1][1] == sheet["B4"].value == spreadsheet_heading
    assert pdf_heading in sample_page
    assert [int(row[1]) for row in rows[2:4]] == [size, size]
    assert [sheet[cell].value for cell in ("B5", "B6")] == [size, size]
    assert sample_page.count(f"{size:,}") == 2


@pytest.mark.parametrize("recorded_split", [[4, 1], [], [4, 1, 3], [0, 1]])
def test_weighted_sequential_downloads_describe_the_fixed_horizon_reference(recorded_split: list[int]) -> None:
    project, analysis = _design_export(traffic_split=[4, 1])
    analysis["report"]["experiment_design"]["traffic_split"] = recorded_split
    total = analysis["calculations"]["results"]["total_sample_size"]
    expected = f"{total:,} users in total"
    csv_rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
    pdf = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, [])))

    assert expected in csv_rows[4][0]
    assert expected in workbook["Summary"]["A8"].value
    assert expected in " ".join(pdf.pages[1].extract_text().split())
    heading = "Average n per variant" if recorded_split == [4, 1] else "Planned sample n"
    assert csv_rows[1][1] == workbook["Summary"]["B4"].value == heading
    assert heading in " ".join(pdf.pages[2].extract_text().split())


@pytest.mark.parametrize("missing_key", [False, True])
def test_saved_exports_respect_an_explicitly_empty_split(missing_key: bool) -> None:
    project, analysis = _design_export(n_looks=1, traffic_split=[4, 1])
    design = analysis["report"]["experiment_design"]
    if missing_key:
        del design["traffic_split"]
    else:
        design["traffic_split"] = []

    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    sheet = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))["Summary"]
    pages = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages
    split_page = " ".join(pages[0].extract_text().split())
    grid, _ = pdf_service._build_sensitivity_grid(project["payload"], analysis)

    assert [row[4] for row in rows[2:4]] == (["80.0", "20.0"] if missing_key else ["", ""])
    assert [sheet[cell].value for cell in ("E5", "E6")] == ([80, 20] if missing_key else [None, None])
    assert ("Control 80 Treatment 20" if missing_key else "Control - Treatment -") in split_page
    assert bool(grid) == missing_key


@pytest.mark.parametrize("overrides", [
    {
        "traffic_split": [55, 30, 15], "variants_count": 3, "holdout_fraction": 0.4,
        "randomization_unit": "cluster", "avg_cluster_size": 25, "icc": 0.1,
    },
    {"planned_test": "fisher_exact", "baseline_value": 0.7, "traffic_split": [70, 30], "n_looks": 1},
    {
        "metric_type": "continuous", "baseline_value": 100, "std_dev": 20,
        "planned_test": "mann_whitney", "n_looks": 1,
    },
    {
        "metric_type": "continuous", "baseline_value": 45, "std_dev": 12,
        "planned_test": "tost", "equivalence_margin_pct": 5, "n_looks": 1,
    },
])
def test_sensitivity_csv_uses_fixed_horizon_sizing_with_the_saved_test(overrides: dict[str, Any]) -> None:
    project, analysis = _design_export(**overrides)
    expectations = {}
    for effect in (5.0, 10.0, 15.0, 20.0):
        expected = []
        for power in (0.8, 0.9):
            inputs = _calculation_payload(**overrides) | {"mde_pct": effect, "power": power, "n_looks": 1}
            result = calculate_experiment_metrics(inputs)["results"]
            expected.extend((result["sample_size_per_variant"], result["estimated_duration_days"]))
        expectations[effect] = expected
    assert _grid_rows(project, analysis) == expectations


def _grid_rows(project: dict[str, Any], analysis: dict[str, Any]) -> dict[float, list[int]]:
    """The sensitivity grid of the CSV export: effect size -> n and days at 80% and 90%."""
    rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
    header = rows.index(["# Sensitivity Analysis"])
    section = rows[header + 2 : rows.index([], header)]
    return {
        float(row[0]): [int(value) for value in row[1:]]
        for row in section
        if not row[0].startswith("# ")
    }


def _direct_sizes(**overrides: Any) -> list[int]:
    return [
        calculate_experiment_metrics(
            _calculation_payload(n_looks=1, power=power, **overrides)
        )["results"]["sample_size_per_variant"]
        for power in _CURVE_LEVELS
    ]


@pytest.mark.parametrize("method_source", ["report", "revision"])
def test_saved_pdf_uses_the_recovered_equivalence_method_for_the_curve(method_source: str, monkeypatch) -> None:
    from matplotlib.axes import Axes

    inputs = {
        "metric_type": "continuous", "baseline_value": 45, "std_dev": 12,
        "planned_test": "tost", "equivalence_margin_pct": 5,
    }
    project, analysis = _design_export(n_looks=1, **inputs)
    del analysis["calculations"]["calculation_summary"]["planned_test"]
    if method_source == "report":
        analysis["report"]["calculations"] = {"planned_test": "tost"}
        project["payload"]["metrics"]["planned_test"] = "z_test"
    points = {}
    plot = Axes.plot

    def record(axis, powers, sizes, **kwargs):
        points.update(zip(powers, sizes, strict=True))
        return plot(axis, powers, sizes, **kwargs)

    monkeypatch.setattr(Axes, "plot", record)
    pages = PdfReader(BytesIO(pdf_service.generate_report_pdf(project, analysis, []))).pages
    expected = calculate_experiment_metrics(_calculation_payload(n_looks=1, power=0.7, **inputs))
    assert points[0.7] == pytest.approx(expected["results"]["sample_size_per_variant"], abs=2)
    assert "Planned test: TOST" in pages[0].extract_text()


def test_power_curve_follows_the_planned_test() -> None:
    equivalence = {
        "metric_type": "continuous",
        "baseline_value": 45,
        "std_dev": 12,
        "mde_pct": 5,
        "planned_test": "tost",
        "equivalence_margin_pct": 5,
    }
    tolerance = {
        # Closed forms in the same two quantiles: a user or two in several thousand for
        # these designs. Not exact in general: the binary size weighs the two quantiles with
        # different variances, which the rescaling does not follow.
        "z-test": ({}, 5e-4),
        "three variants": (_THREE_VARIANTS, 5e-4),
        "mann-whitney": (
            {
                "metric_type": "continuous",
                "baseline_value": 100,
                "std_dev": 200,
                "planned_test": "mann_whitney",
            },
            5e-4,
        ),
        "cluster": (
            {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02},
            5e-4,
        ),
        # The size is the smallest n whose exact power reaches the target: within a user or
        # two of the closed form. With the two-sided quantiles the 70% point was 6% low.
        "equivalence": (equivalence, 5e-3),
        "equivalence, three variants": (
            {**equivalence, "traffic_split": [34, 33, 33], "variants_count": 3},
            5e-3,
        ),
        # Exact tests: the normal quantiles are an approximation away from the computed size.
        "fisher": ({"planned_test": "fisher_exact"}, 1e-2),
        "poisson": ({"metric_type": "count", "baseline_value": 0.4}, 1e-2),
    }
    for name, (overrides, limit) in tolerance.items():
        overrides = {key: value for key, value in overrides.items() if key != "n_looks"}
        direct = _direct_sizes(**overrides)
        computed = calculate_experiment_metrics(_calculation_payload(n_looks=1, **overrides))
        curve = pdf_service._build_power_curve_points(computed)[1]
        assert curve[1] == direct[1], name
        worst = max(abs(point - exact) / exact for point, exact in zip(curve, direct, strict=True))
        assert worst <= limit, (name, curve, direct)

    assert _direct_sizes(**equivalence)[0] == 409


@pytest.mark.parametrize(("alpha", "margin"), [(0.05, 50), (0.95, 5)])
def test_tost_power_curve_respects_the_two_user_minimum(alpha: float, margin: float) -> None:
    inputs = {
        "metric_type": "continuous", "baseline_value": 100, "std_dev": 10,
        "planned_test": "tost", "equivalence_margin_pct": margin, "alpha": alpha,
    }
    plan = calculate_experiment_metrics(_calculation_payload(n_looks=1, power=0.95, **inputs))
    powers, sizes = pdf_service._build_power_curve_points(plan)
    assert powers == _CURVE_LEVELS
    assert sizes == _direct_sizes(**inputs) == [2, 2, 2, 2]
    assert _render_power_curve_svg(plan).count("· n=2</title>") == 4


def test_power_curve_preserves_the_configured_integer_above_float_precision() -> None:
    size = 2**53 + 1
    plan = {"calculation_summary": {"alpha": 0.05, "power": 0.8}, "results": {"sample_size_per_variant": size}}
    assert pdf_service._build_power_curve_points(plan)[1][1] == size
    assert f"<title>0.80 · n={size:,}</title>" in _render_power_curve_svg(plan)


def test_power_curve_of_an_unusable_client_calculation_is_left_out() -> None:
    results = {"sample_size_per_variant": 100}
    unusable: list[dict[str, Any]] = [
        {"calculation_summary": {"alpha": 0, "power": 0.8}, "results": results},
        {"calculation_summary": {"alpha": 0.05, "power": 1.0}, "results": results},
        {"calculation_summary": {"alpha": 0.05, "power": "0.8"}, "results": results},
        {"calculation_summary": [0.05, 0.8], "results": results},
        {"calculation_summary": {"alpha": 0.05, "power": 0.8}, "results": [100]},
        {"calculation_summary": {"alpha": 0.05, "power": 0.8}, "results": {}},
        # The saved size is finite but extrapolating it to 95% power would overflow.
        {"calculation_summary": {"alpha": 0.05, "power": 0.5}, "results": {"sample_size_per_variant": 10**308}},
    ]
    for calculation in unusable:
        assert _render_power_curve_svg(calculation) == "", calculation
        assert pdf_service._build_power_curve_points(calculation) == ([], []), calculation

    small_alpha = {"calculation_summary": {"alpha": 1e-20, "power": 0.8}, "results": results}
    assert pdf_service._build_power_curve_points(small_alpha)[1][1] == 100
    assert "<title>0.80 · n=100</title>" in _render_power_curve_svg(small_alpha)

    # A valid configured power near one keeps its own point alongside the four standard ones.
    near_one = {"calculation_summary": {"alpha": 0.05, "power": 0.99999}, "results": results}
    svg = _render_power_curve_svg(near_one)
    assert len(re.findall(r'font-size="11">([\d,]+)</text>', svg)) == 5
    html = build_standalone_html(
        StandaloneExportRequest(project_name="Edge", calculation=near_one, design={})
    )
    assert "Power Curve Approximation" in html


def test_pdf_distinguishes_the_power_curve_approximation_from_equivalence_sizing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

    written: list[str] = []
    titles: list[str] = []
    real_text = Figure.text
    real_title = Axes.set_title

    def text(self: Any, x: float, y: float, s: str, *args: Any, **kwargs: Any) -> Any:
        written.append(" ".join(str(s).split()))
        return real_text(self, x, y, s, *args, **kwargs)

    def set_title(self: Any, label: str, *args: Any, **kwargs: Any) -> Any:
        titles.append(label)
        return real_title(self, label, *args, **kwargs)

    monkeypatch.setattr(Figure, "text", text)
    monkeypatch.setattr(Axes, "set_title", set_title)

    def captions(**overrides: Any) -> list[str]:
        written.clear()
        titles.clear()
        project, analysis = _design_export(**overrides)
        assert pdf_service.generate_report_pdf(project, analysis, []).startswith(b"%PDF")
        assert titles == ["Power Curve (approximation)"]
        return [line for line in written if "rescaled from the computed size" in line]

    plain = captions(n_looks=1)
    assert len(plain) == 1 and "simplified model" not in plain[0]
    assert "Planned test: Two-sided z-test" in written

    cluster = {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02}
    assert captions(**cluster) == plain
    equivalence = captions(
        metric_type="continuous", baseline_value=45, std_dev=12, planned_test="tost",
        equivalence_margin_pct=5, n_looks=1,
    )
    assert len(equivalence) == 1 and _EQUIVALENCE in equivalence[0]
    assert "Planned test: TOST (two one-sided tests for equivalence)" in written


def test_csv_and_xlsx_explain_interim_looks_and_equivalence_sizing() -> None:
    cluster = {"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02}

    def notes(**overrides: Any) -> tuple[list[str], list[str]]:
        project, analysis = _design_export(**overrides)
        rows = list(csv.reader(StringIO(export_project_report_to_csv(project, analysis))))
        header = rows.index(["# Sensitivity Analysis"])
        section = rows[header + 2 : rows.index([], header)]
        in_csv = [row[0][2:] for row in section if row[0].startswith("# ")]
        workbook = load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
        sheet = list(workbook["Sensitivity"].iter_rows(values_only=True))
        in_xlsx = [str(row[0]) for row in sheet[1:] if isinstance(row[0], str)]
        return in_csv, in_xlsx

    assert notes(n_looks=1, traffic_split=[70, 30], **cluster) == ([], [])
    in_csv, in_xlsx = notes(**cluster)
    assert len(in_csv) == 1 and in_csv[0].startswith(_FIXED_HORIZON)
    assert in_csv == in_xlsx
    assert notes(
        metric_type="continuous", baseline_value=45, std_dev=12, planned_test="tost",
        equivalence_margin_pct=5, n_looks=1,
    ) == ([_EQUIVALENCE], [_EQUIVALENCE])


# Third audit, 2026-11-21, of ``3ab126b6`` (`.tmp/cc-briefs/audit-fix2.out`): the grid sized a
# ratio and a count metric with the binary formula, so the project exports of such a design
# failed for a baseline of one or more ("baseline_rate must be between 0 and 1") and meant
# nothing below it; its durations left out the traffic a holdout takes (3 days next to a plan
# of 6); a design effect of exactly one was reported as a different size; and a client
# calculation whose summary is a list still failed the standalone export in the builder.


@pytest.mark.parametrize("method", ["z_test", "fisher_exact"])
def test_sensitivity_export_keeps_feasible_uplifts_near_full_conversion(method: str) -> None:
    project, analysis = _design_export(
        n_looks=1, baseline_value=0.9999999999999999, mde_pct=4e-15, planned_test=method,
    )
    grid = _grid_rows(project, analysis)
    assert sorted(grid) == [4e-15, 6e-15, 8e-15]
    assert grid[4e-15][0] == analysis["calculations"]["results"]["sample_size_per_variant"]
    assert grid[4e-15][0] > grid[6e-15][0] > grid[8e-15][0] > 0


def test_sensitivity_grid_sizes_a_ratio_or_count_design_with_its_own_formula() -> None:
    designs: dict[str, tuple[dict[str, Any], int | None]] = {
        "count, four events per user": ({"metric_type": "count", "baseline_value": 4}, 412),
        "count below one": (_COUNT, 4118),
        "count with exposure": ({**_COUNT, "exposure_per_user": 3.0}, None),
        "ratio above one": ({"metric_type": "ratio", "baseline_value": 4, "std_dev": 6}, 3532),
        "ratio below one": (
            {"metric_type": "ratio", "baseline_value": 0.4, "std_dev": 0.6},
            3532,
        ),
    }
    for name, (overrides, size) in designs.items():
        project, analysis = _design_export(n_looks=1, **overrides)
        results = analysis["calculations"]["results"]
        if size is not None:
            assert results["sample_size_per_variant"] == size, name
        # The row of the design's own effect is the design, at 80% power.
        grid = _grid_rows(project, analysis)
        assert grid[10.0][:2] == [
            results["sample_size_per_variant"],
            results["estimated_duration_days"],
        ], name
        assert grid[10.0][2] > grid[10.0][0], name
        assert not any(
            "The grid is a simplified model" in str(cell)
            for row in csv.reader(StringIO(export_project_report_to_csv(project, analysis)))
            for cell in row
        ), name
        assert load_workbook(BytesIO(export_project_report_to_xlsx(project, analysis)))
        assert pdf_service.generate_report_pdf(project, analysis, []).startswith(b"%PDF"), name

    exposure = _design_export(n_looks=1, **_COUNT, exposure_per_user=3.0)[1]["calculations"]
    assert exposure["results"]["sample_size_per_variant"] < 4118


def test_sensitivity_grid_durations_count_the_traffic_a_holdout_leaves() -> None:
    project, analysis = _design_export(n_looks=1)
    assert _grid_rows(project, analysis)[10.0][:2] == [FIXED_N, FIXED_DAYS]

    for constraint in ({"holdout_fraction": 0.5}, {"mutually_exclusive_experiments": 2}):
        project, analysis = _design_export(n_looks=1, **constraint)
        results = analysis["calculations"]["results"]
        assert results["sample_size_per_variant"] == FIXED_N
        assert results["estimated_duration_days"] == 2 * FIXED_DAYS
        assert _grid_rows(project, analysis)[10.0][:2] == [FIXED_N, 2 * FIXED_DAYS], constraint

    # A stored design whose constraints cannot be read keeps the full traffic.
    project["payload"]["constraints"] = {"holdout_fraction": "half"}
    analysis["calculations"]["results"].pop("mutually_exclusive_experiments")
    assert _grid_rows(project, analysis)[10.0][:2] == [FIXED_N, FIXED_DAYS]
    assert "Sensitivity durations use the full eligible traffic" in export_project_report_to_csv(project, analysis)


def test_standalone_html_reads_a_part_of_another_type_as_absent() -> None:
    results = {"sample_size_per_variant": 100}
    odd: list[dict[str, Any]] = [
        {"calculation_summary": [0.05, 0.8], "results": results},
        {"calculation_summary": {"alpha": 0.05, "power": 0.8}, "results": [100]},
        {"calculation_summary": "x", "results": "y", "assumptions": None, "warnings": [1, "w"]},
        {"calculation_summary": None, "results": None, "assumptions": "one", "warnings": {}},
    ]
    for calculation in odd:
        html = build_standalone_html(
            StandaloneExportRequest(project_name="Edge", calculation=calculation, design={})
        )
        assert "Power Curve Approximation" not in html, calculation
        assert ('<div class="metric-value">100</div>' in html) == (
            calculation["results"] is results
        ), calculation
