from __future__ import annotations

import argparse
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from urllib.error import URLError
from urllib.request import urlopen

ROOT_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT_DIR / "app" / "frontend"
FRONTEND_DIST_DIR = FRONTEND_DIR / "dist"
BACKEND_HOST = "127.0.0.1"
NPM_EXECUTABLE = "npm.cmd" if os.name == "nt" else "npm"


def run_command(command: list[str], workdir: Path) -> None:
    subprocess.run(command, cwd=workdir, check=True)


def wait_for_http(url: str, timeout_seconds: float) -> None:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except URLError:
            time.sleep(0.25)
            continue

        time.sleep(0.25)

    raise RuntimeError(f"Timed out waiting for {url}")


def terminate_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return

    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def wait_for_playwright(process: subprocess.Popen[str], timeout_seconds: int) -> int:
    try:
        return process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired as error:
        # npm launches Playwright and its browser workers as descendants.
        # Stop only this run's tree before taking the temporary servers down.
        if process.poll() is None:
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        timeout=10,
                        check=False,
                    )
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except (OSError, subprocess.TimeoutExpired) as cleanup_error:
                print(f"Could not stop the Playwright process tree: {cleanup_error}", file=sys.stderr)
            finally:
                terminate_process(process)
        raise RuntimeError(f"Playwright timed out after {timeout_seconds} seconds.") from error


def choose_backend_ports() -> tuple[int, int]:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as backend_socket,
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as admin_socket,
    ):
        backend_socket.bind((BACKEND_HOST, 0))
        admin_socket.bind((BACKEND_HOST, 0))
        return backend_socket.getsockname()[1], admin_socket.getsockname()[1]


def read_log_tail(log_path: Path, max_lines: int = 40) -> str:
    if not log_path.exists():
        return ""

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-max_lines:])


def parse_args() -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(
        description="Run the frontend Playwright E2E flow against a temporary backend-served build."
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Assume app/frontend/dist already exists and skip rebuilding the frontend.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        # The serial suite has taken over 30 minutes on a busy Windows host.
        default=35 * 60,
        help="Hard timeout for the Playwright command in seconds (default: %(default)s).",
    )
    options, passthrough = parser.parse_known_args()
    if options.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be positive")
    return options, passthrough


def main() -> int:
    args, passthrough_args = parse_args()

    if not args.skip_build:
        run_command([NPM_EXECUTABLE, "run", "build"], FRONTEND_DIR)

    if not (FRONTEND_DIST_DIR / "index.html").exists():
        raise RuntimeError("Frontend dist is missing. Run `npm run build` in app/frontend first.")

    runs_dir = ROOT_DIR / "archive" / "e2e-runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(mkdtemp(prefix=f"{run_timestamp}-", dir=runs_dir))
    db_path = run_dir / "projects.sqlite3"
    backend_log_path = run_dir / "backend.log"
    admin_backend_log_path = run_dir / "backend-admin.log"
    playwright_log_path = run_dir / "playwright.log"
    backend_port, admin_port = choose_backend_ports()
    base_url = f"http://{BACKEND_HOST}:{backend_port}"

    # Preserve Playwright and system settings, but start both apps without the
    # operator's auth, storage, external integrations or frontend overrides.
    test_env = {name: value for name, value in os.environ.items() if not name.startswith("AB_")}
    backend_env = test_env.copy()
    backend_env.update(
        {
            "AB_ENV": "playwright",
            "AB_DB_PATH": str(db_path),
            "AB_ARTIFACT_ROOT": str(run_dir / "artifacts"),
            "AB_HOST": BACKEND_HOST,
            "AB_PORT": str(backend_port),
            "AB_SEED_DEMO_ON_STARTUP": "true",
            # Browser traffic and test fixtures share one loopback bucket. A single
            # deep-history attempt makes 103 writes and 20 page reads before a retry.
            "AB_RATE_LIMIT_REQUESTS": "600",
        }
    )

    # Keys/webhooks are admin-only at the middleware level, and configuring
    # AB_ADMIN_TOKEN flips auth on for the whole instance (auth_enabled()),
    # which would 401 the anonymous smoke flows. The webhook manager spec
    # therefore gets its own admin-token-enabled backend on a second port.
    admin_token = secrets.token_urlsafe(24)
    admin_base_url = f"http://{BACKEND_HOST}:{admin_port}"
    admin_backend_env = test_env.copy()
    admin_backend_env.update(
        {
            "AB_ENV": "playwright",
            "AB_DB_PATH": str(run_dir / "projects-admin.sqlite3"),
            "AB_ARTIFACT_ROOT": str(run_dir / "artifacts-admin"),
            "AB_HOST": BACKEND_HOST,
            "AB_PORT": str(admin_port),
            "AB_ADMIN_TOKEN": admin_token,
        }
    )

    with (
        backend_log_path.open("w", encoding="utf-8") as backend_log,
        admin_backend_log_path.open("w", encoding="utf-8") as admin_backend_log,
        ExitStack() as backend_cleanup,
    ):
        backend_process = subprocess.Popen(
            [sys.executable, str(ROOT_DIR / "scripts" / "run_backend_for_e2e.py")],
            cwd=ROOT_DIR,
            env=backend_env,
            stdout=backend_log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        backend_cleanup.callback(terminate_process, backend_process)
        admin_backend_process = subprocess.Popen(
            [sys.executable, str(ROOT_DIR / "scripts" / "run_backend_for_e2e.py")],
            cwd=ROOT_DIR,
            env=admin_backend_env,
            stdout=admin_backend_log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        backend_cleanup.callback(terminate_process, admin_backend_process)

        # Cold Windows imports and demo seeding can take over 30 seconds.
        # Share the Playwright webServer startup allowance across both apps.
        startup_deadline = time.monotonic() + 120
        for url in (f"{base_url}/health", base_url, f"{admin_base_url}/health"):
            wait_for_http(url, timeout_seconds=startup_deadline - time.monotonic())

        playwright_env = test_env.copy()
        playwright_env["AB_E2E_BASE_URL"] = base_url
        playwright_env["AB_E2E_ADMIN_BASE_URL"] = admin_base_url
        playwright_env["AB_E2E_ADMIN_TOKEN"] = admin_token

        command = [
            NPM_EXECUTABLE,
            "exec",
            "--",
            "playwright",
            "test",
            "-c",
            "playwright.config.ts",
        ]
        if not any(arg == "--output" or arg.startswith("--output=") for arg in passthrough_args):
            command.extend(["--output", str(run_dir / "playwright")])
        command.extend(passthrough_args)

        with playwright_log_path.open("w", encoding="utf-8") as playwright_log:
            playwright_process = subprocess.Popen(
                command,
                cwd=FRONTEND_DIR,
                env=playwright_env,
                stdout=playwright_log,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=os.name != "nt",
            )

            return_code = wait_for_playwright(playwright_process, args.timeout_seconds)

    if return_code != 0:
        backend_tail = read_log_tail(backend_log_path)
        admin_backend_tail = read_log_tail(admin_backend_log_path)
        playwright_tail = read_log_tail(playwright_log_path)
        if backend_tail:
            print(backend_tail, file=sys.stderr)
        if admin_backend_tail:
            print(admin_backend_tail, file=sys.stderr)
        if playwright_tail:
            print(playwright_tail, file=sys.stderr)
        print(f"Backend log: {backend_log_path}", file=sys.stderr)
        print(f"Playwright log: {playwright_log_path}", file=sys.stderr)
        raise SystemExit(return_code)

    print(f"Playwright E2E passed. Logs: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
