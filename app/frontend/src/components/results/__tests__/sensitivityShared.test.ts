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
  it("retains the exact design values and only proposes attainable binary uplifts", () => {
    const analysis = buildAnalysisResult();
    Object.assign(analysis.calculations.calculation_summary, {
      baseline_value: 0.995, mde_pct: 0.00004, power: 0.800004, planned_test: "fisher_exact"
    });
    Object.assign(analysis.report.experiment_design, { randomization_unit: "cluster", traffic_split: [80, 20] });
    Object.assign(analysis.calculations, { avg_cluster_size: 10, icc: 0.2 });
    Object.assign(analysis.calculations.results, { holdout_fraction: 0.1, mutually_exclusive_experiments: 3 });

    const payload = buildSensitivityPayload(analysis, { metric_type: "binary", std_dev: "" });

    expect(payload).toMatchObject({
      metric_type: "binary", baseline_rate: 99.5, mde_values: [0.00004, 0.1, 0.5],
      power_values: [0.7, 0.800004, 0.9, 0.95], traffic_split: [80, 20], planned_test: "fisher_exact",
      randomization_unit: "cluster", avg_cluster_size: 10, icc: 0.2,
      holdout_fraction: 0.1, mutually_exclusive_experiments: 3
    });
  });

  it("uses rate per exposure and a relative MDE for a count analysis", () => {
    const analysis = buildAnalysisResult({ metricType: "count" });
    Object.assign(analysis.calculations.calculation_summary, {
      baseline_value: 4, mde_absolute: 0.2, mde_pct: 5, planned_test: "poisson_rate"
    });
    const metrics = { metric_type: "count" as const, std_dev: "" as const, exposure_per_user: 3 };
    const payload = buildSensitivityPayload(analysis, metrics);

    expect(payload).toMatchObject({ metric_type: "count", baseline_rate: 4, exposure_per_user: 3 });
    expect(payload?.mde_values).toContain(5);
    expect(resolveCurrentMde(analysis)).toBe(5);
    expect(resolveMetricType("count")).toBe("binary"); // The sensitivity chart labels relative MDEs in percent.
  });

  it("sends the original alpha and variant count for a saved multiple-comparison plan", () => {
    const analysis = buildAnalysisResult();
    Object.assign(analysis.calculations.calculation_summary, {
      alpha: 1.0246913578e-17, adjusted_alpha: 5.123456789e-18, planned_test: "z_test"
    });
    analysis.report.experiment_design.variants.push({ name: "Alternative", description: "" });
    analysis.report.experiment_design.traffic_split = [2, 1, 1];

    expect(buildSensitivityPayload(analysis)).toMatchObject({ alpha: 1.0246913578e-17, variants: 3 });
  });

  it("preserves a TOST method recorded only in the report and its saved equivalence margin", () => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.calculation_summary.planned_test = null;
    analysis.calculations.calculation_summary.equivalence_margin_pct = 4;
    analysis.report.calculations.planned_test = "tost";

    expect(buildSensitivityPayload(analysis, { metric_type: "continuous", std_dev: 8 })).toMatchObject({
      planned_test: "tost", equivalence_margin_pct: 4, std_dev: 8
    });
  });

  it.each([
    ["calculation", { design_effect: 2.8 }],
    ["report", { design_effect: 1 }],
    ["report", { clusters_per_variant: 14 }]
  ] as const)("refuses to size a cluster plan without its original inputs using the %s evidence %o", (source, evidence) => {
    const analysis = buildAnalysisResult();
    const calculation = source === "calculation" ? analysis.calculations : analysis.report.calculations;
    Object.assign(calculation, evidence);
    analysis.report.experiment_design.randomization_unit = "cluster";
    analysis.calculations.avg_cluster_size = 10;

    expect(buildSensitivityPayload(analysis, { metric_type: "binary", std_dev: "" })).toBeNull();
  });

  it("refuses historical sizing when the saved traffic constraints cannot reproduce the allocation", () => {
    const analysis = buildAnalysisResult();
    analysis.report.calculations.planned_test = "fisher_exact";
    Object.assign(analysis.calculations.results, { holdout_fraction: 0.1, allocated_daily_traffic: 1500 });

    expect(buildSensitivityPayload(analysis)).toBeNull();
  });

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
