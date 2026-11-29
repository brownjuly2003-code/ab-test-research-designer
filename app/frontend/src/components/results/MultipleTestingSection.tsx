import { useRef, useState } from "react";

import { t } from "../../i18n";
import type { MultipleTestingRequest, MultipleTestingResponse } from "../../lib/api";
import { isMultipleTestingResult } from "./experimentResultValidation";
import MultipleTestingView, { type MetricRow } from "./internal/MultipleTestingView";
import { useResultsRequest } from "./useResultsRequest";

// Match the MultipleTestingRequest and MetricPValue limits in the API schema.
const MAX_METRICS = 100;
const MAX_NAME_LENGTH = 200;

function emptyMetric(id: number): MetricRow {
  return { id, label: "", pValue: "" };
}

export default function MultipleTestingSection() {
  const [metrics, setMetrics] = useState<MetricRow[]>(() => Array.from({ length: 3 }, (_, id) => emptyMetric(id)));
  const nextMetricId = useRef(metrics.length);
  const [method, setMethod] = useState<"bh" | "holm">("bh");
  const [level, setLevel] = useState("0.05");
  const { analysis, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<MultipleTestingResponse, Required<MultipleTestingRequest>>(
    "/api/v1/multiple-testing", t("results.multipleTesting.serviceUnavailable"), { isAnalysis: isMultipleTestingResult }
  );

  const enteredMetrics: MultipleTestingRequest["metrics"] = [];
  const fieldErrors = new Map<string, string>();
  for (const [index, metric] of metrics.entries()) {
    const label = metric.label.trim();
    if (!label && metric.pValue === "") continue;

    const row = index + 1;
    if (!label) {
      fieldErrors.set(`mt-label-${index}`, t("results.multipleTesting.missingName", { row }));
    } else if (Array.from(label).length > MAX_NAME_LENGTH) {
      // The API counts Unicode code points, including astral characters such as emoji.
      fieldErrors.set(`mt-label-${index}`, t("results.multipleTesting.nameTooLong", { row, limit: MAX_NAME_LENGTH }));
    }
    const pValue = metric.pValue ? Number(metric.pValue) : NaN;
    if (!(pValue >= 0 && pValue <= 1)) {
      fieldErrors.set(`mt-pvalue-${index}`, t("results.multipleTesting.invalidPValue", { row }));
    }
    enteredMetrics.push({ label, p_value: pValue });
  }
  const levelValue = Number(level);
  if (!(levelValue > 0 && levelValue < 1)) {
    fieldErrors.set("mt-level", t("results.multipleTesting.invalidLevel"));
  }
  const canRun = enteredMetrics.length > 0 && fieldErrors.size === 0;

  function updateMetric(index: number, change: Partial<Pick<MetricRow, "label" | "pValue">>): void {
    resetAnalysis();
    setMetrics((current) => current.map((metric, position) => (position === index ? { ...metric, ...change } : metric)));
  }

  function addMetric(): void {
    resetAnalysis();
    const metric = emptyMetric(nextMetricId.current++);
    setMetrics((current) => current.length >= MAX_METRICS ? current : [...current, metric]);
  }

  function removeMetric(index: number): void {
    resetAnalysis();
    setMetrics((current) => (current.length <= 1 ? current : current.filter((_, position) => position !== index)));
  }

  function runCorrection() {
    if (canRun) void submitAnalysis({ metrics: enteredMetrics, level: levelValue, method });
  }

  return (
    <MultipleTestingView
      metrics={metrics}
      maxMetrics={MAX_METRICS}
      fieldErrors={fieldErrors}
      method={method}
      level={level}
      onChangeMetric={updateMetric}
      onAddMetric={addMetric}
      onRemoveMetric={removeMetric}
      onChangeMethod={value => { resetAnalysis(); setMethod(value); }}
      onChangeLevel={value => { resetAnalysis(); setLevel(value); }}
      onRun={runCorrection}
      canRun={canRun}
      loading={loading}
      error={error}
      result={loading ? null : analysis}
    />
  );
}
