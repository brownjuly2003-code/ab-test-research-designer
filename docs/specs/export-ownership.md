# Capability: Export ownership for the synthetic export

<!-- Durable spec: it outlives the run. One capability per file; MyFlow injects the requirements a task
     references into the WorkOrder and the review pack. Format is OpenSpec-compatible. -->

Scope: `scripts/run_synthetic_export.py`, `scripts/verify_synthetic_export.py` and
`scripts/prepare_synthetic_delivery.py`, for both constructed examples (`synthetic` and
`synthetic-guardrails`) and both export modes (analysis only and `--modelled-hold-review`).
All example data and owners are SIMULATED / MODELLED. The export owner is a declaration in the
unsigned `report.json` and, in hold mode, in `review.md`. Verification checks its grammar and
that the two files agree. It does not authenticate the owner: whoever recomputes the digests
can declare another consistent owner. The owner is not written into `synthetic.tmk` or
`decision.tmk`. It is not written into `openlineage.json` or `ro-crate-metadata.json` either;
those stay byte-identical to the mappings of the verified bundle. This capability does not
change the metric-level `owner_ref`, the ABX format or `trialmark verify`, and it is not a
platform delivery contract. A link to a full experiment decision and platform delivery stay
unselected.

## Requirement: An export may declare its owner
`scripts/run_synthetic_export.py` SHALL accept `--export-owner <owner>`. `<owner>` SHALL match
the ABX `actorRef` grammar `^[A-Za-z][A-Za-z0-9_.-]{0,127}$` (`actorRef` in
`common.schema.json`), which allows 1 to 128 characters. With a valid owner, `report.json`
SHALL carry a top-level `export_owner` string equal to `<owner>`, in both export modes. An
owner outside the grammar, an empty value included, SHALL fail before the output directory is
created: exit 1, a JSON result with `valid: false`, and an error that quotes the rejected
value. An empty value SHALL NOT produce an ownerless export.

### Scenario: an analysis export records the declared owner
- **GIVEN** the `synthetic` example
- **WHEN** it is exported without `--modelled-hold-review` and with `--export-owner simulation-export-owner`
- **THEN** `report.json` has `export_owner` equal to `simulation-export-owner`, and
  `scripts/verify_synthetic_export.py` exits 0 and reports the same `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_analysis_export_records_the_declared_owner

### Scenario: an owner outside the grammar is refused before any output
- **GIVEN** the owners `1-team`, `team owner`, an empty string and a string of 129 letters
- **WHEN** each is passed to `--export-owner`
- **THEN** each export exits 1 with `valid: false` and an error that quotes the value, and the output
  directory does not exist

→ test: app/backend/tests/test_synthetic_export_owner.py::test_owner_outside_the_grammar_is_refused_before_any_output

## Requirement: An export without an owner is unchanged
Without `--export-owner`, `report.json` SHALL carry only the keys it carried before this
capability (`valid`, `evidence_kind`, `scope`, `artifacts`, and optionally `review` and
`guardrails`). In hold mode, `review.md` SHALL carry no owner line and SHALL equal the
rendering the exporter produced before this capability for the same review and guardrails.
Such an export SHALL pass every verifier check that applied before this capability. The
verifier result SHALL add `export_owner` with the value `null`, and its other keys SHALL be
unchanged.

### Scenario: an ownerless hold export keeps its report and review
- **GIVEN** each example exported with `--modelled-hold-review` and no owner
- **WHEN** `report.json`, `review.md` and the verifier result are read
- **THEN** `report.json` has no `export_owner` key, `review.md` has no owner line and equals the rendering
  produced before this capability, and the verifier result's `export_owner` is `null`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_ownerless_hold_export_keeps_its_report_and_review

## Requirement: The hold review names the declared owner
An owner line is a line of `review.md` that starts with `Export owner:`. With
`--modelled-hold-review` and `--export-owner <owner>`, `review.md` SHALL contain exactly one
owner line. It SHALL read `Export owner: `, then `<owner>` in backticks, then
`, declared in the unsigned `, then `report.json` in backticks, then a full stop. For
`simulation-export-owner` the line is
``Export owner: `simulation-export-owner`, declared in the unsigned `report.json`.``
The line SHALL come after the verdict paragraph and its blank line, and one blank line and the
`- [Analysis](synthetic.tmk)` line SHALL follow it. Apart from the owner line and the blank
line after it, `review.md` SHALL equal the ownerless rendering for the same review and
guardrails. This holds for both examples. Without `--modelled-hold-review` there is no
`review.md`, and the owner is declared in `report.json` only.

### Scenario: each hold review carries exactly one owner line
- **GIVEN** each example exported with `--modelled-hold-review --export-owner simulation-export-owner`
- **WHEN** `review.md` is read
- **THEN** it has exactly one owner line; the line is the one for `simulation-export-owner` and comes
  directly after the verdict paragraph and its blank line; without that line and the blank line after it,
  the file equals the ownerless rendering; and the export verifies

→ test: app/backend/tests/test_synthetic_export_owner.py::test_each_hold_review_carries_exactly_one_owner_line

## Requirement: The verifier checks a declared owner
`scripts/verify_synthetic_export.py` SHALL accept a present `export_owner` only as a string in
the `actorRef` grammar. It SHALL reject `null`, a non-string and a string outside the grammar,
with an error that names `export_owner`. In hold mode it SHALL reject `review.md` when its
owner lines disagree with `report.json`: when the report declares an owner and `review.md` has
no owner line, more than one, or a line for a different owner; and when the report declares no
owner and `review.md` has any owner line. The rejection SHALL also hold when the `review.md`
digest in `report.json` has been recomputed. Its error SHALL name both `review.md` and
`export_owner`. The verifier result SHALL carry `export_owner`: the declared owner, or `null`
when the report declares none.

### Scenario: a malformed owner in the report is rejected
- **GIVEN** an export whose `report.json` `export_owner` is set to `null`, to the number 7, or to `team owner`
- **WHEN** it is verified
- **THEN** verification exits 1 and the error names `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_malformed_owner_in_the_report_is_rejected

### Scenario: a report owner that disagrees with review.md is rejected
- **GIVEN** a hold export of each example made with `--export-owner simulation-export-owner`, whose
  `report.json` `export_owner` is then changed to `other-owner`
- **WHEN** it is verified
- **THEN** verification exits 1 and the error names `review.md` and `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_report_owner_that_disagrees_with_review_is_rejected

### Scenario: a removed or repeated owner line is rejected even with a recomputed digest
- **GIVEN** a hold export of each example made with `--export-owner simulation-export-owner`, whose
  `review.md` owner line is removed or repeated and whose `review.md` digest in `report.json` is recomputed
- **WHEN** it is verified
- **THEN** verification exits 1 and the error names `review.md` and `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_removed_or_repeated_owner_line_is_rejected_with_a_recomputed_digest

### Scenario: an owner line added to an ownerless review is rejected even with a recomputed digest
- **GIVEN** an ownerless hold export of each example, whose `review.md` gains the owner line for
  `simulation-export-owner` and whose `review.md` digest in `report.json` is recomputed
- **WHEN** it is verified
- **THEN** verification exits 1 and the error names `review.md` and `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_owner_line_added_to_an_ownerless_review_is_rejected_with_a_recomputed_digest

## Requirement: A recipient can require an owner
`scripts/verify_synthetic_export.py --require-export-owner <directory>` SHALL reject an export
whose `report.json` declares no owner, with exit 1 and an error that names `export_owner`.
Without the flag, an ownerless export SHALL verify as the requirement "An export without an
owner is unchanged" describes.

### Scenario: an ownerless export fails when an owner is required
- **GIVEN** an export without an owner
- **WHEN** it is verified with `--require-export-owner`
- **THEN** verification exits 1 and the error names `export_owner`

→ test: app/backend/tests/test_synthetic_export_owner.py::test_ownerless_export_fails_when_an_owner_is_required

### Scenario: a declared owner satisfies the requirement
- **GIVEN** an export made with `--export-owner simulation-export-owner`
- **WHEN** it is verified with `--require-export-owner`
- **THEN** verification exits 0 and reports that owner

→ test: app/backend/tests/test_synthetic_export_owner.py::test_declared_owner_satisfies_the_requirement

## Requirement: A delivery keeps the owner
`scripts/prepare_synthetic_delivery.py` SHALL copy an owned export's `report.json` byte for
byte, so the delivered directory declares the same owner. Its printed result SHALL carry the
same `export_owner`. The delivered directory SHALL verify, also with `--require-export-owner`.

### Scenario: the delivered copy declares the same owner
- **GIVEN** a hold export of the `synthetic` example made with `--export-owner simulation-export-owner`
- **WHEN** `scripts/prepare_synthetic_delivery.py` copies it to a new directory, and the copy is verified
  with `--require-export-owner`
- **THEN** the delivered `report.json` bytes equal the source's; the delivery result and the verification
  result both report `export_owner` `simulation-export-owner`; and verification exits 0

→ test: app/backend/tests/test_synthetic_export_owner.py::test_delivered_copy_declares_the_same_owner
