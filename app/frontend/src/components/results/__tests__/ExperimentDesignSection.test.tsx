// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import ExperimentDesignSection from "../ExperimentDesignSection";
import { flushEffects, renderIntoDocument } from "../../../test/dom";
import { buildAnalysisResult, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

describe("ExperimentDesignSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
  });

  it("renders experiment setup and open questions", async () => {
    const view = await renderIntoDocument(<ExperimentDesignSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Control");
      expect(view.container.textContent).toContain("new users on web");
      expect(view.container.textContent).toContain("Will mobile respond differently?");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [[4, 1], 2, "80% / 20%"],
    [[1, 2, 3], 3, "16.67% / 33.33% / 50%"],
    [[99999, 1], 2, "99.999% / 0.001%"],
    [[1, 30000], 2, "0.0033% / 99.9967%"],
    [[1, 19999], 2, "0.005% / 99.995%"],
    [[1e308, 1], 2, ">99.99% / 1E-306%"],
    [[1, 31], 2, "3.13% / 96.88%"],
    [[1e308, 1e308], 2, "50% / 50%"],
    [[], 2, "—"],
    [[4], 2, "—"],
    [[0, 1], 2, "—"],
    [null, 2, "—"],
    [undefined, 2, "—"],
    ["4, 1", 2, "—"],
  ] as const)("shows the saved traffic shares for weights %j and %i variants", async (weights, variants, expected) => {
    const analysis = buildAnalysisResult();
    const design = analysis.report.experiment_design;
    Object.assign(design, { traffic_split: weights });
    if (variants === 3) design.variants.push({ name: "Alternative", description: "" });
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<ExperimentDesignSection />);
    try {
      const row = Array.from(view.container.querySelectorAll("li")).find(item => item.textContent.startsWith("Traffic split:"));
      expect(row?.textContent).toBe(`Traffic split: ${expected}`);
    } finally {
      await view.unmount();
    }
  });
});
