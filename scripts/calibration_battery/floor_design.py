"""Owner-approved R2-02 inventory; R2-01 Scenario remains deliberately closed."""

from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import ClassVar

from .design import TIERS, Hypothesis

CONFIG_VERSION = "per-look-floor-v1"
ROOTS = {"derivation": 20261119, "confirmation": 20261118}
SUBJECTS = ("obf", "msprt", "fixed_horizon")
GRID = {
    "bernoulli_01": ("binary_rare", (500, 1000)),
    "bernoulli_10": ("binary_common", (50, 200)),
    "normal": ("symmetric", (100, 200)),
    "lognormal": ("heavy_tail", (200, 1000, 2000)),
    "pareto": ("heavy_tail", (200, 1000, 2000)),
    "ratio": ("ratio", (200, 500)),
}
DOMAIN = {
    "id": CONFIG_VERSION,
    "class_provenance": "predeclared_synthetic_distribution",
    "distributions": {
        "bernoulli_01": "Bernoulli(0.01)",
        "bernoulli_10": "Bernoulli(0.10)",
        "normal": "Normal(0,1)",
        "lognormal": "Lognormal(0,1)",
        "pareto": "Pareto(scale=1,shape=3)",
        "ratio": "D=1+Poisson(4); Y|D=Binomial(D,0.10); E[Y]/E[D]",
    },
    "tested_allocations": [0.5, 0.2],
    "schedules": [1, 5, 20],
    "allocation_band_assumption": "0.20 < planned smaller share < 0.50 maps to unequal; not tested",
    "unsupported": [
        "other baselines/distributions",
        "share below 0.20",
        "unequal information schedules",
        "arbitrary monitoring",
        "more than two arms",
        "nonzero effects",
        "untested sizes or ranges",
    ],
    "range_claim": "finite tested points and schedules only; no monotonicity or interpolation",
}


def allocation_band(smaller_share):
    if smaller_share == 0.5:
        return "balanced", False
    if 0.2 <= smaller_share < 0.5:
        return "unequal", smaller_share != 0.2
    return "unsupported", False


@dataclass(frozen=True)
class FloorScenario:
    subject: str
    distribution: str
    first_read: int
    allocation: int
    looks: int = 1
    effect: ClassVar[str] = "null"
    mode: ClassVar[str] = "plugin"
    rho: ClassVar[float] = 0.0
    config_version: ClassVar[str] = CONFIG_VERSION
    class_provenance: ClassVar[str] = "predeclared_synthetic_distribution"

    def __post_init__(self):
        if self.subject not in SUBJECTS or self.distribution not in GRID:
            raise ValueError("unknown R2-02 subject/class provenance")
        if (
            type(self.first_read) is not int
            or self.first_read not in GRID[self.distribution][1]
            or type(self.allocation) is not int
            or self.allocation not in (50, 20)
            or type(self.looks) is not int
            or self.looks not in (1, 5, 20)
            or self.subject == "fixed_horizon"
            and self.looks != 1
        ):
            raise ValueError("outside the frozen R2-02 grid")

    @property
    def outcome_class(self):
        return GRID[self.distribution][0]

    @property
    def band(self):
        return allocation_band(self.allocation / 100)[0]

    @property
    def total_users(self):
        return self.first_read * self.looks * 100 // self.allocation

    @property
    def id(self):
        return (
            f"{self.subject}/{self.distribution}/m{self.first_read}/c{self.allocation}"
            f"/k{self.looks}/null/plugin"
        )

    @property
    def sizes(self):
        return tuple(
            (
                j * self.first_read,
                j * self.first_read * (100 - self.allocation) // self.allocation,
            )
            for j in range(1, self.looks + 1)
        )

    @property
    def information_fractions(self):
        return tuple(j / self.looks for j in range(1, self.looks + 1))

    @property
    def baseline(self):
        return (
            0.01
            if self.distribution == "bernoulli_01"
            else 0.1
            if self.distribution in ("bernoulli_10", "ratio")
            else None
        )

    def expected_events(self, look):
        if not self.distribution.startswith("bernoulli"):
            return None
        p = Fraction(1, 100 if self.distribution == "bernoulli_01" else 10)
        return {
            name: {"successes": float(n * p), "failures": float(n * (1 - p))}
            for name, n in zip(("control", "treatment"), self.sizes[look], strict=True)
        }

    @property
    def scope_reason(self):
        return "working", "declared_evaluation_domain"


@dataclass(frozen=True)
class FloorHypothesis(Hypothesis):
    scenario: FloorScenario

    def record(self):
        s = self.scenario
        return {
            **super().record(),
            "scenario": {
                **asdict(s),
                "total_users": s.total_users,
                "effect": s.effect,
                "mode": s.mode,
                "rho": s.rho,
                "class": s.outcome_class,
                "band": s.band,
            },
            "domain": {
                "id": CONFIG_VERSION,
                "class_provenance": s.class_provenance,
                "baseline": s.baseline,
                "cumulative_arm_sizes": s.sizes,
                "information_fractions": s.information_fractions,
                "expected_events_per_read": [
                    s.expected_events(j) for j in range(s.looks)
                ],
            },
        }


def build_manifest(*, include_fixed=True):
    cells = []
    for subject in SUBJECTS if include_fixed else SUBJECTS[:2]:
        for distribution, (_, sizes) in GRID.items():
            for m in sizes:
                for allocation in (50, 20):
                    for looks in (1,) if subject == "fixed_horizon" else (1, 5, 20):
                        scenario = FloorScenario(
                            subject, distribution, m, allocation, looks
                        )
                        for guarantee in (
                            ("type_i", "noncoverage_at_zero")
                            if subject == "msprt"
                            else ("type_i",)
                        ):
                            cells.append(FloorHypothesis(scenario, guarantee))
    # Families in their declared order, with fixed membership independent of outcomes.
    return tuple(
        sorted(
            cells,
            key=lambda c: (SUBJECTS.index(c.scenario.subject), c.guarantee != "type_i"),
        )
    )


def configuration():
    return {
        "version": CONFIG_VERSION,
        "roots": ROOTS,
        "tiers": TIERS,
        "grid": GRID,
        "domain": DOMAIN,
        "subjects": SUBJECTS,
        "buffer_count": 5400,
        "nominal_alpha": 0.05,
        "null_bound": 0.055,
        "family_alpha": 0.05,
        "detection_ceiling": 0.060,
        "target_power": 0.90,
        "chunk_size": 200,
    }
