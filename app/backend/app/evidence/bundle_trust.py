"""Bind optional decision-signature trust to an already verified ABX bundle."""

from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from app.backend.app.evidence._common import sha256_hex
from app.backend.app.evidence.abx import (
    AbxError,
    load_abx_document,
    manifest_bundle_id,
)
from app.backend.app.evidence.abx.coverage import record_checked
from app.backend.app.evidence.decision_signatures import (
    DecisionSignatureError,
    verify_decision_statement_signatures,
)
from app.backend.app.evidence.decision_statement import DECISION_STATEMENT_SCHEMA_ID
from app.backend.app.evidence.trust_policy import DecisionTrustPolicy


def _trust_error(code: str, message: str) -> DecisionSignatureError:
    return DecisionSignatureError(code, message)


def _load_decision_envelope(
    archive_path: Path,
    verification: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            manifest = load_abx_document(
                archive.read("manifest.json"),
                label="manifest.json",
            )
            verified_bundle_id = verification.get("bundle_id")
            if (
                manifest.get("bundle_id") != verified_bundle_id
                or manifest_bundle_id(manifest) != verified_bundle_id
            ):
                raise _trust_error(
                    "trust/archive_changed",
                    "archive identity changed after structural verification",
                )
            entries = manifest.get("entries")
            if not isinstance(entries, list):
                raise _trust_error(
                    "trust/archive_changed",
                    "archive manifest changed after structural verification",
                )
            candidates = [
                entry
                for entry in entries
                if isinstance(entry, dict)
                and entry.get("role") == "decision"
                and entry.get("schema_id") == DECISION_STATEMENT_SCHEMA_ID
            ]
            if not candidates:
                raise _trust_error(
                    "trust/statement_missing",
                    "bundle has no DSSE decision statement to evaluate",
                )
            if len(candidates) != 1:
                raise _trust_error(
                    "trust/statement_ambiguous",
                    "bundle has more than one DSSE decision statement",
                )
            entry = candidates[0]
            member_path = entry.get("path")
            if not isinstance(member_path, str):
                raise _trust_error(
                    "trust/archive_changed",
                    "decision statement path changed after structural verification",
                )
            payload = archive.read(member_path)
            if entry.get("size") != len(payload) or entry.get("digest") != sha256_hex(
                payload
            ):
                raise _trust_error(
                    "trust/archive_changed",
                    "decision statement changed after structural verification",
                )
            return load_abx_document(payload, label=member_path), member_path
    except DecisionSignatureError:
        raise
    except (AbxError, KeyError, OSError, ValueError, zipfile.BadZipFile) as error:
        raise _trust_error(
            "trust/archive_changed",
            "archive became unreadable after structural verification",
        ) from error


def _record_failure(
    verification: dict[str, Any],
    error: DecisionSignatureError,
    *,
    path: str | None = None,
) -> dict[str, Any]:
    cast(dict[str, str], verification["verdicts"])["signature"] = "fail"
    item: dict[str, Any] = {
        "code": error.code,
        "dimension": "signature",
        "message": str(error),
    }
    if path is not None:
        item["path"] = path
    cast(list[dict[str, Any]], verification["errors"]).append(item)
    cast(list[dict[str, Any]], verification["errors"]).sort(
        key=lambda value: (
            str(value["dimension"]),
            str(value.get("path", "")),
            str(value["code"]),
        )
    )
    verification["valid"] = False
    verification.pop("trust", None)
    return verification


def evaluate_bundle_trust(
    archive_path: str | Path,
    verification: dict[str, Any],
    *,
    policy: DecisionTrustPolicy,
    verification_time: datetime,
) -> dict[str, Any]:
    """Require one verified bundle decision to satisfy an offline trust policy."""

    if not verification.get("valid"):
        return _record_failure(
            verification,
            _trust_error(
                "trust/bundle_invalid",
                "signature trust is not evaluated for an invalid bundle",
            ),
        )

    member_path: str | None = None
    try:
        envelope, member_path = _load_decision_envelope(
            Path(archive_path),
            verification,
        )
        if envelope.get("signatures") == []:
            raise _trust_error(
                "trust/threshold_unmet",
                "decision has no signatures",
            )
        statement = verification.get("statement")
        subject_bundle_id = (
            statement.get("subject") if isinstance(statement, dict) else None
        )
        if not isinstance(subject_bundle_id, str):
            raise _trust_error(
                "trust/subject_missing",
                "verified decision statement has no subject bundle identity",
            )
        trusted = verify_decision_statement_signatures(
            envelope,
            policy=policy,
            workspace_id=policy.workspace_id,
            subject_bundle_id=subject_bundle_id,
            verification_time=verification_time,
        )
    except DecisionSignatureError as error:
        if member_path is not None:
            record_checked(verification, "signature", member_path)
        return _record_failure(verification, error, path=member_path)

    record_checked(verification, "signature", member_path)
    cast(dict[str, str], verification["verdicts"])["signature"] = "pass"
    verification["trust"] = {
        "policy_id": trusted.policy_id,
        "workspace_id": trusted.workspace_id,
        "subject_bundle_id": trusted.subject_bundle_id,
        "verified_keyids": list(trusted.verified_keyids),
        "verified_actor_refs": list(trusted.verified_actor_refs),
    }
    return verification


__all__ = ["evaluate_bundle_trust"]
