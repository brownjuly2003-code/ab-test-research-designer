import { Suspense } from "react";
import { useTranslation } from "react-i18next";

import { slackInstallUrl } from "../../lib/api";
import { lazyPanel } from "../PanelRecovery";
import { useSlackStatus } from "./useSlackStatus";

const ApiKeyManager = lazyPanel(() => import("../ApiKeyManager"));
const WebhookManager = lazyPanel(() => import("../WebhookManager"));

export default function ApiKeysTab({ adminSession }: { adminSession?: number }) {
  const { t } = useTranslation();
  const { status: slackStatus, loading, sessionRequired, wait, retry } = useSlackStatus();

  return (
    <>
      <Suspense fallback={
        <div className="card">
          <h3>{t("sidebarPanel.apiKeysFallback.title")}</h3>
          <p className="muted" role="status">{t("sidebarPanel.apiKeysFallback.loading")}</p>
        </div>
      }>
        <ApiKeyManager key={adminSession} />
      </Suspense>
      <div className="card" data-testid="slack-app-tile">
        <div className="section-heading">
          <div>
            <h3>{t("sidebarPanel.slackApp.title")}</h3>
            <p className="muted">{t("sidebarPanel.slackApp.description")}</p>
          </div>
          {(loading || slackStatus) && (
            <span className="pill" role="status">
              {loading
                ? t("sidebarPanel.slackApp.checking")
                : slackStatus?.installed
                  ? t("sidebarPanel.slackApp.installed")
                  : t("sidebarPanel.slackApp.notInstalled")}
            </span>
          )}
        </div>
        {!loading && !slackStatus && (
          <>
            <div className="status" role="status">
              {t("sidebarPanel.slackApp.statusUnavailable")} {sessionRequired ? t("sidebarPanel.slackApp.sessionRequired") : wait}
            </div>
            {!sessionRequired && (
              <div className="actions">
                <button className="btn secondary" type="button" disabled={!!wait} onClick={retry}>
                  {t("errorBoundary.retry")}
                </button>
              </div>
            )}
          </>
        )}
        {slackStatus && (
          <>
            <p className="muted">
              {slackStatus.installed
                ? t("sidebarPanel.slackApp.installedWorkspace", {
                    workspace: slackStatus.team_name || slackStatus.team_id || t("sidebarPanel.slackApp.unknownWorkspace")
                  })
                : slackStatus.configured
                  ? t("sidebarPanel.slackApp.readyToInstall")
                  : t("sidebarPanel.slackApp.notConfigured")}
            </p>
            <div className="actions">
              <button
                className="btn secondary"
                type="button"
                disabled={!slackStatus.configured}
                onClick={() => window.location.assign(slackInstallUrl())}
              >
                {slackStatus.installed
                  ? t("sidebarPanel.slackApp.reinstall")
                  : t("sidebarPanel.slackApp.install")}
              </button>
            </div>
          </>
        )}
      </div>
      <Suspense fallback={
        <div className="card">
          <h3>{t("webhooks.title")}</h3>
          <p className="muted" role="status">{t("webhooks.loading")}</p>
        </div>
      }>
        <WebhookManager key={adminSession} />
      </Suspense>
    </>
  );
}
