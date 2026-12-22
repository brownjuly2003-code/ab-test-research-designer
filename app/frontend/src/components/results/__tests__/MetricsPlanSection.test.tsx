// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import MetricsPlanSection from "../MetricsPlanSection";
import styles from "../MetricsPlanSection.module.css";
import { flushEffects, renderIntoDocument } from "../../../test/dom";
import { buildAnalysisResult, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

describe("MetricsPlanSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
  });

  it("renders metrics coverage and guardrail details", async () => {
    const view = await renderIntoDocument(<MetricsPlanSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("purchase_conversion");
      expect(view.container.textContent).toContain("Payment error rate");
      expect(view.container.textContent).toContain(">= 0.321 pp");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["binary", { detectable_mde_pp: null }],
    ["continuous", {}],
    ["binary", { detectable_mde_pp: Infinity }],
    ["continuous", { detectable_mde_absolute: NaN }],
  ] as const)("preserves the note for an unavailable %s estimate (%o)", async (metricType, estimate) => {
    const analysis = buildAnalysisResult();
    const note = "This change is unavailable for the planned sample.";
    analysis.report.guardrail_metrics = [{ name: "Guardrail", metric_type: metricType, baseline: 2.4, note, ...estimate }];
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });

    const view = await renderIntoDocument(<MetricsPlanSection />);
    try {
      expect(view.container.textContent).toContain(note);
      expect(view.container.getElementsByClassName(styles["guardrail-detectable-change"])).toHaveLength(0);
    } finally {
      await view.unmount();
    }
  });

  it("renders real zero estimates in the correct units", async () => {
    const analysis = buildAnalysisResult();
    analysis.report.guardrail_metrics = [
      { name: "Payment errors", metric_type: "binary", baseline: 2.4, detectable_mde_pp: 0, note: "Binary note." },
      { name: "Order value", metric_type: "continuous", baseline: 40, detectable_mde_absolute: 0, note: "Continuous note." },
    ];
    seedResultsStores({ analysis });

    const view = await renderIntoDocument(<MetricsPlanSection />);
    try {
      const estimates = view.container.getElementsByClassName(styles["guardrail-detectable-change"]);
      expect(Array.from(estimates, estimate => estimate.textContent)).toEqual([">= 0 pp", ">= 0"]);
    } finally {
      await view.unmount();
    }
  });
});
