from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.jobs import (
    EvidenceJob,
    EvidenceJobBudget,
    EvidenceJobInput,
    create_evidence_job,
)
from app.backend.app.evidence.protocol_io import FrozenProtocol
from app.backend.app.evidence.run_abx import publish_completed_run_abx
from app.backend.app.evidence.runs import CompletedEvidenceRun, EvidenceRunStore
from app.backend.app.evidence.storage import EvidenceJobCoordinator
from app.backend.app.evidence.worker import EvidenceJobWorker
from app.backend.app.repository import ProjectRepository
from app.backend.tests.evidence_run_fixtures import completed_asos_run

T0 = datetime(2026, 9, 11, 16, 0, tzinfo=UTC)


class _MutableClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class _MutableMonotonic:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class _CompletedRunRunner:
    def __init__(self, after_run: Callable[[], None] | None = None) -> None:
        self.calls = 0
        self.after_run = after_run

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
    ) -> CompletedEvidenceRun:
        del source, principal
        self.calls += 1
        assert origin_job_id is not None
        assert execution_budget is not None
        run = completed_asos_run(
            origin_job_id=origin_job_id,
            origin_job_revision=origin_job_revision,
        )
        assert run.protocol_revision_id == frozen.protocol_revision_id
        assert out_store.create(run) is True
        if self.after_run is not None:
            self.after_run()
        return run


class _SimulatedCrash(BaseException):
    pass


def _write_job_inputs(tmp_path: Path) -> tuple[Path, Path]:
    run = completed_asos_run()
    protocol = next(
        artifact.payload for artifact in run.artifacts if artifact.role == "protocol"
    )
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_bytes(protocol)
    source_path = tmp_path / "source.parquet"
    source_path.write_bytes(b"worker-test-source")
    return protocol_path, source_path


def _budget(*, max_wall_time_ms: int = 5_000) -> EvidenceJobBudget:
    return EvidenceJobBudget(
        max_wall_time_ms=max_wall_time_ms,
        max_memory_bytes=268_435_456,
        max_scan_rows=10_000,
        max_output_bytes=16_777_216,
    )


def _create_job(
    repository: ProjectRepository,
    tmp_path: Path,
    *,
    job_id: str,
    budget: EvidenceJobBudget | None = None,
) -> EvidenceJob:
    run = completed_asos_run()
    protocol_path, source_path = _write_job_inputs(tmp_path)
    job = create_evidence_job(
        job_id=job_id,
        kind=run.kind,
        protocol_revision_id=run.protocol_revision_id,
        runnable_input=EvidenceJobInput(
            protocol_path=str(protocol_path.resolve()),
            source_path=str(source_path.resolve()),
            actor_ref="worker-test-operator",
            output_path=str((tmp_path / f"{job_id}.tmk").resolve()),
        ),
        budget=budget or _budget(),
        created_at=T0,
    )
    EvidenceJobCoordinator(repository.create_evidence_job_store()).create(job)
    return job


def _assert_one_terminal_job_and_at_most_one_run(
    repository: ProjectRepository,
    job_id: str,
    artifact_root: Path,
) -> EvidenceJob:
    job = repository.create_evidence_job_store().get(job_id)
    assert job is not None
    assert job.status in {"succeeded", "failed", "cancelled"}
    assert len(repository.create_evidence_run_store(artifact_root).list_run_ids()) <= 1
    return job


def test_worker_restart_resumes_a_published_archive_and_commits_one_run(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "restart.sqlite3"
    artifact_root = tmp_path / "artifacts"
    first_repository = ProjectRepository(str(database_path), busy_timeout_ms=5_000)
    job = _create_job(first_repository, tmp_path, job_id="job_worker_restart")
    clock = _MutableClock(T0 + timedelta(seconds=1))
    monotonic = _MutableMonotonic()
    runner = _CompletedRunRunner()

    def crash_after_publish(
        store: EvidenceRunStore,
        *,
        run_id: str,
        destination: str | Path,
        max_output_bytes: int | None = None,
    ) -> dict[str, Any]:
        publish_completed_run_abx(
            store,
            run_id=run_id,
            destination=destination,
            max_output_bytes=max_output_bytes,
        )
        raise _SimulatedCrash

    first_worker = EvidenceJobWorker(
        first_repository,
        artifact_root,
        worker_id="worker-first",
        clock=clock,
        monotonic=monotonic,
        lease_grace=timedelta(0),
        protocol_runner=runner,
        publisher=crash_after_publish,
    )
    with pytest.raises(_SimulatedCrash):
        first_worker.execute(job.job_id)

    running = first_repository.create_evidence_job_store().get(job.job_id)
    assert running is not None and running.status == "running"
    assert first_repository.create_evidence_run_store(artifact_root).list_run_ids() == []
    output = Path(job.runnable_input.output_path)
    assert verify_bundle(output)["valid"] is True
    first_repository.close()

    clock.value = T0 + timedelta(seconds=7)
    restarted_repository = ProjectRepository(str(database_path), busy_timeout_ms=5_000)
    restarted_worker = EvidenceJobWorker(
        restarted_repository,
        artifact_root,
        worker_id="worker-restarted",
        clock=clock,
        monotonic=monotonic,
        lease_grace=timedelta(0),
        protocol_runner=runner,
    )
    completed = restarted_worker.execute(job.job_id)

    assert completed.status == "succeeded"
    assert completed.attempt_count == 2
    assert runner.calls == 2
    assert restarted_repository.create_evidence_run_store(
        artifact_root
    ).list_run_ids() == [completed.publication.run_id]
    assert verify_bundle(output)["bundle_id"] == completed.publication.bundle_id
    restarted_repository.close()


def test_duplicate_worker_execution_reuses_the_single_terminal_result(
    tmp_path: Path,
) -> None:
    repository = ProjectRepository(str(tmp_path / "duplicate.sqlite3"))
    artifact_root = tmp_path / "artifacts"
    job = _create_job(repository, tmp_path, job_id="job_worker_duplicate")
    runner = _CompletedRunRunner()
    worker = EvidenceJobWorker(
        repository,
        artifact_root,
        worker_id="worker-duplicate",
        clock=_MutableClock(T0 + timedelta(seconds=1)),
        monotonic=_MutableMonotonic(),
        protocol_runner=runner,
    )

    first = worker.execute(job.job_id)
    second = worker.execute(job.job_id)

    assert first == second
    assert runner.calls == 1
    terminal = _assert_one_terminal_job_and_at_most_one_run(
        repository,
        job.job_id,
        artifact_root,
    )
    assert terminal.status == "succeeded"
    repository.close()


def test_worker_timeout_fails_the_job_without_publishing_a_run(tmp_path: Path) -> None:
    repository = ProjectRepository(str(tmp_path / "timeout.sqlite3"))
    artifact_root = tmp_path / "artifacts"
    job = _create_job(
        repository,
        tmp_path,
        job_id="job_worker_timeout",
        budget=_budget(max_wall_time_ms=100),
    )
    monotonic = _MutableMonotonic()
    runner = _CompletedRunRunner(after_run=lambda: setattr(monotonic, "value", 0.2))
    worker = EvidenceJobWorker(
        repository,
        artifact_root,
        worker_id="worker-timeout",
        clock=_MutableClock(T0 + timedelta(milliseconds=1)),
        monotonic=monotonic,
        protocol_runner=runner,
    )

    terminal = worker.execute(job.job_id)

    assert terminal.status == "failed"
    assert terminal.failure is not None
    assert terminal.failure.code == "execution_timeout"
    assert repository.create_evidence_run_store(artifact_root).list_run_ids() == []
    assert not Path(job.runnable_input.output_path).exists()
    repository.close()


def test_worker_corrupt_input_is_a_terminal_failure_without_a_run(tmp_path: Path) -> None:
    repository = ProjectRepository(str(tmp_path / "corrupt-input.sqlite3"))
    artifact_root = tmp_path / "artifacts"
    job = _create_job(repository, tmp_path, job_id="job_worker_corrupt_input")
    Path(job.runnable_input.protocol_path).write_bytes(b"not: [valid")
    runner = _CompletedRunRunner()
    worker = EvidenceJobWorker(
        repository,
        artifact_root,
        worker_id="worker-corrupt-input",
        clock=_MutableClock(T0 + timedelta(seconds=1)),
        monotonic=_MutableMonotonic(),
        protocol_runner=runner,
    )

    terminal = worker.execute(job.job_id)

    assert terminal.status == "failed"
    assert terminal.failure is not None
    assert terminal.failure.code == "invalid_input"
    assert runner.calls == 0
    assert repository.create_evidence_run_store(artifact_root).list_run_ids() == []
    repository.close()


def test_worker_archive_publish_failure_is_terminal_and_has_no_run(
    tmp_path: Path,
) -> None:
    repository = ProjectRepository(str(tmp_path / "publish-failure.sqlite3"))
    artifact_root = tmp_path / "artifacts"
    job = _create_job(repository, tmp_path, job_id="job_worker_publish_failure")

    def fail_publish(*args: Any, **kwargs: Any) -> dict[str, Any]:
        del args, kwargs
        raise OSError("simulated archive publish failure")

    worker = EvidenceJobWorker(
        repository,
        artifact_root,
        worker_id="worker-publish-failure",
        clock=_MutableClock(T0 + timedelta(seconds=1)),
        monotonic=_MutableMonotonic(),
        protocol_runner=_CompletedRunRunner(),
        publisher=fail_publish,
    )

    terminal = worker.execute(job.job_id)

    assert terminal.status == "failed"
    assert terminal.failure is not None
    assert terminal.failure.code == "publication_failed"
    assert repository.create_evidence_run_store(artifact_root).list_run_ids() == []
    repository.close()


def test_atomic_run_commit_rolls_back_before_the_job_is_failed(tmp_path: Path) -> None:
    database_path = tmp_path / "atomic-finalize.sqlite3"
    repository = ProjectRepository(str(database_path))
    artifact_root = tmp_path / "artifacts"
    job = _create_job(repository, tmp_path, job_id="job_worker_atomic_finalize")
    repository.create_evidence_run_store(artifact_root)
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(
            """
            CREATE TRIGGER reject_worker_run
            BEFORE INSERT ON evidence_runs
            BEGIN
                SELECT RAISE(ABORT, 'forced worker run failure');
            END
            """
        )
    worker = EvidenceJobWorker(
        repository,
        artifact_root,
        worker_id="worker-atomic-finalize",
        clock=_MutableClock(T0 + timedelta(seconds=1)),
        monotonic=_MutableMonotonic(),
        protocol_runner=_CompletedRunRunner(),
    )

    terminal = worker.execute(job.job_id)

    assert terminal.status == "failed"
    assert terminal.failure is not None
    assert terminal.failure.code == "run_publication_failed"
    with closing(sqlite3.connect(database_path)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence_runs").fetchone() == (
            0,
        )
    leaked_objects = list(artifact_root.glob("sha256/*/*"))
    assert leaked_objects
    cleanup = repository.create_evidence_run_store(
        artifact_root
    ).cleanup_orphaned_artifacts(
        max_objects=500,
        minimum_age=timedelta(0),
        now=datetime.now(UTC),
        dry_run=False,
    )
    assert cleanup.orphaned_objects == len(leaked_objects)
    assert cleanup.deleted_objects == len(leaked_objects)
    assert not any(path.exists() for path in leaked_objects)
    repository.close()
