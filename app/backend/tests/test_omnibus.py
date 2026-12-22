"""Tests for the omnibus analyzers (``stats/omnibus.py``) and their service / endpoint wiring.

Coverage: the Welch one-way ANOVA F / denominator df against frozen ``statsmodels.stats.oneway.
anova_oneway(use_var="unequal")`` reference values and the Kruskal–Wallis H / p against
``scipy.stats.kruskal`` (cross-checked locally via scratchpad ``verify_omnibus_vs_scipy.py``, not
committed dependencies, so the constants are frozen to keep the suite stdlib-only and CI-safe); the
``student_t.f_sf`` F-distribution survival against ``scipy.stats.f.sf``; the tie-corrected
Kruskal–Wallis path; the degenerate guards (a group with zero within-group variance for Welch, a
group of one, all-observations-tied for Kruskal–Wallis); and the service + HTTP layer (precision,
localization, 400 on a degenerate input, 422 on a malformed one — too few groups, a group with fewer
than two values).
"""

import math

import pytest
from fastapi.testclient import TestClient

from app.backend.app.main import create_app
from app.backend.app.schemas.api import OmnibusResultsRequest
from app.backend.app.services.results_service import analyze_omnibus_results
from app.backend.app.stats.omnibus import kruskal_wallis_test, welch_anova_test
from app.backend.app.stats.student_t import f_sf

# Three unbalanced, heteroscedastic arms (see the scratchpad verification for the frozen numbers).
G1 = [5.1, 4.8, 6.2, 5.5, 4.9, 5.7, 6.0, 5.3]
G2 = [6.5, 7.1, 6.8, 7.4, 6.9, 7.7, 6.2, 7.0, 7.3]
G3 = [5.9, 6.3, 6.7, 5.5, 6.1, 6.4, 7.2]
GROUPS = [G1, G2, G3]


# --- Welch's ANOVA ---------------------------------------------------------------------------


def test_welch_anova_matches_statsmodels() -> None:
    result = welch_anova_test(GROUPS)
    assert result is not None
    # statsmodels anova_oneway(use_var="unequal", welch_correction=True) on the same data.
    assert result["test_statistic"] == pytest.approx(20.6233997113, abs=1e-9)
    assert result["p_value"] == pytest.approx(0.0000860564, abs=1e-9)
    assert result["df_numerator"] == 2.0
    assert result["df_denominator"] == pytest.approx(13.2250716024, abs=1e-7)
    # Descriptive eta squared (SS_between / SS_total on the raw data).
    assert result["effect_size"] == pytest.approx(0.6577832702, abs=1e-9)
    assert result["num_groups"] == 3
    assert result["n_total"] == 24
    assert [s["n"] for s in result["group_summaries"]] == [8, 9, 7]
    assert result["group_summaries"][0]["mean"] == pytest.approx(5.4375, abs=1e-9)


def test_welch_anova_zero_within_group_variance_returns_none() -> None:
    # A group whose values are all identical has zero variance ⇒ its weight n/s² is infinite.
    assert welch_anova_test([[5.0, 5.0, 5.0], [6.0, 7.0, 8.0]]) is None


@pytest.mark.parametrize("scale", [1e-200, 1e200])
def test_welch_anova_is_independent_of_measurement_units(scale: float) -> None:
    result = welch_anova_test([[x * scale for x in group] for group in GROUPS])
    assert result is not None
    assert result["test_statistic"] == pytest.approx(20.6233997113, abs=1e-9)
    assert result["df_denominator"] == pytest.approx(13.2250716024, abs=1e-7)
    assert result["p_value"] == pytest.approx(0.0000860564, abs=1e-9)
    assert result["effect_size"] == pytest.approx(0.6577832702, abs=1e-9)
    assert result["is_significant"]
    assert result["group_summaries"][0]["mean"] / scale == pytest.approx(5.4375)
    assert result["group_summaries"][0]["std"] / scale == pytest.approx(0.5069164485)


def test_welch_anova_preserves_differences_at_a_shared_large_offset() -> None:
    groups = [[0, 2, 2], [2, 4, 4], [4, 6, 6]]
    shifted = [[float(2**53 + x) for x in group] for group in groups]
    result = welch_anova_test(shifted)
    assert result is not None
    assert result["test_statistic"] == pytest.approx(54 / 7)
    assert result["effect_size"] == pytest.approx(0.75)


def test_welch_anova_with_tiny_and_large_spreads_in_one_experiment() -> None:
    groups = [[-1e-200, 0, 1e-200], [1e-200, 2e-200, 3e-200], [-1e200, 0, 1e200]]
    result = welch_anova_test(groups)
    assert result is not None
    # Relative weights are 1, 1 and 1e-800. At float precision S = 3/4
    # and the uncorrected F numerator is 3.
    assert result["test_statistic"] == pytest.approx(48 / 19, abs=1e-12)
    assert result["df_denominator"] == pytest.approx(32 / 9, abs=1e-12)
    assert [arm["std"] for arm in result["group_summaries"]] == pytest.approx(
        [1e-200, 1e-200, 1e200], rel=1e-12, abs=0,
    )


def test_welch_anova_group_of_one_returns_none() -> None:
    assert welch_anova_test([[5.0], [6.0, 7.0, 8.0]]) is None


def test_welch_anova_requires_two_groups() -> None:
    with pytest.raises(ValueError):
        welch_anova_test([[1.0, 2.0, 3.0]])


def test_welch_anova_rejects_non_finite() -> None:
    with pytest.raises(ValueError):
        welch_anova_test([[1.0, 2.0], [3.0, float("nan")]])


# --- Kruskal–Wallis --------------------------------------------------------------------------


def test_kruskal_wallis_matches_scipy() -> None:
    result = kruskal_wallis_test(GROUPS)
    assert result is not None
    # scipy.stats.kruskal(G1, G2, G3): H = 15.3558529..., p = 0.0004629338.
    assert result["test_statistic"] == pytest.approx(15.3558529156, abs=1e-9)
    assert result["p_value"] == pytest.approx(0.0004629338, abs=1e-9)
    assert result["df_numerator"] == 2.0
    # ε² = H / (N − 1).
    assert result["effect_size"] == pytest.approx(0.6676457789, abs=1e-9)
    mean_ranks = [s["mean_rank"] for s in result["group_summaries"]]
    assert mean_ranks == pytest.approx([5.375, 18.833333333, 12.5], abs=1e-6)


def test_kruskal_wallis_tie_correction_matches_scipy() -> None:
    tie_groups = [[1.0, 2.0, 2.0, 3.0], [2.0, 3.0, 3.0, 4.0], [3.0, 3.0, 4.0, 5.0]]
    result = kruskal_wallis_test(tie_groups)
    assert result is not None
    # scipy.stats.kruskal on the tied data: H = 5.4051724..., p = 0.0670319299 (tie-corrected).
    assert result["test_statistic"] == pytest.approx(5.4051724138, abs=1e-9)
    assert result["p_value"] == pytest.approx(0.0670319299, abs=1e-9)
    assert result["effect_size"] == pytest.approx(0.4913793103, abs=1e-9)


def test_kruskal_wallis_all_tied_returns_none() -> None:
    # No rank variation ⇒ the tie correction collapses to zero, H is undefined.
    assert kruskal_wallis_test([[3.0, 3.0, 3.0], [3.0, 3.0, 3.0]]) is None


def test_kruskal_wallis_equal_mean_ranks_have_zero_statistic() -> None:
    result = kruskal_wallis_test([list(map(float, range(22)))] * 3)
    assert result is not None
    assert result["test_statistic"] == result["effect_size"] == 0
    assert result["p_value"] == 1


def test_kruskal_wallis_distinct_tied_groups_explain_all_rank_variation() -> None:
    result = kruskal_wallis_test([[0.0] * 2, [1.0] * 10])
    assert result is not None
    assert result["test_statistic"] == 11
    assert result["effect_size"] == 1


def test_kruskal_wallis_requires_two_groups() -> None:
    with pytest.raises(ValueError):
        kruskal_wallis_test([[1.0, 2.0, 3.0]])


# --- F-distribution survival -----------------------------------------------------------------


def test_f_sf_matches_scipy() -> None:
    # scipy.stats.f.sf reference values. Tolerance 1e-7 matches the incomplete-beta continued-fraction
    # convergence (_BETACF_EPS = 3e-7); the fractional-df case sits ~1e-9 off scipy's value.
    assert f_sf(5.0, 2, 10) == pytest.approx(0.03125, abs=1e-7)
    assert f_sf(0.5, 2, 8.0) == pytest.approx(0.6242950770, abs=1e-7)
    assert f_sf(1.0, 3, 3.5) == pytest.approx(0.4883109229, abs=1e-7)
    assert f_sf(10.0, 4, 20.0) == pytest.approx(0.0001298357, abs=1e-7)
    # A non-positive F sits below the whole distribution.
    assert f_sf(0.0, 2, 10) == 1.0
    assert f_sf(-3.0, 2, 10) == 1.0


def test_f_sf_rejects_bad_degrees_of_freedom() -> None:
    with pytest.raises(ValueError):
        f_sf(2.0, 0, 10)


def test_f_sf_resolves_a_small_positive_statistic() -> None:
    # The F(1, 2) CDF is sqrt(f / (2 + f)).
    f = 1e-20
    assert f_sf(f, 1, 2) == pytest.approx(1 - math.sqrt(f / (2 + f)), abs=1e-15)


# --- service layer ---------------------------------------------------------------------------


def test_service_welch_preserves_estimates_and_sets_verdict() -> None:
    response = analyze_omnibus_results(
        OmnibusResultsRequest(test_type="welch_anova", groups=GROUPS)
    )
    assert response.test_type == "welch_anova"
    assert response.test_statistic == pytest.approx(20.6233997113, abs=1e-9)
    assert response.df_numerator == 2.0
    assert response.df_denominator == pytest.approx(13.2250716024, abs=1e-7)
    assert response.p_value == pytest.approx(0.0000860564, abs=1e-9)
    assert response.effect_size == pytest.approx(0.6577832702, abs=1e-9)
    assert response.is_significant is True
    assert response.num_groups == 3
    assert response.n_total == 24
    assert "η²" in response.effect_size_label
    assert response.group_summaries[1].mean == pytest.approx(sum(G2) / len(G2))
    assert response.group_summaries[0].median is None  # Welch path leaves rank fields empty


def test_service_kruskal_sets_rank_summary() -> None:
    response = analyze_omnibus_results(
        OmnibusResultsRequest(test_type="kruskal_wallis", groups=GROUPS)
    )
    assert response.test_type == "kruskal_wallis"
    assert response.test_statistic == pytest.approx(15.3558529156, abs=1e-9)
    assert response.df_denominator is None  # chi-square referred, no denominator df
    assert response.effect_size == pytest.approx(0.6676457789, abs=1e-9)
    assert response.group_summaries[1].mean_rank == pytest.approx(18 + 5 / 6, abs=1e-12)
    assert response.group_summaries[0].mean is None  # rank path leaves mean/std empty


def test_service_degenerate_welch_raises() -> None:
    with pytest.raises(ValueError):
        analyze_omnibus_results(
            OmnibusResultsRequest(test_type="welch_anova", groups=[[5.0, 5.0, 5.0], [6.0, 7.0, 8.0]])
        )


# --- HTTP endpoint ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,analyze", [("welch_anova", welch_anova_test), ("kruskal_wallis", kruskal_wallis_test)])
def test_endpoint_preserves_p_value_and_alpha_at_the_decision_boundary(method, analyze) -> None:
    groups = [[1, 2, 2, 3], [2, 3, 3, 4], [3, 3, 4, 5]]
    p = analyze(groups)["p_value"]
    client = TestClient(create_app())
    for alpha in (math.nextafter(p, 0), p, math.nextafter(p, 1)):
        response = client.post("/api/v1/results/omnibus", json={"test_type": method, "groups": groups, "alpha": alpha})
        assert response.status_code == 200
        body = response.json()
        assert body["p_value"] == p
        assert body["is_significant"] is (p < alpha)
        assert float(body["verdict"].split("alpha=")[1]) == alpha
        displayed_p = float(body["interpretation"].split("p-value ")[1].split(";")[0])
        assert (displayed_p < alpha) == (p < alpha)
        assert (displayed_p == alpha) == (p == alpha)


def test_endpoint_welch_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/omnibus",
        json={"test_type": "welch_anova", "groups": GROUPS, "alpha": 0.05},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["test_type"] == "welch_anova"
    assert body["p_value"] == pytest.approx(0.0000860564, abs=1e-9)
    assert body["is_significant"] is True
    assert body["df_denominator"] == pytest.approx(13.2250716024, abs=1e-7)
    assert len(body["group_summaries"]) == 3


def test_endpoint_kruskal_round_trip() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/omnibus",
        json={"test_type": "kruskal_wallis", "groups": GROUPS},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["test_type"] == "kruskal_wallis"
    assert body["test_statistic"] == pytest.approx(15.3558529156, abs=1e-9)
    assert body["df_denominator"] is None
    assert body["p_value"] == pytest.approx(0.0004629338, abs=1e-9)


@pytest.mark.parametrize("method", ["welch_anova", "kruskal_wallis"])
def test_endpoint_keeps_small_statistics_effects_and_group_summaries(method: str) -> None:
    if method == "welch_anova":
        groups = [[1e-6, 3e-6], [1.000001e-6, 3.000001e-6]]
        center, expected_center, symbol, statistic = "mean", 2e-6, "η²", "F"
    else:
        groups = [[i * 1e-8 for i in range(50)] for _ in range(3)]
        groups[1][-1] += 0.5e-8
        center, expected_center, symbol, statistic = "median", 24.5e-8, "ε²", "H"
    client = TestClient(create_app())
    response = client.post("/api/v1/results/omnibus", json={"test_type": method, "groups": groups})
    assert response.status_code == 200
    body = response.json()
    assert body["group_summaries"][0][center] == pytest.approx(expected_center, abs=1e-18)
    if method == "welch_anova":
        assert body["group_summaries"][0]["std"] == pytest.approx(math.sqrt(2) * 1e-6, abs=1e-18)
    for field, marker in (("test_statistic", statistic), ("effect_size", symbol)):
        assert 0 < body[field] < 0.00005
        text_value = body["interpretation"].split(f" {marker} ")[1].split()[0]
        assert float(text_value) == pytest.approx(body[field], rel=1e-4, abs=0)


def test_endpoint_kruskal_medians_stay_finite_for_large_measurements() -> None:
    groups = [[1e308, 1.2e308], [8e307, 1.4e308], [7.5e307, 1.15e308]]
    client = TestClient(create_app(), raise_server_exceptions=False)
    response = client.post("/api/v1/results/omnibus", json={"test_type": "kruskal_wallis", "groups": groups})
    assert response.status_code == 200
    medians = [summary["median"] for summary in response.json()["group_summaries"]]
    assert medians == pytest.approx([1.1e308, 1.1e308, 9.5e307])


def test_endpoint_welch_reports_unrepresentable_standard_deviation() -> None:
    groups = [[-1.7e308, 1.7e308], [1, 2]]
    client = TestClient(create_app(), raise_server_exceptions=False)
    response = client.post("/api/v1/results/omnibus", json={"test_type": "welch_anova", "groups": groups})
    assert response.status_code == 400
    assert "standard deviation" in response.text.lower()


def test_endpoint_localizes_via_accept_language() -> None:
    client = TestClient(create_app())
    payload = {"test_type": "welch_anova", "groups": GROUPS}
    english = client.post("/api/v1/results/omnibus", json=payload)
    russian = client.post("/api/v1/results/omnibus", json=payload, headers={"Accept-Language": "ru"})
    assert english.status_code == 200 and russian.status_code == 200
    en, ru = english.json(), russian.json()
    assert ru["verdict"] != en["verdict"]
    # Numbers are language-independent.
    assert ru["test_statistic"] == en["test_statistic"]
    assert ru["p_value"] == en["p_value"]


def test_endpoint_group_with_one_value_returns_422() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/omnibus",
        json={"test_type": "welch_anova", "groups": [[1.0, 2.0], [3.0]]},
    )
    assert response.status_code == 422


def test_endpoint_single_group_returns_422() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/omnibus",
        json={"test_type": "kruskal_wallis", "groups": [[1.0, 2.0, 3.0]]},
    )
    assert response.status_code == 422


def test_endpoint_degenerate_welch_returns_400() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/results/omnibus",
        json={"test_type": "welch_anova", "groups": [[5.0, 5.0, 5.0], [6.0, 7.0, 8.0]]},
    )
    assert response.status_code == 400
