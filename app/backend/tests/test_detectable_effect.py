"""MODELLED sensitivity cases; no external experiment evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.backend.app.evidence.detectable_effect import (
    DetectableEffect,
    DetectableEffectBasis,
    calculate_detectable_effect,
)
from app.backend.app.evidence.preflight import _detectable_binary_effect
from app.backend.app.evidence.stats_kernel import StatsKernelResult
from app.backend.app.evidence.stats_kernel_abx import (
    STATS_KERNEL_ABX_EXTENSION,
    StatsKernelAbxMaterializationError,
    materialize_stats_kernel_abx_estimate,
)
from app.backend.tests.test_evidence_stats_kernel_abx import _context, _result
from app.backend.tests.test_guardrail_metrics_pipeline import (
    MemoryEvidenceRunStore,
    _role_documents,
    _run,
    _two_guardrail_protocol,
    _write_guardrail_source,
)


def _sensitivity(result: StatsKernelResult) -> dict[str, Any]:
    estimate = materialize_stats_kernel_abx_estimate(result, _context())
    return estimate.model_dump(mode="json")["extensions"][STATS_KERNEL_ABX_EXTENSION][
        "detectable_effect"
    ]


def test_every_estimate_has_directional_sensitivity() -> None:
    payload = _sensitivity(_result(control_users=400, treatment_users=1600))
    assert payload["version"] == "1"
    assert payload["basis"] == {
        "method": "binary_pooled_z_normal_approximation_v1",
        "sample_size_basis": "achieved",
        "sidedness": "two_sided",
        "scale": "absolute_risk_difference",
        "alpha": 0.05,
        "target_power": 0.8,
        "control_users": 400,
        "treatment_users": 1600,
        "baseline_rate": 0.25,
        "baseline_source": "observed_control",
    }
    for direction in ("increase", "decrease"):
        assert payload[direction]["direction"] == direction
        assert payload[direction]["status"] == "attainable"
        assert 0 < payload[direction]["value"] < 0.25


def test_protocol_baseline_wins_for_only_its_metric(tmp_path: Path) -> None:
    protocol = _two_guardrail_protocol()
    protocol["analysis"]["power"] = "0.9"
    protocol["extensions"]["trialmark.detectable-effect"] = {
        "version": "1",
        "baselines": {"metric_refund_rate": 0.2},
    }
    run = _run(
        protocol,
        _write_guardrail_source(tmp_path / "modelled.csv"),
        MemoryEvidenceRunStore(),
    )
    estimates = _role_documents(run, "estimate")
    assert len(estimates) == 3
    for estimate in estimates:
        extension = estimate["extensions"][STATS_KERNEL_ABX_EXTENSION]
        basis = extension["detectable_effect"]["basis"]
        assert basis["target_power"] == 0.9
        if estimate["lineage"]["metric"]["metric_id"] == "metric_refund_rate":
            assert basis["baseline_rate"] == 0.2
            assert basis["baseline_source"] == "protocol"
        else:
            control = extension["input_aggregates"]["control"]
            assert basis["baseline_rate"] == control["conversions"] / control["users"]
            assert basis["baseline_source"] == "observed_control"


@pytest.mark.parametrize(
    "conversions,directions",
    [(0, ("decrease",)), (1, ("increase", "decrease")), (2, ("increase",))],
)
def test_unattainable_is_not_reported_as_support_limit(
    conversions: int, directions: tuple[str, ...]
) -> None:
    payload = _sensitivity(
        _result(
            control_conversions=conversions,
            control_users=2,
            treatment_conversions=1,
            treatment_users=2,
        )
    )
    for direction in directions:
        assert payload[direction] == {
            "direction": direction,
            "status": "unattainable",
            "value": None,
        }


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("basis", "alpha", 0.0),
        ("basis", "target_power", 1.0),
        ("basis", "target_power", True),
        ("basis", "baseline_rate", float("nan")),
        ("basis", "baseline_source", "unknown"),
        ("basis", "control_users", 1),
        ("basis", "treatment_users", 10.5),
        ("basis", "scale", "relative"),
        ("increase", "value", None),
        ("increase", "value", -0.1),
        ("increase", "value", 1.0),
        ("increase", "value", float("inf")),
        ("increase", "status", "unattainable"),
        ("increase", "direction", "decrease"),
    ],
)
def test_detectable_effect_schema_rejects_invalid_payload(
    section: str, key: str, value: object
) -> None:
    payload = _sensitivity(_result())
    payload[section][key] = value
    with pytest.raises(ValidationError):
        DetectableEffect.model_validate(payload)


def test_detectable_effect_schema_requires_basis_and_matches_json() -> None:
    payload = _sensitivity(_result())
    validated = DetectableEffect.model_validate(payload)
    assert (
        DetectableEffect.model_validate_json(validated.model_dump_json()) == validated
    )
    schema = DetectableEffect.model_json_schema()
    assert {"basis", "increase", "decrease"} <= set(schema["required"])
    for key in ("alpha", "target_power", "baseline_rate", "baseline_source"):
        incomplete = {
            **payload,
            "basis": {k: v for k, v in payload["basis"].items() if k != key},
        }
        with pytest.raises(ValidationError):
            DetectableEffect.model_validate(incomplete)


@pytest.mark.parametrize(
    "declaration",
    [
        {"version": "2", "baselines": {}},
        {"version": "1", "baselines": {"metric_refund_rate": -0.1}},
        {"version": "1", "baselines": {"metric_refund_rate": 1.1}},
        {"version": "1", "baselines": {"metric_refund_rate": True}},
        {"version": "1", "baselines": {"metric_refund_rate": "0.1"}},
        {"version": "1", "baselines": {"undeclared_metric": 0.1}},
        {"version": "1", "baselines": {}, "extra": 0},
        {"version": "1"},
        None,
    ],
)
def test_invalid_protocol_baseline_is_rejected(
    tmp_path: Path, declaration: object
) -> None:
    protocol = _two_guardrail_protocol()
    protocol["extensions"]["trialmark.detectable-effect"] = declaration
    store = MemoryEvidenceRunStore()
    with pytest.raises(ValueError):
        _run(protocol, _write_guardrail_source(tmp_path / "modelled.csv"), store)
    assert not store.runs


def test_exact_control_counts_and_not_observed_treatment_drive_sensitivity() -> None:
    first = _sensitivity(_result(control_conversions=1, control_users=3))
    second = _sensitivity(
        _result(control_conversions=1, control_users=3, treatment_conversions=800)
    )
    assert first["basis"]["baseline_rate"] == 1 / 3
    assert first == second


def test_materializer_rejects_mismatched_alpha() -> None:
    with pytest.raises(StatsKernelAbxMaterializationError, match="MDE alpha"):
        materialize_stats_kernel_abx_estimate(
            _result(), _context().model_copy(update={"alpha": 0.01})
        )


@pytest.mark.parametrize("baseline", [0.0, 1.0])
def test_declared_boundary_baseline_is_not_replaced_by_observed_rate(
    baseline: float,
) -> None:
    estimate = materialize_stats_kernel_abx_estimate(
        _result(), _context().model_copy(update={"baseline_rate": baseline})
    )
    assert estimate.extensions.detectable_effect.basis.baseline_rate == baseline
    assert estimate.extensions.detectable_effect.basis.baseline_source == "protocol"


@pytest.mark.parametrize("control_users,treatment_users", [(1000, 1000), (400, 1600)])
def test_attainable_preflight_consistency(
    control_users: int, treatment_users: int
) -> None:
    basis = DetectableEffectBasis(
        alpha=0.05,
        target_power=0.8,
        baseline_rate=0.25,
        baseline_source="protocol",
        control_users=control_users,
        treatment_users=treatment_users,
    )
    result = calculate_detectable_effect(basis)
    total = control_users + treatment_users
    for item, sign in ((result.increase, 1.0), (result.decrease, -1.0)):
        expected = _detectable_binary_effect(
            baseline_rate=0.25,
            effect_direction=sign,
            alpha=0.05,
            target_power=0.8,
            total_sample_size=total,
            allocation_weights=(control_users / total, treatment_users / total),
        )
        assert item.status == "attainable"
        assert item.value == pytest.approx(abs(expected), abs=1e-12)


def test_target_below_alpha_returns_zero_for_nondegenerate_baseline() -> None:
    result = calculate_detectable_effect(
        DetectableEffectBasis(
            alpha=0.05,
            target_power=0.01,
            baseline_rate=0.1,
            baseline_source="protocol",
            control_users=1000,
            treatment_users=1000,
        )
    )
    assert result.increase.value == result.decrease.value == 0.0
