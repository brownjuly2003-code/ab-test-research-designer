# Capability: replay binary statistics from bound aggregates

Scope: R1-02, ABX 0.1, accepted [ADR 0007](../adr/0007-abx-format-evolution.md).
All constructed test archives and corpus mutations are MODELLED.

## Inputs and trusted contract

New estimates SHALL carry `extensions["trialmark.stats-kernel"].input_aggregates`
with `control` and `treatment`, each containing `intervention_id`, integer
`conversions` and integer `users`. Counts SHALL satisfy 0 <= conversions <= users,
2 <= users <= 9007199254740991 and match the contrast, sample sizes and ordered
`input_aggregate_digests`. The digest covers role, intervention ID and counts.
The baseline and comparison SHALL identify distinct arms.
The writer SHALL retain the original input counts, never infer them from rates.

For older estimates without exact counts, enumerate integers compatible with
the stored arm rate (four decimal places of a percent, or six on the proportion
scale). Check every candidate against the corresponding aggregate digest and
require exactly one match per arm. Multiple rounded-rate candidates alone do
not prevent replay. Bound enumeration to 4096 candidates per arm; a wider range,
missing inputs or zero/multiple digest matches SHALL be `not_applicable` with
a reason. Explicit malformed or conflicting exact counts SHALL fail.

Use the locally trusted `binary_pooled_z_newcombe_v1` contract, identified by
the estimate runner and, when present, the schema-validated method profile.
Historical archives without a profile can therefore be replayed. Recompute
the treatment-minus-control risk difference, two-sided pooled-z p-value and
Newcombe interval at the protocol alpha. Both constant arms use p = 1.
Absolute tolerance is 1e-6 for effect, interval and p-value; relative tolerance
is zero. This is one unit of the trusted six-place rounding contract, including
representation error. Confidence level uses the legacy four-place contract
(absolute 1e-4). Arm rates must agree to 0.5e-6 plus 1e-12 representation slack.
Bundle-declared tolerances and observed deviations SHALL NOT set tolerances.
Missing p-values, credible intervals and alpha outside the admitted 0.001–0.1
range are not replayable; they do not change the base verdict.

→ tests: `test_statistical_replay.py::test_exact_counts_survive_materialization`,
`test_statistical_replay.py::test_resealed_statistics`,
`test_statistical_replay.py::test_historical_count_recovery`

## Result and acceptance

Both verifier transports SHALL report `additional_checks.statistical_replay`
with `status`, `reason`, `findings` and per-estimate `estimates` (path, status,
reason and count source). Findings include code, path and JSON pointer.
Base `valid`, base `errors` and `statistical_validity: not_asserted` are unchanged.

- `pass`: every estimate is supported, has bound counts and matches the numbers.
- `fail`: at least one estimate has invalid exact inputs or a numerical mismatch.
- `not_applicable`: no analysis/estimates, unsupported method, unavailable or
  ambiguous counts; a mix of pass and unavailable estimates is not a pass.
- `not_checked`: base verification failed; no replay is attempted.

Failure codes: `REPLAY_INPUT_INVALID`, `REPLAY_AGGREGATE_MISMATCH`,
`REPLAY_NUMERIC_MISMATCH`. Reasons and count source are diagnostic output;
they never enter base errors. `--require-statistical-replay` on both CLIs
SHALL exit 0 only for base acceptance and replay `pass`, otherwise 1.
It composes with `--require-design-conformance` and existing trust policy.
When requested, `additional_policy.required_checks` lists design then replay
(only requested checks); its status is pass only if all requirements pass.
Default CLI exit codes remain unchanged.

→ tests: `test_statistical_replay.py::test_both_transports`,
`test_statistical_replay.py::test_cli_replay_policy`,
`test_abx_conformance.py::test_resealed_replay_vectors`

A pass proves the effect, interval and p-value follow from the presented
aggregates. It proves neither the truth of those aggregates nor sound design,
causal validity or trustworthy authorship. Consistently rewritten inputs and
outputs can pass. Other diagnostics and decision rules are outside this check.
