import sys
from datetime import datetime
from pathlib import Path

import pytest

from scripts import run_local_smoke


@pytest.fixture
def smoke_launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").touch()
    monkeypatch.setattr(run_local_smoke, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(run_local_smoke, "FRONTEND_DIST_DIR", dist)
    monkeypatch.setattr(run_local_smoke, "DEMO_DIR", tmp_path / "docs" / "demo")

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 15, 0, 0, tzinfo=tz)

    monkeypatch.setattr(run_local_smoke, "datetime", FixedDateTime)
    child_envs = {}
    browser_calls = []

    class CompletedBackend:
        def __init__(self, *args, env, **kwargs):
            child_envs["backend"] = env

        def poll(self):
            return 0

    def record_seed(command, workdir, env):
        child_envs["seed"] = env

    monkeypatch.setattr(run_local_smoke.subprocess, "Popen", CompletedBackend)
    monkeypatch.setattr(run_local_smoke, "wait_for_http", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_local_smoke, "run_command", record_seed)
    def record_browser(**kwargs):
        browser_calls.append(kwargs)
        screenshots = kwargs["download_dir"].parent / "screenshots"
        screenshots.mkdir(exist_ok=True)
        (screenshots / "review-step.png").write_bytes(b"captured")

    monkeypatch.setattr(run_local_smoke, "run_browser_smoke", record_browser)

    def launch(*args):
        monkeypatch.setattr(sys, "argv", ["run_local_smoke.py", "--skip-build", *args])
        assert run_local_smoke.main() == 0
        return browser_calls[-1]

    return launch, child_envs


def test_smoke_runs_in_the_same_second_keep_separate_files(smoke_launcher) -> None:
    launch, _ = smoke_launcher
    first = launch()
    second = launch()
    assert first["download_dir"].parent != second["download_dir"].parent
    for call in (first, second):
        run_dir = call["download_dir"].parent
        assert run_dir.parent.name == "smoke-runs"
        assert call["log_path"].parent == call["screenshot_path"].parent == run_dir
        assert call["failure_dom_path"].parent == run_dir
        assert call["log_path"].read_text(encoding="utf-8").count("smoke run passed") == 1


def test_smoke_backend_and_seed_use_only_the_run_database(
    smoke_launcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch, child_envs = smoke_launcher
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://unused.invalid/other_workspace")
    monkeypatch.setenv("AB_ENV", "production")
    run_dir = launch()["download_dir"].parent
    for env in child_envs.values():
        assert "AB_DATABASE_URL" not in env
        assert env["AB_ENV"] == "smoke"
        assert Path(env["AB_DB_PATH"]) == run_dir / "projects.sqlite3"


@pytest.mark.parametrize("archive_only", [True, False])
def test_smoke_publishes_demo_screenshots_only_in_refresh_mode(smoke_launcher, archive_only: bool) -> None:
    launch, _ = smoke_launcher
    demo = run_local_smoke.DEMO_DIR / "review-step.png"
    demo.parent.mkdir(parents=True)
    demo.write_bytes(b"existing")
    call = launch("--archive-only") if archive_only else launch()
    screenshot = call["download_dir"].parent / "screenshots" / demo.name
    assert screenshot.read_bytes() == b"captured"
    assert demo.read_bytes() == (b"existing" if archive_only else b"captured")


def test_smoke_uses_only_test_credentials_and_services(smoke_launcher, monkeypatch: pytest.MonkeyPatch) -> None:
    launch, child_envs = smoke_launcher
    inherited = {
        "AB_API_TOKEN": "fixture-write",
        "AB_ADMIN_TOKEN": "fixture-admin",
        "AB_READONLY_API_TOKEN": "fixture-read",
        "AB_API_KEYS_ONLY": "true",
        "AB_MISTRAL_API_KEY": "fixture-key",
        "AB_LLM_BASE_URL": "https://llm.invalid",
        "AB_SLACK_CLIENT_SECRET": "fixture-slack",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    browser = launch("--archive-only")
    assert browser["api_token"] and browser["admin_token"]
    assert browser["api_token"] != browser["admin_token"]
    for env in child_envs.values():
        carried_over = [key for key, value in inherited.items() if env.get(key) == value]
        assert not carried_over
        assert env["AB_API_TOKEN"] == browser["api_token"]
        assert env["AB_ADMIN_TOKEN"] == browser["admin_token"]


def test_smoke_backend_and_seed_share_only_the_run_artifacts(smoke_launcher, monkeypatch: pytest.MonkeyPatch) -> None:
    launch, child_envs = smoke_launcher
    monkeypatch.setenv("AB_ARTIFACT_ROOT", "operator-artifacts")
    run_dir = launch("--archive-only")["download_dir"].parent
    assert child_envs["backend"]["AB_ARTIFACT_ROOT"] == child_envs["seed"]["AB_ARTIFACT_ROOT"]
    assert Path(child_envs["backend"]["AB_ARTIFACT_ROOT"]).parent == run_dir
