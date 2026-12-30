import { Suspense, useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";

import sampleProject from "../fixtures/sample-project.json";
import { useRetryMessage } from "../hooks/useRetryMessage";
import { messageText, useToast, type ToastType } from "../hooks/useToast";
import { t } from "../i18n";
import { getLlmSessionConfig } from "../lib/api/client";
import {
  hydrateLoadedPayload,
  invalidDraftFormat,
  invalidDraftJson,
  parseImportedDraft,
  sections,
  serializeProjectDraft,
  setSectionFieldValue,
  stepLabels,
  validateStep,
  type DraftFieldValue,
  type ExportFormat,
  type FullPayload,
  type FullPayloadSectionKey
} from "../lib/experiment";
import { JsonEncodingError, readJsonText, stripJsonBom } from "../lib/jsonFile";
import { useAnalysisStore } from "../stores/analysisStore";
import { useDraftStore } from "../stores/draftStore";
import { useProjectStore } from "../stores/projectStore";
import { useThemeStore } from "../stores/themeStore";
import { useWizardStore } from "../stores/wizardStore";
import EmptyState from "./EmptyState";
import ErrorBoundary from "./ErrorBoundary";
import { exportDraftFile, lazyPanel } from "./PanelRecovery";
import ProgressBar from "./ProgressBar";
import ShortcutHelp from "./ShortcutHelp";
import ToastSystem from "./ToastSystem";
import WizardDraftStep from "./WizardDraftStep";
import WizardReviewStep from "./WizardReviewStep";
import { translateValidationIssue } from "./wizardValidation";
import styles from "./WizardDraftStep.module.css";

const ResultsPanel = lazyPanel(() => import("./ResultsPanel"));
const TemplateGallery = lazyPanel(() => import("./TemplateGallery"));

const sampleProjectDraft = parseImportedDraft(JSON.stringify(sampleProject));
const draftWarnings = {
  unavailable: "wizardPanel.status.draftStorageUnavailable",
  full: "wizardPanel.status.draftNotSavedStorageFull",
  nearFull: "wizardPanel.status.draftWriteFailed",
  cleared: "wizardPanel.status.draftCorrupt"
};

// Read-only sessions can still use the stateless calculators.
function isBlocked(capability: "canUseCompute" | "canMutateBackend"): boolean {
  const analysis = useAnalysisStore.getState();
  const project = useProjectStore.getState();
  if (project[capability]) {
    return false;
  }
  analysis.clearFeedback();
  analysis.showError(project.backendMutationMessage || t("results.panel.backendReadOnly"), "warning");
  return true;
}

async function showAsyncStatus(action: Promise<string | null>, type: ToastType) {
  const message = await action;
  if (message) {
    useAnalysisStore.getState().showStatus(message, type);
  }
}

function updateDraftSection(section: FullPayloadSectionKey, key: string, value: DraftFieldValue) {
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  const project = useProjectStore.getState();
  const nextDraft = setSectionFieldValue(draftStore.draft, section, key, value);
  project.clearProjectError();
  draftStore.updateDraft(nextDraft);
  project.markDraftChanged(serializeProjectDraft(nextDraft));
  analysis.invalidateResults();
  analysis.validateDraft(nextDraft);
}

function startNewDraft() {
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  const project = useProjectStore.getState();
  project.clearProjectError();
  draftStore.resetDraft();
  analysis.clearAnalysis();
  project.resetProjectSelection();
  analysis.showStatus(t("wizardPanel.status.startedNewDraft"), "info");
  useWizardStore.getState().openWizard();
}

// A guest needs the saved analysis, but never the operator's revision list.
async function openDemoProject(projectId: string, projectName: string) {
  const analysis = useAnalysisStore.getState();
  analysis.clearFeedback();
  let openedDraft: FullPayload | undefined;
  const loaded = await useProjectStore.getState().loadProject(projectId, (record) => {
    openedDraft = hydrateLoadedPayload(record.payload);
    useDraftStore.getState().replaceDraft(openedDraft, { markDirty: true });
    analysis.clearAnalysis();
    analysis.showLoadedProject(String(record.project_name ?? projectName));
    useWizardStore.getState().openWizard();
  }, { guest: true });
  function canOpenSnapshot() {
    const project = useProjectStore.getState();
    // Only a new calculation supersedes a saved report. Other actions share the error banner.
    return project.activeProjectId === projectId && useDraftStore.getState().draft === openedDraft &&
      !project.selectedHistoryRun && !useAnalysisStore.getState().analysisAttempted;
  }
  if (loaded) await useProjectStore.getState().openDemoSnapshot(loaded, canOpenSnapshot);
}

function loadExampleDraft() {
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  const project = useProjectStore.getState();
  project.clearProjectError();
  draftStore.replaceDraft(sampleProjectDraft, { markDirty: true });
  analysis.clearAnalysis();
  project.resetProjectSelection();
  analysis.showStatus(t("toasts.example_loaded"), "info");
  useWizardStore.getState().openWizard();
}

async function importDraftFromFile(event: ChangeEvent<HTMLInputElement>) {
  const file = event.target.files?.[0];
  if (!file) {
    return;
  }
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  const project = useProjectStore.getState();
  const wizard = useWizardStore.getState();
  const isCurrent = () => {
    const current = useDraftStore.getState();
    return current.draft === draftStore.draft && current.draftGeneration === draftStore.draftGeneration &&
      useProjectStore.getState().activeProjectId === project.activeProjectId;
  };
  wizard.setImportingDraft(true);
  project.clearProjectError();
  analysis.clearFeedback();
  try {
    const text = await readJsonText(file);
    if (!isCurrent()) return;
    draftStore.replaceDraft(draftStore.parseImportedDraftText(stripJsonBom(text)), { markDirty: true });
    analysis.clearAnalysis();
    project.resetProjectSelection();
    const fileName = file.name;
    analysis.showStatus(() => t("wizardPanel.status.importedDraftFrom", { fileName }), "success");
    wizard.openWizard();
  } catch (error) {
    if (!isCurrent()) return;
    if (error instanceof JsonEncodingError) {
      analysis.showError(() => t("wizardPanel.errors.invalidDraftEncoding"));
      return;
    }
    const issue = error instanceof Error && (error.message === invalidDraftJson || error.message === invalidDraftFormat)
      ? error.message
      : null;
    analysis.showError(() => issue ? translateValidationIssue(issue) : t("wizardPanel.errors.unexpectedDraftImport"));
  } finally {
    event.target.value = "";
    wizard.setImportingDraft(false);
  }
}

async function runAnalysisFlow() {
  if (isBlocked("canUseCompute")) {
    return;
  }
  const analysis = useAnalysisStore.getState();
  const { draft, draftGeneration } = useDraftStore.getState();
  const project = useProjectStore.getState();
  const { provider: llmProvider, token: llmToken } = getLlmSessionConfig();
  project.clearProjectError();
  const result = await analysis.runAnalysis(draft);
  const isCurrent = () => {
    const currentDraft = useDraftStore.getState();
    return currentDraft.draft === draft && currentDraft.draftGeneration === draftGeneration &&
      useAnalysisStore.getState().analysisResult === result;
  };
  if (!result || !isCurrent()) {
    return;
  }
  if ((llmProvider === "openai" || llmProvider === "anthropic") && llmToken.length === 0) {
    analysis.showStatus(t("app.preferences.llm.tokenRequiredFallback"), "warning");
  }
  const outcome = await project.persistAnalysisSnapshot(result, project.writeSession);
  if (!outcome || !isCurrent()) {
    return;
  }
  analysis.linkResultToProject(outcome.projectId, outcome.analysisRunId);
  analysis.showStatus(
    outcome.message,
    outcome.projectId !== null && outcome.analysisRunId === null ? "warning" : "success"
  );
  useWizardStore.getState().openWizard(stepLabels.length - 1);
}

async function saveProjectFlow() {
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  if (isBlocked("canMutateBackend") || !analysis.ensureValidForm(draftStore.draft)) {
    return;
  }
  analysis.clearFeedback();
  const { analysisResult, resultsAnalysisRunId: currentAnalysisRunId } = analysis;
  const persistedAnalysis = analysis.getPersistableAnalysis(analysisResult);
  const outcome = await useProjectStore.getState().saveProject(
    draftStore.draft,
    persistedAnalysis,
    currentAnalysisRunId
  );
  if (!outcome) {
    return;
  }
  const currentAnalysis = useAnalysisStore.getState();
  if (
    outcome.savedProjectId && persistedAnalysis &&
    currentAnalysis.analysisResult === analysisResult &&
    currentAnalysis.resultsAnalysisRunId === currentAnalysisRunId
  ) {
    currentAnalysis.linkResultToProject(outcome.savedProjectId, outcome.analysisRunId);
  }
  analysis.showStatus(
    outcome.message,
    persistedAnalysis && currentAnalysisRunId === null && outcome.analysisRunId === null
      ? "warning"
      : "success"
  );
}

async function exportReportFlow(format: ExportFormat) {
  if (isBlocked("canUseCompute")) {
    return;
  }
  const analysis = useAnalysisStore.getState();
  const project = useProjectStore.getState();
  const displayedAnalysis = project.selectedHistoryRun?.analysis ?? analysis.getPersistableAnalysis();
  if (!displayedAnalysis?.report) {
    analysis.clearFeedback();
    analysis.showError(t("results.panel.runAnalysisBeforeExportingReport"), "info");
    return;
  }
  analysis.clearFeedback();
  const exportProjectId = project.selectedHistoryRun?.project_id ?? analysis.resultsProjectId;
  const linkedRunId = project.selectedHistoryRun?.id ?? analysis.resultsAnalysisRunId;
  await showAsyncStatus(project.exportReport(displayedAnalysis.report, format, exportProjectId, linkedRunId), "success");
}

export function GlobalSideEffects({ admin }: { admin: boolean }) {
  const hydrateTheme = useThemeStore((state) => state.hydrateTheme);
  const toggleTheme = useThemeStore((state) => state.toggleTheme);
  const draftStorageWarning = useDraftStore((state) => state.draftStorageWarning);
  const clearDraftStorageWarning = useDraftStore((state) => state.clearDraftStorageWarning);
  const { toasts, addToast, removeToast } = useToast();
  const accessToastId = useRef("");
  const tokenToastId = useRef("");
  const dismissToast = useCallback((id: string) => {
    if (id === accessToastId.current) accessToastId.current = "";
    if (id === tokenToastId.current) tokenToastId.current = "";
    removeToast(id);
  }, [removeToast]);
  const [shortcutHelpOpen, setShortcutHelpOpen] = useState(false);
  const lastStatusToastRef = useRef("");
  const lastProjectErrorToastRef = useRef("");
  const statusMessage = useAnalysisStore((state) => state.statusMessage);
  const formatStatus = useAnalysisStore((state) => state.formatStatus);
  const statusToastType = useAnalysisStore((state) => state.statusToastType);
  const projectError = useProjectStore(state => state.workspaceErrorSource ? "" : state.projectError);
  const pending = useProjectStore(state => state.workspaceRetry);
  const checkingAccess = useProjectStore(state => state.loadingDiagnostics);
  const wait = useRetryMessage(pending?.deadline ?? null);

  useEffect(() => {
    hydrateTheme();
    useWizardStore.getState().hydrateWizard();
    useProjectStore.getState().resetProjectSelection();
    const bootstrap = useDraftStore.getState().readDraftBootstrap();
    useAnalysisStore.getState().clearAnalysis();
    if (bootstrap.restored) {
      useWizardStore.getState().setShowOnboarding(false);
      useAnalysisStore.getState().showStatus(t("wizardPanel.status.restoredBrowserDraft"), "info");
    }
    // The guest landing fetches its own filtered demo cards in EmptyState.
    void useProjectStore.getState().refreshBackendState({ includeProjects: admin });
  }, [admin, hydrateTheme]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
      const target = event.target;
      const isFormField =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement;
      const ctrl = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();
      if (!ctrl && isFormField) {
        return;
      }
      if (!ctrl && event.key === "?") {
        event.preventDefault();
        setShortcutHelpOpen(true);
        return;
      }
      if (!ctrl && event.key === "/") {
        event.preventDefault();
        document.getElementById("saved-projects-search")?.focus();
        return;
      }
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        // Recharts uses a focusable SVG with role="application" for arrow-key navigation between points.
        if (target instanceof Element && target.closest('[role="application"]')) return;
        const direction = event.key === "ArrowRight" ? 1 : -1;
        useWizardStore.getState().setStep((current) => Math.max(0, Math.min(stepLabels.length - 1, current + direction)));
        return;
      }
      if (!ctrl) {
        return;
      }
      if (event.shiftKey && key === "d") {
        event.preventDefault();
        toggleTheme();
        return;
      }
      if (event.key === "Enter") {
        event.preventDefault();
        void runAnalysisFlow();
        return;
      }
      if (key === "e") {
        event.preventDefault();
        void exportReportFlow("markdown");
        return;
      }
      if (key === "s") {
        event.preventDefault();
        void saveProjectFlow();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggleTheme]);

  useEffect(() => {
    // Bootstrap can clear a previous session's status before this render's effects run.
    if (!statusMessage || !statusToastType || statusMessage !== useAnalysisStore.getState().statusMessage) {
      lastStatusToastRef.current = "";
      return;
    }
    const toastKey = `${statusToastType}:${statusMessage}`;
    if (lastStatusToastRef.current === toastKey) {
      return;
    }
    lastStatusToastRef.current = toastKey;
    const id = addToast(statusToastType, formatStatus ?? statusMessage);
    if (formatStatus === useProjectStore.getState().apiTokenStatus) tokenToastId.current = id;
  }, [statusMessage, formatStatus, statusToastType, addToast]);

  // A second shortcut can clear and reissue the same warning in one React batch.
  useEffect(() => useAnalysisStore.subscribe(({ analysisError, formatError, errorToastType }, previous) => {
    if (analysisError && (analysisError !== previous.analysisError || formatError !== previous.formatError ||
        errorToastType !== previous.errorToastType)) {
      if (errorToastType === "warning" && formatError === useProjectStore.getState().backendMutationMessage) {
        accessToastId.current ||= addToast("warning", formatError, 0);
      } else {
        addToast(errorToastType ?? "error", formatError ?? analysisError, 0);
      }
    }
  }), [addToast]);

  useEffect(() => useProjectStore.subscribe(({ backendMutationMessage, apiTokenStatus }, previous) => {
    const analysis = useAnalysisStore.getState();
    if (apiTokenStatus !== previous.apiTokenStatus) {
      if (tokenToastId.current) dismissToast(tokenToastId.current);
      if (analysis.formatStatus === previous.apiTokenStatus) analysis.clearFeedback();
    }
    if (backendMutationMessage === previous.backendMutationMessage) return;
    if (accessToastId.current) dismissToast(accessToastId.current);
    if (analysis.formatError === previous.backendMutationMessage) analysis.clearFeedback();
  }), [dismissToast]);

  // A quick retry can clear and raise the same error in one render. Follow the
  // store transitions and keep each operation's alert independent of the other.
  useEffect(() => {
    const alerts = { export: "", import: "" };
    return useProjectStore.subscribe((state, previous) => {
      const changedSession = state.apiSession !== previous.apiSession;
      if (alerts.export && (changedSession || (state.exportingWorkspace && !previous.exportingWorkspace))) {
        removeToast(alerts.export);
        alerts.export = "";
      }
      if (alerts.import && (changedSession || (state.importingWorkspace && !previous.importingWorkspace))) {
        removeToast(alerts.import);
        alerts.import = "";
      }
      const source = state.workspaceErrorSource;
      if (source && (source !== previous.workspaceErrorSource || state.projectError !== previous.projectError)) {
        alerts[source] = addToast("error", state.projectError, 0);
      }
    });
  }, [addToast, removeToast]);

  useEffect(() => {
    if (!projectError) {
      lastProjectErrorToastRef.current = "";
      return;
    }
    if (lastProjectErrorToastRef.current === projectError) {
      return;
    }
    lastProjectErrorToastRef.current = projectError;
    addToast("error", projectError, 0);
  }, [projectError, addToast]);

  return (
    <>
      <input
        id="global-draft-import-input"
        type="file"
        accept="application/json,.json"
        style={{ display: "none" }}
        aria-label={t("wizardPanel.aria.importDraftFile")}
        onChange={importDraftFromFile}
      />
      {draftStorageWarning ? (
        <div className={`error ${styles.full}`} role="alert">
          {t(draftWarnings[draftStorageWarning])}
          <div className="actions">
            {draftStorageWarning !== "cleared" && (
              <button className="btn secondary" onClick={exportDraftFile}>{t("wizardReview.exportDraft")}</button>
            )}
            <button className="btn ghost" onClick={clearDraftStorageWarning}>{t("wizardPanel.dismiss")}</button>
          </div>
        </div>
      ) : null}
      {pending && (
        <div className={`callout actions ${styles.full}`}>
          <span role="status">
            {t("sidebarPanel.workspaceBackup.paused")} <bdi>{pending.fileName}</bdi> {wait}
          </span>
          <button type="button" className="btn secondary" disabled={checkingAccess || !!wait}
            onClick={() => void showAsyncStatus(pending.resume(), "success")}>
            {t("sidebarPanel.workspaceBackup.resume")}
          </button>
          <button type="button" className="btn ghost" onClick={pending.cancel}>
            {t("sidebarPanel.workspaceBackup.cancel")}
          </button>
        </div>
      )}
      {shortcutHelpOpen ? <ShortcutHelp onClose={() => setShortcutHelpOpen(false)} /> : null}
      <ToastSystem toasts={toasts} onDismiss={dismissToast} />
    </>
  );
}

export function OnboardingPanel({ admin }: { admin: boolean }) {
  const inputRef = useRef<HTMLInputElement | null>(null);

  async function importWorkspaceFromFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    event.target.value = "";
    if (isBlocked("canMutateBackend")) {
      return;
    }
    useAnalysisStore.getState().clearFeedback();
    await showAsyncStatus(useProjectStore.getState().importWorkspace(file, { refreshSidebar: admin }), "success");
  }

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept="application/json,.json"
        style={{ display: "none" }}
        aria-label={t("wizardPanel.aria.importWorkspaceFile")}
        onChange={importWorkspaceFromFile}
      />
      <EmptyState
        onNewExperiment={startNewDraft}
        onLoadExample={loadExampleDraft}
        onImportProject={() => inputRef.current?.click()}
        onOpenDemo={openDemoProject}
      />
    </>
  );
}

export default function WizardPanel() {
  const openWizard = useWizardStore((state) => state.openWizard);
  const step = useWizardStore((state) => state.step);
  const maxVisitedStep = useWizardStore((state) => state.maxVisitedStep);
  const importingDraft = useWizardStore((state) => state.importingDraft);
  const setStep = useWizardStore((state) => state.setStep);
  const draftStore = useDraftStore();
  const analysis = useAnalysisStore();
  const project = useProjectStore();
  const retry = analysis.analysisAttempted ? null : project.demoSnapshotRetry;
  const wait = useRetryMessage(retry?.deadline ?? null);
  const stepHeadingRef = useRef<HTMLHeadingElement | null>(null);
  const [templateGalleryOpen, setTemplateGalleryOpen] = useState(false);
  const [fieldTouches, setFieldTouches] = useState(() => ({
    draftGeneration: draftStore.draftGeneration,
    fields: new Set<string>()
  }));
  if (fieldTouches.draftGeneration !== draftStore.draftGeneration) {
    setFieldTouches({ draftGeneration: draftStore.draftGeneration, fields: new Set<string>() });
  }
  const form = draftStore.draft;
  const stepIssues = stepLabels.map((_, index) => validateStep(index, form));
  const isReviewStep = step >= sections.length;
  const current = sections[Math.min(step, sections.length - 1)];
  const translatedStepLabels = [
    t("wizard.steps.1"),
    t("wizard.steps.2"),
    t("wizard.steps.3"),
    t("wizard.steps.4"),
    t("wizard.steps.5"),
    t("wizard.steps.6")
  ];

  useEffect(() => {
    stepHeadingRef.current?.focus();
  }, [step]);

  function touchField(fieldId: string) {
    setFieldTouches(current => current.fields.has(fieldId)
      ? current
      : { ...current, fields: new Set(current.fields).add(fieldId) });
  }

  function handleApplyTemplate(nextDraft: typeof form, templateName: string) {
    project.clearProjectError();
    draftStore.replaceDraft(nextDraft, { markDirty: true });
    analysis.clearAnalysis();
    project.resetProjectSelection();
    analysis.showStatus(t("wizardPanel.status.templateLoaded", { templateName }), "success");
    setTemplateGalleryOpen(false);
    openWizard();
  }

  return (
    <section className="panel">
      <ProgressBar currentStep={step} totalSteps={stepLabels.length - 1} />
      {retry && (
        <div className="callout actions">
          <span role="status">{t("sidebarPanel.projectHistory.unavailable")} {wait}</span>
          <button className="btn secondary" type="button" disabled={!!wait} onClick={retry.resume}>
            {t("sidebarPanel.projectHistory.openSnapshot")}
          </button>
        </div>
      )}
      <div className={styles.steps}>
        {translatedStepLabels.map((label, index) => {
          const isActive = index === step;
          const isVisited = index <= maxVisitedStep;
          return (
            <button
              key={label}
              type="button"
              className={[
                styles.step,
                "step",
                isActive ? `${styles.active} active` : isVisited ? styles.done : ""
              ].filter(Boolean).join(" ")}
              data-step-index={index}
              disabled={!isVisited}
              aria-current={isActive ? "step" : undefined}
              onClick={() => setStep(index)}
            >
              {index + 1}. {label}
              {stepIssues[index].length > 0 ? <span className={styles["error-dot"]} aria-label={t("wizardPanel.aria.stepHasErrors")} /> : null}
            </button>
          );
        })}
      </div>
      {!isReviewStep ? (
        <WizardDraftStep
          headingRef={stepHeadingRef}
          current={current}
          form={form}
          canGoBack={step > 0}
          activeProjectId={project.activeProjectId}
          hasUnsavedChanges={project.hasUnsavedChanges}
          canMutateBackend={project.canMutateBackend}
          isReadOnlySession={project.isReadOnlySession}
          canUseCompute={project.canUseCompute}
          backendMutationMessage={messageText(project.backendMutationMessage)}
          validationErrors={analysis.validationErrors}
          fieldTouches={{ fields: fieldTouches.fields, onTouch: touchField }}
          importingDraft={importingDraft}
          loading={analysis.isAnalyzing}
          saving={project.isSavingProject}
          onUpdateSection={updateDraftSection}
          onBack={() => setStep((value) => Math.max(0, value - 1))}
          onNext={() => setStep((value) => Math.min(stepLabels.length - 1, value + 1))}
          onSave={() => void saveProjectFlow()}
          onStartNew={startNewDraft}
          onOpenTemplateGallery={() => setTemplateGalleryOpen(true)}
          onImportDraft={() => document.getElementById("global-draft-import-input")?.click()}
          onExportDraft={exportDraftFile}
        />
      ) : (
        <WizardReviewStep
          headingRef={stepHeadingRef}
          form={form}
          activeProjectId={project.activeProjectId}
          hasUnsavedChanges={project.hasUnsavedChanges}
          canMutateBackend={project.canMutateBackend}
          isReadOnlySession={project.isReadOnlySession}
          canUseCompute={project.canUseCompute}
          backendMutationMessage={messageText(project.backendMutationMessage)}
          validationErrors={analysis.validationErrors.length ? analysis.validationErrors : stepIssues[sections.length]}
          importingDraft={importingDraft}
          loading={analysis.isAnalyzing}
          saving={project.isSavingProject}
          onBack={() => setStep((value) => Math.max(0, value - 1))}
          onSave={() => void saveProjectFlow()}
          onStartNew={startNewDraft}
          onImportDraft={() => document.getElementById("global-draft-import-input")?.click()}
          onExportDraft={exportDraftFile}
          onRunAnalysis={() => void runAnalysisFlow()}
        />
      )}
      <ErrorBoundary>
        <Suspense fallback={<p className="status" role="status">{t("app.loadingResults")}</p>}>
          <ResultsPanel />
        </Suspense>
      </ErrorBoundary>
      {templateGalleryOpen ? (
        <Suspense fallback={<p className="status" role="status">{t("templateGallery.loading")}</p>}>
          <TemplateGallery
            onClose={() => setTemplateGalleryOpen(false)}
            onApplyTemplate={handleApplyTemplate}
          />
        </Suspense>
      ) : null}
    </section>
  );
}
