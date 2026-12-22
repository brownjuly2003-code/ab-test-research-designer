"""Welch intervals at the smallest positive live significance level."""

import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.main import create_app
from app.backend.app.repository import ProjectRepository
from app.backend.app.schemas.api import LiveStatsResponse
from app.backend.app.services.live_stats_service import build_live_stats
from app.backend.app.services.results.continuous import _continuous_t_response

_METRICS = {"primary_metric_name": "value", "metric_type": "continuous", "alpha": math.ulp(0.0)}
_RANGE_ERROR = "Welch confidence interval exceeds the finite numeric range"


@pytest.mark.parametrize("statistic, df", [
    # df=2: p = 1/t² + O(t^-4), with 1/t² exactly the smallest subnormal.
    (2.0**537, 2),
    # df=4: p = 6/t⁴ + O(t^-6), or 0.6144 times the smallest subnormal here.
    (-1.25 * 2.0**269, 4),
    # The normal limit gives erfc(38.48/sqrt(2)), also rounding to the minimum.
    (38.48, 1e6),
])
def test_welch_retains_smallest_two_sided_p_value(statistic: float, df: float) -> None:
    alpha = math.ulp(0.0)
    result = _continuous_t_response(
        control_mean=0, treatment_mean=statistic, standard_error=1,
        degrees_of_freedom=df, alpha=alpha,
    )
    assert result.p_value == alpha
    assert result.is_significant is False


def test_welch_interval_at_nearby_p_value_with_underflowed_density() -> None:
    # df=2 critical at this alpha is 1/sqrt(alpha) to float precision.
    alpha = 1e-300
    statistic = (1 + 2e-9) / math.sqrt(alpha)
    result = _continuous_t_response(
        control_mean=0, treatment_mean=statistic, standard_error=1,
        degrees_of_freedom=2, alpha=alpha,
    )
    assert result.is_significant is True
    assert result.ci_lower == pytest.approx(statistic - 1 / math.sqrt(alpha), rel=1e-4)


def _live_stats(scale: float) -> dict:
    # Two observations (-spread, +spread) in each arm. The variance ratio is
    # 1e-20, so Welch's df rounds to 1, where the distribution is Cauchy.
    variations = [
        {
            "variation_index": index,
            "exposed_users": 2,
            "converted_users": 2,
            "value_sum": 0.0,
            "value_sq_sum": 2 * spread**2,
            "value_centered_ss": 2 * spread**2,
        }
        for index, spread in enumerate((scale, scale * 1e-10))
    ]
    return build_live_stats("e", {"metrics": _METRICS}, {"variations": variations})


def test_live_welch_interval_scales_heavy_tail_before_rounding() -> None:
    scale = 1e-100
    serialized = LiveStatsResponse.model_validate(_live_stats(scale)).model_dump_json()
    comparison = LiveStatsResponse.model_validate_json(serialized).comparisons[0]
    analysis = comparison.analysis

    assert comparison.status == "ok"
    assert analysis is not None
    assert analysis.observed_effect == 0.0
    assert analysis.p_value == 1.0
    assert analysis.is_significant is False
    # The Cauchy critical value is cot(pi*alpha/2). The small-angle
    # approximation is exact at float precision, and SE rounds to scale.
    half_width = (2 / math.pi) * (scale / math.ulp(0.0))
    assert analysis.ci_lower == pytest.approx(-half_width, rel=1e-12)
    assert analysis.ci_upper == pytest.approx(half_width, rel=1e-12)


def test_live_welch_rejects_unrepresentable_interval() -> None:
    with pytest.raises(ValueError, match=_RANGE_ERROR):
        _live_stats(1.0)


def test_live_stats_route_reports_welch_interval_overflow_as_bad_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest,
) -> None:
    db_path = str(tmp_path / "welch.sqlite3")
    monkeypatch.setenv("AB_DB_PATH", db_path)
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    repository = ProjectRepository(db_path)
    project = repository.create_project({"project": {"project_name": "Welch"}, "metrics": _METRICS})
    project_id = project["id"]
    observations = [(0, -1.0), (0, 1.0), (1, -1e-10), (1, 1e-10)]
    repository.record_exposures(project_id, [
        {"user_id": str(index), "variation_index": arm}
        for index, (arm, _) in enumerate(observations)
    ])
    repository.record_conversions(project_id, [
        {"user_id": str(index), "metric": "value", "value": value}
        for index, (_, value) in enumerate(observations)
    ])

    with TestClient(create_app()) as client:
        response = client.get(f"/api/v1/experiments/{project_id}/live-stats")
    assert response.status_code == 400
    assert response.json()["detail"] == _RANGE_ERROR
