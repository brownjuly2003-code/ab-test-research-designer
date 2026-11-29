# Modelled participant report

SIMULATED / MODELLED

Scenario arithmetic only; not a real-world Gate 3 verdict or adoption measurement.
No commands or bundle verification are implied by modelled completion counts.

Source digest (validated model JSON, SHA-256): `5719c5233334132a1065f6a84abdd41371c9085da4edd48813a7b5db6f160438`

Provenance: Fictional dialogues generated with gpt-6-astra and transcribed into structured scenarios with additional synthetic numeric fixtures on 2026-09-12.

## Assumptions

- All participants, events, inputs, and outcomes are fictional. Original dialogues explicitly state that commands were not run.
- Numeric inputs below are newly constructed fixtures, not numbers from the dialogues or measured product results.
- One bundle is assumed for each dialogue saying a bundle was obtained; no archive bytes or bundle identity were supplied.
- Preparation and time-to-bundle values are null because the dialogues contain no timings. Follow-up delay is only described as several days.
- Reviewing an existing bundle is separate from starting a new test. Unknown events are not inferred.
- The orders-per-visitor fixture is numerically plausible but semantically incompatible with the binary assigned-user profile. Numeric validation alone cannot identify that substitution.

## Scenario outcomes

| Indicator | Participants / cohort |
| --- | --- |
| Bundle obtained | 2/3 |
| Returned to review the same bundle | 1/3 |
| Started a new test | 0/3 |
| Known time to bundle | 0/3 |

Modelled bundle census: 2; actual artifacts: not recorded.
Median time to bundle: unknown; missing timings are not zero.

No pass/fail threshold is imposed on these three constructed scenarios.
They identify engineering cases; their proportions do not estimate a population.

## Follow-up and barriers

### iva (growth analyst)

Source section: Ива — продуктовый аналитик роста

Several scenario days later, reviewed the same bundle with the product owner, discussed the denominator and deferred rollout; did not start a new test.

Barrier: Needs protocol preparation help and instructions for the reviewer; verification can be confused with approval of the treatment.

### lis (experimentation consultant)

Source section: Лис — консультант по экспериментам

Did not return. Kept the data-definition questions; the client retained a revenue report.

Barrier: Orders include repeats, assigned-user binary aggregates are unavailable, and the main question is revenue.

### kedr (experiment-platform lead)

Source section: Кедр — руководитель платформы экспериментов

Did not reopen the bundle or start a new test. Integration is outside the near-term scenario priorities.

Barrier: Needs automatic export, an export owner, guardrail metrics and a link to the complete experiment decision.

## Engineering follow-up

1. Supply a synthetic preparation and reviewer guide: explicit metric semantics, protocol help, and an explanation that verification does not approve rollout.
2. Exercise the orders-versus-users trap: plausible counts alone cannot establish a binary outcome definition.
3. Keep automated export and links to the full experiment decision as a separate platform integration candidate; the binary profile now covers guardrail metrics (`docs/specs/guardrail-metrics.md`) but not revenue, and a synthetic export can declare an unsigned owner (`docs/specs/export-ownership.md`).

Reproduce: `python scripts/report_modelled_cohort.py --check`.
