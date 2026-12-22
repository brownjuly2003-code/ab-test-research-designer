from statistics import median
from typing import Any

from app.backend.app.services.calculations_service import (
    binary_sensitivity_candidates,
    calculate_experiment_metrics,
    planned_design_size,
)
from app.backend.app.services.design_service import (
    report_sample_size_label,
    saved_sensitivity_parameters,
)

RISK_CATEGORIES = ("statistical", "product", "technical", "operational")
WARNING_SEVERITY_ORDER = {"high": 3, "medium": 2, "low": 1}
DEFAULT_MDE_VALUES = [0.1, 0.5, 1, 2, 5]
DEFAULT_POWER_VALUES = [0.7, 0.8, 0.9, 0.95]


def _unique_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []

    for item in items:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        normalized.append(cleaned)

    return normalized


def _warning_codes(analysis_run: dict[str, Any]) -> list[str]:
    warnings = analysis_run.get("analysis", {}).get("calculations", {}).get("warnings", [])
    codes: list[str] = []
    for warning in warnings:
        code = warning.get("code")
        if isinstance(code, str) and code not in codes:
            codes.append(code)
    return codes


def _risk_highlights(analysis_run: dict[str, Any]) -> list[str]:
    risks = analysis_run.get("analysis", {}).get("report", {}).get("risks", {})
    highlights: list[str] = []

    for category in RISK_CATEGORIES:
        items = risks.get(category, [])
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str) and item.strip():
                highlights.append(item.strip())
                if len(highlights) == 4:
                    return highlights

    return highlights


def _recommendation_highlights(analysis_run: dict[str, Any]) -> list[str]:
    recommendations = analysis_run.get("analysis", {}).get("report", {}).get("recommendations", {})
    highlights: list[str] = []

    for key in ("before_launch", "during_test", "after_test"):
        items = recommendations.get(key, [])
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str) and item.strip():
                highlights.append(item.strip())
                if len(highlights) == 4:
                    return highlights

    return highlights


def _warning_severity(analysis_run: dict[str, Any]) -> str:
    warnings = analysis_run.get("analysis", {}).get("calculations", {}).get("warnings", [])
    highest_severity = "none"
    highest_rank = 0

    for warning in warnings:
        severity = warning.get("severity")
        rank = WARNING_SEVERITY_ORDER.get(severity, 0)
        if rank > highest_rank:
            highest_severity = severity
            highest_rank = rank

    return highest_severity


def _build_sensitivity_scale(default_values: list[float], current_value: float, limit: int) -> list[float]:
    # Rounding identifies a nearby default to replace; sizing uses the saved value.
    rounded_current = round(current_value, 4)
    nearest = sorted(
        (value for value in default_values if value != rounded_current),
        key=lambda value: (abs(value - current_value), value),
    )
    return sorted([current_value, *nearest[:limit - 1]])


def _build_sensitivity(design: dict[str, Any], analysis_run: dict[str, Any]) -> dict[str, Any] | None:
    analysis = analysis_run.get("analysis", {})
    calculations = analysis.get("calculations", {})
    summary = calculations.get("calculation_summary", {})
    results = calculations.get("results", {})
    metric_type = summary.get("metric_type")

    parameters = saved_sensitivity_parameters(design, analysis)
    if parameters is None:
        return None
    if metric_type not in {"binary", "continuous", "ratio", "count"}:
        return None

    absolute_mde = metric_type in {"continuous", "ratio"}
    current_mde = summary.get("mde_absolute") if absolute_mde else summary.get("mde_pct")
    current_power = summary.get("power")
    baseline_value = summary.get("baseline_value")
    alpha = summary.get("alpha")
    daily_traffic = results.get("effective_daily_traffic")
    if not all(isinstance(value, (int, float)) for value in (current_mde, current_power, baseline_value, alpha, daily_traffic)):
        return None

    metrics = design.get("metrics", {})
    if (absolute_mde or metric_type == "count") and metrics.get("metric_type") != metric_type:
        return None
    std_dev = metrics.get("std_dev")
    if absolute_mde and (not isinstance(std_dev, (int, float)) or std_dev <= 0 or baseline_value <= 0):
        return None
    # Calculate a fixed-horizon design for each cell, with the saved test, split,
    # clustering and traffic constraints. The saved effective traffic already
    # includes the audience share.
    sizing_inputs = {
        **parameters,
        "metric_type": metric_type,
        "baseline_value": baseline_value,
        "std_dev": std_dev,
        "exposure_per_user": metrics.get("exposure_per_user"),
        "alpha": alpha,
        "expected_daily_traffic": daily_traffic,
        "audience_share_in_test": 1,
    }
    defaults = DEFAULT_MDE_VALUES
    if metric_type == "binary":
        defaults = binary_sensitivity_candidates(float(baseline_value), float(current_mde), defaults)
    mde_values = _build_sensitivity_scale(defaults, float(current_mde), 5)
    power_values = _build_sensitivity_scale(DEFAULT_POWER_VALUES, float(current_power), 4)
    cells: list[dict[str, float | int]] = []
    sample_size_basis = "unknown"

    for mde in mde_values:
        mde_pct = mde / baseline_value * 100 if absolute_mde else mde
        if mde == current_mde:
            mde_pct = summary.get("mde_pct", mde_pct)
        for power in power_values:
            try:
                calculation = calculate_experiment_metrics({**sizing_inputs, "mde_pct": mde_pct, "power": power})
            except ValueError:
                # An incomplete saved analysis can still be compared without its optional grid.
                return None
            if mde == current_mde and power == current_power:
                label = report_sample_size_label(calculation, parameters["traffic_split"])
                sample_size_basis = {"required_n": "per_variant", "average_n_per_variant": "average"}.get(label, "unknown")
            sizes = calculation["results"]
            cells.append(
                {
                    "mde": float(mde),
                    "power": float(power),
                    "sample_size_per_variant": int(sizes["sample_size_per_variant"]),
                    "duration_days": float(sizes["estimated_duration_days"]),
                }
            )

    return {
        "cells": cells,
        "sample_size_basis": sample_size_basis,
        "current_mde": float(current_mde),
        "current_power": float(current_power),
    }


def comparison_design(project: dict[str, Any], analysis_run: dict[str, Any]) -> dict[str, Any]:
    design: dict[str, Any] | None = analysis_run.get("design")
    if design is not None:
        return design
    # A legacy workspace may lack revisions. A later draft cannot establish the run's inputs.
    current: dict[str, Any] = project["payload"]
    return current if project["updated_at"] <= analysis_run["created_at"] else {}


def _saved_observed_results(design: dict[str, Any]) -> dict[str, Any] | None:
    additional_context = design.get("additional_context")
    if not isinstance(additional_context, dict):
        return None
    observed_results = additional_context.get("observed_results")
    if not isinstance(observed_results, dict):
        return None
    analysis = observed_results.get("analysis")
    return analysis if isinstance(analysis, dict) else None


def _shared_items(entries: list[dict[str, Any]], field_name: str) -> list[str]:
    if not entries:
        return []
    shared = _unique_strings(entries[0].get(field_name, []))
    for entry in entries[1:]:
        entry_values = set(_unique_strings(entry.get(field_name, [])))
        shared = [item for item in shared if item in entry_values]
    return shared


def _unique_items_by_project(entries: list[dict[str, Any]], field_name: str) -> dict[str, list[str]]:
    frequencies: dict[str, int] = {}
    values_by_project: dict[str, list[str]] = {}
    for entry in entries:
        values = _unique_strings(entry.get(field_name, []))
        values_by_project[entry["id"]] = values
        for value in values:
            frequencies[value] = frequencies.get(value, 0) + 1
    return {
        project_id: [value for value in values if frequencies.get(value, 0) == 1]
        for project_id, values in values_by_project.items()
    }


def _aggregate_recommendations(entries: list[dict[str, Any]]) -> list[str]:
    frequencies: dict[str, int] = {}
    for entry in entries:
        for recommendation in _unique_strings(entry.get("recommendation_highlights", [])):
            frequencies[recommendation] = frequencies.get(recommendation, 0) + 1
    total_projects = len(entries)
    return [
        f"{recommendation} appears in {count}/{total_projects} projects."
        for recommendation, count in sorted(
            frequencies.items(),
            key=lambda item: (-item[1], item[0].lower()),
        )[:5]
    ]


def _overlap_lists(base_items: list[str], candidate_items: list[str]) -> tuple[list[str], list[str], list[str]]:
    candidate_set = set(candidate_items)
    base_set = set(base_items)
    shared = [item for item in base_items if item in candidate_set]
    base_only = [item for item in base_items if item not in candidate_set]
    candidate_only = [item for item in candidate_items if item not in base_set]
    return shared, base_only, candidate_only


def _metric_alignment_note(base_entry: dict[str, Any], candidate_entry: dict[str, Any]) -> str:
    same_metric_type = base_entry["metric_type"] == candidate_entry["metric_type"]
    if not base_entry["primary_metric"] or not candidate_entry["primary_metric"]:
        families = "the same metric family" if same_metric_type else "different metric families"
        return f"Snapshots use {families}. At least one primary metric label is unavailable."
    same_primary_metric = base_entry["primary_metric"] == candidate_entry["primary_metric"]

    if same_metric_type and same_primary_metric:
        return "Both snapshots evaluate the same primary metric and metric family."
    if same_metric_type:
        return "Snapshots use the same metric family, but the primary metric labels differ."
    if same_primary_metric:
        return "Snapshots share the primary metric label, but use different metric families."
    return "Snapshots differ in both primary metric and metric family."


def _comparison_highlights(
    base_entry: dict[str, Any],
    candidate_entry: dict[str, Any],
    *,
    sample_size_delta: int,
    duration_delta: int,
    warnings_delta: int,
    candidate_only_warning_codes: list[str],
    base_only_assumptions: list[str],
    candidate_only_assumptions: list[str],
    metric_alignment_note: str,
) -> list[str]:
    highlights = [
        (
            f"{candidate_entry['project_name']} changes total sample size by {sample_size_delta:+d} "
            f"and estimated duration by {duration_delta:+d} days versus {base_entry['project_name']}."
        ),
        metric_alignment_note,
    ]

    if warnings_delta > 0:
        highlights.append(
            f"{candidate_entry['project_name']} introduces {warnings_delta} more warning(s) than the base snapshot."
        )
    elif warnings_delta < 0:
        highlights.append(
            f"{candidate_entry['project_name']} removes {abs(warnings_delta)} warning(s) relative to the base snapshot."
        )
    else:
        highlights.append("Both snapshots trigger the same number of warning rules.")

    if candidate_only_warning_codes:
        highlights.append(
            f"Candidate-only warning codes: {', '.join(candidate_only_warning_codes)}."
        )

    if base_only_assumptions or candidate_only_assumptions:
        highlights.append(
            f"Assumptions diverge across snapshots ({len(base_only_assumptions)} base-only, "
            f"{len(candidate_only_assumptions)} candidate-only)."
        )

    if candidate_entry["advice_available"] != base_entry["advice_available"]:
        available_for = candidate_entry["project_name"] if candidate_entry["advice_available"] else base_entry["project_name"]
        highlights.append(f"Optional AI advice is only available for {available_for}.")

    return highlights[:5]


def _comparison_entry(project: dict[str, Any], analysis_run: dict[str, Any]) -> dict[str, Any]:
    report = analysis_run["analysis"]["report"]
    calculations = analysis_run["analysis"]["calculations"]
    # The same numbers the report quotes: the sequential maximum for a plan with interim looks.
    planned = planned_design_size(calculations)
    warning_codes = _warning_codes(analysis_run)
    primary_metrics = report.get("metrics_plan", {}).get("primary", [])
    design = comparison_design(project, analysis_run)

    return {
        "id": project["id"],
        "project_name": project["project_name"],
        "updated_at": project["updated_at"],
        "analysis_created_at": analysis_run["created_at"],
        "last_analysis_at": project["last_analysis_at"],
        "analysis_run_id": analysis_run["id"],
        "metric_type": calculations["calculation_summary"]["metric_type"],
        "primary_metric": primary_metrics[0] if primary_metrics else design.get("metrics", {}).get("primary_metric_name", ""),
        "sample_size_per_variant": planned["sample_size_per_variant"],
        "total_sample_size": planned["total_sample_size"],
        "estimated_duration_days": planned["estimated_duration_days"],
        "warnings_count": len(warning_codes),
        "warning_codes": warning_codes,
        "risk_highlights": _risk_highlights(analysis_run),
        "assumptions": report.get("calculations", {}).get("assumptions", []),
        "advice_available": bool(analysis_run["analysis"].get("advice", {}).get("available")),
        "executive_summary": report.get("executive_summary", ""),
        "warning_severity": _warning_severity(analysis_run),
        "recommendation_highlights": _recommendation_highlights(analysis_run),
        "sensitivity": _build_sensitivity(design, analysis_run),
        "observed_results": _saved_observed_results(design),
    }


def build_project_comparison(base_project: dict[str, Any], base_analysis_run: dict[str, Any], candidate_project: dict[str, Any], candidate_analysis_run: dict[str, Any]) -> dict[str, Any]:
    base_entry = _comparison_entry(base_project, base_analysis_run)
    candidate_entry = _comparison_entry(candidate_project, candidate_analysis_run)

    base_warning_codes = set(base_entry["warning_codes"])
    candidate_warning_codes = set(candidate_entry["warning_codes"])
    base_assumptions = _unique_strings(base_entry["assumptions"])
    candidate_assumptions = _unique_strings(candidate_entry["assumptions"])
    base_risk_highlights = _unique_strings(base_entry["risk_highlights"])
    candidate_risk_highlights = _unique_strings(candidate_entry["risk_highlights"])
    sample_size_delta = candidate_entry["total_sample_size"] - base_entry["total_sample_size"]
    duration_delta = candidate_entry["estimated_duration_days"] - base_entry["estimated_duration_days"]
    warnings_delta = candidate_entry["warnings_count"] - base_entry["warnings_count"]

    sample_size_trend = "larger" if sample_size_delta > 0 else "smaller" if sample_size_delta < 0 else "the same"
    duration_trend = "longer" if duration_delta > 0 else "shorter" if duration_delta < 0 else "the same length"
    shared_assumptions, base_only_assumptions, candidate_only_assumptions = _overlap_lists(
        base_assumptions,
        candidate_assumptions,
    )
    shared_risk_highlights, base_only_risk_highlights, candidate_only_risk_highlights = _overlap_lists(
        base_risk_highlights,
        candidate_risk_highlights,
    )
    metric_alignment_note = _metric_alignment_note(base_entry, candidate_entry)
    candidate_only_warning_codes = sorted(candidate_warning_codes - base_warning_codes)

    return {
        "base_project": base_entry,
        "candidate_project": candidate_entry,
        "deltas": {
            "sample_size_per_variant": candidate_entry["sample_size_per_variant"] - base_entry["sample_size_per_variant"],
            "total_sample_size": sample_size_delta,
            "estimated_duration_days": duration_delta,
            "warnings_count": warnings_delta,
        },
        "shared_warning_codes": sorted(base_warning_codes & candidate_warning_codes),
        "base_only_warning_codes": sorted(base_warning_codes - candidate_warning_codes),
        "candidate_only_warning_codes": candidate_only_warning_codes,
        "shared_assumptions": shared_assumptions,
        "base_only_assumptions": base_only_assumptions,
        "candidate_only_assumptions": candidate_only_assumptions,
        "shared_risk_highlights": shared_risk_highlights,
        "base_only_risk_highlights": base_only_risk_highlights,
        "candidate_only_risk_highlights": candidate_only_risk_highlights,
        "metric_alignment_note": metric_alignment_note,
        "highlights": _comparison_highlights(
            base_entry,
            candidate_entry,
            sample_size_delta=sample_size_delta,
            duration_delta=duration_delta,
            warnings_delta=warnings_delta,
            candidate_only_warning_codes=candidate_only_warning_codes,
            base_only_assumptions=base_only_assumptions,
            candidate_only_assumptions=candidate_only_assumptions,
            metric_alignment_note=metric_alignment_note,
        ),
        "summary": (
            f"{candidate_entry['project_name']} needs {sample_size_trend} total sample size and "
            f"a {duration_trend} test window than {base_entry['project_name']}."
        ),
    }


def build_multi_project_comparison(projects_with_runs: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    entries = [_comparison_entry(project, analysis_run) for project, analysis_run in projects_with_runs]
    shared_warnings = _shared_items(entries, "warning_codes")
    shared_assumptions = _shared_items(entries, "assumptions")
    shared_risks = _shared_items(entries, "risk_highlights")
    unique_warning_codes = _unique_items_by_project(entries, "warning_codes")
    unique_risks = _unique_items_by_project(entries, "risk_highlights")
    unique_assumptions = _unique_items_by_project(entries, "assumptions")
    metric_types_used = sorted({entry["metric_type"] for entry in entries})

    if len(metric_types_used) > 1:
        shared_warnings = [
            *shared_warnings,
            "Mixed metric types — direct effect comparison not meaningful",
        ]

    sample_sizes = [entry["total_sample_size"] for entry in entries]
    durations = [entry["estimated_duration_days"] for entry in entries]

    return {
        "projects": entries,
        "shared_warnings": shared_warnings,
        "shared_risks": shared_risks,
        "shared_assumptions": shared_assumptions,
        "unique_per_project": {
            entry["id"]: {
                "warnings": unique_warning_codes[entry["id"]],
                "risks": unique_risks[entry["id"]],
                "assumptions": unique_assumptions[entry["id"]],
            }
            for entry in entries
        },
        "sample_size_range": {
            "min": min(sample_sizes),
            "max": max(sample_sizes),
            "median": float(median(sample_sizes)),
        },
        "duration_range": {
            "min": min(durations),
            "max": max(durations),
            "median": float(median(durations)),
        },
        "metric_types_used": metric_types_used,
        "recommendation_highlights": _aggregate_recommendations(entries),
    }
