---
title: "Project overview"
editUrl: "https://github.com/brownjuly2003-code/ab-test-research-designer/edit/main/README.md"
---

<!-- docs-site:index:start -->
# Trialmark / AB Test Research Designer

This repository contains two tracks.

**Legacy (stable):** A/B research designer. Published release
[`v1.3.1`](https://github.com/brownjuly2003-code/ab-test-research-designer/releases/tag/v1.3.1)
(tag `v1.3.1`, commit `bb314ae15c86eaf2ade77d3a111a66030b77573e`) in the public
repository [ab-test-research-designer](https://github.com/brownjuly2003-code/ab-test-research-designer).
Seven UI locales. CI is green on the release tag.

**Trialmark source preview.** [Review a modelled experiment](#review-a-modelled-experiment)
in Workbench. Start with synthetic conversion counts, inspect the guardrails,
record a human decision and download a ZIP that another reader can verify
offline. The CLI and bundle format are experimental. External validation
is still pending.

Start with the [documentation map](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/README.md). Target architecture:
[docs/architecture/TRIALMARK_ARCHITECTURE.md](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/architecture/TRIALMARK_ARCHITECTURE.md).
ADRs: [modular monolith](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/adr/0003-evidenceos-modular-monolith.md),
[ABX container](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/adr/0004-abx-container-and-integrity.md),
[Trialmark rename](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/adr/0005-trialmark-rename.md),
[format identifiers](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/adr/0006-abx-format-identifiers.md).

## Legacy baseline

[![Release](https://img.shields.io/github/v/release/brownjuly2003-code/ab-test-research-designer?display_name=tag)](https://github.com/brownjuly2003-code/ab-test-research-designer/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/LICENSE)
[![Python](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)
[![Node](https://img.shields.io/badge/node-24%20LTS-green.svg)](https://nodejs.org/)
[![Tests](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/brownjuly2003-code/ab-test-research-designer/generated/badges/badges/tests.json)](https://github.com/brownjuly2003-code/ab-test-research-designer/actions/workflows/test.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/brownjuly2003-code/ab-test-research-designer/generated/badges/badges/coverage.json)](https://github.com/brownjuly2003-code/ab-test-research-designer/actions/workflows/test.yml)
[![Lighthouse](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/brownjuly2003-code/ab-test-research-designer/generated/badges/badges/lighthouse.json)](https://github.com/brownjuly2003-code/ab-test-research-designer/actions/workflows/test.yml)
[![Docs](https://img.shields.io/badge/docs-astro--starlight-blue)](https://brownjuly2003-code.github.io/ab-test-research-designer/)

Local-first experiment planning tool for A/B and multi-variant tests. Plan sample size and duration from the wizard, review deterministic statistical guidance (SRM, Bayesian, group-sequential, CUPED) plus design-time guardrail-metric recommendations, compare saved experiments side by side, and export reports in the legacy UI in seven languages (English, Russian, German, Spanish, French, Simplified Chinese, Arabic with RTL) — all against a local SQLite workspace with no cloud required.

Built with **FastAPI + React 19 + TypeScript + Vite + SQLite**. The published legacy release is verified end-to-end via `scripts/verify_all.cmd --with-e2e` — backend and frontend unit suites, Playwright E2E, Lighthouse CI, and axe accessibility checks. The Tests / Coverage / Lighthouse badges above report that public `ab-test-research-designer` release, not the Trialmark preview. Backend line coverage is gated at 88%+ in that CI.

It combines:

- deterministic sample size and duration calculation
- heuristic warnings and feasibility checks
- deterministic experiment design output
- optional local LLM recommendations
- SQLite-backed project storage with history and export metadata
- lightweight runtime diagnostics plus request-id / process-time headers
- baseline security headers, API rate limiting, auth-failure throttling, and request-body size guards
- SQLite schema versioning plus configurable WAL/busy-timeout runtime settings
- optional API token protection for runtime and project APIs
- workspace backup and restore for saved projects plus history, integrity counts, checksums, and optional HMAC signatures
- preflight workspace validation before import, plus runtime SQLite write-probe diagnostics
<!-- docs-site:index:end -->

## Project status

The experimental Trialmark source is available on
[`release/trialmark-preview-2026-12-30.1`](https://github.com/brownjuly2003-code/ab-test-research-designer/tree/release/trialmark-preview-2026-12-30.1).
The release tag and container image are pending a patched version of Pillow
for [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
and a passing dependency audit.
The stable A/B research designer remains at [v1.3.1](https://github.com/brownjuly2003-code/ab-test-research-designer/releases/tag/v1.3.1).
Trialmark's CLI and bundle interfaces may change. The examples use synthetic
data and a published ASOS benchmark. External practitioner adoption has yet
to be validated. See the [ASOS walkthrough](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/article/trialmark-asos-tamper-demo.md)
and [changelog](/ab-test-research-designer/guides/changelog/).

## Review a modelled experiment

Start the [local app](#local-setup) from this checkout and open `/runs`.
The two modelled examples assume unique assigned users, a 14-day horizon
and a 50/50 split. Count each user once per metric. Use synthetic counts only.
The Workbench cannot detect repeat users, overlap, missing events or a
retrospectively chosen plan from a single row.

1. Choose **Conversion** and declare **Unique assigned users**. Enter
   `2000,240,2000,340` as control users, control conversions, treatment
   users and treatment conversions. **Run analysis** shows 12% versus 17%,
   a difference of +5 percentage points. A sample ratio mismatch stops
   analysis and points to assignment and export checks.
2. For a review with competing risks choose **Conversion with guardrails**.
   The example appends control and treatment refund counts, then control
   and treatment support-contact counts. Review both absolute treatment
   rates against their limits before choosing a verdict and entering a
   rationale. Each decision gets its own run and preserves the analysis.
3. **Download review .zip** includes `review.md`, `analysis.tmk` and
   `decision.tmk`. Send the original ZIP to a colleague. On `/runs`, they
   can select it under **Check an archive** to see the effect, guardrails,
   recorded decision and rationale. Workbench sends the file to its backend
   for inspection without adding a run. If authentication is enabled,
   uploading a file requires write access. The recipient needs neither
   the original CSV nor access to the sender's database.
4. For read-only access or to keep the file on the recipient's machine,
   install this version of Trialmark and its dependencies. Run the offline
   verifier with the downloaded filename. The review ZIP and its
   uncompressed contents must each fit within 1 MiB.

```text
trialmark-verify --review experiment-review.zip
```

Exit code 0 means both bundles passed design and replay checks, the
decision cites the analysis and the report matches the pair. Exit code 1
identifies a missing or inconsistent component. The example decision is
unsigned. Verification cannot authenticate the declared reviewer. Compare
both bundle IDs with a record obtained separately from the sender.

For a previously extracted review, run
`python -m app.backend.app.evidence.review_handoff .` from the folder
containing all three files. **Check an archive** also accepts an individual
`.tmk` file and shows each check separately. An intact archive can still
fail statistical replay.

Workbench checks the filename extension and size before uploading. It skips
empty files, files without a `.tmk` or `.zip` extension and review ZIPs over
1 MiB. The server sets the upload limit for `.tmk` bundles.

If the connection drops during verification, **Retry verification** sends
the same file again. Select the file again if you replaced it on disk.
If **Save not confirmed** appears when recording a decision, keep the
original tab open. With the same account, verdict and rationale, press
**Record human decision** again. If the first request succeeded, Workbench
opens that decision with its original timestamp and bundle ID. Otherwise it
records the decision once. Workbench never resubmits it automatically.

Check **saved runs** in a new tab before changing the decision, reloading
the page or leaving the analysis. Those actions can start a new submission.
The retry key stays in memory only. Formal overrides still require checking
the saved record before retrying.

## Trialmark persisted evidence CLI

The experimental `trialmark` CLI runs a supported frozen YAML protocol against
an aggregate source, persists the completed evidence run, and publishes an
offline-verifiable `.tmk` bundle. It also records append-only human decisions,
lists persisted runs, and writes anonymous external-pilot records.

Two source profiles are supported, selected by the single `extensions` key the
protocol declares:

| `extensions` key | Source | Used by |
| --- | --- | --- |
| `trialmark.asos` | aggregate ASOS Parquet | the public benchmark and the demo |
| `trialmark.aggregate-binary` | one-row aggregate CSV | modelled examples and the historical pilot format |

A protocol must declare exactly one of them.

Run commands from the repository root after installing the backend dependencies
described in [Local setup](#local-setup). The repository does not need an
editable install:

```text
python -m app.backend.app.evidence.cli --help
```

To install the shorter console command without changing dependencies:

```text
python -m pip install -e . --no-deps
trialmark --help
```

### Storage configuration

Persisted commands use the application database selected by
`AB_DATABASE_URL`, or by `AB_DB_PATH` when no database URL is set. Artifact
payloads go to `AB_ARTIFACT_ROOT`, which defaults to `.trialmark/artifacts`
relative to the current directory and is resolved to an absolute path once at
startup.

Set both for the whole workflow and no command needs a flag:

```powershell
$env:AB_DB_PATH = "D:\trialmark-data\trialmark.sqlite3"
$env:AB_ARTIFACT_ROOT = "D:\trialmark-data\artifacts"
```

The relative default is fine inside one checkout and wrong as soon as two
processes have different working directories: an API server started from
elsewhere resolves `.trialmark/artifacts` against its own directory and
answers `404` for a run the CLI had just written. `AB_ARTIFACT_ROOT` is the
fix, and `GET /readyz` reports the resolved path and whether it is writable.

`--artifact-root` still overrides it on `run`, `decide`, `runs list` and
`pack --run`, for an operator working across two trees.

### Run, verify, and decide

Create and publish an analysis bundle:

```text
python -m app.backend.app.evidence.cli run --protocol protocol.yaml --source experiment.parquet --actor analyst-01 --out analysis.tmk
```

The JSON result includes `valid`, `run_id`, `bundle_id`, and the verifier
`verdicts`. Save `run_id`; decisions cite the persisted analysis run, not the
archive filename.

Verify the archive without network or source access:

```text
python -m app.backend.app.evidence.cli verify analysis.tmk --offline --policy strict
```

ABX 0.1 keeps design conformance and statistical replay in
`additional_checks`. Base verification can exit 0 even when replay fails.
To require both checks for a supported analysis, run

```text
python -m app.backend.app.evidence.cli verify analysis.tmk --offline --policy strict --require-design-conformance --require-statistical-replay
```

Each required check must pass. A preflight-only report has no estimate to
replay. Inspect its findings separately. Successful replay confirms a
calculation from the supplied aggregates. Source quality and the human
rollout decision remain separate questions.

An installed wheel also exposes the verification-only entry point
`trialmark-verify analysis.tmk`. The repository-local
[ABX 0.1 specification](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/specs/trialmark-abx-0.1.md) and its
[archive conformance corpus](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/conformance/abx/0.1/corpus.json) define the exact
format, result, error-code, and exit-code contracts.

Export the verified content bindings as a deterministic interoperability
profile, or import bounded lineage from a dbt manifest v12 artifact:

```text
trialmark export openlineage analysis.tmk --out openlineage.json
trialmark export ro-crate analysis.tmk --out ro-crate-metadata.json
trialmark import dbt manifest.json --select seed.analytics.orders --metric metric.analytics.conversion_rate
```

These are repository mapping profiles, not third-party certification. Their
exact preservation boundary is documented in the
[interoperability profile specification](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/specs/interop-profiles.md).

Record a human decision as a new immutable child run and publish its bundle:

```text
python -m app.backend.app.evidence.cli decide --run RUN_ID_FROM_THE_ANALYSIS_RESULT --verdict ship --rationale "The verified evidence meets the frozen decision policy." --actor reviewer-01 --out approved.tmk

python -m app.backend.app.evidence.cli verify approved.tmk --offline --policy strict
```

`--verdict` accepts `ship`, `hold`, or `stop`. If `--actor` is omitted, the
CLI uses `$USER`, then `local-operator`. A decision never overwrites its parent;
another decision creates another child run.

`--role` names the approval role to decide under. It must be one the run's
frozen `decision.approval_policy.roles` lists, or the command exits 1 with
`role_not_permitted`. The recorded decision says where the role came from, in
`decided_by.role_source`:

| Value | Meaning |
| --- | --- |
| `credential` | The authenticated API key carries the role. The only source the service verifies. |
| `asserted` | The caller named it (`--role`). Nothing here checks the claim. |
| `policy_default` | No role was declared; the policy's first approval role applied. |

Issue a key that carries a role with `POST /api/v1/keys` and a `role` field.
A protocol whose `approval_policy.minimum_approvals` is above 1 cannot be
decided at all: recording writes one approval, so the command exits 1 with
`approval_quorum_unmet` rather than publish a decision that claims a quorum it
does not have.

The final decision member is `decision/statement.dsse.json`: a DSSE envelope
whose payload is an in-toto Statement v1. Its subject SHA-256 is the parent
analysis bundle identity, and its Trialmark decision predicate retains the
reviewed decision record. `decide` deliberately emits an empty signature list;
it does not load or own private keys. The current CLI has no signing command.

`verify --policy strict` checks the archive structure, member integrity,
schemas, references, lineage, and privacy. It reports an unsigned decision as
`signature: not_present` and a signed decision as `signature: not_checked`;
neither status establishes signer identity, and either can remain structurally
valid. Require signer trust explicitly with an external policy:

```text
python -m app.backend.app.evidence.cli verify signed-approved.tmk --offline --policy strict --trust-policy trust-policy.json
```

The version 1 policy binds Ed25519 public keys to actor references and roles,
a workspace and policy ID, a signature threshold, validity windows, and
revocation state. Supplying `--trust-policy` makes a decision signature
mandatory: a match reports `signature: pass` plus the verified `trust` context;
a missing, invalid, out-of-scope, expired, or revoked signature reports
`signature: fail` and exits 1. Evaluation stays offline: current UTC rejects a
future-dated decision, while the signed `decided_at` is checked against each
key's validity window. The policy file itself is the operator-provided trust
root; Trialmark never substitutes a copy from the bundle.

Adding or replacing a DSSE signature changes the decision member bytes, its
manifest digest and size, and therefore the bundle ID. Any externally signed
variant must be repacked and treated as a distinct bundle identity.

### External pilot: aggregate binary metrics from a CSV

An external partner never sends user-level rows. The `trialmark.aggregate-binary`
profile accepts one primary metric, optional bounded guardrails (see
`docs/specs/guardrail-metrics.md`), and exactly one CSV row whose columns
must appear in this order:

```text
control_users,control_conversions,treatment_users,treatment_conversions
1000,100,1200,144
```

A protocol that declares guardrails appends, after these four columns, each
guardrail's control and treatment conversion columns (the names in its
`columns` mapping), in declaration order.

Guardrails are declared in a `guardrails` list of at most 8 entries in the
`trialmark.aggregate-binary` extension. Each is a binary rate over the
primary metric's denominator. Such a protocol declares exactly one primary
metric and an empty `metrics.secondary` list; `metrics.guardrails` lists the
same ids in the same order, each with its `definition_digest`. Each
guardrail is the `metric_id` of exactly one `decision.harm_rules` entry,
whose `threshold` lies in [0, 1]. `direction: decrease` means a lower rate
is better, so a rise is the harm and the rule operator is `gt` or `gte`.
`direction: increase` means a higher rate is better, so a fall is the harm
and the operator is `lt` or `lte`. A guardrail protocol uses an
`analysis.alpha` whose numeric value lies in 0.001 ≤ alpha ≤ 0.1. A
violation of any of those rules fails source validation before any store,
run, or bundle is created.

Each guardrail estimate records `extensions["trialmark.guardrail"]` with the
harm-rule code, operator, threshold, alpha, the treatment arm's conversions
and users, the one-sided (1 − alpha) Wilson score bound of the treatment
rate, and a status. The bound is the Wilson lower bound for `gt`/`gte` and
the upper bound for `lt`/`lte`. The status is `breached` when that bound
satisfies the rule, `warning` when only the observed rate does, and `ok`
otherwise. The verdict is part of the estimate document and is therefore
covered by its content digest.

[`examples/synthetic-guardrails/`](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/examples/synthetic-guardrails/) is a
SIMULATED / MODELLED guardrail protocol and CSV with two guardrails.
Exporting, reviewing and verifying it is documented in
[`docs/simulations/preparation-and-review.md`](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/simulations/preparation-and-review.md).

The protocol binds that source with an `extensions` block. The
`definition_digest` of the primary metric is the SHA-256 of the canonical JSON
of `metric.definition`, so the metric a partner reports and the metric the
protocol froze cannot drift apart:

```yaml
extensions:
  trialmark.aggregate-binary:
    schema_version: "1"
    source_ref: pilot_source_alpha
    evidence_type: external_pilot
    partner_approved: true
    metric:
      name: Checkout conversion rate
      direction: increase
      unit: proportion
      owner_ref: pilot_growth_team
      definition:
        aggregation: binary_rate
        numerator: converted_subjects
        denominator: assigned_subjects
    observed_telemetry:
      outcome_before_exposure_count: 0
      duplicate_event_count: 0
      unlinked_subject_count: 0
      events_beyond_max_lateness_count: 0
      schema_versions:
        - event_type: aggregate_assignment
          version: pilot-v1
          schema_digest: sha256:4937ce9031149ec2f5cd04a27e51ca296415ff4856ea4e4bf700091dc66ce31b
        - event_type: aggregate_metric_checkpoint
          version: pilot-v1
          schema_digest: sha256:272f65a1c66d17f18ba326a2da6bfe29833422589121cac3c0e14478b7b4c2d3
```

Check the file before spending a session on it. `source validate` runs the
same source checks a `run` would, and nothing else: no database, no run, no
bundle, no writes anywhere.

```text
python -m app.backend.app.evidence.cli source validate --protocol examples/pilot/protocol.yaml --source examples/pilot/aggregate.csv
```

It answers `valid: true` with the metric id, the `definition_digest`, the
columns it found and the four counts it read, or `valid: false` with the
reason stated concretely enough to act on — the expected columns beside the
ones the file actually has, `found 3` rows where one was required, or both
digests when the protocol's metric and the source's definition have drifted
apart. Exit status is 0 for a valid source and 1 otherwise.

A complete, runnable pair lives in [`examples/pilot/`](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/examples/pilot/). It uses
the same `run` / `verify` / `decide` commands as any other protocol:

```text
python -m app.backend.app.evidence.cli run --protocol examples/pilot/protocol.yaml --source examples/pilot/aggregate.csv --actor pilot-operator --out pilot.tmk

python -m app.backend.app.evidence.cli verify pilot.tmk --offline --policy strict
```

The published bundle is aggregate-only: it carries no source path, no partner
identity, and no rows. `observed_telemetry` is recorded as
`telemetry_profile_source: upstream_asserted` — the partner asserts those
counts, Trialmark does not observe them.

### Recording an external pilot session

`pilot-session` writes the anonymous record of one observed session. It reads
the published bundle for its census and accepts no source path and no identity:

```text
python -m app.backend.app.evidence.cli pilot-session create --participant-ref anon_0123456789abcdef --source-ready-at 2026-09-07T10:00:00Z --bundle-ready-at 2026-09-07T10:12:00Z --outcome completed --bundle pilot.tmk --out docs/pilots/2026-09-07-anon_0123456789abcdef.md

python -m app.backend.app.evidence.cli pilot-session validate docs/pilots/2026-09-07-anon_0123456789abcdef.md
```

`--participant-ref` must match `anon_<16 hex>`, and the filename must be exactly
`<session-date>-<participant-ref>.md`, where the session date comes from
`--source-ready-at`. `--outcome incomplete` records a session that produced no
bundle and omits `--bundle`/`--bundle-ready-at`. A second observation of the
same participant is recorded with `--reuse-kind second_run|evidence_reopen` and
`--reuse-at`; both are required together. A record is never overwritten.

### Deciding Gate 3 from the records

`gate3` aggregates a directory of validated pilot records into the Gate 3
decision. It reads nothing else -- no clock, no network, no database -- so the
same cohort always produces the same report and the same `report_digest`:

```text
python -m app.backend.app.evidence.cli gate3 --records docs/pilots --out docs/gates/gate3_2026-09-08.md
```

Every `.md` file under `--records` must be a canonical pilot record. A file
that is not one is an error, not a skip, because quietly dropping an
unparseable record would take a partner out of the denominator and report the
gate as better than it is. Keep notes elsewhere.

Six criteria are reported with the arithmetic behind each verdict:

| Criterion | Threshold |
| --- | --- |
| Completed pilots | at least 3 partner cycles completed protocol → preflight → bundle |
| Repeated partner use | at least 2 partners started a second experiment or reopened evidence |
| Time to first reviewable bundle | partner-session median at or under 900 seconds |
| Preflight detection / harm | detection ≥ 90%, false blocking < 5% |
| Displayed-estimate lineage | 100% of displayed estimates carry complete lineage |
| Bundle privacy | no raw user-level pilot data enters a bundle |

Two counting rules decide what the numbers mean. **One partner is one cycle**:
two records from the same `participant_ref` count once toward completed cycles,
and the second contributes only if it records reuse. **A criterion nobody
measured is never reported as passed**: preflight detection is a property of
the engineering suite rather than of a partner session, so this report always
calls it `unmeasured` and says where it is measured instead. Thresholds stated
as an absolute count can be measured as zero and therefore *fail* on an empty
cohort; thresholds stated as a rate have no denominator to rate and stay
`unmeasured`.

The final verdict is `continue` when every criterion measurable from records
passes, `stop` when no partner completed a cycle at all, and `pivot` in
between. The exit status is 0 for all three: `stop` is a successful
measurement of a disappointing cohort, not a failed command. Read `verdict`,
not `$?`.

List persisted runs and their bundle identities and verifier verdicts:

```text
python -m app.backend.app.evidence.cli runs list
```

All bundle destinations must end in `.tmk`, and the CLI refuses to overwrite
an existing destination. Argument errors exit with status 2. Command or
verification failures emit JSON and exit with status 1; successful commands
exit with status 0.

## Demo

### Trialmark evidence demo in five minutes

For the motivation, exact ASOS scope, observed result, and a repeatable
tamper-demo, see
[Evidence должно пережить вендора](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/article/trialmark-asos-tamper-demo.md).

The short real-product walkthrough below opens the generated MP4. It follows a
persisted blocker through remediation, analysis, bundle review, and a separate
human decision without using a mockup.

[![Trialmark Workbench ASOS walkthrough](/ab-test-research-designer/demo/trialmark-workbench-demo.png)](/ab-test-research-designer/demo/trialmark-workbench-demo.mp4)

With the development dependencies, Playwright Chromium, and `ffmpeg` available,
regenerate both artifacts from the real local UI with:

```bash
python scripts/record_trialmark_demo.py
```

With the backend dependencies installed, run this from a clean checkout on
macOS or another POSIX shell:

```bash
bash examples/demo/run_demo.sh
```

The script uses the committed aggregate-only ASOS `d53f0e` fixture. It first
proves that a metric-role conflict, injected 90/10 assignment imbalance, and one
late event each produce a specific blocking preflight finding. It then runs the
corrected [frozen protocol](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/examples/demo/protocol.yaml), records an append-only
human decision, verifies the final `.tmk` bundle offline, appends one byte to a
copy, and proves strict verification rejects the changed archive. The JSON
output includes the temporary output directory, both bundle identities, all
three blocker codes, and the expected tamper-verification failure. The
benchmark question and its limitations are recorded in
[examples/demo/question.md](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/examples/demo/question.md).

### Legacy local product demo

The legacy UI demo is the **local seeded product** on a single UI/API port.

First-time setup (creates `.venv`, installs backend deps, builds the frontend):

```bash
python scripts/run_local.py --bootstrap
```

Subsequent runs:

```bash
python scripts/run_local.py
```

Seeded demo workspace (four sample projects with analysis runs and live-experiment data):

```bash
python scripts/run_local.py --seed-demo
```

Then open **http://127.0.0.1:8008**. The seed is idempotent and loads checkout conversion, pricing sensitivity, onboarding completion, and feed ad click-through ratio so the sidebar and history views are populated.

[![GHCR](https://img.shields.io/github/v/tag/brownjuly2003-code/ab-test-research-designer?label=ghcr.io&logo=docker)](https://github.com/brownjuly2003-code/ab-test-research-designer/pkgs/container/ab-test-research-designer)

Container and self-host packaging: [docs/DEPLOY.md](/ab-test-research-designer/guides/deploy/). Legacy stable: **[v1.3.1](https://github.com/brownjuly2003-code/ab-test-research-designer/releases/tag/v1.3.1)** ([release notes](/ab-test-research-designer/guides/release_notes_v1-3-1/); packaging: [fly.toml](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/fly.toml)). Publication and acceptance of that release are GitHub (source, Actions, Pages, Releases, GHCR) plus this local runtime — not a hosted third-party demo.

Sample import payload:

- [docs/demo/sample-project.json](/ab-test-research-designer/demo/sample-project.json)

Current workflow screenshots are generated by the smoke script into `docs/demo/`.
The smoke flow seeds saved demo projects, loads the onboarding example in the wizard,
runs analysis, captures comparison and webhook views, and exports a report:

![Wizard overview](/ab-test-research-designer/demo/wizard-overview.png)
![Review step](/ab-test-research-designer/demo/review-step.png)
![Results dashboard](/ab-test-research-designer/demo/results-dashboard.png)
![Multi-project comparison](/ab-test-research-designer/demo/comparison-dashboard.png)
![Webhook manager](/ab-test-research-designer/demo/webhook-manager.png)

The screenshots follow the legacy product path: wizard overview, review step, and the post-analysis results dashboard.
They then switch to saved-project comparison to show the multi-project power-curve and forest-plot dashboard with seeded snapshots.
The final image shows the admin-side webhook manager with a seeded Slack-style subscription in the sidebar tools area. The Slack App flow adds OAuth installation and `/ab-test` commands alongside the older one-way webhook path.

<!-- docs-site:case-study:start -->
## Case study: Checkout redesign

Retailer testing two checkout variants against control to lift conversion from a 4.2% baseline.

**Setup** - 80k daily visitors, 50% share into test, 3 variants (34/33/33), alpha = 0.05, power = 0.80, two-sided, relative MDE = 10%.

**Sizing (from `POST /api/v1/calculate`).**

| Metric | Value |
| --- | --- |
| Per-variant sample | 45,429 users |
| Total sample | 136,287 users |
| Required duration | 4 days |
| Bonferroni adjustment | 2 treatment-vs-control comparisons, adjusted alpha 0.025 |

**Design guidance (from `POST /api/v1/design`).**
- Primary risk: More than two variants trigger a Bonferroni alpha correction. This is conservative and may overstate the required sample size.
- Key recommendation: Validate tracking and assignment before exposing live traffic.
- Guardrail to monitor: Payment error rate

**Interim check.**
An early snapshot came in after 1.2 test-days, 48,000 visitors, and 3,812 conversions (35.2% of the planned per-variant sample):
- P(variant A > control) = 93.4%
- P(variant B > control) = 99.8%
Variant A is still ambiguous; variant B is the only treatment with a decisive early signal.

**Decision.**
Stop spending exposure on variant A, keep variant B against control until the planned read is complete, and ship B only if payment error rate and refund value stay in range. The value here is that sizing, multivariant correction, design risks, and the Bayesian interim view all come from the same backend run.

Full inputs and outputs: [docs/case-studies/checkout-redesign.json](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/case-studies/checkout-redesign.json). Rerun with `python scripts/generate_case_study_numbers.py`.
<!-- docs-site:case-study:end -->

## Roadmap

Post-v1.1.0 Tier 2/3 roadmap items are all landed as of 2026-04-25.

**Landed:**
- **Portfolio polish.** Local startup seed / demo workspace, product screenshots, case-study section, GHCR Docker publish, dynamic shields.io badges.
- **Product quality.** Locale parity at 940 leaf keys across all shipped legacy UI locales (en/ru/de/es/fr/zh/ar — including the Slack-App admin block), optional OpenAI/Anthropic adapter via browser-session token, Astro Starlight docs site at [brownjuly2003-code.github.io/ab-test-research-designer](https://brownjuly2003-code.github.io/ab-test-research-designer/), 10-template industry gallery.
- **Hardening.** Monte-Carlo distribution overlay with interactive probability slider, French / Simplified-Chinese / Arabic locales (+RTL for Arabic), extended Hypothesis property coverage (numerical stability + Bayesian edges + Monte-Carlo determinism), bundle optimization (main chunk 247 → 122 KB gzip via lazy-load locales + vendor chunks), optional Postgres backend via `AB_DATABASE_URL` with CI matrix coverage, Slack App integration with OAuth install + slash commands + interactive actions.

**Dropped as out-of-scope for a portfolio/demo:** manual NVDA / JAWS audit (automated axe a11y coverage sufficient here).

## Product shape

- Frontend: React 19 + TypeScript + Vite
- Backend: FastAPI + Pydantic
- Storage: SQLite
- Optional AI path: local orchestrator adapter with retry/backoff
- Verification: backend tests, frontend unit tests, typecheck, build, smoke, Playwright E2E
- CI: [.github/workflows/test.yml](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/.github/workflows/test.yml)
- Container image published to GHCR on each tag (`linux/amd64`, `linux/arm64`)
- canonical cross-platform verification entrypoint: [verify_all.py](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/scripts/verify_all.py) and [verify_all.cmd](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/scripts/verify_all.cmd)

## Main capabilities

- wizard-based experiment input with review step
- deterministic calculations for binary and continuous metrics
- twenty-two-analyzer post-hoc results engine spanning independent two-sample, paired within-subject, omnibus (>2 group), and survival (time-to-event) designs across binary, continuous, ratio, count, and categorical metrics (two-proportion z, Fisher's/Boschloo's/Barnard's exact, Welch's t, TOST equivalence, Mann–Whitney U, bootstrap/permutation, quantile treatment effect, Yuen–Welch trimmed t-test, ratio delta method, Poisson rate, chi-square r×c + Cramér's V, G-test, paired t, Wilcoxon signed-rank, McNemar, Welch's ANOVA, Kruskal–Wallis, log-rank, Fleming–Harrington weighted log-rank, Cox proportional hazards) — see [Statistical repertoire](#statistical-repertoire)
- live-experiment monitoring: SRM detection, sequential (O'Brien–Fleming) and always-valid boundaries, Bayesian P(B>A), multi-covariate CUPED, post-stratification, guardrail metrics with non-inferiority margins, holdout cumulative read, ratio delta-method, identity resolution, late/out-of-order event detection, and a bot/fraud filter
- Bonferroni-aware multivariant sizing notes
- warning engine for traffic, duration, seasonality, campaigns, and design quality
- deterministic report with design, metrics plan, risks, and recommendations
- optional AI advice kept separate from the hard-math output
- optional OpenAI and Anthropic adapters via browser-session token, without backend key persistence
- local project save, load, update, archive, restore, compare, history, and export flows
- saved-project revision history with payload restore into the wizard
- richer snapshot comparison with assumption/risk overlap and recommendation highlights
- full workspace export/import for project, analysis, export-history, and revision backup
- workspace import preflight validation with checksum/reference verification before writes begin
- browser draft restore/autosave plus JSON draft import/export
- workspace status board summarizing saved-project coverage, snapshot depth, exports, and current draft sync state
- read-only aware frontend mode that hides write actions for read-only sessions while keeping every stateless calculator available; `AB_PUBLIC_DEMO=true` turns this into an anonymous public-demo entry with a guest landing over the seeded demo projects

## Statistical repertoire

<!-- method-profile-table:start -->
| Supported method | Estimands (test / interval) | Error control | Asymptotic floor | Numeric reference | Determinism / allocation | Oracle evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `binary_pooled_z_newcombe` (`binary_pooled_z_newcombe_v1`) | `risk_difference` / `risk_difference` | fixed horizon; two_sided; α=0.05 (bundle-specific) | n≥30/arm; expected count≥5 | statsmodels 0.14.6; max Δ(z/p/CI)=4.061e-05 / 4.505e-07 / 4.850e-07 | closed form=true; equal allocation required=false | `binary_pooled_z_newcombe` @ `5c65c0d3` |
<!-- method-profile-table:end -->

Post-hoc analysis (`POST /api/v1/results`, plus dedicated `/api/v1/results/ratio`, `/api/v1/results/categorical`, `/api/v1/results/paired`, `/api/v1/results/omnibus` and `/api/v1/results/survival` endpoints) covers twenty-two analyzers across independent two-sample, paired within-subject, omnibus (more-than-two-group), and survival (time-to-event) designs. Each request declares a `metric_type` (or a `test_type` on the dedicated endpoints); the backend validates the matching data shape and rejects mismatches.

| Analyzer | Binary | Continuous | Ratio | Count | Categorical | Survival | `metric_type` / endpoint | Notes |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| Two-proportion z-test | ✓ | | | | | | `binary` | Standard proportion significance test |
| Fisher's exact test | ✓ | | | | | | `fisher_exact` | Exact 2×2 test, no normal approximation; capped at 500k total observations |
| Boschloo's exact test | ✓ | | | | | | `boschloo_exact` | Unconditional exact 2×2 test, uniformly at least as powerful as Fisher's; capped at 200 total observations |
| Barnard's exact test | ✓ | | | | | | `barnard_exact` | Unconditional exact 2×2 test ordering tables by the pooled Wald z statistic; capped at 200 total observations |
| Welch's t-test | | ✓ | | | | | `continuous` | Unequal-variance two-sample mean comparison |
| TOST equivalence | | ✓ | | | | | `equivalence` | Two one-sided tests for "no meaningful difference" |
| Mann–Whitney U | | ✓ | | | | | `mann_whitney` | Distribution-free rank test; exact for ≤30 tie-free samples, asymptotic otherwise; reports Hodges–Lehmann shift and rank-biserial effect size |
| Bootstrap / permutation | | ✓ | | | | | `bootstrap` | Resampling test, no distributional assumption; exact enumeration for small samples, fixed-seed Monte Carlo otherwise |
| Quantile treatment effect | | ✓ | | | | | `quantile` | Permutation test on any quantile (default: median), not just the mean |
| Yuen–Welch trimmed t-test | | ✓ | | | | | `trimmed_t` | Robust mean comparison with tail trimming |
| Ratio delta method | | | ✓ | | | | `/results/ratio` | Raw per-user numerator/denominator pairs; reports the delta-method ratio difference with covariance-aware variance |
| Poisson rate | | | | ✓ | | | `count` | Event-rate comparison via a conditional binomial test; capped at 1M events |
| Chi-square r×c + Cramér's V | | | | | ✓ | | `/results/categorical` (`chi_square`) | Independence test across more than two arms/categories; includes a Cochran low-expected-count warning |
| G-test (likelihood-ratio) | | | | | ✓ | | `/results/categorical` (`g_test`) | Likelihood-ratio independence statistic on the same r×c table; shares the chi-square reference distribution and Cramér's V |
| Paired t-test | | ✓ | | | | | `/results/paired` (`paired_t`) | Paired (within-subject) mean comparison on per-pair differences; reports Cohen's dz |
| Wilcoxon signed-rank | | ✓ | | | | | `/results/paired` (`wilcoxon`) | Distribution-free paired test; Hodges–Lehmann pseudomedian and rank-biserial effect size |
| McNemar | ✓ | | | | | | `/results/paired` (`mcnemar`) | Paired binary test on discordant pairs; exact binomial or continuity-corrected chi-square |
| Welch's ANOVA | | ✓ | | | | | `/results/omnibus` (`welch_anova`) | Omnibus mean comparison across more than two groups, robust to unequal variances; reports η² |
| Kruskal–Wallis | | ✓ | | | | | `/results/omnibus` (`kruskal_wallis`) | Distribution-free omnibus across more than two groups; reports ε² |
| Log-rank test | | | | | | ✓ | `/results/survival` (`log_rank`) | k-sample time-to-event comparison (up to 10 arms) with per-arm Kaplan–Meier curves and Greenwood confidence bands |
| Fleming–Harrington weighted log-rank | | | | | | ✓ | `/results/survival` (`fleming_harrington`) | Weighted log-rank w(t) = S(t⁻)^ρ (1 − S(t⁻))^γ; the default (ρ=1, γ=0) emphasizes early differences |
| Cox proportional hazards | | | | | | ✓ | `/results/survival` (`cox`) | Two-arm treatment-effect hazard ratio with Wald confidence interval; HR < 1 means the treatment lowers the event hazard |

The paired and omnibus rows are within-subject and multi-group designs respectively (each with its own dedicated endpoint and `test_type`); the survival rows compare time-to-event data (a duration plus a censoring flag per subject) and return Kaplan–Meier curves alongside the test; the ratio row uses its own endpoint because the delta-method variance needs raw per-user numerator/denominator covariance rather than marginal summaries.

## Local setup

This is the downloadable local product (clone or image on your machine). It is the supported way to run and evaluate the demo.

Zero-config local runs use SQLite and need no secrets. Optional LLM provider tokens are pasted into the UI and remain browser-session-only rather than backend env.

### No Docker, single-port product (recommended)

Prerequisites:

- Python 3.13+ (CI and mypy use Python 3.14)
- Node 24 LTS with npm
- Git

On the first run, opt in to the dependency downloads and locked frontend build:

```bash
python scripts/run_local.py --bootstrap
```

The runner prints every external command before executing it, creates `.venv`,
installs `app/backend/requirements.txt`, runs `npm ci` plus the Vite production
build, and then serves the UI and API together on `http://127.0.0.1:8008`.
It does not copy `.env` or reuse inherited Postgres, remote-snapshot, or
shared-auth secrets.

Subsequent runs do not install or download anything:

```bash
python scripts/run_local.py
```

To populate the local SQLite workspace with the four demo projects:

```bash
python scripts/run_local.py --seed-demo
```

The following commands show the install, build, and manual backend-start steps
only. They do not reproduce the runner's isolated SQLite, single-port, and
inherited-secret-scrubbing environment. For the supported zero-secret local
path, run `python scripts/run_local.py`; add `--bootstrap` on first setup.

```bash
python -m venv .venv
# Activate .venv, then:
python -m pip install -r app/backend/requirements.txt
npm --prefix app/frontend ci
npm --prefix app/frontend run build
python -m uvicorn app.backend.app.main:app --host 127.0.0.1 --port 8008
```

To verify the local runner contract:

```bash
python -m pytest -p no:cacheprovider app/backend/tests/test_run_local_script.py -q
```

### Docker (optional)

If Docker is available, the existing container path remains:

```bash
export GIT_SHA="$(git rev-parse --verify 'HEAD^{commit}')"
```

```bash
docker compose up --build
```

To seed container demo data on startup, set `AB_SEED_DEMO_ON_STARTUP=true`.
For the supported local runner, prefer `python scripts/run_local.py --seed-demo`.

Environment template:

- start from [.env.example](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/.env.example)
- set `AB_API_TOKEN` if you want write-capable `/api/v1/*` routes protected
- optionally set `AB_READONLY_API_TOKEN` for read-only access: diagnostics, readiness, docs, `GET` project routes, and the stateless calculation endpoints
- optionally set `AB_PUBLIC_DEMO=true` to give anonymous visitors that same read-only scope (guest landing + calculators, no mutations) for a self-hosted demo
- optionally set `AB_WORKSPACE_SIGNING_KEY` to HMAC-sign exported workspace backups and require signed imports on that runtime
- rate limiting and auth-failure throttling are enabled by default; tune `AB_RATE_LIMIT_*` and `AB_AUTH_FAILURE_*` for stricter or looser local behavior
- request body guards are enabled by default; tune `AB_MAX_REQUEST_BODY_BYTES` and `AB_MAX_WORKSPACE_BODY_BYTES` if you expect unusually large workspace bundles
- when the backend is protected, open `/?admin=1`, select **System**, and paste your token into **API session token**. The token stays in this browser tab. The URL controls sidebar visibility only. The backend checks permissions on every protected request.

### Backend

```bash
cd app/backend
python -m pip install -r requirements.txt       # runtime only
# for tests/lint/typecheck: python -m pip install -r requirements-dev.txt
cd ../..                                 # back to repo root
python -m uvicorn app.backend.app.main:app --host 127.0.0.1 --port 8008
```

Health:

```text
http://127.0.0.1:8008/health
```

Diagnostics:

```text
http://127.0.0.1:8008/api/v1/diagnostics
```

Readiness:

```text
http://127.0.0.1:8008/readyz
```

### Frontend

```bash
cd app/frontend
npm ci
npm run dev
```

Vite default:

```text
http://127.0.0.1:5173
```

### Keeping a copy of a draft

If the wizard warns that autosave is off or a write failed, select
**Export draft JSON** before you reload or leave the page. The download
contains the current form, including unfinished traffic weights. Use
**Import draft JSON** to resume editing it.

If the browser already holds a draft from an unsupported version, the wizard
leaves it in place. The download only covers the form on screen. Follow the
[draft recovery steps](/ab-test-research-designer/guides/runbook/#browser-draft-recovery) to preserve both
copies. Use a [workspace backup](/ab-test-research-designer/guides/runbook/#workspace-backup-and-restore)
for saved projects and their history.

## Public API access

The runtime now supports two auth modes for external consumers:

- legacy shared tokens via `AB_API_TOKEN` and `AB_READONLY_API_TOKEN`
- managed database-backed API keys created with `AB_ADMIN_TOKEN`

FastAPI documentation pages stay public:

- Swagger UI: `http://127.0.0.1:8008/docs`
- Redoc: `http://127.0.0.1:8008/redoc`
- OpenAPI JSON: `http://127.0.0.1:8008/openapi.json`

Create a scoped key once `AB_ADMIN_TOKEN` is configured:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/keys \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Partner read key","scope":"read","rate_limit_requests":60,"rate_limit_window_seconds":60}'
```

Use the returned plaintext secret against protected routes:

```bash
curl http://127.0.0.1:8008/api/v1/projects \
  -H "X-API-Key: abk_your_plaintext_key"
```

Only the hash is stored in SQLite, and the plaintext key is shown once at creation time. Legacy shared tokens remain available for backward compatibility and should be documented to external consumers as legacy access.

Configure an outbound webhook for audit events:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/webhooks \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Slack alerts","target_url":"https://hooks.slack.com/services/XXX/YYY/ZZZ","secret":"rotate-me","format":"slack","event_filter":["api_key_created","api_key_revoked","analysis_run_created","workspace_imported","project.archive"],"scope":"global"}'
```

Use exact audit action names in `event_filter`. On creation, omitting the field
or sending `[]` subscribes to all events in the selected scope. On update,
omitting the field keeps the current filter. Send `[]` to clear it. Both
endpoints return HTTP 422 without saving changes if every entry in a nonempty
list is blank. For HTTP 422, use `detail[].loc` and `detail[].msg` to identify
the problem. The response omits `input` to protect the signing secret and
delivery URL. A missing host or an invalid port in `target_url` returns HTTP
400. Specify a port from 1 to 65535 or omit it to use the default.

Fire a test delivery:

```bash
curl -X POST http://127.0.0.1:8008/api/v1/webhooks/WEBHOOK_ID/test \
  -H "Authorization: Bearer YOUR_AB_ADMIN_TOKEN"
```

Generic endpoints receive JSON plus `X-AB-Signature: sha256=...`. Slack subscriptions receive an incoming-webhook payload without a signature.
Each manual test makes a single attempt. For background retries and the
meaning of delivery statuses, see [Webhook troubleshooting](/ab-test-research-designer/guides/runbook/#webhook-troubleshooting).

For the two-way Slack App, create an app from `slack/app-manifest.yml`, set `AB_SLACK_CLIENT_ID`, `AB_SLACK_CLIENT_SECRET`, and `AB_SLACK_SIGNING_SECRET`, then open `/slack/install`. Use `/ab-test projects` to find project IDs and `/ab-test status <project_id>` to see a summary of the saved analysis. `/ab-test run <project_id>` directs you to **Review → Run analysis** in the web app.

## Languages

The **legacy** UI supports English, Russian, German, Spanish, French,
Simplified Chinese and Arabic. Arabic uses right-to-left layout. The
experimental evidence Workbench is English-only.

A nonempty `lang` in the URL takes priority. For example, `?lang=fr-CA`
selects French and an unsupported value such as `?lang=it` selects English.
If `lang` is absent or empty, the app checks `ab-test:language` in local
storage, then the browser's language preferences, then defaults to English.
Regional tags use their primary language.

The app remembers a successful selection, including a URL override, when
local storage is available. Use the header selector to change languages.
Remove `lang` from the URL to use the saved choice on the next visit.

If the selected translation fails to load on startup, the app tries English.
If neither file loads, use **Try again**. A failed switch after startup
keeps the current language and saved preference.

The backend honors the `Accept-Language` header on export endpoints and localizes the markdown/HTML report headers plus warning and risk strings. Regional tags fall back to their primary language: `fr-CA` -> `fr`, `de-AT` -> `de`, `es-MX` -> `es`, `zh-CN` / `zh-TW` -> `zh`, `ar-SA` / `ar-EG` -> `ar`, and unsupported locales fall back to `en`.

Run both requests from the repository root with the local server on port 8008.
The first creates a report from the sample project. The second returns German
Markdown in the JSON `content` field. If the server requires a token, include
an `Authorization: Bearer <token>` header in both requests.

```bash
curl --fail --silent --show-error http://127.0.0.1:8008/api/v1/design \
  -H "Content-Type: application/json" \
  -H "Accept-Language: de" \
  --data-binary @docs/demo/sample-project.json |
curl --fail --silent --show-error http://127.0.0.1:8008/api/v1/export/markdown \
  -H "Content-Type: application/json" \
  -H "Accept-Language: de" \
  --data-binary @-
```

See [Adding a new locale](/ab-test-research-designer/guides/runbook/#adding-a-new-locale) for the translation workflow.

## Docker

Build and run the full stack through the backend-served frontend:

```powershell
$env:GIT_SHA = (git rev-parse --verify 'HEAD^{commit}').Trim()
```

On macOS/Linux, use `export GIT_SHA="$(git rev-parse --verify 'HEAD^{commit}')"`
instead. Compose requires this exact commit to stamp `BUILD_INFO.json`.

```bash
docker compose up --build
```

Open [the local app](http://127.0.0.1:8008). The examples below use a
POSIX shell. In PowerShell, set variables with `$env:NAME = 'value'`.

Secure local container mode:

```bash
export AB_API_TOKEN='your-secret-token'
docker compose up --build
```

Dual-token container mode:

```bash
export AB_API_TOKEN='write-secret-token'
export AB_READONLY_API_TOKEN='readonly-secret-token'
docker compose up --build
```

Signed-backup container mode:

```bash
export AB_WORKSPACE_SIGNING_KEY='replace-with-a-long-random-secret'
docker compose up --build
```

To include the isolated Compose check in the verification pipeline, select a
local Docker context and run

```bash
python scripts/verify_all.py --with-docker
```

To run just the Compose check and leave its temporary stack running for
debugging, use the following command. The verifier prints the loopback URL
and cleanup command. See the [runbook](/ab-test-research-designer/guides/runbook/#full-verification).

```bash
python scripts/verify_docker_compose.py --preserve
```

See the [deployment guide](/ab-test-research-designer/guides/deploy/) for registry tags, rollback and runtime checks.

## Verification

Run the full local pipeline from the repository root.

```bash
python scripts/verify_all.py
```

On Windows, `cmd /c scripts\verify_all.cmd` accepts the same options.

- `--skip-smoke` skips the browser smoke test.
- `--skip-build` reuses an existing frontend build for browser checks.
- `--with-e2e` runs the Playwright suite.
- `--with-lighthouse` audits the production build in Chrome.
- `--with-docker` runs the Docker Compose verification.
- `--with-docker-preserve` keeps the temporary verification stack for debugging.

The verify pipeline exercises both checksum-only and signed workspace backup roundtrips.
It also covers rate limiting, auth-throttle, request-size enforcement, and workspace checksum/signature regressions through backend tests.

The JSON bundle carries project definitions, analyses, export history and revisions. For a running experiment's assignments, conversions and saved monitoring plan, use a [database backup](/ab-test-research-designer/guides/production/#retention-and-backup).

To rehearse a restore, generate a sample workspace with two projects, three
revisions, one analysis and a linked export. The script verifies a restore and
writes `workspace-backup.json` in the reported artifact directory. You can also
[validate and import the file through the API](/ab-test-research-designer/guides/runbook/#workspace-backup-and-restore).

```bash
python scripts/verify_workspace_backup.py --fixture
```

Signed workspace backup roundtrip drill:

```bash
export AB_WORKSPACE_SIGNING_KEY='replace-with-a-long-random-secret'
python scripts/verify_workspace_backup.py --fixture
```

Backend calculation benchmark:

```bash
python scripts/benchmark_backend.py --payload binary --assert-ms 100
```

The backend pytest suite also includes an in-repo p95 latency guard for binary and continuous calculations.

Browser E2E:

```bash
npm --prefix app/frontend run test:e2e
```

The runner builds the frontend by default. Add `-- --skip-build` to reuse
the current build. Regular and admin tests run against separate local backends
with their own ports, SQLite databases and artifact directories. Find the logs
and Playwright output under `archive/e2e-runs/`.
The default limit for the full Playwright run is 35 minutes. See the
[runbook](/ab-test-research-designer/guides/runbook/#full-verification) to change it.

## Lighthouse

With Chrome installed, build the frontend and run three desktop audits.

```bash
npm --prefix app/frontend run build
python scripts/run_lighthouse_ci.py
```

The runner starts a temporary backend on `127.0.0.1:4174`. Add `--port 0` to
select a free port. The runner ignores inherited `AB_*` and `LHCI_*` settings.
Set `CHROME_PATH` if Chrome is outside the usual installation directories.
The first run may download the pinned Lighthouse CI package through `npx`.

Reports stay on disk in `.lighthouseci/`. Open an HTML report or find the
representative run in `.lighthouseci/manifest.json`. The GitHub workflow
archives this directory and uses the representative score for the badge.

To include Lighthouse and Playwright in the full local verification, run

```bash
python scripts/verify_all.py --with-e2e --with-lighthouse
```

Accessibility and best practices can fail the check. Performance and SEO trigger warnings.

- performance `>= 0.85` (`warn`)
- accessibility `>= 0.90` (`error`)
- best-practices `>= 0.90` (`error`)
- seo `>= 0.80` (`warn`)

## Documentation

Use the [documentation map](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/README.md) to choose the right track.

- Trialmark: [target architecture](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/architecture/TRIALMARK_ARCHITECTURE.md),
  [ADRs](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/adr/), and the
  [ASOS tamper walkthrough](https://github.com/brownjuly2003-code/ab-test-research-designer/blob/main/docs/article/trialmark-asos-tamper-demo.md).
- Stable legacy product: [architecture](/ab-test-research-designer/guides/architecture/),
  [API](/ab-test-research-designer/guides/api/), [rules](/ab-test-research-designer/guides/rules/), and [runbook](/ab-test-research-designer/guides/runbook/).
- Delivery and history: [deployment](/ab-test-research-designer/guides/deploy/),
  [production operations](/ab-test-research-designer/guides/production/),
  [release checklist](/ab-test-research-designer/guides/release_checklist/),
  [history](/ab-test-research-designer/guides/history/), and [changelog](/ab-test-research-designer/guides/changelog/).

## Notes

- frontend API contracts are generated from FastAPI OpenAPI into `app/frontend/src/lib/generated/api-contract.ts`
- TypeScript strict mode is enabled
- pytest cache artifacts are disabled via `pytest.ini`
- the verification pipeline saves browser smoke screenshots under `archive/smoke-runs/`. Run `python scripts/run_local_smoke.py` separately to refresh the examples in `docs/demo/`.
- LLM adapter timeout/retry behavior can be tuned through `.env.example`
- SQLite busy timeout, journal mode, synchronous mode, and backend log format are configurable through `.env.example`
- optional write-token auth is available through `AB_API_TOKEN`; the frontend can send it as a browser-session token without baking it into the build
- optional read-only auth is available through `AB_READONLY_API_TOKEN` for read-only runtime access (`GET/HEAD/OPTIONS` plus stateless calculation POSTs)
- API responses now include `X-Request-ID` and `X-Process-Time-Ms` headers for lightweight local observability
- responses now also include baseline security headers (`Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`)
- `/api/v1/*` requests now have configurable in-memory rate limiting plus a dedicated auth-failure throttle with `Retry-After` on `429`
- mutating API routes now enforce configurable request-body limits, with a larger dedicated ceiling for workspace import/validate flows
- error responses now also include `error_code`, `status_code`, `request_id`, and `X-Error-Code`
- `GET /readyz` gives a simple readiness view over storage, frontend-dist serving, and runtime config
- `GET /api/v1/diagnostics` now also exposes in-memory runtime counters plus the active guardrail configuration for security headers, rate limiting, auth throttling, and request-body limits
- workspace backup/import now works from the UI and through `GET /api/v1/workspace/export` plus `POST /api/v1/workspace/import`
- workspace backup bundles now include integrity counts and a SHA-256 checksum; when `AB_WORKSPACE_SIGNING_KEY` is configured they also carry an HMAC signature and imports require signature verification on that runtime
- saved projects now retain revision history and can restore older payload snapshots from the UI
