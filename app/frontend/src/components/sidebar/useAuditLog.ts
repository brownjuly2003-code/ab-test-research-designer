import { useEffect, useState } from "react";

import { useRetryMessage } from "../../hooks/useRetryMessage";
import { t } from "../../i18n";
import { exportAuditLogRequest, listAuditLogRequest } from "../../lib/api";
import { ApiFallbackError, ApiHttpError, retryAfterDeadline, type RetryDeadline } from "../../lib/api/client";
import type { AuditLogResponse } from "../../lib/experiment";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import { downloadBlob } from "./formatters";
import type { SidebarTab } from "./types";

type AuditFilter = { session: number; projectId: string };
type AuditPage = AuditLogResponse & AuditFilter & { error: string | null; retry?: RetryDeadline | null };

function errorDetail(error: unknown) {
  if (!(error instanceof ApiHttpError) || error instanceof ApiFallbackError) return "";
  if (error.status === 429 || error.status === 503) return "";
  return error.message;
}

/**
 * Audit-log window for the System tab. Kept in the shell so the chosen project filter and
 * the already-fetched page survive a trip to another tab, exactly as before the split.
 */
export function useAuditLog(activeTab: SidebarTab) {
  const showStatus = useAnalysisStore((state) => state.showStatus);
  const showError = useAnalysisStore((state) => state.showError);
  const session = useProjectStore(state => state.apiSession);

  const [page, setPage] = useState<AuditPage | null>(null);
  const [loadingSession, setLoadingSession] = useState<number | null>(null);
  const [filter, setFilter] = useState<AuditFilter>({ session, projectId: "" });
  const [refreshCount, setRefreshCount] = useState(0);
  const [csv, setCsv] = useState<{ session: number; pending: boolean; retry: RetryDeadline | null } | null>(null);
  const projectId = filter.session === session ? filter.projectId : "";
  const currentPage = page?.session === session && page.projectId === projectId ? page : null;
  const loading = loadingSession === session;
  // Keep an in-flight read across tab switches so its Retry-After cannot be lost.
  const readAudit = activeTab === "system" || loading;
  // Expiry enables the button. Only a manual refresh releases a throttled page.
  const retry = currentPage?.retry ?? null;
  const wait = useRetryMessage(retry);
  const exporting = csv?.session === session && csv.pending;
  const exportWait = useRetryMessage(csv?.session === session ? csv.retry : null);

  async function onExport() {
    if (exporting || exportWait) return;
    setCsv({ session, pending: true, retry: null });
    try {
      const { blob, filename } = await exportAuditLogRequest(projectId ? { projectId } : {});
      if (useProjectStore.getState().apiSession !== session) return;
      downloadBlob(blob, filename);
      setCsv(null);
      showStatus(() => t("sidebarPanel.status.auditExported"), "success");
    } catch (caught) {
      if (useProjectStore.getState().apiSession !== session) return;
      const retry = retryAfterDeadline(caught);
      setCsv(retry ? { session, pending: false, retry } : null);
      showError(errorDetail(caught) || (() => t("sidebarPanel.status.auditExportFailed")), "error");
    }
  }

  useEffect(() => {
    if (!readAudit || retry) {
      return;
    }
    let active = true;
    async function load() {
      setLoadingSession(session);
      let result: AuditPage;
      try {
        const response = await listAuditLogRequest(projectId ? { projectId } : {});
        result = { ...response, session, projectId, error: null };
      } catch (caught) {
        result = { entries: [], total: 0, session, projectId, error: errorDetail(caught), retry: retryAfterDeadline(caught) };
      }
      if (active) {
        setPage(result);
        setLoadingSession(null);
      }
    }
    void load();
    return () => { active = false; };
  }, [readAudit, session, projectId, refreshCount, retry]);

  return {
    entries: currentPage?.entries ?? [],
    total: currentPage?.total ?? 0,
    loading: loading || currentPage === null,
    error: loading ? null : currentPage?.error ?? null,
    wait,
    exporting,
    exportWait,
    projectId,
    setProjectId: (id: string) => setFilter({ session, projectId: id }),
    reload() {
      if (wait) return;
      if (retry) setPage(null);
      else setRefreshCount(count => count + 1);
    },
    onExport
  };
}

export type AuditLog = ReturnType<typeof useAuditLog>;
