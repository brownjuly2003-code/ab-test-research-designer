import { useTranslation } from "react-i18next";

import { useRetryMessage } from "../../hooks/useRetryMessage";
import { messageText } from "../../hooks/useToast";
import { formatCount } from "../../lib/formatNumber";
import { useProjectStore } from "../../stores/projectStore";
import Icon from "../Icon";
import InlineConfirmButton from "../InlineConfirmButton";
import LlmProviderSettings from "../Settings/llm-provider";
import styles from "../SidebarPanel.module.css";
import StatusDot from "../StatusDot";
import { formatBytes, formatProjectTimestamp, formatTimeUnit, formatUptime } from "./formatters";
import type { AdminToken } from "./useAdminToken";
import type { AuditLog } from "./useAuditLog";
import { useProjectStats } from "./useProjectStats";
import { useSidebarActions } from "./useSidebarActions";
import WorkspaceBackup from "./WorkspaceBackup";

type SystemTabProps = {
  auditLog: AuditLog;
  adminToken: AdminToken;
  onImportWorkspace: () => void;
};

export default function SystemTab({ auditLog, adminToken, onImportWorkspace }: SystemTabProps) {
  const { t, i18n } = useTranslation();
  const locale = i18n.resolvedLanguage;
  const {
    loadingHealth,
    loadingDiagnostics,
    backendHealth,
    backendDiagnostics,
    healthError,
    diagnosticsError,
    healthRetry,
    diagnosticsRetry,
    savedProjects: allSavedProjects,
    activeSavedProjects: savedProjects,
    activeProjectId,
    deletingProjectId,
    hasUnsavedChanges,
    canMutateBackend,
    isReadOnlySession,
    backendMutationMessage,
    apiTokenDraft,
    apiTokenConfigured,
    apiTokenStatus
  } = useProjectStore();
  const healthWait = useRetryMessage(healthRetry);
  const diagnosticsWait = useRetryMessage(diagnosticsRetry);
  const isPostgres = backendDiagnostics?.storage.journal_mode === "POSTGRES";
  const database = isPostgres ? "PostgreSQL" : "SQLite";
  const {
    onRefreshHealth,
    onRefreshDiagnostics,
    onApiTokenDraftChange,
    onSaveApiToken,
    onClearApiToken,
    onExportWorkspace,
    onDeleteProject
  } = useSidebarActions();
  const {
    savedProjectsTotal,
    archivedProjectsTotal,
    projectsWithSnapshots,
    projectsWithoutSnapshots,
    projectsWithExports,
    projectsWithMultipleRevisions,
    latestWorkspaceUpdate,
    formatOptionalProjectTimestamp
  } = useProjectStats();
  const auditColumns = {
    time: t("sidebarPanel.auditLog.columns.time"),
    action: t("sidebarPanel.auditLog.columns.action"),
    project: t("sidebarPanel.auditLog.columns.project"),
    actor: t("sidebarPanel.auditLog.columns.actor")
  };

  return (
    <>
      <div className="card">
        <div className="section-heading">
          <div className={styles["status-heading"]}>
            <StatusDot online={Boolean(backendHealth)} />
            <div>
              <h3>{t("sidebarPanel.backendStatus.title")}</h3>
              <p className={`muted ${styles["compact-text"]}`}>
                {t("sidebarPanel.backendStatus.description")}
              </p>
            </div>
          </div>
          <button className="btn ghost" disabled={loadingHealth || !!healthWait} onClick={onRefreshHealth}>
            {loadingHealth ? t("sidebarPanel.backendStatus.checking") : t("sidebarPanel.backendStatus.refresh")}
          </button>
        </div>
        {backendHealth ? (
          <>
            <span className="pill">{t("sidebarPanel.backendStatus.online")}</span>
            <ul className="list">
              <li>
                <strong>{t("sidebarPanel.backendStatus.labels.service")}:</strong> {backendHealth.service}
              </li>
              <li>
                <strong>{t("sidebarPanel.backendStatus.labels.version")}:</strong> {backendHealth.version}
              </li>
              <li>
                <strong>{t("sidebarPanel.backendStatus.labels.environment")}:</strong> {backendHealth.environment}
              </li>
            </ul>
          </>
        ) : healthError ? (
          <div className="status" role="status">{t("sidebarPanel.backendStatus.unavailable")} {healthWait || healthError}</div>
        ) : (
          <p className="muted">{t("sidebarPanel.backendStatus.notLoaded")}</p>
        )}
      </div>

      <div className="card">
        <div className="section-heading">
          <div>
            <h3>{t("sidebarPanel.apiSessionToken.title")}</h3>
            <p className={`muted ${styles["compact-text"]}`}>
              {t("sidebarPanel.apiSessionToken.description")}
            </p>
          </div>
        </div>
        <div className="field">
          <label htmlFor="api-session-token">{t("sidebarPanel.apiSessionToken.label")}</label>
          <input
            id="api-session-token"
            type="password"
            placeholder={apiTokenConfigured
              ? t("sidebarPanel.apiSessionToken.placeholderConfigured")
              : t("sidebarPanel.apiSessionToken.placeholderEmpty")}
            value={apiTokenDraft}
            onChange={(event) => onApiTokenDraftChange(event.target.value)}
          />
        </div>
        <div className="actions">
          <button className="btn secondary" disabled={apiTokenDraft.trim().length === 0} onClick={onSaveApiToken}>
            {t("sidebarPanel.apiSessionToken.save")}
          </button>
          <button className="btn ghost" disabled={!apiTokenConfigured && apiTokenDraft.trim().length === 0} onClick={onClearApiToken}>
            {t("sidebarPanel.apiSessionToken.clear")}
          </button>
        </div>
        <div className="actions">
          <span className="pill">
            {apiTokenConfigured
              ? t("sidebarPanel.apiSessionToken.configured")
              : t("sidebarPanel.apiSessionToken.notStored")}
          </span>
        </div>
        {apiTokenStatus ? <div className="status">{messageText(apiTokenStatus)}</div> : null}
      </div>

      <LlmProviderSettings />

      <div className="card">
        <div className="section-heading">
          <div>
            <h3>{t("sidebarPanel.adminToken.title")}</h3>
            <p className={`muted ${styles["compact-text"]}`}>
              {t("sidebarPanel.adminToken.description")}
            </p>
          </div>
        </div>
        <div className="field">
          <label htmlFor="api-admin-token">{t("sidebarPanel.adminToken.label")}</label>
          <input
            id="api-admin-token"
            type="password"
            placeholder={adminToken.configured
              ? t("sidebarPanel.adminToken.placeholderConfigured")
              : t("sidebarPanel.adminToken.placeholderEmpty")}
            value={adminToken.draft}
            onChange={(event) => adminToken.setDraft(event.target.value)}
          />
        </div>
        <div className="actions">
          <button className="btn secondary" disabled={!adminToken.canSave} onClick={adminToken.onSave}>
            {t("sidebarPanel.adminToken.save")}
          </button>
          <button
            className="btn ghost"
            disabled={!adminToken.configured && adminToken.draft.trim().length === 0}
            onClick={adminToken.onClear}
          >
            {t("sidebarPanel.adminToken.clear")}
          </button>
        </div>
        <div className="actions">
          <span className="pill">
            {adminToken.configured
              ? t("sidebarPanel.adminToken.configured")
              : t("sidebarPanel.adminToken.disabled")}
          </span>
        </div>
        {(adminToken.status || adminToken.wait) && (
          <div className="status" role="status">{adminToken.status} {adminToken.wait}</div>
        )}
      </div>

      <WorkspaceBackup
        description={t("sidebarPanel.workspaceBackup.systemDescription")}
        onImport={onImportWorkspace}
        onExport={onExportWorkspace}
      />

      {savedProjects.length > 0 ? (
        <div className="card">
          <h3>{t("sidebarPanel.quickArchive.title")}</h3>
          <div className="actions">
            {savedProjects.map((project) => (
              deletingProjectId === project.id ? (
                <button
                  key={project.id}
                  className="btn secondary"
                  disabled={true}
                  aria-label={t("sidebarPanel.quickArchive.archiveAriaLabel", { projectName: project.project_name })}
                >
                  {t("sidebarPanel.quickArchive.archiving")}
                </button>
              ) : (
                <InlineConfirmButton
                  key={project.id}
                  label={t("sidebarPanel.savedProjects.actions.archive")}
                  disabled={!canMutateBackend}
                  ariaLabel={t("sidebarPanel.quickArchive.archiveAriaLabel", { projectName: project.project_name })}
                  onConfirm={() => onDeleteProject(project.id, project.project_name)}
                />
              )
            ))}
          </div>
        </div>
      ) : null}

      <div className="card">
        <div className="section-heading">
          <div>
            <h3>{t("sidebarPanel.diagnostics.title")}</h3>
            <p className={`muted ${styles["compact-text"]}`}>
              {t("sidebarPanel.diagnostics.description")}
            </p>
          </div>
          <button className="btn ghost" disabled={loadingDiagnostics || !!diagnosticsWait} onClick={onRefreshDiagnostics}>
            {loadingDiagnostics ? t("sidebarPanel.diagnostics.refreshing") : t("sidebarPanel.diagnostics.refresh")}
          </button>
        </div>
        {backendDiagnostics ? (
          <>
            <span className="pill">{t("sidebarPanel.diagnostics.online")}</span>
            <ul className="list">
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.uptime")}:</strong>{" "}
                {formatUptime(backendDiagnostics.uptime_seconds, locale)}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.storage")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.storageSummary", {
                  projects: formatCount(backendDiagnostics.storage.projects_total),
                  analysisRuns: formatCount(backendDiagnostics.storage.analysis_runs_total),
                  exportEvents: formatCount(backendDiagnostics.storage.export_events_total),
                  revisions: formatCount(backendDiagnostics.storage.project_revisions_total)
                })}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.latestProjectUpdate")}:</strong>{" "}
                {formatOptionalProjectTimestamp(backendDiagnostics.storage.latest_project_updated_at)}
              </li>
              {/* The server withholds storage locations and free space from read-only sessions. */}
              {backendDiagnostics.storage.db_path !== null && backendDiagnostics.storage.db_path !== undefined && (
                <li>
                  <strong>
                    {isPostgres ? t("sidebarPanel.diagnostics.labels.postgresUrl") : t("sidebarPanel.diagnostics.labels.sqlitePath")}:
                  </strong>{" "}
                  <code className={styles["storage-location"]} dir="ltr">{backendDiagnostics.storage.db_path}</code>
                </li>
              )}
              {backendDiagnostics.storage.db_parent_path !== null && backendDiagnostics.storage.db_parent_path !== undefined && (
                <li>
                  <strong>
                    {isPostgres ? t("sidebarPanel.diagnostics.labels.postgresHost") : t("sidebarPanel.diagnostics.labels.sqliteParent")}:
                  </strong>{" "}
                  <code className={styles["storage-location"]} dir="ltr">{backendDiagnostics.storage.db_parent_path}</code>
                </li>
              )}
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.storageFootprint")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.values.db")} {formatBytes(backendDiagnostics.storage.db_size_bytes, locale)}
                {!isPostgres && backendDiagnostics.storage.disk_free_bytes !== null && backendDiagnostics.storage.disk_free_bytes !== undefined && (
                  <>
                    {" | "}
                    {t("sidebarPanel.diagnostics.values.freeDisk")}{" "}
                    {formatBytes(backendDiagnostics.storage.disk_free_bytes, locale)}
                  </>
                )}
              </li>
              <li>
                <strong>{isPostgres ? database : t("sidebarPanel.diagnostics.labels.sqliteMode")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.values.schemaVersion", { version: backendDiagnostics.storage.schema_version })}
                {" | "}
                {isPostgres ? (
                  <>
                    {t("sidebarPanel.diagnostics.values.isolationLevel")}{" "}
                    <bdi>{backendDiagnostics.storage.synchronous}</bdi>
                  </>
                ) : (
                  <>
                    {t("sidebarPanel.diagnostics.values.userVersion")}{" "}
                    {String(backendDiagnostics.storage.sqlite_user_version)}
                    {" | "}
                    {backendDiagnostics.storage.journal_mode}
                    {" | "}
                    {backendDiagnostics.storage.synchronous}
                    {" | "}
                    {t("sidebarPanel.diagnostics.values.busyTimeout")}{" "}
                    {formatTimeUnit(backendDiagnostics.storage.busy_timeout_ms, "millisecond", locale)}
                  </>
                )}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.writeProbe", { database })}:</strong>{" "}
                {backendDiagnostics.storage.write_probe_ok
                  ? t("sidebarPanel.diagnostics.values.pass")
                  : t("sidebarPanel.diagnostics.values.fail")}
                {" | "}
                <bdi>{backendDiagnostics.storage.write_probe_detail}</bdi>
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.workspaceBackups")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.values.schemaVersion", { version: backendDiagnostics.storage.workspace_bundle_schema_version })}
                {" | "}
                {backendDiagnostics.storage.workspace_signature_enabled
                  ? t("sidebarPanel.diagnostics.values.hmacSigned")
                  : t("sidebarPanel.diagnostics.values.checksumOnly")}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.frontendDist")}:</strong>{" "}
                {backendDiagnostics.frontend.serve_frontend_dist
                  ? t("sidebarPanel.diagnostics.values.enabled")
                  : t("sidebarPanel.diagnostics.values.disabled")}
                {" | "}
                {backendDiagnostics.frontend.dist_exists
                  ? t("sidebarPanel.diagnostics.values.present")
                  : t("sidebarPanel.diagnostics.values.missing")}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.timingHeaders")}:</strong>{" "}
                {backendDiagnostics.request_timing_headers_enabled
                  ? t("sidebarPanel.diagnostics.values.enabled")
                  : t("sidebarPanel.diagnostics.values.disabled")}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.llmAdapter")}:</strong> {backendDiagnostics.llm.provider}
                {" | "}
                {t("sidebarPanel.diagnostics.values.timeout")}{" "}
                {formatTimeUnit(backendDiagnostics.llm.timeout_seconds, "second", locale)}
                {" | "}
                {t("sidebarPanel.diagnostics.values.attempts")}{" "}
                {String(backendDiagnostics.llm.max_attempts)}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.logging")}:</strong> {backendDiagnostics.logging.level}
                {" | "}
                {backendDiagnostics.logging.format}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.runtimeCounters")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.values.requests", {
                  count: backendDiagnostics.runtime.total_requests,
                  total: formatCount(backendDiagnostics.runtime.total_requests)
                })}
                {" | "}
                {t("sidebarPanel.diagnostics.values.ok")}{" "}
                {formatCount(backendDiagnostics.runtime.success_responses)}
                {" | 4xx "}
                {formatCount(backendDiagnostics.runtime.client_error_responses)}
                {" | 5xx "}
                {formatCount(backendDiagnostics.runtime.server_error_responses)}
                {backendDiagnostics.runtime.rate_limited_responses !== undefined && (
                  <>{" | 429 "}{formatCount(backendDiagnostics.runtime.rate_limited_responses)}</>
                )}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.lastRuntimeError")}:</strong>{" "}
                {backendDiagnostics.runtime.last_error_code ?? t("sidebarPanel.diagnostics.values.none")}
                {" | "}
                {t("sidebarPanel.diagnostics.values.authRejects")}{" "}
                {formatCount(backendDiagnostics.runtime.auth_rejections)}
                {backendDiagnostics.runtime.request_body_rejections !== undefined && (
                  <>
                    {" | "}
                    {t("sidebarPanel.diagnostics.values.bodyRejects")}{" "}
                    {formatCount(backendDiagnostics.runtime.request_body_rejections)}
                  </>
                )}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.apiAuth")}:</strong>{" "}
                {backendDiagnostics.auth.enabled ? backendDiagnostics.auth.mode : t("sidebarPanel.diagnostics.values.disabled")}
                {" | "}
                {backendDiagnostics.auth.write_enabled
                  ? t("sidebarPanel.diagnostics.values.writeToken")
                  : t("sidebarPanel.diagnostics.values.noWriteToken")}
                {" | "}
                {backendDiagnostics.auth.readonly_enabled
                  ? t("sidebarPanel.diagnostics.values.readOnlyToken")
                  : t("sidebarPanel.diagnostics.values.noReadOnlyToken")}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.authHeaders")}:</strong> {backendDiagnostics.auth.accepted_headers.join(", ")}
                {" | "}
                {t("sidebarPanel.diagnostics.values.readMethods")}{" "}
                {backendDiagnostics.auth.read_only_methods.join(", ")}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.securityGuards")}:</strong>{" "}
                {backendDiagnostics.guards.security_headers_enabled
                  ? t("sidebarPanel.diagnostics.values.headersOn")
                  : t("sidebarPanel.diagnostics.values.headersOff")}
                {" | "}
                {t("sidebarPanel.diagnostics.values.rateLimit")}{" "}
                {backendDiagnostics.guards.rate_limit_enabled ? (
                  <>
                    {formatCount(backendDiagnostics.guards.rate_limit_requests)}/
                    {formatTimeUnit(backendDiagnostics.guards.rate_limit_window_seconds, "second", locale)}
                  </>
                ) : t("sidebarPanel.diagnostics.values.disabled")}
                {" | "}
                {t("sidebarPanel.diagnostics.values.authThrottle")}{" "}
                {formatCount(backendDiagnostics.guards.auth_failure_limit)}/
                {formatTimeUnit(backendDiagnostics.guards.auth_failure_window_seconds, "second", locale)}
              </li>
              <li>
                <strong>{t("sidebarPanel.diagnostics.labels.bodyLimits")}:</strong>{" "}
                {t("sidebarPanel.diagnostics.values.general")} {formatBytes(backendDiagnostics.guards.max_request_body_bytes, locale)}
                {" | "}
                {t("sidebarPanel.diagnostics.values.workspace")}{" "}
                {formatBytes(backendDiagnostics.guards.max_workspace_body_bytes, locale)}
              </li>
            </ul>
          </>
        ) : diagnosticsError ? (
          <div className="status" role="status">{t("sidebarPanel.diagnostics.unavailable")} {diagnosticsWait || diagnosticsError}</div>
        ) : (
          <p className="muted">{t("sidebarPanel.diagnostics.notLoaded")}</p>
        )}
      </div>

      <div className="card">
        <div className="section-heading">
          <div>
            <h3>{t("sidebarPanel.workspaceStatus.title")}</h3>
            <p className={`muted ${styles["compact-text"]}`}>
              {t("sidebarPanel.workspaceStatus.description")}
            </p>
          </div>
        </div>
        <div className="actions">
          <span className="pill">{t("sidebarPanel.workspaceStatus.savedCount", { count: savedProjectsTotal })}</span>
          <span className="pill">{t("sidebarPanel.workspaceStatus.withSnapshotsCount", { count: projectsWithSnapshots })}</span>
          {hasUnsavedChanges ? <span className="pill">{t("sidebarPanel.workspaceStatus.draftChanged")}</span> : null}
          {backendDiagnostics?.storage.write_probe_ok ? <span className="pill">{t("sidebarPanel.workspaceStatus.writable", { database })}</span> : null}
          {isReadOnlySession ? <span className="pill">{t("sidebarPanel.workspaceStatus.readOnlyApi")}</span> : null}
        </div>
        <ul className="list">
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.savedProjects")}:</strong> {String(savedProjectsTotal)}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.archivedProjects")}:</strong> {String(archivedProjectsTotal)}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.snapshotCoverage")}:</strong>{" "}
            {t("sidebarPanel.workspaceStatus.snapshotCoverage", {
              ready: String(projectsWithSnapshots),
              withoutSavedAnalysis: String(projectsWithoutSnapshots)
            })}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.exportCoverage")}:</strong>{" "}
            {t("sidebarPanel.workspaceStatus.exportCoverage", { count: projectsWithExports })}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.revisionDepth")}:</strong>{" "}
            {t("sidebarPanel.workspaceStatus.revisionDepth", { count: projectsWithMultipleRevisions })}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.currentDraft")}:</strong>{" "}
            {activeProjectId
              ? (hasUnsavedChanges
                ? t("sidebarPanel.workspaceStatus.currentDraft.loadedProjectWithUnsavedChanges")
                : t("sidebarPanel.workspaceStatus.currentDraft.loadedProjectInSync"))
              : t("sidebarPanel.workspaceStatus.currentDraft.newLocalDraft")}
          </li>
          <li>
            <strong>{t("sidebarPanel.workspaceStatus.labels.latestWorkspaceUpdate")}:</strong>{" "}
            {formatOptionalProjectTimestamp(latestWorkspaceUpdate)}
          </li>
        </ul>
        {!canMutateBackend ? (
          <div className="callout">
            <Icon name="info" className="icon icon-inline" />
            <span>{messageText(backendMutationMessage)}</span>
          </div>
        ) : null}
      </div>

      <div className={`card ${styles.audit}`}>
        <div className="section-heading">
          <div>
            <h3 id="audit-title">{t("sidebarPanel.auditLog.title")}</h3>
            <p className={`muted ${styles["compact-text"]}`}>
              {t("sidebarPanel.auditLog.description")}
            </p>
          </div>
          <div className="actions">
            <button className="btn ghost" disabled={auditLog.loading || !!auditLog.wait} onClick={auditLog.reload}>
              {auditLog.loading ? t("sidebarPanel.auditLog.refreshing") : t("sidebarPanel.auditLog.refresh")}
            </button>
            <button
              className="btn secondary"
              disabled={!canMutateBackend || auditLog.exporting || !!auditLog.exportWait}
              aria-busy={auditLog.exporting}
              onClick={() => void auditLog.onExport()}
            >
              {t("sidebarPanel.auditLog.export")}
            </button>
          </div>
        </div>
        {auditLog.exportWait && (
          <div className="status" role="status">{t("sidebarPanel.status.auditExportFailed")} {auditLog.exportWait}</div>
        )}
        <div className="field">
          <label htmlFor="audit-project-filter">{t("sidebarPanel.auditLog.projectFilter")}</label>
          <select
            id="audit-project-filter"
            disabled={!!auditLog.wait || auditLog.exporting}
            value={auditLog.projectId}
            onChange={(event) => auditLog.setProjectId(event.target.value)}
          >
            <option value="">{t("sidebarPanel.auditLog.allProjects")}</option>
            {auditLog.projectId && !allSavedProjects.some(project => project.id === auditLog.projectId) && (
              <option value={auditLog.projectId}>{auditLog.projectId}</option>
            )}
            {allSavedProjects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.project_name}
              </option>
            ))}
          </select>
        </div>
        {auditLog.error !== null ? (
          <div className="status" role="status">{t("sidebarPanel.auditLog.unavailable")} {auditLog.error} {auditLog.wait}</div>
        ) : auditLog.loading && auditLog.entries.length === 0 ? (
          <p className="muted">{t("sidebarPanel.auditLog.loading")}</p>
        ) : (
          <>
            <p className="muted">
              {t("sidebarPanel.auditLog.showingEntries", {
                count: auditLog.total,
                visible: formatCount(auditLog.entries.length),
                total: formatCount(auditLog.total)
              })}
            </p>
            <table aria-labelledby="audit-title">
              <thead>
                <tr>
                  {Object.entries(auditColumns).map(([column, label]) => (
                    <th key={column} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {auditLog.entries.length > 0 ? (
                  auditLog.entries.map((entry) => (
                    <tr key={entry.id}>
                      <td data-label={auditColumns.time}>{formatProjectTimestamp(entry.ts)}</td>
                      <td data-label={auditColumns.action}><bdi>{entry.action}</bdi></td>
                      <td data-label={auditColumns.project}>
                        <bdi>{entry.project_name ?? entry.project_id ?? t("sidebarPanel.auditLog.workspace")}</bdi>
                      </td>
                      <td data-label={auditColumns.actor}><bdi>{entry.actor ?? t("sidebarPanel.auditLog.unknownActor")}</bdi></td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4}>{t("sidebarPanel.auditLog.noEntries")}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </>
        )}
      </div>

      <div className="card">
        <h3>{t("sidebarPanel.backendEndpoints.title")}</h3>
        <ul className="list">
          <li><code>POST /api/v1/analyze</code></li>
          <li><code>GET /api/v1/diagnostics</code></li>
          <li><code>GET /readyz</code></li>
          <li><code>GET /api/v1/workspace/export</code></li>
          <li><code>POST /api/v1/workspace/validate</code></li>
          <li><code>POST /api/v1/workspace/import</code></li>
          <li><code>POST /api/v1/projects/{'{id}'}/analysis</code></li>
          <li><code>POST /api/v1/projects/{'{id}'}/archive</code></li>
          <li><code>POST /api/v1/projects/{'{id}'}/exports</code></li>
          <li><code>GET /api/v1/projects/compare</code></li>
          <li><code>GET /api/v1/projects/{'{id}'}/history</code></li>
          <li><code>GET /api/v1/projects/{'{id}'}/revisions</code></li>
          <li><code>GET/POST/PUT /api/v1/projects</code></li>
          <li><code>DELETE /api/v1/projects/{'{id}'}</code></li>
          <li><code>POST /api/v1/projects/{'{id}'}/restore</code></li>
        </ul>
      </div>
    </>
  );
}
