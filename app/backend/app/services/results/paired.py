"""Paired-sample analyzers (paired t / Wilcoxon / McNemar)."""
from __future__ import annotations

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import PairedResultsRequest, PairedResultsResponse
from app.backend.app.stats.paired import (
    mcnemar_test,
    paired_t_test,
    wilcoxon_signed_rank_test,
)

from .common import (
    _confidence_percent,
    _format_observed_pair,
    _format_observed_value,
    _format_p_value_at_alpha,
    _reported_interval_bound,
    _significance_text,
    _verdict,
)


def analyze_paired_results(request: PairedResultsRequest) -> PairedResultsResponse:
    """Dispatch a paired-family test (paired t / Wilcoxon signed-rank / McNemar) on paired samples.

    Separate from ``analyze_results`` because the observations are paired (two measurements of the same
    unit) rather than two independent arms. A degenerate paired t / Wilcoxon input (fewer than two
    usable pairs, zero difference variance / all magnitudes tied) raises ``ValueError`` — mapped to
    HTTP 400 by the global handler — rather than inventing a p-value; McNemar is always well-defined
    (no discordant pairs is a valid ``p = 1``).
    """
    if request.test_type == "paired_t":
        return _analyze_paired_t(request)
    if request.test_type == "wilcoxon":
        return _analyze_wilcoxon(request)
    return _analyze_mcnemar(request)


def _analyze_paired_t(request: PairedResultsRequest) -> PairedResultsResponse:
    result = paired_t_test(request.control_values, request.treatment_values, request.alpha)
    if result is None:
        raise ValueError(translate("errors.schemas.paired_t_degenerate"))
    is_significant = result["is_significant"]
    effect = result["mean_difference"]
    ci_lower, ci_upper = result["ci_lower"], result["ci_upper"]
    control_mean, treatment_mean = _format_observed_pair(result["control_mean"], result["treatment_mean"])
    interpretation = translate(
        "results.interpretation.paired_t",
        {
            "treatmentMean": treatment_mean,
            "controlMean": control_mean,
            "meanDiff": f"{effect:+}",
            "tStat": _format_observed_value(result["test_statistic"]),
            "df": str(result["degrees_of_freedom"]),
            "ciLevel": _confidence_percent(request.alpha),
            "ciLower": str(ci_lower),
            "ciUpper": str(ci_upper),
            "cohenDz": _format_observed_value(result["effect_size"]),
            "pValue": _format_p_value_at_alpha(result["p_value"], request.alpha),
            "significance": _significance_text(is_significant),
        },
    )
    return PairedResultsResponse(
        test_type="paired_t",
        n_pairs=result["n_pairs"],
        effect=effect,
        effect_label=translate("results.paired.effect.mean_difference"),
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=1 - request.alpha,
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        effect_size=result["effect_size"],
        effect_size_label=translate("results.effect_size.cohens_dz"),
        verdict=_verdict(is_significant, effect, request.alpha),
        interpretation=interpretation,
    )


def _analyze_wilcoxon(request: PairedResultsRequest) -> PairedResultsResponse:
    result = wilcoxon_signed_rank_test(
        request.control_values, request.treatment_values, request.alpha
    )
    if result is None:
        raise ValueError(translate("errors.schemas.wilcoxon_degenerate"))
    is_significant = result["is_significant"]
    effect = result["pseudomedian"]
    ci_lower, ci_upper = result["ci_lower"], result["ci_upper"]
    interpretation = translate(
        "results.interpretation.wilcoxon",
        {
            "pseudomedian": f"{effect:+}",
            "wStat": f"{result['test_statistic']:.1f}",
            "nNonzero": str(result["n_nonzero"]),
            "nZero": str(result["n_zero_differences"]),
            "ciLevel": _confidence_percent(request.alpha),
            "ciLower": str(ci_lower),
            "ciUpper": str(ci_upper),
            "rankBiserial": _format_observed_value(result["effect_size"]),
            "pValue": _format_p_value_at_alpha(result["p_value"], request.alpha),
            "significance": _significance_text(is_significant),
        },
    )
    return PairedResultsResponse(
        test_type="wilcoxon",
        n_pairs=result["n_pairs"],
        effect=effect,
        effect_label=translate("results.paired.effect.pseudomedian"),
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=1 - request.alpha,
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        effect_size=result["effect_size"],
        effect_size_label=translate("results.effect_size.rank_biserial"),
        n_zero_differences=result["n_zero_differences"],
        verdict=_verdict(is_significant, effect, request.alpha),
        interpretation=interpretation,
    )


def _analyze_mcnemar(request: PairedResultsRequest) -> PairedResultsResponse:
    result = mcnemar_test(request.control_values, request.treatment_values, request.alpha)
    is_significant = result["is_significant"]
    effect = result["proportion_difference"]
    odds_ratio = result["odds_ratio"]
    method_text = translate(
        "results.mcnemar.method_exact"
        if result["method"] == "exact"
        else "results.mcnemar.method_chi_square"
    )
    odds_ratio_text = (
        f"{odds_ratio:.4f}"
        if odds_ratio is not None
        else translate("results.mcnemar.odds_ratio_undefined")
    )
    interpretation = translate(
        "results.interpretation.mcnemar",
        {
            "b": str(result["discordant_positive"]),
            "c": str(result["discordant_negative"]),
            "nDiscordant": str(result["n_discordant"]),
            "proportionDiff": f"{effect * 100:+.4f}",
            "oddsRatio": odds_ratio_text,
            "method": method_text,
            "pValue": _format_p_value_at_alpha(result["p_value"], request.alpha),
            "significance": _significance_text(is_significant),
        },
    )
    return PairedResultsResponse(
        test_type="mcnemar",
        n_pairs=result["n_pairs"],
        effect=round(effect, 6),
        effect_label=translate("results.paired.effect.proportion_difference"),
        ci_lower=_reported_interval_bound(result["ci_lower"], 6),
        ci_upper=_reported_interval_bound(result["ci_upper"], 6),
        ci_level=1 - request.alpha,
        p_value=result["p_value"],
        test_statistic=round(result["test_statistic"], 4),
        is_significant=is_significant,
        effect_size=round(odds_ratio, 4) if odds_ratio is not None else None,
        effect_size_label=translate("results.effect_size.odds_ratio"),
        method=result["method"],
        n_discordant=result["n_discordant"],
        discordant_positive=result["discordant_positive"],
        discordant_negative=result["discordant_negative"],
        verdict=_verdict(is_significant, effect, request.alpha),
        interpretation=interpretation,
    )

