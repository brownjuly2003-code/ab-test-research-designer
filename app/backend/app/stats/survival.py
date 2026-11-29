"""Survival analysis — the Kaplan-Meier estimator and the log-rank test family.

Where the binary / continuous analyzers compare a *scalar* outcome measured once per subject, a
time-to-event experiment measures, per subject, a **duration** and whether the event was actually
observed or the subject was **censored** (still event-free at last follow-up). That censored
observation carries real information — the subject survived at least that long — which a naive
"mean time" comparison throws away. Two analyzers cover the two-arm case, sharing the same input
(two arms, each a parallel pair of durations + observed-event flags):

* **Kaplan-Meier product-limit estimator** — the non-parametric survival curve per arm.
  ``S(t) = Π_{t_i <= t} (1 - d_i / n_i)`` over the distinct event times ``t_i``, where ``d_i`` is the
  number of events at ``t_i`` and ``n_i`` the number still at risk (observed time ``>= t_i``; a
  censoring tie at ``t_i`` is treated as occurring just after any events there, the standard
  convention). Pointwise variance is **Greenwood's formula**
  ``Var(S(t)) = S(t)^2 · Σ_{t_i <= t} d_i / (n_i (n_i - d_i))`` giving a normal-approximation
  confidence interval ``S(t) ± z · sqrt(Var)`` clamped to ``[0, 1]``. The step points (time,
  survival, at-risk n, events, CI) are returned so the frontend can draw the survival curve.

* **Log-rank (Mantel-Cox) test** — the two-sample test of "do the survival curves differ?". Over the
  pooled ordered event times, at each event time the risk set is a 2×2 table (arm × event/no-event);
  under the null the arm-1 event count is hypergeometric with expectation ``e_1 = d · n_1 / n`` and
  variance ``v = d · (n_1/n) · (n_2/n) · (n - d) / (n - 1)`` (``v = 0`` when ``n = 1``). Summing gives
  ``O_1 - E_1`` and ``V``; the statistic ``χ² = (O_1 - E_1)² / V`` is referred to a chi-square with
  one degree of freedom. It weights every event time equally (the unweighted log-rank), which is most
  powerful under proportional hazards.

* **Weighted k-sample log-rank** (added on explicit request 2026-07-06, un-deferring the 5.4
  deferrals for >2 arms and Fleming-Harrington weights) — one generalization covers both axes. Over
  the pooled event times, with ``d_j(t)`` / ``n_j(t)`` the per-arm events and risk set and
  ``d(t)`` / ``n(t)`` their totals,

      w(t)  = S(t-)^ρ · (1 - S(t-))^γ        (pooled left-continuous Kaplan-Meier; w ≡ 1 when ρ=γ=0)
      z_j   = Σ_t w(t) · (d_j - d·n_j/n)                       for all arms except the reference
      V_jj  = Σ_t w(t)² · d(n-d)/(n-1) · (n_j/n)(1 - n_j/n)
      V_jl  = -Σ_t w(t)² · d(n-d)/(n-1) · n_j·n_l/n²
      χ²    = zᵀ V⁻¹ z,   df = k - 1.

  ``G(ρ, γ)`` is the Fleming-Harrington family: ``ρ=γ=0`` is the unweighted log-rank (most powerful
  under proportional hazards), ``ρ>0, γ=0`` emphasizes **early** differences (weights fall with S),
  ``ρ=0, γ>0`` emphasizes **late** differences. The k=2 unweighted case reduces exactly to
  :func:`log_rank_test` (pinned by a test). ``V`` is inverted via the existing
  ``cuped.solve_linear_system`` (Gaussian elimination, singular → ``None`` → the caller's 400).

Sources (checked against the literature at implementation time, not from memory): Kaplan & Meier,
"Nonparametric estimation from incomplete observations" (JASA, 1958); Greenwood (1926); Mantel (1966)
/ Cox (1972); Harrington & Fleming, "A class of rank test procedures for censored survival data"
(Biometrika, 1982); Klein & Moeschberger, *Survival Analysis* ch. 7 (the k-sample statistic and its
covariance). The log-rank χ² and Kaplan-Meier estimates are frozen against the canonical
**Freireich et al. (1963)** 6-MP-vs-placebo leukemia dataset (published log-rank χ² ≈ 16.79,
p ≈ 4.2e-5); the k-sample and weighted variants are frozen against ``lifelines 0.30.3``
(``multivariate_logrank_test``, exact agreement) cross-checked with ``statsmodels 0.14.6``
(``survdiff(weight_type="fh")``, ≤6e-15) in ``scratchpad/verify_ksample_weighted_logrank.py``;
neither is a runtime dependency. Stdlib-only, pure functions reusing ``srm.chi_square_cdf`` for the
χ²(df) tail; the response shapes are assembled in the service layer.

Cox proportional-hazards treatment-effect estimation is implemented separately in ``stats.cox_ph``.
Still explicitly OUT OF SCOPE for this log-rank/Kaplan-Meier module: multi-covariate Cox,
parametric survival (Weibull / exponential), competing risks, survival sample-size / power, and
median-survival estimation.
"""

import math
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from decimal import Context, Decimal
from fractions import Fraction
from statistics import NormalDist
from typing import Any, NamedTuple

from app.backend.app.stats.cuped import solve_linear_system
from app.backend.app.stats.srm import chi_square_sf

# The request schema also bounds individual arm sizes.
MAX_SURVIVAL_TOTAL = 200_000

_STANDARD_NORMAL = NormalDist()


def _validate_arm(durations: list[float], events: list[bool]) -> None:
    if len(durations) != len(events):
        raise ValueError("durations and events must have the same length")
    if len(durations) == 0:
        raise ValueError("each arm needs at least one observation")
    if any(not math.isfinite(value) for value in durations):
        raise ValueError("survival durations must be finite")
    if any(value < 0 for value in durations):
        raise ValueError("survival durations must be non-negative")


def _event_risk_sets(
    arms: list[tuple[list[float], list[bool]]],
) -> Iterator[tuple[float, list[int], list[int]]]:
    """Yield pooled event times with per-arm counts at risk and events at that time."""
    event_counts = [
        Counter(t for t, observed in zip(durations, events, strict=True) if observed)
        for durations, events in arms
    ]
    event_times = sorted({t for counts in event_counts for t in counts})
    if not event_times:
        return
    follow_up = [sorted(durations) for durations, _ in arms]
    for t in event_times:
        # Subjects censored at t are still at risk for events at t.
        at_risk = [len(times) - bisect_left(times, t) for times in follow_up]
        yield t, at_risk, [counts[t] for counts in event_counts]


def kaplan_meier_estimate(
    durations: list[float], events: list[bool], alpha: float = 0.05
) -> list[dict[str, Any]]:
    """Kaplan-Meier product-limit survival curve with Greenwood pointwise confidence intervals.

    ``durations[i]`` is subject ``i``'s observed time and ``events[i]`` is ``True`` when the event was
    observed (``False`` when the subject was right-censored). Returns one step point per distinct event
    time, each a dict with ``time``, ``survival`` S(t), ``at_risk`` n (subjects with duration ``>= t``),
    ``n_events`` d, ``variance`` (Greenwood), ``std_error`` and the confidence bounds ``ci_lower`` /
    ``ci_upper`` (normal approximation, clamped to ``[0, 1]``). When S(t) reaches 0 (every remaining
    at-risk subject had the event) Greenwood's variance is undefined and the CI collapses to the point
    estimate 0. A fully censored arm has no event times and yields an empty list.
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    _validate_arm(durations, events)

    z = -_STANDARD_NORMAL.inv_cdf(alpha / 2)

    # Carry guard digits between events so rounding each reported float cannot shift a crossing.
    product_context = Context(prec=34)
    product_limit = Decimal(1)
    greenwood_sum = 0.0  # running Σ d_i / (n_i (n_i - d_i))
    points: list[dict[str, Any]] = []
    for event_time, (at_risk,), (n_events,) in _event_risk_sets([(durations, events)]):
        product_limit = product_context.divide(product_context.multiply(product_limit, at_risk - n_events), at_risk)
        survival = float(product_limit)
        if at_risk - n_events > 0:
            greenwood_sum += n_events / (at_risk * (at_risk - n_events))
            variance = survival * survival * greenwood_sum
            std_error = math.sqrt(variance)
            half_width = z * std_error
            ci_lower = max(0.0, survival - half_width)
            ci_upper = min(1.0, survival + half_width)
        else:
            # S(t) hit 0: the last at-risk subjects all had the event, Greenwood's variance is undefined.
            variance = 0.0
            std_error = 0.0
            ci_lower = 0.0
            ci_upper = 0.0
        points.append(
            {
                "time": float(event_time),
                "survival": survival,
                "at_risk": at_risk,
                "n_events": n_events,
                "variance": variance,
                "std_error": std_error,
                "ci_lower": ci_lower,
                "ci_upper": ci_upper,
            }
        )
    return points


class _LogRankResult(NamedTuple):
    chi_square: float
    p_value: float
    observed: list[int]
    expected: list[float]
    first_contrast_variance: float


def log_rank_test(
    durations1: list[float],
    events1: list[bool],
    durations2: list[float],
    events2: list[bool],
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Two-sample log-rank (Mantel-Cox) test comparing two survival curves.

    Arm 1 is the reference for ``O_1 - E_1``; the statistic is symmetric in the arms so the χ² is the
    same either way. Returns the χ² statistic (1 df), its p-value (chi-square upper tail), the observed
    and expected event counts per arm, the pooled variance ``V``, the significance verdict and each
    arm's ``n`` and total events. Returns ``None`` when ``V = 0`` — no events occur in either arm (a
    fully censored comparison), so the statistic is undefined — which the caller surfaces as a 400
    rather than inventing a χ².
    """
    result = _compute_log_rank([(durations1, events1), (durations2, events2)], alpha, 0.0, 0.0)
    if result is None:
        return None
    observed1, observed2 = result.observed
    expected1, expected2 = result.expected
    return {
        "chi_square": result.chi_square,
        "df": 1,
        "p_value": result.p_value,
        "observed1": observed1,
        "expected1": expected1,
        "observed2": observed2,
        "expected2": expected2,
        "variance": result.first_contrast_variance,
        "n1": len(durations1),
        "n2": len(durations2),
        "events1": observed1,
        "events2": observed2,
        "is_significant": result.p_value < alpha,
        "alpha": alpha,
    }


def weighted_k_sample_log_rank_test(
    arms: list[tuple[list[float], list[bool]]],
    alpha: float = 0.05,
    rho: float = 0.0,
    gamma: float = 0.0,
) -> dict[str, Any] | None:
    """Weighted k-sample log-rank test — the ``G(ρ, γ)`` Fleming-Harrington family over ``k >= 2`` arms.

    ``arms`` is a list of ``(durations, events_observed)`` pairs, one per arm. ``ρ = γ = 0`` is the
    unweighted log-rank (for ``k = 2`` it reduces exactly to :func:`log_rank_test`); ``ρ > 0``
    up-weights early event times, ``γ > 0`` late ones. The statistic is the quadratic form
    ``zᵀ V⁻¹ z`` over ``k - 1`` arms' weighted observed-minus-expected sums, referred to a
    chi-square with ``k - 1`` degrees of freedom.

    Returns the χ², df and p-value plus per-arm ``n`` / observed / (unweighted) expected event counts
    for the readout. Returns ``None`` when the statistic is undefined — no events anywhere, or a
    singular covariance matrix (e.g. an arm whose subjects are all censored before the first pooled
    event time carries no information) — which the caller surfaces as a 400.
    """
    result = _compute_log_rank(arms, alpha, rho, gamma)
    if result is None:
        return None
    return {
        "chi_square": result.chi_square,
        "df": len(arms) - 1,
        "p_value": result.p_value,
        "rho": rho,
        "gamma": gamma,
        "n_by_arm": [len(durations) for durations, _ in arms],
        "observed_by_arm": result.observed,
        "expected_by_arm": result.expected,
        "is_significant": result.p_value < alpha,
        "alpha": alpha,
    }


def _compute_log_rank(
    arms: list[tuple[list[float], list[bool]]], alpha: float, rho: float, gamma: float,
) -> _LogRankResult | None:
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if len(arms) < 2:
        raise ValueError("the k-sample log-rank test needs at least two arms")
    if rho < 0 or gamma < 0:
        raise ValueError("Fleming-Harrington exponents must be non-negative")
    for durations, events in arms:
        _validate_arm(durations, events)

    total = sum(len(durations) for durations, _ in arms)
    if total > MAX_SURVIVAL_TOTAL:
        raise ValueError(f"survival total observations exceed the {MAX_SURVIVAL_TOTAL} cap")

    k = len(arms)
    # Two arms need only the first score. For more arms, choose the reference
    # after the weighted variances are known.
    score_count = k if k > 2 else 1
    observed = [0] * k
    expected = [0.0] * k
    expected_correction = [0.0] * k
    z = [0.0] * score_count
    covariance = [[0.0] * score_count for _ in range(score_count)]
    survival_before = 1.0  # pooled left-continuous KM: S(t-) just before the current event time
    for _, at_risk_by_arm, events_by_arm in _event_risk_sets(arms):
        at_risk = sum(at_risk_by_arm)
        events_here = sum(events_by_arm)
        # The weight uses S at the *previous* event time (left-continuous), so the first weight under
        # ρ > 0 is exactly 1 — the statsmodels/lifelines convention the freeze pinned.
        weight = (
            (survival_before**rho) * ((1.0 - survival_before) ** gamma)
            if (rho > 0 or gamma > 0)
            else 1.0
        )
        for j in range(k):
            observed[j] += events_by_arm[j]
            # Kahan summation keeps repeated fractional shares accurate without storing all event times.
            increment = events_here * at_risk_by_arm[j] / at_risk - expected_correction[j]
            updated = expected[j] + increment
            expected_correction[j] = (updated - expected[j]) - increment
            expected[j] = updated
        for j in range(score_count):
            # Swapping two arms negates this integer numerator exactly.
            numerator = events_by_arm[j] * at_risk - events_here * at_risk_by_arm[j]
            z[j] += weight * (numerator / at_risk)
        if at_risk > 1:
            event_product = events_here * (at_risk - events_here)
            denominator = at_risk**2 * (at_risk - 1)
            weight_sq = weight * weight
            for j in range(score_count):
                risk_j = at_risk_by_arm[j]
                variance = event_product * risk_j * (at_risk - risk_j) / denominator
                covariance[j][j] += weight_sq * variance
                for m in range(j + 1, score_count):
                    risk_m = at_risk_by_arm[m]
                    off_diagonal = -weight_sq * (event_product * risk_j * risk_m / denominator)
                    covariance[j][m] += off_diagonal
                    covariance[m][j] += off_diagonal
        survival_before *= 1.0 - events_here / at_risk

    if k > 2:
        # Omitting a low-variance arm would recover its small contribution by
        # subtracting large entries during elimination. Omit the largest variance
        # and break ties by the observations so permutations solve the same system.
        arm_order = sorted(
            range(k), key=lambda j: (covariance[j][j], sorted(zip(*arms[j], strict=True))),
        )
        contrast_arms = arm_order[:-1]
        z = [z[j] for j in contrast_arms]
        covariance = [[covariance[j][m] for m in contrast_arms] for j in contrast_arms]
    else:
        contrast_arms = [0]

    if rho == gamma == 0:
        for j, arm in enumerate(contrast_arms):
            if z[j] != 0 and (expected[arm] == observed[arm] or (k == 2 and expected[1] == observed[1])):
                # The two floating-point sums disagree about zero. The unweighted
                # risk shares are rational, so resolve the cancellation exactly.
                exact_expected = sum(
                    Fraction(sum(deaths) * risk[arm], sum(risk))
                    for _, risk, deaths in _event_risk_sets(arms)
                )
                z[j] = float(observed[arm] - exact_expected)

    first_contrast_variance = covariance[0][0]
    if k > 2:
        # Standardize the scores and covariance together so the rank check is
        # independent of the weight scale of each arm. This preserves zᵀ V⁻¹ z.
        scales = [math.sqrt(row[j]) for j, row in enumerate(covariance)]
        if 0.0 in scales:
            return None
        z = [score / scale for score, scale in zip(z, scales, strict=True)]
        covariance = [
            [value / (scales[j] * scales[m]) for m, value in enumerate(row)]
            for j, row in enumerate(covariance)
        ]
    solved = solve_linear_system(covariance, z)
    if solved is None:
        # No events anywhere, or a singular covariance (an arm contributing no information): the
        # quadratic form is undefined. Surfaced by the caller as a 400.
        return None
    chi_square = sum(z_j * s_j for z_j, s_j in zip(z, solved, strict=True))
    if not math.isfinite(chi_square) or chi_square < 0:
        return None

    p_value = min(1.0, max(0.0, chi_square_sf(chi_square, k - 1)))
    return _LogRankResult(chi_square, p_value, observed, expected, first_contrast_variance)
