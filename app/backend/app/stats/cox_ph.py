"""Cox proportional-hazards model for the treatment effect — a hazard ratio with its Wald inference.

Scope (deliberate): the A/B-relevant Cox model with a **single binary covariate**, the treatment
indicator. That makes the partial likelihood one-dimensional, so the fit is a scalar Newton-Raphson
— no matrix algebra, no feature framework — while delivering exactly what the log-rank test cannot:
an **effect size**. The log-rank family (``stats.survival``) answers "do the survival curves
differ?"; the Cox hazard ratio answers "by how much" — ``HR = h_treatment(t) / h_control(t)``, the
constant multiplicative effect on the hazard under the proportional-hazards assumption
(``HR < 1``: treatment reduces the event hazard; ``HR > 1``: increases it).

Ties are handled with the **Efron (1977) approximation** (more accurate than Breslow, and the
default in lifelines / R's ``coxph``). For an event time with death set ``D`` (``|D| = d``), risk
set ``R`` and binary covariate ``x``:

    S0  = Σ_{i∈R} e^{βx_i}      S1 = Σ_{i∈R} x_i e^{βx_i}     (S2 ≡ S1 because x² = x)
    s0d = Σ_{i∈D} e^{βx_i}      s1d = Σ_{i∈D} x_i e^{βx_i}
    denom_l = S0 − (l/d)·s0d,   num_l = S1 − (l/d)·s1d,       l = 0..d−1

    score U(β)      = Σ_{i∈D} x_i − Σ_l num_l / denom_l
    information I(β) = Σ_l [ num_l/denom_l − (num_l/denom_l)² ]

Newton-Raphson starts at ``β = 0`` and limits each update to one log-hazard unit. The limit prevents
an oversized first step when the risk sets are highly imbalanced. Near the maximum the update takes
the full Newton step ``U/I``. Inference is Wald: ``SE = 1/√I(β̂)``, ``z = β̂/SE``, two-sided p from the normal,
``CI(HR) = exp(β̂ ± z_crit·SE)``. At ``β = 0`` the score statistic ``U²/I`` is the log-rank
statistic up to tie-handling — the family-consistency the tests pin.

Source (verified against the literature at implementation time, not from memory): Cox, "Regression
models and life-tables" (JRSS-B, 1972); Efron, "The efficiency of Cox's likelihood function for
censored data" (JASA, 1977); Therneau & Grambsch, *Modeling Survival Data* ch. 3. Cross-checked
numerically against BOTH ``statsmodels 0.14.6`` ``PHReg(ties="efron")`` (agreement ≤1e-10) and
``lifelines 0.30.3`` ``CoxPHFitter`` (≤3e-7) in ``scratchpad/verify_cox_ph.py`` before this module
was written; the frozen Freireich numbers (β = −1.5721251488, SE = 0.4123967177, HR = 0.207604)
are reproduced by the unit tests. Neither library is a runtime dependency; this module is
stdlib-only and holds pure functions — the response shape is assembled in the service layer.

Explicitly OUT OF SCOPE (documented deferrals): multi-covariate Cox (adjustment / stratification),
time-varying covariates, Breslow ties, baseline-hazard / survival-function estimation,
proportional-hazards diagnostics (Schoenfeld residuals).
"""

import math
from fractions import Fraction
from statistics import NormalDist

from app.backend.app.stats.binary import standard_normal_sf
from app.backend.app.stats.survival import (
    MAX_SURVIVAL_TOTAL,
    _event_risk_sets,
    _validate_arm,
)

_STANDARD_NORMAL = NormalDist()

_MAX_ITERATIONS = 50
_STEP_TOLERANCE = 1e-12
# |β| beyond this is numerically indistinguishable from monotone likelihood (quasi-separation):
# HR = e^±30 ≈ 10^±13 carries no usable inference and the Wald SE is meaningless.
_BETA_DIVERGENCE_BOUND = 30.0


def cox_ph_treatment_effect(
    durations_control: list[float],
    events_control: list[bool],
    durations_treatment: list[float],
    events_treatment: list[bool],
    alpha: float = 0.05,
) -> dict[str, float | int | bool] | None:
    """Cox proportional-hazards fit of the treatment indicator: hazard ratio + Wald inference.

    Arms mirror :func:`stats.survival.log_rank_test` (control first). Returns the log hazard ratio
    ``β̂`` (treatment vs control), its standard error, the hazard ratio with its Wald confidence
    interval, the Wald chi-square (``z²``, 1 df) and two-sided p-value, plus per-arm ``n`` / event
    counts. Returns ``None`` when the fit is undefined: no events at all, events in only one arm's
    risk experience (monotone likelihood — the MLE diverges), or a vanishing information.
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    _validate_arm(durations_control, events_control)
    _validate_arm(durations_treatment, events_treatment)
    total = len(durations_control) + len(durations_treatment)
    if total > MAX_SURVIVAL_TOTAL:
        raise ValueError(f"survival total observations exceed the {MAX_SURVIVAL_TOTAL} cap")

    # Efron's terms for a binary treatment indicator depend only on per-arm counts.
    arms = [
        (durations_control, events_control),
        (durations_treatment, events_treatment),
    ]
    risk_sets = list(_event_risk_sets(arms))
    if not risk_sets:
        return None

    beta = 0.0
    information = 0.0
    for _ in range(_MAX_ITERATIONS):
        score = 0.0
        information = 0.0
        # Center the binary covariate at 1/2. Swapping arms then swaps the weights
        # exactly, reversing the score while preserving the information at every step.
        control_factor = math.exp(-beta / 2)
        treated_factor = math.exp(beta / 2)
        for _, (control_risk, treated_risk), (control_deaths, treated_deaths) in risk_sets:
            d = control_deaths + treated_deaths
            for tie_index in range(d):
                # Scale both Efron risk weights by d so tied removals use integer counts.
                control_weight = (d * control_risk - tie_index * control_deaths) * control_factor
                treated_weight = (d * treated_risk - tie_index * treated_deaths) * treated_factor
                total_weight = control_weight + treated_weight
                # Combine observed and expected shares within each term. Subtracting
                # thousands of near-unit probabilities from one event count loses precision.
                score += (treated_deaths * control_weight - control_deaths * treated_weight) / (d * total_weight)
                information += (control_weight / total_weight) * (treated_weight / total_weight)
        if information <= 0:
            return None
        step = score / information
        if beta == 0 and 0 < abs(step) < _STEP_TOLERANCE:
            # At beta=0 the Efron score is a sum of rational risk shares.
            # Resolve first-step cancellation before accepting a near-null fit.
            exact_score = Fraction()
            for _, (control_risk, treated_risk), (control_deaths, treated_deaths) in risk_sets:
                deaths = control_deaths + treated_deaths
                numerator = treated_deaths * control_risk - control_deaths * treated_risk
                for removed in range(deaths):
                    exact_score += Fraction(numerator, deaths * (control_risk + treated_risk - removed))
            step = float(exact_score) / information
        if not math.isfinite(step):
            return None
        beta += max(-1.0, min(1.0, step))
        if abs(beta) > _BETA_DIVERGENCE_BOUND:
            # Monotone likelihood (e.g. every event in one arm): the MLE diverges.
            return None
        if abs(step) < _STEP_TOLERANCE:
            break
    else:
        return None

    standard_error = 1.0 / math.sqrt(information)
    z_statistic = beta / standard_error
    p_value = 2.0 * standard_normal_sf(abs(z_statistic))
    p_value = min(1.0, max(0.0, p_value))
    z_critical = -_STANDARD_NORMAL.inv_cdf(alpha / 2.0)
    margin = z_critical * standard_error
    log_lower, log_upper = beta - margin, beta + margin
    if abs(abs(z_statistic) - z_critical) <= 8 * math.ulp(z_critical):
        # Subtracting nearly equal z-scores can put the near-null limit on the wrong
        # side of one. The two-sided tail has derivative -2φ(z) at |z|, so recover
        # the tiny difference from p - alpha; the quadratic term is below precision here.
        delta = (p_value - alpha) / (2 * _STANDARD_NORMAL.pdf(z_statistic)) * standard_error
        if beta < 0:
            log_upper = delta
        else:
            log_lower = -delta
    return {
        "log_hazard_ratio": beta,
        "standard_error": standard_error,
        "hazard_ratio": math.exp(beta),
        "hr_ci_lower": math.exp(log_lower),
        "hr_ci_upper": math.exp(log_upper),
        "z_statistic": z_statistic,
        "wald_chi_square": z_statistic * z_statistic,
        "df": 1,
        "p_value": p_value,
        "is_significant": p_value < alpha,
        "alpha": alpha,
        "n_control": len(durations_control),
        "n_treatment": len(durations_treatment),
        "events_control": sum(1 for e in events_control if e),
        "events_treatment": sum(1 for e in events_treatment if e),
    }
