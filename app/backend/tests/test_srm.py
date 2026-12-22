import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.main import create_app
from app.backend.app.stats.srm import chi_square_cdf, chi_square_srm


def test_chi_square_srm_matches_known_reference() -> None:
    chi_square, p_value, is_srm = chi_square_srm(
        observed_counts=[4800, 5200],
        expected_fractions=[0.5, 0.5],
    )

    assert round(chi_square, 4) == 16.0
    assert abs(p_value - 0.0000633) < 0.00001
    assert is_srm is True


def test_chi_square_cdf_matches_known_threshold() -> None:
    p_value = 1 - chi_square_cdf(3.841, 1)

    assert abs(p_value - 0.05) < 0.001


def test_calculate_endpoint_flags_srm_warning_when_actual_counts_are_provided() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "actual_counts": [4800, 5200],
        },
    )

    assert response.status_code == 200
    codes = {warning["code"] for warning in response.json()["warnings"]}
    assert "SRM_DETECTED" in codes


def test_no_srm_equal_split() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [5000, 5000],
            "expected_fractions": [0.5, 0.5],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_srm"] is False
    assert data["p_value"] > 0.001


def test_srm_detected_skewed() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [4800, 5200],
            "expected_fractions": [0.5, 0.5],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_srm"] is True
    assert data["p_value"] < 0.001


def test_srm_check_accepts_zero_variant_as_extreme_srm() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [0, 10000],
            "expected_fractions": [0.5, 0.5],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_srm"] is True
    assert data["p_value"] < 0.001


def test_srm_check_rejects_all_zero_counts() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [0, 0],
            "expected_fractions": [0.5, 0.5],
        },
    )

    assert response.status_code == 422


def test_calculate_endpoint_flags_srm_when_a_variant_has_zero_traffic() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/calculate",
        json={
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
            "actual_counts": [0, 10000],
        },
    )

    assert response.status_code == 200
    codes = {warning["code"] for warning in response.json()["warnings"]}
    assert "SRM_DETECTED" in codes


def test_srm_three_variants() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [3300, 3300, 3400],
            "expected_fractions": [0.333, 0.333, 0.334],
        },
    )

    assert response.status_code == 200
    assert response.json()["is_srm"] is False


@pytest.mark.parametrize("fractions", [[0.333] * 3, [0.495] * 2, [0.505] * 2])
def test_srm_check_normalizes_rounded_fractions(fractions: list[float]) -> None:
    counts = [100] * len(fractions)
    response = TestClient(create_app()).post(
        "/api/v1/srm-check", json={"observed_counts": counts, "expected_fractions": fractions}
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["expected_counts"] == pytest.approx(counts, abs=1e-12)
    assert data["chi_square"] == pytest.approx(0, abs=1e-25)
    assert data["p_value"] == 1
    assert data["is_srm"] is False


def test_srm_check_preserves_small_expected_count() -> None:
    response = TestClient(create_app()).post(
        "/api/v1/srm-check",
        json={"observed_counts": [0, 1], "expected_fractions": [0.00001, 0.99999]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["expected_counts"] == [0.00001, 0.99999]


@pytest.mark.parametrize("fractions", [[0, 1], [0.49, 0.499], [0.51, 0.501]])
def test_srm_check_validates_expected_fractions(fractions: list[float]) -> None:
    response = TestClient(create_app()).post(
        "/api/v1/srm-check", json={"observed_counts": [1, 1], "expected_fractions": fractions}
    )
    assert response.status_code == 422


def test_srm_fractions_must_sum_to_one() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [5000, 5000],
            "expected_fractions": [0.6, 0.6],
        },
    )

    assert response.status_code == 422


def test_srm_mismatched_lengths() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/srm-check",
        json={
            "observed_counts": [5000, 5000, 5000],
            "expected_fractions": [0.5, 0.5],
        },
    )

    assert response.status_code == 422


def test_chi_square_srm_rejects_unnormalized_fractions() -> None:
    # The pure function enforces its own contract (the API request schema and the live path
    # normalize upstream, so this is defense-in-depth against direct misuse).
    with pytest.raises(ValueError):
        chi_square_srm(observed_counts=[50, 50], expected_fractions=[0.5, 0.4])


def test_chi_square_srm_rejects_nonpositive_fraction() -> None:
    with pytest.raises(ValueError):
        chi_square_srm(observed_counts=[50, 50], expected_fractions=[1.0, 0.0])
