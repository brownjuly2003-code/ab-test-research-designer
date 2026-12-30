---
title: "Runbook"
editUrl: "https://github.com/brownjuly2003-code/ab-test-research-designer/edit/main/docs/RUNBOOK.md"
---

# Runbook

## Local startup

Backend:

```bash
python -m pip install -r app/backend/requirements.txt       # runtime only
# development (tests, lint, typecheck): use requirements-dev.txt instead
python -m uvicorn app.backend.app.main:app --host 127.0.0.1 --port 8008
```

Frontend dev:

```bash
cd app/frontend
npm install
npm run dev
```

Docker:

Compose requires the exact source commit for `BUILD_INFO.json`. Set it once in
the shell before any build. For the environment variables in the Bash examples
below, the PowerShell equivalent of `export NAME='value'` is `$env:NAME = 'value'`.

```powershell
$env:GIT_SHA = (git rev-parse --verify 'HEAD^{commit}').Trim()
```

```bash
export GIT_SHA="$(git rev-parse --verify 'HEAD^{commit}')"
```

```bash
docker compose up --build
```

Docker with API auth:

```bash
export AB_API_TOKEN='your-secret-token'
docker compose up --build
```

Docker with split write/read tokens:

```bash
export AB_API_TOKEN='write-secret-token'
export AB_READONLY_API_TOKEN='readonly-secret-token'
docker compose up --build
```

Docker with signed workspace backups:

```bash
export AB_WORKSPACE_SIGNING_KEY='replace-with-a-long-random-secret'
docker compose up --build
```

Docker with Slack App credentials requires a Compose override that passes
these three variables to the service.

```bash
export AB_SLACK_CLIENT_ID='your-client-id'
export AB_SLACK_CLIENT_SECRET='your-client-secret'
export AB_SLACK_SIGNING_SECRET='your-signing-secret'
docker compose up --build
```

Security-hardening knobs:

```bash
export AB_RATE_LIMIT_ENABLED=true
export AB_RATE_LIMIT_REQUESTS=240
export AB_AUTH_FAILURE_LIMIT=20
export AB_MAX_REQUEST_BODY_BYTES=1048576
export AB_MAX_WORKSPACE_BODY_BYTES=8388608
docker compose up --build
```

### Running behind a reverse proxy

The rate limiter and the auth-failure throttle bucket callers by IP address. `X-Forwarded-For` is
client-controlled, so it is ignored by default (`AB_TRUSTED_PROXY_HOPS=0`) and both limits key off the
direct peer. Leave it at `0` whenever the app is reachable directly — otherwise a caller can rotate the
header and get a fresh bucket on every request.

When the app sits behind reverse proxies, set the hop count to how many of them append to the header
(one nginx / one load balancer = `1`; CDN in front of a load balancer = `2`). The caller is then read as
the N-th entry from the right; everything to its left is client-supplied and never trusted.

```bash
export AB_TRUSTED_PROXY_HOPS=1
# Optional: only honour the header when the direct peer is one of these addresses / CIDR blocks.
export AB_TRUSTED_PROXIES='10.0.0.0/8,192.0.2.7'
```

Never set the hop count higher than the number of proxies that actually append. A caller can prepend
any number of entries to the header, so an over-declared count reads one of *its* entries and hands it
back control of its rate-limit bucket. Under-declaring is safe by comparison: it resolves to a proxy
address, which merely buckets more traffic together. If in doubt, measure the chain before raising it.

Measure the chain with the diagnostics endpoint, which echoes the server-side view of the calling
request. Replace `<host>` with your deployment hostname and send a marker entry
to see what the infrastructure appends to its right.

```bash
curl -s -H "X-Forwarded-For: 203.0.113.7" 'https://<host>/api/v1/diagnostics' | jq .network
```

Everything to the right of `203.0.113.7` in `forwarded_for_chain` was appended by a real proxy — that
count is the correct `AB_TRUSTED_PROXY_HOPS` value, and the leftmost appended entry should be your own
egress address (`curl -s https://ipinfo.io/ip`). After raising the hop count, repeat the call: the
response must show `resolved_from: "forwarded_header"` and `resolved_client` equal to your egress
address, not something you supplied in the marker.

Re-measure before changing hop counts on any reverse-proxied deployment: an over-declared hop
count lets a visitor prepend entries and pick their own rate-limit bucket.

Setting `AB_TRUSTED_PROXIES` without a non-zero hop count is a startup error.

API-key traffic is unaffected either way — it buckets by `api_key:{id}`, not by address.

## Postgres deployment

Use Postgres when the backend must support concurrent writers, multiple app instances, or database-native replication. Leave `AB_DATABASE_URL` empty to keep the default SQLite workflow.

Minimal env:

```bash
export AB_DATABASE_URL='postgresql://postgres:postgres@localhost:5432/abtest'
export AB_DB_POOL_SIZE=10
python -m uvicorn app.backend.app.main:app --host 127.0.0.1 --port 8008
```

Notes:

- schema bootstrapping is automatic on startup via idempotent `CREATE TABLE IF NOT EXISTS`
- `AB_DB_POOL_SIZE` controls the psycopg connection pool; increase it for multi-worker deploys
- `AB_DB_PATH`, `AB_SQLITE_BUSY_TIMEOUT_MS`, `AB_SQLITE_JOURNAL_MODE`, and `AB_SQLITE_SYNCHRONOUS` still apply only to SQLite

PostgreSQL migration 19 creates the `idx_webhook_deliveries_ready` index
at startup. If the delivery history is large, schedule the first restart
for a quiet period. PostgreSQL pauses writes to `webhook_deliveries`
while it builds the index. [Back up before upgrading](/ab-test-research-designer/guides/production/#schema-and-migrations).

Migration 20 removes scheduled retries and worker leases from interrupted
manual webhook tests. If an older release queued any of these tests, stop
the old workers before upgrading to prevent a replay during the rollout.
Replicas that expect schema 19 return HTTP 503 from `/readyz` after the upgrade.

To move saved projects from SQLite to PostgreSQL, follow
[Workspace backup and restore](#workspace-backup-and-restore). Export from the
SQLite instance first, then start the backend against an empty PostgreSQL
database and validate the JSON there. A SQLite `.dump` contains SQLite-specific
SQL that `psql` cannot restore directly.

Take a [database backup](/ab-test-research-designer/guides/production/#retention-and-backup) before switching.
Keep the original database for running experiments. Their IDs, assignments,
conversions and monitoring plans are outside the workspace bundle.

## Demo seeding (local / container)

The supported demo path is the local runner:

```bash
python scripts/run_local.py --seed-demo
```

That populates the local SQLite workspace with four demo projects (checkout conversion, pricing sensitivity, onboarding completion, and feed ad click-through ratio), each with analysis/history data as applicable. Open `http://127.0.0.1:8008`.

When `AB_SEED_DEMO_ON_STARTUP=true`, the backend also runs the same idempotent startup seed after SQLite initialization (useful for Docker Compose or other self-hosted containers). The image default remains `AB_SEED_DEMO_ON_STARTUP=false`.

Disable seeding by setting:

```bash
export AB_SEED_DEMO_ON_STARTUP=false
```

Re-seed by starting from a fresh SQLite file and restarting the process, or by deleting demo projects through `DELETE /api/v1/projects/{id}` with a write-capable token and restarting with the seed flag.

Quick verification on the local runtime:

```bash
curl http://127.0.0.1:8008/api/v1/projects
curl http://127.0.0.1:8008/api/v1/projects/PROJECT_ID/history
```

## Quick checks

- health: `http://127.0.0.1:8008/health`
- readiness: `http://127.0.0.1:8008/readyz`
- diagnostics: `http://127.0.0.1:8008/api/v1/diagnostics`

If `AB_API_TOKEN` or `AB_READONLY_API_TOKEN` is enabled, send either:

- `Authorization: Bearer <token>`
- `X-API-Key: <token>`

Read-only tokens allow `GET`/`HEAD`/`OPTIONS` plus the stateless calculation endpoints (`/calculate`, `/analyze`, `/results/*`, exports, and similar compute-only POSTs). Anything that changes stored state still requires the write token. Setting `AB_PUBLIC_DEMO=true` gives anonymous visitors the same read-only scope instead of `401` (self-hosted public-demo mode).
When throttling is enabled, bursty `/api/v1/*` traffic and repeated bad tokens return `429` with `Retry-After`.

Open `/?admin=1` and select **System** to enter the **API session token**.
The sidebar uses a separate admin token for API key and webhook management.
The backend checks each token. The URL only controls sidebar visibility.
Clear the tokens before leaving a shared computer. Opening `/?admin=0`
hides the sidebar and leaves the tokens in the tab's session storage.

If the browser blocks session storage, the public calculator can still
run against a backend that permits anonymous requests. To use the sidebar,
enable session storage for this origin. If updating a token fails, check
the browser's storage settings and try again. Switching between remote
LLM providers clears the previous key. Enter a key for the new provider
to enable remote suggestions.

## Full verification

Primary Windows entrypoint:

```batch
cmd /c scripts\verify_all.cmd
```

Select a local Docker context and add `--with-docker` to include the Compose check.

```batch
cmd /c scripts\verify_all.cmd --with-docker
```

The verifier starts a new `trialmark-verify-…` Compose project with its own
data volume and image tag. It ignores the repository `.env` file and prints
the URL on a Docker-assigned `127.0.0.1` port. By default it removes the
verification stack, volume, and image on exit, including after a failed check.

Add `--preserve` to keep the verification stack for debugging, even after a failed check.

```bash
python scripts/verify_docker_compose.py --preserve
```

Or through the main verify wrapper:

```batch
cmd /c scripts\verify_all.cmd --with-docker-preserve
```

To remove the stack after debugging, run the printed cleanup command in a
POSIX shell using the same local Docker context. Use the same procedure if
automatic cleanup reports an error and prints a retry command.

Focused checks:

```bash
python -m pytest app/backend/tests -q
npm --prefix app/frontend run test:unit
npm --prefix app/frontend run build
npm --prefix app/frontend run test:e2e
python scripts/run_local_smoke.py --skip-build --archive-only
python scripts/benchmark_backend.py --payload binary --assert-ms 100
python scripts/verify_workspace_backup.py --fixture
```

`npm --prefix app/frontend run test:e2e` calls `scripts/run_frontend_e2e.py`,
which builds the frontend by default and starts separate temporary backends on
free local ports for regular and admin scenarios. Both the E2E and local smoke
runners set their own `AB_*` values and create a directory for each run under
`archive/e2e-runs/` or `archive/smoke-runs/`, respectively. Each backend has a
separate SQLite file and analysis artifact directory within its run directory.

On a slow machine, allow more time for the full Playwright run.

```bash
npm --prefix app/frontend run test:e2e -- --timeout-seconds 3600
```

The runner gives the full Playwright process 35 minutes by default. The timer
starts after the build and backend startup. Pass a positive number of seconds
to `--timeout-seconds` to change the limit for the whole run. Each test still
has its own default timeout of 45 seconds.

Signed workspace backup check:

```bash
export AB_WORKSPACE_SIGNING_KEY='replace-with-a-long-random-secret'
python scripts/verify_workspace_backup.py --fixture
```

## Workspace backup and restore

These examples use a local server on port 8008. If authentication is enabled,
add an `Authorization: Bearer <token>` header to each request. Export requires
read access. Validation and import require write access.

Export saved projects and history from the source instance. Choose a new file
name for each backup.

```bash
curl --fail --output workspace-backup.json http://127.0.0.1:8008/api/v1/workspace/export
```

If export returns HTTP 409, keep the source database and your last verified
backup. Add `--dump-header -` to the command above to see `X-Error-Code`.
`workspace_export_incompatible` means a saved project or its history does
not match the current backup format. `workspace_project_unknown_analysis_run`
and `workspace_export_unknown_analysis_run` mean a project or export event
refers to a missing analysis or one from a different project. Investigate
on a copy of the database. After correcting the records, export a new file
and validate it before you import it.

Check numeric fields in projects, revisions and saved analyses if you see
`workspace_export_incompatible` or the verification tool reports a non-finite
number. Values such as `NaN`, `Infinity` and `1e309` cannot be restored as
finite numbers. During validation or import, HTTP 422 identifies the affected
record in `detail[].loc`. Recover its value from a known good source and
export a fresh backup. Do not replace the number with zero or edit a signed file.

On the destination instance, validate the original JSON file without editing
or reformatting it. For signed backups, configure the same
`AB_WORKSPACE_SIGNING_KEY` on both instances. A destination with this key
requires a valid signature for every backup, including version 1.

```bash
curl --fail http://127.0.0.1:8008/api/v1/workspace/validate \
  -H "Content-Type: application/json" \
  --data-binary @workspace-backup.json
```

If curl reports HTTP 400, repeat the validation command with `--dump-header -`
and read `X-Error-Code`. The following errors stop the import before any
projects or history are written.

- `workspace_invalid_record` means the server could not read a record or
  serialize it for the integrity check. Check the file encoding, JSON nesting
  and integer lengths. Keep the original file and source database. Validate
  a fresh export or a previously verified backup on the destination.
- `workspace_project_version_invalid` means a project's `payload_schema_version`
  is outside the destination's integer range. SQLite stores signed 64-bit
  integers in this column and PostgreSQL stores signed 32-bit integers.
  A successful SQLite restore can therefore fail validation on PostgreSQL.
  Keep the file unchanged and validate it on a compatible destination or
  choose another verified backup.
- For `workspace_integrity_checksum_mismatch`, retry validation on the
  current server with the original file. Some version 3 exports included
  default experiment settings in the checksum but omitted them from the
  file. The server checks those earlier defaults automatically. If validation
  still fails, use another verified backup or export a fresh copy from the
  source.
- For `workspace_signature_required`, export a signed copy from the source
  instance.
- For `workspace_signature_mismatch`, check that the keys match and use the
  original file.

For HTTP 422, check the field path in `detail[].loc`. The backup version
(`schema_version`), each project's `payload_schema_version` and the four
totals in `integrity.counts` must represent exact integers. Validation
rejects Booleans, fractions and numbers that would change during JSON
decoding. For example, `1.0000000000000001` cannot stand in for `1`.
In text values a sign must precede the digits and a single underscore
may separate two digits. The server rejects `"0-1"` and `"0__3"`.
Use a fresh export from the source or a previously verified backup.

Older files can store versions and counts as text, such as `"1"` or `"2.0"`.
The browser compares the version with the server's validation result and
submits the original file. Leave the version and signature unchanged.

Check for `status: valid` and compare `counts` with the source backup. For a
signed backup, also check `signature_verified: true`. Import once after these
checks pass. Each import creates copies with new project IDs.

```bash
curl --fail http://127.0.0.1:8008/api/v1/workspace/import \
  -H "Content-Type: application/json" \
  --data-binary @workspace-backup.json
```

The same import in Windows Command Prompt uses `^` for line continuation.

```batch
curl --fail http://127.0.0.1:8008/api/v1/workspace/import ^
  -H "Content-Type: application/json" ^
  --data-binary @workspace-backup.json
```

Compare the returned `imported_*` counts with the validated counts. Import
creates one initial revision for each project without history, so add one
to the expected revision count for each such project. Open a restored
project and check its history.

The backup contains the following records and integrity fields.

- saved projects
- analysis run history
- export events
- saved project revisions
- integrity counts and a SHA-256 checksum
- optional `signature_hmac_sha256` when `AB_WORKSPACE_SIGNING_KEY` is configured

To rehearse a restore from an existing SQLite workspace, run the following
command from the repository root. Replace the path if you set `AB_DB_PATH`.

```bash
python scripts/verify_workspace_backup.py --db-path app/backend/data/projects.sqlite3
```

The script opens the source for reading and takes a temporary snapshot that
includes committed changes in the write-ahead log (WAL). It applies schema
migrations to the snapshot and restores the exported projects into a separate
database under `archive/verify-workspace-backup/`. Allow enough temporary disk
space for a copy of the source. A missing file or a database without the
workspace schema fails verification.

If the script reports invalid JSON, invalid UTF-8, binary data in a text
field or a broken link to an analysis, keep the source database and your
last verified backup. Inspect the project and its history on a copy of the
database. SQLite can store binary values (`BLOB`) in a `TEXT` column.
Export stops even if those bytes decode as UTF-8. Recover the original text
from a trusted copy and run the check again.

If the script reports `projects.payload_schema_version`, inspect that column
on a copy of the source database. Older databases may store a version as
text. The script restores `"2.0"` as the integer `2` and keeps the original
text in the backup. If a version cannot be restored exactly, the script
leaves the previous backup in place. Recover the original integer from a
trusted copy and repeat the check.

If the script reports that a field requires a JSON object, check the
corresponding SQLite column on a copy of the database.

| Backup field | SQLite column |
| --- | --- |
| `projects.payload` | `projects.payload_json` |
| `analysis_runs.analysis` | `analysis_runs.analysis_json` |
| `project_revisions.payload` | `project_revisions.payload_json` |

A string, array or `null` can be valid JSON but cannot serve as a design or
analysis. Verification also stops if an integer has too many digits or the
JSON is too deeply nested to read or write. A record may load on its own
but exceed the nesting limit when the tool calculates the checksum for the
whole backup. In each case the script exits with code 1 and leaves the
previous backup intact. Recover the affected record from a trusted copy
and repeat the check.

Check `api_schema_valid` in the result. If it is `false`, the local SQLite
restore succeeded, but the app and API cannot import this file. Older projects
can lack required fields. Keep the source database. The script still saves
the JSON file, prints a warning to standard error and exits with code 0.

If `api_schema_valid` is `true`, the JSON matches the current import schema.
Run `/api/v1/workspace/validate` on the destination before importing. The
server checks permissions, request size and integrity with its own settings.

Set `AB_WORKSPACE_SIGNING_KEY` before running the command to exercise signature
verification. Check for `signature_verified: true` in the result. To rehearse
with sample data, use `--fixture` and omit `--db-path`.

To choose a file, pass a path such as `--output backups/workspace.json`.
If you omit `--output`, look for `workspace-backup.json` in the `artifacts`
directory printed on success. If a script supplies an empty value for
`--output`, the command exits with code 2 before creating a backup.

The script restores the candidate file and checks the record counts before
replacing an existing backup. A failed restore leaves the previous file intact.
If the command cannot inspect or replace the file, it exits with code 1.
Close any program using the file, check the file and directory permissions
and try again.

The script protects the source database and its `-wal`, `-shm` and
`-journal` files. It also checks the SQLite file header to avoid overwriting
another database or its journal files, even when you use `--fixture`.

## Browser draft recovery

If the results, template gallery or project tools fail to load, you can keep
editing the form. If one analyzer fails to load, the other sections of the
report retain your inputs. Copy any unsaved results before reloading. These
edits are outside the wizard draft and its JSON export.

Restore your connection and select **Reload page** in the affected section.
If a report is open, confirm the reload or press **Escape** to cancel.
If the app cannot read the local copy or another tab saved a different
draft, the form stays open. Follow step 1 before using the browser's reload
button, which bypasses the draft check.

If **Power curve** shows **Chart unavailable**, you can inspect the
sensitivity values in that section and use **Export** for the report.
To download the chart as SVG or PNG after reloading, run the analysis
again or open its saved snapshot, then expand **Power curve**.

If the API keys or webhook manager fails to load, **System** remains available.
Use **Clear admin token** there to end the admin session in this tab.
Trialmark Workbench opens separately at `/runs`. Its **Reload page** button
reopens the current URL without checking the wizard draft.

1. If autosave is off or a write fails, select **Export draft JSON** before
   closing or reloading the tab. Check that the downloaded file contains
   your latest edits. The file captures the current form only.
2. If the wizard could not read a stored draft, autosave stays off for this
   page even after you dismiss the warning. Before clearing site data, check
   the site's local storage in the browser's developer tools. If present,
   copy the full value of `ab-test-research-designer:draft:v1` to a separate
   private JSON file. Keep this copy apart from the export in step 1.
3. Restore storage access or free up space, then reload. Use **Import draft
   JSON** to open the copy you want to edit. The wizard accepts version 1
   and older unversioned draft files. Open a different version with a
   compatible release. Changing `schema_version` by hand can lose fields.
4. Check the restored inputs before you save the project. For revisions,
   analyses and export history, use a [workspace backup](#workspace-backup-and-restore).

If **Import draft JSON** reports an encoding error, choose a copy saved in
UTF-8. If it reports invalid JSON, check that the file is complete. In both
cases, the wizard keeps the open draft and its autosaved copy.

If the warning says the stored JSON was invalid, the wizard has already
removed the unreadable entry. Import a previously exported draft or recover
the last saved project below.

## Saved-project recovery

Useful endpoints:

- `GET /api/v1/projects`
- `GET /api/v1/projects/{project_id}/history`
- `GET /api/v1/projects/{project_id}/revisions`

Use revisions to restore an older payload into the wizard, then save to persist it as the latest version.

## Multi-project comparison

Useful endpoints:

- `POST /api/v1/projects/compare`
- `POST /api/v1/export/comparison`
- legacy pairwise: `GET /api/v1/projects/compare?base_id=...&candidate_id=...` with `Deprecation: true`

Open a comparison dashboard for 3 saved projects:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/projects/compare \
  -H "Content-Type: application/json" \
  -d '{"project_ids":["PROJECT_ID_1","PROJECT_ID_2","PROJECT_ID_3"]}'
```

Export the same selection to Markdown:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/export/comparison \
  -H "Content-Type: application/json" \
  -d '{"project_ids":["PROJECT_ID_1","PROJECT_ID_2","PROJECT_ID_3"],"format":"markdown"}'
```

Export the same selection to PDF:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/export/comparison \
  -H "Content-Type: application/json" \
  -d '{"project_ids":["PROJECT_ID_1","PROJECT_ID_2","PROJECT_ID_3"],"format":"pdf"}'
```

Checks:

- `project_ids` must contain 2 to 5 unique saved projects
- every selected project must already have a saved analysis snapshot
- mixed `binary` and `continuous` selections are allowed, but the dashboard marks direct effect comparison as not meaningful
- PDF export returns base64-encoded content in the JSON payload; decode client-side before saving to disk

## Common failure modes

When `GET /readyz` returns `503`, find the failed entry in `checks` and read its `detail`.

- For `postgres_write_probe`, verify that the application connects to a writable instance.
  Check `SHOW transaction_read_only` as the application role and its `INSERT` and `UPDATE`
  privileges on `projects`. See [the scope of the probe](/ab-test-research-designer/guides/production/#health-and-readiness).
- For `sqlite_write_probe`, check write access to the database file and its directory.
  Compare `sqlite_journal_mode` with `AB_SQLITE_JOURNAL_MODE`.
- For a schema mismatch, compare the applied and expected versions before running migrations.
- For `frontend_dist` with `AB_SERVE_FRONTEND_DIST=true`, check the configured build directory
  for `index.html`.

Once the failing check recovers, confirm that `/readyz` returns `200`. The **System** tab can
still load diagnostics during a write outage. For PostgreSQL, `storage.synchronous` in
`GET /api/v1/diagnostics` gives the default transaction isolation level. The diagnostic
snapshot itself uses `REPEATABLE READ`. SQLite reports its `synchronous` pragma in that field.

`storage.db_size_bytes` gives the database size on both backends. Only SQLite measures
`storage.disk_free_bytes`. A value of `0` means the volume is full. PostgreSQL and read-only
API sessions return `null`. Check the database host or provider for PostgreSQL disk capacity.

Frontend loads but backend requests fail:

- confirm `VITE_API_BASE_URL`
- if write-token auth is enabled, confirm that the browser-session token is present and accepted by diagnostics
- if read-only auth is enabled, verify diagnostics/docs work while mutations still reject with `403`
- if requests start returning `429`, inspect `Retry-After` and tune `AB_RATE_LIMIT_*` or `AB_AUTH_FAILURE_*` for the target runtime
- verify CORS env values if frontend is on another origin
- use `request_id` and `X-Error-Code` from API failures to correlate UI errors with backend logs
- use diagnostics runtime counters and guard settings to confirm whether failures are isolated, rate-limited, or caused by request-size policy on the current process lifetime

Workspace import fails:

- if you see **Import could not be confirmed**, check the project list and
  history before trying again. The server may have saved the projects even
  if the browser lost the response. Each successful import creates new copies.
- if the browser reports a UTF-8 encoding error or invalid JSON, the file
  never reached the server. Choose another export or create a fresh backup
  on the source instance. Keep the original file for diagnosis.
- validate JSON shape against `docs/API.md`
- for HTTP 413, compare the file size in bytes with `AB_MAX_WORKSPACE_BODY_BYTES`
  on the destination. The limit includes whitespace and any leading UTF-8
  byte order mark. Ask the administrator to review the limit before retrying.
- ensure referenced analysis runs and projects are consistent
- ensure the integrity checksum still matches and that the bundle was not edited after export
- if the runtime has `AB_WORKSPACE_SIGNING_KEY`, ensure the bundle still contains a valid `signature_hmac_sha256`

## Rotating API keys

Prerequisites:

- `AB_ADMIN_TOKEN` is configured on the backend runtime
- you can reach `GET /api/v1/keys` with `Authorization: Bearer <AB_ADMIN_TOKEN>`

Recommended rotation flow:

1. Create a replacement key with the same scope and any required per-key rate-limit override.
2. Update the external consumer to use the new plaintext key.
3. Verify traffic moved by checking `GET /api/v1/audit?key_id=<new-key-id>&action=api_key_used`.
4. Revoke the previous key with `POST /api/v1/keys/{key_id}/revoke`.
5. Delete the revoked key with `DELETE /api/v1/keys/{key_id}` once rollback is no longer needed.

Create:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/keys \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Partner write key","scope":"write"}'
```

Audit verification:

```bash
curl "http://127.0.0.1:8008/api/v1/audit?key_id=KEY_ID&action=api_key_used" \
  -H "Authorization: Bearer YOUR_WRITE_TOKEN"
```

`api_key_used` audit entries are written by a background task attached to the
response, not inline with the request. For a single client this is invisible
(the worker process flushes the task before sending the next response), but a
*concurrent* observer querying the audit endpoint immediately after an
authenticated request may briefly miss the entry. Re-query after ~1s if the
expected entry is missing.

Revoke:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/keys/KEY_ID/revoke \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

Delete:

```bash
curl -X DELETE http://127.0.0.1:8008/api/v1/keys/KEY_ID \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

Notes:

- the plaintext key is returned only once in the create response; do not log or persist it outside the intended secret store
- legacy `AB_API_TOKEN` and `AB_READONLY_API_TOKEN` continue to work during migration and can be retired separately from managed API keys

## Webhook troubleshooting

Useful endpoints:

- `GET /api/v1/webhooks`
- `GET /api/v1/webhooks/{webhook_id}/deliveries?limit=50`
- `POST /api/v1/webhooks/{webhook_id}/test`

Common checks:

- confirm the subscription uses `https://...`; plain HTTP is rejected outside `AB_ENV=local` localhost targets
- verify the subscription is still `enabled`
- inspect the delivery history for `response_code`, `attempt_count`, and `error_message`
- if a delivery is `retrying`, check `next_attempt_at` before sending a manual test, which creates a separate event
- generic consumers must verify `X-AB-Signature` with the stored shared secret; Slack subscriptions do not include that header
- review deliveries with `status=failed` in the database-backed delivery history

The history shows the 50 most recent deliveries by default. After a manual
test, match the returned `delivery_id` to the `id` in the history. Deliveries
with no recorded attempt appear last. To inspect pending deliveries, request
`/api/v1/webhooks/{webhook_id}/deliveries?status=pending`. The `total` field
counts matching history entries, including those without a schedule. For the
queue depth across subscriptions, add `webhooks.pending` and `webhooks.retrying`
from `GET /api/v1/diagnostics`.

A manual test (`webhook.test`) runs once in the HTTP request. An interrupted
test can still appear as `pending` or `retrying` in older history. When
`next_attempt_at` is `null`, the worker has no send scheduled for that row.
SQLite clears stale schedules at startup and PostgreSQL clears them in
migration 20. Both preserve the recorded status, attempt count and response.
Check the receiver's log for the same `event_id` before testing again.

The background worker claims one event at a time. Each claim has its own
60-second lease. While one worker waits for a response, another can take
the next available event. PostgreSQL workers skip rows locked by another
transaction. If a worker stops before recording a result, its event
becomes available again when the lease expires. Unclaimed events remain
available throughout a restart.

The worker records the HTTP status and schedules any retry as soon as it
receives the response headers. A slow or interrupted response body does
not change that decision. History can show the status while `response_body`
is still `null`. If a retry finishes first, its response takes precedence
over any late text from the previous attempt.

Background deliveries and manual tests allow 10 seconds to read the
response body after recording the status. Small chunks do not restart
the timer, even for compressed responses. At the deadline, the client
closes the stream and saves any text it has read with the marker
`…[incomplete response]`. A 2xx status still means the event was delivered.

| Receiver response | Background delivery | Manual test |
| --- | --- | --- |
| HTTP 2xx | `delivered` | `delivered` |
| HTTP 3xx or 4xx | `failed` | `failed` |
| HTTP 5xx or connection lost before headers | `retrying` until the fifth attempt, then `failed` | `failed` |

If a receiver sends a number outside the HTTP status range of 100–599,
the test and history APIs return `null` for `response_code`. Check
`error_message` in the history for the original value, such as `HTTP 600`.
Codes above 599 follow the same retry schedule as 5xx responses.

Delivery history keeps up to 2,048 characters of `response_body`, including
any marker for an incomplete or truncated response. Binary NUL bytes and
invalid UTF-8 appear as the Unicode replacement character (U+FFFD).

The receiver may accept a request before the connection drops or the worker
stops. If the worker did not save the result, another worker can send the
same event again. `attempt_count` counts recorded outcomes, so two requests
can appear as a single attempt in history. Generic receivers should use
`event_id` to deduplicate retries. Once the worker saves a 2xx status,
restarting it will not replay the event, even if the response body is missing.

If a saved target has an invalid host or port, that delivery fails without
a retry. Correct `target_url` and send a manual test to verify the new address.

Create a test subscription or re-run a probe:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/webhooks/WEBHOOK_ID/test \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

Inspect recent failed deliveries:

```bash
curl "http://127.0.0.1:8008/api/v1/webhooks/WEBHOOK_ID/deliveries?limit=50&status=failed" \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

## Slack App deployment

Use `slack/app-manifest.yml` for Slack UI import or `slack manifest validate`. Replace `{DEPLOY_HOST}` with the HTTPS backend host before importing.

Required runtime secrets:

- `AB_SLACK_CLIENT_ID`
- `AB_SLACK_CLIENT_SECRET`
- `AB_SLACK_SIGNING_SECRET`

Useful endpoints:

- `GET /slack/install`
- `GET /slack/oauth/callback`
- `POST /slack/commands`
- `POST /slack/interactive`
- `POST /slack/events`
- `GET /api/v1/slack/status`

Smoke check:

```bash
curl http://127.0.0.1:8008/api/v1/slack/status
```

After installation, run `/ab-test projects` in Slack and verify the response lists saved projects. Slack requests are rejected when `X-Slack-Signature` is invalid or the timestamp is older than five minutes.

Rotate secrets from the Slack App configuration, update runtime secrets, restart the backend, delete the affected `slack_installations` row when replacing bot tokens, then reinstall through `/slack/install`.

### Slack OAuth tokens at rest

`slack_installations.bot_token` and `slack_installations.user_token` are stored **plaintext** in SQLite (or Postgres if `AB_DATABASE_URL` is set). The threat model is local-first single-user use, where access to the SQLite file already implies host compromise. Specifically:

- `data/projects.sqlite3` and any custom `AB_DB_PATH` should sit on a filesystem that only the application user can read.
- Public or disposable demos: do **not** install Slack in production-grade workspaces from the demo. Use a sandbox Slack workspace or skip the integration.
- For a self-hosted production deployment, restrict access to the database file at the filesystem layer (e.g. `chmod 600`, encrypted volume, AWS KMS-backed EFS), and rotate Slack tokens promptly if compromise is suspected.
- Token rotation: re-run `/slack/install` to overwrite the row; the previous token becomes inactive in Slack as well.

If you need encrypted-at-rest storage, the recommended path is to enable filesystem-level or volume-level encryption on the host rather than column-level encryption in the application — the latter requires its own KEK management and adds a recovery failure mode without changing the practical attacker model for a host with running write access.

## Adding a new locale

Use the same lowercase primary language code for the UI, backend, and help page.

1. Copy `app/frontend/public/locales/en.json` to `<code>.json` in the same directory. Translate every key, preserve interpolation placeholders, and use the i18next plural forms for the new language. Add `app.language.options.<code>` to every frontend catalog, including the new one.
2. Add the code to `SUPPORTED_LANGUAGES` in `app/frontend/src/i18n/index.ts` and `SHIPPED_LOCALES` in `scripts/check_locale_parity.py`. The header selector in `app/frontend/src/App.tsx` uses the shared list. The frontend fetches `/locales/<code>.json` on demand, maps regional tags such as `fr-CA` to their supported primary code, and uses English as fallback.
3. Copy `app/backend/app/i18n/en.json` to `app/backend/app/i18n/<code>.json` and translate its strings, including exports, reports, warnings, and API errors. Add the code to the `Language` literal and `SUPPORTED_LANGUAGES` tuple in `app/backend/app/i18n/__init__.py` so `Accept-Language` can resolve to it.
4. Translate `scripts/help_pages/strings/en.json` into `scripts/help_pages/strings/<code>.json`. Add a `LANGUAGES` entry in `scripts/build_help_pages.py` with the language name, label, direction, and filename `help.<code>.html`. Run `python scripts/build_help_pages.py` to regenerate all help pages in `app/frontend/public/` with the new language link.
5. For a right-to-left language, update the direction checks in `App.tsx` and `app/backend/app/services/export_service.py` and set the help entry's `dir` to `rtl`. Check direction and layout in the UI, help page, and HTML exports.
6. Extend `app/frontend/src/i18n.test.tsx` and the locale coverage in `app/frontend/src/test/`, including language selector expectations in the accessibility tests and the locale list in `e2e-smoke.spec.ts`. Update `app/backend/tests/test_help_pages.py` for the new help page count. Cover regional `Accept-Language` resolution in `app/backend/tests/test_i18n.py` and localized output in `app/backend/tests/test_export_api.py`.

From the repository root, check locale content, frontend key coverage, and the generated help pages.

```powershell
python scripts/check_locale_content.py
python scripts/check_locale_parity.py
python scripts/build_help_pages.py --check
```

Run the verification pipeline with browser tests.

```batch
cmd /c scripts\verify_all.cmd --with-e2e
```

## Release hygiene

- regenerate API contracts: `python scripts/generate_frontend_api_types.py`
- regenerate API docs: `python scripts/generate_api_docs.py`
- run workspace roundtrip verification: `python scripts/verify_workspace_backup.py --fixture`
- run full verify pipeline
- refresh smoke screenshots if UI changed materially

## Local cleanup

`python scripts/cleanup_test_artifacts.py` (use `--dry-run` first) removes
local pytest temp dirs, `.coverage`, the cxkm sandbox, and the mkdocs `site/`
build. Everything it touches is recreated on the next test/build run; no
tracked content is affected.

## Screenshots

Each smoke run saves its screenshots and downloads under `archive/smoke-runs/`.
The verification pipeline uses `--archive-only`. To refresh the five images in
`docs/demo/`, run `python scripts/run_local_smoke.py --skip-build` against
a current frontend build. The documentation site copies tracked demo images
into `docs-site/public/demo/` during `npm --prefix docs-site run prebuild`.
