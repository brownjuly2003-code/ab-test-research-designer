"""Tests for the chi-square test of independence (``stats/chi_square_independence.py``) and its
service / endpoint wiring.

Coverage: the statistic, p-value and Cramér's V against frozen ``scipy.stats.chi2_contingency
(correction=False)`` reference values (scipy is cross-checked locally, not a committed dependency);
an independent recomputation of the chi-square from the definition (no scipy); transpose invariance;
the perfect-independence and strong-association extremes; the low-expected-count (Cochran) warning;
monotonicity of the p-value as the table is scaled up; every degenerate guard (too few rows/columns,
ragged shape, negative counts, empty row/column, zero total, over the cap, bad alpha); a Monte-Carlo
proof of type-I control under the independence null; and the service + HTTP layer (precision,
localization, 400 on a degenerate table, 422 on a malformed one).
"""

import math
import random
from decimal import Decimal, localcontext

import pytest
from fastapi.testclient import TestClient

from app.backend.app.main import create_app
from app.backend.app.schemas.api import CategoricalResultsRequest
from app.backend.app.services.results_service import analyze_categorical_results
from app.backend.app.stats.chi_square_independence import (
    MAX_CONTINGENCY_TOTAL,
    chi_square_independence_test,
    g_test_independence,
)

# Frozen references from scipy.stats.chi2_contingency(table, correction=False) — the uncorrected
# Pearson statistic. Cross-checked locally at implementation time; scipy is not a committed dependency.
# Each row: (table, chi_square, dof, p_value, cramers_v, n_total, min_expected).
SCIPY_REFERENCE = [
    ([[30, 70], [50, 50]], 8.3333333333, 1, 0.0038924171, 0.2041241452, 200, 40.0),
    ([[10, 20, 30], [30, 20, 10]], 20.0, 2, 0.0000453999, 0.4082482905, 120, 20.0),
    ([[20, 30, 50], [25, 35, 40], [30, 40, 30]], 8.4285714286, 4, 0.0770821454, 0.1185226520, 300, 25.0),
    ([[90, 10], [10, 90]], 128.0, 1, 0.0, 0.8, 200, 50.0),
    ([[1, 2], [3, 1]], 1.2152777778, 1, 0.2702893848, 0.4166666667, 7, 1.2857142857),
]


@pytest.mark.parametrize("table,chi,dof,p,v,n,min_exp", SCIPY_REFERENCE)
def test_matches_scipy_reference(table, chi, dof, p, v, n, min_exp) -> None:
    result = chi_square_independence_test(table)
    assert result["chi_square"] == pytest.approx(chi, abs=1e-6)
    assert result["degrees_of_freedom"] == dof
    assert result["p_value"] == pytest.approx(p, abs=1e-6)
    assert result["cramers_v"] == pytest.approx(v, abs=1e-6)
    assert result["n_total"] == n
    assert result["min_expected_count"] == pytest.approx(min_exp, abs=1e-6)


def test_chi_square_matches_definition_independently() -> None:
    """Recompute the statistic and Cramér's V straight from the textbook definition (no module call
    for the math) and confirm the module agrees."""
    table = [[12, 5, 8], [7, 14, 9], [3, 6, 21]]
    rows = len(table)
    cols = len(table[0])
    row_totals = [sum(r) for r in table]
    col_totals = [sum(table[i][j] for i in range(rows)) for j in range(cols)]
    n = sum(row_totals)
    expected_chi = sum(
        (table[i][j] - row_totals[i] * col_totals[j] / n) ** 2 / (row_totals[i] * col_totals[j] / n)
        for i in range(rows)
        for j in range(cols)
    )
    expected_v = math.sqrt(expected_chi / (n * min(rows - 1, cols - 1)))

    result = chi_square_independence_test(table)
    assert result["chi_square"] == pytest.approx(expected_chi, rel=1e-12)
    assert result["cramers_v"] == pytest.approx(expected_v, rel=1e-12)
    assert result["degrees_of_freedom"] == (rows - 1) * (cols - 1)


def test_transpose_invariance() -> None:
    """Chi-square, df and Cramér's V are invariant under transposing the table (independence is a
    symmetric relationship between the two classifications)."""
    table = [[10, 20, 30], [30, 20, 10]]
    transposed = [[table[i][j] for i in range(len(table))] for j in range(len(table[0]))]
    a = chi_square_independence_test(table)
    b = chi_square_independence_test(transposed)
    assert a["chi_square"] == pytest.approx(b["chi_square"], rel=1e-12)
    assert a["degrees_of_freedom"] == b["degrees_of_freedom"]
    assert a["p_value"] == pytest.approx(b["p_value"], rel=1e-9)
    assert a["cramers_v"] == pytest.approx(b["cramers_v"], rel=1e-12)


@pytest.mark.parametrize("test", [chi_square_independence_test, g_test_independence])
def test_perfect_independence_is_zero(test) -> None:
    result = test([[12, 18, 30], [20, 30, 50]])
    assert result["chi_square"] == 0
    assert result["p_value"] == 1
    assert result["cramers_v"] == 0
    assert result["is_significant"] is False


def _decimal_g(table: list[list[int]]) -> float:
    # Evaluate the original signed log-likelihood sum with enough guard digits for cancellation.
    with localcontext() as context:
        context.prec = 65
        total = sum(map(sum, table))
        column_totals = list(map(sum, zip(*table, strict=True)))
        statistic = Decimal(0)
        for row in table:
            for observed, column_total in zip(row, column_totals, strict=True):
                if observed:
                    ratio = Decimal(observed * total) / (sum(row) * column_total)
                    statistic += observed * ratio.ln()
        return float(2 * statistic)


@pytest.mark.parametrize("test", [chi_square_independence_test, g_test_independence])
@pytest.mark.parametrize("n", [99_999, 1_000_000])
def test_nearly_independent_counts(test, n) -> None:
    table = [[n, n + 1], [n + 1, n + 2]]
    total = 4 * n + 4
    # For this 2x2 table ad - bc = -1, and the row and column margins coincide.
    pearson = total / ((2 * n + 1) * (2 * n + 3)) ** 2
    expected = pearson if test is chi_square_independence_test else _decimal_g(table)
    result = test(table)
    assert result["chi_square"] == pytest.approx(expected, rel=1e-13, abs=0)
    assert result["cramers_v"] == pytest.approx(math.sqrt(pearson / total), rel=1e-13, abs=0)
    assert result["p_value"] == pytest.approx(math.erfc(math.sqrt(expected / 2)), rel=0, abs=1e-15)


def test_strong_association_cramers_v_near_one() -> None:
    result = chi_square_independence_test([[100, 0], [0, 100]])
    # A perfectly diagonal 2x2 has Cramér's V = 1 (maximal association).
    assert result["cramers_v"] == pytest.approx(1.0, abs=1e-12)
    assert result["is_significant"] is True


def test_cramers_v_always_in_unit_interval() -> None:
    for table, *_ in SCIPY_REFERENCE:
        v = chi_square_independence_test(table)["cramers_v"]
        assert 0.0 <= v <= 1.0


def test_low_expected_warning_flag() -> None:
    # Sparse 2x2: expected counts fall below 5 -> warning.
    assert chi_square_independence_test([[1, 2], [3, 1]])["low_expected_warning"] is True
    # Well-populated table: every expected count is comfortably above 5 -> no warning.
    assert chi_square_independence_test([[30, 70], [50, 50]])["low_expected_warning"] is False


def test_p_value_decreases_as_table_scales_up() -> None:
    """The same association pattern at a larger sample size is more significant (smaller p)."""
    base = [[30, 20], [20, 30]]
    scaled = [[300, 200], [200, 300]]
    p_small = chi_square_independence_test(base)["p_value"]
    p_large = chi_square_independence_test(scaled)["p_value"]
    assert p_large < p_small


def test_is_significant_respects_alpha() -> None:
    table = [[20, 30, 50], [25, 35, 40], [30, 40, 30]]  # p ~ 0.077
    assert chi_square_independence_test(table, alpha=0.10)["is_significant"] is True
    assert chi_square_independence_test(table, alpha=0.05)["is_significant"] is False


# --- degenerate guards -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "table",
    [
        [[0, 0], [5, 5]],  # empty row
        [[5, 0], [5, 0]],  # empty column
    ],
)
def test_empty_row_or_column_raises(table) -> None:
    with pytest.raises(ValueError, match="row and column"):
        chi_square_independence_test(table)


def test_zero_total_raises() -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        chi_square_independence_test([[0, 0], [0, 0]])


def test_too_few_rows_raises() -> None:
    with pytest.raises(ValueError, match="two rows"):
        chi_square_independence_test([[1, 2]])


def test_too_few_columns_raises() -> None:
    with pytest.raises(ValueError, match="two columns"):
        chi_square_independence_test([[1], [2]])


def test_ragged_table_raises() -> None:
    with pytest.raises(ValueError, match="rectangular"):
        chi_square_independence_test([[1, 2, 3], [4, 5]])


def test_negative_counts_raise() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        chi_square_independence_test([[1, -2], [3, 4]])


def test_alpha_out_of_range_raises() -> None:
    with pytest.raises(ValueError, match="alpha"):
        chi_square_independence_test([[30, 70], [50, 50]], alpha=1.5)


def test_total_over_cap_raises() -> None:
    half = MAX_CONTINGENCY_TOTAL  # each cell at the cap -> total well over it
    with pytest.raises(ValueError, match="cap"):
        chi_square_independence_test([[half, half], [half, half]])


# --- Monte-Carlo type-I control under the independence null -----------------------------------


def test_type_one_error_is_controlled_under_independence() -> None:
    """Under H0 (both groups share the same success probability, so group and outcome are
    independent) the test should reject at roughly alpha, not far above it."""
    rng = random.Random(20240630)
    alpha = 0.05
    trials = 400
    n_per_group = 200
    p_shared = 0.4
    rejections = 0
    for _ in range(trials):
        a = sum(1 for _ in range(n_per_group) if rng.random() < p_shared)
        b = sum(1 for _ in range(n_per_group) if rng.random() < p_shared)
        table = [[a, n_per_group - a], [b, n_per_group - b]]
        if chi_square_independence_test(table, alpha=alpha)["is_significant"]:
            rejections += 1
    rate = rejections / trials
    # Expected ~0.05; with 400 trials a [0.02, 0.10] band is a wide, stable guard.
    assert 0.02 <= rate <= 0.10


# --- service layer ---------------------------------------------------------------------------


def test_service_preserves_estimates_and_sets_verdict() -> None:
    response = analyze_categorical_results(
        CategoricalResultsRequest(table=[[10, 20, 30], [30, 20, 10]])
    )
    assert response.degrees_of_freedom == 2
    assert response.num_rows == 2 and response.num_cols == 3
    assert response.n_total == 120
    assert response.is_significant is True
    assert response.verdict == "Association detected"
    assert "Cramér's V" in response.interpretation
    # For two degrees of freedom the survival function is exp(-chi_square / 2).
    assert response.p_value == pytest.approx(math.exp(-10), abs=1e-11)
    assert response.cramers_v == pytest.approx(math.sqrt(20 / 120), rel=1e-14)


def test_service_degenerate_raises_value_error() -> None:
    with pytest.raises(ValueError):
        analyze_categorical_results(CategoricalResultsRequest(table=[[0, 0], [5, 5]]))


# --- HTTP endpoint ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["chi_square", "g_test"])
def test_endpoint_preserves_nearly_independent_results(method) -> None:
    table = [[99_999, 100_000], [100_000, 100_001]]
    response = TestClient(create_app()).post(
        "/api/v1/results/categorical", json={"table": table, "test_type": method},
    )
    assert response.status_code == 200
    body = response.json()
    pearson = 400_000 / (199_999 * 200_001) ** 2
    expected = pearson if method == "chi_square" else _decimal_g(table)
    expected_v = math.sqrt(pearson / 400_000)
    assert body["chi_square"] == pytest.approx(expected, rel=1e-13, abs=0)
    assert body["cramers_v"] == pytest.approx(expected_v, rel=1e-13, abs=0)
    statistic = body["interpretation"].split(" on ")[0].split()[-1]
    effect = body["interpretation"].split("Cramér's V ")[1].split()[0]
    assert float(statistic) == pytest.approx(expected, rel=1e-4, abs=0)
    assert float(effect) == pytest.approx(expected_v, rel=1e-4, abs=0)


@pytest.mark.parametrize("method", ["chi_square", "g_test"])
@pytest.mark.parametrize("last_cell", [198_006, 198_005, 198_004])
def test_endpoint_expected_count_at_warning_threshold(method, last_cell) -> None:
    table = [[5, 995], [995, last_cell]]
    expected = 1_000**2 / sum(map(sum, table))
    response = TestClient(create_app()).post(
        "/api/v1/results/categorical", json={"table": table, "test_type": method},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["min_expected_count"] == pytest.approx(expected, rel=1e-14)
    assert body["low_expected_warning"] is (expected < 5)


@pytest.mark.parametrize(
    "method,a,b,alpha,expected_p",
    [
        ("chi_square", 2706, 2605, 0.05, 0.04999993148270149),
        ("chi_square", 3622, 3505, 0.05, 0.05000032223322738),
        ("g_test", 2014, 1927, 0.05, 0.04999969304426347),
        ("g_test", 2498, 2401, 0.05, 0.05000046873013878),
        ("chi_square", 2706, 2605, 0.04999992, 0.04999993148270149),
    ],
)
def test_endpoint_preserves_p_value_near_alpha(method, a, b, alpha, expected_p) -> None:
    # References use erfc(sqrt(statistic / 2)), the survival function for one degree of freedom.
    response = TestClient(create_app()).post(
        "/api/v1/results/categorical",
        json={"table": [[a, b], [b, a]], "test_type": method, "alpha": alpha},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_significant"] is (expected_p < alpha)
    assert body["p_value"] == pytest.approx(expected_p, abs=5e-11)
    displayed_p = float(body["interpretation"].split("p-value ")[1].split(";")[0])
    assert (displayed_p < alpha) if expected_p < alpha else (displayed_p > alpha)


def test_endpoint_significant() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/categorical",
        json={"table": [[90, 10], [10, 90]], "alpha": 0.05},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_significant"] is True
    assert body["degrees_of_freedom"] == 1
    assert body["cramers_v"] == pytest.approx(0.8, abs=1e-4)
    assert body["low_expected_warning"] is False


def test_endpoint_not_significant() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/categorical",
        json={"table": [[25, 25], [25, 25]]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_significant"] is False
    assert body["p_value"] == pytest.approx(1.0, abs=1e-6)


def test_endpoint_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    body = {"table": [[10, 20, 30], [30, 20, 10]]}
    english = client.post("/api/v1/results/categorical", json=body)
    russian = client.post("/api/v1/results/categorical", json=body, headers={"Accept-Language": "ru"})
    assert english.status_code == 200 and russian.status_code == 200
    en, ru = english.json(), russian.json()
    assert en["verdict"] == "Association detected"
    assert ru["verdict"] != en["verdict"]
    assert "Связь" in ru["verdict"]
    # Numbers are language-independent.
    assert ru["chi_square"] == en["chi_square"]
    assert ru["p_value"] == en["p_value"]
    assert ru["cramers_v"] == en["cramers_v"]


def test_endpoint_low_expected_warning() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/categorical", json={"table": [[1, 2], [3, 1]]})
    assert response.status_code == 200
    assert response.json()["low_expected_warning"] is True


def test_endpoint_ragged_table_returns_422() -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/results/categorical", json={"table": [[1, 2, 3], [4, 5]]})
    assert response.status_code == 422


def test_endpoint_empty_row_returns_400() -> None:
    """A structurally valid but statistically degenerate table (empty row) is a ValueError from the
    stats layer, which the global handler maps to 400, not 422."""
    client = TestClient(create_app())
    response = client.post("/api/v1/results/categorical", json={"table": [[0, 0], [5, 5]]})
    assert response.status_code == 400


def test_endpoint_too_many_rows_returns_422() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/categorical",
        json={"table": [[1, 1] for _ in range(60)]},  # exceeds the dimension cap
    )
    assert response.status_code == 422


# --- G-test (likelihood-ratio chi-square) ----------------------------------------------------

# Frozen references from scipy.stats.chi2_contingency(table, lambda_="log-likelihood",
# correction=False) — cross-checked locally at implementation time; scipy is not a committed dependency.
# Each row: (table, G, dof, p_value).
G_TEST_REFERENCE = [
    ([[10, 20, 30], [15, 25, 20], [12, 18, 25]], 3.96198552, 4, 0.41117500),
    ([[30, 10, 15], [20, 25, 18]], 8.38529783, 2, 0.01510622),
    ([[0, 10], [8, 6]], 11.43125315, 1, 0.00072219),  # a zero cell contributes 0 to G (x*ln x -> 0)
]


@pytest.mark.parametrize("table,g,dof,p", G_TEST_REFERENCE)
def test_g_test_matches_scipy_reference(table, g, dof, p) -> None:
    result = g_test_independence(table)
    assert result["chi_square"] == pytest.approx(g, abs=1e-6)  # the ``chi_square`` key carries G
    assert result["degrees_of_freedom"] == dof
    assert result["p_value"] == pytest.approx(p, abs=1e-6)


@pytest.mark.parametrize(
    "table,expected_v",
    [([[10, 0], [0, 10]], 1.0), ([[15, 5], [5, 15]], 0.5)],
)
def test_g_test_reports_cramers_v_from_pearson(table, expected_v) -> None:
    result = g_test_independence(table)
    assert result["cramers_v"] == pytest.approx(expected_v)


def test_g_test_zero_cell_contributes_nothing() -> None:
    """An empty *cell* (O = 0) is fine — lim_{x->0} x*ln x = 0 — only an empty row/column is degenerate.
    Recompute G from the definition, skipping the zero cell, and confirm the module agrees."""
    table = [[0, 10], [8, 6]]
    row_totals = [10, 14]
    col_totals = [8, 16]
    total = 24
    expected_g = 2.0 * sum(
        table[i][j] * math.log(table[i][j] / (row_totals[i] * col_totals[j] / total))
        for i in range(2)
        for j in range(2)
        if table[i][j] != 0
    )
    assert g_test_independence(table)["chi_square"] == pytest.approx(expected_g, rel=1e-12)


def test_g_test_differs_from_pearson_but_is_close() -> None:
    """G and Pearson's chi-square are distinct power-divergence statistics but numerically close."""
    table = [[10, 20, 30], [15, 25, 20], [12, 18, 25]]
    g = g_test_independence(table)["chi_square"]
    chi = chi_square_independence_test(table)["chi_square"]
    assert g != pytest.approx(chi, abs=1e-6)
    assert g == pytest.approx(chi, abs=0.2)


def test_g_test_shares_degeneracy_guards() -> None:
    with pytest.raises(ValueError, match="row and column"):
        g_test_independence([[0, 0], [5, 5]])
    with pytest.raises(ValueError, match="rectangular"):
        g_test_independence([[1, 2, 3], [4, 5]])
    with pytest.raises(ValueError, match="two rows"):
        g_test_independence([[1, 2]])


def test_service_dispatches_g_test() -> None:
    response = analyze_categorical_results(
        CategoricalResultsRequest(table=[[10, 20, 30], [15, 25, 20], [12, 18, 25]], test_type="g_test")
    )
    assert response.test_type == "g_test"
    assert response.degrees_of_freedom == 4
    assert response.chi_square == pytest.approx(3.9620, abs=1e-4)
    assert response.p_value == pytest.approx(0.411175, abs=1e-6)
    assert "G" in response.interpretation


def test_service_defaults_to_chi_square() -> None:
    response = analyze_categorical_results(
        CategoricalResultsRequest(table=[[10, 20, 30], [30, 20, 10]])
    )
    assert response.test_type == "chi_square"


def test_endpoint_g_test_returns_g_statistic() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/categorical",
        json={"table": [[10, 20, 30], [15, 25, 20], [12, 18, 25]], "test_type": "g_test"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["test_type"] == "g_test"
    assert body["chi_square"] == pytest.approx(3.9620, abs=1e-4)
    assert body["p_value"] == pytest.approx(0.411175, abs=1e-6)
    assert body["cramers_v"] == pytest.approx(0.10543391824413582, rel=1e-14)


def test_endpoint_g_test_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    body = {"table": [[10, 20, 30], [15, 25, 20], [12, 18, 25]], "test_type": "g_test"}
    russian = client.post("/api/v1/results/categorical", json=body, headers={"Accept-Language": "ru"})
    assert russian.status_code == 200
    assert "G-критерий" in russian.json()["interpretation"]


def test_endpoint_malformed_test_type_returns_422() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/categorical",
        json={"table": [[30, 70], [50, 50]], "test_type": "not_a_test"},
    )
    assert response.status_code == 422
