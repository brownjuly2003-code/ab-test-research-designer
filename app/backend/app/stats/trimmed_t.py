"""Yuen–Welch trimmed-means t-test on raw continuous samples: a robust two-sample location test that
compares γ-trimmed means with a Winsorized-variance standard error and Welch–Satterthwaite degrees of
freedom, paired with a Student-t confidence interval for the trimmed-mean difference.

Where the Student / Welch t-test compares the *arithmetic* means, a single heavy tail — the usual
shape of revenue, order value, session length — inflates the variance and drags the mean, so the
ordinary t-test loses power and its interval balloons. Trimming a fixed fraction γ from each tail
before estimating the location (Yuen 1974) keeps the efficiency of a mean-based test under a clean
Gaussian centre while staying robust to the tails: the estimand is the population trimmed mean, the
standard error uses the Winsorized variance (the trimmed observations are pulled in to the trimming
cutoffs rather than discarded, which is what makes the variance of the trimmed mean estimable), and
the reference law is a Student-t with Welch degrees of freedom on the effective (untrimmed) counts.

  * γ-trimmed mean — sort each arm, drop the lowest and highest ``g = floor(γ·n)`` observations, and
    average the remaining ``h = n − 2g`` (the "effective" sample size). γ = 0 recovers Welch's t-test
    on the raw means exactly.
  * Winsorized variance — replace the g lowest values with the (g+1)-th smallest and the g highest
    with the (g+1)-th largest, then take the sample sum of squares around the Winsorized mean. The
    squared standard error of the trimmed mean is ``SSD_win / (h·(h−1))``.
  * Welch–Satterthwaite df on the per-arm variance terms ``d_j = SSD_win,j / (h_j·(h_j−1))``:
    ``ν = (d_c + d_t)² / (d_c²/(h_c−1) + d_t²/(h_t−1))``; the statistic is ``(m_t − m_c)/√(d_c + d_t)``
    referred to Student-t(ν), and the interval is ``(m_t − m_c) ± t_{ν,1−α/2}·√(d_c + d_t)``.

The test is the robust complement to the rank-based Mann–Whitney (which tests stochastic dominance,
not a location difference) and to the bootstrap/permutation mean test (which keeps the non-robust mean
as its estimand): it answers "did the robust central location move?" with a parametric, deterministic
calculation — no resampling, so identical inputs always yield identical output.

Sources (checked against the literature at implementation time, not from memory): Yuen, "The two-sample
trimmed t for unequal population variances" (Biometrika 61, 1974); Wilcox, *Introduction to Robust
Estimation and Hypothesis Testing* (4th ed., 2017, §5.3 — the trimmed-mean t and Winsorized variance);
Tukey & McLaughlin (1963 — Winsorization). Cross-checked against ``scipy.stats.ttest_ind(a, b,
trim=γ, equal_var=False)`` and its ``confidence_interval`` at authoring time. The module is
stdlib-only (the Student-t CDF / quantile come from ``stats.student_t``) and holds pure functions;
assembling the response shape lives in the service layer.
"""

from math import isfinite
from typing import Any

from app.backend.app.stats.intervals import symmetric_test_interval
from app.backend.app.stats.resampling import common_integer_units
from app.backend.app.stats.student_t import t_cdf, t_pdf, t_ppf, t_sf
from app.backend.app.stats.welch import welch_standard_error_df

# Conventional default trimming fraction for Yuen's test (20% from each tail — Wilcox's default).
DEFAULT_TRIM = 0.2


def _bounded_probability(value: float) -> float:
    return min(1.0, max(0.0, value))


def trimmed_sample(values: list[float], tail_count: int) -> list[float]:
    """Return the observations left after trimming tail_count values from each tail."""
    return sorted(values)[tail_count : len(values) - tail_count]


def _trimmed_mean_variance(middle: list[int], total: int, g: int, unit: int) -> float:
    """Yuen's SSD_win / (h·(h−1)) in units of unit², using exact Winsorized sums."""
    h = len(middle)
    n = h + 2 * g
    lower, upper = middle[0], middle[-1]
    winsor_sum = total + g * (lower + upper)
    winsor_sum_squares = sum(x * x for x in middle) + g * (lower * lower + upper * upper)
    return (n * winsor_sum_squares - winsor_sum**2) / (n * h * (h - 1) * unit**2)


def trimmed_means_t_test(
    control: list[float],
    treatment: list[float],
    trim: float = DEFAULT_TRIM,
    alpha: float = 0.05,
) -> dict[str, Any] | None:
    """Yuen–Welch trimmed-means t-test for the difference ``treatment − control``.

    ``control`` / ``treatment`` are the raw observed values per arm. Returns the per-arm trimmed means
    and effective (untrimmed) sizes, the trimmed-mean difference, its Student-t confidence interval at
    level ``1 − alpha``, the two-sided p-value, the t-statistic and Welch degrees of freedom, an
    asymptotic achieved power (descriptive — the inference is the p-value), and the significance
    verdict. Returns ``None`` when the test is not evaluable: an effective per-arm size
    ``h = n − 2g`` below 2, or a zero pooled Winsorized variance (constant arms after Winsorization —
    a parametric location test has no standard error there; use the permutation or rank test instead).
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 <= trim < 0.5:
        raise ValueError("trim must be in [0, 0.5)")
    if any(not isfinite(value) for value in control) or any(
        not isfinite(value) for value in treatment
    ):
        raise ValueError("sample values must be finite")

    n_control = len(control)
    n_treatment = len(treatment)
    if n_control < 2 or n_treatment < 2:
        return None

    g_control = int(n_control * trim)
    g_treatment = int(n_treatment * trim)
    h_control = n_control - 2 * g_control
    h_treatment = n_treatment - 2 * g_treatment
    if h_control < 2 or h_treatment < 2:
        # Too few untrimmed observations to estimate the variance of a trimmed mean.
        return None

    retained, denominator = common_integer_units(
        trimmed_sample(control, g_control) + trimmed_sample(treatment, g_treatment)
    )
    control_units, treatment_units = retained[:h_control], retained[h_control:]
    spread = max(control_units[-1] - control_units[0], treatment_units[-1] - treatment_units[0])
    if spread == 0:
        return None
    # A binary unit at most half the span stays representable even for opposite float extremes.
    unit = 1 << max(0, spread.bit_length() - 2)
    control_sum, treatment_sum = sum(control_units), sum(treatment_units)
    standard_error, degrees_of_freedom = welch_standard_error_df(
        _trimmed_mean_variance(control_units, control_sum, g_control, unit), h_control,
        _trimmed_mean_variance(treatment_units, treatment_sum, g_treatment, unit), h_treatment,
    )
    difference = treatment_sum * h_control - control_sum * h_treatment
    scaled_effect = difference / (h_control * h_treatment * unit)
    test_statistic = scaled_effect / standard_error
    p_value = _bounded_probability(2.0 * t_sf(abs(test_statistic), degrees_of_freedom))

    t_critical = -t_ppf(alpha / 2.0, degrees_of_freedom)
    scaled_lower, scaled_upper = symmetric_test_interval(
        scaled_effect, standard_error, t_critical, p_value, alpha, lambda t: t_pdf(t, degrees_of_freedom),
    )
    original_unit = unit / denominator

    # Asymptotic achieved power (descriptive): probability the two-sided test rejects given a
    # non-centrality equal to the observed |t|, approximating the non-central t by a shifted central t
    # — the same shape the other distribution-free analyzers report.
    standardized = abs(test_statistic)
    power_achieved = t_sf(t_critical - standardized, degrees_of_freedom) + t_cdf(
        -t_critical - standardized, degrees_of_freedom
    )

    return {
        "trim": trim,
        "control_trimmed_mean": control_sum / (h_control * denominator),
        "treatment_trimmed_mean": treatment_sum / (h_treatment * denominator),
        "control_effective_n": h_control,
        "treatment_effective_n": h_treatment,
        "observed_diff": difference / (h_control * h_treatment * denominator),
        "p_value": p_value,
        "ci_lower": scaled_lower * original_unit,
        "ci_upper": scaled_upper * original_unit,
        "ci_level": 1.0 - alpha,
        "test_statistic": test_statistic,
        "degrees_of_freedom": degrees_of_freedom,
        "is_significant": p_value < alpha,
        "power_achieved": _bounded_probability(power_achieved),
    }
