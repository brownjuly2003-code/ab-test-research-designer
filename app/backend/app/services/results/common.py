"""Shared helpers for post-hoc results analyzers."""
from __future__ import annotations

from decimal import Decimal
from statistics import NormalDist

from app.backend.app.i18n import translate
from app.backend.app.schemas.api import ResultsResponse

_STANDARD_NORMAL = NormalDist()


def standard_normal_cdf(value: float) -> float:
    return _STANDARD_NORMAL.cdf(value)


def _format_alpha(alpha: float) -> str:
    return f"{alpha:.3f}" if round(alpha, 3) == alpha else str(alpha)


def _confidence_percent(alpha: float, *, keep_decimal: bool = False) -> str:
    tail_percent = Decimal(str(alpha)) * 100
    confidence = 100 - tail_percent
    if 100 - confidence != tail_percent:
        return f"(100 − {tail_percent.normalize():g})"
    if keep_decimal and confidence == confidence.to_integral_value():
        return f"{confidence:.1f}"
    return format(confidence.normalize(), "f")


def _format_observed_value(value: float, *, signed: bool = False, places: int = 4) -> str:
    if value and not round(value, places):
        return f"{value:+}" if signed else str(value)
    return f"{value:+.{places}f}" if signed else f"{value:.{places}f}"


def _format_observed_pair(control: float, treatment: float, *, places: int = 4) -> tuple[str, str]:
    labels = _format_observed_value(control, places=places), _format_observed_value(treatment, places=places)
    if control != treatment and labels[0] == labels[1]:
        return str(control), str(treatment)
    return labels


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


def _reported_interval_bound(value: float, places: int) -> float:
    """Keep a nonzero endpoint on its side of the null when rounding the report."""
    return round(value, places) or value


def _format_p_value_at_alpha(p_value: float, alpha: float) -> str:
    """Keep the displayed p-value on the same side of alpha as the computed value."""
    if p_value == 0:
        # A positive tail may underflow. Its displayed bound must still imply p < alpha.
        return f"< {min(alpha, 0.001)}"
    compact = f"{p_value:.6g}"
    rounded = float(compact)
    if min(p_value, rounded) <= alpha <= max(p_value, rounded):
        return str(p_value)
    return compact


def _relative_change_pct(effect: float, control: float) -> float | None:
    return effect / control * 100 if control != 0 else None


def _significance_text(is_significant: bool) -> str:
    return translate(
        "results.significance.significant"
        if is_significant
        else "results.significance.not_significant"
    )


def _verdict(is_significant: bool, effect: float, alpha: float) -> str:
    alpha_str = _format_alpha(alpha)
    if not is_significant:
        return translate("results.verdict.no_difference", {"alpha": alpha_str})
    if effect > 0:
        return translate("results.verdict.uplift", {"alpha": alpha_str})
    if effect < 0:
        return translate("results.verdict.decline", {"alpha": alpha_str})
    return translate("results.verdict.significant", {"alpha": alpha_str})


def _degenerate_response(
    *,
    metric_type: str,
    ci_level: float,
    control_rate: float | None = None,
    treatment_rate: float | None = None,
    observed_effect_relative: float | None = None,
    ci_lower: float = 0.0,
    ci_upper: float = 0.0,
) -> ResultsResponse:
    return ResultsResponse(
        metric_type=metric_type,
        observed_effect=0.0,
        observed_effect_relative=observed_effect_relative,
        control_rate=control_rate,
        treatment_rate=treatment_rate,
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=ci_level,
        p_value=1.0,
        test_statistic=0.0,
        is_significant=False,
        power_achieved=0.0,
        verdict=translate("results.verdict.degenerate"),
        interpretation=translate("results.interpretation.degenerate"),
    )


def _bounded_probability(value: float) -> float:
    return min(1.0, max(0.0, value))
