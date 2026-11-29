"""Atomic, self-validating completed-chunk ledger shared by both calibrations."""

import hashlib
import json
import math
import os
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, fields

from .inference import Counts

COUNT_FIELDS = tuple(f.name for f in fields(Counts))


def digest(value):
    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def atomic_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(
            value, stream, ensure_ascii=True, allow_nan=False, separators=(",", ":")
        )
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def run_identity(header, *, phase, tier, repeats, chunk_size, candidate_digest=None):
    return {
        "phase": phase,
        "root_seed": header["root_seed"],
        **{
            key: header[key]
            for key in (
                "configuration_digest",
                "manifest_digest",
                "code_digest",
                "dependency_digest",
            )
        },
        "tier": tier,
        "repeats": repeats,
        "chunk_size": chunk_size,
        "candidate_digest": candidate_digest,
    }


def merge_diagnostic(previous, diagnostic):
    for key in ("refusals", "actual_events"):
        if key in diagnostic:
            counts = Counter(previous.get(key, {}))
            counts.update(diagnostic[key])
            previous[key] = dict(counts)
    for guarantee, values in diagnostic.get("directional", {}).items():
        counts = Counter(previous.setdefault("directional", {}).get(guarantee, {}))
        counts.update(values)
        previous["directional"][guarantee] = dict(counts)
    previous["blocked_reads"] = previous.get("blocked_reads", 0) + diagnostic.get(
        "blocked_reads", 0
    )
    previous["wall_seconds"] = previous.get("wall_seconds", 0.0) + diagnostic.get(
        "wall_seconds", 0.0
    )


def _integer_tree(value):
    if isinstance(value, dict):
        return all(_integer_tree(v) for v in value.values())
    return type(value) is int and value >= 0


class Ledger:
    def __init__(self, identity, manifest):
        self.identity = deepcopy(identity)
        self.identity_digest = digest(identity)
        self.repeats, self.chunk_size = identity["repeats"], identity["chunk_size"]
        if any(type(v) is not int or v <= 0 for v in (self.repeats, self.chunk_size)):
            raise ValueError("invalid chunk partition")
        self.scenarios = {}
        for cell in manifest:
            if cell.scope != "unsupported":
                self.scenarios.setdefault(cell.scenario.id, {})[cell.guarantee] = cell
        self.chunks, self.observations, self.diagnostics = {}, {}, {}

    def chunk_id(self, scenario_id, start, stop):
        return digest([self.identity_digest, scenario_id, start, stop])

    def contains(self, scenario_id, start, stop):
        return self.chunk_id(scenario_id, start, stop) in self.chunks

    @property
    def complete(self):
        return len(self.chunks) == len(self.scenarios) * (
            (self.repeats + self.chunk_size - 1) // self.chunk_size
        )

    def accept(self, result):
        scenario_id = result["scenario_id"]
        cells = self.scenarios.get(scenario_id)
        if cells is None or set(result["counts"]) != {c.id for c in cells.values()}:
            raise ValueError("unknown scenario or incomplete chunk guarantees")
        diagnostic = result["diagnostic"]
        payload = {
            "counts": {
                g: [getattr(result["counts"][c.id], f) for f in COUNT_FIELDS]
                for g, c in cells.items()
            },
            **{
                k: diagnostic[k]
                for k in ("refusals", "blocked_reads", "directional", "actual_events")
                if k in diagnostic
            },
        }
        start, stop = result["start"], result["stop"]
        return self._accept_entry(
            {
                "id": self.chunk_id(scenario_id, start, stop),
                "scenario_id": scenario_id,
                "start": start,
                "stop": stop,
                "payload": payload,
                "payload_digest": digest(payload),
                "wall_seconds": diagnostic["wall_seconds"],
            }
        )

    def _accept_entry(self, entry):
        scenario_id, start, stop = entry["scenario_id"], entry["start"], entry["stop"]
        if (
            scenario_id not in self.scenarios
            or type(start) is not int
            or type(stop) is not int
            or not 0 <= start < stop <= self.repeats
            or start % self.chunk_size
            or stop != min(start + self.chunk_size, self.repeats)
        ):
            raise ValueError("invalid or overlapping chunk range")
        chunk_id = self.chunk_id(scenario_id, start, stop)
        if entry["id"] != chunk_id:
            raise ValueError("chunk identity mismatch")
        payload = entry["payload"]
        if digest(payload) != entry["payload_digest"]:
            raise ValueError("chunk payload digest mismatch")
        if chunk_id in self.chunks:
            if entry["payload_digest"] != self.chunks[chunk_id]["payload_digest"]:
                raise ValueError("conflicting duplicate chunk")
            return False
        cells = self.scenarios[scenario_id]
        if set(payload["counts"]) != set(cells) or not {
            "counts",
            "refusals",
            "blocked_reads",
        } <= set(payload):
            raise ValueError("incomplete chunk payload")
        if set(payload) - {
            "counts",
            "refusals",
            "blocked_reads",
            "directional",
            "actual_events",
        }:
            raise ValueError("unknown statistical payload")
        if not _integer_tree({k: v for k, v in payload.items() if k != "counts"}):
            raise ValueError("diagnostic counters must be nonnegative integers")
        counts = {}
        for guarantee, cell in cells.items():
            values = payload["counts"][guarantee]
            if not isinstance(values, list) or len(values) != len(COUNT_FIELDS):
                raise ValueError("invalid count payload")
            count = Counts(*values)
            count.validate(stop - start, cell.scenario.looks)
            if count.completed != stop - start:
                raise ValueError("unfinished chunks cannot enter the ledger")
            counts[cell.id] = count
        if getattr(next(iter(cells.values())).scenario, "config_version", None):
            directions = payload.get("directional", {})
            if set(directions) != set(cells) or "actual_events" not in payload:
                raise ValueError("R2-02 requires directional and actual-event counters")
            for guarantee, direction in directions.items():
                required = {
                    "positive_trajectories",
                    "negative_trajectories",
                    "both_trajectories",
                    "positive_reads",
                    "negative_reads",
                }
                if set(direction) != required:
                    raise ValueError("incomplete directional counters")
                positive, negative, both = (
                    direction[k]
                    for k in (
                        "positive_trajectories",
                        "negative_trajectories",
                        "both_trajectories",
                    )
                )
                count = counts[cells[guarantee].id]
                if (
                    both > min(positive, negative)
                    or positive + negative - both != count.violations
                    or positive > direction["positive_reads"]
                    or negative > direction["negative_reads"]
                    or direction["positive_reads"] + direction["negative_reads"]
                    > count.reads - count.refused_reads
                ):
                    raise ValueError("inconsistent directional counters")
        wall = entry["wall_seconds"]
        if not isinstance(wall, (int, float)) or not math.isfinite(wall) or wall < 0:
            raise ValueError("invalid runtime diagnostic")
        self.chunks[chunk_id] = entry
        for cell_id, count in counts.items():
            previous = self.observations.setdefault(cell_id, Counts())
            for field in COUNT_FIELDS:
                setattr(
                    previous, field, getattr(previous, field) + getattr(count, field)
                )
        merge_diagnostic(
            self.diagnostics.setdefault(scenario_id, {}),
            {
                **{k: v for k, v in payload.items() if k != "counts"},
                "wall_seconds": wall,
            },
        )
        return True

    def record(self):
        return {
            "schema": "completed-chunks-v1",
            "identity": self.identity,
            "identity_digest": self.identity_digest,
            "chunks": list(self.chunks.values()),
            "aggregates": {k: asdict(v) for k, v in self.observations.items()},
            "diagnostics": self.diagnostics,
        }

    @classmethod
    def restore(cls, record, identity, manifest):
        if record.get("schema") != "completed-chunks-v1":
            raise ValueError(
                "a completed-chunk ledger is required; aggregate-only reports are not resumable"
            )
        if digest(record.get("identity")) != digest(identity) or record.get(
            "identity_digest"
        ) != digest(identity):
            raise ValueError("logical run identity changed")
        ledger = cls(identity, manifest)
        try:
            if not _integer_tree(record["aggregates"]):
                raise ValueError("aggregate counters must be nonnegative integers")
            for entry in record["chunks"]:
                ledger._accept_entry(entry)
            if record["aggregates"] != {
                k: asdict(v) for k, v in ledger.observations.items()
            }:
                raise ValueError("inconsistent aggregate counters")
            statistical = lambda ds: {
                s: {k: v for k, v in d.items() if k != "wall_seconds"}
                for s, d in ds.items()
            }
            if not _integer_tree(statistical(record["diagnostics"])):
                raise ValueError("aggregate diagnostics must be nonnegative integers")
            if statistical(record["diagnostics"]) != statistical(ledger.diagnostics):
                raise ValueError("inconsistent aggregate diagnostics")
        except (KeyError, TypeError) as error:
            raise ValueError("invalid completed-chunk ledger") from error
        return ledger
