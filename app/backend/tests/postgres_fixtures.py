"""Disposable PostgreSQL instances for repository and migration tests."""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@contextmanager
def _native_postgres(bin_dir: Path) -> Iterator[str]:
    # Some tests deliberately remove schema objects. Only use a new cluster,
    # even when the application or evidence tests have a configured database.
    if not bin_dir.is_absolute():
        raise ValueError("AB_TEST_POSTGRES_BIN must be an absolute path")
    suffix = ".exe" if sys.platform == "win32" else ""
    initdb = bin_dir / f"initdb{suffix}"
    postgres = bin_dir / f"postgres{suffix}"
    pg_ctl = bin_dir / f"pg_ctl{suffix}"
    for executable in (initdb, postgres, pg_ctl):
        if not executable.is_file():
            raise FileNotFoundError(f"Missing PostgreSQL executable: {executable}")

    with TemporaryDirectory(prefix="ab-test-postgres-") as directory:
        root = Path(directory)
        data = root / "data"
        # Only the test runner owns the deadline. Killing initdb alone on
        # Windows leaves its restricted child writing into the temp directory.
        # This cluster is disposable, so no initial disk sync is needed.
        subprocess.run(
            [
                initdb, "-D", data, "-U", "ab_test", "--locale=C", "--encoding=UTF8",
                "--no-sync", "--auth-local=reject", "--auth-host=scram-sha-256",
            ],
            check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        )
        # Set the password over stdin before opening a socket. Single-user
        # mode needs neither a password file nor an interactive terminal.
        password = secrets.token_hex(24)
        subprocess.run(
            [
                postgres, "--single", "-D", data, "-c", "exit_on_error=true",
                "-c", "log_min_error_statement=panic", "postgres",
            ],
            input=f"ALTER ROLE ab_test PASSWORD '{password}';\n".encode("ascii"),
            check=True, stdout=subprocess.DEVNULL,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        control = [pg_ctl, "-D", data, "-w", "-t", "55"]
        options = f"-h 127.0.0.1 -p {port} -c shared_buffers=32MB -c unix_socket_directories="
        log = root / "server.log"
        try:
            try:
                subprocess.run([*control, "-l", log, "-o", options, "start"], check=True)
            except subprocess.CalledProcessError as error:
                if log.is_file():
                    error.add_note(log.read_text(encoding="utf-8", errors="replace")[-2000:])
                raise
            yield f"postgresql://ab_test:{password}@127.0.0.1:{port}/postgres"
        finally:
            if (data / "postmaster.pid").is_file():
                subprocess.run([*control, "-m", "fast", "stop"], check=True)


@contextmanager
def isolated_postgres(*, optional_docker: bool = False) -> Iterator[str]:
    """Use an explicitly selected local installation or the usual PostgreSQL 16 container."""
    bin_dir = os.environ.get("AB_TEST_POSTGRES_BIN")
    if bin_dir:
        with _native_postgres(Path(bin_dir)) as url:
            yield url
        return

    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        if optional_docker:
            pytest.skip("testcontainers not installed")
        pytest.fail("testcontainers is required for Postgres backend tests")
    if sys.platform == "win32":
        pytest.skip("Linux containers unavailable on Windows GitHub runner")
    try:
        result = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=20)
    except FileNotFoundError:
        if optional_docker:
            pytest.skip("Docker not installed")
        raise
    if result.returncode != 0:
        pytest.skip("Docker unavailable")
    with PostgresContainer("postgres:16-alpine") as postgres:
        yield postgres.get_connection_url().replace("+psycopg2", "")
