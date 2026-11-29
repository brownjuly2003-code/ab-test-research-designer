# Capability: Enforce the binary method's declared applicability floors

R1-05; owner decision 6: block planned violations at preflight, retain achieved
estimates with an explicit out-of-range mark. Only MODELLED/SYNTHETIC cases are
added. Existing 0.1 archives and base verifier verdicts retain their meaning.

## Planned inputs

An optional frozen protocol extension declares per-metric planning inputs:

```json
{"trialmark.applicability":{"version":"1","metrics":{
  "conversion":{"control_users":50,"treatment_users":50,"baseline_rate":0.1}
}}}
```

Sizes are positive safe integers; the baseline is a finite probability. Unknown
metrics, unknown fields, missing inputs and unsupported versions produce typed
blocking `APPLICABILITY_PLAN_INVALID` findings. The extension can cover a subset
of declared metrics. An absent extension or omitted metric means planning inputs
were not supplied; it does not assert that the floors passed. There is no use of
observed data to fill a missing planned value. These inputs do not change the
MDE baseline or legacy sizing formulas.

For every supplied metric, preflight checks both sizes against 30 and all four
null expected counts, `n_arm * p` and `n_arm * (1-p)`, against 5, using the
declared common baseline. Violations yield blocking `APPLICABILITY_N_BELOW_MIN`
or `APPLICABILITY_EXPECTED_COUNT_BELOW_MIN` findings. Equality passes. Exact
rational arithmetic on decimal probabilities prevents boundary rounding and
does not depend on the caller's decimal context.

## Achieved evidence

Every new estimate, including each guardrail, carries a versioned `applicability`
object in `extensions["trialmark.stats-kernel"]`. It states the achieved basis,
the fixed floors, both achieved sizes, pooled conversions and total, all four
expected counts, separate floor booleans, and `within_range|outside_range`.

The pooled rate is `(x_control+x_treatment)/(n_control+n_treatment)`. Floor
comparisons use integer cross-products before any display rounding. Both success
and failure cells count, including zero/all-conversion cases and unequal sizes.
The estimate is retained when outside the range; this mark does not certify
finite-sample validity or change its statistical values or decision rule.

## Offline verification

`additional_checks.method_applicability` independently recomputes the achieved
floors from digest-bound exact counts (or unique bounded historical recovery),
using the method profile's supported 0.1 constants. It does not trust stored
floor booleans, supplied limits or rounded arm rates. A supplied payload must
match the recomputed object, with explicit findings for malformed/mismatched
evidence. An omitted historical payload can still be recomputed.

Per-estimate records carry the count source and recomputed result. Violated
floors or mismatched evidence yield `fail`; a complete in-range check yields
`pass`. Missing profiles, unsupported methods/versions, and unavailable counts
yield `not_applicable` with a reason, never an inferred pass. In particular,
`valid/asos.tmk` lacks a method profile and reports `method_profile_missing`.
The dimension's coverage denominator is inventoried from manifest estimates,
independently of the checking walk. Both ZIP and logical transports expose it.
The existing base `valid`, default exit codes and statistical replay stay unchanged.

## Scenarios bound to tests

`app/backend/tests/test_method_applicability.py` covers:

- Planned boundaries 29/30 users and expected counts 4/5; failure-cell and
  unequal-allocation cases; malformed declarations; absent planning evidence.
- Blocked pipeline runs with no estimates; every achieved estimate marked.
- Achieved boundaries, exact pooled counts, zero/all events and asymmetric arms.
- Re-sealed forged marks/limits/counts, missing payload, historical count recovery,
  unsupported evidence, both verifier transports and explicit ASOS limitation.
- Coverage scope surviving a skipped estimate and an empty scope reason.

The focused gate, conformance corpus, independent statistical oracle, type/lint
checks and full native gate verify the surrounding contracts. The historical
corpus builder projects away only later optional fields to preserve archive bytes.
