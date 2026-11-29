// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildMultiProjectComparison, descriptiveTrimmedResult } from "./results/__tests__/resultsTestUtils";
import ComparisonDashboard from "./ComparisonDashboard";
import { flushEffects, renderIntoDocument } from "../test/dom";

describe("ComparisonDashboard", () => {
  beforeEach(() => {
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("labels ratio effects in absolute units and count effects as relative percentages", async () => {
    const comparison = buildMultiProjectComparison();
    comparison.projects[0].metric_type = "ratio";
    comparison.projects[1].metric_type = "count";
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const tables = view.container.querySelectorAll('[data-testid="comparison-sensitivity-table"]');
      for (const [index, suffix] of ["", "%"].entries()) {
        const effect = comparison.projects[index].sensitivity!.cells[0].mde;
        expect(tables[index].querySelector('th[scope="row"]')?.textContent).toBe(`${effect}${suffix}`);
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["binary", "count", "metric units", "+0.600 [+0.100, +1.100]"],
    ["ratio", "continuous", "metric units", "+0.600 [+0.100, +1.100]"],
    ["ratio", "ratio", "metric units", "+0.600 [+0.100, +1.100]"],
    ["binary", "fisher_exact", "percentage points", "+0.60 pp [+0.10 pp, +1.10 pp]"],
  ] as const)("plots a %s plan's %s result in the analyzer's units", async (plan, analyzer, unit, interval) => {
    const comparison = buildMultiProjectComparison();
    const project = comparison.projects[0];
    project.metric_type = plan;
    project.observed_results!.metric_type = analyzer;
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const row = view.container.querySelector('[data-testid="forest-plot-row"]');
      expect(row?.textContent).toContain(`Effect in ${unit}`);
      expect(row?.textContent).toContain(interval);
    } finally {
      await view.unmount();
    }
  });

  it("shows the observed difference without drawing a missing confidence interval", async () => {
    const comparison = buildMultiProjectComparison();
    comparison.projects[0].observed_results = descriptiveTrimmedResult;
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const rows = view.container.querySelectorAll('[data-testid="forest-plot-row"]');
      expect(rows[0].querySelector('[role="img"]')).toBeNull();
      expect(rows[0].textContent).toContain("3");
      expect(rows[0].textContent).toContain(descriptiveTrimmedResult.verdict);
      expect(rows[1].querySelector('[role="img"]')).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("renders three project series across dashboard sections", async () => {
    const view = await renderIntoDocument(
      <ComparisonDashboard comparison={buildMultiProjectComparison()} onClose={vi.fn()} />
    );
    try {
      await flushEffects();
      await flushEffects();

      expect(view.container.querySelectorAll('[data-testid="power-curve-series"]').length).toBe(3);
      expect(view.container.querySelectorAll('[data-testid="comparison-sensitivity-table"]').length).toBe(3);
      expect(view.container.querySelectorAll('[data-testid="forest-plot-row"]').length).toBe(3);
    } finally {
      await view.unmount();
    }
  });
});
