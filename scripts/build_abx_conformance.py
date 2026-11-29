#!/usr/bin/env python
"""Build the deterministic Trialmark ABX 0.1 archive conformance corpus."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.backend.app.evidence.abx import manifest_bundle_id, verify_bundle

SOURCE_ARCHIVE = (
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
OUTPUT_ROOT = REPO_ROOT / "conformance" / "abx" / "0.1"
_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

Members = dict[str, bytes]
Mutation = Callable[[Members], Members]


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        + "\n"
    ).encode("utf-8")


def _read_members(path: Path) -> Members:
    with zipfile.ZipFile(path, "r") as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)):
            raise RuntimeError(f"source archive contains duplicate members: {path}")
        return {info.filename: archive.read(info) for info in infos}


def _archive_bytes(members: Members) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(
        output,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            archive.writestr(
                info,
                members[name],
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )
    return output.getvalue()


def _update_manifest(
    members: Members,
    change: Callable[[dict[str, Any]], None],
    *,
    refresh_bundle_id: bool,
) -> Members:
    updated = dict(members)
    manifest = json.loads(updated["manifest.json"])
    change(manifest)
    if refresh_bundle_id:
        manifest["bundle_id"] = manifest_bundle_id(manifest)
    updated["manifest.json"] = _json_bytes(manifest)
    return updated


def _unchanged(members: Members) -> Members:
    return dict(members)


def _digest_mismatch(members: Members) -> Members:
    updated = dict(members)
    target = next(
        name
        for name in sorted(updated)
        if name != "manifest.json" and name.endswith(".json")
    )
    updated[target] += b" "

    def change(manifest: dict[str, Any]) -> None:
        entry = next(item for item in manifest["entries"] if item["path"] == target)
        entry["size"] = len(updated[target])

    return _update_manifest(updated, change, refresh_bundle_id=True)


def _bundle_id_mismatch(members: Members) -> Members:
    def change(manifest: dict[str, Any]) -> None:
        created_at = str(manifest["created_at"])
        manifest["created_at"] = "2025" + created_at[4:]

    return _update_manifest(members, change, refresh_bundle_id=False)


def _manifest_schema_failure(members: Members) -> Members:
    def change(manifest: dict[str, Any]) -> None:
        created_at = str(manifest["created_at"])
        if not created_at.endswith("Z"):
            raise RuntimeError("source created_at is not UTC-Z")
        manifest["created_at"] = created_at[:-1] + "X"

    return _update_manifest(members, change, refresh_bundle_id=True)


def _manifest_run_id_mismatch(members: Members) -> Members:
    def change(manifest: dict[str, Any]) -> None:
        manifest["run_id"] = str(manifest["run_id"]) + "_mismatch"

    return _update_manifest(members, change, refresh_bundle_id=True)


def _unlisted_member(members: Members) -> Members:
    updated = dict(members)
    updated["extras/unlisted.txt"] = b"not listed by manifest.json\n"
    return updated


def _unsafe_member_path(members: Members) -> Members:
    updated = dict(members)
    updated["../escape.txt"] = b"must never be extracted\n"
    return updated


def _design_mismatch(members: Members) -> Members:
    """MODELLED, re-sealed declaration; base checks intentionally still pass."""
    from app.backend.app.evidence._common import canonical_digest
    from app.backend.app.evidence.stats_kernel import AnalysisPlan, StatsKernelBuild
    from app.backend.app.evidence.stats_kernel_abx import (
        materialize_method_guarantee_profile,
    )

    updated = dict(members)
    manifest = json.loads(updated["manifest.json"])
    protocol = json.loads(updated["protocol/protocol.json"])
    protocol["protocol"]["title"] = "MODELLED design-conformance mutation"
    protocol["analysis"]["method"] = {
        "method_id": "binary_pooled_z_newcombe", "method_version": "binary_pooled_z_newcombe_v1",
    }
    protocol["analysis"]["stopping"] = {"mode": "group_sequential", "look_count": 2}
    revision = canonical_digest(protocol)
    updated["protocol/protocol.json"] = _json_bytes(protocol)
    runner = json.loads(updated["run/run.json"])["runner"]
    profile = materialize_method_guarantee_profile(
        StatsKernelBuild(
            git_commit="1" * 40,
            build_digest=runner["build_digest"],
            dependency_lock_digest=runner["dependency_lock_digest"],
        ),
        AnalysisPlan(alpha=float(protocol["analysis"]["alpha"])),
    )
    updated["methods/profile.json"] = _json_bytes(profile.model_dump(mode="json"))
    manifest["entries"].append({
        "path": "methods/profile.json", "role": "method", "media_type": "application/json",
        "schema_id": "urn:evidenceos:abx:schema:0.1:method-profile",
    })
    for entry in manifest["entries"]:
        path = entry["path"]
        if entry["role"] in {"run", "estimate"}:
            document = json.loads(updated[path])
            target = document if entry["role"] == "run" else document["lineage"]
            target["protocol_revision_id"] = revision
            updated[path] = _json_bytes(document)
        entry["size"] = len(updated[path])
        entry["digest"] = "sha256:" + hashlib.sha256(updated[path]).hexdigest()
    manifest["protocol_revision_id"] = revision
    manifest["bundle_id"] = manifest_bundle_id(manifest)
    updated["manifest.json"] = _json_bytes(manifest)
    return updated


def _replay_binary(_members: Members) -> Members:
    """Run the MODELLED fixture with an explicit deterministic fixture build."""
    from unittest.mock import patch

    from app.backend.app.evidence._common import canonical_digest, canonical_json_bytes
    from app.backend.app.evidence.pipeline import run_protocol
    from app.backend.app.evidence.protocol_io import freeze, load_protocol
    from app.backend.app.evidence.run_abx import materialize_completed_run_logical_abx
    from app.backend.app.evidence.runs import CompletedEvidenceRun
    from app.backend.app.evidence.stats_kernel import StatsKernelBuild

    class Store:
        def __init__(self) -> None:
            self.runs: dict[str, CompletedEvidenceRun] = {}

        def create(self, run: CompletedEvidenceRun) -> bool:
            self.runs[run.run_id] = run
            return True

        def get(self, run_id: str) -> CompletedEvidenceRun | None:
            return self.runs.get(run_id)

    build = StatsKernelBuild(
        git_commit="1" * 40,
        build_digest=canonical_digest("MODELLED replay fixture build v1"),
        dependency_lock_digest=canonical_digest("MODELLED replay fixture lock v1"),
    )
    # Build identity is fixture data. Analysis, materialization and verification
    # still execute their production paths; no statistical result is replaced.
    with patch("app.backend.app.evidence.pipeline.load_stats_kernel_build", return_value=build):
        run = run_protocol(
            freeze(load_protocol(REPO_ROOT / "examples/synthetic/protocol.yaml")),
            REPO_ROOT / "examples/synthetic/aggregate.csv",
            principal="simulation-operator", out_store=Store(),
        )
    if run.kind != "analysis":
        raise RuntimeError("MODELLED replay fixture did not produce analysis")
    members = {member.path: member.payload for member in materialize_completed_run_logical_abx(run).members}
    # These four committed R1-02 vectors predate optional R1-04 sensitivity.
    # Project only that additive field away to reproduce their original bytes;
    # all statistics above still come from the current production pipeline.
    manifest = json.loads(members["manifest.json"])
    for entry in manifest["entries"]:
        path = entry["path"]
        if entry["role"] == "estimate":
            document = json.loads(members[path])
            document["extensions"]["trialmark.stats-kernel"].pop("detectable_effect", None)
            document["extensions"]["trialmark.stats-kernel"].pop("applicability", None)
            document["content_digest"] = canonical_digest({
                key: value for key, value in document.items() if key != "content_digest"
            })
            members[path] = canonical_json_bytes(document)
            entry["size"] = len(members[path])
            entry["digest"] = "sha256:" + hashlib.sha256(members[path]).hexdigest()
    manifest["bundle_id"] = manifest_bundle_id(manifest)
    members["manifest.json"] = canonical_json_bytes(manifest)
    return members


def _replay_mutation(members: Members, case: str) -> Members:
    from app.backend.app.evidence._common import canonical_digest

    updated = _replay_binary(members)
    manifest = json.loads(updated["manifest.json"])
    for entry in manifest["entries"]:
        path = entry["path"]
        if entry["role"] == "estimate":
            doc = json.loads(updated[path])
            extension = doc["extensions"]["trialmark.stats-kernel"]
            if case in {"edited", "loose-tolerances"}:
                doc["uncertainty"]["p_value"] = 0.9
            if case == "loose-tolerances":
                extension["numeric_tolerances"]["p_value"] = 1.0
            if case == "ambiguous":
                extension.pop("input_aggregates")
                # Each rounded rate now admits several counts; no candidate is
                # bound by the original small-sample aggregate digests.
                doc["sample_size"] = {"total": 20_000_000, "groups": {"control": 10_000_000, "treatment": 10_000_000}}
            doc["content_digest"] = canonical_digest({k: v for k, v in doc.items() if k != "content_digest"})
            updated[path] = _json_bytes(doc)
        elif entry["role"] == "method" and case == "loose-tolerances":
            doc = json.loads(updated[path])
            doc["numeric_contract"]["observed_max_deviation"]["p_value"] = 1.0
            updated[path] = _json_bytes(doc)
        entry["size"] = len(updated[path])
        entry["digest"] = "sha256:" + hashlib.sha256(updated[path]).hexdigest()
    manifest["bundle_id"] = manifest_bundle_id(manifest)
    updated["manifest.json"] = _json_bytes(manifest)
    return updated


_CASE_DEFINITIONS: tuple[tuple[str, str, bool, tuple[str, ...], Mutation], ...] = (
    ("valid-asos", "valid/asos.tmk", True, (), _unchanged),
    ("additional-design-mismatch", "additional/design-mismatch.tmk", True, (), _design_mismatch),
    ("additional-replay-control", "additional/replay-control.tmk", True, (), _replay_binary),
    ("additional-replay-edited", "additional/replay-edited.tmk", True, (), lambda m: _replay_mutation(m, "edited")),
    ("additional-replay-loose-tolerances", "additional/replay-loose-tolerances.tmk", True, (), lambda m: _replay_mutation(m, "loose-tolerances")),
    ("additional-replay-ambiguous", "additional/replay-ambiguous.tmk", True, (), lambda m: _replay_mutation(m, "ambiguous")),
    (
        "invalid-digest-mismatch",
        "invalid/digest-mismatch.tmk",
        False,
        ("digest_mismatch",),
        _digest_mismatch,
    ),
    (
        "invalid-bundle-id-mismatch",
        "invalid/bundle-id-mismatch.tmk",
        False,
        ("bundle_id_mismatch",),
        _bundle_id_mismatch,
    ),
    (
        "invalid-manifest-schema",
        "invalid/manifest-schema.tmk",
        False,
        ("manifest_schema",),
        _manifest_schema_failure,
    ),
    (
        "invalid-manifest-run-id",
        "invalid/manifest-run-id.tmk",
        False,
        ("manifest_run_id",),
        _manifest_run_id_mismatch,
    ),
    (
        "invalid-unlisted-member",
        "invalid/unlisted-member.tmk",
        False,
        ("unlisted_member",),
        _unlisted_member,
    ),
    (
        "invalid-unsafe-member-path",
        "invalid/unsafe-member-path.tmk",
        False,
        ("unsafe_member_path",),
        _unsafe_member_path,
    ),
)


def _build_outputs() -> dict[str, bytes]:
    source_members = _read_members(SOURCE_ARCHIVE)
    archives: dict[str, bytes] = {}
    cases: list[dict[str, Any]] = []
    for case_id, relative_path, valid, error_codes, mutation in _CASE_DEFINITIONS:
        archive = _archive_bytes(mutation(source_members))
        archives[relative_path] = archive
        cases.append(
            {
                "archive": relative_path,
                "expected_error_codes": list(error_codes),
                "expected_exit_code": 0 if valid else 1,
                "id": case_id,
                "sha256": "sha256:" + hashlib.sha256(archive).hexdigest(),
                "valid": valid,
            }
        )

    with tempfile.TemporaryDirectory(prefix="abx-conformance-") as raw_tmp:
        temp_root = Path(raw_tmp)
        for case, (_, relative_path, valid, error_codes, _) in zip(
            cases, _CASE_DEFINITIONS, strict=True
        ):
            archive_path = temp_root.joinpath(*PurePosixPath(relative_path).parts)
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            archive_path.write_bytes(archives[relative_path])
            result = verify_bundle(archive_path)
            actual_codes = tuple(
                sorted({str(error["code"]) for error in result["errors"]})
            )
            if result["valid"] is not valid or actual_codes != error_codes:
                raise RuntimeError(
                    f"{case['id']} produced valid={result['valid']!r}, "
                    f"codes={actual_codes!r}; expected valid={valid!r}, codes={error_codes!r}"
                )

    return {
        "corpus.json": _json_bytes(
            {"abx_version": "0.1.0", "cases": cases, "schema_version": 1}
        ),
        **archives,
    }


def _check(outputs: dict[str, bytes]) -> int:
    stale: list[str] = []
    for relative_path, expected in outputs.items():
        target = OUTPUT_ROOT.joinpath(*PurePosixPath(relative_path).parts)
        if not target.is_file() or target.read_bytes() != expected:
            stale.append(relative_path)
    if stale:
        print("ABX conformance corpus is missing or stale: " + ", ".join(stale))
        return 1
    print(f"ABX conformance corpus is current ({len(outputs) - 1} archives).")
    return 0


def _write(outputs: dict[str, bytes]) -> int:
    for relative_path, payload in outputs.items():
        target = OUTPUT_ROOT.joinpath(*PurePosixPath(relative_path).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    print(f"Wrote {len(outputs) - 1} ABX conformance archives to {OUTPUT_ROOT}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify committed bytes")
    args = parser.parse_args(argv)
    outputs = _build_outputs()
    return _check(outputs) if args.check else _write(outputs)


if __name__ == "__main__":
    raise SystemExit(main())
