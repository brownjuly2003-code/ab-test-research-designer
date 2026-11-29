"""Shared execution: replay, interrupted chunks and deadline-bounded shutdown."""

import multiprocessing
import time

import pytest

from scripts.calibration_battery import runner
from scripts.calibration_battery.checkpoint import Ledger, run_identity
from scripts.calibration_battery.floor_design import FloorHypothesis, FloorScenario
from scripts.calibration_battery.floor_subjects import FloorSubjectRunner
from scripts.calibration_battery.inference import evaluate


def new_ledger():
    s = FloorScenario("msprt", "normal", 100, 20, 5)
    manifest = tuple(FloorHypothesis(s, g) for g in ("type_i", "noncoverage_at_zero"))
    header = dict.fromkeys(
        ("configuration_digest", "manifest_digest", "code_digest", "dependency_digest"),
        "test",
    )
    header["root_seed"] = 31
    identity = run_identity(
        header, phase="derivation", tier="smoke", repeats=6, chunk_size=2
    )
    return Ledger(identity, manifest), manifest


def execute(ledger, manifest, **kwargs):
    runner.run(
        manifest,
        6,
        ledger.observations,
        ledger.diagnostics,
        ledger=ledger,
        root_seed=31,
        chunk_size=2,
        **kwargs,
    )


def test_real_payload_replay_and_changed_workers_batch_order():
    full, manifest = new_ledger()
    execute(full, manifest, subject_runner=FloorSubjectRunner())
    resumed, _ = new_ledger()
    # Finish the last chunk first, as another dispatch/completion order would.
    task = (manifest[0].scenario, list(manifest), 4, 6, 1, 31)
    chunk = runner._chunk(task, FloorSubjectRunner())
    again = runner._chunk(task, FloorSubjectRunner())
    resumed.accept(chunk)
    assert not resumed.accept(again)
    resumed = Ledger.restore(resumed.record(), resumed.identity, manifest)
    execute(
        resumed, manifest, subject_runner=FloorSubjectRunner(), workers=2, batch_size=3
    )
    assert resumed.complete
    assert evaluate(manifest, resumed.observations, 6) == evaluate(
        manifest, full.observations, 6
    )
    assert {k: v["payload"] for k, v in resumed.chunks.items()} == {
        k: v["payload"] for k, v in full.chunks.items()
    }


class HangingSubject:
    def trajectory(self, scenario, data):
        time.sleep(20)
        raise AssertionError("deadline must terminate this trajectory")


@pytest.mark.parametrize("workers", [1, 2])
def test_deadline_includes_worker_start_and_shutdown(workers):
    ledger, manifest = new_ledger()
    existing = {p.pid for p in multiprocessing.active_children()}
    started = time.monotonic()
    with pytest.raises(runner.SegmentPaused):
        execute(
            ledger,
            manifest,
            workers=workers,
            subject_runner=HangingSubject(),
            deadline=started + 2,
            shutdown_reserve=0.5,
        )
    assert time.monotonic() - started < 2.2
    assert not ledger.complete
    assert not ledger.chunks
    assert {p.pid for p in multiprocessing.active_children()} <= existing


def test_runner_rejects_changed_root_before_any_work():
    ledger, manifest = new_ledger()
    with pytest.raises(ValueError, match="frozen ledger"):
        runner.run(
            manifest,
            6,
            ledger.observations,
            ledger.diagnostics,
            ledger=ledger,
            root_seed=32,
            chunk_size=2,
        )


def test_r201_command_resumes_same_ledger_with_changed_batch_and_workers(tmp_path):
    import json

    from scripts import run_calibration_battery as command
    from scripts.calibration_battery.inference import Counts

    path = tmp_path / "r201.json"
    interrupt = True

    def execute(manifest, repeats, observations, diagnostics, *, ledger, **kwargs):
        for sid, cells in ledger.scenarios.items():
            if ledger.contains(sid, 0, repeats):
                continue
            ledger.accept(
                {
                    "scenario_id": sid,
                    "start": 0,
                    "stop": repeats,
                    "counts": {
                        c.id: Counts(repeats, 0, 0, repeats * c.scenario.looks, 0)
                        for c in cells.values()
                    },
                    "diagnostic": {
                        "refusals": {},
                        "blocked_reads": 0,
                        "wall_seconds": 0.0,
                    },
                }
            )
            if interrupt:
                raise KeyboardInterrupt

    args = ["--output", str(path), "--tier", "smoke"]
    assert command.main(args, executor=execute) == 2
    partial = json.loads(path.read_text())
    assert len(partial["checkpoint"]["chunks"]) == 1
    interrupt = False
    assert (
        command.main(
            [*args, "--resume", "--workers", "3", "--batch-size", "1"], executor=execute
        )
        == 2
    )
    result = json.loads(path.read_text())
    assert result["execution"]["status"] == "complete"
    assert len(result["checkpoint"]["chunks"]) == 918
    assert result["families"] == partial["families"]
    assert all(
        r["completed_replicates"] == 200
        for r in result["rows"]
        if r["scope"] != "unsupported"
    )
