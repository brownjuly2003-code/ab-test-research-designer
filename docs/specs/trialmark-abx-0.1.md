# Trialmark ABX 0.1 format specification

- Status: repository-local normative specification
- Format version: `0.1.0`
- Filename suffix: `.tmk`
- Media type: `application/vnd.trialmark.bundle+zip`

The key words **MUST**, **MUST NOT**, **SHALL**, **SHALL NOT**, **SHOULD**, and
**MAY** are normative requirements. ABX is the internal format name; Trialmark
is the product and `.tmk` is the public archive suffix.

## Scope and normative sources

A conforming ABX 0.1 bundle is a ZIP transport containing one logical manifest
and the exact artifacts named by that manifest. Conformance requires all of the
following repository-local contracts:

- this versioned format specification;
- the trusted JSON Schema Draft 2020-12 catalog at
  `app/backend/app/evidence/contracts/schemas/abx/0.1/`;
- [bundle-container.md](bundle-container.md) for the complete ZIP transport
  rules and limits;
- [lineage-binding.md](lineage-binding.md) for content and cross-artifact
  binding rules; and
- [privacy-policy.md](privacy-policy.md) for content that MUST NOT leave the
  workspace.

The schemas define JSON shape. The capability specifications define checks that
cannot be expressed by JSON Schema. ADR 0004 records rationale but does not
weaken these requirements.

## JSON profile and identity

Every JSON member MUST be UTF-8 and I-JSON-compatible. Duplicate object keys,
NaN, Infinity, invalid Unicode, and non-UTC timestamps are rejected. UTC
timestamps use RFC 3339 form ending in `Z`. Structured artifacts MUST validate
against their `schema_id` in the built-in 0.1 catalog. A schema copied into an
archive is evidence only and MUST exactly match the trusted catalog; it is not
a trust root.

Canonical JSON means RFC 8785 JSON Canonicalization Scheme bytes. IDs use lower
case SHA-256 in the form `sha256:` followed by 64 hexadecimal digits.

`bundle_id` is SHA-256 over the canonical manifest core: the top-level manifest
with `bundle_id` and `signatures` removed. The 0.1 schema does not admit a
top-level `signatures` field, so a conforming 0.1 manifest removes only
`bundle_id` in practice. ZIP bytes, member order, compression level, timestamps,
and permitted platform metadata do not affect logical identity.

Each manifest entry binds the exact uncompressed member bytes through both
`size` and `digest`. `protocol_revision_id` separately binds the RFC 8785 bytes
of `protocol/protocol.json`. Query, metric, estimate, finding, decision, parent,
and runner bindings are defined in `lineage-binding.md`.

## Manifest and logical layout

The archive MUST contain exactly one root member named `manifest.json`. It MUST
validate against `urn:evidenceos:abx:schema:0.1:manifest` and declare:

- `abx_version` equal to `0.1.0`;
- its computed `bundle_id`;
- `created_at`, `protocol_revision_id`, and `run_id`;
- `hash_algorithm` equal to `sha256`;
- both known capabilities, `protocol-core` and `lineage-v1`; and
- a unique `entries` record for every other archive member.

Unknown required capabilities fail closed. `manifest.json` MUST NOT list itself.
No unlisted member and no listed-but-missing member is allowed. An entry records
`path`, `role`, `media_type`, `size`, `digest`, and, where required, `schema_id`.
The schema catalog is authoritative for the complete path patterns and closed
field sets; the fixed layout is summarized here:

| Role | Path | Schema/media rule |
| --- | --- | --- |
| `protocol` | `protocol/protocol.json` | protocol schema, JSON |
| `amendments` | `protocol/amendments.json` | amendments schema, JSON |
| `run` | `run/run.json` | run schema, JSON |
| `source` | `sources/<name>.json` | source schema, JSON |
| `metric` | `metrics/<name>.json` | metric schema, JSON |
| `method` | `methods/profile.json` | method-profile schema, JSON |
| `query` | `queries/<sha256>.sql` | `application/sql`, no schema ID |
| `finding` | `diagnostics/<name>.json` | finding schema, JSON |
| `estimate` | `estimates/<name>.json` | estimate schema, JSON |
| `decision` | `decision/decision.json` or `decision/statement.dsse.json` | decision or decision-statement schema |
| `report` | `rendered/report.html` | `text/html`, no schema ID |
| `schema` | `schemas/<name>.schema.json` | exact trusted-catalog copy |

A valid evidence bundle has exactly one protocol and one run document. It has at
most one method profile. Other cardinality and reference requirements follow
from the schemas and lineage verifier.

New kernel estimates carry optional directional sensitivity evidence in
`extensions["trialmark.stats-kernel"].detectable_effect`, as defined by the
[detectable-effect contract](detectable-effect.md). It records achieved sizes,
alpha, target power, baseline source and attainable/unattainable results on
the absolute risk-difference scale. Historical estimates may omit it.
`diagnostics.power_achieved` is legacy observed power, not the target power
used for sensitivity. These fields do not alter base validity or imply that
the verifier's statistical replay checks MDE.

## ZIP transport and resource limits

The verifier reads without extracting. Stored and Deflate members are accepted;
encryption and unsupported compression or flag semantics are rejected. The
physical local records, central directory, data descriptors, and classic or
Zip64 end records MUST be contiguous and mutually consistent. Archive comments,
entry comments, and unauthenticated extra fields are forbidden except for the
exact Zip64 size payload required by a Zip64 local record.

Paths MUST be normalized relative POSIX paths. Absolute, drive-qualified,
backslash, NUL, directory, empty, and dot-segment paths are unsafe. Exact
duplicates and Unicode-NFC-plus-casefold collisions are rejected. Central-only
platform metadata such as `external_attr` is ignored and MUST NOT be treated as
authenticated evidence by downstream consumers.

The fixed 0.1 limits are:

| Limit | Value |
| --- | ---: |
| Total ZIP members, including `manifest.json` | 512 |
| Uncompressed bytes per member | 16 MiB |
| Total uncompressed bytes | 64 MiB |
| Maximum expansion ratio for a non-empty member | 100:1 |

Because `manifest.json` counts toward the transport limit, a physical archive
can contain at most 511 listed artifacts even though the manifest schema alone
permits 512 entry records.

## Verification result

Verification proceeds fail-closed through transport preflight, manifest parsing
and schema validation, manifest identity and membership checks, member byte and
schema checks, privacy checks, and cross-artifact reference and lineage checks.
Checks that cannot safely run after an earlier failure remain `not_checked`.

The standalone verifier emits one JSON object with these stable top-level
members: `archive`, `valid`, `abx_version`, `bundle_id`, `run_id`, `verdicts`,
`errors`, `statement`, `unbound_bindings`, `additional_checks`, and `coverage`.
The base conformance dimensions
are `integrity`, `schema_conformance`, `reference_integrity`, `lineage`, and
`privacy_policy`. `valid` is true only when all five are `pass`.

`signature` and `statistical_validity` are explicit non-base verdicts. An
unsigned decision reports `signature: not_present`; a signature without an
operator trust policy reports `not_checked`. Base verification reports
`statistical_validity: not_asserted`. Neither value silently upgrades the five
base dimensions.

`coverage` reports `checked`, `in_scope`, named gaps, an empty-scope reason and
scope availability for every verdict dimension and additional check. Its
inventory is independent of the check walks; a skipped member does not reduce
the denominator. A completed check counts even if it rejects the object.
The [coverage contract](verification-coverage.md) defines the counted units and
the limits of this claim. These counts do not alter the base verdict.

Every error has `code`, `dimension`, and `message`, plus `path` when a member or
JSON location is known. Errors are sorted by dimension, path, and code. Clients
MUST branch on `code`, not on the human-readable `message`. Codes named by this
specification, its linked 0.1 capability specifications, or the 0.1 corpus are
stable for the 0.1 line. A verifier MAY add another error for an independently
detected violation; consumers MUST fail closed on unknown codes.

Representative stable codes include:

| Code | Dimension and meaning |
| --- | --- |
| `invalid_archive` | integrity; input is not a readable ZIP |
| `unsafe_member_path` | integrity; a member path is unsafe |
| `unlisted_member` | integrity; a member is absent from the manifest |
| `digest_mismatch` | integrity; exact member bytes do not match |
| `bundle_id_mismatch` | integrity; manifest identity does not match |
| `manifest_schema` | schema conformance; manifest violates its schema |
| `manifest_run_id` | reference integrity; manifest and run disagree |
| `lineage/unbound_reference` | lineage; claimed evidence is not content-bound |
| `sensitive_value` | privacy policy; forbidden sensitive content was found |

## Standalone verifier

An installed wheel exposes the dedicated offline entry point:

```text
trialmark-verify path/to/bundle.tmk
```

It imports no application configuration, database, repository, query engine, or
network client. It writes the verification object as JSON to stdout and uses:

- exit `0` when base ABX verification is valid;
- exit `1` when verification completed with a structured rejection; and
- exit `2` for command-line usage errors.

Missing, malformed, and corrupt archive inputs are structured verification
results rather than configuration lookups. `trialmark verify` uses the same
verification engine and remains the product CLI route for optional trust-policy
evaluation.

Both entry points accept `--require-design-conformance`. The additive
`additional_checks.design_conformance` result compares the declared stopping,
look count, multiplicity and variance reduction with the admitted binary method.
The default base verdict and exit code are unchanged. With the flag, exit `0`
requires both base verification and design conformance to pass; missing method
profiles and preflight-only archives do not satisfy that policy. The JSON adds
`additional_policy` without rewriting `valid` or base errors. See
[design conformance](design-conformance.md) for statuses and typed findings.

Both entry points also accept `--require-statistical-replay`. The additive
`additional_checks.statistical_replay` result recomputes binary effect, interval
and p-value from exact bound aggregates, or uniquely recovered historical counts.
It preserves base validity and default exit codes; the explicit flag requires
replay `pass` and composes with the design flag. Tolerances come from the local
method contract. See [statistical replay](statistical-replay.md) for applicability,
bounded count recovery and the limits of what a pass proves.

The additive `additional_checks.method_applicability` result recomputes the
declared minimum sample and expected-count floors for achieved binary samples.
It verifies any supplied applicability mark and reports unavailable evidence
explicitly. An outside-range result does not change the base verdict or default
exit code. Planned violations block preflight when frozen planning inputs are
provided. See [method applicability](method-applicability.md) for the inputs,
pooled expected-count definition, boundary rules and coverage limits.

## Conformance corpus

The static corpus manifest is
`conformance/abx/0.1/corpus.json`. `schema_version` versions the corpus manifest;
`abx_version` names the format under test. Each case fixes a relative archive
path, archive SHA-256, expected validity, exact unique set of stable error codes,
and expected standalone-verifier exit code.

The corpus contains the original valid archive and isolated invalid mutations for member
digest, manifest identity, manifest schema, manifest/run binding, an unlisted
member, and an unsafe path. These are conformance fixtures derived from a local
ASOS aggregate example; they are not a claim of third-party certification.
The additional MODELLED `additional/design-mismatch.tmk` vector is re-sealed:
its base verdict passes while its design-conformance check fails. The original
seven archive bytes and their base expectations are preserved.

Regenerate or verify the deterministic bytes with:

```text
python scripts/build_abx_conformance.py
python scripts/build_abx_conformance.py --check
python -m pytest app/backend/tests/test_abx_conformance.py -q
```

Changing an archive, expected code, or exit contract requires an intentional
corpus manifest update. A verifier conforms to this corpus only when every valid
case passes and every invalid case returns exactly its declared unique code set.

## Compatibility and trust boundary

This verifier accepts exactly `0.1.0`. Future compatible versions require an
explicit schema catalog, specification, and corpus update; an unknown required
capability is never assumed safe. The archive proves tamper evidence, schema
conformance, policy scanning, and the lineage claims actually checked. It does
not prove source truth, causal validity, trusted authorship, non-withholding, or
statistical validity. Signature trust is a separate policy evaluation and is
never inferred from signature syntax alone.
