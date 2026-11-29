import json
from collections import Counter

import pytest

from scripts.calibration_battery.inference import Counts
from scripts.run_calibration_battery import main


@pytest.mark.parametrize("tier, rate, expected", [("standard", 0.05, 0), ("standard", 0.08, 1), ("smoke", 0.05, 2)])
def test_command_exit_codes_with_predeclared_known_rate_stub(tmp_path, tier, rate, expected):
    def stub(manifest, repeats, observations, diagnostics, **kwargs):
        for cell in manifest:
            if cell.scope != "unsupported":
                observations[cell.id] = Counts(repeats, round(rate * repeats), 0, repeats * cell.scenario.looks, 0)

    path = tmp_path / "report.json"
    assert main(["--tier", tier, "--output", str(path)], executor=stub) == expected
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["exit_code"] == expected
    assert report["header"]["evidence_type"] == "SYNTHETIC_STUB"
    assert report["header"]["root_seed"] == 20261117
    assert report["header"]["code_digest"].startswith("sha256:")
    assert report["header"]["configuration_digest"].startswith("sha256:")
    assert report["header"]["dependency_digest"].startswith("sha256:")
    assert report["header"]["manifest_digest"].startswith("sha256:")
    assert report["header"]["scope_counts"] == dict(Counter(r["scope"] for r in report["rows"]))


def test_partial_execution_keeps_full_manifest_and_refuses_pass(tmp_path):
    def interrupted(manifest, repeats, observations, diagnostics, **kwargs):
        cell = next(c for c in manifest if c.scope == "working")
        observations[cell.id] = Counts(5, 0, 0, 5 * cell.scenario.looks, 0)
        raise KeyboardInterrupt

    path = tmp_path / "partial.json"
    assert main(["--tier", "standard", "--output", str(path)], executor=interrupted) == 2
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["execution"]["status"] == "interrupted"
    assert report["execution"]["completed_replicates"] == 5
    assert len(report["rows"]) == sum(report["header"]["scope_counts"].values())
    assert all(r["verdict"] != "PASS" for r in report["rows"])


def test_runner_does_not_duplicate_trajectories_for_two_guarantees():
    from scripts.calibration_battery.design import Hypothesis, Scenario
    from scripts.calibration_battery.runner import run

    scenario = Scenario("kernel", "bernoulli_10", 1000, 50)
    manifest = tuple(Hypothesis(scenario, g) for g in ("type_i", "noncoverage"))
    observations, diagnostics = {}, {}

    class Stub:
        calls = 0

        def trajectory(self, scenario, data):
            self.calls += 1
            return {"events": {"type_i": [True], "noncoverage": [None]},
                    "refusals": {"test_refusal": 1}, "blocked_reads": 0}

    stub = Stub()
    run(manifest, 3, observations, diagnostics, batch_size=2, subject_runner=stub)
    assert stub.calls == 3
    assert observations[manifest[0].id] == Counts(3, 3, 0, 3, 0)
    assert observations[manifest[1].id] == Counts(3, 0, 3, 3, 3)
    assert diagnostics[scenario.id]["refusals"] == {"test_refusal": 3}
