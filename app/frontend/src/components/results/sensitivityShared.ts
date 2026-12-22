import { requestSensitivity } from "../../lib/api";
import type { AnalysisResponsePayload, MetricsDraftSection } from "../../lib/experiment";
import { trafficShares } from "../../lib/formatNumber";
import type { SensitivityRequest, SensitivityResponse } from "../../lib/generated/api-contract";

const defaultMdeValues = [0.1, 0.5, 1, 2, 5];
const defaultPowerValues = [0.7, 0.8, 0.9, 0.95];

// Sensitivity charts display binary and count MDEs as relative percentages.
export function resolveMetricType(metricType: string): "binary" | "continuous" {
  return metricType === "binary" || metricType === "count" ? "binary" : "continuous";
}

// Trims binary floating-point noise (e.g. 0.0021000000000000003 -> 0.0021) and caps display to six
// significant figures so a calc-summary value never spills a 12-digit tail (0.0333333333333 ->
// "0.0333333"); the inputs it shows (baseline value, absolute MDE) never need more than that.
export function formatStatNumber(value: number): string {
  if (!Number.isFinite(value)) {
    return String(value);
  }
  return String(Number(value.toPrecision(6)));
}

export function resolveCurrentMde(analysis: AnalysisResponsePayload): number {
  const summary = analysis.calculations.calculation_summary;
  return resolveMetricType(summary.metric_type) === "continuous" ? summary.mde_absolute : summary.mde_pct;
}

function buildSensitivityScale(defaultValues: number[], currentValue: number, limit: number): number[] {
  // Replace a nearby default while retaining every digit of the analyzed design.
  const roundedCurrent = Number(currentValue.toFixed(4));
  const nearest = defaultValues
    .filter((value) => value !== roundedCurrent)
    .sort((left, right) => {
      const distance = Math.abs(left - currentValue) - Math.abs(right - currentValue);
      return distance !== 0 ? distance : left - right;
    });
  return [currentValue, ...nearest.slice(0, limit - 1)].sort((left, right) => left - right);
}

export function buildSensitivityPayload(
  analysis: AnalysisResponsePayload,
  draftMetrics?: Pick<MetricsDraftSection, "metric_type" | "std_dev"> & Partial<Pick<MetricsDraftSection, "exposure_per_user">>
): SensitivityRequest | null {
  const { calculation_summary: summary, results, avg_cluster_size, icc } = analysis.calculations;
  const design = analysis.report.experiment_design;
  const reportCalculations = analysis.report.calculations;
  const trafficSplit = design?.traffic_split ?? [];
  const variants = design?.variants?.length ?? trafficSplit.length;
  const randomizationUnit = design?.randomization_unit;
  const plannedTest = summary.planned_test ?? reportCalculations?.planned_test;
  const hasClusterSizing = analysis.calculations.design_effect != null || reportCalculations?.design_effect != null ||
    analysis.calculations.clusters_per_variant != null || reportCalculations?.clusters_per_variant != null;
  const hasClusterInputs = avg_cluster_size != null && icc != null;

  if (variants < 2 || !trafficShares(trafficSplit, variants).length) return null;
  if (hasClusterSizing && (randomizationUnit !== "cluster" || !hasClusterInputs)) return null;
  if (plannedTest === "tost" && summary.equivalence_margin_pct == null) return null;

  // Only binary plans have all metric inputs in the saved analysis response.
  if (!draftMetrics) {
    if (summary.metric_type !== "binary" || (plannedTest !== "fisher_exact" && plannedTest !== "z_test")) return null;
    if (!randomizationUnit || (randomizationUnit === "cluster" && !hasClusterInputs)) return null;
    const trafficFraction = (1 - (results.holdout_fraction ?? 0)) / (results.mutually_exclusive_experiments ?? 1);
    if (results.allocated_daily_traffic != null &&
        results.allocated_daily_traffic !== results.effective_daily_traffic * trafficFraction) return null;
  }

  const defaults = summary.metric_type === "binary"
    ? defaultMdeValues.filter((mde) => summary.baseline_value + summary.baseline_value * (mde / 100) < 1)
    : defaultMdeValues;
  const common = {
    variants,
    alpha: summary.alpha,
    daily_traffic: results.effective_daily_traffic,
    audience_share: 1,
    traffic_split: trafficSplit,
    planned_test: plannedTest,
    equivalence_margin_pct: summary.equivalence_margin_pct,
    randomization_unit: randomizationUnit,
    avg_cluster_size,
    icc,
    holdout_fraction: results.holdout_fraction,
    mutually_exclusive_experiments: results.mutually_exclusive_experiments,
    mde_values: buildSensitivityScale(defaults, resolveCurrentMde(analysis), 5),
    power_values: buildSensitivityScale(defaultPowerValues, summary.power, 4)
  };
  if (summary.metric_type === "binary") {
    return { ...common, metric_type: "binary", baseline_rate: summary.baseline_value * 100 };
  }
  if (draftMetrics?.metric_type !== summary.metric_type) return null;
  if (summary.metric_type === "count") {
    return {
      ...common, metric_type: "count", baseline_rate: summary.baseline_value,
      exposure_per_user: draftMetrics.exposure_per_user || null
    };
  }
  if ((summary.metric_type === "continuous" || summary.metric_type === "ratio") && draftMetrics.std_dev !== "") {
    return { ...common, metric_type: summary.metric_type, baseline_mean: summary.baseline_value, std_dev: draftMetrics.std_dev };
  }
  return null;
}

export async function fetchSensitivityData(
  payload: SensitivityRequest,
  signal: AbortSignal
): Promise<SensitivityResponse> {
  const data = await requestSensitivity(payload, { signal });
  // The same response feeds both charts and the standalone HTML report.
  if (!Array.isArray(data?.cells) || !data.cells.length ||
      !data.cells.every(cell =>
        Number.isFinite(cell?.mde) && cell.mde > 0 &&
        Number.isFinite(cell.power) && cell.power > 0 && cell.power < 1 &&
        Number.isInteger(cell.sample_size_per_variant) && cell.sample_size_per_variant > 0 &&
        Number.isFinite(cell.duration_days) && cell.duration_days > 0
      ) ||
      (data.current_mde != null && !Number.isFinite(data.current_mde)) ||
      (data.current_power != null && !Number.isFinite(data.current_power))) {
    throw new Error("Invalid sensitivity data");
  }
  return data;
}
