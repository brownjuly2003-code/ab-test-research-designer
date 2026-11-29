# Capability: Review ABX evolution against the committed 0.1 contract

Status: R1-00 accepted by the owner, 2026-11-17. The decision is in
[ADR 0007](../adr/0007-abx-format-evolution.md); the current runtime contract
remains [ABX 0.1](trialmark-abx-0.1.md).

## Requirement: Every roadmap item has an explicit format boundary

The ADR SHALL classify every R1–R5 item in the November plan. A classification
SHALL identify optional evidence/output, new schemas/capabilities, changes to
closed contracts or verifier rules, or no format impact. Mixed items SHALL
separate the parts. An extension SHALL NOT disguise a mandatory method,
stopping, identity or approval rule that an older reader ignores.

### Scenario: The impact inventory covers the roadmap

- GIVEN the R1–R5 item IDs in the November plan
- WHEN the ADR table's item IDs are compared with that set
- THEN both sets are equal, with each ID appearing exactly once in the table

The ADR records the format impact of each item.

## Requirement: The review preserves the existing conformance corpus

This documentation slice SHALL NOT regenerate the committed 0.1 archives,
change their expected error sets or exit codes, or alter the schema catalog.

### Scenario: Every existing corpus vector keeps its verdict and bytes

- GIVEN `conformance/abx/0.1/corpus.json` and its committed archives
- WHEN the existing conformance test verifies the API and standalone CLI
- THEN archive SHA-256 values, base verdicts, exact error-code sets and CLI
  exit codes match the corpus

→ test: app/backend/tests/test_abx_conformance.py::test_abx_v0_1_archive_conformance_corpus

### Scenario: The published 0.1 verifier contract remains available

- GIVEN the 0.1 specification and standalone entry point
- WHEN their existing publication contract is checked
- THEN the format version, corpus reference and callable entry point remain

→ test: app/backend/tests/test_abx_conformance.py::test_abx_v0_1_publishes_spec_and_standalone_entry_point

## Future implementation scenarios

These are requirements for later slices, not tests delivered or passed here:

| Owner slice | Required scenario |
| --- | --- |
| R1-01 / R1-02 | A re-sealed mismatch fails the new check while preserving the 0.1 base result and default exit code; explicit policy fails separately. Test both CLIs. |
| R1-02 | Ambiguous or absent counts produce a reason; an operator-required replay cannot pass while unchecked. |
| R1-03 | Skipping an expected object reduces coverage without reducing scope; an empty scope has a reason. |
| R3-00 | Separate catalogs dispatch by explicit version; unknown required capabilities fail closed; both corpora retain their declared outcomes. |
| R4-01 / R4-02 | Missing principals never imply separation; invalid amendment chains get separate 0.1 findings and mandatory successor failures. |
| R4-04 | Adding a successor signature preserves its logical bundle ID; the existing 0.1 signature/identity contract is unchanged. |

Later implementation specs SHALL bind these scenarios to meaningful failing
tests before behavioral changes. Approval of this review does not mark those
scenarios implemented or authorize the later candidate stages.
