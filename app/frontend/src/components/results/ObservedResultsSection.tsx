import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { messageText } from "../../hooks/useToast";
import type { ObservedResultsAnalysisResponse, ResultsAnalysisResponse, ResultsRequestPayload } from "../../lib/experiment";
import { apiUrl } from "../../lib/experiment";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useDraftStore } from "../../stores/draftStore";
import { useProjectStore } from "../../stores/projectStore";
import ObservedResultsView from "./internal/ObservedResultsView";
import { isResultsAnalysis } from "./experimentResultValidation";
import { type ActualResultsState, type ObservedTestSelection, buildActualResultsState, buildResultsRequest, resolveEffectiveMetricType, resolveObservedMetricType, restoreObservedTest, supportedObservedMetricTypes } from "./observedResultsShared";
import { buildApiRequestHeaders, getDisplayedAnalysis } from "./resultsShared";

type ObservedResultsSectionProps = {
  onResultsAnalysisChange: (analysis: ResultsAnalysisResponse | null) => void;
};

export default function ObservedResultsSection({ onResultsAnalysisChange }: ObservedResultsSectionProps) {
  const { t } = useTranslation();
  const analysisResult = useAnalysisStore((state) => state.analysisResult);
  const resultsProjectId = useAnalysisStore((state) => state.resultsProjectId);
  const selectedHistoryRun = useProjectStore((state) => state.selectedHistoryRun);
  const activeProject = useProjectStore((state) => state.activeProject);
  const activeProjectId = useProjectStore((state) => state.activeProjectId);
  const isSavingProject = useProjectStore((state) => state.isSavingProject);
  const canMutateBackend = useProjectStore((state) => state.canMutateBackend);
  const isReadOnlySession = useProjectStore((state) => state.isReadOnlySession);
  const canUseCompute = useProjectStore((state) => state.canUseCompute);
  const backendMutationMessage = useProjectStore((state) => state.backendMutationMessage);
  // An unsaved analysis has no run link. Keep its original project while the next draft loads.
  const [origin, setOrigin] = useState({ analysis: analysisResult, projectId: activeProjectId });
  if (origin.analysis !== analysisResult || (isSavingProject && origin.projectId === null && activeProjectId !== null)) {
    setOrigin({ analysis: analysisResult, projectId: activeProjectId });
  }
  const currentAnalysis = (resultsProjectId ?? origin.projectId) === activeProjectId ? analysisResult : null;
  const displayedAnalysis = getDisplayedAnalysis(selectedHistoryRun?.analysis ?? null, currentAnalysis);
  const historyRunId = selectedHistoryRun?.id;
  const formRevision = useRef(0);
  const baseMetricType = displayedAnalysis ? resolveObservedMetricType(displayedAnalysis.calculations.calculation_summary.metric_type) : "binary";
  const [observedTest, setObservedTest] = useState<ObservedTestSelection>("parametric");
  const effectiveMetricType = resolveEffectiveMetricType(baseMetricType, observedTest);
  const canSaveObservedResults = Boolean(activeProject && !activeProject.is_archived && !selectedHistoryRun && !isSavingProject);
  const [actualResults, setActualResults] = useState<ActualResultsState>(() => buildActualResultsState("binary", 0.05, null));
  const [resultsRequest, setResultsRequest] = useState<ResultsRequestPayload | null>(null);
  const [resultsAnalysis, setResultsAnalysis] = useState<ObservedResultsAnalysisResponse | null>(null);
  const pendingAnalysis = useRef<AbortController | null>(null);
  const [resultsLoading, setResultsLoading] = useState(false);
  const [resultsSaving, setResultsSaving] = useState(false);
  const [resultsError, setResultsError] = useState("");
  const [resultsSaveMessage, setResultsSaveMessage] = useState("");

  // The store can release a save on a token change before the request settles.
  if (resultsSaving && !isSavingProject) setResultsSaving(false);

  // Keep the last completed result available for saving while the user edits the next calculation.
  useLayoutEffect(() => {
    setResultsLoading(false);
    return () => pendingAnalysis.current?.abort();
  }, [actualResults, observedTest]);

  useLayoutEffect(() => {
    // A response may finish after the form has been reset, even if the user returns to the same plan.
    formRevision.current += 1;
    if (!displayedAnalysis?.report) {
      setObservedTest("parametric");
      setActualResults(buildActualResultsState("binary", 0.05, null));
      setResultsRequest(null);
      setResultsAnalysis(null);
      setResultsSaving(false);
      setResultsError("");
      setResultsSaveMessage("");
      return;
    }
    const persistedObservedResults = historyRunId ? null : useDraftStore.getState().draft.additional_context.observed_results;
    const persistedType = persistedObservedResults?.request?.metric_type;
    // The registry knows which analyzers each base plan restores (default + alternatives, count being
    // plan-independent), how to map a persisted metric_type back to the toggle, and which analyzer the
    // restored toggle then runs. See observedResultsShared.
    const supportedTypes = supportedObservedMetricTypes(baseMetricType);
    const nextTest = restoreObservedTest(baseMetricType, persistedType);
    const stateMetricType = resolveEffectiveMetricType(baseMetricType, nextTest);
    const persistedRequest = persistedType && supportedTypes.includes(persistedType) ? persistedObservedResults?.request ?? null : null;
    const persistedAnalysis = persistedObservedResults?.analysis;
    setObservedTest(nextTest);
    setActualResults(buildActualResultsState(stateMetricType, displayedAnalysis.calculations.calculation_summary.alpha, persistedRequest));
    setResultsRequest(persistedRequest);
    setResultsAnalysis(persistedRequest && isResultsAnalysis(persistedAnalysis, persistedRequest.metric_type) ? persistedAnalysis : null);
    setResultsSaving(false);
    setResultsError("");
    setResultsSaveMessage("");
  }, [baseMetricType, displayedAnalysis, historyRunId]);

  useEffect(() => {
    onResultsAnalysisChange(resultsAnalysis);
  }, [onResultsAnalysisChange, resultsAnalysis]);

  async function runObservedResultsAnalysis() {
    const payload = buildResultsRequest(effectiveMetricType, actualResults);
    if (!payload) {
      setResultsError(t("results.observedResults.validation.fillAllFields"));
      setResultsSaveMessage("");
      return;
    }
    pendingAnalysis.current?.abort();
    const controller = new AbortController();
    pendingAnalysis.current = controller;
    setResultsLoading(true);
    setResultsError("");
    setResultsSaveMessage("");
    try {
      const response = await fetch(apiUrl("/api/v1/results"), {
        method: "POST", headers: buildApiRequestHeaders(), body: JSON.stringify(payload), signal: controller.signal
      });
      const body = await response.json().catch(() => null);
      if (controller.signal.aborted) return;
      if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : t("results.observedResults.validation.analysisUnavailable"));
      if (!isResultsAnalysis(body, payload.metric_type)) throw new Error(t("results.observedResults.validation.analysisUnavailable"));
      setResultsRequest(payload);
      setResultsAnalysis(body);
    } catch (error) {
      if (!controller.signal.aborted) {
        setResultsError(error instanceof Error ? error.message : t("results.observedResults.validation.analysisUnavailable"));
      }
    } finally {
      if (!controller.signal.aborted) {
        pendingAnalysis.current = null;
        setResultsLoading(false);
      }
    }
  }

  async function saveObservedResults() {
    const revision = formRevision.current;
    if (!activeProject || selectedHistoryRun || !resultsRequest || !resultsAnalysis) {
      setResultsError(t("results.observedResults.validation.analyzeBeforeSaving"));
      setResultsSaveMessage("");
      return;
    }
    setResultsSaving(true);
    setResultsError("");
    setResultsSaveMessage("");
    try {
      const project = await useProjectStore.getState().saveObservedResults(activeProject.id, {
        request: resultsRequest, analysis: resultsAnalysis, saved_at: new Date().toISOString()
      });
      if (!project || revision !== formRevision.current) return;
      setResultsSaveMessage(t("results.observedResults.validation.savedToProject", {
        projectName: project.project_name || activeProject.project_name
      }));
    } catch (error) {
      if (revision === formRevision.current) {
        setResultsError(error instanceof Error ? error.message : t("results.observedResults.validation.saveUnavailable"));
      }
    }
  }

  if (!displayedAnalysis?.report) {
    return null;
  }

  const savedAnalysisUnavailable = resultsRequest !== null && resultsAnalysis === null && !resultsLoading;
  return (
    <ObservedResultsView
      analysisMetricType={effectiveMetricType}
      baseMetricType={baseMetricType}
      observedTest={observedTest}
      onSelectTest={setObservedTest}
      actualResults={actualResults}
      setActualResults={setActualResults}
      canMutateBackend={canMutateBackend}
      isReadOnlySession={isReadOnlySession}
      canUseCompute={canUseCompute}
      backendMutationMessage={messageText(backendMutationMessage)}
      activeProject={activeProject}
      selectedHistoryRun={selectedHistoryRun}
      canSaveObservedResults={canSaveObservedResults}
      resultsAnalysis={resultsAnalysis}
      resultsRequest={resultsRequest}
      resultsLoading={resultsLoading}
      resultsSaving={resultsSaving}
      resultsError={resultsError || (savedAnalysisUnavailable ? t("results.observedResults.validation.analysisUnavailable") : "")}
      resultsSaveMessage={resultsSaveMessage}
      onRunAnalysis={() => void runObservedResultsAnalysis()}
      onSave={() => void saveObservedResults()}
    />
  );
}
