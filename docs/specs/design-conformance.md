# Capability: A declared design must match the binary kernel

Scope: R1-01, ABX 0.1, under accepted [ADR 0007](../adr/0007-abx-format-evolution.md).
All new test inputs are MODELLED. The supported kernel contract is
`binary_pooled_z_newcombe_v1`: fixed horizon, one look, no multiplicity
adjustment and no variance reduction. This capability does not change formulas.

## Requirement: Refuse unsupported declarations before estimation

A schema-valid protocol SHALL receive a blocking, typed preflight finding for
each unsupported design dimension. Active multiplicity and variance-reduction
examples SHALL have valid, nonempty metric references; the multiplicity family
SHALL contain two members. Invalid references remain independently reported.

| Declaration | Finding | JSON pointer |
| --- | --- | --- |
| `group_sequential` or `always_valid` | `DESIGN_STOPPING_UNSUPPORTED` | `/analysis/stopping/mode` |
| `fixed_horizon` with more than one look | `DESIGN_LOOK_COUNT_UNSUPPORTED` | `/analysis/stopping/look_count` |
| `holm`, `benjamini_hochberg`, `dunnett` | `DESIGN_MULTIPLICITY_UNSUPPORTED` | `/analysis/multiplicity/method` |
| `cuped`, `stratification` | `DESIGN_VARIANCE_REDUCTION_UNSUPPORTED` | `/analysis/variance_reduction/method` |

An unsupported stopping mode produces one finding, not an additional complaint
about its look count. Multiple unsupported dimensions produce multiple findings.
A blocked pipeline run SHALL persist preflight evidence and produce no estimate
or proposed decision. The fixed-horizon control SHALL still produce an estimate.
The reserved converter SHALL retain the legacy design; conversion does not
authorize execution of that design in the binary kernel.

→ tests: `test_design_conformance.py::test_declared_design_matrix`,
`test_binary_aggregate_pipeline.py::test_pipeline_refuses_unsupported_stopping`,
`reserved/test_legacy_protocol_converter.py::test_interim_design_is_preserved_and_refused`

## Requirement: Report design conformance independently of the 0.1 base verdict

`verify_bundle` SHALL add `additional_checks.design_conformance` with `status`,
`reason` and `findings`. Each finding contains `code`, `json_pointer`, `message`.
The base `valid`, five base verdicts and `errors` retain their existing meaning.
`statistical_validity` remains `not_asserted`.

- `pass`: an intact analysis archive has the supported method profile and no
  unsupported declared design; `reason` is null and `findings` is empty.
- `fail`: that archive declares an unsupported design; `reason` is
  `unsupported_design`, with the same typed findings as preflight.
- `not_applicable`: a preflight run (`no_analysis`) or an analysis archive
  without a method profile (`method_profile_missing`). Neither means pass.
- `not_checked`: base verification failed (`base_verification_failed`). No
  design conclusion is drawn from an untrusted or malformed archive.

The conformance corpus SHALL add a re-sealed design-mismatch vector whose
base checks pass and whose design check fails. Existing corpus archive bytes,
expected base errors and exit codes SHALL remain unchanged.

→ tests: `test_design_conformance.py::test_resealed_design_matrix`,
`test_design_conformance.py::test_uncheckable_design_has_a_reason`,
`test_abx_conformance.py::test_abx_v0_1_archive_conformance_corpus`

## Requirement: Stronger CLI acceptance is explicit

Both `trialmark verify` and `trialmark-verify` SHALL accept
`--require-design-conformance`. Only when requested, the JSON SHALL include
`additional_policy` with `required_checks: ["design_conformance"]` and
`status: pass | fail`. The flag SHALL exit 0 only when the existing verification
passes and design conformance is `pass`; every other status exits 1. It SHALL
NOT change base `valid`. Existing `--policy strict` and trust policies retain
their semantics. Default verification retains its existing exit code.

→ test: `test_design_conformance.py::test_both_clis_apply_only_explicit_design_policy`
