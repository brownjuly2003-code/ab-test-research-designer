from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Any, cast

from fastapi import APIRouter, Depends, Request

from app.backend.app.schemas.api import (
    WorkspaceBundle,
    WorkspaceImportResponse,
    WorkspaceValidationResponse,
)

if TYPE_CHECKING:
    from app.backend.app.config import Settings
    from app.backend.app.http_utils import SlidingWindowRateLimiter
    from app.backend.app.repository import ProjectRepository


async def _archive_contents(request: Request) -> dict[str, Any]:
    # FastAPI caches this JSON when it validates the WorkspaceBundle request body.
    return cast("dict[str, Any]", await request.json())


_ArchiveContents = Annotated[dict[str, Any], Depends(_archive_contents)]


def create_workspace_router(
    settings: "Settings",
    repository: "ProjectRepository",
    rate_limiter: "SlidingWindowRateLimiter",
    require_auth: Callable[[Request], None],
    require_write_auth: Callable[[Request], None],
) -> APIRouter:
    router = APIRouter(tags=["workspace"])

    @router.get(
        "/api/v1/workspace/export",
        response_model=WorkspaceBundle,
        dependencies=[Depends(require_auth)],
    )
    def export_workspace() -> WorkspaceBundle:
        return WorkspaceBundle.model_validate(repository.export_workspace(api_format=True))

    @router.post(
        "/api/v1/workspace/validate",
        response_model=WorkspaceValidationResponse,
        dependencies=[Depends(require_write_auth)],
    )
    def validate_workspace(payload: WorkspaceBundle, archive: _ArchiveContents) -> WorkspaceValidationResponse:
        verified = repository.validate_workspace_bundle(payload.model_dump(), archive=archive)
        return WorkspaceValidationResponse.model_validate(verified)

    @router.post(
        "/api/v1/workspace/import",
        response_model=WorkspaceImportResponse,
        dependencies=[Depends(require_write_auth)],
    )
    def import_workspace(request: Request, payload: WorkspaceBundle, archive: _ArchiveContents) -> WorkspaceImportResponse:
        imported = repository.import_workspace(payload.model_dump(), archive=archive)
        repository.log_audit_entry(
            action="workspace_imported",
            key_id=getattr(request.state, "auth_key_id", None),
            actor=getattr(request.state, "audit_actor", None) or "anonymous",
            request_id=getattr(request.state, "request_id", None),
            ip_address=request.client.host if request.client else None,
        )
        return WorkspaceImportResponse.model_validate(imported)

    return router
