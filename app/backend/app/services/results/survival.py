"""Time-to-event analyzers (log-rank / Fleming–Harrington / Cox PH)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import (
    SurvivalArmSummary,
    SurvivalCurvePoint,
    SurvivalResultsRequest,
    SurvivalResultsResponse,
)
from app.backend.app.stats.cox_ph import cox_ph_treatment_effect
from app.backend.app.stats.survival import (
    kaplan_meier_estimate,
    weighted_k_sample_log_rank_test,
)

from .common import _format_alpha, _format_p_value_at_alpha, _significance_text


class UndefinedSurvivalComparisonError(ValueError):
    """The selected survival comparison is undefined for the supplied observations."""


def analyze_survival_results(request: SurvivalResultsRequest) -> SurvivalResultsResponse:
    """Kaplan–Meier survival curves + a log-rank-family test over ``k >= 2`` arms.

    Separate from ``analyze_results`` because the input is time-to-event (a duration plus a censoring
    flag per subject) and the outcome is per-arm survival curves plus an omnibus statistic, not the
    scalar effect + confidence interval ``ResultsResponse`` carries. All requests run through the one
    weighted k-sample statistic (``ρ = γ = 0`` for the plain log-rank branch — for two arms that is
    numerically identical to the classic Mantel–Cox formula, pinned by a test). A fully censored
    comparison (or an arm contributing no information, making the covariance singular) leaves the
    statistic undefined. The stats layer returns ``None`` and the route reports the reason as HTTP 400.
    """
    if request.test_type == "cox":
        return _analyze_cox_survival(request)

    arms = [request.control_arm, request.treatment_arm, *request.additional_arms]
    is_weighted = request.test_type == "fleming_harrington"
    rho = request.fh_rho if is_weighted else 0.0
    gamma = request.fh_gamma if is_weighted else 0.0
    result = weighted_k_sample_log_rank_test(
        [(arm.durations, arm.events_observed) for arm in arms],
        request.alpha,
        rho=rho,
        gamma=gamma,
    )
    if result is None:
        if any(any(arm.events_observed) for arm in arms):
            raise UndefinedSurvivalComparisonError(translate("errors.schemas.survival_insufficient_information"))
        raise UndefinedSurvivalComparisonError(translate("errors.schemas.survival_no_events"))

    curves = [
        [
            _survival_curve_point(point)
            for point in kaplan_meier_estimate(arm.durations, arm.events_observed, request.alpha)
        ]
        for arm in arms
    ]
    arm_summaries = [
        SurvivalArmSummary(
            n=result["n_by_arm"][index],
            observed=result["observed_by_arm"][index],
            expected=result["expected_by_arm"][index],
        )
        for index in range(len(arms))
    ]

    is_significant = result["is_significant"]
    p_text = _format_p_value_at_alpha(result["p_value"], request.alpha)
    chi_square_text = _format_test_statistic(result["chi_square"])
    if len(arms) == 2 and not is_weighted:
        # The classic two-arm log-rank keeps its established, more detailed interpretation.
        interpretation = translate(
            "results.interpretation.log_rank",
            {
                "chiSquare": chi_square_text,
                "pValue": p_text,
                "observedControl": str(result["observed_by_arm"][0]),
                "expectedControl": _format_compared_value(arm_summaries[0].expected, arm_summaries[0].observed),
                "observedTreatment": str(result["observed_by_arm"][1]),
                "expectedTreatment": _format_compared_value(arm_summaries[1].expected, arm_summaries[1].observed),
                "nControl": str(result["n_by_arm"][0]),
                "nTreatment": str(result["n_by_arm"][1]),
                "significance": _significance_text(is_significant),
            },
        )
    else:
        test_name = (
            translate(
                "results.survival.test_name.fleming_harrington",
                {"rho": str(rho).removesuffix(".0"), "gamma": str(gamma).removesuffix(".0")},
            )
            if is_weighted
            else translate("results.survival.test_name.log_rank")
        )
        interpretation = translate(
            "results.interpretation.log_rank_family",
            {
                "testName": test_name,
                "numArms": str(len(arms)),
                "chiSquare": chi_square_text,
                "df": str(result["df"]),
                "pValue": p_text,
                "significance": _significance_text(is_significant),
            },
        )

    return SurvivalResultsResponse(
        chi_square=_reported_chi_square(result["chi_square"]),
        chi_square_unrounded=result["chi_square"],
        degrees_of_freedom=result["df"],
        p_value=result["p_value"],
        is_significant=is_significant,
        test_type=request.test_type,
        fh_rho=rho if is_weighted else None,
        fh_gamma=gamma if is_weighted else None,
        observed_control=arm_summaries[0].observed,
        expected_control=arm_summaries[0].expected,
        observed_treatment=arm_summaries[1].observed,
        expected_treatment=arm_summaries[1].expected,
        n_control=arm_summaries[0].n,
        n_treatment=arm_summaries[1].n,
        arm_summaries=arm_summaries,
        control_curve=curves[0],
        treatment_curve=curves[1],
        additional_arm_curves=curves[2:],
        verdict=_survival_verdict(is_significant, request.alpha),
        interpretation=interpretation,
    )


def _reported_chi_square(value: float) -> float:
    """Keep the four-decimal convention where it retains at least four significant digits."""
    return value if value < 0.1 else round(value, 4)


def _format_test_statistic(value: float) -> str:
    return f"{value:.4g}" if 0 < abs(value) < 0.1 else f"{value:.4f}"


def _format_compared_value(value: float, reference: int) -> str:
    """Keep nonzero values visible and distinguish either side of the reference."""
    decimals = 4
    compact = f"{value:.{decimals}f}"
    if value != 0 and float(compact) == 0:
        return f"{value:.4g}"
    while value != reference and float(compact) == reference:
        decimals += 1
        compact = f"{value:.{decimals}f}"
    return compact


def _analyze_cox_survival(request: SurvivalResultsRequest) -> SurvivalResultsResponse:
    """Cox proportional-hazards branch: the treatment-effect hazard ratio with Wald inference.

    Reuses the survival response shape — ``chi_square`` carries the Wald ``z²`` (1 df) and the
    ``hazard_ratio*`` effect-size fields are populated. The descriptive per-arm ``expected`` counts
    come from an unweighted log-rank pass over the same data (risk-set expectations are
    test-agnostic); when even that is undefined the observed counts stand in, which cannot happen
    for a fit that converged (a converged Cox fit needs events in both arms' risk experience).
    """
    control = request.control_arm
    treatment = request.treatment_arm
    result = cox_ph_treatment_effect(
        control.durations,
        control.events_observed,
        treatment.durations,
        treatment.events_observed,
        request.alpha,
    )
    if result is None:
        control_has_events = any(control.events_observed)
        treatment_has_events = any(treatment.events_observed)
        if not (control_has_events or treatment_has_events):
            raise UndefinedSurvivalComparisonError(translate("errors.schemas.survival_cox_no_events"))
        if control_has_events != treatment_has_events:
            raise UndefinedSurvivalComparisonError(translate("errors.schemas.survival_cox_events_one_arm"))
        raise UndefinedSurvivalComparisonError(translate("errors.schemas.survival_cox_undefined"))

    log_rank = weighted_k_sample_log_rank_test(
        [
            (control.durations, control.events_observed),
            (treatment.durations, treatment.events_observed),
        ],
        request.alpha,
    )
    expected = (
        log_rank["expected_by_arm"]
        if log_rank is not None
        else [float(result["events_control"]), float(result["events_treatment"])]
    )
    arm_summaries = [
        SurvivalArmSummary(
            n=int(result["n_control"]),
            observed=int(result["events_control"]),
            expected=expected[0],
        ),
        SurvivalArmSummary(
            n=int(result["n_treatment"]),
            observed=int(result["events_treatment"]),
            expected=expected[1],
        ),
    ]
    curves = [
        [
            _survival_curve_point(point)
            for point in kaplan_meier_estimate(arm.durations, arm.events_observed, request.alpha)
        ]
        for arm in (control, treatment)
    ]

    is_significant = bool(result["is_significant"])
    confidence_percent = (1 - Decimal(str(request.alpha))) * 100
    interpretation = translate(
        "results.interpretation.cox_ph",
        {
            "hazardRatio": _format_compared_value(result["hazard_ratio"], 1),
            "ciLevel": format(confidence_percent.normalize(), "f"),
            "ciLower": _format_compared_value(result["hr_ci_lower"], 1),
            "ciUpper": _format_compared_value(result["hr_ci_upper"], 1),
            "z": _format_test_statistic(result["z_statistic"]),
            "pValue": _format_p_value_at_alpha(result["p_value"], request.alpha),
            "significance": _significance_text(is_significant),
        },
    )
    return SurvivalResultsResponse(
        chi_square=_reported_chi_square(float(result["wald_chi_square"])),
        chi_square_unrounded=float(result["wald_chi_square"]),
        degrees_of_freedom=1,
        p_value=result["p_value"],
        is_significant=is_significant,
        test_type="cox",
        hazard_ratio=result["hazard_ratio"],
        hazard_ratio_ci_lower=result["hr_ci_lower"],
        hazard_ratio_ci_upper=result["hr_ci_upper"],
        log_hazard_ratio=result["log_hazard_ratio"],
        log_hazard_ratio_se=result["standard_error"],
        observed_control=arm_summaries[0].observed,
        expected_control=arm_summaries[0].expected,
        observed_treatment=arm_summaries[1].observed,
        expected_treatment=arm_summaries[1].expected,
        n_control=arm_summaries[0].n,
        n_treatment=arm_summaries[1].n,
        arm_summaries=arm_summaries,
        control_curve=curves[0],
        treatment_curve=curves[1],
        verdict=_survival_verdict(is_significant, request.alpha),
        interpretation=interpretation,
    )


def _survival_curve_point(point: dict[str, Any]) -> SurvivalCurvePoint:
    return SurvivalCurvePoint(
        time=point["time"],
        survival=point["survival"],
        at_risk=point["at_risk"],
        n_events=point["n_events"],
        std_error=point["std_error"],
        ci_lower=point["ci_lower"],
        ci_upper=point["ci_upper"],
    )


def _survival_verdict(is_significant: bool, alpha: float) -> str:
    # The log-rank test reports only whether the two survival curves differ (no signed direction), so
    # the verdict is a two-state call, mirroring the omnibus / categorical analyzers.
    return translate(
        "results.survival.verdict_difference"
        if is_significant
        else "results.survival.verdict_no_difference",
        {"alpha": _format_alpha(alpha)},
    )

