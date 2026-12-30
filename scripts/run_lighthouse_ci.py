from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_HOST = "127.0.0.1"
DEFAULT_DIST_DIR = Path("app/frontend/dist")
LHCI_VERSION = "0.14.0"
NPX_EXECUTABLE = "npx.cmd" if os.name == "nt" else "npx"
NPX_REQUIRED = "Lighthouse CI requires npx. Install Node.js with npm and check your PATH."


def wait_for_http(url: str, timeout_seconds: float, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Backend exited before becoming ready: {process.returncode}")

        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except URLError:
            time.sleep(0.25)
            continue

        time.sleep(0.25)

    raise RuntimeError(f"Timed out waiting for {url}")


def terminate_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return

    if os.name == "nt":
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            process.wait(timeout=10)
            return
        except (subprocess.TimeoutExpired, ValueError, OSError):
            pass

    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def choose_port(requested: int) -> int:
    # A /health probe on an occupied port could reach an unrelated application
    # before Uvicorn has had a chance to report its bind error.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
        try:
            candidate.bind((BACKEND_HOST, requested))
        except (OSError, OverflowError) as error:
            raise SystemExit(f"Cannot bind to {BACKEND_HOST}:{requested}. Use --port 0 to select a free port.") from error
        return int(candidate.getsockname()[1])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Lighthouse CI against the backend-served production frontend."
    )
    parser.add_argument(
        "--port",
        type=int,
        default=4174,
        help="Port for the temporary backend-served frontend. Use 0 to choose a free port.",
    )
    parser.add_argument(
        "--dist-dir",
        default=str(DEFAULT_DIST_DIR),
        help="Path to the built frontend dist directory, relative to the repo root by default.",
    )
    return parser.parse_args()


def child_environments(port: int, dist_dir: Path, temp_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    # LHCI also reads nested options such as LHCI_UPLOAD__TARGET from the
    # environment. Keep the local report target and the temporary DB isolated.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("AB_", "LHCI_"))}
    backend_env = env.copy()
    backend_env.update(
        {
            "AB_ENV": "lighthouse",
            "AB_DB_PATH": str(temp_dir / "projects.sqlite3"),
            "AB_ARTIFACT_ROOT": str(temp_dir / "artifacts"),
            "AB_HOST": BACKEND_HOST,
            "AB_PORT": str(port),
            "AB_SERVE_FRONTEND_DIST": "true",
            "AB_FRONTEND_DIST_PATH": str(dist_dir),
            "AB_LLM_TIMEOUT_SECONDS": "1",
            "AB_LLM_MAX_ATTEMPTS": "1",
        }
    )

    env["LHCI_URL"] = f"http://{BACKEND_HOST}:{port}/"
    return backend_env, env


def main() -> int:
    args = parse_args()
    port = choose_port(args.port)
    dist_dir = (ROOT_DIR / args.dist_dir).resolve()

    if not (dist_dir / "index.html").is_file():
        raise RuntimeError(f"Frontend dist is missing: {dist_dir}")

    npx = shutil.which(NPX_EXECUTABLE)
    if npx is None:
        raise SystemExit(NPX_REQUIRED)

    with tempfile.TemporaryDirectory(prefix="ab-test-lighthouse-") as temp_dir:
        backend_env, lhci_env = child_environments(port, dist_dir, Path(temp_dir))
        base_url = lhci_env["LHCI_URL"]
        backend_process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.backend.app.main:app",
                "--host",
                BACKEND_HOST,
                "--port",
                str(port),
                "--workers",
                "1",
            ],
            cwd=ROOT_DIR,
            env=backend_env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )

        try:
            wait_for_http(f"{base_url}health", timeout_seconds=30, process=backend_process)
            completed = subprocess.run(
                [
                    os.path.abspath(npx),
                    "--yes",
                    f"@lhci/cli@{LHCI_VERSION}",
                    "autorun",
                    f"--collect.url={base_url}",
                    "--failOnUploadFailure",
                ],
                cwd=ROOT_DIR,
                env=lhci_env,
                check=False,
            )
            return completed.returncode
        except FileNotFoundError as error:
            raise SystemExit(NPX_REQUIRED) from error
        finally:
            terminate_process(backend_process)


if __name__ == "__main__":
    raise SystemExit(main())
