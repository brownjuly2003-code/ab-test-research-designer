# Synthetic preparation and review

SIMULATED / MODELLED. All inputs, participants, telemetry and session outcomes
in this workflow are constructed. No real participant or recruitment is needed.

The runnable pair is `examples/synthetic/protocol.yaml` and
`examples/synthetic/aggregate.csv`. Its counts match the Iva numeric fixture in
`participant-cohort.json`; they were added for engineering exercises, not taken
from the original dialogue. The protocol assumes 50/50 assignment and a fixed
14-day horizon. Zero telemetry violations are explicit synthetic assumptions.
They are not measurements of an event stream. The profile records
`evidence_type: synthetic` and `partner_approved: false` in its provenance.

## Prepare the metric

For each arm, the denominator counts assigned users in the same eligible
population and observation window. The numerator counts unique members of
that denominator who converted at least once. Each user contributes at most
one conversion. Keep assignment unit, window, eligibility, exclusions and
metric definition explicit in the protocol before choosing the outcome.

The Lis counterexample uses 150 and 170 orders among 1000 visitors per arm.
Those numbers fit the numeric bounds, but repeat orders are not unique
converted assigned users. Renaming columns cannot repair that mismatch.
`source validate` checks shape, numeric constraints and the declared definition
binding; it cannot establish the meaning of unobserved source events. This
counterexample is a semantic rejection in the scenario, not a claimed automatic
rejection by the numeric validator. Revenue requires a different analysis
profile; do not substitute binary conversion for it.

For a new synthetic scenario, copy the protocol and change its identifiers,
allocation, horizon and metric definition consistently. Changing the metric
definition also requires updating its canonical JSON SHA-256 binding. Do not
modify outcomes just to obtain significance or force the scenario to pass.

## Run the constructed example

Run from the repository root in the existing native Python environment:

```powershell
$simulationRoot = Join-Path (Get-Location) ('.tmp/synthetic-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $simulationRoot | Out-Null
$env:AB_ENV = 'development'
$env:AB_DATABASE_URL = 'sqlite:///' + (Join-Path $simulationRoot 'workspace.sqlite3').Replace('\','/')
$env:AB_DB_PATH = Join-Path $simulationRoot 'workspace.sqlite3'
python -m app.backend.app.evidence.cli source validate --protocol examples/synthetic/protocol.yaml --source examples/synthetic/aggregate.csv
python -m app.backend.app.evidence.cli run --protocol examples/synthetic/protocol.yaml --source examples/synthetic/aggregate.csv --actor simulation-operator --artifact-root (Join-Path $simulationRoot 'artifacts') --out (Join-Path $simulationRoot 'synthetic.tmk')
python -m app.backend.app.evidence.cli verify (Join-Path $simulationRoot 'synthetic.tmk') --offline --policy strict
```

Use a separate PowerShell process for these temporary environment variables;
the generated SQLite database and artifact root leave `.trialmark/` untouched.
Continue to the next command only if the preceding command exits successfully.
Use a fresh output path for each retained experiment. These commands create an
engineering artifact; they do not retroactively execute a fictional session or
replace unknown dialogue timings with command runtime. Record actual command
checks separately from modelled participant outcomes.

## Automate the local export

From the repository root, run the entire constructed example in one command:

```powershell
python scripts/run_synthetic_export.py --output-dir .tmp/synthetic-export-01
```

The destination must not exist. The script uses an isolated SQLite database,
validates the fixed synthetic inputs, runs the analysis, verifies the bundle
offline with strict policy, and exports the existing OpenLineage 2-0-2 and
RO-Crate 1.3 mappings. It writes `synthetic.tmk`, `openlineage.json`,
`ro-crate-metadata.json`, and a `SIMULATED / MODELLED` `report.json` with their
SHA-256 hashes. The database and artifact store also remain inside that directory.
An absolute script path works from another working directory.

Every command must succeed before the next begins. Failure returns exit code 1;
partial artifacts remain for diagnosis, with no success report. Use a new output
directory after correcting a failure. A checkout must have valid stats-kernel
provenance, as required by the ordinary CLI. This is local export automation.
Platform delivery, scheduling, and a full experiment decision link are not
implemented. Guardrails are exercised by `--example synthetic-guardrails`,
documented below. An export owner is declared with `--export-owner`, also
documented below.

The hashes describe that execution's files. On 2026-09-13 the planner measured
two runs per mode of the committed `scripts/run_synthetic_export.py` at
`04cdcb0e`, which then had only the default example. Those facts apply to the
default example; they are not extended to the guardrail example. In
analysis-only mode every exported file was byte-identical between the two
runs; only `workspace.sqlite3` differed, and it is not a delivered file. In
hold mode the decision records wall-clock times: `decided_at` and
`approvals[].approved_at`, the manifest's `created_at`, and the decision
run's `started_at` and `completed_at`. So these differed between the two
runs: `decision.tmk`, `openlineage.json` and `ro-crate-metadata.json`; the
decision bundle id line in `review.md`; and `report.json`'s
`review.decision_bundle_id` and artifact hashes. A different checkout or
build can still change bundle bytes.

## Review the artifact

To exercise a fictional review after analysis, use a fresh destination:

```powershell
python scripts/run_synthetic_export.py --output-dir .tmp/synthetic-review-01 --modelled-hold-review
```

This mode records a constructed `hold` decision by `simulation-reviewer` with
an explicitly `SIMULATED / MODELLED` rationale. For the default example that
rationale is `SYNTHETIC_HOLD_RATIONALE` in `scripts/run_synthetic_export.py`
(`:23-26`): defer rollout pending denominator review and guardrail evidence.
The guardrail example uses `GUARDRAIL_HOLD_RATIONALE` (`:27-30`, chosen in
`_hold_rationale`, `:169-172`), which does not claim missing guardrail
evidence. It uses the existing append-only decision command;
`decision.tmk` contains an unsigned statement citing the original `synthetic.tmk`.
Both bundles are verified offline. In this mode, `openlineage.json` and
`ro-crate-metadata.json` export the **decision bundle**, rather than the analysis.
`review.md` links the analysis, decision and exports and records both bundle ids.
`report.json` adds their relationship and hashes the decision and review page too.

The flag is an engineering scenario, not a real approval workflow. Neither
example authenticates a reviewer or connects to an external platform. The
default example provides no guardrail metrics; the guardrail example does.
Without the flag, the command continues to export only the analysis and
creates no human decision artifact.

The reviewer opens the same `.tmk`, verifies it offline, then checks the metric
definition, assigned-user denominator, horizon, effect estimate and uncertainty.
A valid verification result concerns artifact integrity and bound content.
It does not prove SQL correctness, establish the truth of assumed telemetry,
approve rollout, or show that the full experiment is safe.

Record “reviewed the same bundle” separately from “started a new test.”
Guardrail metrics are now exercised by the guardrail example below. A complete
experiment decision on an external platform is still missing; this
single-metric default bundle is only one input to that review. Local export is
automated above; delivery to an external platform remains an integration candidate.

Scenario records and reports live in `docs/simulations/`. They are not inputs to
`pilot-session` or real-world Gate 3 aggregation. Container checks, when needed,
run on the Mac; this example requires no Windows WSL or Docker.

## Export the guardrail example

`examples/synthetic-guardrails/protocol.yaml` and
`examples/synthetic-guardrails/aggregate.csv` are a SIMULATED / MODELLED copy
of `examples/synthetic` with their own protocol id, namespace and source ref,
labelled `evidence_type: synthetic` and `partner_approved: false`. Alpha is
`"0.05"`. Two guardrails, each with one harm rule: `metric_refund_rate` with
rule `REFUND_HARM gt 0.005`, and `metric_support_contact_rate` with rule
`SUPPORT_CONTACT_HARM gt 0.05`.

`--example` accepts `synthetic` (the default) or `synthetic-guardrails`. From
the repository root, analysis export:

```powershell
python scripts/run_synthetic_export.py --output-dir .tmp/synthetic-guardrails-01 --example synthetic-guardrails
```

The destination must not exist. As for the default example, the script uses
an isolated SQLite database inside the destination, validates these inputs,
runs the analysis, verifies the bundle offline with strict policy, and writes
the same artifact set. `report.json` also carries the recorded guardrail
verdicts.

Hold review:

```powershell
python scripts/run_synthetic_export.py --output-dir .tmp/synthetic-guardrails-review-01 --example synthetic-guardrails --modelled-hold-review
```

This mode records a constructed `hold` decision with `GUARDRAIL_HOLD_RATIONALE`
and writes `review.md` from `render_guardrail_hold_review`. The recorded hold
decision cites every analysis estimate id.

The bundle records these verdicts, pinned by
`app/backend/tests/test_synthetic_guardrail_export.py` (`:184-185` statuses;
bounds at `:25`, `:29`, `:289`): `metric_refund_rate` is 40 of 2000 treatment
users, `breached`, lower bound 0.015462028820132898;
`metric_support_contact_rate` is 110 of 2000 treatment users, `warning`,
lower bound 0.047200174351617. The observed support-contact rate is above
0.05, but the lower bound is not.

`report.json` carries a top-level `guardrails` list, one item per guardrail
in the run's estimate order, with `metric_id`, `code`, `status`, `bound` and
`threshold`. Each item is read from the estimate's `trialmark.guardrail`
extension and never recomputed (`analysis_guardrails`, `:75-115`). The key is
present only when the bundle has guardrails (`:301`).

In hold mode, `review.md` has a `## Guardrails` section with one line per
guardrail. `_guardrail_review_line` (`:128-134`) renders each line as the
harm-rule code and metric id in backticks, then `status=`, `bound=`, and
`threshold=`:

```text
- `REFUND_HARM` (`metric_refund_rate`): status=breached, bound=0.015462028820132898, threshold=0.005
```

The whole file is the deterministic rendering `render_guardrail_hold_review`
(`:137-166`).

Prepare a portable directory from either guardrail export mode:

```powershell
python scripts/prepare_synthetic_delivery.py .tmp/synthetic-guardrails-review-01 --output-dir .tmp/synthetic-guardrails-delivery-01
```

The destination must not exist. `scripts/prepare_synthetic_delivery.py` is
unchanged and delivers both guardrail exports. In the T-31 planner checks,
the delivered copies verified.

With the repository's native Python dependencies available, run:

```powershell
python scripts/verify_synthetic_export.py .tmp/synthetic-guardrails-review-01
```

The command performs no writes. The extra verifier rules for a guardrail
export are in [Verify a transferred export](#verify-a-transferred-export).

## Declare an export owner

To declare who owns an export, add `--export-owner` and use a fresh
destination:

```powershell
python scripts/run_synthetic_export.py --output-dir .tmp/synthetic-owner-review-01 --modelled-hold-review --export-owner simulation-export-owner
```

`--export-owner` works with both examples and both export modes. The value
must be an ABX `actorRef`: `^[A-Za-z][A-Za-z0-9_.-]{0,127}$`, 1 to 128
characters. Any other value, an empty one included, fails before the
destination is created. The command exits 1 and prints a JSON result with
`valid: false`. Its error is
`export_owner must match the actorRef grammar ^[A-Za-z][A-Za-z0-9_.-]{0,127}$:`,
a space, and the rejected value as Python writes it (`repr`).

With a valid owner, `report.json` gains a top-level `export_owner` string as
its last key. In hold mode, `review.md` gains exactly one owner line between
the verdict paragraph and the Analysis link, with a blank line on each side:
``Export owner: `simulation-export-owner`, declared in the unsigned `report.json`.``
Without `--export-owner`, `report.json` and `review.md` are unchanged. The
owner is not written into `synthetic.tmk`, `decision.tmk`, `openlineage.json`
or `ro-crate-metadata.json`.

To verify the export and require a declared owner, run:

```powershell
python scripts/verify_synthetic_export.py --require-export-owner .tmp/synthetic-owner-review-01
```

The result carries `export_owner`. The verifier's owner rules are in
[Verify a transferred export](#verify-a-transferred-export). The owner is a
declaration, not authentication; see the consistency paragraph at the end of
that section.

## Verify a transferred export

Prepare a portable directory automatically from either export mode:

```powershell
python scripts/prepare_synthetic_delivery.py .tmp/synthetic-review-01 --output-dir .tmp/synthetic-delivery-01
```

The destination must not exist. The command verifies the source, copies only
`report.json` and its verified artifact set to temporary staging, and verifies
that snapshot before creating the destination. It preserves the original bytes
and excludes the SQLite database, internal artifact store and unrelated files.
It needs no database connection or analysis rerun. Exit 0 with `valid: true`
means the verified snapshot was copied successfully. An owned export keeps its
owner: `report.json` is copied byte for byte, and the printed result, which is
the verifier's result for the copy, carries `export_owner`. An invalid source leaves
the destination absent; an existing destination is never overwritten. A write
failure can leave a partial destination for diagnosis; the report is written
last, and the command returns exit 1. Use a fresh destination after such a failure.
This prepares local files; it does not upload or deliver them to an external service.

Alternatively, copy `report.json` and every file named in its `artifacts` object to one directory.
For analysis-only export these are `synthetic.tmk`, `openlineage.json` and
`ro-crate-metadata.json`. The hold-review mode also includes `decision.tmk` and
`review.md`. The SQLite database and internal artifact store are unnecessary.

With the repository's native Python dependencies available, run:

```powershell
python scripts/verify_synthetic_export.py .tmp/synthetic-review-01
```

The command performs no writes and does not rerun the analysis or open a database.
It validates the report's exact file set and synthetic label, checks all SHA-256
hashes, verifies the analysis and optional decision bundles, checks synthetic
source/run provenance, and compares both complete exports with the deterministic
mappings of their verified target. A hold decision must cite the supplied analysis
and agree with the report's bundle ids. `synthetic.tmk` cannot be a child archive
or contain a final decision statement, even if it is renamed and all export
hashes are recalculated. Exit 0 with `valid: true` means those
checks passed; missing files, malformed reports and mismatches return exit 1.
The report is limited to 64 KiB and each example artifact to 16 MiB. Symlinked
files and artifact paths outside the directory are rejected.

For a guardrail export, `scripts/verify_synthetic_export.py` adds these rules.
`report.json`'s `guardrails` list must equal the list rebuilt from the verified
analysis bundle. The key must be absent when the bundle has no guardrails, and
a `null` list is rejected (`_assert_report_guardrails` at `:94`, called at
`:273`; `null` at `:228`). In hold mode, the decision's `evidence.estimate_ids`
must equal the analysis run's `estimate_ids` (`:298`). A guardrail export's
`review.md` must equal the deterministic rendering byte for byte. A file that
differs fails with `review.md misstates guardrail <metric_id>` when the changed
region points to a guardrail, in this order: first, a guardrail whose rendered
line is missing from that region; otherwise, the first guardrail a changed line
names as a whole identifier. If no guardrail is named, it fails with
`review.md does not match the modelled guardrail hold review`. An export
without guardrails rejects a `review.md` line containing `status=` with
`review.md contains a guardrail line that is not in the analysis bundle`. The
rest of that file is pinned only by its recorded hash.

Every export also follows the owner rules. A present `export_owner` must be a
string in the `actorRef` grammar. `null` fails with
`report export_owner must be a string when present, not null`; a non-string
fails model validation with an error that names `export_owner`; a string
outside the grammar fails with the grammar error quoted in
[Declare an export owner](#declare-an-export-owner). In hold mode, the
`review.md` lines that start with `Export owner:` must be exactly the declared
owner's line, or absent when the report declares no owner; otherwise
verification fails with
`review.md owner lines do not match export_owner in report.json`
(`_assert_review_owner` at `:216-221`, called at `:247`). Lines are split at
LF only, as the exporter writes them. The check runs after the hash checks, so
recomputing the `review.md` hash does not get past it. The result carries
`export_owner`: the declared owner, or `null`. `--require-export-owner`
rejects an export that declares no owner:
`report declares no export_owner, but an export owner is required`.

This checks internal consistency, not the sender's identity: `report.json` is
unsigned, and somebody replacing the entire set can create another consistent
set. The same holds for guardrails: this is a consistency check, not
authentication. The same holds for the export owner: whoever regenerates the
hashes can declare another consistent owner in `report.json` and `review.md`.
`report.json` and `review.md` are unsigned, so whoever
regenerates the hashes can also write a consistent `review.md`. Acceptance of
a guardrail `review.md` is exact, but which guardrail an error names is best
effort: a change spanning several guardrail lines names the first one found.
The default example's `review.md` is not compared as a whole; it is checked
against its recorded hash, and its owner lines against `report.json`.
`review.md` prose is not a signed decision. Read
the verified decision bundle for the decision record. Nothing in this check
establishes real adoption, source semantics, or rollout approval.
