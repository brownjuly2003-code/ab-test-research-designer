"""Offline Ed25519 trust checks for DSSE decision statements."""

from __future__ import annotations

import base64
import copy
from datetime import UTC, datetime
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.backend.app.evidence._common import (
    canonical_json_bytes,
    load_ijson_object,
    sha256_hex,
)
from app.backend.app.evidence.decision_signatures import (
    DecisionSignatureError,
    sign_decision_statement_envelope,
    verify_decision_statement_signatures,
)
from app.backend.app.evidence.decision_statement import (
    build_decision_statement_envelope,
)
from app.backend.app.evidence.trust_policy import (
    DecisionTrustPolicy,
    load_decision_trust_policy,
)

SUBJECT = "sha256:" + "12" * 32
WORKSPACE = "workspace:example"
DECIDED_AT = "2026-09-10T12:00:00Z"


def _private(seed: int) -> tuple[Ed25519PrivateKey, bytes]:
    raw = bytes([seed]) * 32
    return Ed25519PrivateKey.from_private_bytes(raw), raw


def _key(
    seed: int,
    actor_ref: str,
    *,
    revoked_at: str | None = None,
    valid_until: str = "2027-09-01T00:00:00Z",
) -> dict[str, object]:
    private_key, _ = _private(seed)
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "actor_ref": actor_ref,
        "algorithm": "ed25519",
        "keyid": sha256_hex(public_key),
        "public_key": base64.b64encode(public_key).decode("ascii"),
        "roles": ["benchmark_reviewer"],
        "valid_from": "2026-09-01T00:00:00Z",
        "valid_until": valid_until,
        "revoked_at": revoked_at,
    }


def _policy(
    *keys: dict[str, object],
    workspace_id: str = WORKSPACE,
    required_signatures: int = 1,
) -> DecisionTrustPolicy:
    document = {
        "schema_version": "1",
        "policy_id": "trialmark-policy:example-v1",
        "workspace_id": workspace_id,
        "required_signatures": required_signatures,
        "keys": list(keys or (_key(1, "reviewer@example.test"),)),
    }
    return load_decision_trust_policy(canonical_json_bytes(document))


def _decision(*approvals: tuple[str, str], decided_at: str = DECIDED_AT) -> dict[str, Any]:
    selected = approvals or (("reviewer@example.test", "benchmark_reviewer"),)
    actor_ref, role = selected[0]
    return {
        "approvals": [
            {"actor_ref": actor, "role": actor_role}
            for actor, actor_role in selected
        ],
        "cites_bundle_id": SUBJECT,
        "decided_at": decided_at,
        "decided_by": {"actor_ref": actor_ref, "role": role},
        "extensions": {
            "trialmark.trust": {
                "policy_id": "trialmark-policy:example-v1",
                "workspace_id": WORKSPACE,
            }
        },
    }


def _signed_envelope(
    *,
    seed: int = 1,
    actor_ref: str = "reviewer@example.test",
    role: str = "benchmark_reviewer",
    decided_at: str = DECIDED_AT,
) -> dict[str, Any]:
    envelope = build_decision_statement_envelope(
        _decision((actor_ref, role), decided_at=decided_at),
        subject_bundle_id=SUBJECT,
    )
    key = _key(seed, actor_ref)
    return sign_decision_statement_envelope(
        envelope,
        private_key=_private(seed)[1],
        keyid=str(key["keyid"]),
    )


def _verify(
    envelope: dict[str, Any],
    policy: DecisionTrustPolicy | None = None,
    *,
    workspace_id: str = WORKSPACE,
    subject_bundle_id: str = SUBJECT,
) -> object:
    return verify_decision_statement_signatures(
        envelope,
        policy=policy or _policy(),
        workspace_id=workspace_id,
        subject_bundle_id=subject_bundle_id,
        verification_time=datetime(2026, 9, 11, tzinfo=UTC),
    )


def _assert_error(code: str, envelope: dict[str, Any], **kwargs: object) -> None:
    with pytest.raises(DecisionSignatureError) as exc_info:
        _verify(envelope, **kwargs)  # type: ignore[arg-type]
    assert exc_info.value.code == code


def test_signed_decision_verifies_under_matching_workspace_policy() -> None:
    envelope = _signed_envelope()

    result = _verify(envelope)

    assert result.policy_id == "trialmark-policy:example-v1"
    assert result.verified_keyids == (envelope["signatures"][0]["keyid"],)
    assert result.verified_actor_refs == ("reviewer@example.test",)
    assert result.subject_bundle_id == SUBJECT


def test_signature_tampering_is_rejected() -> None:
    envelope = _signed_envelope()
    statement = load_ijson_object(base64.b64decode(envelope["payload"], validate=True))
    statement["predicate"]["decided_by"]["actor_ref"] = "attacker@example.test"
    envelope["payload"] = base64.b64encode(canonical_json_bytes(statement)).decode("ascii")

    _assert_error("signature/invalid", envelope)


def test_workspace_and_subject_context_prevent_cross_scope_replay() -> None:
    envelope = _signed_envelope()

    _assert_error("trust/workspace_mismatch", envelope, workspace_id="workspace:other")
    _assert_error("trust/subject_mismatch", envelope, subject_bundle_id="sha256:" + "34" * 32)


def test_revoked_expired_and_future_dated_signatures_fail_closed() -> None:
    envelope = _signed_envelope()
    revoked_policy = _policy(
        _key(1, "reviewer@example.test", revoked_at="2026-09-11T00:00:00Z")
    )
    _assert_error("trust/key_revoked", envelope, policy=revoked_policy)

    expired_policy = _policy(
        _key(1, "reviewer@example.test", valid_until="2026-09-09T00:00:00Z")
    )
    _assert_error("trust/key_not_valid", envelope, policy=expired_policy)

    future = _signed_envelope(decided_at="2026-09-12T00:00:00Z")
    _assert_error("trust/future_statement", future)


def test_signer_must_match_an_approved_actor_and_role() -> None:
    wrong_actor = _signed_envelope(actor_ref="attacker@example.test")
    _assert_error("trust/signer_not_approved", wrong_actor)

    wrong_role = _signed_envelope(role="administrator")
    _assert_error("trust/signer_not_approved", wrong_role)


def test_threshold_counts_distinct_approved_actor_keys() -> None:
    first = _key(1, "reviewer@example.test")
    second = _key(2, "owner@example.test")
    policy = _policy(first, second, required_signatures=2)
    envelope = build_decision_statement_envelope(
        _decision(
            ("reviewer@example.test", "benchmark_reviewer"),
            ("owner@example.test", "benchmark_reviewer"),
        ),
        subject_bundle_id=SUBJECT,
    )
    envelope = sign_decision_statement_envelope(
        envelope,
        private_key=_private(1)[1],
        keyid=str(first["keyid"]),
    )
    one_signature = copy.deepcopy(envelope)
    envelope = sign_decision_statement_envelope(
        envelope,
        private_key=_private(2)[1],
        keyid=str(second["keyid"]),
    )

    result = _verify(envelope, policy)
    assert result.verified_actor_refs == (
        "reviewer@example.test",
        "owner@example.test",
    )
    _assert_error("trust/threshold_unmet", one_signature, policy=policy)


def test_unknown_and_duplicate_signature_keys_fail_closed() -> None:
    envelope = _signed_envelope(seed=2)
    _assert_error("trust/unknown_key", envelope)

    duplicate = copy.deepcopy(_signed_envelope())
    duplicate["signatures"].append(copy.deepcopy(duplicate["signatures"][0]))
    _assert_error("signature/duplicate_key", duplicate)
