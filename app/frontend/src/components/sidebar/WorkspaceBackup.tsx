import { useTranslation } from "react-i18next";

import { useProjectStore } from "../../stores/projectStore";
import styles from "../SidebarPanel.module.css";

type WorkspaceBackupProps = {
  description: string;
  onImport: () => void;
  onExport: () => void;
};

export default function WorkspaceBackup({ description, onImport, onExport }: WorkspaceBackupProps) {
  const { t } = useTranslation();
  const exporting = useProjectStore(state => state.exportingWorkspace);
  const importing = useProjectStore(state => state.importingWorkspace);
  const canImport = useProjectStore(state => state.canMutateBackend && !state.workspaceRetry);

  return (
    <div className="card">
      <div className="section-heading">
        <div>
          <h3>{t("sidebarPanel.workspaceBackup.title")}</h3>
          <p className={`muted ${styles["compact-text"]}`}>{description}</p>
        </div>
      </div>
      <div className="actions">
        <button className="btn ghost" disabled={exporting} onClick={onExport}>
          {exporting ? t("sidebarPanel.workspaceBackup.exporting") : t("sidebarPanel.workspaceBackup.export")}
        </button>
        <button className="btn secondary" disabled={!canImport || importing} onClick={onImport}>
          {importing ? t("sidebarPanel.workspaceBackup.importing") : t("sidebarPanel.workspaceBackup.import")}
        </button>
      </div>
    </div>
  );
}
