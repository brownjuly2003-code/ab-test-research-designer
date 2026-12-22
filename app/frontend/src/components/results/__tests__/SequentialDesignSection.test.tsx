// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import SequentialDesignSection from "../SequentialDesignSection";
import i18n from "../../../i18n";
import { flushEffects, renderIntoDocument } from "../../../test/dom";
import { buildAnalysisResult, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

describe("SequentialDesignSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
  });

  it.each([
    { z_boundary: undefined },
    { z_boundary: "pending" },
    { cumulative_alpha_spent: undefined },
    { info_fraction: 0.75 },
    { look: 1 }
  ])("withholds the stopping table for an incomplete saved schedule (%j)", async (change) => {
    const analysis = buildAnalysisResult();
    Object.assign(analysis.calculations.sequential_boundaries![1], change);
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      expect(view.container.querySelector("table")).toBeNull();
      expect(view.container.textContent).toContain("The stopping boundaries for this analysis are incomplete.");
    } finally {
      await view.unmount();
    }
  });

  it.each([null, 112])("keeps known stopping thresholds when the saved inflation factor is missing (sample %s)", async sample => {
    const analysis = buildAnalysisResult();
    analysis.calculations.sequential_inflation_factor = null;
    analysis.calculations.sequential_adjusted_sample_size = sample;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      expect(view.container.querySelector("tbody")?.textContent).toContain("2.80");
      expect(view.container.textContent?.includes("Adjusted sample size:")).toBe(sample != null);
      expect(view.container.textContent).not.toContain("more than fixed horizon");
    } finally {
      await view.unmount();
    }
  });

  it("reads saved upper and lower boundaries and zero cumulative alpha", async () => {
    const analysis = buildAnalysisResult();
    analysis.calculations.sequential_boundaries = [
      { look: 1, info_fraction: 0.5, alpha_spent: 0, upper_boundary_z: 4.25, lower_boundary_z: -4.25 },
      { look: 2, info_fraction: 1, alpha_spent: 0.05, upper_boundary_z: 2, lower_boundary_z: -2 }
    ];
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      const firstRow = view.container.querySelector("tbody tr");
      expect(Array.from(firstRow!.children, cell => cell.textContent)).toEqual(["1", "50%", "0.0000", "-4.25", "4.25"]);
    } finally {
      await view.unmount();
    }
  });

  it("keeps both signed limits, small alpha and the information fraction in a saved plan", async () => {
    const analysis = buildAnalysisResult();
    analysis.calculations.sequential_adjusted_sample_size = 12345;
    analysis.calculations.sequential_inflation_factor = 1.0001;
    analysis.calculations.sequential_boundaries = [
      { look: 1, info_fraction: 0.3333, alpha_spent: 0.000001, lower_boundary_z: "-4.1234", upper_boundary_z: "4.5678" },
      { look: 2, info_fraction: 1, cumulative_alpha_spent: 0.047512, z_boundary: 2.0228 }
    ];
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      const rows = () => Array.from(view.container.querySelectorAll("tbody tr"), row =>
        Array.from(row.children, cell => cell.textContent)
      );
      const scroller = view.container.querySelector("table")!.parentElement!;
      expect.soft(scroller.getAttribute("aria-label")).toBe(view.container.querySelector("h3")!.textContent);
      expect.soft(rows()).toEqual([
        ["1", "33.33%", "0.000001", "-4.1234", "4.5678"],
        ["2", "100%", "0.047512", "-2.0228", "2.0228"]
      ]);
      expect.soft(view.container.textContent).toContain("0.01%");
      expect.soft(view.container.textContent).not.toContain("|Z| ≥");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect.soft(scroller.getAttribute("aria-label")).toBe(view.container.querySelector("h3")!.textContent);
      expect.soft(rows()[0]).toEqual(["1", "33,33\u00a0%", "0,000001", "-4,1234", "4,5678"]);
      expect.soft(view.container.textContent).toContain("12\u00a0345");
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    { sample: 21.5, factor: 1.2 },
    { sample: Infinity, factor: 1.2 },
    { sample: 120, factor: Infinity }
  ])("keeps the table but omits invalid optional sizing values (%j)", async ({ sample, factor }) => {
    const analysis = buildAnalysisResult();
    analysis.calculations.sequential_adjusted_sample_size = sample;
    analysis.calculations.sequential_inflation_factor = factor;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      expect(view.container.querySelector("tbody")?.textContent).toContain("2.80");
      expect(view.container.textContent?.includes("Adjusted sample size:")).toBe(sample === 120);
      expect(view.container.textContent).not.toContain("more than fixed horizon");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { split: [80, 20], suffix: " users / variant on average" },
    { split: [50, 50], suffix: " per variant" },
    { split: [], suffix: "" }
  ])("describes the adjusted sample from the saved allocation $split", async ({ split, suffix }) => {
    const analysis = buildAnalysisResult();
    analysis.calculations.calculation_summary!.planned_test = "z_test";
    analysis.calculations.sequential_inflation_factor = null;
    analysis.report.experiment_design.traffic_split = split;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      expect(view.container.querySelector("p")?.textContent?.trim()).toBe(`Adjusted sample size: 112${suffix}`);
    } finally {
      await view.unmount();
    }
  });

  it("renders O'Brien-Fleming boundaries from stores", async () => {
    const view = await renderIntoDocument(<SequentialDesignSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Group sequential design");
      expect(view.container.textContent).toContain("Stop early");
      expect(view.container.textContent).toContain("2.80");
    } finally {
      await view.unmount();
    }
  });
});
