# ABX v0.1 schema catalog

This directory is the trusted offline JSON Schema Draft 2020-12 catalog for
ABX `0.1.x`. Each schema has an absolute `urn:evidenceos:abx:schema:0.1:*`
identifier. Verifiers resolve those identifiers only from their built-in
catalog; embedded bundle copies are archival evidence, not trust roots.

The catalog defines the manifest and every structured artifact in the v0.1
logical layout: frozen protocol, amendments, run, source snapshot, metric,
finding, estimate, decision record, and DSSE decision statement. The statement
schema accepts an empty signature list or closed `keyid` / `sig` entries.
Objects are closed by default, except for the standard DSSE envelope where
unknown fields remain forward-compatible. Extension data is allowed only under
explicit `extensions` objects with namespaced keys.

Schema admission of a signature entry proves syntax only. Base
`verify --policy strict` reports non-empty signatures as `not_checked`; only an
operator-supplied `--trust-policy` makes them mandatory and establishes signer,
workspace, policy, subject, time, revocation, and threshold trust. The current
`decide` writer owns no private keys and emits an empty list. Adding a signature
changes the decision member digest and therefore the enclosing bundle ID.

Schema validation covers local structure and formats. The bundle verifier must
separately enforce rules that require bytes or relationships, including:

- duplicate-key and non-I-JSON rejection before schema validation;
- manifest entry ordering and unique normalized paths;
- bundle and artifact digest/size verification;
- cross-artifact references and known required capabilities;
- protocol allocation and other cross-field domain invariants;
- privacy, secret and small-cell policy.

Golden cases live in `app/backend/tests/fixtures/abx/0.1`. `cases.json`
declares the expected schema verdict and the decisive validator location for
every invalid case.

The complete repository-local format contract is
`docs/specs/trialmark-abx-0.1.md`. Whole-archive valid and invalid fixtures,
including their stable verifier error codes, live in
`conformance/abx/0.1/corpus.json`.
