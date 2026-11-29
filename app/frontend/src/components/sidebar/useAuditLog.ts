import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { exportAuditLogRequest, listAuditLogRequest } from "../../lib/api";
import type { AuditLogResponse } from "../../lib/experiment";
import { useAnalysisStore } from "../../stores/analysisStore";
import { downloadBlob } from "./formatters";
import type { SidebarTab } from "./types";

type AuditPage = AuditLogResponse & { projectId: string; error: string | null };

/**
 * Audit-log window for the System tab. Kept in the shell so the chosen project filter and
 * the already-fetched page survive a trip to another tab, exactly as before the split.
 */
export function useAuditLog(activeTab: SidebarTab) {
  const { t } = useTranslation();
  const showStatus = useAnalysisStore((state) => state.showStatus);
  const showError = useAnalysisStore((state) => state.showError);

  const [page, setPage] = useState<AuditPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [projectId, setProjectId] = useState("");
  const [refreshCount, setRefreshCount] = useState(0);
  const currentPage = page?.projectId === projectId ? page : null;

  async function onExport() {
    try {
      const { blob, filename } = await exportAuditLogRequest(projectId ? { projectId } : {});
      downloadBlob(blob, filename);
      showStatus(t("sidebarPanel.status.auditExported"), "success");
    } catch (caught) {
      showError(caught instanceof Error ? caught.message : t("sidebarPanel.status.auditExportFailed"), "error");
    }
  }

  useEffect(() => {
    if (activeTab !== "system") {
      return;
    }
    let active = true;
    async function load() {
      setLoading(true);
      let result: AuditPage;
      try {
        const response = await listAuditLogRequest(projectId ? { projectId } : {});
        result = { ...response, projectId, error: null };
      } catch (caught) {
        result = { entries: [], total: 0, projectId, error: caught instanceof Error ? caught.message : "" };
      }
      if (active) {
        setPage(result);
        setLoading(false);
      }
    }
    void load();
    return () => { active = false; };
  }, [activeTab, projectId, refreshCount]);

  return {
    entries: currentPage?.entries ?? [],
    total: currentPage?.total ?? 0,
    loading: loading || currentPage === null,
    error: loading ? null : currentPage?.error ?? null,
    projectId,
    setProjectId,
    reload: () => setRefreshCount(count => count + 1),
    onExport
  };
}

export type AuditLog = ReturnType<typeof useAuditLog>;
