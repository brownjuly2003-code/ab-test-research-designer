# Capability proposal: Calibration battery (R2-01)

Status: parameters approved by the owner on 2026-11-17 (decision 7); implementation
and full smoke execution are recorded in [the evidence](../calibration/README.md). The November plan's prerequisite is satisfied. This changes no legacy
formula and admits no new evidence-kernel method.

## Approved decision

| Parameter | Proposed value |
| --- | --- |
| Subject significance / interval level | Two-sided alpha 0.05 / coverage 0.95 |
| Allowed margin above nominal violation rate | 0.005 absolute (0.5 percentage points), for every subject |
| Binomial null bound | Error or noncoverage probability at most 0.055 |
| Battery test | One-sided exact binomial test, then Holm within each declared subject/guarantee family |
| Family-wise error level | 0.05 per family; no claim of 0.05 across the union of families |
| Detectable-limit target power | 0.90 at the strictest Holm level, 0.05 / family size |
| Required detectable-limit ceiling | 0.060 absolute (6%) |
| Rate interval | Two-sided 95% Clopper-Pearson interval, descriptive, not simultaneous |
| Replicates per cell | `smoke`: 200; `quick`: 10,000; `standard`: 100,000 |
| Family size budget | At most 512 predeclared hypotheses; exceeding it requires a revised specification |
| Outcome data | MODELLED/SYNTHETIC only |

The margin and detectable ceiling have different meanings: 5.5% is the null
bound tested; 6% is the largest allowed detection limit for a PASS. A PASS does
not prove control at 5% and does not rule out smaller inflation.

Deterministic sizing, using SciPy binomial survival probabilities and Brent root
finding (not production-subject simulations), gave these detection limits:

| Hypotheses in family | 200 repeats | 10,000 repeats | 100,000 repeats |
| --- | --- | --- | --- |
| 16 | 13.8358% | 6.4488% | 5.7931% |
| 128 | 14.9387% | 6.6023% | 5.8394% |
| 512 | 16.0349% | 6.6943% | 5.8656% |

Thus smoke only checks execution, and quick will normally be INCONCLUSIVE at
the proposed ceiling. Standard has enough design power for families up to 512.
Measured smoke runtimes are recorded in the calibration evidence; quick/standard
runtimes remain projections. These counts are statistical budgets, not a speed
promise. No tier may silently reduce repeats to obtain a result within a timeout.

## Fixed scenario axes

- Final total users: 200, 1,000, 10,000; fixed control/treatment allocations
  50/50 and 20/80. Sizes at each look follow the same fractions, with deterministic
  integer flooring and the exact final total retained.
- Planned equally spaced looks: 1, 5, 20 for sequential subjects. Fixed-horizon
  subjects use only the final read. One replicate means one complete trajectory.
- Outcomes: Bernoulli(0.01), Bernoulli(0.10), Normal(0,1), Lognormal(0,1),
  Pareto(scale=1, shape=3), and a ratio with denominator `D=1+Poisson(4)` and
  numerator `Y|D ~ Binomial(D,0.10)`. Ratio estimand is `E[Y]/E[D]`, not `E[Y/D]`.
- Error-rate cells use identical arm distributions. Coverage adds a treatment
  effect: binary/ratio probabilities multiply by 1.2; continuous outcomes shift
  by 0.2 population standard deviations. Both zero and nonzero effects are named.
- CUPED uses one fully observed pre-period covariate, correlation 0 and 0.6 with
  untreated outcomes. Generate `(X,Y0)` jointly before treatment, with
  `X=rho*(Y0-mu)/sigma + sqrt(1-rho^2)*Z`, independent `Z~N(0,1)`; add treatment
  shift only to Y. No post-treatment covariate, selection, or missingness claim.
- mSPRT mixture variance is fixed before outcomes at `(0.2 * population SD)^2`
  on the relevant effect scale; the ratio uses the population SD of its linearized
  outcome. It is never fitted from a trajectory's observed effect. Normal cells
  include separate known-variance reference and production plug-in-variance modes.

## Subjects and scope

| Subject | Production path / measured event |
| --- | --- |
| Binary kernel | `LegacyStatsKernelAdapter`: null rejection and Newcombe interval noncoverage, both allocations |
| O'Brien-Fleming | `stats/sequential.py` boundaries with production effect/statistic construction: any false crossing on a trajectory; no invented simultaneous interval guarantee |
| mSPRT | `stats/always_valid.py`: any false rejection and any confidence-sequence miss on a trajectory |
| Live CUPED | `services/live_stats/cuped.py::_build_cuped_block`: final-read rejection and interval noncoverage for the three continuous outcome distributions |
| Composite ship rule | `services/decision_service.py::synthesize_decision` with production comparisons: any false ship in fixed-final, planned-sequential and early-fixed/mSPRT paths; probability absent/present are separate declared modes |

The ship subject uses the existing probability calculation and threshold 0.95
when present. Eligibility, quality and practical-policy inputs are frozen and
recorded; a blocked read is counted, never changed into a winning comparison.
No reimplementation of the ship boolean substitutes for the production path.

Binary-kernel working cells must meet R1-05 planned floors at the true null
baseline. Sequential binary cells must meet those floors at every scheduled read;
continuous/ratio working cells require at least 30 users per arm at every read.
These are declared battery evaluation domains, not finite-sample theorems or
R2-02's derived floors. Smaller cells are reported as stress cells, excluded from
Holm/PASS claims. A boundary miss found inside the declared working domain is a
finding; the domain must not be narrowed after observing outcomes.

Unsupported subject/metric pairs (kernel continuous/ratio, CUPED binary/ratio)
are inventoried as unsupported, not transformed to another estimator. The full
cell manifest, family sizes, exclusions and stress labels are fixed before any
subject run. Families are `(subject, guarantee)` across all working distributions,
allocations, sizes, schedules, effects and modes. Exact membership comes from
that manifest, independently of completed checks. No skipped cell shrinks it.

## Verdict, reproducibility and output

FAIL means Holm rejects the upper-bound null. PASS requires no rejection, all
required reads evaluated and the detectable limit at or below 6%. Otherwise the
cell is INCONCLUSIVE. Conservative error rates are reported without failure.
Missing/refused reads never disappear from the replicate denominator: report
their fraction and the lower/upper possible violation counts. A refusal prevents
PASS; a provable violation using only known failures can still yield FAIL.
Across working cells, FAIL takes precedence, then INCONCLUSIVE, then PASS;
exit codes are 1, 2 and 0 respectively. Stress results never mask a working failure.

Quick uses the exact first 10,000 standard replicates for each identical cell.
Seed derivation uses SHA-256 over configuration version, root seed 20261117,
scenario ID and replicate index, with PCG64; changing batch size cannot change
draws. A later R2-02 confirmation uses a distinct reserved root seed 20261118.
Generate data in bounded batches, below the host's 1 GiB Python-process limit.

One command selects the tier and writes a machine-readable report and concise
table. Header: code/configuration/dependency digests, seeds and planned coverage.
Rows: counts, rate, Clopper-Pearson interval, detectable limit, raw/Holm p-values,
verdict, refused-read fraction and working/stress/unsupported status. Interrupted
or partial reports cannot claim PASS. Packing reports waits for R3-00.

## Implementation acceptance, after parameter approval

Tests must first fail for: prefix/batch reproducibility; immutable family scope;
exact rule and detection-limit boundaries; a known excessive-rate stub exiting 1;
a nominal-rate stub exiting 0 at standard; an underpowered stub exiting 2;
refused/skipped reads preventing PASS; trajectories counted once; and production
subject binding. A committed report records the actual outcomes, including any
failure/inconclusive result. No legacy numerical fix follows without its own
ratification under November decision 2. R2-02/R2-03 remain separate items.

## Executable inventory and frozen ship context

The v1 manifest fixes 1,314 hypotheses over 1,080 scenarios before execution:
698 working, 394 stress, 222 unsupported hypotheses; 918 scenarios execute.
Working family sizes, in the order `type_i / noncoverage`: kernel 8/16,
mSPRT 74/148, CUPED 36/72; OBF has 62 type-I cells, ship has 282 false-ship
cells. A scenario supplies both of its guarantees from the same trajectories.
The ratio production comparison has no posterior probability, so ship/ratio
with probability present is inventoried as unsupported. It is never synthesized.

Ship inputs are frozen before the first run: two arms, exact allocation, no SRM
blocker and no guardrail metrics. Practical evidence is required: MWE is 20% of
the true baseline for binary/ratio, or 0.2 population SD for continuous outcomes;
planned power metadata is 0.8. Probability-present modes use production's
posterior calculation unchanged (continuous: 10,000 draws, seed 42, production
rounding; binary: the production beta calculation). Probability-absent modes
remove only that optional field. All modes call the complete production ship rule.
Fixed-final reads have information fraction 1. Planned modes use their declared
OBF looks; early-fixed modes set the planned horizon to twice the scenario's
final observed size, exercising the mSPRT guard at every scheduled read.

Run in the optional `requirements-oracle.txt` environment:

```powershell
python scripts/run_calibration_battery.py --tier smoke --output .tmp/calibration-smoke.json
python scripts/run_calibration_battery.py --tier smoke --workers 12 --output .tmp/r201b-smoke-w12.json
python -m pytest scripts/tests -q
```

Replace `smoke` with `quick` or `standard`; no repeat override exists. The command
limits scientific libraries to one thread and streams one trajectory
at a time (batch size 1..64). It atomically writes a full-inventory report before
execution, checkpoints during execution, and writes the final verdict/table.
Interrupted/failed execution retains missing observations and cannot claim PASS.
Reports include the actual code file hashes, runtime package/lock hashes,
configuration and manifest hashes. Tests using injected known-rate executors
are labelled `SYNTHETIC_STUB`; they are not statistical evidence for a subject.

## R2-01b execution controls

`--workers N` defaults to 1 (execution in the parent process). Values above 1
use persistent Python workers with the Windows-compatible `spawn` start method.
The work unit is one scenario and a half-open replicate interval `[start, stop)`;
`--chunk-size N` defaults to 200 and must be positive. It is independent of
`--batch-size`, which remains 1..64. Seeds, sample generation, production subject
bindings and all approved statistical budgets above are unchanged. Worker count,
chunk size, dispatch order and batch size cannot alter any row or family result.

Only small task descriptions and completed integer counters cross authenticated
loopback connections. Each worker retains one trajectory at a time and one chunk
of counters, not a chunk of raw samples; the parent permits only one outstanding
chunk per worker. Scientific libraries use one thread per process. This bounds
memory independently of the tier and chunk size below the host's 1 GiB limit.

The parent merges completed chunks additively and checkpoints merged state every
30 seconds, including while waiting for workers. The initial report contains all
1,314 hypotheses before any worker starts. On KeyboardInterrupt or worker failure,
all workers stop and are joined; fully delivered chunks are retained and unfinished
chunks remain missing in their entirety. The final execution status is
`interrupted` or `error`; neither the report nor its rows can claim PASS.
No automatic retry or replicate-count override is introduced.

`--subjects kernel,obf,msprt,cuped,ship` selects execution only; omission selects
all subjects. Unknown names and empty selections are rejected. Unselected cells
retain zero completed replicates, their original scope and their original family
membership. Their working rows are INCONCLUSIVE and prevent a battery PASS.
No family is reduced and no detectable limit is recomputed using a smaller family.

The execution section records `workers`, `chunk_size`, the canonical `subjects`
selection, status, completed trajectories and elapsed seconds. Each completed
chunk contributes its wall time to `scenario_diagnostics[scenario_id].wall_seconds`,
alongside additive refusals and blocked-read counts. Scenario seconds include
sample generation and subject calls (including cold boundary-cache costs), but
exclude worker startup and IPC (and parent report generation when parallel). Parallel chunk times
overlap: their sum is worker elapsed time, not end-to-end elapsed time. These
execution fields are outside `rows` and `families` and are excluded from equality
checks of statistical results.

Acceptance requires real-subject sequential/parallel equality, chunk independence,
selection with unchanged families, durable interruption and worker-error tests,
and exact equality of full-smoke rows/families against the committed R2-01 smoke.
