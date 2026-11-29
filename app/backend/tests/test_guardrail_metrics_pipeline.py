from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from app.backend.app.evidence._common import (
    canonical_json_bytes,
    load_ijson_object,
    sha256_hex,
)
from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.pipeline import run_protocol
from app.backend.app.evidence.protocol_io import freeze, load_protocol
from app.backend.app.evidence.run_abx import (
    EvidenceRunBundleError,
    publish_completed_run_abx,
)
from app.backend.app.evidence.runs import CompletedEvidenceRun
from app.backend.app.evidence.stats_kernel import StatsKernelBuild

REPO_ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_PROTOCOL = REPO_ROOT / "examples" / "synthetic" / "protocol.yaml"
SYNTHETIC_SOURCE = REPO_ROOT / "examples" / "synthetic" / "aggregate.csv"
PINNED_BUNDLE_ID = (
    "sha256:a589f8df89fa299c7a28557f947cea6be4fb08ea6c1eeb47672d0166facb6fc5"
)
TEST_BUILD = StatsKernelBuild(
    git_commit="a" * 40,
    build_digest="sha256:"
    + hashlib.sha256(b"aggregate-pipeline-test-build").hexdigest(),
    dependency_lock_digest="sha256:"
    + hashlib.sha256(b"aggregate-pipeline-test-lock").hexdigest(),
)
PRINCIPAL = "simulation-operator"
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
REFUND_COLUMNS = {
    "control_conversions": "refund_control_conversions",
    "treatment_conversions": "refund_treatment_conversions",
}
COMPLAINT_COLUMNS = {
    "control_conversions": "complaint_control_conversions",
    "treatment_conversions": "complaint_treatment_conversions",
}
BASE_HEADER = "control_users,control_conversions,treatment_users,treatment_conversions"
GUARDRAIL_HEADER = (
    f"{BASE_HEADER},"
    f"{REFUND_COLUMNS['control_conversions']},"
    f"{REFUND_COLUMNS['treatment_conversions']},"
    f"{COMPLAINT_COLUMNS['control_conversions']},"
    f"{COMPLAINT_COLUMNS['treatment_conversions']}"
)
VALID_GUARDRAIL_ROW = "1000,120,1000,135,10,12,5,6"


class MemoryEvidenceRunStore:
    def __init__(self) -> None:
        self.runs: dict[str, CompletedEvidenceRun] = {}

    def create(self, run: CompletedEvidenceRun) -> bool:
        if run.run_id in self.runs:
            return False
        self.runs[run.run_id] = run
        return True

    def get(self, run_id: str) -> CompletedEvidenceRun | None:
        return self.runs.get(run_id)


def _definition_digest(definition: dict[str, Any]) -> str:
    return sha256_hex(canonical_json_bytes(definition))


def _synthetic_protocol() -> dict[str, Any]:
    return copy.deepcopy(load_protocol(SYNTHETIC_PROTOCOL))


def _guardrail_entry(
    *,
    metric_id: str,
    name: str,
    direction: str,
    definition: dict[str, Any],
    columns: dict[str, str],
) -> dict[str, Any]:
    return {
        "metric_id": metric_id,
        "name": name,
        "direction": direction,
        "unit": "proportion",
        "owner_ref": "simulation_team",
        "definition": copy.deepcopy(definition),
        "columns": dict(columns),
    }


def _metric_reference(metric_id: str, definition: dict[str, Any]) -> dict[str, str]:
    return {
        "metric_id": metric_id,
        "metric_version": "pilot-v1",
        "definition_digest": _definition_digest(definition),
    }


def _harm_rule(
    metric_id: str, *, code: str, operator: str, threshold: float
) -> dict[str, Any]:
    return {
        "code": code,
        "metric_id": metric_id,
        "operator": operator,
        "threshold": threshold,
    }


def _two_guardrail_protocol() -> dict[str, Any]:
    protocol = _synthetic_protocol()
    protocol["metrics"]["guardrails"] = [
        _metric_reference("metric_refund_rate", REFUND_DEFINITION),
        _metric_reference("metric_complaint_rate", COMPLAINT_DEFINITION),
    ]
    protocol["decision"]["harm_rules"] = [
        _harm_rule(
            "metric_refund_rate", code="REFUND_HARM", operator="gt", threshold=0.05
        ),
        _harm_rule(
            "metric_complaint_rate",
            code="COMPLAINT_HARM",
            operator="gte",
            threshold=0.02,
        ),
    ]
    protocol["extensions"]["trialmark.aggregate-binary"]["guardrails"] = [
        _guardrail_entry(
            metric_id="metric_refund_rate",
            name="Refund rate",
            direction="decrease",
            definition=REFUND_DEFINITION,
            columns=REFUND_COLUMNS,
        ),
        _guardrail_entry(
            metric_id="metric_complaint_rate",
            name="Complaint rate",
            direction="decrease",
            definition=COMPLAINT_DEFINITION,
            columns=COMPLAINT_COLUMNS,
        ),
    ]
    return protocol


def _one_guardrail_protocol(
    *,
    direction: str = "decrease",
    operator: str = "gt",
    harm_rule: bool = True,
    name: str = "Refund rate",
) -> dict[str, Any]:
    protocol = _synthetic_protocol()
    protocol["metrics"]["guardrails"] = [
        _metric_reference("metric_refund_rate", REFUND_DEFINITION),
    ]
    protocol["decision"]["harm_rules"] = (
        [
            _harm_rule(
                "metric_refund_rate",
                code="REFUND_HARM",
                operator=operator,
                threshold=0.05,
            )
        ]
        if harm_rule
        else []
    )
    protocol["extensions"]["trialmark.aggregate-binary"]["guardrails"] = [
        _guardrail_entry(
            metric_id="metric_refund_rate",
            name=name,
            direction=direction,
            definition=REFUND_DEFINITION,
            columns=REFUND_COLUMNS,
        ),
    ]
    return protocol


def _write_csv(path: Path, header: str, *rows: str) -> Path:
    path.write_text(
        header + "\n" + "".join(f"{row}\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )
    return path


def _write_guardrail_source(path: Path, row: str = VALID_GUARDRAIL_ROW) -> Path:
    return _write_csv(path, GUARDRAIL_HEADER, row)


def _write_one_guardrail_source(
    path: Path, row: str = "1000,120,1000,135,10,12"
) -> Path:
    header = (
        f"{BASE_HEADER},"
        f"{REFUND_COLUMNS['control_conversions']},"
        f"{REFUND_COLUMNS['treatment_conversions']}"
    )
    return _write_csv(path, header, row)


def _run(
    protocol: dict[str, Any],
    source: Path,
    store: MemoryEvidenceRunStore,
) -> CompletedEvidenceRun:
    with patch(
        "app.backend.app.evidence.pipeline.load_stats_kernel_build",
        return_value=TEST_BUILD,
    ):
        return run_protocol(
            freeze(protocol),
            source,
            principal=PRINCIPAL,
            out_store=store,
        )


def _assert_rejected_before_run(
    protocol: dict[str, Any],
    source: Path,
    *,
    match: str,
) -> str:
    store = MemoryEvidenceRunStore()
    with pytest.raises(ValueError, match=match) as caught:
        _run(protocol, source, store)
    assert store.runs == {}
    return str(caught.value)


def _role_documents(run: CompletedEvidenceRun, role: str) -> list[dict[str, Any]]:
    return [
        load_ijson_object(artifact.payload)
        for artifact in run.artifacts
        if artifact.role == role
    ]


def _documents_by_id(
    run: CompletedEvidenceRun,
    role: str,
    key: str,
) -> dict[str, dict[str, Any]]:
    return {cast_id(document[key]): document for document in _role_documents(run, role)}


def cast_id(value: object) -> str:
    assert isinstance(value, str)
    return value


def test_guardrail_without_harm_rule_is_rejected_before_run(tmp_path: Path) -> None:
    protocol = _one_guardrail_protocol(harm_rule=False)
    source = _write_one_guardrail_source(tmp_path / "aggregate.csv")
    message = _assert_rejected_before_run(protocol, source, match="metric_refund_rate")
    assert "metric_refund_rate" in message


def test_guardrail_declaration_mismatch_is_rejected(tmp_path: Path) -> None:
    source = _write_one_guardrail_source(tmp_path / "aggregate.csv")

    ids_mismatch = _one_guardrail_protocol()
    ids_mismatch["metrics"]["guardrails"][0]["metric_id"] = "metric_other"
    ids_message = _assert_rejected_before_run(
        ids_mismatch,
        source,
        match="metric_other",
    )
    assert "metric_refund_rate" in ids_message
    assert "metric_other" in ids_message

    digest_mismatch = _one_guardrail_protocol()
    declared = "sha256:" + "0" * 64
    digest_mismatch["metrics"]["guardrails"][0]["definition_digest"] = declared
    computed = _definition_digest(REFUND_DEFINITION)
    digest_message = _assert_rejected_before_run(
        digest_mismatch,
        source,
        match=declared,
    )
    assert declared in digest_message
    assert computed in digest_message


def test_guardrail_alpha_outside_kernel_range_is_rejected(tmp_path: Path) -> None:
    source = _write_one_guardrail_source(tmp_path / "aggregate.csv")
    for declared in ("0", "0.2"):
        protocol = _one_guardrail_protocol()
        protocol["analysis"]["alpha"] = declared
        message = _assert_rejected_before_run(protocol, source, match=declared)
        assert declared in message
        assert "0.001" in message
        assert "0.1" in message


def test_guardrail_direction_contradicting_harm_rule_is_rejected(
    tmp_path: Path,
) -> None:
    source = _write_one_guardrail_source(tmp_path / "aggregate.csv")
    cases = (
        {"direction": "increase", "operator": "gt"},
        {"direction": "neutral", "operator": "gt"},
    )
    for case in cases:
        protocol = _one_guardrail_protocol(
            direction=case["direction"],
            operator=case["operator"],
        )
        message = _assert_rejected_before_run(
            protocol,
            source,
            match="metric_refund_rate",
        )
        assert "metric_refund_rate" in message
        assert case["direction"] in message
        assert case["operator"] in message


def test_guardrail_source_with_two_rows_is_rejected(tmp_path: Path) -> None:
    protocol = _one_guardrail_protocol()
    source = _write_csv(
        tmp_path / "two_rows.csv",
        (
            f"{BASE_HEADER},"
            f"{REFUND_COLUMNS['control_conversions']},"
            f"{REFUND_COLUMNS['treatment_conversions']}"
        ),
        "1000,120,1000,135,10,12",
        "1000,120,1000,135,10,12",
    )
    _assert_rejected_before_run(
        protocol,
        source,
        match="aggregate-binary source must contain exactly one aggregate row",
    )


def test_guardrail_column_order_mismatch_is_rejected(tmp_path: Path) -> None:
    protocol = _one_guardrail_protocol()
    reordered = _write_csv(
        tmp_path / "reordered.csv",
        (
            f"{BASE_HEADER},"
            f"{REFUND_COLUMNS['treatment_conversions']},"
            f"{REFUND_COLUMNS['control_conversions']}"
        ),
        "1000,120,1000,135,12,10",
    )
    reordered_message = _assert_rejected_before_run(
        protocol,
        reordered,
        match="aggregate-binary source schema mismatch",
    )
    assert "expected" in reordered_message
    assert REFUND_COLUMNS["control_conversions"] in reordered_message
    assert "BIGINT" in reordered_message
    assert "found" in reordered_message

    missing = _write_csv(
        tmp_path / "missing.csv",
        BASE_HEADER,
        "1000,120,1000,135",
    )
    missing_message = _assert_rejected_before_run(
        protocol,
        missing,
        match="aggregate-binary source schema mismatch",
    )
    assert REFUND_COLUMNS["control_conversions"] in missing_message
    assert "BIGINT" in missing_message


def test_guardrail_conversions_exceeding_users_are_rejected(tmp_path: Path) -> None:
    protocol = _one_guardrail_protocol()
    source = _write_one_guardrail_source(
        tmp_path / "overflow.csv", "1000,120,1000,135,10,1001"
    )
    message = _assert_rejected_before_run(protocol, source, match="metric_refund_rate")
    assert "metric_refund_rate" in message
    assert "treatment" in message


def test_two_guardrail_run_publishes_three_bound_estimates_and_verifies(
    tmp_path: Path,
) -> None:
    protocol = _two_guardrail_protocol()
    source = _write_guardrail_source(tmp_path / "aggregate.csv")
    store = MemoryEvidenceRunStore()
    run = _run(protocol, source, store)
    destination = tmp_path / "guardrails.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=destination)
    report = verify_bundle(destination)
    assert report["valid"] is True

    metrics_by_id = _documents_by_id(run, "metric", "metric_id")
    estimates_by_id = _documents_by_id(run, "estimate", "estimate_id")
    run_document = _role_documents(run, "run")[0]
    assert run_document["metric_ids"] == [
        "metric_checkout_conversion",
        "metric_refund_rate",
        "metric_complaint_rate",
    ]
    assert len(run_document["estimate_ids"]) == 3
    assert len(set(run_document["estimate_ids"])) == 3
    assert set(run_document["metric_ids"]) == set(metrics_by_id)
    assert set(run_document["estimate_ids"]) == set(estimates_by_id)
    ordered_estimates = [
        estimates_by_id[estimate_id] for estimate_id in run_document["estimate_ids"]
    ]
    for estimate in ordered_estimates:
        estimate_id = estimate["estimate_id"]
        assert 1 <= len(estimate_id) <= 128
        assert estimate_id[0].isalpha()
        assert all(ch.isalnum() or ch in "_.-" for ch in estimate_id)
        assert "trialmark.guardrail" not in ordered_estimates[0].get("extensions", {})
    for metric_id, estimate in zip(
        run_document["metric_ids"],
        ordered_estimates,
        strict=True,
    ):
        metric = metrics_by_id[metric_id]
        assert estimate["lineage"]["metric"]["metric_id"] == metric["metric_id"]
        assert estimate["lineage"]["metric"]["metric_digest"]
        assert estimate["estimand_id"] == ordered_estimates[0]["estimand_id"]
        assert estimate["contrast"] == ordered_estimates[0]["contrast"]
        assert (
            estimate["lineage"]["runner"] == ordered_estimates[0]["lineage"]["runner"]
        )
    rates = [
        estimate["extensions"]["trialmark.stats-kernel"]["arm_rates"]["comparison"][
            "rate"
        ]
        for estimate in ordered_estimates
    ]
    assert rates[0] == pytest.approx(135 / 1000)
    assert rates[1] == pytest.approx(12 / 1000)
    assert rates[2] == pytest.approx(6 / 1000)


def test_proposed_decision_cites_every_estimate(tmp_path: Path) -> None:
    protocol = _two_guardrail_protocol()
    source = _write_guardrail_source(tmp_path / "aggregate.csv")
    run = _run(protocol, source, MemoryEvidenceRunStore())
    run_document = _role_documents(run, "run")[0]
    decision = _role_documents(run, "decision")[0]
    assert decision["evidence"]["estimate_ids"] == run_document["estimate_ids"]
    assert len(decision["evidence"]["estimate_ids"]) == 3


def test_protocol_without_guardrails_keeps_single_metric_bundle(tmp_path: Path) -> None:
    protocol = load_protocol(SYNTHETIC_PROTOCOL)
    store = MemoryEvidenceRunStore()
    with patch(
        "app.backend.app.evidence.pipeline.load_stats_kernel_build",
        return_value=TEST_BUILD,
    ):
        run = run_protocol(
            freeze(protocol),
            SYNTHETIC_SOURCE,
            principal=PRINCIPAL,
            out_store=store,
        )
    destination = tmp_path / "synthetic.tmk"
    publish_completed_run_abx(store, run_id=run.run_id, destination=destination)
    report = verify_bundle(destination)
    assert report["valid"] is True
    assert report["bundle_id"] == PINNED_BUNDLE_ID
    metrics = _role_documents(run, "metric")
    estimates = _role_documents(run, "estimate")
    assert len(metrics) == 1
    assert len(estimates) == 1
    for document in (
        *metrics,
        *estimates,
        *_role_documents(run, "run"),
        *_role_documents(run, "source"),
    ):
        assert "trialmark.guardrail" not in document.get("extensions", {})


def test_email_in_guardrail_name_blocks_publication(tmp_path: Path) -> None:
    protocol = _one_guardrail_protocol(name="Refund rate for owner@example.com")
    source = _write_one_guardrail_source(tmp_path / "aggregate.csv")
    store = MemoryEvidenceRunStore()
    run = _run(protocol, source, store)
    destination = tmp_path / "private.tmk"
    with pytest.raises(EvidenceRunBundleError, match="sensitive_value"):
        publish_completed_run_abx(store, run_id=run.run_id, destination=destination)
    assert not destination.exists()
