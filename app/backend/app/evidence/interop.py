"""Deterministic interoperability projections for verified Trialmark ABX archives."""

from __future__ import annotations

import uuid
import zipfile
from pathlib import Path
from typing import Any, Final, cast

from app.backend.app.evidence.abx import (
    AbxError,
    canonical_json_bytes,
    load_abx_document,
    verify_bundle,
)

PROFILE_VERSION: Final = "1.0.0"
OPENLINEAGE_SCHEMA_URL: Final = "https://openlineage.io/spec/2-0-2/OpenLineage.json"
RO_CRATE_CONTEXT: Final = "https://w3id.org/ro/crate/1.3/context"
RO_CRATE_CONFORMANCE_URI: Final = "https://w3id.org/ro/crate/1.3"
PRODUCER_URI: Final = "urn:trialmark:interop:producer:1.0.0"
BINDINGS_SCHEMA_URI: Final = "urn:trialmark:interop:content-bindings:1.0.0"
RO_CRATE_PROFILE_URI: Final = "urn:trialmark:interop:ro-crate:1.0.0"
RO_CRATE_BINDINGS_PROPERTY: Final = "urn:trialmark:interop:contentBindings"

_OPENLINEAGE_NAMESPACE: Final = "urn:trialmark:abx"
_RO_CRATE_BINDINGS_ID: Final = "trialmark-content-bindings.json"
_PROFILE_TOP_LEVEL_KEYS: Final = frozenset(
    {"bundle", "estimates", "members", "metrics", "queries", "run", "sources"}
)


class InteropProfileError(ValueError):
    """Raised when an ABX archive cannot be projected or a profile cannot be read."""


def _profile_object(payload: bytes, *, label: str) -> dict[str, Any]:
    try:
        return load_abx_document(payload, label=label)
    except AbxError as exc:
        raise InteropProfileError(str(exc)) from exc


def _content_bindings(value: object, *, label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != _PROFILE_TOP_LEVEL_KEYS:
        raise InteropProfileError(f"{label} has an invalid content bindings object")
    try:
        canonical_json_bytes(value)
    except AbxError as exc:
        raise InteropProfileError(f"{label} has invalid content bindings: {exc}") from exc
    return cast(dict[str, Any], value)


def _verified_documents(
    archive_path: str | Path,
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], dict[str, Any]]]]:
    path = Path(archive_path)
    verification = verify_bundle(path)
    if verification.get("valid") is not True:
        raw_errors = verification.get("errors")
        codes = (
            sorted(
                {
                    str(error.get("code"))
                    for error in raw_errors
                    if isinstance(error, dict)
                }
            )
            if isinstance(raw_errors, list)
            else []
        )
        detail = f": {', '.join(codes)}" if codes else ""
        raise InteropProfileError(f"export requires a verified ABX archive{detail}")

    try:
        with zipfile.ZipFile(path, "r") as archive:
            manifest = load_abx_document(
                archive.read("manifest.json"),
                label="manifest.json",
            )
            if manifest.get("bundle_id") != verification.get("bundle_id"):
                raise InteropProfileError("ABX archive changed after verification")
            records: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for raw_entry in cast(list[object], manifest["entries"]):
                entry = cast(dict[str, Any], raw_entry)
                if entry["role"] not in {"run", "source", "metric", "estimate"}:
                    continue
                member_path = cast(str, entry["path"])
                records.append(
                    (
                        entry,
                        load_abx_document(
                            archive.read(member_path),
                            label=member_path,
                        ),
                    )
                )
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        if isinstance(exc, InteropProfileError):
            raise
        raise InteropProfileError("verified ABX archive could not be projected") from exc
    return manifest, records


def _normalize_bindings(
    manifest: dict[str, Any],
    records: list[tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    run = next(document for entry, document in records if entry["role"] == "run")
    sources = [
        {
            "fingerprint": document["fingerprint"],
            "member_digest": entry["digest"],
            "schema_digest": document["schema_digest"],
            "source_snapshot_id": document["source_snapshot_id"],
        }
        for entry, document in records
        if entry["role"] == "source"
    ]
    metrics = [
        {
            "definition_digest": document["definition_digest"],
            "member_digest": entry["digest"],
            "metric_id": document["metric_id"],
            "source_snapshot_id": document["source_snapshot_id"],
        }
        for entry, document in records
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
        for entry, document in records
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
    entries = cast(list[dict[str, Any]], manifest["entries"])
    bindings = {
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
    return run, bindings


def _bundle_projection(
    archive_path: str | Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    try:
        manifest, records = _verified_documents(archive_path)
        run, bindings = _normalize_bindings(manifest, records)
        _content_bindings(bindings, label="ABX projection")
    except (KeyError, StopIteration, TypeError) as exc:
        raise InteropProfileError("verified ABX archive has unsupported binding shape") from exc
    return manifest, run, bindings


def extract_content_bindings(archive_path: str | Path) -> dict[str, Any]:
    """Return the normalized content bindings from one verified ABX archive."""

    return _bundle_projection(archive_path)[2]


def export_openlineage(archive_path: str | Path) -> bytes:
    """Project a verified ABX archive as one OpenLineage 2-0-2 RunEvent."""

    manifest, run, bindings = _bundle_projection(archive_path)
    run_id = str(run["run_id"])
    bundle_id = str(manifest["bundle_id"])
    event = {
        "eventTime": run["completed_at"],
        "eventType": "COMPLETE" if run["status"] == "succeeded" else "FAIL",
        "inputs": [
            {
                "name": source["source_snapshot_id"],
                "namespace": "urn:trialmark:source",
            }
            for source in cast(list[dict[str, Any]], bindings["sources"])
        ],
        "job": {
            "name": manifest["protocol_revision_id"],
            "namespace": "urn:trialmark:protocol",
        },
        "outputs": [{"name": bundle_id, "namespace": _OPENLINEAGE_NAMESPACE}],
        "producer": PRODUCER_URI,
        "run": {
            "facets": {
                "trialmark_abx": {
                    "_producer": PRODUCER_URI,
                    "_schemaURL": BINDINGS_SCHEMA_URI,
                    "contentBindings": bindings,
                    "profileVersion": PROFILE_VERSION,
                }
            },
            "runId": str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{_OPENLINEAGE_NAMESPACE}:{bundle_id}:{run_id}",
                )
            ),
        },
        "schemaURL": OPENLINEAGE_SCHEMA_URL,
    }
    return canonical_json_bytes(event)


def read_openlineage_bindings(payload: bytes) -> dict[str, Any]:
    """Read Trialmark bindings from the OpenLineage mapping profile."""

    document = _profile_object(payload, label="OpenLineage profile")
    try:
        if document["schemaURL"] != OPENLINEAGE_SCHEMA_URL:
            raise InteropProfileError("unsupported OpenLineage schemaURL")
        facet = document["run"]["facets"]["trialmark_abx"]
        if (
            facet["_producer"] != PRODUCER_URI
            or facet["_schemaURL"] != BINDINGS_SCHEMA_URI
            or facet["profileVersion"] != PROFILE_VERSION
        ):
            raise InteropProfileError("unsupported OpenLineage Trialmark facet")
        return _content_bindings(
            facet["contentBindings"],
            label="OpenLineage profile",
        )
    except (KeyError, TypeError) as exc:
        raise InteropProfileError("OpenLineage profile is missing the Trialmark facet") from exc


def export_ro_crate(archive_path: str | Path) -> bytes:
    """Project a verified ABX archive as deterministic RO-Crate 1.3 JSON-LD."""

    manifest, _run, bindings = _bundle_projection(archive_path)
    bundle_id = str(manifest["bundle_id"])
    crate = {
        "@context": RO_CRATE_CONTEXT,
        "@graph": [
            {
                "@id": "ro-crate-metadata.json",
                "@type": "CreativeWork",
                "about": {"@id": "./"},
                "conformsTo": {"@id": RO_CRATE_CONFORMANCE_URI},
            },
            {
                "@id": "./",
                "@type": "Dataset",
                "conformsTo": [
                    {"@id": RO_CRATE_CONFORMANCE_URI},
                    {"@id": RO_CRATE_PROFILE_URI},
                ],
                "datePublished": str(manifest["created_at"]).partition("T")[0],
                "description": "Deterministic RO-Crate projection of verified Trialmark ABX bindings.",
                "hasPart": [{"@id": _RO_CRATE_BINDINGS_ID}],
                "identifier": bundle_id,
                "license": "NOASSERTION",
                "name": f"Trialmark ABX {bundle_id}",
            },
            {
                "@id": _RO_CRATE_BINDINGS_ID,
                "@type": "File",
                "conformsTo": {"@id": BINDINGS_SCHEMA_URI},
                "encodingFormat": "application/json",
                "name": "Trialmark ABX content bindings",
                RO_CRATE_BINDINGS_PROPERTY: bindings,
            },
        ],
    }
    return canonical_json_bytes(crate)


def read_ro_crate_bindings(payload: bytes) -> dict[str, Any]:
    """Read Trialmark bindings from the RO-Crate mapping profile."""

    document = _profile_object(payload, label="RO-Crate profile")
    try:
        if document["@context"] != RO_CRATE_CONTEXT:
            raise InteropProfileError("unsupported RO-Crate context")
        graph = document["@graph"]
        matches = [
            entity
            for entity in graph
            if isinstance(entity, dict) and entity.get("@id") == _RO_CRATE_BINDINGS_ID
        ]
        if len(matches) != 1:
            raise InteropProfileError("RO-Crate profile must contain one Trialmark binding entity")
        entity = cast(dict[str, Any], matches[0])
        conforms_to = entity["conformsTo"]
        if not isinstance(conforms_to, dict) or conforms_to.get("@id") != BINDINGS_SCHEMA_URI:
            raise InteropProfileError("unsupported RO-Crate Trialmark binding entity")
        return _content_bindings(
            entity[RO_CRATE_BINDINGS_PROPERTY],
            label="RO-Crate profile",
        )
    except (KeyError, TypeError) as exc:
        raise InteropProfileError("RO-Crate profile is missing the Trialmark binding entity") from exc
