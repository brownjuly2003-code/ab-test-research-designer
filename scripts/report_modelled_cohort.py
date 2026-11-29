"""Render the synthetic participant cohort without writing real pilot records."""

from __future__ import annotations

import argparse
import hashlib
import statistics
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/simulations/participant-cohort.json"
REPORT = ROOT / "docs/simulations/participant-report.md"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SyntheticInput(StrictModel):
    control_users: int = Field(gt=0)
    control_conversions: int = Field(ge=0)
    treatment_users: int = Field(gt=0)
    treatment_conversions: int = Field(ge=0)
    semantics: Literal["unique_converted_assigned_users", "orders_per_visitor"]


class Participant(StrictModel):
    id: str = Field(min_length=1)
    role: str
    source_section: str
    synthetic_input: SyntheticInput
    bundle_count: int = Field(ge=0)
    preparation_seconds: int | None = Field(ge=0)
    time_to_bundle_seconds: int | None = Field(ge=0)
    preparation_help: bool
    reviewed_same_bundle: bool
    new_test: bool
    followup: str
    blocker: str

    @model_validator(mode="after")
    def consistent_outcome(self) -> Participant:
        if self.bundle_count == 0 and (
            self.reviewed_same_bundle or self.time_to_bundle_seconds is not None
        ):
            raise ValueError("A missing bundle cannot have a review or completion time")
        return self


class Cohort(StrictModel):
    schema_version: Literal["1"]
    evidence_kind: Literal["SIMULATED / MODELLED"]
    provenance: str
    assumptions: list[str]
    participants: list[Participant] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_participants(self) -> Cohort:
        ids = [item.id for item in self.participants]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate scenario participant")
        return self


def load_cohort(path: Path) -> Cohort:
    return Cohort.model_validate_json(path.read_text(encoding="utf-8"))


def render_report(cohort: Cohort) -> str:
    participants = cohort.participants
    total = len(participants)
    times = [p.time_to_bundle_seconds for p in participants if p.time_to_bundle_seconds is not None]
    digest = hashlib.sha256(cohort.model_dump_json().encode("utf-8")).hexdigest()
    lines = [
        "# Modelled participant report", "", cohort.evidence_kind, "",
        "Scenario arithmetic only; not a real-world Gate 3 verdict or adoption measurement.",
        "No commands or bundle verification are implied by modelled completion counts.", "",
        f"Source digest (validated model JSON, SHA-256): `{digest}`", "",
        f"Provenance: {cohort.provenance}", "", "## Assumptions", "",
        *(f"- {assumption}" for assumption in cohort.assumptions), "",
        "## Scenario outcomes", "", "| Indicator | Participants / cohort |",
        "| --- | --- |",
        f"| Bundle obtained | {sum(p.bundle_count > 0 for p in participants)}/{total} |",
        f"| Returned to review the same bundle | {sum(p.reviewed_same_bundle for p in participants)}/{total} |",
        f"| Started a new test | {sum(p.new_test for p in participants)}/{total} |",
        f"| Known time to bundle | {len(times)}/{total} |", "",
        f"Modelled bundle census: {sum(p.bundle_count for p in participants)}; actual artifacts: not recorded.",
        f"Median time to bundle: {statistics.median(times) if times else 'unknown'}"
        + (" seconds." if times else "; missing timings are not zero."), "",
        "No pass/fail threshold is imposed on these three constructed scenarios.",
        "They identify engineering cases; their proportions do not estimate a population.", "",
        "## Follow-up and barriers", "",
    ]
    for participant in participants:
        lines.extend([
            f"### {participant.id} ({participant.role})", "",
            f"Source section: {participant.source_section}", "",
            participant.followup, "", f"Barrier: {participant.blocker}", "",
        ])
    lines.extend([
        "## Engineering follow-up", "",
        "1. Supply a synthetic preparation and reviewer guide: explicit metric semantics, protocol help, and an explanation that verification does not approve rollout.",
        "2. Exercise the orders-versus-users trap: plausible counts alone cannot establish a binary outcome definition.",
        "3. Keep automated export and links to the full experiment decision as a separate platform integration candidate; the binary profile now covers guardrail metrics (`docs/specs/guardrail-metrics.md`) but not revenue, and a synthetic export can declare an unsigned owner (`docs/specs/export-ownership.md`).", "",
        "Reproduce: `python scripts/report_modelled_cohort.py --check`.", "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = render_report(load_cohort(SOURCE))
    if args.check:
        if not REPORT.exists() or REPORT.read_text(encoding="utf-8") != report:
            print("Modelled cohort report is missing or stale")
            return 1
        print("Modelled cohort report matches validated source")
    else:
        print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
