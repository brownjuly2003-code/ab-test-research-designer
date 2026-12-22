"""Student-t distribution CDF and quantile via stdlib only.

Numerical recipes' regularized incomplete beta is used so the runtime tree
keeps its zero-`scipy` posture. Accuracy is bounded by the continued-fraction
tolerance `_BETACF_EPS` (3e-7): `t_cdf` matches `scipy.stats.t.cdf` to ~1e-7
for df >= 1, and `t_ppf` inherits that through bisection (~1e-6 on the
quantile). For df > 1e6 we fall back to the standard normal because the
t-distribution converges to it and the continued fraction loses precision.
"""

import math
import warnings
from statistics import NormalDist

from app.backend.app.stats.binary import two_sided_normal_critical

_NORMAL = NormalDist()
_LARGE_DF = 1e6
_BETACF_MAX_ITER = 200
_BETACF_EPS = 3.0e-7


class StudentTConvergenceWarning(RuntimeWarning):
    """Raised when the regularized incomplete beta continued fraction
    fails to reach `_BETACF_EPS` within `_BETACF_MAX_ITER` iterations.

    In practice this never fires for df >= 1 and x in [0, 1]; we surface
    it so a future numerical regression cannot fail silently.
    """


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function."""
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1.0e-30:
        d = 1.0e-30
    d = 1.0 / d
    h = d
    for m in range(1, _BETACF_MAX_ITER + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1.0e-30:
            d = 1.0e-30
        c = 1.0 + aa / c
        if abs(c) < 1.0e-30:
            c = 1.0e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1.0e-30:
            d = 1.0e-30
        c = 1.0 + aa / c
        if abs(c) < 1.0e-30:
            c = 1.0e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _BETACF_EPS:
            return h
    warnings.warn(
        f"_betacf did not converge in {_BETACF_MAX_ITER} iterations "
        f"(a={a}, b={b}, x={x}); returning best estimate",
        StudentTConvergenceWarning,
        stacklevel=2,
    )
    return h


def _betainc_regularized(a: float, b: float, x: float, *, scale: float = 1.0) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return scale
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        fraction = _betacf(a, b, x)
        if log_bt < -700:
            # Apply every factor before rounding a subnormal probability.
            return math.exp(log_bt + math.log(scale * fraction / a))
        return scale * (math.exp(log_bt) * fraction / a)
    return scale * (1.0 - math.exp(log_bt) * _betacf(b, a, 1.0 - x) / b)


def t_pdf(value: float, df: float) -> float:
    """Student-t density with the same large-df limit as the CDF and quantile."""
    if not math.isfinite(df) or df <= 0 or df >= _LARGE_DF:
        return _NORMAL.pdf(value)
    log_density = (
        math.lgamma((df + 1) / 2) - math.lgamma(df / 2)
        - 0.5 * math.log(df * math.pi) - (df + 1) / 2 * math.log1p(value * value / df)
    )
    return math.exp(log_density)


def _t_tail(value: float, df: float, *, scale: float) -> float:
    """Scaled two-sided tail for a finite value and finite positive df."""
    square = value * value
    if math.isinf(square):
        # I_x(a, 1/2) = x^a / (a B(a, 1/2)) to relative O(x) here. The
        # logarithm of x is representable even if x = df / (df + t²) is not.
        a = df / 2
        log_tail = (
            a * (math.log(df) - 2 * math.log(abs(value)))
            + math.lgamma(a + 0.5) - math.lgamma(a + 1) - math.lgamma(0.5) + math.log(scale)
        )
        return math.exp(log_tail)

    denominator = df + square
    x = df / denominator
    if x > (df + 2) / (df + 5):
        # Compute 1−x directly on the complementary beta branch, including near t=0.
        return scale * (1 - _betainc_regularized(0.5, df / 2, square / denominator))
    return _betainc_regularized(df / 2, 0.5, x, scale=scale)


def two_sided_t_p_value(value: float, df: float) -> float:
    """P(|T| >= |value|), preserving subnormal probabilities in both tails."""
    if not math.isfinite(df) or df <= 0 or df >= _LARGE_DF:
        return math.erfc(abs(value) / math.sqrt(2.0))
    if math.isinf(value):
        return 0.0
    return _t_tail(value, df, scale=1.0)


def t_cdf(value: float, df: float) -> float:
    """Cumulative probability P(T <= value) for Student-t with `df` degrees of freedom.

    Falls back to standard normal for df beyond _LARGE_DF or when df is
    not finite/positive (defensive, matches the historical contract).
    """
    if not math.isfinite(df) or df <= 0:
        return _NORMAL.cdf(value)
    if df >= _LARGE_DF:
        return _NORMAL.cdf(value)
    if not math.isfinite(value):
        return 0.0 if value < 0 else 1.0
    half = _t_tail(value, df, scale=0.5)
    return 1.0 - half if value >= 0 else half


def t_sf(value: float, df: float) -> float:
    """Upper tail P(T > value) for Student-t, without the ``1 - cdf`` cancellation.

    ``t_cdf`` already computes the tail: ``half`` is exactly P(T > |value|),
    and the CDF is one minus it. Returning ``half`` directly keeps the tail
    accurate to the continued-fraction tolerance instead of losing every digit
    the subtraction cancels. Falls back to the normal tail on the same
    degrees-of-freedom boundaries ``t_cdf`` uses.
    """
    if not math.isfinite(df) or df <= 0 or df >= _LARGE_DF:
        return 0.5 * math.erfc(value / math.sqrt(2.0))
    if not math.isfinite(value):
        return 1.0 if value < 0 else 0.0
    half = _t_tail(value, df, scale=0.5)
    return half if value >= 0 else 1.0 - half


def f_sf(f_value: float, df1: float, df2: float) -> float:
    """Survival function P(F > f_value) for the F distribution with ``(df1, df2)`` degrees of freedom.

    The upper tail of the F CDF via the regularized-incomplete-beta identity
    ``P(F > f) = I_{df2/(df1·f + df2)}(df2/2, df1/2)`` (Abramowitz & Stegun 26.6.2), reusing the same
    continued-fraction ``_betainc_regularized`` the Student-t CDF uses — no new special function. Used
    by Welch's heteroscedastic one-way ANOVA, whose reference distribution is an F with a fractional
    denominator df. Returns 1.0 for ``f_value <= 0`` (all the mass lies above a non-positive F).
    Matches ``scipy.stats.f.sf`` to ~1e-7 (the incomplete-beta continued-fraction tolerance) for the
    df ranges Welch produces.
    """
    if not (math.isfinite(df1) and math.isfinite(df2)) or df1 <= 0 or df2 <= 0:
        raise ValueError("F degrees of freedom must be positive and finite")
    if f_value <= 0:
        return 1.0
    scaled_f = df1 * f_value
    denominator = scaled_f + df2
    x = df2 / denominator
    # On the complementary beta branch compute 1-x from F directly. For a
    # small positive F, x can round to one while the lower tail is measurable.
    if x > (df2 + 2) / (df1 + df2 + 4):
        return 1.0 - _betainc_regularized(df1 / 2.0, df2 / 2.0, scaled_f / denominator)
    return _betainc_regularized(df2 / 2.0, df1 / 2.0, x)


def t_ppf(probability: float, df: float) -> float:
    """Inverse Student-t CDF via bisection on `t_cdf`.

    The bracket is expanded geometrically so heavy-tailed cases (df=1,
    probability near 0 or 1) still converge — fixed-50 brackets clip to
    that bound and silently return wrong quantiles.
    """
    if not 0.0 < probability < 1.0:
        raise ValueError("probability must be in (0, 1)")
    if not math.isfinite(df) or df <= 0:
        return _NORMAL.inv_cdf(probability)
    if df >= _LARGE_DF:
        return _NORMAL.inv_cdf(probability)
    lo, hi = -2.0, 2.0
    while t_cdf(lo, df) >= probability and lo > -1.0e9:
        lo *= 2.0
    while t_cdf(hi, df) <= probability and hi < 1.0e9:
        hi *= 2.0
    if not (t_cdf(lo, df) < probability < t_cdf(hi, df)):
        raise RuntimeError(
            f"t_ppf failed to bracket probability={probability} for df={df}"
        )
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < probability:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def two_sided_t_critical(alpha: float, df: float, *, scale: float = 1.0) -> float:
    """Positive Welch critical value times a positive scale, or infinity on overflow."""
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not math.isfinite(df) or df <= 0 or df >= _LARGE_DF:
        return two_sided_normal_critical(alpha) * scale
    # Even a Cauchy quantile is inside t_ppf's bracket at these levels (Welch df >= 1).
    if alpha >= 1e-8:
        return -t_ppf(alpha / 2, df) * scale

    # The two-sided tail is I_x(a, 1/2), with a=df/2 and x=df/(df+t²).
    # On [0,x], the beta integrand's (1-u)^(-1/2) factor lies between
    # 1 and (1-x)^(-1/2). These bounds bracket log(x) even if x underflows.
    a = df / 2
    log_factor = math.lgamma(a + 0.5) - math.lgamma(a + 1) - math.lgamma(0.5)
    log_alpha = math.log(alpha)
    upper = (log_alpha - log_factor) / a
    lower = upper + 0.5 * math.log(-math.expm1(upper)) / a
    for _ in range(60):
        mid = (lower + upper) / 2
        if mid == lower or mid == upper:
            break
        x = math.exp(mid)
        log_tail = log_factor + a * mid + 0.5 * math.log(-math.expm1(mid)) + math.log(_betacf(a, 0.5, x))
        if log_tail < log_alpha:
            lower = mid
        else:
            upper = mid
    log_x = (lower + upper) / 2
    log_critical = 0.5 * (math.log(df) + math.log(-math.expm1(log_x)) - log_x)
    try:
        return math.exp(log_critical + math.log(scale))
    except OverflowError:
        return math.inf
