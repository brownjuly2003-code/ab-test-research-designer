---
title: "Changelog"
editUrl: "https://github.com/brownjuly2003-code/ab-test-research-designer/edit/main/CHANGELOG.md"
---

# Changelog

## Trialmark source preview · 2026-12-30.1

[Review a modelled experiment](/ab-test-research-designer/guides/overview/#review-a-modelled-experiment)
from synthetic counts to an independently verifiable decision.

- Open `/runs` to compare conversion rates with or without refund and
  support-contact guardrails. Each human decision links to its analysis.
- Download the review ZIP and check it in Workbench or run
  `trialmark-verify --review experiment-review.zip` offline. The verifier
  checks both bundles, the decision link and the report. The example
  decision is unsigned.
- If the save response is lost or incomplete, keep the same analysis open
  and submit the unchanged decision again. The original reviewer gets
  the same saved record. An edited verdict or rationale is a new submission.
- Workspace restores check file encoding and integrity before applying
  changes. Retention preserves queued webhook deliveries. Invalid webhook
  ports and all-blank event filters are rejected before saving.

**Upgrading from the previous preview.** Back up PostgreSQL and stop older
webhook workers before starting the new version. After [migration 20](/ab-test-research-designer/guides/production/#schema-and-migrations),
replicas that expect schema 19 fail readiness checks. Manual webhook tests
with interrupted deliveries keep their history and lose scheduled retries.

The stable designer remains at v1.3.1. A release tag and container image
are pending a fix for [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
and a clean dependency audit.

## Trialmark source preview · 2026-12-22.1

This preview keeps the stable designer at v1.3.1. The Trialmark CLI and
bundle format remain experimental.

- A restored workspace keeps the order of tied history entries and opens
  the saved analysis linked to each project. Restored demos are available
  from the guest page, including projects on later pages.
- Delayed reads, saves, imports and exports stay with the session that
  started them. Rechecking a token temporarily pauses writes and preserves
  the draft. A rate-limited import can be retried by the original writer.
- Statistical reports, comparisons and chart exports use the analysis shown
  on screen. The browser can recover an unsaved draft independently of a
  backup of saved projects.

### Fixes and verification

- PDF export tests use pypdf 7.2.0. The native PostgreSQL test cluster sets
  its password through standard input before it starts accepting connections.
  The API catalog now ignores closing brackets inside comments, even in
  unfinished method lists.

- The System panel and notifications show the latest API token check in all
  seven languages. A delayed response can no longer restore write access
  after a failed check, a permission change or a token replacement.

- Production charts share repeated Recharts helpers. The browser test runner
  also stops its child processes when a run reaches its deadline.

- `verify_workspace_backup.py` now checks existing SQLite workspaces on a
  temporary snapshot, including committed WAL changes. It rejects missing or
  unrelated databases and preserves the last backup if the restore check fails.

- Startup and rejected-request logs now report the same authentication mode
  as `/readyz`. Admin-only and public-demo instances no longer appear open.
  Local smoke and browser runs use independent credentials and storage.

- Binary experiments keep the correct verdict and confidence near the 1%,
  95% and 99% probability thresholds, including when the groups differ
  greatly in size. Live stats, decisions and Markdown exports distinguish
  values on either side of a threshold even when they round to the same
  percentage. A small positive share of the planned sample now shows as
  `<0.01%` when it would otherwise round to zero.

- The wizard shows one analysis method selector when choosing Fisher's
  exact test or TOST. Switching metrics rechecks fields already visited.
  Ratio and count errors point to the affected fields in all seven languages.
  The inline messages survive a trip to Review and clear after correction.

- Importing a draft with malformed numbers or metric names leaves the
  current draft intact. The wizard preserves cluster settings and numeric
  strings from older files. Live previews and analysis now apply the same
  traffic, precision and sequential planning limits.

- Review shows which direction harms each guardrail and the allowed
  degradation, including zero. Screen readers can identify the error for
  each invalid input, including when several guardrails share a message.

- Power curve downloads show an error when the chart is unavailable or the
  browser cannot create the file. The export buttons allow another attempt.

- Slack project lists, status cards and audit notifications display ampersands
  and angle brackets in project names literally.

- Opening a different saved comparison while an export is pending allows an
  immediate Markdown or PDF download for the new comparison. Each download
  uses the analysis runs selected when it was requested.

- Comparisons and Monte Carlo simulations omit observations carried unchanged
  from a different primary metric. A design update can still save new
  observations for the new metric in the same request.

## Trialmark preview · 2026-11-29.1

Experimental prerelease. Bundle and CLI interfaces may change.

- Freeze an experiment protocol, validate aggregate inputs, run an analysis, and record a human decision from the CLI or Workbench. A portable `.tmk` bundle binds the protocol, data source, estimates and decision.
- Inspect ABX 0.1 bundles offline, verify lineage and optional signatures, and replay supported binary statistics. The conformance corpus includes valid and invalid examples.
- Sequential reads enforce calibrated per-look sample floors on supported designs. The statistical oracle checks reference results, including group-sequential boundaries and multi-covariate CUPED.
- Observed-results and survival analyses include more precise interval and Cox estimates. The audit viewer keeps entries and errors scoped to the active filter.

## [1.3.1] - 2026-07-30

### Added

- `docs/PROJECT_CLOSURE.md` freezes the shipped product scope, classifies
  historical/research plans as non-active work, records preserved local
  artifacts, and keeps the final publish/release/demo evidence gates explicit.
- No-Docker single-port local runner (`scripts/run_local.py`): bootstrap venv,
  install backend lock, build frontend dist, and serve the product on one port
  without Compose. Documented in README; covered by `test_run_local_script.py`.

### Changed

- Hugging Face publication path retired (owner decision 2026-07-30): current
  operational docs and the public docs-site are local-first / GitHub-only;
  GitHub-to-HF workflows `deploy-hf.yml` and `space-maintenance.yml` removed
  from the active tree. Legacy optional snapshot code remains in-repo but is
  not a supported publication target and is outside closure.

### Security

- frontend `eslint-toolchain`: pin transitive `brace-expansion` to audit-clean `5.0.8` via npm `overrides` (GHSA-mh99-v99m-4gvg / CVE-2026-14257), plus a dual-API compat preload so minimatch@3 (eslint-plugin-react / jsx-a11y) still accepts brace globs while modern `.expand` consumers keep working. Lint runs a deterministic preflight; `npm audit --audit-level=high` is clean after clean install.
- docs-site: pin transitive `svgo` to `4.0.2` via npm `overrides` (GHSA-2p49-hgcm-8545 / removeScripts). `npm audit --audit-level=high` is clean after clean install.
- docs-site: replace compromised Astro lock/package resolution state
  (`7e5f2657`) so clean install, audit, tests, and production build stay green.
- Slack ingress (audit F-05): `/slack/commands|interactive|events` now share a dedicated body cap (`AB_MAX_SLACK_BODY_BYTES`, default 64 KiB) and request-count rate limit; invalid signatures are throttled (`AB_SLACK_INVALID_SIGNATURE_*`) before form/json parsing. Oversized bodies return 413 without unbounded buffering.
- Cost-aware compute admission (audit F-06): expensive `/api/v1/results*` and bandit simulation estimate cost units after schema validation (analyzer type, N, resamples/table size) and acquire a bounded heavy/cheap concurrency + in-flight cost budget before resampling starts. Overload returns 429 `compute_capacity_exceeded` with `Retry-After`; cheap summary tests keep a separate lane.
- API key scopes (audit F-09): issued keys are only `read`/`write`. Schema and UI no longer offer `admin`. Legacy stored `scope=admin` keys normalize to `write` on startup with an audit entry (`api_key_scope_normalized`). Operator surfaces (`/api/v1/keys`, `/api/v1/webhooks`) require static `AB_ADMIN_TOKEN` only; missing token returns `401`/`admin_token_not_configured`, and a write key attempting operator routes returns `403`/`admin_token_required`.

### Changed

- Frontend API client split (plan step 8): monolithic `lib/api.ts` → domain modules under `lib/api/` (`client`, `projects`, `analysis`, `keys`, `webhooks`, `system`, `workspace`) with a stable `lib/api.ts` facade. `ApiKey*` / `Webhook*` DTOs re-export OpenAPI-generated types instead of hand-maintained duplicates.
- `ApiKeyManager` i18n (×7 locales) plus create-modal keyboard a11y (focus trap, Escape, focus restore) and destructive delete confirmation via `InlineConfirmButton`.
- `ComparisonDetails` i18n (×7 locales): saved snapshot comparison labels no longer hardcode English.
- Locale key parity + static `t()` usage gate (`scripts/check_locale_parity.py`) in `verify_all` and CI: plural-family-aware coverage vs `en.json`, stale extras fail, missing catalog keys used in `src` fail.
- Frontend ESLint flat baseline (TS parser, React hooks `rules-of-hooks`, JSX a11y) via side-by-side `eslint-toolchain` (TypeScript 5.9) while the app stays on TypeScript 7; wired into `npm run lint` / `verify_all` / CI.
- Bundle budget gate reports per-chunk raw/gzip sizes and total gzip; hard ceilings unchanged. Raising budgets requires ADR (`docs/adr/0002-frontend-bundle-budget.md`).
- Scientific oracle gate (plan step 9): optional pinned SciPy/statsmodels/lifelines environment (`app/backend/requirements-oracle.txt`) plus `scripts/run_statistical_oracle.py`, producing `.ci-artifacts/statistical-oracle.json` with dependency versions, method-specific tolerances, and 97 differential/metamorphic checks across Student/F tails, binary intervals, exact/count/categorical tests, robust/paired/omnibus/survival/Cox, ratio delta method, SRM, multiple-testing, CUPED, cluster design effects, sequential boundaries, Bayesian precision sizing, always-valid inference, and guardrails. CI now uploads the oracle artifact and runs the job on PR/main, manual, and weekly scheduled workflows; production requirements stay unchanged.
- Decision readout practical-significance policy `practical_v1` (audit F-07 / ADR 0001): `ship` now requires a statistical win **and** CI lower bound ≥ design minimum worthwhile effect (absolute MDE from `mde_pct`). Trivial-but-significant effects become `no_ship` / `keep_running` with machine-readable reason codes. Response includes `policy` + `evidence` (policy version, MWE, planned power); observed post-hoc power is explicitly not used for the verdict. Live history snapshots are not rewritten.

### Fixed

- `check_locale_content.py` docstring no longer claims a non-existent CI key-parity gate; it only scans values for mojibake/U+FFFD.
- Broken `t("comparison.loading")` key in `ComparisonSection` → `results.comparison.loading`.
- Wizard field labels for count/ratio/Bayesian/exposure keys now exist in all 7 locales (were RU-only extras / EN `defaultValue` fallbacks).
- jsdom Canvas noise: stable `HTMLCanvasElement.getContext` / `toDataURL` stubs in vitest setup (typed for TS 7).
- PostgreSQL parameter typing (audit F-03): removed content-based `{`/`[` + `json.loads` → `Jsonb` inference. Intentional JSON/JSONB values bind via explicit `JsonParam`; JSON-looking TEXT (`project_name`, `user_id`, `metric`, `stratum`, exclusion reasons, …) round-trips unchanged on SQLite and PostgreSQL. `?` → `%s` remains a documented temporary portability shim.
- Analytical population (audit F-02): primary, holdout, strata, and event-timing now share one `analytical_population_v1` contract (identity one-hop fold, first-exposure-wins, manual + rate-spike exclusions). Holdout no longer groups by raw `user_id` without identity/exclusions. Live-stats gains a `population` fingerprint block; identity ingest rejects chain/cycle links.
- CUPED and ratio rollups now use the same `analytical_population_v1` contract
  as primary/holdout/timing/strata (identity fold, first-exposure-wins, manual
  + rate-spike exclusions); residual raw-`user_id` path closed
  (`e18e2a3d`, `530c6db2`; `test_analytical_population.py`).
- Stable centered moments for continuous primary/holdout/guardrail/stratified,
  CUPED, and ratio aggregates so large-magnitude metric values no longer
  collapse `centered_sxx`/`syy`/`sxy` to zero under float accumulation.
- PostgreSQL `conversions.value` promoted from REAL to DOUBLE PRECISION
  (migration 17, `58f48b14`) so ratio/CUPED metric precision matches SQLite
  float64 semantics near large means.
- HF SQLite snapshots are now WAL-consistent and atomic: push stages via `sqlite3.Connection.backup()` (includes WAL-visible commits), runs `PRAGMA quick_check`, and uploads DB+metadata in one HF `create_commit`. Restore binds both artifacts to one remote revision, refuses corrupt/SHA-mismatched DBs without replacing a working file, and re-runs schema bootstrap after replace so schema `N-1` snapshots migrate to the build `user_version`.
- HF SQLite restore keeps a pre-replace rollback copy and reverts the live DB if post-replace migrate/smoke fails; WAL/SHM sidecars are cleared on replace. Push/restore emit structured metrics (`snapshot_push` / `snapshot_restore`). Concurrent-writer backup integrity and fault-injected `create_commit` failure (previous revision still restorable) are covered by tests.
- SQLite connections are now closed deterministically: `_BackendCore._transaction()` wraps every repository query (transaction scope + `close()`), replacing the bare `with self._connect()` pattern whose context manager only commits and leaves the file handle to the GC. Surfaced as ~4.5k `ResourceWarning`s once pytest-cov 7 stopped suppressing them; the postgres pooled wrapper gained a no-op `close()` since its `__exit__` already returns the connection to the pool.
- Mobile topbar overflow: narrow viewports wrap `.topbar-inner` / `.topbar-controls` so language/theme controls no longer clip off-screen.
- Landing WCAG AA / semantic-region gate: EmptyState demo list is a labeled `section`, accent tokens split fill vs on-surface (`--color-primary-fg`) with muted text raised for AA contrast, and the Playwright e2e smoke asserts axe WCAG 2.0/2.1 A/AA plus theme-settled contrast on the landing surface.

### Dependencies

- 2026-07-29 Dependabot wave on `main` (merged): frontend minor/patch group
  (`#129`), actions minor/patch group (`#130`), `actions/setup-python` major
  (`#131`), `actions/setup-node` major (`#132`), `@astrojs/starlight` (`#134`).
  PR `#133` (hypothesis pip-minor-patch) closed without merge.

## [1.3.0] - 2026-07-18

### Added

- Frontend unit-test coverage gate as a dedicated CI job (`frontend-coverage`): vitest v8 coverage with floors at measured coverage minus ~3 p.p. (lines/statements 75, functions 78, branches 67), kept out of the verify path because instrumentation slows the suite.
- Three Playwright e2e scenarios beyond the smoke flow: locale switching incl. Arabic RTL with persistence across reload, workspace export→import roundtrip, and webhook manager create/delete. The e2e runner now boots a second admin-token-enabled backend for the webhook spec, since keys/webhooks surfaces are admin-only at the middleware level and enabling the token instance-wide would close the anonymous smoke paths.

### Changed

- Toolchain moved to Python 3.14: Docker runtime base image, all CI jobs, and the mypy target. Code keeps a 3.13 compatibility floor (ruff `target-version`) so local dev on 3.13 keeps working. Closes the deferred Dependabot #91.
- Frontend build toolchain moved to Node 26: Docker frontend-build base image and `setup-node` in CI/docs-site workflows. Closes the deferred Dependabot #89.
- Admin retention purge (`POST /api/v1/admin/retention/purge`) now defaults to `dry_run=true`; deletion requires an explicit `dry_run=false` (safety default for a destructive admin operation).
- Caller-keyed OpenAI adapter: default model updated from the retired `gpt-4o-mini` to `gpt-5.6-luna`, and the model is now configurable via `AB_OPENAI_MODEL`.
- CI badge payloads moved off `main`: the badge job now force-pushes a single-commit orphan branch `generated/badges` and README/shields endpoints read from it, so bot commits no longer pollute main history.

### Fixed

- `docs-site/scripts/gen-experiments.mjs`: `tableEscape` now escapes backslashes before pipes, so a literal `\|` in source data can no longer break markdown table cells (CodeQL `js/incomplete-sanitization`).

### Security

- CodeQL alert triage: sessionStorage session-token alert dismissed as by-design with rationale recorded in `SECURITY.md` threat model notes; intentional fake-DSN logging in the redaction test dismissed as test-only.

## [1.2.0] - 2026-07-17

### Added

- Dedicated rate-limit bucket for CPU-heavy simulation endpoints (`/api/v1/projects/compare`, `/api/v1/simulate/bandit`): `AB_HEAVY_RATE_LIMIT_REQUESTS` / `AB_HEAVY_RATE_LIMIT_WINDOW_SECONDS` (default 30/60s) layered on top of the global window, so anonymous demo traffic cannot keep the CPU pegged while staying inside the CRUD-sized limit.
- `SECURITY.md` (private vulnerability reporting, documented threat-model highlights), `CONTRIBUTING.md`, and GitHub issue/PR templates.
- CodeQL static analysis workflow (python + javascript-typescript) on PRs, main pushes and a weekly schedule.

- Durable webhook outbox: delivery rows are committed in the same transaction as their audit event and claimed by a background worker under a database lease, so retries survive restarts and replicas never race the same row (`webhook_deliveries.next_attempt_at` / `lease_expires_at`, schema v15 on both backends). Diagnostics now reports webhook queue depth per status and the age of the queue head.
- Webhook SSRF guard: targets that resolve to a private, loopback or link-local address are refused at delivery time (and literal non-public IPs rejected at subscription create/update); `AB_ENV=local` keeps the localhost carve-out for development. Response bodies are read from the network up to 64 KB with an explicit truncation marker, instead of buffering arbitrarily large responses.
- Metric capability registry (`metric_capabilities` + frontend `metricCapabilities.ts`) as the single source of truth for planning families and post-hoc analyzer payload kinds, so count/ratio support cannot drift across schema/dispatch/UI unions.
- Diagnostics topology contract (`single_instance` / in-process rate limits and counters) and opt-in retention windows (`AB_RETENTION_*_DAYS`) with admin dry-run purge at `POST /api/v1/admin/retention/purge`.
- Process-local RED latency on diagnostics runtime: average/max `process_time_ms` and `error_rate` over the process lifetime.
- Deterministic frontend bundle budget gate and honest Python 3.13 support claim in CI (audit F-13).
- Build SHA stamped into health/diagnostics/image metadata (`AB_BUILD_SHA` / git fallback) so releases are distinguishable between semver tags (audit F-07).

- Added Checkout-redesign case study section to README with reproducible numbers from backend calculation and Bayesian interim check.
- Regenerated demo screenshots to match v1.1.0 UI (comparison dashboard, webhook manager).
- Seeded the Hugging Face Space demo workspace on startup with an idempotent backend hook so the public demo loads with pre-populated projects.
- Added GitHub Actions workflow `docker-publish.yml` to publish multi-arch Docker images to `ghcr.io/brownjuly2003-code/ab-test-research-designer` on every `v*` tag push.
- Added dynamic shields.io badges (tests count, backend coverage, Lighthouse performance) in README, refreshed by a new CI job `update-metrics-badges` that commits `badges/*.json` back to `main` after green verify + lighthouse runs.
- Added `scripts/collect_badge_metrics.py` plus `--with-coverage` and `--artifacts-dir` flags on `scripts/verify_all.{py,cmd}` so the same collector can run locally and in CI.
- Full de/es UI translation (leaf-key parity with `en` enforced by `scripts/check_locale_content.py`, terminology anchors for A/B-Test / Variante / Referenz and test A/B / variante / línea base).
- Hugging Face Dataset snapshot service (`SnapshotService`) pushing SQLite to a private HF Dataset with sha256 verification, atomic rename, startup restore, and opt-in through `AB_HF_SNAPSHOT_REPO` / `AB_HF_TOKEN` / `AB_HF_SNAPSHOT_INTERVAL_SECONDS`.
- Documentation site (Astro Starlight) at [brownjuly2003-code.github.io/ab-test-research-designer](https://brownjuly2003-code.github.io/ab-test-research-designer/), sourced from `docs-site/` and deployed via `.github/workflows/docs-site.yml` on main push (started as mkdocs-material, migrated to Starlight before release).
- Expanded the template library to 10 industry presets (`email_campaign`, `push_notification_reactivation`, `app_onboarding_drop_off`, `search_ranking_ctr`, `trial_to_paid` added on top of the original 5), with a `TemplateGallery` UI entry point from the sidebar.
- Optional OpenAI / Anthropic LLM adapter with browser-session token routing (`X-AB-LLM-Provider` + `X-AB-LLM-Token` headers, CORS-aware), token masking in logs, and a Settings panel to configure credentials client-side.
- Monte-Carlo distribution view in the comparison dashboard: `simulate_comparison` service (parametric Beta-Bernoulli for binary, Normal bootstrap for continuous, deterministic with `seed=42`), `POST /api/v1/projects/compare?include_monte_carlo=true&monte_carlo_simulations=<1000..50000>` opt-in query, 50-bucket histogram + interactive probability-above-threshold slider.
- French / Simplified-Chinese / Arabic locales with RTL layout support for Arabic (`document.documentElement.dir = "rtl"`, ~10 CSS modules switched to `inset-inline-*` / `margin-inline-*` / `border-inline-*` logical properties), frontend and backend leaf-key parity with `en`, 7-button language switcher with `aria-pressed`.
- Extended Hypothesis property-test coverage for numerical stability (degenerate conversions, zero variance, ultra-strict alpha), Bayesian prior edge cases, SRM imbalance, sequential boundary monotonicity, and Monte-Carlo determinism + cap boundaries.
- Optional Postgres backend via `AB_DATABASE_URL` with pluggable `DatabaseBackend` protocol (SQLite default, Postgres via `psycopg[binary]` when URL scheme is `postgresql://`), connection pooling through `AB_DB_POOL_SIZE`, `/healthz` and `/readyz` probes backend-aware, dedicated `verify-postgres` CI matrix job spinning `postgres:16-alpine` via testcontainers.
- Slack App integration bundled alongside Postgres: `slack/app-manifest.yml` for manifest install, OAuth flow with CSRF state, HMAC SHA256 request signature verification with 5-minute replay guard, `/ab-test projects | status <id> | run <id>` slash commands returning Blocks-formatted responses, interactive approve/request-review buttons.
- `scripts/cleanup_test_artifacts.py` — `--dry-run` aware sweeper for pytest temp roots, `.coverage`, the cxkm sandbox, and the local mkdocs `site/` build. Documented in `docs/RUNBOOK.md` under "Local cleanup".
- `scripts/sync_doc_screenshots.py` — mirrors `docs/demo/*.png` (the smoke source of truth, referenced by README via `raw.githubusercontent.com`) into `docs-site/assets/screenshots/`. Compares SHA-256 to skip unchanged pixels; run manually when screenshots change. Documented in `docs/RUNBOOK.md` under "Screenshots".
- `docs/RUNBOOK.md` Slack section now documents the token-at-rest posture: bot/user tokens are stored plaintext in SQLite/Postgres under the local-first threat model, with explicit guidance for hosted setups (filesystem permissions, sandbox workspaces, rotation via re-running `/slack/install`).

### Changed

- The public Hugging Face Space now runs `AB_ENV=demo` (was the default `local`): the webhook SSRF guard and the HTTPS-only webhook target rule stay active on the public host, matching the fly.toml posture.
- Production responses to unexpected `ValueError`s carry a generic `Invalid value` detail; the real message goes to the server log. Local/demo keep the full validation text.
- Backend `requirements.txt` / `requirements-dev.txt` are now uv-compiled universal locks with sha256 hashes for all packages including transitives; direct dependencies live in `requirements*.in`. The Docker image installs with `--require-hashes`.
- All GitHub Actions are pinned to commit SHAs (with version comments so dependabot keeps bumping them).
- Orchestration decompositions without public API breaks (audit F-11): `live_stats` package, `results` family package, `projectStore` domain slices, typed `apiJsonRequest`/`apiBlobRequest` helper, and `repository/execution` rollup package — facades keep prior import paths.
- Public docs-site curated to an explicit allowlist so internal plan archives no longer publish (audit F-08).
- Runtime Docker image split: production image no longer carries test/lint toolchains; bases pinned with a pre-push scan path (audit F-10).
- Lazy-loaded locale JSONs via `i18next-http-backend` (moved to `app/frontend/public/locales/`); main JS chunk dropped from 247.88 KB to 122.18 KB gzip (-50%). Vendor libs split into `vendor-react` / `vendor-i18n` / `vendor-state` chunks for long-term caching.
- Centralized the noop `ResizeObserver` jsdom stub in `app/frontend/src/test/setup.ts`; removed the per-file `vi.stubGlobal('ResizeObserver', …)` boilerplate that was duplicated across 10 chart/a11y test files. `mockBlobDownloadGlobals(objectUrl?)` helper added to `app/frontend/src/test/dom.ts` for the `URL.createObjectURL` + `HTMLAnchorElement.click` stub block previously duplicated across `App.test.tsx` and `ChartExport.test.tsx`.
- `api_key_used` audit log writes are deferred from the auth middleware hot path to a starlette `BackgroundTask` attached to the response. The synchronous SQLite insert no longer blocks request processing for authenticated traffic. The pending audit is recorded on `request.state.pending_api_key_audit` and attached in `finalize_response()` so it still fires on early-return paths (read-scope POST → 403, rate-limit → 429, body-too-large → 413), preserving the previous audit semantics. Client-visible behavior is unchanged for sequential requests; concurrent observers querying `/api/v1/audit?action=api_key_used` immediately after an authenticated call may briefly miss the entry while the background write completes.
- Postgres CI was extended from a project-creation smoke into a contract suite covering workspace import/export, audit log, API key lifecycle, webhook subscription CRUD, Slack installation upsert, and query-filter pagination. A shared `postgres_repository` module-scoped fixture amortizes the testcontainer pull across the suite.
- `_betacf` (the regularized-beta continued fraction backing Student-t) now emits `StudentTConvergenceWarning` if it ever exhausts its 200-iteration budget; this never fires for `df ≥ 1` and `x ∈ [0, 1]` in practice but guards future numerical regressions instead of returning a silent best-estimate.

### Fixed

- **Audit P0/P1 (2026-07-11):** DSN/credential redaction on diagnostics and logs; production auth fail-fast so anonymous mutations cannot run under production config; count metric vertical contract (save/list/filter/load) across backend+frontend; npm advisory gates on both package roots; truthful CI badge counts waiting on both test suites and all verify jobs.
- **Continuous post-test math:** `analyze_results` for continuous metrics now uses Welch Student-t for both the p-value and the confidence interval (was returning a normal-approximation p-value with a z-critical CI regardless of `df`). New `app/backend/app/stats/student_t.py` implements `t_cdf`/`t_ppf` via stdlib regularized incomplete beta (zero scipy dep); 24 unit cases assert ≤1e-7 / ≤1e-4 vs scipy. Continuous `power_achieved` is now computed (was hardcoded `0.0`) using a two-sided expression (upper + lower tail) so it equals α at zero observed effect instead of α/2.
- **Workspace import atomicity:** `import_workspace()` now opens a `BEGIN IMMEDIATE` transaction explicitly. Default Python `sqlite3` deferred-mode transactions could race across concurrent imports.
- **Snapshot loop resilience:** the periodic HF snapshot push is now wrapped in `try/except` so a transient failure logs and continues instead of killing the background task silently.
- **Rate limiter memory:** `SlidingWindowRateLimiter` periodically prunes buckets whose last event is outside the window. Long-uptime deployments no longer accumulate state for rotated client IPs/API keys.
- **Pytest on Windows:** `pytest.ini` now sets `--basetemp=.pytest_basetemp` so the default `python -m pytest` command works without manual flags. Legacy `app/backend/tests/.tmp/` (~990 MB on long-lived checkouts) removable via new `scripts/cleanup_test_artifacts.py`.
- **Locale parity:** ar/de/es/fr/zh receive the missing `sidebarPanel.slackApp.*` block (12 keys); locale leaf-key counts now match en for all shipped locales.
- **OpenAPI metadata:** `license_info` is now `MIT` (was `UNLICENSED`); the placeholder contact email was removed, eliminating the `email-validator not installed` warning during contract/API-doc generation.
- **Cross-backend audit log:** `log_audit_entry` now uses `INSERT … RETURNING id` instead of `cursor.lastrowid`, which `_PostgresCursorResult` always returns as `None`; audit events were silently dropped from API responses when running on Postgres.
- **Rate limiter prune correctness:** `_prune_locked` now respects the per-call `window_seconds` override stored on each bucket. Previously a bucket with an API-key-specific longer window would be evicted at the global window boundary; the next call with the override saw an empty bucket and silently bypassed its limit.
- `.env.example`: `AB_DB_PATH` and `AB_FRONTEND_DIST_PATH` are now commented templates (the backend already derives absolute defaults from the package location). The earlier relative-path defaults broke through `Path('./...').as_posix()` → `sqlite:///app/...` resolving to absolute `/app/...`. `AB_ADMIN_TOKEN=` added so secure self-hosted setup works from copy-paste.
- Accessibility tests (`PosteriorPlot`, `a11y-results` full-panel, `a11y-comparison-dashboard`) no longer time out: a flat recharts mock in `app/frontend/src/test/recharts-stub.tsx` removes 1000+ SVG nodes per chart from axe's scan, reducing full-panel axe duration from 15-30s to ~3s. The deleted visual `.recharts-area-area` assertion was preserved in a new `PosteriorPlot.integration.test.tsx` using a ResponsiveContainer-only clone-element mock so real recharts renders in jsdom.
- `ProjectRepository` now handles unix-absolute SQLite URLs (`sqlite:////home/user/db.sqlite3`) without doubling the leading slash, fixing `test_diagnostics_endpoint` path assertion on Linux CI.
- Postgres integration tests skip on Windows CI where Docker Linux containers are unavailable (`testcontainers-ryuk` 404 on container create).
- Hypothesis property tests uncovered and fixed degenerate-input guards in `calculations_service`: zero variance continuous, conversion in {0, 1}, `mde = 0`, ultra-strict alpha.
- `verify_all.cmd` no longer masks failures of steps inside parenthesized blocks (frontend build, bundle budget, e2e, lighthouse, smoke, docker flows): `%errorlevel%` expands at parse time inside `( … )` — always 0 — so `exit /b %errorlevel%` reported success on failure. Those exits now return a literal 1.

### Dependencies

- Dependabot debt cleared to zero open unaddressed PRs. Minor/patch groups: backend pip (pydantic 2.13.4, psycopg 3.3.4, uvicorn 0.51.0, pypdf 6.14.2, pytest 9.1.1, playwright 1.61, hypothesis 6.156, testcontainers 4.14, ruff 0.15.22), frontend npm (11 packages incl. react patch), docs-site (sharp 0.35, starlight 0.41, yaml 2.9). Majors: TypeScript 7.0.2, Astro 7.1.0, mypy 2.3.0 (two now-unused `type: ignore` comments removed), and the coupled vite 8.1.5 + `@vitejs/plugin-react` 6.0.3 + vitest 4.1.10 cluster. GitHub Actions: upload-artifact 7, docker setup-qemu 4 / metadata 6 / build-push 7. Deliberately deferred pending a runtime decision: Python 3.14-slim and Node 26 Docker bases.
- pydantic 2.13 stopped splitting identical input/output schema variants, so the generated frontend contract (`api-contract.ts`) uses unified names (`ExperimentInput` instead of `ExperimentInput_Input`/`_Output` etc.).
- vite 8 (rolldown) migration: `manualChunks` moved from object to function form (same vendor split); the test helper `mockBlobDownloadGlobals` now stubs `URL.createObjectURL`/`revokeObjectURL` on a `URL` subclass instead of replacing the global, because the vite module runner constructs `URL`s while lazy-loading chunks inside tests.
- Dependabot's lock edits are superseded by uv-recompiled locks (`uv pip compile --universal --generate-hashes`); dependabot regenerates `requirements*.txt` without platform markers, which silently drops win32-only packages (`colorama`) and breaks Windows installs.

### Security

- Repository security features enabled: Dependabot alerts, secret scanning, and push protection.

## [1.1.0] - 2026-04-21

### Added

- multi-project comparison dashboard with lazy-loaded React chunk, power curves, sensitivity grid, forest-plot observed effects, and shared/unique insight panels, plus `POST /api/v1/projects/compare` and `POST /api/v1/export/comparison` (Markdown and PDF)
- outbound webhook subscriptions (Slack and generic JSON) with admin-guarded CRUD, delivery history, retry/dead-letter tracking, and HMAC-signed `X-AB-Signature` headers for generic consumers
- property-based statistical test suite (`hypothesis==6.152.1`) covering monotonicity and round-trip invariants for binary, continuous, SRM, group-sequential, and Bayesian calculators
- German (`de`) and Spanish (`es`) UI and report locales with `Accept-Language` regional fallback on the backend; header switcher now ships all four languages

### Changed

- `resolve_language` now accepts any registered primary language tag and returns it directly instead of an explicit `en`/`ru` ladder
- bumped backend `app_version` default and frontend `package.json` to `1.1.0`

## [1.0.0] - 2026-04-22

### Added

- experiment template gallery with five YAML presets for common test scenarios (`319820a0`)
- shareable HTML and Markdown reports plus stored project PDF/CSV/XLSX exports for deterministic analysis output (`8413328e`)
- project list filters for faster workspace triage (`0cdfa379`)
- keyboard shortcut help for save, run, and export flows (`0cdfa379`)
- project audit log endpoint and persisted request trail metadata (`7eac8f59`)
- deterministic SRM checks, Bayesian sizing, group sequential boundaries, and CUPED-aware calculations in the shipped analysis stack (`8413328e`)
- multi-metric guardrail planning and report sections across backend and UI (`8413328e`)
- Recharts-powered visualisations, result cards, and sensitivity views in the redesigned frontend (`5ea60181`)
- theme toggle for the refreshed dashboard interface (`5ea60181`)
- expanded axe accessibility coverage across wizard, results, sidebar, and modal flows (`9882d079`)
- Lighthouse CI verification against the backend-served frontend with enforced thresholds (`7a156794`)

### Changed

- decomposed `App` and `ResultsPanel` into smaller route- and store-backed frontend modules for the BCG release wave (`8413328e`)
- moved wizard, analysis, project, draft, and theme state into dedicated Zustand stores (`8413328e`)
- refreshed the UI icon system around Lucide components and the new visual design layer (`5ea60181`)
- regenerated the frontend API contract and backend API docs alongside templates, filters, audit, and report endpoints (`7eac8f59`)
- hardened the workspace backup and recovery flow for local verification and restore drills (`a1d8606c`)

### Fixed

- resolved wizard, dialog, and menu accessibility regressions surfaced by the expanded axe suite (`9882d079`)

## 2026-03-09

### Release hardening

- removed build-time frontend token injection and switched the UI to browser-session API tokens
- made the frontend fail closed for write actions until backend diagnostics explicitly confirm write-capable access
- split soft archive from permanent delete so `POST /api/v1/projects/{id}/archive` preserves history while `DELETE /api/v1/projects/{id}` hard-deletes it
- added optional HMAC-signed workspace backups via `AB_WORKSPACE_SIGNING_KEY`, plus signed import/validate enforcement and runtime diagnostics for backup-signing mode
- extended local verify wrappers, Docker verification, and CI wiring to cover signed workspace backup flows and removed the obsolete `VITE_API_TOKEN` path from CI
- made `scripts/verify_all.ps1` a thin delegation wrapper to the canonical batch verify path so Windows verification no longer drifts
- fixed workspace export/import round-trip regressions so exported bundles now validate and reimport cleanly with matching checksums
- normalized repository boolean fields for project list responses and closed the broken workspace import SQL insert path
- regenerated frontend API contracts and API docs to match the current backend/archive schema
- stabilized the smoke flow around free-port backend startup, browser draft persistence checks, and refreshed demo screenshots
- replaced the Playwright E2E launch path with a self-contained runner that builds the frontend when needed, starts a temporary backend on a free port, and cleans it up after the run
- aligned local verify scripts and CI Playwright installation syntax with the hardened E2E path
- re-ran full local verification, including `python scripts/verify_all.py --with-e2e`

## 2026-03-08

### UI modernization

- redesigned the frontend into a dashboard-style interface with metric cards, accordion sections, timeline history, live backend status, progress bar, tooltips, and loading spinners
- added a workspace status board that summarizes saved-project coverage, snapshot depth, export reach, revision depth, and current draft sync state
- made the frontend auth-aware so read-only API sessions disable save, analysis, report export, workspace import, and delete actions instead of failing at runtime
- upgraded typography to Inter + JetBrains Mono and added dark-mode support
- surfaced browser draft storage issues as dismissible UI toasts
- added a quota-specific autosave warning for `QuotaExceededError` while keeping generic storage failure details for other browser-local errors

### Backend and contracts

- added explicit `bonferroni_note` to calculation responses for multivariant designs
- regenerated frontend API contracts from FastAPI OpenAPI
- kept deterministic calculations, warnings, saved-project history, and comparison flows aligned with the new UI
- added backend performance regression coverage with a `<100ms` p95 guard for deterministic calculations
- added `GET /api/v1/diagnostics` with storage/frontend/LLM runtime summary
- added `X-Request-ID` and `X-Process-Time-Ms` headers for lightweight request tracing
- expanded saved-project comparison contracts with executive summaries, warning severity, overlap sections, and comparison highlights
- added `GET /readyz` for runtime readiness checks with `503` on degraded dependencies
- added workspace export/import APIs and UI actions for project/history backup and restore
- added saved-project revision history across create, update, and workspace import flows
- added `GET /api/v1/projects/{project_id}/revisions` plus frontend restore of older payload revisions
- added SQLite schema version reporting plus configurable journal mode, synchronous mode, and busy-timeout diagnostics
- added structured backend logging with configurable plain/json output
- added config validation for invalid ports and broken LLM retry/backoff settings
- expanded CI to also verify the repo on Windows and to check generated API docs
- added workspace backup roundtrip verification to the local/CI verify path
- added optional API token auth for `/api/v1/*`, `/readyz`, and local API docs
- added frontend bearer-token support through `VITE_API_TOKEN` at that stage; this path was later superseded by browser-session tokens
- added optional read-only API token support for safe runtime requests while keeping mutations behind the write token
- hardened Docker packaging with build-time frontend token injection, runtime defaults, container healthchecks, and secure compose verification; the build-time token path was later removed
- added workspace backup integrity manifests with entity counts and SHA-256 checksum validation on import
- added `POST /api/v1/workspace/validate` so workspace bundles can be preflight-checked before SQLite writes begin
- added structured API error payloads with `error_code`, `status_code`, `request_id`, and `X-Error-Code`
- added in-memory runtime request/error counters to diagnostics for lightweight observability
- extended diagnostics and readiness with SQLite write-probe, db-size, parent-path, and free-disk reporting

### Documentation and packaging

- added architecture, API, and rules documentation
- aligned the Python verify entrypoint with the Windows batch verify flow, including generated API docs and optional Playwright E2E
- added benchmark script and Docker packaging
- consolidated docs and demo assets for README-driven walkthroughs
- added `docs/RUNBOOK.md` and `docs/RELEASE_CHECKLIST.md` for local operations and release hygiene
- added documented backup roundtrip drill for SQLite workspace restore verification
- added GitHub Actions verification and refreshed smoke/demo automation around the sample import payload
- added a runnable Playwright E2E command, backend launcher, CI browser step, and a few extra statistical boundary regressions

## Earlier milestones

- local SQLite project CRUD, export, history, and comparison flows
- combined `POST /api/v1/analyze`
- local smoke test coverage against the backend-served frontend
- OpenAPI-generated frontend contracts and one-command verification
