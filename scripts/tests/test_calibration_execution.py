"""Execution controls must preserve production draws and the frozen inventory."""

import json
import math
import multiprocessing
import os
import signal
import time

import pytest

from scripts import run_calibration_battery as command
from scripts.calibration_battery import runner
from scripts.calibration_battery.design import Scenario, build_manifest
from scripts.calibration_battery.inference import evaluate


def small_manifest():
    scenarios = {
        Scenario("kernel", "bernoulli_10", 1000, 50),
        Scenario("obf", "normal", 1000, 50, looks=5),
        Scenario("msprt", "bernoulli_01", 200, 20, looks=20),
        Scenario("msprt", "normal", 1000, 20, looks=5, effect="shift", mode="known"),
        Scenario("cuped", "lognormal", 1000, 20, rho=0.6, effect="shift"),
        Scenario("ship", "lognormal", 1000, 50, looks=5, mode="planned_probability_absent"),
        Scenario("ship", "lognormal", 1000, 50, looks=5, mode="planned_probability_present"),
        Scenario("ship", "ratio", 1000, 50, looks=5, mode="early_fixed_probability_absent"),
    }
    return tuple(c for c in build_manifest() if c.scenario in scenarios)


def execute_subset(workers, chunk_size):
    observations, diagnostics = {}, {}
    manifest = small_manifest()
    runner.run(manifest, 7, observations, diagnostics, workers=workers, chunk_size=chunk_size)
    assert set(diagnostics) == {c.scenario.id for c in manifest}
    assert all(math.isfinite(d["wall_seconds"]) and d["wall_seconds"] > 0 for d in diagnostics.values())
    counters = {key: {k: v for k, v in value.items() if k != "wall_seconds"}
                for key, value in diagnostics.items()}
    return evaluate(manifest, observations, 7), observations, counters


@pytest.fixture(scope="module")
def sequential():
    return execute_subset(workers=1, chunk_size=7)


def test_parallel_rows_match_sequential_real_subjects(sequential):
    assert execute_subset(workers=2, chunk_size=7) == sequential


@pytest.mark.parametrize("chunk_size", [1, 3, 32])
def test_chunk_size_preserves_counts_and_diagnostics(sequential, chunk_size):
    assert execute_subset(workers=3, chunk_size=chunk_size) == sequential


def test_subject_selection_preserves_full_inventory_and_families(tmp_path):
    path = tmp_path / "selected.json"
    assert command.main(["--output", str(path), "--workers", "2", "--subjects", "kernel"]) == 2
    report = json.loads(path.read_text(encoding="utf-8"))
    original = evaluate(build_manifest(), {}, 200)
    assert report["families"] == original["families"]
    assert [r["id"] for r in report["rows"]] == [r["id"] for r in original["rows"]]
    assert report["execution"]["subjects"] == ["kernel"]
    assert report["execution"]["workers"] == 2
    assert report["execution"]["status"] == "complete"
    for row in report["rows"]:
        if row["scenario"]["subject"] == "kernel" and row["scope"] != "unsupported":
            assert row["completed_replicates"] == 200
        else:
            assert row["completed_replicates"] == 0
            assert row["missing_replicates"] == 200
            if row["scope"] == "working":
                assert row["verdict"] == "INCONCLUSIVE"


class SlowSubject:
    """Picklable subject for exercising idle checkpoints without a long test."""

    def trajectory(self, scenario, data):
        time.sleep(0.15)
        return {"events": {"type_i": [False] * scenario.looks,
                           "noncoverage": [None] * scenario.looks},
                "refusals": {"test_refusal": scenario.looks}, "blocked_reads": 1}


class FailingSubject(SlowSubject):
    calls = 0

    def trajectory(self, scenario, data):
        self.calls += 1
        if self.calls == 4:
            raise RuntimeError("intentional worker failure")
        return super().trajectory(scenario, data)


class ExitingSubject(SlowSubject):
    calls = 0

    def trajectory(self, scenario, data):
        self.calls += 1
        if self.calls == 4:
            os._exit(17)
        return super().trajectory(scenario, data)


@pytest.mark.parametrize("failure", ["interrupt", "sigint", "worker_error", "worker_exit"])
def test_parallel_failure_checkpoints_full_inventory_and_completed_chunks(tmp_path, monkeypatch, failure):
    path = tmp_path / "partial.json"
    snapshots = []
    existing_children = {p.pid for p in multiprocessing.active_children()}
    monkeypatch.setattr(runner, "CHECKPOINT_SECONDS", 0.05, raising=False)

    def executor(manifest, repeats, observations, diagnostics, **kwargs):
        initial = json.loads(path.read_text(encoding="utf-8"))
        assert initial["execution"]["status"] == "running"
        assert initial["execution"]["completed_replicates"] == 0
        assert len(initial["rows"]) == len(manifest)
        checkpoint = kwargs.pop("checkpoint")

        def capture():
            report = checkpoint()
            snapshots.append(report["execution"]["completed_replicates"])
            if failure == "interrupt" and snapshots[-1] > 0:
                raise KeyboardInterrupt
            if failure == "sigint" and snapshots[-1] > 0:
                signal.raise_signal(signal.SIGINT)

        subject = {"interrupt": SlowSubject, "sigint": SlowSubject,
                   "worker_error": FailingSubject, "worker_exit": ExitingSubject}[failure]()
        runner.run(manifest, repeats, observations, diagnostics, checkpoint=capture,
                   subject_runner=subject, **kwargs)

    assert command.main(["--output", str(path), "--workers", "2", "--chunk-size", "2"], executor=executor) == 2
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["execution"]["status"] == ("interrupted" if failure in ("interrupt", "sigint") else "error")
    if failure == "worker_error":
        assert "intentional worker failure" in report["execution"]["error"]
    assert 0 in snapshots  # The parent checkpoints even while no chunk has finished.
    assert 0 < report["execution"]["completed_replicates"] < 200
    original = evaluate(build_manifest(), {}, 200)
    assert report["families"] == original["families"]
    assert [r["id"] for r in report["rows"]] == [r["id"] for r in original["rows"]]
    assert all(r["verdict"] != "PASS" for r in report["rows"])
    assert all(r["completed_replicates"] % 2 == 0 for r in report["rows"])
    assert all(r["missing_replicates"] == 200 - r["completed_replicates"] for r in report["rows"])
    assert all(p.pid in existing_children for p in multiprocessing.active_children())


def test_subject_list_is_canonical_and_deduplicated():
    assert command.subject_selection("ship, kernel,kernel") == ("kernel", "ship")


@pytest.mark.parametrize("options", [
    ["--workers", "0"], ["--workers", "-1"], ["--chunk-size", "0"],
    ["--subjects", "kernel,typo"], ["--subjects", ""],
])
def test_invalid_execution_controls_rejected_before_report(tmp_path, options):
    path = tmp_path / "invalid.json"
    with pytest.raises(SystemExit) as error:
        command.main(["--output", str(path), *options])
    assert error.value.code == 2
    assert not path.exists()
