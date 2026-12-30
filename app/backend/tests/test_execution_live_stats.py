"""Phase D — live experiment statistics over ingested exposures/conversions.

Covers the per-variation analysis-aggregate repository query (CTE join + dedup + holdout
exclusion), the live-stats service (SRM guardrail, frequentist + Bayesian comparison,
sequential boundary, CUPED variance reduction over an ingested pre-period covariate), and
the read endpoints (live-stats + pre-period ingestion).
"""

import copy
import json
import math
import random
import sqlite3
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import NormalDist
from threading import Event

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.config import get_settings
from app.backend.app.constants import DECISION_SHIP_PROBABILITY, MAX_CUPED_COVARIATES
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.services.live_stats.common import _calc_payload_from_design
from app.backend.app.services.live_stats.primary import (
    _SIZING_INPUT_KEYS,
    _build_sequential_block,
    compute_monitoring_plan,
    resolve_monitoring_plan,
)
from app.backend.app.services.live_stats_service import build_live_stats
from app.backend.app.services.monitoring_plan_service import bind_monitoring_plan
from app.backend.app.stats.sequential import obrien_fleming_boundaries
from app.backend.app.stats.student_t import t_cdf, t_ppf
from app.backend.tests.test_api_routes import _continuous_full_payload, _full_payload

# --- fixtures / builders --------------------------------------------------------------


def _repo() -> ProjectRepository:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    db_path = temp_dir / f"{uuid.uuid4()}.sqlite3"
    return ProjectRepository(str(db_path))


def _project(repo: ProjectRepository) -> str:
    project = repo.create_project(
        {
            "project": {"project_name": "Live exp"},
            "hypothesis": {},
            "setup": {},
            "metrics": {},
            "constraints": {},
            "additional_context": {},
        }
    )
    return project["id"]


def _binary_design(*, n_looks: int = 1) -> dict:
    return {
        "metrics": {
            "primary_metric_name": "purchase",
            "metric_type": "binary",
            "baseline_value": 0.10,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": None,
        },
        "setup": {
            "traffic_split": [50, 50],
            "variants_count": 2,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
        },
        "constraints": {
            "n_looks": n_looks,
            "analysis_mode": "frequentist",
            "seasonality_present": False,
            "active_campaigns_present": False,
            "long_test_possible": True,
            "credibility": 0.95,
        },
    }


def _continuous_design() -> dict:
    design = _binary_design()
    design["metrics"] = {
        "primary_metric_name": "aov",
        "metric_type": "continuous",
        "baseline_value": 45.0,
        "mde_pct": 4.4,
        "alpha": 0.05,
        "power": 0.8,
        "std_dev": 12.0,
    }
    return design


def _arm(index: int, exposed: int, converted: int, value_sum: float = 0.0, value_sq_sum: float = 0.0) -> dict:
    return {
        "variation_index": index,
        "exposed_users": exposed,
        "converted_users": converted,
        "value_sum": value_sum,
        "value_sq_sum": value_sq_sum,
    }


def _aggregates(*arms: dict) -> dict:
    return {"experiment_id": "e", "metric_name": "purchase", "variations": list(arms)}


def _log_beta(alpha: int, beta: int) -> float:
    return math.lgamma(alpha) + math.lgamma(beta) - math.lgamma(alpha + beta)


def _miller_beta_greater(
    alpha_x: int,
    beta_x: int,
    alpha_y: int,
    beta_y: int,
) -> float:
    log_terms = [
        _log_beta(alpha_y + index, beta_x + beta_y)
        - math.log(beta_x + index)
        - _log_beta(1 + index, beta_x)
        - _log_beta(alpha_y, beta_y)
        for index in range(alpha_x)
    ]
    anchor = max(log_terms)
    return math.exp(anchor) * math.fsum(
        math.exp(log_term - anchor) for log_term in log_terms
    )


def _reference_probability_beta_greater(
    control_users: int,
    control_conversions: int,
    treatment_users: int,
    treatment_conversions: int,
) -> float:
    alpha_x = treatment_conversions + 1
    beta_x = treatment_users - treatment_conversions + 1
    alpha_y = control_conversions + 1
    beta_y = control_users - control_conversions + 1
    terms, complement, parameters = min(
        (
            (alpha_x, False, (alpha_x, beta_x, alpha_y, beta_y)),
            (alpha_y, True, (alpha_y, beta_y, alpha_x, beta_x)),
            (beta_y, False, (beta_y, alpha_y, beta_x, alpha_x)),
            (beta_x, True, (beta_x, alpha_x, beta_y, alpha_y)),
        ),
        key=lambda candidate: candidate[0],
    )
    assert terms > 0
    probability = _miller_beta_greater(*parameters)
    return min(1.0, max(0.0, 1.0 - probability if complement else probability))


def _normal_probability_from_counts(
    control_users: int,
    control_conversions: int,
    treatment_users: int,
    treatment_conversions: int,
) -> float:
    control_alpha = control_conversions + 1
    control_beta = control_users - control_conversions + 1
    treatment_alpha = treatment_conversions + 1
    treatment_beta = treatment_users - treatment_conversions + 1
    control_mean = control_alpha / (control_alpha + control_beta)
    treatment_mean = treatment_alpha / (treatment_alpha + treatment_beta)
    control_variance = (
        control_alpha
        * control_beta
        / ((control_alpha + control_beta) ** 2 * (control_alpha + control_beta + 1))
    )
    treatment_variance = (
        treatment_alpha
        * treatment_beta
        / (
            (treatment_alpha + treatment_beta) ** 2
            * (treatment_alpha + treatment_beta + 1)
        )
    )
    return NormalDist().cdf(
        (treatment_mean - control_mean)
        / math.sqrt(control_variance + treatment_variance)
    )


def _p_b_beats_a_boundary_cases() -> tuple[tuple[int, int, int, int], ...]:
    sample_sizes = (
        (50, 50),
        (100, 150),
        (200, 100),
        (500, 500),
        (750, 1000),
        (1000, 750),
        (2500, 3000),
        (5000, 5000),
        (5001, 5001),
        (6000, 7500),
        (7500, 6000),
        (10000, 10000),
        (12000, 8000),
        (25000, 30000),
        (30000, 25000),
        (50000, 40000),
        (100000, 120000),
    )
    rng = random.Random(7107)
    cases: list[tuple[int, int, int, int]] = []
    for control_users, treatment_users in sample_sizes:
        control_conversions = round(rng.uniform(0.02, 0.80) * control_users)
        low = 0
        high = treatment_users
        while low < high:
            treatment_conversions = (low + high) // 2
            probability = _normal_probability_from_counts(
                control_users,
                control_conversions,
                treatment_users,
                treatment_conversions,
            )
            if probability >= DECISION_SHIP_PROBABILITY:
                high = treatment_conversions
            else:
                low = treatment_conversions + 1
        cases.extend(
            (
                (
                    control_users,
                    control_conversions,
                    treatment_users,
                    max(0, low - 1),
                ),
                (control_users, control_conversions, treatment_users, low),
                (
                    control_users,
                    control_conversions,
                    treatment_users,
                    min(treatment_users, low + 1),
                ),
            )
        )
    cases.extend(((5000, 500, 5000, 551), (1000, 100, 1000, 123)))
    assert len(cases) == 53
    assert len(set(cases)) == 53
    return tuple(cases)


_P_B_BEATS_A_BOUNDARY_CASES = _p_b_beats_a_boundary_cases()


def _cuped_arm(
    index: int, xs: list[float], ys: list[float]
) -> dict:
    """A CUPED per-variation sufficient-statistics row from paired (X, Y) values."""
    assert len(xs) == len(ys)
    return {
        "variation_index": index,
        "n": len(xs),
        "sum_x": sum(xs),
        "sum_x2": sum(x * x for x in xs),
        "sum_y": sum(ys),
        "sum_y2": sum(y * y for y in ys),
        "sum_xy": sum(x * y for x, y in zip(xs, ys, strict=True)),
    }


def _multi_cuped_arm(index: int, covariates: list[list[float]], ys: list[float]) -> dict:
    """A multi-covariate CUPED per-variation row. ``covariates`` is a list of k per-covariate
    value-lists (each length n, aligned with ``ys``); the regression sufficient statistics
    (sum_x[], sum_xy[], symmetric sum_xx[][]) are rolled up here as the repository would."""
    n = len(ys)
    k = len(covariates)
    assert all(len(values) == n for values in covariates)
    return {
        "variation_index": index,
        "n": n,
        "sum_y": float(sum(ys)),
        "sum_y2": float(sum(y * y for y in ys)),
        "sum_x": [float(sum(covariates[j])) for j in range(k)],
        "sum_xy": [float(sum(covariates[j][i] * ys[i] for i in range(n))) for j in range(k)],
        "sum_xx": [
            [float(sum(covariates[i][m] * covariates[j][m] for m in range(n))) for j in range(k)]
            for i in range(k)
        ],
    }


def _multi_cuped_aggregates(names: list[str], *arms: dict, too_many: bool = False) -> dict:
    return {
        "experiment_id": "e",
        "metric_name": "aov",
        "covariate_names": list(names),
        "too_many_covariates": too_many,
        "variations": list(arms),
    }


def _ratio_design(*, n_looks: int = 1) -> dict:
    design = _binary_design(n_looks=n_looks)
    design["metrics"] = {
        "primary_metric_name": "ctr",
        "metric_type": "ratio",
        "numerator_metric_name": "clicks",
        "denominator_metric_name": "impressions",
        "baseline_value": 0.2,
        "mde_pct": 5,
        "alpha": 0.05,
        "power": 0.8,
    }
    return design


def _ratio_aggregates(*arms: dict) -> dict:
    # arms reuse the CUPED sufficient-statistics shape (x = denominator, y = numerator).
    return {
        "experiment_id": "e",
        "numerator_metric": "clicks",
        "denominator_metric": "impressions",
        "variations": list(arms),
    }


# --- repository: analysis aggregates --------------------------------------------------


def test_analysis_aggregates_join_dedups_users_and_excludes_holdout() -> None:
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 0},
            {"user_id": "u4", "variation_index": 1},
            {"user_id": "u5", "variation_index": 1},
            {"user_id": "uH", "variation_index": -1},  # holdout — excluded from the arms
        ],
    )
    repo.record_conversions(
        exp,
        [
            # u1 converts twice on the primary metric -> counts once, value sums to 2.0
            {"user_id": "u1", "metric": "purchase", "value": 1.0},
            {"user_id": "u1", "metric": "purchase", "value": 1.0},
            {"user_id": "u2", "metric": "purchase", "value": 1.0},
            {"user_id": "u3", "metric": "other", "value": 9.0},  # different metric -> ignored
            {"user_id": "u4", "metric": "purchase", "value": 1.0},
            {"user_id": "uH", "metric": "purchase", "value": 1.0},  # holdout -> excluded
        ],
    )

    aggregates = repo.get_experiment_analysis_aggregates(exp, "purchase")
    assert aggregates is not None
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}

    assert by_index[0]["exposed_users"] == 3
    assert by_index[0]["converted_users"] == 2  # u1, u2 (u3 only converted on "other")
    assert by_index[0]["value_sum"] == 3.0  # u1: 2.0 + u2: 1.0 + u3: 0
    assert by_index[0]["value_sq_sum"] == 5.0  # 2.0**2 + 1.0**2 + 0

    assert by_index[1]["exposed_users"] == 2
    assert by_index[1]["converted_users"] == 1  # u4
    assert -1 not in by_index  # holdout never appears


def test_analysis_aggregates_none_for_unknown_experiment() -> None:
    repo = _repo()
    assert repo.get_experiment_analysis_aggregates("missing", "purchase") is None


def test_analysis_aggregates_empty_for_fresh_experiment() -> None:
    repo = _repo()
    exp = _project(repo)
    aggregates = repo.get_experiment_analysis_aggregates(exp, "purchase")
    assert aggregates == {
        "experiment_id": exp,
        "metric_name": "purchase",
        "variations": [],
        "population_policy_version": "analytical_population_v1",
    }


def test_primary_continuous_large_mean_preserves_std_via_stable_centered() -> None:
    """E2E regression for catastrophic cancellation at ~1e9 on primary continuous.

    Five values mean+[-2,-1,0,1,2] have true centered SS=10 and sample variance 2.5.
    Raw ``SUM(v*v)-n*mean^2`` collapses to ~0 in SQLite float64, so the pre-fix primary
    live continuous std and Welch inference collapsed. Repository two-pass
    ``value_centered_ss`` plus service prefer-stable path must recover std=sqrt(2.5)
    and an evaluable comparison.
    """
    mean = 1e9
    offsets = [-2.0, -1.0, 0.0, 1.0, 2.0]
    repo = _repo()
    exp = _project(repo)
    exposures: list[dict] = []
    conversions: list[dict] = []
    for arm in (0, 1):
        # Identical within-arm scatter on both arms; treatment mean shifted by +3 so
        # the effect is non-zero while both arms share the same cancellation risk.
        arm_mean = mean + (3.0 if arm == 1 else 0.0)
        for i, delta in enumerate(offsets):
            uid = f"a{arm}_u{i}"
            exposures.append({"user_id": uid, "variation_index": arm})
            conversions.append({"user_id": uid, "metric": "aov", "value": arm_mean + delta})
    repo.record_exposures(exp, exposures)
    repo.record_conversions(exp, conversions)

    analysis = repo.get_experiment_analysis_aggregates(exp, "aov")
    assert analysis is not None
    assert len(analysis["variations"]) == 2
    for arm in analysis["variations"]:
        assert arm["exposed_users"] == 5
        assert "value_sq_sum" in arm  # Raw aggregate shape preserved.
        assert "value_centered_ss" in arm
        assert arm["value_centered_ss"] == pytest.approx(10.0, abs=1e-6)
        # Document the failure mode the patch fixes.
        n = arm["exposed_users"]
        arm_mean = arm["value_sum"] / n
        raw_ss = arm["value_sq_sum"] - n * arm_mean * arm_mean
        assert abs(raw_ss) < 1.0

    result = build_live_stats(exp, _continuous_design(), analysis)
    assert result["metric_type"] == "continuous"
    comparison = result["comparisons"][0]
    expected_std = math.sqrt(2.5)
    assert comparison["control"]["std"] == pytest.approx(expected_std, abs=1e-4)
    assert comparison["treatment"]["std"] == pytest.approx(expected_std, abs=1e-4)
    assert comparison["control"]["mean"] == pytest.approx(mean, rel=0, abs=1e-3)
    assert comparison["treatment"]["mean"] == pytest.approx(mean + 3.0, rel=0, abs=1e-3)
    assert comparison["status"] == "ok"
    assert comparison["analysis"] is not None
    assert comparison["analysis"]["observed_effect"] == pytest.approx(3.0, abs=1e-3)


# --- repository: ratio aggregates (F2) ------------------------------------------------


def test_ratio_aggregates_rolls_up_numerator_and_denominator_per_user() -> None:
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 1},
            {"user_id": "uH", "variation_index": -1},  # holdout — excluded from the arms
        ],
    )
    repo.record_conversions(
        exp,
        [
            # u1: 2 clicks over 10 impressions; u2: 1 click over 20 impressions.
            {"user_id": "u1", "metric": "clicks", "value": 2.0},
            {"user_id": "u1", "metric": "impressions", "value": 10.0},
            {"user_id": "u2", "metric": "clicks", "value": 1.0},
            {"user_id": "u2", "metric": "impressions", "value": 20.0},
            {"user_id": "u2", "metric": "other", "value": 99.0},  # unrelated metric -> ignored
            {"user_id": "u3", "metric": "clicks", "value": 5.0},
            {"user_id": "u3", "metric": "impressions", "value": 50.0},
            {"user_id": "uH", "metric": "clicks", "value": 100.0},  # holdout -> excluded
        ],
    )

    aggregates = repo.get_ratio_aggregates(exp, "clicks", "impressions")
    assert aggregates is not None
    assert aggregates["numerator_metric"] == "clicks"
    assert aggregates["denominator_metric"] == "impressions"
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}

    # arm 0: u1 (x=10, y=2), u2 (x=20, y=1)
    assert by_index[0]["n"] == 2
    assert by_index[0]["sum_x"] == 30.0  # 10 + 20
    assert by_index[0]["sum_y"] == 3.0  # 2 + 1
    assert by_index[0]["sum_x2"] == 500.0  # 100 + 400
    assert by_index[0]["sum_y2"] == 5.0  # 4 + 1
    assert by_index[0]["sum_xy"] == 40.0  # 10*2 + 20*1
    assert by_index[0]["centered_sxx"] == pytest.approx(50.0)
    assert by_index[0]["centered_syy"] == pytest.approx(0.5)
    assert by_index[0]["centered_sxy"] == pytest.approx(-5.0)
    # arm 1: u3 (x=50, y=5)
    assert by_index[1]["n"] == 1
    assert by_index[1]["sum_xy"] == 250.0  # 50*5
    assert -1 not in by_index  # holdout never appears


def test_ratio_large_mean_preserves_delta_via_stable_centered_e2e() -> None:
    """Repository and live delta-method inference remain stable for pairs near 1e9."""
    mean = 1e9
    x_offsets = (-2.0, -1.0, 0.0, 1.0, 2.0)
    y_offsets = (-2.0, 0.0, 1.0, -1.0, 2.0)
    repo = _repo()
    exp = _project(repo)
    exposures: list[dict] = []
    conversions: list[dict] = []
    for variation_index in (0, 1):
        y_shift = 3.0 if variation_index == 1 else 0.0
        for index, (x_offset, y_offset) in enumerate(
            zip(x_offsets, y_offsets, strict=True)
        ):
            user_id = f"a{variation_index}_u{index}"
            exposures.append({"user_id": user_id, "variation_index": variation_index})
            conversions.extend(
                [
                    {
                        "user_id": user_id,
                        "metric": "impressions",
                        "value": mean + x_offset,
                    },
                    {
                        "user_id": user_id,
                        "metric": "clicks",
                        "value": mean + y_shift + y_offset,
                    },
                ]
            )
    repo.record_exposures(exp, exposures)
    repo.record_conversions(exp, conversions)

    aggregates = repo.get_ratio_aggregates(exp, "clicks", "impressions")
    assert aggregates is not None
    for arm in aggregates["variations"]:
        assert arm["centered_sxx"] == pytest.approx(10.0, abs=1e-6)
        assert arm["centered_syy"] == pytest.approx(10.0, abs=1e-6)
        assert arm["centered_sxy"] == pytest.approx(7.0, abs=1e-6)
        n = arm["n"]
        mean_x = arm["sum_x"] / n
        mean_y = arm["sum_y"] / n
        assert abs(arm["sum_x2"] - n * mean_x * mean_x) < 1.0
        assert abs(arm["sum_y2"] - n * mean_y * mean_y) < 1.0
        assert abs(arm["sum_xy"] - n * mean_x * mean_y) < 1.0

    analysis = repo.get_experiment_analysis_aggregates(exp, "ctr")
    assert analysis is not None
    result = build_live_stats(
        exp,
        _ratio_design(),
        analysis,
        ratio_aggregates=aggregates,
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["analysis"] is not None
    assert comparison["analysis"]["test_statistic"] > 3.0
    assert comparison["analysis"]["p_value"] < 0.001
    assert comparison["analysis"]["is_significant"] is True


def test_ratio_aggregates_counts_exposed_users_without_events() -> None:
    # Every exposed user is the analysis unit; one with no numerator/denominator events
    # contributes (x=0, y=0) and still counts toward n (it is not dropped).
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},  # no conversions -> (x=0, y=0)
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "clicks", "value": 3.0},
            {"user_id": "u1", "metric": "impressions", "value": 12.0},
        ],
    )
    aggregates = repo.get_ratio_aggregates(exp, "clicks", "impressions")
    assert aggregates is not None
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}
    assert by_index[0]["n"] == 2  # both exposed users count
    assert by_index[0]["sum_x"] == 12.0
    assert by_index[0]["sum_y"] == 3.0


def test_ratio_aggregates_none_for_unknown_experiment() -> None:
    repo = _repo()
    assert repo.get_ratio_aggregates("missing", "clicks", "impressions") is None


# --- service: SRM guardrail -----------------------------------------------------------


def test_live_stats_srm_ok_when_balanced() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    assert result["srm"]["status"] == "ok"
    assert result["srm"]["is_srm"] is False


def test_live_stats_srm_detected_when_split_is_broken() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 3000, 300))
    )
    assert result["srm"]["status"] == "srm_detected"
    assert result["srm"]["is_srm"] is True
    assert result["srm"]["p_value"] < 0.001


def test_live_stats_srm_insufficient_without_exposures() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 0, 0), _arm(1, 0, 0))
    )
    assert result["srm"]["status"] == "insufficient_data"


# --- service: frequentist + Bayesian comparison ---------------------------------------


def test_live_stats_binary_comparison_runs_frequentist_and_bayesian() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["treatment_index"] == 1
    assert comparison["analysis"]["is_significant"] is True
    assert comparison["analysis"]["observed_effect"] > 0
    prob = comparison["probability_treatment_beats_control"]
    assert 0.0 <= prob <= 1.0
    assert prob > 0.9  # treatment 12% clearly beats control 10%


@pytest.mark.parametrize(
    (
        "control_users",
        "control_conversions",
        "treatment_users",
        "treatment_conversions",
    ),
    _P_B_BEATS_A_BOUNDARY_CASES,
)
def test_p_b_beats_a_boundary_has_no_decision_threshold_flip(
    control_users: int,
    control_conversions: int,
    treatment_users: int,
    treatment_conversions: int,
) -> None:
    exact_probability = _reference_probability_beta_greater(
        control_users,
        control_conversions,
        treatment_users,
        treatment_conversions,
    )
    comparison = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(
            _arm(0, control_users, control_conversions),
            _arm(1, treatment_users, treatment_conversions),
        ),
    )["comparisons"][0]
    reported_probability = comparison["probability_treatment_beats_control"]

    assert reported_probability == pytest.approx(exact_probability, abs=2.5e-4)
    assert (reported_probability >= DECISION_SHIP_PROBABILITY) is (
        exact_probability >= DECISION_SHIP_PROBABILITY
    )


def test_live_stats_continuous_probability_rounded_to_monte_carlo_precision() -> None:
    # Continuous P(treatment > control) remains a 10k-draw Monte-Carlo estimate
    # with standard error up to 0.005. Away from boundaries, three decimals suffice.
    continuous = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=3000.0),
            _arm(1, 4, 4, value_sum=180.0, value_sq_sum=8600.0),
        ),
    )["comparisons"][0]["probability_treatment_beats_control"]
    assert continuous is not None
    assert round(continuous, 3) == continuous


@pytest.mark.parametrize(("difference", "positive_draws", "confidence"), [
    (0.594, 9497, None), (0.595, 9501, "medium"),
    (0.833, 9899, "medium"), (0.834, 9900, "high"), (0.835, 9901, "high"),
    (-0.863, 101, "medium"), (-0.864, 99, "high"),
    (1.3, 9998, "high"), (-1.3, 4, "high"),
])
def test_continuous_probability_preserves_decision_and_extreme_outcomes(
    difference: float, positive_draws: int, confidence: str | None,
) -> None:
    # The observed SDs exceed the planned SD. All positive near-threshold
    # effects clear the planned sample, Welch test and practical minimum.
    design = _continuous_design()
    design["metrics"].update(alpha=0.1, mde_pct=0.001, std_dev=0.01)
    n = 10_000
    control, treatment = 45.0, 45.0 + difference
    control_sq = n * control**2 + (n - 1) * 20**2
    treatment_sq = n * treatment**2 + (n - 1) * 30**2
    live = build_live_stats(
        "e", design,
        _aggregates(
            _arm(0, n, n, n * control, control_sq),
            _arm(1, n, n, n * treatment, treatment_sq),
        ),
        holdout_aggregates=_holdout_aggregates(n, n, n * control, control_sq),
    )
    comparison = live["comparisons"][0]
    decision = synthesize_decision(live, project_payload=design)
    probability = positive_draws / 10_000
    if difference > 0:
        assert comparison["analysis"]["is_significant"]
        assert comparison["analysis"]["ci_lower"] > decision["policy"]["minimum_worthwhile_effect"]
        assert (decision["verdict"] == "ship") == (probability >= DECISION_SHIP_PROBABILITY)
        if probability < DECISION_SHIP_PROBABILITY:
            reason = next(r for r in decision["reasons"] if r["code"] == "bayesian_probability_below_threshold")
            assert reason["params"]["probability"] == probability
    else:
        assert decision["verdict"] == "no_ship"
    if confidence is not None:
        assert decision["confidence"] == confidence
    assert comparison["probability_treatment_beats_control"] == probability
    assert live["holdout"]["probability_treated_beats_holdout"] == probability


def test_live_stats_comparison_insufficient_data_when_arm_too_small() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 1, 0), _arm(1, 1, 1))
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "insufficient_data"
    assert comparison["analysis"] is None


def test_live_stats_continuous_comparison_has_frequentist_and_bayesian() -> None:
    # control values mean 25 (sq_sum 3000 over n=4), treatment mean 45 (sq_sum 8600 over n=4)
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=3000.0),
            _arm(1, 4, 4, value_sum=180.0, value_sq_sum=8600.0),
        ),
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["control"]["mean"] == 25.0
    assert comparison["analysis"]["observed_effect"] == 20.0
    prob = comparison["probability_treatment_beats_control"]
    assert 0.0 <= prob <= 1.0
    assert prob > 0.5  # treatment mean 45 > control mean 25


# --- service: ratio metrics (F2, delta method) ----------------------------------------

# Denominators (impressions) shared across arms; numerators (clicks) chosen so control ratio
# ≈ 0.20 and treatment ≈ 0.30, with per-user scatter so the delta-method variance is non-zero.
_RATIO_DEN = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
_RATIO_NUM_CONTROL = [1.0, 5.0, 5.0, 9.0, 12.0, 10.0]  # sum 42 / 210 = 0.20
_RATIO_NUM_TREATMENT = [2.0, 7.0, 9.0, 12.0, 17.0, 16.0]  # sum 63 / 210 = 0.30


def test_live_stats_ratio_runs_delta_method_and_always_valid() -> None:
    result = build_live_stats(
        "e",
        _ratio_design(),
        _aggregates(_arm(0, 6, 0), _arm(1, 6, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, _RATIO_DEN, _RATIO_NUM_CONTROL),
            _cuped_arm(1, _RATIO_DEN, _RATIO_NUM_TREATMENT),
        ),
    )
    assert result["metric_type"] == "ratio"
    comparison = result["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["treatment_index"] == 1
    assert comparison["control"]["ratio"] == pytest.approx(0.20, abs=1e-6)
    assert comparison["treatment"]["ratio"] == pytest.approx(0.30, abs=1e-6)
    assert comparison["analysis"]["metric_type"] == "ratio"
    assert comparison["analysis"]["observed_effect"] == pytest.approx(0.10, abs=1e-6)
    # The anytime-valid (mSPRT) view is computed over the same ratio difference.
    assert comparison["always_valid"]["status"] in ("ok", "not_evaluable")
    # Bayesian P(B>A) is not provided for ratio metrics in the MVP.
    assert comparison["probability_treatment_beats_control"] is None
    # CUPED routes through the continuous estimator, so it does not apply to a ratio metric.
    assert result["cuped"]["status"] == "not_applicable"


def test_live_stats_ratio_insufficient_when_arm_too_small() -> None:
    result = build_live_stats(
        "e",
        _ratio_design(),
        _aggregates(_arm(0, 1, 0), _arm(1, 1, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, [10.0], [2.0]),
            _cuped_arm(1, [10.0], [3.0]),
        ),
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "insufficient_data"
    assert comparison["analysis"] is None
    assert comparison["control"]["ratio"] is None


@pytest.mark.parametrize("unit", [1e-9, 1e-154])
def test_live_ratio_preserves_units_in_both_analyses(unit: float) -> None:
    design = _ratio_design()
    design["metrics"]["baseline_value"] = 0  # Use the observed variance as the mixing variance.
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, 4, 0), _arm(1, 4, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, [1.0] * 4, [i * unit for i in (1, 2, 3, 4)]),
            _cuped_arm(1, [1.0] * 4, [i * unit for i in (4, 5, 6, 7)]),
        ),
    )
    comparison = result["comparisons"][0]
    assert comparison["control"]["ratio"] / unit == pytest.approx(2.5)
    assert comparison["treatment"]["ratio"] / unit == pytest.approx(5.5)
    assert comparison["analysis"]["observed_effect"] / unit == pytest.approx(3)
    block = comparison["always_valid"]
    assert block["status"] == "ok"
    assert block["mixture_variance"] / unit / unit == pytest.approx(5 / 6)
    radius = 2 * math.sqrt((5 / 6) * (math.log(20) + 0.5 * math.log(2)))
    assert block["ci_sequence_lower"] / unit == pytest.approx(3 - radius, rel=1e-12)
    assert block["ci_sequence_upper"] / unit == pytest.approx(3 + radius, rel=1e-12)
    assert block["always_valid_p_value"] == pytest.approx(math.sqrt(2) * math.exp(-2.7), rel=1e-12)


def test_live_ratio_without_recoverable_variance_is_insufficient() -> None:
    # All stored second moments have underflowed, but the arm estimates are still known.
    xs = [1e-200] * 4
    result = build_live_stats(
        "e", _ratio_design(), _aggregates(_arm(0, 4, 0), _arm(1, 4, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, xs, [i * 1e-200 for i in (1, 2, 3, 4)]),
            _cuped_arm(1, xs, [i * 1e-200 for i in (4, 5, 6, 7)]),
        ),
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "insufficient_data"
    assert comparison["control"]["ratio"] == pytest.approx(2.5)
    assert comparison["treatment"]["ratio"] == pytest.approx(5.5)
    assert comparison["analysis"] is None


def test_live_monitoring_reports_only_representable_sequence_bounds() -> None:
    from app.backend.app.services.live_stats.common import _always_valid_block

    block = _always_valid_block(1e308, 1e308, 1.0, 0.05)
    assert block["status"] == "ok"
    assert block["always_valid_p_value"] == pytest.approx(math.exp(-0.5))
    assert block["ci_sequence_lower"] / 1e308 == pytest.approx(1 - math.sqrt(2 * math.log(20)))
    assert block["ci_sequence_upper"] is None


@pytest.mark.parametrize(("nominal_alpha", "confidence_percent"), [
    (0.05, "97.5"),
    (1e-17, "99.9999999999999995"),
    (1e-30, "(100 − 5e-29)"),
])
def test_live_stats_ratio_multi_arm_uses_bonferroni(nominal_alpha: float, confidence_percent: str) -> None:
    design = _ratio_design()
    design["metrics"]["alpha"] = nominal_alpha
    design["setup"]["variants_count"] = 3
    design["setup"]["traffic_split"] = [34, 33, 33]
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 6, 0), _arm(1, 6, 0), _arm(2, 6, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, _RATIO_DEN, _RATIO_NUM_CONTROL),
            _cuped_arm(1, _RATIO_DEN, _RATIO_NUM_TREATMENT),
            _cuped_arm(2, _RATIO_DEN, _RATIO_NUM_TREATMENT),
        ),
    )
    comparisons = result["comparisons"]
    assert len(comparisons) == 2
    for comparison in comparisons:
        assert comparison["status"] == "ok"
        analysis = comparison["analysis"]
        assert analysis["ci_level"] == 1 - nominal_alpha / 2
        assert analysis["is_significant"] == (analysis["p_value"] < nominal_alpha / 2)
        assert "Bonferroni" in comparison["note"]
        assert f"{confidence_percent}% CI" in analysis["interpretation"]
        if nominal_alpha < 0.05:
            assert f"alpha={nominal_alpha / 2}" in analysis["verdict"]
            assert analysis["ci_lower"] < 0 < analysis["ci_upper"]


def test_live_ratio_reports_underflow_below_the_design_alpha() -> None:
    design = _ratio_design()
    design["metrics"]["alpha"] = 1e-30
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, 2, 0), _arm(1, 2, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, [1, 1], [1, 3]),
            _cuped_arm(1, [1, 1], [101, 103]),
        ),
    )
    analysis = result["comparisons"][0]["analysis"]
    assert analysis["p_value"] == 0
    assert analysis["is_significant"]
    assert "p-value < 1e-30" in analysis["interpretation"]


def test_live_stats_ratio_sequential_does_not_crash_with_multiple_looks() -> None:
    # Ratio sizing can produce a planned denominator, but this tiny live read has too little
    # exposure to place a usable sequential boundary.
    result = build_live_stats(
        "e",
        _ratio_design(n_looks=4),
        _aggregates(_arm(0, 6, 0), _arm(1, 6, 0)),
        ratio_aggregates=_ratio_aggregates(
            _cuped_arm(0, _RATIO_DEN, _RATIO_NUM_CONTROL),
            _cuped_arm(1, _RATIO_DEN, _RATIO_NUM_TREATMENT),
        ),
    )
    assert result["sequential"]["status"] == "insufficient_data"
    # The primary comparison still computed fine.
    assert result["comparisons"][0]["status"] == "ok"


def test_live_stats_multi_arm_compares_each_treatment_to_control() -> None:
    design = _binary_design()
    design["setup"]["traffic_split"] = [34, 33, 33]
    design["setup"]["variants_count"] = 3
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 3400, 340), _arm(1, 3300, 360), _arm(2, 3300, 300)),
    )
    assert [c["treatment_index"] for c in result["comparisons"]] == [1, 2]


def test_live_stats_multi_arm_applies_bonferroni_to_each_comparison() -> None:
    # Three variants -> two control-vs-treatment comparisons -> each test runs at alpha / 2 = 0.025,
    # so the reported confidence level is 0.975 and the comparison carries the Bonferroni note. This
    # mirrors the planning side (stats.binary) and keeps the live readout's family-wise error in line
    # with the alpha the sample size was planned for.
    design = _binary_design()
    design["setup"]["traffic_split"] = [34, 33, 33]
    design["setup"]["variants_count"] = 3
    _with_guardrails(design, _guardrail_metric("error_rate", baseline_rate=5))
    arms = [_arm(0, 4000, 400), _arm(1, 4000, 480), _arm(2, 4000, 360)]
    result = build_live_stats(
        "e",
        design,
        _aggregates(*arms),
        stratified_aggregates=_stratified_aggregates(_stratum("all", *arms)),
        guardrail_aggregates={"error_rate": _aggregates(*arms)},
    )
    for comparison in result["stratified"]["comparisons"] + result["guardrail"]["metrics"][0]["comparisons"]:
        assert comparison["alpha"] == 0.025
    comparisons = result["comparisons"]
    assert [c["treatment_index"] for c in comparisons] == [1, 2]
    for comparison in comparisons:
        assert comparison["status"] == "ok"
        assert comparison["analysis"]["ci_level"] == 0.975
        assert "Bonferroni" in (comparison["note"] or "")


def test_live_stats_two_arm_keeps_nominal_alpha() -> None:
    # One treatment -> Bonferroni is a no-op: nominal 0.05 -> 0.95 CI level, no multiple-comparison
    # note. Guards the two-variant path against regressing when the multi-arm correction was added.
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 4000, 400), _arm(1, 4000, 480))
    )
    comparison = result["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["analysis"]["ci_level"] == 0.95
    assert comparison["note"] is None


@pytest.mark.parametrize("metric_type", ["binary", "continuous"])
@pytest.mark.parametrize("nominal_alpha,confidence_percent", [
    (0.001, "99.95"), (0.4, "80.0"), (1e-17, "99.9999999999999995"),
])
def test_live_primary_and_holdout_use_project_alpha(
    metric_type: str, nominal_alpha: float, confidence_percent: str,
) -> None:
    design = _binary_design() if metric_type == "binary" else _continuous_design()
    design["metrics"]["alpha"] = nominal_alpha
    design["setup"].update(variants_count=3, traffic_split=[34, 33, 33])
    # Sums and squared sums represent the same 0/1 outcomes as the counts.
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, 1000, 100, 100, 100), _arm(1, 1000, 150, 150, 150),
                                 _arm(2, 1000, 150, 150, 150)),
        holdout_aggregates=_holdout_aggregates(1000, 100, 100, 100),
    )
    alpha = nominal_alpha / 2
    for comparison in [*result["comparisons"], result["holdout"]]:
        assert comparison["status"] == "ok"
        analysis = comparison["analysis"]
        assert analysis["ci_level"] == 1 - alpha
        assert f"{confidence_percent}% CI" in analysis["interpretation"]
        assert analysis["is_significant"] == (analysis["p_value"] < alpha)
        assert (analysis["ci_lower"] > 0) == analysis["is_significant"]
        assert comparison["always_valid"]["confidence_level"] == 1 - alpha


@pytest.mark.parametrize("n,alpha", [(100, math.nextafter(1, 0)), (2**60, 0.05)])
def test_live_binary_interval_preserves_width_for_equal_rates(n: int, alpha: float) -> None:
    design = _binary_design()
    design["metrics"]["alpha"] = alpha
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, n, n // 2), _arm(1, n, n // 2)),
        holdout_aggregates=_holdout_aggregates(n, n // 2),
    )
    # At p = 1/2 each Wilson interval is symmetric. Combining the two
    # independent radii gives this Newcombe half-width in percentage points.
    z = -NormalDist().inv_cdf(alpha / 2)
    radius = 100 * z / math.sqrt(2 * (n + z * z))
    for comparison in (result["comparisons"][0], result["holdout"]):
        analysis = comparison["analysis"]
        assert (analysis["ci_lower"], analysis["ci_upper"]) == pytest.approx(
            (-radius, radius), rel=1e-12, abs=0,
        )


def test_live_binary_multi_arm_preserves_two_sided_tail_at_tiny_alpha() -> None:
    # With equal arms and every outcome different, z² = 2n. The two-sided
    # tail for n=738 is 13.00142... times the smallest positive float.
    n = 738
    design = _binary_design()
    design["metrics"]["alpha"] = 28 * math.ulp(0.0)
    design["setup"].update(variants_count=3, traffic_split=[34, 33, 33])
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, n, 0), _arm(1, n, n), _arm(2, n, n)),
    )
    expected_p = math.erfc(math.sqrt(n))
    assert expected_p < design["metrics"]["alpha"] / 2
    for comparison in result["comparisons"]:
        assert comparison["analysis"]["p_value"] == expected_p
        assert comparison["analysis"]["is_significant"] is True


@pytest.mark.parametrize("alpha", [1e-24, math.ulp(0.0)])
def test_live_welch_interval_for_small_samples_and_tiny_alpha(alpha: float) -> None:
    # Two observations per arm, [0, 1] and [1, 2]: Welch df=2, SE=sqrt(1/2).
    # For df=2, P(|T|>t)=1-t/sqrt(t²+2), so the exact CI radius is
    # (1-alpha)/sqrt(alpha*(2-alpha)). Split the roots to preserve subnormals.
    design = _continuous_design()
    design["metrics"]["alpha"] = alpha
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, 2, 1, 1, 1), _arm(1, 2, 2, 3, 5)),
    )
    radius = (1 - alpha) / (math.sqrt(alpha) * math.sqrt(2 - alpha))
    analysis = result["comparisons"][0]["analysis"]
    assert (analysis["ci_lower"], analysis["ci_upper"]) == pytest.approx(
        (1 - radius, 1 + radius), rel=1e-12, abs=0,
    )


# --- service: always-valid (mSPRT) ----------------------------------------------------


def test_live_stats_binary_comparison_includes_always_valid_block() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 650))
    )
    block = result["comparisons"][0]["always_valid"]
    assert block is not None
    assert block["status"] == "ok"
    assert 0.0 <= block["always_valid_p_value"] <= 1.0
    assert block["ci_sequence_lower"] < block["ci_sequence_upper"]
    assert block["confidence_level"] == 0.95  # two-arm: nominal alpha
    # tau^2 from the design MDE: baseline 0.10 * 5% relative = 0.005 absolute -> tau^2 = 2.5e-5.
    assert abs(block["mixture_variance"] - 2.5e-5) < 1e-9


def test_live_stats_continuous_comparison_includes_always_valid_block() -> None:
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 50, 50, value_sum=2250.0, value_sq_sum=108000.0),
            _arm(1, 50, 50, value_sum=2400.0, value_sq_sum=123000.0),
        ),
    )
    block = result["comparisons"][0]["always_valid"]
    assert block is not None
    assert block["status"] == "ok"
    assert block["ci_sequence_lower"] < block["ci_sequence_upper"]


def test_live_stats_always_valid_flags_clear_effect_and_excludes_zero() -> None:
    # A large, unambiguous lift (10% -> 14% on 5000/arm) should be anytime-significant, and the
    # confidence sequence must exclude zero in agreement with that verdict (test/CS duality).
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 700))
    )
    block = result["comparisons"][0]["always_valid"]
    assert block["is_significant"] is True
    assert block["ci_sequence_lower"] > 0  # whole sequence above zero
    assert block["always_valid_p_value"] < 0.05


def test_live_stats_always_valid_not_significant_without_effect() -> None:
    # Identical arms: no effect -> always-valid p clamps to 1, sequence straddles zero.
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 500))
    )
    block = result["comparisons"][0]["always_valid"]
    assert block["is_significant"] is False
    assert block["always_valid_p_value"] == 1.0
    assert block["ci_sequence_lower"] < 0 < block["ci_sequence_upper"]


def test_live_stats_always_valid_is_fwer_consistent_in_multi_arm() -> None:
    # Three variants -> each comparison runs at alpha/2 = 0.025, so the anytime-valid sequence uses
    # the same FWER-adjusted level (0.975) as the frequentist CI. Guards the multi-arm path.
    design = _binary_design()
    design["setup"]["traffic_split"] = [34, 33, 33]
    design["setup"]["variants_count"] = 3
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 4000, 400), _arm(1, 4000, 480), _arm(2, 4000, 360)),
    )
    for comparison in result["comparisons"]:
        assert comparison["always_valid"]["confidence_level"] == 0.975


# --- service: sequential + CUPED ------------------------------------------------------


def test_live_stats_sequential_fixed_horizon_when_single_look() -> None:
    result = build_live_stats(
        "e", _binary_design(n_looks=1), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    sequential = result["sequential"]
    assert sequential["status"] == "fixed_horizon"
    # The fixed-horizon block still carries the planned size and the share of it collected so far,
    # so the decision readout can tell the planned single read from an early peek.
    assert sequential["planned_sample_size_per_variant"] > 0
    assert 0.0 < sequential["information_fraction"] <= 1.0


def test_live_stats_fixed_horizon_fraction_is_none_when_sizing_unavailable() -> None:
    # A design whose sizing cannot be computed (continuous metric stored without std_dev) keeps the
    # fixed-horizon block usable — planned size and fraction just stay None instead of crashing.
    design = _binary_design(n_looks=1)
    design["metrics"]["metric_type"] = "continuous"
    design["metrics"]["std_dev"] = None
    result = build_live_stats(
        "e",
        design,
        _aggregates(
            {"variation_index": 0, "exposed_users": 50, "converted_users": 50, "value_sum": 500.0, "value_sq_sum": 5500.0},
            {"variation_index": 1, "exposed_users": 50, "converted_users": 50, "value_sum": 550.0, "value_sq_sum": 6600.0},
        ),
    )
    sequential = result["sequential"]
    assert sequential["status"] == "fixed_horizon"
    assert sequential["planned_sample_size_per_variant"] is None
    assert sequential["information_fraction"] is None


def test_live_stats_between_planned_looks_uses_anytime_valid_only() -> None:
    result = build_live_stats(
        "e", _binary_design(n_looks=3), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    sequential = result["sequential"]
    assert sequential["status"] == "active"
    assert sequential["planned_sample_size_per_variant"] > 0
    assert 0.0 < sequential["information_fraction"] <= 1.0
    assert sequential["current_boundary_z"] is None
    assert result["comparisons"][0]["sequential_significant"] is None
    assert result["comparisons"][0]["always_valid"] is not None


def test_live_stats_obf_is_only_evaluated_at_planned_looks_and_controls_type_i(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boundaries = obrien_fleming_boundaries(4, alpha=0.05)
    calculation = {
        "sequential_adjusted_sample_size": 100,
        "sequential_boundaries": boundaries,
    }
    monkeypatch.setattr(
        "app.backend.app.services.live_stats.primary.calculate_experiment_metrics",
        lambda _: calculation,
    )

    eligible_boundaries: list[tuple[int, float]] = []
    for total_exposed in range(1, 201):
        comparisons = [
            {"analysis": {"test_statistic": 0.0}, "sequential_significant": None}
        ]
        block = _build_sequential_block(
            project_payload={},
            n_looks=4,
            variants_count=2,
            total_exposed=total_exposed,
            comparisons=comparisons,
        )
        if block["current_boundary_z"] is not None:
            eligible_boundaries.append(
                (total_exposed, float(block["current_boundary_z"]))
            )

    generator = np.random.Generator(np.random.PCG64(20260823))
    increments = generator.standard_normal((20_000, 200))
    z_paths = np.cumsum(increments, axis=1) / np.sqrt(np.arange(1, 201))
    crossed = np.zeros(20_000, dtype=bool)
    for total_exposed, boundary in eligible_boundaries:
        crossed |= np.abs(z_paths[:, total_exposed - 1]) > boundary
    false_positive_rate = float(np.mean(crossed))

    assert false_positive_rate <= 0.055
    assert [total for total, _ in eligible_boundaries] == [50, 100, 150, 200]

    between_comparisons = [
        {"analysis": {"test_statistic": 100.0}, "sequential_significant": None}
    ]
    between = _build_sequential_block(
        project_payload={},
        n_looks=4,
        variants_count=2,
        total_exposed=51,
        comparisons=between_comparisons,
    )
    assert between["current_boundary_z"] is None
    assert between_comparisons[0]["sequential_significant"] is None


def test_live_stats_cuped_not_applicable_for_binary_metric() -> None:
    # Live CUPED routes through the continuous t-test, so it does not apply to binary metrics.
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 100, 10), _arm(1, 100, 12))
    )
    assert result["cuped"]["status"] == "not_applicable"
    assert result["cuped"]["comparisons"] == []


def test_live_stats_cuped_unavailable_for_continuous_without_covariate() -> None:
    # Continuous metric but no pre-period covariate ingested -> CUPED stays unavailable.
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=3000.0),
            _arm(1, 4, 4, value_sum=180.0, value_sq_sum=8600.0),
        ),
    )
    assert result["cuped"]["status"] == "unavailable"
    assert result["cuped"]["covariate_users_total"] == 0
    assert result["cuped"]["exposed_users_total"] == 8


# --- route ----------------------------------------------------------------------------


def _create_binary_project(client: TestClient, *, mde_pct: float = 5) -> str:
    # mde_pct sets the planned sample size and therefore whether a read at a few hundred users is
    # the planned fixed-horizon read (large mde -> small plan) or an early peek (default plan is
    # ~57.8k/arm, so every small ingest below is "early" unless a test opts out).
    payload = {
        "project": {
            "project_name": "Live route exp",
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "Testing the live-stats read.",
        },
        "hypothesis": {
            "change_description": "simpler checkout",
            "target_audience": "new users",
            "business_problem": "abandonment",
            "hypothesis_statement": "simpler checkout lifts conversion",
            "what_to_validate": "conversion",
            "desired_result": "uplift",
        },
        "setup": {
            "experiment_type": "ab",
            "randomization_unit": "user",
            "traffic_split": [50, 50],
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "variants_count": 2,
            "inclusion_criteria": "new users",
            "exclusion_criteria": "staff",
        },
        "metrics": {
            "primary_metric_name": "purchase",
            "metric_type": "binary",
            "baseline_value": 0.10,
            "expected_uplift_pct": 8,
            "mde_pct": mde_pct,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": None,
        },
        "constraints": {
            "seasonality_present": False,
            "active_campaigns_present": False,
            "returning_users_present": True,
            "interference_risk": "low",
            "technical_constraints": "none",
            "legal_or_ethics_constraints": "none",
            "known_risks": "none",
            "deadline_pressure": "low",
            "long_test_possible": True,
        },
        "additional_context": {"llm_context": ""},
    }
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    return created.json()["id"]


def test_live_stats_route_returns_404_for_unknown_experiment() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/experiments/missing/live-stats")
    assert response.status_code == 404


@pytest.mark.parametrize(("control", "treatment", "detected"), [
    (306, 393, True), (386, 483, False), (12, 100, True),
])
def test_srm_routes_and_decision_preserve_p_value(control: int, treatment: int, detected: bool) -> None:
    client = TestClient(create_app())
    project_id = _create_binary_project(client)
    root = f"/api/v1/experiments/{project_id}"
    counts = [control, treatment]
    exposures = [
        {"user_id": f"{arm}-{i}", "variation_index": arm}
        for arm, count in enumerate(counts) for i in range(count)
    ]
    posted = client.post(f"{root}/exposures", json={"exposures": exposures})
    assert posted.status_code == 200, posted.text
    live = client.get(f"{root}/live-stats")
    standalone = client.post(
        "/api/v1/srm-check", json={"observed_counts": counts, "expected_fractions": [0.5, 0.5]}
    )
    assert live.status_code == 200, live.text
    assert standalone.status_code == 200, standalone.text
    live_srm = live.json()["srm"]
    assert live_srm["status"] == ("srm_detected" if detected else "ok")

    statistic = (control - treatment) ** 2 / sum(counts)
    p = math.erfc(math.sqrt(statistic / 2))
    for result in (live_srm, standalone.json()):
        assert result["p_value"] == pytest.approx(p, rel=1e-14, abs=0)
        assert result["chi_square"] == pytest.approx(statistic, rel=1e-14)
        assert result["is_srm"] is detected
        assert (result["p_value"] < 0.001) is detected

    decision = client.get(f"{root}/decision")
    assert decision.status_code == 200, decision.text
    blockers = [b for b in decision.json()["blockers"] if b["code"] == "srm_mismatch"]
    assert [b["params"]["p_value"] for b in blockers] == ([live_srm["p_value"]] if detected else [])


def test_live_srm_preserves_small_expected_count() -> None:
    design = _binary_design()
    design["setup"]["traffic_split"] = [1, 99999]
    stats = build_live_stats("e", design, _aggregates(_arm(1, 1, 0)))
    assert stats["srm"]["expected_counts"] == [0.00001, 0.99999]


def test_live_stats_route_reports_srm_and_comparison() -> None:
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    exposures = [{"user_id": f"c{i}", "variation_index": 0} for i in range(200)]
    exposures += [{"user_id": f"t{i}", "variation_index": 1} for i in range(200)]
    assert (
        client.post(f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}).status_code
        == 200
    )
    conversions = [{"user_id": f"c{i}", "metric": "purchase"} for i in range(20)]
    conversions += [{"user_id": f"t{i}", "metric": "purchase"} for i in range(40)]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": conversions}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["metric_type"] == "binary"
    assert data["primary_metric_name"] == "purchase"
    assert data["exposures_total"] == 400
    assert data["srm"]["status"] == "ok"
    assert len(data["comparisons"]) == 1
    assert data["comparisons"][0]["control"]["conversion_rate"] == 0.1
    assert data["comparisons"][0]["treatment"]["conversion_rate"] == 0.2
    assert data["cuped"]["status"] == "not_applicable"  # binary metric
    assert "MVP" in data["disclaimer"]


# --- monitoring plan ------------------------------------------------------------------
#
# Codex audit 2026-11-20 (major, live_stats/primary.py): the plan was recomputed from the design
# on every read, so the exact inflation moved the look counts of experiments already running.


def _resized_sizing(monkeypatch: pytest.MonkeyPatch, extra: int) -> None:
    """A release whose sizing code gives ``extra`` more users per variant."""
    from app.backend.app.services import calculations_service

    def resized(payload: dict) -> dict:
        result = calculations_service.calculate_experiment_metrics(payload)
        result["results"]["sample_size_per_variant"] += extra
        if result.get("sequential_adjusted_sample_size"):
            result["sequential_adjusted_sample_size"] += extra
        return result

    monkeypatch.setattr(
        "app.backend.app.services.live_stats.primary.calculate_experiment_metrics", resized
    )


def test_monitoring_plan_is_stored_and_survives_a_sizing_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _repo()
    project_id = _project(repo)
    design = _binary_design(n_looks=4)

    assert repo.get_monitoring_plan(project_id) is None
    plan, is_new = resolve_monitoring_plan(design, 4, None)
    assert plan is not None and is_new
    assert plan["n_looks"] == 4 and len(plan["boundaries"]) == 4
    repo.save_monitoring_plan(project_id, plan)
    stored = repo.get_monitoring_plan(project_id)
    assert stored == plan

    # A later release sizes the same design differently: the stored plan stays in force.
    _resized_sizing(monkeypatch, 1000)
    assert resolve_monitoring_plan(design, 4, stored) == (stored, False)
    planned = plan["planned_sample_size_per_variant"]
    first_look = math.ceil(planned * 2 / 4)
    block = _build_sequential_block(
        project_payload=design,
        n_looks=4,
        variants_count=2,
        total_exposed=first_look,
        comparisons=[{"analysis": {"test_statistic": 0.0}, "sequential_significant": None}],
        monitoring_plan=stored,
    )
    assert block["planned_sample_size_per_variant"] == planned
    assert block["current_boundary_z"] == round(plan["boundaries"][0]["z_boundary"], 4)

    # Without the stored plan the same read finds no boundary: the first look has moved.
    moved = _build_sequential_block(
        project_payload=design,
        n_looks=4,
        variants_count=2,
        total_exposed=first_look,
        comparisons=[{"analysis": {"test_statistic": 0.0}, "sequential_significant": None}],
    )
    assert moved["planned_sample_size_per_variant"] == planned + 1000
    assert moved["current_boundary_z"] is None


def test_monitoring_plan_is_replaced_when_the_design_is_edited() -> None:
    repo = _repo()
    project_id = _project(repo)
    design = _binary_design(n_looks=4)
    plan, _ = resolve_monitoring_plan(design, 4, None)
    assert plan is not None
    assert repo.save_monitoring_plan(project_id, plan) == plan

    edited = _binary_design(n_looks=4)
    edited["metrics"]["mde_pct"] = 10
    stored = repo.get_monitoring_plan(project_id)
    replanned, is_new = resolve_monitoring_plan(edited, 4, stored)
    assert replanned is not None and is_new
    assert replanned["planned_sample_size_per_variant"] < plan["planned_sample_size_per_variant"]
    assert repo.save_monitoring_plan(project_id, replanned, replaces=stored) == replanned
    assert repo.get_monitoring_plan(project_id) == replanned

    # Fewer looks is an edit too, even though the stored plan has the same other inputs.
    fewer, is_new = resolve_monitoring_plan(_binary_design(n_looks=2), 2, plan)
    assert fewer is not None and is_new and len(fewer["boundaries"]) == 2

    repo.delete_project(project_id)
    assert repo.get_monitoring_plan(project_id) is None


def test_monitoring_plan_is_none_when_the_design_cannot_be_sized() -> None:
    # Outside the validated sizing domain (power > .999999): the sizing raises ValueError.
    design = _binary_design(n_looks=3)
    design["metrics"]["power"] = 0.9999995
    assert resolve_monitoring_plan(design, 3, None) == (None, False)
    block = _build_sequential_block(
        project_payload=design, n_looks=3, variants_count=2, total_exposed=10, comparisons=[],
    )
    assert block["status"] == "insufficient_data"
    assert block["planned_sample_size_per_variant"] is None
    assert block["plan_stored"] is False

    # A stored design with a required number unset (arithmetic on None inside the sizing).
    unset = _binary_design(n_looks=3)
    unset["metrics"]["mde_pct"] = None
    assert resolve_monitoring_plan(unset, 3, None) == (None, False)


# Codex audit 2026-11-20 of the stored plan (`.tmp/cc-briefs/audit-delegated-decisions.out`):
# the live sizing dropped the cluster / planned-test / equivalence / exposure inputs, the plan
# key reacted to fields that do not size anything, a second writer overwrote the first plan,
# and the plan was stored by a read.


def _cluster_design(*, n_looks: int = 5) -> dict:
    design = _binary_design(n_looks=n_looks)
    design["metrics"]["mde_pct"] = 10
    design["setup"].update({"randomization_unit": "cluster", "avg_cluster_size": 100, "icc": 0.02})
    return design


def test_monitoring_plan_sizes_a_cluster_design_like_the_report() -> None:
    from app.backend.app.services.calculations_service import (
        calculate_experiment_metrics,
    )
    from app.backend.app.services.live_stats.common import _calc_payload_from_design

    design = _cluster_design()
    plan, _ = resolve_monitoring_plan(design, 5, None)
    assert plan is not None
    report = calculate_experiment_metrics(_calc_payload_from_design(design))
    assert report["design_effect"] == 2.98
    assert report["sequential_adjusted_sample_size"] == 45617
    # 15308 is the individually randomized plan the live read used before.
    assert plan["planned_sample_size_per_variant"] == 45617

    more_correlated = _cluster_design()
    more_correlated["setup"]["icc"] = 0.05
    replanned, is_new = resolve_monitoring_plan(more_correlated, 5, plan)
    assert is_new and replanned is not None
    assert replanned["planned_sample_size_per_variant"] > 45617


def test_monitoring_plan_follows_the_planned_test_and_the_equivalence_margin() -> None:
    design = _continuous_design()
    design["metrics"].update({"planned_test": "tost", "equivalence_margin_pct": 5})
    plan, is_new = resolve_monitoring_plan(design, 1, None)
    assert plan is not None and is_new
    assert plan["inputs"]["planned_test"] == "tost"

    wider = _continuous_design()
    wider["metrics"].update({"planned_test": "tost", "equivalence_margin_pct": 10})
    replanned, is_new = resolve_monitoring_plan(wider, 1, plan)
    assert is_new and replanned is not None
    assert replanned["planned_sample_size_per_variant"] < plan["planned_sample_size_per_variant"]


def test_monitoring_plan_is_kept_when_only_fields_that_size_nothing_are_edited() -> None:
    design = _binary_design(n_looks=4)
    plan, _ = resolve_monitoring_plan(design, 4, None)
    assert plan is not None

    edited = _binary_design(n_looks=4)
    edited["setup"]["expected_daily_traffic"] = 13000
    edited["setup"]["audience_share_in_test"] = 0.4
    edited["constraints"].update(
        {
            "seasonality_present": True,
            "long_test_possible": False,
            "holdout_fraction": 0.1,
            "mutually_exclusive_experiments": 2,
            "analysis_mode": "bayesian",
            "desired_precision": 1.0,
        }
    )
    # The default test spelled out, and cluster parameters on a user-randomized design.
    edited["metrics"]["planned_test"] = "z_test"
    edited["setup"].update({"randomization_unit": "user", "avg_cluster_size": 50, "icc": 0.1})
    assert resolve_monitoring_plan(edited, 4, plan) == (plan, False)

    for field, value in (("alpha", 0.01), ("power", 0.9), ("baseline_value", 0.2)):
        changed = _binary_design(n_looks=4)
        changed["metrics"][field] = value
        assert resolve_monitoring_plan(changed, 4, plan)[1] is True, field
    resplit = _binary_design(n_looks=4)
    resplit["setup"]["traffic_split"] = [70, 30]
    assert resolve_monitoring_plan(resplit, 4, plan)[1] is True


# Codex audit 2026-11-21 of that fix (`.tmp/cc-briefs/audit-9adadd2b.out`): the key still held
# fields that size nothing for the design's metric and test, a plan stored under the earlier
# key was planned again for an unchanged design, and a design edit between the two reads of a
# bind left the plan of the design that was read.


def _design_grid() -> dict[str, tuple[dict, int]]:
    """One design per branch of the sizing dispatch, with its number of looks."""
    fisher = _binary_design()
    fisher["metrics"]["planned_test"] = "fisher_exact"
    mann_whitney = _continuous_design()
    mann_whitney["metrics"]["planned_test"] = "mann_whitney"
    tost = _continuous_design()
    tost["metrics"].update({"planned_test": "tost", "equivalence_margin_pct": 5})
    count = _binary_design()
    count["metrics"].update({"metric_type": "count", "baseline_value": 0.4})
    ratio = _ratio_design(n_looks=3)
    ratio["metrics"]["std_dev"] = 0.6
    three_arms = _binary_design(n_looks=4)
    three_arms["setup"].update({"traffic_split": [34, 33, 33], "variants_count": 3})
    unequal = _binary_design(n_looks=4)
    unequal["setup"]["traffic_split"] = [70, 30]
    fisher_three_arms = copy.deepcopy(fisher)
    fisher_three_arms["setup"].update({"traffic_split": [50, 25, 25], "variants_count": 3})
    return {
        "binary z": (_binary_design(n_looks=4), 4),
        "binary z, three arms": (three_arms, 4),
        "binary z, unequal split": (unequal, 4),
        "binary fisher": (fisher, 1),
        "binary fisher, three arms": (fisher_three_arms, 1),
        "continuous z": (_continuous_design(), 1),
        "mann-whitney": (mann_whitney, 1),
        "tost": (tost, 1),
        "ratio": (ratio, 3),
        "count": (count, 1),
        "cluster": (_cluster_design(), 5),
    }


_OTHER_VALUE = {
    "std_dev": 7.5,
    "exposure_per_user": 3.0,
    "equivalence_margin_pct": 2.0,
    "mde_pct": 9.0,
    "randomization_unit": "user",
    "avg_cluster_size": 40,
    "icc": 0.07,
}
_SETUP_FIELDS = ("randomization_unit", "avg_cluster_size", "icc")


def _edited(design: dict, key: str) -> None:
    """Give ``key`` another valid value in place."""
    if key == "traffic_split":
        split = design["setup"]["traffic_split"]
        design["setup"]["traffic_split"] = [split[0] + 20, split[1] - 20, *split[2:]]
    else:
        design["setup" if key in _SETUP_FIELDS else "metrics"][key] = _OTHER_VALUE[key]


def test_no_field_left_out_of_the_plan_key_sizes_anything() -> None:
    # The dangerous direction of a narrow key: a field it leaves out that the sizing reads
    # would keep a stale plan after an edit. Every such field is edited here, one at a time
    # and all together, on one design per branch of the sizing.
    for name, (design, n_looks) in _design_grid().items():
        plan = compute_monitoring_plan(design, n_looks)
        assert plan is not None and plan["planned_sample_size_per_variant"] > 0, name
        left_out = [key for key in _SIZING_INPUT_KEYS if key not in plan["inputs"]]
        assert set(left_out) <= {*_OTHER_VALUE, "traffic_split"}, (name, left_out)
        together = copy.deepcopy(design)
        for key in left_out:
            edited = copy.deepcopy(design)
            for target in (edited, together):
                _edited(target, key)
            assert edited != design, (name, key)
            again = compute_monitoring_plan(edited, n_looks)
            assert again is not None, (name, key)
            assert {**again, "inputs": None} == {**plan, "inputs": None}, (name, key)
            assert resolve_monitoring_plan(edited, n_looks, plan) == (plan, False), (name, key)
        assert compute_monitoring_plan(together, n_looks) == plan, name


def test_monitoring_plan_key_follows_the_metric_and_the_planned_test() -> None:
    grid = _design_grid()
    assert {name: sorted(set(_SIZING_INPUT_KEYS) - set(compute_monitoring_plan(*item)["inputs"]))
            for name, item in grid.items()} == {
        "binary z": ["avg_cluster_size", "equivalence_margin_pct", "exposure_per_user", "icc",
                     "randomization_unit", "std_dev"],
        "binary z, three arms": ["avg_cluster_size", "equivalence_margin_pct",
                                 "exposure_per_user", "icc", "randomization_unit", "std_dev"],
        "binary z, unequal split": ["avg_cluster_size", "equivalence_margin_pct",
                                    "exposure_per_user", "icc", "randomization_unit", "std_dev"],
        "binary fisher": ["avg_cluster_size", "equivalence_margin_pct", "exposure_per_user", "icc",
                          "randomization_unit", "std_dev", "traffic_split"],
        "binary fisher, three arms": ["avg_cluster_size", "equivalence_margin_pct",
                                      "exposure_per_user", "icc", "randomization_unit", "std_dev",
                                      "traffic_split"],
        "continuous z": ["avg_cluster_size", "equivalence_margin_pct", "exposure_per_user", "icc",
                         "randomization_unit"],
        "mann-whitney": ["avg_cluster_size", "equivalence_margin_pct", "exposure_per_user", "icc",
                         "randomization_unit", "traffic_split"],
        "tost": ["avg_cluster_size", "exposure_per_user", "icc", "mde_pct", "randomization_unit",
                 "traffic_split"],
        "ratio": ["avg_cluster_size", "equivalence_margin_pct", "exposure_per_user", "icc",
                  "randomization_unit"],
        "count": ["avg_cluster_size", "equivalence_margin_pct", "icc", "randomization_unit",
                  "std_dev", "traffic_split"],
        "cluster": ["equivalence_margin_pct", "exposure_per_user", "std_dev"],
    }

    # The allocation sizes the z-tests and nothing else: the other tests size equal arms.
    for name in ("binary z", "binary z, three arms", "continuous z", "ratio", "cluster"):
        design, n_looks = grid[name]
        plan = compute_monitoring_plan(design, n_looks)
        resplit = copy.deepcopy(design)
        _edited(resplit, "traffic_split")
        replanned, is_new = resolve_monitoring_plan(resplit, n_looks, plan)
        assert is_new and replanned is not None and plan is not None, name
        assert {**replanned, "inputs": None} != {**plan, "inputs": None}, name
    # The number of variants is in every key, so a split of another length is another plan.
    design, n_looks = grid["binary fisher"]
    plan = compute_monitoring_plan(design, n_looks)
    assert resolve_monitoring_plan(grid["binary fisher, three arms"][0], n_looks, plan)[1] is True

    # A count metric is sized per unit of exposure; one unit per user is the default.
    design, n_looks = grid["count"]
    plan = compute_monitoring_plan(design, n_looks)
    assert plan is not None and plan["inputs"]["exposure_per_user"] == 1.0
    spelled_out = copy.deepcopy(design)
    spelled_out["metrics"]["exposure_per_user"] = 1
    assert resolve_monitoring_plan(spelled_out, n_looks, plan) == (plan, False)
    longer = copy.deepcopy(design)
    longer["metrics"]["exposure_per_user"] = 2.0
    replanned, is_new = resolve_monitoring_plan(longer, n_looks, plan)
    assert is_new and replanned is not None
    assert replanned["planned_sample_size_per_variant"] < plan["planned_sample_size_per_variant"]

    # The standard deviation sizes a continuous design and nothing in a binary one.
    design, n_looks = grid["continuous z"]
    plan = compute_monitoring_plan(design, n_looks)
    noisier = copy.deepcopy(design)
    noisier["metrics"]["std_dev"] = 24.0
    replanned, is_new = resolve_monitoring_plan(noisier, n_looks, plan)
    assert is_new and replanned is not None and plan is not None
    assert replanned["planned_sample_size_per_variant"] > plan["planned_sample_size_per_variant"]


def test_a_design_that_cannot_be_sized_does_not_match_a_stored_plan() -> None:
    # Third audit 2026-11-21 (`.tmp/cc-briefs/audit-fix2.out`): with the split out of the key
    # of the tests that size equal arms, a stored design whose split the sizing code rejects
    # (the schema refuses one; legacy rows are not checked) matched the plan of the valid one.
    grid = _design_grid()
    for name in ("binary fisher", "binary fisher, three arms", "mann-whitney", "tost", "count"):
        design, n_looks = grid[name]
        plan = compute_monitoring_plan(design, n_looks)
        assert plan is not None and "traffic_split" not in plan["inputs"], name
        split = design["setup"]["traffic_split"]
        for rejected in ([*split[:-1], 0], [*split, 10], split[:-1]):
            broken = copy.deepcopy(design)
            broken["setup"]["traffic_split"] = rejected
            assert compute_monitoring_plan(broken, n_looks) is None, (name, rejected)
            assert resolve_monitoring_plan(broken, n_looks, plan) == (None, False), (name, rejected)
        # The valid design still finds its plan.
        assert resolve_monitoring_plan(design, n_looks, plan) == (plan, False), name


def test_a_plan_stored_under_an_earlier_key_is_kept_for_an_unchanged_design(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    design = _binary_design(n_looks=4)
    plan = compute_monitoring_plan(design, 4)
    cluster = _cluster_design()
    cluster_plan = compute_monitoring_plan(cluster, 5)
    assert plan is not None and cluster_plan is not None
    whole_payload = {
        key: value for key, value in _calc_payload_from_design(design).items() if value is not None
    }
    # Another release would size the design differently, so a plan that is planned again moves.
    _resized_sizing(monkeypatch, 1000)

    # 4c760900 keyed the plan by the whole calculation payload.
    earliest = {**plan, "inputs": whole_payload}
    assert "expected_daily_traffic" in whole_payload
    assert resolve_monitoring_plan(design, 4, earliest) == (earliest, False)
    # 9adadd2b by the sizing fields, before they were narrowed by metric and test.
    wider = {**plan, "inputs": {**plan["inputs"], "std_dev": 3.0, "equivalence_margin_pct": 5}}
    assert resolve_monitoring_plan(design, 4, wider) == (wider, False)
    # An edit of the design is still an edit under either key.
    edited = _binary_design(n_looks=4)
    edited["metrics"]["mde_pct"] = 10
    assert resolve_monitoring_plan(edited, 4, earliest)[1] is True
    assert resolve_monitoring_plan(edited, 4, wider)[1] is True

    # The earliest payload carried no cluster parameters and sized a cluster design as an
    # individually randomized one: that plan is not kept.
    without_cluster = {
        key: value
        for key, value in _calc_payload_from_design(cluster).items()
        if value is not None and key not in _SETUP_FIELDS
    }
    assert resolve_monitoring_plan(cluster, 5, {**cluster_plan, "inputs": without_cluster})[1] is True
    # A stored plan without a readable key is planned again, not trusted.
    assert resolve_monitoring_plan(design, 4, {**plan, "inputs": None})[1] is True


def test_bind_waits_for_an_ongoing_design_edit_and_returns_its_plan(monitoring_database) -> None:
    repo = ProjectRepository(str(monitoring_database))
    payload = _full_payload()
    project_id = repo.create_project(payload)["id"]
    first = bind_monitoring_plan(repo, project_id)
    assert first is not None
    payload["metrics"]["mde_pct"] = 10
    expected = compute_monitoring_plan(payload, payload["constraints"].get("n_looks", 1))
    assert expected is not None and expected != first
    started = Event()

    def bind():
        started.set()
        return bind_monitoring_plan(repo, project_id)

    # A separate writer holds an uncommitted design change. A bind used to read the
    # previous design and return its matching stored plan immediately.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with closing(sqlite3.connect(monitoring_database)) as writer, writer:
            writer.execute("UPDATE projects SET payload_json = ? WHERE id = ?", (json.dumps(payload), project_id))
            pending = pool.submit(bind)
            assert started.wait(timeout=5)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.1)
        assert pending.result(timeout=5) == expected
    assert repo.get_monitoring_plan(project_id) == expected


def test_bind_under_sustained_contention_leaves_no_stale_write(monitoring_database) -> None:
    repo = ProjectRepository(str(monitoring_database), busy_timeout_ms=50)
    payload = _full_payload()
    project_id = repo.create_project(payload)["id"]
    first = bind_monitoring_plan(repo, project_id)
    assert first is not None
    with closing(sqlite3.connect(monitoring_database)) as writer, writer:
        for mde in (10, 20, 40):
            payload["metrics"]["mde_pct"] = mde
            writer.execute("UPDATE projects SET payload_json = ? WHERE id = ?", (json.dumps(payload), project_id))
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                bind_monitoring_plan(repo, project_id)
            assert repo.get_monitoring_plan(project_id) == first
    # The independent writer represents a legacy edit that left a stale plan.
    recovered = bind_monitoring_plan(repo, project_id, only_if_bound=True)
    assert recovered is not None and recovered["inputs"]["mde_pct"] == 40
    assert repo.get_monitoring_plan(project_id) == recovered


def test_the_first_stored_monitoring_plan_wins() -> None:
    repo = _repo()
    project_id = _project(repo)
    design = _binary_design(n_looks=4)
    first, _ = resolve_monitoring_plan(design, 4, None)
    assert first is not None
    # Two writers found no plan; the second one runs other sizing code for the same design.
    second = {**first, "planned_sample_size_per_variant": first["planned_sample_size_per_variant"] + 1000}

    assert repo.save_monitoring_plan(project_id, first) == first
    assert repo.save_monitoring_plan(project_id, second) == first
    assert repo.get_monitoring_plan(project_id) == first

    # A replacement goes through only against the plan the writer actually read.
    third = {**first, "planned_sample_size_per_variant": 1}
    assert repo.save_monitoring_plan(project_id, third, replaces=second) == first
    assert repo.save_monitoring_plan(project_id, third, replaces=first) == third
    assert repo.get_monitoring_plan(project_id) == third


def _sequential(client: TestClient, project_id: str) -> dict:
    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    return response.json()["sequential"]


def _post_exposures(client: TestClient, project_id: str, count: int = 40) -> int:
    exposures = [{"user_id": f"u{i}", "variation_index": i % 2} for i in range(count)]
    return client.post(
        f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}
    ).status_code


@pytest.fixture
def monitoring_database(tmp_path, monkeypatch):
    path = tmp_path / "monitoring.sqlite3"
    monkeypatch.setenv("AB_DB_PATH", str(path))
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    try:
        yield path
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("operation", ["exposures", "edit"])
def test_failed_plan_write_rolls_back_the_request(monitoring_database, operation) -> None:
    client = TestClient(create_app(), raise_server_exceptions=False)
    project_id = _create_binary_project(client)
    url = f"/api/v1/projects/{project_id}"
    if operation == "edit":
        assert _post_exposures(client, project_id) == 200
    before = client.get(url).json()
    plan = _sequential(client, project_id)
    verb = "UPDATE" if operation == "edit" else "INSERT"
    with closing(sqlite3.connect(monitoring_database)) as connection, connection:
        connection.execute(f"""CREATE TRIGGER fail_plan BEFORE {verb} ON monitoring_plans
            BEGIN SELECT RAISE(ABORT, 'injected plan storage failure'); END""")
    if operation == "edit":
        edited = copy.deepcopy(before["payload"])
        edited["metrics"]["mde_pct"] = 10
        assert client.put(url, json=edited).status_code == 500
        assert client.get(url).json() == before  # including revision_count
    else:
        assert _post_exposures(client, project_id) == 500
    assert _sequential(client, project_id) == plan  # includes total_exposed and plan_stored


def test_exposure_ingestion_binds_the_plan_and_reads_store_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    before = _sequential(client, project_id)
    original = int(before["planned_sample_size_per_variant"])
    assert before["plan_stored"] is False
    # Reads bind nothing: another release still moves the plan, and it is still unstored.
    with monkeypatch.context() as release:
        _resized_sizing(release, 1000)
        moved = _sequential(client, project_id)
        assert int(moved["planned_sample_size_per_variant"]) == original + 1000
        assert moved["plan_stored"] is False
    assert _sequential(client, project_id)["plan_stored"] is False

    assert _post_exposures(client, project_id) == 200
    bound = _sequential(client, project_id)
    assert bound["plan_stored"] is True
    assert int(bound["planned_sample_size_per_variant"]) == original
    # From here on a sizing change does not move the running experiment.
    _resized_sizing(monkeypatch, 1000)
    kept = _sequential(client, project_id)
    assert int(kept["planned_sample_size_per_variant"]) == original
    assert kept["plan_stored"] is True
    assert _post_exposures(client, project_id) == 200
    assert int(_sequential(client, project_id)["planned_sample_size_per_variant"]) == original
    decision = client.get(f"/api/v1/experiments/{project_id}/decision")
    assert decision.status_code == 200, decision.text


def test_a_read_never_calls_the_plan_store(monkeypatch: pytest.MonkeyPatch, monitoring_database) -> None:
    from app.backend.app.repository import SQLiteBackend

    client = TestClient(create_app(), raise_server_exceptions=False)
    project_id = _create_binary_project(client)
    real_save = SQLiteBackend._write_monitoring_plan
    writes: list[str] = []
    out_of_order = {"on": True}

    def save(self: object, *args: object, **kwargs: object) -> bool:
        writes.append("save")
        if out_of_order["on"]:
            raise RuntimeError("storage is read-only")
        return real_save(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.backend.app.repository.SQLiteBackend._write_monitoring_plan", save)

    def read_everything(plan_stored: bool) -> None:
        assert _sequential(client, project_id)["plan_stored"] is plan_stored
        assert client.get(f"/api/v1/experiments/{project_id}/decision").status_code == 200

    # No exposures and no plan.
    read_everything(False)
    assert writes == []
    # Historical exposures without a plan: even a read that finds a missing plan must not store it.
    with closing(sqlite3.connect(monitoring_database)) as legacy, legacy:
        legacy.execute(
            "INSERT INTO exposures (id, experiment_id, user_id, variation_index, created_at, occurred_at) "
            "VALUES (?, ?, ?, 0, ?, ?)",
            (str(uuid.uuid4()), project_id, "legacy", "2025-01-01", "2025-01-01"),
        )
    assert _post_exposures(client, project_id) == 500
    assert writes == ["save"]
    read_everything(False)
    assert writes == ["save"]
    # Exposures and a plan.
    out_of_order["on"] = False
    assert _post_exposures(client, project_id) == 200
    assert writes == ["save", "save"]
    read_everything(True)
    assert writes == ["save", "save"]


def test_exposure_ingestion_reports_a_plan_that_cannot_be_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(), raise_server_exceptions=False)
    project_id = _create_binary_project(client)

    def broken(self: object, *args: object, **kwargs: object) -> bool:
        raise RuntimeError("storage is read-only")

    with monkeypatch.context() as outage:
        outage.setattr("app.backend.app.repository.SQLiteBackend._write_monitoring_plan", broken)
        # Not a silent success: the caller learns the plan is not bound.
        assert _post_exposures(client, project_id) == 500
        assert _sequential(client, project_id)["plan_stored"] is False

    # The failed transaction rolled back all 40 exposures. A retry records them once.
    retry = client.post(
        f"/api/v1/experiments/{project_id}/exposures",
        json={"exposures": [{"user_id": f"u{i}", "variation_index": i % 2} for i in range(40)]},
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["recorded"] == 40
    assert _post_exposures(client, project_id) == 200
    assert _sequential(client, project_id)["total_exposed"] == 40
    assert _sequential(client, project_id)["plan_stored"] is True


def test_a_design_edit_replans_a_running_experiment_and_nothing_else_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app())
    project_id = _create_binary_project(client)
    url = f"/api/v1/projects/{project_id}"

    def edit(section: str, field: str, value: object) -> None:
        payload = client.get(url).json()["payload"]
        payload[section][field] = value
        response = client.put(url, json=payload)
        assert response.status_code == 200, response.text

    # An edit before the experiment runs binds nothing.
    edit("setup", "expected_daily_traffic", 13000)
    assert _sequential(client, project_id)["plan_stored"] is False

    assert _post_exposures(client, project_id) == 200
    original = int(_sequential(client, project_id)["planned_sample_size_per_variant"])

    _resized_sizing(monkeypatch, 1000)
    # Traffic sizes nothing: the bound plan survives the edit and the newer sizing code.
    edit("setup", "expected_daily_traffic", 14000)
    kept = _sequential(client, project_id)
    assert kept["plan_stored"] is True
    assert int(kept["planned_sample_size_per_variant"]) == original

    # A new MDE is a new plan, computed by the code that is running now and stored at once.
    edit("metrics", "mde_pct", 10)
    replanned = _sequential(client, project_id)
    assert replanned["plan_stored"] is True
    assert int(replanned["planned_sample_size_per_variant"]) not in (original, original + 1000)
    assert int(replanned["planned_sample_size_per_variant"]) < original


# --- decision readout route -----------------------------------------------------------


def test_decision_route_returns_404_for_unknown_experiment() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/experiments/missing/decision")
    assert response.status_code == 404


@pytest.mark.parametrize("looks,mde,reason,verdict", [
    (1, 78.6, "bayesian_probability_below_threshold", "keep_running"),
    (2, 79.6, "bayesian_probability_below_threshold", "no_ship"),
    (5, 81.1, "sequential_not_crossed", "no_ship"),
])
def test_decision_route_explains_unconfirmed_positive_effect(
    looks, mde, reason, verdict, tmp_path, monkeypatch, request
) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "decision.sqlite3"))
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    design = _full_payload()
    design["metrics"].update(alpha=0.1, baseline_value=0.2, mde_pct=mde, guardrail_metrics=[])
    design["constraints"]["n_looks"] = looks
    with TestClient(create_app()) as client:
        project = client.post("/api/v1/projects", json=design)
        assert project.status_code == 200, project.text
        project_id = project.json()["id"]
        root = f"/api/v1/experiments/{project_id}"
        assert _post_exposures(client, project_id, count=200) == 200
        conversions = [
            {"user_id": f"u{2 * i + arm}", "metric": design["metrics"]["primary_metric_name"]}
            for arm, count in enumerate((2, 7)) for i in range(count)
        ]
        assert client.post(f"{root}/conversions", json={"conversions": conversions}).status_code == 200
        live = client.get(f"{root}/live-stats")
        decision = client.get(f"{root}/decision")
    assert live.status_code == decision.status_code == 200
    stats, readout = live.json(), decision.json()
    assert stats["sequential"]["planned_sample_size_per_variant"] == 100
    comparison = stats["comparisons"][0]
    assert comparison["analysis"]["is_significant"] and comparison["analysis"]["ci_lower"] > 0
    assert comparison["sequential_significant"] is {1: None, 2: True, 5: False}[looks]
    probability = comparison["probability_treatment_beats_control"]
    assert 0.9496 < probability < DECISION_SHIP_PROBABILITY
    assert readout["verdict"] == verdict and readout["evidence"]["winning_arms"] == []
    expected_codes = [reason] if looks == 1 else [reason, "info_fraction_complete_no_winner"]
    assert [entry["code"] for entry in readout["reasons"]] == expected_codes
    if reason == "bayesian_probability_below_threshold":
        assert readout["reasons"][0]["params"] == {
            "arm": 1, "probability": probability, "probability_threshold": DECISION_SHIP_PROBABILITY,
        }


def test_decision_route_ships_on_a_clear_win() -> None:
    client = TestClient(create_app())
    # mde 100% plans ~199/arm, so the 200/arm ingest below is the planned fixed-horizon read.
    # The treatment lift is intentionally well above MWE so practical_v1 can clear CI lower >= MWE.
    project_id = _create_binary_project(client, mde_pct=100)

    exposures = [{"user_id": f"c{i}", "variation_index": 0} for i in range(200)]
    exposures += [{"user_id": f"t{i}", "variation_index": 1} for i in range(200)]
    assert (
        client.post(f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}).status_code
        == 200
    )
    conversions = [{"user_id": f"c{i}", "metric": "purchase"} for i in range(20)]  # control 10%
    conversions += [{"user_id": f"t{i}", "metric": "purchase"} for i in range(60)]  # treatment 30%
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": conversions}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/decision")
    assert response.status_code == 200, response.text
    decision = response.json()
    assert decision["experiment_id"] == project_id
    assert decision["verdict"] == "ship"
    assert decision["confidence"] in {"high", "medium"}
    assert any(reason["code"] == "significant_win" for reason in decision["reasons"])
    assert decision["blockers"] == []


# --- CUPED on live data (E5) ----------------------------------------------------------


def test_cuped_constant_covariate_gives_zero_theta_and_matches_unadjusted() -> None:
    # A constant covariate has var(X) = 0 -> theta = 0 -> CUPED collapses to the unadjusted
    # estimate: adjusted means equal raw means and the variance reduction is exactly zero.
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=2600.0),
            _arm(1, 4, 4, value_sum=180.0, value_sq_sum=8200.0),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [[5, 5, 5, 5]], [20, 30, 20, 30]),
            _multi_cuped_arm(1, [[5, 5, 5, 5]], [40, 50, 40, 50]),
        ),
    )
    cuped = result["cuped"]
    assert cuped["status"] == "available"
    assert cuped["theta"] == 0.0
    assert cuped["num_covariates"] == 1
    assert cuped["variance_reduction_pct"] == 0.0
    comparison = cuped["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["control"]["adjusted_mean"] == comparison["control"]["unadjusted_mean"] == 25.0
    assert comparison["treatment"]["adjusted_mean"] == comparison["treatment"]["unadjusted_mean"] == 45.0
    assert comparison["analysis"]["observed_effect"] == 20.0


def test_cuped_correlated_covariate_reduces_variance_and_preserves_effect() -> None:
    # X and Y are positively correlated, with equal X means across arms -> the treatment effect
    # is preserved while the residual variance (and thus the t-test denominator) shrinks.
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=2950.0),
            _arm(1, 4, 4, value_sum=130.0, value_sq_sum=4550.0),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [[1, 2, 3, 4]], [10, 25, 25, 40]),
            _multi_cuped_arm(1, [[1, 2, 3, 4]], [20, 30, 35, 45]),
        ),
    )
    cuped = result["cuped"]
    assert cuped["status"] == "available"
    assert cuped["theta"] == pytest.approx(8.5, abs=math.ulp(8.5))  # (85/7)/(10/7)
    assert cuped["covariates"] == [{"name": "__default__", "theta": cuped["theta"]}]
    assert cuped["variance_reduction_pct"] > 50.0  # strong correlation -> large reduction
    assert cuped["covariate_users_total"] == 8
    comparison = cuped["comparisons"][0]
    assert comparison["status"] == "ok"
    # X means are equal across arms, so the adjusted effect equals the raw mean difference (7.5).
    assert comparison["analysis"]["observed_effect"] == 7.5
    assert comparison["control"]["adjusted_std"] is not None
    assert comparison["treatment"]["adjusted_std"] is not None


def test_cuped_theta_uses_within_arm_centering_ignores_between_arm_mean_gap() -> None:
    # Between-arm mean gaps in X and Y must not leak into common theta: both arms have
    # within-arm slope 1.0 (Y = X + 10 control, Y = X + 20 treatment), so theta stays 1.0
    # and the adjusted treatment-control effect is the true intercept gap 10.0.
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=50.0, value_sq_sum=630.0),
            _arm(1, 4, 4, value_sum=106.0, value_sq_sum=2814.0),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [[1, 2, 3, 4]], [11, 12, 13, 14]),
            _multi_cuped_arm(1, [[5, 6, 7, 8]], [25, 26, 27, 28]),
        ),
    )
    cuped = result["cuped"]
    assert cuped["status"] == "available"
    assert cuped["theta"] == pytest.approx(1.0, abs=math.ulp(1.0))
    comparison = cuped["comparisons"][0]
    assert (
        comparison["treatment"]["adjusted_mean"] - comparison["control"]["adjusted_mean"]
        == 10.0
    )


def test_cuped_insufficient_when_arm_has_under_two_covariate_users() -> None:
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=2950.0),
            _arm(1, 4, 4, value_sum=130.0, value_sq_sum=4550.0),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [[1, 2, 3, 4]], [10, 25, 25, 40]),
            _multi_cuped_arm(1, [[1]], [20]),  # only one covariate user in the treatment arm
        ),
    )
    assert result["cuped"]["status"] == "available"
    assert result["cuped"]["comparisons"][0]["status"] == "insufficient_data"


def test_cuped_aggregates_restrict_to_covariate_users_and_exclude_holdout() -> None:
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 0},  # no covariate -> excluded from CUPED
            {"user_id": "u4", "variation_index": 1},
            {"user_id": "u5", "variation_index": 1},
            {"user_id": "uH", "variation_index": -1},  # holdout -> excluded
        ],
    )
    repo.record_pre_period_values(
        exp,
        [
            {"user_id": "u1", "value": 10.0},
            {"user_id": "u2", "value": 20.0},
            {"user_id": "u4", "value": 40.0},
            {"user_id": "u5", "value": 50.0},
            {"user_id": "uH", "value": 99.0},  # holdout covariate present but arm excluded
            {"user_id": "u9", "value": 7.0},  # never exposed -> excluded
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "aov", "value": 1.0},
            {"user_id": "u1", "metric": "aov", "value": 1.0},  # u1 Y sums to 2.0
            {"user_id": "u2", "metric": "aov", "value": 3.0},
            {"user_id": "u4", "metric": "aov", "value": 5.0},
            # u5 has no conversion -> Y = 0
        ],
    )

    aggregates = repo.get_cuped_aggregates(exp, "aov")
    assert aggregates is not None
    # Legacy single-covariate ingestion lands under the reserved "__default__" name.
    assert aggregates["covariate_names"] == ["__default__"]
    assert aggregates["too_many_covariates"] is False
    by_index = {arm["variation_index"]: arm for arm in aggregates["variations"]}

    assert by_index[0]["n"] == 2  # u1, u2 (u3 has no covariate)
    assert by_index[0]["sum_x"] == [30.0]
    assert by_index[0]["sum_xx"] == [[500.0]]  # 10^2 + 20^2 (raw second moment = diagonal)
    assert by_index[0]["sum_y"] == 5.0  # u1: 2.0 + u2: 3.0
    assert by_index[0]["sum_y2"] == 13.0  # 2^2 + 3^2
    assert by_index[0]["sum_xy"] == [80.0]  # 10*2 + 20*3

    assert by_index[1]["n"] == 2  # u4, u5
    assert by_index[1]["sum_y"] == 5.0  # u4: 5.0 + u5: 0
    assert by_index[1]["sum_xy"] == [200.0]  # 40*5 + 50*0
    assert -1 not in by_index  # holdout never appears


def test_cuped_large_mean_preserves_within_arm_sscp_via_stable_centered() -> None:
    """E2E regression for catastrophic cancellation at ~1e9.

    Five values mean+[-2,-1,0,1,2] have true centered Sxx=10; Y offsets [-2,0,1,-1,2]
    give Syy=10 and Sxy=7. Raw ``sum(v^2)-n*mean^2`` collapses to ~0 in float64 at 1e9,
    so the pre-fix live CUPED path yielded theta=0 / insufficient_data. Repository two-pass
    ``centered_*`` plus service prefer-stable path must recover theta=0.7 and ok.
    """
    mean = 1e9
    x_offsets = [-2.0, -1.0, 0.0, 1.0, 2.0]
    y_offsets = [-2.0, 0.0, 1.0, -1.0, 2.0]
    repo = _repo()
    exp = _project(repo)
    exposures: list[dict] = []
    pre_period: list[dict] = []
    conversions: list[dict] = []
    for arm in (0, 1):
        for i, (dx, dy) in enumerate(zip(x_offsets, y_offsets, strict=True)):
            uid = f"a{arm}_u{i}"
            exposures.append({"user_id": uid, "variation_index": arm})
            pre_period.append({"user_id": uid, "value": mean + dx})
            conversions.append({"user_id": uid, "metric": "aov", "value": mean + dy})
    repo.record_exposures(exp, exposures)
    repo.record_pre_period_values(exp, pre_period)
    repo.record_conversions(exp, conversions)

    cuped_aggs = repo.get_cuped_aggregates(exp, "aov")
    assert cuped_aggs is not None
    assert cuped_aggs["covariate_names"] == ["__default__"]
    assert len(cuped_aggs["variations"]) == 2
    for arm in cuped_aggs["variations"]:
        assert arm["n"] == 5
        # Raw keys still present (public aggregate shape preserved).
        assert "sum_y2" in arm and "sum_xx" in arm and "sum_xy" in arm
        # Stable within-arm SSCP (true values: Sxx=10, Syy=10, Sxy=7).
        assert arm["centered_syy"] == pytest.approx(10.0, abs=1e-6)
        assert arm["centered_sxy"][0] == pytest.approx(7.0, abs=1e-6)
        assert arm["centered_sxx"][0][0] == pytest.approx(10.0, abs=1e-6)
        # Document the failure mode the patch fixes: raw reconstruction loses the signal.
        n = arm["n"]
        mean_x = arm["sum_x"][0] / n
        mean_y = arm["sum_y"] / n
        raw_sxx = arm["sum_xx"][0][0] - n * mean_x * mean_x
        raw_syy = arm["sum_y2"] - n * mean_y * mean_y
        raw_sxy = arm["sum_xy"][0] - n * mean_x * mean_y
        assert abs(raw_sxx) < 1.0
        assert abs(raw_syy) < 1.0
        assert abs(raw_sxy) < 1.0

    analysis = repo.get_experiment_analysis_aggregates(exp, "aov")
    assert analysis is not None
    result = build_live_stats(exp, _continuous_design(), analysis, cuped_aggs)
    cuped = result["cuped"]
    assert cuped["status"] == "available"
    # theta = Sxy/Sxx = 7/10 (identical within-arm pattern on both arms).
    assert cuped["theta"] == pytest.approx(0.7, abs=1e-4)
    assert cuped["variance_reduction_pct"] is not None
    assert cuped["variance_reduction_pct"] > 0.0
    comparison = cuped["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["analysis"] is not None


def test_cuped_aggregates_none_for_unknown_experiment() -> None:
    repo = _repo()
    assert repo.get_cuped_aggregates("missing", "aov") is None


def test_record_pre_period_values_dedups_per_user() -> None:
    repo = _repo()
    exp = _project(repo)
    first = repo.record_pre_period_values(
        exp, [{"user_id": "u1", "value": 5.0}, {"user_id": "u2", "value": 6.0}]
    )
    assert first == {"received": 2, "recorded": 2, "deduplicated": 0}
    # First-write-wins: a later value for u1 is dropped.
    second = repo.record_pre_period_values(exp, [{"user_id": "u1", "value": 99.0}])
    assert second == {"received": 1, "recorded": 0, "deduplicated": 1}


def test_record_pre_period_values_dedups_per_named_covariate() -> None:
    # First-write-wins is per (user, covariate): two different covariates for the same user are
    # both recorded; a repeat of the same (user, covariate) is dropped (F3a).
    repo = _repo()
    exp = _project(repo)
    first = repo.record_pre_period_values(
        exp,
        [
            {"user_id": "u1", "covariate_name": "spend", "value": 5.0},
            {"user_id": "u1", "covariate_name": "visits", "value": 2.0},
        ],
    )
    assert first == {"received": 2, "recorded": 2, "deduplicated": 0}
    repeat = repo.record_pre_period_values(
        exp, [{"user_id": "u1", "covariate_name": "spend", "value": 99.0}]
    )
    assert repeat == {"received": 1, "recorded": 0, "deduplicated": 1}


def test_cuped_aggregates_multi_covariate_requires_complete_vector() -> None:
    # Multi-covariate CUPED only adjusts users that carry every covariate (F3a). A user missing one
    # covariate is dropped, mirroring E5's "must have the covariate" rule for the vector case.
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "a", "variation_index": 0},
            {"user_id": "b", "variation_index": 0},
            {"user_id": "c", "variation_index": 0},  # only one covariate -> incomplete -> excluded
        ],
    )
    repo.record_pre_period_values(
        exp,
        [
            {"user_id": "a", "covariate_name": "spend", "value": 2.0},
            {"user_id": "a", "covariate_name": "visits", "value": 1.0},
            {"user_id": "b", "covariate_name": "spend", "value": 4.0},
            {"user_id": "b", "covariate_name": "visits", "value": 3.0},
            {"user_id": "c", "covariate_name": "spend", "value": 9.0},  # no "visits" -> incomplete
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "a", "metric": "rev", "value": 10.0},
            {"user_id": "b", "metric": "rev", "value": 20.0},
        ],
    )

    aggregates = repo.get_cuped_aggregates(exp, "rev")
    assert aggregates is not None
    assert aggregates["covariate_names"] == ["spend", "visits"]  # discovered, sorted
    arm0 = {arm["variation_index"]: arm for arm in aggregates["variations"]}[0]
    assert arm0["n"] == 2  # a, b (c dropped — incomplete vector)
    assert arm0["sum_x"] == [6.0, 4.0]  # spend 2+4, visits 1+3
    assert arm0["sum_y"] == 30.0 and arm0["sum_y2"] == 500.0
    # symmetric raw cross-moment matrix: spend^2=4+16=20, spend*visits=2+12=14, visits^2=1+9=10
    assert arm0["sum_xx"] == [[20.0, 14.0], [14.0, 10.0]]
    assert arm0["sum_xy"] == [100.0, 70.0]  # spend*y 20+80, visits*y 10+60


def test_cuped_multi_covariate_live_returns_theta_vector() -> None:
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=80.0, value_sq_sum=1808.0),
            _arm(1, 4, 4, value_sum=112.0, value_sq_sum=3344.0),
        ),
        _multi_cuped_aggregates(
            ["spend", "visits"],
            _multi_cuped_arm(0, [[1, 2, 3, 4], [2, 1, 4, 3]], [10, 12, 30, 28]),
            _multi_cuped_arm(1, [[1, 2, 3, 4], [2, 1, 4, 3]], [18, 20, 38, 36]),
        ),
    )
    cuped = result["cuped"]
    assert cuped["status"] == "available"
    assert cuped["num_covariates"] == 2
    assert cuped["theta"] is None  # scalar convenience only for the single-covariate case
    assert [c["name"] for c in cuped["covariates"]] == ["spend", "visits"]
    assert cuped["variance_reduction_pct"] is not None
    assert cuped["comparisons"][0]["status"] == "ok"


def test_cuped_too_many_covariates_flagged() -> None:
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(exp, [{"user_id": "u1", "variation_index": 0}])
    over_cap = MAX_CUPED_COVARIATES + 1
    repo.record_pre_period_values(
        exp,
        [{"user_id": "u1", "covariate_name": f"c{i:02d}", "value": float(i)} for i in range(over_cap)],
    )
    aggregates = repo.get_cuped_aggregates(exp, "rev")
    assert aggregates is not None
    assert aggregates["too_many_covariates"] is True
    assert aggregates["variations"] == []  # heavy rollup skipped
    block = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 4, 4, value_sum=100.0, value_sq_sum=2600.0),
            _arm(1, 4, 4, value_sum=180.0, value_sq_sum=8200.0),
        ),
        aggregates,
    )["cuped"]
    assert block["status"] == "too_many_covariates"
    assert block["num_covariates"] == over_cap


def _cuped_ancova_k1_expected(
    xs_c: list[float],
    ys_c: list[float],
    xs_t: list[float],
    ys_t: list[float],
    *,
    alpha: float = 0.05,
) -> tuple[dict, dict]:
    """Common-slope ANCOVA (A=2, k=1) from the fixture's within-arm sums."""
    sxx = sxy = syy = 0.0
    for xs, ys in ((xs_c, ys_c), (xs_t, ys_t)):
        n = len(ys)
        mx = sum(xs) / n
        my = sum(ys) / n
        sxx += sum((x - mx) ** 2 for x in xs)
        sxy += sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
        syy += sum((y - my) ** 2 for y in ys)
    nc, nt = len(ys_c), len(ys_t)
    n_total = nc + nt
    theta = sxy / sxx
    df = float(n_total - 2 - 1)  # N - A - k
    sse = syy - theta * sxy
    sigma2 = sse / df
    xbar_c = sum(xs_c) / nc
    xbar_t = sum(xs_t) / nt
    ybar_c = sum(ys_c) / nc
    ybar_t = sum(ys_t) / nt
    d = xbar_t - xbar_c
    tau = (ybar_t - ybar_c) - theta * d
    se2 = sigma2 * (1.0 / nc + 1.0 / nt + d * d / sxx)
    se = math.sqrt(se2)
    t_stat = tau / se
    p_raw = min(1.0, max(0.0, 2.0 * (1.0 - t_cdf(abs(t_stat), df))))
    t_crit = t_ppf(1.0 - alpha / 2.0, df)
    ci_lower = tau - t_crit * se
    ci_upper = tau + t_crit * se
    xbar_g = (nc * xbar_c + nt * xbar_t) / n_total
    adj_c = ybar_c - theta * (xbar_c - xbar_g)
    adj_t = ybar_t - theta * (xbar_t - xbar_g)
    power = min(
        1.0,
        max(
            0.0,
            (1.0 - t_cdf(t_crit - abs(t_stat), df))
            + t_cdf(-t_crit - abs(t_stat), df),
        ),
    )

    def _adj_std(xs: list[float], ys: list[float]) -> float:
        n = len(ys)
        mx = sum(xs) / n
        my = sum(ys) / n
        var_y = sum((y - my) ** 2 for y in ys) / (n - 1)
        var_x = sum((x - mx) ** 2 for x in xs) / (n - 1)
        cov_xy = (
            sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / (n - 1)
        )
        adj_var = var_y - 2.0 * theta * cov_xy + theta * theta * var_x
        return math.sqrt(adj_var) if adj_var > 0.0 else 0.0

    analysis = {
        "metric_type": "continuous",
        "observed_effect": pytest.approx(tau, rel=1e-9, abs=1e-12),
        "observed_effect_relative": pytest.approx(tau / adj_c * 100.0, rel=1e-12) if adj_c else None,
        "ci_lower": pytest.approx(ci_lower, rel=1e-9, abs=1e-12),
        "ci_upper": pytest.approx(ci_upper, rel=1e-9, abs=1e-12),
        "ci_level": 1.0 - alpha,
        "p_value": pytest.approx(p_raw, rel=1e-9, abs=1e-15),
        "test_statistic": pytest.approx(t_stat, rel=1e-10),
        "is_significant": p_raw < alpha,
        "power_achieved": pytest.approx(power, rel=1e-12),
    }
    meta = {
        "theta": theta,
        "sxx": sxx,
        "sse": sse,
        "d": d,
        "tau": tau,
        "df": df,
        "adj_c": adj_c,
        "adj_t": adj_t,
        "std_c": _adj_std(xs_c, ys_c),
        "std_t": _adj_std(xs_t, ys_t),
        "nc": nc,
        "nt": nt,
    }
    return analysis, meta


def _welch_rounded_analysis(
    adj_c: float,
    std_c: float,
    nc: int,
    adj_t: float,
    std_t: float,
    nt: int,
    *,
    alpha: float = 0.05,
) -> dict:
    """Naive Welch on display-rounded (6 d.p.) adjusted moments — the pre-fix regression path."""
    mc, sc = round(adj_c, 6), round(std_c, 6)
    mt, st = round(adj_t, 6), round(std_t, 6)
    se = math.sqrt(max(sc * sc / nc + st * st / nt, 0.0))
    effect = mt - mc
    if se == 0.0:
        return {"test_statistic": 0.0, "p_value": 1.0, "observed_effect": 0.0}
    t_stat = effect / se
    c_term = (sc * sc / nc) ** 2 / (nc - 1) if nc > 1 else 0.0
    t_term = (st * st / nt) ** 2 / (nt - 1) if nt > 1 else 0.0
    denom = c_term + t_term
    df = math.inf if denom == 0.0 else ((sc * sc / nc + st * st / nt) ** 2) / denom
    p_raw = min(1.0, max(0.0, 2.0 * (1.0 - t_cdf(abs(t_stat), df))))
    return {
        "observed_effect": round(effect, 4),
        "test_statistic": round(t_stat, 4),
        "p_value": round(p_raw, 6),
    }


def _cuped_live_from_xy(
    xs_c: list[float], ys_c: list[float], xs_t: list[float], ys_t: list[float]
) -> dict:
    nc, nt = len(ys_c), len(ys_t)
    return build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(
                0,
                nc,
                nc,
                value_sum=float(sum(ys_c)),
                value_sq_sum=float(sum(y * y for y in ys_c)),
            ),
            _arm(
                1,
                nt,
                nt,
                value_sum=float(sum(ys_t)),
                value_sq_sum=float(sum(y * y for y in ys_t)),
            ),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [xs_c], ys_c),
            _multi_cuped_arm(1, [xs_t], ys_t),
        ),
    )


def test_cuped_ancova_inference_accounts_for_fitted_theta_and_imbalance() -> None:
    # Two arms, k=1, n=5/arm; unequal X means and nonzero residual SSE so the common-slope
    # ANCOVA SE carries both fitted-theta uncertainty (df=N-A-k) and the imbalance term d²/Sxx.
    xs_c = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys_c = [10.0, 12.0, 13.0, 15.0, 16.0]
    xs_t = [4.0, 5.0, 6.0, 7.0, 8.0]
    ys_t = [18.0, 20.0, 21.0, 23.0, 24.0]
    expected, meta = _cuped_ancova_k1_expected(xs_c, ys_c, xs_t, ys_t)
    assert meta["sse"] > 0.0 and meta["d"] != 0.0 and meta["sxx"] > 0.0

    # Fixture must differ from naive Welch on (full-precision) adjusted arm moments.
    welch_se = math.sqrt(meta["std_c"] ** 2 / meta["nc"] + meta["std_t"] ** 2 / meta["nt"])
    welch_t = meta["tau"] / welch_se
    assert welch_t != expected["test_statistic"]

    result = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t)
    comparison = result["cuped"]["comparisons"][0]
    assert comparison["status"] == "ok"
    analysis = comparison["analysis"]
    assert analysis is not None
    for key, value in expected.items():
        assert analysis[key] == value

    # Per-comparison VR uses actual ANCOVA se2 (incl. imbalance), not adj_var_c/n_c + adj_var_t/n_t.
    nc, nt = meta["nc"], meta["nt"]
    mean_yc = sum(ys_c) / nc
    mean_yt = sum(ys_t) / nt
    var_y_c = sum((y - mean_yc) ** 2 for y in ys_c) / (nc - 1)
    var_y_t = sum((y - mean_yt) ** 2 for y in ys_t) / (nt - 1)
    raw_est = var_y_c / nc + var_y_t / nt
    se2 = (meta["sse"] / meta["df"]) * (
        1.0 / nc + 1.0 / nt + meta["d"] * meta["d"] / meta["sxx"]
    )
    expected_vr = round(100.0 * (1.0 - se2 / raw_est), 4)
    naive_adj_est = meta["std_c"] ** 2 / nc + meta["std_t"] ** 2 / nt
    naive_vr = round(100.0 * (1.0 - naive_adj_est / raw_est), 4)
    assert meta["d"] != 0.0
    assert expected_vr != naive_vr  # imbalance makes the two formulas disagree
    assert comparison["variance_reduction_pct"] == expected_vr


def test_cuped_ancova_rank_deficient_covariates_use_effective_rank() -> None:
    # Same two-arm fixture as the k=1 ANCOVA lock (n=5/arm, X mean imbalance, residual SSE>0).
    # Collinear second covariate (two_x = 2*X) must keep identifiable rank 1 for theta, df, and
    # imbalance — not Welch fallback and not charging k=2.
    xs_c = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys_c = [10.0, 12.0, 13.0, 15.0, 16.0]
    xs_t = [4.0, 5.0, 6.0, 7.0, 8.0]
    ys_t = [18.0, 20.0, 21.0, 23.0, 24.0]

    one = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t)
    one_cmp = one["cuped"]["comparisons"][0]
    assert one_cmp["status"] == "ok" and one_cmp["analysis"] is not None

    two_x_c = [2.0 * x for x in xs_c]
    two_x_t = [2.0 * x for x in xs_t]
    nc, nt = len(ys_c), len(ys_t)
    two = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(
                0,
                nc,
                nc,
                value_sum=float(sum(ys_c)),
                value_sq_sum=float(sum(y * y for y in ys_c)),
            ),
            _arm(
                1,
                nt,
                nt,
                value_sum=float(sum(ys_t)),
                value_sq_sum=float(sum(y * y for y in ys_t)),
            ),
        ),
        _multi_cuped_aggregates(
            ["x", "two_x"],
            _multi_cuped_arm(0, [xs_c, two_x_c], ys_c),
            _multi_cuped_arm(1, [xs_t, two_x_t], ys_t),
        ),
    )
    cuped = two["cuped"]
    assert cuped["status"] == "available"
    assert any(math.isfinite(c["theta"]) and c["theta"] != 0.0 for c in cuped["covariates"])

    two_cmp = cuped["comparisons"][0]
    assert two_cmp["status"] == "ok"
    assert two_cmp["control"]["adjusted_mean"] == one_cmp["control"]["adjusted_mean"]
    assert two_cmp["treatment"]["adjusted_mean"] == one_cmp["treatment"]["adjusted_mean"]
    assert two_cmp["analysis"] == one_cmp["analysis"]


def test_cuped_small_outcome_units_preserve_arm_moments_and_coefficient() -> None:
    xs = [1.0, 2.0, 3.0, 4.0]
    control = [1.0, 3.0, 2.0, 5.0]
    treatment = [3.0, 5.0, 4.0, 8.0]
    unit = 2.0 ** -30
    base = _cuped_live_from_xy(xs, control, xs, treatment)["cuped"]
    scaled = _cuped_live_from_xy(
        xs, [value * unit for value in control], xs, [value * unit for value in treatment],
    )["cuped"]
    for block in (base, scaled):
        assert block["comparisons"][0]["status"] == "ok"
        assert block["covariates"][0]["theta"] == block["theta"]
    assert scaled["theta"] / unit == pytest.approx(base["theta"])
    for arm in ("control", "treatment"):
        for field in ("adjusted_mean", "unadjusted_mean", "adjusted_std"):
            assert scaled["comparisons"][0][arm][field] / unit == pytest.approx(
                base["comparisons"][0][arm][field]
            )


def test_cuped_inference_and_public_arm_moments_preserve_full_precision() -> None:
    # Adjusted means/std carry meaningful digits past 6 d.p. in this ANCOVA contrast.
    xs_c = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys_c = [
        13.234567891234,
        13.012345678902,
        16.555555555555,
        16.888888888889,
        20.308641985420,
    ]
    xs_t = [6.0, 7.0, 8.0, 9.0, 10.0]
    ys_t = [
        25.190702476346,
        25.079591375236,
        28.758603709803,
        29.758603709804,
        32.783295055606,
    ]
    expected, meta = _cuped_ancova_k1_expected(xs_c, ys_c, xs_t, ys_t)
    assert meta["sse"] > 0.0
    assert meta["adj_c"] != round(meta["adj_c"], 6) or meta["adj_t"] != round(meta["adj_t"], 6)
    assert meta["std_c"] != round(meta["std_c"], 6) or meta["std_t"] != round(meta["std_t"], 6)

    # Guard: Welch-on-rounded-to-6 must disagree statistically (not via zero variance).
    rounded_welch = _welch_rounded_analysis(
        meta["adj_c"],
        meta["std_c"],
        meta["nc"],
        meta["adj_t"],
        meta["std_t"],
        meta["nt"],
    )
    assert rounded_welch["p_value"] != 1.0 or rounded_welch["test_statistic"] != 0.0
    assert (
        rounded_welch["p_value"] != expected["p_value"]
        or rounded_welch["test_statistic"] != expected["test_statistic"]
        or rounded_welch["observed_effect"] != expected["observed_effect"]
    )

    result = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t)
    comparison = result["cuped"]["comparisons"][0]
    assert comparison["status"] == "ok"
    analysis = comparison["analysis"]
    assert analysis is not None
    for key, value in expected.items():
        assert analysis[key] == value
    assert comparison["control"]["adjusted_mean"] == pytest.approx(meta["adj_c"], rel=1e-12)
    assert comparison["treatment"]["adjusted_mean"] == pytest.approx(meta["adj_t"], rel=1e-12)
    assert comparison["control"]["adjusted_std"] == pytest.approx(meta["std_c"], rel=1e-12)
    assert comparison["treatment"]["adjusted_std"] == pytest.approx(meta["std_t"], rel=1e-12)


def test_cuped_ancova_allows_one_zero_arm_residual_variance() -> None:
    # Control lies exactly on the common slope; treatment carries residual variance so pooled
    # SSE > 0. One zero arm residual must not block ANCOVA when the pool is nondegenerate.
    xs_c = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys_c = [12.0, 14.0, 16.0, 18.0, 20.0]  # Y = 10 + 2X exactly
    xs_t = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys_t = [22.0, 25.0, 26.0, 29.0, 30.0]  # around 20 + 2X with noise
    expected, meta = _cuped_ancova_k1_expected(xs_c, ys_c, xs_t, ys_t)
    assert meta["std_c"] == 0.0 and meta["std_t"] > 0.0 and meta["sse"] > 0.0

    result = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t)
    comparison = result["cuped"]["comparisons"][0]
    assert comparison["status"] == "ok"
    analysis = comparison["analysis"]
    assert analysis is not None
    assert math.isfinite(analysis["p_value"])
    assert math.isfinite(analysis["test_statistic"])
    assert math.isfinite(analysis["ci_lower"]) and math.isfinite(analysis["ci_upper"])
    for key, value in expected.items():
        assert analysis[key] == value

    # Perfect common-slope fit with nonzero adjusted effect: SE=0 must not claim ok/p=1/t=0.
    ys_t_perfect = [22.0, 24.0, 26.0, 28.0, 30.0]
    both = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t_perfect)["cuped"]["comparisons"][0]
    assert both["treatment"]["adjusted_mean"] != both["control"]["adjusted_mean"]
    assert both["status"] == "insufficient_data"
    assert both["analysis"] is None
    assert both["note"] is not None


def test_cuped_welch_fallback_zero_se2_with_effect_is_insufficient() -> None:
    # Constant X => Sxx has no positive direction => Welch fallback (theta=0).
    # Constant Y within arms with different means => se2=0 but nonzero effect.
    # Must not claim ok / degenerate p=1 via _continuous_t_response.
    xs_c = [1.0, 1.0, 1.0, 1.0]
    ys_c = [10.0, 10.0, 10.0, 10.0]
    xs_t = [1.0, 1.0, 1.0, 1.0]
    ys_t = [20.0, 20.0, 20.0, 20.0]
    result = _cuped_live_from_xy(xs_c, ys_c, xs_t, ys_t)
    comparison = result["cuped"]["comparisons"][0]
    assert comparison["control"]["unadjusted_mean"] != comparison["treatment"]["unadjusted_mean"]
    assert comparison["status"] == "insufficient_data"
    assert comparison["analysis"] is None
    assert comparison["variance_reduction_pct"] is None
    assert comparison["note"] is not None


def test_cuped_variance_reduction_is_per_comparison_estimator_variance() -> None:
    # Variance reduction must be the per-comparison estimator-variance ratio under the common
    # within-arm theta — not a single pooled R² and not a reconstruction from display-rounded std.
    # Three arms, n=5: T1 shares the control residual structure; T2 is deliberately mismatched so
    # control-vs-T1 and control-vs-T2 reductions differ while every raw/adjusted arm variance is >0.
    xs0 = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys0 = [10.0, 22.0, 28.0, 42.0, 48.0]
    xs1 = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys1 = [20.0, 32.0, 38.0, 52.0, 58.0]
    # Shifted X mean so control-vs-T2 carries a nonzero ANCOVA imbalance term.
    xs2 = [6.0, 7.0, 8.0, 9.0, 10.0]
    ys2 = [40.0, 15.0, 45.0, 10.0, 50.0]

    design = _continuous_design()
    design["setup"]["variants_count"] = 3
    design["setup"]["traffic_split"] = [34, 33, 33]

    result = build_live_stats(
        "e",
        design,
        _aggregates(
            _arm(
                0,
                5,
                5,
                value_sum=float(sum(ys0)),
                value_sq_sum=float(sum(y * y for y in ys0)),
            ),
            _arm(
                1,
                5,
                5,
                value_sum=float(sum(ys1)),
                value_sq_sum=float(sum(y * y for y in ys1)),
            ),
            _arm(
                2,
                5,
                5,
                value_sum=float(sum(ys2)),
                value_sq_sum=float(sum(y * y for y in ys2)),
            ),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [xs0], ys0),
            _multi_cuped_arm(1, [xs1], ys1),
            _multi_cuped_arm(2, [xs2], ys2),
        ),
    )
    block = result["cuped"]
    assert block["status"] == "available"
    assert len(block["comparisons"]) == 2

    # Common within-arm SSCP / theta for k=1 (matches production pooling across all arms).
    sxx = sxy = syy = 0.0
    for xs, ys in ((xs0, ys0), (xs1, ys1), (xs2, ys2)):
        n = len(ys)
        mx = sum(xs) / n
        my = sum(ys) / n
        sxx += sum((x - mx) ** 2 for x in xs)
        sxy += sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
        syy += sum((y - my) ** 2 for y in ys)
    theta = sxy / sxx
    n_total = len(ys0) + len(ys1) + len(ys2)
    n_arms = 3
    effective_rank = 1
    df = float(n_total - n_arms - effective_rank)
    sse = syy - theta * sxy
    sigma2 = sse / df

    def _arm_raw(xs: list[float], ys: list[float]) -> tuple[int, float, float]:
        n = len(ys)
        my = sum(ys) / n
        mx = sum(xs) / n
        var_y = sum((y - my) ** 2 for y in ys) / (n - 1)
        return n, mx, var_y

    arms_xy = ((xs0, ys0), (xs1, ys1), (xs2, ys2))
    arm_stats = [_arm_raw(xs, ys) for xs, ys in arms_xy]
    for n_i, _mx, var_y_i in arm_stats:
        assert n_i >= 5
        assert var_y_i > 0.0

    nc, mx_c, var_y_c = arm_stats[0]
    expected_reductions: list[float] = []
    for treatment_index in (1, 2):
        nt, mx_t, var_y_t = arm_stats[treatment_index]
        d = mx_t - mx_c
        raw_est = var_y_c / nc + var_y_t / nt
        # Actual ANCOVA estimator variance (pooled sigma2 + imbalance), not adj_var/n Welch form.
        se2 = sigma2 * (1.0 / nc + 1.0 / nt + (d * d / sxx if sxx > 0.0 else 0.0))
        expected = round(100.0 * (1.0 - se2 / raw_est), 4)
        expected_reductions.append(expected)

    assert arm_stats[2][1] != mx_c  # T2 imbalance present
    assert expected_reductions[0] != expected_reductions[1]
    for comparison, expected in zip(
        block["comparisons"], expected_reductions, strict=True
    ):
        assert comparison["status"] == "ok"
        assert comparison["variance_reduction_pct"] == expected

    # Legacy block field keeps pooled (1 - var_adj/var_y)*100 on grand-pooled moments
    # (with current within-arm theta) — not a mirror of the first pair.
    all_xs = xs0 + xs1 + xs2
    all_ys = ys0 + ys1 + ys2
    n_pool = len(all_ys)
    g_my = sum(all_ys) / n_pool
    g_mx = sum(all_xs) / n_pool
    pooled_var_y = sum((y - g_my) ** 2 for y in all_ys) / (n_pool - 1)
    pooled_var_x = sum((x - g_mx) ** 2 for x in all_xs) / (n_pool - 1)
    pooled_cov = (
        sum(
            (x - g_mx) * (y - g_my)
            for x, y in zip(all_xs, all_ys, strict=True)
        )
        / (n_pool - 1)
    )
    pooled_adj = (
        pooled_var_y - 2.0 * theta * pooled_cov + theta * theta * pooled_var_x
    )
    if pooled_adj < 0.0:
        pooled_adj = 0.0
    legacy = round((1.0 - pooled_adj / pooled_var_y) * 100.0, 4)
    assert block["variance_reduction_pct"] == legacy
    assert block["variance_reduction_pct"] != expected_reductions[0]


def test_cuped_complete_case_exposes_per_arm_coverage_and_caveat() -> None:
    # Primary rollup counts every exposed user; CUPED is complete-case (only users with the full
    # covariate vector). Coverage and a machine-readable selection caveat must surface that gap
    # without dropping the existing human-readable available note.
    xs_c = [1.0, 2.0, 3.0, 4.0]
    # Slight residual noise so pooled SSE > 0 (exact common-slope fit is insufficient_data).
    ys_c = [10.0, 20.0, 30.0, 41.0]
    xs_t = [1.0, 2.0, 3.0]
    ys_t = [15.0, 25.0, 35.0]

    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(
            _arm(0, 6, 6, value_sum=150.0, value_sq_sum=4500.0),
            _arm(1, 5, 5, value_sum=140.0, value_sq_sum=4200.0),
        ),
        _multi_cuped_aggregates(
            ["__default__"],
            _multi_cuped_arm(0, [xs_c], ys_c),
            _multi_cuped_arm(1, [xs_t], ys_t),
        ),
    )
    block = result["cuped"]
    assert block["status"] == "available"
    # Existing human note (complete-vector subpopulation) stays intact.
    assert block["note"] is not None
    assert "full covariate vector" in block["note"]
    assert block["covariate_users_total"] == 7
    assert block["exposed_users_total"] == 11
    assert block["coverage_total"] == round(7 / 11, 4)
    assert block["selection_caveat"] == "complete_case_subset"

    comparison = block["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["control"]["exposed_users"] == 6
    assert comparison["control"]["covariate_users"] == 4
    assert comparison["control"]["coverage"] == round(4 / 6, 4)
    assert comparison["treatment"]["exposed_users"] == 5
    assert comparison["treatment"]["covariate_users"] == 3
    assert comparison["treatment"]["coverage"] == round(3 / 5, 4)


def test_cuped_aggregates_migrate_legacy_single_covariate() -> None:
    # A database written before F3a has rows only in the legacy pre_period_values table; reopening
    # the repository backfills them into pre_period_covariates under the "__default__" name.
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp, [{"user_id": "u1", "variation_index": 0}, {"user_id": "u2", "variation_index": 0}]
    )
    repo.record_conversions(exp, [{"user_id": "u1", "metric": "aov", "value": 4.0}])
    with repo._backend._transaction() as conn:  # type: ignore[attr-defined]
        conn.execute("DELETE FROM pre_period_covariates")
        conn.execute(
            "INSERT INTO pre_period_values (id, experiment_id, user_id, value, created_at) "
            "VALUES (?,?,?,?,?)",
            ("legacy1", exp, "u1", 10.0, "2026-01-01"),
        )
        conn.execute(
            "INSERT INTO pre_period_values (id, experiment_id, user_id, value, created_at) "
            "VALUES (?,?,?,?,?)",
            ("legacy2", exp, "u2", 20.0, "2026-01-01"),
        )
        conn.commit()

    reopened = ProjectRepository(str(repo._backend.db_path))  # type: ignore[attr-defined]
    aggregates = reopened.get_cuped_aggregates(exp, "aov")
    assert aggregates is not None
    assert aggregates["covariate_names"] == ["__default__"]
    arm0 = {arm["variation_index"]: arm for arm in aggregates["variations"]}[0]
    assert arm0["n"] == 2 and arm0["sum_x"] == [30.0]  # 10 + 20 migrated


def _create_continuous_project(client: TestClient) -> str:
    payload = {
        "project": {
            "project_name": "Live CUPED exp",
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "Testing live CUPED.",
        },
        "hypothesis": {
            "change_description": "bigger basket",
            "target_audience": "all users",
            "business_problem": "low AOV",
            "hypothesis_statement": "recommendations lift AOV",
            "what_to_validate": "AOV",
            "desired_result": "uplift",
        },
        "setup": {
            "experiment_type": "ab",
            "randomization_unit": "user",
            "traffic_split": [50, 50],
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "variants_count": 2,
            "inclusion_criteria": "all",
            "exclusion_criteria": "staff",
        },
        "metrics": {
            "primary_metric_name": "aov",
            "metric_type": "continuous",
            "baseline_value": 45.0,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "std_dev": 12.0,
        },
        "constraints": {
            "seasonality_present": False,
            "active_campaigns_present": False,
            "returning_users_present": True,
            "interference_risk": "low",
            "technical_constraints": "none",
            "legal_or_ethics_constraints": "none",
            "known_risks": "none",
            "deadline_pressure": "low",
            "long_test_possible": True,
        },
        "additional_context": {"llm_context": ""},
    }
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    return created.json()["id"]


def test_live_stats_route_reports_available_cuped_after_pre_period_ingest() -> None:
    client = TestClient(create_app())
    project_id = _create_continuous_project(client)

    control = [f"c{i}" for i in range(6)]
    treatment = [f"t{i}" for i in range(6)]
    exposures = [{"user_id": u, "variation_index": 0} for u in control]
    exposures += [{"user_id": u, "variation_index": 1} for u in treatment]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}
        ).status_code
        == 200
    )

    control_x = [10, 12, 14, 16, 18, 20]
    treatment_x = [11, 13, 15, 17, 19, 21]
    pre_period = [{"user_id": u, "value": x} for u, x in zip(control, control_x, strict=True)]
    pre_period += [{"user_id": u, "value": x} for u, x in zip(treatment, treatment_x, strict=True)]
    pre_resp = client.post(
        f"/api/v1/experiments/{project_id}/pre-period", json={"pre_period_values": pre_period}
    )
    assert pre_resp.status_code == 200, pre_resp.text
    assert pre_resp.json() == {"received": 12, "recorded": 12, "deduplicated": 0}
    # A retry for an already-recorded user is deduped (first-write-wins).
    retry = client.post(
        f"/api/v1/experiments/{project_id}/pre-period",
        json={"pre_period_values": [{"user_id": "c0", "value": 999.0}]},
    )
    assert retry.json() == {"received": 1, "recorded": 0, "deduplicated": 1}

    control_y = [40, 45, 55, 60, 50, 48]
    treatment_y = [50, 55, 60, 70, 65, 58]
    conversions = [
        {"user_id": u, "metric": "aov", "value": float(y)} for u, y in zip(control, control_y, strict=True)
    ]
    conversions += [
        {"user_id": u, "metric": "aov", "value": float(y)} for u, y in zip(treatment, treatment_y, strict=True)
    ]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": conversions}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["metric_type"] == "continuous"
    cuped = data["cuped"]
    assert cuped["status"] == "available"
    assert cuped["theta"] is not None
    assert cuped["covariate_users_total"] == 12
    assert cuped["exposed_users_total"] == 12
    assert len(cuped["comparisons"]) == 1
    assert cuped["comparisons"][0]["status"] == "ok"
    assert cuped["comparisons"][0]["analysis"] is not None


# --- post-stratification (F3b) --------------------------------------------------------


def _stratum(name: str, *arms: dict) -> dict:
    return {"stratum": name, "variations": list(arms)}


def _stratified_aggregates(
    *strata: dict, num_strata: int | None = None, too_many: bool = False
) -> dict:
    if too_many:
        return {
            "experiment_id": "e",
            "metric_name": "aov",
            "strata": [],
            "num_strata": num_strata if num_strata is not None else 99,
            "too_many_strata": True,
        }
    return {
        "experiment_id": "e",
        "metric_name": "aov",
        "strata": list(strata),
        "num_strata": num_strata if num_strata is not None else len(strata),
    }


def test_stratified_unavailable_without_strata() -> None:
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(_arm(0, 4, 4, 100.0, 2600.0), _arm(1, 4, 4, 180.0, 8200.0)),
        None,
        None,
        None,
    )
    assert result["stratified"]["status"] == "unavailable"


def test_stratified_not_applicable_for_ratio_metric() -> None:
    result = build_live_stats(
        "e",
        _ratio_design(),
        _aggregates(_arm(0, 4, 0), _arm(1, 4, 0)),
        None,
        _ratio_aggregates(
            _cuped_arm(0, [1, 1, 1, 1], [1, 0, 1, 0]),
            _cuped_arm(1, [1, 1, 1, 1], [1, 1, 1, 0]),
        ),
        None,
    )
    # A ratio metric has no single per-user outcome the combine reads.
    assert result["stratified"]["status"] == "unavailable"


def test_stratified_single_stratum_matches_unadjusted_continuous() -> None:
    # One stratum holding all users -> the post-stratified effect equals the naive unadjusted
    # mean difference and the variance reduction is exactly zero (weight 1, pooled == stratified).
    control = _arm(0, 4, 4, 40.0, 408.0)  # values [10,12,8,10] -> mean 10
    treatment = _arm(1, 4, 4, 48.0, 584.0)  # values [12,14,10,12] -> mean 12
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(control, treatment),
        None,
        None,
        _stratified_aggregates(_stratum("all", control, treatment)),
    )
    unadjusted_effect = result["comparisons"][0]["analysis"]["observed_effect"]
    stratified = result["stratified"]
    assert stratified["status"] == "available"
    assert stratified["num_strata"] == 1
    assert stratified["stratified_users_total"] == 8
    comparison = stratified["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["effect"] == pytest.approx(unadjusted_effect)
    assert comparison["effect"] == pytest.approx(2.0)
    assert comparison["variance_reduction_pct"] == pytest.approx(0.0)
    assert comparison["num_strata"] == 1


def test_stratified_reduces_variance_when_strata_explain_outcome_continuous() -> None:
    # Two strata with very different outcome levels (large between-strata variation) but small
    # within-stratum variance and the same +2 effect in each. The naive pooled estimate carries
    # the between-strata variance; post-stratification removes it, so variance drops sharply while
    # the effect is preserved.
    strata = _stratified_aggregates(
        _stratum("low", _arm(0, 4, 4, 40.0, 408.0), _arm(1, 4, 4, 48.0, 584.0)),  # ~10 vs ~12
        _stratum("high", _arm(0, 4, 4, 400.0, 40008.0), _arm(1, 4, 4, 408.0, 41624.0)),  # ~100 vs ~102
    )
    pooled_control = _arm(0, 8, 8, 440.0, 40416.0)
    pooled_treatment = _arm(1, 8, 8, 456.0, 42208.0)
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(pooled_control, pooled_treatment),
        None,
        None,
        strata,
    )
    stratified = result["stratified"]
    assert stratified["status"] == "available"
    assert stratified["num_strata"] == 2
    comparison = stratified["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["effect"] == pytest.approx(2.0)  # effect preserved
    assert comparison["variance_reduction_pct"] > 90.0  # between-strata variance removed
    assert comparison["num_strata"] == 2


def test_stratified_continuous_preserves_small_effects_and_interval() -> None:
    unit = 2.0 ** -30
    # Values [0, 1, 2, 3] and [4, 5, 6, 7] in the chosen measurement unit.
    control = _arm(0, 4, 4, 6 * unit, 14 * unit**2)
    treatment = _arm(1, 4, 4, 22 * unit, 126 * unit**2)
    result = build_live_stats(
        "e", _continuous_design(), _aggregates(control, treatment),
        stratified_aggregates=_stratified_aggregates(_stratum("all", control, treatment)),
    )
    comparison = result["stratified"]["comparisons"][0]
    effect = 4 * unit
    se = math.sqrt(5 / 6) * unit
    half_width = NormalDist().inv_cdf(0.975) * se
    assert comparison["effect"] == comparison["strata"][0]["effect"] == effect
    assert comparison["standard_error"] == pytest.approx(se, abs=0)
    assert comparison["ci_lower"] == pytest.approx(effect - half_width, rel=2e-15, abs=0)
    assert comparison["ci_upper"] == pytest.approx(effect + half_width, rel=2e-15, abs=0)
    assert comparison["p_value"] == pytest.approx(math.erfc(effect / se / math.sqrt(2)), abs=0)
    assert comparison["is_significant"] is True


def test_stratified_continuous_large_mean_stable_centered_e2e() -> None:
    """Continuous post-stratification keeps within-cell and pooled variance stable near 1e9."""
    mean = 1e9
    offsets = [-2.0, -1.0, 0.0, 1.0, 2.0]
    repo = _repo()
    exp = _project(repo)
    exposures: list[dict] = []
    conversions: list[dict] = []
    strata_events: list[dict] = []
    cells = (
        ("low", 0, mean),
        ("low", 1, mean + 2.0),
        ("high", 0, mean + 100.0),
        ("high", 1, mean + 102.0),
    )
    for stratum, variation_index, cell_mean in cells:
        for index, delta in enumerate(offsets):
            user_id = f"{stratum}_a{variation_index}_u{index}"
            exposures.append({"user_id": user_id, "variation_index": variation_index})
            strata_events.append({"user_id": user_id, "stratum": stratum})
            conversions.append(
                {"user_id": user_id, "metric": "aov", "value": cell_mean + delta}
            )

    repo.record_exposures(exp, exposures)
    repo.record_strata(exp, strata_events)
    repo.record_conversions(exp, conversions)

    aggregates = repo.get_stratified_aggregates(exp, "aov")
    assert aggregates is not None
    for stratum in aggregates["strata"]:
        for arm in stratum["variations"]:
            assert arm["exposed_users"] == 5
            assert "value_sq_sum" in arm
            assert arm["value_centered_ss"] == pytest.approx(10.0, abs=1e-6)
            arm_mean = arm["value_sum"] / arm["exposed_users"]
            raw_ss = arm["value_sq_sum"] - arm["exposed_users"] * arm_mean * arm_mean
            assert abs(raw_ss) < 1.0

    primary = repo.get_experiment_analysis_aggregates(exp, "aov")
    assert primary is not None
    result = build_live_stats(
        exp,
        _continuous_design(),
        primary,
        stratified_aggregates=aggregates,
    )
    comparison = result["stratified"]["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["effect"] == pytest.approx(2.0, abs=1e-3)
    assert comparison["standard_error"] == pytest.approx(math.sqrt(0.5), abs=1e-6)
    assert comparison["variance_reduction_pct"] is not None
    assert comparison["variance_reduction_pct"] > 99.0


def test_stratified_binary_two_strata_happy() -> None:
    strata = _stratified_aggregates(
        _stratum("A", _arm(0, 100, 10), _arm(1, 100, 20)),  # 0.10 vs 0.20
        _stratum("B", _arm(0, 100, 40), _arm(1, 100, 50)),  # 0.40 vs 0.50
    )
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 200, 50), _arm(1, 200, 70)),
        None,
        None,
        strata,
    )
    stratified = result["stratified"]
    assert stratified["status"] == "available"
    comparison = stratified["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["effect"] == pytest.approx(0.10)  # both strata show +0.10
    assert comparison["num_strata"] == 2
    assert len(comparison["strata"]) == 2


def test_stratified_drops_stratum_with_a_sparse_arm() -> None:
    # Stratum "B" has a treatment arm with a single user (<2) -> dropped from the combine, shown
    # with a null effect; only stratum "A" contributes.
    strata = _stratified_aggregates(
        _stratum("A", _arm(0, 100, 10), _arm(1, 100, 20)),
        _stratum("B", _arm(0, 100, 40), _arm(1, 1, 1)),
    )
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 200, 50), _arm(1, 101, 21)),
        None,
        None,
        strata,
    )
    comparison = result["stratified"]["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["num_strata"] == 1  # only "A" contributed
    assert comparison["variance_reduction_pct"] == pytest.approx(0.0)
    by_name = {row["stratum"]: row for row in comparison["strata"]}
    assert by_name["A"]["effect"] is not None
    assert by_name["B"]["effect"] is None  # sparse arm -> dropped from the combine


def test_stratified_insufficient_when_no_stratum_has_both_arms() -> None:
    # The only stratum has a control arm but no treatment arm -> no per-stratum effect -> the
    # comparison is insufficient_data even though the block itself is "available".
    strata = _stratified_aggregates(_stratum("solo", _arm(0, 50, 10)))
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 50, 10), _arm(1, 50, 15)),
        None,
        None,
        strata,
    )
    stratified = result["stratified"]
    assert stratified["status"] == "available"
    assert stratified["comparisons"][0]["status"] == "insufficient_data"


def test_stratified_too_many_strata_flag() -> None:
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 50, 10), _arm(1, 50, 15)),
        None,
        None,
        _stratified_aggregates(num_strata=99, too_many=True),
    )
    assert result["stratified"]["status"] == "too_many_strata"
    assert result["stratified"]["num_strata"] == 99


def test_stratified_aggregates_group_by_stratum_and_exclude_holdout_and_unstratified() -> None:
    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "u2", "variation_index": 0},
            {"user_id": "u3", "variation_index": 1},
            {"user_id": "u4", "variation_index": 1},
            {"user_id": "u5", "variation_index": 0},  # no stratum -> excluded
            {"user_id": "uH", "variation_index": -1},  # holdout -> excluded
        ],
    )
    repo.record_strata(
        exp,
        [
            {"user_id": "u1", "stratum": "ios"},
            {"user_id": "u2", "stratum": "android"},
            {"user_id": "u3", "stratum": "ios"},
            {"user_id": "u4", "stratum": "android"},
            {"user_id": "uH", "stratum": "ios"},  # holdout has a stratum but the arm is excluded
        ],
    )
    repo.record_conversions(
        exp,
        [
            {"user_id": "u1", "metric": "purchase", "value": 1.0},
            {"user_id": "u3", "metric": "purchase", "value": 1.0},
        ],
    )

    aggregates = repo.get_stratified_aggregates(exp, "purchase")
    assert aggregates is not None
    assert aggregates["num_strata"] == 2
    by_name = {stratum["stratum"]: stratum for stratum in aggregates["strata"]}
    assert sorted(by_name) == ["android", "ios"]
    ios = {arm["variation_index"]: arm for arm in by_name["ios"]["variations"]}
    assert ios[0]["exposed_users"] == 1 and ios[0]["converted_users"] == 1  # u1
    assert ios[1]["exposed_users"] == 1 and ios[1]["converted_users"] == 1  # u3
    android = {arm["variation_index"]: arm for arm in by_name["android"]["variations"]}
    assert android[0]["exposed_users"] == 1 and android[0]["converted_users"] == 0  # u2
    assert android[1]["exposed_users"] == 1 and android[1]["converted_users"] == 0  # u4
    total_users = sum(arm["exposed_users"] for s in aggregates["strata"] for arm in s["variations"])
    assert total_users == 4  # u5 (no stratum) and uH (holdout) never appear


def test_stratified_aggregates_resolves_identity_and_excludes_filtered_users() -> None:
    """Post-stratification (F3b) applies the same identity fold and manual/rate-spike exclusion as
    the primary rollup (P1.2 fix, audit finding D) — without this, a user the primary rollup has
    already dropped can still surface in the stratified count, letting ``stratified_users_total``
    exceed ``exposed_users_total`` on the page (the audit's "4000 of 3992")."""
    from app.backend.app.constants import BOT_CONVERSION_EVENT_THRESHOLD

    repo = _repo()
    exp = _project(repo)
    repo.record_exposures(
        exp,
        [
            {"user_id": "u1", "variation_index": 0},
            {"user_id": "excluded_user", "variation_index": 0},
            {"user_id": "bot", "variation_index": 1},
            # An earlier anonymous exposure for u2, resolved onto its canonical id below.
            {"user_id": "anon2", "variation_index": 1, "occurred_at": "2026-01-01T00:00:00+00:00"},
            {"user_id": "u2", "variation_index": 1, "occurred_at": "2026-01-01T01:00:00+00:00"},
        ],
    )
    repo.record_identities(exp, [{"anonymous_id": "anon2", "canonical_id": "u2"}])
    repo.record_strata(
        exp,
        [
            {"user_id": "u1", "stratum": "ios"},
            {"user_id": "excluded_user", "stratum": "ios"},
            {"user_id": "bot", "stratum": "android"},
            {"user_id": "u2", "stratum": "android"},
        ],
    )
    repo.record_exclusions(exp, [{"user_id": "excluded_user", "exclusion_reason": "internal_qa"}])
    repo.record_conversions(
        exp,
        [
            {"user_id": "bot", "metric": "purchase", "idempotency_key": f"k{i}"}
            for i in range(BOT_CONVERSION_EVENT_THRESHOLD + 1)
        ],
    )

    exposed = repo.get_experiment_analysis_aggregates(exp, "purchase")
    stratified = repo.get_stratified_aggregates(exp, "purchase")
    assert exposed is not None and stratified is not None
    exposed_total = sum(v["exposed_users"] for v in exposed["variations"])
    stratified_total = sum(arm["exposed_users"] for s in stratified["strata"] for arm in s["variations"])
    # u1 (control) + u2 (treatment, resolved from its anonymous exposure) survive in both rollups;
    # 'excluded_user' (manual deny-list) and 'bot' (rate-spike) are dropped from both alike.
    assert exposed_total == 2
    assert stratified_total == 2
    assert stratified_total <= exposed_total

    android = next(s for s in stratified["strata"] if s["stratum"] == "android")
    arm1 = next(arm for arm in android["variations"] if arm["variation_index"] == 1)
    assert arm1["exposed_users"] == 1  # u2 counted once, not twice via its anonymous exposure


def test_stratified_aggregates_none_for_unknown_experiment() -> None:
    repo = _repo()
    assert repo.get_stratified_aggregates("missing", "purchase") is None


def test_record_strata_dedups_per_user() -> None:
    repo = _repo()
    exp = _project(repo)
    first = repo.record_strata(
        exp, [{"user_id": "u1", "stratum": "ios"}, {"user_id": "u2", "stratum": "android"}]
    )
    assert first == {"received": 2, "recorded": 2, "deduplicated": 0}
    # First-write-wins: a later stratum for u1 is dropped and the original is kept.
    second = repo.record_strata(exp, [{"user_id": "u1", "stratum": "android"}])
    assert second == {"received": 1, "recorded": 0, "deduplicated": 1}


def test_strata_ingestion_endpoint_records_and_dedups() -> None:
    client = TestClient(create_app())
    project_id = _create_binary_project(client)
    first = client.post(
        f"/api/v1/experiments/{project_id}/strata",
        json={"strata": [{"user_id": "u1", "stratum": "ios"}, {"user_id": "u2", "stratum": "android"}]},
    )
    assert first.status_code == 200, first.text
    assert first.json() == {"received": 2, "recorded": 2, "deduplicated": 0}
    again = client.post(
        f"/api/v1/experiments/{project_id}/strata",
        json={"strata": [{"user_id": "u1", "stratum": "android"}]},
    )
    assert again.status_code == 200
    assert again.json()["deduplicated"] == 1


# --- guardrail metrics on live data (F4) ----------------------------------------------
#
# Each declared guardrail metric is measured on the ordinary conversion stream (one conversion
# metric per guardrail name) and checked with a directed one-sided breach test. The block reports
# ok / warning / breached / unavailable; a breach is what the decision readout vetoes a ship on.


def _guardrail_metric(
    name: str,
    *,
    metric_type: str = "binary",
    baseline_rate: float | None = None,
    baseline_mean: float | None = None,
    std_dev: float | None = None,
    direction: str = "increase_is_bad",
    margin_pct: float | None = None,
) -> dict:
    return {
        "name": name,
        "metric_type": metric_type,
        "baseline_rate": baseline_rate,
        "baseline_mean": baseline_mean,
        "std_dev": std_dev,
        "direction": direction,
        "non_inferiority_margin_pct": margin_pct,
    }


def _with_guardrails(base: dict, *guardrails: dict) -> dict:
    base["metrics"]["guardrail_metrics"] = list(guardrails)
    return base


def test_guardrail_unavailable_when_none_declared() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    block = result["guardrail"]
    assert block["status"] == "unavailable"
    assert block["any_breached"] is False
    assert block["metrics"] == []
    assert "declared" in block["note"]  # the "none declared" note, not the "no data yet" note


def test_guardrail_unavailable_when_declared_but_no_data_ingested() -> None:
    # The guardrail is declared but no aggregates arrive (no guardrail outcomes ingested) -> each
    # metric is insufficient_data and the block stays unavailable, distinct from "none declared".
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0))
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)), guardrail_aggregates=None
    )
    block = result["guardrail"]
    assert block["status"] == "unavailable"
    assert block["any_breached"] is False
    assert len(block["metrics"]) == 1  # declared, just unmeasured
    assert block["metrics"][0]["status"] == "insufficient_data"
    assert "no guardrail outcomes" in block["note"]


def test_guardrail_ok_when_treatment_improves_the_metric() -> None:
    # The treatment lowers the error rate (8% -> 2%): harm is negative, never a breach.
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0))
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        guardrail_aggregates={"error_rate": _aggregates(_arm(0, 5000, 400), _arm(1, 5000, 100))},
    )
    block = result["guardrail"]
    assert block["status"] == "ok"
    assert block["any_breached"] is False
    comparison = block["metrics"][0]["comparisons"][0]
    assert comparison["status"] == "ok"
    assert comparison["is_breached"] is False
    assert comparison["harm"] == pytest.approx(-0.06, abs=1e-6)


def test_guardrail_breach_on_binary_increase_is_bad() -> None:
    # Error rate climbs 2% -> 8% at n=5000/arm: a large, significant degradation -> breach.
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0))
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        guardrail_aggregates={"error_rate": _aggregates(_arm(0, 5000, 100), _arm(1, 5000, 400))},
    )
    block = result["guardrail"]
    assert block["status"] == "breached"
    assert block["any_breached"] is True
    metric = block["metrics"][0]
    assert metric["name"] == "error_rate"
    assert metric["direction"] == "increase_is_bad"
    assert metric["status"] == "breached"
    comparison = metric["comparisons"][0]
    assert comparison["status"] == "breached"
    assert comparison["is_breached"] is True
    assert comparison["harm"] == pytest.approx(0.06, abs=1e-6)
    assert comparison["control"]["point_estimate"] == pytest.approx(0.02)
    assert comparison["treatment"]["point_estimate"] == pytest.approx(0.08)
    assert comparison["p_value"] < 0.05


def test_guardrail_warning_when_point_degrades_but_not_significant() -> None:
    # +1.2pp degradation at n=1000/arm: the point estimate worsens past the (zero) margin but the
    # one-sided lower bound does not clear it -> warning, not a breach. The operator is alerted.
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0))
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        guardrail_aggregates={"error_rate": _aggregates(_arm(0, 1000, 50), _arm(1, 1000, 62))},
    )
    block = result["guardrail"]
    assert block["status"] == "warning"
    assert block["any_breached"] is False
    comparison = block["metrics"][0]["comparisons"][0]
    assert comparison["status"] == "warning"
    assert comparison["is_breached"] is False
    assert comparison["harm"] > 0
    assert comparison["p_value"] >= 0.05


def test_guardrail_insufficient_when_an_arm_is_too_small() -> None:
    # Fewer than 2 exposed users in an arm: no point estimate, so the breach test cannot run.
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0))
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        guardrail_aggregates={"error_rate": _aggregates(_arm(0, 1, 0), _arm(1, 5000, 400))},
    )
    block = result["guardrail"]
    assert block["status"] == "unavailable"  # the only metric is unmeasurable
    metric = block["metrics"][0]
    assert metric["status"] == "insufficient_data"
    comparison = metric["comparisons"][0]
    assert comparison["status"] == "insufficient_data"
    assert comparison["is_breached"] is None


def test_guardrail_decrease_is_bad_continuous_breach() -> None:
    # Revenue per user (decrease_is_bad) drops 45 -> 40: a −5 effect is +5 of harm -> breach.
    design = _with_guardrails(
        _continuous_design(),
        _guardrail_metric(
            "revenue_per_user",
            metric_type="continuous",
            baseline_mean=45.0,
            std_dev=12.0,
            direction="decrease_is_bad",
        ),
    )
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 4, 4, 100.0, 3000.0), _arm(1, 4, 4, 180.0, 8600.0)),
        guardrail_aggregates={
            "revenue_per_user": _aggregates(
                _arm(0, 4, 0, value_sum=180.0, value_sq_sum=8102.0),  # mean 45
                _arm(1, 4, 0, value_sum=160.0, value_sq_sum=6402.0),  # mean 40
            )
        },
    )
    block = result["guardrail"]
    assert block["status"] == "breached"
    metric = block["metrics"][0]
    assert metric["metric_type"] == "continuous"
    assert metric["direction"] == "decrease_is_bad"
    comparison = metric["comparisons"][0]
    assert comparison["effect"] == pytest.approx(-5.0)  # treatment mean 40 − control mean 45
    assert comparison["harm"] == pytest.approx(5.0)  # decrease_is_bad flips the sign
    assert comparison["is_breached"] is True


def test_guardrail_continuous_large_mean_stable_centered() -> None:
    """Continuous guardrails must use stable centered SS at large means."""
    mean = 1e9
    offsets = [-2.0, -1.0, 0.0, 1.0, 2.0]
    control_values = [mean + delta for delta in offsets]
    treatment_values = [mean + 3.0 + delta for delta in offsets]
    control_sum = sum(control_values)
    treatment_sum = sum(treatment_values)
    control_sq = sum(value * value for value in control_values)
    treatment_sq = sum(value * value for value in treatment_values)
    n = len(offsets)
    assert abs(control_sq - n * (control_sum / n) ** 2) < 1.0
    assert abs(treatment_sq - n * (treatment_sum / n) ** 2) < 1.0

    control_arm = {
        "variation_index": 0,
        "exposed_users": n,
        "converted_users": 0,
        "value_sum": control_sum,
        "value_sq_sum": control_sq,
        "value_centered_ss": 10.0,
    }
    treatment_arm = {
        "variation_index": 1,
        "exposed_users": n,
        "converted_users": 0,
        "value_sum": treatment_sum,
        "value_sq_sum": treatment_sq,
        "value_centered_ss": 10.0,
    }
    design = _with_guardrails(
        _continuous_design(),
        _guardrail_metric(
            "revenue_per_user",
            metric_type="continuous",
            baseline_mean=mean,
            std_dev=12.0,
            direction="decrease_is_bad",
        ),
    )
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 4, 4, 100.0, 3000.0), _arm(1, 4, 4, 180.0, 8600.0)),
        guardrail_aggregates={
            "revenue_per_user": _aggregates(control_arm, treatment_arm),
        },
    )
    comparison = result["guardrail"]["metrics"][0]["comparisons"][0]
    assert comparison["status"] != "insufficient_data"
    assert comparison["effect"] is not None
    assert comparison["harm"] is not None
    assert math.isfinite(comparison["effect"])
    assert math.isfinite(comparison["harm"])
    assert comparison["effect"] == pytest.approx(3.0, abs=1e-6)
    assert comparison["harm"] == pytest.approx(-3.0, abs=1e-6)


def test_guardrail_margin_absorbs_degradation_within_tolerance() -> None:
    # The same +6pp degradation that breaches at margin 0 is tolerated by a 10pp margin (5% baseline
    # × 200%): harm sits below the margin -> ok. This isolates the non-inferiority margin's effect.
    design = _with_guardrails(
        _binary_design(), _guardrail_metric("error_rate", baseline_rate=5.0, margin_pct=200.0)
    )
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        guardrail_aggregates={"error_rate": _aggregates(_arm(0, 5000, 100), _arm(1, 5000, 400))},
    )
    block = result["guardrail"]
    comparison = block["metrics"][0]["comparisons"][0]
    assert comparison["margin"] == pytest.approx(0.10)  # 0.05 baseline × 200%
    assert comparison["status"] == "ok"
    assert comparison["is_breached"] is False
    assert block["status"] == "ok"


def test_guardrail_multi_treatment_reports_the_worst_status() -> None:
    # Three variants: one treatment only warns, the other breaches. The metric and the block both
    # report the worst comparison (breached > warning > ok).
    design = _with_guardrails(_binary_design(), _guardrail_metric("error_rate", baseline_rate=2.0))
    design["setup"]["variants_count"] = 3
    design["setup"]["traffic_split"] = [34, 33, 33]
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 520), _arm(2, 5000, 540)),
        guardrail_aggregates={
            "error_rate": _aggregates(
                _arm(0, 5000, 100),  # 2.0%
                _arm(1, 5000, 110),  # 2.2% -> warning
                _arm(2, 5000, 400),  # 8.0% -> breach
            )
        },
    )
    metric = result["guardrail"]["metrics"][0]
    assert len(metric["comparisons"]) == 2
    assert metric["comparisons"][0]["status"] == "warning"
    assert metric["comparisons"][1]["status"] == "breached"
    assert metric["status"] == "breached"  # worst across treatments
    assert result["guardrail"]["status"] == "breached"
    assert result["guardrail"]["any_breached"] is True


def _create_guardrail_project(client: TestClient, guardrail: dict, *, alpha: float) -> str:
    """A binary primary experiment that declares one guardrail metric, for the endpoint path."""
    payload = {
        "project": {
            "project_name": "Guardrail route exp",
            "domain": "e-commerce",
            "product_type": "web app",
            "platform": "web",
            "market": "US",
            "project_description": "Testing the live guardrail read.",
        },
        "hypothesis": {
            "change_description": "faster checkout",
            "target_audience": "all users",
            "business_problem": "abandonment",
            "hypothesis_statement": "faster checkout lifts conversion",
            "what_to_validate": "conversion",
            "desired_result": "uplift",
        },
        "setup": {
            "experiment_type": "ab",
            "randomization_unit": "user",
            "traffic_split": [50, 50],
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "variants_count": 2,
            "inclusion_criteria": "all",
            "exclusion_criteria": "staff",
        },
        "metrics": {
            "primary_metric_name": "purchase",
            "metric_type": "binary",
            "baseline_value": 0.10,
            "mde_pct": 5,
            "alpha": alpha,
            "power": 0.8,
            "std_dev": None,
            "guardrail_metrics": [guardrail],
        },
        "constraints": {
            "seasonality_present": False,
            "active_campaigns_present": False,
            "returning_users_present": True,
            "interference_risk": "low",
            "technical_constraints": "none",
            "legal_or_ethics_constraints": "none",
            "known_risks": "none",
            "deadline_pressure": "low",
            "long_test_possible": True,
        },
        "additional_context": {"llm_context": ""},
    }
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 200, created.text
    return created.json()["id"]


@pytest.mark.parametrize("breach", [False, True])
def test_live_stats_route_collects_guardrail_aggregates_by_name(breach: bool) -> None:
    # End-to-end: a guardrail's outcomes ride the ordinary conversion stream under the guardrail's
    # name; the endpoint rolls them up per name and the live block reports the breach. This proves
    # routes/execution._compute_live_stats assembles guardrail_aggregates keyed by metric name.
    control_rate, treatment_rate = 2 / 41, 7 / 41
    # Keep the rational effect and variance intact until the floating-point z test.
    effect = (7 - 2) / 41
    margin_pct = 2.3456789
    margin = 0.05 * margin_pct / 100
    variance = (2 * (41 - 2) + 7 * (41 - 7)) / 41**3
    p = math.erfc((effect - margin) / math.sqrt(variance) / math.sqrt(2)) / 2
    alpha = math.nextafter(p, 1) if breach else p
    client = TestClient(create_app())
    project_id = _create_guardrail_project(
        client,
        {
            "name": "error_rate",
            "metric_type": "binary",
            "baseline_rate": 5.0,
            "direction": "increase_is_bad",
            "non_inferiority_margin_pct": margin_pct,
        },
        alpha=alpha,
    )

    control = [f"c{i}" for i in range(41)]
    treatment = [f"t{i}" for i in range(41)]
    exposures = [{"user_id": u, "variation_index": 0} for u in control]
    exposures += [{"user_id": u, "variation_index": 1} for u in treatment]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}
        ).status_code
        == 200
    )

    # Guardrail outcomes under the guardrail's own metric name.
    guardrail_events = [
        {"user_id": u, "metric": "error_rate", "value": 1.0} for u in control[:2]
    ]
    guardrail_events += [
        {"user_id": u, "metric": "error_rate", "value": 1.0} for u in treatment[:7]
    ]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": guardrail_events}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    block = response.json()["guardrail"]
    assert block["status"] == ("breached" if breach else "warning")
    assert block["any_breached"] is breach
    metric = block["metrics"][0]
    assert metric["name"] == "error_rate"
    comparison = metric["comparisons"][0]
    assert comparison["is_breached"] is breach
    assert comparison["alpha"] == alpha
    assert comparison["p_value"] == p
    assert comparison["control"]["point_estimate"] == control_rate
    assert comparison["treatment"]["point_estimate"] == treatment_rate
    assert comparison["effect"] == comparison["harm"] == effect
    assert comparison["margin"] == margin
    assert (comparison["harm_lower_bound"] > margin) == breach
    assert (comparison["harm_lower_bound"] == margin) == (p == alpha)
    decision = client.get(f"/api/v1/experiments/{project_id}/decision")
    assert decision.status_code == 200, decision.text
    assert ("guardrail_breach" in [item["code"] for item in decision.json()["blockers"]]) == breach


@pytest.mark.parametrize("split,treatment_errors,guardrail_status,verdict,blocker", [
    ([50, 50], 3, "warning", "keep_running", None),
    ([50, 50], 20, "breached", "no_ship", "guardrail_breach"),
    ([80, 20], 20, "breached", "no_ship", "srm_mismatch"),
])
def test_decision_route_guardrail_with_unevaluable_primary(
    tmp_path, monkeypatch, request, split, treatment_errors, guardrail_status, verdict, blocker
) -> None:
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "guardrail.sqlite3"))
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    design = _continuous_full_payload()
    design["setup"]["traffic_split"] = split
    design["metrics"]["guardrail_metrics"] = [_guardrail_metric("error_rate", baseline_rate=5)]
    with TestClient(create_app()) as client:
        project = client.post("/api/v1/projects", json=design)
        assert project.status_code == 200, project.text
        project_id = project.json()["id"]
        root = f"/api/v1/experiments/{project_id}"
        assert _post_exposures(client, project_id, count=80) == 200
        # The primary has no variation. Only the guardrail receives conversion events.
        events = [
            {"user_id": f"u{2 * user + arm}", "metric": "error_rate"}
            for arm, errors in enumerate((2, treatment_errors)) for user in range(errors)
        ]
        assert client.post(f"{root}/conversions", json={"conversions": events}).status_code == 200
        live = client.get(f"{root}/live-stats")
        assert live.status_code == 200, live.text
        stats = live.json()
        assert stats["comparisons"][0]["status"] == "insufficient_data"
        assert stats["comparisons"][0]["per_look_applicability"]["action"] != "block"
        assert stats["guardrail"]["status"] == guardrail_status
        assert stats["srm"]["is_srm"] == (blocker == "srm_mismatch")

        result = client.get(f"{root}/decision")
        assert result.status_code == 200, result.text
        decision = result.json()
        assert decision["verdict"] == verdict
        assert decision["decision_status"] == "not_evaluable"
        assert decision["evidence"]["winning_arms"] == []
        assert [item["code"] for item in decision["blockers"]] == ([blocker] if blocker else [])
        assert decision["confidence"] == ("high" if blocker == "guardrail_breach" else "low")
        reasons = [item["code"] for item in decision["reasons"]]
        assert ("guardrail_vetoed" in reasons) == (blocker == "guardrail_breach")
        if blocker == "guardrail_breach":
            assert decision["blockers"][0]["params"] == {"metric": "error_rate", "arms": [1]}


# --- holdout groups (F5) --------------------------------------------------------------


def _holdout_aggregates(
    exposed: int, converted: int, value_sum: float = 0.0, value_sq_sum: float = 0.0
) -> dict:
    """A held-back (variation_index = -1) rollup as repository.get_holdout_aggregates returns it."""
    return {
        "experiment_id": "e",
        "metric_name": "purchase",
        "holdout": {
            "exposed_users": exposed,
            "converted_users": converted,
            "value_sum": value_sum,
            "value_sq_sum": value_sq_sum,
        },
    }


def test_holdout_unavailable_when_no_holdout_ingested() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600))
    )
    block = result["holdout"]
    assert block["status"] == "unavailable"
    assert block["treated"] is None
    assert block["holdout"] is None
    assert "No holdout users" in block["note"]


def test_holdout_unavailable_for_ratio_metric() -> None:
    # A ratio metric has no single per-user outcome the pool reads -> holdout is not applicable.
    result = build_live_stats(
        "e",
        _ratio_design(),
        _aggregates(_arm(0, 100, 0), _arm(1, 100, 0)),
        holdout_aggregates=_holdout_aggregates(100, 10),
    )
    block = result["holdout"]
    assert block["status"] == "unavailable"
    assert "ratio metric" in block["note"]


def test_holdout_insufficient_when_holdout_too_small() -> None:
    # A single held-back user cannot form a variance, so the cumulative test cannot run yet. The
    # treated total still reflects the pooled treatment arms (control excluded).
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 5000, 500), _arm(1, 5000, 600)),
        holdout_aggregates=_holdout_aggregates(1, 0),
    )
    block = result["holdout"]
    assert block["status"] == "insufficient_data"
    assert block["holdout_users_total"] == 1
    assert block["treated_users_total"] == 5000  # arm 1 only; the control arm is not "treated"


def test_holdout_ok_binary_pools_treated_arms_excluding_control() -> None:
    # Two treatment arms fold into one treated pool (control arm 0 excluded); the pool is compared
    # against the held-back holdout group. Treated 700/6000 (=300+400 over 3000+3000); holdout 50/2000.
    design = _binary_design()
    design["setup"]["variants_count"] = 3
    design["setup"]["traffic_split"] = [34, 33, 33]
    result = build_live_stats(
        "e",
        design,
        _aggregates(_arm(0, 3000, 600), _arm(1, 3000, 300), _arm(2, 3000, 400)),
        holdout_aggregates=_holdout_aggregates(2000, 50),
    )
    block = result["holdout"]
    assert block["status"] == "ok"
    assert block["treated_users_total"] == 6000  # arms 1 + 2 pooled; control (arm 0) excluded
    assert block["holdout_users_total"] == 2000
    assert block["treated"]["label"] == "treated"
    assert block["treated"]["exposed_users"] == 6000
    assert block["treated"]["converted_users"] == 700  # 300 + 400 (control's 600 not pooled)
    assert block["treated"]["conversion_rate"] == pytest.approx(700 / 6000, abs=1e-6)
    assert block["holdout"]["label"] == "holdout"
    assert block["holdout"]["conversion_rate"] == pytest.approx(50 / 2000)
    # observed_effect is in percentage points for a binary metric (rate difference × 100).
    assert block["analysis"]["observed_effect"] == pytest.approx((700 / 6000 - 50 / 2000) * 100, abs=1e-3)
    assert block["analysis"]["is_significant"] is True  # large positive cumulative effect
    assert block["probability_treated_beats_holdout"] is not None
    assert block["always_valid"]["status"] == "ok"


def test_holdout_ok_continuous_cumulative_effect() -> None:
    # Continuous primary: pooled treated mean 48 vs holdout mean 45 -> +3 cumulative effect.
    treated = _arm(1, 4000, 0, value_sum=192000.0, value_sq_sum=9791856.0)  # mean 48, var 144
    control = _arm(0, 4000, 0, value_sum=180000.0, value_sq_sum=9215856.0)  # excluded from the pool
    result = build_live_stats(
        "e",
        _continuous_design(),
        _aggregates(control, treated),
        holdout_aggregates=_holdout_aggregates(2000, 0, value_sum=90000.0, value_sq_sum=4337856.0),
    )
    block = result["holdout"]
    assert block["status"] == "ok"
    assert block["treated"]["mean"] == pytest.approx(48.0, abs=1e-6)
    assert block["holdout"]["mean"] == pytest.approx(45.0, abs=1e-6)
    assert block["treated"]["std"] is not None  # continuous arms carry mean/std, not a rate
    assert block["analysis"]["observed_effect"] == pytest.approx(3.0, abs=1e-6)
    assert block["analysis"]["is_significant"] is True
    assert block["always_valid"]["status"] == "ok"


def test_live_primary_and_holdout_retain_rare_conversion_rates() -> None:
    n = 10_000_000
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, n, 1), _arm(1, n, 2)),
        holdout_aggregates=_holdout_aggregates(n, 3),
    )
    comparison = result["comparisons"][0]
    holdout = result["holdout"]
    assert [comparison["control"]["conversion_rate"], comparison["treatment"]["conversion_rate"]] == [1 / n, 2 / n]
    assert [holdout["holdout"]["conversion_rate"], holdout["treated"]["conversion_rate"]] == [3 / n, 2 / n]


@pytest.mark.parametrize("count_failures", [False, True], ids=["rare-success", "rare-failure"])
def test_live_binary_anytime_inference_preserves_rare_outcomes(count_failures: bool) -> None:
    n = 2**59
    control_n, holdout_n = n // 2, n // 4
    control, treatment, holdout = (control_n - 16, n, holdout_n - 2) if count_failures else (16, 0, 2)
    design = _binary_design()
    # Set tau from the planned MDE so both outcome codings use the same mixture.
    design["metrics"]["mde_pct"] = 16 / n * 100 / design["metrics"]["baseline_value"]
    result = build_live_stats(
        "e", design, _aggregates(_arm(0, control_n, control), _arm(1, n, treatment)),
        holdout_aggregates=_holdout_aggregates(holdout_n, holdout),
    )
    tau_sq = (16 / n) ** 2
    for comparison, size, count in (
        (result["comparisons"][0], control_n, 16), (result["holdout"], holdout_n, 2),
    ):
        effect = count / size if count_failures else -count / size
        variance = count * (size - count) / size**3
        ratio = tau_sq / variance
        p_value = min(1.0, math.sqrt(1 + ratio) * math.exp(-effect**2 / (2 * variance) * ratio / (1 + ratio)))
        radius = math.sqrt(2 * variance * (1 + 1 / ratio) * (math.log(20) + math.log1p(ratio) / 2))
        block = comparison["always_valid"]
        assert block["status"] == "ok"
        assert block["always_valid_p_value"] == pytest.approx(p_value, rel=1e-12, abs=0)
        assert block["is_significant"] == (p_value < 0.05)
        assert (block["ci_sequence_lower"], block["ci_sequence_upper"]) == pytest.approx(
            (effect - radius, effect + radius), rel=1e-12, abs=0,
        )


def test_live_primary_and_holdout_retain_small_continuous_moments() -> None:
    # Three values per arm: [0, 1, 2], [1, 2, 3], [2, 3, 4] in the chosen units.
    unit = 1e-8
    result = build_live_stats(
        "e", _continuous_design(),
        _aggregates(_arm(0, 3, 2, 3 * unit, 5 * unit**2), _arm(1, 3, 3, 6 * unit, 14 * unit**2)),
        holdout_aggregates=_holdout_aggregates(3, 3, 9 * unit, 29 * unit**2),
    )
    comparison = result["comparisons"][0]
    holdout = result["holdout"]
    for arm, mean in (
        (comparison["control"], unit), (comparison["treatment"], 2 * unit),
        (holdout["holdout"], 3 * unit), (holdout["treated"], 2 * unit),
    ):
        assert arm["mean"] == pytest.approx(mean, rel=1e-12, abs=0)
        assert arm["std"] == pytest.approx(unit, rel=1e-12, abs=0)


def test_binary_holdout_probability_matches_posterior_for_identical_comparisons() -> None:
    result = build_live_stats(
        "e", _binary_design(), _aggregates(_arm(0, 3, 1), _arm(1, 3, 2)),
        holdout_aggregates=_holdout_aggregates(3, 1),
    )
    # Integrating Beta(3, 2) against the CDF of Beta(2, 3) gives 53/70.
    probability = result["holdout"]["probability_treated_beats_holdout"]
    assert probability == pytest.approx(53 / 70, abs=1e-12)
    assert probability == result["comparisons"][0]["probability_treatment_beats_control"]


def test_holdout_continuous_large_mean_stable_centered_e2e() -> None:
    """Holdout continuous needs stable holdout SS and parallel-axis treated pooling."""
    mean = 1e9
    offsets = [-2.0, -1.0, 0.0, 1.0, 2.0]
    repo = _repo()
    exp = _project(repo)
    design = _continuous_design()
    design["setup"]["variants_count"] = 3
    design["setup"]["traffic_split"] = [34, 33, 33]

    exposures: list[dict] = []
    conversions: list[dict] = []
    # Control is present but excluded from the cumulative treated pool.
    for i, delta in enumerate(offsets):
        uid = f"c_u{i}"
        exposures.append({"user_id": uid, "variation_index": 0})
        conversions.append({"user_id": uid, "metric": "aov", "value": mean + delta})
    for arm, arm_mean in ((1, mean + 3.0), (2, mean + 7.0)):
        for i, delta in enumerate(offsets):
            uid = f"a{arm}_u{i}"
            exposures.append({"user_id": uid, "variation_index": arm})
            conversions.append({"user_id": uid, "metric": "aov", "value": arm_mean + delta})

    holdout_users = [f"h_u{i}" for i in range(len(offsets))]
    repo.record_exposures(exp, exposures)
    assert repo.record_holdout(exp, [{"user_id": user} for user in holdout_users])[
        "recorded"
    ] == len(holdout_users)
    for i, delta in enumerate(offsets):
        conversions.append(
            {"user_id": holdout_users[i], "metric": "aov", "value": mean + delta}
        )
    repo.record_conversions(exp, conversions)

    holdout_agg = repo.get_holdout_aggregates(exp, "aov")
    assert holdout_agg is not None
    holdout = holdout_agg["holdout"]
    assert holdout["exposed_users"] == 5
    assert "value_sq_sum" in holdout  # Raw aggregate key preserved.
    assert "value_centered_ss" in holdout
    assert holdout["value_centered_ss"] == pytest.approx(10.0, abs=1e-6)
    raw_holdout_ss = holdout["value_sq_sum"] - 5 * (holdout["value_sum"] / 5) ** 2
    assert abs(raw_holdout_ss) < 1.0

    analysis = repo.get_experiment_analysis_aggregates(exp, "aov")
    assert analysis is not None
    by_index = {arm["variation_index"]: arm for arm in analysis["variations"]}
    assert by_index[1]["value_centered_ss"] == pytest.approx(10.0, abs=1e-6)
    assert by_index[2]["value_centered_ss"] == pytest.approx(10.0, abs=1e-6)

    result = build_live_stats(exp, design, analysis, holdout_aggregates=holdout_agg)
    block = result["holdout"]
    assert block["status"] == "ok"
    assert block["treated_users_total"] == 10
    assert block["holdout_users_total"] == 5
    assert block["treated"]["mean"] == pytest.approx(mean + 5.0, rel=0, abs=1e-3)
    assert block["holdout"]["mean"] == pytest.approx(mean, rel=0, abs=1e-3)
    assert block["treated"]["std"] == pytest.approx(math.sqrt(60.0 / 9.0), abs=1e-4)
    assert block["holdout"]["std"] == pytest.approx(math.sqrt(2.5), abs=1e-4)
    assert block["analysis"] is not None
    assert block["analysis"]["observed_effect"] == pytest.approx(5.0, abs=1e-3)


def test_live_stats_route_collects_holdout_aggregates() -> None:
    # End-to-end: held-back users are ingested via POST /holdout (variation_index = -1 exposures), the
    # treated arm via /exposures, and outcomes for both ride the ordinary /conversions stream under the
    # primary metric. The endpoint rolls up the holdout tail and the block reports the cumulative
    # treated-vs-holdout effect — proving routes/execution._compute_live_stats wires get_holdout_aggregates.
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    control = [f"c{i}" for i in range(100)]
    treatment = [f"t{i}" for i in range(100)]
    held_back = [f"h{i}" for i in range(100)]
    exposures = [{"user_id": u, "variation_index": 0} for u in control]
    exposures += [{"user_id": u, "variation_index": 1} for u in treatment]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/holdout",
            json={"holdout": [{"user_id": u} for u in held_back]},
        ).status_code
        == 200
    )

    # Primary outcomes: treated 30/100, holdout 8/100 (control 10/100 is not part of the holdout read).
    conversions = [{"user_id": u, "metric": "purchase"} for u in control[:10]]
    conversions += [{"user_id": u, "metric": "purchase"} for u in treatment[:30]]
    conversions += [{"user_id": u, "metric": "purchase"} for u in held_back[:8]]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": conversions}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    block = response.json()["holdout"]
    assert block["status"] == "ok"
    assert block["treated_users_total"] == 100  # treatment arm only; control excluded
    assert block["holdout_users_total"] == 100
    assert block["treated"]["conversion_rate"] == pytest.approx(0.30)
    assert block["holdout"]["conversion_rate"] == pytest.approx(0.08)
    # observed_effect is in percentage points for a binary metric (0.30 − 0.08 = 0.22 → 22.0).
    assert block["analysis"]["observed_effect"] == pytest.approx(22.0, abs=1e-3)
    assert block["analysis"]["is_significant"] is True
    # The holdout tail never inflates the primary arms: exposures_total counts only vi >= 0.
    assert response.json()["exposures_total"] == 200


def test_live_stats_event_timing_unavailable_without_summary() -> None:
    # No event-timing summary supplied -> the block is "unavailable" (never fabricated).
    result = build_live_stats("e", _binary_design(), _aggregates(_arm(0, 100, 10), _arm(1, 100, 12)))
    assert result["event_timing"]["status"] == "unavailable"
    assert result["event_timing"]["late"] is None


def test_live_stats_route_reports_event_timing() -> None:
    # End-to-end (P4.2): conversions ingested with client event times are classified relative to each
    # user's exposure and the /live-stats event_timing block reports the late / out-of-order counts,
    # proving routes/execution._compute_live_stats wires get_event_timing_summary.
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    exposures = [
        {"user_id": "u1", "variation_index": 0, "occurred_at": "2026-05-01T12:00:00+00:00"},
        {"user_id": "u2", "variation_index": 1, "occurred_at": "2026-05-01T12:00:00+00:00"},
        {"user_id": "u3", "variation_index": 0, "occurred_at": "2026-05-10T12:00:00+00:00"},
    ]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}
        ).status_code
        == 200
    )
    conversions = [
        {"user_id": "u1", "metric": "purchase", "occurred_at": "2026-05-02T12:00:00+00:00"},  # in-window
        {"user_id": "u2", "metric": "purchase", "occurred_at": "2026-05-20T12:00:00+00:00"},  # late (+19d)
        {"user_id": "u3", "metric": "purchase", "occurred_at": "2026-05-08T12:00:00+00:00"},  # out-of-order
    ]
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions", json={"conversions": conversions}
        ).status_code
        == 200
    )

    response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 200, response.text
    block = response.json()["event_timing"]
    assert block["status"] == "ok"
    assert block["horizon_days"] == 14.0
    assert block["in_window"] == 1
    assert block["late"] == 1
    assert block["out_of_order"] == 1
    assert block["total"] == 3


def test_live_stats_identity_resolution_inactive_without_summary() -> None:
    # No identity-resolution summary supplied -> the block is "inactive" (hidden by the frontend).
    result = build_live_stats("e", _binary_design(), _aggregates(_arm(0, 100, 10), _arm(1, 100, 12)))
    assert result["identity_resolution"]["status"] == "inactive"
    assert result["identity_resolution"]["linked_identities"] == 0
    assert result["identity_resolution"]["merged_users"] is None


def test_live_stats_identity_resolution_block_active() -> None:
    # A non-empty summary surfaces the active indicator with its counts.
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 100, 10), _arm(1, 100, 12)),
        identity_resolution_summary={
            "experiment_id": "e",
            "linked_identities": 3,
            "canonicalized_events": 5,
            "merged_users": 2,
        },
    )
    block = result["identity_resolution"]
    assert block["status"] == "active"
    assert block["linked_identities"] == 3
    assert block["canonicalized_events"] == 5
    assert block["merged_users"] == 2


def test_live_stats_route_reports_identity_resolution() -> None:
    # End-to-end (P4.3): a user exposed under an anonymous id who converts under their canonical id is
    # attributed to the exposed arm once the link is ingested, and the /live-stats identity_resolution
    # block reports the active resolution — proving routes/execution wires the resolution + summary.
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    # 'anon' is exposed to the treatment arm; the conversion arrives under the logged-in id 'user'.
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exposures",
            json={"exposures": [{"user_id": "anon", "variation_index": 1}]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/conversions",
            json={"conversions": [{"user_id": "user", "metric": "purchase"}]},
        ).status_code
        == 200
    )

    # Before the link: the conversion is orphaned and the block is inactive.
    before = client.get(f"/api/v1/experiments/{project_id}/live-stats").json()
    assert before["identity_resolution"]["status"] == "inactive"

    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/identities",
            json={"identities": [{"anonymous_id": "anon", "canonical_id": "user"}]},
        ).status_code
        == 200
    )

    after = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert after.status_code == 200, after.text
    body = after.json()
    block = body["identity_resolution"]
    assert block["status"] == "active"
    assert block["linked_identities"] == 1
    assert block["canonicalized_events"] == 1  # the anonymous exposure was re-attributed
    assert block["merged_users"] == 1
    # The conversion (ingested under the canonical id) is now attributed to the exposed arm — the
    # treatment comparison reports one converted user (attribution itself is covered in depth by the
    # repository tests; this proves routes/execution wires the resolution into the live read).
    treatment = next(c for c in body["comparisons"] if c["treatment_index"] == 1)
    assert treatment["treatment"]["converted_users"] == 1


def test_live_stats_exclusion_inactive_without_summary() -> None:
    # No exclusion summary supplied -> the block is "inactive" (hidden by the frontend).
    result = build_live_stats("e", _binary_design(), _aggregates(_arm(0, 100, 10), _arm(1, 100, 12)))
    assert result["exclusions"]["status"] == "inactive"
    assert result["exclusions"]["total_filtered"] == 0
    assert result["exclusions"]["manual_filtered"] is None


def test_live_stats_exclusion_block_active() -> None:
    # A non-empty summary surfaces the active indicator with its per-reason split.
    result = build_live_stats(
        "e",
        _binary_design(),
        _aggregates(_arm(0, 100, 10), _arm(1, 100, 12)),
        exclusion_summary={
            "experiment_id": "e",
            "total_filtered": 5,
            "manual_filtered": 2,
            "rate_spike_filtered": 3,
        },
    )
    block = result["exclusions"]
    assert block["status"] == "active"
    assert block["total_filtered"] == 5
    assert block["manual_filtered"] == 2
    assert block["rate_spike_filtered"] == 3


def test_live_stats_route_reports_exclusions() -> None:
    # End-to-end (P4.4): a manually excluded user is dropped from the rollup and the /live-stats
    # exclusions block reports the filter — proving routes/execution wires the exclusion + summary.
    client = TestClient(create_app())
    project_id = _create_binary_project(client)

    exposures = [
        {"user_id": "keep", "variation_index": 1},
        {"user_id": "drop", "variation_index": 1},
    ]
    assert (
        client.post(f"/api/v1/experiments/{project_id}/exposures", json={"exposures": exposures}).status_code
        == 200
    )
    # Before any exclusion the block is inactive.
    before = client.get(f"/api/v1/experiments/{project_id}/live-stats").json()
    assert before["exclusions"]["status"] == "inactive"

    assert (
        client.post(
            f"/api/v1/experiments/{project_id}/exclusions",
            json={"exclusions": [{"user_id": "drop", "exclusion_reason": "known_bot"}]},
        ).status_code
        == 200
    )

    after = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert after.status_code == 200, after.text
    body = after.json()
    block = body["exclusions"]
    assert block["status"] == "active"
    assert block["total_filtered"] == 1
    assert block["manual_filtered"] == 1
    assert block["rate_spike_filtered"] == 0
    # The excluded user is gone from the treatment arm's exposed count.
    treatment = next(c for c in body["comparisons"] if c["treatment_index"] == 1)
    assert treatment["treatment"]["exposed_users"] == 1
