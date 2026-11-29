"""Finite-grid selection and independent confirmation, separate from Holm verdicts."""

from collections import defaultdict
from copy import deepcopy

from .checkpoint import digest
from .floor_design import CONFIG_VERSION, DOMAIN, GRID, build_manifest


def _groups(report):
    rows = report["rows"]
    fixed = any(r["scenario"]["subject"] == "fixed_horizon" for r in rows)
    manifest = build_manifest(include_fixed=fixed)
    if len(rows) != len(manifest) or {r["id"] for r in rows} != {
        c.id for c in manifest
    }:
        raise ValueError("floor decisions require the entire frozen inventory")
    groups = defaultdict(list)
    for row in rows:
        s = row["scenario"]
        groups[s["subject"], s["class"], s["band"]].append(row)
    return groups


def _eligible(row, *, buffer=False):
    return (
        row["verdict"] == "PASS"
        and row["completed_replicates"] == 100_000
        and row["rate_denominator"] == 100_000
        and row["missing_replicates"] == 0
        and row["refused_reads"] == 0
        and row["evaluated_reads"] == row["required_reads"]
        and (not buffer or row["violation_count_bounds"][1] <= 5400)
    )


def derive(report, *, complete=True, tier="standard"):
    allowed = complete and tier == "standard"
    floors = []
    for (subject, outcome_class, band), rows in _groups(report).items():
        sizes = sorted({r["scenario"]["first_read"] for r in rows})
        candidates = (
            [
                g
                for g in sizes
                if all(
                    _eligible(r, buffer=True)
                    for r in rows
                    if r["scenario"]["first_read"] >= g
                )
            ]
            if allowed
            else []
        )
        value = min(candidates) if candidates else None
        floors.append(
            {
                "subject": subject,
                "class": outcome_class,
                "band": band,
                "floor": value,
                "status": "CANDIDATE"
                if value
                else "NO_FLOOR_IN_TESTED_RANGE"
                if allowed
                else "INCONCLUSIVE",
                "tested_sizes": sizes,
                "tested_sizes_at_or_above": [
                    g for g in sizes if value is not None and g >= value
                ],
                "top_point_only": value == sizes[-1],
                "no_lower_point_tested": value == sizes[0],
                "expected_events_per_arm": {
                    "successes": value * 0.01,
                    "failures": value * 0.99,
                }
                if value and outcome_class == "binary_rare"
                else None,
                "distributions": [
                    d for d, (c, _) in GRID.items() if c == outcome_class
                ],
                "schedules": [1] if subject == "fixed_horizon" else [1, 5, 20],
                "domain": CONFIG_VERSION,
                "confirmed": False,
            }
        )
    frozen = {
        "status": "CANDIDATES_FROZEN" if allowed else "INCONCLUSIVE",
        "floors": floors,
        "domain": deepcopy(DOMAIN),
        "buffer": {"maximum_violations": 5400, "denominator": 100_000},
    }
    return {**frozen, "digest": digest(frozen)}


def confirm(report, frozen, derivation_report, *, complete=True, tier="standard"):
    if digest({k: v for k, v in frozen.items() if k != "digest"}) != frozen["digest"]:
        raise ValueError("frozen candidate digest mismatch")
    if frozen != derive(derivation_report):
        raise ValueError("candidates differ from the frozen derivation")
    groups = _groups(report)
    previous = {r["id"]: r for r in derivation_report["rows"]}
    floors, comparisons = [], []
    allowed = complete and tier == "standard"
    for candidate in frozen["floors"]:
        f = deepcopy(candidate)
        rows = groups[f["subject"], f["class"], f["band"]]
        value = f["floor"]
        above = [
            r
            for r in rows
            if value is not None and r["scenario"]["first_read"] >= value
        ]
        if not allowed:
            f["status"] = "INCONCLUSIVE"
        elif value is None:
            f["status"] = "NO_FLOOR_IN_TESTED_RANGE"
        elif all(_eligible(r) for r in above):
            f["status"], f["confirmed"] = "CONFIRMED", True
        else:
            f["status"] = (
                "FAILED"
                if any(r["verdict"] == "FAIL" for r in above)
                else "INCONCLUSIVE"
            )
        floors.append(f)
        for row in rows:
            comparisons.append(
                {
                    "id": row["id"],
                    "subject": f["subject"],
                    "class": f["class"],
                    "band": f["band"],
                    "first_read": row["scenario"]["first_read"],
                    "floor": value,
                    "position": "NO_FLOOR"
                    if value is None
                    else "m >= F"
                    if row["scenario"]["first_read"] >= value
                    else "m < F",
                    "derivation": previous[row["id"]],
                    "confirmation": row,
                }
            )
    statuses = {f["status"] for f in floors}
    status = (
        "INCONCLUSIVE"
        if not allowed
        else "CONFIRMED"
        if statuses == {"CONFIRMED"}
        else "FAILED"
        if "FAILED" in statuses
        else "INCONCLUSIVE"
    )
    return {
        "status": status,
        "floors": floors,
        "candidate_digest": frozen["digest"],
        "comparison_rows": comparisons,
        "holdout_consumed": allowed,
        "requires_new_proposal_and_holdout": allowed
        and any(f["floor"] is not None and not f["confirmed"] for f in floors),
    }
