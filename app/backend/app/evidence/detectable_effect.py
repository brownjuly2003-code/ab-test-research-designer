"""Directional sensitivity of the binary pooled-z normal approximation."""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Rate = Annotated[float, Field(strict=True, ge=0.0, le=1.0)]
ArmSize = Annotated[int, Field(strict=True, ge=2, le=9_007_199_254_740_991)]


class _FrozenModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )


class DetectableEffectBasis(_FrozenModel):
    method: Literal["binary_pooled_z_normal_approximation_v1"] = (
        "binary_pooled_z_normal_approximation_v1"
    )
    sample_size_basis: Literal["achieved"] = "achieved"
    sidedness: Literal["two_sided"] = "two_sided"
    scale: Literal["absolute_risk_difference"] = "absolute_risk_difference"
    alpha: float = Field(strict=True, ge=0.001, le=0.1)
    target_power: float = Field(strict=True, gt=0.0, lt=1.0)
    control_users: ArmSize
    treatment_users: ArmSize
    baseline_rate: Rate
    baseline_source: Literal["protocol", "observed_control"]


class DirectionalDetectableEffect(_FrozenModel):
    direction: Literal["increase", "decrease"]
    status: Literal["attainable", "unattainable"]
    value: Rate | None

    @model_validator(mode="after")
    def validate_status(self) -> Self:
        if (self.status == "attainable") != (self.value is not None):
            raise ValueError("detectable effect value must match status")
        return self


class DetectableEffect(_FrozenModel):
    version: Literal["1"] = "1"
    basis: DetectableEffectBasis
    increase: DirectionalDetectableEffect
    decrease: DirectionalDetectableEffect

    @model_validator(mode="after")
    def validate_directions(self) -> Self:
        for direction, limit in (
            ("increase", 1.0 - self.basis.baseline_rate),
            ("decrease", self.basis.baseline_rate),
        ):
            item = getattr(self, direction)
            if item.direction != direction or (
                item.value is not None and item.value > limit
            ):
                raise ValueError("detectable effect direction or support mismatch")
        return self


class _ProtocolBaselines(_FrozenModel):
    version: Literal["1"]
    baselines: dict[str, Rate]


def protocol_baselines(protocol: dict[str, Any]) -> dict[str, float]:
    """Read declared rates without silently accepting malformed evidence."""
    extensions = protocol.get("extensions", {})
    if "trialmark.detectable-effect" not in extensions:
        return {}
    declaration = _ProtocolBaselines.model_validate(
        extensions["trialmark.detectable-effect"]
    )
    known = {
        metric["metric_id"]
        for group in protocol["metrics"].values()
        for metric in group
    }
    if declaration.baselines.keys() - known:
        raise ValueError("detectable-effect baseline refers to an undeclared metric")
    return declaration.baselines


def _power(basis: DetectableEffectBasis, effect: float) -> float:
    p0 = basis.baseline_rate
    p1 = min(1.0, max(0.0, p0 + effect))
    n0, n1 = basis.control_users, basis.treatment_users
    pooled = (n0 * p0 + n1 * p1) / (n0 + n1)
    null_variance = pooled * (1.0 - pooled) * (1.0 / n0 + 1.0 / n1)
    if null_variance == 0.0:
        return 0.0
    alternative_variance = p0 * (1.0 - p0) / n0 + p1 * (1.0 - p1) / n1
    threshold = NormalDist().inv_cdf(1.0 - basis.alpha / 2.0) * math.sqrt(null_variance)
    if alternative_variance == 0.0:
        return float(abs(effect) >= threshold)
    denominator = math.sqrt(2.0 * alternative_variance)
    return min(
        1.0,
        (
            math.erfc((threshold - effect) / denominator)
            + math.erfc((threshold + effect) / denominator)
        )
        / 2.0,
    )


def _directional_effect(
    basis: DetectableEffectBasis,
    direction: Literal["increase", "decrease"],
) -> DirectionalDetectableEffect:
    sign = 1.0 if direction == "increase" else -1.0
    high = 1.0 - basis.baseline_rate if sign > 0 else basis.baseline_rate
    if high == 0.0 or _power(basis, sign * high) < basis.target_power:
        return DirectionalDetectableEffect(
            direction=direction, status="unattainable", value=None
        )
    if _power(basis, 0.0) >= basis.target_power:
        return DirectionalDetectableEffect(
            direction=direction, status="attainable", value=0.0
        )
    low = 0.0
    for _ in range(64):
        middle = (low + high) / 2.0
        if _power(basis, sign * middle) >= basis.target_power:
            high = middle
        else:
            low = middle
    return DirectionalDetectableEffect(
        direction=direction, status="attainable", value=high
    )


def calculate_detectable_effect(basis: DetectableEffectBasis) -> DetectableEffect:
    """Report both effect directions at exact achieved per-arm sample sizes."""
    basis = DetectableEffectBasis.model_validate(basis.model_dump(mode="python"))
    return DetectableEffect(
        basis=basis,
        increase=_directional_effect(basis, "increase"),
        decrease=_directional_effect(basis, "decrease"),
    )
