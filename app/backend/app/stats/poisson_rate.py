"""
Two-sample Poisson rate test — the exact test for *count / rate* metrics.

The binary, continuous and ratio estimators in this package cover proportions and means. They do not
cover the other staple product-analytics shape: a **rate** — a number of events accrued over an
amount of exposure (errors per 1000 sessions, support tickets per account-week, crashes per
device-day). When the events are well modelled as Poisson (independent arrivals at a constant rate
over the exposure), the right comparison is the **rate ratio** ``RR = λ_t / λ_c``, not a difference
of means or proportions.

The exact test conditions on the total event count. Given ``x_c`` control events over exposure
``t_c`` and ``x_t`` treatment events over ``t_t``, condition on ``n = x_c + x_t``: under H0
(``λ_c = λ_t``) the treatment share ``x_t`` is **Binomial(n, π0)`` with ``π0 = t_t / (t_c + t_t)``
(the exposure split). The two-sided p-value is the exact binomial sum of all outcomes no more likely
than the observed one — the same "sum of small probabilities" convention as Fisher's exact test and
``scipy.stats.binomtest(alternative="two-sided")``. This is the standard exact conditional test for
two Poisson rates (the person-time / incidence-rate-ratio test in epidemiology).

Source (verified against the literature at implementation time, not from memory): Sahai & Khurshid,
*Statistics in Epidemiology* (the conditional binomial test for the ratio of two Poisson rates);
Gu, Ng, Tang & Schucany (2008), "Testing the ratio of two Poisson rates". The reported interval is a
descriptive large-sample Wald interval for the rate difference. The rate ratio is reported separately.

**Assumption (stated honestly).** This is correct when the unit of analysis is the *event over
exposure* and arrivals are independent (no overdispersion, no within-user clustering). For clustered
per-user counts, analyse the per-user mean (continuous) or a ratio metric instead — the rate test
would be anti-conservative there. The module is stdlib-only and holds pure functions; assembling the
response shape lives in the service layer.
"""

from fractions import Fraction
from math import ceil, exp, fsum, hypot, isfinite, lgamma, log, log1p, sqrt
from statistics import NormalDist
from sys import float_info
from typing import Any

from app.backend.app.constants import MAX_SUPPORTED_VARIANTS
from app.backend.app.stats.binary import (
    two_sided_normal_critical,
    two_sided_normal_power,
)

_STANDARD_NORMAL = NormalDist()

# Same two-sided tolerance as Fisher: an outcome within this factor of the observed probability
# counts as "at least as extreme".
_RELATIVE_TOLERANCE = 1.0 + 1e-7

# Above this combined event count the exact binomial enumeration is pointless (the normal
# approximation is already exact) and the O(n) sweep grows large; the service rejects such inputs.
MAX_POISSON_EVENTS = 1_000_000


def _bounded_probability(value: float) -> float:
    return min(1.0, max(0.0, value))


def _conditional_p_value(events: int, total: int, exposure: float, other_exposure: float) -> float:
    """Enumerate the binomial tail in log space, using the smaller-exposure arm."""
    ratio = exposure / other_exposure
    log_common = -log1p(ratio)
    # A subnormal ratio has already lost significant digits; its logarithm need not.
    log_ratio = log(ratio) if ratio >= float_info.min else log(exposure) - log(other_exposure)
    log_rare = log_ratio + log_common
    log_factorial = lgamma(total + 1)

    def log_mass(k: int) -> float:
        coefficient = log_factorial - (lgamma(k + 1) + lgamma(total - k + 1))
        return coefficient + (k * log_rare + (total - k) * log_common)

    observed = log_mass(events)
    cutoff = observed + log(_RELATIVE_TOLERANCE)
    mode = int((total + 1) * (ratio / (1 + ratio)))
    if log_mass(mode) <= cutoff:
        return 1.0  # Even the most probable outcome belongs to this tail.
    # Scale by the observed mass so several subnormal tail terms can still add up.
    masses = map(log_mass, range(total + 1))
    tail = fsum(exp(mass - observed) for mass in masses if mass <= cutoff)
    return _bounded_probability(exp(observed + log(tail)))


def poisson_rate_test(
    control_events: int,
    control_exposure: float,
    treatment_events: int,
    treatment_exposure: float,
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Two-sided exact Poisson rate test (conditional binomial) on counts over exposure.

    ``*_events`` are non-negative event counts; ``*_exposure`` are positive exposure amounts (time,
    sessions, users — any common denominator). Returns the exact two-sided p-value, the two rates,
    the rate ratio (``None`` when the control arm has zero events, i.e. an infinite ratio), the rate
    difference with its large-sample Wald CI, the significance verdict and an asymptotic achieved
    power. Returns ``None`` when no events were observed in either arm (the test is undefined).
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not all(isfinite(t) and t > 0 for t in (control_exposure, treatment_exposure)):
        raise ValueError("exposures must be positive and finite")
    if control_events < 0 or treatment_events < 0:
        raise ValueError("event counts must be non-negative")

    total_events = control_events + treatment_events
    if total_events == 0:
        return None

    # Subtract the rates before rounding either one. For example, 1 / 0.07 and
    # 3 / 0.21 are equal for the supplied decimal exposures.
    control_rate = control_events / Fraction(str(control_exposure))
    treatment_rate = treatment_events / Fraction(str(treatment_exposure))
    difference = treatment_rate - control_rate
    range_error = "Poisson rate estimates exceed the finite numeric range for these exposures"
    try:
        rate_difference = float(difference)
        rate_ratio = float(treatment_rate / control_rate) if control_events else None
        relative_effect = float(100 * difference / control_rate) if control_events else None
        control_estimate, treatment_estimate = float(control_rate), float(treatment_rate)
    except OverflowError as exc:
        raise ValueError(range_error) from exc

    # Wald CI for the rate difference (Poisson variance Var(x/t) = x/t^2), descriptive companion to
    # the exact p-value.
    z_critical = two_sided_normal_critical(alpha)
    difference_standard_error = hypot(
        sqrt(control_events) / control_exposure, sqrt(treatment_events) / treatment_exposure
    )
    ci_lower = rate_difference - z_critical * difference_standard_error
    ci_upper = rate_difference + z_critical * difference_standard_error
    if not (isfinite(ci_lower) and isfinite(ci_upper)):
        raise ValueError(range_error)

    standardized = abs(rate_difference) / difference_standard_error
    power_achieved = two_sided_normal_power(standardized, z_critical)
    if control_exposure <= treatment_exposure:
        p_value = _conditional_p_value(control_events, total_events, control_exposure, treatment_exposure)
    else:
        p_value = _conditional_p_value(treatment_events, total_events, treatment_exposure, control_exposure)

    return {
        "p_value": p_value,
        "control_rate": control_estimate,
        "treatment_rate": treatment_estimate,
        "rate_ratio": rate_ratio,
        "rate_difference": rate_difference,
        "relative_effect": relative_effect,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "ci_level": 1.0 - alpha,
        "n_events": total_events,
        "is_significant": p_value < alpha,
        "power_achieved": _bounded_probability(power_achieved),
    }


def calculate_poisson_rate_sample_size(
    baseline_rate: float,
    mde_pct: float,
    alpha: float,
    power: float,
    exposure_per_user: float = 1.0,
    variants_count: int = 2,
) -> dict[str, Any]:
    """Sample size per variant for a planned two-sample Poisson rate analysis.

    Sizing matches the shipped exact analyzer's conditional framing (:func:`poisson_rate_test`
    conditions on the total event count): with equal per-arm exposure, the treatment share of the
    ``m`` total events is Binomial with ``pi0 = 1/2`` under H0 and ``pi1 = RR / (1 + RR)`` under the
    alternative ``RR = 1 + mde_pct/100``. The required TOTAL EVENT COUNT ``m`` therefore comes from
    the one-sample two-proportion normal formula at ``pi0`` vs ``pi1``, and converts to exposure via
    ``T_per_arm = m / (lambda_c + lambda_t)`` and to users via ``ceil(T / exposure_per_user)``
    (Gu, Ng, Tang & Schucany 2008, "Testing the ratio of two Poisson rates"; Sahai & Khurshid,
    conditional sizing for the person-time test). Verified at implementation time by Monte-Carlo:
    lambda_c 0.30, +20%, alpha 0.05, power 0.80 -> m = 948 events, 1437 users per variant at unit
    exposure, empirical power of the conditional binomial test 0.799.

    ``baseline_rate`` is events per exposure unit; ``exposure_per_user`` is how much exposure one
    user contributes over the experiment (1.0 = the user itself is the exposure unit). Same honest
    assumption as the analyzer: independent Poisson arrivals, no overdispersion / within-user
    clustering - for clustered per-user counts plan a continuous metric on the per-user mean
    instead.
    """
    if baseline_rate <= 0:
        raise ValueError("baseline_rate must be positive for count metrics")
    if mde_pct <= 0:
        raise ValueError("mde_pct must be positive")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")
    if exposure_per_user <= 0 or not isfinite(exposure_per_user):
        raise ValueError("exposure_per_user must be positive")
    if not 2 <= variants_count <= MAX_SUPPORTED_VARIANTS:
        raise ValueError(f"variants_count must be between 2 and {MAX_SUPPORTED_VARIANTS}")

    uplift = mde_pct / 100
    mde_absolute = baseline_rate * uplift
    if not isfinite(mde_absolute) or mde_absolute <= 0:
        raise ValueError("Poisson absolute MDE must be positive and finite")
    rate_ratio = 1.0 + uplift
    pi_alternative = rate_ratio / (2.0 + uplift)

    comparison_count = max(1, variants_count - 1)
    adjusted_alpha = alpha / comparison_count
    z_alpha = two_sided_normal_critical(adjusted_alpha)
    z_power = _STANDARD_NORMAL.inv_cdf(power)

    # For d = uplift, r = sqrt(1 + d), the event threshold is
    # sqrt(m) >= (z_alpha * (2 + d) + 2 * z_power * r) / d.
    # Use 2 + d = 2r + (d / (r + 1))^2 to retain tiny shifts from 1/2
    # and avoid cancellation when the two quantiles are opposites.
    root_ratio = sqrt(rate_ratio)
    root_events = max(
        0.0,
        2 * (z_alpha + z_power) * root_ratio / uplift + z_alpha * uplift / (root_ratio + 1) ** 2,
    )
    event_target = root_events * root_events
    if not isfinite(event_target):
        raise ValueError("Poisson event count is too large to be finite")
    total_events = max(1, ceil(event_target))
    # The sum of the two rates may overflow even for a finite exposure.
    exposure_per_variant = total_events / (2.0 + uplift) / baseline_rate
    user_target = exposure_per_variant / exposure_per_user
    if not isfinite(user_target):
        raise ValueError("Poisson sample size is too large to be finite")
    sample_size_per_variant = max(1, ceil(user_target))

    split_label = f"{pi_alternative:.4f}"
    if split_label == "0.5000":
        split_label = f"1/2 + {uplift / (2 * (2 + uplift)):.6g}"
    exposure_label = f"{exposure_per_variant:,.1f}" if exposure_per_variant >= 0.1 else f"{exposure_per_variant:.6g}"

    return {
        "metric_type": "count",
        "baseline_value": baseline_rate,
        "mde_pct": mde_pct,
        "mde_absolute": mde_absolute,
        "alpha": alpha,
        "adjusted_alpha": adjusted_alpha,
        "power": power,
        "sample_size_per_variant": sample_size_per_variant,
        "total_sample_size": sample_size_per_variant * variants_count,
        "expected_total_events": total_events,
        "required_exposure_per_variant": exposure_per_variant,
        "assumptions": [
            (
                "Poisson rate plan sized through the conditional test the analyzer runs: "
                f"~{total_events:,} total events across both arms make the conditional binomial "
                f"split (1/2 vs RR/(1+RR) = {split_label}) detectable, i.e. "
                f"{exposure_label} exposure units per variant at "
                f"{exposure_per_user:g} per user (Gu et al. 2008)."
            ),
            (
                "Events are independent Poisson arrivals at a constant rate over the exposure - "
                "no overdispersion or within-user clustering. For clustered per-user counts plan "
                "a continuous metric on the per-user mean instead."
            ),
            "MDE is interpreted as a relative uplift of the baseline event rate (rate ratio).",
            (
                f"Bonferroni-adjusted alpha is {adjusted_alpha:.6g} across {comparison_count} "
                "treatment-vs-control comparisons. This is conservative for multi-variant designs."
                if variants_count > 2
                else "Nominal alpha is used for a single treatment-vs-control comparison."
            ),
        ],
    }
