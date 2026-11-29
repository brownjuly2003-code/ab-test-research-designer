"""Run a differential statistical oracle against optional scientific libraries.

The production runtime remains stdlib-only for the statistics engine. This script is an
optional verification gate: install ``app/backend/requirements-oracle.txt`` after the normal
dev requirements, run this script, and inspect the JSON artifact if a comparison drifts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

ORACLE_PACKAGES = ("numpy", "pandas", "scipy", "statsmodels", "lifelines")
SCIENTIFIC_THREAD_ENV_VARS = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
SEQUENTIAL_INFLATION_TOLERANCE = 2e-8
SALK_FIXTURE_PATH = ROOT_DIR / "app/backend/tests/fixtures/statistical_oracle/salk_1954_binary.json"
SALK_SOURCE_SHA256 = "451b5dadd75dd40ec2873f74293d97ae7153afa7c533db4687e922771a0a1537"
SALK_INPUT_SHA256 = "cc0e89a8cb5eab47f534a5b088bffd3d20d921b78812dcf3747f04cbaa3aa14e"
# Pinned before the numeric comparison (Codex audit 2026-11-20: without them a
# fixture with no source URL, another statsmodels or a reversed effect
# orientation still passed every Salk check).
SALK_SOURCE_URL = "https://www.globalhealthchronicles.org/files/original/dff2f1430d0f3019deaca39d33adcd28.pdf"
SALK_LOCATOR = ("Table I", "Total Population", 14)
SALK_REVIEW_STATUS = "model_double_entry_agreed"
SALK_COMPUTED_WITH = ("statsmodels outputs on published counts", "0.14.6")
SALK_DESIGN = (
    "0.050000000000000003", "two-sided", "0", "risk_difference",
    "treatment = vaccinated minus control = placebo", "pooled (prop_var=False)", False,
)
CUPED_FIXTURE_PATH = ROOT_DIR / "app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate.json"
CUPED_EXPORTER = "scripts/export_r203_cuped.py"
# Pinned here, not read from the fixture: the constructed rows, the producer, the
# design conventions and the tolerances are part of the reference, so a fixture
# that changes any of them is not the admitted one.
CUPED_COVARIATE_COUNTS = (2, 3)
CUPED_ARM_SIZES = {"control": 12, "treatment": 18}
CUPED_INPUT_SHA256 = {
    2: "ecb067063a40837950d51ff1fa90a0de69bfe28d4ecd704b20b1d4d3161fb1f6",
    3: "66b444adf33da37a9dc5656e9523c5051f9a66d48372d87ba8c5df5d1984fc86",
}
CUPED_SOURCE = (
    "10.1145/2433396.2433413",
    "PDF p.4, section 3.2.1, equations (3)-(5), including the multiple-variable form",
)
CUPED_COMPUTED_WITH = (
    "statsmodels OLS on constructed complete-case rows",
    ".tmp/r1-oracle-venv/Scripts/python.exe scripts/export_r203_cuped.py",
    "sm.OLS(y, sm.add_constant(np.column_stack([T, X[:, :k]]))).fit(use_t=True)",
    {"python": "3.13.7", "statsmodels": "0.14.6", "numpy": "2.5.1", "scipy": "1.17.1"},
)
# Second producer of the same fit: R/stats lm on the stored rows (run on a
# machine with R; only its output is committed).
CUPED_SECOND_FIXTURE_PATH = ROOT_DIR / "app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate_lm.json"
CUPED_SECOND_EXPORTER = "scripts/export_r203_cuped_lm.R"
CUPED_SECOND_PRODUCER = ("R/stats lm on the rows of cuped_multi_covariate.json", "R version 4.6.2 (2026-10-29)")
CUPED_FIT_COLUMNS = ["coefficient", "standard_error", "t", "p", "ci_lower", "ci_upper"]
CUPED_DESIGN = (
    "0.050000000000000003", "two-sided", "nonrobust", "student_t", "N - 2 - k",
    "treatment (T=1) minus control (T=0)", True,
)
CUPED_TOLERANCES = {
    "theta": 5.01e-7,
    "adjusted_mean": 5.01e-7,
    "observed_effect": 5.2e-5,
    "test_statistic": 5.2e-5,
    "ci": 5.2e-5,
    "p_value": 1e-6,
    "variance_reduction_pct": 5.1e-5,
    "closed_form": 1e-10,
    "second_producer": 1e-10,
    "p_relative": 1e-9,
    "exact": 0.0,
}
CUPED_RELATIVE_TOLERANCES = ("p_relative",)
# Everything in each fixture except its cases and its exporter digest: source,
# command, runtime, dependency versions, conventions, tolerances and their
# rationale. Print the current value with `_cuped_metadata_digest`.
CUPED_METADATA_SHA256 = "eb3a6fd03762918b3e768c459aed67dcb05bb7ff0527368746132ea75ba6543a"
CUPED_SECOND_METADATA_SHA256 = "69e119f5c280d40f9733c7b2fca77bc02436a2b9f4640cb678a5584e2dc24809"
CUPED_CASE_KEYS = ["covariate_names", "expected", "input_sha256", "inputs", "num_covariates", "reference"]
CUPED_SECOND_CASE_KEYS = [
    "coefficient_covariance", "fit", "fit_columns", "fit_rows", "input_csv_sha256", "n", "residual_df", "sse",
]
CUPED_ANALYSIS_FIELDS = ("observed_effect", "test_statistic", "p_value", "ci_lower", "ci_upper")
GSDESIGN_FIXTURE_PATH = ROOT_DIR / "app/backend/tests/fixtures/statistical_oracle/gsdesign_obf.json"
JT_FIXTURE_PATH = ROOT_DIR / "app/backend/tests/fixtures/statistical_oracle/jennison_turnbull_classical.json"
R203_IMPORTER = "scripts/import_r203_gsdesign.py"
GSDESIGN_REMOTE_SHA = "d15fcff2e16f252f4b4e3963c89120abe1fc5cb6"
JT_SOURCE_SHA256 = "be31aa690260f3378ef341a9c2866ff30f1823a57b0d0bb132bd43bc0418d862"
R203_ALPHAS = (0.01, 0.05, 0.10)
R203_POWERS = (0.8, 0.9)
JT_KS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 20)


@dataclass(frozen=True)
class Check:
    case: str
    metric: str
    observed: float
    expected: float
    abs_tolerance: float
    rel_tolerance: float
    abs_diff: float
    rel_diff: float
    passed: bool
    source: str


def _as_float(value: Any) -> float:
    return float(value)


def _add_check(
    checks: list[Check],
    *,
    case: str,
    metric: str,
    observed: Any,
    expected: Any,
    abs_tolerance: float,
    source: str,
    rel_tolerance: float = 0.0,
) -> None:
    observed_float = _as_float(observed)
    expected_float = _as_float(expected)
    if math.isfinite(expected_float):
        abs_diff = abs(observed_float - expected_float)
        expected_magnitude = abs(expected_float)
        rel_diff = (
            abs_diff / expected_magnitude
            if expected_magnitude > 0.0
            else abs_diff
        )
        allowed = max(abs_tolerance, rel_tolerance * expected_magnitude)
        passed = math.isfinite(observed_float) and abs_diff <= allowed
    else:
        abs_diff = 0.0 if observed_float == expected_float else math.inf
        rel_diff = 0.0 if abs_diff == 0.0 else math.inf
        passed = observed_float == expected_float
    checks.append(
        Check(
            case=case,
            metric=metric,
            observed=observed_float,
            expected=expected_float,
            abs_tolerance=abs_tolerance,
            rel_tolerance=rel_tolerance,
            abs_diff=abs_diff,
            rel_diff=rel_diff,
            passed=passed,
            source=source,
        )
    )


def _dependency_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for package in ORACLE_PACKAGES:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = "missing"
    return versions


def _assert_oracle_dependencies() -> None:
    missing = [name for name, version in _dependency_versions().items() if version == "missing"]
    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(
            f"missing optional oracle dependencies: {joined}; "
            "install app/backend/requirements-oracle.txt"
        )


def _bound_scientific_library_threads() -> None:
    for variable in SCIENTIFIC_THREAD_ENV_VARS:
        os.environ[variable] = "1"


def _check_student_and_distribution_tails(checks: list[Check]) -> None:
    from scipy import stats as scipy_stats

    from app.backend.app.stats.student_t import f_sf, t_cdf, t_ppf

    for value, df in [(-2.5, 3.0), (-0.25, 5.5), (1.75, 12.0), (4.0, 30.0)]:
        _add_check(
            checks,
            case="student_t_cdf",
            metric=f"value={value},df={df}",
            observed=t_cdf(value, df),
            expected=scipy_stats.t.cdf(value, df),
            abs_tolerance=5e-7,
            source="scipy.stats.t.cdf",
        )
    for probability, df in [(0.025, 8.0), (0.8, 4.5), (0.975, 30.0)]:
        _add_check(
            checks,
            case="student_t_ppf",
            metric=f"p={probability},df={df}",
            observed=t_ppf(probability, df),
            expected=scipy_stats.t.ppf(probability, df),
            abs_tolerance=2e-5,
            source="scipy.stats.t.ppf",
        )
    for value, df1, df2 in [(5.0, 2.0, 10.0), (1.0, 3.0, 3.5), (10.0, 4.0, 20.0)]:
        _add_check(
            checks,
            case="f_survival",
            metric=f"value={value},df1={df1},df2={df2}",
            observed=f_sf(value, df1, df2),
            expected=scipy_stats.f.sf(value, df1, df2),
            abs_tolerance=5e-7,
            source="scipy.stats.f.sf",
        )


def _check_binary_and_exact_family(checks: list[Check]) -> None:
    from scipy import stats as scipy_stats
    from statsmodels.stats.proportion import (
        confint_proportions_2indep,
        proportion_confint,
    )

    from app.backend.app.stats.binary import (
        newcombe_difference_interval,
        wilson_score_interval,
    )
    from app.backend.app.stats.fisher_exact import fisher_exact_test
    from app.backend.app.stats.poisson_rate import poisson_rate_test
    from app.backend.app.stats.unconditional_exact import (
        barnard_exact_test,
        boschloo_exact_test,
    )

    wilson = wilson_score_interval(7, 20, 0.05)
    expected_wilson = proportion_confint(7, 20, alpha=0.05, method="wilson")
    for label, observed, expected in zip(("lower", "upper"), wilson, expected_wilson, strict=True):
        _add_check(
            checks,
            case="wilson_interval",
            metric=label,
            observed=observed,
            expected=expected,
            abs_tolerance=1e-12,
            source="statsmodels.proportion_confint(method='wilson')",
        )

    newcombe = newcombe_difference_interval(56, 70, 48, 80, 0.05)
    expected_newcombe = confint_proportions_2indep(
        56,
        70,
        48,
        80,
        method="newcomb",
        compare="diff",
        alpha=0.05,
    )
    for label, observed, expected in zip(
        ("lower", "upper"), newcombe, expected_newcombe, strict=True
    ):
        _add_check(
            checks,
            case="newcombe_difference_interval",
            metric=label,
            observed=observed,
            expected=expected,
            abs_tolerance=1e-12,
            source="statsmodels.confint_proportions_2indep(method='newcomb')",
        )

    table = [[8, 2], [1, 5]]
    fisher = fisher_exact_test(8, 10, 1, 6)
    fisher_ref = scipy_stats.fisher_exact(table, alternative="two-sided")
    _add_check(
        checks,
        case="fisher_exact",
        metric="p_value",
        observed=fisher["p_value"],
        expected=fisher_ref.pvalue,
        abs_tolerance=1e-10,
        source="scipy.stats.fisher_exact",
    )
    _add_check(
        checks,
        case="fisher_exact",
        metric="odds_ratio",
        observed=fisher["odds_ratio"],
        expected=fisher_ref.statistic,
        abs_tolerance=1e-12,
        source="scipy.stats.fisher_exact",
    )

    # scipy's unconditional exact APIs expect columns to be samples:
    # [[control_success, treatment_success], [control_failure, treatment_failure]].
    unconditional_table = [[3, 8], [7, 2]]
    boschloo = boschloo_exact_test(3, 10, 8, 10)
    boschloo_ref = scipy_stats.boschloo_exact(unconditional_table, alternative="two-sided", n=256)
    _add_check(
        checks,
        case="boschloo_exact",
        metric="p_value",
        observed=boschloo["p_value"],
        expected=boschloo_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.boschloo_exact",
    )
    barnard = barnard_exact_test(3, 10, 8, 10)
    barnard_ref = scipy_stats.barnard_exact(unconditional_table, alternative="two-sided", n=256)
    _add_check(
        checks,
        case="barnard_exact",
        metric="p_value",
        observed=barnard["p_value"],
        expected=barnard_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.barnard_exact",
    )

    poisson = poisson_rate_test(30, 1000.0, 45, 1000.0, alpha=0.05)
    if poisson is None:
        raise AssertionError("poisson oracle case unexpectedly degenerated")
    poisson_ref = scipy_stats.binomtest(45, 75, p=0.5, alternative="two-sided")
    _add_check(
        checks,
        case="poisson_rate",
        metric="p_value",
        observed=poisson["p_value"],
        expected=poisson_ref.pvalue,
        abs_tolerance=1e-12,
        source="scipy.stats.binomtest",
    )


def _check_continuous_and_robust_family(checks: list[Check]) -> None:
    import numpy as np
    from scipy import stats as scipy_stats
    from statsmodels.stats.weightstats import ttost_ind

    from app.backend.app.schemas.api import ObservedResultsContinuous
    from app.backend.app.services.results.continuous import _analyze_continuous
    from app.backend.app.stats.bootstrap_permutation import bootstrap_permutation_test
    from app.backend.app.stats.equivalence import tost_equivalence_test
    from app.backend.app.stats.mann_whitney import mann_whitney_u_test
    from app.backend.app.stats.quantile_te import quantile_treatment_effect_test
    from app.backend.app.stats.trimmed_t import trimmed_means_t_test

    control = [5.1, 4.8, 6.2, 5.5, 4.9, 5.7, 6.0, 5.3]
    treatment = [6.5, 7.1, 6.8, 7.4, 6.9, 7.7, 6.2, 7.0, 7.3]
    obs = ObservedResultsContinuous(
        control_mean=float(np.mean(control)),
        control_std=float(np.std(control, ddof=1)),
        control_n=len(control),
        treatment_mean=float(np.mean(treatment)),
        treatment_std=float(np.std(treatment, ddof=1)),
        treatment_n=len(treatment),
        alpha=0.05,
    )
    continuous = _analyze_continuous(obs)
    welch_ref = scipy_stats.ttest_ind(treatment, control, equal_var=False)
    _add_check(
        checks,
        case="welch_t",
        metric="test_statistic",
        observed=continuous.test_statistic,
        expected=round(float(welch_ref.statistic), 4),
        abs_tolerance=5e-5,
        source="scipy.stats.ttest_ind(equal_var=False)",
    )
    _add_check(
        checks,
        case="welch_t",
        metric="p_value",
        observed=continuous.p_value,
        expected=round(float(welch_ref.pvalue), 6),
        abs_tolerance=5e-7,
        source="scipy.stats.ttest_ind(equal_var=False)",
    )

    margin = 0.5
    equivalence_control = [10.1, 9.8, 10.4, 10.0, 9.9, 10.2, 10.3, 9.7]
    equivalence_treatment = [10.0, 10.1, 10.2, 9.9, 10.1, 10.0, 10.3, 9.8]
    equivalence = tost_equivalence_test(
        control_mean=float(np.mean(equivalence_control)),
        control_std=float(np.std(equivalence_control, ddof=1)),
        control_n=len(equivalence_control),
        treatment_mean=float(np.mean(equivalence_treatment)),
        treatment_std=float(np.std(equivalence_treatment, ddof=1)),
        treatment_n=len(equivalence_treatment),
        margin=margin,
        alpha=0.05,
    )
    if equivalence is None:
        raise AssertionError("equivalence oracle case unexpectedly degenerated")
    tost_ref = ttost_ind(
        equivalence_treatment,
        equivalence_control,
        -margin,
        margin,
        usevar="unequal",
    )
    _add_check(
        checks,
        case="tost_equivalence",
        metric="p_value",
        observed=equivalence["p_value"],
        expected=tost_ref[0],
        abs_tolerance=2e-6,
        source="statsmodels.stats.weightstats.ttost_ind(usevar='unequal')",
    )

    mann = mann_whitney_u_test(control, treatment)
    mann_ref = scipy_stats.mannwhitneyu(
        treatment,
        control,
        alternative="two-sided",
        method="asymptotic",
    )
    if mann is None:
        raise AssertionError("Mann-Whitney oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="mann_whitney",
        metric="u_statistic",
        observed=mann["u_statistic"],
        expected=mann_ref.statistic,
        abs_tolerance=1e-12,
        source="scipy.stats.mannwhitneyu(method='asymptotic')",
    )
    _add_check(
        checks,
        case="mann_whitney",
        metric="p_value",
        observed=mann["p_value"],
        expected=mann_ref.pvalue,
        abs_tolerance=1e-12,
        source="scipy.stats.mannwhitneyu(method='asymptotic')",
    )

    trimmed_control = [1.0, 2.0, 2.2, 2.4, 2.8, 3.0, 3.4, 20.0]
    trimmed_treatment = [1.4, 2.3, 2.5, 2.9, 3.1, 3.6, 3.8, 22.0]
    trimmed = trimmed_means_t_test(trimmed_control, trimmed_treatment, trim=0.2)
    trimmed_ref = scipy_stats.ttest_ind(
        trimmed_treatment,
        trimmed_control,
        equal_var=False,
        trim=0.2,
    )
    if trimmed is None:
        raise AssertionError("trimmed-t oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="trimmed_t",
        metric="test_statistic",
        observed=trimmed["test_statistic"],
        expected=trimmed_ref.statistic,
        abs_tolerance=2e-6,
        source="scipy.stats.ttest_ind(trim=0.2,equal_var=False)",
    )
    _add_check(
        checks,
        case="trimmed_t",
        metric="p_value",
        observed=trimmed["p_value"],
        expected=trimmed_ref.pvalue,
        abs_tolerance=2e-6,
        source="scipy.stats.ttest_ind(trim=0.2,equal_var=False)",
    )

    resample_control = [1.0, 2.0, 3.0, 4.0]
    resample_treatment = [2.5, 3.5, 4.5, 5.5]
    bootstrap_a = bootstrap_permutation_test(
        resample_control, resample_treatment, n_resamples=500, seed=123
    )
    bootstrap_b = bootstrap_permutation_test(
        resample_control, resample_treatment, n_resamples=500, seed=123
    )
    if bootstrap_a is None or bootstrap_b is None:
        raise AssertionError("bootstrap oracle case unexpectedly degenerated")
    for metric in ("observed_diff", "p_value", "ci_lower", "ci_upper"):
        _add_check(
            checks,
            case="bootstrap_permutation_reproducibility",
            metric=metric,
            observed=bootstrap_a[metric],
            expected=bootstrap_b[metric],
            abs_tolerance=0.0,
            source="same fixed seed rerun",
        )

    quantile = quantile_treatment_effect_test(
        resample_control, resample_treatment, quantile=0.5, n_resamples=500, seed=321
    )
    shifted = quantile_treatment_effect_test(
        [value + 10.0 for value in resample_control],
        [value + 10.0 for value in resample_treatment],
        quantile=0.5,
        n_resamples=500,
        seed=321,
    )
    if quantile is None or shifted is None:
        raise AssertionError("quantile oracle case unexpectedly degenerated")
    for metric in ("observed_diff", "p_value", "ci_lower", "ci_upper"):
        _add_check(
            checks,
            case="quantile_translation_invariance",
            metric=metric,
            observed=shifted[metric],
            expected=quantile[metric],
            abs_tolerance=1e-12,
            source="translation-invariance metamorphic oracle",
        )


def _check_paired_family(checks: list[Check]) -> None:
    from scipy import stats as scipy_stats
    from statsmodels.stats.contingency_tables import mcnemar

    from app.backend.app.stats.paired import (
        mcnemar_test,
        paired_t_test,
        wilcoxon_signed_rank_test,
    )

    control = [10.0, 12.0, 9.0, 11.0, 10.5, 9.5, 13.0, 12.5]
    treatment = [11.0, 13.0, 10.5, 11.5, 11.0, 10.0, 14.0, 12.8]
    paired = paired_t_test(control, treatment)
    paired_ref = scipy_stats.ttest_rel(treatment, control)
    if paired is None:
        raise AssertionError("paired-t oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="paired_t",
        metric="test_statistic",
        observed=paired["test_statistic"],
        expected=paired_ref.statistic,
        abs_tolerance=2e-6,
        source="scipy.stats.ttest_rel",
    )
    _add_check(
        checks,
        case="paired_t",
        metric="p_value",
        observed=paired["p_value"],
        expected=paired_ref.pvalue,
        abs_tolerance=2e-6,
        source="scipy.stats.ttest_rel",
    )

    wilcoxon = wilcoxon_signed_rank_test(control, treatment)
    wilcoxon_ref = scipy_stats.wilcoxon(
        treatment,
        control,
        zero_method="wilcox",
        correction=True,
        alternative="two-sided",
        method="approx",
    )
    if wilcoxon is None:
        raise AssertionError("Wilcoxon oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="wilcoxon_signed_rank",
        metric="test_statistic",
        observed=wilcoxon["test_statistic"],
        expected=wilcoxon_ref.statistic,
        abs_tolerance=1e-12,
        source="scipy.stats.wilcoxon(method='approx', correction=True)",
    )
    _add_check(
        checks,
        case="wilcoxon_signed_rank",
        metric="p_value",
        observed=wilcoxon["p_value"],
        expected=wilcoxon_ref.pvalue,
        abs_tolerance=2e-6,
        source="scipy.stats.wilcoxon(method='approx', correction=True)",
    )

    control_binary = [0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1]
    treatment_binary = [0, 1, 1, 1, 0, 1, 0, 0, 1, 1, 1, 0]
    mcnemar_result = mcnemar_test(control_binary, treatment_binary)
    # rows = control 0/1, columns = treatment 0/1
    table = [[2, 3], [3, 4]]
    exact = mcnemar(table, exact=True, correction=True)
    _add_check(
        checks,
        case="mcnemar",
        metric="p_value",
        observed=mcnemar_result["p_value"],
        expected=exact.pvalue,
        abs_tolerance=1e-12,
        source="statsmodels.stats.contingency_tables.mcnemar(exact=True)",
    )


def _check_ratio_and_categorical_family(checks: list[Check]) -> None:
    import numpy as np
    from scipy import stats as scipy_stats

    from app.backend.app.stats.chi_square_independence import (
        chi_square_independence_test,
        g_test_independence,
    )
    from app.backend.app.stats.ratio import compare_ratios

    table = [[18, 22, 10], [25, 15, 20], [12, 18, 30]]
    chi_square = chi_square_independence_test(table)
    chi_ref = scipy_stats.chi2_contingency(table, correction=False)
    _add_check(
        checks,
        case="chi_square_independence",
        metric="statistic",
        observed=chi_square["chi_square"],
        expected=chi_ref.statistic,
        abs_tolerance=1e-10,
        source="scipy.stats.chi2_contingency(correction=False)",
    )
    _add_check(
        checks,
        case="chi_square_independence",
        metric="p_value",
        observed=chi_square["p_value"],
        expected=chi_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.chi2_contingency(correction=False)",
    )

    g_test = g_test_independence(table)
    g_ref = scipy_stats.chi2_contingency(table, correction=False, lambda_="log-likelihood")
    _add_check(
        checks,
        case="g_test_independence",
        metric="statistic",
        observed=g_test["chi_square"],
        expected=g_ref.statistic,
        abs_tolerance=1e-10,
        source="scipy.stats.chi2_contingency(lambda_='log-likelihood')",
    )
    _add_check(
        checks,
        case="g_test_independence",
        metric="p_value",
        observed=g_test["p_value"],
        expected=g_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.chi2_contingency(lambda_='log-likelihood')",
    )

    control_x = np.array([100.0, 120.0, 90.0, 110.0, 95.0, 105.0])
    control_y = np.array([42.0, 51.0, 38.0, 49.0, 41.0, 46.0])
    treatment_x = np.array([98.0, 115.0, 102.0, 108.0, 99.0, 111.0])
    treatment_y = np.array([51.0, 63.0, 55.0, 60.0, 52.0, 62.0])
    control_stats = _ratio_stats_from_arrays(control_x, control_y)
    treatment_stats = _ratio_stats_from_arrays(treatment_x, treatment_y)
    ratio = compare_ratios(control_stats, treatment_stats)
    if ratio is None:
        raise AssertionError("ratio oracle case unexpectedly degenerated")
    control_ratio, control_variance = _numpy_ratio_and_variance(control_x, control_y)
    treatment_ratio, treatment_variance = _numpy_ratio_and_variance(treatment_x, treatment_y)
    expected_effect = treatment_ratio - control_ratio
    expected_variance = control_variance + treatment_variance
    _add_check(
        checks,
        case="ratio_delta_method",
        metric="effect",
        observed=ratio["effect"],
        expected=expected_effect,
        abs_tolerance=1e-12,
        source="independent numpy covariance delta-method",
    )
    _add_check(
        checks,
        case="ratio_delta_method",
        metric="standard_error",
        observed=ratio["standard_error"],
        expected=math.sqrt(expected_variance),
        abs_tolerance=1e-12,
        source="independent numpy covariance delta-method",
    )


def _ratio_stats_from_arrays(x: Any, y: Any) -> dict[str, float]:
    import numpy as np

    return {
        "n": float(len(x)),
        "sum_x": float(np.sum(x)),
        "sum_x2": float(np.sum(x * x)),
        "sum_y": float(np.sum(y)),
        "sum_y2": float(np.sum(y * y)),
        "sum_xy": float(np.sum(x * y)),
    }


def _numpy_ratio_and_variance(x: Any, y: Any) -> tuple[float, float]:
    import numpy as np

    mean_x = float(np.mean(x))
    mean_y = float(np.mean(y))
    ratio = mean_y / mean_x
    var_x = float(np.var(x, ddof=1))
    var_y = float(np.var(y, ddof=1))
    cov_xy = float(np.cov(x, y, ddof=1)[0, 1])
    variance = (var_y - 2.0 * ratio * cov_xy + ratio * ratio * var_x) / (
        len(x) * mean_x * mean_x
    )
    return ratio, max(variance, 0.0)


def _check_omnibus_survival_and_cox(checks: list[Check]) -> None:
    import pandas as pd
    from lifelines import CoxPHFitter
    from lifelines.statistics import logrank_test, multivariate_logrank_test
    from scipy import stats as scipy_stats
    from statsmodels.stats.oneway import anova_oneway

    from app.backend.app.stats.cox_ph import cox_ph_treatment_effect
    from app.backend.app.stats.omnibus import kruskal_wallis_test, welch_anova_test
    from app.backend.app.stats.survival import (
        log_rank_test,
        weighted_k_sample_log_rank_test,
    )

    groups = [
        [5.1, 4.8, 6.2, 5.5, 4.9, 5.7, 6.0, 5.3],
        [6.5, 7.1, 6.8, 7.4, 6.9, 7.7, 6.2, 7.0, 7.3],
        [5.9, 6.3, 6.7, 5.5, 6.1, 6.4, 7.2],
    ]
    welch = welch_anova_test(groups)
    welch_ref = anova_oneway(groups, use_var="unequal", welch_correction=True)
    if welch is None:
        raise AssertionError("Welch ANOVA oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="welch_anova",
        metric="statistic",
        observed=welch["test_statistic"],
        expected=welch_ref.statistic,
        abs_tolerance=1e-9,
        source="statsmodels.stats.oneway.anova_oneway(use_var='unequal')",
    )
    _add_check(
        checks,
        case="welch_anova",
        metric="p_value",
        observed=welch["p_value"],
        expected=welch_ref.pvalue,
        abs_tolerance=5e-7,
        source="statsmodels.stats.oneway.anova_oneway(use_var='unequal')",
    )
    _add_check(
        checks,
        case="welch_anova",
        metric="df_denominator",
        observed=welch["df_denominator"],
        expected=welch_ref.df_denom,
        abs_tolerance=1e-7,
        source="statsmodels.stats.oneway.anova_oneway(use_var='unequal')",
    )

    kruskal = kruskal_wallis_test(groups)
    kruskal_ref = scipy_stats.kruskal(*groups)
    if kruskal is None:
        raise AssertionError("Kruskal-Wallis oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="kruskal_wallis",
        metric="statistic",
        observed=kruskal["test_statistic"],
        expected=kruskal_ref.statistic,
        abs_tolerance=1e-9,
        source="scipy.stats.kruskal",
    )
    _add_check(
        checks,
        case="kruskal_wallis",
        metric="p_value",
        observed=kruskal["p_value"],
        expected=kruskal_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.kruskal",
    )

    placebo_durations, placebo_events, mp6_durations, mp6_events, third_durations, third_events = (
        _survival_fixture()
    )
    logrank = log_rank_test(mp6_durations, mp6_events, placebo_durations, placebo_events)
    logrank_ref = logrank_test(
        mp6_durations,
        placebo_durations,
        event_observed_A=mp6_events,
        event_observed_B=placebo_events,
    )
    if logrank is None:
        raise AssertionError("log-rank oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="log_rank",
        metric="chi_square",
        observed=logrank["chi_square"],
        expected=logrank_ref.test_statistic,
        abs_tolerance=1e-9,
        source="lifelines.statistics.logrank_test",
    )
    _add_check(
        checks,
        case="log_rank",
        metric="p_value",
        observed=logrank["p_value"],
        expected=logrank_ref.p_value,
        abs_tolerance=5e-7,
        source="lifelines.statistics.logrank_test",
    )

    arms = [
        (mp6_durations, mp6_events),
        (placebo_durations, placebo_events),
        (third_durations, third_events),
    ]
    weighted = weighted_k_sample_log_rank_test(arms, rho=1.0, gamma=0.0)
    durations = mp6_durations + placebo_durations + third_durations
    events = mp6_events + placebo_events + third_events
    labels = ["mp6"] * len(mp6_durations) + ["placebo"] * len(placebo_durations) + [
        "third"
    ] * len(third_durations)
    weighted_ref = multivariate_logrank_test(
        durations,
        labels,
        event_observed=events,
        weightings="fleming-harrington",
        p=1,
        q=0,
    )
    if weighted is None:
        raise AssertionError("weighted log-rank oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="fleming_harrington_log_rank",
        metric="chi_square",
        observed=weighted["chi_square"],
        expected=weighted_ref.test_statistic,
        abs_tolerance=1e-8,
        source="lifelines.statistics.multivariate_logrank_test(weightings='fleming-harrington')",
    )
    _add_check(
        checks,
        case="fleming_harrington_log_rank",
        metric="p_value",
        observed=weighted["p_value"],
        expected=weighted_ref.p_value,
        abs_tolerance=5e-7,
        source="lifelines.statistics.multivariate_logrank_test(weightings='fleming-harrington')",
    )

    cox = cox_ph_treatment_effect(
        placebo_durations,
        placebo_events,
        mp6_durations,
        mp6_events,
    )
    if cox is None:
        raise AssertionError("Cox PH oracle case unexpectedly degenerated")
    cox_df = pd.DataFrame(
        {
            "duration": placebo_durations + mp6_durations,
            "event": placebo_events + mp6_events,
            "treatment": [0] * len(placebo_durations) + [1] * len(mp6_durations),
        }
    )
    cox_ref = CoxPHFitter()
    cox_ref.fit(cox_df, duration_col="duration", event_col="event", formula="treatment")
    _add_check(
        checks,
        case="cox_ph",
        metric="log_hazard_ratio",
        observed=cox["log_hazard_ratio"],
        expected=cox_ref.params_["treatment"],
        abs_tolerance=5e-7,
        source="lifelines.CoxPHFitter",
    )
    _add_check(
        checks,
        case="cox_ph",
        metric="standard_error",
        observed=cox["standard_error"],
        expected=cox_ref.standard_errors_["treatment"],
        abs_tolerance=5e-7,
        source="lifelines.CoxPHFitter",
    )
    _add_check(
        checks,
        case="cox_ph",
        metric="hazard_ratio",
        observed=cox["hazard_ratio"],
        expected=cox_ref.hazard_ratios_["treatment"],
        abs_tolerance=5e-7,
        source="lifelines.CoxPHFitter",
    )


def _check_supporting_statistical_utilities(checks: list[Check]) -> None:
    import numpy as np
    from scipy import stats as scipy_stats
    from statsmodels.stats.multitest import multipletests

    from app.backend.app.stats.cuped import adjusted_variance, cuped_theta
    from app.backend.app.stats.guardrail import (
        DECREASE_IS_BAD,
        INCREASE_IS_BAD,
        STATUS_BREACHED,
        STATUS_OK,
        evaluate_guardrail,
        harm_in_direction,
    )
    from app.backend.app.stats.multiple_testing import (
        benjamini_hochberg,
        holm_bonferroni,
    )
    from app.backend.app.stats.sequential import obrien_fleming_boundaries
    from app.backend.app.stats.srm import chi_square_srm

    srm = chi_square_srm([530, 470], [0.5, 0.5])
    srm_ref = scipy_stats.chisquare([530, 470], f_exp=[500, 500])
    _add_check(
        checks,
        case="srm_chi_square",
        metric="statistic",
        observed=srm[0],
        expected=srm_ref.statistic,
        abs_tolerance=1e-12,
        source="scipy.stats.chisquare",
    )
    _add_check(
        checks,
        case="srm_chi_square",
        metric="p_value",
        observed=srm[1],
        expected=srm_ref.pvalue,
        abs_tolerance=5e-7,
        source="scipy.stats.chisquare",
    )

    pvalues = [0.001, 0.02, 0.04, 0.2, 0.8]
    bh = benjamini_hochberg(pvalues, q=0.05)
    bh_reject, bh_adjusted, _, _ = multipletests(pvalues, alpha=0.05, method="fdr_bh")
    holm = holm_bonferroni(pvalues, alpha=0.05)
    holm_reject, holm_adjusted, _, _ = multipletests(pvalues, alpha=0.05, method="holm")
    for index, (observed, expected) in enumerate(
        zip(bh["adjusted_pvalues"], bh_adjusted, strict=True)
    ):
        _add_check(
            checks,
            case="benjamini_hochberg",
            metric=f"adjusted_pvalue[{index}]",
            observed=observed,
            expected=expected,
            abs_tolerance=1e-12,
            source="statsmodels.stats.multitest.multipletests(method='fdr_bh')",
        )
    for index, (observed, expected) in enumerate(zip(bh["rejected"], bh_reject, strict=True)):
        _add_check(
            checks,
            case="benjamini_hochberg",
            metric=f"rejected[{index}]",
            observed=float(observed),
            expected=float(expected),
            abs_tolerance=0.0,
            source="statsmodels.stats.multitest.multipletests(method='fdr_bh')",
        )
    for index, (observed, expected) in enumerate(
        zip(holm["adjusted_pvalues"], holm_adjusted, strict=True)
    ):
        _add_check(
            checks,
            case="holm_bonferroni",
            metric=f"adjusted_pvalue[{index}]",
            observed=observed,
            expected=expected,
            abs_tolerance=1e-12,
            source="statsmodels.stats.multitest.multipletests(method='holm')",
        )
    for index, (observed, expected) in enumerate(zip(holm["rejected"], holm_reject, strict=True)):
        _add_check(
            checks,
            case="holm_bonferroni",
            metric=f"rejected[{index}]",
            observed=float(observed),
            expected=float(expected),
            abs_tolerance=0.0,
            source="statsmodels.stats.multitest.multipletests(method='holm')",
        )

    sigma_xx = [[4.0, 1.0], [1.0, 9.0]]
    sigma_xy = [2.0, 3.0]
    theta = cuped_theta(sigma_xx, sigma_xy)
    if theta is None:
        raise AssertionError("CUPED oracle case unexpectedly degenerated")
    theta_ref = np.linalg.solve(np.array(sigma_xx), np.array(sigma_xy))
    for index, (observed, expected) in enumerate(zip(theta, theta_ref, strict=True)):
        _add_check(
            checks,
            case="cuped_theta",
            metric=f"theta[{index}]",
            observed=observed,
            expected=expected,
            abs_tolerance=1e-12,
            source="numpy.linalg.solve",
        )
    variance = adjusted_variance(25.0, theta, sigma_xy, sigma_xx)
    variance_ref = 25.0 - 2.0 * float(np.dot(theta_ref, sigma_xy)) + float(
        theta_ref.T @ np.array(sigma_xx) @ theta_ref
    )
    _add_check(
        checks,
        case="cuped_adjusted_variance",
        metric="variance",
        observed=variance,
        expected=variance_ref,
        abs_tolerance=1e-12,
        source="numpy quadratic form",
    )

    for n_looks in range(2, 6):
        boundaries = obrien_fleming_boundaries(n_looks, alpha=0.05)
        information = np.arange(1, n_looks + 1, dtype=float) / n_looks
        correlation = np.sqrt(
            np.minimum.outer(information, information)
            / np.maximum.outer(information, information)
        )
        z_boundaries = np.array([look["z_boundary"] for look in boundaries])
        survival_probability = scipy_stats.multivariate_normal.cdf(
            z_boundaries,
            mean=np.zeros(n_looks),
            cov=correlation,
            lower_limit=-z_boundaries,
            maxpts=1_000_000,
            abseps=1e-7,
            releps=1e-7,
            rng=np.random.default_rng(20260902 + n_looks),
        )
        _add_check(
            checks,
            case="obrien_fleming_boundaries",
            metric=f"scipy_type_i_k={n_looks}",
            observed=1.0 - survival_probability,
            expected=0.05,
            abs_tolerance=2e-4,
            source="scipy.stats.multivariate_normal rectangular crossing probability",
        )

    guardrail = evaluate_guardrail(0.12, 0.0004, direction=INCREASE_IS_BAD, margin=0.05)
    if guardrail is None:
        raise AssertionError("guardrail oracle case unexpectedly degenerated")
    guardrail_z = (0.12 - 0.05) / math.sqrt(0.0004)
    _add_check(
        checks,
        case="guardrail_noninferiority",
        metric="p_value",
        observed=guardrail["p_value"],
        expected=1.0 - scipy_stats.norm.cdf(guardrail_z),
        abs_tolerance=1e-12,
        source="scipy.stats.norm.cdf one-sided reference",
    )
    _add_check(
        checks,
        case="guardrail_noninferiority",
        metric="breached_status",
        observed=float(guardrail["status"] == STATUS_BREACHED),
        expected=1.0,
        abs_tolerance=0.0,
        source="one-sided lower-bound duality",
    )
    _add_check(
        checks,
        case="guardrail_noninferiority",
        metric="decrease_is_bad_harm_sign",
        observed=harm_in_direction(0.12, DECREASE_IS_BAD),
        expected=-0.12,
        abs_tolerance=0.0,
        source="directed harm sign contract",
    )
    ok_guardrail = evaluate_guardrail(0.12, 0.0004, direction=DECREASE_IS_BAD, margin=0.0)
    if ok_guardrail is None:
        raise AssertionError("guardrail OK oracle case unexpectedly degenerated")
    _add_check(
        checks,
        case="guardrail_noninferiority",
        metric="improvement_status_ok",
        observed=float(ok_guardrail["status"] == STATUS_OK),
        expected=1.0,
        abs_tolerance=0.0,
        source="directed harm sign contract",
    )


def _check_c05_independent_oracles(checks: list[Check]) -> None:
    import numpy as np
    import statsmodels.api as sm
    from scipy import integrate as scipy_integrate
    from scipy import stats as scipy_stats
    from statsmodels.stats.power import NormalIndPower
    from statsmodels.stats.proportion import proportion_effectsize

    from app.backend.app.services.live_stats.cuped import _build_cuped_block
    from app.backend.app.services.monte_carlo_service import (
        beta_probability_treatment_beats_control,
    )
    from app.backend.app.stats.always_valid import always_valid_p_value
    from app.backend.app.stats.binary import calculate_binary_sample_size
    from app.backend.app.stats.continuous import calculate_continuous_sample_size
    from app.backend.app.stats.stratification import (
        combine_strata,
        continuous_point_variance,
        stratum_difference,
    )

    power_solver = NormalIndPower()
    allocations = (("50/50", (0.5, 0.5)), ("90/10", (0.9, 0.1)))
    binary_effect_size = abs(proportion_effectsize(0.1, 0.11))
    for label, allocation in allocations:
        ratio = allocation[1] / allocation[0]
        binary = calculate_binary_sample_size(
            baseline_rate=0.1,
            mde_pct=10.0,
            alpha=0.05,
            power=0.8,
            traffic_split=allocation,
        )
        binary_control_reference = power_solver.solve_power(
            effect_size=binary_effect_size,
            alpha=0.05,
            power=0.8,
            ratio=ratio,
            alternative="two-sided",
        )
        _add_check(
            checks,
            case="binary_sample_size",
            metric=f"total_n_{label}",
            observed=binary["total_sample_size"],
            expected=binary_control_reference * (1.0 + ratio),
            abs_tolerance=2.0,
            rel_tolerance=0.02,
            source="statsmodels.stats.power.NormalIndPower with proportion_effectsize",
        )

        continuous = calculate_continuous_sample_size(
            baseline_mean=100.0,
            std_dev=20.0,
            mde_pct=5.0,
            alpha=0.05,
            power=0.8,
            traffic_split=allocation,
        )
        continuous_control_reference = power_solver.solve_power(
            effect_size=0.25,
            alpha=0.05,
            power=0.8,
            ratio=ratio,
            alternative="two-sided",
        )
        _add_check(
            checks,
            case="continuous_sample_size",
            metric=f"total_n_{label}",
            observed=continuous["total_sample_size"],
            expected=continuous_control_reference * (1.0 + ratio),
            abs_tolerance=2.0,
            rel_tolerance=0.003,
            source="statsmodels.stats.power.NormalIndPower",
        )

    raw_strata = (
        (
            np.array([9.0, 10.0, 11.0, 12.0]),
            np.array([11.0, 12.0, 12.0, 13.0, 14.0]),
        ),
        (
            np.array([18.0, 19.0, 20.0, 20.0, 21.0, 22.0]),
            np.array([20.0, 21.0, 22.0, 23.0, 24.0]),
        ),
    )
    production_strata: list[dict[str, Any]] = []
    stratum_references: list[tuple[int, float, float]] = []
    for control_values, treatment_values in raw_strata:
        control = continuous_point_variance(
            float(control_values.sum()),
            float(np.dot(control_values, control_values)),
            len(control_values),
        )
        treatment = continuous_point_variance(
            float(treatment_values.sum()),
            float(np.dot(treatment_values, treatment_values)),
            len(treatment_values),
        )
        if control is None or treatment is None:
            raise AssertionError("post-stratification oracle fixture unexpectedly degenerated")
        difference = stratum_difference(control, treatment)
        stratum_size = len(control_values) + len(treatment_values)
        production_strata.append({"n": stratum_size, **difference})
        reference_delta = float(treatment_values.mean() - control_values.mean())
        reference_variance = float(
            treatment_values.var(ddof=1) / len(treatment_values)
            + control_values.var(ddof=1) / len(control_values)
        )
        stratum_references.append((stratum_size, reference_delta, reference_variance))

    post_stratified = combine_strata(production_strata, alpha=0.05)
    if post_stratified is None:
        raise AssertionError("post-stratification oracle case unexpectedly degenerated")
    total_stratum_size = sum(item[0] for item in stratum_references)
    reference_effect = sum(
        size / total_stratum_size * delta
        for size, delta, _variance in stratum_references
    )
    reference_variance = sum(
        (size / total_stratum_size) ** 2 * variance
        for size, _delta, variance in stratum_references
    )
    reference_standard_error = math.sqrt(reference_variance)
    reference_p_value = 2.0 * scipy_stats.norm.sf(
        abs(reference_effect / reference_standard_error)
    )
    for metric, expected in (
        ("effect", reference_effect),
        ("variance", reference_variance),
        ("standard_error", reference_standard_error),
        ("p_value", reference_p_value),
    ):
        _add_check(
            checks,
            case="post_stratification",
            metric=metric,
            observed=post_stratified[metric],
            expected=expected,
            abs_tolerance=1e-12,
            source="NumPy sample moments and scipy.stats.norm reference",
        )

    control_x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    control_y = np.array([10.0, 13.0, 13.0, 16.0, 18.0, 19.0])
    treatment_x = np.array([2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
    treatment_y = np.array([14.0, 15.0, 18.0, 20.0, 21.0, 24.0])

    def cuped_arm(index: int, x_values: Any, y_values: Any) -> dict[str, Any]:
        centered_x = x_values - x_values.mean()
        centered_y = y_values - y_values.mean()
        return {
            "variation_index": index,
            "n": len(x_values),
            "sum_y": float(y_values.sum()),
            "sum_y2": float(np.dot(y_values, y_values)),
            "sum_x": [float(x_values.sum())],
            "sum_xy": [float(np.dot(x_values, y_values))],
            "sum_xx": [[float(np.dot(x_values, x_values))]],
            "centered_syy": float(np.dot(centered_y, centered_y)),
            "centered_sxy": [float(np.dot(centered_x, centered_y))],
            "centered_sxx": [[float(np.dot(centered_x, centered_x))]],
        }

    control_n = len(control_x)
    treatment_n = len(treatment_x)
    cuped_block = _build_cuped_block(
        metric_type="continuous",
        alpha=0.05,
        variants_count=2,
        exposed_total=control_n + treatment_n,
        exposed_by_index={0: control_n, 1: treatment_n},
        cuped_aggregates={
            "covariate_names": ["pre_period"],
            "variations": [
                cuped_arm(0, control_x, control_y),
                cuped_arm(1, treatment_x, treatment_y),
            ],
        },
    )
    cuped_comparison = cuped_block["comparisons"][0]
    cuped_analysis = cuped_comparison["analysis"]
    if cuped_comparison["status"] != "ok" or cuped_analysis is None:
        raise AssertionError("live CUPED oracle case unexpectedly degenerated")

    outcomes = np.concatenate((control_y, treatment_y))
    covariate = np.concatenate((control_x, treatment_x))
    treatment_indicator = np.concatenate(
        (np.zeros(control_n), np.ones(treatment_n))
    )
    design_matrix = sm.add_constant(
        np.column_stack((treatment_indicator, covariate))
    )
    ancova_reference = sm.OLS(outcomes, design_matrix).fit()
    for metric, observed, expected, tolerance in (
        ("theta", cuped_block["theta"], ancova_reference.params[2], 5e-7),
        (
            "observed_effect",
            cuped_analysis["observed_effect"],
            ancova_reference.params[1],
            5e-5,
        ),
        (
            "test_statistic",
            cuped_analysis["test_statistic"],
            ancova_reference.tvalues[1],
            5e-5,
        ),
        ("p_value", cuped_analysis["p_value"], ancova_reference.pvalues[1], 5e-7),
    ):
        _add_check(
            checks,
            case="live_cuped_ancova",
            metric=metric,
            observed=observed,
            expected=expected,
            abs_tolerance=tolerance,
            source="statsmodels.api.OLS treatment-plus-covariate ANCOVA",
        )

    alpha = 0.05
    path_count = 20_000
    final_sample_size = 100
    null_generator = np.random.Generator(np.random.PCG64(20260902))
    null_paths = null_generator.standard_normal((path_count, final_sample_size))
    running_sums = np.cumsum(null_paths, axis=1)
    rejected = np.zeros(path_count, dtype=bool)
    for sample_size in range(10, final_sample_size + 1, 10):
        variance = 1.0 / sample_size
        effects = running_sums[:, sample_size - 1] / sample_size
        p_values = np.fromiter(
            (
                always_valid_p_value(float(effect), variance, mixture_variance=0.04)
                for effect in effects
            ),
            dtype=float,
            count=path_count,
        )
        rejected |= p_values < alpha
    empirical_type_i = float(np.mean(rejected))
    _add_check(
        checks,
        case="always_valid_msprt_type_i",
        metric="ten_looks_null_rejection_rate",
        observed=empirical_type_i,
        expected=0.0,
        abs_tolerance=0.055,
        source="20,000-path N(0,1) null simulation at ten sequential looks",
    )

    beta_cases = (
        (100, 10, 100, 12),
        (250, 40, 120, 25),
        (40, 3, 60, 12),
    )
    for control_users, control_conversions, treatment_users, treatment_conversions in beta_cases:
        observed_probability = beta_probability_treatment_beats_control(
            control_users=control_users,
            control_conversions=control_conversions,
            treatment_users=treatment_users,
            treatment_conversions=treatment_conversions,
        )
        control_alpha = control_conversions + 1
        control_beta = control_users - control_conversions + 1
        treatment_alpha = treatment_conversions + 1
        treatment_beta = treatment_users - treatment_conversions + 1
        reference_probability, _error = scipy_integrate.quad(
            lambda probability,
            ta=treatment_alpha,
            tb=treatment_beta,
            ca=control_alpha,
            cb=control_beta: scipy_stats.beta.pdf(probability, ta, tb)
            * scipy_stats.beta.cdf(probability, ca, cb),
            0.0,
            1.0,
            epsabs=1e-12,
            epsrel=1e-12,
            limit=200,
        )
        _add_check(
            checks,
            case="beta_probability_treatment_beats_control",
            metric=(
                f"control={control_conversions}/{control_users},"
                f"treatment={treatment_conversions}/{treatment_users}"
            ),
            observed=observed_probability,
            expected=reference_probability,
            abs_tolerance=1e-10,
            source="scipy.integrate.quad of independent Beta PDF/CDF product",
        )


def _check_supported_method(checks: list[Check]) -> None:
    from statsmodels.stats.proportion import (
        confint_proportions_2indep,
        proportions_ztest,
    )

    from app.backend.app.evidence.stats_kernel import (
        AnalysisPlan,
        BinaryArmStatistics,
        BinarySufficientStatistics,
        LegacyStatsKernelAdapter,
        StatsKernelBuild,
        StatsKernelInputLineage,
        StatsKernelRequest,
    )

    alpha = 0.05
    control_conversions, control_users = 100, 1000
    treatment_conversions, treatment_users = 130, 1000
    digest = "sha256:" + "0" * 64
    result = LegacyStatsKernelAdapter(
        StatsKernelBuild(
            git_commit="0" * 40,
            build_digest=digest,
            dependency_lock_digest=digest,
        )
    ).analyze(
        StatsKernelRequest(
            plan=AnalysisPlan(alpha=alpha),
            aggregates=BinarySufficientStatistics(
                control=BinaryArmStatistics(
                    intervention_id="control",
                    conversions=control_conversions,
                    users=control_users,
                ),
                treatment=BinaryArmStatistics(
                    intervention_id="treatment",
                    conversions=treatment_conversions,
                    users=treatment_users,
                ),
            ),
            lineage=StatsKernelInputLineage(
                protocol_revision_id=digest,
                metric_id="oracle_binary_metric",
                metric_version="v1",
                metric_digest=digest,
                query_ids=(digest,),
                source_snapshot_ids=("oracle_snapshot",),
            ),
        )
    )
    expected_statistic, expected_p_value = proportions_ztest(
        (treatment_conversions, control_conversions),
        (treatment_users, control_users),
        alternative="two-sided",
        prop_var=False,
    )
    expected_lower, expected_upper = confint_proportions_2indep(
        treatment_conversions,
        treatment_users,
        control_conversions,
        control_users,
        method="newcomb",
        compare="diff",
        alpha=alpha,
    )
    comparisons = (
        (
            "test_statistic",
            result.diagnostics.test_statistic,
            expected_statistic,
            1e-4,
            "statsmodels.stats.proportion.proportions_ztest",
        ),
        (
            "p_value",
            result.estimate.uncertainty.p_value,
            expected_p_value,
            1e-6,
            "statsmodels.stats.proportion.proportions_ztest",
        ),
        (
            "interval_lower",
            result.estimate.uncertainty.lower,
            expected_lower,
            1e-6,
            "statsmodels.stats.proportion.confint_proportions_2indep(method='newcomb')",
        ),
        (
            "interval_upper",
            result.estimate.uncertainty.upper,
            expected_upper,
            1e-6,
            "statsmodels.stats.proportion.confint_proportions_2indep(method='newcomb')",
        ),
    )
    for metric, observed, expected, tolerance, source in comparisons:
        _add_check(
            checks,
            case="binary_pooled_z_newcombe",
            metric=metric,
            observed=observed,
            expected=expected,
            abs_tolerance=tolerance,
            source=source,
        )


def _load_salk_fixture() -> dict[str, Any]:
    return json.loads(SALK_FIXTURE_PATH.read_text(encoding="utf-8"))


def _check_salk_published_binary(checks: list[Check]) -> None:
    from app.backend.app.evidence.stats_kernel import (
        AnalysisPlan,
        BinaryArmStatistics,
        BinarySufficientStatistics,
        LegacyStatsKernelAdapter,
        StatsKernelBuild,
        StatsKernelInputLineage,
        StatsKernelRequest,
    )

    fixture = _load_salk_fixture()
    inputs = fixture["inputs"]
    provenance = fixture["computed_output_provenance"]
    source = "statsmodels outputs on published counts; " + str(SALK_FIXTURE_PATH.relative_to(ROOT_DIR))

    def compare(metric: str, observed: Any, expected: Any) -> None:
        tolerance = fixture["tolerances"][metric]
        _add_check(
            checks, case="salk_1954_binary", metric=metric,
            observed=observed, expected=expected,
            abs_tolerance=float(tolerance["absolute"]),
            rel_tolerance=float(tolerance["relative"]), source=source,
        )

    # The PDF is not vendored: compare its recorded digest to the authenticated
    # controller value, not to a newly fetched file. Input and exporter hashes
    # check local integrity independently of rounded statistical outputs.
    compare("source_sha256", fixture["published_input_provenance"]["scan"]["sha256"] == SALK_SOURCE_SHA256, True)
    input_digest = hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    compare("input_sha256", input_digest == fixture["input_sha256"] == SALK_INPUT_SHA256, True)
    exporter_digest = hashlib.sha256((ROOT_DIR / "scripts/export_r203_salk_analysis.py").read_bytes()).hexdigest()
    compare("exporter_sha256", exporter_digest == provenance["exporter_sha256"], True)

    # Provenance and conventions are not covered by the digests above: a missing
    # source, another statsmodels or a reversed orientation is not a PASS.
    def pinned(metric: str, observed: Any, expected: Any) -> None:
        _add_check(
            checks, case="salk_1954_binary", metric=metric, observed=observed == expected,
            expected=True, abs_tolerance=0.0, source=source,
        )

    published = fixture.get("published_input_provenance") or {}
    locator = published.get("locator") or {}
    pinned("source_provenance", (
        (published.get("scan") or {}).get("url"),
        (locator.get("table"), locator.get("row"), locator.get("scan_pdf_page")),
        (published.get("transcription") or {}).get("review_status"),
    ), (SALK_SOURCE_URL, SALK_LOCATOR, SALK_REVIEW_STATUS))
    pinned("computed_with", (
        provenance.get("label"), (provenance.get("dependencies") or {}).get("statsmodels"),
    ), SALK_COMPUTED_WITH)
    design = fixture.get("design") or {}
    pinned("design_conventions", tuple(design.get(key) for key in (
        "alpha", "alternative", "null_difference", "effect_measure", "arm_orientation", "z_variance",
        "continuity_correction",
    )), SALK_DESIGN)

    # A synthetic build identity keeps this oracle independent of dirty-tree and
    # release metadata. The scientific inputs and references come from the fixture.
    digest = "sha256:" + "0" * 64
    result = LegacyStatsKernelAdapter(StatsKernelBuild(
        git_commit="0" * 40, build_digest=digest, dependency_lock_digest=digest,
    )).analyze(StatsKernelRequest(
        plan=AnalysisPlan(alpha=float(fixture["design"]["alpha"])),
        aggregates=BinarySufficientStatistics(
            control=BinaryArmStatistics(**inputs["control"]),
            treatment=BinaryArmStatistics(**inputs["treatment"]),
        ),
        lineage=StatsKernelInputLineage(
            protocol_revision_id=digest, metric_id="paralytic_poliomyelitis", metric_version="v1",
            metric_digest=digest, query_ids=(digest,), source_snapshot_ids=("salk_1954_placebo_areas",),
        ),
    ))
    for arm in ("control", "treatment"):
        aggregate = getattr(result.aggregates, arm)
        for count in ("conversions", "users"):
            compare(f"{arm}_{count}", getattr(aggregate, count), inputs[arm][count])
        compare(f"{arm}_intervention_id", aggregate.intervention_id == inputs[arm]["intervention_id"], True)
    observed = {
        "control_rate": result.estimate.control_rate,
        "treatment_rate": result.estimate.treatment_rate,
        "effect": result.estimate.point_estimate,
        "test_statistic": result.diagnostics.test_statistic,
        "p_value": result.estimate.uncertainty.p_value,
        "interval_lower": result.estimate.uncertainty.lower,
        "interval_upper": result.estimate.uncertainty.upper,
    }
    for metric, value in observed.items():
        compare(metric, value, fixture["expected"][metric])


def _load_cuped_fixture() -> dict[str, Any]:
    return json.loads(CUPED_FIXTURE_PATH.read_text(encoding="utf-8"))


def _cuped_expected_fields(covariate_count: int) -> list[str]:
    return [
        *(f"theta_{index + 1}" for index in range(covariate_count)),
        "control_adjusted_mean", "treatment_adjusted_mean",
        *CUPED_ANALYSIS_FIELDS, "variance_reduction_pct",
    ]


def _cuped_tolerance_key(field: str) -> str:
    if field.startswith("theta_"):
        return "theta"
    if field.endswith("_adjusted_mean"):
        return "adjusted_mean"
    if field in ("ci_lower", "ci_upper"):
        return "ci"
    return field


def _load_cuped_second_fixture() -> dict[str, Any]:
    return json.loads(CUPED_SECOND_FIXTURE_PATH.read_text(encoding="utf-8"))


def _cuped_closed_form_reference(rows: Any, covariate_count: int, alpha: float) -> dict[str, Any]:
    """Recompute every stored reference number from the stored rows.

    NumPy least squares and the SciPy Student t, without statsmodels: a
    reference value that was edited, replaced or left nonfinite does not agree
    with it, whatever production returns. The result mirrors the fixture's
    ``expected`` block and the numeric part of its ``reference`` block.
    """
    import numpy as np
    from scipy import stats as scipy_stats

    treatment = rows[:, 0]
    covariates = rows[:, 1 : covariate_count + 1]
    outcome = rows[:, covariate_count + 1]
    design = np.column_stack([np.ones(len(outcome)), treatment, covariates])
    coefficients, _residuals, rank, _singular = np.linalg.lstsq(design, outcome, rcond=None)
    residual = outcome - design @ coefficients
    residual_df = len(outcome) - int(rank)
    sse = float(residual @ residual)
    covariance = sse / residual_df * np.linalg.inv(design.T @ design)
    standard_errors = np.sqrt(np.diag(covariance))
    t_values = coefficients / standard_errors
    half_widths = float(scipy_stats.t.ppf(1 - alpha / 2, residual_df)) * standard_errors
    fit = np.column_stack([
        coefficients, standard_errors, t_values, 2 * scipy_stats.t.sf(np.abs(t_values), residual_df),
        coefficients - half_widths, coefficients + half_widths,
    ])
    grand_mean = covariates.mean(axis=0)
    slopes = coefficients[2:]
    arms: dict[str, Any] = {}
    within_sxx = np.zeros((covariate_count, covariate_count))
    within_sxy = np.zeros(covariate_count)
    within_syy = 0.0
    raw_estimator_variance = 0.0
    for arm, flag in (("control", 0.0), ("treatment", 1.0)):
        mask = treatment == flag
        arm_x, arm_y = covariates[mask], outcome[mask]
        centered_x, centered_y = arm_x - arm_x.mean(axis=0), arm_y - arm_y.mean()
        within_sxx += centered_x.T @ centered_x
        within_sxy += centered_x.T @ centered_y
        within_syy += float(centered_y @ centered_y)
        raw_estimator_variance += float(arm_y.var(ddof=1)) / int(mask.sum())
        arms[arm] = {
            "treatment_indicator": flag,
            "n": float(mask.sum()),
            "mean_y": float(arm_y.mean()),
            "mean_x": arm_x.mean(axis=0).tolist(),
            "sample_variance_y": float(arm_y.var(ddof=1)),
            "adjusted_mean": float(arm_y.mean() - slopes @ (arm_x.mean(axis=0) - grand_mean)),
        }
    expected = {f"theta_{index + 1}": float(slopes[index]) for index in range(covariate_count)}
    expected.update({
        "control_adjusted_mean": arms["control"]["adjusted_mean"],
        "treatment_adjusted_mean": arms["treatment"]["adjusted_mean"],
        "observed_effect": float(fit[1, 0]),
        "test_statistic": float(fit[1, 2]),
        "p_value": float(fit[1, 3]),
        "ci_lower": float(fit[1, 4]),
        "ci_upper": float(fit[1, 5]),
        "variance_reduction_pct": 100 * (1 - float(covariance[1, 1]) / raw_estimator_variance),
    })
    reference = {
        "rank": float(rank),
        "residual_df": float(residual_df),
        "sse": sse,
        "treatment_standard_error": float(standard_errors[1]),
        "raw_estimator_variance": raw_estimator_variance,
        "grand_covariate_mean": grand_mean.tolist(),
        "arms": arms,
        "within_arm_centered_cross_products": {
            "sxx": within_sxx.tolist(), "sxy": within_sxy.tolist(), "syy": within_syy,
        },
        "fit": fit.tolist(),
        "coefficient_covariance": covariance.tolist(),
    }
    return {"expected": expected, "reference": reference}


def _cuped_metadata_digest(fixture: dict[str, Any], provenance_key: str) -> str:
    """Digest of a fixture without its cases and its exporter digest.

    The cases are verified number by number and the exporter digest against
    the script itself; this covers the rest, so that no descriptive field can
    be dropped or reworded while the case still passes.
    """
    metadata = {key: value for key, value in fixture.items() if key != "cases"}
    provenance = metadata.get(provenance_key)
    if isinstance(provenance, dict):
        metadata[provenance_key] = {key: value for key, value in provenance.items() if key != "exporter_sha256"}
    return hashlib.sha256(json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _cuped_max_gap(stored: Any, other: Any, *, relative: bool = False) -> float:
    """Largest gap between two blocks of the same shape.

    Infinite when a key or an element is missing or extra, or when a value is
    not a finite number (a boolean is not a number): an incomplete block is
    not an agreement. ``relative`` divides each gap by the larger magnitude,
    for p-values that an absolute tolerance cannot tell from zero.
    """
    if isinstance(other, dict):
        if not isinstance(stored, dict) or sorted(stored) != sorted(other):
            return math.inf
        return max(
            (_cuped_max_gap(stored[key], value, relative=relative) for key, value in other.items()), default=math.inf,
        )
    if isinstance(other, list):
        if not isinstance(stored, list) or len(stored) != len(other):
            return math.inf
        return max(
            (_cuped_max_gap(left, right, relative=relative) for left, right in zip(stored, other, strict=True)),
            default=math.inf,
        )
    if isinstance(stored, bool) or isinstance(other, bool):
        return math.inf
    try:
        left, right = float(stored), float(other)
    except (TypeError, ValueError):
        return math.inf
    gap = abs(left - right)
    if relative and gap:
        gap /= max(abs(left), abs(right))
    return gap if math.isfinite(gap) else math.inf


def _cuped_p_column(fit: Any) -> list[Any]:
    """The p column of a stored fit table; a malformed row yields a non-number."""
    if not isinstance(fit, list):
        return []
    return [row[3] if isinstance(row, list) and len(row) == len(CUPED_FIT_COLUMNS) else None for row in fit]


def _cuped_p_relative_gap(stored: list[Any], other: list[Any]) -> float:
    """Largest relative gap between two lists of p-values; infinite unless every one lies in (0, 1]."""
    gap = _cuped_max_gap(stored, other, relative=True)
    if not math.isfinite(gap):
        return math.inf
    return gap if all(0.0 < float(value) <= 1.0 for value in (*stored, *other)) else math.inf


def _check_cuped_multi_covariate(checks: list[Check]) -> None:
    import numpy as np

    from app.backend.app.services.live_stats.cuped import _build_cuped_block

    fixture = _load_cuped_fixture()
    provenance = fixture.get("computed_output_provenance") or {}
    design = fixture.get("design") or {}
    cases = fixture.get("cases") or {}
    source = "statsmodels OLS on constructed complete-case rows; " + str(CUPED_FIXTURE_PATH.relative_to(ROOT_DIR))

    def compare(metric: str, observed: Any, expected: Any, tolerance: str) -> None:
        _add_check(
            checks, case="cuped_multi_covariate", metric=metric,
            observed=math.nan if observed is None else observed, expected=expected,
            abs_tolerance=CUPED_TOLERANCES[tolerance], source=source,
        )

    # Provenance, conventions and tolerances first: a fixture from another
    # producer, with another convention or with wider tolerances is not a PASS.
    def pinned(metric: str, observed: Any, expected: Any) -> None:
        compare(metric, observed == expected, True, "exact")

    exporter_digest = hashlib.sha256((ROOT_DIR / CUPED_EXPORTER).read_bytes()).hexdigest()
    pinned("exporter_sha256", (provenance.get("exporter"), provenance.get("exporter_sha256")), (CUPED_EXPORTER, exporter_digest))
    # Every field outside the cases, named below or not: the identifier, the
    # model and the two derived conventions, every dependency version, the
    # rest of the runtime, the environment, the second call, the rationale of
    # each tolerance, the pointer to the second producer.
    pinned("fixture_metadata_sha256", _cuped_metadata_digest(fixture, "computed_output_provenance"), CUPED_METADATA_SHA256)
    conceptual = fixture.get("conceptual_source") or {}
    pinned("source_provenance", (
        conceptual.get("doi"), conceptual.get("locator"),
        all(isinstance(conceptual.get(key), str) and conceptual[key] for key in ("citation", "author_pdf", "role")),
    ), (*CUPED_SOURCE, True))
    # The interpreter version is read from the runtime block alone: a version
    # written among the dependencies does not stand in for a missing runtime.
    runtime, dependencies = provenance.get("runtime") or {}, provenance.get("dependencies") or {}
    pinned("computed_with", (
        provenance.get("label"), provenance.get("command"), (provenance.get("calls") or [None])[0],
        {name: (runtime if name == "python" else dependencies).get(name) for name in CUPED_COMPUTED_WITH[3]},
    ), CUPED_COMPUTED_WITH)
    pinned("design_conventions", tuple(design.get(key) for key in (
        "alpha", "alternative", "covariance", "inference", "residual_df", "arm_orientation", "complete_case",
    )), CUPED_DESIGN)
    recorded_tolerances = fixture.get("tolerances") or {}
    pinned("tolerances", {
        name: (float(bound["absolute"]), float(bound["relative"])) for name, bound in recorded_tolerances.items()
    }, {
        name: (0.0, value) if name in CUPED_RELATIVE_TOLERANCES else (value, 0.0)
        for name, value in CUPED_TOLERANCES.items()
    })
    case_names = [f"k{count}" for count in CUPED_COVARIATE_COUNTS]
    pinned("case_grid", sorted(cases), case_names)
    second = _load_cuped_second_fixture()
    second_producer = second.get("producer") or {}
    second_cases = second.get("cases") or {}
    pinned("second_producer", (
        second_producer.get("label"), second_producer.get("r_version"), sorted(second_cases),
    ), (*CUPED_SECOND_PRODUCER, case_names))
    second_digest = hashlib.sha256((ROOT_DIR / CUPED_SECOND_EXPORTER).read_bytes()).hexdigest()
    pinned("second_producer_exporter_sha256", (
        second_producer.get("exporter"), second_producer.get("exporter_sha256"),
    ), (CUPED_SECOND_EXPORTER, second_digest))
    # The R platform, command and calls, and any key beside `producer` and `cases`.
    pinned("second_producer_metadata_sha256", _cuped_metadata_digest(second, "producer"), CUPED_SECOND_METADATA_SHA256)
    alpha = float(CUPED_DESIGN[0])

    for covariate_count in CUPED_COVARIATE_COUNTS:
        entry = cases.get(f"k{covariate_count}")
        if entry is None:
            continue  # reported by case_grid
        prefix = f"k={covariate_count}:"
        inputs, reference, expected = entry["inputs"], entry["reference"], entry["expected"]
        names = [f"X{index + 1}" for index in range(covariate_count)]
        fields = _cuped_expected_fields(covariate_count)
        input_digest = hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        pinned(prefix + "input_sha256", (input_digest, entry.get("input_sha256")), (CUPED_INPUT_SHA256[covariate_count],) * 2)
        rows = np.array([[float(value) for value in row] for row in inputs["rows"]], dtype=float)
        treatment = rows[:, 0]
        arm_sizes = {arm: int((treatment == flag).sum()) for arm, flag in (("control", 0.0), ("treatment", 1.0))}
        total = sum(CUPED_ARM_SIZES.values())
        pinned(prefix + "reference_structure", (
            sorted(entry), entry.get("num_covariates"),
            inputs.get("columns"), entry.get("covariate_names"), rows.shape, arm_sizes,
            {arm: (reference.get("arms") or {}).get(arm, {}).get("n") for arm in CUPED_ARM_SIZES},
            reference.get("rank"), reference.get("residual_df"), sorted(expected),
            reference.get("fit_rows"), reference.get("fit_columns"),
        ), (
            CUPED_CASE_KEYS, covariate_count,
            ["T", *names, "y"], names, (total, covariate_count + 2), CUPED_ARM_SIZES, CUPED_ARM_SIZES,
            covariate_count + 2, total - 2 - covariate_count, sorted(fields),
            ["intercept", "T", *names], CUPED_FIT_COLUMNS,
        ))

        # Every stored number, compared or not, against a statsmodels-free refit
        # of the stored rows: a missing, extra, edited or nonfinite value fails.
        closed_form = _cuped_closed_form_reference(rows, covariate_count, alpha)
        labels = ("fit_rows", "fit_columns")
        compare(prefix + "reference_closed_form_max_gap", max(
            _cuped_max_gap(expected, closed_form["expected"]),
            _cuped_max_gap({key: value for key, value in reference.items() if key not in labels}, closed_form["reference"]),
        ), 0.0, "closed_form")
        # The absolute bound above cannot tell a p-value of 1e-30 from zero.
        compare(prefix + "reference_closed_form_p_relative_gap", _cuped_p_relative_gap(
            [expected.get("p_value"), *_cuped_p_column(reference.get("fit"))],
            [closed_form["expected"]["p_value"], *_cuped_p_column(closed_form["reference"]["fit"])],
        ), 0.0, "p_relative")

        # The same fit from R/stats lm on these exact rows (the digest is of the
        # CSV form the R exporter read).
        other = second_cases.get(f"k{covariate_count}") or {}
        csv_rows = "\n".join([",".join(inputs["columns"]), *(",".join(row) for row in inputs["rows"])]) + "\n"
        pinned(prefix + "second_producer_inputs", (
            sorted(other),
            other.get("input_csv_sha256"), other.get("n"), other.get("fit_rows"), other.get("fit_columns"),
            other.get("residual_df"),
        ), (
            CUPED_SECOND_CASE_KEYS,
            hashlib.sha256(csv_rows.encode("utf-8")).hexdigest(), total, ["intercept", "T", *names], CUPED_FIT_COLUMNS,
            total - 2 - covariate_count,
        ))
        shared = ("fit", "sse", "coefficient_covariance")
        compare(prefix + "second_producer_max_gap", _cuped_max_gap(
            {key: other.get(key) for key in shared}, {key: reference.get(key) for key in shared},
        ), 0.0, "second_producer")
        compare(prefix + "second_producer_p_relative_gap", _cuped_p_relative_gap(
            _cuped_p_column(other.get("fit")), _cuped_p_column(reference.get("fit")),
        ), 0.0, "p_relative")

        def aggregate(index: int, flag: float, rows: Any = rows, covariate_count: int = covariate_count) -> dict[str, Any]:
            mask = rows[:, 0] == flag
            arm_x, arm_y = rows[mask, 1 : covariate_count + 1], rows[mask, covariate_count + 1]
            centered_x, centered_y = arm_x - arm_x.mean(axis=0), arm_y - arm_y.mean()
            return {
                "variation_index": index,
                "n": int(mask.sum()),
                "sum_y": float(arm_y.sum()),
                "sum_y2": float(arm_y @ arm_y),
                "sum_x": [float(value) for value in arm_x.sum(axis=0)],
                "sum_xy": [float(value) for value in arm_x.T @ arm_y],
                "sum_xx": [[float(value) for value in row] for row in arm_x.T @ arm_x],
                "centered_syy": float(centered_y @ centered_y),
                "centered_sxy": [float(value) for value in centered_x.T @ centered_y],
                "centered_sxx": [[float(value) for value in row] for row in centered_x.T @ centered_x],
            }

        block = _build_cuped_block(
            metric_type="continuous", alpha=alpha, variants_count=2, exposed_total=total,
            exposed_by_index={0: arm_sizes["control"], 1: arm_sizes["treatment"]},
            cuped_aggregates={"covariate_names": names, "variations": [aggregate(0, 0.0), aggregate(1, 1.0)]},
        )
        comparison = (block.get("comparisons") or [{}])[0]
        analysis = comparison.get("analysis") or {}
        slopes = block.get("covariates") or []
        # A dropped or renamed covariate, or a fallback path, is a different method.
        pinned(prefix + "production_shape", (
            block.get("status"), comparison.get("status"), block.get("num_covariates"),
            [slope.get("name") for slope in slopes],
        ), ("available", "ok", covariate_count, names))
        observed: dict[str, Any] = {}
        for index in range(covariate_count):
            observed[f"theta_{index + 1}"] = slopes[index].get("theta") if index < len(slopes) else None
        for arm in CUPED_ARM_SIZES:
            public_arm = comparison.get(arm) or {}
            compare(prefix + f"{arm}_covariate_users", public_arm.get("covariate_users"), CUPED_ARM_SIZES[arm], "exact")
            observed[f"{arm}_adjusted_mean"] = public_arm.get("adjusted_mean")
        observed.update({field: analysis.get(field) for field in CUPED_ANALYSIS_FIELDS})
        observed["variance_reduction_pct"] = comparison.get("variance_reduction_pct")
        for field in fields:
            compare(prefix + field, observed[field], expected.get(field, math.nan), _cuped_tolerance_key(field))


def _check_detectable_effect(checks: list[Check]) -> None:
    from scipy.optimize import brentq
    from statsmodels.stats.proportion import power_proportions_2indep

    from app.backend.app.evidence.detectable_effect import (
        DetectableEffectBasis,
        calculate_detectable_effect,
    )

    source = "statsmodels.stats.proportion.power_proportions_2indep + scipy.optimize.brentq"
    for baseline, n0, n1, alpha, target in (
        (0.1, 1000, 1000, 0.05, 0.8),
        (0.25, 400, 1600, 0.05, 0.8),
        (0.25, 1600, 400, 0.025, 0.9),
        (0.5, 2, 2, 0.05, 0.8),
        (0.99, 30, 120, 0.01, 0.95),
    ):
        result = calculate_detectable_effect(DetectableEffectBasis(
            alpha=alpha, target_power=target, baseline_rate=baseline,
            baseline_source="protocol", control_users=n0, treatment_users=n1,
        ))
        for item, sign in ((result.increase, 1.0), (result.decrease, -1.0)):
            def reference_power(
                magnitude: float, *, sign: float = sign, baseline: float = baseline,
                n0: int = n0, n1: int = n1, alpha: float = alpha,
            ) -> float:
                return float(power_proportions_2indep(
                    diff=sign * magnitude, prop2=baseline, nobs1=n1,
                    ratio=n0 / n1, alpha=alpha, alternative="two-sided",
                    return_results=False,
                ))

            limit = 1.0 - baseline if sign > 0 else baseline
            attainable = reference_power(limit) >= target
            label = f"p0={baseline},n0={n0},n1={n1},alpha={alpha},target={target},{item.direction}"
            _add_check(
                checks, case="binary_detectable_effect", metric=f"{label}:status",
                observed=item.status == "attainable", expected=attainable,
                abs_tolerance=0.0, source=source,
            )
            if attainable:
                expected = brentq(lambda d, target=target: reference_power(d) - target, 0.0, limit, xtol=1e-14)
                _add_check(
                    checks, case="binary_detectable_effect", metric=f"{label}:value",
                    observed=item.value if item.value is not None else math.nan,
                    expected=expected, abs_tolerance=1e-10, source=source,
                )
            else:
                _add_check(
                    checks, case="binary_detectable_effect", metric=f"{label}:null",
                    observed=item.value is None, expected=True,
                    abs_tolerance=0.0, source=source,
                )


def _survival_fixture() -> tuple[list[float], list[bool], list[float], list[bool], list[float], list[bool]]:
    placebo_durations = [1, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23]
    placebo_events = [True] * len(placebo_durations)
    mp6_raw = [
        (6, True),
        (6, True),
        (6, True),
        (6, False),
        (7, True),
        (9, False),
        (10, True),
        (10, False),
        (11, False),
        (13, True),
        (16, True),
        (17, False),
        (19, False),
        (20, False),
        (22, True),
        (23, True),
        (25, False),
        (32, False),
        (32, False),
        (34, False),
        (35, False),
    ]
    third_raw = [
        (2, True),
        (4, True),
        (5, False),
        (6, True),
        (7, True),
        (9, True),
        (11, False),
        (12, True),
        (14, True),
        (15, False),
        (18, True),
        (21, False),
        (24, True),
        (26, False),
        (30, False),
    ]
    mp6_durations = [float(time) for time, _ in mp6_raw]
    mp6_events = [event for _, event in mp6_raw]
    third_durations = [float(time) for time, _ in third_raw]
    third_events = [event for _, event in third_raw]
    return (
        [float(value) for value in placebo_durations],
        placebo_events,
        mp6_durations,
        mp6_events,
        third_durations,
        third_events,
    )


def _reference_sequential_inflation(
    n_looks: int, alpha: float, power: float, *, order: int = 128, classical: bool = False,
    root_tolerance: float = 1e-12,
) -> tuple[float, float]:
    """Independent SciPy Brownian transition integrals; no production helpers.

    Returns (maximum-N ratio, final z-boundary). The classical option is for
    one-off published-table sanity checks, not a production reference design.
    """
    import numpy as np
    from scipy.optimize import brentq
    from scipy.special import ndtr, roots_legendre
    from scipy.stats import norm

    nodes, weights = roots_legendre(order)
    dt = 1.0 / n_looks
    sd = math.sqrt(dt)
    critical = norm.isf(alpha / 2)
    times = np.arange(1, n_looks + 1) * dt

    def advance(bound: float, x: Any, mass: Any, drift: float) -> tuple[Any, Any]:
        new_x = bound * nodes
        transitions = norm.pdf((new_x[:, None] - x - drift * dt) / sd) / sd
        return new_x, bound * weights * (transitions @ mass)

    def exit_probability(bound: float, x: Any, mass: Any, drift: float) -> float:
        return float(mass @ ndtr((x + drift * dt - bound) / sd))

    def crossing(bounds: Any, drift: float, both: bool = False) -> float:
        x, mass = np.array([0.0]), np.array([1.0])
        probability = 0.0
        for index, bound in enumerate(bounds):
            probability += exit_probability(bound, x, mass, drift)
            if both:
                probability += exit_probability(bound, -x, mass, -drift)
            if index < n_looks - 1:
                x, mass = advance(bound, x, mass, drift)
        return probability

    if classical:
        constant = brentq(
            lambda bound: crossing(np.full(n_looks, bound), 0.0, True) - alpha,
            critical, critical + 2.0, xtol=root_tolerance,
        )
        bounds = np.full(n_looks, constant)
    else:
        bounds = []
        x, mass = np.array([0.0]), np.array([1.0])
        previous_spend = 0.0
        for time in times:
            spend = 2 * norm.sf(critical / math.sqrt(time))
            increment = spend - previous_spend
            # Relative tail equation resolves tiny early spending without the
            # production fallback or cancellation in 1 - survival.
            bound = brentq(
                lambda b, x=x, mass=mass, increment=increment:
                    2 * exit_probability(b, x, mass, 0.0) / increment - 1,
                0.0, critical + 3.0, xtol=root_tolerance,
            )
            bounds.append(bound)
            x, mass = advance(bound, x, mass, 0.0)
            previous_spend = spend

    fixed = critical + norm.ppf(power)
    # fixed + 5 brackets the root on the checked grid; widen it until the sign
    # changes elsewhere (K=20, alpha .999, power .999999: root 21.2 > 9.75).
    upper = fixed + 5.0
    while crossing(bounds, upper) < power:
        upper *= 2
    drift = brentq(
        lambda d: crossing(bounds, d) - power, 0.0, upper, xtol=root_tolerance,
    )
    return float((drift / fixed) ** 2), float(bounds[-1])


def _check_sequential_inflation(checks: list[Check]) -> None:
    from app.backend.app.stats.sequential import sequential_sample_size_inflation

    # Absolute T=2e-8 is a numerical envelope, not a sizing approximation
    # allowance. Across this 36-point grid the independent transition integral
    # changes by <=1.81e-13 (64 vs 128 nodes), <=1.08e-13 (128/xtol=1e-12
    # vs 256/xtol=1e-13), and <=1.97e-11 when xtol is loosened to 1e-10.
    # Production's relative drift bracket of 1e-10 contributes <1.1e-10 to R
    # on this grid. T also conservatively covers the finite 40-step boundary
    # inversion and inherited <=1e-12 early-spending fallback, propagated to R.
    # Public four-decimal boundary/factor rounding is NOT used by this check.
    for alpha in (0.01, 0.05, 0.10):
        for power in (0.80, 0.90):
            for n_looks in (2, 3, 4, 5, 10, 20):
                expected, _ = _reference_sequential_inflation(n_looks, alpha, power)
                _add_check(
                    checks,
                    case="sequential_sample_size_inflation",
                    metric=f"K={n_looks},alpha={alpha},power={power}",
                    observed=sequential_sample_size_inflation(n_looks, alpha, power),
                    expected=expected,
                    abs_tolerance=SEQUENTIAL_INFLATION_TOLERANCE,
                    source="SciPy 128-node Gaussian transition quadrature + brentq (xtol=1e-12)",
                )


def _load_gsdesign_fixture() -> dict[str, Any]:
    return json.loads(GSDESIGN_FIXTURE_PATH.read_text(encoding="utf-8"))


def _null_prefix_crossings(z_bounds: list[float], order: int) -> list[float]:
    """Two-sided first-exit probabilities by look for equal information increments."""
    import numpy as np
    from scipy.special import ndtr, roots_legendre

    # With time measured in looks, S_i = sqrt(i) * Z_i has independent N(0,1)
    # increments. Carry only probability mass that survived all previous looks.
    nodes, weights = roots_legendre(order)
    positions = np.array([0.0])
    surviving_mass = np.array([1.0])
    cumulative = 0.0
    crossings = []
    for look, z in enumerate(z_bounds, start=1):
        limit = math.sqrt(look) * z
        # Integrate the two tails directly so tiny early spending survives rounding.
        tails = ndtr(positions - limit) + ndtr(-positions - limit)
        cumulative += float(tails @ surviving_mass)
        crossings.append(cumulative)
        if look < len(z_bounds):
            next_positions = limit * nodes
            distance = next_positions[:, None] - positions
            density = np.exp(-0.5 * distance**2) / math.sqrt(2 * math.pi)
            surviving_mass = limit * weights * (density @ surviving_mass)
            positions = next_positions
    return crossings


def _load_jt_fixture() -> dict[str, Any]:
    return json.loads(JT_FIXTURE_PATH.read_text(encoding="utf-8"))


def _repo_file_sha256(relative: str) -> str:
    return hashlib.sha256((ROOT_DIR / relative).read_bytes()).hexdigest()


def _gsdesign_provenance_ok(fixture: dict[str, Any]) -> bool:
    producer = fixture["producer"]
    pins = (
        fixture["case"], producer["R"], producer["gsDesign"], producer["gsDesign_remote_sha"],
        producer["quadrature"], producer["reference_resolution"], producer["convergence_resolution"],
    )
    return pins == ("gsdesign_obf", "4.6.2", "4.0.0", GSDESIGN_REMOTE_SHA, "jt", 80, 64) and (
        _repo_file_sha256(producer["exporter"]) == producer["exporter_sha256"]
    )


def _tolerance_comparator(
    checks: list[Check], case: str, tolerances: dict[str, Any], source: str,
) -> Any:
    def compare(metric: str, observed: Any, expected: Any, tolerance: str) -> None:
        bound = tolerances[tolerance]
        _add_check(
            checks, case=case, metric=metric, observed=observed, expected=expected,
            abs_tolerance=float(bound["absolute"]), rel_tolerance=float(bound["relative"]), source=source,
        )

    return compare


def _check_gsdesign_obf(checks: list[Check]) -> None:
    from scipy.stats import norm

    from app.backend.app.stats import sequential

    fixture = _load_gsdesign_fixture()
    looks = sorted(fixture["looks"], key=lambda row: (row["alpha"], row["K"], row["look"]))
    sizing = fixture["inflation"]
    compare = _tolerance_comparator(
        checks, "gsdesign_obf", fixture["tolerances"],
        "gsDesign 4.0.0 (jt quadrature, r=80) via scripts/export_r203_gsdesign.R; cumulative and incremental "
        "alpha are gsDesign-integrated crossing probabilities; " + GSDESIGN_FIXTURE_PATH.relative_to(ROOT_DIR).as_posix(),
    )

    # Provenance, grid and producer validation: a fixture from another producer,
    # design or grid, or one whose reference did not converge, is not a PASS.
    compare("producer_pins_and_exporter_sha256", _gsdesign_provenance_ok(fixture), True, "exact")
    compare("importer_sha256", _repo_file_sha256(R203_IMPORTER) == fixture["importer_sha256"], True, "exact")
    compare("look_grid", [(row["alpha"], row["K"], row["look"]) for row in looks] == [
        (alpha, k, look) for alpha in R203_ALPHAS for k in range(1, 21) for look in range(1, k + 1)
    ], True, "exact")
    compare("inflation_grid", sorted((row["alpha"], row["power"], row["K"]) for row in sizing) == [
        (alpha, power, k) for alpha in R203_ALPHAS for power in R203_POWERS for k in range(1, 21)
    ], True, "exact")
    compare("design_information_times", all(row["t"] == row["look"] / row["K"] for row in looks), True, "exact")
    # Two-sided total Lan-DeMets spending, not one-sided or classical OF bounds.
    compare("design_spending_max_relative_gap", max(
        abs(row["target_cumulative"] / (2 * norm.sf(norm.isf(row["alpha"] / 2) / math.sqrt(row["t"]))) - 1)
        for row in looks
    ), 0.0, "design_spending")
    compare("producer_crossing_vs_target_max", max(
        abs(row["null_cumulative"] - row["target_cumulative"]) for row in looks
    ), 0.0, "crossing_vs_target")
    compare("producer_z_r64_vs_r80_max", max(abs(row["z"] - row["z_r64"]) for row in looks), 0.0, "z_convergence")
    compare("producer_inflation_r64_vs_r80_max", max(
        abs(row["inflation"] - row["inflation_r64"]) for row in sizing
    ), 0.0, "inflation_convergence")
    compare("producer_power_residual_max", max(abs(row["power_residual"]) for row in sizing), 0.0, "power_residual")
    # K=1 is the analytic control for the producer: z_(1-alpha/2) and inflation 1.
    for row in looks:
        if row["K"] == 1:
            compare(f"alpha={row['alpha']}:producer_K1_z", row["z"], norm.isf(row["alpha"] / 2), "z_unrounded")
    for row in sizing:
        if row["K"] == 1:
            compare(
                f"alpha={row['alpha']},power={row['power']}:producer_K1_inflation", row["inflation"], 1.0, "inflation",
            )

    designs: dict[tuple[float, int], list[dict[str, Any]]] = {}
    for row in looks:
        designs.setdefault((row["alpha"], row["K"]), []).append(row)
    for (alpha, k), rows in designs.items():
        public = sequential.obrien_fleming_boundaries(k, alpha)
        unrounded = sequential._obf_design(k, alpha)
        prefix = f"alpha={alpha},K={k}"
        compare(f"{prefix}:looks", len(unrounded) == k and [
            (boundary["look"], boundary["is_final"]) for boundary in public
        ] == [(look, look == k) for look in range(1, k + 1)], True, "exact")
        public_z = [boundary["z_boundary"] for boundary in public]
        rounded_crossings = _null_prefix_crossings(public_z, 128)
        coarse_crossings = _null_prefix_crossings(public_z, 96)
        reference_crossings = _null_prefix_crossings([row["z"] for row in rows], 128)
        for index, (row, boundary, design_look) in enumerate(zip(rows, public, unrounded, strict=False)):
            name = f"{prefix},look={row['look']}"
            compare(f"{name}:info_fraction", boundary["info_fraction"], row["t"], "info_fraction")
            compare(f"{name}:z_boundary", boundary["z_boundary"], row["z"], "z_boundary")
            compare(f"{name}:z_unrounded", design_look.z, row["z"], "z_unrounded")
            compare(
                f"{name}:cumulative_alpha_spent", boundary["cumulative_alpha_spent"], row["null_cumulative"],
                "probability",
            )
            compare(f"{name}:incremental_alpha", boundary["incremental_alpha"], row["null_increment"], "probability")
            compare(f"{name}:p_boundary", boundary["p_boundary"], row["nominal_p"], "probability")
            # Validate the integral against gsProbability on its exact input and
            # against a second resolution on the actual public boundary sequence.
            compare(f"{name}:reference_prefix_crossing", reference_crossings[index], row["null_cumulative"],
                    "crossing_vs_target")
            compare(f"{name}:rounded_prefix_convergence", coarse_crossings[index], rounded_crossings[index],
                    "crossing_vs_target")
            _add_check(
                checks, case="gsdesign_obf", metric=f"{name}:rounded_prefix_crossing",
                observed=rounded_crossings[index], expected=row["null_cumulative"],
                abs_tolerance=row["rounded_prefix_tolerance"],
                source="SciPy Gaussian transition quadrature on public z boundaries vs gsDesign 4.0.0 gsProbability (r=80)",
            )
    for row in sizing:
        compare(
            f"alpha={row['alpha']},power={row['power']},K={row['K']}:inflation",
            sequential.sequential_sample_size_inflation(row["K"], row["alpha"], row["power"]),
            row["inflation"], "inflation",
        )


def _check_jennison_turnbull_classical(checks: list[Check]) -> None:
    table = _load_jt_fixture()
    exported = _load_gsdesign_fixture()
    compare = _tolerance_comparator(
        checks, "jennison_turnbull_classical", table["tolerances"],
        "gsDesign 4.0.0 classical O'Brien-Fleming export (r=80) vs Jennison-Turnbull authors' reprint "
        "Tables 2/4 (pp.42/44) of book Tables 2.3/2.4; " + JT_FIXTURE_PATH.relative_to(ROOT_DIR).as_posix(),
    )
    columns = [(column["alpha"], column["power"]) for column in table["R_B"]["columns"]]
    c_rows, r_rows = table["C_B"]["rows"], table["R_B"]["rows"]
    source = table["source"]
    compare("source_sha256", source["sha256"] == JT_SOURCE_SHA256, True, "exact")
    compare("source_locator", (
        table["case"], source["url"], table["C_B"]["table"], table["C_B"]["page"],
        table["R_B"]["table"], table["R_B"]["page"],
    ) == (
        "jennison_turnbull_classical", "https://people.bath.ac.uk/mascj/papers/crc_book_chapter.pdf",
        "Table 2", 42, "Table 4", 44,
    ), True, "exact")
    compare("importer_sha256", (
        _repo_file_sha256(R203_IMPORTER) == table["importer_sha256"] == exported["importer_sha256"]
    ), True, "exact")
    compare("gsdesign_producer_pins_and_exporter_sha256", _gsdesign_provenance_ok(exported), True, "exact")
    # Printed cells stay decimal strings with the table's three decimals.
    compare("table_grid", (
        tuple(table["alphas"]) == R203_ALPHAS
        and columns == [(alpha, power) for power in R203_POWERS for alpha in R203_ALPHAS]
        and tuple(c_rows) == tuple(map(str, JT_KS))
        and tuple(r_rows) == tuple(map(str, JT_KS))
        and all(len(row) == 3 for row in c_rows.values())
        and all(len(row) == 6 for row in r_rows.values())
        and all(
            isinstance(cell, str) and len(cell) == 5 and cell[1] == "."
            for row in (*c_rows.values(), *r_rows.values()) for cell in row
        )
    ), True, "exact")
    classical = {(row["alpha"], row["K"]): row for row in exported["classical"]}
    compare("producer_C_B_r64_vs_r80_max", max(
        abs(row["C_B"] - row["C_B_r64"]) for row in classical.values()
    ), 0.0, "classical_convergence")
    compare("producer_R_B_r64_vs_r80_max", max(
        abs(row["R_B"][power] - row["R_B_r64"][power]) for row in classical.values() for power in row["R_B"]
    ), 0.0, "classical_convergence")
    # A missing printed row or exported design leaves table_grid failing (or a
    # KeyError) rather than silently shortening the comparison.
    for k in JT_KS:
        for alpha, printed in zip(table["alphas"], c_rows.get(str(k), ()), strict=False):
            compare(f"K={k},alpha={alpha}:C_B", classical[(alpha, k)]["C_B"], printed, "printed_3dp")
        for (alpha, power), printed in zip(columns, r_rows.get(str(k), ()), strict=False):
            compare(
                f"K={k},alpha={alpha},power={power}:R_B", classical[(alpha, k)]["R_B"][str(power)], printed,
                "printed_3dp",
            )


def _run_oracle(case: str | None = None) -> dict[str, Any]:
    _bound_scientific_library_threads()
    _assert_oracle_dependencies()
    checks: list[Check] = []
    if case is None:
        _check_student_and_distribution_tails(checks)
        _check_binary_and_exact_family(checks)
        _check_continuous_and_robust_family(checks)
        _check_paired_family(checks)
        _check_ratio_and_categorical_family(checks)
        _check_omnibus_survival_and_cox(checks)
        _check_supporting_statistical_utilities(checks)
        _check_c05_independent_oracles(checks)
        _check_supported_method(checks)
        _check_detectable_effect(checks)
    if case in (None, "salk_1954_binary"):
        _check_salk_published_binary(checks)
    if case in (None, "cuped_multi_covariate"):
        _check_cuped_multi_covariate(checks)
    if case in (None, "sequential_sample_size_inflation"):
        _check_sequential_inflation(checks)
    if case in (None, "gsdesign_obf"):
        _check_gsdesign_obf(checks)
    if case in (None, "jennison_turnbull_classical"):
        _check_jennison_turnbull_classical(checks)
    failures = [check for check in checks if not check.passed]
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "dependencies": _dependency_versions(),
        "summary": {
            "checks": len(checks),
            "failed": len(failures),
            "cases": sorted({check.case for check in checks}),
        },
        "checks": [check.__dict__ for check in checks],
    }


def _write_artifact(report: dict[str, Any], artifact_path: Path) -> None:
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _self_test() -> int:
    checks: list[Check] = []
    _add_check(
        checks,
        case="self_test",
        metric="exact",
        observed=1.0,
        expected=1.0,
        abs_tolerance=0.0,
        source="internal",
    )
    _add_check(
        checks,
        case="self_test",
        metric="tolerance",
        observed=1.000001,
        expected=1.0,
        abs_tolerance=2e-6,
        source="internal",
    )
    if not all(check.passed for check in checks):
        print("self-test failed", file=sys.stderr)
        return 1
    print("self-test OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact",
        type=Path,
        default=Path(".ci-artifacts/statistical-oracle.json"),
        help="JSON artifact path for versions and comparison diffs.",
    )
    parser.add_argument("--self-test", action="store_true", help="Run a fast stdlib-only CLI smoke.")
    parser.add_argument("--case", choices=[
        "sequential_sample_size_inflation", "salk_1954_binary", "cuped_multi_covariate", "gsdesign_obf",
        "jennison_turnbull_classical",
    ])
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    try:
        report = _run_oracle(args.case)
    except Exception as exc:
        print(f"[stat-oracle] ERROR: {exc}", file=sys.stderr)
        return 2
    _write_artifact(report, args.artifact)
    failed = int(report["summary"]["failed"])
    check_count = int(report["summary"]["checks"])
    if failed:
        print(f"[stat-oracle] {failed}/{check_count} checks failed; see {args.artifact}", file=sys.stderr)
        return 1
    print(f"[stat-oracle] {check_count} checks passed; artifact: {args.artifact}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
