from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from app.backend.app.i18n import Language, resolve_language, translate


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "en"),
        ("  ", "en"),
        (";", "en"),
        (", ; ; , fr-CA;;, ", "fr"),
        (";ru, fr;q=0.3", "fr"),
        ("ru;q=0", "en"),
        ("ru;q=0, fr;q=0.3", "fr"),
        ("ru;q=-0.1, fr;q=0.3", "fr"),
        ("ru;q=1.1, fr;q=0.3", "fr"),
        ("ru;q=Infinity, fr;q=0.3", "fr"),
        ("ru;q=NaN, fr;q=0.3", "fr"),
        ("ru;q=invalid, fr;q=0.3", "fr"),
        ("ru;q=0_1, fr;q=0.3", "fr"),
        ("ru;q=1e0, fr;q=0.3", "fr"),
        ("ru;q=0.9999, fr;q=0.3", "fr"),
        ("ru;q=.8, fr;q=0.3", "ru"),
        ("ru;q=0.3;q=0.9, fr;q=0.5", "fr"),
        ("ru;q, fr;q=0.3", "fr"),
        ("ru;q=, fr;q=0.3", "fr"),
        ("ru;Q=0.2,fr;q=0.9", "fr"),
        ("ru; q = 0.2, fr;q=0.9", "fr"),
        ("fr;q=0.5, ru;q=0.5", "fr"),
        ("RU_RU;q=0.8, fr-CA;q=0.2", "ru"),
        ("ja-JP, zh-Hant-TW;q=0.3", "zh"),
        ("ja-JP, *;q=0.8", "en"),
    ],
)
def test_resolve_language(header: str | None, expected: Language) -> None:
    assert resolve_language(header) == expected


@pytest.mark.parametrize(("header", "expected"), [(";", "en"), ("ru;q=0", "en"), ("ru-RU", "ru")])
def test_results_validation_uses_negotiated_language(
    header: str, expected: Language, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "projects.sqlite3"
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.setenv("AB_DB_PATH", str(db_path))
    monkeypatch.setenv("AB_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    get_settings.cache_clear()
    try:
        from app.backend.app.main import create_app

        with TestClient(create_app(), raise_server_exceptions=False) as client:
            response = client.post(
                "/api/v1/results",
                headers={"Accept-Language": header},
                json={
                    "metric_type": "binary",
                    "binary": {
                        "control_users": 2,
                        "control_conversions": 3,
                        "treatment_users": 2,
                        "treatment_conversions": 1,
                    },
                },
            )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 422
    expected_message = translate("errors.schemas.control_conversions_exceed_users", language=expected)
    assert response.json()["detail"][0]["msg"] == f"Value error, {expected_message}"
