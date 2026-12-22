import { useEffect, useRef, useState } from "react";

import { useRetryMessage } from "../../hooks/useRetryMessage";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import { fetchExperimentResult, getDisplayedAnalysis, type ExperimentResults } from "./resultsShared";
import { resultRequestError, useResultErrorMessage } from "./useResultsRequest";

export function useDisplayedExperiment() {
  const analysis = useAnalysisStore(state => state.analysisResult);
  const resultsProjectId = useAnalysisStore(state => state.resultsProjectId);
  const selected = useProjectStore(state => state.selectedHistoryRun);
  const activeProjectId = useProjectStore(state => state.activeProjectId);
  const report = getDisplayedAnalysis(selected?.analysis ?? null, analysis)?.report;
  if (!report) return null;
  return {
    experimentId: selected?.project_id ?? resultsProjectId ?? activeProjectId,
    variantNames: report.experiment_design?.variants.map(variant => variant.name) ?? []
  };
}

export function useExperimentResult<K extends keyof ExperimentResults>(
  experimentId: string | null, endpoint: K, unavailable: string, probing: boolean
) {
  const [result, setResult] = useState<ExperimentResults[K] | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<Error | "">("");
  const error = useResultErrorMessage(failure, unavailable);
  const wait = useRetryMessage(useAnalysisStore(state => state.resultRetry[endpoint]));
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function refresh() {
    if (!experimentId || probing || wait || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setFailure("");
    try {
      setResult(await fetchExperimentResult(experimentId, endpoint, unavailable, controller.signal));
    } catch (requestError) {
      if (controller.signal.aborted) return;
      setResult(null);
      if (!useAnalysisStore.getState().deferResult(endpoint, requestError)) {
        setFailure(resultRequestError(requestError, unavailable));
      }
    } finally {
      request.current = null;
      setLoading(false);
    }
  }

  return { result, loading, error, wait, refresh, disabled: loading || probing || !!wait };
}
