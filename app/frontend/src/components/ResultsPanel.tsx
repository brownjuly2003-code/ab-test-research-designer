import { Suspense, useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useRetryMessage } from "../hooks/useRetryMessage";
import { downloadFilename } from "../lib/api";
import { retryAfterDeadline, type RetryDeadline } from "../lib/api/client";
import type { ExportFormat, ResultsAnalysisResponse } from "../lib/experiment";
import { apiUrl } from "../lib/experiment";
import { formatLocalizedTimestamp } from "../lib/formatDate";
import { formatSensitivityNumber } from "../lib/formatNumber";
import { useAnalysisStore } from "../stores/analysisStore";
import { useDraftStore } from "../stores/draftStore";
import { useProjectStore } from "../stores/projectStore";
import Accordion from "./Accordion";
import { lazyPanel } from "./PanelRecovery";
import ResultsSkeleton from "./ResultsSkeleton";
import styles from "./ResultsPanel.module.css";
import AiAdviceSection from "./results/AiAdviceSection";
import AssignmentSection from "./results/AssignmentSection";
import BanditSection from "./results/BanditSection";
import BayesianSection from "./results/BayesianSection";
import ComparisonSection from "./results/ComparisonSection";
import DecisionReadoutSection from "./results/DecisionReadoutSection";
import ExperimentDesignSection from "./results/ExperimentDesignSection";
import LiveStatsSection from "./results/LiveStatsSection";
import MetricsPlanSection from "./results/MetricsPlanSection";
import MultipleTestingSection from "./results/MultipleTestingSection";
import ObservedResultsSection from "./results/ObservedResultsSection";
import PowerCurveSection from "./results/PowerCurveSection";
import RisksSection from "./results/RisksSection";
import SensitivitySection from "./results/SensitivitySection";
import SequentialDesignSection from "./results/SequentialDesignSection";
import SrmCheckSection from "./results/SrmCheckSection";
import WarningsSection from "./results/WarningsSection";
import type { SensitivityResponse } from "../lib/generated/api-contract";
import { buildApiRequestHeaders, requestExperimentResult } from "./results/resultsShared";
import { buildSensitivityPayload, fetchSensitivityData } from "./results/sensitivityShared";
import { usePostHocResults } from "./results/usePostHocResults";

// The four experiment-lifecycle stages the flat accordion list is grouped into (audit §6.2).
type StageKey = "planning" | "posthoc" | "execution" | "decision";
// Fixed to the lifecycle order (Planning=1 … Decision=4) even when the display order changes,
// so a Decision block surfaced to the top still reads as the final stage, not "step 1".
const STAGE_ORDINAL: Record<StageKey, number> = { planning: 1, posthoc: 2, execution: 3, decision: 4 };

// These analyzers first load when opened. A failed download must leave sibling forms intact.
const OmnibusResultsSection = lazyPanel(() => import("./results/OmnibusResultsSection"));
const SurvivalResultsSection = lazyPanel(() => import("./results/SurvivalResultsSection"));
const RatioResultsSection = lazyPanel(() => import("./results/RatioResultsSection"));
const CategoricalResultsSection = lazyPanel(() => import("./results/CategoricalResultsSection"));
const PairedResultsSection = lazyPanel(() => import("./results/PairedResultsSection"));

export default function ResultsPanel() {
  const { t } = useTranslation();
  const analysis = useAnalysisStore();
  const project = useProjectStore();
  const error = analysis.formatError?.() ?? (analysis.analysisError || project.projectError);
  const analysisMode = useDraftStore((state) => state.draft.constraints.analysis_mode ?? "frequentist");
  const displayedAnalysis = project.selectedHistoryRun?.analysis ?? analysis.analysisResult;
  const warnings = displayedAnalysis?.calculations.warnings ?? [];
  const showBayesianPosterior = Boolean(
    project.selectedHistoryRun
      ? displayedAnalysis?.calculations.bayesian_sample_size_per_variant != null ||
        displayedAnalysis?.calculations.bayesian_credibility != null ||
        displayedAnalysis?.calculations.bayesian_note
      : analysisMode === "bayesian"
  );
  const warningBadgeColor = warnings.some((item) => item.severity === "high") ? "danger" : warnings.some((item) => item.severity === "medium") ? "warn" : "accent";
  const [sensitivityData, setSensitivityData] = useState<SensitivityResponse | null>(null);
  const [sensitivityLoading, setSensitivityLoading] = useState(false);
  const [sensitivityFailure, setSensitivityFailure] = useState<{ retry: () => void; deadline: RetryDeadline | null } | null>(null);
  const sensitivityWait = useRetryMessage(sensitivityFailure?.deadline ?? null);
  const postHoc = usePostHocResults(analysis.isAnalyzing ? null : displayedAnalysis, project.activeProjectId, project.selectedHistoryRun?.id, project.isSavingProject);
  const [standaloneExport, setStandaloneExport] = useState({ revision: postHoc.revision, pending: false, error: "" });
  const standaloneExporting = standaloneExport.revision === postHoc.revision && standaloneExport.pending;
  const standaloneExportError = standaloneExport.revision === postHoc.revision ? standaloneExport.error : "";
  const [hasLiveData, setHasLiveData] = useState(false);
  const [probingLiveStats, setProbingLiveStats] = useState(false);
  const exportProjectId = project.selectedHistoryRun?.project_id ?? analysis.resultsProjectId;
  const linkedRunId = project.selectedHistoryRun?.id ?? analysis.resultsAnalysisRunId;
  const experimentId = exportProjectId ?? project.activeProjectId;
  const canExportSavedReport = Boolean(exportProjectId && linkedRunId);

  useEffect(() => {
    setSensitivityData(null);
    setSensitivityFailure(null);
    setSensitivityLoading(false);
    if (!displayedAnalysis?.report) return;
    const draftMetrics = project.selectedHistoryRun ? undefined : useDraftStore.getState().draft.metrics;
    const payload = buildSensitivityPayload(displayedAnalysis, draftMetrics);
    if (!payload) return;
    const controller = new AbortController();
    // A retry belongs to the displayed run, even if draft inputs or the UI language change.
    const load = async () => {
      setSensitivityLoading(true);
      setSensitivityFailure(null);
      try {
        const data = await fetchSensitivityData(payload, controller.signal);
        if (!controller.signal.aborted) setSensitivityData(data);
      } catch (error) {
        if (!controller.signal.aborted) setSensitivityFailure({ retry: load, deadline: retryAfterDeadline(error) });
      } finally {
        if (!controller.signal.aborted) setSensitivityLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [displayedAnalysis, project.selectedHistoryRun]);

  // The probe only decides stage order. Check the deadline on a new report, never retry on expiry.
  useEffect(() => {
    setHasLiveData(false);
    const { resultRetry, deferResult } = useAnalysisStore.getState();
    if (!displayedAnalysis?.report || !experimentId || (resultRetry["live-stats"]?.at ?? 0) > Date.now()) {
      setProbingLiveStats(false);
      return;
    }
    const controller = new AbortController();
    setProbingLiveStats(true);
    requestExperimentResult(experimentId, "live-stats", controller.signal)
      .then((body) => {
        if (controller.signal.aborted || !body || (body.experiment_id != null && body.experiment_id !== experimentId)) return;
        setHasLiveData(Number.isInteger(body.exposures_total) && body.exposures_total > 0);
      })
      .catch((error) => {
        if (!controller.signal.aborted) deferResult("live-stats", error);
      })
      .finally(() => {
        if (!controller.signal.aborted) setProbingLiveStats(false);
      });
    return () => controller.abort();
  }, [displayedAnalysis, experimentId]);

  async function handleExport(format: ExportFormat | "csv" | "xlsx") {
    if (!project.canUseCompute) return analysis.showError(project.backendMutationMessage || t("results.panel.backendReadOnly"), "warning");
    if (!displayedAnalysis?.report) {
      const data = format === "csv" || format === "xlsx";
      return analysis.showError(t(data ? "results.panel.runAnalysisBeforeExportingProjectData" : "results.panel.runAnalysisBeforeExportingReport"), "info");
    }
    let message;
    if (format === "markdown" || format === "html") {
      analysis.clearFeedback();
      message = await project.exportReport(displayedAnalysis.report, format, exportProjectId, linkedRunId);
    } else {
      if (!exportProjectId || !linkedRunId) return analysis.showError(t("results.panel.saveSnapshotBeforeExport"), "info");
      analysis.clearFeedback();
      message = format === "pdf"
        ? await project.exportProjectPdf(exportProjectId, linkedRunId)
        : await project.exportProjectData(exportProjectId, format, linkedRunId);
    }
    if (message) analysis.showStatus(message, "success");
  }

  async function handleExportStandalone() {
    const revision = postHoc.revision;
    if (!displayedAnalysis?.report) {
      setStandaloneExport({ revision, pending: false, error: t("results.panel.runAnalysisBeforeStandaloneExport") });
      return;
    }
    const request = { revision, pending: true, error: "" };
    setStandaloneExport(request);
    let errorMessage = "";
    try {
      const draft = useDraftStore.getState().draft;
      const projectName = project.selectedHistoryRun ? project.activeProject?.project_name : draft.project.project_name;
      const response = await fetch(apiUrl("/api/v1/export/html-standalone"), {
        method: "POST",
        headers: buildApiRequestHeaders(),
        body: JSON.stringify({
          project_name: projectName || "AB Test Research Designer",
          hypothesis: project.selectedHistoryRun ? null : draft.hypothesis.hypothesis_statement || draft.hypothesis.change_description || null,
          calculation: displayedAnalysis.calculations,
          report_calculations: displayedAnalysis.report.calculations,
          design: displayedAnalysis.report.experiment_design,
          ai_advice: displayedAnalysis.advice,
          sensitivity: sensitivityData,
          results: postHoc.forExport
        })
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : t("results.panel.standaloneExportFailed"));
      }
      const blob = await response.blob();
      const objectUrl = window.URL.createObjectURL(blob);
      const filename = downloadFilename(response.headers, "ab-test-report.html");
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.URL.revokeObjectURL(objectUrl);
    } catch (error) {
      errorMessage = error instanceof Error ? error.message : t("results.panel.standaloneExportFailed");
    } finally {
      setStandaloneExport(current => current === request ? { revision, pending: false, error: errorMessage } : current);
    }
  }

  const variantCount = displayedAnalysis?.report?.experiment_design?.variants.length ?? 0;
  const metricsPlan = displayedAnalysis?.report?.metrics_plan;
  const metricsCount =
    (metricsPlan?.primary?.length ?? 0) +
    (metricsPlan?.secondary?.length ?? 0) +
    (metricsPlan?.guardrail?.length ?? 0) +
    (metricsPlan?.diagnostic?.length ?? 0);
  const risks = displayedAnalysis?.report?.risks;
  const riskItemsCount =
    (risks?.statistical?.length ?? 0) +
    (risks?.product?.length ?? 0) +
    (risks?.technical?.length ?? 0) +
    (risks?.operational?.length ?? 0);

  // With live execution data, lead with the Decision readout; otherwise follow the planning-first
  // lifecycle. The stage instances are reused across reorders (stable keys), so the Decision
  // accordion is re-keyed on hasLiveData to actually open when live data first arrives.
  const stageOrder: StageKey[] = hasLiveData
    ? ["decision", "execution", "planning", "posthoc"]
    : ["planning", "posthoc", "execution", "decision"];

  function resultBadge(result: ResultsAnalysisResponse | null, fallback: string) {
    if (!result) return { badge: fallback };
    return result.is_significant
      ? { badge: t("results.panel.badges.significant"), badgeColor: "accent" as const }
      : { badge: t("results.panel.badges.review"), badgeColor: "warn" as const };
  }

  const loadingResults = <p className="status" role="status">{t("app.loadingResults")}</p>;
  const sensitivityProps = {
    sensitivityData,
    sensitivityLoading,
    sensitivityUnavailableMessage: sensitivityFailure ? (
      <>
        <span role="status">{sensitivityWait || t("results.panel.sensitivityUnavailable")}</span>{" "}
        <button type="button" className="btn secondary" disabled={!!sensitivityWait} onClick={sensitivityFailure.retry}>
          {t("errorBoundary.retry")}
        </button>
      </>
    ) : t(project.selectedHistoryRun ? "results.panel.sensitivityUnavailableHistorical" : "results.panel.sensitivityUnavailableCurrentDraft")
  };
  const stageContent: Record<StageKey, ReactNode> = {
    planning: (
      <>
        <Accordion title={t("results.panel.accordion.experimentDesign")} badge={t("results.panel.variantsCount", { count: variantCount })}><ExperimentDesignSection /></Accordion>
        <Accordion title={t("results.panel.accordion.metricsPlan")} badge={t("results.panel.metricsCount", { count: metricsCount })}><MetricsPlanSection /></Accordion>
        <Accordion title={t("results.panel.accordion.sensitivity")} badge={t("results.panel.variantsCount", { count: variantCount })} defaultOpen><SensitivitySection {...sensitivityProps} standaloneExporting={standaloneExporting} standaloneExportError={standaloneExportError} canExportSavedReport={canExportSavedReport} onExportReport={handleExport} onExportPdf={() => void handleExport("pdf")} onExportProjectData={handleExport} onExportStandalone={() => void handleExportStandalone()} /></Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.powerCurve")} badge={sensitivityData?.cells.length ? t("results.panel.cellsCount", { count: sensitivityData.cells.length }) : t("results.panel.badges.pending")}><PowerCurveSection {...sensitivityProps} /></Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.sequentialDesign")} badge={t("results.panel.looksCount", { count: displayedAnalysis?.calculations.sequential_boundaries?.length ?? 0 })}><SequentialDesignSection /></Accordion>
        {showBayesianPosterior ? <Accordion mountOnOpen title={t("results.panel.accordion.bayesianPosterior")} badge={displayedAnalysis?.calculations.bayesian_credibility != null ? t("results.panel.credibilityInterval", { percent: formatSensitivityNumber(displayedAnalysis.calculations.bayesian_credibility, "percent") }) : t("results.panel.badges.planning")}><BayesianSection /></Accordion> : null}
        <Accordion title={t("results.panel.accordion.bandit")} badge={t("results.panel.badges.planning")}><BanditSection key={postHoc.revision} displayedAnalysis={displayedAnalysis} /></Accordion>
        <Accordion title={t("results.panel.accordion.riskAssessment")} badge={t("results.panel.itemsCount", { count: riskItemsCount })}><RisksSection /></Accordion>
        <Accordion title={t("results.panel.accordion.warningsAndRisks")} badge={t("results.panel.warningsCount", { count: warnings.length })} badgeColor={warningBadgeColor} defaultOpen={warnings.length > 0}><WarningsSection /></Accordion>
      </>
    ),
    posthoc: (
      <>
        <Accordion title={t("results.panel.accordion.observedResults")} {...resultBadge(postHoc.observed, t("results.panel.badges.postTest"))} defaultOpen>
          <ObservedResultsSection onResultsAnalysisChange={postHoc.setObservedResult} />
        </Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.ratioResults")} {...resultBadge(postHoc.ratio, t("results.panel.badges.manual"))}>
          <Suspense fallback={loadingResults}>
            <RatioResultsSection key={postHoc.revision} onResultsAnalysisChange={postHoc.setRatioResult} />
          </Suspense>
        </Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.categoricalResults")} badge={t("results.panel.badges.manual")}><Suspense fallback={loadingResults}><CategoricalResultsSection key={postHoc.revision} /></Suspense></Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.pairedResults")} badge={t("results.panel.badges.manual")}><Suspense fallback={loadingResults}><PairedResultsSection key={postHoc.revision} /></Suspense></Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.omnibusResults")} badge={t("results.panel.badges.manual")}><Suspense fallback={loadingResults}><OmnibusResultsSection key={postHoc.revision} /></Suspense></Accordion>
        <Accordion mountOnOpen title={t("results.panel.accordion.survivalResults")} badge={t("results.panel.badges.manual")}><Suspense fallback={loadingResults}><SurvivalResultsSection key={postHoc.revision} /></Suspense></Accordion>
        <Accordion title={t("results.panel.accordion.srmCheck")} badge={t("results.panel.badges.manual")}><SrmCheckSection key={postHoc.revision} /></Accordion>
        <Accordion title={t("results.panel.accordion.multipleTesting")} badge={t("results.panel.badges.manual")}><MultipleTestingSection key={postHoc.revision} /></Accordion>
      </>
    ),
    execution: (
      <>
        <Accordion title={t("results.panel.accordion.assignment")} badge={t("results.panel.badges.execution")}><AssignmentSection /></Accordion>
        <Accordion title={t("results.panel.accordion.liveStats")} badge={t("results.panel.badges.execution")}><LiveStatsSection probing={probingLiveStats} /></Accordion>
      </>
    ),
    decision: (
      <>
        <Accordion key={`decision-${hasLiveData}`} title={t("results.panel.accordion.decision")} badge={t("results.panel.badges.execution")} defaultOpen={hasLiveData}><DecisionReadoutSection probing={probingLiveStats} /></Accordion>
        <Accordion title={t("results.panel.accordion.aiRecommendations")} badge={displayedAnalysis?.advice.available ? t("results.panel.badges.available") : t("results.panel.badges.offline")}><AiAdviceSection /></Accordion>
      </>
    )
  };

  return (
    <>
      {project.selectedHistoryRun ? <div className={`${styles["result-block"]} ${styles["results-enter"]}`}><span className="pill">{t("results.panel.savedSnapshot")}</span><h3>{t("results.panel.viewingHistoricalAnalysis")}</h3><p className="muted">{t("results.panel.openedSnapshotFrom", { timestamp: formatLocalizedTimestamp(project.selectedHistoryRun.created_at) })}{analysis.results.report ? ` ${t("results.panel.currentResultsAvailable")}` : ""}</p><div className="actions"><button className="btn ghost" onClick={() => { if (project.clearHistoryRunSelection()) { analysis.clearFeedback(); analysis.showStatus(analysis.results.report ? t("results.panel.returnedToCurrentAnalysis") : t("results.panel.closedSnapshotPreview"), "info"); } }}>{analysis.results.report ? t("results.panel.showCurrentAnalysis") : t("results.panel.closeSnapshotView")}</button></div></div> : null}
      {analysis.isAnalyzing && !project.projectComparison && !project.projectMultiComparison ? <div className={`${styles["result-block"]} ${styles["results-enter"]}`}><span className="pill">{t("results.panel.analysisInProgress")}</span><h3>{t("results.panel.preparingDeterministicResults")}</h3><p className="muted">{t("results.panel.updatingSections")}</p><ResultsSkeleton /></div> : null}
      {displayedAnalysis?.report && !analysis.isAnalyzing ? <div className={`${styles.results} ${styles["results-enter"]}`}>
        <Accordion title={t("results.panel.accordion.comparison")} badge={project.projectComparison || project.projectMultiComparison ? t("results.panel.badges.loaded") : t("results.panel.badges.sidebar")} defaultOpen={Boolean(project.projectComparison || project.projectMultiComparison)}><ComparisonSection /></Accordion>
        <nav className={styles.toc} aria-label={t("results.panel.stages.tocLabel")}>
          <span className={styles["toc-heading"]}>{t("results.panel.stages.tocHeading")}</span>
          {stageOrder.map((key) => (
            <a key={key} className={styles["toc-link"]} href={`#stage-${key}`}>{t(`results.panel.stages.${key}.title`)}</a>
          ))}
        </nav>
        {stageOrder.map((key) => (
          <section key={key} id={`stage-${key}`} data-stage={key} className={styles.stage} aria-labelledby={`stage-${key}-heading`}>
            <header className={styles["stage-header"]}>
              <span className={styles["stage-index"]} aria-hidden="true">{STAGE_ORDINAL[key]}</span>
              <span className={styles["stage-heading-group"]}>
                <h3 id={`stage-${key}-heading`} className={styles["stage-title"]}>{t(`results.panel.stages.${key}.title`)}</h3>
                <span className={styles["stage-caption"]}>{t(`results.panel.stages.${key}.caption`)}</span>
              </span>
            </header>
            <div className={styles["stage-body"]}>{stageContent[key]}</div>
          </section>
        ))}
      </div> : null}
      {!displayedAnalysis?.report && !analysis.isAnalyzing && !project.projectComparison && !project.projectMultiComparison ? <div className="status">{t("results.panel.noAnalysisYet")}</div> : null}
      {analysis.statusMessage ? <div className="status">{analysis.formatStatus?.() ?? analysis.statusMessage}</div> : null}
      {error ? <div className="error">{error}</div> : null}
    </>
  );
}
