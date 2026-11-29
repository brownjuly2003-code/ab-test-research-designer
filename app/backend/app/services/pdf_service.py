from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from textwrap import fill
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from app.backend.app.services.calculations_service import (
    allocated_traffic_fraction,
    binary_sensitivity_candidates,
    default_planned_test,
    planned_design_size,
    power_curve_sample_sizes,
)
from app.backend.app.stats.binary import calculate_binary_sample_size
from app.backend.app.stats.continuous import calculate_continuous_sample_size
from app.backend.app.stats.duration import estimate_experiment_duration_days
from app.backend.app.stats.poisson_rate import calculate_poisson_rate_sample_size

PAGE_SIZE = (8.27, 11.69)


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
        return f"{value:.2f}"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "-"
    return str(value)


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


def sensitivity_grid_is_simplified(calculations: dict[str, Any], traffic_split: object) -> bool:
    """Whether the what-if grid leaves out something the design was sized with.

    ``_build_sensitivity_rows`` sizes a design with the default test of its metric (the
    z-test, the Poisson rate test for a count metric) at equal allocation and without a
    cluster design effect. A design planned with another test, with a design effect other
    than one or as a z-test on an unequal split has other sizes, and an export has to say so
    next to the grid. The other tests size equal arms whatever the split, as the grid does.
    """
    summary = calculations.get("calculation_summary")
    if not isinstance(summary, dict):
        summary = {}
    grid_test = default_planned_test(summary.get("metric_type"))
    planned_test = summary.get("planned_test") or grid_test
    design_effect = calculations.get("design_effect")
    return (
        planned_test != grid_test
        or (
            isinstance(design_effect, (int, float))
            and not isinstance(design_effect, bool)
            and design_effect != 1
        )
        or (
            planned_test == "z_test"
            and isinstance(traffic_split, list)
            and len(set(traffic_split)) > 1
        )
    )


def _grid_traffic_fraction(project_payload: dict[str, Any]) -> float:
    """The traffic share a holdout and mutually exclusive tests leave to the design."""
    constraints = project_payload.get("constraints")
    if not isinstance(constraints, dict):
        return 1.0
    try:
        fraction = allocated_traffic_fraction(
            constraints.get("holdout_fraction"), constraints.get("mutually_exclusive_experiments")
        )
    except (TypeError, ValueError, ZeroDivisionError):
        return 1.0
    return fraction if 0 < fraction <= 1 else 1.0


def _build_sensitivity_rows(project_payload: dict[str, Any], calculations: dict[str, Any]) -> list[dict[str, object]]:
    metrics = project_payload.get("metrics", {})
    setup = project_payload.get("setup", {})
    metric_type = str(metrics.get("metric_type", "binary"))
    baseline = float(metrics.get("baseline_value", 0.01 if metric_type == "binary" else 1.0))
    alpha = float(calculations.get("calculation_summary", {}).get("alpha", 0.05))
    variants_count = int(setup.get("variants_count", len(setup.get("traffic_split", [50, 50])) or 2))
    traffic_split = [int(value) for value in setup.get("traffic_split", [50, 50])]
    expected_daily_traffic = int(setup.get("expected_daily_traffic", 1))
    audience_share = float(setup.get("audience_share_in_test", 1.0))
    current_mde = float(calculations.get("calculation_summary", {}).get("mde_pct", 5.0))
    traffic_fraction = _grid_traffic_fraction(project_payload)
    rows: list[dict[str, object]] = []

    candidates = _candidate_mde_values(current_mde)
    if metric_type == "binary":
        candidates = binary_sensitivity_candidates(baseline, current_mde, candidates)
    for mde in candidates:
        row: dict[str, object] = {"effect_size": mde}
        for power in (0.8, 0.9):
            # The closed form the design's default test is sized with. A ratio metric is the
            # continuous formula on its linearized value and a count metric the Poisson rate
            # one: both went through the binary formula, which fails for a baseline of one
            # or more and means nothing below it.
            if metric_type in ("continuous", "ratio"):
                calculation = calculate_continuous_sample_size(
                    baseline_mean=baseline,
                    std_dev=float(metrics.get("std_dev") or 1.0),
                    mde_pct=mde,
                    alpha=alpha,
                    power=power,
                    variants_count=variants_count,
                )
            elif metric_type == "count":
                calculation = calculate_poisson_rate_sample_size(
                    baseline_rate=baseline,
                    mde_pct=mde,
                    alpha=alpha,
                    power=power,
                    exposure_per_user=float(metrics.get("exposure_per_user") or 1.0),
                    variants_count=variants_count,
                )
            else:
                calculation = calculate_binary_sample_size(
                    baseline_rate=baseline,
                    mde_pct=mde,
                    alpha=alpha,
                    power=power,
                    variants_count=variants_count,
                )
            duration = estimate_experiment_duration_days(
                sample_size_per_variant=int(calculation["sample_size_per_variant"]),
                expected_daily_traffic=expected_daily_traffic,
                audience_share_in_test=audience_share,
                traffic_split=traffic_split,
                traffic_allocation_fraction=traffic_fraction,
            )
            row[f"n_{int(power * 100)}"] = int(calculation["sample_size_per_variant"])
            row[f"days_{int(power * 100)}"] = int(duration["estimated_duration_days"])
        rows.append(row)

    return rows


def _build_power_curve_points(
    calculations: dict[str, Any], variants_count: int | None = None
) -> tuple[list[float], list[int]]:
    """The fixed-horizon size per variant at four power levels.

    Rescaled from the size the analysis computed. The points used to be computed again as a
    two-variant z-test at the nominal alpha, so the curve of a three-variant, unequal-split,
    cluster or non-z-test design did not pass through its own plan.
    """
    powers = [0.7, 0.8, 0.9, 0.95]
    points = power_curve_sample_sizes(calculations, powers, variants_count=variants_count)
    return powers, points if points is not None else [0, 0, 0, 0]


def generate_report_pdf(project: dict[str, Any], analysis: dict[str, Any], revisions: list[dict[str, Any]]) -> bytes:
    payload = project.get("payload", {})
    calculations = analysis.get("calculations", {})
    report = analysis.get("report", {})
    setup = payload.get("setup", {})
    metrics = payload.get("metrics", {})
    variants = report.get("experiment_design", {}).get("variants", [])
    traffic_split = report.get("experiment_design", {}).get("traffic_split", setup.get("traffic_split", []))
    expected_daily_traffic = setup.get("expected_daily_traffic", "-")
    sensitivity_rows = _build_sensitivity_rows(payload, calculations)
    mde_pct = calculations.get("calculation_summary", {}).get("mde_pct")
    mde_label = str(mde_pct).removesuffix(".0") if mde_pct is not None else "-"
    powers, sample_sizes = _build_power_curve_points(
        calculations, len(traffic_split) if isinstance(traffic_split, list) else None
    )
    buffer = BytesIO()

    with PdfPages(buffer) as pdf:
        summary_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(summary_fig, "Experiment Summary", f"Generated {_format_timestamp(project.get('updated_at'))}")
        summary_fig.text(0.07, 0.90, f"Project: {project.get('project_name', '-')}", fontsize=13, fontweight="bold")
        summary_fig.text(0.07, 0.875, fill(f"Hypothesis: {payload.get('hypothesis', {}).get('hypothesis_statement', '-')}", 95), fontsize=10)
        summary_fig.text(0.07, 0.84, f"Created: {_format_timestamp(project.get('created_at'))}", fontsize=10)
        summary_fig.text(0.07, 0.815, f"Metric type: {metrics.get('metric_type', '-')}", fontsize=10)
        summary_fig.text(0.07, 0.79, f"Primary metric: {metrics.get('primary_metric_name', '-')}", fontsize=10)
        summary_fig.text(0.07, 0.765, f"MDE: {mde_label}%", fontsize=10)
        summary_fig.text(0.07, 0.74, "Test type: two-tailed (default)", fontsize=10)
        variant_axis = summary_fig.add_axes((0.07, 0.12, 0.86, 0.54))
        variant_rows = [
            [
                str(variant.get("name", f"Variant {index + 1}")),
                _format_value(traffic_split[index] if index < len(traffic_split) else "-"),
            ]
            for index, variant in enumerate(variants)
        ]
        _render_table(variant_axis, variant_rows, ["Variant", "Traffic split %"])
        pdf.savefig(summary_fig)
        plt.close(summary_fig)

        results_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(results_fig, "Sample Size Results", "Required sample, traffic, and guardrail detectability")
        sample_axis = results_fig.add_axes((0.07, 0.58, 0.86, 0.28))
        fixed_results = calculations.get("results", {})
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
                _format_value(expected_daily_traffic),
                _format_value(planned["estimated_duration_days"]),
            ]
            for index, variant in enumerate(variants)
        ]
        _render_table(sample_axis, sample_rows, ["Variant", "Required n", "Daily traffic", "Duration (days)"])
        if planned["sequential"]:
            results_fig.text(
                0.07,
                0.50,
                fill(
                    "Group-sequential plan with "
                    f"{len(calculations.get('sequential_boundaries') or [])} looks: required n and "
                    "duration are the maximum of the sequential design. Fixed-horizon design: "
                    f"{_format_value(fixed_results.get('sample_size_per_variant'))} per variant, "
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
                _format_value(item.get("detectable_mde_pp") or item.get("detectable_mde_absolute")),
                "Tracked" if item.get("note") else "Pending",
            ]
            for item in report.get("guardrail_metrics", [])
        ]
        _render_table(guardrail_axis, guardrail_rows, ["Guardrail", "Detectable MDE", "Status"])
        pdf.savefig(results_fig)
        plt.close(results_fig)

        chart_fig = plt.figure(figsize=PAGE_SIZE)
        _page_title(chart_fig, "Power Curve", "Power curve plus a compact sensitivity table")
        chart_axis = chart_fig.add_axes((0.10, 0.55, 0.80, 0.28))
        chart_axis.plot(powers, sample_sizes, marker="o", linewidth=2.5, color="#0f766e")
        chart_axis.set_title("Power Curve (approximation)", fontsize=12)
        chart_axis.set_xlabel("Power target")
        chart_axis.set_ylabel("Sample size / variant")
        chart_axis.grid(True, linestyle="--", linewidth=0.6, alpha=0.35)
        chart_notes = [
            "Sizes at the other power levels are rescaled from the computed size with normal "
            "quantiles: an approximation, coarser for exact tests."
        ]
        if sensitivity_grid_is_simplified(calculations, traffic_split):
            chart_notes.append(
                "The sensitivity table is a simplified model: the size for the metric's "
                "default test at equal allocation, without this design's planned test, cluster "
                "design effect or traffic split."
            )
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
        pdf.savefig(chart_fig)
        plt.close(chart_fig)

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
        pdf.savefig(warning_fig)
        plt.close(warning_fig)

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
        pdf.savefig(title_fig)
        plt.close(title_fig)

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
            pdf.savefig(project_fig)
            plt.close(project_fig)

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
        pdf.savefig(shared_fig)
        plt.close(shared_fig)

    return buffer.getvalue()
