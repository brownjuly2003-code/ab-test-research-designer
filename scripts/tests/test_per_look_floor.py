"""R2-02 acceptance: synthetic counters and non-reserved sampling roots only."""

from collections import Counter
from dataclasses import replace

import numpy as np
import pytest
from scipy.stats import binom

from scripts.calibration_battery.design import Scenario
from scripts.calibration_battery.floor_design import (
    CONFIG_VERSION,
    FloorScenario,
    allocation_band,
    build_manifest,
)
from scripts.calibration_battery.floor_subjects import FloorSubjectRunner
from scripts.calibration_battery.floors import confirm, derive
from scripts.calibration_battery.inference import Counts, evaluate, rejection_threshold
from scripts.calibration_battery.sampling import Replicate, generate, replicate_seed
from scripts.calibration_battery.subjects import arm, moments


def report_with(overrides=None):
    manifest = build_manifest()
    counts = {
        c.id: Counts(100_000, 5000, 0, 100_000 * c.scenario.looks, 0) for c in manifest
    }
    for cell in manifest:
        if overrides:
            overrides(cell, counts[cell.id])
    return evaluate(manifest, counts, 100_000)


def floor(result, subject="obf", outcome_class="heavy_tail", band="unequal"):
    return next(
        f
        for f in result["floors"]
        if (f["subject"], f["class"], f["band"]) == (subject, outcome_class, band)
    )


@pytest.mark.parametrize(
    "fixed,scenarios,families",
    [(True, 196, [84, 84, 84, 28]), (False, 168, [84, 84, 84])],
)
def test_frozen_grid_and_families(fixed, scenarios, families):
    manifest = build_manifest(include_fixed=fixed)
    assert len({c.scenario for c in manifest}) == scenarios
    assert list(Counter(c.family for c in manifest).values()) == families
    assert all(c.scope == "working" for c in manifest)
    assert max(c.scenario.total_users for c in manifest) == 200_000
    s = FloorScenario("obf", "lognormal", 1000, 20, 20)
    assert s.sizes[0] == (1000, 4000)
    assert s.sizes[-1] == (20_000, 80_000)
    assert s.information_fractions == tuple(j / 20 for j in range(1, 21))
    assert s.outcome_class == "heavy_tail"
    assert s.class_provenance == "predeclared_synthetic_distribution"
    with pytest.raises(ValueError):
        Scenario("obf", "normal", 200_000, 20, 20)
    with pytest.raises(ValueError):
        FloorScenario("fixed_horizon", "normal", 100, 50, 5)


@pytest.mark.parametrize(
    "share,expected",
    [
        (0.5, ("balanced", False)),
        (0.2, ("unequal", False)),
        (0.3, ("unequal", True)),
        (0.199, ("unsupported", False)),
    ],
)
def test_planned_band_mapping(share, expected):
    assert allocation_band(share) == expected


def test_expected_events_are_frozen_per_arm_and_not_observed():
    s = FloorScenario("obf", "bernoulli_01", 500, 20, 5)
    assert s.expected_events(0) == {
        "control": {"successes": 5, "failures": 495},
        "treatment": {"successes": 20, "failures": 1980},
    }
    assert s.scope_reason[0] == "working"


@pytest.mark.parametrize(
    "size,cutoff,probability",
    [(84, 5736, 0.000001647927545), (28, 5712, 0.000007739194932)],
)
def test_exact_frozen_family_cutoffs(size, cutoff, probability):
    assert rejection_threshold(100_000, size) == cutoff
    assert binom.sf(cutoff - 1, 100_000, 0.054) == pytest.approx(probability, rel=1e-9)


def test_buffer_is_not_a_battery_verdict_and_upper_miss_invalidates_lower():
    def change(cell, counts):
        counts.violations = 5400
        if (
            cell.scenario.distribution == "pareto"
            and cell.scenario.first_read == 2000
            and cell.scenario.allocation == 20
        ):
            counts.violations = 5401

    report = report_with(change)
    assert report["verdict"] == "PASS"
    result = derive(report)
    assert floor(result)["status"] == "NO_FLOOR_IN_TESTED_RANGE"
    assert floor(result, band="balanced")["floor"] == 200


def test_nonmonotone_top_only_and_no_lower_tested():
    def change(cell, counts):
        if cell.scenario.distribution == "pareto" and cell.scenario.first_read == 1000:
            counts.violations = 6500

    result = derive(report_with(change))
    assert floor(result)["floor"] == 2000
    assert floor(result)["tested_sizes_at_or_above"] == [2000]
    assert floor(result)["top_point_only"]
    assert floor(result, outcome_class="symmetric")["no_lower_point_tested"]


def test_confirmation_keeps_global_fail_and_never_reselects():
    def lower_fail(cell, counts):
        if (
            cell.scenario.first_read == 200
            and cell.scenario.outcome_class == "heavy_tail"
        ):
            counts.violations = 6500

    derivation = report_with(lower_fail)
    frozen = derive(derivation)
    confirmed = confirm(report_with(lower_fail), frozen, derivation)
    assert confirmed["status"] == "CONFIRMED"
    assert derivation["verdict"] == "FAIL"

    def upper_fail(cell, counts):
        if cell.scenario.distribution == "pareto" and cell.scenario.first_read == 1000:
            counts.violations = 6500

    failed = confirm(report_with(upper_fail), frozen, derivation)
    assert floor(failed)["floor"] == 1000
    assert floor(failed)["status"] == "FAILED"
    assert failed["holdout_consumed"]
    assert {r["position"] for r in failed["comparison_rows"]} == {"m < F", "m >= F"}


def test_refusal_msprt_both_guarantees_and_pause_prevent_floor():
    def refuse(cell, counts):
        if cell.guarantee == "noncoverage_at_zero":
            counts.refused_reads = 1

    report = report_with(refuse)
    result = derive(report)
    assert all(f["floor"] is None for f in result["floors"] if f["subject"] == "msprt")
    assert derive(report, complete=False)["status"] == "INCONCLUSIVE"
    assert all(f["floor"] is None for f in derive(report, tier="quick")["floors"])
    frozen = derive(report_with())
    paused = confirm(report, frozen, report_with(), complete=False)
    assert paused["status"] == "INCONCLUSIVE"
    assert not paused["holdout_consumed"]


def test_new_seed_version_prefixes_and_root_isolation():
    s = FloorScenario("msprt", "normal", 100, 20)
    a = list(generate(s, start=0, stop=2, root_seed=31, batch_size=1))
    b = list(generate(s, start=0, stop=3, root_seed=31, batch_size=3))
    assert [d.digest for d in a] == [d.digest for d in b[:2]]
    assert next(generate(s, start=2, stop=3, root_seed=31)).digest == b[2].digest
    assert replicate_seed(s.id, 0, 31, config_version=CONFIG_VERSION) != replicate_seed(
        s.id, 0, 31
    )
    assert b[0].digest != next(generate(s, start=0, stop=1, root_seed=32)).digest


def test_fixed_horizon_welch_boolean_differs_from_obf_one_look():
    runner = FloorSubjectRunner()
    s = FloorScenario("fixed_horizon", "normal", 100, 50)
    y = np.linspace(-1, 1, 100)
    y = y / y.std(ddof=1)
    data = Replicate(y, y + 1.97 * np.sqrt(2 / 100), np.zeros(100), np.zeros(100))
    fixed = runner.read(s, data, 0)
    obf = runner.read(replace(s, subject="obf"), data, 0)
    assert fixed["events"]["type_i"] is False
    assert obf["events"]["type_i"] is True
    assert fixed["analysis"] == obf["analysis"]


@pytest.mark.parametrize(
    "distribution,m", [("bernoulli_10", 50), ("normal", 100), ("ratio", 200)]
)
def test_fixed_horizon_matches_exact_live_analysis(distribution, m):
    from app.backend.app.services.live_stats.primary import (
        _build_comparison,
        _build_ratio_comparison,
    )
    from scripts.calibration_battery.sampling import population
    from scripts.calibration_battery.subjects import metric_type

    s = FloorScenario("fixed_horizon", distribution, m, 20)
    data = next(generate(s, start=0, stop=1, root_seed=31))
    mixture = (0.2 * population(distribution)[1]) ** 2
    if distribution == "ratio":
        live = _build_ratio_comparison(
            moments(0, data.control_x, data.control_y),
            moments(1, data.treatment_x, data.treatment_y),
            0.05,
            mixture,
        )
    else:
        live = _build_comparison(
            metric_type=metric_type(s),
            baseline_value=population(distribution)[0],
            alpha=0.05,
            control=arm(0, data.control_y),
            treatment=arm(1, data.treatment_y),
            mixture_variance=mixture,
        )
    result = FloorSubjectRunner().read(s, data, 0)
    assert result["analysis"] == live["analysis"]
    assert result["events"]["type_i"] is live["analysis"]["is_significant"]


def test_fixed_uses_boolean_even_when_display_p_is_rounded_to_alpha():
    from app.backend.app.stats.student_t import t_ppf

    s = FloorScenario("fixed_horizon", "normal", 100, 50)
    y = np.linspace(-1, 1, 100)
    y /= y.std(ddof=1)
    critical = t_ppf(1 - 0.0499999 / 2, 198)
    data = Replicate(y, y + critical * np.sqrt(2 / 100), np.zeros(100), np.zeros(100))
    result = FloorSubjectRunner().read(s, data, 0)
    assert result["analysis"]["p_value"] == 0.05
    assert result["events"]["type_i"] is True


def test_directional_counts_keep_both_crossings_and_every_scheduled_read():
    class Alternating(FloorSubjectRunner):
        def read(self, scenario, data, look):
            return {
                "status": "ok",
                "effect": 1 if look % 2 else -1,
                "events": {"type_i": True, "noncoverage_at_zero": True},
            }

    s = FloorScenario("msprt", "bernoulli_01", 500, 20, 5)
    nc, nt = s.sizes[-1]
    data = Replicate(np.ones(nc), np.zeros(nt), np.zeros(nc), np.zeros(nt))
    result = Alternating().trajectory(s, data)
    assert result["events"]["type_i"] == [True] * 5
    assert result["directional"]["type_i"] == {
        "positive_trajectories": 1,
        "negative_trajectories": 1,
        "both_trajectories": 1,
        "positive_reads": 2,
        "negative_reads": 3,
    }
    assert result["actual_events"]["look1/control/successes"] == 500
    assert result["actual_events"]["look1/treatment/failures"] == 2000
    assert s.expected_events(0)["control"]["successes"] == 5


@pytest.mark.parametrize(
    "kwargs",
    [
        {"distribution": "unknown"},
        {"first_read": 500},
        {"allocation": 10},
        {"looks": 2},
    ],
)
def test_unsupported_domain_cannot_enter_configuration(kwargs):
    with pytest.raises(ValueError):
        FloorScenario(
            **{
                "subject": "obf",
                "distribution": "normal",
                "first_read": 100,
                "allocation": 50,
                **kwargs,
            }
        )


def test_confirmation_has_no_buffer_and_missing_inventory_cannot_select():
    derivation = report_with()
    frozen = derive(derivation)

    def above_buffer(cell, counts):
        counts.violations = 5401

    confirmation = report_with(above_buffer)
    assert confirm(confirmation, frozen, derivation)["status"] == "CONFIRMED"
    confirmation["rows"].pop()
    with pytest.raises(ValueError, match="inventory"):
        derive(confirmation)


def test_missing_floor_frozen_and_candidate_tampering_rejected():
    from copy import deepcopy

    def miss(cell, counts):
        if cell.scenario.subject == "obf":
            counts.violations = 5401

    derivation = report_with(miss)
    frozen = derive(derivation)
    result = confirm(report_with(), frozen, derivation)
    assert floor(result)["status"] == "NO_FLOOR_IN_TESTED_RANGE"
    assert floor(result)["floor"] is None
    changed = deepcopy(frozen)
    changed["floors"][0]["floor"] = 999
    with pytest.raises(ValueError, match="digest"):
        confirm(report_with(), changed, derivation)


@pytest.mark.parametrize("subject", ["obf", "msprt", "fixed_horizon"])
def test_binary_zero_variance_is_refusal_not_safe_negative(subject):
    s = FloorScenario(subject, "bernoulli_01", 500, 50)
    data = Replicate(*(np.zeros(500) for _ in range(4)))
    result = FloorSubjectRunner().read(s, data, 0)
    assert result["status"] == "nonpositive_variance"
    assert result["events"]["type_i"] is None
