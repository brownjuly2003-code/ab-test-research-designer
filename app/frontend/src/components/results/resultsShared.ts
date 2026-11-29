import { formatLocalizedTimestamp } from "../../lib/formatDate";
import type { DecisionReadoutResponse, LiveStatsResponse } from "../../lib/api";
import { apiUrl, type AnalysisResponsePayload } from "../../lib/experiment";
import { hasDecisionFields, hasLiveStatsFields } from "./experimentResultValidation";

const apiSessionTokenStorageKey = "ab-test-research-designer:api-token:v1";

export function getDisplayedAnalysis(
  selectedHistoryAnalysis: AnalysisResponsePayload | null,
  analysisResult: AnalysisResponsePayload | null
) {
  return selectedHistoryAnalysis ?? analysisResult;
}

export function buildApiRequestHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json"
  };

  if (typeof document !== "undefined") {
    const language = document.documentElement.lang?.trim();
    if (language) {
      headers["Accept-Language"] = language;
    }
  }

  if (typeof window === "undefined") {
    return headers;
  }

  const token = window.sessionStorage.getItem(apiSessionTokenStorageKey)?.trim();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  return headers;
}

type ExperimentResults = {
  decision: DecisionReadoutResponse;
  "live-stats": LiveStatsResponse;
};

const hasResultFields = { decision: hasDecisionFields, "live-stats": hasLiveStatsFields };

export async function fetchExperimentResult<K extends keyof ExperimentResults>(
  experimentId: string,
  endpoint: K,
  unavailableMessage: string
): Promise<ExperimentResults[K]> {
  const response = await fetch(apiUrl(`/api/v1/experiments/${encodeURIComponent(experimentId)}/${endpoint}`), {
    method: "GET",
    headers: buildApiRequestHeaders()
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : unavailableMessage);
  }
  if (body?.experiment_id !== experimentId || !hasResultFields[endpoint](body)) {
    throw new Error(unavailableMessage);
  }
  return body;
}

export function formatResultTimestamp(timestamp: string): string {
  return formatLocalizedTimestamp(timestamp);
}

export function formatDelta(value: number, suffix = ""): string {
  const prefix = value > 0 ? "+" : "";
  return `${prefix}${value}${suffix}`;
}

export function formatSampleProgress(fraction: number | null | undefined): string {
  if (fraction == null) return "—";
  const percent = (fraction * 100).toFixed(2);
  // A rounded whole percent can make an early read look eligible or complete.
  const belowWholePercent = percent.endsWith(".00") && fraction < Number(percent) / 100;
  return `${belowWholePercent ? "<" : ""}${percent}%`;
}

// Use a bound when rounding would turn an interior probability into 0% or 100%.
export function formatCappedProbabilityPercent(
  fraction: number | null | undefined,
  notation: "value" | "comparison" = "value"
): string {
  if (fraction == null) {
    return "—";
  }
  const percent = (fraction * 100).toFixed(2);
  const space = notation === "comparison" ? " " : "";
  if (fraction > 0 && percent === "0.00") {
    return `<${space}0.01%`;
  }
  if (fraction < 1 && percent === "100.00") {
    return `>${space}99.9%`;
  }
  return notation === "comparison" ? `= ${percent}%` : `${percent}%`;
}
