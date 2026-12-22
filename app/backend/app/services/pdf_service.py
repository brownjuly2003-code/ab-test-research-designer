from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from textwrap import fill
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.font_manager import fontManager

from app.backend.app.i18n import translate
from app.backend.app.services.calculations_service import (
    allocated_traffic_fraction,
    binary_sensitivity_candidates,
    calculate_experiment_metrics,
    default_planned_test,
    planned_design_size,
    power_curve_sample_sizes,
)
from app.backend.app.services.design_service import (
    guardrail_detectable_mde,
    recorded_sizing_fields,
    report_daily_traffic,
    report_sample_size_label,
    report_traffic_percentages,
    report_traffic_split,
    saved_sensitivity_parameters,
)

PAGE_SIZE = (8.27, 11.69)
_DEVANAGARI_FAMILY = "Noto Sans Devanagari"
for _weight in ("Regular", "Bold"):
    fontManager.addfont(Path(__file__).with_name("fonts") / f"NotoSansDevanagari-{_weight}.ttf")
_PLANNED_TEST_LABELS = {
    "z_test": "Two-sided z-test",
    "fisher_exact": "Fisher's exact test",
    "mann_whitney": "Mann–Whitney U test",
    "poisson_rate": "Poisson rate test",
    "tost": "TOST (two one-sided tests for equivalence)",
}


def _format_timestamp(value: str | None) -> str:
    if not value:
        return "Not recorded"
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _format_value(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value.is_integer():
            return f"{int(value):,}"
        short = f"{value:.2f}"
        return short if float(short) == value else str(value)
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "-"
    return str(value)


def _format_guardrail_mde(guardrail: dict[str, object]) -> str:
    value = _format_value(guardrail_detectable_mde(guardrail))
    if guardrail.get("detectable_mde_pp") is not None:
        unit = translate("report.guardrails.percentage_points", language="en")
        return f"{value} {unit}"
    return value


def _save_page(pdf: PdfPages, fig: Figure) -> None:
    """Render report fields as literal text and preserve the chart's tick formatting."""
    try:
        texts = list(fig.texts)
        for axis in fig.axes:
            texts.extend(axis.texts)
            for table in axis.tables:
                texts.extend(cell.get_text() for cell in table.get_celld().values())
        for text in texts:
            text.set_fontfamily([*text.get_fontfamily(), _DEVANAGARI_FAMILY])
            text.set_parse_math(False)
        pdf.savefig(fig)  # type: ignore[no-untyped-call]  # Matplotlib lacks PdfPages stubs.
    finally:
        plt.close(fig)


def _page_title(fig: Figure, title: str, subtitle: str) -> None:
    fig.text(0.07, 0.965, title, fontsize=20, fontweight="bold", color="#0f172a")
    fig.text(0.07, 0.943, subtitle, fontsize=9, color="#64748b")
    fig.text(0.93, 0.943, "AB Test Research Designer", fontsize=9, color="#64748b", ha="right")


def _render_table(axis: Axes, rows: list[list[str]], headers: list[str], *, font_size: int = 9) -> None:
    axis.axis("off")
    if not rows:
        axis.text(0.0, 0.5, "No data available.", fontsize=10, color="#64748b", va="center")
        return
    table = axis.table(cellText=rows, colLabels=headers, loc="center", cellLoc="left", colLoc="left")
    table.auto_set_font_size(False)
    table.set_fontsize(font_size)
    table.scale(1, 1.4)
    for (row_index, _col_index), cell in table.get_celld().items():
        cell.set_edgecolor("#dbe4ea")
        if row_index == 0:
            cell.set_facecolor("#e2f5f2")
            cell.set_text_props(weight="bold", color="#0f172a")
        else:
            cell.set_facecolor("#ffffff")


def _warning_lines(calculations: dict[str, Any]) -> list[str]:
    warnings = calculations.get("warnings", [])
    lines: list[str] = []
    for warning in warnings:
        if not isinstance(warning, dict):
            continue
        code = str(warning.get("code", "warning"))
        message = str(warning.get("message", ""))
        lines.append(f"{code}: {message}".strip(": "))
    return lines or ["No deterministic warnings recorded."]


def _recommendation_lines(analysis: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    advice = analysis.get("advice", {})
    advice_payload = advice.get("advice") if isinstance(advice, dict) else None
    if isinstance(advice_payload, dict):
        for key in (
            "brief_assessment",
            "key_risks",
            "design_improvements",
            "metric_recommendations",
            "interpretation_pitfalls",
            "additional_checks",
        ):
            value = advice_payload.get(key)
            if isinstance(value, list):
                lines.extend(str(item) for item in value if str(item).strip())
            elif value:
                lines.append(str(value))
    report = analysis.get("report", {})
    recommendations = report.get("recommendations", {}) if isinstance(report, dict) else {}
    if isinstance(recommendations, dict):
        for key in ("before_launch", "during_test", "after_test"):
            value = recommendations.get(key, [])
            if isinstance(value, list):
                lines.extend(str(item) for item in value if str(item).strip())
    return lines or ["No recommendations recorded."]


def _revision_lines(revisions: list[dict[str, Any]]) -> list[str]:
    if not revisions:
        return ["No saved revisions recorded."]
    lines: list[str] = []
    for revision in revisions[:8]:
        source = str(revision.get("source", "revision")).replace("_", " ")
        created_at = _format_timestamp(str(revision.get("created_at", "")))
        project_name = revision.get("payload", {}).get("project", {}).get("project_name")
        lines.append(f"{created_at} | {source} | {project_name or '-'}")
    return lines


def _candidate_mde_values(current_mde: float) -> list[float]:
    # Scale the entered percentage without rounding small effects to zero or
    # introducing binary floating-point artifacts in the exported labels.
    mde = Decimal(str(current_mde))
    candidates = (max(Decimal(1), mde / 2), mde, mde * Decimal("1.5"), mde * 2)
    return sorted({float(value) for value in candidates if value > 0})


def _build_sensitivity_grid(
    design_payload: dict[str, Any], analysis: dict[str, Any],
) -> tuple[list[dict[str, object]], list[str]]:
    """Size each exported scenario from the saved design without interim looks."""
    calculations = analysis.get("calculations", {})
    summary = calculations.get("calculation_summary", {})
    results = calculations.get("results", {})
    metrics = design_payload.get("metrics", {})
    setup = design_payload.get("setup", {})
    parameters = saved_sensitivity_parameters(design_payload, analysis)
    if parameters is None:
        return [], ["incomplete_grid_note"]

    metric_type = summary.get("metric_type") or metrics.get("metric_type", "binary")
    if metric_type != metrics.get("metric_type"):
        metrics = {}
    std_dev = metrics.get("std_dev")
    if (metric_type in ("continuous", "ratio") and not std_dev) or (metric_type == "count" and not metrics):
        return [], ["incomplete_grid_note"]

    try:
        fraction = allocated_traffic_fraction(parameters["holdout_fraction"], parameters["mutually_exclusive_experiments"])
        valid_allocation = 0 < fraction <= 1
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        valid_allocation = False
    notes: list[str] = []
    if not valid_allocation:
        parameters.update(holdout_fraction=None, mutually_exclusive_experiments=None)
        notes.append("invalid_traffic_grid_note")

    baseline = float(summary.get("baseline_value", metrics.get("baseline_value", 0.01)))
    current_mde = float(summary.get("mde_pct", metrics.get("mde_pct", 5.0)))
    effective_daily_traffic = results.get("effective_daily_traffic")

    sizing_inputs = {
        **parameters,
        "metric_type": metric_type,
        "baseline_value": baseline,
        "std_dev": std_dev,
        "exposure_per_user": metrics.get("exposure_per_user"),
        "alpha": summary.get("alpha", metrics.get("alpha", 0.05)),
        # The saved effective traffic already includes the audience share.
        "expected_daily_traffic": effective_daily_traffic or setup.get("expected_daily_traffic", 1),
        "audience_share_in_test": 1.0 if effective_daily_traffic else setup.get("audience_share_in_test", 1.0),
        "n_looks": 1,
    }
    rows: list[dict[str, object]] = []
    incomplete = False
    candidates = _candidate_mde_values(current_mde)
    if metric_type == "binary":
        candidates = binary_sensitivity_candidates(baseline, current_mde, candidates)
    for mde in candidates:
        row: dict[str, object] = {"effect_size": mde}
        for power in (0.8, 0.9):
            try:
                cell = calculate_experiment_metrics({**sizing_inputs, "mde_pct": mde, "power": power})["results"]
            except (TypeError, ValueError, OverflowError, ZeroDivisionError):
                incomplete = True
                continue
            row[f"n_{int(power * 100)}"] = cell["sample_size_per_variant"]
            row[f"days_{int(power * 100)}"] = cell["estimated_duration_days"]
        if len(row) > 1:
            rows.append(row)

    if incomplete or not rows:
        notes.append("incomplete_grid_note")
    if rows and parameters["planned_test"] == "tost":
        notes.append("equivalence_grid_note")
    return rows, notes


def _build_power_curve_points(
    calculations: dict[str, Any], variants_count: int | None = None
) -> tuple[list[float], list[int]]:
    """The fixed-horizon size at the reference powers and the saved plan's exact power.

    Rescaled from the size the analysis computed. The points used to be computed again as a
    two-variant z-test at the nominal alpha, so the curve of a three-variant, unequal-split,
    cluster or non-z-test design did not pass through its own plan.
    """
    summary = calculations.get("calculation_summary")
    power = summary.get("power") if isinstance(summary, dict) else None
    if isinstance(power, bool) or not isinstance(power, (int, float)) or not 0 < power < 1:
        return [], []
    powers = sorted({0.7, 0.8, 0.9, 0.95, power})
    points = power_curve_sample_sizes(calculations, powers, variants_count=variants_count)
    return (powers, points) if points is not None else ([], [])


def generate_report_pdf(
    project: dict[str, Any], analysis: dict[str, Any], revisions: list[dict[str, Any]],
) -> bytes:
    payload = project.get("payload", {})
    calculations = analysis.get("calculations", {})
    report = analysis.get("report", {})
    setup = payload.get("setup", {})
    metrics = payload.get("metrics", {})
    summary = calculations.get("calculation_summary", {})
    metric_type = summary.get("metric_type") or metrics.get("metric_type")
    sizing = recorded_sizing_fields(calculations, report.get("calculations", {}), metrics)
    planned_test = sizing["planned_test"] or default_planned_test(metric_type)
    planned_test_label = _PLANNED_TEST_LABELS.get(planned_test or "", "Not recorded")
    experiment_design = report.get("experiment_design", {})
    variants = experiment_design.get("variants", [])
    traffic_split = report_traffic_split(experiment_design, setup)
    traffic_percentages = report_traffic_percentages(traffic_split)
    sample_size_key = report_sample_size_label(sizing, traffic_split)
    sample_size_heading = (
        "Required n" if sample_size_key == "required_n" else translate(f"export.project.{sample_size_key}", language="en")
    )
    sensitivity_rows, sensitivity_notes = _build_sensitivity_grid(payload, analysis)
    mde_pct = summary.get("mde_pct")
    mde_label = str(mde_pct).removesuffix(".0") if mde_pct is not None else "-"
    powers, sample_sizes = _build_power_curve_points(
        {**calculations, "calculation_summary": {**summary, "planned_test": planned_test}}, len(traffic_split)
    )
    buffer = BytesIO()

    with PdfPages(buffer) as pdf:
        summary_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(summary_fig, "Experiment Summary", f"Generated {_format_timestamp(datetime.now(UTC).isoformat())}")
        summary_fig.text(0.07, 0.90, f"Project: {project.get('project_name', '-')}", fontsize=13, fontweight="bold")
        summary_fig.text(0.07, 0.875, fill(f"Hypothesis: {payload.get('hypothesis', {}).get('hypothesis_statement', '-')}", 95), fontsize=10)
        summary_fig.text(0.07, 0.84, f"Created: {_format_timestamp(project.get('created_at'))}", fontsize=10)
        summary_fig.text(0.07, 0.815, f"Metric type: {metric_type or '-'}", fontsize=10)
        summary_fig.text(0.07, 0.79, f"Primary metric: {metrics.get('primary_metric_name', '-')}", fontsize=10)
        summary_fig.text(0.07, 0.765, f"MDE: {mde_label}%", fontsize=10)
        summary_fig.text(0.07, 0.74, f"Planned test: {planned_test_label}", fontsize=10)
        variant_axis = summary_fig.add_axes((0.07, 0.12, 0.86, 0.54))
        variant_rows = [
            [
                str(variant.get("name", f"Variant {index + 1}")),
                _format_value(traffic_percentages[index] if index < len(traffic_percentages) else "-"),
            ]
            for index, variant in enumerate(variants)
        ]
        _render_table(variant_axis, variant_rows, ["Variant", "Traffic split %"])
        _save_page(pdf, summary_fig)

        results_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(results_fig, "Sample Size Results", "Required sample, traffic, and guardrail detectability")
        sample_axis = results_fig.add_axes((0.07, 0.58, 0.86, 0.28))
        fixed_results = calculations.get("results", {})
        daily_traffic = report_daily_traffic(fixed_results)
        try:
            planned = planned_design_size(calculations)
        except (KeyError, TypeError):
            planned = {
                "sequential": False,
                "sample_size_per_variant": fixed_results.get("sample_size_per_variant"),
                "estimated_duration_days": fixed_results.get("estimated_duration_days"),
            }
        sample_rows = [
            [
                str(variant.get("name", f"Variant {index + 1}")),
                _format_value(planned["sample_size_per_variant"]),
                _format_value(daily_traffic),
                _format_value(planned["estimated_duration_days"]),
            ]
            for index, variant in enumerate(variants)
        ]
        _render_table(
            sample_axis, sample_rows, ["Variant", sample_size_heading, "Daily experiment traffic", "Duration (days)"]
        )
        if planned["sequential"]:
            boundaries = calculations.get("sequential_boundaries")
            look_count = f" with {len(boundaries)} looks" if isinstance(boundaries, list) and len(boundaries) >= 2 else ""
            fixed_sample = f"{_format_value(fixed_results.get('sample_size_per_variant'))} per variant"
            if len(set(traffic_split)) != 1:
                fixed_sample = f"{_format_value(fixed_results.get('total_sample_size'))} users in total"
            results_fig.text(
                0.07,
                0.50,
                fill(
                    f"Group-sequential plan{look_count}: required n and "
                    "duration are the maximum of the sequential design. Fixed-horizon design: "
                    f"{fixed_sample}, "
                    f"{_format_value(fixed_results.get('estimated_duration_days'))} days; the "
                    "sensitivity table and the power curve below are fixed-horizon.",
                    110,
                ),
                fontsize=9,
                va="top",
            )
        results_fig.text(
            0.07,
            0.53,
            "Power settings: "
            f"alpha={_format_value(calculations.get('calculation_summary', {}).get('alpha'))}, "
            f"power={_format_value(calculations.get('calculation_summary', {}).get('power'))}, "
            f"MDE={mde_label}%",
            fontsize=10,
        )
        guardrail_axis = results_fig.add_axes((0.07, 0.12, 0.86, 0.33))
        guardrail_rows = [
            [
                str(item.get("name", "-")),
                _format_guardrail_mde(item),
                "Tracked" if item.get("note") else "Pending",
            ]
            for item in report.get("guardrail_metrics", [])
        ]
        _render_table(guardrail_axis, guardrail_rows, ["Guardrail", "Detectable MDE", "Status"])
        _save_page(pdf, results_fig)

        chart_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(chart_fig, "Power Curve", "Power curve plus a compact sensitivity table")
        chart_axis = chart_fig.add_axes((0.10, 0.55, 0.80, 0.28))
        chart_notes = []
        if powers:
            chart_axis.plot(powers, sample_sizes, marker="o", linewidth=2.5, color="#0f766e")
            power = summary["power"]
            size = fixed_results["sample_size_per_variant"]
            chart_axis.scatter(power, size, color="#0f172a", zorder=3, label=f"Configured power {power}: n={size:,}")
            chart_axis.legend(fontsize=9)
            chart_axis.set_title("Power Curve (approximation)", fontsize=12)
            chart_axis.set_xlabel("Power target")
            chart_axis.set_ylabel("Sample size / variant" if sample_size_key == "required_n" else sample_size_heading)
            chart_axis.grid(True, linestyle="--", linewidth=0.6, alpha=0.35)
            chart_notes.append(
                "Sizes at the other power levels are rescaled from the computed size with normal "
                "quantiles: an approximation, coarser for exact tests."
            )
        else:
            chart_axis.set_axis_off()
            chart_axis.text(0.5, 0.5, "Power curve unavailable for the saved calculation.", ha="center", va="center")
        chart_notes.extend(translate(f"export.project.{note}", language="en") for note in sensitivity_notes)
        chart_fig.text(0.07, 0.485, fill(" ".join(chart_notes), 125), fontsize=8.5, va="top")
        sensitivity_axis = chart_fig.add_axes((0.07, 0.12, 0.86, 0.30))
        sensitivity_table_rows = [
            [
                f"{row['effect_size']}%",
                _format_value(row.get("n_80")),
                _format_value(row.get("n_90")),
            ]
            for row in sensitivity_rows
        ]
        _render_table(
            sensitivity_axis,
            sensitivity_table_rows,
            ["Effect size", "Required n (80% power)", "Required n (90% power)"],
        )
        _save_page(pdf, chart_fig)

        warning_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(warning_fig, "Warnings & Recommendations", "Warnings, analyst guidance, and recent revision history")
        warning_axis = warning_fig.add_axes((0.07, 0.08, 0.40, 0.80))
        recommendation_axis = warning_fig.add_axes((0.53, 0.08, 0.40, 0.80))
        for axis in (warning_axis, recommendation_axis):
            axis.axis("off")
        warning_axis.text(0.0, 0.98, "Warnings", fontsize=12, fontweight="bold", va="top")
        for index, line in enumerate(_warning_lines(calculations)):
            warning_axis.text(0.0, 0.92 - (index * 0.06), fill(f"- {line}", 42), fontsize=9.5, va="top")
        warning_axis.text(0.0, 0.48, "Revision history", fontsize=12, fontweight="bold", va="top")
        for index, line in enumerate(_revision_lines(revisions)):
            warning_axis.text(0.0, 0.42 - (index * 0.05), fill(f"- {line}", 42), fontsize=9.0, va="top")
        recommendation_axis.text(0.0, 0.98, "Recommendations", fontsize=12, fontweight="bold", va="top")
        for index, line in enumerate(_recommendation_lines(analysis)):
            recommendation_axis.text(0.0, 0.92 - (index * 0.055), fill(f"- {line}", 42), fontsize=9.5, va="top")
        _save_page(pdf, warning_fig)

    return buffer.getvalue()


def generate_comparison_report_pdf(comparison: dict[str, Any]) -> bytes:
    projects = comparison.get("projects", [])
    buffer = BytesIO()

    with PdfPages(buffer) as pdf:
        title_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(title_fig, "Multi-project comparison", "Cross-project planning snapshot")
        title_fig.text(0.07, 0.89, f"Projects compared: {len(projects)}", fontsize=13, fontweight="bold")
        title_fig.text(
            0.07,
            0.85,
            f"Metric types: {', '.join(comparison.get('metric_types_used', [])) or '-'}",
            fontsize=10,
        )
        title_fig.text(
            0.07,
            0.82,
            (
                "Sample size range: "
                f"{comparison.get('sample_size_range', {}).get('min', '-')}"
                f" to {comparison.get('sample_size_range', {}).get('max', '-')}"
                f" (median {comparison.get('sample_size_range', {}).get('median', '-')})"
            ),
            fontsize=10,
        )
        title_fig.text(
            0.07,
            0.79,
            (
                "Duration range: "
                f"{comparison.get('duration_range', {}).get('min', '-')}"
                f" to {comparison.get('duration_range', {}).get('max', '-')}"
                f" days (median {comparison.get('duration_range', {}).get('median', '-')})"
            ),
            fontsize=10,
        )
        overview_axis = title_fig.add_axes((0.07, 0.12, 0.86, 0.58))
        overview_rows = [
            [
                str(project.get("project_name", "-")),
                str(project.get("metric_type", "-")),
                _format_value(project.get("total_sample_size")),
                _format_value(project.get("estimated_duration_days")),
                _format_value(project.get("warnings_count")),
            ]
            for project in projects
        ]
        _render_table(overview_axis, overview_rows, ["Project", "Metric type", "Total sample", "Days", "Warnings"])
        _save_page(pdf, title_fig)

        for project in projects:
            project_fig = plt.figure(figsize=PAGE_SIZE)
            _page_title(project_fig, str(project.get("project_name", "Project")), "Project comparison snapshot")
            project_fig.text(0.07, 0.89, f"Primary metric: {project.get('primary_metric', '-')}", fontsize=10)
            project_fig.text(0.07, 0.865, f"Metric type: {project.get('metric_type', '-')}", fontsize=10)
            project_fig.text(0.07, 0.84, f"Executive summary: {project.get('executive_summary', '-')}", fontsize=10)
            summary_axis = project_fig.add_axes((0.07, 0.54, 0.86, 0.22))
            _render_table(
                summary_axis,
                [[
                    _format_value(project.get("sample_size_per_variant")),
                    _format_value(project.get("total_sample_size")),
                    _format_value(project.get("estimated_duration_days")),
                    _format_value(project.get("warnings_count")),
                    str(project.get("warning_severity", "-")),
                ]],
                ["Per variant", "Total sample", "Days", "Warnings", "Severity"],
            )
            warnings_axis = project_fig.add_axes((0.07, 0.16, 0.40, 0.28))
            recommendations_axis = project_fig.add_axes((0.53, 0.16, 0.40, 0.28))
            _render_table(
                warnings_axis,
                [[item] for item in project.get("warning_codes", [])] or [["None"]],
                ["Warning codes"],
            )
            _render_table(
                recommendations_axis,
                [[item] for item in project.get("recommendation_highlights", [])] or [["None"]],
                ["Recommendation highlights"],
            )
            _save_page(pdf, project_fig)

        shared_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(shared_fig, "Shared insights", "Overlap and unique project assumptions")
        shared_axis = shared_fig.add_axes((0.07, 0.56, 0.86, 0.26))
        _render_table(
            shared_axis,
            [
                ["Shared warnings", _format_value(comparison.get("shared_warnings", []))],
                ["Shared risks", _format_value(comparison.get("shared_risks", []))],
                ["Shared assumptions", _format_value(comparison.get("shared_assumptions", []))],
            ],
            ["Area", "Values"],
        )
        unique_axis = shared_fig.add_axes((0.07, 0.12, 0.86, 0.34))
        unique_rows = [
            [
                project.get("project_name", "-"),
                _format_value(comparison.get("unique_per_project", {}).get(project.get("id", ""), {}).get("warnings", [])),
                _format_value(comparison.get("unique_per_project", {}).get(project.get("id", ""), {}).get("risks", [])),
                _format_value(comparison.get("unique_per_project", {}).get(project.get("id", ""), {}).get("assumptions", [])),
            ]
            for project in projects
        ]
        _render_table(unique_axis, unique_rows, ["Project", "Unique warnings", "Unique risks", "Unique assumptions"], font_size=8)
        _save_page(pdf, shared_fig)

    return buffer.getvalue()
