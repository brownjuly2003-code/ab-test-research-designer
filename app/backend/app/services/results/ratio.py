"""Ratio metric post-hoc analyzer and shared response builder."""
from __future__ import annotations

from typing import Any

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import RatioResultsRequest, ResultsResponse
from app.backend.app.stats.ratio import compare_ratio_samples

from .common import (
    _confidence_percent,
    _format_p_value_at_alpha,
    _significance_text,
    _verdict,
)


def analyze_ratio_results(request: RatioResultsRequest) -> ResultsResponse:
    """Post-hoc delta-method z-test on a ratio metric from raw per-user pairs.

    The raw pairs and live aggregates share the same inference and response builder.
    A zero denominator sum or zero pooled variance makes the comparison undefined.
    """
    result = compare_ratio_samples(
        control_numerators=request.control_arm.numerators, control_denominators=request.control_arm.denominators,
        treatment_numerators=request.treatment_arm.numerators, treatment_denominators=request.treatment_arm.denominators,
        alpha=request.alpha,
    )
    if result is None:
        raise ValueError(translate("errors.schemas.ratio_degenerate"))
    return build_ratio_results_response(result, request.alpha)


def build_ratio_results_response(result: dict[str, Any], alpha: float) -> ResultsResponse:
    """Assemble a ``ResultsResponse`` from an already-computed ratio comparison
    (``stats.ratio.compare_ratios``).

    Kept separate from the math so the live executor can reuse ``result["effect"]`` and
    ``result["variance"]`` for the always-valid view without recomputing. Ratio metrics do not
    enter through ``ResultsRequest`` — they are computed live from the per-arm sufficient
    statistics. The per-arm ratios ``R̂`` are carried separately on the arm stats, so
    ``control_rate`` / ``treatment_rate`` stay ``None`` here (a ratio is not a percentage rate).
    """
    effect = result["effect"]
    relative_effect = result["relative_effect"]
    is_significant = result["is_significant"]
    ci_lower, ci_upper = result["ci_lower"], result["ci_upper"]
    control, treatment = result["control_ratio"], result["treatment_ratio"]
    control_text, treatment_text = f"{control:.6g}", f"{treatment:.6g}"
    if effect and control_text == treatment_text:
        control_text, treatment_text = str(control), str(treatment)
        if control == treatment:
            control_text, treatment_text = f"≈{control_text}", f"≈{treatment_text}"
    lower_text, effect_text, upper_text = (f"{value:.6g}" for value in (ci_lower, effect, ci_upper))
    if ((ci_lower != effect and lower_text == effect_text)
            or (ci_upper != effect and upper_text == effect_text)):
        lower_text, effect_text, upper_text = map(str, (ci_lower, effect, ci_upper))
    interpretation = translate(
        "results.interpretation.ratio",
        {
            "treatmentRatio": treatment_text,
            "controlRatio": control_text,
            "effect": effect_text if effect_text.startswith("-") else f"+{effect_text}",
            "ciLevel": _confidence_percent(alpha),
            "ciLower": lower_text,
            "ciUpper": upper_text,
            "pValue": _format_p_value_at_alpha(result["p_value"], alpha),
            "significance": _significance_text(is_significant),
        },
    )
    return ResultsResponse(
        metric_type="ratio",
        observed_effect=effect,
        observed_effect_relative=relative_effect,
        control_rate=None,
        treatment_rate=None,
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=result["ci_level"],
        p_value=result["p_value"],
        test_statistic=result["test_statistic"],
        is_significant=is_significant,
        power_achieved=result["power_achieved"],
        verdict=_verdict(is_significant, effect, alpha),
        interpretation=interpretation,
    )
