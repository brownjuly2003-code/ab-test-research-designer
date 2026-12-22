import { create } from "zustand";

import {
  type AnalysisResponsePayload,
  type FullPayload,
  type ResultsState,
  validateForm
} from "../lib/experiment";
import { requestAnalysis } from "../lib/api";
import { retryAfterDeadline, type RetryDeadline } from "../lib/api/client";
import { messageText, type ToastMessage, type ToastType } from "../hooks/useToast";
import { t } from "../i18n";

type ResultEndpoint = "live-stats" | "decision";

type AnalysisStoreState = {
  results: ResultsState;
  analysisResult: AnalysisResponsePayload | null;
  analysisAttempted: boolean;
  isAnalyzing: boolean;
  loading: boolean;
  analysisError: string;
  error: string;
  formatError: (() => string) | null;
  statusMessage: string;
  formatStatus: (() => string) | null;
  statusToastType: ToastType | null;
  errorToastType: ToastType | null;
  resultsProjectId: string | null;
  resultsAnalysisRunId: string | null;
  resultRetry: Record<ResultEndpoint, RetryDeadline | null>;
  deferResult: (endpoint: ResultEndpoint, error: unknown) => boolean;
  validationErrors: string[];
  getPersistableAnalysis: (
    currentResult?: AnalysisResponsePayload | null
  ) => AnalysisResponsePayload | null;
  validateDraft: (form: FullPayload) => string[];
  ensureValidForm: (form: FullPayload) => boolean;
  runAnalysis: (form: FullPayload) => Promise<AnalysisResponsePayload | null>;
  clearAnalysis: () => void;
  invalidateResults: () => void;
  clearFeedback: () => void;
  showError: (message: ToastMessage, type?: ToastType) => void;
  showStatus: (message: ToastMessage, type?: ToastType) => void;
  showLoadedProject: (projectName: string) => void;
  linkResultToProject: (projectId: string | null, analysisRunId?: string | null) => void;
};

let abortController: AbortController | null = null;
let statusTimeoutId: number | null = null;
const emptyStatus = { statusMessage: "", formatStatus: null, statusToastType: null };
const emptyError = { analysisError: "", error: "", formatError: null, errorToastType: null };
const emptyFeedback = { ...emptyStatus, ...emptyError };

function resolveErrorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

function toResultsState(
  analysisResult: AnalysisResponsePayload | null
): ResultsState {
  if (analysisResult === null) {
    return {};
  }

  return {
    calculations: analysisResult.calculations,
    report: analysisResult.report,
    advice: analysisResult.advice
  };
}

function clearStatusTimer() {
  if (statusTimeoutId === null || typeof window === "undefined") {
    statusTimeoutId = null;
    return;
  }

  window.clearTimeout(statusTimeoutId);
  statusTimeoutId = null;
}

function scheduleStatusClear(message: string, type: ToastType) {
  clearStatusTimer();

  if (typeof window === "undefined") {
    return;
  }

  statusTimeoutId = window.setTimeout(() => {
    const state = useAnalysisStore.getState();
    if (state.statusMessage !== message || state.statusToastType !== type) {
      return;
    }

    useAnalysisStore.setState(emptyStatus);
    statusTimeoutId = null;
  }, 5000);
}

export const useAnalysisStore = create<AnalysisStoreState>((set, get) => ({
  results: {},
  analysisResult: null,
  analysisAttempted: false,
  isAnalyzing: false,
  loading: false,
  ...emptyFeedback,
  resultsProjectId: null,
  resultsAnalysisRunId: null,
  // Both reads share a client quota across reports. A service outage only delays its own route.
  resultRetry: { "live-stats": null, decision: null },
  deferResult: (endpoint, error) => {
    const deadline = retryAfterDeadline(error);
    if (!deadline) return false;
    const resultRetry = { ...get().resultRetry };
    for (const target of ["live-stats", "decision"] as const) {
      if ((deadline.status === 429 || target === endpoint) && deadline.at > (resultRetry[target]?.at ?? 0)) {
        resultRetry[target] = deadline;
      }
    }
    set({ resultRetry });
    return true;
  },
  validationErrors: [],
  getPersistableAnalysis: (currentResult = get().analysisResult) => {
    if (!currentResult?.calculations || !currentResult.report || !currentResult.advice) {
      return null;
    }

    return {
      calculations: currentResult.calculations,
      report: currentResult.report,
      advice: currentResult.advice
    };
  },
  validateDraft: (form) => {
    const issues = validateForm(form);
    set({ validationErrors: issues });
    return issues;
  },
  ensureValidForm: (form) => {
    const issues = get().validateDraft(form);

    if (issues.length > 0) {
      get().clearFeedback();
      return false;
    }

    return true;
  },
  runAnalysis: async (form) => {
    if (!get().ensureValidForm(form)) {
      return null;
    }

    abortController?.abort();
    const controller = new AbortController();
    abortController = controller;
    clearStatusTimer();

    set({
      analysisAttempted: true,
      isAnalyzing: true,
      loading: true,
      ...emptyFeedback
    });

    try {
      const data = await requestAnalysis(form, { signal: controller.signal });
      if (abortController !== controller) {
        return null;
      }

      set({
        analysisResult: data,
        results: toResultsState(data),
        resultsProjectId: null,
        resultsAnalysisRunId: null,
        validationErrors: []
      });
      return data;
    } catch (error) {
      if (!isAbortError(error) && abortController === controller) {
        const message = resolveErrorMessage(error, "Unexpected request error");
        set({
          ...emptyError,
          analysisError: message,
          error: message
        });
      }
      return null;
    } finally {
      if (abortController === controller) {
        abortController = null;
        set({
          isAnalyzing: false,
          loading: false
        });
      }
    }
  },
  clearAnalysis: () => {
    abortController?.abort();
    abortController = null;
    clearStatusTimer();
    set({
      results: {},
      analysisResult: null,
      analysisAttempted: false,
      isAnalyzing: false,
      loading: false,
      ...emptyFeedback,
      resultsProjectId: null,
      resultsAnalysisRunId: null,
      validationErrors: []
    });
  },
  invalidateResults: () => get().clearAnalysis(),
  clearFeedback: () => {
    clearStatusTimer();
    set(emptyFeedback);
  },
  showError: (content, type = "error") => {
    clearStatusTimer();
    const message = messageText(content);
    set({
      analysisError: message,
      error: message,
      formatError: typeof content === "string" ? null : content,
      errorToastType: type,
      ...emptyStatus
    });
  },
  showLoadedProject: projectName => get().showStatus(() => t("sidebarPanel.status.loadedProjectIntoWizard", { projectName })),
  showStatus: (content, type = "info") => {
    // Keep the original message stable for the timer and toast identity, even when the locale changes.
    const message = messageText(content);
    set({
      ...emptyError,
      statusMessage: message,
      formatStatus: typeof content === "string" ? null : content,
      statusToastType: type
    });
    scheduleStatusClear(message, type);
  },
  linkResultToProject: (projectId, analysisRunId = null) => {
    set({
      resultsProjectId: projectId,
      resultsAnalysisRunId: analysisRunId
    });
  }
}));
