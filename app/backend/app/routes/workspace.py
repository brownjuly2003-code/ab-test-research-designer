import json
from collections.abc import Callable, Iterator
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Annotated, Any, cast

from fastapi import APIRouter, Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.backend.app.errors import ApiError
from app.backend.app.schemas.api import (
    WorkspaceBundle,
    WorkspaceImportResponse,
    WorkspaceIntegrityCounts,
    WorkspaceValidationResponse,
)

if TYPE_CHECKING:
    from app.backend.app.config import Settings
    from app.backend.app.http_utils import SlidingWindowRateLimiter
    from app.backend.app.repository import ProjectRepository


def _integer_metadata(archive: object) -> Iterator[tuple[tuple[str | int, ...], object]]:
    # This dependency runs before the request model checks the record shapes.
    if not isinstance(archive, dict):
        return
    yield ("schema_version",), archive.get("schema_version")
    projects = archive.get("projects")
    if isinstance(projects, list):
        for index, project in enumerate(projects):
            if isinstance(project, dict):
                yield ("projects", index, "payload_schema_version"), project.get("payload_schema_version")
    integrity = archive.get("integrity")
    if isinstance(integrity, dict) and isinstance(counts := integrity.get("counts"), dict):
        for name in WorkspaceIntegrityCounts.model_fields:
            yield ("integrity", "counts", name), counts.get(name)


async def _archive_contents(request: Request) -> dict[str, Any]:
    archive = await request.json()
    # FastAPI's JSON decoder can round a fraction to an integer before validation.
    # Read decimal tokens only for legacy files with floating-point metadata.
    tokens = None
    for path, value in _integer_metadata(archive):
        if not isinstance(value, float) or not value.is_integer():
            continue
        if tokens is None:
            try:
                tokens = json.loads(await request.body(), parse_float=str)
            except (RecursionError, ValueError):
                raise ApiError("Cannot read the workspace backup as JSON.", error_code="workspace_invalid_record") from None
        token = tokens
        for key in path:
            token = token[key]
        try:
            if Decimal(token) == int(value):
                continue
        except InvalidOperation:
            pass  # The exponent exceeds Decimal's range.
        raise RequestValidationError([{
            "type": "int_from_float",
            "loc": ("body", *path),
            "msg": "Workspace versions and counts must be integers readable without rounding",
        }])
    return cast("dict[str, Any]", archive)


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
        try:
            return WorkspaceBundle.model_validate(repository.export_workspace(api_format=True))
        except (UnicodeDecodeError, ValidationError):
            # Keep saved data out of errors and logs even if decoding fails before schema validation.
            raise ApiError(
                "Saved projects or history do not match the backup format. Keep a copy of the source database.",
                error_code="workspace_export_incompatible",
                status_code=409,
            ) from None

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
        with repository.audited_write():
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
