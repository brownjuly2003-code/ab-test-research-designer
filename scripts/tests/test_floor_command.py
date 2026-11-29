"""CLI phase/identity tests use integer-only deliveries, never reserved draws."""

import json

import pytest

from scripts import run_per_look_floor as command
from scripts.calibration_battery import runner
from scripts.calibration_battery.checkpoint import atomic_write
from scripts.calibration_battery.inference import Counts


def synthetic_delivery(ledger, scenario_id, start, stop):
    cells = ledger.scenarios[scenario_id]
    size = stop - start
    looks = next(iter(cells.values())).scenario.looks
    return {
        "scenario_id": scenario_id,
        "start": start,
        "stop": stop,
        "counts": {c.id: Counts(size, 0, 0, size * looks, 0) for c in cells.values()},
        "diagnostic": {
            "refusals": {},
            "blocked_reads": 0,
            "wall_seconds": 0.0,
            "directional": {
                g: {
                    "positive_trajectories": 0,
                    "negative_trajectories": 0,
                    "both_trajectories": 0,
                    "positive_reads": 0,
                    "negative_reads": 0,
                }
                for g in cells
            },
            "actual_events": {},
        },
    }


def test_multiple_pauses_match_uninterrupted_rows_families_floors(
    tmp_path, monkeypatch
):
    path = tmp_path / "resume.json"
    baseline = tmp_path / "baseline.json"
    segment_limit = 10

    def execute(manifest, repeats, observations, diagnostics, *, ledger, **kwargs):
        frozen = json.loads(path.read_text() if path.exists() else baseline.read_text())
        assert frozen["checkpoint"]["identity"]["root_seed"] == 31
        assert frozen["header"]["manifest"]
        dispatched = 0
        for sid in reversed(ledger.scenarios):
            for start in range(0, repeats, 200):
                if ledger.contains(sid, start, start + 200):
                    continue
                ledger.accept(synthetic_delivery(ledger, sid, start, start + 200))
                dispatched += 1
                if dispatched == segment_limit:
                    raise runner.SegmentPaused("test nightly boundary")

    monkeypatch.setattr(runner, "run", execute)
    args = [
        "--phase",
        "derivation",
        "--tier",
        "smoke",
        "--root-seed",
        "31",
        "--output",
        str(path),
    ]
    assert command.main([*args, "--workers", "1", "--batch-size", "1"]) == 2
    partial = json.loads(path.read_text())
    assert partial["execution"]["status"] == "paused"
    assert partial["floor_status"] == "INCONCLUSIVE"
    assert partial["execution"]["completed_chunks"] == 10
    assert all(r["verdict"] != "PASS" for r in partial["rows"])
    assert (
        command.main([*args, "--resume", "--workers", "3", "--batch-size", "64"]) == 2
    )
    segment_limit = 1000
    assert command.main([*args, "--resume"]) == 2
    complete = json.loads(path.read_text())
    assert complete["execution"]["status"] == "complete"
    assert complete["execution"]["completed_chunks"] == 196
    assert len(complete["execution"]["segments"]) == 3
    assert command.main(["--phase", "derivation", "--output", str(baseline)]) == 2
    expected = json.loads(baseline.read_text())
    for key in ("rows", "families", "candidate_floors"):
        assert complete[key] == expected[key]
    before = path.read_bytes()
    assert command.main([*args, "--resume"]) == 2
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "options",
    [
        ["--tier", "smoke", "--root-seed", "20261119"],
        ["--tier", "quick", "--root-seed", "20261118"],
        ["--tier", "standard", "--root-seed", "31"],
        ["--workers", "13"],
        ["--cap-seconds", "nan"],
        ["--cap-seconds", "36001"],
    ],
)
def test_controls_rejected_before_sampling(tmp_path, options):
    path = tmp_path / "invalid.json"
    with pytest.raises(SystemExit):
        command.main(["--phase", "derivation", "--output", str(path), *options])
    assert not path.exists()


def test_confirmation_cannot_open_without_frozen_candidates(tmp_path):
    path = tmp_path / "confirmation.json"
    with pytest.raises(SystemExit):
        command.main(["--phase", "confirmation", "--output", str(path)])
    source = tmp_path / "legacy.json"
    atomic_write(source, {"rows": [], "execution": {"status": "complete"}})
    assert (
        command.main(
            [
                "--phase",
                "confirmation",
                "--candidates",
                str(source),
                "--output",
                str(path),
            ]
        )
        == 2
    )
    assert not path.exists()


def test_confirmation_pause_freezes_candidates_without_consuming_holdout(
    tmp_path, monkeypatch
):
    from scripts.calibration_battery.floor_design import build_manifest
    from scripts.calibration_battery.floors import derive
    from scripts.calibration_battery.inference import evaluate

    manifest = build_manifest()
    counts = {
        c.id: Counts(100_000, 5000, 0, 100_000 * c.scenario.looks, 0) for c in manifest
    }
    derivation = evaluate(manifest, counts, 100_000)
    frozen = derive(derivation)
    path = tmp_path / "confirmation.json"
    monkeypatch.setattr(command, "load_candidates", lambda *args: (frozen, derivation))

    def pause(*args, ledger, **kwargs):
        before_draws = json.loads(path.read_text())
        assert before_draws["candidate_floors"] == frozen
        assert before_draws["checkpoint"]["identity"]["root_seed"] == 20261118
        # An integer-only delivery, not a generated trajectory on the holdout.
        sid = next(iter(ledger.scenarios))
        ledger.accept(synthetic_delivery(ledger, sid, 0, 200))
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "run", pause)
    args = [
        "--phase",
        "confirmation",
        "--tier",
        "standard",
        "--output",
        str(path),
        "--candidates",
        str(tmp_path / "source.json"),
    ]
    assert command.main(args) == 2
    assert command.main([*args, "--resume"]) == 2
    report = json.loads(path.read_text())
    assert report["execution"]["status"] == "paused"
    assert report["candidate_floors"] == frozen
    assert not report["floor_confirmation"]["holdout_consumed"]
    assert report["floor_status"] == "INCONCLUSIVE"
    assert report["execution"]["completed_chunks"] == 1


def test_candidate_loader_rejects_incomplete_derivation_and_code_change(tmp_path):
    from scripts.calibration_battery.checkpoint import Ledger, run_identity
    from scripts.calibration_battery.floor_design import build_manifest

    manifest = build_manifest()
    header = command.provenance(manifest, "standard", 20261118)
    identity = run_identity(
        {**header, "root_seed": 20261119},
        phase="derivation",
        tier="standard",
        repeats=100_000,
        chunk_size=200,
    )
    source = tmp_path / "incomplete.json"
    atomic_write(
        source,
        {
            "header": header,
            "checkpoint": Ledger(identity, manifest).record(),
            "execution": {"status": "complete"},
        },
    )
    with pytest.raises(ValueError, match="completed standard"):
        command.load_candidates(source, header, manifest)
    with pytest.raises(ValueError, match="identity"):
        command.load_candidates(source, {**header, "code_digest": "changed"}, manifest)
