// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./PowerCurveChart", () => ({
  default: function PowerCurveChartMock() {
    return <div>Power curve chart</div>;
  }
}));

import ResultsPanel from "./ResultsPanel";
import { browserDraftStorageKey, cloneInitialState } from "../lib/experiment";
import type { StandaloneExportRequest } from "../lib/generated/api-contract";
import { changeValue, click, findButton, flushEffects, mockBlobDownloadGlobals, renderIntoDocument, waitForSelector } from "../test/dom";
import { useAnalysisStore } from "../stores/analysisStore";
import { useDraftStore } from "../stores/draftStore";
import { useProjectStore } from "../stores/projectStore";
import {
  buildActiveProject,
  buildAnalysisResult,
  buildProjectComparison,
  defaultSensitivityData,
  pendingResponse,
  resetResultsStores,
  seedResultsStores
} from "./results/__tests__/resultsTestUtils";

const binaryResult = {
  metric_type: "binary", control_rate: 10, treatment_rate: 14, observed_effect: 4, observed_effect_relative: 40,
  ci_lower: -5, ci_upper: 13, ci_level: 0.95, p_value: 0.38, test_statistic: 0.87,
  is_significant: false, power_achieved: 0.14, verdict: "Inconclusive", interpretation: "Binary result"
};
const ratioResult = {
  ...binaryResult, metric_type: "ratio", control_rate: null, treatment_rate: null, observed_effect: 0.35,
  observed_effect_relative: 116.67, ci_lower: 0.252, ci_upper: 0.448, p_value: 0, test_statistic: 7,
  is_significant: true, power_achieved: 1,
  verdict: "Significant uplift", interpretation: "Ratio result"
};

function mockReportApi(ratioResponse = () => Promise.resolve(Response.json(ratioResult))) {
  mockBlobDownloadGlobals();
  const exported: StandaloneExportRequest[] = [];
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input, init) => {
    const path = String(input);
    if (path.endsWith("/results/ratio")) return ratioResponse();
    if (path.endsWith("/results")) return Response.json(binaryResult);
    if (path.endsWith("/export/html-standalone")) {
      exported.push(JSON.parse(String(init?.body)));
      return new Response("<html></html>");
    }
    return Response.json(path.endsWith("/live-stats") ? { exposures_total: 0 } : defaultSensitivityData);
  }));
  return exported;
}

async function runBinaryTest(container: HTMLElement) {
  for (const [field, value] of [
    ["control-conversions", "10"], ["control-users", "100"],
    ["treatment-conversions", "14"], ["treatment-users", "100"]
  ]) {
    await changeValue(container.querySelector<HTMLInputElement>(`#results-${field}`)!, value);
  }
  await click(findButton(container, "Analyze results"));
}

async function runRatioTest(container: HTMLElement) {
  expect(await waitForSelector("#ratio-control-numerators")).not.toBeNull();
  for (const [field, value] of [
    ["control-numerators", "2 3 4 3"], ["control-denominators", "10 10 10 10"],
    ["treatment-numerators", "7 6 6 7"], ["treatment-denominators", "10 10 10 10"]
  ]) {
    await changeValue(container.querySelector<HTMLTextAreaElement>(`#ratio-${field}`)!, value);
  }
  await click(findButton(container, "Run ratio test"));
}

async function exportReport(container: HTMLElement) {
  await click(findButton(container, "Export"));
  await click(findButton(container, "Export Full Report"));
}

describe("ResultsPanel", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores({
      analysis: buildAnalysisResult({ metricType: "continuous" }),
      projectComparison: buildProjectComparison()
    });
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      json: async () => defaultSensitivityData,
      blob: async () => new Blob(["report"], { type: "text/html" }),
      headers: new Headers()
    })));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    resetResultsStores();
    useDraftStore.setState(useDraftStore.getInitialState(), true);
    localStorage.removeItem(browserDraftStorageKey);
  });

  it.each(["current", "historical"])("exports metadata for the %s analysis after another tab saves a draft", async (source) => {
    const draft = cloneInitialState();
    draft.project.project_name = "Checkout in this tab";
    draft.hypothesis.hypothesis_statement = "A shorter checkout improves conversion";
    useDraftStore.getState().replaceDraft(draft);
    const otherDraft = cloneInitialState();
    otherDraft.project.project_name = "Search in another tab";
    otherDraft.hypothesis.hypothesis_statement = "Search suggestions improve click-through";
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(otherDraft));

    const historical = source === "historical";
    const project = buildActiveProject();
    seedResultsStores({ activeProject: project, selectedHistoryRunId: historical ? "run-1" : null });
    if (!historical) {
      useProjectStore.setState({ activeProjectId: null, activeProject: null });
      useAnalysisStore.setState({ resultsProjectId: null, resultsAnalysisRunId: null });
    }
    const exported = mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await exportReport(view.container);
      expect(exported).toMatchObject([{
        project_name: historical ? project.project_name : draft.project.project_name,
        hypothesis: historical ? null : draft.hypothesis.hypothesis_statement
      }]);
      if (historical) {
        expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith("/sensitivity"))).toBe(false);
      }
    } finally {
      await view.unmount();
    }
  });

  it.each(["continuous", "ratio"] as const)("requests %s sensitivity with the open draft's standard deviation", async (metricType) => {
    const draft = cloneInitialState();
    draft.metrics.metric_type = metricType;
    draft.metrics.std_dev = 12.5;
    useDraftStore.getState().replaceDraft(draft);
    const otherDraft = cloneInitialState();
    otherDraft.metrics.metric_type = "ratio";
    otherDraft.metrics.std_dev = 70;
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(otherDraft));
    seedResultsStores({ analysis: buildAnalysisResult({ metricType }) });

    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      const requests = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/sensitivity"));
      expect(requests.map(([, init]) => JSON.parse(String(init?.body)))).toMatchObject([{
        metric_type: metricType,
        std_dev: 12.5
      }]);
    } finally {
      await view.unmount();
    }
  });

  it("shows each analysis status on its own accordion and exports the last successful calculation", async () => {
    seedResultsStores();
    const exported = mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runBinaryTest(view.container);
      await runRatioTest(view.container);
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([ratioResult]);
      expect(findButton(view.container, "Observed resultsReview")).toBeTruthy();
      expect(findButton(view.container, "Ratio metric (delta method)Significant")).toBeTruthy();

      await click(findButton(view.container, "Analyze results"));
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([ratioResult, binaryResult]);
      expect(findButton(view.container, "Ratio metric (delta method)Significant")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("exports the observed result after a ratio validation error", async () => {
    seedResultsStores();
    const exported = mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runBinaryTest(view.container);
      await runRatioTest(view.container);
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#ratio-control-numerators")!, "1");
      await click(findButton(view.container, "Run ratio test"));
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([binaryResult]);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { scenario: "another metric", invalid: { ...binaryResult, verdict: "Wrong method" }, previous: binaryResult },
    { scenario: "missing statistics", invalid: { metric_type: "ratio", verdict: "Incomplete ratio" }, previous: null }
  ])("rejects a ratio response with $scenario and exports the next valid result", async ({ invalid, previous }) => {
    seedResultsStores();
    const requests = vi.fn<() => Promise<Response>>()
      .mockResolvedValueOnce(Response.json(invalid)).mockResolvedValueOnce(Response.json(ratioResult));
    const exported = mockReportApi(requests);
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      if (previous) await runBinaryTest(view.container);
      await runRatioTest(view.container);
      await exportReport(view.container);
      expect(exported.map(report => report.results)).toEqual([previous]);
      const form = view.container.querySelector("#ratio-alpha")!.closest<HTMLElement>(".card")!;
      expect(form.querySelector(".error")?.textContent).toContain("Analysis is unavailable");
      expect(form.textContent).not.toContain(invalid.verdict);

      await click(findButton(form, "Run ratio test"));
      expect(form.querySelector(".error")).toBeNull();
      expect(form.textContent).toContain(ratioResult.verdict);
      await exportReport(view.container);
      expect(exported.map(report => report.results)).toEqual([previous, ratioResult]);
    } finally {
      await view.unmount();
    }
  });

  it("removes the ratio result from the form and export when a sample changes", async () => {
    seedResultsStores();
    const exported = mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runBinaryTest(view.container);
      await runRatioTest(view.container);
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#ratio-treatment-denominators")!, "9 10 10 9");
      await exportReport(view.container);
      expect(exported.map(report => report.results)).toEqual([binaryResult]);
      expect(view.container.textContent).not.toContain(ratioResult.interpretation);
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "error"])("keeps the recalculated ratio in the report after a late %s for the old alpha", async (outcome) => {
    seedResultsStores();
    const pending = pendingResponse();
    const current = { ...ratioResult, ci_level: 0.99, interpretation: "Recalculated with alpha 0.01" };
    const requests = vi.fn<() => Promise<Response>>()
      .mockReturnValueOnce(pending.promise).mockResolvedValueOnce(Response.json(current));
    const exported = mockReportApi(requests);
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runRatioTest(view.container);
      await changeValue(view.container.querySelector<HTMLInputElement>("#ratio-alpha")!, "0.01");
      const run = findButton(view.container, "Run ratio test");
      expect(run.disabled).toBe(false);
      await click(run);
      const ratioCalls = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/results/ratio"));
      expect(ratioCalls.map(([, init]) => JSON.parse(String(init?.body)).alpha)).toEqual([0.05, 0.01]);
      await act(() => pending.resolve(outcome === "success"
        ? Response.json(ratioResult)
        : Response.json({ detail: "Outdated error" }, { status: 422 })));
      await exportReport(view.container);
      expect(exported.map(report => report.results)).toEqual([current]);
      expect(view.container.textContent).toContain(current.interpretation);
      expect(view.container.textContent).not.toContain("Outdated error");
    } finally {
      await view.unmount();
    }
  });

  it.each(["project", "history run", "recalculated plan", "project and back"])("isolates ratio results after changing the %s", async (context) => {
    const plan = buildAnalysisResult();
    seedResultsStores({ analysis: plan });
    const pending = pendingResponse();
    const currentResult = { ...ratioResult, interpretation: "Current ratio result" };
    const ratioResponse = vi.fn<() => Promise<Response>>()
      .mockResolvedValueOnce(Response.json(ratioResult)).mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json(currentResult));
    const exported = mockReportApi(ratioResponse);
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runRatioTest(view.container);
      await click(findButton(view.container, "Run ratio test"));
      await act(() => {
        if (context === "project" || context === "project and back") seedResultsStores({ analysis: plan, activeProject: buildActiveProject("p-2") });
        if (context === "history run") seedResultsStores({ analysis: plan, selectedHistoryRunId: "run-1" });
        if (context === "recalculated plan") seedResultsStores({ analysis: buildAnalysisResult() });
      });
      if (context === "project and back") await act(() => seedResultsStores({ analysis: plan }));
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([null]);
      expect(view.container.querySelector<HTMLTextAreaElement>("#ratio-control-numerators")?.value).toBe("");
      await runRatioTest(view.container);
      await act(() => pending.resolve(context === "history run"
        ? Response.json({ detail: "Late ratio error" }, { status: 500 })
        : Response.json({ ...ratioResult, interpretation: "Late ratio result" })));
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([null, currentResult]);
      expect(view.container.textContent).not.toContain("Late ratio");
    } finally {
      await view.unmount();
    }
  });

  it.each(["project", "history run", "recalculated plan"])("clears manual analysis inputs on a different %s", async (context) => {
    const plan = buildAnalysisResult();
    seedResultsStores({ analysis: plan });
    const view = await renderIntoDocument(<ResultsPanel />);
    const samples: Record<string, string> = {
      "categorical-table": "30 70\n50 50", "paired-control": "1 2 3", "omnibus-groups": "1 2\n3 4",
      "survival-control": "2 1\n5 0", "srm-count-0": "1200", "mt-label-0": "Checkout conversion"
    };
    try {
      for (const [id, sample] of Object.entries(samples)) {
        const field = await waitForSelector(`#${id}`) as HTMLInputElement | HTMLTextAreaElement;
        await changeValue(field, sample);
        expect(field.value).toBe(sample);
      }
      await act(() => seedResultsStores({
        analysis: context === "recalculated plan" ? buildAnalysisResult() : plan,
        activeProject: context === "project" ? buildActiveProject("p-2") : undefined,
        selectedHistoryRunId: context === "history run" ? "run-1" : null
      }));
      for (const id of Object.keys(samples)) {
        expect.soft(view.container.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${id}`)?.value, id).toBe("");
      }
    } finally {
      await view.unmount();
    }
  });

  it.each(["project", "history run", "recalculated plan"])("discards the previous bandit simulation on a different %s", async (context) => {
    const plan = buildAnalysisResult();
    seedResultsStores({ analysis: plan });
    const previous = pendingResponse();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async input => String(input).endsWith("/simulate/bandit")
      ? previous.promise : Response.json(String(input).endsWith("/live-stats") ? { exposures_total: 0 } : defaultSensitivityData)));
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      const horizon = () => view.container.querySelector<HTMLInputElement>("#bandit-horizon")!;
      await changeValue(horizon(), "150");
      await click(findButton(view.container, "Simulate bandit"));
      await act(() => seedResultsStores({
        analysis: context === "recalculated plan" ? buildAnalysisResult() : plan,
        activeProject: context === "project" ? buildActiveProject("p-2") : undefined,
        selectedHistoryRunId: context === "history run" ? "run-1" : null
      }));
      await act(() => previous.resolve(Response.json({ detail: "Previous experiment" }, { status: 503 })));
      expect(horizon().value).toBe("2000");
      expect(findButton(view.container, "Simulate bandit").disabled).toBe(false);
      expect(view.container.textContent).not.toContain("Previous experiment");
    } finally {
      await view.unmount();
    }
  });

  it("removes the previous project's verdict and ignores its pending manual analysis", async () => {
    const plan = buildAnalysisResult();
    seedResultsStores({ analysis: plan });
    const pending = pendingResponse();
    const api = vi.fn<typeof fetch>(async input => {
      const path = String(input);
      if (path.endsWith("/results/categorical")) return pending.promise;
      if (path.endsWith("/srm-check")) return Response.json({
        is_srm: false, chi_square: 0, p_value: 1, expected_counts: [50, 50], observed_counts: [50, 50],
        verdict: "Balanced traffic in the first project"
      });
      return Response.json(path.endsWith("/live-stats") ? { exposures_total: 0 } : defaultSensitivityData);
    });
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await changeValue(view.container.querySelector<HTMLInputElement>("#srm-count-0")!, "50");
      await changeValue(view.container.querySelector<HTMLInputElement>("#srm-count-1")!, "50");
      await click(findButton(view.container, "Check for SRM"));
      expect(view.container.textContent).toContain("Balanced traffic in the first project");
      const table = await waitForSelector("#categorical-table") as HTMLTextAreaElement;
      const region = table.closest<HTMLElement>('[role="region"]')!;
      const toggle = document.getElementById(region.getAttribute("aria-labelledby")!)!;
      await click(toggle);
      await changeValue(table, "30 70\n50 50");
      await click(findButton(view.container, "Run chi-square test"));
      const signal = api.mock.calls.find(([url]) => String(url).endsWith("/results/categorical"))?.[1]?.signal;
      expect(signal?.aborted).toBe(false);

      await act(() => seedResultsStores({ analysis: plan, activeProject: buildActiveProject("p-2") }));
      await act(() => pending.resolve(Response.json({ detail: "Late error from the first project" }, { status: 422 })));
      expect(view.container.contains(toggle) && toggle.getAttribute("aria-expanded") === "true").toBe(true);
      expect.soft(view.container.textContent).not.toContain("Balanced traffic in the first project");
      expect.soft(view.container.textContent).not.toContain("Late error from the first project");
      expect(signal?.aborted).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it("retains manual inputs and an in-flight ratio calculation on the first save of its draft", async () => {
    useAnalysisStore.setState({ resultsProjectId: null });
    useProjectStore.setState({ activeProject: null, activeProjectId: null });
    const pending = pendingResponse();
    const exported = mockReportApi(() => pending.promise);
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await runRatioTest(view.container);
      await changeValue(await waitForSelector("#paired-control") as HTMLTextAreaElement, "3 8 2");
      await act(() => useProjectStore.setState({ isSavingProject: true, activeProject: buildActiveProject(), activeProjectId: "p-1" }));
      await act(() => useProjectStore.setState({ isSavingProject: false }));
      await act(() => useAnalysisStore.setState({ resultsProjectId: "p-1" }));
      await act(() => pending.resolve(Response.json(ratioResult)));
      expect(view.container.querySelector<HTMLTextAreaElement>("#paired-control")?.value).toBe("3 8 2");
      await exportReport(view.container);
      expect(exported.map((report) => report.results)).toEqual([ratioResult]);
    } finally {
      await view.unmount();
    }
  });

  it("renders the decomposed accordion shell from stores", async () => {
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Comparison");
      expect(view.container.textContent).toContain("Sensitivity");
      expect(view.container.textContent).toContain("Power curve");
      expect(view.container.textContent).toContain("Observed results");
      expect(view.container.textContent).toContain("AI recommendations");
      expect(view.container.textContent).toContain("SRM check");
    } finally {
      await view.unmount();
    }
  });

  it("groups results into four lifecycle stages with an anchor table of contents", async () => {
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await flushEffects();

      const stages = Array.from(view.container.querySelectorAll("[data-stage]")).map((element) =>
        element.getAttribute("data-stage")
      );
      expect(stages).toEqual(["planning", "posthoc", "execution", "decision"]);

      const tocLinks = Array.from(view.container.querySelectorAll('nav a[href^="#stage-"]')).map((anchor) =>
        anchor.getAttribute("href")
      );
      expect(tocLinks).toEqual(["#stage-planning", "#stage-posthoc", "#stage-execution", "#stage-decision"]);

      // Every ToC link has a matching anchored stage heading to jump to.
      for (const key of ["planning", "posthoc", "execution", "decision"]) {
        expect(view.container.querySelector(`#stage-${key} #stage-${key}-heading`)).not.toBeNull();
      }
    } finally {
      await view.unmount();
    }
  });

  it("surfaces the Decision stage first once the experiment has live data", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        // The live-stats probe reads exposures_total; the sensitivity fetch reads cells.
        json: async () => ({ ...defaultSensitivityData, exposures_total: 4200 }),
        blob: async () => new Blob(["report"], { type: "text/html" }),
        headers: new Headers()
      }))
    );

    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      // The probe resolves asynchronously; flush until the reorder lands.
      let stages: (string | null)[] = [];
      for (let attempt = 0; attempt < 8; attempt += 1) {
        await flushEffects();
        stages = Array.from(view.container.querySelectorAll("[data-stage]")).map((element) =>
          element.getAttribute("data-stage")
        );
        if (stages[0] === "decision") {
          break;
        }
      }
      expect(stages).toEqual(["decision", "execution", "planning", "posthoc"]);
    } finally {
      await view.unmount();
    }
  });
});
