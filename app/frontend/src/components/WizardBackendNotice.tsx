import { useTranslation } from "react-i18next";

import { useRetryMessage } from "../hooks/useRetryMessage";
import { useProjectStore } from "../stores/projectStore";

export default function WizardBackendNotice({ message }: { message?: string }) {
  const { t } = useTranslation();
  const {
    healthError, diagnosticsError, healthRetry, diagnosticsRetry, loadingHealth, loadingDiagnostics,
    loadBackendHealth, loadBackendDiagnostics
  } = useProjectStore();
  // The shared button refreshes every failed check, so wait for both deadlines.
  const retryMessage = useRetryMessage(
    (healthRetry?.at ?? 0) > (diagnosticsRetry?.at ?? 0) ? healthRetry : diagnosticsRetry
  );
  const busy = loadingHealth || loadingDiagnostics;

  function retry() {
    if (healthError) void loadBackendHealth();
    if (diagnosticsError) void loadBackendDiagnostics();
  }

  if (!healthError && !diagnosticsError) {
    if (message === undefined) return null;
    return <div className="callout"><span>{busy ? t("sidebarPanel.backendStatus.checking") : message}</span></div>;
  }

  return (
    <div className="callout actions">
      <div role="status">
        {busy ? t("sidebarPanel.backendStatus.checking")
          : retryMessage || (healthError ? t("sidebarPanel.backendStatus.unavailable") : t("sidebarPanel.diagnostics.unavailable"))}
      </div>
      <button className="btn secondary" type="button" disabled={busy || !!retryMessage} onClick={retry}>
        {healthError ? t("sidebarPanel.backendStatus.refresh") : t("sidebarPanel.diagnostics.refresh")}
      </button>
    </div>
  );
}
