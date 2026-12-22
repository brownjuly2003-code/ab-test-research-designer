from __future__ import annotations

import math
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from typing import Any, cast

import numpy as np

PERCENTILE_LEVELS = (5, 25, 50, 75, 95)
THRESHOLD_LEVELS = tuple(round(value / 100, 2) for value in range(1, 11))
EPSILON = 1e-12
BANDIT_CURVE_POINTS = 40
_BETA_POSTERIOR_EXACT_MAX_SHAPE = 5000
_NORMAL_DENSITY_AT_ZERO = Decimal("0.39894228040143267793994605993438186847585863116493465766592583")


def _as_probability(value: Any, field_name: str) -> float:
    probability = float(value)
    if probability < 0 or probability > 1:
        raise ValueError(f"{field_name} must be between 0 and 1")
    return probability


def _as_positive_int(value: Any, field_name: str) -> int:
    integer = int(value)
    if integer <= 0:
        raise ValueError(f"{field_name} must be positive")
    return integer


def _rate_to_count(rate: float, sample_size: int) -> int:
    if sample_size >= 2**53:
        # Above the exact integer range, even 1.0 * sample_size can lose a user.
        return round(Fraction(rate) * sample_size)
    count = int(round(rate * sample_size))
    return max(0, min(count, sample_size))


def _beta_order_probability(
    alpha_x: int,
    beta_x: int,
    alpha_y: int,
    beta_y: int,
    *,
    complement: bool,
) -> float:
    """P(X > Y) or its opposite for independent integer-shape beta variables.

    X is the alpha_x-th order statistic of size_x independent uniform draws.
    In the pooled ordering X > Y iff fewer than alpha_x of the first
    alpha_x + alpha_y - 1 draws belong to X. That count is hypergeometric.
    """
    size_x = alpha_x + beta_x - 1
    size_y = alpha_y + beta_y - 1
    total = size_x + size_y
    draws = alpha_x + alpha_y - 1

    # For sparse outcomes the lower tail has at most 32 terms (alpha_x <= alpha_y).
    # Divide once so an exact cutoff such as 1/100 survives normalization.
    if draws <= 64:
        outcomes = math.comb(total, draws)
        lower_count = sum(
            math.comb(size_x, k) * math.comb(size_y, draws - k)
            for k in range(alpha_x)
        )
        return (outcomes - lower_count if complement else lower_count) / outcomes

    # The caller orients the comparison so alpha_x <= 5000. If the mean is
    # at least 2*alpha_x and 6000, the lower-tail Chernoff bound exp(-mean/8)
    # is below half the smallest float. This also bounds work on huge cohorts.
    if draws * size_x >= max(2 * alpha_x, 6000) * total:
        return float(complement)

    # Fixed-point weights avoid rounding each ratio and then rounding both
    # tails again. Starting at the mode makes each ratio <= 1. Keep the full
    # binary64 range (down to 2^-1074) plus guard bits for the integer divisions.
    mode = (draws + 1) * (size_x + 1) // (total + 2)
    unit = 1 << 1152
    total_weight = weight = unit
    lower = unit if mode < alpha_x else 0
    for k in range(mode, max(0, draws - size_y), -1):
        weight = weight * k * (size_y - draws + k) // ((size_x - k + 1) * (draws - k + 1))
        if not weight:
            break
        total_weight += weight
        if k - 1 < alpha_x:
            lower += weight
    weight = unit
    for k in range(mode, min(draws, size_x)):
        weight = weight * (size_x - k) * (draws - k) // ((k + 1) * (size_y - draws + k + 1))
        if not weight:
            break
        total_weight += weight
        if k + 1 < alpha_x:
            lower += weight
    return (total_weight - lower if complement else lower) / total_weight


def _scaled_normal_tail(z: Decimal) -> Decimal:
    """exp(z²/2) P(Z > z) for standard normal Z and nonnegative z."""
    if z >= 8:
        # Laplace's continued fraction for density / survival probability.
        # Avoid cancellation and exponentials altogether in the far tail.
        hazard = z
        for k in range(128, 0, -1):
            hazard = z + k / hazard
        return _NORMAL_DENSITY_AT_ZERO / hazard

    # (Phi(z) - 1/2) / phi(z) = z + z^3 / 3 + z^5 / (3*5) + ...
    series = term = z
    square = z * z
    divisor = 3
    while True:
        term *= square / divisor
        updated = series + term
        if updated == series:
            return (square / 2).exp() / 2 - _NORMAL_DENSITY_AT_ZERO * series
        series = updated
        divisor += 2


def _tilted_logit_tail(shift: Decimal, midpoints: tuple[Decimal, ...]) -> Decimal:
    """E[exp(-shift * L) 1{L > 0}] under the tilted logit difference L."""
    # Each signed shape contributes (+/-1)^r * polygamma(r-1, shape)
    # to cumulant r. The leading log terms of the four means cancel.
    mean = variance = Decimal(0)
    for midpoint in midpoints:
        inverse = 1 / abs(midpoint)
        square = inverse * inverse
        bias = square / 24 - 7 * square**2 / 960 + 31 * square**3 / 8064
        mean += bias if midpoint > 0 else -bias
        variance += inverse * (1 - square / 12 + 7 * square**2 / 240)

    sigma = variance.sqrt()
    z = shift * sigma
    # Derivative of the cumulant generating series for L / sigma,
    # excluding the standard normal term. Index by cumulant order.
    derivative = [Decimal(0)] * 23
    derivative[1] = mean / sigma
    for midpoint in midpoints:
        base = -1 / (midpoint * sigma)
        power = abs(midpoint) * base * base
        square = 1 / (midpoint * midpoint)
        fourth = square * square
        for r in range(3, len(derivative)):
            power *= base
            factor = 1 - (r - 1) * r * square / 24 + 7 * (r - 1) * r * (r + 1) * (r + 2) * fourth / 5760
            derivative[r] += power * factor / (r - 1)

    # Integrate the Gram-Charlier series on the positive half-line. With
    # I_r = integral exp(-z*x) phi(x) H_r(x) dx, integration by parts gives
    # I_r = phi(0) H_(r-1)(0) - z I_(r-1). Tilting keeps the integral near
    # the mean, even when the original probability is subnormal.
    integral = tail = _scaled_normal_tail(z)
    previous, hermite = Decimal(0), Decimal(1)
    coefficients = [Decimal(1)]
    for r in range(1, 46):
        terms = (derivative[k] * coefficients[r - k] for k in range(1, min(r + 1, len(derivative))))
        coefficient = sum(terms, Decimal(0)) / r
        coefficients.append(coefficient)
        integral = _NORMAL_DENSITY_AT_ZERO * hermite - z * integral
        tail += coefficient * integral
        previous, hermite = hermite, -(r - 1) * previous
    return tail


def _log_gamma_remainder(inverse: Decimal) -> Decimal:
    # Stirling correction to log Gamma(m + 1/2), with inverse = 1/m.
    return -inverse / 24 + 7 * inverse**3 / 2880 - 31 * inverse**5 / 40320


def _large_shape_beta_greater(
    alpha_x: int,
    beta_x: int,
    alpha_y: int,
    beta_y: int,
) -> float:
    # L = logit(X) - logit(Y). Tilting by exp(s L) adds s to the
    # shapes of X's successes and Y's failures and subtracts it from
    # the other two. Choose s to equalize the two tilted midpoint odds.
    # Use doubled integers so a difference of one count survives.
    a, b, c, d = 2 * alpha_x - 1, 2 * beta_x - 1, 2 * alpha_y - 1, 2 * beta_y - 1
    gap = b * c - a * d
    complement = gap < 0
    total = a + b + c + d
    # The log moment is a sum of nonpositive m*(log(1+t) - t) terms
    # plus a Stirling correction < 0.001. For |t| >= 0.7 and m > 5000
    # even one term puts the Chernoff bound below the binary64 range.
    if 10 * abs(gap) >= 7 * min(a, b, c, d) * total:
        return float(complement)

    with localcontext(Context(prec=60)):
        shift = Decimal(abs(gap)) / (2 * total)
        signed = (-a, b, c, -d) if complement else (a, -b, -c, d)
        midpoints = tuple(Decimal(value) / 2 for value in signed)
        # Compute log E[exp(s L)] as four log-gamma differences. The
        # linear shifts and the log odds of the tilted shapes cancel.
        log_moment = Decimal(0)
        for midpoint in midpoints:
            t = shift / midpoint
            if abs(t) < Decimal("1e-15"):
                residual = t * t * (t / 3 - Decimal("0.5"))
            else:
                residual = (1 + t).ln() - t
            log_moment += abs(midpoint) * residual
            log_moment += _log_gamma_remainder(1 / abs(midpoint + shift)) - _log_gamma_remainder(1 / abs(midpoint))
        if log_moment < -746:
            return float(complement)
        tilted = tuple(midpoint + shift for midpoint in midpoints)
        probability = log_moment.exp() * _tilted_logit_tail(shift, tilted)
        return float(1 - probability if complement else probability)


def beta_probability_treatment_beats_control(
    *,
    control_users: int,
    control_conversions: int,
    treatment_users: int,
    treatment_conversions: int,
) -> float:
    """Return P(treatment rate > control rate) under independent Beta(1, 1) priors."""
    control_sample_size = _as_positive_int(control_users, "control_users")
    treatment_sample_size = _as_positive_int(treatment_users, "treatment_users")
    control_successes = int(control_conversions)
    treatment_successes = int(treatment_conversions)
    if not 0 <= control_successes <= control_sample_size:
        raise ValueError("control_conversions must be between 0 and control_users")
    if not 0 <= treatment_successes <= treatment_sample_size:
        raise ValueError("treatment_conversions must be between 0 and treatment_users")

    control_alpha = control_successes + 1
    control_beta = control_sample_size - control_successes + 1
    treatment_alpha = treatment_successes + 1
    treatment_beta = treatment_sample_size - treatment_successes + 1
    if control_alpha == treatment_alpha and control_beta == treatment_beta:
        return 0.5
    smallest_shape, complement, parameters = min(
        (
            (
                treatment_alpha,
                False,
                (treatment_alpha, treatment_beta, control_alpha, control_beta),
            ),
            (
                control_alpha,
                True,
                (control_alpha, control_beta, treatment_alpha, treatment_beta),
            ),
            (
                control_beta,
                False,
                (control_beta, control_alpha, treatment_beta, treatment_alpha),
            ),
            (
                treatment_beta,
                True,
                (treatment_beta, treatment_alpha, control_beta, control_alpha),
            ),
        ),
        key=lambda candidate: candidate[0],
    )
    if smallest_shape > _BETA_POSTERIOR_EXACT_MAX_SHAPE:
        return _large_shape_beta_greater(
            treatment_alpha,
            treatment_beta,
            control_alpha,
            control_beta,
        )
    return _beta_order_probability(*parameters, complement=complement)


def _summarize_simulated_uplifts(uplifts: np.ndarray, *, num_simulations: int) -> dict[str, Any]:
    with np.errstate(over="ignore", invalid="ignore"):
        percentile_values = np.percentile(uplifts, PERCENTILE_LEVELS)
    # Interpolation between opposite float limits can overflow even when the quantile is finite.
    overflowed = ~np.isfinite(percentile_values)
    if np.any(overflowed):
        levels = np.asarray(PERCENTILE_LEVELS)[overflowed]
        percentile_values[overflowed] = 2 * np.percentile(uplifts * 0.5, levels)
    return {
        "num_simulations": num_simulations,
        "percentiles": {
            str(level): float(value)
            for level, value in zip(PERCENTILE_LEVELS, percentile_values, strict=True)
        },
        "probability_uplift_positive": float(np.mean(uplifts > 0)),
        "probability_uplift_above_threshold": {
            f"{threshold:.2f}": float(np.mean(uplifts > threshold))
            for threshold in THRESHOLD_LEVELS
        },
        "simulated_uplifts": uplifts.astype(float).tolist(),
    }


def simulate_uplift_distribution(
    baseline_conversion: float,
    observed_conversion_a: float,
    sample_size_a: int,
    observed_conversion_b: float,
    sample_size_b: int,
    num_simulations: int = 10000,
    seed: int | None = 42,
) -> dict[str, Any]:
    baseline_rate = _as_probability(baseline_conversion, "baseline_conversion")
    control_rate = _as_probability(observed_conversion_a, "observed_conversion_a")
    treatment_rate = _as_probability(observed_conversion_b, "observed_conversion_b")
    control_sample_size = _as_positive_int(sample_size_a, "sample_size_a")
    treatment_sample_size = _as_positive_int(sample_size_b, "sample_size_b")
    return _simulate_binary_counts(
        control_conversions=_rate_to_count(control_rate, control_sample_size), control_users=control_sample_size,
        treatment_conversions=_rate_to_count(treatment_rate, treatment_sample_size), treatment_users=treatment_sample_size,
        fixed_baseline=None if baseline_rate == control_rate else baseline_rate,
        num_simulations=num_simulations, seed=seed,
    )


def _simulate_binary_counts(
    *, control_conversions: int, control_users: int, treatment_conversions: int, treatment_users: int,
    fixed_baseline: float | None, num_simulations: int, seed: int | None,
) -> dict[str, Any]:
    simulations = _as_positive_int(num_simulations, "num_simulations")
    rng = np.random.default_rng(seed)
    high_reference = 2 * control_conversions > control_users if fixed_baseline is None else fixed_baseline > 0.5
    # Near one, two distinct beta draws can round to the same success rate.
    # Their failure rates have the beta law with the two shapes exchanged.
    sample_failures = high_reference and 2 * treatment_conversions > treatment_users
    control_events = control_users - control_conversions if sample_failures else control_conversions
    treatment_events = treatment_users - treatment_conversions if sample_failures else treatment_conversions
    control_draws = rng.beta(
        control_events + 1,
        control_users - control_events + 1,
        size=simulations,
    )
    treatment_draws = rng.beta(
        treatment_events + 1,
        treatment_users - treatment_events + 1,
        size=simulations,
    )

    if sample_failures:
        reference_failures = control_draws if fixed_baseline is None else 1.0 - fixed_baseline
        baseline = np.where(reference_failures == 1.0, EPSILON, 1.0 - reference_failures)
        difference = reference_failures - treatment_draws
    else:
        reference_rate = control_draws if fixed_baseline is None else fixed_baseline
        baseline = np.where(reference_rate == 0, EPSILON, reference_rate)
        difference = treatment_draws - baseline

    with np.errstate(over="ignore"):
        uplift_draws = np.minimum(difference / baseline, np.finfo(float).max)
    return _summarize_simulated_uplifts(uplift_draws, num_simulations=simulations)


def simulate_continuous_uplift_distribution(
    *,
    control_mean: float,
    control_std: float,
    control_n: int,
    treatment_mean: float,
    treatment_std: float,
    treatment_n: int,
    num_simulations: int,
    seed: int | None,
) -> dict[str, Any]:
    control_mean_value = float(control_mean)
    treatment_mean_value = float(treatment_mean)
    control_std_value = float(control_std)
    treatment_std_value = float(treatment_std)
    control_sample_size = _as_positive_int(control_n, "control_n")
    treatment_sample_size = _as_positive_int(treatment_n, "treatment_n")
    simulations = _as_positive_int(num_simulations, "num_simulations")

    if control_std_value <= 0 or treatment_std_value <= 0:
        raise ValueError("continuous standard deviation must be positive")

    # Relative uplift has no units. A common power of two keeps the draws in range
    # without rounding the input significands when changing units.
    magnitude = max(abs(control_mean_value), abs(treatment_mean_value), control_std_value, treatment_std_value)
    unit = math.ldexp(1.0, math.frexp(magnitude)[1] - 1)
    control_loc = control_mean_value / unit
    control_se = (control_std_value / unit) / math.sqrt(control_sample_size)
    rng = np.random.default_rng(seed)
    control_draws = rng.normal(
        loc=control_loc,
        scale=control_se,
        size=simulations,
    )
    treatment_draws = rng.normal(
        loc=treatment_mean_value / unit,
        scale=(treatment_std_value / unit) / math.sqrt(treatment_sample_size),
        size=simulations,
    )
    # Only an exactly zero draw needs a stand-in for its undefined relative change.
    zero_baseline = EPSILON * max(abs(control_loc), control_se)
    baseline_draws = np.where(control_draws == 0, zero_baseline, np.abs(control_draws))
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        uplift_draws = np.nan_to_num((treatment_draws - control_draws) / baseline_draws)
    return _summarize_simulated_uplifts(uplift_draws, num_simulations=simulations)


def _extract_metric_type(project: dict[str, Any]) -> str | None:
    metric_type = project.get("metric_type")
    if isinstance(metric_type, str) and metric_type:
        return metric_type

    payload = project.get("payload")
    if isinstance(payload, dict):
        metrics = payload.get("metrics")
        if isinstance(metrics, dict):
            resolved = metrics.get("metric_type")
            if isinstance(resolved, str) and resolved:
                return resolved

    observed_results = project.get("observed_results")
    if isinstance(observed_results, dict):
        resolved = observed_results.get("metric_type")
        if isinstance(resolved, str) and resolved:
            return resolved

    return None


def _extract_saved_observed_request(project: dict[str, Any]) -> dict[str, Any] | None:
    request = project.get("observed_results_request")
    if isinstance(request, dict):
        return request

    payload = project.get("payload")
    if not isinstance(payload, dict):
        return None

    additional_context = payload.get("additional_context")
    if not isinstance(additional_context, dict):
        return None

    observed_results = additional_context.get("observed_results")
    if not isinstance(observed_results, dict):
        return None

    request = observed_results.get("request")
    return request if isinstance(request, dict) else None


def simulate_comparison(
    projects: list[dict[str, Any]],
    num_simulations: int = 10000,
    seed: int | None = 42,
) -> dict[str, dict[str, Any]]:
    simulation_results: dict[str, dict[str, Any]] = {}

    for index, project in enumerate(projects):
        project_id = project.get("id")
        if not isinstance(project_id, str) or not project_id:
            continue

        metric_type = _extract_metric_type(project)
        project_seed = None if seed is None else seed + index

        if metric_type == "binary":
            request = _extract_saved_observed_request(project)
            if isinstance(request, dict):
                binary_request = request.get("binary")
                if not isinstance(binary_request, dict):
                    continue
                control_users = _as_positive_int(binary_request.get("control_users"), "control_users")
                treatment_users = _as_positive_int(binary_request.get("treatment_users"), "treatment_users")
                control_conversions = max(0, min(int(binary_request.get("control_conversions", 0)), control_users))
                treatment_conversions = max(0, min(int(binary_request.get("treatment_conversions", 0)), treatment_users))
            else:
                observed_results = project.get("observed_results")
                sample_sizes = project.get("observed_sample_sizes")
                if not isinstance(observed_results, dict) or not isinstance(sample_sizes, dict):
                    continue
                control_rate = _as_probability(observed_results.get("control_rate"), "control_rate")
                treatment_rate = _as_probability(observed_results.get("treatment_rate"), "treatment_rate")
                control_users = _as_positive_int(sample_sizes.get("control"), "control")
                treatment_users = _as_positive_int(sample_sizes.get("treatment"), "treatment")
                control_conversions = _rate_to_count(control_rate, control_users)
                treatment_conversions = _rate_to_count(treatment_rate, treatment_users)

            simulation_results[project_id] = _simulate_binary_counts(
                control_conversions=control_conversions,
                control_users=control_users,
                treatment_conversions=treatment_conversions,
                treatment_users=treatment_users,
                fixed_baseline=None,
                num_simulations=num_simulations,
                seed=project_seed,
            )
            continue

        if metric_type == "continuous":
            request = _extract_saved_observed_request(project)
            if not isinstance(request, dict):
                continue
            continuous_request = request.get("continuous")
            if not isinstance(continuous_request, dict):
                continue

            simulation_results[project_id] = simulate_continuous_uplift_distribution(
                control_mean=float(cast(Any, continuous_request.get("control_mean"))),
                control_std=float(cast(Any, continuous_request.get("control_std"))),
                control_n=_as_positive_int(continuous_request.get("control_n"), "control_n"),
                treatment_mean=float(cast(Any, continuous_request.get("treatment_mean"))),
                treatment_std=float(cast(Any, continuous_request.get("treatment_std"))),
                treatment_n=_as_positive_int(continuous_request.get("treatment_n"), "treatment_n"),
                num_simulations=num_simulations,
                seed=project_seed,
            )

    return simulation_results


def _bandit_checkpoints(steps: int) -> list[int]:
    """Evenly spaced, strictly increasing step indices for the regret curve.

    Always includes the final step so the curve reaches the full horizon. For
    short horizons every step is returned.
    """
    if steps <= BANDIT_CURVE_POINTS:
        return list(range(1, steps + 1))
    raw = np.linspace(1, steps, BANDIT_CURVE_POINTS)
    points = sorted({int(round(value)) for value in raw})
    if points[-1] != steps:
        points.append(steps)
    return points


def simulate_thompson_sampling(
    arm_rates: list[float],
    horizon: int,
    num_simulations: int = 400,
    seed: int | None = 42,
) -> dict[str, Any]:
    """Planning simulation: how a Beta-Bernoulli Thompson-sampling bandit would
    allocate traffic across variants over ``horizon`` pulls, vs a uniform split.

    The final recommendation is the most-pulled arm, with uniform tie-breaking.
    Its success probability includes every arm with the highest supplied rate.
    """
    rates = [_as_probability(rate, "arm_rate") for rate in arm_rates]
    if len(rates) < 2:
        raise ValueError("at least two arms are required")
    steps = _as_positive_int(horizon, "horizon")
    simulations = _as_positive_int(num_simulations, "num_simulations")

    rates_array = np.asarray(rates, dtype=float)
    num_arms = int(rates_array.size)
    optimal_rate = float(rates_array.max())
    best_arm_index = int(rates_array.argmax())
    # Instantaneous regret incurred whenever a given arm is pulled (>= 0).
    arm_regret = optimal_rate - rates_array
    uniform_step_regret = float(arm_regret.mean())

    rng = np.random.default_rng(seed)
    alpha = np.ones((simulations, num_arms))
    beta = np.ones((simulations, num_arms))
    pull_counts = np.zeros((simulations, num_arms))
    cumulative_regret = np.zeros(simulations)
    sim_indices = np.arange(simulations)

    checkpoints = _bandit_checkpoints(steps)
    checkpoint_set = set(checkpoints)
    bandit_regret_at_checkpoint: dict[int, float] = {}

    for step in range(1, steps + 1):
        samples = rng.beta(alpha, beta)
        chosen = samples.argmax(axis=1)
        chosen_rates = rates_array[chosen]
        rewards = (rng.random(simulations) < chosen_rates).astype(float)
        alpha[sim_indices, chosen] += rewards
        beta[sim_indices, chosen] += 1.0 - rewards
        pull_counts[sim_indices, chosen] += 1.0
        cumulative_regret += arm_regret[chosen]
        if step in checkpoint_set:
            bandit_regret_at_checkpoint[step] = float(cumulative_regret.mean())

    mean_allocation = (pull_counts / steps).mean(axis=0)
    traffic_leaders = pull_counts == pull_counts.max(axis=1, keepdims=True)
    optimal_leaders = traffic_leaders[:, rates_array == optimal_rate].sum(axis=1)
    probability_best_arm = float(np.mean(optimal_leaders / traffic_leaders.sum(axis=1)))

    regret_curve = [
        {
            "step": step,
            "bandit_cumulative_regret": bandit_regret_at_checkpoint[step],
            "uniform_cumulative_regret": uniform_step_regret * step,
        }
        for step in checkpoints
    ]

    return {
        "arm_allocation": mean_allocation.astype(float).tolist(),
        "best_arm_index": best_arm_index,
        "best_arm_allocation": float(mean_allocation[best_arm_index]),
        "probability_best_arm": probability_best_arm,
        "final_bandit_regret": float(cumulative_regret.mean()),
        "final_uniform_regret": float(uniform_step_regret * steps),
        "regret_curve": regret_curve,
        "num_simulations": simulations,
        "horizon": steps,
    }
