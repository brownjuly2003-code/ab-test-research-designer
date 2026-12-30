---
title: "Production deployment (PostgreSQL-first)"
editUrl: "https://github.com/brownjuly2003-code/ab-test-research-designer/edit/main/docs/PRODUCTION.md"
---

# Production deployment (PostgreSQL-first)

This guide covers running the backend as a durable production service on PostgreSQL. For the
container build, registry, and packaging mechanics (Docker / GHCR / optional Fly), see
[`docs/DEPLOY.md`](/ab-test-research-designer/guides/deploy/) — those steps are not repeated here. Publication acceptance is
GitHub (source, Actions, Pages, Releases, GHCR) plus the supported local runtime.

## Local / demo vs production

The default backend is SQLite, which is correct for local development and the local seeded demo
(`python scripts/run_local.py --seed-demo`). It is **not** durable for production: on any ephemeral
container filesystem the SQLite file is wiped on every redeploy or restart. A real production
deployment must run on PostgreSQL so experiment data, exposures, and conversions survive restarts.

## Fail-fast contract

When `AB_ENV` declares a production environment (`production` or `prod`), the service **requires** a
PostgreSQL `AB_DATABASE_URL` *and* auth material that can gate writes. It refuses to start otherwise:

- **Config validation** (`app/backend/app/config.py`): `AB_ENV=production` with a non-PostgreSQL
  `AB_DATABASE_URL` raises at `get_settings()` — the process never starts. The same validation raises
  the shared-token minimum length from 8 to **24 characters** in production (`AB_API_TOKEN`,
  `AB_READONLY_API_TOKEN`, `AB_ADMIN_TOKEN`), and since I-02 it also requires **auth material**:
  `get_settings()` raises `ValueError` unless at least one of `AB_API_TOKEN`, `AB_ADMIN_TOKEN`,
  `AB_API_KEYS_ONLY=true` or `AB_ALLOW_INSECURE_PRODUCTION=true` is set. A readonly token or
  `AB_PUBLIC_DEMO` alone is not enough — the error names the variables and never echoes a value.
- **Startup storage probe** (`app/backend/app/main.py`) checks that the backend uses PostgreSQL,
  the transaction allows writes and the database role has the project write privileges described
  [below](#health-and-readiness). A failed probe stops startup with the reason in a `RuntimeError`.
- **Startup auth gate** (`app/backend/app/main.py`): in production the app refuses to serve with no
  auth material, because every mutating endpoint would then accept anonymous callers. With
  `AB_API_KEYS_ONLY=true` and no `AB_ADMIN_TOKEN`, this gate requires at least one active
  write-scoped API key in the database.

Local / demo behaviour is unchanged: with the default `AB_ENV=local`, SQLite stays valid and the
8-character token minimum applies.

### Valid production auth bootstraps

Any **one** of these satisfies the startup auth gate — each ends with anonymous writes rejected:

| Bootstrap | What it gives you |
| --- | --- |
| `AB_API_TOKEN` | The write-scoped shared token. Simplest single-secret deployment. |
| `AB_ADMIN_TOKEN` | Operator credential for keys, webhooks and [retention](#retention-and-backup). Use it to issue the first write-scoped API key. Until a write key exists, project mutations answer `401`. A write key may also carry `role`, the approval role its holder decides under. A decision recorded through it says `role_source: credential`, which is the only role provenance the service verifies. |
| `AB_API_KEYS_ONLY=true` + an active **write**-scoped API key already in the database | Use this mode after retiring the admin token. Restore `AB_ADMIN_TOKEN` to manage keys or webhooks, preview retention or purge rows. |

A read-only token (`AB_READONLY_API_TOKEN`) or `AB_PUBLIC_DEMO` **alone** does not satisfy the gate.
Nothing would be open, but nothing could be written either — that is a broken production config, not a
secure one, so it fails fast rather than serving a read-only service you did not ask for.

`AB_API_KEYS_ONLY=true` excludes `AB_API_TOKEN`: the declaration says authentication comes from
database API keys, and setting both is a `ValueError` from `get_settings()`. `AB_ADMIN_TOKEN` stays
allowed next to it, for operator recovery. **Deployments that run on database keys alone must set
`AB_API_KEYS_ONLY=true` explicitly** — before I-02 a tokenless keys-only deployment booted without
declaring anything, which is why this reads as a breaking change. With the declaration, auth stays
enabled even if every key row is later deleted outside the API: `/readyz` then reports
`auth_mode: "closed"` instead of reopening anonymous writes.

### Escape hatch: `AB_ALLOW_INSECURE_PRODUCTION`

`AB_ALLOW_INSECURE_PRODUCTION=true` (default `false`) starts production **without** auth material. Every
mutating endpoint is then open to anonymous callers, and the app logs a `WARNING`
(`event=insecure_production`) on every boot. It exists for throwaway internal instances that are
unreachable from any network you do not control. Do not set it on a reachable deployment.

```
WARNING app.backend.app.main: INSECURE PRODUCTION: no auth material is configured, so every mutating
endpoint is open to anonymous callers. AB_ALLOW_INSECURE_PRODUCTION=true suppressed the startup check
that would normally refuse to boot.
```

## Environment matrix

| Variable | Production value | Notes |
| --- | --- | --- |
| `AB_ENV` | `production` | Enables the PostgreSQL fail-fast contract above. |
| `AB_DATABASE_URL` | `postgresql://USER:PASSWORD@HOST:5432/DBNAME` | `postgres://` is also accepted. Required in production. |
| `AB_DB_POOL_SIZE` | e.g. `10` | PostgreSQL connection-pool size; tune to expected concurrency. |
| `AB_HOST` / `AB_PORT` | `0.0.0.0` / `8008` | Bind address and port the container exposes. |
| `AB_API_TOKEN` | long random secret (≥ 24 chars in production) | Write-scoped token. Required unless you bootstrap through `AB_ADMIN_TOKEN`, or declare `AB_API_KEYS_ONLY=true` with an existing write API key — see the auth gate above. |
| `AB_READONLY_API_TOKEN` | long random secret (≥ 24 chars in production) | Optional read-only token for diagnostics. Does not satisfy the auth gate on its own. |
| `AB_ADMIN_TOKEN` | long random secret (≥ 24 chars in production) | Static operator secret for `/api/v1/keys`, `/api/v1/webhooks` and `/api/v1/admin/retention/purge`. Satisfies the auth gate. Without it, operator endpoints return `401` / `admin_token_not_configured`. Issued keys have only `read` or `write` scope. |
| `AB_API_KEYS_ONLY` | `false` | Declares the keys-only bootstrap: auth comes from database API keys. `true` makes `AB_API_TOKEN` a configuration error (keep or use `AB_ADMIN_TOKEN` for recovery) and startup requires an active write-scoped key. Auth then stays enabled whatever the key table holds. |
| `AB_ALLOW_INSECURE_PRODUCTION` | `false` | Escape hatch. `true` starts production with no auth material — mutating endpoints open to anyone — and logs a `WARNING` every boot. |
| `AB_WORKSPACE_SIGNING_KEY` | long random secret (≥ 16 chars) | Signs workspace backups so they cannot be tampered with. |
| `AB_CORS_ORIGINS` | your frontend origin(s) | Comma-separated; defaults to localhost dev origins. |
| `AB_MISTRAL_API_KEY` | Mistral API key | Optional **free fallback** for AI advice/hypotheses: when the default local orchestrator is unavailable, requests fall back to Mistral so suggestions still work without a paid provider. Unset → no fallback (advice degrades gracefully to an empty, `available: false` result). |
| `AB_MISTRAL_MODEL` | `mistral-small-latest` | Model used for the Mistral fallback. |
| `AB_OPENAI_MODEL` | `gpt-5.6-luna` | Model used when a caller selects the OpenAI provider with their own token. |

The SQLite-specific knobs (`AB_SQLITE_*`) are ignored on the PostgreSQL backend.

## Provision PostgreSQL

Create a dedicated database and user, then point `AB_DATABASE_URL` at it:

```sql
CREATE USER abtest WITH PASSWORD 'replace-with-a-strong-secret';
CREATE DATABASE abtest OWNER abtest;
```

```bash
export AB_ENV=production
export AB_DATABASE_URL="postgresql://abtest:replace-with-a-strong-secret@db-host:5432/abtest"
export AB_DB_POOL_SIZE=10
```

### Schema and migrations

At startup the app creates missing tables and indexes, then applies pending migrations.
Both steps use the same PostgreSQL advisory lock. Each transaction holds the lock until it
commits or rolls back. Replicas starting together can safely initialize an empty schema,
and the next replica sees the committed version in `schema_migrations`.

If startup fails, the app closes its connection pool. For a lock timeout, check for
long-running writes to the affected table and retry startup once those writes finish.

Migrations are defined in `app/backend/app/repository/_migrations.py`. Each is idempotent, so a
restart never re-applies one, and a fresh install and a legacy upgrade converge on the same schema.
CI runs both paths: `verify-postgres` provisions a fresh database, and the upgrade drill in
`test_postgres_backend.py` rewinds a real database to its pre-`occurred_at` shape, seeds rows,
reopens it with the current build, and asserts the rows survived.

**Back up before upgrading.** Take a [PostgreSQL backup](#retention-and-backup) before
starting the first new replica. Rolling back the image leaves the migrated database in place.
After migration 20 a build that expects schema 19 returns HTTP 503 from
`/readyz` with `schema_version=20 expected=19`. Migration 20 cancels scheduled
replays of [manual webhook tests](/ab-test-research-designer/guides/runbook/#webhook-troubleshooting). It
cannot recall requests that earlier workers already sent.

For a rollback, stop the application replicas and restore the pre-upgrade backup to a
separate empty database. Keep the upgraded database intact. Reconcile writes and webhook
deliveries since the backup before starting the older build. Its worker starts automatically
and can resend events that were pending at backup time. Point the older build's
`AB_DATABASE_URL` at the restored database and check that `/readyz` returns HTTP 200
before routing traffic to it.

## Health and readiness

| Endpoint | Purpose | Healthy response |
| --- | --- | --- |
| `GET /health` | Liveness | `200`, `{"status":"ok", ... "environment":"production"}` |
| `GET /readyz` | Readiness (per-backend write-probe) | `200`, `{"status":"ready"}`, all checks `ok` (`503` / `degraded` otherwise) |
| `GET /api/v1/diagnostics` | Storage / auth / runtime detail | `200`, `storage.write_probe_ok=true` |

```bash
curl https://<host>/health
curl -H "Authorization: Bearer $AB_READONLY_API_TOKEN" https://<host>/readyz
```

Route traffic only after `/readyz` returns `200`. The example uses a configured read-only API
token. A read-only API session can inspect the application's database connection.

`postgres_write_probe` checks the current transaction's `transaction_read_only` setting and the
role's `INSERT` and `UPDATE` privileges on the columns in `projects` used to create and edit a
project. Table grants and equivalent column grants both work. The probe reads PostgreSQL
metadata without modifying rows. Row security policies, triggers, disk capacity and permissions
on related tables can still affect an actual save.

A read-only transaction, missing project write privileges or a schema version mismatch makes
`/readyz` return `503`. If reads still work, `/api/v1/diagnostics` can return `200` with
`storage.write_probe_ok=false`. Check `storage.write_probe_detail` for the reason.

`/readyz` also reports `auth_mode`. The `startup` and `http_request_auth` log events use the
same modes. Check the logs if your credentials cannot access the probe.

- `token`, `readonly`, `dual_token`, `api_keys` and `hybrid` describe the configured shared
  tokens and database keys.
- With only `AB_ADMIN_TOKEN` configured, `admin_only` blocks anonymous project writes with
  `401`. The admin token alone cannot read `/readyz`.
- With only `AB_PUBLIC_DEMO=true` configured, `public_demo` grants anonymous read access and
  blocks project writes with `403`. When both settings are present the reported mode is
  `admin_only` and anonymous visitors still have read access.
- `open` allows anonymous project writes. The server logs an `auth_open` warning once at
  startup. Check for missing credentials on shared instances. Production requires
  `AB_ALLOW_INSECURE_PRODUCTION=true` to start in this mode.
- `closed` means production still enforces authentication after losing its last credential.
  For example, if someone deletes all key rows outside the API on a keys-only deployment,
  project writes and `/readyz` return `401`. Revocation leaves the key rows in place. Deleting
  keys through the API requires `AB_ADMIN_TOKEN`, which keeps authentication enabled.
  See I-02 in `docs/specs/production-auth.md`.

The `auth.mode` field in `GET /api/v1/diagnostics` counts only shared read/write tokens and
database keys. It can show `open` in an admin-only or public-demo deployment. Use the readiness
probe or the server logs to check whether anonymous project writes are allowed.

## Ingestion: batch semantics, idempotency, limits

Exposure and conversion events are ingested in batches (`POST /api/v1/experiments/{id}/exposures`
and `.../conversions`). Each request returns an accounting object:

```json
{ "received": 10000, "recorded": 10000, "deduplicated": 0 }
```

`received == recorded + deduplicated` always holds.

- **At-least-once safe.** Production ingestion is at-least-once: clients retry on timeout and queues
  redeliver. Replaying an identical batch is safe — it records nothing (`recorded == 0`) and never
  inflates stored totals. This is verified at scale (10k-event replay) in
  `app/backend/tests/test_ingestion_load.py`.
- **Exposures: first-exposure-wins** per `(experiment, user)`. A user's first-seen variation is
  sticky; a duplicate or later exposure is dropped, so a redelivery cannot inflate an arm and
  manufacture a false SRM.
- **Conversions: idempotency keys.** Supply an `idempotency_key` so retries with the same key are
  deduplicated per experiment. Events sent without a key are always recorded (use a key whenever the
  producer may retry).
- **Batch size limit.** `AB_MAX_REQUEST_BODY_BYTES` (default 1 MiB) bounds a single request body, so
  very large backfills must be chunked into multiple batches. Each batch is one transaction
  (all-or-nothing per request); throughput scales with the PostgreSQL backend and connection pool
  (`AB_DB_POOL_SIZE`).
- **Slack ingress.** Signed POST endpoints under `/slack/commands`, `/slack/interactive`, and
  `/slack/events` use a dedicated body cap (`AB_MAX_SLACK_BODY_BYTES`, default 64 KiB) and their own
  request-count bucket (`AB_SLACK_RATE_LIMIT_*`). Invalid signatures are throttled separately
  (`AB_SLACK_INVALID_SIGNATURE_*`) so forged traffic cannot force unbounded body buffering or burn
  workers before signature verification completes.
- **Cost-aware compute admission.** After schema validation, expensive `/api/v1/results*` and bandit
  simulation estimate cost units (analyzer type, N, resamples/table size) and acquire a process-local
  heavy/cheap concurrency + in-flight cost budget (`AB_COMPUTE_*`) before resampling starts. Overload
  returns `429` with `error_code=compute_capacity_exceeded` and `Retry-After`. Cheap summary tests use
  a separate lane so they stay available under heavy load. Request-count rate limits remain the first
  layer; admission is the second.

## Topology (supported scale)

**Supported topology: single application instance.** Rate limits, auth-failure throttles, compute
admission budgets, and RED request counters live in process memory. Running multiple app replicas
without a shared edge/Redis rate limiter will fragment those controls (each replica has its own
buckets and telemetry).

The **data plane** can still be external:

| Concern | Single-instance process | Durable / shared |
| --- | --- | --- |
| HTTP rate limit / auth throttle | in-process | put a gateway in front for multi-replica |
| RED counters (`/api/v1/diagnostics.runtime`) | in-process | scrape each instance, or aggregate at the edge |
| Projects / events / outbox | SQLite file or PostgreSQL | PostgreSQL for production |
| Webhook delivery claims | One 60-second database lease per event | Workers can share the queue during a restart. See [how to handle retries after a crash](/ab-test-research-designer/guides/runbook/#webhook-troubleshooting). |

Diagnostics declare this explicitly:

```json
"topology": {
  "supported": "single_instance",
  "rate_limit_state": "in_process",
  "runtime_counters_scope": "process"
}
```

## Retention and backup

- **Workspace JSON** restores saved projects, analysis runs, export history and project revisions. To recover a running experiment with its original ID, exposures, conversions and stored monitoring plan, take a database backup.

  Upload the downloaded JSON file directly to preserve numeric precision. The server verifies the SHA-256 checksum in v2 and v3 archives. To restore a signed archive, configure the destination with the same `AB_WORKSPACE_SIGNING_KEY` used to sign it.

  In v1 and v2 archives, the legacy guardrail `payment_error_rate` restores as a binary metric with a 2.4% baseline. For other guardrails stored as names alone, validation returns HTTP 422 before import writes any projects because their metric type and baseline are unknown.

- **Local SQLite** supports a consistent snapshot while the application is running, including committed writes in the WAL. Set `AB_DB_PATH` to the active SQLite file and choose a fresh destination filename. Run this example with Python.

  ```python
  import os
  import sqlite3
  from contextlib import closing
  from pathlib import Path

  source = Path(os.environ["AB_DB_PATH"]).resolve(strict=True)
  with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
      db.execute("VACUUM INTO ?", ("experiment-backup.sqlite3",))
  ```

  To rehearse recovery, copy the snapshot into an empty directory. Start a separate SQLite instance of the application with `AB_DB_PATH` pointing to that copy and `AB_DATABASE_URL` unset. Open the existing experiment and check its assignments, conversion counts and monitoring plan.
- **PostgreSQL.** Use managed automated backups or schedule `pg_dump`.

  ```bash
  pg_dump --dbname "$AB_DATABASE_URL" --format=custom --file "abtest-$(date +%F).dump"
  ```

  To restore, create a separate empty database and set `RESTORE_DATABASE_URL` to its
  connection string. Use the actual archive filename in the following command. The restore
  runs in a single transaction so an error rolls back the entire operation.

  ```bash
  pg_restore --single-transaction --exit-on-error \
    --dbname "${RESTORE_DATABASE_URL:?Set the URL of the empty database}" abtest-YYYY-MM-DD.dump
  ```

  Check the latest version in `schema_migrations` and compare the restored data with the
  backup before [switching application versions](#schema-and-migrations).
- **Retention.** The service applies retention windows only when you call the purge endpoint.
  Setting a window does not schedule deletion. Both preview and deletion require `AB_ADMIN_TOKEN`
  in production. A shared write token or issued key cannot authorize either operation.

  | Default window | Request field | Rows older than the cutoff |
  | --- | --- | --- |
  | `AB_RETENTION_EXPOSURES_DAYS` | `exposures_days` | Exposures by creation time |
  | `AB_RETENTION_CONVERSIONS_DAYS` | `conversions_days` | Conversions by creation time |
  | `AB_RETENTION_AUDIT_DAYS` | `audit_days` | Audit events with no remaining deliveries |
  | `AB_RETENTION_WEBHOOK_DELIVERIES_DAYS` | `webhook_deliveries_days` | `delivered` and `failed` attempts by last attempt time, falling back to delivery time |

  Use whole days. Omitted or `null` windows inherit the environment settings.
  **Set every table you want to skip to `0`.** Invalid fields and out-of-range windows
  return `422` before deletion. A row exactly at the cutoff stays.

  Pending, retrying and undated deliveries stay in the queue or history. An event stays in
  the audit log while any recipient still has a delivery record. When both windows apply,
  the same request can remove the last expired delivery and its expired event.

  Take a database backup and set `BASE_URL` to the service origin. To keep 90 days of
  exposures and leave the other tables untouched, first review the counts in `purged`.
  A request with no body previews the environment defaults instead.

  ```bash
  # Preview
  curl -fsS -X POST -H "Authorization: Bearer $AB_ADMIN_TOKEN" \
    -H "Content-Type: application/json" \
    -d '{"exposures_days":90,"conversions_days":0,"audit_days":0,"webhook_deliveries_days":0,"dry_run":true}' \
    "$BASE_URL/api/v1/admin/retention/purge"
  ```

  After checking the counts, repeat the request with `dry_run` set to the JSON boolean
  `false`. The server recalculates the cutoff and reads current data on each request.

  ```bash
  # Delete only expired exposures
  curl -fsS -X POST -H "Authorization: Bearer $AB_ADMIN_TOKEN" \
    -H "Content-Type: application/json" \
    -d '{"exposures_days":90,"conversions_days":0,"audit_days":0,"webhook_deliveries_days":0,"dry_run":false}' \
    "$BASE_URL/api/v1/admin/retention/purge"
  ```

  Under `diagnostics.retention`, the legacy `auto_purge_enabled` flag means at least one
  default window is positive. User identifiers and audit IPs
  may be personal data — align windows with your DSR/policy. Archive or delete whole experiments you
  no longer analyse when you need design metadata gone as well as events.
- **Workspace exports.** `AB_WORKSPACE_SIGNING_KEY` lets you export and re-import a signed workspace
  snapshot as a portable, integrity-checked backup of the project/experiment definitions (not the
  raw event stream — that lives in PostgreSQL).

## Observability (RED)

Process-local request counters and latency live on `GET /api/v1/diagnostics` → `runtime`:

- **Rate** — `total_requests` (process lifetime)
- **Errors** — `client_error_responses`, `server_error_responses`, `error_rate`
- **Duration** — `process_time_ms_avg`, `process_time_ms_max` (from completed requests)

In `GET /api/v1/diagnostics`, add `webhooks.pending` and `webhooks.retrying` to get the queue
depth. Both counts include scheduled deliveries, even while a worker holds a lease. Interrupted
manual tests without a scheduled attempt remain visible in delivery history. The `delivered`
and `failed` counts include all retained outcomes, including manual tests.

`webhooks.oldest_due_age_seconds` measures how long the earliest scheduled attempt is overdue.
It is zero when all attempts are scheduled for the future and `null` when the queue is empty
or the earliest timestamp cannot be read.

For multi-host monitoring, scrape diagnostics or collect metrics at the reverse proxy. The app
has no built-in Prometheus exporter. Use the `X-Request-Id` and `X-Process-Time-Ms` response
headers to investigate individual requests.

## Pre-flight checklist

1. PostgreSQL provisioned, reachable from the app host, credentials in a secret store.
2. `AB_ENV=production` and a `postgresql://` `AB_DATABASE_URL` set.
3. Auth material set — `AB_API_TOKEN`, or `AB_ADMIN_TOKEN`, or `AB_API_KEYS_ONLY=true` with an
   existing write-scoped API key (≥ 24 chars for shared tokens; `get_settings()` refuses to load
   without one of these, and startup refuses to boot without a write-capable credential). Plus
   `AB_WORKSPACE_SIGNING_KEY`, and optionally `AB_READONLY_API_TOKEN`.
4. `AB_CORS_ORIGINS` restricted to your real frontend origin(s).
5. Deploy, then verify `GET /readyz` returns `200` / `ready` before routing traffic.
