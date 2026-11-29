import { useState } from "react";

import { t } from "../../i18n";
import type { BanditSimulationRequest, BanditSimulationResponse } from "../../lib/api";
import type { AnalysisResponsePayload } from "../../lib/experiment";
import { isBanditSimulation } from "./experimentResultValidation";
import BanditView from "./internal/BanditView";
import { useResultsRequest } from "./useResultsRequest";

const DEFAULT_HORIZON = "2000";

function toPercentString(fraction: number): string {
  if (!Number.isFinite(fraction)) {
    return "";
  }
  return Number((fraction * 100).toFixed(2)).toString();
}

export default function BanditSection({ displayedAnalysis }: { displayedAnalysis: AnalysisResponsePayload | null }) {
  const variantNames = displayedAnalysis?.report?.experiment_design?.variants.map((variant) => variant.name) ?? [];
  const summary = displayedAnalysis?.calculations?.calculation_summary;
  const metricType = summary?.metric_type ?? "";
  const baselineValue = Number(summary?.baseline_value ?? 0);
  const mdeAbsolute = Number(summary?.mde_absolute ?? 0);
  const unavailable = metricType !== "binary";

  const [armRates, setArmRates] = useState(() => variantNames.map((_name, index) =>
    toPercentString(index === 0 ? baselineValue : Math.min(baselineValue + mdeAbsolute, 0.999))
  ));
  const [horizon, setHorizon] = useState(DEFAULT_HORIZON);
  const { analysis: result, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<BanditSimulationResponse, BanditSimulationRequest>(
    "/api/v1/simulate/bandit", t("results.bandit.serviceUnavailable"), { isAnalysis: isBanditSimulation }
  );

  if (!displayedAnalysis?.report) {
    return null;
  }

  const horizonValue = Number(horizon);
  const canRun =
    !unavailable &&
    variantNames.length >= 2 &&
    armRates.length === variantNames.length &&
    armRates.every((value) => value.trim() !== "" && Number.isFinite(Number(value)) && Number(value) >= 0 && Number(value) <= 100) &&
    Number.isInteger(horizonValue) &&
    horizonValue >= 10 &&
    horizonValue <= 5000;

  return (
    <BanditView
      variantNames={variantNames}
      armRates={armRates}
      onChangeRate={(index, value) => {
        resetAnalysis();
        const next = [...armRates];
        next[index] = value;
        setArmRates(next);
      }}
      horizon={horizon}
      onChangeHorizon={(value) => {
        resetAnalysis();
        setHorizon(value);
      }}
      onRun={() => {
        if (canRun) void submitAnalysis({ arm_rates: armRates.map(value => Number(value) / 100), horizon: horizonValue });
      }}
      canRun={canRun}
      loading={loading}
      error={error}
      result={loading ? null : result}
      unavailable={unavailable}
    />
  );
}
