# ADR 0007: ABX evolution without changing the 0.1 base verdict

- Status: Accepted by the owner on 2026-11-17 (November decisions 3 and 8).
- Date: 2026-11-17
- Scope: R1-00; format impact of all 24 items in R1–R5.
- Baseline inspected: `639d55be`; R1-00 is a documentation-only decision.

## Context

The proposed extensions cover design
conformance, statistical replay, methods and decision governance. Some fit an
existing extension point; others change what an archive means or which archives
pass verification. They must not be treated as interchangeable additions.

The current code establishes these boundaries:

- `abx/_core.py` accepts version `0.1.0`, recognizes `protocol-core` and
  `lineage-v1`, and defines five base dimensions. `lineage.py::_base_result`
  separately reports signature state and `statistical_validity: not_asserted`.
- `common.schema.json#/$defs/extensions` permits namespaced properties. Protocol,
  run, estimate and manifest documents have this extension point; the method
  profile does not. Extensions remain subject to integrity and privacy checks.
- `method-profile.schema.json` closes its objects and fixes the method ID,
  version, risk-difference estimands, fixed horizon, sidedness, floors and
  rounding contract. It cannot describe another method without a schema change.
- `estimate.schema.json` closes the top-level object but its `effect_measure`
  is a patterned string, not a risk-difference constant. The restriction is in
  the typed producer, `stats_kernel_abx.py::_StatsKernelAbxEstimateCore`, and
  kernel models.
  Widening that JSON string alone therefore does not admit a new method.
- Manifest artifact roles are an enumeration. An optional extension is not
  permission to add a role or an unknown required capability. The verifier uses
  trusted local schemas, not schema snapshots supplied by an archive.
- `lineage.py::_check_metric_definitions` currently checks amendment
  cardinality and protocol identity, but not the revision chain. Adding chain
  rejection to the existing base walk would change the 0.1 verdict too.

Paths above are under `app/backend/app/evidence/`; schemas are under
`contracts/schemas/abx/0.1/`.

[ADR 0004](0004-abx-container-and-integrity.md#compatibility) reserves structural
breaks for major versions, whereas [ADR 0006](0006-abx-format-identifiers.md)
allows a breaking 0.2. This decision resolves the conflict explicitly and
amends ADR 0004's compatibility rule; ADR 0006's naming decision remains.

## Compatibility rule

1. **Retain the 0.1 base contract.** Existing archive bytes, bundle IDs, five
   base dimensions, stable base errors and default exit codes stay unchanged
   by the planned new checks. This is not a commitment to preserve security
   defects: a safety correction needs its own documented compatibility review.
2. **Report new checks separately in 0.1.** Design conformance, statistical
   replay, applicability and later governance checks get distinct result fields.
   Their findings must not enter the existing base `errors` collection, whose
   consumers fail closed on unknown codes. An additive result section carries
   the new findings, scope counts and reasons. Exact keys and codes belong to
   each capability spec; adding a result field does not change archive bytes.
3. **Make stricter acceptance explicit.** A new opt-in CLI policy may return a
   non-zero code for failed additional checks while preserving the base `valid`
   value. Its JSON reports the policy and its separate outcome. A required check
   that is `not_checked`, `not_applicable` or `not_checkable` cannot count as a
   policy pass; the capability spec fixes its non-zero outcome before coding.
   Existing `--policy strict` and trust-policy semantics must not silently grow.
   Both the main CLI and standalone verifier need explicit contract tests.
4. **Keep writer admission distinct.** New runs may refuse an unsupported
   declared design at preflight without retroactively invalidating an old
   archive. R1-05 blocking versus warning still needs owner decision 6.
5. **Use existing extension points for optional evidence.** Exact counts, MDE
   basis and requester declarations can live in a namespaced extension with a
   documented payload version. Missing historical evidence yields a reason,
   never an invented value or a passing check. Newly packed content gets new
   digests; already committed archives are not silently regenerated.
6. **Use a successor for new mandatory meaning.** New methods, typed effect
   contracts, mandatory capabilities and changed base rules need a separate
   trusted catalog and corpus. Under the amendment to ADR 0004, a
   pre-1.0 minor release may break structure with explicit migration guidance
   while retaining a version-dispatched 0.1 reader. From 1.0 onward, a major
   release is required. No reader infers support from a version number alone.

The successor is provisionally 0.2, opened in R3-00 and kept draft through R3
and R4-04; it freezes before R5-01. Design conformance and replay become base
requirements with applicability defined by each admitted method. Detached
signatures join that revision. Splitting signatures into a later revision is
the fallback if the owner chooses it. Q6 variant B is a separate decision:
the default remains ADR 0006's `abx` naming, with the 0.1 namespace frozen.
Accepting this ADR does not authorize R3–R5 or a namespace migration.

Statistical replay proves consistency with the presented aggregates, not their
truth or causal validity. `statistical_validity` stays `not_asserted`. A new
policy outcome must not upgrade that claim or imply trusted authorship.

## Impact inventory

Classes: **A** = optional namespaced evidence or additive verifier output;
**B** = new schema or capability; **C** = changed closed contract or existing
verifier rule. **None** means no archive or verifier contract change. Multiple
classes separate the parts of an item; they are not alternatives left undecided.

| Item | Class | Placement and compatibility boundary |
| --- | --- | --- |
| R1-00 Format review | None | This ADR and acceptance spec; no runtime change. |
| R1-01 Design conformance | A | New preflight refusal and separate 0.1 result. Making it a base rule is C in the successor. Keep the legacy converter's declared design truthful. |
| R1-02 Statistical replay | A | Exact counts in the kernel extension; separate replay result. Historical count recovery requires a unique aggregate-digest match. Base replay is C in the successor. |
| R1-03 Coverage denominator | A | Result-only counts and named gaps; derive scope independently of executed checks. No change to base truth conditions. |
| R1-04 Detectable effect | A | Optional kernel-extension payload for value/status and full basis. Extend the typed writer, not the closed estimate's top-level fields or method profile. |
| R1-05 Applicability floors | A | Preflight rule, run evidence and separate recomputed result. Existing method constants remain unchanged; writer block/warn policy is decision 6. A new base rejection would be C. |
| R2-01 Calibration battery | None; B later | Command and external report first, no format change. A normative bundled calibration artifact needs R3-00's schema/capability. |
| R2-02 Per-look minimum | None | Derivation report only. Enforcement and its method contract enter R3-04. A legacy guard needs separate numerical-core ratification. |
| R2-03 External references | None | Oracle fixtures and source inventory; no archive change. Numeric changes found by the oracle require their own decision. |
| R3-00 Successor revision | B + C | Separate catalog/corpus, explicit version dispatch, generalized profiles and new base dimensions; preserve the 0.1 reader. |
| R3-01 Method admission | B | Build/admission capability binds five evidence pieces and their digests. Method-profile changes belong to R3-00, not a new 0.1 extension. |
| R3-02 Moments profile | B + C | New source profile, privacy rules and typed contracts in the successor; no raw rows in archives. |
| R3-03 Welch, ratio, CUPED | B + C | Three separately admitted methods and effect contracts in the successor. Do not widen the 0.1 method constants. |
| R3-04 Sequential stopping | B + C | Look-history schema/capability, schedule and floor contracts, replay per look and changed design admission; successor only. |
| R4-01 Separation of principals | A; C in successor | Optional requester evidence in the 0.1 run and separation policy in protocol extensions. The closed `approval_policy` cannot gain a field. Report separately in 0.1; typed fields/enforcement in the successor. Decision 9 governs opt-in. |
| R4-02 Amendments | A + C | Writer can use the existing amendment schema. New chain/timing diagnostics are A; making them base reference failures is C. Keep them advisory/opt-in in 0.1 and mandatory in the successor. |
| R4-03 Verification summary | B | Standalone report schema/capability; do not add a manifest role or modify its subject archive. An unsigned report is not a signed identity attestation. Candidate authorization remains separate. |
| R4-04 Detached signatures | B + C | New signature placement and hashing/identity rules in the successor. Do not reinterpret 0.1 signing or add unlisted members there. Q6 migration requires separate approval. |
| R4-05 Approval quorum | B + C | New proposal/workflow capability plus verdict-aware signature and frozen-policy binding. Existing threshold cryptography alone is insufficient. New mandatory semantics belong to the successor; candidate authorization remains separate. |
| R4-06 Presets and precision | B + C | Frozen decision/stopping contract and calibrated admission in the successor. Extension metadata cannot make a new stopping rule optional. |
| R4-07 Risk-aware rule | B + C | New multi-metric decision/sizing capability, declared margins and guarantee contract in the successor. Preserve legacy formulas without separate ratification. |
| R5-01 Second verifier | None | Independent reader of the frozen successor and explicit 0.1 support matrix. Unsupported dimensions report `not_implemented`. No schema change to make implementations agree. |
| R5-02 GrowthBook import | B + A; C for moments | Versioned importer capability and optional provenance evidence for exact binary counts. Refuse an import that needs fabricated freeze/source claims; a representational gap requires the successor. Means/ratios depend on R3-02. |
| R5-03 Historical design | B | Versioned `design-calibration` artifact in the successor; external report before that. Pipeline/configuration digests, seeds and labelled history; decision 11 remains open. |

Two implications refine the roadmap. R4-02's “vectors fail” must name the
additional policy outcome for 0.1, not silently redefine its base verdict.
R4-05 can begin workflow design after R4-01, but mandatory archive semantics
also depend on R3-00. A generic `report` member cannot stand in for a new
required, machine-checked capability.

## Acceptance and approval boundary

The [capability spec](../specs/abx-format-evolution.md) binds current corpus
preservation to existing tests and lists future scenarios without claiming
they are implemented.
