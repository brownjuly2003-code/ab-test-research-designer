"""
Group sequential design utilities using O'Brien-Fleming style boundaries.

The implementation keeps the stats layer dependency-free and numerically inverts
the Lan-DeMets alpha-spending function for equally spaced looks.
"""

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.backend.app.stats.binary import normal_ppf

MAX_SEQUENTIAL_LOOKS = 20
_GAUSS_LEGENDRE_ORDER = 64
_ROOT_ITERATIONS = 40
_MIN_RESOLVABLE_ALPHA = 1e-12
_DRIFT_RELATIVE_TOLERANCE = 1e-10
# Numerically validated sizing domain. Inside it the factor agrees with the
# independent SciPy transition integral in scripts/run_statistical_oracle.py
# within 1.3e-8 at every point checked on 2026-11-20 (K 2...20, alpha'
# 1e-4...0.999, power up to .999999).
# Outside it the 64-node quadrature is not accurate enough: K=20 gives
# 2.6e-4 at alpha'=1e-6/power=.999999, 3.2e-4 at power=1-1e-12, and factors
# below 1 at alpha'=1e-10 or power=1-1e-16. Reject rather than mis-size.
_MIN_SIZING_ALPHA = 1e-4
_MAX_SIZING_POWER = 0.999999
# Below this fixed drift the power solver works on the gain over null power
# (alpha/2): the plain power equation divides the design's numerical null-spend
# error (~1e-15) by that gain, which costs ~9e-12/drift in R (8.6e-7 at 1e-5).
# The gain form's 3-node increments lose accuracy as drift grows (5e-6 at 1).
# Measured against an independent SciPy gain-form reference (alpha' 1e-4..0.1,
# K 2/5/20): at most 1.7e-10 in R on either side of 0.05.
_GAIN_FORM_MAX_DRIFT = 0.05
# Near power == alpha/2 the rounded quantile sum z_(1-alpha/2) + z_power loses
# its sign; below this drift a series in the exact gap power - alpha/2 is used.
_QUANTILE_SUM_MIN_DRIFT = 1e-6


@dataclass(frozen=True)
class _DesignLook:
    z: float
    time: float
    cumulative_spent: float
    incremental_spent: float
    nodes: tuple[float, ...]
    mass: tuple[float, ...]


def _gauss_legendre_rule(order: int) -> tuple[tuple[float, ...], tuple[float, ...]]:
    nodes = [0.0] * order
    weights = [0.0] * order
    for index in range((order + 1) // 2):
        root = math.cos(math.pi * (index + 0.75) / (order + 0.5))
        derivative = 0.0
        for _ in range(20):
            previous = 1.0
            current = root
            for degree in range(2, order + 1):
                previous, current = (
                    current,
                    ((2 * degree - 1) * root * current - (degree - 1) * previous) / degree,
                )
            derivative = order * (root * current - previous) / (root * root - 1)
            update = current / derivative
            root -= update
            if abs(update) < 1e-15:
                break

        weight = 2 / ((1 - root * root) * derivative * derivative)
        nodes[index] = -root
        nodes[order - index - 1] = root
        weights[index] = weight
        weights[order - index - 1] = weight
    return tuple(nodes), tuple(weights)


_QUADRATURE_NODES, _QUADRATURE_WEIGHTS = _gauss_legendre_rule(_GAUSS_LEGENDRE_ORDER)


def _normal_density(value: float, variance: float) -> float:
    return math.exp(-(value * value) / (2 * variance)) / math.sqrt(2 * math.pi * variance)


def _survival_state(
    boundary_z: float,
    information_fraction: float,
    information_increment: float,
    previous_nodes: tuple[float, ...] | None,
    previous_weighted_density: tuple[float, ...] | None,
    drift: float = 0.0,
) -> tuple[tuple[float, ...], tuple[float, ...], float]:
    brownian_boundary = boundary_z * math.sqrt(information_fraction)
    nodes = tuple(brownian_boundary * node for node in _QUADRATURE_NODES)
    mapped_weights = tuple(brownian_boundary * weight for weight in _QUADRATURE_WEIGHTS)

    if previous_nodes is None or previous_weighted_density is None:
        densities = tuple(
            _normal_density(node - drift * information_fraction, information_fraction)
            for node in nodes
        )
    else:
        inverse_twice_variance = 1 / (2 * information_increment)
        scale = 1 / math.sqrt(2 * math.pi * information_increment)
        shifted_nodes = tuple(node + drift * information_increment for node in previous_nodes)
        densities = tuple(
            scale * sum(
                weighted_density * math.exp(-((node - previous_node) ** 2) * inverse_twice_variance)
                for previous_node, weighted_density in zip(
                    shifted_nodes, previous_weighted_density, strict=True
                )
            )
            for node in nodes
        )

    weighted_density = tuple(
        weight * density for weight, density in zip(mapped_weights, densities, strict=True)
    )
    return nodes, weighted_density, sum(weighted_density)


def _invert_spending_boundary(
    *,
    information_fraction: float,
    information_increment: float,
    incremental_alpha: float,
    previous_boundary_z: float,
    previous_nodes: tuple[float, ...],
    previous_weighted_density: tuple[float, ...],
    drift: float = 0.0,
) -> tuple[float, tuple[float, ...], tuple[float, ...], float]:
    lower = 0.0
    upper = max(8.0, previous_boundary_z)
    scale = 1 / math.sqrt(2 * information_increment)
    shifted_nodes = tuple(node + drift * information_increment for node in previous_nodes)

    # Integrate the normal transition tails analytically. Recomputing a full
    # quadrature state at every root step costs O(order**2), needlessly; this
    # is O(order) and also avoids subtracting tiny spending from survival ~1.
    for _ in range(_ROOT_ITERATIONS):
        midpoint = (lower + upper) / 2
        bound = midpoint * math.sqrt(information_fraction)
        crossing = sum(
            mass * 0.5 * (
                math.erfc((bound - node) * scale) + math.erfc((bound + node) * scale)
            )
            for node, mass in zip(shifted_nodes, previous_weighted_density, strict=True)
        )
        if crossing > incremental_alpha:
            lower = midpoint
        else:
            upper = midpoint

    boundary_z = (lower + upper) / 2
    nodes, weighted_density, survival = _survival_state(
        boundary_z,
        information_fraction,
        information_increment,
        previous_nodes,
        previous_weighted_density,
        drift,
    )
    return boundary_z, nodes, weighted_density, survival


@lru_cache(maxsize=256)
def _obf_design(
    n_looks: int,
    alpha: float = 0.05,
) -> tuple[_DesignLook, ...]:
    if not 1 <= n_looks <= MAX_SEQUENTIAL_LOOKS:
        raise ValueError(f"n_looks must be between 1 and {MAX_SEQUENTIAL_LOOKS}, got {n_looks}")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")

    z_half_alpha = normal_ppf(1 - alpha / 2)
    information_increment = 1 / n_looks
    boundaries: list[_DesignLook] = []
    cumulative_alpha_spent = 0.0
    previous_boundary_z = math.inf
    previous_nodes: tuple[float, ...] | None = None
    previous_weighted_density: tuple[float, ...] | None = None

    for look in range(1, n_looks + 1):
        info_fraction = look / n_looks
        cumulative_spent = (
            alpha
            if look == n_looks
            else math.erfc(z_half_alpha / math.sqrt(2 * info_fraction))
        )
        incremental_alpha = max(0.0, cumulative_spent - cumulative_alpha_spent)
        cumulative_alpha_spent = cumulative_spent

        if previous_nodes is None or previous_weighted_density is None:
            z_boundary = z_half_alpha / math.sqrt(info_fraction)
            nodes, weighted_density, _ = _survival_state(
                z_boundary,
                info_fraction,
                information_increment,
                None,
                None,
            )
        elif incremental_alpha <= _MIN_RESOLVABLE_ALPHA:
            z_boundary = z_half_alpha / math.sqrt(info_fraction)
            nodes, weighted_density, _ = _survival_state(
                z_boundary,
                info_fraction,
                information_increment,
                previous_nodes,
                previous_weighted_density,
            )
        else:
            z_boundary, nodes, weighted_density, _ = _invert_spending_boundary(
                information_fraction=info_fraction,
                information_increment=information_increment,
                incremental_alpha=incremental_alpha,
                previous_boundary_z=previous_boundary_z,
                previous_nodes=previous_nodes,
                previous_weighted_density=previous_weighted_density,
            )

        boundaries.append(
            _DesignLook(z_boundary, info_fraction, cumulative_spent, incremental_alpha,
                        nodes, weighted_density)
        )
        previous_boundary_z = z_boundary
        previous_nodes = nodes
        previous_weighted_density = weighted_density

    return tuple(boundaries)


def obrien_fleming_boundaries(
    n_looks: int,
    alpha: float = 0.05,
) -> list[dict[str, Any]]:
    return [
        {
            "look": index,
            "info_fraction": round(look.time, 4),
            "cumulative_alpha_spent": round(min(alpha, look.cumulative_spent), 6),
            "incremental_alpha": round(look.incremental_spent, 6),
            "z_boundary": round(look.z, 4),
            "p_boundary": round(math.erfc(look.z / math.sqrt(2)), 6),
            "is_final": index == n_looks,
        }
        for index, look in enumerate(_obf_design(n_looks, alpha), 1)
    ]


def _normal_cdf_increment(start: float, width: float) -> float:
    """Stable Phi(start+width)-Phi(start) for the tiny drift branch.

    Integrate the normal density over the short interval with three Gaussian
    nodes. Unlike subtracting CDFs, this retains relative precision as width
    tends to zero (the integration error is O(width**7)).
    """
    midpoint = start + width / 2
    offset = width * math.sqrt(3 / 5) / 2
    return width / 18 * (
        5 * _normal_density(midpoint - offset, 1.0)
        + 8 * _normal_density(midpoint, 1.0)
        + 5 * _normal_density(midpoint + offset, 1.0)
    )


def _directional_power(
    design: tuple[_DesignLook, ...], drift: float, *, excess_over_null: bool = False,
) -> float:
    """First exit at the upper boundary, with either exit absorbing.

    Exponential tilting gives the drifted surviving Brownian density from the
    null density: f_theta(x,t) = f_0(x,t) exp(theta*x - theta**2*t/2).
    Reuse those densities so each root step takes O(K * quadrature order).
    """
    dt = 1 / len(design)
    scale = 1 / math.sqrt(2 * dt)
    nodes: tuple[float, ...] = (0.0,)
    mass: tuple[float, ...] = (1.0,)
    time = 0.0
    probability = 0.0
    for look in design:
        bound = look.z * math.sqrt(look.time)
        if excess_over_null:
            # Subtract each null contribution algebraically, before summing;
            # numerical error in the null spend must not overwhelm tiny power
            # gains above alpha/2. Both stopping boundaries still absorb paths.
            probability += math.fsum(
                weight * (
                    math.expm1(drift * node - drift * drift * time / 2)
                    * 0.5 * math.erfc((bound - node) * scale)
                    + math.exp(drift * node - drift * drift * time / 2)
                    * _normal_cdf_increment((node - bound) / math.sqrt(dt), drift * math.sqrt(dt))
                )
                for node, weight in zip(nodes, mass, strict=True)
            )
        else:
            probability += sum(
                weight * math.exp(drift * node - drift * drift * time / 2)
                * 0.5 * math.erfc((bound - node - drift * dt) * scale)
                for node, weight in zip(nodes, mass, strict=True)
            )
        nodes, mass, time = look.nodes, look.mass, look.time
    return probability


def _drift_from_power_gap(gap: float, critical: float) -> float:
    """Phi^-1(alpha/2 + gap) - Phi^-1(alpha/2) for a tiny positive gap.

    Taylor series of the quantile function at -critical (derivatives 1/phi,
    z/phi**2, (1+2z**2)/phi**3). The gap is exact here: power and alpha/2 are
    within a factor of two, so their difference is exact (Sterbenz).
    """
    step = gap / _normal_density(critical, 1.0)
    return step * (1 - critical / 2 * step + (1 + 2 * critical * critical) / 6 * step * step)


@lru_cache(maxsize=512)
def sequential_sample_size_inflation(
    n_looks: int,
    alpha: float = 0.05,
    power: float = 0.8,
) -> float:
    """Numerical maximum-N inflation for equal-time, two-sided Lan-DeMets OBF.

    Uses unrounded boundaries and directional first-exit power (gsDesign
    test.type=2): lower exits are absorbing and do not count as power. Solve
    for drift theta and return (theta / (z_(1-alpha/2) + z_power))**2.
    ``alpha`` must be the per-comparison alpha used for the fixed-horizon size.
    The canonical normal model is exact for continuous normal sizing; for
    binary sizing with distinct null/alternative variances (and other metrics)
    this is the standard n.fix scaling, not a new fixed-horizon power formula.

    The existing 64-point Gauss-Legendre rule integrates surviving densities;
    deterministic bisection stops at relative drift bracket width <= 1e-10
    (at most 80 steps). Cache keys are (n_looks, alpha, power). K=1 returns 1.
    Power <= .5 is supported when power > alpha/2, checked on the inputs
    directly (the rounded quantile sum misjudges the sign near equality);
    otherwise the ratio is undefined and ValueError follows the API's
    validation-error path. Below fixed drift 0.05, solve for the gain over
    null power using expm1 and short normal-density integrals; this avoids
    cancellation against alpha/2 (see ``_GAIN_FORM_MAX_DRIFT``).
    Per-comparison alpha below 1e-4 or power above .999999 raises ValueError:
    the quadrature is not validated there (see ``_MIN_SIZING_ALPHA``).
    """
    if not 1 <= n_looks <= MAX_SEQUENTIAL_LOOKS:
        raise ValueError(f"n_looks must be between 1 and {MAX_SEQUENTIAL_LOOKS}, got {n_looks}")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not 0 < power < 1:
        raise ValueError("power must be between 0 and 1")
    if alpha < _MIN_SIZING_ALPHA:
        raise ValueError(
            f"sequential sizing needs per-comparison alpha >= {_MIN_SIZING_ALPHA:g}, got {alpha:g}"
        )
    if power > _MAX_SIZING_POWER:
        raise ValueError(
            f"sequential sizing supports power up to {_MAX_SIZING_POWER}, got {power!r}"
        )
    if not power > alpha / 2:
        raise ValueError("power must give a positive fixed-design drift (power > alpha / 2)")
    fixed_critical = normal_ppf(1 - alpha / 2)
    fixed_drift = fixed_critical + normal_ppf(power)
    if fixed_drift < _QUANTILE_SUM_MIN_DRIFT:
        fixed_drift = _drift_from_power_gap(power - alpha / 2, fixed_critical)
    if n_looks == 1:
        return 1.0

    design = _obf_design(n_looks, alpha)
    tiny_drift = fixed_drift < _GAIN_FORM_MAX_DRIFT
    target = _normal_cdf_increment(-fixed_critical, fixed_drift) if tiny_drift else power
    lower, upper = 0.0, 2 * fixed_drift
    while _directional_power(design, upper, excess_over_null=tiny_drift) < target:
        upper *= 2
    for _ in range(80):
        midpoint = (lower + upper) / 2
        if _directional_power(design, midpoint, excess_over_null=tiny_drift) < target:
            lower = midpoint
        else:
            upper = midpoint
        if upper - lower <= _DRIFT_RELATIVE_TOLERANCE * midpoint:
            return (((lower + upper) / 2) / fixed_drift) ** 2
    raise ValueError("sequential power solver did not converge")
