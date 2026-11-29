"""Versioned trust-policy contracts for signed Trialmark decisions."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.backend.app.evidence._common import canonical_json_bytes, sha256_hex
from app.backend.app.evidence.trust_policy import (
    DecisionTrustPolicy,
    TrustPolicyError,
    load_decision_trust_policy,
)


def _key(*, actor_ref: str = "reviewer@example.test") -> dict[str, object]:
    public_key = bytes(range(32))
    return {
        "actor_ref": actor_ref,
        "algorithm": "ed25519",
        "keyid": sha256_hex(public_key),
        "public_key": base64.b64encode(public_key).decode("ascii"),
        "roles": ["benchmark_reviewer"],
        "valid_from": "2026-09-01T00:00:00Z",
        "valid_until": "2027-09-01T00:00:00Z",
        "revoked_at": None,
    }


def _policy() -> dict[str, object]:
    return {
        "schema_version": "1",
        "policy_id": "trialmark-policy:example-v1",
        "workspace_id": "workspace:example",
        "required_signatures": 1,
        "keys": [_key()],
    }


def test_load_decision_trust_policy_returns_a_frozen_strict_model() -> None:
    policy = load_decision_trust_policy(canonical_json_bytes(_policy()))

    assert isinstance(policy, DecisionTrustPolicy)
    assert policy.schema_version == "1"
    assert policy.workspace_id == "workspace:example"
    assert policy.keys[0].valid_from == datetime(2026, 9, 1, tzinfo=UTC)
    with pytest.raises(ValidationError):
        policy.workspace_id = "workspace:other"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda value: value.update(schema_version="2"), "schema_version"),
        (lambda value: value.update(extra="not allowed"), "extra"),
        (lambda value: value.update(required_signatures=2), "required_signatures"),
        (lambda value: value.update(workspace_id="example"), "workspace_id"),
    ],
)
def test_load_decision_trust_policy_rejects_invalid_top_level_contract(
    mutate: object,
    message: str,
) -> None:
    document = _policy()
    assert callable(mutate)
    mutate(document)

    with pytest.raises(TrustPolicyError, match=message):
        load_decision_trust_policy(canonical_json_bytes(document))


def test_load_decision_trust_policy_rejects_duplicate_key_and_actor_identity() -> None:
    document = _policy()
    document["keys"] = [_key(), _key()]

    with pytest.raises(TrustPolicyError, match="duplicate keyid"):
        load_decision_trust_policy(canonical_json_bytes(document))

    second = _key(actor_ref="second@example.test")
    second["public_key"] = base64.b64encode(bytes(reversed(range(32)))).decode("ascii")
    second["keyid"] = sha256_hex(base64.b64decode(str(second["public_key"])))
    document["keys"] = [_key(), second]
    cast_key = document["keys"]
    assert isinstance(cast_key, list)
    assert isinstance(cast_key[1], dict)
    cast_key[1]["actor_ref"] = "reviewer@example.test"

    with pytest.raises(TrustPolicyError, match="duplicate actor_ref"):
        load_decision_trust_policy(canonical_json_bytes(document))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("keyid", "sha256:" + "0" * 64, "does not match"),
        ("public_key", "not-base64", "public_key"),
        ("roles", [], "roles"),
        ("valid_from", "2026-09-01T00:00:00+00:00", "valid_from"),
        ("valid_until", "2026-09-01T00:00:00Z", "valid_until"),
        ("revoked_at", "2027-09-02T00:00:00Z", "revoked_at"),
    ],
)
def test_load_decision_trust_policy_rejects_unsafe_key_contract(
    field: str,
    value: object,
    message: str,
) -> None:
    document = _policy()
    keys = document["keys"]
    assert isinstance(keys, list)
    assert isinstance(keys[0], dict)
    keys[0][field] = value

    with pytest.raises(TrustPolicyError, match=message):
        load_decision_trust_policy(canonical_json_bytes(document))
