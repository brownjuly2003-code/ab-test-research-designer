# Capability proposal: Per-look minimum for sequential reads (R2-02)

Status: approved by the owner on 2026-11-17, all three decisions as recommended
(see "Owner decisions"): the three-point heavy-tail grid with balanced/unequal
floors and one segment per night capped at 10 hours; the targeted legacy guard;
the fixed-horizon subject included. Implementation is next. No floor has been
derived or confirmed. This proposal changes no production code, approved R2-01 parameter,
manifest or evidence. R3-04 consumes the OBF result; a legacy guard requires the
separate behavioural ratification in November owner decision 2.

## Proposed decision

| Parameter | Proposed value |
| --- | --- |
| Subjects | Production OBF boundary crossing and production plug-in mSPRT; optional production fixed-horizon significance at K=1 (owner decision 3 below) |
| Floor unit | Cumulative users in the smaller arm at a scheduled read |
| Floor granularity | `F[subject,class,band]`, with balanced (50/50) and unequal (20/80) derivation bands; maximum across the class's distributions and schedules within each band |
| Rare-conversion event unit | Expected conversions per arm at the frozen null baseline; actual conversions reported separately |
| Calibration scope | Two-sided type I error at zero effect; mSPRT noncoverage of zero also recorded; no nonzero-effect coverage claim |
| Statistical rule | R2-01 unchanged: alpha 0.05, margin 0.005, null bound 0.055, detectable ceiling 0.060, target power 0.90, Holm error 0.05 per family |
| Candidate-floor buffer | In derivation, every qualifying cell must PASS and have observed violation rate at most 0.0540: a 0.0010 absolute buffer below 0.055 |
| Tiers | Smoke 200, quick 10,000, standard 100,000 trajectories per scenario; only standard may establish this floor |
| Derivation / confirmation roots | 20261119 / reserved 20261118 |
| Inventory per seed | Base: 84 design points × 2 subjects = 168 scenarios / 252 hypotheses; with optional fixed horizon: 196 scenarios / 280 hypotheses, families 84/84/84/28 |
| Runtime budget | Owner approved overnight runs only. Controller proposal for decision 1: one segment per night, cap 10 hours; resume subsequent nights |
| Runtime projection | PROJECTED from controller EXPLORATORY timing: base 16.73 hours per seed with 50% allowance; with fixed horizon 17.09 hours. Two nights each for derivation and confirmation at the proposed cap |
| Recommended guard | Strict evidence for new admission; legacy OBF blocks only affirmative below-floor reads, with conservative class defaults and warnings for untested domains. Fixed horizon requires decisions 2/3 and its own calibration. |

The statistical constants and meaning of PASS come from
`docs/specs/calibration-battery.md:9-40`. They are not new owner choices.
The scope here is deliberately narrower than R2-01's full mSPRT coverage battery:
it derives a minimum for null rejection, not a minimum that certifies arbitrary
confidence-sequence coverage or continuous monitoring.

## Finding and production bindings

R2-02 requires a non-monotone derivation and independent confirmation; its added
input assigns the heavy-tail finding to this item. R3-04 requires a read below
the floor to return no decision with a typed reason, and separately handles
schedule/history/replay semantics.

The quick report at root 20261117 contains four working OBF type-I FAILs:
lognormal, total 200, one look, 7.90%; Pareto(3), total 200, one look, 7.45%;
Pareto(3), total 1,000, five looks, 7.07%; lognormal, total 1,000, five looks,
6.58%. All use 20/80 allocation. Their first smaller-arm size is 40 users.
Equivalent balanced and normal cells did not FAIL; that is not a quick-tier
PASS (`docs/calibration/README.md:113-139`). The controller's additional simulation
finds false wins concentrated in the larger arm and inflation persisting with
Welch-df t critical values, 7.02% / 7.14% at 40 versus 160 users. This is supplied
controller evidence, not a simulation reproduced here or a battery result
(`docs/calibration/README.md:141-150`). A boundary substitution alone therefore
does not address the reported skewness/small-arm mechanism.

| Subject | Binding to retain, and trajectory event |
| --- | --- |
| OBF | `scripts/calibration_battery/subjects.py:40-42,119-123,143-160`: `obrien_fleming_boundaries`, production `analyze_results` or `compare_ratios`/`build_ratio_results_response`, and any `abs(test_statistic) > z_boundary` over the scheduled reads. No substitute t boundary. |
| mSPRT | `scripts/calibration_battery/subjects.py:111-140`: production effect/variance construction and `evaluate_always_valid`; any rejection, and any interval missing zero, over scheduled reads. Use plug-in variance for every outcome. |
| Fixed horizon, optional | K=1, at the planned final read. Use the returned `analyze_results(...).is_significant` for binary/continuous, with the same aggregates as live comparisons; ratio uses `compare_ratios` and `build_ratio_results_response(...).is_significant`. These are the live bindings in `app/backend/app/services/live_stats/primary.py:122-138,159-192,231-259`. Count a two-sided null rejection, not an OBF crossing. |

The optional subject covers the statistical decision used by the main live
single-look `fixed_horizon` path, whose final-read decision consumer does not
require an OBF/mSPRT boundary (`app/backend/app/services/live_stats/primary.py:290-316`;
`app/backend/app/services/decision_service.py:414-423`). Continuous significance
uses the production Welch degrees of freedom and t distribution, including its
own critical values (`app/backend/app/services/results/continuous.py:45-65,83-95`);
binary uses production pooled-z significance
(`app/backend/app/services/results/binary.py:26-40,63-82`). Ratio retains its
production significance boolean (`app/backend/app/services/results/ratio.py:56-81`).
Read the returned boolean, not a reconstructed comparison with the rounded
p-value or the OBF one-look cutoff. Its own `(fixed_horizon,type_i)` family tests
the numerical significance path; Bayesian/practical-policy filters must not
hide a false rejection. This does not run or certify the composite ship rule,
whose standard battery remains deferred to R4.

The OBF numerical core admits 1..20 equally spaced looks and returns rounded
boundaries (`app/backend/app/stats/sequential.py:123-146,180-191`). Preserve those
returned values. mSPRT's production bundle returns the p-value, confidence
sequence and significance flag, and documents the normal approximation and
plug-in variance caveat (`app/backend/app/stats/always_valid.py:37-44,117-138`).
Fix its mixture variance before outcomes at `(0.2 * population_SD)^2`, including
the ratio's linearized SD, exactly as the battery binding does
(`scripts/calibration_battery/subjects.py:115`; `scripts/calibration_battery/sampling.py:21-32`).

This inventory omits known-variance normal reference cells and shifted-effect
cells; they remain in R2-01 (`scripts/calibration_battery/design.py:89-101`). The
new proposal does not replace that inventory or recalibrate its families.
Kernel/CUPED are inputs from R2-01, not extra subjects here. Per the owner's
instruction, tonight's separate kernel/OBF/mSPRT/CUPED standard run may refine a
revision before this manifest is frozen; ship standard waits for R4. Neither
that run nor root 20261117 substitutes for the reserved confirmation.

## Unit, classes and declared range

At read j, define `m_j = min(n_control,j, n_treatment,j)`. Counts are cumulative
independent users, not exposures, ratio denominators, combined users, or newly
arriving users since the last read. The proposed floor is `F[subject,class,band]`.
Publish it together with its tested domain and status, never as a universal
sample-size constant. No number in this draft is an established floor.

| Class | Fixed synthetic outcome / baseline | First-read smaller-arm grid G |
| --- | --- | --- |
| Binary rare | Bernoulli(0.01) | 500, 1,000 |
| Binary common | Bernoulli(0.10) | 50, 200 |
| Symmetric continuous | Normal(0,1) | 100, 200 |
| Heavy-tailed continuous | Lognormal(0,1) and Pareto(scale=1, shape=3) | 200, 1,000, 2,000 for each distribution |
| Ratio | `D=1+Poisson(4)`, `Y given D ~ Binomial(D,0.10)` | 200, 500 |

Grid revision input, **EXPLORATORY, controller-supplied in the review request**:
NumPy, seed 31, Welch statistic versus 1.959964, K=1, 100,000 replicates for
m<=200 and 40,000 above. These results were not reproduced here and are not
production-subject evidence or derived floors.

| Smaller-arm m | Lognormal 20/80, exploratory rejection rate | Pareto(3) 20/80, exploratory rejection rate |
| --- | ---: | ---: |
| 40 | 7.26% | 7.56% |
| 100 | 6.38% | 6.58% |
| 200 | 5.76% | 6.10% |
| 500 | 5.54% | 5.71% |
| 1,000 | 5.23% | 5.43% |

The controller reports 4.3-5.0% at 50/50 for both distributions over these sizes.
The old m=500 upper point is too marginal: at 100,000 trajectories, a 72-cell
family's strictest exact-binomial cutoff is 5,733 violations (5.733%). If its true
rate is 0.0571, crossing that cutoff has probability 0.378865; PASS/FAIL is
unstable even before other Holm ranks are considered. Retain m=200 as an
expected-failing lower point, use m=1,000 near the lower-inflation region, and
add m=2,000 to test a further upper point under the new derivation buffer. The
controller supplied no m=2,000 rates: improved separation there is an
**assumption**, not evidence. The revised timing projection fits the third point
within the same two-night plan per seed; the two-point alternative is costed below.

Re-check of the other classes uses the quick report
`docs/calibration/r2-01-quick-nonship-2026-11-17.json`, its `rows` selected by
subject, distribution, total_users, allocation, looks=1 and guarantee=type_i:
normal OBF at m=40/20-80 is 5.59% (the controller separately estimates about
5.45%); ratio OBF at the same point is 5.75%. Move their grids to {100,200} and
{200,500} respectively. Reported anchors at normal m=100/50-50 and m=200/20-80
are 4.97% and 5.22%; ratio m=200/20-80 and m=500/50-50 are 4.85% and 5.29%.
These quick estimates select grid points, not floors; all unmeasured combinations
and all schedules must still clear the standard derivation rule.

Keep the binary grids. **EXPLORATORY**, deterministic binomial enumeration in
`.tmp/r202-explore/binary_grid_check.py` checks their K=1 pooled-z decision for
grid sizing only, with no RNG and no production call. Rare m=500/1,000 across the
two allocations gives 4.248-5.079%; common m=50/200 gives 4.819-5.057%, away from
5.5%. This uses the pooled-count formula and rounded OBF statistic documented in
`app/backend/app/services/results/binary.py:26-40,63-82`; it is not binding
verification, an mSPRT check, or evidence about K=5/20. It also avoids treating
the quick common/balanced m=100 rate of 5.60% as evidence for the different m=50
grid point. No other class is changed merely to obtain a more favourable result.

Use the R2-01 data-generating distributions and ratio estimand `E[Y]/E[D]`
(`docs/specs/calibration-battery.md:49-54`; `scripts/calibration_battery/sampling.py:58-75`).
Both arms have the same distribution: no treatment shift. Baseline rates are
the exact points 0.01 and 0.10, not a claim about the whole intervals surrounding
them. Normal/lognormal/Pareto have their stated location/scale, not a baseline
conversion rate. The ratio has baseline 0.10 and its specified denominator law.

The existing R1-05 contract requires 30 users in each arm and all four null
expected success/failure counts at least 5; equality passes
(`docs/specs/method-applicability.md:25-30`). Preserve those requirements. In this
proposal, rare conversion floors also publish
`E_success = F * 0.01` and `E_failure = F * 0.99`, in expected events **per arm**.
Thus candidate user floors 500 / 1,000 correspond to 5 / 10 expected conversions
and 495 / 990 expected nonconversions in the smaller arm. The larger arm must
independently meet the same event requirements. These are candidate equivalents,
not measured safety thresholds.

At preflight and live reads, calculate these expectations from the frozen
planning baseline and the planned/achieved user counts respectively. Also return
actual successes and failures in both arms. Do not silently interpret an
expected-event floor as an observed-event floor: waiting for observed conversions
is an outcome-dependent stopping policy that this grid does not calibrate.
R1-05's achieved pooled-rate applicability mark remains a separate check
(`docs/specs/method-applicability.md:34-43`); it cannot replace the frozen baseline
or select a cheaper class. An observed-event blocking rule needs a separate
predeclared calibration before adoption.

For new admission, class selection is a frozen metric/profile input, with metric version,
baseline source, classification provenance and calibration-domain identifier.
Binary/ratio identity comes from the metric definition. The rare/common labels
in v1 select only the two stated baselines. Symmetric continuous requires
pre-experiment distribution evidence; heavy-tailed continuous must be explicitly
declared and qualified against the tested models. A label alone does not prove
that an arbitrary distribution belongs to their calibrated envelope.

Do not classify symmetry from the current effect or a small current sample.
The live continuous moment helper consumes count, sum and second-moment/centered
sum-of-squares (`app/backend/app/services/live_stats/common.py:29-43`); those
moments cannot identify skewness. An independent historical/raw-data assessment
could supply classification, but its diagnostic and cutoffs are **unverified
assumptions**, not part of this calibration. Missing or conflicting provenance
returns `OUTCOME_CLASS_UNVERIFIED` and blocks new admission. Legacy defaults below
use the heavy-tail floor conservatively; they do not certify class membership.

Derive **balanced** from planned 50/50 cells and **unequal** from 20/80 cells,
covering every distribution/schedule in each subject/class/band. No simulations,
families or seeds change. Decision 1's alternative is one floor per subject/class
requiring both bands to qualify at and above it; either band lacking a floor
prevents that combined floor. Separate classes avoid imposing rare-event costs
on common/symmetric outcomes.

Product mapping uses **planned** smaller share r: exactly 0.50 selects balanced;
`0.20 <= r < 0.50` selects unequal; `r < 0.20` is unsupported. Intermediate
shares are an **ASSUMPTION** for decision 1. The controller's rationale is the
leading-order Edgeworth skewness term for a Welch statistic with identical
arm distributions, proportional to
`(1/m^2 - 1/n^2) / (1/m + 1/n)^(3/2)` for smaller m and larger n. With q=n/m this
is `m^(-1/2)*(q-1)/sqrt(q*(q+1))`, increasing for q>=1: zero at balance and
`0.670820*m^(-1/2)` at 20/80 (q=4). Thus 20/80 is the proposed envelope for the
intermediate band at fixed m. This is not finite-sample or sequential error
control; Pareto(3) lacks the finite third moment needed by this expansion, and
transfer to mSPRT/binary/ratio is also assumed. Mark profile/report mapping
`allocation_band_assumption`, distinct from tested cells.

## Fixed derivation grid

For every row/distribution above, cross its listed grid sizes with control/treatment
allocations 50/50 and 20/80, and schedules K = 1, 5, 20. For first-read size m
and smaller fraction r, set final total `N = m*K/r`; at look j use sizes
`(j*m, j*m*(1-r)/r)`, with information fraction `j/K`. Every size is integral.
For example, m=1,000, 20/80, K=20 means first read 1,000/4,000 and final read
20,000/80,000, not a 1,000-user final experiment. Maximum N is 200,000 for the
heavy-tail m=2,000 cells. Evaluate every scheduled read, even after an earlier
crossing. The optional fixed-horizon subject uses the same distributions,
sizes and allocations but only K=1, at the planned final horizon.

There are `(4 distributions * 2 sizes + 2 heavy-tail distributions * 3 sizes)
* 2 allocations * 3 schedules = 84` design points per sequential subject.
The base inventory is 168 scenarios / 252 hypotheses. Fixed horizon adds
`14 size/distribution pairs * 2 allocations = 28` scenarios and hypotheses:
196 scenarios / 280 hypotheses in the recommended expanded inventory.
At standard these require 16,800,000 / 19,600,000 trajectories per seed
respectively. Null mSPRT trajectories supply both guarantees, without
doubling simulation cost. Retain descriptive directional counts (positive and
negative false crossings) to expose the larger-arm asymmetry; these are not extra
Holm tests. Control is the smaller arm in unbalanced simulations. Under identical
null distributions, exchanging arm labels reverses the effect and preserves the
absolute-statistic/zero-coverage events in these bindings
(`scripts/calibration_battery/subjects.py:115-140`). Nonzero-effect orientation
and unequal arm distributions are outside this claim.

Do not add 10/90 in v1: it doubles N versus 20/80 at fixed m/K and adds a third
of the resulting inventory. No new controller timing covers it; the band
assumption stops at 20/80. Other baselines, heterogeneous or more extreme tails,
other ratio denominator laws, more than two arms, arbitrary monitoring and
unequal information schedules remain unsupported. New admission blocks these;
the proposed legacy guard warns rather than extending a confirmed floor to them.

This is a coarse, finite grid chosen before new outcomes. It can fail to locate
a useful heavy-tail floor within 200..2,000; the valid result is then
`NO_FLOOR_IN_TESTED_RANGE`, not an invented intermediate threshold. A PASS at the
upper point alone establishes only that tested point/schedule envelope. It does
not establish monotonicity, all intervening integer first-read sizes, or an
unbounded upper range. Product admission requires a matching qualified profile
and scheduled trajectory domain; rounding an untested design to a grid point is
not a proof. Beyond the explicit band assumption, range extensions need new calibration.

## Measured cost and overnight sizing

Source **MEASURED**: `docs/calibration/r2-01-quick-nonship-2026-11-17.json`,
`execution.scenario_diagnostics[scenario_id].wall_seconds`, divided by the
scenario's 10,000 completed trajectories. This is worker elapsed time, including
sampling and subject calls, not parent elapsed time. The runner times complete
chunks and adds their seconds (`scripts/calibration_battery/runner.py:28-46,180-193`);
the exclusions and overlapping-time interpretation are documented in
`docs/specs/calibration-battery.md:195-203`.

The following **MEASURED** milliseconds per trajectory are pooled means across
all report distributions, allocations, effects and modes for the subject/N/K
group. These summarize the source, not the new timing projection below.
OBF has 12 scenarios per group, mSPRT 28.

| Subject | Final total N | K=1, measured ms | K=5, measured ms | K=20, measured ms |
| --- | ---: | ---: | ---: | ---: |
| OBF | 200 | 2.3013 | 10.4411 | 43.1329 |
| OBF | 1,000 | 2.9458 | 13.6602 | 68.4244 |
| OBF | 10,000 | 5.5590 | 25.3244 | 83.6649 |
| mSPRT | 200 | 0.7092 | 2.0022 | 9.0967 |
| mSPRT | 1,000 | 1.4388 | 3.6169 | 10.1657 |
| mSPRT | 10,000 | 2.9444 | 5.8363 | 13.9877 |

The quick report records **MEASURED** worker seconds 48,924.3672 and parent wall
seconds 4,130.475 with 12 workers, a ratio of 11.8447. **11.8 worker seconds per
wall second is a controller planning assumption**. The owner approved overnight
runs only; decision 1 proposes one segment per night, cap 10 hours, or another
owner-set cap. Night counts assume 10 hours and comparable host/load.

The planning basis is now **PROJECTED from an EXPLORATORY controller measurement**,
recorded in `.tmp/r202-explore/controller_cost_timing.py:17-39,45-79` and
`.tmp/r202-explore/controller_cost_timing.log:1-12`. All `.tmp/r202-explore/`
helpers cited in this draft are local, gitignored planning aids, not committed
evidence; their method is stated here so the figures can be re-derived. The
controller timed every planned OBF/mSPRT cell single-process: 20 trajectories,
root 31, real `SubjectRunner.trajectory`/`generate`, one warm-up; validation was
bypassed only for timing. Matching quick cells yielded a **MEASURED EXPLORATORY**
loaded-worker/single-process factor 5.541 against quick diagnostics. These
timings are for budgeting only.

For single-process seconds per trajectory s_i, the controller projected
`W_subject = 100000 * 5.541 * sum(s_i)` worker seconds, using the unrounded factor
internally. The log reports rounded totals 389,009 OBF and 84,850 mSPRT. Use:

```text
wall_hours = (W_obf + W_msprt + W_fixed_if_selected) / 11.8 / 3600
budgeted_wall_hours = 1.50 * wall_hours
nights_per_seed = ceil(budgeted_wall_hours / approved_segment_cap_hours)
```

The 50% allowance is an **ASSUMPTION**, covering noisy short timings, load-factor
transfer, startup/checkpoint/shutdown and unfinished chunks. The old
normal-above-lognormal projection is not a general cost law. Resume preserves
work if the projection is exceeded.

Keep the optional fixed-horizon **PROJECTED proxy** from matching **MEASURED OBF
K=1** quick costs: this production-analysis path already builds the significance
output (`scripts/calibration_battery/subjects.py:111-123,143-160`). For each
distribution/allocation use `b=max(c200,c1000)` and
`c_hat(N)=b+max(0,(c10000-b)/9000)*max(0,N-1000)`, with measured seconds per
trajectory c. Sum `100000*c_hat(m/r)` over its 28 cells. All these K=1 totals
are <=10,000, so this proxy needs no large-N extrapolation. Equivalent cost is
an **ASSUMPTION**; no shared-sample speedup or full ship-rule cost is included.

| Subject/scope | PROJECTED worker seconds | PROJECTED wall hours | PROJECTED hours with 50% allowance |
| --- | ---: | ---: | ---: |
| OBF | 389,009 | 9.157 | 13.736 |
| mSPRT | 84,850 | 1.997 | 2.996 |
| Base | 473,859 | 11.15487 | 16.73231 |
| Optional fixed horizon | 10,026.59 | 0.23603 | 0.35405 |
| Expanded | 483,885.59 | 11.39090 | 17.08636 |

Thus the recommended expanded grid is **PROJECTED** to take
`1.50*(389009+84850+10026.59)/11.8/3600 = 17.08636 hours` per seed:
**two nights for derivation and two for confirmation**, `ceil(17.08636/10)=2`.
Base also needs two projected nights; expanded combined work is **PROJECTED**
`2*17.08636=34.17272 hours` over four nights. Pausing cannot establish a floor.

The cheaper heavy-tail {200,1,000} alternative fits the same two-night capacity,
but its exact cost is unavailable: the controller log retains only the eight
largest cells, not every per-cell timing. Four logged m=2,000 OBF cells would be
removed: 26,831 + 23,074 + 20,392 + 15,924 = 86,221 projected worker seconds.
Subtracting only these and allowing for whole-second rounding gives a conservative
**PROJECTED upper bound** of `473859+1-(86221-2)=387641` worker seconds for its
base; the other removed cells can only reduce this sum. Its 24-cell fixed-horizon
proxy is 7,560.18 seconds, hence at most
`1.50*(387641+7560.18)/11.8/3600 = 13.95485 hours` with allowance. In this model it
fits a two-night plan; a one-night fit is unverified. Prefer the three-point grid
for its additional upper point without adding a planned night. Choosing the
alternative requires a revised frozen inventory/family table and margin
calculation before outcomes.

The superseded, pessimistic linear cross-check used
`c_hat(N)=max(c200,c1000)+max(0,(c10000-max(c200,c1000))/9000)*max(0,N-1000)`;
it projected 25.35/25.70 hours per seed (base/expanded, 50% allowance, /11.8/3600).
Its large-N extrapolation is no longer the planning basis.

Report-only `.tmp/r202-explore/review2_budget.py` reproduces the arithmetic from
the log/JSON without production imports or RNG; `size_grid.py` retains the exact
binomial calculations below. No timing simulation or battery tier was rerun.

## Derivation rule, families and confirmation

Freeze the new configuration version, entire inventory, class membership,
working/stress/unsupported labels, parameter values, seed and code/dependency
digests before outcomes. All 168 base scenarios (196 with fixed horizon) are
working under the R1-05/R2-01 starting domain: even the smaller grid points remain in the Holm
families if they fail. The current battery's scope rules are in
`scripts/calibration_battery/design.py:45-60`; its existing scenario constructor
allows only final totals 200/1,000/10,000 (`:26-32`). This proposal therefore needs
a separately versioned future configuration; the existing command cannot be
presented as already accepting this grid.

The fixed families are `(obf,type_i)` 84, `(msprt,type_i)` 84 and
`(msprt,noncoverage_at_zero)` 84. Each spans all six distributions, their listed
sizes, both allocations and all three schedules. If selected, the optional
`(fixed_horizon,type_i)` family has 28 cells over the same distribution/size/
allocation pairs at K=1. Freeze the base or expanded inventory before outcomes;
an execution filter cannot remove missing cells or shrink an approved family.
Families are not split by class/band, and are never reduced
to the passing suffix. Each is below the 512-hypothesis limit. Error level 0.05
is per family, not for their union. Zero noncoverage is not a claim about
nonzero-effect coverage.

Use the exact binomial/Holm rule and strictest-level detectable limit from
`scripts/calibration_battery/inference.py:48-77,104-125`: FAIL if Holm rejects
the 0.055 null; PASS only without rejection, with all required reads evaluated,
and detectable limit at most 0.060 at power 0.90. At standard even the approved
512-cell bound has detectable limit 0.058656
(`docs/specs/calibration-battery.md:30-37`), so these smaller families meet the
design-power budget. This does not guarantee their observed PASS.
PASS means no violation above the detectable limit was found; it is not proof
of exact 5% control and does not exclude smaller inflation.

Add a derivation-side buffer without changing that PASS definition. For each
fully evaluated cell let X be its violation count out of 100,000 trajectories.
Candidate eligibility requires **PASS and X <= 5,400**, an observed rate at most
0.0540, leaving 0.0010 absolute (0.10 percentage points) below the 0.055 null
bound. Choose the observed rate, rather than a Clopper-Pearson upper bound, as a
transparent engineering buffer independent of the existing descriptive interval.
The CP interval remains reported and is not a simultaneous selection bound
(`scripts/calibration_battery/inference.py:81-100`). An observed rate below the
buffer does not prove the true rate is below it; finite-sample selection risk
remains, which is why confirmation is mandatory. A PASS that misses the buffer
stays PASS in the battery row but cannot qualify a candidate floor.

For each subject/class/band, let G be its declared first-read size grid. Define:

```text
F[subject,class,band] = min { g in G : every working cell in that subject/class/band
                            with m >= g is PASS and has X / 100000 <= 0.0540 }
```

For mSPRT require both its null-rejection and zero-noncoverage cells. For the
heavy-tail class require both distributions. Derive fixed horizon's own floor
if included; it cannot borrow the OBF floor. A larger FAIL, INCONCLUSIVE or
buffer miss invalidates every lower candidate in that band: no binary search, smoothing,
interpolation, or rule that stops at the first passing size. If the set is empty, report
`NO_FLOOR_IN_TESTED_RANGE`; if only the upper point qualifies, report that narrow
envelope explicitly. Missing floors block admission for that subject/class/band.

The exact-binomial calculation at standard, using the confirmation family's
strictest Holm level, is:

```text
h(M) = min { x : Pr[Binomial(100000, 0.055) >= x] <= 0.05/M }
Pr(strictest-level confirmation FAIL | true p = 0.0540)
     = Pr[Binomial(100000, 0.0540) >= h(M)]
```

| Confirmation family | M | Strictest level | h(M) | Exact probability at true rate 0.0540 |
| --- | ---: | ---: | ---: | ---: |
| Each OBF/mSPRT family | 84 | 0.000595238095238 | 5,736 | 0.000001647927545 (0.0001647927545%) |
| Optional fixed-horizon family | 28 | 0.001785714285714 | 5,712 | 0.000007739194932 (0.0007739194932%) |

These are exact-binomial tail calculations (display rounded), not simulated
rates. They are per-cell probabilities of crossing the **strictest** cutoff,
conditional on the stated true rate, not the probability that any cell in a
family FAILs. Later Holm ranks use less stringent levels
(`scripts/calibration_battery/inference.py:70-77,115-120`). For scale, the least
stringent possible level 0.05 gives h=5,620 and probability 0.001129575355
(0.1129575355%) at the same true rate. Thus the table must not be presented as
an upper bound on actual Holm failure risk or as protection guaranteed by an
observed derivation rate. The buffer reduces marginal choices; it cannot
guarantee that the reserved seed succeeds.

Cells below the selected floor are still working findings, not relabelled stress.
If future, predeclared extensions add cells below 30 users or expected count 5,
they are stress and cannot establish a floor or mask a working FAIL. Unsupported
subject/domain pairs are listed without substituting an estimator. Refused reads,
zero variance, missing trajectories and timeouts cannot be counted as safe
negatives: preserve denominator 100,000, violation-count bounds and refusal counts;
any refusal prevents PASS. This matches existing trajectory counting and verdicts
(`scripts/calibration_battery/inference.py:25-35,81-101,119-125`). In particular,
rare binary cells can be INCONCLUSIVE despite meeting the expected-count floor.

Derive once at standard with root **20261119**. Record and freeze all candidate
floors, including missing-floor statuses, before opening confirmation. Confirm
at standard on reserved root **20261118**, re-running the entire frozen inventory
(168 base or 196 expanded scenarios) and unchanged families. Report derivation
and confirmation rows side by side by subject/class/band, with `m < F` / `m >= F`.
**Every cell at or above the frozen
floor must PASS** in confirmation; below-floor rows remain visible with their
own results. Global battery FAIL may persist because of those lower rows; expose
a separate `floor_confirmation` result without overwriting the global verdict.
The 0.0540 buffer selects candidates in derivation only; confirmation requires
PASS and reports its rates without selecting a new floor or adding a new test.
If F is the smallest grid point, explicitly state that no lower point was tested
in this inventory; do not infer a failure below it or global minimality.

Any above-floor FAIL, INCONCLUSIVE, refusal or incomplete execution prevents that
subject/class/band's confirmation. A nightly pause is incomplete execution, not a
failed holdout: continue the same root 20261118 and frozen floors from the ledger
until the logical run is complete. Do not increase the floor on the confirmation
outcomes, merge the two seeds to obtain PASS, or select a replacement seed.
A completed confirmation failure requires a revised proposal and a newly
reserved holdout; 20261118 is then consumed. For this first attempt it must remain
untouched until confirmation. Pausing must never become optional stopping on
favourable results or a reason to discard an unfavourable partial result.
Use R2-01's SHA-256 scenario/index seed derivation with a new configuration version
and explicit root, PCG64, and prefix-stable tiers
(`scripts/calibration_battery/sampling.py:13-18,78-88`).

Retain R2-01b execution controls for future approved runs: 12 persistent spawn
workers, one scientific-library thread per worker, chunk size 200, bounded batches
1..64, one trajectory resident per worker, durable checkpoints and missing-count
accounting. Their current implementations are
`scripts/calibration_battery/runner.py:62-78,144-160,170-193` and
`scripts/calibration_battery/sampling.py:78-88`; interruption rules are in
`docs/specs/calibration-battery.md:175-193`. Never overlap these runs with
tonight's R2-01 work on the same host.

Require **chunk-level resume** before either approved standard phase. The current
entry point initializes empty observations/diagnostics and persists aggregate
reports (`scripts/run_calibration_battery.py:125-154`); the runner enumerates
all chunks from zero and merges their counters without a completed-chunk ledger
(`scripts/calibration_battery/runner.py:159-160,180-194`). Those aggregate totals
alone cannot identify which replicate intervals survived interruption and must
not be treated as a resumable checkpoint.

The proposed checkpoint contract is:

- Freeze a logical run identity containing phase, root seed, configuration and
  manifest digests, code/dependency digests, tier, planned replicate count and
  chunk partition. Keep 200-replicate chunks for this run. A chunk ID binds that
  identity, scenario ID and half-open interval `[start, stop)`.
- Persist a completed-chunk ledger with each chunk's integer violation/read/
  refusal/directional counters and a digest of its statistical payload. Commit
  ledger entries and their aggregate state atomically in the same checkpoint;
  recovery uses the last complete generation. Validate aggregate counters by
  rebuilding them from the ledger. Runtime diagnostics are separate from the
  statistical digest.
- On resume validate identity, chunk ranges and payload digests. Reject a changed
  seed, configuration, manifest, code or dependency set, overlapping ranges,
  conflicting duplicate IDs and inconsistent totals. An identical duplicate
  result is idempotent. Missing chunks remain scheduled work, never safe negatives.
- Skip every durably completed chunk and re-run only unfinished or uncommitted
  chunks with their original replicate indices. Per-replicate seed derivation
  makes these samples reproducible (`scripts/calibration_battery/sampling.py:13-18,78-88`).
  Completion order, nightly boundaries, worker count and batch size must leave
  final `rows`, `families` and floors identical to an uninterrupted run. Segment
  timestamps, worker timings and wasted unfinished work may differ and are
  explicitly outside statistical equality.
- Enforce the **approved segment cap** (controller proposal: 10 hours), including startup,
  checkpoint and shutdown. Stop dispatch early enough to reserve those operations;
  stop/join workers by the deadline, persist delivered complete chunks atomically
  and leave unfinished chunks pending. Record segment start/end, elapsed and
  cumulative wall time, and `execution.status = "paused"`. Do not reset the
  logical run, omit slow cells, reduce repeats or redraw a seed on the next night.
  These deadline/resume controls are proposed work, not existing runner features.

A paused phase has `floor_status = "INCONCLUSIVE"` and cannot claim a floor or
confirmation even if some cells already have enough observations. Preserve any
observed FAILs and all missing-count accounting; do not convert an interrupted
run into statistical success. Only after every required chunk is complete may
the logical run enter the derivation or confirmation decision. A completed
statistical failure is distinct from a resumable nightly pause.

## Guard proposal for November decision 2

Live OBF sets `sequential_significant` at a planned look
(`app/backend/app/services/live_stats/primary.py:349-380`); mSPRT's observed-variance
mixture fallback is outside this calibration (`app/backend/app/services/live_stats/common.py:68-101`).
The decision consumer uses distinct flags (`app/backend/app/services/decision_service.py:402-441`).

Keep **new admission strict** in preflight/R3-04: below-floor counts, absent or
unverified class/domain evidence, an unsupported domain or an unconfirmed floor
blocks the proposed contract. The approved band-mapping assumption must be
explicit in the profile. This does not weaken R1-05's 30/5 requirements.

For **legacy live reads**, recommend blocking only an affirmative count shortfall
against a confirmed floor selected by the defaults below. Unknown provenance
alone does not block; an explicitly untested domain yields a typed warning.

| Decision-2 option | New admission | Legacy live consequence | Number of decisions changed |
| --- | --- | --- | --- |
| Targeted guard (recommended) | Strict evidence and floor checks | Block confirmed below-floor reads; default missing classes conservatively; warn on untested domains or unavailable floors | UNKNOWN |
| Strict legacy variant | Same strict checks | Also block missing/unverified provenance, unsupported domains and unconfirmed floors; existing experiments can become not_evaluable solely for missing metadata | UNKNOWN |

No production data are in scope. Warning-only below the floor leaves false wins
possible; suppressing raw estimates is unnecessary.

Legacy selection and precedence are:

- Use the planned allocation band. Unknown continuous class defaults to that
  subject/band's confirmed heavy-tail floor; a verified class uses its own floor.
  Binary uses the frozen design baseline when it matches 0.01/0.10; absent a
  baseline, use the more demanding of both confirmed binary floors in that band.
  Ratio uses the ratio floor. Record the fallback and provenance warning; these
  defaults are protective policy assumptions, not new evidence of applicability.
- An explicitly untested domain (planned smaller share <0.20, another known
  baseline, more than two arms, or another unsupported outcome/schedule domain)
  takes **warning-only precedence**, even if counts are below a reference floor.
  Intermediate shares [0.20,0.50) use the approved unequal-band assumption.
  Missing planned allocation, usable counts or a required confirmed floor also
  warns rather than inventing a block. A missing binary baseline is the stated
  conservative-default exception, not a claim to calibrate unknown rates.
- Otherwise, block only when observed cumulative smaller-arm users are below
  the selected confirmed floor, or frozen-baseline expected events affirmatively
  miss its confirmed event requirement. With no frozen baseline, use the fallback
  user floor and report event applicability unverified; do not use observed events
  to manufacture a stopping rule. Existing independent blockers retain precedence.

Return `per_look_applicability` with status
`within_range | below_floor | unverified | unsupported`, plus an explicit action
`allow | warn | block`; status alone must not trigger a legacy block. Typed reasons
are `PER_LOOK_N_BELOW_FLOOR`, `PER_LOOK_EXPECTED_EVENTS_BELOW_FLOOR`,
`OUTCOME_CLASS_UNVERIFIED`, `PER_LOOK_DOMAIN_UNSUPPORTED` and
`PER_LOOK_FLOOR_UNCONFIRMED`. Include subject, class/default provenance, band and
mapping assumption, planned/achieved counts, baseline, expected/actual events,
required floor, domain and report digest. A warning leaves the legacy inferential
flags and decision unchanged; it is not a certificate for new admission.

For a blocked OBF read set `comparison.sequential_significant = null` and
`decision_status = "not_evaluable"`; the legacy envelope uses
`verdict = "keep_running"`, `confidence = "low"`, no winning arms and the typed
reason. Gate the decision consumer explicitly: it currently reads flags without
this metadata (`app/backend/app/services/decision_service.py:402-441`). Preserve
planned boundaries and record blocked reads; no fallback or schedule reset may
bypass a block. The legacy check is read-local: an earlier shortfall does not
permanently block a later adequate read, but also does not certify its trajectory.
For new admission, the whole schedule must match the qualified profile; delayed
starts/skipped looks still need R3-04 validation.

Changed legacy outputs are applicability/decision-status metadata and, only when
blocked, OBF `sequential_significant` and verdict/confidence/reasons/blockers/
winning-arm evidence. Raw effect, statistic, p-value, ordinary interval,
`analysis.is_significant`, Bayesian probability, OBF boundaries, sample-size
calculations and mSPRT numerics remain unchanged and descriptive when blocked.
The current continuous path builds these views separately
(`app/backend/app/services/live_stats/primary.py:159-192`; raw fields:
`app/backend/app/schemas/api/_results.py:231-244`). Raw significance must not leave
an actionable winning badge when blocked. This behaviour change requires
November decision 2.

R3-04 enforces the OBF floor for its new capability. The quick finding is OBF,
not mSPRT (`docs/calibration/README.md:113-125`); legacy mSPRT correction still needs
its own finding/ratification naming `always_valid.status/is_significant` and
early-read decisions, while raw p-value/sequence endpoints remain descriptive.

If decision 3 includes fixed horizon, recommend decision 2 explicitly extend the
same **targeted legacy policy** using its own confirmed class/band floor at the
planned single read. Preserve raw `analysis.is_significant` and other descriptive
numerics; change applicability and blocked decision outputs as above. Its current
planned-read branch sets `boundary_ok = True`, so clearing an OBF flag cannot
guard it (`app/backend/app/services/decision_service.py:414-423`). No fallback may
bypass a block. K=1 calibration authorizes neither repeated fixed-horizon peeks
nor a change to mSPRT policy.

If decision 3 or the decision-2 extension is declined, fixed horizon stays
warning-only for this issue. Missing confirmed floors block new admission but
only warn in the recommended legacy policy; never borrow another subject's floor.
No production guard precedes ratification and required calibration. The live
`fixed_horizon` branch differs from one-look OBF
(`app/backend/app/services/live_stats/primary.py:290-316`;
`scripts/calibration_battery/subjects.py:119-123`).

## Acceptance after approval

Test configuration/class provenance, smaller-arm counts, event arithmetic,
unchanged families across the band split, planned-share mapping at 0.50/0.20 and
below 0.20, non-monotone band verdicts, no-floor/top-point-only outcomes,
refusals/timeouts, seed isolation and holdout failure.
Test the derivation buffer at X=5,400/5,401, a larger-size buffer miss invalidating
lower candidates, and a battery PASS remaining PASS when candidate eligibility
fails. Verify the exact-binomial cutoffs and frozen-family membership with and
without the optional subject. Verify production bindings, including fixed-horizon
returned significance versus an OBF cutoff or rounded p-value, and unchanged
inference for eligible reads. Test legacy conservative defaults, confirmed
shortfalls blocking, warning precedence for unsupported domains, and missing
floors/counts/bands warning rather than blocking. Unknown class must still block
new admission; blocked/repeated reads cannot reset a schedule. R3-04 supplies real-pipeline
and replay acceptance; this adapter-only calibration does not replace it.

Chunk-resume acceptance must cover:

- Exact final `rows`, `families` and floor equality between uninterrupted execution
  and multiple nightly pauses, including confirmation on the same reserved root.
- Crash before/after an atomic checkpoint: no lost committed chunk or double
  counting; unfinished chunks reproduce the same statistical payload when rerun.
- Identical duplicate delivery is idempotent; conflicting duplicates, overlaps,
  invalid ranges, digest mismatches and inconsistent aggregates are rejected.
  Missing ranges remain pending and prevent completion until filled exactly once.
- Changed root/configuration/manifest/code/dependencies are rejected on resume;
  changed worker count, batch size and dispatch order preserve results with the
  frozen chunk partition. A legacy aggregate-only report is not accepted as a
  resumable checkpoint.
- The cap includes startup/checkpoint/shutdown; deadline or worker interruption
  stops and joins workers, preserves committed work and yields a paused/incomplete
  floor status. Partial reports cannot claim a floor, shrink a family, consume
  confirmation as a failed holdout merely because of a pause, or redraw a seed.

If fixed horizon is included, decision-2 tests must show that raw significance
cannot produce an actionable final decision when its own applicability is blocked,
including the existing `boundary_ok = True` branch. Its guard must not alter the
raw significance boolean or silently apply the OBF floor.

Deliver complete per-seed reports, immutable manifests/digests, all lower and
upper cells, class/band-floor/domain tables, directional diagnostics, measured final
runtime, and explicit unconfirmed/unsupported statuses. All data are
MODELLED/SYNTHETIC. Do not use external figures, including peekaudit, as a floor.
No floor outcome, production guard, extended-range validity, nonzero mSPRT
coverage, or measured full-run runtime is claimed by this specification.

## Operator runbook

Use the oracle environment (`.tmp/r1-oracle-venv`) and keep code and
dependencies unchanged across both logical runs: the run identity binds file
digests of the battery and production sources and the installed package set,
so any change rejects `--resume` and confirmation. Run the nights from a
dedicated Git worktree at the implementation commit, so that daytime work in the
main checkout cannot alter the bound files; write outputs outside it.

Derivation, first night (from the worktree root):

```text
python scripts/run_per_look_floor.py --phase derivation --tier standard
  --root-seed 20261119 --workers 12 --batch-size 32 --cap-seconds 36000
  --output <out>/r2-02-derivation.json
```

Repeat the same command with `--resume` on later nights until
`execution.status` is `complete` and `candidate_floors.status` is
`CANDIDATES_FROZEN`; a global FAIL from lower cells does not prevent freezing.
Only then start confirmation with `--phase confirmation --root-seed 20261118
--candidates <out>/r2-02-derivation.json --output <out>/r2-02-confirmation.json`
and the same controls, again with `--resume` while paused. One segment of at
most 10 hours per night, never overlapping R2-01. A leftover `.partial` file is
never a resume source. Read `floor_confirmation` separately from the global
verdict: a pause is INCONCLUSIVE and does not consume the holdout; a completed
unsuccessful confirmation requires a revised proposal and a new holdout. Smoke
and quick use other roots (defaults 31/32), cannot establish floors and reject
the reserved roots. R2-01 shares `--cap-seconds`, `--resume` and the ledger
with unchanged rows and families; old aggregate-only reports cannot resume.

## Owner decisions

Owner answers, 2026-11-17: decision 1 as recommended, including the 10-hour
nightly cap; decision 2 the targeted guard; decision 3 include fixed horizon.
Decision 2 takes effect only after confirmed floors; the guard diff is reviewed
before merge.

1. **Derivation scope, bands and nightly cap.** Recommend the three-point heavy-tail
   grid and `F[subject,class,band]`: balanced/unequal floors with the explicit
   [0.20,0.50) mapping assumption. The alternative is one floor per subject/class
   requiring both bands to qualify; no extra cells are needed either way. Retain
   the 0.0540 buffer, chunk resume and roots 20261119/20261118. Base/expanded
   inventories remain 168/196 scenarios; both phases are **PROJECTED** at two
   nights each. The owner approved overnight runs, not a numeric cap: recommend
   **one segment per night, cap 10 h; confirm or set another**. Accept possible
   no-floor/narrow-range results and expected events as the rare-event unit;
   observed-event gating, 10/90 and broader size/rate/coverage claims need a new
   proposal. This is a new R2-02 protocol, not a change to approved R2-01 parameters.
2. **Legacy guard boundary (November decision 2).** Recommend the targeted policy:
   strict new admission, but legacy OBF blocks only affirmative below-floor reads,
   with conservative class defaults and warnings for untested/unverified domains.
   Extend it to fixed horizon only if decision 3 is accepted and its own floors
   are confirmed. The alternative applies strict evidence requirements to legacy
   reads too; impact counts for both are UNKNOWN. Keep raw statistics descriptive,
   gate actionable decisions, and require ratification before production changes.
   mSPRT correction still needs its own finding; R3-04 remains separate work.
3. **Optional fixed-horizon subject.** Recommend its production K=1 significance
   path, own 28-cell Holm family and class/band floors. It covers the main live
   single-look numerical path and the controller-reported Welch inflation, adding
   28 scenarios/hypotheses and **PROJECTED** 0.35405 hours (21.24 minutes) per seed
   with allowance, without another night. Declining leaves this issue warning-only.
   Inclusion authorizes calibration; behavioural correction still needs decision 2.
