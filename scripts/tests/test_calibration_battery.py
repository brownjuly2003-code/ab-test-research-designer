"""Run with the optional oracle environment; no production dependencies are added."""

from dataclasses import FrozenInstanceError, replace

import pytest
from scipy.stats import binom, binomtest

from scripts.calibration_battery.design import Hypothesis, Scenario, build_manifest
from scripts.calibration_battery.inference import (
    Counts,
    detection_limit,
    evaluate,
    holm_adjust,
    rejection_threshold,
)
from scripts.calibration_battery.sampling import generate, replicate_seed


def one_cell():
    return Hypothesis(Scenario("kernel", "bernoulli_10", 1000, 50), "type_i")


def test_exact_boundary_and_detection_power():
    n, family = 100_000, 512
    critical = rejection_threshold(n, family)
    assert binomtest(critical, n, 0.055, alternative="greater").pvalue <= 0.05 / family
    assert binomtest(critical - 1, n, 0.055, alternative="greater").pvalue > 0.05 / family
    limit = detection_limit(n, family)
    assert limit == pytest.approx(0.058656334200831176, abs=1e-12)
    assert binom.sf(critical - 1, n, limit) == pytest.approx(0.9, abs=1e-10)
    assert detection_limit(10_000, family) > 0.06


def test_holm_step_down_ties_and_original_order():
    assert holm_adjust([0.03, 0.001, 0.01, 0.03]) == pytest.approx([0.06, 0.004, 0.03, 0.06])
    assert holm_adjust([0.02, 0.02, 1.0]) == pytest.approx([0.06, 0.06, 1.0])


@pytest.mark.parametrize("n, violations, verdict, code", [
    (100_000, 5000, "PASS", 0),
    (100_000, 6500, "FAIL", 1),
    (200, 10, "INCONCLUSIVE", 2),
])
def test_known_rate_stub_verdicts(n, violations, verdict, code):
    cell = one_cell()
    report = evaluate((cell,), {cell.id: Counts(n, violations, 0, n, 0)}, n)
    assert report["verdict"] == verdict
    assert report["exit_code"] == code
    assert report["rows"][0]["raw_p_value"] == pytest.approx(
        binomtest(violations, n, 0.055, alternative="greater").pvalue
    )


def test_refused_reads_and_missing_cells_cannot_shrink_scope_or_pass():
    cell = one_cell()
    other = Hypothesis(replace(cell.scenario, total_users=10_000), "type_i")
    counts = Counts(100_000, 5000, 1, 100_000, 1)
    report = evaluate((cell, other), {cell.id: counts}, 100_000)
    assert report["verdict"] == "INCONCLUSIVE"
    assert report["families"] == {"kernel/type_i": 2}
    first, missing = report["rows"]
    assert first["violation_count_bounds"] == [5000, 5001]
    assert first["refused_reads"] == 1
    assert first["rate_denominator"] == 100_000
    assert missing["missing_replicates"] == 100_000
    assert missing["violation_count_bounds"] == [0, 100_000]
    assert missing["holm_p_value"] == 1


def test_known_violations_still_fail_with_unknown_reads():
    cell = one_cell()
    report = evaluate((cell,), {cell.id: Counts(99_999, 6500, 1, 99_999, 1)}, 100_000)
    assert report["verdict"] == "FAIL"


def test_trajectory_counts_once_and_retains_refusal_even_after_violation():
    counts = Counts()
    counts.add_trajectory([True, True, None, False])
    counts.add_trajectory([False, None, False, False])
    counts.add_trajectory([False] * 4)
    assert counts == Counts(3, 1, 1, 12, 2)


def test_scope_is_fixed_before_results_and_stress_does_not_mask_failure():
    working = one_cell()
    stress = Hypothesis(replace(working.scenario, total_users=200, allocation=20), "type_i")
    unsupported = Hypothesis(replace(working.scenario, distribution="normal"), "type_i")
    assert (working.scope, stress.scope, unsupported.scope) == ("working", "stress", "unsupported")
    report = evaluate((working, stress, unsupported), {
        working.id: Counts(100_000, 6500, 0, 100_000, 0),
        stress.id: Counts(100_000, 0, 0, 100_000, 0),
    }, 100_000)
    assert report["families"] == {"kernel/type_i": 1}
    assert report["verdict"] == "FAIL"
    with pytest.raises(FrozenInstanceError):
        working.scenario.total_users = 200


def test_manifest_contains_every_subject_and_preserves_unsupported_pairs():
    manifest = build_manifest()
    assert len({cell.id for cell in manifest}) == len(manifest)
    assert {cell.scenario.subject for cell in manifest} == {"kernel", "obf", "msprt", "cuped", "ship"}
    assert {cell.scenario.distribution for cell in manifest} == {
        "bernoulli_01", "bernoulli_10", "normal", "lognormal", "pareto", "ratio",
    }
    report = evaluate(manifest, {}, 100_000)
    assert len(manifest) == 1314
    assert report["families"] == {
        "kernel/type_i": 8, "kernel/noncoverage": 16, "obf/type_i": 62,
        "msprt/type_i": 74, "msprt/noncoverage": 148,
        "cuped/type_i": 36, "cuped/noncoverage": 72, "ship/false_ship": 282,
    }
    assert max(report["families"].values()) <= 512
    assert report["verdict"] == "INCONCLUSIVE"
    assert any(c.scope == "unsupported" and c.scenario.subject == "cuped" for c in manifest)


def test_invalid_count_or_inventory_is_rejected():
    cell = one_cell()
    with pytest.raises(ValueError):
        evaluate((cell, cell), {}, 200)
    with pytest.raises(ValueError):
        evaluate((cell,), {"unknown": Counts()}, 200)
    with pytest.raises(ValueError):
        evaluate((cell,), {cell.id: Counts(201, 0, 0, 201, 0)}, 200)


@pytest.mark.parametrize("distribution", ["bernoulli_01", "bernoulli_10", "normal", "lognormal", "pareto", "ratio"])
def test_draws_are_prefix_stable_and_batch_independent(distribution):
    scenario = Scenario("msprt", distribution, 200, 20, looks=5)
    short = list(generate(scenario, start=0, stop=3, batch_size=1))
    long = list(generate(scenario, start=0, stop=7, batch_size=4))
    resumed = list(generate(scenario, start=3, stop=7, batch_size=2))
    assert [r.digest for r in short] == [r.digest for r in long[:3]]
    assert [r.digest for r in resumed] == [r.digest for r in long[3:]]
    assert replicate_seed(scenario.id, 0, 20261117) != replicate_seed(scenario.id, 0, 20261118)
    assert len({r.digest for r in long}) == 7
