from collections.abc import AsyncIterator, Callable
from io import TextIOWrapper
from tempfile import SpooledTemporaryFile
from typing import TYPE_CHECKING, Annotated, TextIO

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.backend.app.schemas.api import AuditLogResponse

if TYPE_CHECKING:
    from app.backend.app.config import Settings
    from app.backend.app.http_utils import SlidingWindowRateLimiter
    from app.backend.app.repository import ProjectRepository


async def _audit_csv_file() -> AsyncIterator[TextIO]:
    # An async dependency also exits the context when the request task is cancelled.
    with TextIOWrapper(SpooledTemporaryFile(max_size=1024 * 1024), encoding="utf-8", newline="") as output:
        yield output


def create_audit_router(
    settings: "Settings",
    repository: "ProjectRepository",
    rate_limiter: "SlidingWindowRateLimiter",
    require_auth: Callable[[Request], None],
    require_write_auth: Callable[[Request], None],
) -> APIRouter:
    router = APIRouter(tags=["audit"])

    @router.get(
        "/api/v1/audit",
        response_model=AuditLogResponse,
        dependencies=[Depends(require_auth)],
    )
    def get_audit_log(
        project_id: str | None = Query(default=None),
        key_id: str | None = Query(default=None),
        action: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=500),
    ) -> AuditLogResponse:
        return AuditLogResponse.model_validate(
            repository.list_audit_entries(project_id=project_id, key_id=key_id, action=action, limit=limit)
        )

    @router.get(
        "/api/v1/audit/export",
        dependencies=[Depends(require_write_auth)],
    )
    def export_audit_log(
        output: Annotated[TextIO, Depends(_audit_csv_file)],
        project_id: str | None = Query(default=None),
        key_id: str | None = Query(default=None),
        action: str | None = Query(default=None),
    ) -> Response:
        # Finish the database read before sending HTTP 200 or waiting for a slow client.
        repository.write_audit_entries_csv(output, project_id=project_id, key_id=key_id, action=action)
        output.flush()
        content = output.buffer
        size = content.tell()
        content.seek(0)
        return StreamingResponse(
            iter(lambda: content.read(64 * 1024), b""),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="audit-log.csv"',
                "Content-Length": str(size),
            },
        )

    return router
