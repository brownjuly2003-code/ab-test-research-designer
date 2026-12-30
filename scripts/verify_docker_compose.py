from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SERVICE_NAME = "ab-test-research-designer"
WRITE_TOKEN = "verify-write-token"
READONLY_TOKEN = "verify-readonly-token"
WORKSPACE_SIGNING_KEY = "verify-workspace-signing-key"
EXPECTED_ASOS_PROTOCOL_IDS = {
    "asos-public-benchmark-26bd38",
    "asos-public-benchmark-834947",
    "asos-public-benchmark-d53f0e",
}
MODELLED_RUNS: dict[str, tuple[str, str, float, dict[str, tuple[str, str]]]] = {
    "synthetic": ("2000,240,2000,340", "synthetic-checkout", 0.05, {}),
    "synthetic-guardrails": (
        "2000,240,2000,270,10,40,100,110",
        "synthetic-guardrails",
        0.015,
        {
            "metric_refund_rate": ("REFUND_HARM", "breached"),
            "metric_support_contact_rate": ("SUPPORT_CONTACT_HARM", "warning"),
        },
    ),
}


def resolve_source_commit() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD^{commit}"],
        cwd=ROOT_DIR,
        check=False,
        capture_output=True,
        text=True,
    )
    source_commit = completed.stdout.strip()
    if completed.returncode != 0 or len(source_commit) not in {40, 64} or any(
        character not in "0123456789abcdef" for character in source_commit
    ):
        raise SystemExit(
            f"Failed to resolve the exact source commit: {completed.stderr.strip()}"
        )
    return source_commit


def compose_environment() -> dict[str, str]:
    project = f"trialmark-verify-{uuid.uuid4().hex}"
    # Keep the selected Docker client/context, never the operator's application settings.
    env = {
        key: value for key, value in os.environ.items()
        if key.upper() in {
            "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
            "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG",
            "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY",
        }
    }
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    env["COMPOSE_PROJECT_NAME"] = project
    env["AB_COMPOSE_IMAGE"] = f"{SERVICE_NAME}:{project}"
    env["AB_COMPOSE_PORT"] = "127.0.0.1::8008"
    env["AB_API_TOKEN"] = WRITE_TOKEN
    env["AB_READONLY_API_TOKEN"] = READONLY_TOKEN
    env["AB_WORKSPACE_SIGNING_KEY"] = WORKSPACE_SIGNING_KEY
    env["GIT_SHA"] = resolve_source_commit()
    env["AB_SEED_DEMO_ON_STARTUP"] = "true"
    return env


def compose(env: dict[str, str], *args: str) -> list[str]:
    return [
        "docker", "compose", "-f", str(ROOT_DIR / "docker-compose.yml"),
        "-p", env["COMPOSE_PROJECT_NAME"], *args,
    ]


def require_local_docker(env: dict[str, str]) -> None:
    # A port published by a remote daemon could belong to an unrelated server here.
    local_sockets = ("unix:///", "npipe:////./pipe/")
    host = env.get("DOCKER_HOST")
    if host and not env.get("DOCKER_CONTEXT") and not host.startswith(local_sockets):
        raise SystemExit("Verification requires a local DOCKER_HOST (Unix socket or named pipe)")
    result = subprocess.run(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        cwd=ROOT_DIR, env=env, check=False, capture_output=True, text=True,
    )
    if result.returncode or not result.stdout.strip().startswith(local_sockets):
        raise SystemExit("Verification requires a local Docker context (Unix socket or named pipe)")


def published_port(env: dict[str, str]) -> int:
    result = subprocess.run(
        compose(env, "port", SERVICE_NAME, "8008"),
        cwd=ROOT_DIR, env=env, check=False, capture_output=True, text=True,
    )
    match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", result.stdout.strip())
    if result.returncode or not match or not 1 <= int(match[1]) <= 65535:
        raise SystemExit("Failed to resolve a single loopback port for the verification project")
    return int(match[1])


def run_step(label: str, command: list[str], *, env: dict[str, str]) -> None:
    print(f"[docker-verify] {label}: {' '.join(command)}")
    completed = subprocess.run(
        command,
        cwd=ROOT_DIR,
        env=env,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def http_request(
    method: str,
    path: str,
    *,
    port: int,
    token: str | None = None,
    payload: dict[str, object] | None = None,
    timeout: float = 5,
) -> tuple[int, str]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    # Connect directly. Never forward credentials via a proxy or HTTP redirect.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, path, body=data, headers=headers)
        with connection.getresponse() as response:
            return response.status, response.read().decode("utf-8")
    except (OSError, http.client.HTTPException) as exc:
        return 0, str(exc)
    finally:
        connection.close()


def assert_runtime_is_unprivileged(env: dict[str, str]) -> None:
    """The image must run as a non-root user, and /app/data must stay writable for it."""
    completed = subprocess.run(
        compose(env, "exec", "-T", SERVICE_NAME, "python", "-c", "import os; print(os.getuid())"),
        cwd=ROOT_DIR,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise SystemExit(f"Failed to read container uid: {completed.stderr.strip()}")
    uid = completed.stdout.strip()
    if uid == "0":
        raise SystemExit("Container runs as root — expected an unprivileged USER in the Dockerfile")
    print(f"[docker-verify] container runs as uid {uid}")

    probe = subprocess.run(
        compose(
            env, "exec", "-T", SERVICE_NAME,
            "python", "-c",
            "import os, pathlib; p = pathlib.Path(os.environ['AB_DB_PATH']).parent / '.write-probe'; "
            "p.write_text('ok'); p.unlink(); print('writable')",
        ),
        cwd=ROOT_DIR,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        raise SystemExit(f"Data directory is not writable by the unprivileged user: {probe.stderr.strip()}")


def assert_b08_runtime_contract(env: dict[str, str], port: int) -> None:
    installed_payload = subprocess.run(
        compose(
            env, "exec", "-T", SERVICE_NAME, "python", "-c",
            "import importlib.metadata as m, json, sysconfig; "
            "d = next(d for d in m.distributions(path=[sysconfig.get_path('purelib')]) "
            "if d.metadata['Name'] == 'trialmark'); "
            "print(json.dumps([str(p) for p in d.files or ()]))",
        ),
        cwd=ROOT_DIR,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if installed_payload.returncode != 0:
        raise SystemExit(f"Cannot inspect installed Trialmark wheel: {installed_payload.stderr.strip()}")
    if "app/backend/app/evidence/public_pilot_abx.py" in json.loads(installed_payload.stdout):
        raise SystemExit("Installed Trialmark wheel includes the repository-only benchmark packer")

    cli = subprocess.run(
        compose(env, "exec", "-T", SERVICE_NAME, "trialmark", "--help"),
        cwd=ROOT_DIR,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if cli.returncode != 0 or "usage: trialmark" not in cli.stdout:
        raise SystemExit(
            "Trialmark CLI is unavailable in the image: "
            f"{cli.stderr.strip() or cli.stdout.strip()}"
        )

    build_info_result = subprocess.run(
        compose(
            env,
            "exec",
            "-T",
            SERVICE_NAME,
            "python",
            "-c",
            "from pathlib import Path; print(Path('/app/app/backend/BUILD_INFO.json').read_text())",
        ),
        cwd=ROOT_DIR,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if build_info_result.returncode != 0:
        raise SystemExit(
            "Failed to read BUILD_INFO.json from the image: "
            f"{build_info_result.stderr.strip()}"
        )
    try:
        build_info = json.loads(build_info_result.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit("Image BUILD_INFO.json is not valid JSON") from error
    if build_info.get("git_commit") != env["GIT_SHA"]:
        raise SystemExit(
            "Image BUILD_INFO.json does not match the source commit: "
            f"{build_info.get('git_commit')} != {env['GIT_SHA']}"
        )
    if build_info.get("dirty") is not False:
        raise SystemExit("Image BUILD_INFO.json must record dirty=false")
    tracked_digest = build_info.get("tracked_digest")
    if not isinstance(tracked_digest, str) or not tracked_digest.startswith("sha256:"):
        raise SystemExit("Image BUILD_INFO.json has no tracked source digest")

    runs_status, runs_body = http_request("GET", "/api/v2/runs", port=port, token=env["AB_READONLY_API_TOKEN"])
    if runs_status != 200:
        raise SystemExit(f"Startup seed portfolio failed: {runs_status} {runs_body}")
    runs_payload = json.loads(runs_body)
    protocol_ids: set[str] = set()
    for run in runs_payload.get("runs", []):
        detail_status, detail_body = http_request(
            "GET",
            f"/api/v2/runs/{run['run_id']}",
            port=port,
            token=env["AB_READONLY_API_TOKEN"],
        )
        if detail_status != 200:
            raise SystemExit(
                f"Startup-seeded run detail failed: {detail_status} {detail_body}"
            )
        detail = json.loads(detail_body)
        protocol_id = detail.get("protocol", {}).get("protocol", {}).get("protocol_id")
        if isinstance(protocol_id, str):
            protocol_ids.add(protocol_id)
    missing_protocols = EXPECTED_ASOS_PROTOCOL_IDS - protocol_ids
    if missing_protocols:
        raise SystemExit(
            "Container startup did not seed the expected ASOS runs: "
            + ", ".join(sorted(missing_protocols))
        )

    print("[docker-verify] Trialmark CLI, build identity, and startup seed passed")


def assert_modelled_run_response(example: str, status: int, body: str) -> None:
    label = f"MODELLED example {example}"
    if status != 201:
        raise SystemExit(f"{label} failed POST /api/v2/runs: {status} {body}")

    _, expected_protocol, expected_effect, expected_guardrails = MODELLED_RUNS[example]
    try:
        payload = json.loads(body)
        protocol = payload["protocol"]["protocol"]["protocol_id"]
        run_status = payload["run"]["status"]
        estimates = payload["estimates"]
        by_metric = {estimate["lineage"]["metric"]["metric_id"]: estimate for estimate in estimates}
        checkout = by_metric.pop("metric_checkout_conversion")
        effect_matches = math.isclose(
            checkout["point_estimate"], expected_effect, rel_tol=0.0, abs_tol=1e-6,
        )
        guardrails = {}
        for metric, estimate in by_metric.items():
            details = estimate["extensions"]["trialmark.guardrail"]
            guardrails[metric] = (details["code"], details["status"])
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"{label} returned an invalid run response") from error

    if protocol != expected_protocol or run_status != "succeeded":
        raise SystemExit(f"{label} returned protocol {protocol!r} with status {run_status!r}")
    if not effect_matches:
        raise SystemExit(f"{label} returned an unexpected checkout conversion effect")
    if len(estimates) != 1 + len(expected_guardrails) or guardrails != expected_guardrails:
        raise SystemExit(f"{label} returned unexpected guardrail outcomes: {guardrails}")


def assert_modelled_runs(port: int, token: str) -> None:
    """Submit two analysis runs to the disposable verification database."""
    for example, (row, _, _, _) in MODELLED_RUNS.items():
        status, body = http_request(
            "POST", "/api/v2/runs", port=port, token=token,
            payload={"example": example, "unit": "assigned_users", "csv_row": row},
            timeout=30,
        )
        assert_modelled_run_response(example, status, body)
        print(f"[docker-verify] MODELLED example {example} passed")


def wait_for_health(timeout_seconds: float, port: int) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        status_code, _ = http_request("GET", "/health", port=port)
        if status_code == 200:
            return
        time.sleep(2)
    raise SystemExit("Timed out waiting for docker compose health endpoint")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument(
        "--preserve",
        action="store_true",
        help="Keep the isolated verification stack for debugging, even on failure. Prints a cleanup command.",
    )
    args = parser.parse_args()

    env = compose_environment()
    require_local_docker(env)
    run_step("docker compose config", compose(env, "config", "--quiet"), env=env)
    down = compose(env, "down", "-v")
    remove_image = ["docker", "image", "rm", env["AB_COMPOSE_IMAGE"]]
    # The same local Docker context must be selected for manual cleanup.
    cleanup_env = [
        "env", "-u", "COMPOSE_ENV_FILES", "COMPOSE_DISABLE_ENV_FILE=1",
        *(f"{key}={env[key]}" for key in ("GIT_SHA", "AB_COMPOSE_IMAGE", "AB_COMPOSE_PORT")),
    ]
    cleanup = f"{shlex.join([*cleanup_env, *down])} && {shlex.join(remove_image)}"
    if args.preserve:
        print(f"[docker-verify] Preserve enabled. Cleanup (POSIX shell): {cleanup}", flush=True)

    try:
        run_step("docker compose up", compose(env, "up", "-d", "--build"), env=env)
        port = published_port(env)
        print(f"[docker-verify] URL: http://127.0.0.1:{port}", flush=True)
        wait_for_health(args.timeout_seconds, port)
        assert_runtime_is_unprivileged(env)
        assert_b08_runtime_contract(env, port)
        assert_modelled_runs(port, env["AB_API_TOKEN"])

        readonly_ready_status, readonly_ready_body = http_request(
            "GET",
            "/readyz",
            port=port,
            token=env["AB_READONLY_API_TOKEN"],
        )
        if readonly_ready_status != 200:
            raise SystemExit(
                f"Readonly token failed readiness check: {readonly_ready_status} {readonly_ready_body}"
            )

        diagnostics_status, diagnostics_body = http_request(
            "GET",
            "/api/v1/diagnostics",
            port=port,
            token=env["AB_READONLY_API_TOKEN"],
        )
        if diagnostics_status != 200:
            raise SystemExit(
                f"Readonly token failed diagnostics check: {diagnostics_status} {diagnostics_body}"
            )
        diagnostics_payload = json.loads(diagnostics_body)
        if diagnostics_payload["auth"]["mode"] != "dual_token":
            raise SystemExit(
                f"Expected dual_token auth mode in diagnostics, got {diagnostics_payload['auth']['mode']}"
            )
        if diagnostics_payload["storage"]["workspace_signature_enabled"] is not True:
            raise SystemExit("Expected workspace signature mode to be enabled in diagnostics")

        calculation_payload = {
            "metric_type": "binary",
            "baseline_value": 0.042,
            "mde_pct": 5,
            "alpha": 0.05,
            "power": 0.8,
            "expected_daily_traffic": 12000,
            "audience_share_in_test": 0.6,
            "traffic_split": [50, 50],
            "variants_count": 2,
        }
        # Read scope means "cannot change stored state": stateless compute POSTs
        # are allowed, repository mutations are rejected.
        readonly_calc_status, readonly_calc_body = http_request(
            "POST",
            "/api/v1/calculate",
            port=port,
            token=env["AB_READONLY_API_TOKEN"],
            payload=calculation_payload,
        )
        if readonly_calc_status != 200:
            raise SystemExit(
                f"Readonly token should be allowed stateless POST /api/v1/calculate, got {readonly_calc_status} {readonly_calc_body}"
            )
        readonly_mutation_status, readonly_mutation_body = http_request(
            "POST",
            "/api/v1/templates",
            port=port,
            token=env["AB_READONLY_API_TOKEN"],
            payload={"name": "verify", "description": "verify", "payload": {}},
        )
        if readonly_mutation_status != 403:
            raise SystemExit(
                f"Readonly token should be rejected for mutating POST /api/v1/templates, got {readonly_mutation_status} {readonly_mutation_body}"
            )
        readonly_error_payload = json.loads(readonly_mutation_body)
        if readonly_error_payload.get("error_code") != "forbidden":
            raise SystemExit(
                f"Readonly mutation should return forbidden error code, got {readonly_error_payload}"
            )

        write_calc_status, write_calc_body = http_request(
            "POST",
            "/api/v1/calculate",
            port=port,
            token=env["AB_API_TOKEN"],
            payload=calculation_payload,
        )
        if write_calc_status != 200:
            raise SystemExit(
                f"Write token failed POST /api/v1/calculate: {write_calc_status} {write_calc_body}"
            )

        project_payload = {
            "project": {
                "project_name": "Docker verification workspace",
                "domain": "e-commerce",
                "product_type": "web app",
                "platform": "web",
                "market": "US",
                "project_description": "Verification project for signed workspace backups.",
            },
            "hypothesis": {
                "change_description": "Simplify checkout",
                "target_audience": "new users",
                "business_problem": "checkout abandonment",
                "hypothesis_statement": "If checkout is shorter, conversion will improve.",
                "what_to_validate": "conversion impact",
                "desired_result": "measurable uplift",
            },
            "setup": {
                "experiment_type": "ab",
                "randomization_unit": "user",
                "traffic_split": [50, 50],
                "expected_daily_traffic": 12000,
                "audience_share_in_test": 0.6,
                "variants_count": 2,
                "inclusion_criteria": "new users only",
                "exclusion_criteria": "internal staff",
            },
            "metrics": {
                "primary_metric_name": "purchase_conversion",
                "metric_type": "binary",
                "baseline_value": 0.042,
                "expected_uplift_pct": 8,
                "mde_pct": 5,
                "alpha": 0.05,
                "power": 0.8,
                "secondary_metrics": ["add_to_cart_rate"],
                "guardrail_metrics": [
                    {
                        "name": "Payment error rate",
                        "metric_type": "binary",
                        "baseline_rate": 2.4,
                    }
                ],
            },
            "constraints": {
                "seasonality_present": False,
                "active_campaigns_present": False,
                "returning_users_present": True,
                "interference_risk": "low",
                "technical_constraints": "none",
                "legal_or_ethics_constraints": "none",
                "known_risks": "none",
                "deadline_pressure": "low",
                "long_test_possible": True,
            },
            "additional_context": {
                "llm_context": "",
            },
        }
        create_project_status, create_project_body = http_request(
            "POST",
            "/api/v1/projects",
            port=port,
            token=env["AB_API_TOKEN"],
            payload=project_payload,
        )
        if create_project_status != 200:
            raise SystemExit(
                f"Write token failed POST /api/v1/projects: {create_project_status} {create_project_body}"
            )

        export_workspace_status, export_workspace_body = http_request(
            "GET",
            "/api/v1/workspace/export",
            port=port,
            token=env["AB_API_TOKEN"],
        )
        if export_workspace_status != 200:
            raise SystemExit(
                f"Write token failed GET /api/v1/workspace/export: {export_workspace_status} {export_workspace_body}"
            )
        exported_workspace = json.loads(export_workspace_body)
        signature = str(exported_workspace.get("integrity", {}).get("signature_hmac_sha256", ""))
        if len(signature) != 64:
            raise SystemExit("Expected signed workspace export from docker runtime")

        validate_workspace_status, validate_workspace_body = http_request(
            "POST",
            "/api/v1/workspace/validate",
            port=port,
            token=env["AB_API_TOKEN"],
            payload=exported_workspace,
        )
        if validate_workspace_status != 200:
            raise SystemExit(
                f"Write token failed POST /api/v1/workspace/validate: {validate_workspace_status} {validate_workspace_body}"
            )
        validation_payload = json.loads(validate_workspace_body)
        if validation_payload.get("signature_verified") is not True:
            raise SystemExit(
                f"Expected signature_verified=true from workspace validation, got {validation_payload}"
            )

        import_workspace_status, import_workspace_body = http_request(
            "POST",
            "/api/v1/workspace/import",
            port=port,
            token=env["AB_API_TOKEN"],
            payload=exported_workspace,
        )
        if import_workspace_status != 200:
            raise SystemExit(
                f"Write token failed POST /api/v1/workspace/import: {import_workspace_status} {import_workspace_body}"
            )
    finally:
        if not args.preserve:
            original_error = sys.exception()
            try:
                run_step("docker compose down", down, env=env)
                run_step("remove verification image", remove_image, env=env)
            except (OSError, SystemExit) as exc:
                print(f"[docker-verify] Cleanup failed ({exc}). Retry (POSIX shell): {cleanup}", file=sys.stderr)
                if original_error is None:
                    raise
    print("[docker-verify] docker compose secure flow passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
