# Documentation map

This repository contains two related tracks. Use this page to avoid mixing the
published legacy product with the experimental Trialmark prerelease.

## Trialmark (experimental)

Trialmark is the active evidence-layer work. This prerelease has no backward compatibility guarantee.

- [Review a modelled experiment and verify its ZIP](../README.md#review-a-modelled-experiment)
- [Target architecture](architecture/TRIALMARK_ARCHITECTURE.md)
- [Modular-monolith ADR](adr/0003-evidenceos-modular-monolith.md)
- [Bundle and integrity ADR](adr/0004-abx-container-and-integrity.md)
- [Trialmark naming ADR](adr/0005-trialmark-rename.md)
- [Format identifiers ADR](adr/0006-abx-format-identifiers.md)
- [Format evolution and 0.1 compatibility](adr/0007-abx-format-evolution.md)
- [ASOS tamper walkthrough](article/trialmark-asos-tamper-demo.md)
- [ABX 0.1 format and standalone verifier](specs/trialmark-abx-0.1.md)
- [Declared design conformance and explicit CLI policy](specs/design-conformance.md)
- [Statistical replay from bound binary aggregates](specs/statistical-replay.md)
- [Conformance corpus](../conformance/abx/0.1/corpus.json)
- [OpenLineage, RO-Crate, and dbt profiles](specs/interop-profiles.md)

The root [README](../README.md) describes the supported CLI and the current
implemented boundary. The architecture document clearly labels target-only
surfaces that are not implemented.

## AB Test Research Designer (stable legacy release)

Version 1.3.1 is the published, feature-frozen baseline.

- [Architecture](ARCHITECTURE.md)
- [API reference](API.md)
- [Product rules](RULES.md)
- [Runbook](RUNBOOK.md)
- [Deployment](DEPLOY.md)
- [Production operations](PRODUCTION.md)
- [Release checklist](RELEASE_CHECKLIST.md)

## Releases and history

- [Changelog](../CHANGELOG.md)
- [Project history](HISTORY.md)
- Final release notes: [v1.0.0](RELEASE_NOTES_v1.0.0.md),
  [v1.1.0](RELEASE_NOTES_v1.1.0.md),
  [v1.2.0](RELEASE_NOTES_v1.2.0.md),
  [v1.3.0](RELEASE_NOTES_v1.3.0.md), and
  [v1.3.1](RELEASE_NOTES_v1.3.1.md)
