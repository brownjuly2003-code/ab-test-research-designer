import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.backend.app.errors import ApiError
from app.backend.app.http_runtime import build_runtime_summary, require_admin_token
from app.backend.app.http_utils import (
    AUTH_READ_ONLY_METHODS,
    get_auth_mode,
    get_effective_auth_mode,
    resolve_client_identity,
)
from app.backend.app.redaction import mask_storage_error
from app.backend.app.schemas.api import (
    DiagnosticsAuthSummary,
    DiagnosticsFrontendSummary,
    DiagnosticsGuardsSummary,
    DiagnosticsLlmSummary,
    DiagnosticsLoggingSummary,
    DiagnosticsNetworkSummary,
    DiagnosticsResponse,
    DiagnosticsRetentionSummary,
    DiagnosticsRuntimeSummary,
    DiagnosticsStorageSummary,
    DiagnosticsTopologySummary,
    DiagnosticsWebhooksSummary,
    ReadinessCheck,
    ReadinessResponse,
)

if TYPE_CHECKING:
    from app.backend.app.config import Settings
    from app.backend.app.repository import ProjectRepository


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    git_sha: str
    environment: str


class RetentionPurgeRequest(BaseModel):
    """Optional per-call retention overrides (days). ``None`` uses Settings."""

    # A typo must never fall back to a configured deletion window.
    model_config = ConfigDict(extra="forbid", strict=True)

    exposures_days: int | None = Field(default=None, ge=0)
    conversions_days: int | None = Field(default=None, ge=0)
    audit_days: int | None = Field(default=None, ge=0)
    webhook_deliveries_days: int | None = Field(default=None, ge=0)
    dry_run: bool = True


def create_system_router(
    settings: "Settings",
    repository: "ProjectRepository",
    runtime_counters: dict[str, Any],
    start_time: datetime,
) -> APIRouter:
    router = APIRouter(tags=["system"])
    frontend_dist_path = Path(settings.frontend_dist_path)
    frontend_index_path = frontend_dist_path / "index.html"

    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=settings.app_name,
            version=settings.app_version,
            git_sha=settings.build_sha,
            environment=settings.environment,
        )

    def _artifact_root_state() -> tuple[bool, str]:
        """Whether persisted evidence runs have somewhere to land, and where.

        The tree is created on first write, so the probe walks up to the nearest
        path that exists and asks whether that is a writable directory: a root
        that does not exist yet is fine, a root whose parent is read-only is not.
        In the container the writable place is the data volume, which is why
        `docker-compose.yml` sets `AB_ARTIFACT_ROOT` under `/app/data` -- `/app`
        itself belongs to root and the process runs as uid 1000.
        """
        root = settings.artifact_root
        existing = root
        while not existing.exists() and existing != existing.parent:
            existing = existing.parent
        if not existing.is_dir():
            return False, f"{root} — nearest existing path {existing} is not a directory"
        if not os.access(existing, os.W_OK):
            return False, f"{root} — {existing} is not writable"
        if root == existing:
            return True, f"{root} (writable)"
        return True, f"{root} (writable; created on first run)"

    def _readiness_auth_mode() -> str:
        # Storage failures already appear in the readiness checks. Keep returning
        # them even if the API-key lookup also fails.
        try:
            api_keys_enabled = repository.has_api_keys()
        except Exception:  # pragma: no cover - storage failure already reported above
            api_keys_enabled = False
        return get_effective_auth_mode(settings, api_keys_enabled)

    @router.get("/readyz", response_model=ReadinessResponse)
    def readyz(response: Response) -> ReadinessResponse:
        checks: list[ReadinessCheck] = []
        backend_name = getattr(repository, "backend_name", "sqlite")
        try:
            storage_summary = repository.get_diagnostics_summary()
            if backend_name == "postgres":
                checks.append(
                    ReadinessCheck(
                        name="postgres_storage",
                        ok=True,
                        detail="PostgreSQL reachable",
                    )
                )
                # storage_summary["schema_version"] is now READ from schema_migrations, so this
                # compares the database's actual version against the one this build requires.
                # It used to compare the code's constant with itself and could never fail.
                applied_schema_version = storage_summary["schema_version"]
                schema_current = applied_schema_version == repository.schema_version
                checks.append(
                    ReadinessCheck(
                        name="postgres_schema_version",
                        ok=schema_current,
                        detail=(
                            f"schema_version={applied_schema_version} expected={repository.schema_version}"
                            if schema_current
                            else (
                                f"schema_version={applied_schema_version} expected={repository.schema_version} — "
                                "pending migration: the database is not at the schema this build requires"
                            )
                        ),
                    )
                )
                checks.append(
                    ReadinessCheck(
                        name="postgres_write_probe",
                        ok=storage_summary["write_probe_ok"],
                        detail=storage_summary["write_probe_detail"],
                    )
                )
            else:
                checks.append(
                    ReadinessCheck(
                        name="sqlite_storage",
                        ok=True,
                        detail="SQLite reachable",
                    )
                )
                checks.append(
                    ReadinessCheck(
                        name="sqlite_schema_version",
                        ok=storage_summary["sqlite_user_version"] == repository.schema_version,
                        detail=(
                            f"user_version={storage_summary['sqlite_user_version']} expected={repository.schema_version}"
                        ),
                    )
                )
                checks.append(
                    ReadinessCheck(
                        name="sqlite_journal_mode",
                        ok=storage_summary["journal_mode"] == settings.sqlite_journal_mode,
                        detail=f"journal_mode={storage_summary['journal_mode']} expected={settings.sqlite_journal_mode}",
                    )
                )
                checks.append(
                    ReadinessCheck(
                        name="sqlite_write_probe",
                        ok=storage_summary["write_probe_ok"],
                        detail=storage_summary["write_probe_detail"],
                    )
                )
        except Exception as exc:  # pragma: no cover - exercised via endpoint tests
            checks.append(
                ReadinessCheck(
                    name=f"{backend_name}_storage",
                    ok=False,
                    # A driver error can quote the connection string it failed on.
                    detail=mask_storage_error(f"Storage diagnostics failed: {exc}"),
                )
            )
        frontend_ready = (not settings.serve_frontend_dist) or frontend_index_path.exists()
        checks.append(
            ReadinessCheck(
                name="frontend_dist",
                ok=frontend_ready,
                detail=(
                    "Frontend dist serving disabled"
                    if not settings.serve_frontend_dist
                    else ("Frontend dist present" if frontend_ready else "Frontend dist missing")
                ),
            )
        )
        artifact_root_ok, artifact_root_detail = _artifact_root_state()
        checks.append(
            ReadinessCheck(
                name="artifact_root",
                ok=artifact_root_ok,
                detail=artifact_root_detail,
            )
        )
        checks.append(
            ReadinessCheck(
                name="llm_config",
                ok=True,
                detail=f"{settings.llm_max_attempts} attempt(s), timeout {settings.llm_timeout_seconds}s",
            )
        )
        checks.append(
            ReadinessCheck(
                name="logging_config",
                ok=True,
                detail=f"{settings.log_level} / {settings.log_format}",
            )
        )
        ready = all(check.ok for check in checks)
        response.status_code = status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="ready" if ready else "degraded",
            generated_at=datetime.now(UTC).isoformat(),
            checks=checks,
            auth_mode=_readiness_auth_mode(),
        )

    @router.get("/api/v1/diagnostics", response_model=DiagnosticsResponse)
    def diagnostics(request: Request) -> DiagnosticsResponse:
        diagnostics_generated_at = datetime.now(UTC)
        with repository.diagnostics_snapshot() as storage_summary:
            api_keys_enabled = repository.has_api_keys()
            write_api_keys_enabled = repository.has_active_api_keys(scope="write")
            read_api_keys_enabled = repository.has_active_api_keys(scope="read")
            webhook_stats = repository.get_webhook_queue_stats()
        session_scope = getattr(request.state, "auth_scope", None)
        client_identity = resolve_client_identity(request, settings)

        auth_configured = (
            settings.api_token is not None
            or settings.readonly_api_token is not None
            or settings.admin_token is not None
            or api_keys_enabled
            or settings.public_demo
        )
        # Where the app stores its data, where it lives on disk and which networks it
        # trusts are operator facts, not health facts. A read-scope session — which on
        # the public demo is every anonymous visitor — gets none of them.
        #
        # The gate is the scope, not `admin_authenticated`: the admin token is only
        # recognised on operator endpoints, so on this route it is never set.
        # Write scope can inspect these details, as can the owner of an open local install.
        operator_detail_visible = session_scope in {"write", "admin"} or not auth_configured
        if not operator_detail_visible:
            for operator_only_field in ("db_path", "db_parent_path", "disk_free_bytes"):
                storage_summary[operator_only_field] = None

        return DiagnosticsResponse(
            status="ok",
            generated_at=diagnostics_generated_at.isoformat(),
            started_at=start_time.isoformat(),
            uptime_seconds=round((diagnostics_generated_at - start_time).total_seconds(), 3),
            environment=settings.environment,
            app_version=settings.app_version,
            app_git_sha=settings.build_sha,
            request_timing_headers_enabled=True,
            storage=DiagnosticsStorageSummary.model_validate(storage_summary),
            frontend=DiagnosticsFrontendSummary(
                serve_frontend_dist=settings.serve_frontend_dist,
                dist_path=settings.frontend_dist_path if operator_detail_visible else None,
                dist_exists=frontend_dist_path.exists(),
            ),
            llm=DiagnosticsLlmSummary(
                provider="local_orchestrator",
                base_url=settings.llm_base_url if operator_detail_visible else None,
                timeout_seconds=settings.llm_timeout_seconds,
                max_attempts=settings.llm_max_attempts,
                initial_backoff_seconds=settings.llm_initial_backoff_seconds,
                backoff_multiplier=settings.llm_backoff_multiplier,
            ),
            logging=DiagnosticsLoggingSummary(
                level=settings.log_level,
                format=settings.log_format,
            ),
            auth=DiagnosticsAuthSummary(
                enabled=auth_configured,
                mode=get_auth_mode(settings.api_token, settings.readonly_api_token, api_keys_enabled),
                write_enabled=settings.api_token is not None or write_api_keys_enabled,
                readonly_enabled=settings.readonly_api_token is not None or read_api_keys_enabled,
                legacy_tokens_enabled=settings.api_token is not None or settings.readonly_api_token is not None,
                api_keys_enabled=api_keys_enabled,
                admin_token_enabled=settings.admin_token is not None,
                public_demo=settings.public_demo,
                session_scope=session_scope,
                session_source=getattr(request.state, "auth_source", None),
                session_can_write=session_scope in {"write", "admin"},
                session_admin_authenticated=bool(getattr(request.state, "admin_authenticated", False)),
                accepted_headers=["Authorization: Bearer", "X-API-Key"],
                read_only_methods=sorted(AUTH_READ_ONLY_METHODS),
            ),
            guards=DiagnosticsGuardsSummary(
                security_headers_enabled=True,
                rate_limit_enabled=settings.rate_limit_enabled,
                rate_limit_requests=settings.rate_limit_requests,
                rate_limit_window_seconds=settings.rate_limit_window_seconds,
                auth_failure_limit=settings.auth_failure_limit,
                auth_failure_window_seconds=settings.auth_failure_window_seconds,
                max_request_body_bytes=settings.max_request_body_bytes,
                max_workspace_body_bytes=settings.max_workspace_body_bytes,
                max_slack_body_bytes=settings.max_slack_body_bytes,
                slack_rate_limit_requests=settings.slack_rate_limit_requests,
                compute_admission_enabled=settings.compute_admission_enabled,
                compute_max_heavy_concurrent=settings.compute_max_heavy_concurrent,
            ),
            network=DiagnosticsNetworkSummary(
                direct_peer=client_identity.direct_peer,
                forwarded_for_chain=list(client_identity.forwarded_chain),
                trusted_proxy_hops=settings.trusted_proxy_hops,
                trusted_proxies=list(settings.trusted_proxies) if operator_detail_visible else None,
                resolved_client=client_identity.identifier,
                resolved_from=client_identity.source,
            ),
            runtime=DiagnosticsRuntimeSummary(**build_runtime_summary(runtime_counters)),
            webhooks=DiagnosticsWebhooksSummary(**webhook_stats),
            topology=DiagnosticsTopologySummary(),
            retention=DiagnosticsRetentionSummary(
                exposures_days=settings.retention_exposures_days,
                conversions_days=settings.retention_conversions_days,
                audit_days=settings.retention_audit_days,
                webhook_deliveries_days=settings.retention_webhook_deliveries_days,
                auto_purge_enabled=any(
                    (
                        settings.retention_exposures_days,
                        settings.retention_conversions_days,
                        settings.retention_audit_days,
                        settings.retention_webhook_deliveries_days,
                    )
                ),
            ),
        )

    @router.post("/api/v1/admin/retention/purge")
    def purge_retention(request: Request, body: RetentionPurgeRequest | None = None) -> dict[str, Any]:
        """Preview or apply retention windows.

        Requires `AB_ADMIN_TOKEN` except on an open local installation. An omitted
        body previews the configured windows. Only the JSON boolean `"dry_run": false`
        deletes rows. The `purged` object gives counts per table in both modes.

        Set `exposures_days`, `conversions_days`, `audit_days` and
        `webhook_deliveries_days` to nonnegative integers. Omitted or null fields
        use their `AB_RETENTION_*_DAYS` defaults. Set a field to `0` to skip that
        table. Unknown fields and invalid windows return `422`.

        Only completed deliveries older than the cutoff qualify. An audit event
        stays until all its deliveries have been removed.
        """
        open_local = (
            settings.environment == "local"
            and getattr(request.state, "auth_scope", None) is None
            and get_effective_auth_mode(settings, repository.has_api_keys()) == "open"
        )
        if not open_local:
            require_admin_token(request, settings)

        payload = body or RetentionPurgeRequest()
        now = datetime.now(UTC)

        def cutoff_for(days: int | None, configured: int) -> str | None:
            window = configured if days is None else days
            if window == 0:
                return None
            if window >= now.toordinal():
                raise ApiError(
                    "Retention window exceeds the supported date range",
                    error_code="invalid_retention_window",
                    status_code=422,
                )
            return (now - timedelta(days=window)).isoformat()

        counts = repository.purge_retention_data(
            exposures_before=cutoff_for(payload.exposures_days, settings.retention_exposures_days),
            conversions_before=cutoff_for(payload.conversions_days, settings.retention_conversions_days),
            audit_before=cutoff_for(payload.audit_days, settings.retention_audit_days),
            webhook_deliveries_before=cutoff_for(
                payload.webhook_deliveries_days, settings.retention_webhook_deliveries_days
            ),
            dry_run=payload.dry_run,
        )
        return {
            "dry_run": payload.dry_run,
            "purged": counts,
            "generated_at": now.isoformat(),
        }

    return router

