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

The runner gives the Playwright process 20 minutes by default. Pass a positive
number of seconds to `--timeout-seconds` to override that deadline. Playwright
allows 45 seconds per test.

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

On the destination instance, validate the original JSON file without editing
or reformatting it. For signed backups, configure the same
`AB_WORKSPACE_SIGNING_KEY` on both instances.

```bash
curl --fail http://127.0.0.1:8008/api/v1/workspace/validate \
  -H "Content-Type: application/json" \
  --data-binary @workspace-backup.json
```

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

Compare the returned `imported_*` counts with the validated counts, then open
a restored project and check its history. The backup contains the following
records and integrity fields.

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

Set `AB_WORKSPACE_SIGNING_KEY` before running the command to exercise signature
verification. Check for `signature_verified: true` in the result. To rehearse
with sample data, use `--fixture` and omit `--db-path`.

Use `--output` to choose a JSON destination. The script restores the candidate
file and checks the record counts before replacing an existing backup. A failed
restore leaves the previous file intact. The script rejects the source database
and its `-wal`, `-shm` and `-journal` files as destinations.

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

Readiness returns `503`:

- check SQLite path and write access
- check schema version and journal mode in `GET /readyz`
- if `AB_SERVE_FRONTEND_DIST=true`, ensure `app/frontend/dist/index.html` exists
- inspect `GET /api/v1/diagnostics` for frontend/LLM/storage details

Frontend loads but backend requests fail:

- confirm `VITE_API_BASE_URL`
- if write-token auth is enabled, confirm that the browser-session token is present and accepted by diagnostics
- if read-only auth is enabled, verify diagnostics/docs work while mutations still reject with `403`
- if requests start returning `429`, inspect `Retry-After` and tune `AB_RATE_LIMIT_*` or `AB_AUTH_FAILURE_*` for the target runtime
- verify CORS env values if frontend is on another origin
- use `request_id` and `X-Error-Code` from API failures to correlate UI errors with backend logs
- use diagnostics runtime counters and guard settings to confirm whether failures are isolated, rate-limited, or caused by request-size policy on the current process lifetime

Workspace import fails:

- validate JSON shape against `docs/API.md`
- if the payload is legitimately large, confirm `AB_MAX_WORKSPACE_BODY_BYTES` is high enough for the target runtime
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
- if a delivery is stuck in `retrying`, wait for the next in-process backoff window before retrying manually
- generic consumers must verify `X-AB-Signature` with the stored shared secret; Slack subscriptions do not include that header
- repeated terminal failures move the delivery into the DB-backed dead-letter history with `status=failed`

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
