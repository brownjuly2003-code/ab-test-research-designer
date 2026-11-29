"""Export independent statsmodels OLS outputs for multiple-covariate CUPED inference (R2-03 G4).

Run from the repository root with the pinned oracle Python. No project imports and
no network access are involved. The inputs are constructed complete-case rows, not
experiment data: Deng et al. (2013) motivates the control-variate adjustment, and an
ordinary regression fit supplies the finite-sample t, p and interval references.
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
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = Path("app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate.json")
SECOND_PRODUCER_OUTPUT = "app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate_lm.json"
SECOND_PRODUCER_EXPORTER = "scripts/export_r203_cuped_lm.R"
STATSMODELS_VERSION = "0.14.6"
ALPHA = 0.05
COVARIATE_COUNTS = (2, 3)


def _number(value: Any) -> str:
    return format(float(value), ".17g")


def _write_rows(fixture_path: Path, rows_dir: Path) -> None:
    """Write the rows stored in the fixture as k<count>.csv, the input of the R second producer."""
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    rows_dir.mkdir(parents=True, exist_ok=True)
    for name, case in fixture["cases"].items():
        lines = [",".join(case["inputs"]["columns"]), *(",".join(row) for row in case["inputs"]["rows"])]
        (rows_dir / f"{name}.csv").write_bytes(("\n".join(lines) + "\n").encode("ascii"))
        print(f"Wrote {rows_dir / f'{name}.csv'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--rows-dir", type=Path,
        help="Do not export: write the rows already stored in --output as k<count>.csv into this directory.",
    )
    args = parser.parse_args()
    if args.rows_dir is not None:
        _write_rows(args.output, args.rows_dir)
        return
    thread_environment = dict.fromkeys(
        (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
        ), "1",
    )
    os.environ.update(thread_environment)

    import numpy as np
    import statsmodels.api as sm

    if metadata.version("statsmodels") != STATSMODELS_VERSION:
        raise SystemExit(f"statsmodels {STATSMODELS_VERSION} is required, found {metadata.version('statsmodels')}")

    # Keep the construction and the fit identical to the approved reference
    # specification (docs/specs/reference-oracle-inventory.md, section 5).
    i = np.arange(30)
    T = (i >= 12).astype(float)
    X = np.column_stack([i % 5 + .7*T, (i // 5) % 3 + .2*(i % 2) + .4*T, i % 7 - 3])
    e = np.tile([.3, -.2, .5, -.4, .1, -.3], 5)

    cases: dict[str, Any] = {}
    for k in COVARIATE_COUNTS:
        y = 10 + .75*T + X[:, :k] @ np.array([1.2, -.6, .3])[:k] + e
        fit = sm.OLS(y, sm.add_constant(np.column_stack([T, X[:, :k]]))).fit(use_t=True)
        assert fit.model.rank == k + 2 and fit.df_resid == 30-k-2 and fit.ssr > 0

        covariates = X[:, :k]
        covariate_names = [f"X{j + 1}" for j in range(k)]
        theta = fit.params[2:]
        grand_covariate_mean = covariates.mean(axis=0)
        interval = fit.conf_int(ALPHA)
        arms: dict[str, Any] = {}
        within_sxx = np.zeros((k, k))
        within_sxy = np.zeros(k)
        within_syy = 0.0
        raw_estimator_variance = 0.0
        for name, mask in (("control", T == 0), ("treatment", T == 1)):
            arm_x, arm_y = covariates[mask], y[mask]
            centered_x, centered_y = arm_x - arm_x.mean(axis=0), arm_y - arm_y.mean()
            within_sxx += centered_x.T @ centered_x
            within_sxy += centered_x.T @ centered_y
            within_syy += float(centered_y @ centered_y)
            raw_estimator_variance += float(arm_y.var(ddof=1)) / len(arm_y)
            arms[name] = {
                "treatment_indicator": int(T[mask][0]),
                "n": int(mask.sum()),
                "mean_y": _number(arm_y.mean()),
                "mean_x": [_number(value) for value in arm_x.mean(axis=0)],
                "sample_variance_y": _number(arm_y.var(ddof=1)),
                # External slopes, centred on the grand covariate mean of the complete cases.
                "adjusted_mean": _number(arm_y.mean() - theta @ (arm_x.mean(axis=0) - grand_covariate_mean)),
            }
        adjusted_contrast = float(arms["treatment"]["adjusted_mean"]) - float(arms["control"]["adjusted_mean"])
        # With common slopes the treatment coefficient is the difference of the adjusted means.
        assert abs(adjusted_contrast - fit.params[1]) < 1e-12
        variance_reduction_pct = 100 * (1 - fit.bse[1] ** 2 / raw_estimator_variance)

        inputs = {
            "columns": ["T", *covariate_names, "y"],
            "rows": [[_number(value) for value in row] for row in np.column_stack([T, covariates, y])],
        }
        fit_rows = ["intercept", "T", *covariate_names]
        expected = {f"theta_{j + 1}": _number(theta[j]) for j in range(k)}
        expected.update({
            "control_adjusted_mean": arms["control"]["adjusted_mean"],
            "treatment_adjusted_mean": arms["treatment"]["adjusted_mean"],
            "observed_effect": _number(fit.params[1]),
            "test_statistic": _number(fit.tvalues[1]),
            "p_value": _number(fit.pvalues[1]),
            "ci_lower": _number(interval[1][0]),
            "ci_upper": _number(interval[1][1]),
            "variance_reduction_pct": _number(variance_reduction_pct),
        })
        cases[f"k{k}"] = {
            "num_covariates": k,
            "covariate_names": covariate_names,
            "inputs": inputs,
            "input_sha256": hashlib.sha256(
                json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "reference": {
                "rank": int(fit.model.rank),
                "residual_df": int(fit.df_resid),
                "sse": _number(fit.ssr),
                "treatment_standard_error": _number(fit.bse[1]),
                "raw_estimator_variance": _number(raw_estimator_variance),
                "grand_covariate_mean": [_number(value) for value in grand_covariate_mean],
                "arms": arms,
                "within_arm_centered_cross_products": {
                    "sxx": [[_number(value) for value in row] for row in within_sxx],
                    "sxy": [_number(value) for value in within_sxy],
                    "syy": _number(within_syy),
                },
                "fit_rows": fit_rows,
                "fit_columns": ["coefficient", "standard_error", "t", "p", "ci_lower", "ci_upper"],
                "fit": [
                    [_number(value) for value in (
                        fit.params[row], fit.bse[row], fit.tvalues[row], fit.pvalues[row],
                        interval[row][0], interval[row][1],
                    )]
                    for row in range(k + 2)
                ],
                "coefficient_covariance": [[_number(value) for value in row] for row in fit.cov_params()],
            },
            "expected": expected,
        }

    tolerances = {
        "theta": {
            "absolute": _number(5.01e-7), "relative": "0",
            "rationale": "Production slopes are rounded to six decimals; half-unit plus roundoff.",
        },
        "adjusted_mean": {
            "absolute": _number(5.01e-7), "relative": "0",
            "rationale": "Production adjusted means are rounded to six decimals; half-unit plus roundoff.",
        },
        "observed_effect": {
            "absolute": _number(5.2e-5), "relative": "0",
            "rationale": "Production contrast is rounded to four decimals; half-unit plus 2e-6 numerical allowance.",
        },
        "test_statistic": {
            "absolute": _number(5.2e-5), "relative": "0",
            "rationale": "Production t is rounded to four decimals; half-unit plus 2e-6 numerical allowance.",
        },
        "ci": {
            "absolute": _number(5.2e-5), "relative": "0",
            "rationale": "Production interval endpoints are rounded to four decimals; half-unit plus 2e-6.",
        },
        "p_value": {
            "absolute": _number(1e-6), "relative": "0",
            "rationale": "Production p is rounded to six decimals; half-unit plus the existing 5e-7 tail allowance.",
        },
        "variance_reduction_pct": {
            "absolute": _number(5.1e-5), "relative": "0",
            "rationale": "Production percentage is rounded to four decimals; half-unit plus 1e-6 arithmetic allowance.",
        },
        "closed_form": {
            "absolute": _number(1e-10), "relative": "0",
            "rationale": "Agreement of every stored reference number with a NumPy/SciPy closed-form refit of the stored rows.",
        },
        "second_producer": {
            "absolute": _number(1e-10), "relative": "0",
            "rationale": "Agreement of the stored statsmodels fit with R/stats lm on the same rows (specification section 5).",
        },
        "p_relative": {
            "absolute": "0", "relative": _number(1e-9),
            "rationale": (
                "Every stored p-value against the closed-form refit and against R, relative to the larger value: "
                "an absolute tolerance cannot tell a p-value below 1e-10 from zero."
            ),
        },
        "exact": {"absolute": "0", "relative": "0", "rationale": "Exact count, identity or integrity check."},
    }
    script_path = Path(__file__).resolve()
    try:
        executable = Path(sys.executable).resolve().relative_to(ROOT_DIR).as_posix()
    except ValueError:
        executable = sys.executable
    fixture = {
        "schema_version": 1,
        "id": "cuped_multi_covariate",
        "description": (
            "Common-slope covariate adjustment with two and three full-rank covariates, unequal arms "
            "(12 control, 18 treatment), unequal covariate means and nonzero residual variance."
        ),
        "conceptual_source": {
            "citation": (
                "Deng A., Xu Y., Kohavi R., Walker T. (2013). Improving the Sensitivity of Online Controlled "
                "Experiments by Utilizing Pre-Experiment Data. WSDM 2013, pp. 123-132."
            ),
            "doi": "10.1145/2433396.2433413",
            "author_pdf": "https://exp-platform.com/Documents/2013-02-CUPED-ImprovingSensitivityOfControlledExperiments.pdf",
            "locator": "PDF p.4, section 3.2.1, equations (3)-(5), including the multiple-variable form",
            "role": (
                "Motivates the control-variate adjustment only. No number in this fixture is transcribed from "
                "the paper, and the constructed rows are not Bing data."
            ),
        },
        "design": {
            "alpha": _number(ALPHA),
            "alternative": "two-sided",
            "model": "y ~ intercept + T + X1 + ... + Xk, common slopes",
            "covariance": "nonrobust",
            "inference": "student_t",
            "residual_df": "N - 2 - k",
            "arm_orientation": "treatment (T=1) minus control (T=0)",
            "complete_case": True,
            "adjusted_mean": "arm mean of y minus the external slopes times (arm covariate mean minus grand covariate mean)",
            "variance_reduction": "100 * (1 - SE(T)^2 / (s_yc^2 / n_c + s_yt^2 / n_t)), per comparison",
            "not_established": "No heteroskedastic or post-treatment-covariate guarantee.",
        },
        "computed_output_provenance": {
            "label": "statsmodels OLS on constructed complete-case rows",
            "interpretation": "Independent regression fit; expected values are not derived from the project.",
            "exporter": script_path.relative_to(ROOT_DIR).as_posix(),
            "exporter_sha256": hashlib.sha256(script_path.read_bytes()).hexdigest(),
            "command": subprocess.list2cmdline([executable, script_path.relative_to(ROOT_DIR).as_posix(), *sys.argv[1:]]),
            "working_directory": "repository root",
            "environment": thread_environment,
            "runtime": {
                "python": platform.python_version(), "implementation": platform.python_implementation(),
                "sys_version": sys.version, "platform": platform.platform(),
            },
            "dependencies": {name: metadata.version(name) for name in ("statsmodels", "numpy", "scipy", "pandas", "patsy", "packaging")},
            "calls": [
                "sm.OLS(y, sm.add_constant(np.column_stack([T, X[:, :k]]))).fit(use_t=True)",
                "fit.params, fit.bse, fit.tvalues, fit.pvalues, fit.conf_int(.05), fit.cov_params(), fit.df_resid, fit.ssr",
            ],
            "numeric_encoding": "Decimal strings formatted with .17g (17 significant digits); counts remain exact integers.",
            "input_sha256_encoding": "UTF-8 JSON of a case's inputs, sorted keys, separators=(',', ':'), no trailing newline",
        },
        "second_producer": {
            "fixture": SECOND_PRODUCER_OUTPUT,
            "exporter": SECOND_PRODUCER_EXPORTER,
            "rows_command": "<python> scripts/export_r203_cuped.py --rows-dir <rows-dir>",
            "rows_encoding": (
                "k<count>.csv: the column names, then one line per stored row; the stored decimal strings "
                "joined by commas, LF line endings, ASCII"
            ),
            "agreement": (
                "Every cell of the fit table, the coefficient covariance and SSE within the second_producer "
                "tolerance; every p-value also within the p_relative tolerance; row labels, row count and "
                "residual df exact."
            ),
        },
        "cases": cases,
        "tolerances": tolerances,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"Exported {fixture['id']} to {args.output}")


if __name__ == "__main__":
    main()
