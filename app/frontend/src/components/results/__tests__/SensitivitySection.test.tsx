// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SensitivitySection from "../SensitivitySection";
import { flushEffects, renderIntoDocument } from "../../../test/dom";
import {
  buildAnalysisResult,
  defaultSensitivityData,
  resetResultsStores,
  seedResultsStores
} from "./resultsTestUtils";

describe("SensitivitySection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores({
      analysis: buildAnalysisResult({ metricType: "continuous" })
    });
  });

  afterEach(() => {
    resetResultsStores();
  });

  it("renders summary cards, CUPED, bayesian estimates, and sensitivity table", async () => {
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={defaultSensitivityData}
        sensitivityLoading={false}
        sensitivityUnavailableMessage="Unavailable"
        standaloneExporting={false}
        standaloneExportError=""
        canExportSavedReport
        onExportReport={vi.fn()}
        onExportPdf={vi.fn()}
        onExportProjectData={vi.fn()}
        onExportStandalone={vi.fn()}
      />
    );
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("CUPED-adjusted estimate");
      expect(view.container.textContent).toContain("Bayesian estimate");
      expect(view.container.textContent).toContain("Sensitivity table");
      expect(view.container.textContent).toContain("Project history context");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [null, 3, 5.123456789e-18, "Adjusted alpha: 5.123456789e-18"],
    ["run-1", 3, 4.75e-18, "Adjusted alpha: 4.75e-18"],
    ["run-1", 3, undefined, "Adjusted alpha: 5.123456789e-18"],
    ["run-1", 2, 1.0246913578e-17, undefined],
    ["run-1", 0, undefined, undefined]
  ] as const)("shows the alpha values for run %s with %s variants and recorded adjusted alpha %s", async (run, variants, adjustedAlpha, adjustedLabel) => {
    const analysis = buildAnalysisResult();
    Object.assign(analysis.calculations.calculation_summary, {
      alpha: 1.0246913578e-17,
      adjusted_alpha: adjustedAlpha
    });
    Object.assign(analysis.calculations, {
      bonferroni_note: null,
      sequential_adjusted_sample_size: null,
      sequential_boundaries: null
    });
    if (variants === 3) {
      analysis.report.experiment_design.variants.push({ name: "Alternative", description: "" });
      analysis.report.experiment_design.traffic_split = [2, 1, 1];
    } else if (variants === 0) {
      analysis.report.experiment_design.variants = [];
      analysis.report.experiment_design.traffic_split = [];
    }
    seedResultsStores({ analysis, selectedHistoryRunId: run });

    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      const labels = Array.from(view.container.querySelectorAll("li"), (item) => item.textContent);
      expect(labels).toContain("Alpha: 1.0246913578e-17");
      expect(labels.filter((label) => label?.startsWith("Adjusted alpha:"))).toEqual(adjustedLabel ? [adjustedLabel] : []);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [20, 8, 64.00000000000001, "64%", "-60% sample size"],
    [91, 91, 0.01, "0.01%", null],
    [1000, 998, 0.25, "0.25%", "-0.2% sample size"]
  ] as const)("compares the two fixed-horizon sample sizes %i and %i independently of variance", async (
    original, adjusted, reduction, varianceLabel, savings
  ) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.results.sample_size_per_variant = original;
    Object.assign(analysis.calculations, {
      cuped_sample_size_per_variant: adjusted, cuped_variance_reduction_pct: reduction,
      sequential_adjusted_sample_size: original + 1, sequential_total_sample_size: 2 * (original + 1),
      sequential_duration_days: 14, cuped_std: 0.00001199939998499925, cuped_theta: -1e-8
    });
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      const text = view.container.textContent;
      expect(text).toContain(`rho squared=${varianceLabel}`);
      if (savings) expect(text).toContain(savings);
      else expect(text).not.toContain("% sample size");
      expect(text).toContain("Adjusted std dev: 0.0000119994.");
      expect(text).toContain("theta = -1e-8");
    } finally {
      await view.unmount();
    }
  });

  it.each([undefined, 75])("renders only the available estimates in a saved run with CUPED sample %s", async (sample) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    delete analysis.calculations.bayesian_sample_size_per_variant;
    analysis.calculations.cuped_sample_size_per_variant = sample;
    delete analysis.calculations.cuped_variance_reduction_pct;
    delete analysis.calculations.cuped_duration_days;
    delete analysis.calculations.cuped_std;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={defaultSensitivityData} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      const text = view.container.textContent;
      expect(text).not.toContain("Bayesian estimate");
      if (sample === undefined) {
        expect(text).not.toContain("CUPED-adjusted estimate");
      } else {
        expect(text).toContain("With CUPED75");
        expect(text).not.toContain("rho squared");
        expect(text).not.toContain("% sample size");
        expect(text).not.toContain("Estimated duration changes");
        expect(text).not.toContain("Adjusted std dev");
      }
    } finally {
      await view.unmount();
    }
  });

  it("keeps both sides of a heavily skewed traffic split visible", async () => {
    const analysis = buildAnalysisResult();
    analysis.report.experiment_design.traffic_split = [99999, 1];
    seedResultsStores({ analysis });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      expect(view.container.textContent).toContain("99.999% traffic");
      expect(view.container.textContent).toContain("0.001% traffic");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [[4, 1], null, "z_test", undefined, "Average per variant", "users / variant on average", undefined],
    [[1, 1], null, "z_test", undefined, "Per variant", "users / variant", undefined],
    [[4, 1], 2.98, "z_test", undefined, "Per variant", "users / variant", undefined],
    [[], null, "z_test", undefined, "Sample size", "users", undefined],
    [[1, 2, 3], null, "z_test", undefined, "Sample size", "users", undefined],
    [[0, 1], null, "z_test", undefined, "Sample size", "users", undefined],
    [[4, 1], null, undefined, undefined, "Sample size", "users", undefined],
    [[4, 1], null, undefined, "z_test", "Average per variant", "users / variant on average", undefined],
    [[4, 1], null, undefined, "z_test", "Per variant", "users / variant", { design_effect: 2.98 }],
    [[4, 1], null, undefined, "z_test", "Per variant", "users / variant", { clusters_per_variant: 20 }]
  ] as const)("labels saved sizing for traffic %s, design effect %s and methods %s / %s", async (split, designEffect, method, reportMethod, title, unit, reportClustering) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.calculation_summary.planned_test = method;
    analysis.report.calculations.planned_test = reportMethod;
    Object.assign(analysis.report.calculations, reportClustering);
    analysis.calculations.design_effect = designEffect;
    analysis.report.experiment_design.traffic_split = [...split];
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      expect(view.container.textContent).toContain(`${title}Bonferroni100`);
      expect(view.container.textContent).toContain(`Frequentist100${unit}`);
      expect(view.container.textContent).toContain("Bayesian (95% interval)10,800users / variant");
      expect(view.container.textContent).toContain(`Without CUPED100${unit}`);
      expect(view.container.textContent).toContain(`With CUPED (rho squared=25%)75${unit}`);
      expect(view.container.textContent?.match(/on average/g) ?? []).toHaveLength(unit.endsWith("on average") ? 3 : 0);
      if (unit === "users") {
        expect(view.container.textContent).toContain("Sample sizeBonferroni100users0.8 power");
        expect(view.container.textContent?.match(/users \/ variant/g) ?? []).toHaveLength(1);
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["z_test", 1250.25, "1,250.25/day", ["Control: ≈162 users (80% traffic)", "Treatment: ≈40 users (20% traffic)"]],
    ["mann_whitney", null, "5,000/day", ["Control: 101 users (80% traffic)", "Treatment: 101 users (20% traffic)"]],
    ["unrecorded_method", null, "5,000/day", ["Control: 80% traffic", "Treatment: 20% traffic"]],
    [undefined, undefined, "5,000/day", ["Control: 80% traffic", "Treatment: 20% traffic"]],
  ] as const)("shows recorded traffic and arm sizes for the saved %s plan", async (method, allocated, rate, arms) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.calculation_summary.planned_test = method;
    Object.assign(analysis.calculations.results, {
      sample_size_per_variant: 101, total_sample_size: 202, allocated_daily_traffic: allocated
    });
    analysis.report.experiment_design.traffic_split = [80, 20];
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      expect.soft(view.container.textContent).toContain(rate);
      for (const label of arms) {
        expect.soft(view.container.textContent).toContain(label);
        expect.soft(Array.from(view.container.querySelectorAll("[title]"), item => item.getAttribute("title"))).toContain(label);
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [null, null, "z_test", false],
    [1.5, 10, "z_test", true],
    [null, 10, "z_test", true],
    [1.5, null, undefined, true],
  ] as const)("keeps three-arm sequential sizing consistent for effect %s, clusters %s and method %s", async (effect, clusters, method, clustered) => {
    const analysis = buildAnalysisResult();
    analysis.calculations.calculation_summary.planned_test = method;
    Object.assign(analysis.calculations, {
      sequential_adjusted_sample_size: 101, sequential_total_sample_size: 303, sequential_duration_days: 18,
      design_effect: effect, clusters_per_variant: clusters
    });
    const design = analysis.report.experiment_design;
    design.variants.push({ name: "Alternative", description: "" });
    design.traffic_split = [2, 1, 1];
    seedResultsStores({ analysis });
    const view = await renderIntoDocument(
      <SensitivitySection
        sensitivityData={null} sensitivityLoading={false} sensitivityUnavailableMessage=""
        standaloneExporting={false} standaloneExportError="" canExportSavedReport
        onExportReport={vi.fn()} onExportPdf={vi.fn()} onExportProjectData={vi.fn()} onExportStandalone={vi.fn()}
      />
    );
    try {
      expect(view.container.textContent).toContain("Total sample size: 303");
      const titles = Array.from(view.container.querySelectorAll("[title]"), item => item.getAttribute("title"));
      expect(titles).toEqual(expect.arrayContaining(clustered
        ? ["Control: 101 users (50% traffic)", "Treatment: 101 users (25% traffic)", "Alternative: 101 users (25% traffic)"]
        : ["Control: ≈151 users (50% traffic)", "Treatment: ≈76 users (25% traffic)", "Alternative: ≈76 users (25% traffic)"]));
    } finally {
      await view.unmount();
    }
  });

  it("labels the fixed-horizon companions when the plan has interim looks", async () => {
    const companionNotes = async (sequential: boolean) => {
      const analysis = buildAnalysisResult({ metricType: "continuous" });
      Object.assign(
        analysis.calculations,
        sequential
          ? { sequential_adjusted_sample_size: 15308, sequential_total_sample_size: 30616, sequential_duration_days: 4 }
          : { sequential_adjusted_sample_size: null, sequential_total_sample_size: null, sequential_duration_days: null }
      );
      resetResultsStores();
      seedResultsStores({ analysis });
      const view = await renderIntoDocument(
        <SensitivitySection
          sensitivityData={defaultSensitivityData}
          sensitivityLoading={false}
          sensitivityUnavailableMessage="Unavailable"
          standaloneExporting={false}
          standaloneExportError=""
          canExportSavedReport
          onExportReport={vi.fn()}
          onExportPdf={vi.fn()}
          onExportProjectData={vi.fn()}
          onExportStandalone={vi.fn()}
        />
      );
      try {
        await flushEffects();
        return (view.container.textContent ?? "").split("Computed without interim looks").length - 1;
      } finally {
        await view.unmount();
      }
    };

    // Bayesian estimate, CUPED estimate and the sensitivity table.
    expect(await companionNotes(true)).toBe(3);
    expect(await companionNotes(false)).toBe(0);
  });
});
