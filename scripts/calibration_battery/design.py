"""Predeclared inventory, independent of observations or completed checks."""

from dataclasses import asdict, dataclass
from fractions import Fraction
from itertools import product

CONFIG_VERSION = "calibration-v1"
ROOT_SEED = 20261117
TIERS = {"smoke": 200, "quick": 10_000, "standard": 100_000}
DISTRIBUTIONS = ("bernoulli_01", "bernoulli_10", "normal", "lognormal", "pareto", "ratio")
SUBJECTS = ("kernel", "obf", "msprt", "cuped", "ship")
CONTINUOUS = ("normal", "lognormal", "pareto")


@dataclass(frozen=True)
class Scenario:
    subject: str
    distribution: str
    total_users: int
    allocation: int
    looks: int = 1
    effect: str = "null"
    mode: str = "plugin"
    rho: float = 0.0

    def __post_init__(self):
        if self.subject not in SUBJECTS or self.distribution not in DISTRIBUTIONS:
            raise ValueError("unknown subject or distribution")
        if self.total_users not in (200, 1000, 10_000) or self.allocation not in (20, 50):
            raise ValueError("scenario outside the approved grid")
        if self.looks not in (1, 5, 20) or self.effect not in ("null", "shift"):
            raise ValueError("unknown schedule or effect")

    @property
    def id(self):
        return (f"{self.subject}/{self.distribution}/n{self.total_users}/c{self.allocation}"
                f"/k{self.looks}/{self.effect}/{self.mode}/rho{self.rho:g}")

    @property
    def sizes(self):
        nc = self.total_users * self.allocation // 100
        nt = self.total_users - nc
        return tuple((nc * k // self.looks, nt * k // self.looks) for k in range(1, self.looks + 1))

    @property
    def scope_reason(self):
        if self.subject == "kernel" and not self.distribution.startswith("bernoulli"):
            return "unsupported", "kernel_requires_binary"
        if self.subject == "cuped" and self.distribution not in CONTINUOUS:
            return "unsupported", "cuped_requires_continuous"
        if self.subject == "ship" and self.distribution == "ratio" and self.mode.endswith("present"):
            return "unsupported", "production_ratio_probability_unavailable"
        nc, nt = self.sizes[0]
        if min(nc, nt) < 30:
            return "stress", "per_read_n_below_30"
        if self.distribution.startswith("bernoulli"):
            p = Fraction(1, 100) if self.distribution == "bernoulli_01" else Fraction(1, 10)
            if min(nc * p, nt * p, nc * (1 - p), nt * (1 - p)) < 5:
                return "stress", "per_read_expected_count_below_5"
        return "working", "declared_evaluation_domain"


@dataclass(frozen=True)
class Hypothesis:
    scenario: Scenario
    guarantee: str

    @property
    def id(self):
        return f"{self.scenario.id}/{self.guarantee}"

    @property
    def family(self):
        return f"{self.scenario.subject}/{self.guarantee}"

    @property
    def scope(self):
        return self.scenario.scope_reason[0]

    def record(self):
        return {"id": self.id, "family": self.family, "scope": self.scope,
                "scope_reason": self.scenario.scope_reason[1], "scenario": asdict(self.scenario)}


def build_manifest():
    cells = []
    for subject, distribution, n, allocation in product(SUBJECTS, DISTRIBUTIONS, (200, 1000, 10_000), (50, 20)):
        looks = (1,) if subject in ("kernel", "cuped") else (1, 5, 20)
        effects = ("null", "shift") if subject in ("kernel", "msprt", "cuped") else ("null",)
        rhos = (0.0, 0.6) if subject == "cuped" else (0.0,)
        modes = ("plugin", "known") if subject == "msprt" and distribution == "normal" else ("plugin",)
        if subject == "ship":
            modes = tuple(f"{path}_probability_{prob}" for path, prob in
                          product(("fixed_final", "planned", "early_fixed"), ("absent", "present")))
        for k, effect, rho, mode in product(looks, effects, rhos, modes):
            if subject == "ship" and mode.startswith("fixed_final") and k != 1:
                continue
            scenario = Scenario(subject, distribution, n, allocation, k, effect, mode, rho)
            guarantees = ["false_ship"] if subject == "ship" else (["type_i"] if effect == "null" else [])
            if subject in ("kernel", "msprt", "cuped"):
                guarantees.append("noncoverage")
            cells.extend(Hypothesis(scenario, guarantee) for guarantee in guarantees)
    return tuple(cells)
