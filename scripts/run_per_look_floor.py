"""R2-02 MODELLED/SYNTHETIC derivation/confirmation, one bounded segment per night.

Exit codes describe the global battery: 0 PASS, 1 FAIL, 2 INCONCLUSIVE.
floor_status/floor_confirmation are separate; a nightly pause always exits 2.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def cap_seconds(value):
    number = float(value)
    if not math.isfinite(number) or not 0 < number <= 36000:
        raise argparse.ArgumentTypeError(
            "cap must be positive and at most 36000 seconds"
        )
    return number


def provenance(manifest, tier, root_seed):
    from scripts.calibration_battery.checkpoint import digest
    from scripts.calibration_battery.floor_design import TIERS, configuration
    from scripts.run_calibration_battery import file_records, header

    result = header(manifest, tier, TIERS[tier], 32, False)
    config = configuration()
    result.update(
        configuration=config,
        configuration_digest=digest(config),
        root_seed=root_seed,
        manifest=[c.record() for c in manifest],
    )
    sources = [*result["code_sources"], *file_records([Path(__file__)])]
    dependencies = {
        **result["dependencies"],
        "packages": {d.metadata["Name"]: d.version for d in metadata.distributions()},
    }
    result.update(
        code_sources=sources,
        code_digest=digest(sources),
        dependencies=dependencies,
        dependency_digest=digest(dependencies),
    )
    result["subject_bindings"] = {
        "obf": "SubjectRunner.read -> obrien_fleming_boundaries; returned rounded z boundaries",
        "msprt": "SubjectRunner._effect_variance -> evaluate_always_valid; plugin; mixture_variance=(0.2*population_SD)^2",
        "fixed_horizon": {
            "live_branch": "app/backend/app/services/live_stats/primary.py::_build_sequential_block",
            "binary": "primary._binary_comparison -> results_service.analyze_results -> results.binary._analyze_binary",
            "continuous": "primary._continuous_comparison -> results_service.analyze_results -> results.continuous._analyze_continuous -> _continuous_t_response",
            "ratio": "primary._build_ratio_comparison -> stats.ratio.compare_ratios -> results.ratio.build_ratio_results_response",
            "event": "returned analysis.is_significant; no policy or Bayesian filtering",
        },
    }
    return result


def load_candidates(path, current_header, manifest):
    from scripts.calibration_battery.checkpoint import Ledger, run_identity
    from scripts.calibration_battery.floor_design import ROOTS
    from scripts.calibration_battery.floors import derive
    from scripts.calibration_battery.inference import evaluate

    previous = json.loads(path.read_text(encoding="utf-8"))
    expected = run_identity(
        {**current_header, "root_seed": ROOTS["derivation"]},
        phase="derivation",
        tier="standard",
        repeats=100_000,
        chunk_size=200,
    )
    ledger = Ledger.restore(previous.get("checkpoint", {}), expected, manifest)
    if (
        not ledger.complete
        or previous["execution"]["status"] != "complete"
        or previous["header"]["evidence_type"] != "MODELLED/SYNTHETIC"
    ):
        raise ValueError("confirmation requires a completed standard derivation")
    report = evaluate(manifest, ledger.observations, 100_000)
    frozen = derive(report)
    if previous.get("candidate_floors") != frozen:
        raise ValueError("candidate floors changed after derivation")
    return frozen, report


def main(argv=None):
    started = time.monotonic()
    started_at = datetime.now(UTC).isoformat()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phase", choices=("derivation", "confirmation"), required=True
    )
    parser.add_argument(
        "--tier", choices=("smoke", "quick", "standard"), default="smoke"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--candidates",
        type=Path,
        help="completed standard derivation report, frozen before confirmation",
    )
    parser.add_argument(
        "--root-seed",
        type=int,
        help="standard roots are fixed; smoke/quick default to 31/32",
    )
    parser.add_argument(
        "--workers", type=int, choices=range(1, 13), default=12, metavar="1..12"
    )
    parser.add_argument(
        "--batch-size", type=int, choices=range(1, 65), default=32, metavar="1..64"
    )
    parser.add_argument("--cap-seconds", type=cap_seconds, default=36000)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    for name in (
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[name] = "1"
    from scripts.calibration_battery.checkpoint import (
        Ledger,
        atomic_write,
        run_identity,
    )
    from scripts.calibration_battery.floor_design import ROOTS, TIERS, build_manifest
    from scripts.calibration_battery.floor_subjects import FloorSubjectRunner
    from scripts.calibration_battery.floors import confirm, derive
    from scripts.calibration_battery.inference import evaluate
    from scripts.calibration_battery.runner import SegmentPaused, run

    root_seed = (
        args.root_seed
        if args.root_seed is not None
        else ROOTS[args.phase]
        if args.tier == "standard"
        else 31
        if args.phase == "derivation"
        else 32
    )
    if (
        args.tier == "standard"
        and root_seed != ROOTS[args.phase]
        or args.tier != "standard"
        and root_seed in ROOTS.values()
    ):
        parser.error("reserved roots are exclusively for their standard phase")
    if args.phase == "confirmation" and args.candidates is None:
        parser.error(
            "confirmation requires --candidates from completed standard derivation"
        )
    if args.phase == "derivation" and args.candidates:
        parser.error("--candidates applies only to confirmation")
    if args.candidates and args.candidates.resolve() == args.output.resolve():
        parser.error("confirmation output must not overwrite derivation")
    manifest, repeats = build_manifest(), TIERS[args.tier]
    current_header = provenance(manifest, args.tier, root_seed)
    current_header["phase"] = args.phase
    frozen = derivation_report = None
    segments = []
    try:
        if args.candidates:
            frozen, derivation_report = load_candidates(
                args.candidates, current_header, manifest
            )
        identity = run_identity(
            current_header,
            phase=args.phase,
            tier=args.tier,
            repeats=repeats,
            chunk_size=200,
            candidate_digest=frozen["digest"] if frozen else None,
        )
        if args.resume:
            previous = json.loads(args.output.read_text(encoding="utf-8"))
            ledger = Ledger.restore(previous.get("checkpoint", {}), identity, manifest)
            segments = previous["execution"]["segments"]
            if ledger.complete and previous["execution"]["status"] == "complete":
                print(f"Logical run already complete; {args.output}")
                return previous["exit_code"]
            current_header = previous["header"]
        else:
            if args.output.exists():
                raise ValueError(
                    "output already exists; use --resume with the frozen logical run"
                )
            ledger = Ledger(identity, manifest)
    except (OSError, ValueError, KeyError) as error:
        print(f"Run rejected before sampling: {error}", file=sys.stderr)
        return 2

    status, error = "running", None
    deadline = started + args.cap_seconds
    reserve = min(60, max(0.2, args.cap_seconds * 0.2))

    def checkpoint():
        report = evaluate(manifest, ledger.observations, repeats)
        complete = status == "complete" and ledger.complete
        if not complete:
            if report["verdict"] == "PASS":
                report.update(verdict="INCONCLUSIVE", exit_code=2)
            for row in report["rows"]:
                if row["verdict"] == "PASS":
                    row["verdict"] = "INCONCLUSIVE"
        if args.phase == "derivation":
            candidates = derive(report, complete=complete, tier=args.tier)
            report.update(
                candidate_floors=candidates,
                floor_status=candidates["status"],
                floor_confirmation=None,
            )
        else:
            confirmation = confirm(
                report, frozen, derivation_report, complete=complete, tier=args.tier
            )
            report.update(
                candidate_floors=frozen,
                floor_status=confirmation["status"],
                floor_confirmation=confirmation,
            )
        elapsed = time.monotonic() - started
        segment = {
            "started_at": started_at,
            "ended_at": datetime.now(UTC).isoformat() if status != "running" else None,
            "elapsed_seconds": elapsed,
            "cap_seconds": args.cap_seconds,
            "status": status,
            "workers": args.workers,
            "batch_size": args.batch_size,
        }
        completed = sum(
            next(iter(cells.values())).id in ledger.observations
            and ledger.observations[next(iter(cells.values())).id].completed
            for cells in ledger.scenarios.values()
        )
        report.update(
            header=current_header,
            checkpoint=ledger.record(),
            execution={
                "status": status,
                "error": error,
                "segments": [*segments, segment],
                "elapsed_seconds": elapsed,
                "cumulative_wall_seconds": sum(s["elapsed_seconds"] for s in segments)
                + elapsed,
                "completed_replicates": completed,
                "completed_chunks": len(ledger.chunks),
                "workers": args.workers,
                "chunk_size": 200,
                "batch_size": args.batch_size,
                "scenario_diagnostics": ledger.diagnostics,
                "directional_counts": "positive/negative trajectories may overlap; both_trajectories records overlap; signs are treatment minus control",
                "actual_events": "sums per scheduled read over completed trajectories; not expected-event admission thresholds",
            },
        )
        if status == "paused":
            report["exit_code"] = 2
        atomic_write(args.output, report)
        return report

    checkpoint()  # Includes immutable manifest/identity/candidates before any draw.
    try:
        run(
            manifest,
            repeats,
            ledger.observations,
            ledger.diagnostics,
            ledger=ledger,
            root_seed=root_seed,
            workers=args.workers,
            chunk_size=200,
            batch_size=args.batch_size,
            subject_runner=FloorSubjectRunner(),
            checkpoint=checkpoint,
            deadline=deadline,
            shutdown_reserve=reserve,
        )
        status = "complete" if ledger.complete else "paused"
    except (KeyboardInterrupt, SegmentPaused) as failure:
        status, error = "paused", type(failure).__name__
    except Exception as failure:
        status, error = "paused", f"{type(failure).__name__}: {failure}"
        print(error, file=sys.stderr)
    report = checkpoint()
    print(
        f"{status}; global={report['verdict']}; floor={report['floor_status']}; "
        f"chunks={len(ledger.chunks)}; segment_wall_seconds={time.monotonic() - started:.3f}; {args.output}"
    )
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
