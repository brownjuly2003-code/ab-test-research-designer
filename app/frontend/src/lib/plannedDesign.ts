import type { CalculationResponse } from "./types";

export type PlannedDesignSize = {
  sequential: boolean;
  sampleSizePerVariant: number;
  totalSampleSize: number;
  estimatedDurationDays: number;
  /** Whole clusters per variant that size needs in a cluster-randomized design. */
  clustersPerVariant: number | null;
};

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
      fixedClusters != null && clusterSize ? Math.ceil(sequentialSampleSize / clusterSize) : fixedClusters
  };
}
