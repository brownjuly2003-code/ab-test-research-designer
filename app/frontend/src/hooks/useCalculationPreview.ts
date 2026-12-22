import { useEffect, useState } from "react";

import { requestCalculation } from "../lib/api";
import {
  buildCalculationPayload,
  metricPlanningIssues,
  planningParameterIssues,
  trafficPlanningIssues,
  type CalculationRequestPayload,
  type CalculationResponse,
  type FullPayload
} from "../lib/experiment";

type PreviewState = {
  result: CalculationResponse | null;
  trafficSplit?: number[];
  isLoading: boolean;
  error: string | null;
};

const emptyPreviewState: PreviewState = {
  result: null,
  isLoading: false,
  error: null
};

export function useCalculationPreview(draft: FullPayload, enabled: boolean): PreviewState {
  const [state, setState] = useState<PreviewState>(emptyPreviewState);
  // Use the JSON sent to the calculator so edits to unrelated fields don't restart it.
  const requestBody = enabled && canCompute(draft) ? JSON.stringify(buildCalculationPayload(draft)) : null;

  useEffect(() => {
    if (requestBody === null) {
      setState(emptyPreviewState);
      return;
    }

    const controller = new AbortController();
    setState((current) => ({
      ...current,
      isLoading: true,
      error: null
    }));

    const timer = setTimeout(async () => {
      try {
        const payload = JSON.parse(requestBody) as CalculationRequestPayload;
        const result = await requestCalculation(payload, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setState({ result, trafficSplit: payload.traffic_split, isLoading: false, error: null });
        }
      } catch {
        if (!controller.signal.aborted) {
          setState({ result: null, isLoading: false, error: "livePreview.error" });
        }
      }
    }, 300);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [requestBody]);

  return requestBody === null ? emptyPreviewState : state;
}

function canCompute(draft: FullPayload): boolean {
  return trafficPlanningIssues(draft).length === 0 &&
    planningParameterIssues(draft).length === 0 &&
    metricPlanningIssues(draft.metrics).length === 0;
}
