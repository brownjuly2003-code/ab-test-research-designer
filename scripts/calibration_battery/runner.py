"""Bounded, spawn-safe chunks; only the parent merges and checkpoints results."""

import multiprocessing
import os
import signal
import socket
import time
from collections import Counter
from dataclasses import fields
from multiprocessing.connection import (
    Client,
    Connection,
    answer_challenge,
    deliver_challenge,
    wait,
)

from .checkpoint import merge_diagnostic
from .design import ROOT_SEED, SUBJECTS
from .inference import Counts
from .sampling import generate
from .subjects import SubjectRunner

CHECKPOINT_SECONDS = 30
DEFAULT_CHUNK_SIZE = 200
THREAD_VARIABLES = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


class SegmentPaused(TimeoutError):
    """The logical run is incomplete; resume its missing chunks on another night."""


def _chunk(task, subject_runner, heartbeat=None):
    scenario, cells, start, stop, batch_size, root_seed = task
    started = time.monotonic()
    observations = {cell.id: Counts() for cell in cells}
    diagnostic = {"refusals": {}, "blocked_reads": 0, "wall_seconds": 0.0}
    for data in generate(
        scenario, start=start, stop=stop, batch_size=batch_size, root_seed=root_seed
    ):
        result = subject_runner.trajectory(scenario, data)
        for cell in cells:
            reads = result["events"][cell.guarantee]
            if len(reads) != scenario.looks:
                raise ValueError("subject omitted scheduled reads")
            observations[cell.id].add_trajectory(reads)
        merge_diagnostic(
            diagnostic,
            {
                k: result[k]
                for k in ("refusals", "blocked_reads", "directional", "actual_events")
                if k in result
            },
        )
        if heartbeat:
            heartbeat()
    diagnostic["wall_seconds"] = time.monotonic() - started
    return {
        "scenario_id": scenario.id,
        "start": start,
        "stop": stop,
        "counts": observations,
        "diagnostic": diagnostic,
    }


def _worker(address, authkey, subject_runner):
    # Ctrl-C is handled by the parent at merge boundaries, never mid-count.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with Client(address, family="AF_INET", authkey=authkey) as connection:
        try:
            subject_runner = (
                subject_runner if subject_runner is not None else SubjectRunner()
            )
            while (task := connection.recv()) is not None:
                connection.send((True, _chunk(task, subject_runner)))
        except BaseException as error:
            connection.send((False, f"{type(error).__name__}: {error}"))


def _parallel(tasks, workers, subject_runner, merge, heartbeat, deadline=None):
    context = multiprocessing.get_context("spawn")
    processes, connections, pending = [], [], {}
    failed = True
    try:
        for _ in range(workers):
            heartbeat()
            task = next(tasks, None)
            if task is None:
                break
            # Loopback sockets also work with restricted Windows tokens whose
            # default named-pipe ACL denies multiprocessing.Pipe. Authenticate
            # both endpoints before unpickling, using a fresh key per worker.
            with socket.create_server(("127.0.0.1", 0), backlog=1) as listener:
                authkey = os.urandom(32)
                process = context.Process(
                    target=_worker,
                    args=(listener.getsockname(), authkey, subject_runner),
                )
                processes.append(process)
                process.start()
                while True:
                    listener.settimeout(max(0.001, min(1, heartbeat())))
                    try:
                        accepted, _ = listener.accept()
                        break
                    except TimeoutError:
                        if process.exitcode is not None:
                            raise RuntimeError(
                                f"calibration worker failed to start (exit {process.exitcode})"
                            ) from None
                parent = Connection(accepted.detach())
                connections.append(parent)
                deliver_challenge(parent, authkey)
                answer_challenge(parent, authkey)
            parent.send(task)
            pending[parent] = process
            heartbeat()
        while pending:
            ready = wait(
                [*pending, *(p.sentinel for p in pending.values())], timeout=heartbeat()
            )
            # Receive completed chunks before testing sentinels: a worker may have
            # returned its last result immediately before exiting unexpectedly.
            for connection in tuple(pending):
                if connection not in ready:
                    continue
                try:
                    success, result = connection.recv()
                except (EOFError, OSError) as error:
                    raise RuntimeError(
                        "calibration worker exited without a complete chunk"
                    ) from error
                process = pending.pop(connection)
                if not success:
                    raise RuntimeError(f"calibration worker failed: {result}")
                merge(result)
                heartbeat()
                task = next(tasks, None)
                connection.send(task)
                if task is not None:
                    pending[connection] = process
            for process in pending.values():
                if process.sentinel in ready:
                    process.join()
                    raise RuntimeError(
                        f"calibration worker exited unexpectedly (exit {process.exitcode})"
                    )
        failed = False
    finally:
        if failed:
            for process in processes:
                if process.pid is not None and process.is_alive():
                    process.terminate()
        for process in processes:
            if process.pid is not None:
                process.join(
                    timeout=max(0, deadline - time.monotonic()) / 2
                    if deadline
                    else None
                )
                if process.is_alive():
                    process.kill()
                    process.join(
                        timeout=max(0, deadline - time.monotonic())
                        if deadline
                        else None
                    )
        if failed:
            # Each connection holds at most one small result. Keep fully delivered
            # chunks, including those completed while another worker failed.
            for connection in pending:
                try:
                    if connection.poll():
                        success, result = connection.recv()
                        if success:
                            merge(result)
                except (EOFError, OSError):
                    pass  # Killed during delivery: the whole chunk stays missing.
        for connection in connections:
            connection.close()
        for process in processes:
            process.close()


def run(
    manifest,
    repeats,
    observations,
    diagnostics,
    *,
    batch_size=32,
    root_seed=ROOT_SEED,
    checkpoint=None,
    subject_runner=None,
    workers=1,
    chunk_size=DEFAULT_CHUNK_SIZE,
    subjects=None,
    ledger=None,
    deadline=None,
    shutdown_reserve=1.0,
):
    if (
        type(workers) is not int
        or not 1 <= workers <= 12
        or type(chunk_size) is not int
        or chunk_size < 1
    ):
        raise ValueError("workers must be 1..12 and chunk size a positive integer")
    if ledger is not None and (
        ledger.repeats != repeats
        or ledger.chunk_size != chunk_size
        or ledger.identity["root_seed"] != root_seed
        or observations is not ledger.observations
        or diagnostics is not ledger.diagnostics
    ):
        raise ValueError("runner controls/state do not match the frozen ledger")
    available = set(SUBJECTS) | {c.scenario.subject for c in manifest}
    selected = (
        {c.scenario.subject for c in manifest} if subjects is None else set(subjects)
    )
    if not selected or not selected <= available:
        raise ValueError("unknown or empty subject selection")
    # Set before spawn so scientific imports in each child use one thread.
    for name in THREAD_VARIABLES:
        os.environ[name] = "1"
    scenarios = {}
    for cell in manifest:
        if cell.scope != "unsupported" and cell.scenario.subject in selected:
            scenarios.setdefault(cell.scenario, []).append(cell)
    tasks = (
        (
            scenario,
            cells,
            start,
            min(start + chunk_size, repeats),
            batch_size,
            root_seed,
        )
        for scenario, cells in scenarios.items()
        for start in range(0, repeats, chunk_size)
        if ledger is None
        or not ledger.contains(scenario.id, start, min(start + chunk_size, repeats))
    )
    last_checkpoint = time.monotonic()
    interrupted = False
    completed = Counter(
        {
            s.id: observations.get(cells[0].id, Counts()).completed
            for s, cells in scenarios.items()
        }
    )
    finished = sum(n == repeats for n in completed.values())

    def interrupt(signum, frame):
        nonlocal interrupted
        interrupted = True

    def heartbeat():
        nonlocal last_checkpoint
        if interrupted:
            raise KeyboardInterrupt
        if deadline is not None and time.monotonic() >= deadline - shutdown_reserve:
            raise SegmentPaused("segment cap: unfinished chunks remain pending")
        if time.monotonic() - last_checkpoint >= CHECKPOINT_SECONDS:
            if checkpoint:
                checkpoint()
            last_checkpoint = time.monotonic()
        remaining = max(0, CHECKPOINT_SECONDS - (time.monotonic() - last_checkpoint))
        return (
            min(remaining, max(0, deadline - shutdown_reserve - time.monotonic()))
            if deadline
            else remaining
        )

    def merge(result):
        nonlocal finished
        scenario_id, counts, diagnostic = (
            result["scenario_id"],
            result["counts"],
            result["diagnostic"],
        )
        if ledger is not None:
            if not ledger.accept(result):
                return
        else:
            for cell_id, value in counts.items():
                previous = observations.get(cell_id, Counts())
                observations[cell_id] = Counts(
                    **{
                        field.name: getattr(previous, field.name)
                        + getattr(value, field.name)
                        for field in fields(Counts)
                    }
                )
            merge_diagnostic(diagnostics.setdefault(scenario_id, {}), diagnostic)
        refusals = diagnostics[scenario_id]["refusals"]
        completed[scenario_id] += next(iter(counts.values())).completed
        if completed[scenario_id] == repeats:
            finished += 1
            print(
                f"[{finished}/{len(scenarios)}] {scenario_id}: {repeats} trajectories; "
                f"refused reads={sum(refusals.values())}",
                flush=True,
            )

    previous_handler = signal.signal(signal.SIGINT, interrupt)
    try:
        if workers == 1 and deadline is None:
            subject_runner = (
                subject_runner if subject_runner is not None else SubjectRunner()
            )
            for task in tasks:
                merge(_chunk(task, subject_runner, heartbeat))
                heartbeat()
        else:
            _parallel(tasks, workers, subject_runner, merge, heartbeat, deadline)
        heartbeat()
    finally:
        signal.signal(signal.SIGINT, previous_handler)
