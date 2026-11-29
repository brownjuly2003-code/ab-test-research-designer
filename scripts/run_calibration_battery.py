"""Run the approved R2-01 MODELLED/SYNTHETIC calibration battery.

Use the optional requirements-oracle.txt environment. Exit 0=PASS, 1=FAIL,
2=INCONCLUSIVE (also missing dependencies/interrupted execution).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def digest(value):
    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def file_records(paths):
    return [
        {
            "path": p.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
        for p in sorted(paths)
    ]


def header(manifest, tier, repeats, batch_size, stub):
    from scripts.calibration_battery.design import CONFIG_VERSION, ROOT_SEED
    from scripts.calibration_battery.inference import (
        DETECTION_CEILING,
        FAMILY_ALPHA,
        NULL_BOUND,
        TARGET_POWER,
    )
    from scripts.calibration_battery.subjects import policy_inputs

    source_files = [
        Path(__file__),
        *ROOT.glob("scripts/calibration_battery/*.py"),
        *ROOT.glob("app/backend/app/**/*.py"),
    ]
    dependencies = {
        "python": platform.python_version(),
        "packages": {
            name: metadata.version(name) for name in ("numpy", "scipy", "pydantic")
        },
        "locks": file_records(
            [
                ROOT / "app/backend/requirements.txt",
                ROOT / "app/backend/requirements-oracle.txt",
            ]
        ),
    }
    configuration = {
        "version": CONFIG_VERSION,
        "nominal_alpha": 0.05,
        "null_bound": NULL_BOUND,
        "family_alpha": FAMILY_ALPHA,
        "target_power": TARGET_POWER,
        "detection_ceiling": DETECTION_CEILING,
        "tier": tier,
        "replicates": repeats,
        "root_seed": ROOT_SEED,
        "seed_encoding": "SHA256(JSON-ASCII-compact([version,root_seed,scenario_id,zero_based_replicate])); big-endian integer; PCG64",
        "batch_size": batch_size,
        "confidence_interval": "Clopper-Pearson 95%, descriptive, envelope for unknown outcomes",
        "ship_context": {
            "srm_is_srm": False,
            "guardrail_metrics": [],
            "arms": 2,
            "early_fixed_planned_total_multiplier": 2,
            "probability_threshold": 0.95,
            "policies": {
                c.scenario.id: policy_inputs(c.scenario)
                for c in manifest
                if c.scenario.subject == "ship"
            },
        },
    }
    return {
        "evidence_type": "SYNTHETIC_STUB" if stub else "MODELLED/SYNTHETIC",
        "created_at": datetime.now(UTC).isoformat(),
        "root_seed": ROOT_SEED,
        "confirmation_seed_reserved_for_r2_02": 20261118,
        "git_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "code_digest": digest(file_records(source_files)),
        "code_sources": file_records(source_files),
        "configuration_digest": digest(configuration),
        "configuration": configuration,
        "dependency_digest": digest(dependencies),
        "dependencies": dependencies,
        "manifest_digest": digest([c.record() for c in manifest]),
        "scope_counts": dict(Counter(c.scope for c in manifest)),
        "subject_bindings": {
            "kernel": "evidence.stats_kernel.LegacyStatsKernelAdapter.analyze",
            "obf": "stats.sequential.obrien_fleming_boundaries + services.results_service.analyze_results/build_ratio_results_response",
            "msprt": "stats.always_valid.evaluate_always_valid; live effect/variance construction",
            "cuped": "services.live_stats.cuped._build_cuped_block",
            "ship": "services.live_stats.primary comparisons + services.decision_service.synthesize_decision",
        },
    }


def write_report(path, report):
    from scripts.calibration_battery.checkpoint import atomic_write

    atomic_write(path, report)


def positive_integer(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def subject_selection(value):
    from scripts.calibration_battery.design import SUBJECTS

    selected = {name.strip() for name in value.split(",")}
    if not selected <= set(SUBJECTS):
        raise argparse.ArgumentTypeError(
            "choose a nonempty comma-separated list from " + ",".join(SUBJECTS)
        )
    return tuple(name for name in SUBJECTS if name in selected)


def main(argv=None, *, executor=None):
    started = time.monotonic()
    started_at = datetime.now(UTC).isoformat()
    from scripts.calibration_battery.design import SUBJECTS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tier", choices=("smoke", "quick", "standard"), default="smoke"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--batch-size", type=int, choices=range(1, 65), default=32, metavar="1..64"
    )
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, 13),
        default=1,
        help="spawned workers, 1..12",
    )
    parser.add_argument(
        "--chunk-size",
        type=positive_integer,
        default=200,
        help="replicates per work unit (default: 200)",
    )
    parser.add_argument(
        "--subjects",
        type=subject_selection,
        default=SUBJECTS,
        help="comma-separated subjects (default: all)",
    )
    parser.add_argument(
        "--resume", action="store_true", help="resume the ledger in --output"
    )
    parser.add_argument(
        "--cap-seconds",
        type=positive_integer,
        help="wall-clock segment cap, including startup/checkpoint/shutdown",
    )
    args = parser.parse_args(argv)
    for name in (
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[name] = "1"
    try:
        from scripts.calibration_battery.checkpoint import Ledger, run_identity
        from scripts.calibration_battery.design import ROOT_SEED, TIERS, build_manifest
        from scripts.calibration_battery.inference import evaluate
        from scripts.calibration_battery.runner import SegmentPaused, run
    except ImportError as error:
        print(
            f"Calibration dependencies unavailable: {error}. Install app/backend/requirements-oracle.txt.",
            file=sys.stderr,
        )
        return 2

    manifest, repeats = build_manifest(), TIERS[args.tier]
    provenance = header(
        manifest, args.tier, repeats, args.batch_size, executor is not None
    )
    # Batch size is an execution control, never part of the statistical identity.
    identity_header = {
        **provenance,
        "configuration_digest": digest(
            {k: v for k, v in provenance["configuration"].items() if k != "batch_size"}
        ),
    }
    identity_header["dependency_digest"] = digest(
        {
            **provenance["dependencies"],
            "installed": {
                d.metadata["Name"]: d.version for d in metadata.distributions()
            },
        }
    )
    identity = run_identity(
        identity_header,
        phase="r2-01",
        tier=args.tier,
        repeats=repeats,
        chunk_size=args.chunk_size,
    )
    segments = []
    try:
        if args.resume:
            previous = json.loads(args.output.read_text(encoding="utf-8"))
            ledger = Ledger.restore(previous.get("checkpoint", {}), identity, manifest)
            provenance = previous["header"]
            segments = previous["execution"].get("segments", [])
        else:
            ledger = Ledger(identity, manifest)
    except (ValueError, OSError) as failure:
        print(f"Resume rejected: {failure}", file=sys.stderr)
        return 2
    observations, diagnostics = ledger.observations, ledger.diagnostics
    status, error = "running", None
    deadline = started + args.cap_seconds if args.cap_seconds else None
    reserve = min(60, max(0.2, args.cap_seconds * 0.2)) if args.cap_seconds else 1

    def checkpoint():
        report = evaluate(manifest, observations, repeats)
        if status != "complete" and report["verdict"] == "PASS":
            report.update(verdict="INCONCLUSIVE", exit_code=2)
        if status != "complete":
            for row in report["rows"]:
                if row["verdict"] == "PASS":
                    row["verdict"] = "INCONCLUSIVE"
        completed_by_scenario = {}
        for cell in manifest:
            if cell.id in observations:
                completed_by_scenario[cell.scenario.id] = max(
                    completed_by_scenario.get(cell.scenario.id, 0),
                    observations[cell.id].completed,
                )
        report["header"] = provenance
        report["execution"] = {
            "status": status,
            "error": error,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "workers": args.workers,
            "chunk_size": args.chunk_size,
            "subjects": list(args.subjects),
            "completed_replicates": sum(completed_by_scenario.values()),
            "scenario_diagnostics": diagnostics,
        }
        elapsed = time.monotonic() - started
        segment = {
            "started_at": started_at,
            "ended_at": datetime.now(UTC).isoformat() if status != "running" else None,
            "elapsed_seconds": elapsed,
            "cap_seconds": args.cap_seconds,
            "status": status,
        }
        report["execution"].update(
            segments=[*segments, segment],
            cumulative_wall_seconds=sum(s["elapsed_seconds"] for s in segments)
            + elapsed,
        )
        report["checkpoint"] = ledger.record()
        write_report(args.output, report)
        return report

    checkpoint()  # Freeze all families/scope in a durable artifact before any subject runs.
    try:
        (executor or run)(
            manifest,
            repeats,
            observations,
            diagnostics,
            batch_size=args.batch_size,
            root_seed=ROOT_SEED,
            checkpoint=checkpoint,
            workers=args.workers,
            chunk_size=args.chunk_size,
            subjects=args.subjects,
            ledger=ledger,
            deadline=deadline,
            shutdown_reserve=reserve,
        )
        status = "complete"
    except SegmentPaused as failure:
        status, error = "paused", str(failure)
    except KeyboardInterrupt:
        status = "paused" if deadline else "interrupted"
    except Exception as failure:
        status, error = (
            "paused" if deadline else "error",
            f"{type(failure).__name__}: {failure}",
        )
        print(error, file=sys.stderr)
    report = checkpoint()
    print("family | working cells | PASS | FAIL | INCONCLUSIVE")
    for family, size in report["families"].items():
        counts = Counter(
            r["verdict"]
            for r in report["rows"]
            if r["family"] == family and r["scope"] == "working"
        )
        print(
            f"{family} | {size} | {counts['PASS']} | {counts['FAIL']} | {counts['INCONCLUSIVE']}"
        )
    print(f"{report['verdict']} (exit {report['exit_code']}); {args.output}")
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
