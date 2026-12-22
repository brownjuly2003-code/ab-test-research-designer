"""Two-proportion z-test binary analyzer."""
from __future__ import annotations

import math

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import ObservedResultsBinary, ResultsResponse
from app.backend.app.stats.binary import (
    binomial_proportion_difference,
    newcombe_difference_interval,
    two_sided_normal_critical,
)

from .common import (
    _bounded_probability,
    _confidence_percent,
    _degenerate_response,
    _format_observed_pair,
    _format_observed_value,
    _format_p_value_at_alpha,
    _relative_change_pct,
    _verdict,
    standard_normal_cdf,
)


def _analyze_binary(obs: ObservedResultsBinary | None) -> ResultsResponse:
    if obs is None:
        raise ValueError("binary observations are required")

    p1 = obs.control_conversions / obs.control_users
    p2 = obs.treatment_conversions / obs.treatment_users
    effect = binomial_proportion_difference(
        obs.treatment_conversions, obs.treatment_users, obs.control_conversions, obs.control_users,
    )
    pooled_users = obs.control_users + obs.treatment_users
    pooled_successes = obs.control_conversions + obs.treatment_conversions
    pooled_rate = pooled_successes / pooled_users
    pooled_failure_rate = (pooled_users - pooled_successes) / pooled_users
    standard_error = math.sqrt(
        pooled_rate * pooled_failure_rate * (1 / obs.control_users + 1 / obs.treatment_users)
    )
    # Newcombe (1998) hybrid-score interval stays informative even when the pooled z-test has zero
    # standard error at the all-zero or all-one boundaries.
    ci_lower, ci_upper = newcombe_difference_interval(
        obs.treatment_conversions,
        obs.treatment_users,
        obs.control_conversions,
        obs.control_users,
        obs.alpha,
    )
    relative_effect = _relative_change_pct(effect, p1)

    if standard_error == 0:
        return _degenerate_response(
            metric_type="binary",
            ci_level=1 - obs.alpha,
            control_rate=round(p1 * 100, 4),
            treatment_rate=round(p2 * 100, 4),
            observed_effect_relative=relative_effect,
            ci_lower=ci_lower * 100,
            ci_upper=ci_upper * 100,
        )

    test_statistic = effect / standard_error
    p_value = math.erfc(abs(test_statistic) / math.sqrt(2.0))
    z_critical = two_sided_normal_critical(obs.alpha)
    is_significant = p_value < obs.alpha
    power_achieved = standard_normal_cdf(
        abs(test_statistic) - z_critical
    ) + standard_normal_cdf(-z_critical - abs(test_statistic))

    return ResultsResponse(
        metric_type="binary",
        observed_effect=effect * 100,
        observed_effect_relative=relative_effect,
        control_rate=p1 * 100,
        treatment_rate=p2 * 100,
        ci_lower=ci_lower * 100,
        ci_upper=ci_upper * 100,
        ci_level=1 - obs.alpha,
        p_value=p_value,
        test_statistic=test_statistic,
        is_significant=is_significant,
        power_achieved=_bounded_probability(power_achieved),
        verdict=_verdict(is_significant, effect, obs.alpha),
        interpretation=_interpretation_binary(
            p1=p1,
            p2=p2,
            effect=effect,
            ci_lower=ci_lower,
            ci_upper=ci_upper,
            alpha=obs.alpha,
            p_value=p_value,
            is_significant=is_significant,
        ),
    )


def _interpretation_binary(
    *,
    p1: float,
    p2: float,
    effect: float,
    ci_lower: float,
    ci_upper: float,
    alpha: float,
    p_value: float,
    is_significant: bool,
) -> str:
    significance_text = translate(
        "results.significance.significant"
        if is_significant
        else "results.significance.not_significant"
    )
    control, treatment = _format_observed_pair(p1 * 100, p2 * 100)
    return translate(
        "results.interpretation.binary",
        {
            "treatment": treatment,
            "control": control,
            "effect": _format_observed_value(effect * 100, signed=True),
            "ciLevel": _confidence_percent(alpha, keep_decimal=True),
            "ciLower": _format_observed_value(ci_lower * 100),
            "ciUpper": _format_observed_value(ci_upper * 100),
            "pValue": _format_p_value_at_alpha(p_value, alpha),
            "significance": significance_text,
        },
    )
