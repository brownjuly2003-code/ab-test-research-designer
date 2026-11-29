# Capability: Guardrail metrics in the binary aggregate profile

<!-- Durable spec: it outlives the run. One capability per file; MyFlow injects the requirements a task
     references into the WorkOrder and the review pack. Format is OpenSpec-compatible. -->

Scope: the `trialmark.aggregate-binary` source profile used by `trialmark run` and by
`trialmark source validate`, and the synthetic export built on it. Source validation is
`trialmark source validate --protocol <protocol.yaml> --source <data.csv>`: it is the source
half of `run` and writes nothing — no store, no run, no bundle. `trialmark run` applies the
same source check before it publishes. `trialmark verify` checks a published archive offline
(`--offline` is always enforced; `--policy` defaults to `strict`). Everything here stays
inside the ABX 0.1 format frozen by ADR 0006: no schema, verifier, or conformance-corpus
change. All example data is SIMULATED / MODELLED.

## Requirement: A binary aggregate protocol may declare bounded guardrail metrics
The `trialmark.aggregate-binary` extension MAY carry a `guardrails` list of at most 8 entries.
Each entry SHALL declare `metric_id`, `name`, `direction`, `unit`, `owner_ref`, a `definition`
with `aggregation: binary_rate` whose `denominator` equals the primary metric's `denominator`,
and `columns` naming the entry's `control_conversions` and `treatment_conversions` source
columns. Such a protocol SHALL declare exactly one primary metric and an empty
`metrics.secondary` list; `metrics.guardrails` SHALL list the same `metric_id`s in the same
order, each with a `definition_digest` equal to the SHA-256 of the RFC 8785 canonical JSON of
that entry's `definition`, written as `sha256:` plus 64 lowercase hex digits — the same
construction the primary metric already uses. Every guardrail SHALL be the `metric_id` of
exactly one `decision.harm_rules` entry, whose `threshold` SHALL lie in [0, 1]. A guardrail's
`direction` SHALL be `increase` or `decrease`. `neutral` SHALL be rejected, because a
neutral metric has no harmful side. `direction: decrease` means a lower rate is better, so a
rise is the harm. Its harm rule `operator` SHALL be `gt` or `gte`. `direction: increase`
means a higher rate is better, so a fall is the harm. Its `operator` SHALL be `lt` or `lte`.
A violation of any rule above SHALL fail source validation before any store, run, or bundle is
created, with a message that names the offending metric; for a direction/operator violation the
message SHALL also name that guardrail's `direction` and its rule's `operator`. A protocol that
declares guardrails SHALL use an `analysis.alpha` whose numeric value lies in the stats
kernel's existing inclusive range 0.001 ≤ alpha ≤ 0.1. Source validation SHALL reject a
guardrail protocol whose alpha is outside that range before any store, run, or bundle is
created, with a message naming the declared value and the range.

### Scenario: a guardrail without a harm rule is rejected before a run
- **GIVEN** a protocol declaring one guardrail and no harm rule for it
- **WHEN** its source is validated
- **THEN** validation fails naming the guardrail `metric_id`, and no run or bundle exists afterwards

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_without_harm_rule_is_rejected_before_run

### Scenario: guardrail declarations that disagree are rejected
- **GIVEN** a protocol whose `metrics.guardrails` ids differ from the extension's `guardrails` ids, or whose
  guardrail `definition_digest` does not match that guardrail's `definition`
- **WHEN** its source is validated
- **THEN** validation fails with a message naming the declared and the computed value

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_declaration_mismatch_is_rejected

### Scenario: a guardrail protocol with alpha outside the kernel range is rejected
- **GIVEN** a protocol declaring guardrails whose `analysis.alpha` is `"0"` or `"0.2"`
- **WHEN** its source is validated
- **THEN** validation fails naming the declared value and the range 0.001–0.1, and no run or bundle exists afterwards

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_alpha_outside_kernel_range_is_rejected

### Scenario: a guardrail whose direction contradicts its harm rule is rejected
- **GIVEN** a guardrail with `direction: increase` and a harm rule `gt`, or a guardrail with `direction: neutral`
- **WHEN** its source is validated
- **THEN** validation fails naming the guardrail `metric_id`, its `direction` and the rule's `operator`, and no run or bundle exists afterwards

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_direction_contradicting_harm_rule_is_rejected

## Requirement: Guardrail counts come from the same single aggregate row
The source SHALL still contain exactly one row. With guardrails its columns SHALL be, in this
order, `control_users`, `control_conversions`, `treatment_users`, `treatment_conversions`, then
each guardrail's control and treatment conversion columns in declaration order, all `BIGINT`.
Column names SHALL be unique and SHALL NOT reuse a base column name. A guardrail's rates SHALL
use the row's `control_users` and `treatment_users` as denominators, and its conversions SHALL
NOT exceed its arm's users.

### Scenario: a row-level export stays rejected with guardrail columns
- **GIVEN** a guardrail protocol and a CSV with the expected columns but two rows
- **WHEN** its source is validated
- **THEN** validation fails with the existing `aggregate-binary source must contain exactly one aggregate row` message

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_source_with_two_rows_is_rejected

### Scenario: a reordered or missing guardrail column is a schema mismatch
- **GIVEN** a CSV whose guardrail columns are missing or in a different order
- **WHEN** its source is validated
- **THEN** validation fails with the existing `aggregate-binary source schema mismatch` message, which names both the expected and the found columns and their types

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_column_order_mismatch_is_rejected

### Scenario: guardrail conversions cannot exceed users
- **GIVEN** a guardrail whose treatment conversions exceed `treatment_users`
- **WHEN** its source is validated
- **THEN** validation fails naming the guardrail and the arm

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_guardrail_conversions_exceeding_users_are_rejected

## Requirement: Each guardrail is a bound metric and estimate in the same bundle
A completed run of a guardrail protocol SHALL contain one metric document and one estimate
document per declared metric, the primary first and then the guardrails in declaration order.
Each guardrail estimate SHALL use the primary's method and estimand contrast over that
guardrail's counts, and its lineage SHALL cite its own metric. `run.metric_ids` and
`run.estimate_ids` SHALL list exactly those documents, and the run's proposed decision SHALL
cite every estimate id of the run. The bundle SHALL pass strict offline verification.

### Scenario: a two-guardrail run publishes three bound estimates and verifies offline
- **GIVEN** a protocol with two guardrails and a valid one-row source
- **WHEN** `trialmark run` publishes the bundle and `trialmark verify` checks it offline
- **THEN** verification exits 0, the bundle holds three metric and three estimate documents, and each
  estimate's lineage cites its own metric

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_two_guardrail_run_publishes_three_bound_estimates_and_verifies

### Scenario: the proposed decision cites the guardrail estimates
- **GIVEN** a completed guardrail run
- **WHEN** its proposed decision document is read
- **THEN** `evidence.estimate_ids` equals the run's `estimate_ids`

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_proposed_decision_cites_every_estimate

## Requirement: A protocol without guardrails is unchanged
A protocol whose extension has no `guardrails` key SHALL be validated, run, and published
exactly as before this capability: one metric, one estimate, no `trialmark.guardrail`
extension, and the same bundle for the same inputs and build.

### Scenario: the existing synthetic example keeps its single-metric bundle
- **GIVEN** `examples/synthetic/` as committed
- **WHEN** it is run and verified offline
- **THEN** the bundle holds exactly one metric and one estimate, and no estimate carries a
  `trialmark.guardrail` extension

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_protocol_without_guardrails_keeps_single_metric_bundle

## Requirement: Each guardrail carries a deterministic harm verdict
A `thresholdRule` threshold is a level of the metric, as the project already uses it, not an
effect size. Each guardrail estimate SHALL carry `extensions["trialmark.guardrail"]` recording
its harm rule `code`, `operator` and `threshold`, `alpha` (the numeric value of the protocol's
`analysis.alpha` probability string, which lies in 0.001 ≤ alpha ≤ 0.1), the treatment arm's
`conversions` and `users`, the one-sided (1 − alpha) Wilson score `bound`, and a `status` of
`ok`, `warning`, or `breached`. For `gt` and `gte` the bound is the Wilson lower bound L of
the treatment rate p = conversions / users, and the status is `breached` when L > threshold
(`gt`) or L ≥ threshold (`gte`). For `lt` and `lte` it is the Wilson upper bound U, and the
status is `breached` when U < threshold (`lt`) or U ≤ threshold (`lte`). An unbreached
guardrail is `warning` when p itself satisfies the rule's comparison and `ok` otherwise. The
bound SHALL be computed with z = Φ⁻¹(1 − alpha) using only arithmetic, `sqrt` and
`statistics.NormalDist.inv_cdf`, clamped to [0, 1], so it does not depend on the host libm;
alpha lies in 0.001 ≤ alpha ≤ 0.1, so z is finite. The bound SHALL be defined for zero
conversions and for conversions equal to users.

### Scenario: a clear breach
- **GIVEN** a rule `gt 0.005`, alpha 0.05, and 40 treatment conversions of 2000 users
- **WHEN** the guardrail verdict is computed
- **THEN** the status is `breached` and the recorded lower bound is greater than 0.005

→ test: app/backend/tests/test_guardrail_verdict.py::test_clear_breach_is_breached

### Scenario: above the threshold without enough evidence
- **GIVEN** a rule `gt 0.005`, alpha 0.05, and 2 treatment conversions of 200 users
- **WHEN** the guardrail verdict is computed
- **THEN** the status is `warning`, because p = 0.01 exceeds the threshold while the lower bound does not

→ test: app/backend/tests/test_guardrail_verdict.py::test_unproven_excess_is_warning

### Scenario: below the threshold
- **GIVEN** a rule `gt 0.005`, alpha 0.05, and 1 treatment conversion of 2000 users
- **WHEN** the guardrail verdict is computed
- **THEN** the status is `ok`

→ test: app/backend/tests/test_guardrail_verdict.py::test_rate_below_threshold_is_ok

### Scenario: zero conversions still have a defined bound
- **GIVEN** a rule `lt 0.3`, alpha 0.05, and 0 treatment conversions of 50 users
- **WHEN** the guardrail verdict is computed
- **THEN** the upper bound is finite and below 0.3, and the status is `breached`

→ test: app/backend/tests/test_guardrail_verdict.py::test_zero_conversions_have_a_defined_upper_bound

### Scenario: bounds agree with an independent Wilson implementation
- **GIVEN** cases (conversions, users, alpha) that include zero conversions, conversions equal to users, and the alpha endpoints 0.001 and 0.1
- **WHEN** the one-sided bounds are computed
- **THEN** each equals the matching bound of the two-sided (1 − 2·alpha) Wilson score interval from an
  independent reference within 1e-12

→ test: app/backend/tests/test_guardrail_verdict.py::test_wilson_bounds_match_independent_reference

### Scenario: a published verdict recomputes from the bundle alone
- **GIVEN** a published guardrail bundle
- **WHEN** each verdict is recomputed from its extension's counts, operator, threshold and alpha
- **THEN** the recomputed bound and status equal the recorded ones

→ test: app/backend/tests/test_guardrail_verdict.py::test_published_verdict_recomputes_from_bundle_values

## Requirement: Guardrail text is inside the privacy contract
Guardrail names, owners, metric ids and column names are protocol content and SHALL be scanned
like the primary metric's. The existing privacy contract already scans every bundle member and
rejects a recognizable email address. A guardrail name carrying a recognizable sensitive value
such as an email address SHALL make publication fail privacy verification.

### Scenario: an email address in a guardrail name blocks publication
- **GIVEN** a guardrail protocol whose guardrail `name` contains an email address
- **WHEN** `trialmark run` tries to publish the bundle
- **THEN** publication fails privacy verification and no bundle is published

→ test: app/backend/tests/test_guardrail_metrics_pipeline.py::test_email_in_guardrail_name_blocks_publication

## Requirement: Guardrails survive synthetic export and hold review
`examples/synthetic-guardrails/` SHALL be a runnable SIMULATED / MODELLED guardrail example
labelled `evidence_type: synthetic` and `partner_approved: false`.
`scripts/run_synthetic_export.py` over it SHALL export and strictly verify the bundle; with
`--modelled-hold-review` the recorded hold decision SHALL cite every analysis estimate, and
`review.md` SHALL list each guardrail's code, status, bound and threshold.
`scripts/verify_synthetic_export.py` SHALL accept that export and SHALL reject a regenerated
export whose `review.md` or `report.json` states a guardrail status different from the
bundle's.

### Scenario: the guardrail hold review cites every estimate
- **GIVEN** the guardrail example exported with `--modelled-hold-review`
- **WHEN** the decision bundle and `review.md` are read
- **THEN** the decision's `evidence.estimate_ids` equals the analysis run's `estimate_ids`, and `review.md`
  lists every guardrail with the bundle's status

→ test: app/backend/tests/test_synthetic_guardrail_export.py::test_hold_review_cites_every_estimate_and_lists_guardrails

### Scenario: a misstated guardrail status is rejected even with regenerated hashes
- **GIVEN** a guardrail export whose `review.md` changes one guardrail status and whose report hashes are
  regenerated
- **WHEN** `scripts/verify_synthetic_export.py` checks it
- **THEN** verification fails naming the guardrail

→ test: app/backend/tests/test_synthetic_guardrail_export.py::test_misstated_guardrail_status_is_rejected
