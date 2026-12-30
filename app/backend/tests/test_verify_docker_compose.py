from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.app.config import get_settings
from scripts import verify_docker_compose as verify

SHA = "a" * 40
COMPOSE_FILE = str(verify.ROOT_DIR / "docker-compose.yml")
MODELLED_ROWS = {
    "synthetic": "2000,240,2000,340",
    "synthetic-guardrails": "2000,240,2000,270,10,40,100,110",
}


class DockerProbe:
    """Record external commands without requiring a Docker installation."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.endpoint = "unix:///home/dev/.colima/default/docker.sock"
        self.binding = "127.0.0.1:49321"
        self.failures: dict[str, int] = {}

    def run(
        self, command: list[str], *, env: dict[str, str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert kwargs["cwd"] == verify.ROOT_DIR
        assert command[0] == "docker"
        self.calls.append((command, env.copy()))
        output = ""
        if command[1:3] == ["context", "inspect"]:
            output = self.endpoint
        elif "port" in command:
            output = self.binding
        elif "exec" in command:
            if "getuid" in command[-1]:
                output = "1000"
            elif "importlib.metadata" in command[-1]:
                output = "[]"
            elif command[-1] == "--help":
                output = "usage: trialmark"
            elif "BUILD_INFO" in command[-1]:
                output = json.dumps({"git_commit": SHA, "dirty": False, "tracked_digest": "sha256:abc"})
        code = next((self.failures[arg] for arg in command if arg in self.failures), 0)
        return subprocess.CompletedProcess(command, code, output, "")

    @property
    def compose(self) -> list[list[str]]:
        return [command for command, _ in self.calls if command[1] == "compose"]


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> DockerProbe:
    probe = DockerProbe()
    monkeypatch.setattr(sys, "argv", ["verify_docker_compose.py"])
    monkeypatch.setattr(verify, "resolve_source_commit", lambda: SHA)
    monkeypatch.setattr(subprocess, "run", probe.run)
    monkeypatch.setattr(verify, "http_request", lambda *args, **kwargs: pytest.fail("Unexpected HTTP"))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("DOCKER_CONTEXT", "colima")
    for name in (
        "COMPOSE_FILE", "COMPOSE_ENV_FILES", "COMPOSE_PROJECT_NAME", "COMPOSE_PROFILES",
        "AB_COMPOSE_PORT", "AB_COMPOSE_IMAGE", "AB_API_TOKEN", "AB_READONLY_API_TOKEN",
        "AB_WORKSPACE_SIGNING_KEY", "AB_ENV", "AB_ARTIFACT_ROOT", "VITE_API_BASE_URL", "GIT_SHA",
    ):
        monkeypatch.setenv(name, "operator-value")
    return probe


@pytest.fixture
def modelled_responses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> dict[str, tuple[int, str]]:
    monkeypatch.chdir(tmp_path)
    for name in ("AB_DATABASE_URL", "AB_ARTIFACT_ROOT", "AB_ADMIN_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AB_ENV", "local")
    monkeypatch.setenv("AB_DB_PATH", str(tmp_path / "runs.sqlite3"))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    monkeypatch.setenv("AB_SEED_DEMO_ON_STARTUP", "false")
    monkeypatch.setenv("AB_API_KEYS_ONLY", "false")
    monkeypatch.setenv("AB_API_TOKEN", verify.WRITE_TOKEN)
    monkeypatch.setenv("AB_READONLY_API_TOKEN", verify.READONLY_TOKEN)
    get_settings.cache_clear()
    try:
        from app.backend.app.main import create_app

        responses = {}
        with TestClient(create_app(), headers={"Authorization": f"Bearer {verify.WRITE_TOKEN}"}) as client:
            for example, row in MODELLED_ROWS.items():
                response = client.post(
                    "/api/v2/runs", json={"example": example, "unit": "assigned_users", "csv_row": row},
                )
                responses[example] = (response.status_code, response.text)
    finally:
        get_settings.cache_clear()
    return responses


def test_modelled_probe_accepts_both_workbench_responses(
    modelled_responses: dict[str, tuple[int, str]],
) -> None:
    for example, (status, body) in modelled_responses.items():
        assert status == 201, body
        verify.assert_modelled_run_response(example, status, body)


def test_modelled_probe_reports_missing_protocol() -> None:
    body = json.dumps({"detail": "The frozen example is missing or has changed. Restore the original protocol."})
    with pytest.raises(SystemExit, match=r"synthetic-guardrails.*503.*frozen example is missing"):
        verify.assert_modelled_run_response("synthetic-guardrails", 503, body)


def test_modelled_probe_rejects_wrong_effect_in_created_response(
    modelled_responses: dict[str, tuple[int, str]],
) -> None:
    status, body = modelled_responses["synthetic"]
    payload = json.loads(body)
    payload["estimates"][0]["point_estimate"] = 0.0
    with pytest.raises(SystemExit, match="synthetic returned an unexpected checkout conversion effect"):
        verify.assert_modelled_run_response("synthetic", status, json.dumps(payload))


def test_partial_start_cleans_only_the_fresh_project(docker: DockerProbe) -> None:
    docker.failures = {"up": 7, "rm": 1}
    projects: set[str] = set()
    for _ in range(2):
        docker.calls.clear()
        with pytest.raises(SystemExit) as error:
            verify.main()
        assert error.value.code == 7
        config, up, down = docker.compose
        project = config[config.index("-p") + 1]
        assert re.fullmatch(r"trialmark-verify-[0-9a-f]{32}", project)
        projects.add(project)
        prefix = ["docker", "compose", "-f", COMPOSE_FILE, "-p", project]
        assert config == [*prefix, "config", "--quiet"]
        assert up == [*prefix, "up", "-d", "--build"]
        assert down == [*prefix, "down", "-v"]
        image = f"{verify.SERVICE_NAME}:{project}"
        assert docker.calls[-1][0] == ["docker", "image", "rm", image]
        for command, env in docker.calls:
            assert "operator-value" not in env.values()
            assert env["DOCKER_CONTEXT"] == "colima"
            if command[1] == "compose":
                assert env["COMPOSE_DISABLE_ENV_FILE"] == "1"
                assert env["AB_COMPOSE_PORT"] == "127.0.0.1::8008"
                assert env["AB_COMPOSE_IMAGE"] == image
                assert env["GIT_SHA"] == SHA
                assert env["AB_SEED_DEMO_ON_STARTUP"] == "true"
                assert env["AB_API_TOKEN"] == verify.WRITE_TOKEN
                assert env["AB_READONLY_API_TOKEN"] == verify.READONLY_TOKEN
                assert env["AB_WORKSPACE_SIGNING_KEY"] == verify.WORKSPACE_SIGNING_KEY
    assert len(projects) == 2


def test_preserve_prints_cleanup_without_credentials_even_if_up_fails(
    docker: DockerProbe, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["verify_docker_compose.py", "--preserve"])
    docker.failures = {"up": 8}
    with pytest.raises(SystemExit) as error:
        verify.main()
    assert error.value.code == 8
    config, _ = docker.compose
    project = config[config.index("-p") + 1]
    output = capsys.readouterr().out
    assert f"-p {project} down -v" in output
    assert f"docker image rm {verify.SERVICE_NAME}:{project}" in output
    assert f"GIT_SHA={SHA}" in output
    for secret in ("operator-value", verify.WRITE_TOKEN, verify.READONLY_TOKEN, verify.WORKSPACE_SIGNING_KEY):
        assert secret not in output


@pytest.mark.parametrize("binding", ["", "0.0.0.0:8008", "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1:43\n127.0.0.1:44"])
def test_invalid_binding_never_contacts_a_server(docker: DockerProbe, binding: str) -> None:
    docker.binding = binding
    with pytest.raises(SystemExit, match="port"):
        verify.main()
    assert docker.compose[-1][-2:] == ["down", "-v"]


@pytest.mark.parametrize("endpoint", ["ssh://example.invalid", "npipe:////remote/pipe/docker_engine"])
def test_remote_daemon_is_rejected_before_up(docker: DockerProbe, endpoint: str) -> None:
    docker.endpoint = endpoint
    with pytest.raises(SystemExit, match="local"):
        verify.main()
    assert not docker.compose


def test_remote_docker_host_does_not_use_the_local_default_context(
    docker: DockerProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DOCKER_CONTEXT")
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote.invalid:2375")
    with pytest.raises(SystemExit, match="local"):
        verify.main()
    assert not docker.compose


def test_config_failure_never_starts_or_removes_resources(docker: DockerProbe) -> None:
    docker.failures = {"config": 9}
    with pytest.raises(SystemExit) as error:
        verify.main()
    assert error.value.code == 9
    assert len(docker.compose) == 1
    assert docker.calls[-1][0][-2:] == ["config", "--quiet"]


@pytest.mark.parametrize("cleanup_error", [0, 5])
def test_full_flow_uses_one_project_and_its_published_port(
    modelled_responses: dict[str, tuple[int, str]], docker: DockerProbe,
    monkeypatch: pytest.MonkeyPatch, cleanup_error: int,
) -> None:
    requests: list[str] = []
    modelled_requests: list[str] = []

    def request(method: str, path: str, *, port: int, **kwargs: object) -> tuple[int, str]:
        assert port == 49321
        requests.append(path)
        if method == "POST" and path == "/api/v2/runs":
            payload = kwargs["payload"]
            assert isinstance(payload, dict)
            example = payload["example"]
            assert kwargs["token"] == verify.WRITE_TOKEN
            assert payload == {"example": example, "unit": "assigned_users", "csv_row": MODELLED_ROWS[example]}
            modelled_requests.append(example)
            return modelled_responses[example]
        if path == "/api/v2/runs":
            return 200, json.dumps({"runs": [{"run_id": key} for key in verify.EXPECTED_ASOS_PROTOCOL_IDS]})
        if path.startswith("/api/v2/runs/"):
            return 200, json.dumps({"protocol": {"protocol": {"protocol_id": path.split("/")[-1]}}})
        if path == "/api/v1/diagnostics":
            return 200, '{"auth":{"mode":"dual_token"},"storage":{"workspace_signature_enabled":true}}'
        if path == "/api/v1/templates":
            return 403, '{"error_code":"forbidden"}'
        if path == "/api/v1/workspace/export":
            return 200, json.dumps({"integrity": {"signature_hmac_sha256": "a" * 64}})
        if path == "/api/v1/workspace/validate":
            return 200, '{"signature_verified":true}'
        return 200, "{}"

    monkeypatch.setattr(verify, "http_request", request)
    docker.failures = {"down": cleanup_error}
    if cleanup_error:
        with pytest.raises(SystemExit) as error:
            verify.main()
        assert error.value.code == cleanup_error
    else:
        assert verify.main() == 0
    assert requests[0] == "/health"
    assert requests[-1] == "/api/v1/workspace/import"
    assert modelled_requests == list(MODELLED_ROWS)
    assert docker.compose[2][-3:] == ["port", verify.SERVICE_NAME, "8008"]
    assert all(cmd[:6] == docker.compose[0][:6] for cmd in docker.compose)
    assert all(cmd[6:9] == ["exec", "-T", verify.SERVICE_NAME] for cmd in docker.compose[3:-1])


def test_compose_retains_normal_defaults() -> None:
    compose = (verify.ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${AB_COMPOSE_IMAGE:-ab-test-research-designer:local}" in compose
    assert '"${AB_COMPOSE_PORT:-8008:8008}"' in compose
    assert "ab-test-data:/app/data" in compose
    assert compose.rstrip().endswith("volumes:\n  ab-test-data:")
