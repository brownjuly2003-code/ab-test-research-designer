"""Durable chunk identity, atomicity and recovery, without holdout trajectories."""

import copy
import json

import pytest

from scripts.calibration_battery.checkpoint import (
    Ledger,
    atomic_write,
    digest,
    run_identity,
)
from scripts.calibration_battery.design import Hypothesis, Scenario
from scripts.calibration_battery.inference import Counts


def setup_ledger():
    manifest = (Hypothesis(Scenario("obf", "normal", 200, 50), "type_i"),)
    header = {
        key: key
        for key in (
            "configuration_digest",
            "manifest_digest",
            "code_digest",
            "dependency_digest",
        )
    }
    header["root_seed"] = 31
    identity = run_identity(header, phase="test", tier="smoke", repeats=4, chunk_size=2)
    return Ledger(identity, manifest), manifest, identity


def delivery(manifest, start=0):
    return {
        "scenario_id": manifest[0].scenario.id,
        "start": start,
        "stop": start + 2,
        "counts": {manifest[0].id: Counts(2, 1, 0, 2, 0)},
        "diagnostic": {"refusals": {}, "blocked_reads": 0, "wall_seconds": 0.1},
    }


def test_idempotence_missing_ranges_and_exact_rebuilt_totals():
    ledger, manifest, identity = setup_ledger()
    result = delivery(manifest)
    assert ledger.accept(result)
    result["diagnostic"]["wall_seconds"] = 500
    assert not ledger.accept(result)
    assert not ledger.complete
    assert ledger.contains(manifest[0].scenario.id, 0, 2)
    assert not ledger.contains(manifest[0].scenario.id, 2, 4)
    restored = Ledger.restore(ledger.record(), identity, manifest)
    assert restored.observations == ledger.observations
    restored.accept(delivery(manifest, 2))
    assert restored.complete
    assert restored.observations[manifest[0].id] == Counts(4, 2, 0, 4, 0)


@pytest.mark.parametrize(
    "field",
    [
        "root_seed",
        "configuration_digest",
        "manifest_digest",
        "code_digest",
        "dependency_digest",
        "phase",
        "tier",
        "repeats",
        "chunk_size",
    ],
)
def test_changed_identity_rejected(field):
    ledger, manifest, identity = setup_ledger()
    changed = {**identity, field: "changed"}
    with pytest.raises(ValueError, match="identity"):
        Ledger.restore(ledger.record(), changed, manifest)


@pytest.mark.parametrize(
    "corruption",
    ["digest", "range", "overlap", "duplicate", "aggregate", "integer", "scenario"],
)
def test_corrupt_ledger_rejected(corruption):
    ledger, manifest, identity = setup_ledger()
    ledger.accept(delivery(manifest))
    record = copy.deepcopy(ledger.record())
    entry = record["chunks"][0]
    if corruption == "digest":
        entry["payload_digest"] = "bad"
    elif corruption == "range":
        entry["stop"] = 5
    elif corruption == "overlap":
        entry["start"] = 1
    elif corruption == "duplicate":
        other = copy.deepcopy(entry)
        other["payload"]["counts"]["type_i"][1] = 0
        other["payload_digest"] = digest(other["payload"])
        record["chunks"].append(other)
    elif corruption == "aggregate":
        record["aggregates"][manifest[0].id]["violations"] = 0
    elif corruption == "integer":
        entry["payload"]["counts"]["type_i"][0] = 2.0
        entry["payload_digest"] = digest(entry["payload"])
    else:
        entry["scenario_id"] = "unknown"
    with pytest.raises(ValueError):
        Ledger.restore(record, identity, manifest)


def test_atomic_checkpoint_crash_before_and_after_replace(tmp_path, monkeypatch):
    ledger, manifest, identity = setup_ledger()
    path = tmp_path / "checkpoint.json"
    ledger.accept(delivery(manifest))
    atomic_write(path, {"checkpoint": ledger.record()})
    ledger.accept(delivery(manifest, 2))
    import os

    original = os.replace

    def crash(*args):
        raise OSError("crash before replace")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        atomic_write(path, {"checkpoint": ledger.record()})
    restored = Ledger.restore(
        json.loads(path.read_text())["checkpoint"], identity, manifest
    )
    assert not restored.complete
    restored.accept(delivery(manifest, 2))
    monkeypatch.setattr(os, "replace", original)
    atomic_write(path, {"checkpoint": restored.record()})
    assert Ledger.restore(
        json.loads(path.read_text())["checkpoint"], identity, manifest
    ).complete


def test_legacy_aggregate_report_is_not_resumable():
    _, manifest, identity = setup_ledger()
    with pytest.raises(ValueError, match="ledger"):
        Ledger.restore({"rows": [], "execution": {}}, identity, manifest)


@pytest.mark.parametrize("target", ["duplicate", "aggregate", "identity"])
def test_float_lookalikes_do_not_bypass_integer_payload_validation(target):
    ledger, manifest, identity = setup_ledger()
    ledger.accept(delivery(manifest))
    record = copy.deepcopy(ledger.record())
    if target == "duplicate":
        duplicate = copy.deepcopy(record["chunks"][0])
        duplicate["payload"]["counts"]["type_i"][0] = 2.0
        duplicate["payload_digest"] = digest(duplicate["payload"])
        record["chunks"].append(duplicate)
    elif target == "aggregate":
        record["aggregates"][manifest[0].id]["completed"] = 2.0
    else:
        record["identity"]["root_seed"] = 31.0
    with pytest.raises(ValueError):
        Ledger.restore(record, identity, manifest)
