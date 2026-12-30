# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| latest release (`v*` tags) | yes |
| `main` | yes |
| older releases | no — upgrade to the latest release |

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Use GitHub private vulnerability reporting: **Security → Report a vulnerability** on this
repository. You should receive an initial response within 7 days. Please include reproduction
steps, the affected endpoint or module, and the impact you see.

## Threat model notes

This is a **local-first** tool; the documented threat model and its accepted trade-offs live in
[`docs/RUNBOOK.md`](docs/RUNBOOK.md) and [`docs/PRODUCTION.md`](docs/PRODUCTION.md). Highlights:

- The public demo Space runs read-only anonymous sessions (`AB_PUBLIC_DEMO=true`, `AB_ENV=demo`);
  mutations require an operator token.
- Webhook deliveries enforce an SSRF guard (non-public target addresses are refused) everywhere
  except the explicit `AB_ENV=local` development posture.
- Slack bot/user tokens are stored unencrypted in the local database by design under the
  local-first model; hosted setups get explicit hardening guidance in the RUNBOOK.
- The operator session token is kept in `sessionStorage` (tab-scoped, cleared on tab close)
  rather than a cookie — an accepted trade-off: CSP (`script-src 'self'`) mitigates XSS
  exfiltration, and the token never persists to disk. CodeQL flags this pattern; the alert is
  dismissed with this rationale.
- `AB_ENV=production` fails fast: configuration requires a PostgreSQL `AB_DATABASE_URL` and
  auth material (`AB_API_TOKEN`, `AB_ADMIN_TOKEN`, `AB_API_KEYS_ONLY=true`, or the
  `AB_ALLOW_INSECURE_PRODUCTION=true` opt-out, which logs `event=insecure_production`), and
  startup refuses to boot without a write-capable credential — an active write-scoped API key
  when `AB_API_KEYS_ONLY=true` is declared without `AB_ADMIN_TOKEN` (which excludes
  `AB_API_TOKEN` and remains allowed for recovery). Auth stays enabled whatever the key table
  holds, so deleting key rows outside the API cannot reopen anonymous writes; `/readyz` then
  reports `auth_mode=closed` instead of `open` (I-02, `docs/specs/production-auth.md`).
- Issued API keys are **read** or **write** only. Managing keys or webhooks requires
  the static `AB_ADMIN_TOKEN`. Both preview and deletion at `/api/v1/admin/retention/purge`
  require the same token, except on an open `AB_ENV=local` installation without authentication.
  A database key never grants operator access. Startup converts legacy `scope=admin` keys to `write`.

## Dependency and code scanning

The Tests workflow runs `pip-audit` on Python dependencies and checks the npm lockfiles
for the frontend, its isolated ESLint toolchain and the documentation site. Each npm
check runs even if an earlier audit fails. High and critical npm findings block the
workflow unless covered by a current exception. Lower severities appear in the audit log.

CodeQL analyzes Python and TypeScript. Trivy scans the Docker image before publication.
