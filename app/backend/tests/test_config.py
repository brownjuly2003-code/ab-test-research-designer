import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.config import get_settings


def test_settings_reject_invalid_port(monkeypatch) -> None:
    monkeypatch.setenv("AB_PORT", "99999")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_PORT must be between 1 and 65535"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_invalid_llm_attempts(monkeypatch) -> None:
    monkeypatch.setenv("AB_LLM_MAX_ATTEMPTS", "0")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_LLM_MAX_ATTEMPTS must be at least 1"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_invalid_sqlite_journal_mode(monkeypatch) -> None:
    monkeypatch.setenv("AB_SQLITE_JOURNAL_MODE", "BROKEN")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_SQLITE_JOURNAL_MODE must be one of"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_invalid_log_format(monkeypatch) -> None:
    monkeypatch.setenv("AB_LOG_FORMAT", "yaml")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_LOG_FORMAT must be one of plain, json"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_too_short_api_token(monkeypatch) -> None:
    monkeypatch.setenv("AB_API_TOKEN", "short")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_API_TOKEN must be at least 8 characters when configured"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_too_short_readonly_api_token(monkeypatch) -> None:
    monkeypatch.setenv("AB_READONLY_API_TOKEN", "short")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_READONLY_API_TOKEN must be at least 8 characters when configured"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_too_short_admin_token(monkeypatch) -> None:
    monkeypatch.setenv("AB_ADMIN_TOKEN", "short")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_ADMIN_TOKEN must be at least 8 characters when configured"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_too_short_workspace_signing_key(monkeypatch) -> None:
    monkeypatch.setenv("AB_WORKSPACE_SIGNING_KEY", "too-short-key")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_WORKSPACE_SIGNING_KEY must be at least 16 characters when configured"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_invalid_rate_limit_toggle(monkeypatch) -> None:
    monkeypatch.setenv("AB_RATE_LIMIT_ENABLED", "sometimes")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_RATE_LIMIT_ENABLED must be a boolean"):
        get_settings()

    get_settings.cache_clear()


def test_settings_reject_workspace_body_limit_smaller_than_general_limit(monkeypatch) -> None:
    monkeypatch.setenv("AB_MAX_REQUEST_BODY_BYTES", "4096")
    monkeypatch.setenv("AB_MAX_WORKSPACE_BODY_BYTES", "2048")
    get_settings.cache_clear()

    with pytest.raises(
        ValueError,
        match="AB_MAX_WORKSPACE_BODY_BYTES must be greater than or equal to AB_MAX_REQUEST_BODY_BYTES",
    ):
        get_settings()

    get_settings.cache_clear()


def test_settings_support_database_url_and_pool_size(monkeypatch) -> None:
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")
    monkeypatch.setenv("AB_DB_POOL_SIZE", "12")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.database_url == "postgresql://postgres:postgres@localhost:5432/abtest"
    assert settings.db_pool_size == 12

    get_settings.cache_clear()


def test_settings_production_requires_postgres(monkeypatch) -> None:
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_ENV=production requires a PostgreSQL"):
        get_settings()

    get_settings.cache_clear()


def test_settings_production_alias_is_case_insensitive(monkeypatch) -> None:
    monkeypatch.setenv("AB_ENV", "PROD")
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_ENV=production requires a PostgreSQL"):
        get_settings()

    get_settings.cache_clear()


def test_settings_production_with_postgres_is_allowed(monkeypatch) -> None:
    # I-02 (docs/specs/production-auth.md): production also demands auth material,
    # so the allowed case carries a write token.
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")
    monkeypatch.setenv("AB_API_TOKEN", "w" * 24)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.is_production is True
    assert settings.uses_postgres is True

    get_settings.cache_clear()


SHARED_TOKEN_ENV_NAMES = ("AB_API_TOKEN", "AB_READONLY_API_TOKEN", "AB_ADMIN_TOKEN")


def _clear_shared_tokens(monkeypatch) -> None:
    for token_name in SHARED_TOKEN_ENV_NAMES:
        monkeypatch.delenv(token_name, raising=False)


def test_settings_production_rejects_short_shared_tokens(monkeypatch) -> None:
    """8 characters is a typo guard, not a strength floor: production demands 24."""
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")

    for token_name in SHARED_TOKEN_ENV_NAMES:
        _clear_shared_tokens(monkeypatch)
        monkeypatch.setenv(token_name, "changeme1")  # 9 chars: fine locally, too short in production
        get_settings.cache_clear()

        with pytest.raises(ValueError, match=f"{token_name} must be at least 24 characters when configured"):
            get_settings()

    get_settings.cache_clear()


def test_settings_production_accepts_long_shared_tokens(monkeypatch) -> None:
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")
    _clear_shared_tokens(monkeypatch)
    monkeypatch.setenv("AB_API_TOKEN", "w" * 24)
    monkeypatch.setenv("AB_ADMIN_TOKEN", "a" * 24)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.api_token == "w" * 24
    assert settings.admin_token == "a" * 24


def _production_auth_env(monkeypatch, **env: str) -> None:
    """Production configuration with PostgreSQL and no ambient auth material (I-02 R1 baseline)."""
    monkeypatch.setenv("AB_ENV", "production")
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/abtest")
    for name in (
        "AB_API_TOKEN",
        "AB_READONLY_API_TOKEN",
        "AB_ADMIN_TOKEN",
        "AB_PUBLIC_DEMO",
        "AB_API_KEYS_ONLY",
        "AB_ALLOW_INSECURE_PRODUCTION",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


PRODUCTION_AUTH_MATERIAL_MESSAGE = (
    "AB_ENV=production requires auth material: set AB_API_TOKEN, or AB_ADMIN_TOKEN, or "
    "AB_API_KEYS_ONLY=true (database API keys only), or AB_ALLOW_INSECURE_PRODUCTION=true "
    "(which leaves mutations open). AB_READONLY_API_TOKEN and AB_PUBLIC_DEMO do not count. "
    "See docs/PRODUCTION.md."
)


def test_production_requires_token_without_auth_material(monkeypatch) -> None:
    """I-02 R1: tokenless production is a configuration error, not just a startup one."""
    _production_auth_env(monkeypatch)
    get_settings.cache_clear()

    with pytest.raises(ValueError) as exc_info:
        get_settings()

    # Names the variables it would accept; never echoes a configured value.
    assert str(exc_info.value) == PRODUCTION_AUTH_MATERIAL_MESSAGE

    get_settings.cache_clear()


def test_production_requires_token_get_settings_command_raises(monkeypatch) -> None:
    """The plan's acceptance command: a fresh interpreter fails inside get_settings() itself.

    The subprocess inherits this process's (monkeypatched) environment, so no value is
    ever echoed into the assertion.
    """
    _production_auth_env(monkeypatch)

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.backend.app.config import get_settings; get_settings()",
        ],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[3]),
        timeout=120,
        check=False,
    )

    assert result.returncode != 0
    assert "ValueError" in result.stderr
    assert PRODUCTION_AUTH_MATERIAL_MESSAGE in result.stderr


@pytest.mark.parametrize(
    "bootstrap",
    [
        {"AB_API_TOKEN": "w" * 24},
        {"AB_ADMIN_TOKEN": "a" * 24},
        {"AB_API_KEYS_ONLY": "true"},
        {"AB_ALLOW_INSECURE_PRODUCTION": "true"},
    ],
)
def test_production_requires_token_accepts_each_declared_bootstrap(
    monkeypatch, bootstrap: dict[str, str]
) -> None:
    """I-02 R1: each of the four declarations is auth material enough to configure."""
    _production_auth_env(monkeypatch, **bootstrap)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.is_production is True
    assert settings.api_keys_only is (bootstrap.get("AB_API_KEYS_ONLY") == "true")

    get_settings.cache_clear()


@pytest.mark.parametrize(
    "insufficient",
    [
        {"AB_READONLY_API_TOKEN": "r" * 24},
        {"AB_PUBLIC_DEMO": "true"},
    ],
)
def test_production_requires_token_rejects_readonly_token_or_public_demo_alone(
    monkeypatch, insufficient: dict[str, str]
) -> None:
    """Neither gates writes: nothing would be open, but nothing could be written either."""
    _production_auth_env(monkeypatch, **insufficient)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="AB_ENV=production requires auth material"):
        get_settings()

    get_settings.cache_clear()


def test_production_requires_token_keys_only_rejects_the_shared_write_token(monkeypatch) -> None:
    """I-02 R3: keys-only and AB_API_TOKEN contradict each other, in any environment."""
    for environment in ("production", "local"):
        _production_auth_env(
            monkeypatch,
            AB_ENV=environment,
            AB_API_KEYS_ONLY="true",
            AB_API_TOKEN="w" * 24,
        )
        get_settings.cache_clear()

        with pytest.raises(ValueError, match="AB_API_KEYS_ONLY=true and AB_API_TOKEN"):
            get_settings()

    get_settings.cache_clear()


def test_production_requires_token_keys_only_allows_the_admin_token(monkeypatch) -> None:
    """I-02 R3: the admin token stays valid next to keys-only, for operator recovery."""
    _production_auth_env(monkeypatch, AB_API_KEYS_ONLY="true", AB_ADMIN_TOKEN="a" * 24)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.api_keys_only is True
    assert settings.admin_token == "a" * 24

    get_settings.cache_clear()


def test_settings_non_production_keeps_the_eight_character_minimum(monkeypatch) -> None:
    """The stricter production floor must not leak into local/demo runs."""
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    _clear_shared_tokens(monkeypatch)
    monkeypatch.setenv("AB_API_TOKEN", "changeme1")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.is_production is False
    assert settings.api_token == "changeme1"

    get_settings.cache_clear()


def test_settings_allow_insecure_production_defaults_to_false(monkeypatch) -> None:
    monkeypatch.delenv("AB_ALLOW_INSECURE_PRODUCTION", raising=False)
    get_settings.cache_clear()

    assert get_settings().allow_insecure_production is False

    monkeypatch.setenv("AB_ALLOW_INSECURE_PRODUCTION", "true")
    get_settings.cache_clear()

    assert get_settings().allow_insecure_production is True

    get_settings.cache_clear()


def test_settings_local_allows_sqlite_default(monkeypatch) -> None:
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.delenv("AB_DATABASE_URL", raising=False)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.is_production is False
    assert settings.uses_postgres is False

    get_settings.cache_clear()

def test_settings_openai_model_env_override(monkeypatch) -> None:
    get_settings.cache_clear()
    assert get_settings().openai_model == "gpt-5.6-luna"

    monkeypatch.setenv("AB_OPENAI_MODEL", "gpt-5.6-terra")
    get_settings.cache_clear()
    assert get_settings().openai_model == "gpt-5.6-terra"

    get_settings.cache_clear()
