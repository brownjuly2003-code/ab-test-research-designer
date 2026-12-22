// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { cloneInitialState } from "../../../lib/experiment";
import { useDraftStore } from "../../../stores/draftStore";
import { renderIntoDocument } from "../../../test/dom";
import PosteriorPlot from "../../PosteriorPlot";
import BayesianSection from "../BayesianSection";
import { buildAnalysisResult, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

vi.mock("../../PosteriorPlot", () => ({ default: vi.fn(() => null) }));

describe("BayesianSection", () => {
  const initialDraft = useDraftStore.getState().draft;

  beforeEach(() => {
    const draft = cloneInitialState();
    draft.constraints.analysis_mode = "bayesian";
    draft.constraints.desired_precision = 2;
    useDraftStore.setState({ draft });
  });

  afterEach(() => {
    resetResultsStores();
    useDraftStore.setState({ draft: initialDraft });
  });

  it.each([
    "Bayesian estimate: N=10,800 per variant gives a 95% credible interval.",
    "Bayesian estimate: N=10,800 per variant gives a 95% credible interval half-width <= 1e- units."
  ])("shows only the saved note when historical precision is unavailable (%s)", async (note) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.bayesian_note = note;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });

    const view = await renderIntoDocument(<BayesianSection />);
    try {
      expect(Array.from(view.container.querySelectorAll("p"), (paragraph) => paragraph.textContent))
        .toEqual([note]);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { metricType: "binary", precision: "1.25e-05", units: "pp", displayedPrecision: "0.0000125" },
    { metricType: "ratio", precision: "1e+06", units: "units", displayedPrecision: "1000000" }
  ] as const)("reads scientific notation from a saved $metricType result", async ({ metricType, precision, units, displayedPrecision }) => {
    const analysis = buildAnalysisResult({ metricType });
    analysis.calculations.bayesian_sample_size_per_variant = 10800;
    analysis.calculations.bayesian_credibility = 0.95;
    analysis.calculations.bayesian_note =
      `Bayesian estimate: N=10,800 per variant gives a 95% credible interval half-width <= ${precision} ${units}.`;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });

    const view = await renderIntoDocument(<BayesianSection />);
    try {
      expect(view.container.querySelector(".section-heading p")?.textContent).toContain(`${displayedPrecision} ${units}`);
    } finally {
      await view.unmount();
    }
  });

  it("keeps draft precision as a fallback for the current analysis", async () => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    seedResultsStores({ analysis });

    const view = await renderIntoDocument(<BayesianSection />);
    try {
      expect(view.container.querySelector(".section-heading p")?.textContent).toContain("2 units");
    } finally {
      await view.unmount();
    }
  });

  it("plots the saved interval at the highest representable credibility below one", async () => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.bayesian_credibility = 0.9999999999999999;
    analysis.calculations.bayesian_desired_precision = 2;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });

    const view = await renderIntoDocument(<BayesianSection />);
    try {
      // Standard-normal critical value for a two-sided tail of 2^-53.
      await vi.waitFor(() => expect(vi.mocked(PosteriorPlot).mock.lastCall?.[0].posteriorStd)
        .toBeCloseTo(2 / 8.292361075813595, 8));
    } finally {
      await view.unmount();
    }
  });

  it.each([null, "run-1"])("uses the numeric half-width and exact credibility for run %s", async (selectedHistoryRunId) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.bayesian_credibility = 0.999975;
    analysis.calculations.bayesian_desired_precision = 0.123456789;
    analysis.calculations.bayesian_note = "Recorded interval half-width <= 0.123457 units.";
    seedResultsStores({ analysis, selectedHistoryRunId });

    const view = await renderIntoDocument(<BayesianSection />);
    try {
      const summary = view.container.querySelector(".section-heading p")?.textContent;
      expect(summary).toContain("0.123456789 units");
      expect(summary).toContain("99.9975%");
    } finally {
      await view.unmount();
    }
  });
});
