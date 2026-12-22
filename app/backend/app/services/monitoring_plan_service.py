"""Binding of the monitoring plan a running experiment is read against.

The plan (planned sample size per variant and the look boundaries) is stored by the
write-authorized operations only: exposure ingestion binds it, and a design edit of an
experiment that already has one re-plans it. The live reads use the stored plan and never
store one themselves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.backend.app.repository import ProjectRepository


def bind_monitoring_plan(
    repository: ProjectRepository,
    experiment_id: str,
    *,
    only_if_bound: bool = False,
) -> dict[str, Any] | None:
    """Bind the plan for the current design in one project write transaction."""
    plan: dict[str, Any] | None = repository.bind_monitoring_plan(experiment_id, only_if_bound=only_if_bound)
    return plan
