from __future__ import annotations

import importlib
import json
import uuid
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

from app.backend.app.evidence.abx import canonical_json_bytes
from app.backend.app.evidence.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
ABX_BUNDLE = (
    REPO_ROOT
    / "app"
    / "backend"
    / "tests"
    / "fixtures"
    / "evidence"
    / "asos"
    / "bundles"
    / "d53f0e.tmk"
)
INVALID_ABX_BUNDLE = (
    REPO_ROOT / "conformance" / "abx" / "0.1" / "invalid" / "digest-mismatch.tmk"
)
DBT_FIXTURE = (
    REPO_ROOT
    / "app"
    / "backend"
    / "tests"
    / "fixtures"
    / "dbt"
    / "manifest"
    / "v12"
    / "manifest.json"
)
INTEROP_SPEC = REPO_ROOT / "docs" / "specs" / "interop-profiles.md"
METRIC_ID = "metric.analytics.conversion_rate"
SEED_ID = "seed.analytics.orders"


def _interop() -> ModuleType:
    return importlib.import_module("app.backend.app.evidence.interop")


def _json_member(archive: zipfile.ZipFile, path: str) -> dict[str, Any]:
    value = json.loads(archive.read(path))
    assert isinstance(value, dict)
    return cast(dict[str, Any], value)


def _expected_content_bindings() -> dict[str, Any]:
    with zipfile.ZipFile(ABX_BUNDLE) as archive:
        manifest = _json_member(archive, "manifest.json")
        entries = cast(list[dict[str, Any]], manifest["entries"])
        role_documents = [
            (entry, _json_member(archive, cast(str, entry["path"])))
            for entry in entries
            if entry["role"] in {"run", "source", "metric", "estimate"}
        ]

    run = next(document for entry, document in role_documents if entry["role"] == "run")
    sources = [
        {
            "fingerprint": document["fingerprint"],
            "member_digest": entry["digest"],
            "schema_digest": document["schema_digest"],
            "source_snapshot_id": document["source_snapshot_id"],
        }
        for entry, document in role_documents
        if entry["role"] == "source"
    ]
    metrics = [
        {
            "definition_digest": document["definition_digest"],
            "member_digest": entry["digest"],
            "metric_id": document["metric_id"],
            "source_snapshot_id": document["source_snapshot_id"],
        }
        for entry, document in role_documents
        if entry["role"] == "metric"
    ]
    estimates = [
        {
            "content_digest": document["content_digest"],
            "estimate_id": document["estimate_id"],
            "lineage": {
                "metric": {
                    "metric_digest": document["lineage"]["metric"]["metric_digest"],
                    "metric_id": document["lineage"]["metric"]["metric_id"],
                },
                "protocol_revision_id": document["lineage"]["protocol_revision_id"],
                "query_ids": document["lineage"]["query_ids"],
                "runner": {
                    "build_digest": document["lineage"]["runner"]["build_digest"],
                    "dependency_lock_digest": document["lineage"]["runner"][
                        "dependency_lock_digest"
                    ],
                },
                "source_snapshot_ids": document["lineage"]["source_snapshot_ids"],
            },
            "member_digest": entry["digest"],
            "run_id": document["run_id"],
        }
        for entry, document in role_documents
        if entry["role"] == "estimate"
    ]
    queries = [
        {
            "input_aggregate_digests": query.get("input_aggregate_digests", []),
            "parameters_digest": query["parameters_digest"],
            "query_id": query["query_id"],
            "source_snapshot_id": query["source_snapshot_id"],
            "statement_digest": query["statement_digest"],
        }
        for query in cast(list[dict[str, Any]], run["queries"])
    ]
    runner = cast(dict[str, Any], run["runner"])
    return {
        "bundle": {
            "bundle_id": manifest["bundle_id"],
            "protocol_revision_id": manifest["protocol_revision_id"],
        },
        "estimates": sorted(estimates, key=lambda item: cast(str, item["estimate_id"])),
        "members": [
            {"digest": entry["digest"], "path": entry["path"], "role": entry["role"]}
            for entry in sorted(entries, key=lambda item: cast(str, item["path"]))
        ],
        "metrics": sorted(metrics, key=lambda item: cast(str, item["metric_id"])),
        "queries": sorted(queries, key=lambda item: cast(str, item["query_id"])),
        "run": {
            "protocol_revision_id": run["protocol_revision_id"],
            "run_id": run["run_id"],
            "runner": {
                "build_digest": runner["build_digest"],
                "dependency_lock_digest": runner["dependency_lock_digest"],
            },
        },
        "sources": sorted(
            sources,
            key=lambda item: cast(str, item["source_snapshot_id"]),
        ),
    }


def test_openlineage_2_0_2_export_is_deterministic_and_preserves_bindings() -> None:
    interop = _interop()

    first = interop.export_openlineage(ABX_BUNDLE)
    second = interop.export_openlineage(ABX_BUNDLE)
    document = json.loads(first)
    expected = _expected_content_bindings()

    assert first == second == canonical_json_bytes(document)
    assert document["schemaURL"] == "https://openlineage.io/spec/2-0-2/OpenLineage.json"
    assert document["eventType"] == "COMPLETE"
    assert document["eventTime"] == "2026-08-22T00:00:01Z"
    assert uuid.UUID(document["run"]["runId"]).version == 5
    facet = document["run"]["facets"]["trialmark_abx"]
    assert facet["_producer"] == interop.PRODUCER_URI
    assert facet["_schemaURL"] == interop.BINDINGS_SCHEMA_URI
    assert facet["profileVersion"] == "1.0.0"
    assert facet["contentBindings"] == expected
    assert interop.read_openlineage_bindings(first) == expected
    assert {item["name"] for item in document["inputs"]} == {
        source["source_snapshot_id"] for source in expected["sources"]
    }
    assert document["outputs"] == [
        {"name": expected["bundle"]["bundle_id"], "namespace": "urn:trialmark:abx"}
    ]


def test_ro_crate_1_3_export_is_deterministic_and_preserves_bindings() -> None:
    interop = _interop()

    first = interop.export_ro_crate(ABX_BUNDLE)
    second = interop.export_ro_crate(ABX_BUNDLE)
    document = json.loads(first)
    expected = _expected_content_bindings()

    assert first == second == canonical_json_bytes(document)
    assert document["@context"] == "https://w3id.org/ro/crate/1.3/context"
    entities = {entity["@id"]: entity for entity in document["@graph"]}
    assert entities["ro-crate-metadata.json"] == {
        "@id": "ro-crate-metadata.json",
        "@type": "CreativeWork",
        "about": {"@id": "./"},
        "conformsTo": {"@id": "https://w3id.org/ro/crate/1.3"},
    }
    root = entities["./"]
    assert root["@type"] == "Dataset"
    assert root["datePublished"] == "2026-08-22"
    assert root["hasPart"] == [{"@id": "trialmark-content-bindings.json"}]
    bindings_entity = entities["trialmark-content-bindings.json"]
    assert bindings_entity[interop.RO_CRATE_BINDINGS_PROPERTY] == expected
    assert interop.read_ro_crate_bindings(first) == expected


@pytest.mark.parametrize("exporter", ["export_openlineage", "export_ro_crate"])
def test_export_profiles_reject_an_invalid_abx(exporter: str) -> None:
    interop = _interop()

    with pytest.raises(interop.InteropProfileError, match="verified ABX archive"):
        getattr(interop, exporter)(INVALID_ABX_BUNDLE)


def test_profile_cli_exports_and_imports_real_format_fixtures(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interop = _interop()
    output = tmp_path / "openlineage.json"

    assert main(["export", "openlineage", str(ABX_BUNDLE), "--out", str(output)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["valid"] is True
    assert summary["profile"] == "openlineage-2-0-2"
    assert output.read_bytes() == interop.export_openlineage(ABX_BUNDLE)

    assert (
        main(
            [
                "import",
                "dbt",
                str(DBT_FIXTURE),
                "--select",
                SEED_ID,
                "--metric",
                METRIC_ID,
            ]
        )
        == 0
    )
    imported = json.loads(capsys.readouterr().out)
    assert imported["valid"] is True
    assert imported["importer"] == "dbt-manifest-v12"
    assert imported["lineage"]["selected"]["unique_id"] == SEED_ID
    assert imported["lineage"]["metrics"][0]["resource"]["unique_id"] == METRIC_ID


def test_static_dbt_v12_fixture_imports_from_the_shipped_namespace() -> None:
    dbt_manifest = importlib.import_module("app.backend.app.evidence.dbt_manifest")

    imported = dbt_manifest.import_dbt_manifest(
        DBT_FIXTURE,
        selected_unique_id=SEED_ID,
        metric_unique_ids=(METRIC_ID,),
    )

    assert imported.schema_id == "https://schemas.getdbt.com/dbt/manifest/v12.json"
    assert imported.dbt_version == "1.11.6"
    assert imported.selected.unique_id == SEED_ID
    assert imported.dependencies == ()
    assert tuple(metric.resource.unique_id for metric in imported.metrics) == (METRIC_ID,)


def test_interop_spec_states_the_non_certification_boundary() -> None:
    text = INTEROP_SPEC.read_text(encoding="utf-8")

    assert "OpenLineage 2-0-2 mapping profile" in text
    assert "RO-Crate 1.3 mapping profile" in text
    assert "not third-party certification" in text
    assert "does not reconstruct a complete ABX archive" in text
