# Calibration evidence (MODELLED/SYNTHETIC)

The R2-02 holdout confirmed all 30 candidate floors on the tested grid.
Five below-floor cells failed the type I error check. [Confirmation results](#r2-02-holdout-confirmation)

Full smoke on `500815f1`: 183,600 trajectories across 918 executable
scenarios, 200 repeats each; INCONCLUSIVE, exit 2, 1462.410 s.
Working hypotheses: 0 PASS, 0 FAIL, 698 INCONCLUSIVE; 0 had refused reads.

[Specification](../specs/calibration-battery.md) · [JSON report](r2-01-smoke-2026-11-17.json).

| Family | Working cells | PASS | FAIL | INCONCLUSIVE |
| --- | ---: | ---: | ---: | ---: |
| kernel/type_i | 8 | 0 | 0 | 8 |
| kernel/noncoverage | 16 | 0 | 0 | 16 |
| obf/type_i | 62 | 0 | 0 | 62 |
| msprt/type_i | 74 | 0 | 0 | 74 |
| msprt/noncoverage | 148 | 0 | 0 | 148 |
| cuped/type_i | 36 | 0 | 0 | 36 |
| cuped/noncoverage | 72 | 0 | 0 | 72 |
| ship/false_ship | 282 | 0 | 0 | 282 |

All 394 stress and 222 unsupported hypotheses remain in the inventory;
they do not enter working families. Refused reads remain in the
denominator. Rate intervals are descriptive Clopper-Pearson intervals
(an envelope when outcomes are unknown), not simultaneous bounds.

Smoke has insufficient sensitivity at the approved 6% detection ceiling.
It does not establish error control, select a per-look floor or admit a
method. The later standard and holdout runs have their own results below.

## R2-01b: measured parallel execution

The present INCONCLUSIVE verdict reflects the 200-repeat smoke budget; it is
not evidence of a defect in a statistical method. The approved standard budget
is 100,000 repeats per scenario, sized for the required detection sensitivity.
It does not guarantee a PASS: detected violations or refused reads still matter.

The R2-01b acceptance run used 12 spawned workers on the 18-logical-CPU Windows
host, chunk size 200, batch size 32 and all five subjects, with one thread per
scientific library. All 918 executable scenarios completed their 200 trajectories
(183,600 total). End-to-end wall time was **313.018 s**; the report's execution
timer was 310.991 s (it starts after imports and provenance collection).

Exact comparison against the committed R2-01 smoke found **identical `rows`
(all 1,314), `families` (all 8) and manifest digest**. The verdict remains
INCONCLUSIVE, exit 2: 0 working PASS, 0 FAIL, 698 INCONCLUSIVE. Execution controls
changed neither any production call nor any statistical result.

| Subject | Sum of scenario wall seconds | Share of summed seconds |
| --- | ---: | ---: |
| kernel | 2.626 | 0.08% |
| obf | 176.798 | 5.21% |
| msprt | 53.539 | 1.58% |
| cuped | 37.952 | 1.12% |
| ship | 3125.775 | 92.02% |
| Total | 3396.691 | 100% |

These are sums of chunk wall times, which overlap across workers; they are
neither CPU seconds nor end-to-end runtime. They include generation, subject
calls, scheduling delays and cold per-process boundary-cache costs. This full
200-repeat parallel measurement replaces the preliminary 10-repeat sequential
timing hypothesis; those different workloads need not have the same proportions.
The largest observed process peak working set was 118.81 MiB, well below 1 GiB
(Windows process-tree sampling, including the parent).

For the matched continuous ship modes (126 scenarios each), probability-absent
summed to **1477.189 s**, probability-present to **1476.600 s**. Both call the same
production comparison before the absent mode removes the optional probability.
The battery still computes the continuous posterior in both modes. These timings
do not isolate the posterior or establish it as the dominant per-read cost;
they also include the production interval/statistic calculations. No production
numerical optimization or subject shortcut was made.

The old sequential smoke gives a **linear projection** of
`1462.410 * (100000 / 200) / 3600 = 203.113 hours` for standard. Using the new
12-worker end-to-end measurement gives a **linear projection** of
`313.018 * (100000 / 200) / 3600 = 43.475 hours`. Neither is a measured standard
runtime or a speed guarantee: initialization/cache costs, host contention and
scheduling do not necessarily scale linearly. The 43.475-hour figure is
superseded: the quick run below measured sustained throughput about 3.6 times
lower than the short smoke suggested. Approved budgets, margins, ceiling, power,
families, manifest and seed derivation remain unchanged; there is no repeat override.

Reproduce the acceptance run with
`python scripts/run_calibration_battery.py --tier smoke --workers 12 --output <report>.json`
and compare its `rows` and `families` with the committed smoke report; they must be
equal. Header digests, timestamps and the `execution` section may differ. The local
report and log of the recorded run are `.tmp/r201b-smoke-w12.{json,log}` (untracked).
The host is an Intel Core Ultra 5 125H (14 cores: 4 performance with two threads
each, 10 efficiency), so 12 workers yield about 4.7x, not 12x, over the sequential smoke.

Verification: the new execution tests first produced 3 failures and 4 setup
errors for the missing execution controls (5 argument-rejection checks passed).
The final `python -m pytest scripts/tests -q` run passed **47 tests**, including
real-subject equality at 1/2/3 workers, chunk sizes 1/3/7/32, selection with fixed
families, idle checkpoints, KeyboardInterrupt/SIGINT, worker exceptions and abrupt
worker exit. Both interruption/error paths retain only whole completed chunks,
keep every planned hypothesis and leave no workers alive. Ruff passed.

An independent re-run outside the implementer's sandbox, in the normal user
session without helper plugins, also passed all 47 tests; it confirmed the equal
rows, families and per-scenario refusal/blocked-read diagnostics. Worker IPC uses
authenticated loopback sockets rather than multiprocessing's default named pipes,
which a restricted Windows sandbox token cannot reopen; both environments work.

## Quick tier, non-ship subjects: O'Brien-Fleming FAIL

Command on `b7a0ee3d`: `--tier quick --workers 12 --subjects kernel,obf,msprt,cuped`.
All 456 selected scenarios completed 10,000 trajectories (4,560,000 total); status
complete; report timer 4130.475 s (about 69 minutes). Verdict **FAIL, exit 1**.
Report: [JSON](r2-01-quick-nonship-2026-11-17.json); ship cells were not executed
and stay INCONCLUSIVE with unchanged family sizes.

| Family | Working cells | PASS | FAIL | INCONCLUSIVE |
| --- | ---: | ---: | ---: | ---: |
| kernel/type_i | 8 | 0 | 0 | 8 |
| kernel/noncoverage | 16 | 0 | 0 | 16 |
| obf/type_i | 62 | 0 | **4** | 58 |
| msprt/type_i | 74 | 0 | 0 | 74 |
| msprt/noncoverage | 148 | 0 | 0 | 148 |
| cuped/type_i | 36 | 0 | 0 | 36 |
| cuped/noncoverage | 72 | 0 | 0 | 72 |

No working row had refused reads. INCONCLUSIVE is expected at quick: its detection
limit (about 6.6-6.7%) exceeds the approved 6% ceiling. A FAIL is conclusive at any
tier because the Holm-adjusted test rejects the 5.5% bound.

| Failing working cell (OBF type I, 20/80 allocation) | Rate | 95% CP interval | Holm p |
| --- | ---: | --- | ---: |
| lognormal, 200 users, 1 look | 7.90% | 7.38-8.45% | 1.3e-21 |
| Pareto(3), 200 users, 1 look | 7.45% | 6.94-7.98% | 1.4e-14 |
| Pareto(3), 1,000 users, 5 looks | 7.07% | 6.58-7.59% | 1.3e-9 |
| lognormal, 1,000 users, 5 looks | 6.58% | 6.10-7.08% | 1.3e-4 |

All four cells combine a heavy-tailed outcome with the 20/80 allocation, so the
control arm is small (40 users at the 200-user read). The equivalent 50/50 cells and
the normal outcome do not fail. The one-look cells are a single fixed-horizon read;
the defect is therefore not specific to sequential boundaries. As bound in the
specification, the OBF subject compares the production Welch statistic with the
normal-scale boundary (1.959964 at one look).

Independent check (controller, NumPy, 200,000 replicates, Welch statistic against
1.959964): lognormal 40 vs 160 users 7.30% (upper tail 6.58%, lower 0.72%); Pareto(3)
40 vs 160 users 7.45% (6.83% / 0.62%); both at 100 vs 100 users 4.8% / 4.5%; normal
40 vs 160 users 5.45%. The inflation is one-sided: false wins go to the larger arm.
This reproduces the battery's magnitude and direction, so it is a property of the
method in this domain, not of the battery adapter. With the Welch-df t critical
value instead of 1.96 (the fixed-horizon continuous analysis), the same simulation
still gives 7.02% (lognormal) and 7.14% (Pareto): the inflation comes from skewness
with unequal arms, not from the normal boundary. That fixed-horizon path is not a
battery subject; this figure is the controller's simulation, not battery evidence.

Status: a finding inside the declared working domain (at least 30 users per arm).
The domain is not narrowed after the fact. Per the plan, the affected method is
investigated before any correction; a guard or numerical change in legacy statistics
needs owner decision 2. R2-02 must derive the per-look floor with this skewness and
allocation effect in scope.

Measured runtime: the summed scenario seconds were 48,924 s (OBF 30,655, mSPRT 13,943,
CUPED 4,140, kernel 187), about 3.6 times the smoke-based expectation for the same
work. The likely cause, not verified, is the laptop's sustained power limit after
short turbo bursts. Linear projections on this host, not measurements: standard
for these four subjects about 11.5 hours; ship quick about 13 hours and ship
standard about 130 hours, using the smoke ratio of ship to non-ship seconds.

Standard execution and assessment remain separate work. R2-02 floor confirmation
must use the reserved independent seed 20261118.

## Standard tier, non-ship subjects: O'Brien-Fleming FAIL confirmed

Command on `005ca225`, from the frozen worktree `.tmp/r201-standard-wt`:
`--tier standard --workers 12 --subjects kernel,obf,msprt,cuped --cap-seconds 36000`,
root seed 20261117. All 456 selected scenarios completed 100,000 trajectories
(45,600,000 total); status complete. Verdict **FAIL, exit 1**.
Report: [JSON](r2-01-standard-nonship-2026-11-20.json); ship cells were not executed
and stay INCONCLUSIVE with unchanged family sizes.

| Family | Working cells | PASS | FAIL | INCONCLUSIVE |
| --- | ---: | ---: | ---: | ---: |
| kernel/type_i | 8 | 8 | 0 | 0 |
| kernel/noncoverage | 16 | 16 | 0 | 0 |
| obf/type_i | 62 | 55 | **7** | 0 |
| msprt/type_i | 74 | 73 | 0 | 1 |
| msprt/noncoverage | 148 | 146 | 0 | 2 |
| cuped/type_i | 36 | 36 | 0 | 0 |
| cuped/noncoverage | 72 | 72 | 0 | 0 |

The committed JSON is the run output without its `checkpoint` key, the 95 MB
chunk ledger that only resume reads (228,000 chunks, identity digest
`sha256:1245fa9fce5c83d718f2a285bf37656efd42822e8999d3c87c44168d60aa795a`).
Every other key is unchanged. The full local output `.tmp/r2-standard-nonship.json`
(untracked, 90,439,065 bytes) has SHA-256
`2c0117921dc55578066aa9d02c573c5c96abfc225575aadf66669d396e500744`.

| Failing working cell (OBF type I, 20/80 allocation) | Rate | 95% CP interval | Holm p | Quick |
| --- | ---: | --- | ---: | --- |
| Pareto(3), 200 users, 1 look | 7.34% | 7.18-7.51% | 9.4e-130 | FAIL, 7.45% |
| lognormal, 200 users, 1 look | 7.34% | 7.18-7.50% | 1.7e-129 | FAIL, 7.90% |
| Pareto(3), 1,000 users, 5 looks | 6.93% | 6.77-7.09% | 9.8e-80 | FAIL, 7.07% |
| lognormal, 1,000 users, 5 looks | 6.64% | 6.49-6.80% | 5.9e-52 | FAIL, 6.58% |
| Pareto(3), 1,000 users, 1 look | 6.10% | 5.95-6.25% | 1.1e-14 | INCONCLUSIVE, 6.01% |
| ratio, 200 users, 1 look | 5.86% | 5.72-6.01% | 1.9e-5 | INCONCLUSIVE, 5.75% |
| lognormal, 1,000 users, 1 look | 5.83% | 5.68-5.97% | 2.1e-4 | INCONCLUSIVE, 5.67% |

The four quick failures reproduce at similar rates. The three new ones were
INCONCLUSIVE at quick with similar rates; standard's detection limit (5.82%)
resolves them. All seven combine the 20/80 allocation with a skewed outcome; every
other OBF cell passes, including every 50/50 cell (largest 50/50 rate 5.25%,
Bernoulli(0.10), 200 users, one look). This confirms the quick finding and adds the
ratio outcome. R2-02 already covers it: ratio OBF is in its grid
(`docs/specs/per-look-floor.md`, outcome classes). No new owner decision arises.

mSPRT has three INCONCLUSIVE rows, all Bernoulli(0.01), 1,000 users, 50/50, one
look: 4 (null) and 2 (shift) of 100,000 reads were refused as `nonpositive_variance`
(an arm without conversions). Their rates are 0.07-0.14%, far below the 5.5% bound,
but under the approved rule any refused read makes a row INCONCLUSIVE. Every other
row with refused reads is outside the working scope. Kernel and CUPED pass
every working cell.

Independent check: SciPy `binomtest` (one-sided p against 5.5%, two-sided exact
interval) and statsmodels Holm reproduced every working row's p-values, intervals
and verdicts and the overall verdict; every denominator, read count and code digest
(against `005ca225`) matched. 0 discrepancies; largest interval difference 4.9e-13.
Script: `.tmp/r201-standard-check.py` (untracked).

Execution, **MEASURED**: two segments. The first started 2026-11-19 08:07 local and
ran 34,641 s to its last checkpoint; a host restart at 17:46 stopped it without a
closing record, so its segment entry stays `running` with `ended_at` null, and its
unfinished chunks were recomputed on resume. The resume (18:03) completed after
29,812 s. Cumulative wall time 64,453 s (17.9 hours) against the 11.5-hour
projection. The first segment completed 8,937,000 replicates (258 per second; kernel
and most OBF cells), the second 36,663,000 (1,230 per second; quick averaged 1,104).
Summed scenario seconds against ten times quick: kernel 12,485 (6.7x), OBF 500,130
(1.6x), mSPRT 72,733 (0.5x), CUPED 42,441 (1.0x). The cause of the slow first
segment is not verified; it ran in the daytime at BelowNormal priority, and
foreground use of the laptop would be consistent with it. The R2-02 projections
assume an idle host.

## R2-02 derivation: candidate floors frozen

Command on `005ca225`, from the frozen worktree `.tmp/r201-standard-wt`:
`scripts/run_per_look_floor.py --phase derivation --tier standard --root-seed 20261119
--workers 12 --batch-size 32 --cap-seconds 36000`. All 196 scenarios completed 100,000
trajectories (19,600,000 total); status complete. Battery verdict **FAIL, exit 1**;
floor status **`CANDIDATES_FROZEN`**. Report: [JSON](r2-02-derivation-2026-11-21.json).

The FAIL comes from cells below the candidates and does not prevent freezing
(`docs/specs/per-look-floor.md`, "Operator runbook"). A candidate is not a floor:
nothing is admitted until the confirmation on the reserved root 20261118 completes
with every cell at or above the candidates passing.

| Family | Working cells | PASS | FAIL | INCONCLUSIVE |
| --- | ---: | ---: | ---: | ---: |
| obf/type_i | 84 | 75 | **3** | 6 |
| msprt/type_i | 84 | 78 | 0 | 6 |
| msprt/noncoverage_at_zero | 84 | 78 | 0 | 6 |
| fixed_horizon/type_i | 28 | 24 | **2** | 2 |

Candidates, in users of the smaller arm at the first read. Each is the smallest grid
size from which every cell of its subject, class and band passes with an observed rate
of at most 5.40% (`F` in the specification). All 30 entries have a candidate; none is
`NO_FLOOR_IN_TESTED_RANGE`.

| Class | Band | Tested grid | OBF | mSPRT | Fixed horizon |
| --- | --- | --- | ---: | ---: | ---: |
| Bernoulli(0.01) | balanced, 50/50 | 500, 1,000 | 1,000 (top) | 1,000 (top) | 1,000 (top) |
| Bernoulli(0.01) | unequal, 20/80 | 500, 1,000 | 500 | 500 | 500 |
| Bernoulli(0.10) | balanced, 50/50 | 50, 200 | 200 (top) | 200 (top) | 200 (top) |
| Bernoulli(0.10) | unequal, 20/80 | 50, 200 | 50 | 50 | 50 |
| Normal | balanced, 50/50 | 100, 200 | 100 | 100 | 100 |
| Normal | unequal, 20/80 | 100, 200 | 100 | 100 | 100 |
| Lognormal and Pareto(3) | balanced, 50/50 | 200, 1,000, 2,000 | 200 | 200 | 200 |
| Lognormal and Pareto(3) | unequal, 20/80 | 200, 1,000, 2,000 | 2,000 (top) | 200 | 2,000 (top) |
| Ratio | balanced, 50/50 | 200, 500 | 200 | 200 | 200 |
| Ratio | unequal, 20/80 | 200, 500 | 200 | 200 | 200 |

"(top)" marks the eight candidates at the largest tested size: their envelope is that
one point. The other 22 sit at the smallest tested size: no lower point was tested, and
nothing follows for sizes below them.

Two things moved a candidate above the smallest size.

Heavy tails at 20/80, for O'Brien-Fleming and the fixed horizon: the allocation and
outcome shape of the R2-01 failures. Five cells fail, all with 200 users in the smaller
arm:

| Failing working cell (20/80, 200 users in the smaller arm) | Rate | 95% CP interval | Holm p |
| --- | ---: | --- | ---: |
| OBF, Pareto(3), 1 look | 6.17% | 6.02-6.32% | 4.0e-18 |
| OBF, Pareto(3), 5 looks | 5.86% | 5.71-6.00% | 4.3e-5 |
| OBF, lognormal, 1 look | 5.82% | 5.67-5.97% | 4.9e-4 |
| Fixed horizon, Pareto(3) | 5.93% | 5.79-6.08% | 3.9e-8 |
| Fixed horizon, lognormal | 5.83% | 5.68-5.97% | 1.0e-4 |

Four more cells pass the battery and miss the 5.40% derivation buffer: OBF lognormal,
200 users, 5 looks (5.64%); OBF Pareto(3), 200 users, 20 looks (5.56%); and Pareto(3)
at 1,000 users with one look, OBF (5.45%) and fixed horizon (5.44%). The last two put
both candidates at 2,000, where the largest rate is 5.17% (OBF) and 5.34% (fixed
horizon). mSPRT is not affected: its largest rate in this band is 2.02%. Ratio at
20/80 passes from 200 users (largest rate 5.16%, fixed horizon).

Balanced binary cells at the smallest size. All 20 INCONCLUSIVE rows are
Bernoulli(0.01) at 500 users per arm and Bernoulli(0.10) at 50, both 50/50 with 5
expected conversions per arm: between 1 and 8 reads per row were refused as
`nonpositive_variance`, a read with no conversion in either arm (62 refused reads in
14 scenarios). Their rates are at most 5.07% (OBF, fixed horizon) and 1.45% (mSPRT),
but any refused read prevents PASS, so the candidate is the next size. No 20/80 cell
and no cell at the larger size had a refused read.

Independent check: SciPy `binomtest` and statsmodels Holm reproduced every row's
p-values, intervals and verdicts and the overall verdict; the floor rule applied to
the rows reproduced all 30 candidates with their tested sizes and their top-point and
no-lower-point flags; every denominator, read count and code digest (207 sources
against `005ca225`) matched. 0 discrepancies; largest interval difference 4.8e-13.
Not recomputed: the `candidate_floors` digest
`sha256:d75ef007e286e0199906410b0d7f82c7f5bc38015f80ff77e22f8e6d272d33fd`.
Script: `.tmp/r202-derivation-check.py` (untracked).

The committed JSON is the run output without its `checkpoint` key (98,000 chunks,
identity digest
`sha256:074e57b2dbb52c44ff05caefd09e01768973cdeb3dd839500a80eda3e4b3def4`). Every
other key is unchanged. The full local output `.tmp/r2-02-derivation.json` (untracked,
88,282,905 bytes) has SHA-256
`a3d85f00093e6cb88279947dda24b33a0855ca61114ae10a0ec5b9787eb0afc7`. Confirmation
reads its candidates from that file, so it must stay in place.

Execution, **MEASURED**: three segments. The first started 2026-11-20 03:59 local and
ran 24,626 s to its last checkpoint; a system-initiated host restart at 10:54 stopped
it without a closing record after 47 of 196 scenarios, so its segment entry stays
`running` with `ended_at` null. The resume at 11:23 left at the 10-hour cap after
35,940 s with `paused`, 137 of 196 scenarios. The resume at 03:30 on 2026-11-21
completed after 9,936 s, at 06:16. Cumulative wall time 70,502 s (19.6 hours) against
the 17.09-hour projection. Summed scenario seconds: OBF 560,670, mSPRT 124,136, fixed
horizon 11,712.

## R2-02 holdout confirmation

All **30 frozen floors** passed on the reserved seed `20261118`. Each floor is
the minimum number of users in the smaller arm at the first read for its method,
outcome class and allocation band in the derivation table above. The evidence
covers the tested sizes, allocations (50/50 and 20/80) and schedules. For eight
floors, only the largest tested size qualified. [Paired derivation and confirmation rows](r2-02-confirmation-2026-11-27.json)

| Holdout rows | PASS | FAIL | INCONCLUSIVE |
| --- | ---: | ---: | ---: |
| At or above the frozen floor | 244 | 0 | 0 |
| Below the frozen floor | 11 | 5 | 20 |

The overall battery returned **FAIL** (exit 1). All five failures occurred at
20/80 allocation with 200 users in the smaller arm. The table shows the observed
type I error rate over 100,000 null trajectories for each failing cell.

| Method and reads | Lognormal | Pareto(3) |
| --- | ---: | ---: |
| O’Brien–Fleming, 1 read | 5.956% | 6.157% |
| O’Brien–Fleming, 5 reads | — | 5.797% |
| Fixed horizon, 1 read | 5.790% | 5.993% |

All 20 inconclusive rows came from balanced binary designs with five expected
conversions per arm. Fourteen scenarios recorded 55 refusals due to
nonpositive variance. Every required read at or above a floor was evaluated.

The two segments ran for 45,472 seconds in total (12.6 hours) on `005ca225`.
The last segment finished on 2026-11-27 at 18:29 Toronto time. All 196 scenarios
completed 100,000 trajectories each. The holdout is consumed.

Independent checks using SciPy exact binomial tests and intervals and statsmodels
Holm adjustment reproduced all 280 row verdicts. Each row matched its manifest,
checkpoint counts and paired derivation entry. All 30 floor decisions matched
after regrouping the rows by the frozen candidates. On `c421ce11`, the 26 rounded
O’Brien–Fleming boundaries for 1, 5 and 20 looks at alpha 0.05 matched the frozen run.

The archived JSON contains all fields except the local resume checkpoint.
Its SHA-256 is `a46da9042e3c410406cb82ea7cdf6a5c20746aeed5e21cc782a3d875fc1fa0e0`.
The full output, including its 98,000 chunks, has SHA-256
`905dc971fef8bf71ca9a1f0ff5a7d637fefcd42d2b0431126cbd8dd99794ed0c`.
