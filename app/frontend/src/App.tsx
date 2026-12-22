import { Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import ErrorBoundary from "./components/ErrorBoundary";
import { lazyPanel } from "./components/PanelRecovery";
import WizardPanel, { GlobalSideEffects, OnboardingPanel } from "./components/WizardPanel";
import { SUPPORTED_LANGUAGES, type SupportedLanguage } from "./i18n";
import { isAdminMode } from "./lib/adminMode";
import { measureBar } from "./lib/measureBar";
import { useDraftStore } from "./stores/draftStore";
import { useProjectStore } from "./stores/projectStore";
import { useThemeStore } from "./stores/themeStore";
import { useWizardStore } from "./stores/wizardStore";

const SidebarPanel = lazyPanel(() => import("./components/SidebarPanel"));
// The Workbench route never mounts the wizard or edits its draft.
const WorkbenchPage = lazyPanel(() => import("./features/preflight/WorkbenchPage"), { protectDraft: false });

const reserveTopbarSpace = measureBar("--topbar-height");

export default function App() {
  const { t, i18n } = useTranslation();
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const showOnboarding = useWizardStore((state) => state.showOnboarding);
  const step = useWizardStore((state) => state.step);
  const isDirty = useDraftStore((state) => state.isDirty);
  const activeProjectId = useProjectStore((state) => state.activeProjectId);
  const isEmptyState = showOnboarding && !isDirty && !activeProjectId && step === 0;
  const language = i18n.resolvedLanguage ?? "en";
  const [pendingLanguage, setPendingLanguage] = useState<SupportedLanguage>();
  const [languageError, setLanguageError] = useState(false);
  const helpHref = language === "en" ? "/help.html" : `/help.${language}.html`;
  const isWorkbenchRoute = /^\/runs(?:\/[^/]+)?\/?$/.test(window.location.pathname);
  // Operator surfaces (saved-project sidebar) are hidden from the public app.
  const [admin] = useState(isAdminMode);

  function handleLanguageChange(nextLanguage: SupportedLanguage) {
    setPendingLanguage(nextLanguage);
    setLanguageError(false);
    void i18n.changeLanguage(nextLanguage, (error) => {
      setPendingLanguage(current => current === nextLanguage ? undefined : current);
      if (error) setLanguageError(true);
    });
  }

  return (
    <>
      <a href="#main-content" className="skip-link">{t("app.skipToMainContent")}</a>
      <header className="topbar" ref={reserveTopbarSpace}>
        <div className="topbar-inner">
          <a className="brand" href="/">
            <span className="brand-mark" aria-hidden="true">
              <span>A</span>
              <span>B</span>
            </span>
            <span className="brand-text">
              <span className="brand-name">{t("app.title")}</span>
              <span className="brand-tag">{t("app.eyebrow")}</span>
            </span>
          </a>
          <div className="topbar-controls">
            <a
              className="topbar-link"
              href="/runs"
              aria-current={isWorkbenchRoute ? "page" : undefined}
            >
              Trialmark Workbench
            </a>
            <a className="topbar-link" href={helpHref}>
              {t("app.helpLink")}
            </a>
            <select
              className="lang-select"
              value={pendingLanguage ?? language}
              aria-busy={!!pendingLanguage}
              aria-label={t("app.language.ariaLabel")}
              onChange={(event) => handleLanguageChange(event.target.value as SupportedLanguage)}
            >
              {SUPPORTED_LANGUAGES.map((option) => (
                <option key={option} value={option}>
                  {t(`app.language.options.${option}`)}
                </option>
              ))}
            </select>
            <div className="theme-seg" role="group" aria-label={t("app.theme.ariaLabel")}>
              {(["light", "dark", "system"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  className="theme-seg-button"
                  aria-label={t(`app.theme.buttonAria.${option}`)}
                  aria-pressed={theme === option}
                  title={t(`app.theme.buttonAria.${option}`)}
                  onClick={() => setTheme(option)}
                >
                  {t(`app.theme.options.${option}`)}
                </button>
              ))}
            </div>
          </div>
        </div>
        {languageError && <div className="callout workspace" role="alert">{t("app.language.loadFailed")}</div>}
      </header>
      <main id="main-content" className="page" tabIndex={-1}>
        <div
          className={
            isWorkbenchRoute
              ? "workspace workspace--workbench"
              : admin
                ? "workspace workspace--admin"
                : "workspace"
          }
        >
          {isWorkbenchRoute ? (
            <ErrorBoundary>
              <Suspense fallback={<p role="status">Opening Trialmark Workbench…</p>}>
                <WorkbenchPage />
              </Suspense>
            </ErrorBoundary>
          ) : (
            <>
              <GlobalSideEffects admin={admin} />
              {isEmptyState ? <OnboardingPanel admin={admin} /> : <ErrorBoundary><WizardPanel /></ErrorBoundary>}
              {admin ? (
                <ErrorBoundary>
                  <Suspense fallback={<p className="status" role="status">{t("app.loadingProjects")}</p>}>
                    <SidebarPanel />
                  </Suspense>
                </ErrorBoundary>
              ) : null}
            </>
          )}
        </div>
      </main>
    </>
  );
}
