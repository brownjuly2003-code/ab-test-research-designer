import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts.run_statistical_oracle import _add_check, _dependency_versions

# The oracle proper needs pandas, scipy, statsmodels and lifelines, which live in
# requirements-oracle.txt and are deliberately absent from the CI verify matrix
# (only the dedicated statistical-oracle job installs them). Without them the
# script exits 2 by design, so pin the coverage assertion to the environments
# that can actually run it instead of failing on an optional-dependency gap.
_MISSING_ORACLE_PACKAGES = sorted(
    name for name, version in _dependency_versions().items() if version == "missing"
)
requires_oracle_dependencies = pytest.mark.skipif(
    bool(_MISSING_ORACLE_PACKAGES),
    reason=f"optional oracle dependencies missing: {', '.join(_MISSING_ORACLE_PACKAGES)}",
)


def test_oracle_relative_tolerance_uses_expected_magnitude_below_one() -> None:
    checks = []
    _add_check(
        checks,
        case="relative_tolerance",
        metric="small_probability",
        observed=0.1006,
        expected=0.1,
        abs_tolerance=0.0,
        rel_tolerance=0.005,
        source="test reference",
    )

    assert checks[0].rel_diff == pytest.approx(0.006)
    assert checks[0].passed is False

    zero_reference_checks = []
    _add_check(
        zero_reference_checks,
        case="absolute_tolerance",
        metric="zero_reference",
        observed=0.0059,
        expected=0.0,
        abs_tolerance=0.055,
        rel_tolerance=0.01,
        source="test reference",
    )

    assert zero_reference_checks[0].rel_diff == pytest.approx(0.0059)
    assert zero_reference_checks[0].passed is True


def test_statistical_oracle_self_test() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/run_statistical_oracle.py", "--self-test"],
        cwd=".",
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "self-test OK" in result.stdout


@requires_oracle_dependencies
def test_statistical_oracle_has_c05_independent_coverage(tmp_path: Path) -> None:
    artifact = tmp_path / "statistical-oracle.json"
    result = subprocess.run(
        [sys.executable, "scripts/run_statistical_oracle.py", "--artifact", str(artifact)],
        cwd=".",
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    report = json.loads(artifact.read_text(encoding="utf-8"))
    cases = set(report["summary"]["cases"])
    assert {
        "binary_pooled_z_newcombe",
        "binary_detectable_effect",
        "binary_sample_size",
        "continuous_sample_size",
        "post_stratification",
        "live_cuped_ancova",
        "always_valid_msprt_type_i",
        "beta_probability_treatment_beats_control",
        "sequential_sample_size_inflation",
        "salk_1954_binary",
        "cuped_multi_covariate",
        "gsdesign_obf",
        "jennison_turnbull_classical",
    } <= cases
    assert cases.isdisjoint(
        {
            "always_valid_msprt",
            "bayesian_precision_sizing",
            "cluster_design_effect",
        }
    )


# The backend-only environment can run the real independent check in the
# separately maintained oracle environment, without installing SciPy in app/.
_SEQUENTIAL_ORACLE_PYTHON = os.environ.get("STATISTICAL_ORACLE_PYTHON") or (
    sys.executable if not _MISSING_ORACLE_PACKAGES else None
)


@pytest.fixture
def sequential_oracle_artifact() -> Iterator[Path]:
    # Python 3.13's mode-0700 Windows temp directories exclude the sandbox's
    # restricted token. A unique file in the workspace inherits its usable ACL;
    # no permission changes or shared artifacts are needed.
    artifact_dir = Path(".tmp")
    artifact_dir.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=artifact_dir, prefix="sequential-oracle-mutation-", suffix=".json", delete=False,
    ) as artifact_file:
        artifact = Path(artifact_file.name)
    try:
        yield artifact
    finally:
        artifact.unlink(missing_ok=True)


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("offset, exit_code", [(2.0, 1), (-2.0, 1), (0.5, 0), (-0.5, 0)])
def test_sequential_oracle_observed_mutation_reaches_cli(
    sequential_oracle_artifact: Path, offset: float, exit_code: int,
) -> None:
    artifact = sequential_oracle_artifact
    # Keep the independently computed reference fixed; perturb exactly one
    # production result before the real case/comparator/CLI handles it.
    script = """
import sys
from unittest.mock import patch
from app.backend.app.stats import sequential
from scripts import run_statistical_oracle as oracle

oracle._bound_scientific_library_threads()
expected, _ = oracle._reference_sequential_inflation(2, 0.01, 0.8)
original = sequential.sequential_sample_size_inflation
def observed(n_looks, alpha=0.05, power=0.8):
    if (n_looks, alpha, power) == (2, 0.01, 0.8):
        return expected + float(sys.argv[2]) * oracle.SEQUENTIAL_INFLATION_TOLERANCE
    return original(n_looks, alpha, power)

with patch.object(sequential, 'sequential_sample_size_inflation', observed):
    raise SystemExit(oracle.main([
        '--case', 'sequential_sample_size_inflation', '--artifact', sys.argv[1],
    ]))
"""
    result = subprocess.run(
        [str(_SEQUENTIAL_ORACLE_PYTHON), "-c", script, str(artifact), str(offset)],
        cwd=".", check=False, capture_output=True, text=True,
    )
    assert result.returncode == exit_code, result.stderr
    report = json.loads(artifact.read_text(encoding="utf-8"))
    assert report["summary"]["cases"] == ["sequential_sample_size_inflation"]
    assert report["summary"]["checks"] == 36
    named = [check for check in report["checks"] if check["metric"] == "K=2,alpha=0.01,power=0.8"]
    assert len(named) == 1
    assert named[0]["passed"] is (exit_code == 0)
    assert report["summary"]["failed"] == exit_code
    assert all(check["passed"] for check in report["checks"] if check is not named[0])


_SALK_FIXTURE = Path("app/backend/tests/fixtures/statistical_oracle/salk_1954_binary.json")
_SALK_NUMERIC_FIELDS = (
    "control_rate", "treatment_rate", "effect", "test_statistic", "p_value",
    "interval_lower", "interval_upper",
)


def _salk_cli(artifact: Path, mode: str = "baseline", field: str = "", value: float = 0.0) -> subprocess.CompletedProcess[str]:
    # All perturbations happen after the real adapter has run, with the frozen
    # external reference unchanged. Corruption tests alter only the loaded input.
    script = """
import sys
from unittest.mock import patch
from app.backend.app.evidence.stats_kernel import LegacyStatsKernelAdapter
from scripts import run_statistical_oracle as oracle

mode, field, value = sys.argv[2], sys.argv[3], float(sys.argv[4])
fixture = oracle._load_salk_fixture()
original = LegacyStatsKernelAdapter.analyze

def observed(self, request):
    assert request.plan.alpha == 0.05
    assert request.plan.method == 'binary_pooled_z_newcombe'
    for arm in ('control', 'treatment'):
        assert getattr(request.aggregates, arm).model_dump() == fixture['inputs'][arm]
    if mode == 'reverse':
        request = request.model_copy(update={'aggregates': request.aggregates.model_copy(update={
            'control': request.aggregates.treatment, 'treatment': request.aggregates.control,
        })})
    result = original(self, request)
    if mode in ('offset', 'delta', 'count', 'tag'):
        if mode == 'offset':
            tolerance = fixture['tolerances'][field]
            expected = float(fixture['expected'][field])
            changed = expected + value * max(float(tolerance['absolute']), float(tolerance['relative']) * abs(expected))
        elif mode == 'delta':
            changed = value if field == 'p_value' else float(fixture['expected'][field]) + value
        elif mode == 'count':
            arm, count = field.split('_', 1)
            changed = fixture['inputs'][arm][count] + int(value)
        else:
            changed = 'wrong_arm'
        if mode in ('count', 'tag'):
            arm, attribute = field.split('_', 1)
            aggregate = getattr(result.aggregates, arm).model_copy(update={attribute: changed})
            result = result.model_copy(update={'aggregates': result.aggregates.model_copy(update={arm: aggregate})})
        elif field == 'test_statistic':
            result = result.model_copy(update={'diagnostics': result.diagnostics.model_copy(update={field: changed})})
        elif field in ('p_value', 'interval_lower', 'interval_upper'):
            attribute = field.removeprefix('interval_')
            uncertainty = result.estimate.uncertainty.model_copy(update={attribute: changed})
            result = result.model_copy(update={'estimate': result.estimate.model_copy(update={'uncertainty': uncertainty})})
        else:
            attribute = 'point_estimate' if field == 'effect' else field
            result = result.model_copy(update={'estimate': result.estimate.model_copy(update={attribute: changed})})
    return result

if mode == 'corrupt':
    if field in ('control_conversions', 'control_users', 'treatment_conversions', 'treatment_users'):
        arm, count = field.split('_', 1)
        fixture['inputs'][arm][count] += 1
    elif field == 'source_sha256':
        fixture['published_input_provenance']['scan']['sha256'] = '0' * 64
    elif field == 'exporter_sha256':
        fixture['computed_output_provenance']['exporter_sha256'] = '0' * 64
    elif field == 'source_provenance':
        del fixture['published_input_provenance']['scan']['url']
    elif field == 'computed_with':
        fixture['computed_output_provenance']['dependencies']['statsmodels'] = '0.14.5'
    elif field == 'design_conventions':
        fixture['design']['arm_orientation'] = 'treatment = placebo minus control = vaccinated'
    else:
        fixture['input_sha256'] = '0' * 64

with patch.object(LegacyStatsKernelAdapter, 'analyze', observed), patch.object(oracle, '_load_salk_fixture', return_value=fixture):
    raise SystemExit(oracle.main(['--case', 'salk_1954_binary', '--artifact', sys.argv[1]]))
"""
    return subprocess.run(
        [str(_SEQUENTIAL_ORACLE_PYTHON), "-c", script, str(artifact), mode, field, str(value)],
        cwd=".", check=False, capture_output=True, text=True,
        env={**os.environ, "OMP_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _salk_checks(artifact: Path) -> dict[str, dict]:
    report = json.loads(artifact.read_text(encoding="utf-8"))
    assert report["summary"]["cases"] == ["salk_1954_binary"]
    return {check["metric"]: check for check in report["checks"]}


def test_salk_fixture_keeps_input_and_computation_provenance_separate() -> None:
    fixture = json.loads(_SALK_FIXTURE.read_text(encoding="utf-8"))
    published = fixture["published_input_provenance"]
    computed = fixture["computed_output_provenance"]
    assert published["transcription"]["review_status"] == "model_double_entry_agreed"
    assert len(published["transcription"]["double_entry"]["readers"]) == 3
    assert published["locator"]["scan_pdf_page"] == 14
    assert published["doi_mapping"]["table_section_status"].startswith("unconfirmed")
    assert computed["label"] == "statsmodels outputs on published counts"
    assert computed["runtime"]["python"] == "3.13.7"
    assert computed["dependencies"]["statsmodels"] == "0.14.6"
    assert computed["exporter_sha256"] == hashlib.sha256(Path(computed["exporter"]).read_bytes()).hexdigest()
    assert fixture["input_sha256"] == hashlib.sha256(
        json.dumps(fixture["inputs"], sort_keys=True, separators=(",", ":")).encode("utf-8"),
    ).hexdigest()


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_salk_oracle_published_counts_reach_cli(sequential_oracle_artifact: Path) -> None:
    result = _salk_cli(sequential_oracle_artifact)
    assert result.returncode == 0, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    assert set(_SALK_NUMERIC_FIELDS) <= checks.keys()
    for arm, conversions, users in (("control", 115, 201229), ("treatment", 33, 200745)):
        assert checks[f"{arm}_conversions"]["observed"] == conversions
        assert checks[f"{arm}_users"]["observed"] == users
    assert all(check["passed"] for check in checks.values())


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("field, offset, exit_code", [
    (field, offset, exit_code)
    for field in _SALK_NUMERIC_FIELDS
    for offset, exit_code in ((2.0, 1), (-2.0, 1), (0.5, 0), (-0.5, 0))
    # The near-zero reference p cannot be reduced by T/2 without going negative.
    if field != "p_value" or offset > 0
])
def test_salk_oracle_observed_mutation_reaches_cli(
    sequential_oracle_artifact: Path, field: str, offset: float, exit_code: int,
) -> None:
    result = _salk_cli(sequential_oracle_artifact, "offset", field, offset)
    assert result.returncode == exit_code, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    assert checks[field]["passed"] is (exit_code == 0)
    assert all(check["passed"] for name, check in checks.items() if name != field)


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("field, delta", [
    ("effect", 1.1e-6), ("effect", -1.1e-6),
    ("test_statistic", 1.1e-4), ("test_statistic", -1.1e-4),
    ("interval_lower", 1.1e-6), ("interval_lower", -1.1e-6),
    ("interval_upper", 1.1e-6), ("interval_upper", -1.1e-6),
    ("p_value", 1.1e-6),
])
def test_salk_oracle_spec_mutations_fail_their_field(
    sequential_oracle_artifact: Path, field: str, delta: float,
) -> None:
    result = _salk_cli(sequential_oracle_artifact, "delta", field, delta)
    assert result.returncode == 1, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    assert [name for name, check in checks.items() if not check["passed"]] == [field]


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("field", [
    "control_conversions", "control_users", "treatment_conversions", "treatment_users",
])
@pytest.mark.parametrize("delta", [-1, 1])
def test_salk_oracle_exact_counts_fail_by_one(
    sequential_oracle_artifact: Path, field: str, delta: int,
) -> None:
    result = _salk_cli(sequential_oracle_artifact, "count", field, delta)
    assert result.returncode == 1, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    assert [name for name, check in checks.items() if not check["passed"]] == [field]


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("field", ["control_intervention_id", "treatment_intervention_id"])
def test_salk_oracle_arm_tag_is_exact(sequential_oracle_artifact: Path, field: str) -> None:
    result = _salk_cli(sequential_oracle_artifact, "tag", field)
    assert result.returncode == 1, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    assert [name for name, check in checks.items() if not check["passed"]] == [field]


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
@pytest.mark.parametrize("field", [
    "control_conversions", "control_users", "treatment_conversions", "treatment_users",
    "source_sha256", "input_sha256", "exporter_sha256",
    "source_provenance", "computed_with", "design_conventions",
])
def test_salk_oracle_detects_corrupted_fixture(sequential_oracle_artifact: Path, field: str) -> None:
    result = _salk_cli(sequential_oracle_artifact, "corrupt", field)
    assert result.returncode == 1, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    metric = "input_sha256" if field.endswith(("conversions", "users")) else field
    assert checks[metric]["passed"] is False


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_salk_oracle_arm_reversal_preserves_magnitude_but_fails_sign(sequential_oracle_artifact: Path) -> None:
    result = _salk_cli(sequential_oracle_artifact, "reverse")
    assert result.returncode == 1, result.stderr
    checks = _salk_checks(sequential_oracle_artifact)
    for field in ("effect", "test_statistic", "interval_lower", "interval_upper"):
        assert checks[field]["passed"] is False
    for field, reverse_field in (
        ("effect", "effect"), ("test_statistic", "test_statistic"),
        ("interval_lower", "interval_upper"), ("interval_upper", "interval_lower"),
    ):
        assert checks[field]["observed"] == pytest.approx(
            -checks[reverse_field]["expected"], abs=checks[field]["abs_tolerance"], rel=0,
        )
    assert checks["p_value"]["passed"] is True
    for field, reverse_field in (("control_rate", "treatment_rate"), ("treatment_rate", "control_rate")):
        assert checks[field]["observed"] == pytest.approx(
            checks[reverse_field]["expected"], abs=checks[field]["abs_tolerance"], rel=0,
        )


_GSDESIGN_FIXTURE = Path("app/backend/tests/fixtures/statistical_oracle/gsdesign_obf.json")
_JT_FIXTURE = Path("app/backend/tests/fixtures/statistical_oracle/jennison_turnbull_classical.json")


def test_r203_fixtures_record_producer_and_printed_source() -> None:
    exported = json.loads(_GSDESIGN_FIXTURE.read_text(encoding="utf-8"))
    producer = exported["producer"]
    assert (producer["R"], producer["gsDesign"], producer["quadrature"]) == ("4.6.2", "4.0.0", "jt")
    assert producer["gsDesign_remote_sha"] == "d15fcff2e16f252f4b4e3963c89120abe1fc5cb6"
    assert (producer["reference_resolution"], producer["convergence_resolution"]) == (80, 64)
    assert producer["exporter_sha256"] == hashlib.sha256(Path(producer["exporter"]).read_bytes()).hexdigest()
    importer = hashlib.sha256(Path("scripts/import_r203_gsdesign.py").read_bytes()).hexdigest()
    assert len(exported["looks"]) == 3 * 210
    assert len(exported["inflation"]) == 3 * 2 * 20
    assert len(exported["classical"]) == 3 * 20

    table = json.loads(_JT_FIXTURE.read_text(encoding="utf-8"))
    assert table["source"]["sha256"] == "be31aa690260f3378ef341a9c2866ff30f1823a57b0d0bb132bd43bc0418d862"
    assert "printed first-edition pages were not inspected" in table["source"]["status"]
    assert (table["C_B"]["page"], table["R_B"]["page"]) == (42, 44)
    # Printed cells keep their decimal strings; K=5 matches the book values the text cites.
    assert table["C_B"]["rows"]["5"] == ["2.621", "2.040", "1.751"]
    assert table["R_B"]["rows"]["5"] == ["1.015", "1.028", "1.040", "1.014", "1.026", "1.037"]
    assert exported["importer_sha256"] == table["importer_sha256"] == importer


def test_rounded_prefix_tolerances_are_frozen_from_external_boundaries() -> None:
    looks = json.loads(_GSDESIGN_FIXTURE.read_text(encoding="utf-8"))["looks"]
    budgets = {}
    epsilon = 5.2e-5
    for row in looks:
        key = row["alpha"], row["K"]
        z = max(0.0, row["z"] - epsilon)
        strip = 2 * epsilon * math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
        budgets[key] = budgets.get(key, 2e-8) + strip
        assert row["rounded_prefix_tolerance"] == pytest.approx(budgets[key], rel=1e-13, abs=0)


# One subprocess per case: production values are computed once, then every
# scenario re-enters the real CLI (`oracle.main`) with one observed value or one
# fixture field changed, and records the exit code and the failed check names.
_R203_SCRIPT = """
import copy, dataclasses, json, sys
from statistics import NormalDist
from unittest.mock import patch
from app.backend.app.stats import sequential
from scripts import run_statistical_oracle as oracle

case, artifact, scenarios = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
gs, jt = oracle._load_gsdesign_fixture(), oracle._load_jt_fixture()
looks = {(r['alpha'], r['K'], r['look']): r for r in gs['looks']}
sizing = {(r['alpha'], r['power'], r['K']): r for r in gs['inflation']}
tol = {name: bound['absolute'] for name, bound in {**gs['tolerances'], **jt['tolerances']}.items()}
reference = {'z_boundary': ('z', 'z_boundary'), 'info_fraction': ('t', 'info_fraction'),
             'cumulative_alpha_spent': ('null_cumulative', 'probability'),
             'incremental_alpha': ('null_increment', 'probability'), 'p_boundary': ('nominal_p', 'probability')}
TARGET = (0.05, 3, 2)
public, inflation = {}, {}
if case == 'gsdesign_obf':
    public = {(a, k): sequential.obrien_fleming_boundaries(k, a) for a in oracle.R203_ALPHAS for k in range(1, 21)}
    inflation = {key: sequential.sequential_sample_size_inflation(key[2], key[0], key[1]) for key in sizing}
original_design = sequential._obf_design
results = []
for scenario in scenarios:
    kind, field, value = scenario['kind'], scenario.get('field', ''), scenario.get('value', 0.0)
    gs_fixture, jt_fixture = copy.deepcopy(gs), copy.deepcopy(jt)

    def bounds(n_looks, alpha=0.05):
        out = copy.deepcopy(public[(alpha, n_looks)])
        if kind == 'prefix_crossing' and (alpha, n_looks) == (0.05, 1):
            first = looks[(alpha, 1, 1)]
            crossing = first['null_cumulative'] + value * first['rounded_prefix_tolerance']
            out[0]['z_boundary'] = -NormalDist().inv_cdf(crossing / 2)
        if (alpha, n_looks) == TARGET[:2]:
            if kind == 'early_crossing':
                out[0]['z_boundary'] = 1.0
            elif kind == 'boundary':
                ref, name = reference[field]
                out[1][field] = looks[TARGET][ref] + value * tol[name]
            elif kind == 'is_final':
                out[1]['is_final'] = True
            elif kind == 'look_number':
                out[1]['look'] = 3
        return out

    def design(n_looks, alpha=0.05):
        out = original_design(n_looks, alpha)
        if kind == 'unrounded' and (alpha, n_looks) == TARGET[:2]:
            changed = dataclasses.replace(out[1], z=looks[TARGET]['z'] + value * tol['z_unrounded'])
            out = (out[0], changed, *out[2:])
        return out

    def sized(n_looks, alpha=0.05, power=0.8):
        if kind == 'inflation' and (alpha, power, n_looks) == (0.05, 0.8, 3):
            return sizing[(0.05, 0.8, 3)]['inflation'] + value * tol['inflation']
        return inflation[(alpha, power, n_looks)]

    row = next(r for r in gs_fixture['looks'] if (r['alpha'], r['K'], r['look']) == TARGET)
    size_row = next(r for r in gs_fixture['inflation'] if (r['alpha'], r['power'], r['K']) == (0.05, 0.8, 3))
    classical = next(r for r in gs_fixture['classical'] if (r['alpha'], r['K']) == (0.05, 5))
    if kind == 'corrupt':
        if field == 'exporter_sha256':
            gs_fixture['producer']['exporter_sha256'] = '0' * 64
        elif field == 'remote_sha':
            gs_fixture['producer']['gsDesign_remote_sha'] = '0' * 40
        elif field == 'resolution':
            gs_fixture['producer']['reference_resolution'] = 64
        elif field == 'importer_sha256':
            gs_fixture['importer_sha256'] = '0' * 64
        elif field == 'drop_look':
            gs_fixture['looks'].remove(row)
        elif field == 'one_sided_spending':
            row['target_cumulative'] /= 2
        elif field == 'z_r64':
            row['z_r64'] += 2 * tol['z_convergence']
        elif field == 'inflation_r64':
            size_row['inflation_r64'] += 2 * tol['inflation_convergence']
        elif field == 'power_residual':
            size_row['power_residual'] = 2 * tol['power_residual']
        elif field == 'jt_source_sha256':
            jt_fixture['source']['sha256'] = '0' * 64
        elif field == 'jt_url':
            jt_fixture['source']['url'] = 'https://example.org/other.pdf'
        elif field == 'jt_drop_row':
            del jt_fixture['C_B']['rows']['20']
        elif field == 'jt_float_cell':
            jt_fixture['R_B']['rows']['5'][1] = 1.028
    elif kind == 'classical':
        printed = float(jt['C_B']['rows']['5'][1] if field == 'C_B' else jt['R_B']['rows']['5'][1])
        changed = printed + value * tol['printed_3dp']
        # Move the r64 convergence value with it so only the table check sees the change.
        if field == 'C_B':
            classical['C_B_r64'] += changed - classical['C_B']
            classical['C_B'] = changed
        else:
            classical['R_B_r64']['0.8'] += changed - classical['R_B']['0.8']
            classical['R_B']['0.8'] = changed

    with patch.object(sequential, 'obrien_fleming_boundaries', bounds), \\
            patch.object(sequential, '_obf_design', design), \\
            patch.object(sequential, 'sequential_sample_size_inflation', sized), \\
            patch.object(oracle, '_load_gsdesign_fixture', return_value=gs_fixture), \\
            patch.object(oracle, '_load_jt_fixture', return_value=jt_fixture):
        code = oracle.main(['--case', case, '--artifact', artifact])
    report = json.loads(open(artifact, encoding='utf-8').read())
    results.append({'exit': code, 'checks': report['summary']['checks'],
                    'failed': [c['metric'] for c in report['checks'] if not c['passed']]})
open(artifact, 'w', encoding='utf-8').write(json.dumps(results))
"""


def _r203_cli(artifact: Path, case: str, scenarios: list[dict]) -> list[dict]:
    result = subprocess.run(
        [str(_SEQUENTIAL_ORACLE_PYTHON), "-c", _R203_SCRIPT, case, str(artifact), json.dumps(scenarios)],
        cwd=".", check=False, capture_output=True, text=True,
        env={**os.environ, "OMP_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, result.stderr
    return json.loads(artifact.read_text(encoding="utf-8"))


def _assert_scenarios(scenarios: list[dict], results: list[dict], check_count: int) -> None:
    assert scenarios, "no scenario ran"
    mismatches = []
    for scenario, outcome in zip(scenarios, results, strict=True):
        failed = outcome["failed"]
        expected_failures = scenario["fails"]
        ok = outcome["checks"] == check_count if scenario.get("full_grid", True) else True
        if scenario.get("exact_failures", True):
            ok = ok and failed == expected_failures
        else:
            ok = ok and set(expected_failures) <= set(failed)
        ok = ok and outcome["exit"] == (1 if expected_failures else 0)
        if not ok:
            mismatches.append((scenario, outcome["exit"], outcome["checks"], failed[:5]))
    assert not mismatches, mismatches


_LOOK = "alpha=0.05,K=3,look=2"
_OFFSETS = (2.0, -2.0, 0.5, -0.5)


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_rounded_prefix_uses_previous_public_boundaries(sequential_oracle_artifact: Path) -> None:
    [result] = _r203_cli(sequential_oracle_artifact, "gsdesign_obf", [{"kind": "early_crossing"}])
    assert result["exit"] == 1
    assert set(result["failed"]) == {
        "alpha=0.05,K=3,look=1:z_boundary",
        *(f"alpha=0.05,K=3,look={look}:rounded_prefix_crossing" for look in (1, 2, 3)),
    }


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_gsdesign_oracle_mutations_reach_cli(sequential_oracle_artifact: Path) -> None:
    def named(metric: str, offset: float) -> list[str]:
        return [metric] if abs(offset) > 1 else []

    scenarios: list[dict] = [{"kind": "baseline", "fails": []}]
    for field in ("z_boundary", "info_fraction", "cumulative_alpha_spent", "incremental_alpha", "p_boundary"):
        for offset in _OFFSETS:
            failures = named(f"{_LOOK}:{field}", offset)
            if failures and field == "z_boundary":
                failures.append(f"{_LOOK}:rounded_prefix_crossing")
            scenarios.append({"kind": "boundary", "field": field, "value": offset, "fails": failures})
    for offset in _OFFSETS:
        first = "alpha=0.05,K=1,look=1"
        failures = [f"{first}:z_boundary", f"{first}:rounded_prefix_crossing"] if abs(offset) > 1 else []
        scenarios.append({"kind": "prefix_crossing", "value": offset, "fails": failures})
    scenarios += [
        {"kind": "unrounded", "value": offset, "fails": named(f"{_LOOK}:z_unrounded", offset)}
        for offset in _OFFSETS
    ]
    scenarios += [
        {"kind": "inflation", "value": offset, "fails": named("alpha=0.05,power=0.8,K=3:inflation", offset)}
        for offset in _OFFSETS
    ]
    scenarios += [
        {"kind": "is_final", "fails": ["alpha=0.05,K=3:looks"]},
        {"kind": "look_number", "fails": ["alpha=0.05,K=3:looks"]},
        {"kind": "corrupt", "field": "exporter_sha256", "fails": ["producer_pins_and_exporter_sha256"]},
        {"kind": "corrupt", "field": "remote_sha", "fails": ["producer_pins_and_exporter_sha256"]},
        {"kind": "corrupt", "field": "resolution", "fails": ["producer_pins_and_exporter_sha256"]},
        {"kind": "corrupt", "field": "importer_sha256", "fails": ["importer_sha256"]},
        {"kind": "corrupt", "field": "drop_look", "fails": ["look_grid"], "exact_failures": False,
         "full_grid": False},
        {"kind": "corrupt", "field": "one_sided_spending", "exact_failures": False,
         "fails": ["design_spending_max_relative_gap", "producer_crossing_vs_target_max"]},
        {"kind": "corrupt", "field": "z_r64", "fails": ["producer_z_r64_vs_r80_max"]},
        {"kind": "corrupt", "field": "inflation_r64", "fails": ["producer_inflation_r64_vs_r80_max"]},
        {"kind": "corrupt", "field": "power_residual", "fails": ["producer_power_residual_max"]},
    ]
    results = _r203_cli(sequential_oracle_artifact, "gsdesign_obf", scenarios)
    _assert_scenarios(scenarios, results, check_count=3979 + 3 * 630)


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_jennison_turnbull_oracle_mutations_reach_cli(sequential_oracle_artifact: Path) -> None:
    scenarios: list[dict] = [{"kind": "baseline", "fails": []}]
    for field, metric in (("C_B", "K=5,alpha=0.05:C_B"), ("R_B", "K=5,alpha=0.05,power=0.8:R_B")):
        scenarios += [
            {"kind": "classical", "field": field, "value": offset, "fails": [metric] if abs(offset) > 1 else []}
            for offset in _OFFSETS
        ]
    scenarios += [
        {"kind": "corrupt", "field": "jt_source_sha256", "fails": ["source_sha256"]},
        {"kind": "corrupt", "field": "jt_url", "fails": ["source_locator"]},
        {"kind": "corrupt", "field": "exporter_sha256", "fails": ["gsdesign_producer_pins_and_exporter_sha256"]},
        {"kind": "corrupt", "field": "importer_sha256", "fails": ["importer_sha256"]},
        {"kind": "corrupt", "field": "jt_drop_row", "fails": ["table_grid"], "full_grid": False},
        {"kind": "corrupt", "field": "jt_float_cell", "fails": ["table_grid"]},
    ]
    results = _r203_cli(sequential_oracle_artifact, "jennison_turnbull_classical", scenarios)
    _assert_scenarios(scenarios, results, check_count=133)


_CUPED_FIXTURE = Path("app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate.json")
_CUPED_LM_FIXTURE = Path("app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate_lm.json")
_CUPED_ANALYSIS = ("observed_effect", "test_statistic", "p_value", "ci_lower", "ci_upper")


def _cuped_fields(covariate_count: int) -> list[str]:
    return [
        *(f"theta_{index}" for index in range(1, covariate_count + 1)),
        "control_adjusted_mean", "treatment_adjusted_mean", *_CUPED_ANALYSIS, "variance_reduction_pct",
    ]


def test_cuped_fixture_records_producer_inputs_and_conventions() -> None:
    fixture = json.loads(_CUPED_FIXTURE.read_text(encoding="utf-8"))
    provenance = fixture["computed_output_provenance"]
    assert provenance["label"] == "statsmodels OLS on constructed complete-case rows"
    assert provenance["dependencies"]["statsmodels"] == "0.14.6"
    assert provenance["exporter_sha256"] == hashlib.sha256(Path(provenance["exporter"]).read_bytes()).hexdigest()
    # The paper motivates the adjustment; no number is transcribed from it.
    assert fixture["conceptual_source"]["doi"] == "10.1145/2433396.2433413"
    assert "not Bing data" in fixture["conceptual_source"]["role"]
    assert (fixture["design"]["covariance"], fixture["design"]["residual_df"]) == ("nonrobust", "N - 2 - k")
    assert sorted(fixture["cases"]) == ["k2", "k3"]
    for covariate_count in (2, 3):
        case = fixture["cases"][f"k{covariate_count}"]
        reference, expected = case["reference"], case["expected"]
        names = [f"X{index}" for index in range(1, covariate_count + 1)]
        rows = case["inputs"]["rows"]
        assert case["inputs"]["columns"] == ["T", *names, "y"]
        # Numbers are stored as 17-significant-digit decimal strings.
        assert all(isinstance(value, str) for row in rows for value in row)
        assert [sum(float(row[0]) == flag for row in rows) for flag in (0.0, 1.0)] == [12, 18]
        assert (reference["rank"], reference["residual_df"]) == (covariate_count + 2, 28 - covariate_count)
        assert float(reference["sse"]) > 0
        # Unequal covariate means, so the imbalance term of the contrast variance is exercised.
        assert reference["arms"]["control"]["mean_x"] != reference["arms"]["treatment"]["mean_x"]
        assert sorted(expected) == sorted(_cuped_fields(covariate_count))
        # The expected block quotes the fit table: its treatment row and its slope rows.
        assert reference["fit_rows"] == ["intercept", "T", *names]
        treatment_row = dict(zip(reference["fit_columns"], reference["fit"][1], strict=True))
        assert [treatment_row[column] for column in ("coefficient", "t", "p", "ci_lower", "ci_upper")] == [
            expected[field] for field in _CUPED_ANALYSIS
        ]
        assert [row[0] for row in reference["fit"][2:]] == [
            expected[f"theta_{index}"] for index in range(1, covariate_count + 1)
        ]


def test_cuped_second_producer_fixture_is_bound_to_the_same_rows() -> None:
    fixture = json.loads(_CUPED_FIXTURE.read_text(encoding="utf-8"))
    second = json.loads(_CUPED_LM_FIXTURE.read_text(encoding="utf-8"))
    producer = second["producer"]
    assert fixture["second_producer"]["fixture"] == _CUPED_LM_FIXTURE.as_posix()
    assert fixture["second_producer"]["exporter"] == producer["exporter"]
    assert producer["r_version"].startswith("R version 4.6.2 ")
    assert producer["exporter_sha256"] == hashlib.sha256(Path(producer["exporter"]).read_bytes()).hexdigest()
    assert sorted(second["cases"]) == sorted(fixture["cases"])
    for name, case in fixture["cases"].items():
        other, reference = second["cases"][name], case["reference"]
        # R read these exact rows: the digest it recorded is the digest of their CSV form.
        csv_rows = "\n".join([",".join(case["inputs"]["columns"]), *(",".join(row) for row in case["inputs"]["rows"])])
        assert other["input_csv_sha256"] == hashlib.sha256((csv_rows + "\n").encode("ascii")).hexdigest()
        assert (other["n"], other["residual_df"]) == (len(case["inputs"]["rows"]), reference["residual_df"])
        assert (other["fit_rows"], other["fit_columns"]) == (reference["fit_rows"], reference["fit_columns"])
        assert len(other["fit"]) == len(other["coefficient_covariance"]) == len(reference["fit_rows"])
        assert all(isinstance(value, str) for row in other["fit"] + other["coefficient_covariance"] for value in row)


# One subprocess: every scenario re-enters the real CLI (`oracle.main`) with one
# production value, one production defect or one fixture field changed.
_CUPED_SCRIPT = """
import copy, json, sys
from unittest.mock import patch
from app.backend.app.services.live_stats import cuped as live
from scripts import run_statistical_oracle as oracle

artifact, scenarios = sys.argv[1], json.loads(sys.argv[2])
fixture, second_fixture = oracle._load_cuped_fixture(), oracle._load_cuped_second_fixture()
tol = oracle.CUPED_TOLERANCES
build, compare = live._build_cuped_block, live._cuped_comparison


def shifted(text, delta):
    return format(float(text) + delta, '.17g')


results = []
for scenario in scenarios:
    kind, k = scenario['kind'], scenario.get('k')
    field, value = scenario.get('field', ''), scenario.get('value', 0.0)
    changed, second = copy.deepcopy(fixture), copy.deepcopy(second_fixture)

    def block(**kwargs):
        aggregates = kwargs['cuped_aggregates']
        target = len(aggregates['covariate_names']) == k
        if target and kind == 'drop_covariate':
            aggregates = copy.deepcopy(aggregates)
            aggregates['covariate_names'].pop()
            for arm in aggregates['variations']:
                for key in ('sum_x', 'sum_xy', 'centered_sxy'):
                    arm[key].pop()
                for key in ('sum_xx', 'centered_sxx'):
                    arm[key] = [row[:-1] for row in arm[key][:-1]]
            kwargs = {**kwargs, 'cuped_aggregates': aggregates}
        out = build(**kwargs)
        if target and kind == 'count':
            out['comparisons'][0][field]['covariate_users'] += int(value)
        elif target and kind == 'offset':
            comparison = out['comparisons'][0]
            reference = float(fixture['cases'][f'k{k}']['expected'][field])
            moved = reference + value * tol[oracle._cuped_tolerance_key(field)]
            if field.startswith('theta_'):
                out['covariates'][int(field[6:]) - 1]['theta'] = moved
            elif field.endswith('_adjusted_mean'):
                comparison[field.split('_')[0]]['adjusted_mean'] = moved
            elif field == 'variance_reduction_pct':
                comparison[field] = moved
            else:
                comparison['analysis'][field] = moved
        return out

    def comparison(control, treatment, alpha, **kwargs):
        # Both defects enter before the residual variance and the contrast
        # variance are formed, as a wrong formula in production would.
        if kwargs['k'] == k and kind == 'wrong_df':
            # Residual df N-2 instead of N-2-k.
            kwargs = {**kwargs, 'effective_rank': 0}
        elif kwargs['k'] == k and kind == 'no_imbalance':
            # No covariate-imbalance term: the arms' covariate means are taken as equal.
            treatment = {**treatment, '_mean_x': list(control['_mean_x'])}
        return compare(control, treatment, alpha, **kwargs)

    if kind == 'corrupt':
        provenance = changed['computed_output_provenance']
        case = changed['cases'].get(f'k{k}', {})
        reference = case.get('reference', {})
        if field == 'exporter_sha256':
            provenance['exporter_sha256'] = '0' * 64
        elif field == 'source':
            del changed['conceptual_source']
        elif field == 'doi':
            changed['conceptual_source']['doi'] = '10.1145/0000000.0000000'
        elif field == 'statsmodels':
            provenance['dependencies']['statsmodels'] = '0.14.5'
        elif field == 'scipy':
            del provenance['dependencies']['scipy']
        elif field == 'command':
            del provenance['command']
        elif field == 'runtime':
            provenance['runtime']['python'] = '3.12.0'
        elif field == 'fit_call':
            provenance['calls'][0] = 'sm.OLS(y, X).fit()'
        elif field == 'alpha':
            changed['design']['alpha'] = '0.10000000000000001'
        elif field == 'orientation':
            changed['design']['arm_orientation'] = 'control (T=0) minus treatment (T=1)'
        elif field == 'tolerance':
            changed['tolerances']['p_value']['absolute'] = '0.01'
        elif field == 'drop_case':
            del changed['cases'][f'k{k}']
        elif field == 'input_row':
            case['inputs']['rows'][0][-1] = shifted(case['inputs']['rows'][0][-1], 0.5)
        elif field == 'input_sha256':
            case['input_sha256'] = '0' * 64
        elif field == 'expected_beyond_tolerance':
            case['expected']['test_statistic'] = shifted(case['expected']['test_statistic'], 4 * tol['test_statistic'])
        elif field == 'expected_inside_tolerance':
            case['expected']['observed_effect'] = shifted(case['expected']['observed_effect'], 1e-6)
        elif field == 'missing_expected':
            del case['expected']['theta_2']
        elif field == 'residual_df':
            reference['residual_df'] = 28
        elif field == 'sse':
            reference['sse'] = shifted(reference['sse'], 1e-6)
        elif field == 'covariance_nan':
            reference['coefficient_covariance'][1][1] = 'NaN'
        elif field == 'fit_cell':
            reference['fit'][0][1] = shifted(reference['fit'][0][1], 1e-6)
        elif field == 'arm_mean':
            reference['arms']['control']['mean_y'] = shifted(reference['arms']['control']['mean_y'], 1e-6)
        elif field == 'cross_product':
            products = reference['within_arm_centered_cross_products']
            products['syy'] = shifted(products['syy'], 1e-6)
        elif field == 'extra_reference':
            reference['unverified'] = '1'
        elif field == 'drop_id':
            del changed['id']
        elif field == 'design_model':
            del changed['design']['model']
        elif field == 'rationale':
            del changed['tolerances']['closed_form']['rationale']
        elif field == 'pandas':
            del provenance['dependencies']['pandas']
        elif field == 'runtime_masked':
            del provenance['runtime']
            provenance['dependencies']['python'] = '3.13.7'
        elif field == 'author_pdf':
            changed['conceptual_source']['author_pdf'] = 'https://example.org/another.pdf'
        elif field == 'second_pointer':
            changed['second_producer']['fixture'] = 'another.json'
        elif field == 'extra_case_key':
            case['unverified'] = 'NaN'
        elif field == 'num_covariates':
            case['num_covariates'] = k - 1
        elif field == 'bool_indicator':
            reference['arms']['control']['treatment_indicator'] = False
        elif field == 'p_zero':
            reference['fit'][0][3] = '0'
        elif field == 'p_zero_both':
            reference['fit'][0][3] = second['cases'][f'k{k}']['fit'][0][3] = '0'
        else:
            raise SystemExit(f'unknown fixture corruption {field}')
    elif kind == 'second':
        producer = second['producer']
        case = second['cases'].get(f'k{k}', {})
        if field == 'r_version':
            producer['r_version'] = 'R version 4.5.0 (2025-04-11)'
        elif field == 'exporter_sha256':
            producer['exporter_sha256'] = '0' * 64
        elif field == 'input_csv_sha256':
            case['input_csv_sha256'] = '0' * 64
        elif field == 'value':
            case['fit'][1][0] = shifted(case['fit'][1][0], value)
        elif field == 'nan':
            case['coefficient_covariance'][0][0] = 'NaN'
        elif field == 'drop_case':
            del second['cases'][f'k{k}']
        elif field == 'command':
            del producer['command']
        elif field == 'extra_key':
            case['unverified'] = 'NaN'
        elif field == 'p_zero':
            case['fit'][0][3] = '0'
        elif field == 'p_scale':
            case['fit'][0][3] = format(float(case['fit'][0][3]) * (1.0 + value), '.17g')
        else:
            raise SystemExit(f'unknown second-producer corruption {field}')

    with (
        patch.object(live, '_build_cuped_block', block),
        patch.object(live, '_cuped_comparison', comparison),
        patch.object(oracle, '_load_cuped_fixture', return_value=changed),
        patch.object(oracle, '_load_cuped_second_fixture', return_value=second),
    ):
        code = oracle.main(['--case', 'cuped_multi_covariate', '--artifact', artifact])
    report = json.loads(open(artifact, encoding='utf-8').read())
    results.append({'exit': code, 'checks': report['summary']['checks'],
                    'metrics': [c['metric'] for c in report['checks']] if kind == 'baseline' else None,
                    'failed': [c['metric'] for c in report['checks'] if not c['passed']]})
open(artifact, 'w', encoding='utf-8').write(json.dumps(results))
"""


def _cuped_scenarios() -> list[dict]:
    scenarios: list[dict] = [{"kind": "baseline", "fails": []}]
    for k in (2, 3):
        # Every compared scalar: +/-2T fails its own check only, +/-T/2 passes.
        scenarios += [
            {"kind": "offset", "k": k, "field": field, "value": offset,
             "fails": [f"k={k}:{field}"] if abs(offset) > 1 else []}
            for field in _cuped_fields(k) for offset in _OFFSETS
        ]
        scenarios += [
            {"kind": "count", "k": k, "field": arm, "value": delta, "fails": [f"k={k}:{arm}_covariate_users"]}
            for arm in ("control", "treatment") for delta in (-1, 1)
        ]
        # The three defects the admission has to tell apart (specification section 5).
        inference = [
            f"k={k}:{field}"
            for field in ("test_statistic", "p_value", "ci_lower", "ci_upper", "variance_reduction_pct")
        ]
        scenarios += [
            {"kind": "wrong_df", "k": k, "fails": inference},
            {"kind": "no_imbalance", "k": k, "fails": inference},
            {"kind": "drop_covariate", "k": k, "exact_failures": False, "fails": [
                f"k={k}:production_shape", f"k={k}:theta_{k}", f"k={k}:observed_effect",
                f"k={k}:test_statistic", f"k={k}:variance_reduction_pct",
            ]},
        ]
    closed_form = {k: f"k={k}:reference_closed_form_max_gap" for k in (2, 3)}
    closed_form_p = {k: f"k={k}:reference_closed_form_p_relative_gap" for k in (2, 3)}
    second_gap = {k: f"k={k}:second_producer_max_gap" for k in (2, 3)}
    second_p = {k: f"k={k}:second_producer_p_relative_gap" for k in (2, 3)}
    metadata, second_metadata = "fixture_metadata_sha256", "second_producer_metadata_sha256"
    scenarios += [
        # Provenance, conventions and tolerances: a missing or different value is not a PASS.
        # The metadata digest fails with every one of them; the named check says which part.
        {"kind": "corrupt", "field": "exporter_sha256", "fails": ["exporter_sha256"]},
        {"kind": "corrupt", "field": "source", "fails": [metadata, "source_provenance"]},
        {"kind": "corrupt", "field": "doi", "fails": [metadata, "source_provenance"]},
        {"kind": "corrupt", "field": "statsmodels", "fails": [metadata, "computed_with"]},
        {"kind": "corrupt", "field": "scipy", "fails": [metadata, "computed_with"]},
        {"kind": "corrupt", "field": "command", "fails": [metadata, "computed_with"]},
        {"kind": "corrupt", "field": "runtime", "fails": [metadata, "computed_with"]},
        # An interpreter version among the dependencies does not replace the runtime block.
        {"kind": "corrupt", "field": "runtime_masked", "fails": [metadata, "computed_with"]},
        {"kind": "corrupt", "field": "fit_call", "fails": [metadata, "computed_with"]},
        {"kind": "corrupt", "field": "alpha", "fails": [metadata, "design_conventions"]},
        {"kind": "corrupt", "field": "orientation", "fails": [metadata, "design_conventions"]},
        {"kind": "corrupt", "field": "tolerance", "fails": [metadata, "tolerances"]},
        # Fields no named check reads are still part of the admitted fixture.
        {"kind": "corrupt", "field": "drop_id", "fails": [metadata]},
        {"kind": "corrupt", "field": "design_model", "fails": [metadata]},
        {"kind": "corrupt", "field": "rationale", "fails": [metadata]},
        {"kind": "corrupt", "field": "pandas", "fails": [metadata]},
        {"kind": "corrupt", "field": "author_pdf", "fails": [metadata]},
        {"kind": "corrupt", "field": "second_pointer", "fails": [metadata]},
        {"kind": "corrupt", "k": 3, "field": "drop_case", "fails": ["case_grid"], "full_grid": False},
        {"kind": "corrupt", "k": 2, "field": "input_row", "exact_failures": False,
         "fails": ["k=2:input_sha256", closed_form[2], "k=2:second_producer_inputs"]},
        {"kind": "corrupt", "k": 2, "field": "input_sha256", "fails": ["k=2:input_sha256"]},
        {"kind": "corrupt", "k": 3, "field": "input_sha256", "fails": ["k=3:input_sha256"]},
        {"kind": "corrupt", "k": 2, "field": "extra_case_key", "fails": ["k=2:reference_structure"]},
        {"kind": "corrupt", "k": 3, "field": "num_covariates", "fails": ["k=3:reference_structure"]},
        # A replaced reference value is caught by the statsmodels-free refit even
        # when production still agrees with it within tolerance.
        {"kind": "corrupt", "k": 2, "field": "expected_beyond_tolerance",
         "fails": [closed_form[2], "k=2:test_statistic"]},
        {"kind": "corrupt", "k": 3, "field": "expected_inside_tolerance", "fails": [closed_form[3]]},
        {"kind": "corrupt", "k": 2, "field": "missing_expected",
         "fails": ["k=2:reference_structure", closed_form[2], "k=2:theta_2"]},
        {"kind": "corrupt", "k": 3, "field": "residual_df", "fails": ["k=3:reference_structure", closed_form[3]]},
        # Stored numbers that production is never compared with are still verified:
        # by the refit, and the fit table, covariance and SSE also by the R output.
        {"kind": "corrupt", "k": 2, "field": "sse", "fails": [closed_form[2], second_gap[2]]},
        {"kind": "corrupt", "k": 2, "field": "covariance_nan", "fails": [closed_form[2], second_gap[2]]},
        {"kind": "corrupt", "k": 3, "field": "fit_cell", "fails": [closed_form[3], second_gap[3]]},
        {"kind": "corrupt", "k": 2, "field": "arm_mean", "fails": [closed_form[2]]},
        {"kind": "corrupt", "k": 3, "field": "cross_product", "fails": [closed_form[3]]},
        {"kind": "corrupt", "k": 2, "field": "extra_reference", "fails": [closed_form[2]]},
        # A boolean is not a stored number, although Python would read it as 0.0.
        {"kind": "corrupt", "k": 2, "field": "bool_indicator", "fails": [closed_form[2]]},
        # The intercept p-value is about 1e-30: zero is within any absolute bound
        # of it, so the p-values are also compared relatively and kept in (0, 1].
        {"kind": "corrupt", "k": 2, "field": "p_zero", "fails": [closed_form_p[2], second_p[2]]},
        {"kind": "corrupt", "k": 3, "field": "p_zero_both", "fails": [closed_form_p[3], second_p[3]]},
        # The R output: its producer, its script, its input rows and its values.
        {"kind": "second", "field": "r_version", "fails": ["second_producer", second_metadata]},
        {"kind": "second", "field": "exporter_sha256", "fails": ["second_producer_exporter_sha256"]},
        {"kind": "second", "field": "command", "fails": [second_metadata]},
        {"kind": "second", "k": 2, "field": "input_csv_sha256", "fails": ["k=2:second_producer_inputs"]},
        {"kind": "second", "k": 3, "field": "extra_key", "fails": ["k=3:second_producer_inputs"]},
        {"kind": "second", "k": 3, "field": "value", "value": 4e-10, "fails": [second_gap[3]]},
        {"kind": "second", "k": 3, "field": "value", "value": 2.5e-11, "fails": []},
        {"kind": "second", "k": 2, "field": "nan", "fails": [second_gap[2]]},
        {"kind": "second", "k": 2, "field": "p_zero", "fails": [second_p[2]]},
        {"kind": "second", "k": 3, "field": "p_scale", "value": 4e-9, "fails": [second_p[3]]},
        {"kind": "second", "k": 3, "field": "p_scale", "value": 2.5e-10, "fails": []},
        {"kind": "second", "k": 3, "field": "drop_case",
         "fails": ["second_producer", "k=3:second_producer_inputs", second_gap[3], second_p[3]]},
    ]
    return scenarios


@pytest.mark.skipif(_SEQUENTIAL_ORACLE_PYTHON is None, reason="optional oracle runtime unavailable")
def test_cuped_multi_covariate_oracle_mutations_reach_cli(sequential_oracle_artifact: Path) -> None:
    scenarios = _cuped_scenarios()
    result = subprocess.run(
        [str(_SEQUENTIAL_ORACLE_PYTHON), "-c", _CUPED_SCRIPT, str(sequential_oracle_artifact), json.dumps(scenarios)],
        cwd=".", check=False, capture_output=True, text=True,
        env={**os.environ, "OMP_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, result.stderr
    results = json.loads(sequential_oracle_artifact.read_text(encoding="utf-8"))
    _assert_scenarios(scenarios, results, check_count=51)
    # Negative coverage: every check of the case is made to fail by some scenario.
    metrics = results[0]["metrics"]
    assert len(metrics) == len(set(metrics)) == 51
    assert set(metrics) == {metric for scenario in scenarios for metric in scenario["fails"]}
