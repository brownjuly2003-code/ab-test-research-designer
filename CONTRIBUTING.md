# Contributing

## Dev setup

- Python **3.14** (CI/runtime; code keeps a 3.13 compatibility floor for local dev), Node **24 LTS** (CI).
- Backend: `python -m pip install -r app/backend/requirements-dev.txt`
- Frontend: `npm --prefix app/frontend ci`
- Docs site (optional): `npm --prefix docs-site ci`

## Verify before you push

The single gate is the same one CI runs:

```bash
python scripts/verify_all.py            # lint, types, both test suites, build, bundle budget, smoke
python scripts/verify_all.py --skip-smoke --skip-build   # faster inner loop
```

Targeted runs while iterating:

- Backend: `python -m pytest app/backend/tests -q` (with `ruff check app/backend/app scripts` and `mypy`)
- Frontend: `npm --prefix app/frontend run test:unit`; typecheck from `app/frontend/` with `npm exec tsc -- --noEmit -p .`

### PostgreSQL integration tests

The live repository tests use a PostgreSQL 16 container by default. To run them
with a local installation on Windows, set `AB_TEST_POSTGRES_BIN` to the absolute
directory containing `initdb` and `pg_ctl` in your PowerShell session.

```powershell
$env:AB_TEST_POSTGRES_BIN = 'C:\Program Files\PostgreSQL\16\bin'
python -m pytest -q app/backend/tests/test_postgres_backend.py app/backend/tests/test_postgres_migrations.py app/backend/tests/test_json_param.py app/backend/tests/test_evidence_data_sources.py
```

The fixture creates disposable clusters on loopback and removes them after the
tests. Migration tests change the schema, so the fixture never uses an existing
database or takes its connection string from `AB_DATABASE_URL`.

The DuckDB and PostgreSQL comparison also uses a disposable cluster when
`AB_TEST_POSTGRES_BIN` is set. Otherwise it uses `AB_TEST_EVIDENCE_POSTGRES_DSN`
if provided. That database must allow creating and dropping the test table.

### Bundle budget policy

`scripts/check_bundle_budget.py` caps the frontend JS payload (raw bytes of
`dist/assets/*.js`). Entry and total ceilings are constants in that script.
The report includes raw and gzip sizes for each chunk and the full build.

After `npm --prefix app/frontend run build`, run `python scripts/check_bundle_budget.py`.
The **initial JS** line counts each local module script and module preload in
`dist/index.html` once. Use it to spot changes to the guest landing page.
Scripts loaded on demand, such as the results and project panels, still count
toward the full build. If the initial size is unavailable, check the generated
HTML and its asset paths. This measurement is informational.

Once headroom drops below **5%** of the total limit, revisit chunking/dependencies first.
**Raising either hard budget requires an ADR** under `docs/adr/` (see
`0002-frontend-bundle-budget.md`) plus an explicit PR note — never as a side effect of
landing a feature.

### Frontend lint

`npm --prefix app/frontend run lint` runs ESLint flat config (TypeScript parser, React
hooks rules-of-hooks, JSX a11y). The parser/plugins install under
`app/frontend/eslint-toolchain/` (TypeScript 5.9 side-by-side) because `typescript-eslint`
hard-throws on the app’s TypeScript 7 until ≥7.1 support. After clone:

```bash
npm --prefix app/frontend/eslint-toolchain ci
npm --prefix app/frontend run lint
```

## Updating backend dependencies

`app/backend/requirements.txt` and `requirements-dev.txt` are **compiled locks with sha256
hashes** — do not edit them by hand. Direct dependencies live in `requirements.in` /
`requirements-dev.in`; after changing those, recompile:

```bash
cd app/backend
uv pip compile requirements.in --universal --generate-hashes -o requirements.txt
uv pip compile requirements-dev.in --universal --generate-hashes -o requirements-dev.txt
```

## Generated files — never hand-edit

Some tracked files are build outputs with drift gates in CI:

- `app/frontend/src/lib/generated/api-contract.ts` — `python scripts/generate_frontend_api_types.py`
- `docs/API.md` — `python scripts/generate_api_docs.py`
- `docs-site/src/content/docs/guides/*` and friends — `npm --prefix docs-site run prebuild`
  (sync-docs + gen-routes + gen-experiments + gen-config); rerun after touching `README.md`,
  `CHANGELOG.md` or anything under `docs/`
- `app/frontend/public/help*.html` — `python scripts/build_help_pages.py`

## Pull requests

- Conventional commit style: `feat(scope): …`, `fix(scope): …`, `docs: …`, `chore: …`.
- Add a `CHANGELOG.md` entry under `Unreleased` for user-visible changes.
- New behavior needs a test that fails without the change.
- Do not commit local notes or secrets; `scripts/check_repo_hygiene.py` runs in CI and will fail
  the build if internal files become tracked.

## Security issues

See [SECURITY.md](SECURITY.md) — please use private vulnerability reporting, not public issues.
