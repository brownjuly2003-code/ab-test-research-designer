// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildMultiProjectComparison, descriptiveTrimmedResult } from "./results/__tests__/resultsTestUtils";
import ComparisonDashboard from "./ComparisonDashboard";
import { click, findButton, flushEffects, mockBlobDownloadGlobals, renderIntoDocument } from "../test/dom";

describe("ComparisonDashboard", () => {
  beforeEach(() => {
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each([
    ["markdown", "Export comparison Markdown", "md"],
    ["pdf", "Export comparison PDF", "pdf"],
  ])("downloads %s for the displayed runs", async (format, label, extension) => {
    mockBlobDownloadGlobals();
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(Response.json({ content: "YWJj" }));
    vi.stubGlobal("fetch", fetch);
    const comparison = buildMultiProjectComparison();
    comparison.projects[0].analysis_run_id = "earlier-run";
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      await click(findButton(view.container, label));
      const [url, init] = fetch.mock.calls[0];
      expect(String(url)).toContain("/api/v1/export/comparison");
      expect(JSON.parse(String(init?.body))).toEqual({
        project_ids: ["p-1", "p-2", "p-3"],
        analysis_run_ids: { "p-1": "earlier-run", "p-2": "run-2", "p-3": "run-3" },
        format
      });
      expect(vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts[0]).toHaveProperty("download", `comparison-dashboard.${extension}`);
    } finally {
      vi.mocked(HTMLAnchorElement.prototype.click).mockRestore();
      await view.unmount();
    }
  });

  it("can export a replacement comparison while the previous download is pending", async () => {
    mockBlobDownloadGlobals();
    let finishPrevious!: (response: Response) => void;
    let finishCurrent!: (response: Response) => void;
    const fetch = vi.fn<typeof globalThis.fetch>()
      .mockReturnValueOnce(new Promise((resolve) => { finishPrevious = resolve; }))
      .mockReturnValueOnce(new Promise((resolve) => { finishCurrent = resolve; }));
    vi.stubGlobal("fetch", fetch);
    const original = buildMultiProjectComparison();
    const revised = buildMultiProjectComparison();
    revised.projects[0].analysis_run_id = "new-run";
    const onClose = vi.fn();
    const view = await renderIntoDocument(<ComparisonDashboard comparison={original} onClose={onClose} />);
    try {
      await click(findButton(view.container, "Export comparison Markdown"));
      expect(findButton(view.container, "Export comparison PDF").disabled).toBe(true);

      await view.rerender(<ComparisonDashboard comparison={revised} onClose={onClose} />);
      const currentExport = findButton(view.container, "Export comparison PDF");
      expect(currentExport.disabled).toBe(false);
      await click(currentExport);
      expect(fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)).analysis_run_ids["p-1"]))
        .toEqual(["run-1", "new-run"]);

      finishPrevious(Response.json({ content: "Previous comparison" }));
      await flushEffects();
      expect(findButton(view.container, "Export comparison Markdown").disabled).toBe(true);
      finishCurrent(Response.json({ content: "YWJj" }));
      await flushEffects();
      expect(findButton(view.container, "Export comparison Markdown").disabled).toBe(false);
      expect(vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts).toMatchObject([
        { download: "comparison-dashboard.md" },
        { download: "comparison-dashboard.pdf" }
      ]);
    } finally {
      vi.mocked(HTMLAnchorElement.prototype.click).mockRestore();
      await view.unmount();
    }
  });

  it("does not show a previous comparison's export error on its replacement", async () => {
    let failPrevious!: (error: Error) => void;
    const fetch = vi.fn<typeof globalThis.fetch>()
      .mockReturnValueOnce(new Promise((_, reject) => { failPrevious = reject; }));
    vi.stubGlobal("fetch", fetch);
    const original = buildMultiProjectComparison();
    const revised = buildMultiProjectComparison();
    revised.projects[0].updated_at = "2026-03-08T10:00:00Z";
    const onClose = vi.fn();
    const view = await renderIntoDocument(<ComparisonDashboard comparison={original} onClose={onClose} />);
    try {
      await click(findButton(view.container, "Export comparison Markdown"));
      await view.rerender(<ComparisonDashboard comparison={revised} onClose={onClose} />);
      failPrevious(new Error("Previous comparison export failed"));
      await flushEffects();

      expect(view.container.textContent).not.toContain("Previous comparison export failed");
      expect(findButton(view.container, "Export comparison Markdown").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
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

  it("keeps percentage curves together and gives absolute effects their own named scale", async () => {
    const comparison = buildMultiProjectComparison();
    const [absolute, count, binary] = comparison.projects;
    absolute.metric_type = "ratio";
    absolute.primary_metric = "revenue_per_session";
    count.metric_type = "count";
    count.sensitivity!.current_power = 0.9;
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const plots = Array.from(view.container.querySelectorAll('section[aria-labelledby="comparison-power-curves-heading"] figure'));
      expect(plots).toHaveLength(2);
      const legends = (plot: Element) => Array.from(plot.querySelectorAll('[data-testid="power-curve-series"]'), item => item.textContent);
      expect(plots[0].querySelector("figcaption")?.textContent).toContain(absolute.primary_metric);
      expect(legends(plots[0])).toEqual([`${absolute.project_name} · 80% power`]);
      expect(plots[1].querySelector("figcaption")?.textContent).toContain("%");
      expect(legends(plots[1])).toEqual([`${count.project_name} · 90% power`, `${binary.project_name} · 80% power`]);
    } finally {
      await view.unmount();
    }
  });

  it("omits the curve of a project with no cells at its configured power", async () => {
    const comparison = buildMultiProjectComparison();
    comparison.projects[0].sensitivity!.current_power = 0.80002;
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const legends = view.container.querySelectorAll('[data-testid="power-curve-series"]');
      expect(Array.from(legends, item => item.textContent)).toEqual(
        comparison.projects.slice(1).map(project => `${project.project_name} · 80% power`)
      );
      expect(view.container.querySelectorAll('[data-testid="comparison-sensitivity-table"]')).toHaveLength(3);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["continuous", "revenue_per_user", 1],
    ["continuous", "session_duration", 2],
    ["ratio", "revenue_per_user", 2],
  ] as const)("groups absolute curves by recorded metric type and name (%s, %s)", async (type, metric, expected) => {
    const comparison = buildMultiProjectComparison();
    const [first, second, unavailable] = comparison.projects;
    first.metric_type = "continuous";
    first.primary_metric = "revenue_per_user";
    second.metric_type = type;
    second.primary_metric = metric;
    unavailable.sensitivity = null;
    const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
    try {
      const section = view.container.querySelector('section[aria-labelledby="comparison-power-curves-heading"]')!;
      expect(section.querySelectorAll("figure")).toHaveLength(expected);
      expect(section.querySelectorAll('[data-testid="power-curve-series"]')).toHaveLength(2);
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
