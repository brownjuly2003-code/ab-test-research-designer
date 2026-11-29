"""Export independent statsmodels outputs on the published 1954 Salk counts.

Run from the repository root with the pinned oracle Python. No project imports,
network access, scan files or published-analysis reproduction are involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = Path("app/backend/tests/fixtures/statistical_oracle/salk_1954_binary.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    thread_environment = dict.fromkeys(
        (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
        ), "1",
    )
    os.environ.update(thread_environment)

    from statsmodels.stats.proportion import (
        confint_proportions_2indep,
        proportions_ztest,
    )

    inputs = {
        "treatment": {"intervention_id": "vaccinated", "conversions": 33, "users": 200745},
        "control": {"intervention_id": "placebo", "conversions": 115, "users": 201229},
    }
    # Keep these calls identical to the approved reference specification.
    statistic, p_value = proportions_ztest(
        [33, 115], [200745, 201229], value=0, alternative="two-sided", prop_var=False,
    )
    lower, upper = confint_proportions_2indep(
        33, 200745, 115, 201229, method="newcomb", compare="diff", alpha=.05, correction=False,
    )
    expected = {
        "control_rate": 115 / 201229,
        "treatment_rate": 33 / 200745,
        "effect": 33 / 200745 - 115 / 201229,
        "test_statistic": float(statistic),
        "p_value": float(p_value),
        "interval_lower": float(lower),
        "interval_upper": float(upper),
    }
    tolerances = {}
    for field in expected:
        if field == "test_statistic":
            absolute, rationale = 5.1e-5, "Kernel z rounded to four decimal places; half-unit plus margin."
        elif field == "p_value":
            absolute, rationale = 5.1e-7, "Kernel p rounded to six decimals; weak alone for this tiny p."
        else:
            absolute, rationale = 5.1e-7, "Kernel percentages rounded to four decimals then divided by 100."
        tolerances[field] = {"absolute": format(absolute, ".17g"), "relative": "0", "rationale": rationale}
    for field in (
        "control_conversions", "control_users", "treatment_conversions", "treatment_users",
        "control_intervention_id", "treatment_intervention_id",
        "source_sha256", "input_sha256", "exporter_sha256",
    ):
        tolerances[field] = {"absolute": "0", "relative": "0", "rationale": "Exact input/identity integrity check."}
    script_path = Path(__file__).resolve()
    try:
        executable = Path(sys.executable).resolve().relative_to(ROOT_DIR).as_posix()
    except ValueError:
        executable = sys.executable
    fixture = {
        "schema_version": 1,
        "id": "salk_1954_binary",
        "description": "Randomized placebo-controlled clinical comparison, 1954 Salk vaccine trial; paralytic poliomyelitis.",
        "published_input_provenance": {
            "document": {
                "authors": "Francis T. Jr. et al.",
                "title": "Evaluation of 1954 Field Trials of Poliomyelitis Vaccine: Summary Report",
                "journal": "American Journal of Public Health and The Nation's Health",
                "volume": "45", "number": "5", "date": "May 1955", "part": "2",
            },
            "scan": {
                "url": "https://www.globalhealthchronicles.org/files/original/dff2f1430d0f3019deaca39d33adcd28.pdf",
                "repository": "Global Health Chronicles, David J. Sencer CDC Museum and Emory Center for Digital Scholarship",
                "retrieved": "2026-11-20",
                "bytes": 4517026,
                "sha256": "451b5dadd75dd40ec2873f74293d97ae7153afa7c533db4687e922771a0a1537",
                "authentication": "Scan image read and digest supplied by the controller, 2026-11-20; no scan fetched by this exporter.",
            },
            "locator": {
                "table": "Table I",
                "title": "Distribution of study cases by diagnostic classification, vaccination status, and by field trial areas - placebo areas",
                "row": "Total Population",
                "printed_page": "1 of the table section",
                "scan_pdf_page": 14,
                "columns": "Study population: Vaccinated, Placebo; Paralytic cases: Vac'd, Placebo",
            },
            "transcription": {
                "record": "Transcribed by the controller from the scan image, 2026-11-20.",
                "review_status": "model_double_entry_agreed",
                "double_entry": {
                    "date": "2026-11-20",
                    "delegation": "Owner instruction: give the double-entry check to Codex astra 6.2 xhigh, Fable 5.2 xhigh and DeepSeek.",
                    "readers": [
                        "Codex gpt-6.2-astra, effort xhigh (view_image)",
                        "Claude Fable 5.2, effort xhigh",
                        "DeepSeek deepseek-v4.1-flash via OpenCode Zen, reasoning effort high",
                    ],
                    "method": (
                        "Blind: each reader got the same prompt without the controller's values and read the "
                        "page-14 scan image, rotated upright, as two full-resolution crops (row labels with "
                        "Study Population; row labels with Paralytic Cases) plus the whole page; no OCR."
                    ),
                    "crop_sha256": {
                        "study_population": "c6286f99ca8a26b4ffe8476789091759cfc8dff3d957cef4275c8070f4638c13",
                        "paralytic_cases": "cce1ff2f61bc06301b0b9181a98735e4d01fdfadfbe1c1473b486d4253b1d7f1",
                    },
                    "result": (
                        "All three readers returned 200745, 201229, 33 and 115 in agreement with the controller, "
                        "and the printed totals equal the component sums (749236; 270). One reader noted that "
                        "the last digit of 201,229 touches a column rule; its reading was 9."
                    ),
                    "status": "Model readers, not a human second entry.",
                },
                "context_only_excluded": {
                    "not_inoculated_population": 330201, "partial_or_mixed_injections_population": 17061,
                    "non_paralytic_vaccinated": 24, "non_paralytic_placebo": 27,
                },
            },
            "doi_mapping": {
                "table_section_status": "unconfirmed; cite the journal issue and scan for this table",
                "section_I_plan_of_study": "10.2105/AJPH.45.5_Pt_2.1",
                "section_II_results_pubmed": "10.2105/AJPH.45.5_Pt_2.15",
            },
            "secondary_cross_checks": [
                {
                    "citation": "Rdatasets mirror of HistData PolioTrials",
                    "url": "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/master/csv/HistData/PolioTrials.csv",
                    "selection": "RandomizedControl; Vaccinated 200745 / 33 paralytic; Placebo 201229 / 115 paralytic",
                    "status": "Secondary cross-check only, not authority; citation supplied by controller, not fetched in this task.",
                },
                {"citation": "Meier (1972), Table 1", "status": "Secondary cross-check only, not authority; citation only, not fetched in this task."},
            ],
        },
        "inputs": inputs,
        "input_sha256": hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "input_sha256_encoding": "UTF-8 JSON of inputs, sorted keys, separators=(',', ':'), no trailing newline",
        "design": {
            "alpha": format(.05, ".17g"), "alternative": "two-sided", "null_difference": "0",
            "endpoint": "Paralytic poliomyelitis cases / study population",
            "cohort": "Randomized placebo areas; exclude observed-control areas, not inoculated and partial/mixed injections; exclude non-paralytic cases.",
            "effect_measure": "risk_difference",
            "arm_orientation": "treatment = vaccinated minus control = placebo",
            "kernel_orientation": "LegacyStatsKernelAdapter binary_pooled_z_newcombe uses treatment minus control, in proportions.",
            "z_variance": "pooled (prop_var=False)", "interval": "Newcombe (method='newcomb', compare='diff')",
            "continuity_correction": False,
        },
        "computed_output_provenance": {
            "label": "statsmodels outputs on published counts",
            "interpretation": "Modern risk-difference calculation; no claim to reproduce a published analysis or vaccine-efficacy estimand.",
            "exporter": script_path.relative_to(ROOT_DIR).as_posix(),
            "exporter_sha256": hashlib.sha256(script_path.read_bytes()).hexdigest(),
            "command": subprocess.list2cmdline([executable, script_path.relative_to(ROOT_DIR).as_posix(), *sys.argv[1:]]),
            "working_directory": "repository root",
            "environment": thread_environment,
            "runtime": {"python": platform.python_version(), "implementation": platform.python_implementation(), "sys_version": sys.version, "platform": platform.platform()},
            "dependencies": {name: metadata.version(name) for name in ("statsmodels", "numpy", "scipy", "pandas", "patsy", "packaging")},
            "calls": [
                'proportions_ztest([33,115], [200745,201229], value=0, alternative="two-sided", prop_var=False)',
                'confint_proportions_2indep(33,200745,115,201229, method="newcomb", compare="diff", alpha=.05, correction=False)',
            ],
            "numeric_encoding": "Decimal strings formatted with .17g (17 significant digits); counts remain exact integers.",
        },
        "expected": {field: format(value, ".17g") for field, value in expected.items()},
        "tolerances": tolerances,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"Exported {fixture['id']} to {args.output}")


if __name__ == "__main__":
    main()
