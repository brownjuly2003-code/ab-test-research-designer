# Detectable effect at achieved sample sizes

R1-04; optional ABX 0.1 kernel-extension evidence under ADR 0007. Existing
archives, base verdicts, numerical analyzer outputs and method profiles stay
unchanged. This is sensitivity under a normal approximation, not a new test,
an exact finite-sample guarantee, or evidence of statistical validity.

## Contract

Every newly materialized estimate SHALL carry `detectable_effect` in
`extensions["trialmark.stats-kernel"]`. Payload `version: "1"` contains:

- `basis`: `method: "binary_pooled_z_normal_approximation_v1"`,
  `sample_size_basis: "achieved"`, `sidedness: "two_sided"`,
  `scale: "absolute_risk_difference"`, `alpha`, `target_power`,
  `control_users`, `treatment_users`, `baseline_rate`, `baseline_source`.
- `increase` and `decrease`: explicit `direction`, `status: "attainable" |
  "unattainable"`, and `value`. Values are nonnegative absolute magnitudes
  on the proportion scale (0.01 means one percentage point), not relative lift.
  An unattainable direction SHALL have `value: null`, never the support limit.

Both directions are reported, independently of the observed effect or the
minimum worthwhile effect. This also handles zero worthwhile effects and
guardrail metrics without inventing a preferred direction. Each estimate uses
its own exact counts. Alpha and target power come from the frozen protocol;
the standalone materializer requires them explicitly, with alpha consistent
with the kernel result. No target-power default is invented.

An optional frozen protocol extension `trialmark.detectable-effect` has
`version: "1"` and `baselines: {"metric_id": 0.1}`. Every baseline is a finite
number in [0,1], bound to a declared metric. Unknown keys, versions or metric
IDs are rejected by the writer. A specified rate wins and is labelled
`baseline_source: "protocol"`; otherwise exact control conversions / users
is labelled `"observed_control"`. The frozen protocol digest already binds
this declaration. It is not an assertion that the protocol predates data.

For control/treatment sizes n0/n1, baseline p0 and signed effect d, set
p1 = p0 + d, p = (n0*p0+n1*p1)/(n0+n1),
s0² = p*(1-p)*(1/n0+1/n1), s1² = p0*(1-p0)/n0+p1*(1-p1)/n1.
Approximate power is P(|N(d/s0, s1/s0)| >= z(1-alpha/2)). The computation
uses stable normal tails, no continuity correction, and searches the admissible
directional range to absolute error below 1e-12. First check the range endpoint;
if it cannot reach target power, report unattainable. A zero-length range is
unattainable. At nondegenerate d=0 power equals alpha, so a target no greater
than alpha has MDE zero. At s0=0 power is zero; at s1=0 use the deterministic
critical-value comparison. Extreme small samples remain an approximation;
applicability-floor enforcement belongs to R1-05.

`diagnostics.power_achieved` remains **observed power**, computed from the
observed effect by the legacy analyzer. It is not target power, a replication
probability or independent evidence for an effect. Historical empirical
preflight output retains its existing contract; agreement on attainable cases
is a consistency check only. Verifier statistical replay does not yet recompute
MDE, and a replay pass must not be read as validating this extension.

## Executable scenarios

Tests: `app/backend/tests/test_detectable_effect.py`.

1. `test_every_estimate_has_directional_sensitivity`: new estimates include
   both directions and exact achieved sizes, including unequal allocation.
2. `test_protocol_baseline_wins_for_only_its_metric`: a MODELLED multi-metric
   run uses the declared baseline only for its metric; all estimates carry MDE.
3. `test_unattainable_is_not_reported_as_support_limit`: small n / boundary
   baseline yields null with unattainable status.
4. `test_detectable_effect_schema_rejects_invalid_payload`: typed schema
   enforces basis, direction, finite values and status/value consistency.
5. `test_invalid_protocol_baseline_is_rejected`: malformed declarations fail
   before persisting a run, without silently using the observed baseline.
6. `test_attainable_preflight_consistency`: existing preflight agreement is
   secondary to the independent oracle.
7. `scripts/run_statistical_oracle.py`, case `binary_detectable_effect`:
   statsmodels normal power plus SciPy root-finding checks both directions,
   unequal allocation and unreachable targets independently (tolerance 1e-10).

The existing conformance builder `--check` must preserve all 12 archives.
Focused gate, conformance, statistical oracle and full native gate close R1-04.
