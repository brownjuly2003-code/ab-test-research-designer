import math
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from app.backend.app.i18n import get_current_language, translate
from app.backend.app.schemas.report import (
    CalculationsSection,
    ExperimentDesignSection,
    ExperimentReport,
    GuardrailMetricReport,
    MetricsPlanSection,
    RecommendationsSection,
    RisksSection,
    VariantDefinition,
)
from app.backend.app.services.calculations_service import (
    planned_design_size,
    sequential_plan_note,
)
from app.backend.app.stats.binary import calculate_detectable_mde_binary
from app.backend.app.stats.cluster import cluster_design_effect
from app.backend.app.stats.continuous import calculate_detectable_mde_continuous


def _variant_names(variants_count: int) -> list[str]:
    names = []
    for index in range(variants_count):
        names.append(chr(ord("A") + index))
    return names


def guardrail_detectable_mde(guardrail: dict[str, object]) -> object:
    percentage_points = guardrail.get("detectable_mde_pp")
    return percentage_points if percentage_points is not None else guardrail.get("detectable_mde_absolute")


def _guardrail_number(text: str) -> str:
    if get_current_language() == "ru":
        return text.replace(",", "\u00a0").replace(".", ",")
    return text


def _format_guardrail_effect(value: float, decimals: int) -> str:
    spec = f".{max(3, decimals)}g" if 0 < abs(value) < 10**-decimals else f".{decimals}f"
    return _guardrail_number(format(value, spec))


def report_daily_traffic(results: dict[str, Any]) -> object:
    allocated = results.get("allocated_daily_traffic")
    return allocated if allocated is not None else results.get("effective_daily_traffic")


def report_traffic_split(design: dict[str, Any], setup: dict[str, Any]) -> list[int]:
    # Older reports can omit the field. A recorded empty split is authoritative.
    weights = design.get("traffic_split", setup.get("traffic_split"))
    variants = design.get("variants")
    if not isinstance(weights, list) or len(weights) < 2:
        return []
    if isinstance(variants, list) and variants and len(weights) != len(variants):
        return []
    if any(isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 < w < math.inf for w in weights):
        return []
    return weights


def report_traffic_percentages(weights: list[int]) -> list[float]:
    total = sum(weights)
    if total <= 0:
        return []
    return [weight if total == 100 else weight * 100 / total for weight in weights]


def recorded_sizing_fields(
    calculations: dict[str, Any], reported: dict[str, Any], metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Method and cluster evidence for interpreting a saved size, in order of precedence."""
    summary = calculations.get("calculation_summary")
    summary = summary if isinstance(summary, dict) else {}
    metrics = metrics or {}
    revision_method = metrics.get("planned_test") if metrics.get("metric_type") == summary.get("metric_type") else None
    return {
        "planned_test": summary.get("planned_test") or reported.get("planned_test") or revision_method,
        **{
            key: calculations[key] if calculations.get(key) is not None else reported.get(key)
            for key in ("design_effect", "clusters_per_variant")
        },
    }


def saved_sensitivity_parameters(design: dict[str, Any], analysis: dict[str, Any]) -> dict[str, Any] | None:
    """Recover sizing parameters from the run and its contemporary design revision."""
    calculations = analysis.get("calculations", {})
    summary = calculations.get("calculation_summary", {})
    results = calculations.get("results", {})
    report = analysis.get("report", {})
    experiment = report.get("experiment_design", {})
    setup = design.get("setup", {})
    metrics = design.get("metrics", {})
    if summary.get("metric_type", metrics.get("metric_type")) != metrics.get("metric_type"):
        metrics = {}
    constraints = design.get("constraints")
    if not isinstance(constraints, dict):
        constraints = {}

    def recorded(field: str, source: dict[str, Any], revision: dict[str, Any]) -> Any:
        value = source.get(field)
        return value if value is not None else revision.get(field)

    split = report_traffic_split(experiment, setup)
    cluster_size = recorded("avg_cluster_size", calculations, setup)
    icc = recorded("icc", calculations, setup)
    sizing = recorded_sizing_fields(calculations, report.get("calculations", {}), metrics)
    cluster_sized = sizing["design_effect"] is not None or sizing["clusters_per_variant"] is not None
    unit = experiment.get("randomization_unit") or setup.get("randomization_unit")
    if not split:
        return None
    if cluster_sized:
        if cluster_size is None or icc is None or unit not in (None, "cluster"):
            return None
        unit = "cluster"
    return {
        "traffic_split": split,
        "planned_test": sizing["planned_test"],
        "equivalence_margin_pct": recorded("equivalence_margin_pct", summary, metrics),
        "randomization_unit": unit,
        "avg_cluster_size": cluster_size,
        "icc": icc,
        "holdout_fraction": recorded("holdout_fraction", results, constraints),
        "mutually_exclusive_experiments": recorded("mutually_exclusive_experiments", results, constraints),
    }


def report_sample_size_label(calculations: dict[str, Any], weights: Sequence[float]) -> str:
    if len(weights) < 2:
        return "planned_sample_n"
    if len(set(weights)) == 1:
        return "required_n"
    if calculations.get("design_effect") is not None or calculations.get("clusters_per_variant") is not None:
        return "required_n"
    # Text reports store the sizing method with the figures, full snapshots in the summary.
    summary = calculations.get("calculation_summary", calculations)
    planned_test = summary.get("planned_test") if isinstance(summary, dict) else None
    if planned_test == "z_test":
        return "average_n_per_variant"
    if planned_test in ("fisher_exact", "mann_whitney", "poisson_rate", "tost"):
        return "required_n"
    return "planned_sample_n"


def build_guardrail_section(
    guardrail_metrics: list[dict[str, Any]],
    primary_n: int,
    *,
    alpha: float = 0.05,
    power: float = 0.8,
    weighted_allocation: tuple[int, Sequence[int]] | None = None,
    cluster_parameters: tuple[float | None, float | None] | None = None,
) -> list[dict[str, Any]]:
    if not guardrail_metrics:
        return []
    results: list[dict[str, Any]] = []
    if weighted_allocation is None:
        control_n, treatment_sizes = float(primary_n), [float(primary_n)]
        basis = translate("report.guardrails.per_variant_basis", {"count": _guardrail_number(f"{primary_n:,}")})
    else:
        total, weights = weighted_allocation
        weight_sum = sum(weights)
        control_n, *treatment_sizes = [total * weight / weight_sum for weight in weights]
        basis = translate("report.guardrails.weighted_basis", {"count": _guardrail_number(f"{total:,}")})
    if cluster_parameters is not None:
        cluster_size, icc = cluster_parameters
        if cluster_size is None or icc is None:
            note = translate("report.guardrails.cluster_inputs_missing")
            return [
                {
                    "name": metric["name"],
                    "metric_type": metric["metric_type"],
                    "baseline": metric["baseline_rate"] if metric["metric_type"] == "binary" else metric["baseline_mean"],
                    "note": note,
                }
                for metric in guardrail_metrics
            ]
        design_effect = cluster_design_effect(cluster_size, icc)
        control_n /= design_effect
        treatment_sizes = [size / design_effect for size in treatment_sizes]
        cluster_note = translate("report.guardrails.cluster_assumption", {"effect": _guardrail_number(f"{design_effect:.6g}")})
        basis = f"{basis} {cluster_note}"
    power_pct = _guardrail_number(f"{(Decimal(str(power)) * 100).normalize():f}")

    for guardrail in guardrail_metrics:
        if guardrail["metric_type"] == "binary":
            decrease = guardrail.get("direction") == "decrease_is_bad"
            pair_estimates = [
                calculate_detectable_mde_binary(
                    control_n, guardrail["baseline_rate"] / 100, alpha, power, treatment_n=treatment_n, decrease=decrease,
                )
                for treatment_n in treatment_sizes
            ]
            if None in pair_estimates:
                mde_pp = None
                note = translate("report.guardrails.unattainable_note", {"power_pct": power_pct})
            else:
                mde_pp = 100 * max(value for value in pair_estimates if value is not None)
                note = translate(
                    "report.guardrails.binary_decrease_note" if decrease else "report.guardrails.binary_note",
                    {"power_pct": power_pct, "detectable_mde": _format_guardrail_effect(mde_pp, 2)},
                )
            results.append(
                {
                    "name": guardrail["name"],
                    "metric_type": "binary",
                    "baseline": guardrail["baseline_rate"],
                    "detectable_mde_pp": mde_pp,
                    "note": f"{basis} {note}",
                }
            )
            continue

        detectable_mde = calculate_detectable_mde_continuous(
            n=control_n,
            treatment_n=min(treatment_sizes),
            std_dev=guardrail["std_dev"],
            alpha=alpha,
            power=power,
        )
        note = translate(
            "report.guardrails.continuous_note",
            {"power_pct": power_pct, "detectable_mde": _format_guardrail_effect(detectable_mde, 4)},
        )
        results.append(
            {
                "name": guardrail["name"],
                "metric_type": "continuous",
                "baseline": guardrail["baseline_mean"],
                "detectable_mde_absolute": detectable_mde,
                "note": f"{basis} {note}",
            }
        )

    return results


def build_experiment_report(
    payload: dict[str, Any],
    calculation_result: dict[str, Any],
    llm_advice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    project = payload["project"]
    hypothesis = payload["hypothesis"]
    setup = payload["setup"]
    metrics = payload["metrics"]
    constraints = payload["constraints"]
    warnings = calculation_result.get("warnings", [])

    variant_names = _variant_names(setup["variants_count"])
    variants = [
        VariantDefinition(
            name=name,
            description=(
                translate("report.variant_control_description")
                if index == 0
                else hypothesis["change_description"]
            ),
        )
        for index, name in enumerate(variant_names)
    ]

    warning_messages = [warning["message"] for warning in warnings]
    llm_improvements = (llm_advice or {}).get("design_improvements", [])
    guardrail_metrics = metrics.get("guardrail_metrics") or []
    guardrail_metric_names = [guardrail["name"] for guardrail in guardrail_metrics]
    fixed_results = calculation_result["results"]
    weights = setup["traffic_split"]
    unequal_split = len(set(weights)) > 1
    summary = calculation_result.get("calculation_summary", {})
    guardrail_report = build_guardrail_section(
        guardrail_metrics,
        fixed_results["sample_size_per_variant"],
        alpha=summary.get("adjusted_alpha") or metrics["alpha"],
        power=metrics["power"],
        weighted_allocation=(
            (fixed_results["total_sample_size"], weights)
            if unequal_split and summary.get("planned_test") == "z_test" else None
        ),
        cluster_parameters=(
            (setup.get("avg_cluster_size"), setup.get("icc")) if setup["randomization_unit"] == "cluster" else None
        ),
    )

    # With interim looks the report quotes the sequential maximum, the size live monitoring
    # places its looks on; the fixed-horizon numbers stay in the note below and in
    # ``calculations.results``.
    planned = planned_design_size(calculation_result)
    assumptions = list(calculation_result["assumptions"])
    plan_note = sequential_plan_note(calculation_result, use_total_sample=unequal_split)
    if plan_note is not None:
        assumptions.append(plan_note)

    report = ExperimentReport(
        executive_summary=(
            translate(
                "report.executive_summary",
                {
                    "project_name": project["project_name"],
                    "change_description": hypothesis["change_description"].lower(),
                    "primary_metric_name": metrics["primary_metric_name"],
                    "target_audience": hypothesis["target_audience"],
                    "estimated_duration_days": planned["estimated_duration_days"],
                    "sample_description": (
                        translate("report.users_in_total", {"count": planned["total_sample_size"]})
                        if unequal_split else translate("report.users_per_variant", {"count": planned["sample_size_per_variant"]})
                    ),
                },
            )
        ),
        calculations=CalculationsSection(
            sample_size_per_variant=planned["sample_size_per_variant"],
            total_sample_size=planned["total_sample_size"],
            estimated_duration_days=planned["estimated_duration_days"],
            assumptions=assumptions,
            planned_test=calculation_result.get("calculation_summary", {}).get("planned_test"),
            design_effect=calculation_result.get("design_effect"),
            clusters_per_variant=planned["clusters_per_variant"],
        ),
        experiment_design=ExperimentDesignSection(
            variants=variants,
            randomization_unit=setup["randomization_unit"],
            traffic_split=setup["traffic_split"],
            target_audience=hypothesis["target_audience"],
            inclusion_criteria=setup["inclusion_criteria"],
            exclusion_criteria=setup["exclusion_criteria"],
            recommended_duration_days=planned["estimated_duration_days"],
            stopping_conditions=[
                translate("report.stopping_conditions.planned_duration_reached"),
                translate("report.stopping_conditions.critical_instrumentation_failure"),
            ],
        ),
        metrics_plan=MetricsPlanSection(
            primary=[metrics["primary_metric_name"]],
            secondary=metrics.get("secondary_metrics") or [],
            guardrail=guardrail_metric_names,
            diagnostic=[
                translate("report.diagnostic_assignment_rate"),
                translate("report.diagnostic_exposure_balance"),
                translate(
                    "report.diagnostic_segment_metric",
                    {"primary_metric_name": metrics["primary_metric_name"]},
                ),
            ],
        ),
        guardrail_metrics=[GuardrailMetricReport(**guardrail) for guardrail in guardrail_report],
        risks=RisksSection(
            statistical=warning_messages or [translate("report.risks.no_major_warnings")],
            product=[
                translate("report.risks.product", {"desired_result": hypothesis["desired_result"]}),
            ],
            technical=[
                constraints["technical_constraints"] or translate("report.risks.no_technical_constraints"),
            ],
            operational=[
                constraints["known_risks"] or translate("report.risks.no_operational_risks"),
            ],
        ),
        recommendations=RecommendationsSection(
            before_launch=[
                translate("report.recommendations.before_launch_default"),
                *llm_improvements,
            ],
            during_test=[
                translate("report.recommendations.during_test_monitor"),
                translate("report.recommendations.during_test_avoid_early_stop"),
            ],
            after_test=[
                translate("report.recommendations.after_test_interpret"),
                translate("report.recommendations.after_test_segment"),
            ],
        ),
        open_questions=[
            translate("report.open_questions.validate", {"what_to_validate": hypothesis["what_to_validate"]}),
            translate("report.open_questions.market_stability", {"market": project["market"]}),
        ],
    )
    return report.model_dump()
