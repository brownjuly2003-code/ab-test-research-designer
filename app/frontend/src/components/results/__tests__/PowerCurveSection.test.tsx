// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../PowerCurveChart", () => ({
  default: function PowerCurveChartMock() {
    return <svg className="recharts-surface"><title>Power curve chart</title></svg>;
  }
}));

import PowerCurveSection from "../PowerCurveSection";
import { useDraftStore } from "../../../stores/draftStore";
import { click, findButtonByAriaLabel, flushEffects, mockBlobDownloadGlobals, renderIntoDocument } from "../../../test/dom";
import {
  buildAnalysisResult,
  defaultSensitivityData,
  resetResultsStores,
  seedResultsStores
} from "./resultsTestUtils";

describe("PowerCurveSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
    useDraftStore.setState(useDraftStore.getInitialState(), true);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders a power curve when sensitivity data is available", async () => {
    const view = await renderIntoDocument(
      <PowerCurveSection
        sensitivityData={defaultSensitivityData}
        sensitivityLoading={false}
        sensitivityUnavailableMessage="Unavailable"
      />
    );
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Power curve chart");
    } finally {
      await view.unmount();
    }
  });

  it("names the current chart after the locally renamed draft", async () => {
    mockBlobDownloadGlobals();
    const { draft } = useDraftStore.getState();
    useDraftStore.setState({ draft: { ...draft, project: { ...draft.project, project_name: "Новый план" } } });
    const view = await renderIntoDocument(
      <PowerCurveSection sensitivityData={defaultSensitivityData} sensitivityLoading={false} sensitivityUnavailableMessage="" />
    );
    try {
      await click(findButtonByAriaLabel(view.container, "Download chart as SVG"));
      const [anchor] = vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts;
      expect((anchor as HTMLAnchorElement).download).toBe("новый-план-power-curve.svg");
    } finally {
      await view.unmount();
    }
  });

  it.each([true, false])("identifies fixed-horizon data in a sequential plan (%s)", async (sequential) => {
    const analysis = buildAnalysisResult();
    if (sequential) Object.assign(analysis.calculations, {
      sequential_adjusted_sample_size: 112, sequential_total_sample_size: 224, sequential_duration_days: 15
    });
    seedResultsStores({ analysis });
    const view = await renderIntoDocument(
      <PowerCurveSection sensitivityData={defaultSensitivityData} sensitivityLoading={false} sensitivityUnavailableMessage="" />
    );
    try {
      await flushEffects();
      expect(view.container.textContent?.includes("Computed without interim looks")).toBe(sequential);
    } finally {
      await view.unmount();
    }
  });
});
