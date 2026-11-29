import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiConnectionError, ApiFallbackError, apiJsonRequest } from "../../lib/api/client";

export function useResultsRequest<T, TRequest = unknown>(
  path: string,
  unavailableMessage: string,
  { isAnalysis, onAnalysisChange }: {
    isAnalysis?: (value: unknown, body: TRequest) => value is T;
    onAnalysisChange?: (analysis: T | null) => void;
  } = {}
) {
  const { t } = useTranslation();
  const request = useRef<AbortController | null>(null);
  const [state, setState] = useState<{ analysis: T | null; loading: boolean; error: string | Error }>({
    analysis: null, loading: false, error: ""
  });

  useEffect(() => () => request.current?.abort(), []);

  function resetAnalysis(error = "") {
    request.current?.abort();
    request.current = null;
    setState({ analysis: null, loading: false, error });
    onAnalysisChange?.(null);
  }

  async function submitAnalysis(body: TRequest) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setState(current => ({ ...current, loading: true, error: "" }));

    let analysis: T | null = null;
    let error: string | Error = "";
    try {
      const result = await apiJsonRequest<T>(path, {
        method: "POST", body, signal: controller.signal, errorFallback: unavailableMessage
      });
      if (isAnalysis && !isAnalysis(result, body)) throw new ApiFallbackError(unavailableMessage);
      analysis = result;
    } catch (caught) {
      error = caught instanceof Error && !(caught instanceof SyntaxError) ? caught : new ApiFallbackError(unavailableMessage);
    }
    if (controller.signal.aborted) return;
    request.current = null;
    setState({ analysis, loading: false, error });
    onAnalysisChange?.(analysis);
  }

  let message = state.error;
  if (message instanceof ApiConnectionError) message = t("results.connectionError");
  else if (message instanceof ApiFallbackError) message = message.formatMessage(unavailableMessage);
  else if (message instanceof Error) message = message.message;
  return { ...state, error: message, resetAnalysis, submitAnalysis };
}
