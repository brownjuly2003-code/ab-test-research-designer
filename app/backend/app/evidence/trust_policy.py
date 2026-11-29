"""Versioned trust policy for signed Trialmark decision statements."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.backend.app.evidence._common import (
    SHA256_PATTERN,
    load_ijson_object,
    sha256_hex,
)

TRUST_POLICY_SCHEMA_VERSION = "1"

_POLICY_ID_PATTERN = r"^trialmark-policy:[a-z0-9][a-z0-9._:-]{0,127}$"
_WORKSPACE_ID_PATTERN = r"^workspace:[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$"
_ACTOR_REF_PATTERN = r"^[^\s]{1,256}$"
_ROLE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_UTC_TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class TrustPolicyError(ValueError):
    """Raised when a trust policy is not strict, supported, or internally safe."""


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def _parse_utc_timestamp(value: object, field_name: str) -> datetime:
    if not isinstance(value, str) or _UTC_TIMESTAMP_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field_name} must be an RFC 3339 UTC timestamp ending in Z")
    try:
        return datetime.fromisoformat(value.removesuffix("Z") + "+00:00").astimezone(UTC)
    except ValueError as error:
        raise ValueError(f"{field_name} must be a valid UTC timestamp") from error


class TrustedDecisionKey(_FrozenModel):
    """One actor-bound Ed25519 verification key in policy version 1."""

    actor_ref: Annotated[str, Field(pattern=_ACTOR_REF_PATTERN)]
    algorithm: Literal["ed25519"]
    keyid: Annotated[str, Field(pattern=SHA256_PATTERN)]
    public_key: str
    roles: Annotated[tuple[str, ...], Field(min_length=1)]
    valid_from: datetime
    valid_until: datetime
    revoked_at: datetime | None

    @field_validator("roles", mode="before")
    @classmethod
    def _tuple_roles(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("roles")
    @classmethod
    def _validate_roles(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("roles must not contain duplicates")
        if any(_ROLE_PATTERN.fullmatch(role) is None for role in value):
            raise ValueError("roles must contain lowercase policy role identifiers")
        return value

    @field_validator("valid_from", "valid_until", mode="before")
    @classmethod
    def _validate_required_timestamp(cls, value: object, info: object) -> datetime:
        field_name = getattr(info, "field_name", "timestamp")
        return _parse_utc_timestamp(value, str(field_name))

    @field_validator("revoked_at", mode="before")
    @classmethod
    def _validate_optional_timestamp(cls, value: object) -> datetime | None:
        if value is None:
            return None
        return _parse_utc_timestamp(value, "revoked_at")

    @model_validator(mode="after")
    def _validate_key_contract(self) -> TrustedDecisionKey:
        try:
            public_key = base64.b64decode(self.public_key, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("public_key must be strict standard base64") from error
        if len(public_key) != 32:
            raise ValueError("public_key must encode exactly 32 Ed25519 bytes")
        if base64.b64encode(public_key).decode("ascii") != self.public_key:
            raise ValueError("public_key must use canonical standard base64")
        if self.keyid != sha256_hex(public_key):
            raise ValueError("keyid does not match the public_key SHA-256 digest")
        if self.valid_from >= self.valid_until:
            raise ValueError("valid_until must be later than valid_from")
        if self.revoked_at is not None and not (
            self.valid_from <= self.revoked_at <= self.valid_until
        ):
            raise ValueError("revoked_at must fall inside the key validity window")
        return self

    def public_key_bytes(self) -> bytes:
        """Return the already-validated raw Ed25519 public key."""

        return base64.b64decode(self.public_key, validate=True)


class DecisionTrustPolicy(_FrozenModel):
    """The complete offline verification policy for one workspace."""

    schema_version: Literal["1"]
    policy_id: Annotated[str, Field(pattern=_POLICY_ID_PATTERN)]
    workspace_id: Annotated[str, Field(pattern=_WORKSPACE_ID_PATTERN)]
    required_signatures: Annotated[int, Field(ge=1)]
    keys: Annotated[tuple[TrustedDecisionKey, ...], Field(min_length=1)]

    @field_validator("keys", mode="before")
    @classmethod
    def _tuple_keys(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def _validate_policy_contract(self) -> DecisionTrustPolicy:
        if self.required_signatures > len(self.keys):
            raise ValueError("required_signatures cannot exceed the number of keys")
        keyids = [key.keyid for key in self.keys]
        if len(set(keyids)) != len(keyids):
            raise ValueError("duplicate keyid in trust policy")
        actors = [key.actor_ref for key in self.keys]
        if len(set(actors)) != len(actors):
            raise ValueError("duplicate actor_ref in trust policy")
        return self


def load_decision_trust_policy(payload: bytes) -> DecisionTrustPolicy:
    """Load strict UTF-8 I-JSON into the only supported trust-policy version."""

    try:
        document = load_ijson_object(payload)
        return DecisionTrustPolicy.model_validate(document)
    except (ValidationError, ValueError) as error:
        raise TrustPolicyError(f"invalid decision trust policy: {error}") from error


__all__ = [
    "TRUST_POLICY_SCHEMA_VERSION",
    "DecisionTrustPolicy",
    "TrustPolicyError",
    "TrustedDecisionKey",
    "load_decision_trust_policy",
]
