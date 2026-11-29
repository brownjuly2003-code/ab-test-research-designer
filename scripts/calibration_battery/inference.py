"""Exact binomial inference over a frozen inventory, including missing evidence."""

import math
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from scipy.optimize import brentq
from scipy.stats import beta, binom

NULL_BOUND = 0.055
FAMILY_ALPHA = 0.05
TARGET_POWER = 0.90
DETECTION_CEILING = 0.06


@dataclass
class Counts:
    completed: int = 0
    violations: int = 0
    unknown: int = 0
    reads: int = 0
    refused_reads: int = 0

    def add_trajectory(self, reads):
        values = tuple(reads)
        if not values or any(v is not True and v is not False and v is not None for v in values):
            raise ValueError("each scheduled read must be bool or None")
        violation = any(v is True for v in values)
        refused = sum(v is None for v in values)
        self.completed += 1
        self.violations += int(violation)
        self.unknown += int(not violation and refused > 0)
        self.reads += len(values)
        self.refused_reads += refused

    def validate(self, planned, looks):
        values = (self.completed, self.violations, self.unknown, self.reads, self.refused_reads)
        if any(type(v) is not int or v < 0 for v in values):
            raise ValueError("counts must be nonnegative integers")
        if (self.completed > planned or self.violations + self.unknown > self.completed
                or self.reads != self.completed * looks or self.refused_reads > self.reads
                or self.unknown > self.refused_reads):
            raise ValueError("inconsistent trajectory counts")


@lru_cache(maxsize=2048)
def rejection_threshold(n, family_size):
    if type(n) is not int or n < 1 or not 1 <= family_size <= 512:
        raise ValueError("positive repeats and a family of 1..512 are required")
    low, high = 0, n + 1
    while low < high:
        middle = (low + high) // 2
        if binom.sf(middle - 1, n, NULL_BOUND) <= FAMILY_ALPHA / family_size:
            high = middle
        else:
            low = middle + 1
    return low


@lru_cache(maxsize=2048)
def detection_limit(n, family_size):
    critical = rejection_threshold(n, family_size)
    if critical > n:
        return None
    return float(brentq(lambda p: binom.sf(critical - 1, n, p) - TARGET_POWER,
                        NULL_BOUND, 1.0, xtol=1e-14))


def holm_adjust(p_values):
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in p_values):
        raise ValueError("invalid probability")
    adjusted = [1.0] * len(p_values)
    previous = 0.0
    for rank, index in enumerate(sorted(range(len(p_values)), key=p_values.__getitem__)):
        previous = max(previous, min(1.0, (len(p_values) - rank) * p_values[index]))
        adjusted[index] = previous
    return adjusted


def _row(cell, counts, planned, family_size):
    counts.validate(planned, cell.scenario.looks)
    missing = planned - counts.completed
    low = counts.violations
    high = low + counts.unknown + missing
    # With unknown outcomes this is the envelope over all possible CP intervals.
    lower_ci = float(beta.ppf(0.025, low, planned - low + 1)) if low else 0.0
    upper_ci = float(beta.ppf(0.975, high + 1, planned - high)) if high < planned else 1.0
    return {
        **cell.record(), "completed_replicates": counts.completed,
        "missing_replicates": missing, "rate_denominator": planned,
        "violation_count_bounds": [low, high], "rate_bounds": [low / planned, high / planned],
        "clopper_pearson_interval": [lower_ci, upper_ci],
        "interval_kind": "descriptive_95pct_envelope" if high != low else "descriptive_95pct",
        "required_reads": planned * cell.scenario.looks, "evaluated_reads": counts.reads - counts.refused_reads,
        "refused_reads": counts.refused_reads,
        "refused_read_fraction": counts.refused_reads / counts.reads if counts.reads else None,
        "detectable_limit": detection_limit(planned, family_size) if family_size else None,
        "raw_p_value": float(binom.sf(low - 1, planned, NULL_BOUND)),
        "holm_p_value": None, "verdict": cell.scope.upper(),
    }


def evaluate(manifest, observations, planned):
    if type(planned) is not int or planned < 1:
        raise ValueError("planned repeats must be a positive integer")
    ids = [c.id for c in manifest]
    if not ids or len(ids) != len(set(ids)) or not set(observations) <= set(ids):
        raise ValueError("empty/duplicate inventory or unexpected observation")
    families = Counter(c.family for c in manifest if c.scope == "working")
    if any(size > 512 for size in families.values()):
        raise ValueError("family exceeds the approved budget")
    rows = [_row(c, observations.get(c.id, Counts()), planned,
                 families[c.family] if c.scope == "working" else 0) for c in manifest]
    for family in families:
        members = [r for r in rows if r["family"] == family and r["scope"] == "working"]
        for row, adjusted in zip(members, holm_adjust([r["raw_p_value"] for r in members]), strict=True):
            row["holm_p_value"] = adjusted
            if adjusted <= FAMILY_ALPHA:
                row["verdict"] = "FAIL"
            elif (row["missing_replicates"] or row["refused_reads"]
                  or row["detectable_limit"] is None or row["detectable_limit"] > DETECTION_CEILING):
                row["verdict"] = "INCONCLUSIVE"
            else:
                row["verdict"] = "PASS"
    verdicts = {r["verdict"] for r in rows if r["scope"] == "working"}
    verdict = "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if not verdicts or "INCONCLUSIVE" in verdicts else "PASS"
    return {"verdict": verdict, "exit_code": {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[verdict],
            "families": dict(families), "rows": rows}
