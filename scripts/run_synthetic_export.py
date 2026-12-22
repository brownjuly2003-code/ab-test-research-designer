"""Run the constructed binary example and export verified local bindings."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Literal, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.backend.app.evidence._common import load_ijson_object

ExampleName = Literal["synthetic", "synthetic-guardrails"]
SYNTHETIC_HOLD_RATIONALE = (
    "SIMULATED / MODELLED: defer rollout pending denominator review "
    "and guardrail evidence; this binary example is not a full experiment decision."
)
GUARDRAIL_HOLD_RATIONALE = (
    "SIMULATED / MODELLED: defer rollout pending denominator review; "
    "this modelled guardrail example is not a full experiment decision."
)
# ABX ``actorRef`` grammar (common.schema.json); always used with ``fullmatch``.
EXPORT_OWNER_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,127}")


def check_export_owner(value: object) -> str:
    """Return ``value`` if it is an ``actorRef``; otherwise raise ``ValueError``."""

    if not isinstance(value, str) or EXPORT_OWNER_PATTERN.fullmatch(value) is None:
        raise ValueError(
            "export_owner must match the actorRef grammar "
            f"^[A-Za-z][A-Za-z0-9_.-]{{0,127}}$: {value!r}"
        )
    return value


def render_export_owner_line(export_owner: str) -> str:
    """The ``review.md`` owner line, newline included."""

    return f"Export owner: `{export_owner}`, declared in the unsigned `report.json`.\n"


def _owner_block(export_owner: str | None) -> str:
    if export_owner is None:
        return ""
    return render_export_owner_line(export_owner) + "\n"


def _run_cli(arguments: list[str], environment: dict[str, str]) -> dict[str, Any]:
    completed = subprocess.run(
        [sys.executable, "-m", "app.backend.app.evidence.cli", *arguments],
        cwd=ROOT, env=environment, capture_output=True, text=True,
        encoding="utf-8", timeout=60, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{arguments[0]} failed ({completed.returncode}): "
            + (completed.stdout.strip() or completed.stderr.strip())
        )
    result = json.loads(completed.stdout)
    if not isinstance(result, dict) or result.get("valid") is not True:
        raise RuntimeError(f"{arguments[0]} did not return valid: true")
    return cast(dict[str, Any], result)


def _verify_archive(archive: Path) -> dict[str, Any]:
    # The CLI's strict offline policy is verify_bundle's default. Reuse the
    # verifier for both archives and the two mappings in this process.
    from app.backend.app.evidence.abx import verify_bundle

    result = verify_bundle(archive)
    if result.get("valid") is not True:
        raise ValueError(f"{archive.name} failed offline verification: {result.get('errors')}")
    return result


def analysis_guardrails(archive: Path) -> list[dict[str, Any]]:
    """Read recorded guardrail verdicts from a verified analysis bundle.

    Items follow the run's ``estimate_ids`` order. Values come from each
    estimate's ``trialmark.guardrail`` extension and are never recomputed.
    """

    with zipfile.ZipFile(archive) as bundle:
        run = load_ijson_object(bundle.read("run/run.json"))
        estimate_ids = run.get("estimate_ids")
        if not isinstance(estimate_ids, list):
            raise ValueError("analysis run is missing estimate_ids")
        items: list[dict[str, Any]] = []
        for estimate_id in estimate_ids:
            if not isinstance(estimate_id, str):
                raise ValueError("analysis run estimate_ids must be strings")
            document = load_ijson_object(bundle.read(f"estimates/{estimate_id}.json"))
            extensions = document.get("extensions")
            if not isinstance(extensions, dict):
                continue
            recorded = extensions.get("trialmark.guardrail")
            if not isinstance(recorded, dict):
                continue
            lineage = document.get("lineage")
            metric = lineage.get("metric") if isinstance(lineage, dict) else None
            metric_id = metric.get("metric_id") if isinstance(metric, dict) else None
            if not isinstance(metric_id, str):
                raise ValueError("guardrail estimate is missing a metric_id")
            try:
                items.append(
                    {
                        "metric_id": metric_id,
                        "code": recorded["code"],
                        "status": recorded["status"],
                        "bound": recorded["bound"],
                        "threshold": recorded["threshold"],
                    }
                )
            except KeyError as error:
                raise ValueError(f"guardrail estimate is missing {error}") from None
        return items


def render_guardrail_review_section(guardrails: list[dict[str, Any]]) -> str:
    """Deterministic ``review.md`` section for recorded guardrail verdicts."""

    if not guardrails:
        return ""
    lines = ["## Guardrails", ""]
    lines.extend(_guardrail_review_line(item) for item in guardrails)
    return "\n".join(lines) + "\n"


def _guardrail_review_line(item: dict[str, Any]) -> str:
    return (
        f"- `{item['code']}` (`{item['metric_id']}`): "
        f"status={item['status']}, "
        f"bound={json.dumps(item['bound'])}, "
        f"threshold={json.dumps(item['threshold'])}"
    )


def render_guardrail_hold_review(
    review: dict[str, Any],
    guardrails: list[dict[str, Any]],
    *,
    export_owner: str | None = None,
) -> str:
    """Deterministic modelled hold ``review.md`` for a guardrail analysis bundle."""

    analysis_line = f"- [Analysis](synthetic.tmk): `{review['analysis_bundle_id']}`\n"
    decision_line = f"- [Hold decision](decision.tmk): `{review['decision_bundle_id']}`\n"
    mappings = (
        "- [OpenLineage](openlineage.json) and [RO-Crate](ro-crate-metadata.json) "
        "export the hold decision bundle.\n\n"
    )
    section = render_guardrail_review_section(guardrails)
    return (
        "# Synthetic hold review\n\n"
        "SIMULATED / MODELLED. The reviewer and decision are constructed.\n\n"
        "Verdict: **hold**. Defer rollout pending denominator review.\n"
        "This modelled guardrail example is not a full experiment decision or rollout approval.\n\n"
        f"{_owner_block(export_owner)}"
        f"{analysis_line}"
        f"{decision_line}"
        f"{mappings}"
        f"{section}"
        "\n"
        "The unsigned decision statement cites the analysis bundle. Offline verification\n"
        "checks integrity and lineage; it does not authenticate a real reviewer or establish\n"
        "source semantics.\n"
    )


def _hold_rationale(example: ExampleName) -> str:
    if example == "synthetic":
        return SYNTHETIC_HOLD_RATIONALE
    return GUARDRAIL_HOLD_RATIONALE


def render_synthetic_hold_review(
    review: dict[str, Any],
    *,
    export_owner: str | None = None,
) -> str:
    """Deterministic modelled hold ``review.md`` for the single-metric example."""

    analysis_line = f"- [Analysis](synthetic.tmk): `{review['analysis_bundle_id']}`\n"
    decision_line = f"- [Hold decision](decision.tmk): `{review['decision_bundle_id']}`\n"
    mappings = (
        "- [OpenLineage](openlineage.json) and [RO-Crate](ro-crate-metadata.json) "
        "export the hold decision bundle.\n\n"
    )
    return (
        "# Synthetic hold review\n\n"
        "SIMULATED / MODELLED. The reviewer and decision are constructed.\n\n"
        "Verdict: **hold**. Defer rollout pending denominator review and guardrail evidence.\n"
        "This single-metric example is not a full experiment decision or rollout approval.\n\n"
        f"{_owner_block(export_owner)}"
        f"{analysis_line}"
        f"{decision_line}"
        f"{mappings}"
        "The unsigned decision statement cites the analysis bundle. Offline verification\n"
        "checks integrity and lineage; it does not authenticate a real reviewer, establish\n"
        "source semantics, or supply missing guardrail metrics.\n"
    )


def _write_review_md(
    output_dir: Path,
    *,
    review: dict[str, Any],
    guardrails: list[dict[str, Any]],
    export_owner: str | None,
) -> None:
    if guardrails:
        text = render_guardrail_hold_review(review, guardrails, export_owner=export_owner)
    else:
        text = render_synthetic_hold_review(review, export_owner=export_owner)
    (output_dir / "review.md").write_text(text, encoding="utf-8", newline="\n")


def run_export(
    output_dir: Path,
    *,
    modelled_hold_review: bool = False,
    example: ExampleName = "synthetic",
    export_owner: str | None = None,
) -> dict[str, Any]:
    if example not in {"synthetic", "synthetic-guardrails"}:
        raise ValueError(f"unsupported synthetic example: {example}")
    if export_owner is not None:
        check_export_owner(export_owner)
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=False)
    environment = os.environ.copy()
    database = output_dir / "workspace.sqlite3"
    environment["AB_ENV"] = "development"
    environment["AB_DB_PATH"] = str(database)
    environment["AB_DATABASE_URL"] = "sqlite:///" + database.as_posix()
    archive = output_dir / "synthetic.tmk"
    example_dir = ROOT / "examples" / example
    inputs = [
        "--protocol", str(example_dir / "protocol.yaml"),
        "--source", str(example_dir / "aggregate.csv"),
    ]
    _run_cli(["source", "validate", *inputs], environment)
    analysis = _run_cli(
        [
            "run", *inputs, "--actor", "simulation-operator",
            "--artifact-root", str(output_dir / "artifacts"), "--out", str(archive),
        ],
        environment,
    )
    _verify_archive(archive)
    guardrails = analysis_guardrails(archive)
    artifact_names = ["synthetic.tmk", "openlineage.json", "ro-crate-metadata.json"]
    review: dict[str, Any] | None = None
    if modelled_hold_review:
        archive = output_dir / "decision.tmk"
        _run_cli(
            [
                "decide", "--run", analysis["run_id"], "--verdict", "hold",
                "--rationale", _hold_rationale(example),
                "--actor", "simulation-reviewer",
                "--artifact-root", str(output_dir / "artifacts"), "--out", str(archive),
            ],
            environment,
        )
        decision = _verify_archive(archive)
        review = {
            "verdict": "hold",
            "analysis_bundle_id": analysis["bundle_id"],
            "decision_bundle_id": decision["bundle_id"],
            "decision_archive": "decision.tmk",
        }
        artifact_names.extend(["decision.tmk", "review.md"])
    from app.backend.app.evidence.interop import export_openlineage, export_ro_crate

    for name, export in (("openlineage.json", export_openlineage), ("ro-crate-metadata.json", export_ro_crate)):
        payload = export(archive)
        with (output_dir / name).open("xb") as stream:
            stream.write(payload)
    if review is not None:
        _write_review_md(
            output_dir, review=review, guardrails=guardrails, export_owner=export_owner,
        )
    report: dict[str, Any] = {
        "valid": True,
        "evidence_kind": "SIMULATED / MODELLED",
        "scope": "Local synthetic export; not adoption evidence or rollout approval.",
        "artifacts": {
            name: hashlib.sha256((output_dir / name).read_bytes()).hexdigest()
            for name in artifact_names
        },
    }
    if review is not None:
        report["review"] = review
    if guardrails:
        report["guardrails"] = guardrails
    if export_owner is not None:
        report["export_owner"] = export_owner
    (output_dir / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--example", choices=("synthetic", "synthetic-guardrails"), default="synthetic",
        help="Constructed example to export (default: synthetic).",
    )
    parser.add_argument(
        "--modelled-hold-review", action="store_true",
        help="Record a fictional hold decision and export its verified bundle.",
    )
    parser.add_argument(
        "--export-owner", default=None,
        help="Declare an export owner (ABX actorRef) in the unsigned report.json.",
    )
    args = parser.parse_args()
    try:
        report = run_export(
            args.output_dir,
            modelled_hold_review=args.modelled_hold_review,
            example=cast(ExampleName, args.example),
            export_owner=args.export_owner,
        )
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
