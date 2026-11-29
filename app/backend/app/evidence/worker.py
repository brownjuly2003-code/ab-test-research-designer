"""Durable single-attempt execution for persisted evidence jobs."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, cast

from app.backend.app.evidence._common import (
    canonical_json_bytes,
    load_ijson_object,
    sha256_hex,
)
from app.backend.app.evidence.abx import AbxError, schema_violations, verify_bundle
from app.backend.app.evidence.jobs import (
    EvidenceJob,
    EvidenceJobBudget,
    EvidenceJobInput,
    JobFailure,
    JobPublication,
    job_accepts_run_kind,
    succeed_evidence_job,
)
from app.backend.app.evidence.pipeline import run_protocol
from app.backend.app.evidence.protocol_io import (
    PROTOCOL_SCHEMA_ID,
    FrozenProtocol,
    ProtocolIoError,
    freeze,
    load_protocol,
)
from app.backend.app.evidence.run_abx import (
    materialize_completed_run_logical_abx,
    publish_completed_run_abx,
)
from app.backend.app.evidence.runs import CompletedEvidenceRun, EvidenceRunStore
from app.backend.app.evidence.sql_run_store import SqlEvidenceRunStore
from app.backend.app.evidence.storage import EvidenceJobCoordinator
from app.backend.app.repository import ProjectRepository

_TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


class _ProtocolRunner(Protocol):
    def __call__(
        self,
        frozen: FrozenProtocol,
        source: Path,
        *,
        principal: object,
        out_store: EvidenceRunStore,
        origin_job_id: str | None = None,
        origin_job_revision: int = 1,
        execution_budget: EvidenceJobBudget | None = None,
    ) -> CompletedEvidenceRun: ...


class _Publisher(Protocol):
    def __call__(
        self,
        store: EvidenceRunStore,
        *,
        run_id: str,
        destination: str | Path,
        max_output_bytes: int | None = None,
    ) -> dict[str, Any]: ...


class _SingleRunStore:
    def __init__(self) -> None:
        self._run: CompletedEvidenceRun | None = None

    def create(self, run: CompletedEvidenceRun) -> bool:
        if self._run is None:
            self._run = run
            return True
        if self._run.run_id != run.run_id:
            raise ValueError("one worker attempt may stage only one completed run")
        return False

    def get(self, run_id: str) -> CompletedEvidenceRun | None:
        if self._run is None or self._run.run_id != run_id:
            return None
        return self._run


class _AttemptFailure(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class EvidenceJobWorker:
    """Recover, claim, stage, publish, and atomically finalize one durable job."""

    def __init__(
        self,
        repository: ProjectRepository,
        artifact_root: str | Path,
        *,
        worker_id: str,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        lease_grace: timedelta = timedelta(seconds=30),
        protocol_runner: _ProtocolRunner = run_protocol,
        publisher: _Publisher = publish_completed_run_abx,
    ) -> None:
        normalized_worker_id = worker_id.strip()
        if not normalized_worker_id or len(normalized_worker_id) > 128:
            raise ValueError("worker_id must contain between 1 and 128 characters")
        if lease_grace < timedelta(0):
            raise ValueError("lease_grace must not be negative")
        self._worker_id = normalized_worker_id
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic = monotonic or time.monotonic
        self._lease_grace = lease_grace
        self._protocol_runner = protocol_runner
        self._publisher = publisher
        self._job_store = repository.create_evidence_job_store()
        self._coordinator = EvidenceJobCoordinator(self._job_store)
        self._run_store: SqlEvidenceRunStore = repository.create_evidence_run_store(
            artifact_root
        )

    def execute(self, job_id: str) -> EvidenceJob:
        recovered = self._coordinator.recover(job_id, now=self._clock())
        if recovered.status in _TERMINAL_STATUSES or recovered.status != "queued":
            return recovered

        lease_token = self._lease_token(recovered)
        lease_budget_ms = (
            recovered.budget.max_wall_time_ms
            if recovered.budget is not None
            else 1
        )
        claim_time = self._clock()
        claimed = self._coordinator.claim(
            job_id,
            lease_token=lease_token,
            now=claim_time,
            lease_expires_at=(
                claim_time
                + timedelta(milliseconds=lease_budget_ms)
                + self._lease_grace
            ),
        )
        started = self._monotonic()

        try:
            runnable_input, budget = self._runnable_contract(claimed)
            frozen = self._load_frozen_protocol(Path(runnable_input.protocol_path))
            if frozen.protocol_revision_id != claimed.protocol_revision_id:
                raise ValueError(
                    "runnable protocol no longer matches the persisted revision"
                )
            staging_store = _SingleRunStore()
            run = self._protocol_runner(
                frozen,
                Path(runnable_input.source_path),
                principal=runnable_input.actor_ref,
                out_store=staging_store,
                origin_job_id=claimed.job_id,
                origin_job_revision=claimed.revision,
                execution_budget=budget,
            )
            self._validate_staged_run(claimed, staging_store, run)
            self._check_deadline(started, budget)
        except _AttemptFailure as failure:
            return self._fail(claimed, lease_token, failure)
        except Exception as exc:
            return self._fail(
                claimed,
                lease_token,
                _AttemptFailure("invalid_input", str(exc), retryable=False),
            )

        destination = Path(runnable_input.output_path)
        try:
            verification = self._publish_and_verify(
                staging_store,
                run,
                destination=destination,
                max_output_bytes=budget.max_output_bytes,
            )
        except Exception as exc:
            return self._fail(
                claimed,
                lease_token,
                _AttemptFailure("publication_failed", str(exc), retryable=True),
            )

        try:
            self._check_deadline(started, budget)
        except _AttemptFailure as failure:
            return self._fail(claimed, lease_token, failure)

        publication = JobPublication(
            run_id=run.run_id,
            bundle_id=cast(str, verification["bundle_id"]),
            artifact_ref=str(destination.resolve()),
        )
        try:
            succeeded = succeed_evidence_job(
                claimed,
                publication=publication,
                lease_token=lease_token,
                now=self._clock(),
            )
            self._run_store.finalize_job_success(
                run,
                succeeded,
                expected_job_revision=claimed.revision,
            )
        except Exception as exc:
            return self._fail(
                claimed,
                lease_token,
                _AttemptFailure(
                    "run_publication_failed",
                    str(exc),
                    retryable=True,
                ),
            )
        return succeeded

    def _lease_token(self, job: EvidenceJob) -> str:
        identity = f"{job.job_id}:{job.revision + 1}".encode()
        return f"{self._worker_id}:{hashlib.sha256(identity).hexdigest()}"

    @staticmethod
    def _runnable_contract(
        job: EvidenceJob,
    ) -> tuple[EvidenceJobInput, EvidenceJobBudget]:
        if job.runnable_input is None or job.budget is None:
            raise _AttemptFailure(
                "invalid_input",
                "evidence job has no runnable input and execution budget",
                retryable=False,
            )
        return job.runnable_input, job.budget

    @staticmethod
    def _load_frozen_protocol(path: Path) -> FrozenProtocol:
        try:
            return freeze(load_protocol(path))
        except ProtocolIoError as strict_error:
            try:
                protocol = load_ijson_object(path.read_bytes())
                violations = schema_violations(protocol, PROTOCOL_SCHEMA_ID)
                if violations:
                    raise ValueError("frozen protocol schema is invalid")
                canonical_bytes = canonical_json_bytes(protocol)
            except (OSError, TypeError, ValueError):
                raise strict_error from None
            return FrozenProtocol(
                canonical_bytes=canonical_bytes,
                protocol_revision_id=sha256_hex(canonical_bytes),
            )

    @staticmethod
    def _validate_staged_run(
        claimed: EvidenceJob,
        staging_store: EvidenceRunStore,
        run: CompletedEvidenceRun,
    ) -> None:
        staged = staging_store.get(run.run_id)
        if staged is None or staged.record_digest != run.record_digest:
            raise ValueError("protocol runner did not stage its returned completed run")
        if (
            run.origin_job_id != claimed.job_id
            or run.origin_job_revision != claimed.revision
            or run.protocol_revision_id != claimed.protocol_revision_id
            or not job_accepts_run_kind(claimed.kind, run.kind)
        ):
            raise ValueError("completed run does not match its claimed job revision")

    def _check_deadline(self, started: float, budget: EvidenceJobBudget) -> None:
        elapsed_ms = max(0.0, self._monotonic() - started) * 1_000
        if elapsed_ms > budget.max_wall_time_ms:
            raise _AttemptFailure(
                "execution_timeout",
                f"worker exceeded the {budget.max_wall_time_ms} ms wall-time budget",
                retryable=False,
            )

    def _publish_and_verify(
        self,
        staging_store: EvidenceRunStore,
        run: CompletedEvidenceRun,
        *,
        destination: Path,
        max_output_bytes: int,
    ) -> dict[str, Any]:
        expected = materialize_completed_run_logical_abx(run)
        if not os.path.lexists(destination):
            self._publisher(
                staging_store,
                run_id=run.run_id,
                destination=destination,
                max_output_bytes=max_output_bytes,
            )
        verification = verify_bundle(destination)
        if (
            verification.get("valid") is not True
            or verification.get("run_id") != run.run_id
            or verification.get("bundle_id") != expected.bundle_id
        ):
            raise AbxError(
                "published archive does not match the staged completed run"
            )
        try:
            output_size = destination.stat().st_size
        except OSError as exc:
            raise AbxError(f"could not stat the published archive: {exc}") from exc
        if output_size > max_output_bytes:
            raise AbxError(
                f"published archive is {output_size} bytes; output byte budget is "
                f"{max_output_bytes} bytes"
            )
        return verification

    def _fail(
        self,
        claimed: EvidenceJob,
        lease_token: str,
        failure: _AttemptFailure,
    ) -> EvidenceJob:
        message = str(failure).strip() or failure.code
        return self._coordinator.fail(
            claimed.job_id,
            failure=JobFailure(
                code=failure.code,
                message=message[:4096],
                retryable=failure.retryable,
            ),
            lease_token=lease_token,
            now=self._clock(),
        )


__all__ = ["EvidenceJobWorker"]
