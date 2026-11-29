import numpy as np
import pytest

from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.stats.always_valid import evaluate_always_valid
from app.backend.app.stats.sequential import obrien_fleming_boundaries
from scripts.calibration_battery.design import Scenario
from scripts.calibration_battery.sampling import Replicate, generate
from scripts.calibration_battery.subjects import SubjectRunner


@pytest.fixture(scope="module")
def subjects():
    return SubjectRunner()


def draw(scenario):
    return next(generate(scenario, start=0, stop=1))


def test_kernel_uses_real_adapter_and_natural_effect_units(subjects):
    scenario = Scenario("kernel", "bernoulli_10", 1000, 20, effect="shift")
    data = draw(scenario)
    result = subjects.read(scenario, data, 0)
    kernel = subjects.kernel.analyze(subjects.kernel_request(data.control_y, data.treatment_y))
    uncertainty = kernel.estimate.uncertainty
    assert result["analysis"] == kernel.model_dump(mode="json")
    assert result["events"] == {
        "type_i": kernel.diagnostics.is_significant,
        "noncoverage": not uncertainty.lower <= 0.02 <= uncertainty.upper,
    }


@pytest.mark.parametrize("looks", [5, 20])
def test_obf_uses_production_boundaries_and_full_trajectory(subjects, looks):
    scenario = Scenario("obf", "normal", 1000, 50, looks=looks)
    data = draw(scenario)
    trajectory = subjects.trajectory(scenario, data)
    assert len(trajectory["events"]["type_i"]) == looks
    for index, boundary in enumerate(obrien_fleming_boundaries(looks)):
        read = subjects.read(scenario, data, index)
        assert read["events"]["type_i"] == (abs(read["analysis"]["test_statistic"]) > boundary["z_boundary"])


def test_msprt_known_variance_unequal_allocation_and_nonzero_truth(subjects):
    scenario = Scenario("msprt", "normal", 1000, 20, looks=5, effect="shift", mode="known")
    data = draw(scenario)
    result = subjects.read(scenario, data, 2)
    nc, nt = scenario.sizes[2]
    reference = evaluate_always_valid(float(data.treatment_y[:nt].mean() - data.control_y[:nc].mean()),
                                      1 / nc + 1 / nt, 0.2**2)
    assert result["always_valid"] == reference
    assert result["events"]["noncoverage"] == (not reference["ci_sequence_lower"] <= 0.2 <= reference["ci_sequence_upper"])


def test_live_cuped_runs_real_adjustment(subjects):
    scenario = Scenario("cuped", "normal", 1000, 20, rho=0.6, effect="shift")
    result = subjects.read(scenario, draw(scenario), 0)
    assert result["status"] == "ok"
    assert result["cuped"]["num_covariates"] == 1
    assert result["cuped"]["coverage_total"] == 1
    assert result["analysis"] == result["cuped"]["comparisons"][0]["analysis"]
    assert result["events"]["noncoverage"] == (not result["analysis"]["ci_lower"] <= 0.2 <= result["analysis"]["ci_upper"])


@pytest.mark.parametrize("mode", ["fixed_final_probability_absent", "planned_probability_present", "early_fixed_probability_present"])
def test_composite_calls_full_production_policy_with_frozen_inputs(subjects, mode):
    scenario = Scenario("ship", "bernoulli_10", 1000, 50, mode=mode)
    data = draw(scenario)
    result = subjects.read(scenario, data, 0)
    reference = synthesize_decision(result["live_stats"])
    assert result["decision"] == reference
    assert result["events"]["false_ship"] == (reference["verdict"] == "ship")
    assert reference["policy"]["require_practical_evidence"] is True
    prob = result["live_stats"]["comparisons"][0]["probability_treatment_beats_control"]
    assert (prob is None) == mode.endswith("absent")


def test_degenerate_msprt_is_counted_as_refused(subjects):
    scenario = Scenario("msprt", "bernoulli_01", 200, 50, looks=5)
    data = Replicate(*(np.zeros(100) for _ in range(4)))
    result = subjects.trajectory(scenario, data)
    assert result["events"] == {"type_i": [None] * 5, "noncoverage": [None] * 5}
    assert result["refusals"] == {"nonpositive_variance": 5}


def test_ratio_estimand_uses_sum_ratio_not_mean_user_ratios(subjects):
    scenario = Scenario("msprt", "ratio", 200, 50)
    data = Replicate(np.tile([0., 1.], 50), np.tile([1., 1.], 50),
                     np.tile([1., 9.], 50), np.tile([1., 9.], 50))
    result = subjects.read(scenario, data, 0)
    assert result["effect"] == pytest.approx(0.1)
    assert result["effect"] != pytest.approx(float((data.treatment_y / data.treatment_x).mean()
                                                - (data.control_y / data.control_x).mean()))
