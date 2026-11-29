# Capability: Production fail-closed authentication

<!-- Durable spec: it outlives the run. One capability per file; MyFlow injects the requirements a task
     references into the WorkOrder and the review pack. Format is OpenSpec-compatible. -->

Scope: `app/backend/app/config.py` (`AB_API_KEYS_ONLY` and the configuration validation),
`app/backend/app/main.py::_verify_production_auth`, `app/backend/app/http_runtime.py::auth_enabled`
and `app/backend/app/routes/system.py::_readiness_auth_mode`, for `AB_ENV` values that declare
production (`production`, `prod`). It closes the I-02 gap: a production deployment whose only auth
material is database API keys reopened anonymous writes when every key row was deleted outside the
API, because `auth_enabled()` and `/readyz` derived their answer from the key table. Outside
production nothing changes, and `AB_ALLOW_INSECURE_PRODUCTION=true` keeps the behavior it had.
Error messages name environment variables and never echo a configured value.

## Requirement: Production configuration requires auth material
With `AB_ENV` declaring production, `get_settings()` SHALL raise `ValueError` unless at least one of
`AB_API_TOKEN`, `AB_ADMIN_TOKEN`, `AB_API_KEYS_ONLY=true` or `AB_ALLOW_INSECURE_PRODUCTION=true` is
set. `AB_READONLY_API_TOKEN` or `AB_PUBLIC_DEMO` alone SHALL NOT satisfy the requirement: nothing
would be open, but nothing could be written either. The error SHALL name the accepted variables and
SHALL NOT echo any configured value. It SHALL run after the shared-token length rule, so a too-short
token reports the length error and not this one.

### Scenario: tokenless production fails at configuration
- **GIVEN** `AB_ENV=production`, a PostgreSQL `AB_DATABASE_URL`, and none of the four accepted
  variables set
- **WHEN** `get_settings()` is called — directly, and as
  `AB_ENV=production AB_DATABASE_URL=postgresql://… python -c "from app.backend.app.config import get_settings; get_settings()"`
- **THEN** both calls raise `ValueError` with a message that names `AB_API_TOKEN`, `AB_ADMIN_TOKEN`,
  `AB_API_KEYS_ONLY` and `AB_ALLOW_INSECURE_PRODUCTION` and echoes no configured value

→ test: app/backend/tests/test_config.py::test_production_requires_token_without_auth_material
→ test: app/backend/tests/test_config.py::test_production_requires_token_get_settings_command_raises

### Scenario: each accepted declaration loads
- **GIVEN** production with a PostgreSQL URL and exactly one of the four accepted variables set
- **WHEN** `get_settings()` is called
- **THEN** it returns settings with `is_production` true

→ test: app/backend/tests/test_config.py::test_production_requires_token_accepts_each_declared_bootstrap

### Scenario: a readonly token or the public demo alone is not auth material
- **GIVEN** production with a PostgreSQL URL and only `AB_READONLY_API_TOKEN` (24 characters or
  more) or only `AB_PUBLIC_DEMO=true` set
- **WHEN** `get_settings()` is called
- **THEN** it raises `ValueError` naming the accepted variables

→ test: app/backend/tests/test_config.py::test_production_requires_token_rejects_readonly_token_or_public_demo_alone

## Requirement: Keys-only production requires a write-scoped key at startup
With `AB_API_KEYS_ONLY=true` and no `AB_ADMIN_TOKEN`, startup SHALL require at least one active
write-scoped API key in the database, exactly as `main._verify_production_auth` demands today: a
deployment that has none SHALL fail to boot with `RuntimeError`, and one that has one SHALL boot.
`AB_ADMIN_TOKEN` SHALL remain accepted next to `AB_API_KEYS_ONLY=true`, so an operator can recover a
keys-only deployment whose key table is empty.

### Scenario: keys-only without a write key refuses to boot
- **GIVEN** production settings with `AB_API_KEYS_ONLY=true`, no shared token and a database with no
  active write-scoped key
- **WHEN** `_verify_production_auth` runs
- **THEN** it raises `RuntimeError`

→ test: app/backend/tests/test_main.py::test_production_requires_token_keys_only_startup_requires_a_write_key

### Scenario: keys-only boots on an active write key
- **GIVEN** the same settings and a database with one active write-scoped key
- **WHEN** `_verify_production_auth` runs
- **THEN** it does not raise

→ test: app/backend/tests/test_main.py::test_production_requires_token_keys_only_starts_on_an_active_write_key

### Scenario: the admin token recovers an empty keys-only deployment
- **GIVEN** production settings with `AB_API_KEYS_ONLY=true` and `AB_ADMIN_TOKEN` set, and a
  database with no keys
- **WHEN** `_verify_production_auth` runs
- **THEN** it does not raise

→ test: app/backend/tests/test_main.py::test_production_requires_token_keys_only_admin_token_recovers_without_a_write_key

### Scenario: a keys-only deployment serves through its write key
- **GIVEN** a production app booted with `AB_API_KEYS_ONLY=true`, no shared token and one seeded
  write-scoped API key
- **WHEN** it serves an anonymous mutation and a mutation presenting that key
- **THEN** the anonymous mutation answers 401 and the keyed mutation succeeds

→ test: app/backend/tests/test_production_auth.py::test_production_starts_on_an_existing_write_api_key_with_no_shared_tokens

## Requirement: Keys-only excludes the shared write token
`AB_API_KEYS_ONLY=true` together with `AB_API_TOKEN` SHALL raise `ValueError` from `get_settings()`,
in production and outside it: the declaration says authentication comes from database API keys, and
a shared static write token contradicts it. `AB_ADMIN_TOKEN` SHALL stay allowed beside
`AB_API_KEYS_ONLY=true`, for operator recovery.

### Scenario: the shared write token is refused next to keys-only
- **GIVEN** `AB_API_KEYS_ONLY=true` and `AB_API_TOKEN` set, under `AB_ENV=production` and under a
  non-production `AB_ENV`
- **WHEN** `get_settings()` is called
- **THEN** it raises `ValueError` naming both variables

→ test: app/backend/tests/test_config.py::test_production_requires_token_keys_only_rejects_the_shared_write_token

### Scenario: the admin token stays allowed next to keys-only
- **GIVEN** production with `AB_API_KEYS_ONLY=true` and a 24-character `AB_ADMIN_TOKEN`
- **WHEN** `get_settings()` is called
- **THEN** it returns settings with `api_keys_only` true and the admin token configured

→ test: app/backend/tests/test_config.py::test_production_requires_token_keys_only_allows_the_admin_token

## Requirement: Production auth stays closed whatever the key table holds
In production without `AB_ALLOW_INSECURE_PRODUCTION=true`, `http_runtime.auth_enabled()` SHALL
return true whatever the `api_keys` table holds, so anonymous and revoked-credential mutations
answer 401 even when every key row has been deleted outside the API. `/readyz` SHALL NOT report
`open` in that mode; with no usable credential it SHALL report the distinct value `closed`.
`auth_mode` stays a `str` / JSON `string`, so `closed` is a documented new value of an existing
field, not a type change.

### Scenario: deleted key rows do not reopen anonymous writes
- **GIVEN** a production app booted with `AB_API_KEYS_ONLY=true` on one write-scoped API key
- **WHEN** every `api_keys` row is deleted directly in the database, outside the API
- **THEN** the mutation that key used to authorize still answers 401 with it, anonymous mutations
  answer 401, and anonymous `/readyz` answers 401

→ test: app/backend/tests/test_production_auth.py::test_production_requires_token_stays_closed_when_key_rows_vanish_outside_the_api

### Scenario: readiness reports closed with no usable credential
- **GIVEN** production with `AB_API_KEYS_ONLY=true`, no shared token, no admin token and no key rows
- **WHEN** `/readyz` reports its auth mode
- **THEN** the mode is `closed`

→ test: app/backend/tests/test_api_routes.py::test_readyz_auth_mode_reports_closed_in_production_with_no_usable_credential

## Requirement: The insecure opt-out keeps today's behavior
With `AB_ALLOW_INSECURE_PRODUCTION=true`, production SHALL behave as before this capability: it
boots without auth material, logs the `event=insecure_production` `WARNING`, leaves mutating
endpoints open to anonymous callers, and `/readyz` reports `open` when nothing gates a mutation.

### Scenario: the opt-out boots open and warns
- **GIVEN** production with `AB_ALLOW_INSECURE_PRODUCTION=true` and no auth material
- **WHEN** the app starts and serves an anonymous mutation
- **THEN** it logs the `INSECURE PRODUCTION` warning with `event=insecure_production` and the
  anonymous mutation succeeds

→ test: app/backend/tests/test_production_auth.py::test_production_escape_hatch_starts_warns_and_leaves_mutations_open

### Scenario: readiness still reports open under the opt-out
- **GIVEN** production with `AB_ALLOW_INSECURE_PRODUCTION=true`, no auth material and no key rows
- **WHEN** `/readyz` reports its auth mode
- **THEN** the mode is `open`

→ test: app/backend/tests/test_api_routes.py::test_readyz_auth_mode_insecure_production_opt_out_still_reports_open

## Requirement: Non-production is unchanged
Outside production, behavior SHALL be as before this capability: `get_settings()` loads without auth
material, `/readyz` reports `open` when nothing gates a mutation, and startup logs the
`event=auth_open` warning once for that state.

### Scenario: a tokenless local instance still reports open
- **GIVEN** a non-production environment with no auth material and no key rows
- **WHEN** `/readyz` reports its auth mode
- **THEN** the mode is `open`

→ test: app/backend/tests/test_api_routes.py::test_readyz_auth_mode_local_stays_open_without_auth_material
→ test: app/backend/tests/test_api_routes.py::test_readyz_reports_auth_mode_open_when_nothing_gates_a_mutation

### Scenario: the auth_open warning still fires locally
- **GIVEN** a non-production environment with no auth material
- **WHEN** the app starts
- **THEN** startup logs exactly one `auth is open` warning with `event=auth_open`

→ test: app/backend/tests/test_api_routes.py::test_startup_warns_once_when_the_auth_surface_is_open
