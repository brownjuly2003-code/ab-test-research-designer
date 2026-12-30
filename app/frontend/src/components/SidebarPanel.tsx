import { memo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { isAdminMode } from "../lib/adminMode";
import ApiKeysTab from "./sidebar/ApiKeysTab";
import ProjectsTab from "./sidebar/ProjectsTab";
import styles from "./SidebarPanel.module.css";
import SystemTab from "./sidebar/SystemTab";
import type { SidebarTab } from "./sidebar/types";
import { useAdminToken } from "./sidebar/useAdminToken";
import { useAuditLog } from "./sidebar/useAuditLog";
import { useProjectFilters } from "./sidebar/useProjectFilters";
import { useSidebarActions } from "./sidebar/useSidebarActions";

/**
 * Shell for the operator sidebar: owns the tab selection, the hidden workspace-import
 * file input, and the state that outlives a tab switch. Every tab pulls what it needs
 * from the stores itself, so nothing here is prop-drilled.
 */
const SidebarPanel = memo(function SidebarPanel() {
  const { t } = useTranslation();
  const workspaceImportRef = useRef<HTMLInputElement | null>(null);
  const [activeTab, setActiveTab] = useState<SidebarTab>("projects");
  const [isAdmin] = useState(isAdminMode);
  const { handleWorkspaceImport } = useSidebarActions();
  const adminToken = useAdminToken(activeTab, setActiveTab);
  const auditLog = useAuditLog(activeTab);
  const filters = useProjectFilters();

  // The file input lives here, so the click that opens it has to be triggered from here too:
  // a ref created inside a tab would point at a different (unmounted) input.
  function onImportWorkspace() {
    workspaceImportRef.current?.click();
  }

  function tabButton(tab: SidebarTab, label: string) {
    return (
      <button type="button" className="btn" aria-pressed={activeTab === tab} onClick={() => setActiveTab(tab)}>
        {label}
      </button>
    );
  }

  return (
    <aside className={`panel ${styles.sidebar}`}>
      <input
        ref={workspaceImportRef}
        type="file"
        accept="application/json,.json"
        style={{ display: "none" }}
        aria-label={t("wizardPanel.aria.importWorkspaceFile")}
        onChange={handleWorkspaceImport}
      />
      {isAdmin ? (
        <div className={styles.tabs}>
          {tabButton("projects", t("sidebarPanel.tabs.projects"))}
          {tabButton("system", t("sidebarPanel.tabs.system"))}
          {adminToken.configured ? tabButton("apiKeys", t("sidebarPanel.tabs.apiKeys")) : null}
        </div>
      ) : null}

      {activeTab === "apiKeys" ? (
        <ApiKeysTab adminSession={adminToken.sessionVersion} />
      ) : activeTab === "system" ? (
        <SystemTab auditLog={auditLog} adminToken={adminToken} onImportWorkspace={onImportWorkspace} />
      ) : (
        <ProjectsTab filters={filters} isAdmin={isAdmin} onImportWorkspace={onImportWorkspace} />
      )}
    </aside>
  );
});

export default SidebarPanel;
