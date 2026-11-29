"""Binding of the monitoring plan a running experiment is read against.

The plan (planned sample size per variant and the look boundaries) is stored by the
write-authorized operations only: exposure ingestion binds it, and a design edit of an
experiment that already has one re-plans it. The live reads use the stored plan and never
store one themselves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.backend.app.services.live_stats_service import resolve_monitoring_plan

if TYPE_CHECKING:
    from app.backend.app.repository import ProjectRepository

# Each write is followed by another look at the design. A further write is needed only when
# yet another design edit landed between two reads of one call.
_BIND_WRITES = 3


class MonitoringPlanConflict(RuntimeError):
    """The design changed during every attempt to store its monitoring plan."""


def bind_monitoring_plan(
    repository: ProjectRepository,
    experiment_id: str,
    *,
    only_if_bound: bool = False,
) -> dict[str, Any] | None:
    """Store the plan for the experiment's current design unless one is already in force.

    Returns the plan in force afterwards: the stored one when the sizing inputs are unchanged,
    the plan that won when another writer bound one first, a new one after a design edit, or
    ``None`` when the experiment is unknown or its design cannot be sized.

    ``only_if_bound`` limits the call to experiments that already have a plan (a design edit
    of an experiment that has not started must not bind anything).

    The design and the plan are two reads, and the compare-and-swap guards the plan only: a
    design edit between them leaves a plan for the design that was read, not for the one in
    force. So every write is followed by another look at both, and the call returns only a
    plan it has found stored for the design it then read. When the design is still another
    one after ``_BIND_WRITES`` writes the call raises ``MonitoringPlanConflict`` instead of
    returning a plan it could not confirm; the stored plan is then the one of an earlier
    design, which the reads report as not stored and the next write replaces.
    """
    for attempt in range(_BIND_WRITES + 1):
        project = repository.get_project(experiment_id, include_archived=True)
        if project is None:
            return None
        stored = repository.get_monitoring_plan(experiment_id)
        if stored is None and only_if_bound:
            return None
        payload = project["payload"]
        n_looks = int(payload.get("constraints", {}).get("n_looks", 1))
        plan, is_new = resolve_monitoring_plan(payload, n_looks, stored)
        if plan is None or not is_new:
            return plan
        if attempt < _BIND_WRITES:
            repository.save_monitoring_plan(experiment_id, plan, replaces=stored)
    raise MonitoringPlanConflict(
        f"the design of experiment {experiment_id} changed during each of {_BIND_WRITES} "
        "attempts to store its monitoring plan"
    )
