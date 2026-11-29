from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.backend.app.evidence._common import canonical_json_bytes, sha256_hex
from app.backend.app.evidence.data_sources import (
    AggregateQuery,
    DataSourceError,
    DuckDbFileAdapter,
    QueryBudget,
    QueryProvenance,
    QueryValue,
    SourceInspection,
)

_RELATION: Final = "aggregate_binary"
EXPECTED_SOURCE_SCHEMA: Final = (
    ("control_users", "BIGINT"),
    ("control_conversions", "BIGINT"),
    ("treatment_users", "BIGINT"),
    ("treatment_conversions", "BIGINT"),
)
_BASE_COLUMN_NAMES: Final = frozenset(
    name for name, _data_type in EXPECTED_SOURCE_SCHEMA
)
_QUERY: Final = f"""
    SELECT
        control_users,
        control_conversions,
        treatment_users,
        treatment_conversions
    FROM {_RELATION}
""".strip()


class BinaryAggregateValidationError(ValueError):
    """Raised when an external aggregate source violates the pilot contract."""


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BinaryAggregateMetricDefinition(_FrozenModel):
    aggregation: Literal["binary_rate"]
    numerator: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    denominator: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class BinaryAggregateMetric(_FrozenModel):
    name: str = Field(min_length=1, max_length=256)
    direction: Literal["increase", "decrease", "neutral"]
    unit: str = Field(min_length=1, max_length=64)
    owner_ref: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
    definition: BinaryAggregateMetricDefinition


class BinaryAggregateGuardrailColumns(_FrozenModel):
    control_conversions: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    treatment_conversions: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class BinaryAggregateGuardrail(_FrozenModel):
    metric_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
    name: str = Field(min_length=1, max_length=256)
    direction: Literal["increase", "decrease", "neutral"]
    unit: str = Field(min_length=1, max_length=64)
    owner_ref: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
    definition: BinaryAggregateMetricDefinition
    columns: BinaryAggregateGuardrailColumns


class BinaryAggregateTelemetrySchemaVersion(_FrozenModel):
    event_type: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
    version: str = Field(min_length=1, max_length=64)
    schema_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class BinaryAggregateTelemetry(_FrozenModel):
    outcome_before_exposure_count: int = Field(ge=0)
    duplicate_event_count: int = Field(ge=0)
    unlinked_subject_count: int = Field(ge=0)
    events_beyond_max_lateness_count: int = Field(ge=0)
    schema_versions: tuple[BinaryAggregateTelemetrySchemaVersion, ...] = Field(
        min_length=1
    )


class BinaryAggregateConfig(_FrozenModel):
    schema_version: Literal["1"]
    source_ref: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
    evidence_type: Literal["external_pilot", "synthetic"]
    partner_approved: bool = Field(strict=True)
    metric: BinaryAggregateMetric
    observed_telemetry: BinaryAggregateTelemetry
    guardrails: tuple[BinaryAggregateGuardrail, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def validate_evidence_approval(self) -> BinaryAggregateConfig:
        if self.partner_approved != (self.evidence_type == "external_pilot"):
            raise ValueError("Only external pilot evidence requires partner approval")
        return self

    @model_validator(mode="after")
    def validate_guardrail_consistency(self) -> BinaryAggregateConfig:
        seen_ids: set[str] = set()
        seen_columns: set[str] = set(_BASE_COLUMN_NAMES)
        primary_denominator = self.metric.definition.denominator
        for guardrail in self.guardrails:
            if guardrail.metric_id in seen_ids:
                raise ValueError(
                    f"guardrail {guardrail.metric_id} metric_id is not unique"
                )
            seen_ids.add(guardrail.metric_id)
            for column in (
                guardrail.columns.control_conversions,
                guardrail.columns.treatment_conversions,
            ):
                if column in seen_columns:
                    raise ValueError(
                        f"guardrail {guardrail.metric_id} column {column} is not unique"
                    )
                seen_columns.add(column)
            if guardrail.definition.denominator != primary_denominator:
                raise ValueError(
                    f"guardrail {guardrail.metric_id} denominator must equal the "
                    "primary metric denominator"
                )
        return self


class BinaryAggregateSnapshot(_FrozenModel):
    control_users: int = Field(gt=0)
    control_conversions: int = Field(ge=0)
    treatment_users: int = Field(gt=0)
    treatment_conversions: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_conversions(self) -> BinaryAggregateSnapshot:
        if self.control_conversions > self.control_users:
            raise ValueError("control conversions cannot exceed users")
        if self.treatment_conversions > self.treatment_users:
            raise ValueError("treatment conversions cannot exceed users")
        return self


class BinaryAggregateGuardrailCounts(_FrozenModel):
    metric_id: str
    control_conversions: int = Field(ge=0)
    treatment_conversions: int = Field(ge=0)


class BinaryAggregateSource(_FrozenModel):
    config: BinaryAggregateConfig
    inspection: SourceInspection
    snapshot: BinaryAggregateSnapshot
    provenance: QueryProvenance
    guardrail_counts: tuple[BinaryAggregateGuardrailCounts, ...] = ()


def _raw_guardrail_entries(value: object) -> list[object]:
    if not isinstance(value, Mapping):
        return []
    raw = value.get("guardrails")
    if isinstance(raw, list):
        return raw
    return []


def _guardrail_config_error(value: object, error: ValidationError) -> str | None:
    raw_entries = _raw_guardrail_entries(value)
    for item in error.errors():
        loc = item.get("loc", ())
        message = str(item.get("msg", ""))
        detail = (
            message.removeprefix("Value error, ")
            if item.get("type") == "value_error"
            else None
        )
        if not loc:
            if detail is not None and detail.startswith("guardrail "):
                return detail
            continue
        if loc[0] != "guardrails":
            continue
        if detail is not None and "guardrail" in detail:
            return detail
        metric_id: str | None = None
        position: int | None = None
        if len(loc) >= 2 and isinstance(loc[1], int):
            position = loc[1]
            entry = raw_entries[position] if position < len(raw_entries) else None
            if isinstance(entry, Mapping):
                candidate = entry.get("metric_id")
                if isinstance(candidate, str) and candidate:
                    metric_id = candidate
        if metric_id is not None:
            return f"guardrail {metric_id} is invalid"
        if position is not None:
            return f"guardrail at position {position} is invalid"
        return "protocol trialmark.aggregate-binary guardrails are invalid"
    return None


def _parse_config(value: object) -> BinaryAggregateConfig:
    try:
        return BinaryAggregateConfig.model_validate(value)
    except ValidationError as error:
        message = _guardrail_config_error(value, error)
        if message is not None:
            raise BinaryAggregateValidationError(message) from None
        raise BinaryAggregateValidationError(
            "protocol trialmark.aggregate-binary extension is invalid"
        ) from None


def _describe(columns: Sequence[tuple[str, str]]) -> str:
    return ", ".join(f"{name} {data_type}" for name, data_type in columns) or "nothing"


def _expected_source_schema(
    config: BinaryAggregateConfig,
) -> tuple[tuple[str, str], ...]:
    columns = list(EXPECTED_SOURCE_SCHEMA)
    for guardrail in config.guardrails:
        columns.append((guardrail.columns.control_conversions, "BIGINT"))
        columns.append((guardrail.columns.treatment_conversions, "BIGINT"))
    return tuple(columns)


def _query_statement(config: BinaryAggregateConfig) -> str:
    if not config.guardrails:
        return _QUERY
    extra = []
    for guardrail in config.guardrails:
        extra.append(guardrail.columns.control_conversions)
        extra.append(guardrail.columns.treatment_conversions)
    inserted = "".join(f",\n        {name}" for name in extra)
    head, from_clause = _QUERY.rsplit("\n", 1)
    return f"{head}{inserted}\n{from_clause}"


def _validate_schema(
    inspection: SourceInspection,
    expected: Sequence[tuple[str, str]],
) -> None:
    actual = tuple(
        (column.name, column.data_type.upper()) for column in inspection.columns
    )
    if actual != tuple(expected):
        # Whoever reads this has their own CSV open in another window, so name
        # both sides. "Schema mismatch" alone sends them back to the docs.
        raise BinaryAggregateValidationError(
            "aggregate-binary source schema mismatch: expected "
            f"{_describe(expected)}; found {_describe(actual)}"
        )
    if inspection.estimated_rows != 1:
        hint = (
            " -- this looks like a row-level export; aggregate it to one row first"
            if inspection.estimated_rows > 1
            else ""
        )
        raise BinaryAggregateValidationError(
            "aggregate-binary source must contain exactly one aggregate row, found "
            f"{inspection.estimated_rows}{hint}"
        )


def _as_nonnegative_int(value: QueryValue, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BinaryAggregateValidationError(f"{field} must be an integer")
    parsed = float(value)
    if not parsed.is_integer() or parsed < 0:
        raise BinaryAggregateValidationError(f"{field} must be a non-negative integer")
    return int(parsed)


def _guardrail_counts(
    row: Sequence[QueryValue],
    config: BinaryAggregateConfig,
    snapshot: BinaryAggregateSnapshot,
) -> tuple[BinaryAggregateGuardrailCounts, ...]:
    observations: list[BinaryAggregateGuardrailCounts] = []
    offset = 4
    for guardrail in config.guardrails:
        control_conversions = _as_nonnegative_int(
            row[offset],
            field=f"guardrail {guardrail.metric_id} control conversions",
        )
        treatment_conversions = _as_nonnegative_int(
            row[offset + 1],
            field=f"guardrail {guardrail.metric_id} treatment conversions",
        )
        if control_conversions > snapshot.control_users:
            raise BinaryAggregateValidationError(
                f"guardrail {guardrail.metric_id} control conversions cannot exceed users"
            )
        if treatment_conversions > snapshot.treatment_users:
            raise BinaryAggregateValidationError(
                f"guardrail {guardrail.metric_id} treatment conversions cannot exceed users"
            )
        observations.append(
            BinaryAggregateGuardrailCounts(
                metric_id=guardrail.metric_id,
                control_conversions=control_conversions,
                treatment_conversions=treatment_conversions,
            )
        )
        offset += 2
    return tuple(observations)


def load_binary_aggregate(
    path: Path | str,
    config_value: object,
    *,
    max_scan_rows: int | None = None,
    timeout_ms: int | None = None,
    memory_limit_bytes: int | None = None,
) -> BinaryAggregateSource:
    """Load one partner-approved binary aggregate row through bounded DuckDB."""

    source_path = Path(path)
    if source_path.suffix.lower() != ".csv":
        raise BinaryAggregateValidationError(
            "aggregate-binary source must be a CSV file"
        )
    config = _parse_config(config_value)
    query_timeout_ms = 5_000 if timeout_ms is None else timeout_ms
    try:
        adapter = DuckDbFileAdapter(
            path=source_path,
            relation=_RELATION,
            source_ref=config.source_ref,
            metadata_timeout_ms=(30_000 if timeout_ms is None else query_timeout_ms),
            memory_limit_bytes=memory_limit_bytes,
        )
        inspection = adapter.introspect()
    except (DataSourceError, ValueError) as error:
        raise BinaryAggregateValidationError(str(error)) from None
    _validate_schema(inspection, _expected_source_schema(config))

    query = AggregateQuery(
        statement=_query_statement(config),
        budget=QueryBudget(
            max_scan_rows=1 if max_scan_rows is None else max_scan_rows,
            timeout_ms=query_timeout_ms,
            max_result_rows=1,
        ),
    )
    try:
        result = adapter.execute(query)
    except DataSourceError as error:
        raise BinaryAggregateValidationError(str(error)) from None
    if result.provenance.source_fingerprint != inspection.fingerprint:
        raise BinaryAggregateValidationError(
            "aggregate-binary source fingerprint changed after inspection"
        )
    if len(result.rows) != 1:
        raise BinaryAggregateValidationError(
            "aggregate-binary source changed after inspection"
        )
    row = result.rows[0]
    try:
        snapshot = BinaryAggregateSnapshot(
            control_users=_as_nonnegative_int(row[0], field="control_users"),
            control_conversions=_as_nonnegative_int(
                row[1], field="control_conversions"
            ),
            treatment_users=_as_nonnegative_int(row[2], field="treatment_users"),
            treatment_conversions=_as_nonnegative_int(
                row[3], field="treatment_conversions"
            ),
        )
    except ValidationError as error:
        raise BinaryAggregateValidationError(str(error)) from None
    return BinaryAggregateSource(
        config=config,
        inspection=inspection,
        snapshot=snapshot,
        provenance=result.provenance,
        guardrail_counts=_guardrail_counts(row, config, snapshot),
    )


def definition_digest(definition: BinaryAggregateMetricDefinition) -> str:
    """SHA-256 of the RFC 8785 canonical JSON of one binary-rate definition."""

    return sha256_hex(canonical_json_bytes(definition.model_dump(mode="json")))


def metric_definition_digest(config: BinaryAggregateConfig) -> str:
    """The digest a protocol's metric reference has to carry for this source.

    One implementation, so the pre-flight check and the pipeline cannot drift
    into disagreeing about whether a source matches its protocol.
    """

    return definition_digest(config.metric.definition)


__all__ = [
    "EXPECTED_SOURCE_SCHEMA",
    "BinaryAggregateConfig",
    "BinaryAggregateGuardrail",
    "BinaryAggregateGuardrailCounts",
    "BinaryAggregateSource",
    "BinaryAggregateValidationError",
    "definition_digest",
    "load_binary_aggregate",
    "metric_definition_digest",
]
