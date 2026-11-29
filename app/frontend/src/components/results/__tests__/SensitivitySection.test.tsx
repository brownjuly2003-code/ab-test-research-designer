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
        canExportPdf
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
          canExportPdf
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
