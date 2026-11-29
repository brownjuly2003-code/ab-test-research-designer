import { describe, expect, it } from "vitest";
import { buildSensitivityPayload, resolveCurrentMde, resolveMetricType } from "../sensitivityShared";
import { buildAnalysisResult } from "./resultsTestUtils";

describe("resolveMetricType", () => {
  it("keeps binary as binary", () => {
    expect(resolveMetricType("binary")).toBe("binary");
  });

  it("keeps continuous as continuous", () => {
    expect(resolveMetricType("continuous")).toBe("continuous");
  });

  it("groups ratio with continuous, not binary", () => {
    expect(resolveMetricType("ratio")).toBe("continuous");
  });
});

describe("resolveCurrentMde", () => {
  it("uses the absolute MDE for a ratio analysis, like continuous", () => {
    const analysis = buildAnalysisResult({ metricType: "ratio" });
    expect(resolveCurrentMde(analysis)).toBe(analysis.calculations.calculation_summary.mde_absolute);
  });
});

describe("buildSensitivityPayload", () => {
  it("builds a ratio request from the matching draft metrics", () => {
    const analysis = buildAnalysisResult({ metricType: "ratio" });

    const payload = buildSensitivityPayload(analysis, { metric_type: "ratio", std_dev: 12.5 });

    expect(payload).toMatchObject({
      metric_type: "ratio",
      baseline_mean: analysis.calculations.calculation_summary.baseline_value,
      std_dev: 12.5
    });
  });

  it("returns null when the draft and analysis metric types differ", () => {
    const analysis = buildAnalysisResult({ metricType: "ratio" });

    expect(buildSensitivityPayload(analysis, { metric_type: "continuous", std_dev: 12.5 })).toBeNull();
  });

  it("returns null when the ratio draft has no std_dev yet", () => {
    const analysis = buildAnalysisResult({ metricType: "ratio" });

    expect(buildSensitivityPayload(analysis, { metric_type: "ratio", std_dev: "" })).toBeNull();
  });
});
