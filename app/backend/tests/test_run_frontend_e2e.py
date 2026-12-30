from __future__ import annotations

import os
import socket
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol, Self, TextIO

import pytest
import yaml

from scripts import run_frontend_e2e


def test_playwright_timeout_terminates_the_worker_below_the_launcher() -> None:
    # Like npm, the launcher waits on a separate process. Its connection stays
    # open until that worker exits, even after the launcher itself is gone.
    worker = (
        "import socket, sys; "
        "sock = socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=30); "
        "sock.recv(1)"
    )
    launcher = "import subprocess, sys; subprocess.run([sys.executable, '-I', '-c', *sys.argv[1:]])"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(15)
        command = [sys.executable, "-I", "-c", launcher, worker, str(listener.getsockname()[1])]
        with subprocess.Popen(command, text=True, start_new_session=os.name != "nt") as process:
            conn, _ = listener.accept()
            with conn:
                with pytest.raises(RuntimeError, match="Playwright timed out"):
                    run_frontend_e2e.wait_for_playwright(process, 1)
                assert process.poll() is not None
                conn.settimeout(3)
                try:
                    assert conn.recv(1) == b""
                except ConnectionResetError:
                    pass  # Windows can reset a socket when the worker is terminated.


def test_full_suite_deadline_covers_serial_browser_scenarios(monkeypatch: pytest.MonkeyPatch) -> None:
    # Running 184 scenarios in series took 1,626 seconds on Windows, excluding npm startup and teardown.
    monkeypatch.setattr(sys, "argv", ["run_frontend_e2e.py"])
    options, _ = run_frontend_e2e.parse_args()
    assert options.timeout_seconds >= 30 * 60

    monkeypatch.setattr(sys, "argv", ["run_frontend_e2e.py", "--timeout-seconds", "90", "--grep", "smoke"])
    options, extra = run_frontend_e2e.parse_args()
    assert options.timeout_seconds == 90
    assert extra == ["--grep", "smoke"]


def test_ci_deadline_leaves_room_for_the_full_browser_run(monkeypatch: pytest.MonkeyPatch) -> None:
    workflow_path = run_frontend_e2e.ROOT_DIR / ".github" / "workflows" / "test.yml"
    workflow = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    job = workflow["jobs"]["verify"]
    assert any("--with-e2e" in step.get("run", "") for step in job["steps"])

    monkeypatch.setattr(sys, "argv", ["run_frontend_e2e.py", "--skip-build"])
    options, _ = run_frontend_e2e.parse_args()
    # Ubuntu took 11 minutes to reach Playwright in run 50680904756. Smoke and uploads follow it.
    assert int(job["timeout-minutes"]) * 60 >= 12 * 60 + options.timeout_seconds


@pytest.mark.parametrize("value", ["0", "-1"])
def test_rejects_invalid_deadline_before_build_or_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setattr(sys, "argv", ["run_frontend_e2e.py", "--timeout-seconds", value])
    with pytest.raises(SystemExit) as rejected:
        run_frontend_e2e.parse_args()
    assert rejected.value.code == 2


class _ProcessRecord(Protocol):
    command: list[str]
    env: dict[str, str]
    log: Path
    log_marker: str


type Launcher = tuple[Path, Callable[[*tuple[str, ...]], list[_ProcessRecord]]]


@pytest.fixture
def launcher(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Launcher:
    root = tmp_path / "checkout with spaces"
    frontend = root / "app" / "frontend"
    dist = frontend / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").touch()
    monkeypatch.setattr(run_frontend_e2e, "ROOT_DIR", root)
    monkeypatch.setattr(run_frontend_e2e, "FRONTEND_DIR", frontend)
    monkeypatch.setattr(run_frontend_e2e, "FRONTEND_DIST_DIR", dist)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 12, 2, 14, 48, 48, tzinfo=tz)

    monkeypatch.setattr(run_frontend_e2e, "datetime", FixedDateTime)
    bound_ports: set[int | None] = set()

    class PortSocket:
        def __init__(self, family: int, kind: int) -> None:
            self.port: int | None = None

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            bound_ports.remove(self.port)

        def bind(self, address: tuple[str, int]) -> None:
            self.port = next(port for port in (8010, 8011) if port not in bound_ports)
            bound_ports.add(self.port)

        def getsockname(self) -> tuple[str, int | None]:
            return run_frontend_e2e.BACKEND_HOST, self.port

    monkeypatch.setattr(
        run_frontend_e2e,
        "socket",
        SimpleNamespace(
            socket=PortSocket,
            AF_INET=socket.AF_INET,
            SOCK_STREAM=socket.SOCK_STREAM,
        ),
    )
    monkeypatch.setattr(run_frontend_e2e, "wait_for_http", lambda *args, **kwargs: None)
    processes: list[_ProcessRecord] = []

    class SuccessfulProcess:
        def __init__(self, command: list[str], *, env: dict[str, str], stdout: TextIO, **kwargs: object) -> None:
            self.return_code: int | None = None
            self.command = command
            self.env = env
            self.log = Path(stdout.name)
            self.log_marker = f"process {len(processes)}"
            stdout.write(self.log_marker)
            processes.append(self)

        def poll(self) -> int | None:
            return self.return_code

        def terminate(self) -> None:
            self.return_code = -1

        def wait(self, timeout: float) -> int:
            if self.return_code is None:
                self.return_code = 0
            return self.return_code

    monkeypatch.setattr(subprocess, "Popen", SuccessfulProcess)

    def launch(*args: str) -> list[_ProcessRecord]:
        start = len(processes)
        monkeypatch.setattr(sys, "argv", ["run_frontend_e2e.py", "--skip-build", *args])
        assert run_frontend_e2e.main() == 0
        return processes[start:]

    return root, launch


def test_e2e_backends_use_distinct_ports(launcher: Launcher) -> None:
    _, launch = launcher
    backend, admin, playwright = launch()

    assert backend.env["AB_PORT"] != admin.env["AB_PORT"]
    assert playwright.env["AB_E2E_BASE_URL"] == f"http://127.0.0.1:{backend.env['AB_PORT']}"
    assert playwright.env["AB_E2E_ADMIN_BASE_URL"] == f"http://127.0.0.1:{admin.env['AB_PORT']}"


def test_e2e_terminates_anonymous_backend_if_admin_startup_fails(
    launcher: Launcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, launch = launcher
    successful_popen = subprocess.Popen
    started: list[subprocess.Popen[str]] = []

    def popen(command: list[str], *, env: dict[str, str], **kwargs: Any) -> subprocess.Popen[str]:
        if "AB_ADMIN_TOKEN" in env:
            raise OSError("admin backend startup failed")
        process: subprocess.Popen[str] = successful_popen(command, env=env, **kwargs)
        started.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(OSError, match="admin backend startup failed"):
        launch()
    assert len(started) == 1
    assert started[0].poll() == -1


def test_e2e_launcher_isolates_artifacts_for_runs_started_in_the_same_second(launcher: Launcher) -> None:
    root, launch = launcher
    first = launch()
    second = launch()
    assert first[0].log.parent != second[0].log.parent

    for backend, admin, playwright in (first, second):
        run_dir = backend.log.parent
        assert run_dir.parent == root / "archive" / "e2e-runs"
        assert Path(backend.env["AB_DB_PATH"]) == run_dir / "projects.sqlite3"
        assert Path(admin.env["AB_DB_PATH"]) == run_dir / "projects-admin.sqlite3"
        assert [process.log for process in (backend, admin, playwright)] == [
            run_dir / name for name in ("backend.log", "backend-admin.log", "playwright.log")
        ]
        for process in (backend, admin, playwright):
            assert process.log.read_text(encoding="utf-8") == process.log_marker
        output_index = playwright.command.index("--output")
        assert Path(playwright.command[output_index + 1]) == run_dir / "playwright"


def test_e2e_backends_ignore_the_parent_workspace_database(launcher: Launcher, monkeypatch: pytest.MonkeyPatch) -> None:
    _, launch = launcher
    monkeypatch.setenv("AB_DATABASE_URL", "postgresql://unused.invalid/other_workspace")
    backend, admin, playwright = launch()
    for process in (backend, admin, playwright):
        assert "AB_DATABASE_URL" not in process.env
    for process in (backend, admin):
        assert Path(process.env["AB_DB_PATH"]).parent == process.log.parent


def test_e2e_uses_its_own_auth_and_service_settings(launcher: Launcher, monkeypatch: pytest.MonkeyPatch) -> None:
    _, launch = launcher
    inherited = {
        "AB_API_KEYS_ONLY": "true",
        "AB_API_TOKEN": "fixture-write",
        "AB_READONLY_API_TOKEN": "fixture-read",
        "AB_ADMIN_TOKEN": "fixture-admin",
        "AB_MISTRAL_API_KEY": "fixture-key",
        "AB_LLM_BASE_URL": "https://llm.invalid",
        "AB_SLACK_SIGNING_SECRET": "fixture-slack",
        "AB_FRONTEND_DIST_PATH": "other-build",
        "AB_SERVE_FRONTEND_DIST": "false",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PLAYWRIGHT_JUNIT_OUTPUT_FILE", "playwright-results.xml")
    backend, admin, playwright = launch()
    for process in (backend, admin, playwright):
        carried_over = [key for key, value in inherited.items() if process.env.get(key) == value]
        assert not carried_over
    assert "AB_ADMIN_TOKEN" not in backend.env
    assert admin.env["AB_ADMIN_TOKEN"] == playwright.env["AB_E2E_ADMIN_TOKEN"]
    assert playwright.env["PLAYWRIGHT_JUNIT_OUTPUT_FILE"] == "playwright-results.xml"


def test_e2e_allows_a_deep_history_retry_in_one_request_window(
    launcher: Launcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, launch = launcher
    monkeypatch.setenv("AB_RATE_LIMIT_REQUESTS", "1")
    backend, admin, playwright = launch()
    # The browser shares its loopback bucket with the 103 saves and 20 page reads per attempt.
    request_limit = int(backend.env.get("AB_RATE_LIMIT_REQUESTS", "0"))
    assert request_limit >= 2 * (103 + 20)
    assert "AB_RATE_LIMIT_ENABLED" not in backend.env
    assert "AB_RATE_LIMIT_REQUESTS" not in admin.env
    assert "AB_RATE_LIMIT_REQUESTS" not in playwright.env


def test_e2e_keeps_anonymous_and_admin_artifacts_in_the_run(
    launcher: Launcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, launch = launcher
    monkeypatch.setenv("AB_ARTIFACT_ROOT", "operator-artifacts")
    backend, admin, playwright = launch()
    assert "AB_ARTIFACT_ROOT" not in playwright.env
    for process in (backend, admin):
        assert Path(process.env["AB_ARTIFACT_ROOT"]).parent == process.log.parent
    assert backend.env["AB_ARTIFACT_ROOT"] != admin.env["AB_ARTIFACT_ROOT"]


@pytest.mark.parametrize("output", [("--output", "custom reports"), ("--output=custom reports",)])
def test_e2e_launcher_preserves_the_explicit_playwright_output(launcher: Launcher, output: tuple[str, ...]) -> None:
    _, launch = launcher
    *_, playwright = launch("e2e-scenarios.spec.ts", *output)
    config_index = playwright.command.index("playwright.config.ts")
    assert playwright.command[config_index + 1:] == ["e2e-scenarios.spec.ts", *output]
