---
title: "API"
editUrl: "https://github.com/brownjuly2003-code/ab-test-research-designer/edit/main/docs/API.md"
---

# API

This file is generated from FastAPI OpenAPI metadata via `python scripts/generate_api_docs.py`.

Base URL:

```text
http://127.0.0.1:8008
```

## Health

### `GET /health`

Health

```bash
curl http://127.0.0.1:8008/health
```

## Readiness

### `GET /readyz`

Readyz

```bash
curl http://127.0.0.1:8008/readyz
```

## Diagnostics

### `GET /api/v1/diagnostics`

Diagnostics

```bash
curl http://127.0.0.1:8008/api/v1/diagnostics
```

## Audit

### `GET /api/v1/audit`

Get Audit Log

```bash
curl "http://127.0.0.1:8008/api/v1/audit?action=api_key_used" \
  -H "X-API-Key: YOUR_READ_OR_WRITE_KEY"
```

### `GET /api/v1/audit/export`

Export Audit Log

```bash
curl "http://127.0.0.1:8008/api/v1/audit/export?action=api_key_created" \
  -H "X-API-Key: YOUR_WRITE_KEY"
```

## Deterministic analysis

### `POST /api/v1/analyze`

Analyze

```bash
curl -X POST http://127.0.0.1:8008/api/v1/analyze \
  -H "Content-Type: application/json" \
  -d @docs/demo/sample-project.json
```

### `POST /api/v1/calculate`

Calculate

```bash
curl -X POST http://127.0.0.1:8008/api/v1/calculate \
  -H "Content-Type: application/json" \
  -d "{\"metric_type\":\"binary\",\"baseline_value\":0.042,\"mde_pct\":5,\"alpha\":0.05,\"power\":0.8,\"expected_daily_traffic\":12000,\"audience_share_in_test\":0.6,\"traffic_split\":[50,50],\"variants_count\":2}"
```

### `POST /api/v1/design`

Design

### `POST /api/v1/llm/advice`

Llm Advice

## Keys

### `GET /api/v1/keys`

List Api Keys

```bash
curl http://127.0.0.1:8008/api/v1/keys \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

### `POST /api/v1/keys`

Create Api Key

```bash
curl -X POST http://127.0.0.1:8008/api/v1/keys \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"Partner read key\",\"scope\":\"read\",\"rate_limit_requests\":60,\"rate_limit_window_seconds\":60}"
```

### `DELETE /api/v1/keys/{api_key_id}`

Delete Api Key

```bash
curl -X DELETE http://127.0.0.1:8008/api/v1/keys/KEY_ID \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

### `POST /api/v1/keys/{api_key_id}/revoke`

Revoke Api Key

```bash
curl -X POST http://127.0.0.1:8008/api/v1/keys/KEY_ID/revoke \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

## Project storage

### `GET /api/v1/projects`

List Projects

```bash
curl http://127.0.0.1:8008/api/v1/projects
```

### `POST /api/v1/projects`

Create Project

```bash
curl http://127.0.0.1:8008/api/v1/projects
```

### `DELETE /api/v1/projects/{project_id}`

Delete Project

### `GET /api/v1/projects/{project_id}`

Get Project

### `PUT /api/v1/projects/{project_id}`

Update Project

## Project activity

### `POST /api/v1/projects/{project_id}/analysis`

Record Project Analysis

### `GET /api/v1/projects/{project_id}/analysis/{analysis_run_id}`

Get Project Analysis Run

### `POST /api/v1/projects/{project_id}/exports`

Record Project Export

### `GET /api/v1/projects/{project_id}/history`

Get Project History

```bash
curl "http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/history?analysis_limit=5&export_limit=5"
```

### `POST /api/v1/projects/{project_id}/restore`

Restore Project

```bash
curl -X POST http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/restore
```

### `GET /api/v1/projects/{project_id}/revisions`

Get Project Revisions

```bash
curl "http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/revisions?limit=5"
```

## Comparison

### `GET /api/v1/projects/compare`

Compare Projects

```bash
curl "http://127.0.0.1:8008/api/v1/projects/compare?base_id=BASE&candidate_id=CANDIDATE"
```

### `POST /api/v1/projects/compare`

Compare Multiple Projects

```bash
curl -X POST "http://127.0.0.1:8008/api/v1/projects/compare?include_monte_carlo=true" \
  -H "Content-Type: application/json" \
  -d "{\"project_ids\":[\"BASE\",\"CANDIDATE\"],\"analysis_run_ids\":{\"BASE\":\"BASE_RUN\"}}"
```

## Workspace

Choose a new filename for each export. On the destination server, validate the unchanged file.
Check that `status` is `valid` and that `counts` match the source backup before importing.
Each import creates new copies of the projects.

### `GET /api/v1/workspace/export`

Export Workspace

```bash
curl --fail --output workspace-backup.json http://127.0.0.1:8008/api/v1/workspace/export
```

### `POST /api/v1/workspace/validate`

Validate Workspace

```bash
curl --fail http://127.0.0.1:8008/api/v1/workspace/validate \
  -H "Content-Type: application/json" \
  --data-binary @workspace-backup.json
```

### `POST /api/v1/workspace/import`

Import Workspace

```bash
curl --fail http://127.0.0.1:8008/api/v1/workspace/import \
  -H "Content-Type: application/json" \
  --data-binary @workspace-backup.json
```

## Report export

### `POST /api/v1/export/html`

Export Html

### `POST /api/v1/export/markdown`

Export Markdown

```bash
curl -X POST http://127.0.0.1:8008/api/v1/export/markdown \
  -H "Content-Type: application/json" \
  -d @report.json
```

## Other

### `POST /api/v1/admin/retention/purge`

Purge Retention

Preview or apply retention windows.

Requires `AB_ADMIN_TOKEN` except on an open local installation. An omitted
body previews the configured windows. Only the JSON boolean `"dry_run": false`
deletes rows. The `purged` object gives counts per table in both modes.

Set `exposures_days`, `conversions_days`, `audit_days` and
`webhook_deliveries_days` to nonnegative integers. Omitted or null fields
use their `AB_RETENTION_*_DAYS` defaults. Set a field to `0` to skip that
table. Unknown fields and invalid windows return `422`.

Only completed deliveries older than the cutoff qualify. An audit event
stays until all its deliveries have been removed.

```bash
curl -fsS -X POST http://127.0.0.1:8008/api/v1/admin/retention/purge \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

### `POST /api/v1/assignment/preview`

Assignment Preview

### `POST /api/v1/experiments/{experiment_id}/assign`

Assign Experiment

### `POST /api/v1/experiments/{experiment_id}/conversions`

Ingest Conversions

### `GET /api/v1/experiments/{experiment_id}/decision`

Get Decision

Decision Readout — one synthesized ship / no-ship / keep-running verdict over the same
live-stats signals (SRM, frequentist effect/CI, Bayesian P(B>A), sequential crossing),
gated by the practical-significance policy (ADR 0001). No new statistics; see
services/decision_service.py.

### `POST /api/v1/experiments/{experiment_id}/exclusions`

Ingest Exclusions

Ingest manual deny-list exclusions for the bot / fraud filter (P4.4). First-write-wins per
user (the first reason sticks); the live-stats rollup drops excluded users — resolved to their
canonical id — from every aggregate, alongside the automatic rate-spike heuristic. The raw
events are never deleted, so an exclusion is a reversible read-time filter.

### `POST /api/v1/experiments/{experiment_id}/exposures`

Ingest Exposures

### `POST /api/v1/experiments/{experiment_id}/holdout`

Ingest Holdout

Ingest holdout members — users held back from the rollout (F5). Recorded as
``variation_index = -1`` exposures (first-write-wins per user); the live-stats read compares
the pooled treated arms against this held-back group to measure the rollout's cumulative
effect. Holdout outcomes ride the ordinary conversion stream under the primary metric name.

### `POST /api/v1/experiments/{experiment_id}/identities`

Ingest Identities

Ingest anonymous → canonical identity links (P4.3). First-write-wins per anonymous id;
the live-stats rollup folds each user's exposures and conversions onto their canonical id, so
a person exposed while anonymous and re-exposed / converting after login is counted once
instead of inflating SRM and the conversion rate. A self-link is a no-op and is skipped.

### `GET /api/v1/experiments/{experiment_id}/ingestion`

Get Ingestion Summary

### `GET /api/v1/experiments/{experiment_id}/live-stats`

Get Live Stats

Phase D — live SRM / frequentist / Bayesian / sequential read over the current
deduplicated exposures and conversions. Recomputed on demand (the dashboard polls);
there is no separate scheduler process in the local-first MVP.

### `POST /api/v1/experiments/{experiment_id}/pre-period`

Ingest Pre Period Values

Ingest per-user pre-experiment covariate values for CUPED (E5). First-write-wins
per user; the covariate enables variance reduction on the continuous live-stats.

### `POST /api/v1/experiments/{experiment_id}/strata`

Ingest Strata

Ingest one categorical stratum per user for post-stratification (F3b). First-write-wins
per user; the stratum lets the live-stats read estimate the effect within each stratum and
recombine it, reducing variance when the stratum explains outcome variation.

### `POST /api/v1/export/comparison`

Export Comparison

```bash
curl -X POST http://127.0.0.1:8008/api/v1/export/comparison \
  -H "Content-Type: application/json" \
  -d "{\"project_ids\":[\"BASE\",\"CANDIDATE\"],\"analysis_run_ids\":{\"BASE\":\"BASE_RUN\"},\"format\":\"markdown\"}"
```

### `POST /api/v1/export/html-standalone`

Export Html Standalone

### `POST /api/v1/hypotheses/generate`

Generate Hypotheses

### `POST /api/v1/multiple-testing`

Multiple Testing

### `POST /api/v1/projects/{project_id}/archive`

Archive Project

### `GET /api/v1/projects/{project_id}/report/csv`

Get Project Report Csv

### `GET /api/v1/projects/{project_id}/report/pdf`

Get Project Report Pdf

### `GET /api/v1/projects/{project_id}/report/xlsx`

Get Project Report Xlsx

### `POST /api/v1/results`

Results

### `POST /api/v1/results/categorical`

Categorical Results

### `POST /api/v1/results/omnibus`

Omnibus Results

### `POST /api/v1/results/paired`

Paired Results

### `POST /api/v1/results/ratio`

Ratio Results

### `POST /api/v1/results/survival`

Survival Results

### `POST /api/v1/sensitivity`

Sensitivity

### `POST /api/v1/simulate/bandit`

Simulate Bandit

### `GET /api/v1/slack/status`

Slack Status

### `POST /api/v1/srm-check`

Srm Check

### `GET /api/v1/templates`

List Templates

### `POST /api/v1/templates`

Create Template

### `DELETE /api/v1/templates/{template_id}`

Delete Template

### `GET /api/v1/templates/{template_id}`

Get Template

### `POST /api/v1/templates/{template_id}/use`

Use Template

### `GET /api/v1/webhooks`

List Webhooks

### `POST /api/v1/webhooks`

Create Webhook

### `DELETE /api/v1/webhooks/{subscription_id}`

Delete Webhook

### `GET /api/v1/webhooks/{subscription_id}`

Get Webhook

### `PATCH /api/v1/webhooks/{subscription_id}`

Update Webhook

### `GET /api/v1/webhooks/{subscription_id}/deliveries`

List Webhook Deliveries

List deliveries by the time of their latest attempt, newest first.

For older deliveries with only a success time, `last_attempt_at` returns
`delivered_at`. Entries without a timestamp come last. When timestamps
match or are both missing, higher event IDs come first.

The server filters by `status` before applying `limit` (default 50,
maximum 200). The `total` field counts all matching history entries.
Only `pending` and `retrying` entries with a non-null `next_attempt_at`
count toward the queue depth in `GET /api/v1/diagnostics`.

### `POST /api/v1/webhooks/{subscription_id}/test`

Test Webhook

### `GET /api/v2/runs`

List Runs

### `POST /api/v2/runs`

Start Modelled Run

Run one aggregate row against a fixed MODELLED protocol from the local examples.

### `GET /api/v2/runs/{run_id}`

Get Run

### `POST /api/v2/runs/{run_id}/decisions`

Record Persisted Decision

Record a decision or recover a previous submission.

Send an optional `idempotency_key` of 32 random lowercase hexadecimal characters.
For the same actor, role and parent analysis, retrying the same verdict and
trimmed rationale with that key returns the original run (HTTP 201).
A conflicting decision or an in-progress submission returns HTTP 409.
Omitting the key creates an independent decision on each submission.

### `POST /api/v2/runs/{run_id}/findings/{finding_id}:override`

Override Persisted Finding

### `POST /api/v2/runs/{run_id}/findings/{finding_id}:remediate`

Remediate Persisted Finding

### `GET /api/v2/runs/{run_id}:bundle`

Download Persisted Bundle

### `GET /api/v2/runs/{run_id}:review`

Download Review

Export a recorded modelled decision together with its parent analysis.

### `POST /api/v2/runs:verify`

Inspect Run Bundle

Inspect one ABX archive without extracting it or adding a run.

### `POST /api/v2/runs:verify-review`

Inspect Review

Verify a modelled review ZIP and its linked evidence without adding runs.

### `POST /slack/commands`

Slack Commands

### `POST /slack/events`

Slack Events

### `GET /slack/install`

Slack Install

### `POST /slack/interactive`

Slack Interactive

### `GET /slack/oauth/callback`

Slack Oauth Callback

## Validation notes

- supported variant count is `2..10`
- binary baselines must be between `0` and `1`
- continuous metrics require positive `baseline_value` and `std_dev`
- `traffic_split` length must match `variants_count`
- malformed request bodies return `422`
- domain errors return structured `400`
- when `AB_API_TOKEN`, `AB_READONLY_API_TOKEN`, or database-backed API keys are configured, protected runtime routes still accept `Authorization: Bearer` or `X-API-Key`
- `/docs`, `/redoc`, and `/openapi.json` remain public even when auth is enabled; only protected API routes and `/readyz` require a token
- read-only credentials allow reads and stateless calculations. Project mutations require write access
- managing keys or webhooks requires the static `AB_ADMIN_TOKEN`. Retention previews and deletions require the same token except on an open local installation
- a missing operator configuration returns `401` / `admin_token_not_configured`. With an admin token configured, a write key attempting an operator action receives `403` / `admin_token_required`
- issued database API keys support only `read` or `write` scope (never `admin`); they are stored as SHA-256 hashes, the plaintext secret is returned only once at creation time, and revoked keys are rejected
- per-key rate-limit overrides apply only to requests authenticated with a database API key; legacy shared tokens continue to use the global limiter
- all API responses include `X-Request-ID` and `X-Process-Time-Ms` headers
- error responses also include `error_code`, `status_code`, `request_id`, and `X-Error-Code`
- diagnostics expose in-memory runtime counters plus the active guardrail configuration for security headers, rate limiting, auth throttling, and request-body limits
- `GET /readyz` returns `503` when required runtime dependencies are degraded

## Contract generation

- TypeScript contracts: `python scripts/generate_frontend_api_types.py`
- API docs markdown: `python scripts/generate_api_docs.py`
