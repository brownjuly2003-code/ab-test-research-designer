import { useState } from "react";

import { t } from "../../i18n";
import type { SrmCheckRequest, SrmCheckResponse } from "../../lib/api";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import { isSrmCheckResult } from "./experimentResultValidation";
import SrmCheckView from "./internal/SrmCheckView";
import { getDisplayedAnalysis } from "./resultsShared";
import { useResultsRequest } from "./useResultsRequest";

export default function SrmCheckSection() {
  const analysisResult = useAnalysisStore((state) => state.analysisResult);
  const historyRun = useProjectStore((state) => state.selectedHistoryRun);
  const design = getDisplayedAnalysis(historyRun?.analysis ?? null, analysisResult)?.report?.experiment_design;
  if (!design) return null;

  const variantNames = design.variants.map(variant => variant.name);
  const trafficSplit = design.traffic_split ?? [];
  return <SrmCheckForm key={JSON.stringify([historyRun?.id, variantNames, trafficSplit])} variantNames={variantNames} trafficSplit={trafficSplit} />;
}

function SrmCheckForm({ variantNames, trafficSplit }: { variantNames: string[]; trafficSplit: number[] }) {
  const [srmCounts, setSrmCounts] = useState(() => variantNames.map(() => ""));
  const { analysis, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<SrmCheckResponse, SrmCheckRequest>(
    "/api/v1/srm-check", t("results.srmCheck.serviceUnavailable"), { isAnalysis: isSrmCheckResult }
  );
  const trafficSplitTotal = trafficSplit.reduce((total, value) => total + value, 0);
  const expectedFractions = trafficSplit.map(value => value / trafficSplitTotal);
  const counts = srmCounts.map(value => value.trim() === "" ? NaN : Number(value));
  const canRunSrm =
    variantNames.length > 1 &&
    trafficSplitTotal > 0 && expectedFractions.length === counts.length &&
    expectedFractions.every(value => Number.isFinite(value) && value > 0) &&
    counts.every(count => Number.isSafeInteger(count) && count >= 0) && counts.some(count => count > 0);

  function changeCount(index: number, value: string) {
    resetAnalysis();
    setSrmCounts(current => current.map((count, position) => position === index ? value : count));
  }

  function runSrmCheck() {
    if (canRunSrm) void submitAnalysis({ observed_counts: counts, expected_fractions: expectedFractions });
  }

  return (
    <SrmCheckView
      variantNames={variantNames} srmCounts={srmCounts} onChangeCount={changeCount}
      onRun={runSrmCheck} canRunSrm={canRunSrm} srmLoading={loading}
      srmError={error} srmResult={loading ? null : analysis}
    />
  );
}
