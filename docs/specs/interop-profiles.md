# Trialmark interoperability profiles 1.0

Status: repository-local mapping contract. These profiles are not third-party certification.
They do not certify Trialmark, ABX, OpenLineage, RO-Crate, or dbt compatibility.

## Shared export boundary

An exporter first runs the normal offline ABX verifier and refuses any archive
whose complete base verdict is not valid. Successful output is RFC 8785
canonical JSON, so an unchanged archive and profile version produce identical
bytes.

Both profiles carry the same normalized content-bindings object:

| Binding group | Preserved values |
| --- | --- |
| Bundle | bundle id and protocol revision digest |
| Members | path, role, and manifest-bound member digest |
| Run | run id, protocol revision, runner build digest, and dependency-lock digest |
| Sources | snapshot id, member digest, schema digest, and fingerprint |
| Queries | query id, statement and parameter digests, source snapshot, and aggregate-input digests |
| Metrics | metric id, member digest, definition digest, and source snapshot |
| Estimates | member/content digests plus metric, protocol, query, source, runner, and run bindings |

The profile readers recover this object exactly. That round trip does not reconstruct a complete ABX archive.
Presentation metadata, statistical values, and member bytes remain in the source `.tmk` file.

## OpenLineage 2-0-2 mapping profile

`trialmark export openlineage` emits one RunEvent with
`schemaURL=https://openlineage.io/spec/2-0-2/OpenLineage.json`. The ABX
completion time becomes `eventTime`; terminal success/failure selects the event
type; a UUIDv5 derived from bundle and ABX run identity becomes `run.runId`.
Source snapshots are input datasets and the ABX bundle is the output dataset.

The `run.facets.trialmark_abx` custom run facet declares its producer and schema
URI and carries the complete normalized object as `contentBindings`. This is an
OpenLineage 2-0-2 mapping profile, not a claim that ABX is an OpenLineage-native
event store or that an independent OpenLineage suite certified the output.

## RO-Crate 1.3 mapping profile

`trialmark export ro-crate` emits JSON-LD with the RO-Crate 1.3 context. Its
graph contains the required `ro-crate-metadata.json` descriptor, a root Dataset
with `datePublished`, and one `trialmark-content-bindings.json` File entity.
The File entity declares the Trialmark profile URI and stores the normalized
object under the absolute Trialmark content-bindings property.

This is an RO-Crate 1.3 mapping profile, not an archival replacement for the
ABX container and not an independent RO-Crate conformance determination.

## dbt manifest v12 import profile

`trialmark import dbt` accepts a file only when
`metadata.dbt_schema_version` identifies v12 and the complete artifact validates
against the vendored official schema whose SHA-256 is pinned by the importer.
The caller must select one resource and may name metric descendants. Only
bounded lineage fields are returned; absolute root paths and owner email
addresses are not projected.

`app/backend/tests/fixtures/dbt/manifest/v12/manifest.json` is a
repository-authored, schema-valid dbt-generated-shape fixture. It exercises the
real v12 artifact format but is not represented as a third-party artifact,
adoption record, or certification result.

## Commands

```text
trialmark export openlineage analysis.tmk --out openlineage.json
trialmark export ro-crate analysis.tmk --out ro-crate-metadata.json
trialmark import dbt manifest.json --select seed.analytics.orders --metric metric.analytics.conversion_rate
```
