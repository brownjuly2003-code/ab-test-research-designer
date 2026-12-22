import { trafficShares } from "./formatNumber";
import type { CalculationsSection } from "./generated/api-contract";
import type { CalculationResponse } from "./types";

export type PlannedDesignSize = {
  sequential: boolean;
  sampleSizePerVariant: number;
  totalSampleSize: number;
  estimatedDurationDays: number;
  /** Whole clusters per variant that size needs in a cluster-randomized design. */
  clustersPerVariant: number | null;
};

export function sampleSizeBasis(
  calculations: CalculationResponse,
  trafficSplit?: readonly number[],
  reportCalculations?: Pick<CalculationsSection, "planned_test" | "design_effect" | "clusters_per_variant"> | null,
  variantCount?: number
): "perVariant" | "average" | "unknown" {
  const shares = trafficShares(trafficSplit, variantCount);
  if (!shares.length) return "unknown";
  const unequalSplit = shares.some(share => share !== shares[0]);
  const designEffect = calculations.design_effect ?? reportCalculations?.design_effect;
  const clustersPerVariant = calculations.clusters_per_variant ?? reportCalculations?.clusters_per_variant;
  if (!unequalSplit || designEffect != null || clustersPerVariant != null) {
    return "perVariant";
  }
  const method = calculations.calculation_summary?.planned_test ?? reportCalculations?.planned_test;
  if (method === "z_test") return "average";
  if (["fisher_exact", "mann_whitney", "poisson_rate", "tost"].includes(method ?? "")) return "perVariant";
  return "unknown";
}

function wholeClusters(sample: number, size: number): number {
  if (!Number.isSafeInteger(sample) || !Number.isFinite(size) || size < 1 || Number.isInteger(size)) {
    return Math.ceil(sample / size);
  }
  // Keep the decimal cluster size through the ceiling, as in planned_design_size.
  // For example, 21 / 1.4 in floating point is just above 15.
  const [whole, fraction] = String(size).split(".");
  const divisor = BigInt(whole + fraction);
  const scaled = BigInt(sample) * 10n ** BigInt(fraction.length);
  return Number((scaled + divisor - 1n) / divisor);
}

/**
 * The size and duration the experiment is planned for. `results` is always the
 * fixed-horizon design; with interim looks the plan is the sequential maximum,
 * the size live monitoring places its looks on. Analyses saved before the
 * sequential total and duration existed keep their fixed-horizon numbers, so the
 * values always describe one design (mirrors `planned_design_size` in the
 * backend).
 */
export function plannedDesignSize(calculations: CalculationResponse): PlannedDesignSize {
  const { results } = calculations;
  const sequentialSampleSize = calculations.sequential_adjusted_sample_size;
  const sequentialTotal = calculations.sequential_total_sample_size;
  const sequentialDuration = calculations.sequential_duration_days;
  const fixedClusters = calculations.clusters_per_variant ?? null;

  if (sequentialSampleSize == null || sequentialTotal == null || sequentialDuration == null) {
    return {
      sequential: false,
      sampleSizePerVariant: results.sample_size_per_variant,
      totalSampleSize: results.total_sample_size,
      estimatedDurationDays: results.estimated_duration_days,
      clustersPerVariant: fixedClusters
    };
  }

  const clusterSize = calculations.avg_cluster_size;

  return {
    sequential: true,
    sampleSizePerVariant: sequentialSampleSize,
    totalSampleSize: sequentialTotal,
    estimatedDurationDays: sequentialDuration,
    clustersPerVariant:
      fixedClusters != null && clusterSize ? wholeClusters(sequentialSampleSize, clusterSize) : fixedClusters
  };
}
