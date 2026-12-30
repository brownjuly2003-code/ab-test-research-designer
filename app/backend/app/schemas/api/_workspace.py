"""Workspace backup bundle payloads."""

import math
import re
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    ValidationInfo,
    field_validator,
)

from app.backend.app.schemas.api._experiment import ExperimentInput
from app.backend.app.schemas.api._projects import AnalysisResponse
from app.backend.app.schemas.legacy_guardrails import migrate_named_guardrails


def _require_finite_numbers[T: BaseModel](record: T) -> T:
    # Check after coercion, when even "1e309" can become infinity. The response
    # serializer would replace it with null and invalidate the backup.
    pending: list[object] = list(vars(record).values())
    while pending:
        value = pending.pop()
        if value is None or isinstance(value, (str, int)):
            continue
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("Workspace numbers must be finite")
        elif isinstance(value, (list, tuple)):
            pending.extend(value)
        elif isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, BaseModel):
            pending.extend(vars(value).values())
    return record


def parse_workspace_integer_text(value: str) -> int | None:
    # Strip only a zero fractional part. Converting through float would round large versions.
    if match := re.fullmatch(r"([+-]?[0-9_]+)\.0+", value.strip()):
        value = match[1]
    try:
        return int(value)
    except ValueError:
        return None


def _check_integer_input(value: object) -> object:
    # Pydantic can strip leading zeros before checking a sign or separator ("0-1" becomes -1).
    if isinstance(value, bool) or (isinstance(value, str) and parse_workspace_integer_text(value) is None):
        raise ValueError("Workspace versions and counts must be integers")
    return value


_WorkspaceInteger = Annotated[int, BeforeValidator(_check_integer_input)]
_WorkspaceDesign = Annotated[ExperimentInput, AfterValidator(_require_finite_numbers)]


class WorkspaceProjectRecord(BaseModel):
    id: str
    project_name: str
    payload_schema_version: _WorkspaceInteger
    archived_at: str | None = None
    last_analysis_at: str | None = None
    last_analysis_run_id: str | None = None
    last_exported_at: str | None = None
    created_at: str
    updated_at: str
    payload: _WorkspaceDesign


class WorkspaceAnalysisRunRecord(BaseModel):
    id: str
    project_id: str
    created_at: str
    analysis: Annotated[AnalysisResponse, AfterValidator(_require_finite_numbers)]


class WorkspaceExportEventRecord(BaseModel):
    id: str
    project_id: str
    analysis_run_id: str | None = None
    format: Literal["markdown", "html", "pdf"]
    created_at: str


class WorkspaceProjectRevisionRecord(BaseModel):
    id: str
    project_id: str
    source: Literal["create", "update", "workspace_import"]
    created_at: str
    payload: _WorkspaceDesign


class WorkspaceIntegrityCounts(BaseModel):
    projects: _WorkspaceInteger
    analysis_runs: _WorkspaceInteger
    export_events: _WorkspaceInteger
    project_revisions: _WorkspaceInteger


class WorkspaceIntegrity(BaseModel):
    counts: WorkspaceIntegrityCounts
    checksum_sha256: str
    signature_hmac_sha256: str | None = None


class WorkspaceValidationResponse(BaseModel):
    status: Literal["valid"]
    schema_version: int
    counts: WorkspaceIntegrityCounts
    checksum_sha256: str
    signature_verified: bool = False


class WorkspaceBundle(BaseModel):
    schema_version: _WorkspaceInteger = 3
    generated_at: str
    projects: list[WorkspaceProjectRecord]
    analysis_runs: list[WorkspaceAnalysisRunRecord]
    export_events: list[WorkspaceExportEventRecord]
    project_revisions: list[WorkspaceProjectRevisionRecord] = Field(default_factory=list)
    integrity: WorkspaceIntegrity | None = None

    @field_validator("projects", "project_revisions", mode="before")
    @classmethod
    def migrate_legacy_designs(cls, records: Any, info: ValidationInfo) -> Any:
        if info.data.get("schema_version") not in (1, 2) or not isinstance(records, list):
            return records
        return [
            {**row, "payload": migrate_named_guardrails(row["payload"])}
            if isinstance(row, dict) and isinstance(row.get("payload"), dict) else row
            for row in records
        ]


class WorkspaceImportResponse(BaseModel):
    status: str
    imported_projects: int
    imported_analysis_runs: int
    imported_export_events: int
    imported_project_revisions: int = 0
