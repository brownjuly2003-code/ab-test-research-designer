"""Poisson rate (count) analyzer."""
from __future__ import annotations

from typing import Any

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import ObservedResultsCount, ResultsResponse
from app.backend.app.stats.poisson_rate import MAX_POISSON_EVENTS, poisson_rate_test

from .common import (
    _confidence_percent,
    _degenerate_response,
    _format_compared_value,
    _format_observed_pair,
    _format_observed_value,
    _format_p_value_at_alpha,
    _verdict,
)


def _analyze_count(obs: ObservedResultsCount | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("count observations are required")
    if obs.control_events + obs.treatment_events > MAX_POISSON_EVENTS:
        # The exact binomial enumeration is only worthwhile up to the cap; beyond it the normal
        # approximation is exact and far cheaper.
        raise ValueError(translate("errors.schemas.count_events_too_large"))

    result = poisson_rate_test(
        obs.control_events,
        obs.control_exposure,
        obs.treatment_events,
        obs.treatment_exposure,
        obs.alpha,
    )
    if result is None:
        # No events in either arm: the rate test carries no signal.
        return _degenerate_response(metric_type="count", ci_level=1 - obs.alpha)

    rate_difference = result["rate_difference"]
    rate_ratio = result["rate_ratio"]
    relative_effect = result["relative_effect"]
    is_significant = result["is_significant"]

    return ResultsResponse(
        metric_type="count",
        observed_effect=rate_difference,
        observed_effect_relative=relative_effect,
        control_rate=None,
        treatment_rate=None,
        ci_lower=result["ci_lower"],
        ci_upper=result["ci_upper"],
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=rate_ratio if rate_ratio is not None else 0.0,
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, rate_difference, obs.alpha),
        interpretation=_interpretation_count(result, obs.alpha),
        effect_size=rate_ratio,
        effect_size_label=translate("results.effect_size.rate_ratio"),
    )


def _interpretation_count(result: dict[str, Any], alpha: float) -> str:
    significance_text = translate(
        "results.significance.significant"
        if result["is_significant"]
        else "results.significance.not_significant"
    )
    control, treatment = _format_observed_pair(result["control_rate"], result["treatment_rate"], places=6)
    rate_ratio_text = (
        _format_compared_value(result["rate_ratio"], 1)
        if result["rate_ratio"] is not None
        else translate("results.count.rate_ratio_undefined")
    )
    return translate(
        "results.interpretation.count",
        {
            "treatmentRate": treatment,
            "controlRate": control,
            "rateRatio": rate_ratio_text,
            "rateDifference": _format_observed_value(result["rate_difference"], signed=True, places=6),
            "ciLevel": _confidence_percent(alpha, keep_decimal=True),
            "ciLower": _format_observed_value(result["ci_lower"], places=6),
            "ciUpper": _format_observed_value(result["ci_upper"], places=6),
            "pValue": _format_p_value_at_alpha(result["p_value"], alpha),
            "significance": significance_text,
        },
    )

