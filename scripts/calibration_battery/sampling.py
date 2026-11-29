"""Per-replicate PCG64 streams; tiers and batching never enter seed derivation."""

import hashlib
import json
import math
from dataclasses import dataclass

import numpy as np

from .design import CONFIG_VERSION, ROOT_SEED


def replicate_seed(
    scenario_id, index, root_seed=ROOT_SEED, *, config_version=CONFIG_VERSION
):
    if type(index) is not int or index < 0:
        raise ValueError("replicate index must be nonnegative")
    encoded = json.dumps(
        [config_version, root_seed, scenario_id, index],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("ascii")
    return int.from_bytes(hashlib.sha256(encoded).digest(), "big")


def population(distribution):
    if distribution.startswith("bernoulli"):
        p = 0.01 if distribution == "bernoulli_01" else 0.1
        return p, math.sqrt(p * (1 - p))
    if distribution == "normal":
        return 0.0, 1.0
    if distribution == "lognormal":
        return math.exp(0.5), math.sqrt((math.e - 1) * math.e)
    if distribution == "pareto":
        return 1.5, math.sqrt(0.75)
    if distribution == "ratio":
        return 0.1, math.sqrt(0.1 * 0.9 / 5)
    raise ValueError("unknown distribution")


@dataclass(frozen=True)
class Replicate:
    control_y: np.ndarray
    treatment_y: np.ndarray
    control_x: np.ndarray
    treatment_x: np.ndarray

    @property
    def digest(self):
        digest = hashlib.sha256()
        for values in (
            self.control_y,
            self.treatment_y,
            self.control_x,
            self.treatment_x,
        ):
            digest.update(values.astype("<f8").tobytes())
        return digest.hexdigest()


def true_effect(scenario):
    if scenario.effect == "null":
        return 0.0
    mean, sd = population(scenario.distribution)
    return (
        mean * 0.2
        if scenario.distribution.startswith("bernoulli")
        or scenario.distribution == "ratio"
        else 0.2 * sd
    )


def _arm(rng, scenario, n, treatment):
    dist = scenario.distribution
    mean, sd = population(dist)
    effect = true_effect(scenario) if treatment else 0.0
    if dist.startswith("bernoulli"):
        y = rng.binomial(1, mean + effect, n).astype(float)
        return y, np.zeros(n)
    if dist == "ratio":
        x = 1 + rng.poisson(4, n)
        return rng.binomial(x, mean + effect).astype(float), x.astype(float)
    if dist == "normal":
        y = rng.standard_normal(n)
    elif dist == "lognormal":
        y = rng.lognormal(0, 1, n)
    else:
        y = 1 + rng.pareto(3, n)
    x = scenario.rho * (y - mean) / sd + math.sqrt(
        1 - scenario.rho**2
    ) * rng.standard_normal(n)
    return y + effect, x


def generate(scenario, *, start, stop, batch_size=32, root_seed=ROOT_SEED):
    if not 1 <= batch_size <= 64 or not 0 <= start <= stop:
        raise ValueError("invalid bounded batch or replicate interval")
    nc, nt = scenario.sizes[-1]
    # Yield one trajectory at a time: even a 64-replicate batch does not retain raw data.
    for batch_start in range(start, stop, batch_size):
        for index in range(batch_start, min(stop, batch_start + batch_size)):
            rng = np.random.Generator(
                np.random.PCG64(
                    replicate_seed(
                        scenario.id,
                        index,
                        root_seed,
                        config_version=getattr(
                            scenario, "config_version", CONFIG_VERSION
                        ),
                    )
                )
            )
            yc, xc = _arm(rng, scenario, nc, False)
            yt, xt = _arm(rng, scenario, nt, True)
            yield Replicate(yc, yt, xc, xt)
