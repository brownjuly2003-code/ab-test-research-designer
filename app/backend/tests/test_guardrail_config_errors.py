from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from app.backend.app.evidence.binary_aggregate import (
    BinaryAggregateValidationError,
    load_binary_aggregate,
)
from app.backend.app.evidence.protocol_io import load_protocol

REPO_ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_PROTOCOL = REPO_ROOT / "examples" / "synthetic" / "protocol.yaml"
GENERIC_EXTENSION_INVALID = "protocol trialmark.aggregate-binary extension is invalid"
REFUND_DEFINITION = {
    "aggregation": "binary_rate",
    "numerator": "refunded_subjects",
    "denominator": "assigned_subjects",
}
COMPLAINT_DEFINITION = {
    "aggregation": "binary_rate",
    "numerator": "complained_subjects",
    "denominator": "assigned_subjects",
}


def _synthetic_config() -> dict[str, Any]:
    protocol = load_protocol(SYNTHETIC_PROTOCOL)
    return copy.deepcopy(protocol["extensions"]["trialmark.aggregate-binary"])


def _guardrail_entry(
    *,
    metric_id: str,
    name: str,
    definition: dict[str, Any],
    control_conversions: str,
    treatment_conversions: str,
) -> dict[str, Any]:
    return {
        "metric_id": metric_id,
        "name": name,
        "direction": "decrease",
        "unit": "proportion",
        "owner_ref": "simulation_team",
        "definition": copy.deepcopy(definition),
        "columns": {
            "control_conversions": control_conversions,
            "treatment_conversions": treatment_conversions,
        },
    }


def _refund_entry(**overrides: Any) -> dict[str, Any]:
    entry = _guardrail_entry(
        metric_id="metric_refund_rate",
        name="Refund rate",
        definition=REFUND_DEFINITION,
        control_conversions="refund_control_conversions",
        treatment_conversions="refund_treatment_conversions",
    )
    entry.update(overrides)
    return entry


def _complaint_entry(**overrides: Any) -> dict[str, Any]:
    entry = _guardrail_entry(
        metric_id="metric_complaint_rate",
        name="Complaint rate",
        definition=COMPLAINT_DEFINITION,
        control_conversions="complaint_control_conversions",
        treatment_conversions="complaint_treatment_conversions",
    )
    entry.update(overrides)
    return entry


def _write_csv(path: Path) -> Path:
    path.write_text(
        "control_users,control_conversions,treatment_users,treatment_conversions\n"
        "1000,120,1000,135\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def _load(tmp_path: Path, config: dict[str, Any]) -> None:
    load_binary_aggregate(_write_csv(tmp_path / "aggregate.csv"), config)


def test_duplicate_guardrail_metric_id_names_the_id(tmp_path: Path) -> None:
    config = _synthetic_config()
    duplicate = _complaint_entry()
    duplicate["metric_id"] = "metric_refund_rate"
    duplicate["columns"] = {
        "control_conversions": "complaint_control_conversions",
        "treatment_conversions": "complaint_treatment_conversions",
    }
    config["guardrails"] = [_refund_entry(), duplicate]

    with pytest.raises(
        BinaryAggregateValidationError,
        match=r"^guardrail metric_refund_rate metric_id is not unique$",
    ):
        _load(tmp_path, config)


def test_duplicate_guardrail_column_names_the_guardrail_and_column(
    tmp_path: Path,
) -> None:
    config = _synthetic_config()
    shared = _complaint_entry()
    shared["columns"] = {
        "control_conversions": "refund_control_conversions",
        "treatment_conversions": "complaint_treatment_conversions",
    }
    config["guardrails"] = [_refund_entry(), shared]

    with pytest.raises(
        BinaryAggregateValidationError,
        match=(
            r"^guardrail metric_complaint_rate column "
            r"refund_control_conversions is not unique$"
        ),
    ):
        _load(tmp_path, config)


def test_guardrail_column_reusing_base_column_names_the_guardrail_and_column(
    tmp_path: Path,
) -> None:
    config = _synthetic_config()
    reuse = _refund_entry()
    reuse["columns"] = {
        "control_conversions": "control_users",
        "treatment_conversions": "refund_treatment_conversions",
    }
    config["guardrails"] = [reuse]

    with pytest.raises(
        BinaryAggregateValidationError,
        match=r"^guardrail metric_refund_rate column control_users is not unique$",
    ):
        _load(tmp_path, config)


def test_guardrail_denominator_mismatch_names_the_guardrail(tmp_path: Path) -> None:
    config = _synthetic_config()
    mismatch = _refund_entry()
    mismatch["definition"] = {
        "aggregation": "binary_rate",
        "numerator": "refunded_subjects",
        "denominator": "exposed_subjects",
    }
    config["guardrails"] = [mismatch]

    with pytest.raises(
        BinaryAggregateValidationError,
        match=(
            r"^guardrail metric_refund_rate denominator must equal the "
            r"primary metric denominator$"
        ),
    ):
        _load(tmp_path, config)


def test_legacy_partner_approval_error_stays_generic(tmp_path: Path) -> None:
    config = _synthetic_config()
    assert "guardrails" not in config
    config["partner_approved"] = True

    with pytest.raises(
        BinaryAggregateValidationError,
        match=f"^{GENERIC_EXTENSION_INVALID}$",
    ):
        _load(tmp_path, config)
