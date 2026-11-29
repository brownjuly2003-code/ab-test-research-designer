import { describe, expect, it } from "vitest";

import { plannedDesignSize } from "./plannedDesign";
import type { CalculationResponse } from "./types";

function makeCalculations(overrides: Partial<Record<string, unknown>> = {}): CalculationResponse {
  return {
    results: { sample_size_per_variant: 14751, total_sample_size: 29502, estimated_duration_days: 3 },
    sequential_adjusted_sample_size: null,
    sequential_total_sample_size: null,
    sequential_duration_days: null,
    ...overrides
  } as unknown as CalculationResponse;
}

describe("plannedDesignSize", () => {
  it("is the fixed-horizon design without interim looks", () => {
    expect(plannedDesignSize(makeCalculations())).toEqual({
      sequential: false,
      sampleSizePerVariant: 14751,
      totalSampleSize: 29502,
      estimatedDurationDays: 3,
      clustersPerVariant: null
    });
  });

  it("is the sequential maximum with interim looks", () => {
    expect(
      plannedDesignSize(
        makeCalculations({
          sequential_adjusted_sample_size: 15308,
          sequential_total_sample_size: 30616,
          sequential_duration_days: 4
        })
      )
    ).toEqual({
      sequential: true,
      sampleSizePerVariant: 15308,
      totalSampleSize: 30616,
      estimatedDurationDays: 4,
      clustersPerVariant: null
    });
  });

  it("counts the clusters of the plan, not of the fixed-horizon design", () => {
    const cluster = { clusters_per_variant: 440, avg_cluster_size: 100 };

    expect(plannedDesignSize(makeCalculations(cluster)).clustersPerVariant).toBe(440);
    expect(
      plannedDesignSize(
        makeCalculations({
          ...cluster,
          sequential_adjusted_sample_size: 45617,
          sequential_total_sample_size: 91234,
          sequential_duration_days: 13
        })
      ).clustersPerVariant
    ).toBe(457);
  });

  it("keeps one design for an analysis saved before the sequential total and duration existed", () => {
    const planned = plannedDesignSize(makeCalculations({ sequential_adjusted_sample_size: 15308 }));

    expect(planned).toEqual({
      sequential: false,
      sampleSizePerVariant: 14751,
      totalSampleSize: 29502,
      estimatedDurationDays: 3,
      clustersPerVariant: null
    });
  });
});
