from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.report_modelled_cohort import load_cohort, render_report

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "docs/simulations/participant-cohort.json"


def test_modelled_outcomes_do_not_turn_review_into_new_test_or_unknown_time_into_zero():
    cohort = load_cohort(SOURCE)
    report = render_report(cohort)
    assert "| Bundle obtained | 2/3 |" in report
    assert "| Returned to review the same bundle | 1/3 |" in report
    assert "| Started a new test | 0/3 |" in report
    assert "| Known time to bundle | 0/3 |" in report
    assert "Median time to bundle: unknown" in report
    assert "SIMULATED / MODELLED" in report
    assert "not a real-world Gate 3 verdict" in report
    assert render_report(cohort) == report


@pytest.mark.parametrize("mutation", ["label", "duplicate", "unknown_field", "negative_time"])
def test_invalid_scenario_records_are_rejected(tmp_path, mutation):
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    if mutation == "label":
        data["evidence_kind"] = "observed"
    elif mutation == "duplicate":
        data["participants"][1]["id"] = data["participants"][0]["id"]
    elif mutation == "unknown_field":
        data["participants"][0]["observed_customer"] = True
    else:
        data["participants"][0]["time_to_bundle_seconds"] = -1
    path = tmp_path / "cohort.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_cohort(path)


def test_committed_report_matches_source():
    assert (ROOT / "docs/simulations/participant-report.md").read_text(
        encoding="utf-8"
    ) == render_report(load_cohort(SOURCE))
