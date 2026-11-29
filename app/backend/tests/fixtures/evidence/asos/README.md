# ASOS public-pilot fixtures

These files are deterministic aggregate-only subsets of the **ASOS Digital
Experiments Dataset** by C. H. Bryan Liu, Angelo Cardoso, Paul Couturier, and
Emma J. McCoy (2021), DOI `10.17605/OSF.IO/64JSB`.

- Source: <https://osf.io/64jsb/>
- Original Parquet: <https://osf.io/download/62t7f/>
- License: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Original SHA-256:
  `bdf88b27185d3f7e65912cbb421129a32ae347c2fb0d9442fe54d74266551524`

The source has 78 real online experiments. These three subsets were selected
without looking at outcomes: from the 54 complete experiments with one
treatment and four metrics, sort by the terminal Metric 1 total sample size and
take the nearest 25th, 50th, and 75th percentile ranks (14, 28, and 41).

| Experiment | Rows | SHA-256 |
| --- | ---: | --- |
| `d53f0e` | 184 | `b190ce2e295e72e79bc77289af38d7e3d8c95373350262a5711fce5c3dc9a78b` |
| `26bd38` | 272 | `f71c7a8b617ff000ce61f6fd6692a48f7632eee065dc8321bdf62ac0a54452b3` |
| `834947` | 340 | `8d345cc311258bb8e6e413e99f7c80ce3c0110219f42c254c9b5cf0c4f3d9953` |

Each subset retains the complete sorted time series for one experiment, one
treatment, and all four aggregate metrics. They are modified extracts of the
CC BY 4.0 source and retain the same license.

These files are `public_benchmark` evidence with `partner_approved=false`.
They do not represent design-partner adoption and do not change Gate 3.

## Deterministic ABX benchmark artifacts

`benchmark-context.json` records the explicit retrospective harness assumptions
needed by the ABX protocol schema but unavailable from the published extract.
Its fixed timestamps are reproducibility anchors, not partner timing evidence.
The context does not reconstruct ASOS's original protocol or hidden metric
semantics.

Each file under `bundles/` contains one protocol, run, source, terminal query,
four metric documents, and four aggregate-only mean-difference estimates. No
decision, finding, raw Parquet row, local path, or secret is included.

| Experiment | Archive SHA-256 | Trialmark bundle ID |
| --- | --- | --- |
| `d53f0e` | `f05956c7366ad643a1c24f9673ee6376df27c0cb2e235a2ca123feda0dae521d` | `sha256:45ecfd885dd15bdeb918763504f79deaa6968a57b6836217933c25ef8aa2367b` |
| `26bd38` | `cdf8a6a90fd7ec46dba24f4f3603acf279110bc01e3a685dc3746422dfe3ad19` | `sha256:28d1944858bc3c3db14f88ee6fc14ab4b15f7fe23aac0f8c9894819249bb9aaf` |
| `834947` | `1b4545e15ab2c82d35bb3c6cafafef42d7ec7d18f0cb114fdebde413daa48742` | `sha256:607521bf69befa46b1aee84727397ad3d4ce954d8de0090f35119db20cc85f8f` |

The archive bytes bind the runtime environment: `runner.dependency_lock_digest`
is `sha256(app/backend/requirements.txt)`. A deliberate runtime-lock change
therefore re-packs these bundles and rotates the digests above. The table was
last rotated on 2026-11-16 because the runtime lock moved certifi to
2026.10.23 and Pillow to 13.0.0 to clear their published advisories. Only
the lock provenance and its dependent digests changed; all numerical results
and the packer source are unchanged. The seven derived ABX 0.1 conformance
archives were regenerated from the updated `d53f0e.tmk` source.

The Archive SHA-256 column identifies the committed file, not every faithful
re-pack of it: per ADR 0004 the bundle ID is the identity, because the ZIP byte
stream also carries the deflate output of whatever zlib the interpreter links
against. CPython 3.14 compresses these same members to a different size than
3.13 does, so `test_packs_deterministic_offline_asos_public_benchmark` compares
a fresh pack member by member and pins the bundle ID, and pins the archive
digest against the committed file alone.

All three bundles verify offline with schema, integrity, reference, lineage,
and privacy verdicts passing. `statistical_validity` remains `not_asserted`,
and Gate 3 remains `PIVOT` until real partner evidence exists.
