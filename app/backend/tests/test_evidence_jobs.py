from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.backend.app.evidence.jobs import (
    EvidenceJob,
    EvidenceJobBudget,
    EvidenceJobInput,
    JobPublication,
    JobStateError,
    create_evidence_job,
    job_accepts_run_kind,
    renew_evidence_job_lease,
    succeed_evidence_job,
)
from app.backend.app.evidence.storage import (
    EvidenceJobCoordinator,
    EvidenceJobStore,
)

T0 = datetime(2026, 8, 21, 20, 0, tzinfo=UTC)
PROTOCOL_REVISION_ID = "sha256:" + "a" * 64
REQUEST_DIGEST = "sha256:" + "b" * 64
BUNDLE_ID = "sha256:" + "c" * 64


def test_analysis_job_may_stop_at_preflight_but_preflight_cannot_escalate() -> None:
    assert job_accepts_run_kind("analysis", "analysis") is True
    assert job_accepts_run_kind("analysis", "preflight") is True
    assert job_accepts_run_kind("preflight", "preflight") is True
    assert job_accepts_run_kind("preflight", "analysis") is False


class SerializedJobStore:
    """Test port that persists JSON rather than retaining model instances."""

    def __init__(self) -> None:
        self.rows: dict[str, str] = {}

    def create(self, job: EvidenceJob) -> bool:
        if job.job_id in self.rows:
            return False
        self.rows[job.job_id] = job.model_dump_json()
        return True

    def get(self, job_id: str) -> EvidenceJob | None:
        payload = self.rows.get(job_id)
        return EvidenceJob.model_validate_json(payload) if payload is not None else None

    def compare_and_swap(self, replacement: EvidenceJob, *, expected_revision: int) -> bool:
        current = self.get(replacement.job_id)
        if current is None or current.revision != expected_revision:
            return False
        assert replacement.revision == expected_revision + 1
        self.rows[replacement.job_id] = replacement.model_dump_json()
        return True

    def list_unfinished(self) -> list[EvidenceJob]:
        return [
            job
            for payload in self.rows.values()
            if (job := EvidenceJob.model_validate_json(payload)).status
            in {"queued", "running", "cancel_requested"}
        ]


def _store() -> tuple[SerializedJobStore, EvidenceJobStore]:
    concrete = SerializedJobStore()
    return concrete, concrete


def _job() -> EvidenceJob:
    return create_evidence_job(
        job_id="job_preflight_01",
        kind="preflight",
        protocol_revision_id=PROTOCOL_REVISION_ID,
        request_digest=REQUEST_DIGEST,
        created_at=T0,
    )


def _publication() -> JobPublication:
    return JobPublication(
        run_id="run_preflight_01",
        bundle_id=BUNDLE_ID,
        artifact_ref="bundles/run_preflight_01.tmk",
    )


def _runnable_input(*, source_path: str = "inputs/aggregate.csv") -> EvidenceJobInput:
    return EvidenceJobInput(
        protocol_path="inputs/protocol.json",
        source_path=source_path,
        actor_ref="test-operator",
        output_path="bundles/job_preflight_01.tmk",
    )


def _budget() -> EvidenceJobBudget:
    return EvidenceJobBudget(
        max_wall_time_ms=30_000,
        max_memory_bytes=268_435_456,
        max_scan_rows=1_000_000,
        max_output_bytes=16_777_216,
    )


def _runnable_job(*, source_path: str = "inputs/aggregate.csv") -> EvidenceJob:
    return create_evidence_job(
        job_id="job_runnable_01",
        kind="preflight",
        protocol_revision_id=PROTOCOL_REVISION_ID,
        runnable_input=_runnable_input(source_path=source_path),
        budget=_budget(),
        created_at=T0,
    )


def test_runnable_input_and_budget_are_typed_bound_and_serializable() -> None:
    job = _runnable_job()

    assert EvidenceJob.model_validate_json(job.model_dump_json()) == job
    assert job.request_digest == _runnable_job().request_digest
    assert job.request_digest != _runnable_job(source_path="inputs/other.csv").request_digest

    tampered = job.model_dump(mode="python")
    tampered["runnable_input"]["source_path"] = "inputs/tampered.csv"
    with pytest.raises(ValidationError, match="request_digest"):
        EvidenceJob.model_validate(tampered)


@pytest.mark.parametrize(
    ("model", "changes"),
    [
        (EvidenceJobInput, {"source_path": " "}),
        (EvidenceJobInput, {"unexpected": "field"}),
        (EvidenceJobBudget, {"max_wall_time_ms": 0}),
        (EvidenceJobBudget, {"max_memory_bytes": 1_073_741_825}),
        (EvidenceJobBudget, {"max_scan_rows": 1_000_000_000_001}),
        (EvidenceJobBudget, {"max_output_bytes": 16_777_217}),
    ],
)
def test_runnable_contract_rejects_invalid_input_and_budgets(
    model: type[EvidenceJobInput] | type[EvidenceJobBudget],
    changes: dict[str, object],
) -> None:
    values: dict[str, object]
    if model is EvidenceJobInput:
        values = _runnable_input().model_dump(mode="python")
    else:
        values = _budget().model_dump(mode="python")
    values.update(changes)

    with pytest.raises(ValidationError):
        model.model_validate(values)


def test_runnable_input_and_budget_must_be_persisted_together() -> None:
    with pytest.raises(ValueError, match="together"):
        create_evidence_job(
            job_id="job_incomplete_input",
            kind="preflight",
            protocol_revision_id=PROTOCOL_REVISION_ID,
            runnable_input=_runnable_input(),
            created_at=T0,
        )


def test_current_lease_owner_can_renew_but_stale_or_wrong_owners_cannot() -> None:
    concrete, port = _store()
    coordinator = EvidenceJobCoordinator(port)
    coordinator.create(_runnable_job())
    running = coordinator.claim(
        "job_runnable_01",
        lease_token="worker-a:lease-1",
        now=T0 + timedelta(seconds=1),
        lease_expires_at=T0 + timedelta(seconds=31),
    )

    with pytest.raises(JobStateError, match="does not own"):
        coordinator.renew_lease(
            running.job_id,
            lease_token="worker-b:lease-2",
            now=T0 + timedelta(seconds=2),
            lease_expires_at=T0 + timedelta(seconds=62),
        )
    with pytest.raises(JobStateError, match="must extend"):
        coordinator.renew_lease(
            running.job_id,
            lease_token="worker-a:lease-1",
            now=T0 + timedelta(seconds=2),
            lease_expires_at=T0 + timedelta(seconds=30),
        )

    renewed = coordinator.renew_lease(
        running.job_id,
        lease_token="worker-a:lease-1",
        now=T0 + timedelta(seconds=2),
        lease_expires_at=T0 + timedelta(seconds=62),
    )
    assert renewed.revision == running.revision + 1
    assert renewed.updated_at == T0 + timedelta(seconds=2)
    assert renewed.lease_expires_at == T0 + timedelta(seconds=62)
    assert concrete.get(running.job_id) == renewed

    with pytest.raises(JobStateError, match="expired"):
        renew_evidence_job_lease(
            renewed,
            lease_token="worker-a:lease-1",
            now=T0 + timedelta(seconds=62),
            lease_expires_at=T0 + timedelta(seconds=92),
        )
    with pytest.raises(JobStateError, match="cannot claim"):
        coordinator.claim(
            running.job_id,
            lease_token="worker-b:lease-2",
            now=T0 + timedelta(seconds=3),
            lease_expires_at=T0 + timedelta(seconds=33),
        )


def test_queued_and_running_cancellation_transitions_are_terminally_safe() -> None:
    _, port = _store()
    coordinator = EvidenceJobCoordinator(port)
    coordinator.create(_runnable_job())

    cancelled_before_claim = coordinator.request_cancel(
        "job_runnable_01", now=T0 + timedelta(seconds=1)
    )
    assert cancelled_before_claim.status == "cancelled"
    with pytest.raises(JobStateError, match="cannot claim"):
        coordinator.claim(
            cancelled_before_claim.job_id,
            lease_token="worker-a:lease-1",
            now=T0 + timedelta(seconds=2),
            lease_expires_at=T0 + timedelta(seconds=32),
        )

    second = _runnable_job().model_copy(update={"job_id": "job_runnable_02"})
    coordinator.create(second)
    running = coordinator.claim(
        second.job_id,
        lease_token="worker-a:lease-2",
        now=T0 + timedelta(seconds=1),
        lease_expires_at=T0 + timedelta(seconds=31),
    )
    cancel_requested = coordinator.request_cancel(
        running.job_id, now=T0 + timedelta(seconds=2)
    )
    assert cancel_requested.status == "cancel_requested"
    with pytest.raises(JobStateError, match="does not own"):
        coordinator.acknowledge_cancel(
            running.job_id,
            lease_token="worker-b:lease-3",
            now=T0 + timedelta(seconds=3),
        )

    cancel_requested = coordinator.renew_lease(
        running.job_id,
        lease_token="worker-a:lease-2",
        now=T0 + timedelta(seconds=3),
        lease_expires_at=T0 + timedelta(seconds=62),
    )
    assert cancel_requested.status == "cancel_requested"
    assert cancel_requested.revision == running.revision + 2

    cancelled = coordinator.acknowledge_cancel(
        running.job_id,
        lease_token="worker-a:lease-2",
        now=T0 + timedelta(seconds=4),
    )
    assert cancelled.status == "cancelled"
    assert cancelled.finished_at == T0 + timedelta(seconds=4)
    assert cancelled.lease_token is None
    with pytest.raises(JobStateError, match="cannot renew"):
        coordinator.renew_lease(
            running.job_id,
            lease_token="worker-a:lease-2",
            now=T0 + timedelta(seconds=5),
            lease_expires_at=T0 + timedelta(seconds=92),
        )


def test_restart_recovers_expired_work_without_publishing_partial_run() -> None:
    concrete, port = _store()
    first_process = EvidenceJobCoordinator(port)
    first_process.create(_job())
    running = first_process.claim(
        "job_preflight_01",
        lease_token="worker-a:lease-1",
        now=T0 + timedelta(seconds=1),
        lease_expires_at=T0 + timedelta(seconds=31),
    )
    assert running.status == "running"
    assert running.attempt_count == 1

    restarted_process = EvidenceJobCoordinator(port)
    recovered = restarted_process.recover_unfinished(now=T0 + timedelta(seconds=32))

    assert [job.status for job in recovered] == ["queued"]
    persisted = concrete.get("job_preflight_01")
    assert persisted is not None
    assert persisted.publication is None
    assert persisted.lease_token is None

    rerun = restarted_process.claim(
        persisted.job_id,
        lease_token="worker-b:lease-2",
        now=T0 + timedelta(seconds=33),
        lease_expires_at=T0 + timedelta(seconds=63),
    )
    completed = restarted_process.complete(
        rerun.job_id,
        publication=_publication(),
        lease_token="worker-b:lease-2",
        now=T0 + timedelta(seconds=40),
    )

    assert completed.status == "succeeded"
    assert completed.publication == _publication()
    assert concrete.list_unfinished() == []


def test_cancel_wins_over_stale_success_and_restart_finishes_cancellation() -> None:
    concrete, port = _store()
    worker_process = EvidenceJobCoordinator(port)
    worker_process.create(_job())
    running = worker_process.claim(
        "job_preflight_01",
        lease_token="worker-a:lease-1",
        now=T0 + timedelta(seconds=1),
        lease_expires_at=T0 + timedelta(seconds=31),
    )
    stale_success = succeed_evidence_job(
        running,
        publication=_publication(),
        lease_token="worker-a:lease-1",
        now=T0 + timedelta(seconds=10),
    )

    restarted_process = EvidenceJobCoordinator(port)
    cancel_requested = restarted_process.request_cancel(
        running.job_id,
        now=T0 + timedelta(seconds=5),
    )
    assert cancel_requested.status == "cancel_requested"
    assert concrete.compare_and_swap(stale_success, expected_revision=running.revision) is False

    with pytest.raises(JobStateError, match="cancel_requested"):
        worker_process.complete(
            running.job_id,
            publication=_publication(),
            lease_token="worker-a:lease-1",
            now=T0 + timedelta(seconds=10),
        )

    recovered = restarted_process.recover_unfinished(now=T0 + timedelta(seconds=32))
    assert [job.status for job in recovered] == ["cancelled"]
    persisted = concrete.get(running.job_id)
    assert persisted is not None
    assert persisted.status == "cancelled"
    assert persisted.publication is None


def test_job_model_rejects_publication_outside_succeeded_state() -> None:
    invalid = _job().model_dump(mode="python")
    invalid["publication"] = _publication().model_dump(mode="python")

    with pytest.raises(ValidationError, match="publication"):
        EvidenceJob.model_validate(invalid)


@pytest.mark.parametrize(
    "changes",
    [
        {"lease_token": "orphaned-token"},
        {"lease_expires_at": T0 + timedelta(seconds=30)},
        {"started_at": T0 + timedelta(seconds=1)},
    ],
)
def test_job_model_rejects_partial_or_chronologically_impossible_state(
    changes: dict[str, object],
) -> None:
    invalid = _job().model_dump(mode="python")
    invalid.update(changes)

    with pytest.raises(ValidationError):
        EvidenceJob.model_validate(invalid)
