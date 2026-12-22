import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import verify_all


def test_verify_stops_at_locale_parity_failure(tmp_path: Path) -> None:
    scripts = tmp_path / "checkout with spaces" / "scripts"
    scripts.mkdir(parents=True)
    for launcher in ("verify_all.py", "verify_all.cmd"):
        shutil.copyfile(verify_all.ROOT_DIR / "scripts" / launcher, scripts / launcher)
    for gate in ("generate_frontend_api_types", "generate_api_docs", "check_locale_content"):
        (scripts / f"{gate}.py").write_text("", encoding="utf-8")
    (scripts / "check_locale_parity.py").write_text(
        "import sys\nraise SystemExit(0 if '--self-test' in sys.argv else 37)\n",
        encoding="utf-8",
    )

    command = (
        ["cmd.exe", "/d", "/c", r"scripts\verify_all.cmd"]
        if os.name == "nt"
        else [sys.executable, "scripts/verify_all.py"]
    )
    result = subprocess.run(command, cwd=scripts.parent, capture_output=True, text=True, timeout=30)

    assert result.returncode == 37, result.stdout + result.stderr


def test_verify_wires_lint_coverage_and_smoke(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    artifacts = tmp_path / "test reports"
    monkeypatch.setattr(sys, "argv", ["verify_all", "--with-coverage", "--artifacts-dir", str(artifacts)])
    steps: dict[str, tuple[list[str], Path, dict[str, str] | None]] = {}

    def record(
        label: str, command: list[str], cwd: Path, *, env: dict[str, str] | None = None
    ) -> None:
        steps[label] = command, cwd, env

    monkeypatch.setattr(verify_all, "run_step", record)
    assert verify_all.main() == 0

    assert "app/backend/tests" in steps["backend lint (ruff)"][0]
    assert steps["frontend eslint toolchain install"][:2] == (
        [verify_all.NPM_EXECUTABLE, "ci"], verify_all.FRONTEND_DIR / "eslint-toolchain"
    )
    assert steps["frontend lint"][:2] == ([verify_all.NPM_EXECUTABLE, "run", "lint"], verify_all.FRONTEND_DIR)
    command, _, env = steps["backend tests"]
    assert str(artifacts / "backend-junit.xml") in command
    assert f"--cov-report=json:{artifacts / 'coverage-backend.json'}" in command
    if os.name == "nt":
        assert env is not None and env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
        assert command[command.index("-p") + 1] == "pytest_cov"
    assert f"--outputFile.junit={artifacts / 'frontend-junit.xml'}" in steps["frontend unit tests"][0]
    assert "frontend build" in steps
    assert "--skip-build" in steps["local smoke"][0]
    assert "--archive-only" in steps["local smoke"][0]
