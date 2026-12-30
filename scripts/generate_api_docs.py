from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.backend.app.main import app

OUTPUT_PATH = ROOT_DIR / "docs" / "API.md"

ROUTE_EXAMPLES = {
    "/health": 'curl http://127.0.0.1:8008/health',
    "/readyz": 'curl http://127.0.0.1:8008/readyz',
    "/api/v1/diagnostics": 'curl http://127.0.0.1:8008/api/v1/diagnostics',
    "/api/v1/admin/retention/purge": (
        'curl -fsS -X POST http://127.0.0.1:8008/api/v1/admin/retention/purge \\\n'
        '  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"'
    ),
    "/api/v1/audit": (
        'curl "http://127.0.0.1:8008/api/v1/audit?action=api_key_used" \\\n'
        '  -H "X-API-Key: YOUR_READ_OR_WRITE_KEY"'
    ),
    "/api/v1/audit/export": (
        'curl "http://127.0.0.1:8008/api/v1/audit/export?action=api_key_created" \\\n'
        '  -H "X-API-Key: YOUR_WRITE_KEY"'
    ),
    "/api/v1/calculate": (
        'curl -X POST http://127.0.0.1:8008/api/v1/calculate \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  -d "{\\"metric_type\\":\\"binary\\",\\"baseline_value\\":0.042,\\"mde_pct\\":5,\\"alpha\\":0.05,\\"power\\":0.8,\\"expected_daily_traffic\\":12000,\\"audience_share_in_test\\":0.6,\\"traffic_split\\":[50,50],\\"variants_count\\":2}"'
    ),
    "/api/v1/analyze": (
        'curl -X POST http://127.0.0.1:8008/api/v1/analyze \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  -d @docs/demo/sample-project.json'
    ),
    "/api/v1/projects": 'curl http://127.0.0.1:8008/api/v1/projects',
    "/api/v1/projects/{project_id}/history": (
        'curl "http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/history?analysis_limit=5&export_limit=5"'
    ),
    "/api/v1/projects/{project_id}/revisions": (
        'curl "http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/revisions?limit=5"'
    ),
    ("GET", "/api/v1/projects/compare"): (
        'curl "http://127.0.0.1:8008/api/v1/projects/compare?base_id=BASE&candidate_id=CANDIDATE"'
    ),
    ("POST", "/api/v1/projects/compare"): (
        'curl -X POST "http://127.0.0.1:8008/api/v1/projects/compare?include_monte_carlo=true" \\\n'
        '  -H "Content-Type: application/json" \\\n'
        r'  -d "{\"project_ids\":[\"BASE\",\"CANDIDATE\"],\"analysis_run_ids\":{\"BASE\":\"BASE_RUN\"}}"'
    ),
    ("POST", "/api/v1/export/comparison"): (
        'curl -X POST http://127.0.0.1:8008/api/v1/export/comparison \\\n'
        '  -H "Content-Type: application/json" \\\n'
        r'  -d "{\"project_ids\":[\"BASE\",\"CANDIDATE\"],\"analysis_run_ids\":{\"BASE\":\"BASE_RUN\"},\"format\":\"markdown\"}"'
    ),
    ("GET", "/api/v1/keys"): (
        'curl http://127.0.0.1:8008/api/v1/keys \\\n'
        '  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"'
    ),
    ("POST", "/api/v1/keys"): (
        'curl -X POST http://127.0.0.1:8008/api/v1/keys \\\n'
        '  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN" \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  -d "{\\"name\\":\\"Partner read key\\",\\"scope\\":\\"read\\",\\"rate_limit_requests\\":60,\\"rate_limit_window_seconds\\":60}"'
    ),
    ("DELETE", "/api/v1/keys/{api_key_id}"): (
        'curl -X DELETE http://127.0.0.1:8008/api/v1/keys/KEY_ID \\\n'
        '  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"'
    ),
    ("POST", "/api/v1/keys/{api_key_id}/revoke"): (
        'curl -X POST http://127.0.0.1:8008/api/v1/keys/KEY_ID/revoke \\\n'
        '  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"'
    ),
    "/api/v1/workspace/export": (
        'curl --fail --output workspace-backup.json http://127.0.0.1:8008/api/v1/workspace/export'
    ),
    "/api/v1/workspace/validate": (
        'curl --fail http://127.0.0.1:8008/api/v1/workspace/validate \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  --data-binary @workspace-backup.json'
    ),
    "/api/v1/workspace/import": (
        'curl --fail http://127.0.0.1:8008/api/v1/workspace/import \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  --data-binary @workspace-backup.json'
    ),
    "/api/v1/projects/{project_id}/restore": (
        'curl -X POST http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/restore'
    ),
    "/api/v1/export/markdown": (
        'curl -X POST http://127.0.0.1:8008/api/v1/export/markdown \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  -d @report.json'
    ),
}

WORKSPACE_ROUTES = ("/api/v1/workspace/export", "/api/v1/workspace/validate", "/api/v1/workspace/import")

SECTION_ORDER = [
    "Health",
    "Readiness",
    "Diagnostics",
    "Audit",
    "Deterministic analysis",
    "Keys",
    "Project storage",
    "Project activity",
    "Comparison",
    "Workspace",
    "Report export",
    "Other",
]


def classify_route(path: str) -> str:
    if path == "/health":
        return "Health"
    if path == "/readyz":
        return "Readiness"
    if path == "/api/v1/diagnostics":
        return "Diagnostics"
    if path in {"/api/v1/audit", "/api/v1/audit/export"}:
        return "Audit"
    if path in {"/api/v1/calculate", "/api/v1/design", "/api/v1/analyze", "/api/v1/llm/advice"}:
        return "Deterministic analysis"
    if path in {"/api/v1/keys", "/api/v1/keys/{api_key_id}", "/api/v1/keys/{api_key_id}/revoke"}:
        return "Keys"
    if path in {"/api/v1/projects", "/api/v1/projects/{project_id}"}:
        return "Project storage"
    if path in {
        "/api/v1/projects/{project_id}/history",
        "/api/v1/projects/{project_id}/revisions",
        "/api/v1/projects/{project_id}/analysis",
        "/api/v1/projects/{project_id}/analysis/{analysis_run_id}",
        "/api/v1/projects/{project_id}/exports",
        "/api/v1/projects/{project_id}/restore",
    }:
        return "Project activity"
    if path == "/api/v1/projects/compare":
        return "Comparison"
    if path in WORKSPACE_ROUTES:
        return "Workspace"
    if path in {"/api/v1/export/markdown", "/api/v1/export/html"}:
        return "Report export"
    return "Other"


def render_route_block(path: str, method: str, operation: dict[str, object]) -> list[str]:
    lines = [f"### `{method.upper()} {path}`", ""]
    summary = operation.get("summary")
    description = operation.get("description")
    if isinstance(summary, str) and summary.strip():
        lines.append(summary.strip())
        lines.append("")
    if isinstance(description, str) and description.strip():
        lines.append(description.strip())
        lines.append("")
    example = ROUTE_EXAMPLES.get((method.upper(), path), ROUTE_EXAMPLES.get(path))
    if example:
        lines.append("```bash")
        lines.append(example)
        lines.append("```")
        lines.append("")
    return lines


def generate_api_markdown() -> str:
    openapi = app.openapi()
    paths = openapi.get("paths", {})
    grouped: dict[str, list[tuple[str, str, dict[str, object]]]] = {section: [] for section in SECTION_ORDER}

    for path in sorted(paths):
        for method in sorted(paths[path]):
            operation = paths[path][method]
            grouped.setdefault(classify_route(path), []).append((path, method, operation))

    lines: list[str] = [
        "# API",
        "",
        "This file is generated from FastAPI OpenAPI metadata via `python scripts/generate_api_docs.py`.",
        "",
        "Base URL:",
        "",
        "```text",
        "http://127.0.0.1:8008",
        "```",
        "",
    ]

    for section in SECTION_ORDER:
        routes = grouped.get(section, [])
        if not routes:
            continue
        lines.append(f"## {section}")
        lines.append("")
        if section == "Workspace":
            routes.sort(key=lambda route: WORKSPACE_ROUTES.index(route[0]))
            lines.extend(
                [
                    "Choose a new filename for each export. On the destination server, validate the unchanged file.",
                    "Check that `status` is `valid` and that `counts` match the source backup before importing.",
                    "Each import creates new copies of the projects.",
                    "",
                ]
            )
        for path, method, operation in routes:
            lines.extend(render_route_block(path, method, operation))

    lines.extend(
        [
            "## Validation notes",
            "",
            "- supported variant count is `2..10`",
            "- binary baselines must be between `0` and `1`",
            "- continuous metrics require positive `baseline_value` and `std_dev`",
            "- `traffic_split` length must match `variants_count`",
            "- malformed request bodies return `422`",
            "- domain errors return structured `400`",
            "- when `AB_API_TOKEN`, `AB_READONLY_API_TOKEN`, or database-backed API keys are configured, protected runtime routes still accept `Authorization: Bearer` or `X-API-Key`",
            "- `/docs`, `/redoc`, and `/openapi.json` remain public even when auth is enabled; only protected API routes and `/readyz` require a token",
            "- read-only credentials allow reads and stateless calculations. Project mutations require write access",
            "- managing keys or webhooks requires the static `AB_ADMIN_TOKEN`. Retention previews and deletions require the same token except on an open local installation",
            "- a missing operator configuration returns `401` / `admin_token_not_configured`. With an admin token configured, a write key attempting an operator action receives `403` / `admin_token_required`",
            "- issued database API keys support only `read` or `write` scope (never `admin`); they are stored as SHA-256 hashes, the plaintext secret is returned only once at creation time, and revoked keys are rejected",
            "- per-key rate-limit overrides apply only to requests authenticated with a database API key; legacy shared tokens continue to use the global limiter",
            "- all API responses include `X-Request-ID` and `X-Process-Time-Ms` headers",
            "- error responses also include `error_code`, `status_code`, `request_id`, and `X-Error-Code`",
            "- diagnostics expose in-memory runtime counters plus the active guardrail configuration for security headers, rate limiting, auth throttling, and request-body limits",
            "- `GET /readyz` returns `503` when required runtime dependencies are degraded",
            "",
            "## Contract generation",
            "",
            "- TypeScript contracts: `python scripts/generate_frontend_api_types.py`",
            "- API docs markdown: `python scripts/generate_api_docs.py`",
            "",
        ]
    )

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if the generated markdown is out of date instead of rewriting it.",
    )
    args = parser.parse_args()

    markdown = generate_api_markdown()

    if args.check:
        if not OUTPUT_PATH.exists() or OUTPUT_PATH.read_text(encoding="utf-8") != markdown:
            print(f"{OUTPUT_PATH} is out of date")
            return 1
        print(f"{OUTPUT_PATH} is up to date")
        return 0

    OUTPUT_PATH.write_text(markdown, encoding="utf-8", newline="\n")
    print(f"Wrote {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
