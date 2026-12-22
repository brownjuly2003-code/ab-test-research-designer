"""Continuous and ranked two-sample analyzers."""
from __future__ import annotations

from math import isfinite, isinf
from statistics import mean
from typing import Any

from app.backend.app.i18n import get_current_language, translate
from app.backend.app.schemas.api import (
    DescriptiveTrimmedResult,
    ObservedResultsContinuous,
    ObservedResultsRanked,
    ObservedResultsResponse,
    ResultsResponse,
)
from app.backend.app.stats.bootstrap_permutation import bootstrap_permutation_test
from app.backend.app.stats.equivalence import tost_equivalence_test
from app.backend.app.stats.intervals import symmetric_test_interval
from app.backend.app.stats.mann_whitney import mann_whitney_u_test
from app.backend.app.stats.quantile_te import quantile_treatment_effect_test
from app.backend.app.stats.student_t import (
    t_cdf,
    t_pdf,
    t_sf,
    two_sided_t_critical,
    two_sided_t_p_value,
)
from app.backend.app.stats.trimmed_t import trimmed_means_t_test, trimmed_sample
from app.backend.app.stats.welch import welch_standard_error_df

from .common import (
    _bounded_probability,
    _confidence_percent,
    _degenerate_response,
    _format_alpha,
    _format_observed_pair,
    _format_observed_value,
    _format_p_value_at_alpha,
    _relative_change_pct,
    _significance_text,
    _verdict,
)


def _degenerate_location_response(metric_type: str, ci_level: float, control: float, treatment: float) -> ResultsResponse:
    # Equal, nonzero locations still establish a zero relative change when inference is unavailable.
    return _degenerate_response(
        metric_type=metric_type, ci_level=ci_level,
        observed_effect_relative=0.0 if control == treatment and control != 0 else None,
    )


def _continuous_t_response(
    *,
    control_mean: float,
    treatment_mean: float,
    standard_error: float,
    degrees_of_freedom: float,
    alpha: float,
    standard_error_unit: float = 1.0,
) -> ResultsResponse:
    """Build the continuous ``ResultsResponse`` from means + explicit SE and df.

    Shared by the ordinary Welch path and callers that supply a custom standard
    error / degrees of freedom (e.g. live CUPED common-slope ANCOVA). For a
    scaled SE, standard_error_unit converts the interval back into input units.
    """
    effect = treatment_mean - control_mean

    if standard_error == 0:
        return _degenerate_location_response("continuous", 1 - alpha, control_mean, treatment_mean)

    scaled_effect = effect / standard_error_unit
    test_statistic = scaled_effect / standard_error
    p_value = two_sided_t_p_value(test_statistic, degrees_of_freedom)
    t_critical = two_sided_t_critical(alpha, degrees_of_freedom)
    if isinf(t_critical):
        # The unscaled quantile can exceed the float range even when the
        # interval in outcome units fits. Scale the half-width in log space.
        margin = two_sided_t_critical(
            alpha, degrees_of_freedom, scale=standard_error * standard_error_unit
        )
        ci_lower, ci_upper = effect - margin, effect + margin
    else:
        scaled_lower, scaled_upper = symmetric_test_interval(
            scaled_effect, standard_error, t_critical, p_value, alpha, lambda t: t_pdf(t, degrees_of_freedom),
        )
        ci_lower, ci_upper = scaled_lower * standard_error_unit, scaled_upper * standard_error_unit
    if not (isfinite(ci_lower) and isfinite(ci_upper)):
        raise ValueError("Welch confidence interval exceeds the finite numeric range")
    is_significant = p_value < alpha
    upper_tail = t_sf(t_critical - abs(test_statistic), degrees_of_freedom)
    lower_tail = t_cdf(-t_critical - abs(test_statistic), degrees_of_freedom)
    power_achieved = upper_tail + lower_tail

    return ResultsResponse(
        metric_type="continuous",
        observed_effect=effect,
        observed_effect_relative=_relative_change_pct(effect, control_mean),
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=1 - alpha,
        p_value=p_value,
        test_statistic=test_statistic,
        is_significant=is_significant,
        power_achieved=_bounded_probability(power_achieved),
        verdict=_verdict(is_significant, effect, alpha),
        interpretation=translate(
            "results.interpretation.continuous",
            {
                "treatmentMean": _format_observed_value(treatment_mean),
                "controlMean": _format_observed_value(control_mean),
                "effect": _format_observed_value(effect, signed=True),
                "ciLevel": _confidence_percent(alpha, keep_decimal=True),
                "ciLower": _format_observed_value(ci_lower),
                "ciUpper": _format_observed_value(ci_upper),
                "pValue": _format_p_value_at_alpha(p_value, alpha),
            },
        ),
    )


def _analyze_continuous(obs: ObservedResultsContinuous | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("continuous observations are required")

    unit = max(obs.control_std, obs.treatment_std)
    standard_error, df = welch_standard_error_df(
        (obs.control_std / unit) ** 2 / obs.control_n, obs.control_n,
        (obs.treatment_std / unit) ** 2 / obs.treatment_n, obs.treatment_n,
    )
    return _continuous_t_response(
        control_mean=obs.control_mean,
        treatment_mean=obs.treatment_mean,
        standard_error=standard_error,
        degrees_of_freedom=df,
        alpha=obs.alpha,
        standard_error_unit=unit,
    )


def _analyze_equivalence(obs: ObservedResultsContinuous | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("continuous observations are required")
    if obs.equivalence_margin is None:
        raise ValueError("equivalence margin is required")

    result = tost_equivalence_test(
        control_mean=obs.control_mean,
        control_std=obs.control_std,
        control_n=obs.control_n,
        treatment_mean=obs.treatment_mean,
        treatment_std=obs.treatment_std,
        treatment_n=obs.treatment_n,
        margin=obs.equivalence_margin,
        alpha=obs.alpha,
    )
    if result is None:
        # Zero standard error in both arms: the TOST statistic is undefined.
        return _degenerate_location_response("equivalence", 1 - 2 * obs.alpha, obs.control_mean, obs.treatment_mean)

    effect = result["effect"]
    is_equivalent = result["is_equivalent"]
    cohens_d = result.get("cohens_d")

    return ResultsResponse(
        metric_type="equivalence",
        observed_effect=effect,
        observed_effect_relative=_relative_change_pct(effect, obs.control_mean),
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        # For an equivalence test a "positive" result means equivalence was demonstrated; the verdict
        # and interpretation carry the equivalence wording so this flag is not read as a difference.
        is_significant=is_equivalent,
        power_achieved=_bounded_probability(result["power_achieved"]),
        verdict=_equivalence_verdict(is_equivalent, result["margin"], obs.alpha),
        interpretation=_interpretation_equivalence(result, obs.alpha),
        effect_size=cohens_d,
        effect_size_label=(
            translate("results.effect_size.cohens_d") if cohens_d is not None else None
        ),
    )


def _format_equivalence_value(value: float, margin: float, *, signed: bool = False) -> str:
    text = _format_observed_value(value, signed=signed)
    rounded = float(text)
    if rounded != value and any(min(value, rounded) <= bound <= max(value, rounded) for bound in (-margin, margin)):
        return f"{value:+}" if signed else str(value)
    return text


def _equivalence_verdict(is_equivalent: bool, margin: float, alpha: float) -> str:
    placeholders = {"margin": _format_equivalence_value(margin, margin), "alpha": _format_alpha(alpha)}
    if is_equivalent:
        return translate("results.verdict.equivalent", placeholders)
    return translate("results.verdict.not_equivalent", placeholders)


def _interpretation_equivalence(result: dict[str, Any], alpha: float) -> str:
    margin = result["margin"]
    equivalence_text = translate(
        "results.equivalence.demonstrated"
        if result["is_equivalent"]
        else "results.equivalence.not_demonstrated"
    )
    return translate(
        "results.interpretation.equivalence",
        {
            "treatmentMean": _format_observed_value(result["treatment_mean"]),
            "controlMean": _format_observed_value(result["control_mean"]),
            "effect": _format_equivalence_value(result["effect"], margin, signed=True),
            "margin": _format_equivalence_value(margin, margin),
            "ciLevel": _confidence_percent(2 * alpha, keep_decimal=True),
            "ciLower": _format_equivalence_value(result["ci_lower"], margin),
            "ciUpper": _format_equivalence_value(result["ci_upper"], margin),
            "pValue": _format_p_value_at_alpha(result["p_value"], alpha),
            "equivalence": equivalence_text,
        },
    )


def _ranked_inference_text(result: dict[str, Any], alpha: float) -> dict[str, str]:
    return {
        "ciLevel": _confidence_percent(alpha, keep_decimal=True),
        "ciLower": _format_observed_value(result["ci_lower"]),
        "ciUpper": _format_observed_value(result["ci_upper"]),
        "pValue": _format_p_value_at_alpha(result["p_value"], alpha),
        "significance": _significance_text(result["is_significant"]),
    }


def _analyze_mann_whitney(obs: ObservedResultsRanked | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("ranked observations are required")

    result = mann_whitney_u_test(obs.control_values, obs.treatment_values, obs.alpha)
    if result is None:
        # Validated arms are nonempty, so every observation is tied here.
        return _degenerate_location_response("mann_whitney", 1 - obs.alpha, obs.control_values[0], obs.treatment_values[0])

    shift = result["hodges_lehmann_shift"]
    control_median = result["control_median"]
    is_significant = result["is_significant"]

    return ResultsResponse(
        metric_type="mann_whitney",
        observed_effect=shift,
        observed_effect_relative=_relative_change_pct(shift, control_median),
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, shift, obs.alpha),
        interpretation=_interpretation_mann_whitney(result, obs.alpha),
        effect_size=result["rank_biserial"],
        effect_size_label=translate("results.effect_size.rank_biserial"),
    )


def _interpretation_mann_whitney(result: dict[str, Any], alpha: float) -> str:
    control, treatment = _format_observed_pair(result["control_median"], result["treatment_median"])
    # Avoid implying no wins, a neutral effect or complete separation after rounding.
    percentage = result["common_language_effect"] * 100
    places = 1
    while percentage not in (0, 50, 100) and round(percentage, places) in (0, 50, 100):
        places += 1
    cles = f"{percentage:.{places}f}"
    method_text = translate(
        "results.mann_whitney.method_exact"
        if result["method"] == "exact"
        else "results.mann_whitney.method_asymptotic"
    )
    return translate(
        "results.interpretation.mann_whitney",
        {
            **_ranked_inference_text(result, alpha),
            "treatmentMedian": treatment,
            "controlMedian": control,
            "shift": _format_observed_value(result["hodges_lehmann_shift"], signed=True),
            "cles": cles.replace(".", ",") if get_current_language() == "ru" else cles,
            "uStatistic": f"{result['u_statistic']:.1f}",
            "method": method_text,
        },
    )


def _analyze_bootstrap(obs: ObservedResultsRanked | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("ranked observations are required")

    result = bootstrap_permutation_test(obs.control_values, obs.treatment_values, obs.alpha)
    if result is None:
        # An empty arm: the mean difference is undefined. (A fully tied pooled sample is a valid
        # p = 1 result, not degenerate, so it never reaches here.)
        return _degenerate_response(metric_type="bootstrap", ci_level=1 - obs.alpha)

    effect = result["observed_diff"]
    control_mean = result["control_mean"]
    is_significant = result["is_significant"]
    cohens_d = result["cohens_d"]

    return ResultsResponse(
        metric_type="bootstrap",
        observed_effect=effect,
        observed_effect_relative=_relative_change_pct(effect, control_mean),
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, effect, obs.alpha),
        interpretation=_interpretation_bootstrap(result, obs.alpha),
        effect_size=cohens_d,
        effect_size_label=translate("results.effect_size.cohens_d"),
    )


def _interpretation_bootstrap(result: dict[str, Any], alpha: float) -> str:
    control, treatment = _format_observed_pair(result["control_mean"], result["treatment_mean"])
    return translate(
        "results.interpretation.bootstrap",
        {
            **_ranked_inference_text(result, alpha),
            "treatmentMean": treatment,
            "controlMean": control,
            "effect": _format_observed_value(result["observed_diff"], signed=True),
            "permutations": str(result["n_resamples"]),
        },
    )


def _analyze_quantile(obs: ObservedResultsRanked | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("ranked observations are required")

    result = quantile_treatment_effect_test(
        obs.control_values, obs.treatment_values, obs.quantile, obs.alpha
    )
    if result is None:
        # An empty arm: the quantile difference is undefined. (A fully tied pooled sample is a valid
        # p = 1 result, not degenerate, so it never reaches here.)
        return _degenerate_response(metric_type="quantile", ci_level=1 - obs.alpha)

    effect = result["observed_diff"]
    control_quantile = result["control_quantile"]
    is_significant = result["is_significant"]

    return ResultsResponse(
        metric_type="quantile",
        observed_effect=effect,
        observed_effect_relative=_relative_change_pct(effect, control_quantile),
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, effect, obs.alpha),
        interpretation=_interpretation_quantile(result, obs.alpha),
    )


def _interpretation_quantile(result: dict[str, Any], alpha: float) -> str:
    control, treatment = _format_observed_pair(result["control_quantile"], result["treatment_quantile"])
    return translate(
        "results.interpretation.quantile",
        {
            "percentile": f"{result['quantile'] * 100:g}",
            **_ranked_inference_text(result, alpha),
            "treatmentQuantile": treatment,
            "controlQuantile": control,
            "effect": _format_observed_value(result["observed_diff"], signed=True),
            "permutations": str(result["n_resamples"]),
        },
    )


def _analyze_trimmed_t(obs: ObservedResultsRanked | None) -> ObservedResultsResponse:
    if obs is None:
        raise ValueError("ranked observations are required")

    result = trimmed_means_t_test(obs.control_values, obs.treatment_values, obs.trim, obs.alpha)
    if result is None:
        control = trimmed_sample(obs.control_values, int(len(obs.control_values) * obs.trim))
        treatment = trimmed_sample(obs.treatment_values, int(len(obs.treatment_values) * obs.trim))
        control_mean = mean(control)
        effect = mean(treatment) - control_mean
        return DescriptiveTrimmedResult(
            metric_type="trimmed_t",
            observed_effect=effect,
            observed_effect_relative=_relative_change_pct(effect, control_mean),
            ci_level=1 - obs.alpha,
            ci_lower=None, ci_upper=None, p_value=None, test_statistic=None,
            is_significant=None, power_achieved=None,
            verdict=translate(
                "results.verdict.trimmed_t_insufficient" if min(len(control), len(treatment)) < 2
                else "results.verdict.degenerate"
            ),
            interpretation=translate("results.interpretation.trimmed_t_descriptive", {"effect": _format_observed_value(effect, signed=True)}),
        )

    effect = result["observed_diff"]
    control_trimmed_mean = result["control_trimmed_mean"]
    is_significant = result["is_significant"]

    return ResultsResponse(
        metric_type="trimmed_t",
        observed_effect=effect,
        observed_effect_relative=_relative_change_pct(effect, control_trimmed_mean),
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, effect, obs.alpha),
        interpretation=_interpretation_trimmed_t(result, obs.alpha),
    )


def _interpretation_trimmed_t(result: dict[str, Any], alpha: float) -> str:
    control, treatment = _format_observed_pair(result["control_trimmed_mean"], result["treatment_trimmed_mean"])
    return translate(
        "results.interpretation.trimmed_t",
        {
            "trimPct": f"{result['trim'] * 100:g}",
            **_ranked_inference_text(result, alpha),
            "treatmentMean": treatment,
            "controlMean": control,
            "effect": _format_observed_value(result["observed_diff"], signed=True),
            "controlEffectiveN": str(result["control_effective_n"]),
            "treatmentEffectiveN": str(result["treatment_effective_n"]),
            "df": f"{result['degrees_of_freedom']:.1f}",
        },
    )
