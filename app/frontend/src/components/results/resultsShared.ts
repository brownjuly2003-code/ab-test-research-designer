import i18n from "../../i18n";
import { formatLocalizedTimestamp } from "../../lib/formatDate";
import type { DecisionReadoutResponse, LiveStatsResponse } from "../../lib/api";
import { ApiFallbackError, apiJsonRequest, buildApiRequestHeaders } from "../../lib/api/client";
import type { AnalysisResponsePayload } from "../../lib/experiment";
import { formatPValue } from "../../lib/formatNumber";
import { hasDecisionFields, hasLiveStatsFields } from "./experimentResultValidation";

export { buildApiRequestHeaders };

export function getDisplayedAnalysis(
  selectedHistoryAnalysis: AnalysisResponsePayload | null,
  analysisResult: AnalysisResponsePayload | null
) {
  return selectedHistoryAnalysis ?? analysisResult;
}

export type ExperimentResults = {
  decision: DecisionReadoutResponse;
  "live-stats": LiveStatsResponse;
};

const hasResultFields = { decision: hasDecisionFields, "live-stats": hasLiveStatsFields };

export function requestExperimentResult<K extends keyof ExperimentResults>(
  experimentId: string,
  endpoint: K,
  signal?: AbortSignal,
  errorFallback = ""
) {
  return apiJsonRequest<ExperimentResults[K]>(`/api/v1/experiments/${encodeURIComponent(experimentId)}/${endpoint}`, {
    signal, errorFallback
  });
}

export async function fetchExperimentResult<K extends keyof ExperimentResults>(
  experimentId: string,
  endpoint: K,
  unavailableMessage: string,
  signal?: AbortSignal
): Promise<ExperimentResults[K]> {
  const body = await requestExperimentResult(experimentId, endpoint, signal, unavailableMessage);
  if (body?.experiment_id !== experimentId || !hasResultFields[endpoint](body)) {
    throw new ApiFallbackError(unavailableMessage);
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

// Localize the chosen digits without rounding again or moving a bound across a decision threshold.
export function decimalLabel(value: string): string {
  return value.replace(".", () => new Intl.NumberFormat(i18n.resolvedLanguage, { numberingSystem: "latn" })
    .formatToParts(0.1).find(part => part.type === "decimal")!.value);
}

export function percentLabel(percent: string): string {
  return new Intl.NumberFormat(i18n.resolvedLanguage, { style: "percent", numberingSystem: "latn" })
    .format(0).replace("0", decimalLabel(percent));
}

export function comparisonPValue(value?: number | null, alpha?: number | null): string {
  return decimalLabel(formatPValue(value, "comparison", alpha));
}

export function formatSampleProgress(fraction: number | null | undefined): string {
  if (fraction == null) return "—";
  const percent = (fraction * 100).toFixed(2);
  if (fraction > 0 && percent === "0.00") return `<${percentLabel("0.01")}`;
  // A rounded whole percent can make an early read look eligible or complete.
  const belowWholePercent = percent.endsWith(".00") && fraction < Number(percent) / 100;
  return `${belowWholePercent ? "<" : ""}${percentLabel(percent)}`;
}

// Use a bound when rounding would turn an interior probability into 0% or 100%.
export function formatCappedProbabilityPercent(
  fraction: number | null | undefined,
  notation: "value" | "comparison" = "value"
): string {
  if (fraction == null) {
    return "—";
  }
  const rounded = (fraction * 100).toFixed(2);
  const displayed = Number(rounded) / 100;
  let percent = rounded;
  let sign = notation === "comparison" ? "=" : "";
  if (fraction > 0 && rounded === "0.00") {
    percent = "0.01";
    sign = "<";
  } else if (fraction < 1 && rounded === "100.00") {
    percent = "99.9";
    sign = ">";
  } else if (rounded.endsWith(".00") && fraction !== displayed) {
    // An estimate on either side of a whole-percent cutoff can round to it.
    sign = fraction < displayed ? "<" : ">";
  }
  return `${sign}${notation === "comparison" ? " " : ""}${percentLabel(percent)}`;
}
