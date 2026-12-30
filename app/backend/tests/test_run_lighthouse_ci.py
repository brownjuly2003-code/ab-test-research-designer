import json
import os
import select
import socket
import subprocess
import sys
from pathlib import Path
from shutil import copyfile

import pytest

from scripts import run_lighthouse_ci

ROOT_DIR = Path(__file__).resolve().parents[3]


def test_lighthouse_writes_reports_where_ci_reads_the_badge() -> None:
    config = json.loads((ROOT_DIR / ".lighthouserc.json").read_text(encoding="utf-8"))["ci"]
    assert config["upload"]["target"] == "filesystem"
    assert config["upload"]["outputDir"] == ".lighthouseci"


def test_lighthouse_environments_are_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    operator = {
        "AB_DATABASE_URL": "postgresql://unused.invalid/other_workspace",
        "AB_ADMIN_TOKEN": "operator-admin",
        "AB_API_KEYS_ONLY": "true",
        "AB_MISTRAL_API_KEY": "operator-key",
        "AB_ARTIFACT_ROOT": "operator-artifacts",
        "AB_FRONTEND_DIST_PATH": "operator-dist",
        "LHCI_CONFIG": "operator-config.json",
        "LHCI_UPLOAD__TARGET": "lhci",
        "LHCI_UPLOAD__TOKEN": "operator-upload",
        "LHCI_COLLECT__URL": "https://unused.invalid",
    }
    for name, value in operator.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CHROME_PATH", "local-browser")
    dist = tmp_path / "dist"
    backend, lhci = run_lighthouse_ci.child_environments(4231, dist, tmp_path)

    for child in (backend, lhci):
        assert child["CHROME_PATH"] == "local-browser"
        assert all(child.get(name) != value for name, value in operator.items())
    assert backend["AB_ENV"] == "lighthouse"
    assert Path(backend["AB_DB_PATH"]) == tmp_path / "projects.sqlite3"
    assert Path(backend["AB_ARTIFACT_ROOT"]) == tmp_path / "artifacts"
    assert Path(backend["AB_FRONTEND_DIST_PATH"]) == dist
    assert backend["AB_PORT"] == "4231"
    assert not any(key.startswith("AB_") for key in lhci)
    assert lhci["LHCI_URL"] == "http://127.0.0.1:4231/"


def run_without_npx(tmp_path: Path, port: int) -> subprocess.CompletedProcess[str]:
    # Give the real backend a tiny build and an empty executable search path.
    # No Node installation, Chrome or network download is needed for this test.
    script = tmp_path / "scripts" / "run_lighthouse_ci.py"
    script.parent.mkdir()
    copyfile(ROOT_DIR / "scripts" / script.name, script)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<title>Local test</title>", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    other_db = tmp_path / "operator.sqlite3"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("AB_", "LHCI_"))}
    env.update(
        PATH=str(scratch),
        PYTHONPATH=str(ROOT_DIR),
        TEMP=str(scratch),
        TMP=str(scratch),
        TMPDIR=str(scratch),
        AB_DATABASE_URL=f"sqlite:///{other_db.as_posix()}",
    )
    return subprocess.run(
        [sys.executable, str(script), "--port", str(port), "--dist-dir", "dist"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=55,
        check=False,
    )


def test_lighthouse_cleans_up_when_npx_is_missing(tmp_path: Path) -> None:
    result = run_without_npx(tmp_path, 0)
    assert result.returncode != 0
    assert "npx" in result.stderr and "Node.js" in result.stderr, result.stderr
    assert "Uvicorn running on" not in result.stderr, result.stderr
    assert result.stdout == "", "The backend should not receive a health check without npx"
    assert not (tmp_path / "operator.sqlite3").exists()
    assert not list((tmp_path / "scratch").glob("ab-test-lighthouse-*"))


def test_lighthouse_does_not_contact_an_existing_service(tmp_path: Path) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        result = run_without_npx(tmp_path, port)
        assert result.returncode != 0
        assert not select.select([listener], [], [], 0)[0], "Runner contacted someone else's service"
        assert f"127.0.0.1:{port}" in result.stderr and "--port 0" in result.stderr
