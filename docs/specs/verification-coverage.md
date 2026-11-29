# Verification coverage (R1-03)

Status: implemented.
Additive ABX 0.1 verifier output under
[ADR 0007](../adr/0007-abx-format-evolution.md); no archive change.

## Contract

Both transports and both verifier CLIs SHALL emit `coverage`, keyed by every
base verdict dimension, `signature`, `statistical_validity`,
`design_conformance` and `statistical_replay`. Each entry has integer `checked`
and `in_scope`, sorted `gaps` (`path`, `reason`), `empty_reason` (null unless
the scope is empty), and `scope_status` (`complete` or `unavailable`).
`checked + len(gaps) == in_scope`. A completed check counts even when it fails;
an unavailable or skipped check does not. Counts are objects, not assertions.
Coverage does not change `valid`, errors, policies or exit codes.

The inventory SHALL be derived from the validated manifest and a separate
bounded read of its protocol, before the verification walks. Missing members
stay in scope. Invalid/unreadable manifests SHALL report unavailable scope,
not claim that an empty archive was fully checked. If the protocol cannot be
read, reference/lineage scope is unavailable; known manifest objects remain.

| Dimension | Unit |
| --- | --- |
| integrity | Manifest identity and each listed member's size/digest. Transport safety still contributes to the verdict, not an extra counted object. |
| schema_conformance | Manifest and every listed member: encoding, plus trusted schema/JSON checks where applicable. |
| privacy_policy | Manifest and every listed member scanned; DSSE includes the decoded statement. |
| reference_integrity | Protocol/run context, source/metric identifiers, query, method, amendment, estimate, finding and decision references; each protocol metric reference is a separate JSON pointer. |
| lineage | Protocol/run binding, queries, method, embedded metric definitions, protocol metric references, estimates, findings and decisions. An absent embedded definition is a gap even when legacy base verification passes. |
| signature | Each manifest-listed DSSE decision envelope's trust-policy evaluation, including an unsigned envelope. Syntax alone does not count. |
| statistical_validity | Each protocol; always unchecked, because the verifier makes no validity claim. |
| design_conformance | Each protocol's declared design, only when the analysis/method is applicable. |
| statistical_replay | Each manifest-listed estimate; unavailable counts/methods remain named gaps. |

Paths identify archive members, or append `/metrics/<group>/<index>` for a
protocol reference. Scope counts unique paths. Empty scope reasons distinguish
no matching manifest objects from an unavailable manifest. Unknown scope must
not be interpreted as complete coverage. A full count proves only the checks
listed here; it proves neither source truth nor exhaustive semantic validation.

## Acceptance

- `test_evidence_verification_coverage.py::test_corpus_counts_and_transport_parity`:
  committed ASOS counts and both transports agree; every dimension is present.
- `test_evidence_verification_coverage.py::test_skipped_estimate_keeps_denominator`:
  remove one estimate from the reference walk; scope stays fixed and its path
  is an unchecked gap.
- `test_evidence_verification_coverage.py::test_empty_and_unavailable_scopes`:
  absent signature scope and unreadable manifest have explicit reasons.
- `test_evidence_verification_coverage.py::test_both_clis_emit_coverage`:
  JSON includes coverage without new flags or changed acceptance.
- Additional tests cover missing members, legacy unbound definitions,
  replay unavailability, trust-policy evaluation, and early rejection.
- `test_abx_conformance.py`: all committed archive hashes, base errors and exit
  codes stay unchanged.
