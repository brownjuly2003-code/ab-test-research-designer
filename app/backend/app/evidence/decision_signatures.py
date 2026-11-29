"""Scoped Ed25519 signatures for Trialmark DSSE decision statements."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from app.backend.app.evidence._common import SHA256_RE
from app.backend.app.evidence.decision_statement import (
    DECISION_STATEMENT_PAYLOAD_TYPE,
    DECISION_STATEMENT_SCHEMA_ID,
    DecisionStatementError,
    parse_decision_artifact,
)
from app.backend.app.evidence.trust_policy import (
    DecisionTrustPolicy,
    TrustedDecisionKey,
)

_ENVELOPE_KEYS = frozenset({"payload", "payloadType", "signatures"})
_SIGNATURE_KEYS = frozenset({"keyid", "sig"})
_TRUST_EXTENSION = "trialmark.trust"


class DecisionSignatureError(ValueError):
    """A stable-code failure while signing or evaluating a decision envelope."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class DecisionSignatureVerification:
    """The identities and context established by a matching trust policy."""

    policy_id: str
    workspace_id: str
    subject_bundle_id: str
    verified_keyids: tuple[str, ...]
    verified_actor_refs: tuple[str, ...]


def _error(code: str, message: str) -> DecisionSignatureError:
    return DecisionSignatureError(code, message)


def _decode_standard_base64(value: object, *, field: str) -> bytes:
    if not isinstance(value, str):
        raise _error("signature/malformed", f"{field} must be base64 text")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise _error("signature/malformed", f"{field} must be strict standard base64") from error
    if base64.b64encode(decoded).decode("ascii") != value:
        raise _error("signature/malformed", f"{field} must use canonical standard base64")
    return decoded


def _decode_envelope(
    envelope: dict[str, Any],
) -> tuple[bytes, list[dict[str, Any]], dict[str, Any], str]:
    if set(envelope) != _ENVELOPE_KEYS:
        raise _error("signature/malformed", "signed DSSE envelope has unexpected fields")
    payload_type = envelope.get("payloadType")
    if payload_type != DECISION_STATEMENT_PAYLOAD_TYPE:
        raise _error("signature/malformed", "decision DSSE payloadType is unsupported")
    payload = _decode_standard_base64(envelope.get("payload"), field="payload")
    signatures = envelope.get("signatures")
    if not isinstance(signatures, list):
        raise _error("signature/malformed", "decision DSSE signatures must be an array")
    if any(not isinstance(item, dict) for item in signatures):
        raise _error("signature/malformed", "each decision DSSE signature must be an object")
    try:
        decision, _, subject_bundle_id = parse_decision_artifact(
            {
                "payload": envelope["payload"],
                "payloadType": payload_type,
                "signatures": [],
            },
            schema_id=DECISION_STATEMENT_SCHEMA_ID,
        )
    except DecisionStatementError as error:
        raise _error("signature/malformed", str(error)) from error
    assert subject_bundle_id is not None
    return payload, cast(list[dict[str, Any]], signatures), decision, subject_bundle_id


def _pae(payload_type: str, payload: bytes) -> bytes:
    """Return DSSE v1 pre-authentication encoding."""

    encoded_type = payload_type.encode("utf-8")
    return b" ".join(
        (
            b"DSSEv1",
            str(len(encoded_type)).encode("ascii"),
            encoded_type,
            str(len(payload)).encode("ascii"),
            payload,
        )
    )


def sign_decision_statement_envelope(
    envelope: dict[str, Any],
    *,
    private_key: bytes,
    keyid: str,
) -> dict[str, Any]:
    """Append one Ed25519 signature without mutating the unsigned envelope."""

    payload, signatures, _, _ = _decode_envelope(envelope)
    if not isinstance(keyid, str) or SHA256_RE.fullmatch(keyid) is None:
        raise _error("signature/malformed", "signature keyid must be a SHA-256 digest")
    if any(item.get("keyid") == keyid for item in signatures):
        raise _error("signature/duplicate_key", "a key may sign a DSSE envelope only once")
    try:
        signing_key = Ed25519PrivateKey.from_private_bytes(private_key)
    except (TypeError, ValueError) as error:
        raise _error("signature/malformed", "private_key must contain 32 Ed25519 bytes") from error
    public_key = signing_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    from app.backend.app.evidence._common import sha256_hex

    if sha256_hex(public_key) != keyid:
        raise _error("signature/key_mismatch", "private key does not match the declared keyid")
    signature = signing_key.sign(_pae(DECISION_STATEMENT_PAYLOAD_TYPE, payload))
    return {
        "payload": envelope["payload"],
        "payloadType": DECISION_STATEMENT_PAYLOAD_TYPE,
        "signatures": [
            *(dict(item) for item in signatures),
            {"keyid": keyid, "sig": base64.b64encode(signature).decode("ascii")},
        ],
    }


def _decision_time(decision: dict[str, Any]) -> datetime:
    value = decision.get("decided_at")
    if not isinstance(value, str) or not value.endswith("Z"):
        raise _error("trust/invalid_statement_time", "decision decided_at must be UTC")
    try:
        parsed = datetime.fromisoformat(value.removesuffix("Z") + "+00:00")
    except ValueError as error:
        raise _error("trust/invalid_statement_time", "decision decided_at is invalid") from error
    if parsed.microsecond != 0:
        raise _error("trust/invalid_statement_time", "decision decided_at must use whole seconds")
    return parsed.astimezone(UTC)


def _trust_binding(decision: dict[str, Any]) -> dict[str, Any]:
    extensions = decision.get("extensions")
    if not isinstance(extensions, dict):
        raise _error("trust/scope_unbound", "decision has no trust extension")
    binding = extensions.get(_TRUST_EXTENSION)
    if not isinstance(binding, dict):
        raise _error("trust/scope_unbound", "decision has no signed trust binding")
    if set(binding) != {"policy_id", "workspace_id"}:
        raise _error("trust/scope_unbound", "decision trust binding is not canonical")
    return cast(dict[str, Any], binding)


def _approval_pairs(decision: dict[str, Any]) -> set[tuple[str, str]]:
    approvals = decision.get("approvals")
    if not isinstance(approvals, list):
        raise _error("trust/signer_not_approved", "decision approvals are missing")
    pairs: set[tuple[str, str]] = set()
    for approval in approvals:
        if not isinstance(approval, dict):
            raise _error("trust/signer_not_approved", "decision approval is malformed")
        actor_ref = approval.get("actor_ref")
        role = approval.get("role")
        if isinstance(actor_ref, str) and isinstance(role, str):
            pairs.add((actor_ref, role))
    return pairs


def _key_is_approved(key: TrustedDecisionKey, approvals: set[tuple[str, str]]) -> bool:
    return any((key.actor_ref, role) in approvals for role in key.roles)


def verify_decision_statement_signatures(
    envelope: dict[str, Any],
    *,
    policy: DecisionTrustPolicy,
    workspace_id: str,
    subject_bundle_id: str,
    verification_time: datetime,
) -> DecisionSignatureVerification:
    """Verify a DSSE envelope and its signed actor/workspace/bundle context."""

    if workspace_id != policy.workspace_id:
        raise _error("trust/workspace_mismatch", "verification workspace does not match policy")
    if verification_time.tzinfo is None or verification_time.utcoffset() is None:
        raise _error("trust/invalid_verification_time", "verification_time must be timezone-aware")
    verification_time = verification_time.astimezone(UTC)
    payload, signatures, decision, statement_subject = _decode_envelope(envelope)
    if statement_subject != subject_bundle_id or decision.get("cites_bundle_id") != subject_bundle_id:
        raise _error("trust/subject_mismatch", "signed decision does not bind the expected bundle")
    binding = _trust_binding(decision)
    if binding.get("workspace_id") != workspace_id:
        raise _error("trust/workspace_mismatch", "signed decision names another workspace")
    if binding.get("policy_id") != policy.policy_id:
        raise _error("trust/policy_mismatch", "signed decision names another trust policy")
    decided_at = _decision_time(decision)
    if decided_at > verification_time:
        raise _error("trust/future_statement", "signed decision is dated after verification time")
    if not signatures:
        raise _error("trust/threshold_unmet", "decision has no signatures")

    trusted_keys = {key.keyid: key for key in policy.keys}
    approvals = _approval_pairs(decision)
    seen_keyids: set[str] = set()
    verified_keys: list[TrustedDecisionKey] = []
    pae = _pae(DECISION_STATEMENT_PAYLOAD_TYPE, payload)
    for signature_entry in signatures:
        if set(signature_entry) != _SIGNATURE_KEYS:
            raise _error("signature/malformed", "DSSE signature has unexpected fields")
        keyid = signature_entry.get("keyid")
        if not isinstance(keyid, str) or SHA256_RE.fullmatch(keyid) is None:
            raise _error("signature/malformed", "DSSE signature keyid is invalid")
        if keyid in seen_keyids:
            raise _error("signature/duplicate_key", "a key signed the envelope more than once")
        seen_keyids.add(keyid)
        key = trusted_keys.get(keyid)
        if key is None:
            raise _error("trust/unknown_key", "DSSE signature key is not trusted by policy")
        signature = _decode_standard_base64(signature_entry.get("sig"), field="signature sig")
        if len(signature) != 64:
            raise _error("signature/malformed", "Ed25519 signature must contain 64 bytes")
        try:
            Ed25519PublicKey.from_public_bytes(key.public_key_bytes()).verify(signature, pae)
        except InvalidSignature as error:
            raise _error("signature/invalid", "Ed25519 signature verification failed") from error
        if key.revoked_at is not None:
            raise _error("trust/key_revoked", "signature key is revoked by policy")
        if not key.valid_from <= decided_at <= key.valid_until:
            raise _error("trust/key_not_valid", "signature time is outside the key validity window")
        if not _key_is_approved(key, approvals):
            raise _error("trust/signer_not_approved", "signing actor and role are not approved")
        verified_keys.append(key)

    decided_by = decision.get("decided_by")
    if not isinstance(decided_by, dict) or not any(
        decided_by.get("actor_ref") == key.actor_ref
        and decided_by.get("role") in key.roles
        for key in verified_keys
    ):
        raise _error("trust/signer_not_approved", "decider is not one of the verified signers")
    if len(verified_keys) < policy.required_signatures:
        raise _error("trust/threshold_unmet", "verified signatures do not meet policy threshold")
    return DecisionSignatureVerification(
        policy_id=policy.policy_id,
        workspace_id=workspace_id,
        subject_bundle_id=subject_bundle_id,
        verified_keyids=tuple(key.keyid for key in verified_keys),
        verified_actor_refs=tuple(key.actor_ref for key in verified_keys),
    )


__all__ = [
    "DecisionSignatureError",
    "DecisionSignatureVerification",
    "sign_decision_statement_envelope",
    "verify_decision_statement_signatures",
]
