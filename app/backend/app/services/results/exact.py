"""Exact 2x2 binary analyzers: Fisher, Boschloo, Barnard."""
from __future__ import annotations

import math
from typing import Any

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import ObservedResultsBinary, ResultsResponse
from app.backend.app.stats.binary import newcombe_difference_interval, normal_ppf
from app.backend.app.stats.fisher_exact import (
    MAX_FISHER_EXACT_TOTAL,
    fisher_exact_odds_ratio_midp_ci,
    fisher_exact_test,
)
from app.backend.app.stats.unconditional_exact import (
    MAX_UNCONDITIONAL_EXACT_TOTAL,
    barnard_exact_test,
    boschloo_exact_test,
)

from .common import (
    _bounded_probability,
    _confidence_percent,
    _format_compared_value,
    _format_observed_pair,
    _format_observed_value,
    _format_p_value_at_alpha,
    _significance_text,
    _verdict,
    standard_normal_cdf,
)


def _analyze_fisher_exact(obs: ObservedResultsBinary | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("binary observations are required")
    if obs.control_users + obs.treatment_users > MAX_FISHER_EXACT_TOTAL:
        # The exact enumeration is only worthwhile on small tables; beyond the cap the
        # normal-approximation binary test is accurate and far cheaper.
        raise ValueError(translate("errors.schemas.fisher_exact_table_too_large"))

    result = fisher_exact_test(
        obs.control_conversions,
        obs.control_users,
        obs.treatment_conversions,
        obs.treatment_users,
    )
    return _binary_exact_response(
        obs,
        result,
        metric_type="fisher_exact",
        interpretation_key="results.interpretation.fisher_exact",
    )


def _analyze_boschloo_exact(obs: ObservedResultsBinary | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("binary observations are required")
    if obs.control_users + obs.treatment_users > MAX_UNCONDITIONAL_EXACT_TOTAL:
        # The unconditional grid-search is far heavier than Fisher's single-margin sweep; above the cap
        # the unconditional advantage over the z-test / Fisher test has vanished, so redirect the caller.
        raise ValueError(translate("errors.schemas.unconditional_exact_table_too_large"))

    result = boschloo_exact_test(
        obs.control_conversions,
        obs.control_users,
        obs.treatment_conversions,
        obs.treatment_users,
    )
    return _binary_exact_response(
        obs,
        result,
        metric_type="boschloo_exact",
        interpretation_key="results.interpretation.boschloo_exact",
    )


def _analyze_barnard_exact(obs: ObservedResultsBinary | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("binary observations are required")
    if obs.control_users + obs.treatment_users > MAX_UNCONDITIONAL_EXACT_TOTAL:
        # Same cap as Boschloo's — the nuisance-supremum grid search is the shared expensive part.
        raise ValueError(translate("errors.schemas.unconditional_exact_table_too_large"))

    result = barnard_exact_test(
        obs.control_conversions,
        obs.control_users,
        obs.treatment_conversions,
        obs.treatment_users,
    )
    return _binary_exact_response(
        obs,
        result,
        metric_type="barnard_exact",
        interpretation_key="results.interpretation.barnard_exact",
    )


def _binary_exact_response(
    obs: ObservedResultsBinary,
    result: dict[str, Any],
    *,
    metric_type: str,
    interpretation_key: str,
) -> ResultsResponse:
    """Assemble the ``ResultsResponse`` for a 2x2 exact analyzer.

    All three tests read the same 2x2 counts and report the same descriptive effect (risk difference +
    Newcombe CI, odds ratio + mid-p conditional CI, descriptive large-sample power) — they differ only
    in the p-value (supplied in ``result``), the ``metric_type`` tag, and the interpretation sentence's
    lead-in key. ``result`` carries the p-value plus the test-agnostic table statistics (rates, odds
    ratio, risk difference).
    """
    p1 = result["control_rate"]
    p2 = result["treatment_rate"]
    effect = result["risk_difference"]
    relative_effect = result["relative_risk_difference"]
    p_value = result["p_value"]
    is_significant = p_value < obs.alpha
    odds_ratio = result["odds_ratio"]

    # The p-value is exact. The risk-difference interval uses Newcombe's hybrid-score method (accurate
    # in exactly the small-n / rare-event regime where an exact test is the right analyzer). Achieved
    # power stays the large-sample normal approximation on the risk difference, framed as descriptive.
    z_critical = normal_ppf(1 - obs.alpha / 2)
    ci_lower, ci_upper = newcombe_difference_interval(
        obs.treatment_conversions,
        obs.treatment_users,
        obs.control_conversions,
        obs.control_users,
        obs.alpha,
    )
    ci_standard_error = math.sqrt(
        max((p1 * (1 - p1) / obs.control_users) + (p2 * (1 - p2) / obs.treatment_users), 0.0)
    )
    if ci_standard_error == 0:
        power_achieved = 0.0
    else:
        standardized = abs(effect) / ci_standard_error
        power_achieved = standard_normal_cdf(
            standardized - z_critical
        ) + standard_normal_cdf(-z_critical - standardized)

    # Mid-p conditional exact CI for the odds ratio — the honest completion of the exact family.
    # ``None`` when the margins are degenerate or the conditional support is too wide (large-sample
    # regime); a ``None`` upper limit means the interval is unbounded above (+∞).
    odds_ratio_ci = fisher_exact_odds_ratio_midp_ci(
        obs.control_conversions,
        obs.control_users,
        obs.treatment_conversions,
        obs.treatment_users,
        obs.alpha,
    )
    return ResultsResponse(
        metric_type=metric_type,
        observed_effect=effect * 100,
        observed_effect_relative=relative_effect * 100 if relative_effect is not None else None,
        control_rate=p1 * 100,
        treatment_rate=p2 * 100,
        ci_lower=ci_lower * 100,
        ci_upper=ci_upper * 100,
        ci_level=1 - obs.alpha,
        p_value=p_value,
        test_statistic=odds_ratio if odds_ratio is not None else 0.0,
        is_significant=is_significant,
        power_achieved=_bounded_probability(power_achieved),
        verdict=_verdict(is_significant, effect, obs.alpha),
        interpretation=_interpretation_binary_exact(
            interpretation_key=interpretation_key,
            p1=p1,
            p2=p2,
            effect=effect,
            odds_ratio=odds_ratio,
            p_value=p_value,
            is_significant=is_significant,
            odds_ratio_ci=odds_ratio_ci,
            alpha=obs.alpha,
        ),
        effect_size=odds_ratio,
        effect_size_label=translate("results.effect_size.odds_ratio"),
        effect_size_ci_lower=odds_ratio_ci[0] if odds_ratio_ci else None,
        effect_size_ci_upper=odds_ratio_ci[1] if odds_ratio_ci else None,
    )


def _interpretation_binary_exact(
    *,
    interpretation_key: str,
    p1: float,
    p2: float,
    effect: float,
    odds_ratio: float | None,
    p_value: float,
    is_significant: bool,
    odds_ratio_ci: tuple[float, float | None] | None = None,
    alpha: float,
) -> str:
    if odds_ratio is not None:
        odds_ratio_text = _format_compared_value(odds_ratio, 1)
    elif p1 > p2:
        odds_ratio_text = "∞"
    else:
        odds_ratio_text = translate("results.fisher_exact.odds_ratio_undefined")
    control, treatment = _format_observed_pair(p1 * 100, p2 * 100)
    interpretation = translate(
        interpretation_key,
        {
            "treatment": treatment,
            "control": control,
            "effect": _format_observed_value(effect * 100, signed=True),
            "oddsRatio": odds_ratio_text,
            "pValue": _format_p_value_at_alpha(p_value, alpha),
            "significance": _significance_text(is_significant),
        },
    )
    if odds_ratio_ci is not None:
        or_lower, or_upper = odds_ratio_ci
        interpretation += " " + translate(
            "results.fisher_exact.odds_ratio_midp_ci",
            {
                "ciLevel": _confidence_percent(alpha, keep_decimal=True),
                "lower": _format_compared_value(or_lower, 1),
                "upper": "∞" if or_upper is None else _format_compared_value(or_upper, 1),
            },
        )
    return interpretation

