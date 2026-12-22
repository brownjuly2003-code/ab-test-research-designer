// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./PowerCurveChart", () => ({
  default: function PowerCurveChartMock() {
    return <div>Power curve chart</div>;
  }
}));

import ResultsPanel from "./ResultsPanel";
import i18n from "../i18n";
import { browserDraftStorageKey, cloneInitialState } from "../lib/experiment";
import type { StandaloneExportRequest } from "../lib/generated/api-contract";
import { changeValue, click, findButton, flushEffects, mockBlobDownloadGlobals, openAccordion, renderIntoDocument, waitForSelector } from "../test/dom";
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
  await openAccordion(container, "Ratio metric");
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

  it("shows the saved credibility level in the posterior badge and sensitivity estimate", async () => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.bayesian_credibility = 0.999975;
    seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      const posterior = await openAccordion(view.container, "Bayesian posterior");
      expect(posterior.textContent).toContain("99.9975% interval");
      expect(view.container.textContent).toContain("Bayesian (99.9975% interval)");
    } finally {
      await view.unmount();
    }
  });

  it.each(["new draft", "edited project", "historical"])("exports metadata for the %s analysis after another tab saves a draft", async (source) => {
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
    if (source === "new draft") useProjectStore.setState({ activeProjectId: null, activeProject: null });
    if (!historical) {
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

  it("sends the selected run's report calculations when exporting a legacy analysis", async () => {
    const saved = buildAnalysisResult({ metricType: "continuous" });
    saved.report.calculations.planned_test = "tost";
    seedResultsStores({ analysis: saved, selectedHistoryRunId: "run-1" });
    useAnalysisStore.setState({ analysisResult: buildAnalysisResult() });
    const exported = mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await exportReport(view.container);
      expect(exported[0]).toMatchObject({ report_calculations: saved.report.calculations });
    } finally {
      await view.unmount();
    }
  });

  it("uses the Unicode download filename returned for a historical standalone report", async () => {
    const project = { ...buildActiveProject(), project_name: "Тест оплаты 50%" };
    seedResultsStores({ activeProject: project, selectedHistoryRunId: "run-1" });
    mockBlobDownloadGlobals();
    const filename = project.project_name + "-report.html";
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input) =>
      String(input).endsWith("/export/html-standalone")
        ? new Response("<html></html>", { headers: { "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(filename)}` } })
        : Response.json({ exposures_total: 0 })
    ));
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await exportReport(view.container);
      const clicked = vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts;
      expect(clicked.map((anchor) => (anchor as HTMLAnchorElement).download)).toEqual([filename]);
    } finally {
      await view.unmount();
    }
  });

  it("lets a new project export standalone HTML while the previous download is pending", async () => {
    const previous = pendingResponse();
    const current = pendingResponse();
    const downloads = vi.fn<() => Promise<Response>>()
      .mockReturnValueOnce(previous.promise).mockReturnValueOnce(current.promise);
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input) => {
      if (String(input).endsWith("/export/html-standalone")) return downloads();
      return Response.json(String(input).endsWith("/live-stats") ? { exposures_total: 0 } : defaultSensitivityData);
    }));
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await exportReport(view.container);
      await act(() => seedResultsStores({ activeProject: buildActiveProject("p-2") }));
      await exportReport(view.container);
      expect(downloads).toHaveBeenCalledTimes(2);

      await act(() => previous.resolve(Response.json({ detail: "Previous report failed" }, { status: 503 })));
      expect(view.container.textContent).not.toContain("Previous report failed");
      await click(findButton(view.container, "Export"));
      expect(view.container.querySelector<HTMLButtonElement>("#report-export-menu button.primary")?.disabled).toBe(true);

      await act(() => current.resolve(Response.json({ detail: "Current report failed" }, { status: 503 })));
      expect(view.container.textContent).toContain("Current report failed");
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

  it("uses the saved Fisher and cluster inputs for historical sensitivity and the standalone report", async () => {
    const draft = cloneInitialState();
    draft.metrics.planned_test = "z_test";
    draft.setup.avg_cluster_size = 100;
    draft.setup.icc = 0.04;
    draft.setup.traffic_split = "30,70";
    draft.constraints.holdout_fraction = 0.2;
    useDraftStore.getState().replaceDraft(draft);
    const historical = buildAnalysisResult();
    historical.calculations.calculation_summary.planned_test = null;
    historical.report.calculations.planned_test = "fisher_exact";
    historical.report.calculations.design_effect = 2.8;
    historical.report.calculations.clusters_per_variant = 10;
    historical.calculations.avg_cluster_size = 10;
    historical.calculations.icc = 0.2;
    historical.report.experiment_design.randomization_unit = "cluster";
    historical.report.experiment_design.traffic_split = [80, 20];
    Object.assign(historical.calculations.results, {
      holdout_fraction: 0.1, mutually_exclusive_experiments: 3, allocated_daily_traffic: 1500
    });
    seedResultsStores({ analysis: historical, selectedHistoryRunId: "run-1" });
    const exported = mockReportApi();

    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      const requests = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/sensitivity"));
      expect(requests.map(([, init]) => JSON.parse(String(init?.body)))).toMatchObject([{
        metric_type: "binary", planned_test: "fisher_exact", randomization_unit: "cluster",
        avg_cluster_size: 10, icc: 0.2, traffic_split: [80, 20],
        daily_traffic: 5000, holdout_fraction: 0.1, mutually_exclusive_experiments: 3
      }]);
      await act(() => useDraftStore.getState().replaceDraft({
        ...draft, setup: { ...draft.setup, traffic_split: "60,40", icc: 0.9 }
      }));
      expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/sensitivity"))).toHaveLength(1);
      await exportReport(view.container);
      expect(exported.map(report => report.sensitivity)).toEqual([defaultSensitivityData]);
    } finally {
      await view.unmount();
    }
  });

  it.each(["cluster Fisher", "TOST"] as const)("does not supply missing inputs for a historical %s run from the draft", async (plan) => {
    const binary = plan === "cluster Fisher";
    const draft = cloneInitialState();
    draft.metrics.metric_type = binary ? "binary" : "continuous";
    draft.metrics.std_dev = 12;
    draft.setup.avg_cluster_size = 10;
    draft.setup.icc = 0.2;
    useDraftStore.getState().replaceDraft(draft);
    const historical = buildAnalysisResult({ metricType: draft.metrics.metric_type });
    historical.report.calculations.planned_test = binary ? "fisher_exact" : "tost";
    if (binary) {
      historical.report.experiment_design.randomization_unit = "cluster";
      historical.report.calculations.design_effect = 2.8;
    } else {
      historical.calculations.calculation_summary.equivalence_margin_pct = 4;
    }
    seedResultsStores({ analysis: historical, selectedHistoryRunId: "run-1" });

    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith("/sensitivity"))).toBe(false);
      expect(view.container.textContent).toContain("This run does not have enough saved data for sensitivity analysis.");
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("retries only historical sensitivity on demand after HTTP %i", async status => {
    const historical = buildAnalysisResult();
    historical.calculations.calculation_summary.planned_test = "z_test";
    seedResultsStores({ analysis: historical, selectedHistoryRunId: "run-1" });
    const exported = mockReportApi();
    const reportApi = vi.mocked(fetch).getMockImplementation()!;
    const requests: string[] = [];
    vi.mocked(fetch).mockImplementation(async (url, init) => {
      if (String(url).endsWith("/sensitivity")) {
        requests.push(String(init?.body));
        if (requests.length === 1) return Response.json({ detail: "Private sensitivity detail" }, {
          status, headers: { "Retry-After": "30" }
        });
      }
      return reportApi(url, init);
    });
    vi.useFakeTimers();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      expect(requests).toHaveLength(1);
      expect(view.container.textContent).not.toContain("Private sensitivity detail");
      expect(view.container.textContent).toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      const retry = findButton(view.container, "Retry");
      expect(retry.disabled).toBe(true);
      await act(async () => { await i18n.changeLanguage("ru"); });
      await act(async () => { await i18n.changeLanguage("en"); });
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(retry.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(retry.disabled).toBe(false);
      expect(requests).toHaveLength(1);
      await click(retry);
      expect(requests).toEqual([requests[0], requests[0]]);
      expect(retry.isConnected).toBe(false);
      expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/live-stats"))).toHaveLength(1);
      expect(useProjectStore.getState().selectedHistoryRunId).toBe("run-1");
      await exportReport(view.container);
      expect(exported.map(report => report.sensitivity)).toEqual([defaultSensitivityData]);
    } finally {
      vi.useRealTimers();
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    {}, { cells: [] }, { cells: [null] }, { cells: [{ mde: 1, power: 0.8, duration_days: 9 }] },
    { cells: [{ ...defaultSensitivityData.cells[0], duration_days: null }] },
    { cells: [{ ...defaultSensitivityData.cells[0], sample_size_per_variant: 0 }] },
    { cells: [{ ...defaultSensitivityData.cells[0], power: 1 }] },
    { cells: [{ ...defaultSensitivityData.cells[0], mde: "1" }] },
    { ...defaultSensitivityData, current_mde: "invalid" }
  ])(
    "keeps invalid sensitivity data out of the report and recovers after a manual retry (%j)",
    async body => {
      seedResultsStores({ analysis: buildAnalysisResult() });
      const exported = mockReportApi();
      const reportApi = vi.mocked(fetch).getMockImplementation()!;
      let attempts = 0;
      vi.mocked(fetch).mockImplementation(async (url, init) => {
        if (String(url).endsWith("/sensitivity") && ++attempts === 1) return Response.json(body);
        return reportApi(url, init);
      });
      const view = await renderIntoDocument(<ResultsPanel />);
      try {
        const retry = findButton(view.container, "Retry");
        expect(retry.disabled).toBe(false);
        await exportReport(view.container);
        expect(exported[0].sensitivity).toBeNull();
        await click(retry);
        expect(attempts).toBe(2);
        expect(retry.isConnected).toBe(false);
        await exportReport(view.container);
        expect(exported[1].sensitivity).toEqual(defaultSensitivityData);
      } finally {
        await view.unmount();
      }
    }
  );

  it("retries with the original metric inputs and cancels that request on a change of run", async () => {
    const draft = cloneInitialState();
    draft.metrics.metric_type = "continuous";
    draft.metrics.std_dev = 12.5;
    useDraftStore.getState().replaceDraft(draft);
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const pending = pendingResponse();
    const exported = mockReportApi();
    const reportApi = vi.mocked(fetch).getMockImplementation()!;
    const requests: RequestInit[] = [];
    vi.mocked(fetch).mockImplementation(async (url, init) => {
      if (!String(url).endsWith("/sensitivity")) return reportApi(url, init);
      requests.push(init!);
      if (requests.length === 1) throw new TypeError("Internal network failure");
      return pending.promise;
    });
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      expect(view.container.textContent).not.toContain("Internal network failure");
      await act(() => useDraftStore.getState().replaceDraft({
        ...draft, metrics: { ...draft.metrics, std_dev: 99 }
      }));
      await click(findButton(view.container, "Retry"));
      expect(requests).toHaveLength(2);
      expect(requests[1].body).toBe(requests[0].body);
      expect(JSON.parse(String(requests[1].body)).std_dev).toBe(12.5);
      await act(() => seedResultsStores({ selectedHistoryRunId: "run-1" }));
      expect(requests[1].signal?.aborted).toBe(true);
      await act(async () => {
        pending.resolve(Response.json(defaultSensitivityData));
        await flushEffects();
      });
      await exportReport(view.container);
      expect(exported.map(report => report.sensitivity)).toEqual([null]);
    } finally {
      await view.unmount();
    }
  });

  it("keeps a late sensitivity response out of a different run's HTML export", async () => {
    seedResultsStores({ analysis: buildAnalysisResult() });
    const pending = pendingResponse();
    const exported = mockReportApi();
    const reportApi = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) =>
      String(url).endsWith("/sensitivity") ? pending.promise : reportApi(url, init)
    );
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith("/sensitivity"))).toBe(true);
      await act(() => seedResultsStores({ selectedHistoryRunId: "run-1" }));
      await act(async () => {
        pending.resolve(Response.json(defaultSensitivityData));
        await flushEffects();
      });
      await exportReport(view.container);
      expect(exported.map((report) => report.sensitivity)).toEqual([null]);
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
      for (const title of ["Categorical outcome", "Paired samples", "Multiple groups", "Survival"]) {
        await openAccordion(view.container, title);
      }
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
      const toggle = await openAccordion(view.container, "Categorical outcome");
      const table = await waitForSelector("#categorical-table") as HTMLTextAreaElement;
      expect(table.closest('[role="region"]')?.getAttribute("aria-labelledby")).toBe(toggle.id);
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
      await openAccordion(view.container, "Paired samples");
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

  it("mounts the power chart on demand and keeps a manual input when its section is collapsed", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "binary" }) });
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await act(async () => { await vi.dynamicImportSettled(); });
      expect(view.container.textContent).not.toContain("Power curve chart");
      expect(view.container.querySelector("#paired-control")).toBeNull();
      await openAccordion(view.container, "Power curve");
      expect(view.container.textContent).toContain("Power curve chart");
      const toggle = await openAccordion(view.container, "Paired samples");
      const field = view.container.querySelector<HTMLTextAreaElement>("#paired-control")!;
      await changeValue(field, "2 5 9");
      await click(toggle);
      expect(toggle.getAttribute("aria-expanded")).toBe("false");
      await click(toggle);
      expect(view.container.querySelector<HTMLTextAreaElement>("#paired-control")?.value).toBe("2 5 9");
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

  it.each([429, 503])("respects the live stats probe's HTTP %i delay across snapshots without an automatic retry", async status => {
    seedResultsStores({ selectedHistoryRunId: "run-1", canMutateBackend: false, isReadOnlySession: true });
    const requests: string[] = [];
    vi.mocked(fetch).mockImplementation(async input => {
      const path = String(input);
      if (!path.endsWith("/live-stats")) return Response.json(defaultSensitivityData);
      requests.push(path);
      if (requests.length === 1) return Response.json({ detail: "Private probe detail" }, {
        status, headers: { "Retry-After": "30" }
      });
      return Response.json({
        experiment_id: "p-1", metric_type: "binary", primary_metric_name: "purchase_conversion",
        exposures_total: 0, conversions_total: 0, comparisons: [], srm: { status: "insufficient_data" }
      });
    });
    vi.useFakeTimers();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      const toggle = await openAccordion(view.container, "Live experiment");
      const live = document.getElementById(toggle.getAttribute("aria-controls")!)!;
      const refresh = findButton(live, "Refresh live stats");
      const synthesize = findButton(view.container, "Synthesize decision");
      expect(refresh.disabled).toBe(true);
      expect(synthesize.disabled).toBe(status === 429);
      expect(live.querySelector('[role="status"]')?.textContent)
        .toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      expect(view.container.textContent).not.toContain("Private probe detail");
      await act(async () => { seedResultsStores({ analysis: buildAnalysisResult(), canMutateBackend: false, isReadOnlySession: true }); });
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(refresh.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(refresh.disabled).toBe(false);
      expect(synthesize.disabled).toBe(false);
      expect(requests).toHaveLength(1);
      await click(refresh);
      expect(requests.map(path => new URL(path, document.baseURI).pathname))
        .toEqual(["/api/v1/experiments/p-1/live-stats", "/api/v1/experiments/p-1/live-stats"]);
      expect(live.textContent).toContain("No exposures recorded yet");
      expect(live.querySelector('[role="status"]')).toBeNull();
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it.each([429, 503])("applies a decision HTTP %i delay to the right requests across projects", async status => {
    const requests: string[] = [];
    vi.mocked(fetch).mockImplementation(async input => {
      const path = new URL(String(input), document.baseURI).pathname;
      if (!/\/(live-stats|decision)$/.test(path)) return Response.json(defaultSensitivityData);
      requests.push(path);
      if (path.endsWith("/live-stats")) return Response.json({ exposures_total: 0 });
      if (path.endsWith("/p-1/decision")) return Response.json({ detail: "Private decision detail" }, {
        status, headers: { "Retry-After": "30" }
      });
      return Response.json({ experiment_id: "p-2", verdict: "keep_running", confidence: "low", reasons: [], blockers: [] });
    });
    vi.useFakeTimers();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await openAccordion(view.container, "Decision readout");
      await click(findButton(view.container, "Synthesize decision"));
      expect(view.container.textContent).not.toContain("Private decision detail");
      expect(findButton(view.container, "Refresh live stats").disabled).toBe(status === 429);
      await act(async () => { seedResultsStores({ activeProject: buildActiveProject("p-2") }); });
      const synthesize = findButton(view.container, "Synthesize decision");
      expect(synthesize.disabled).toBe(true);
      const delay = synthesize.closest(".actions")!.querySelector('[role="status"]');
      expect(delay?.textContent).toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      const expected = ["/api/v1/experiments/p-1/live-stats", "/api/v1/experiments/p-1/decision"];
      if (status === 503) expected.push("/api/v1/experiments/p-2/live-stats");
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(synthesize.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(synthesize.disabled).toBe(false);
      expect(delay?.isConnected).toBe(false);
      expect(requests).toEqual(expected);
      await click(synthesize);
      expect(requests).toEqual([...expected, "/api/v1/experiments/p-2/decision"]);
      expect(view.container.textContent).toContain("Keep running");
      expect(view.container.textContent).not.toContain(delay!.textContent);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("keeps the live stats delay when a manual refresh is followed by a project switch", async () => {
    const requests: string[] = [];
    vi.mocked(fetch).mockImplementation(async input => {
      const path = String(input);
      if (!path.endsWith("/live-stats")) return Response.json(defaultSensitivityData);
      requests.push(new URL(path, document.baseURI).pathname);
      if (requests.length === 2) return new Response(null, { status: 429, headers: { "Retry-After": "30" } });
      return Response.json({
        experiment_id: requests.length === 1 ? "p-1" : "p-2", metric_type: "binary", primary_metric_name: "signup",
        exposures_total: 0, conversions_total: 0, comparisons: [], srm: { status: "insufficient_data" }
      });
    });
    vi.useFakeTimers();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await openAccordion(view.container, "Live experiment");
      await click(findButton(view.container, "Refresh live stats"));
      await act(() => seedResultsStores({ activeProject: buildActiveProject("p-2") }));
      const refresh = findButton(view.container, "Refresh live stats");
      expect(refresh.disabled).toBe(true);
      expect(view.container.textContent).toContain("Too many requests");
      await act(async () => { vi.advanceTimersByTime(30_000); });
      expect(refresh.disabled).toBe(false);
      expect(requests).toHaveLength(2);
      await click(refresh);
      expect(requests).toEqual(["/api/v1/experiments/p-1/live-stats", "/api/v1/experiments/p-1/live-stats",
        "/api/v1/experiments/p-2/live-stats"]);
      expect(view.container.textContent).toContain("No exposures recorded yet");
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it.each([
    ["success", () => Response.json({ experiment_id: "p-1", exposures_total: 50 })],
    ["throttle", () => new Response(null, { status: 429, headers: { "Retry-After": "30" } })]
  ] as const)("ignores a late live probe %s from another experiment while the new probe is pending", async (_, response) => {
    const old = pendingResponse();
    const current = pendingResponse();
    vi.mocked(fetch).mockImplementation(async input => {
      const path = String(input);
      if (!path.endsWith("/live-stats")) return Response.json(defaultSensitivityData);
      return path.endsWith("/p-1/live-stats") ? old.promise : current.promise;
    });
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await openAccordion(view.container, "Live experiment");
      await act(async () => { seedResultsStores({ activeProject: buildActiveProject("p-2") }); });
      await act(() => old.resolve(response()));
      expect(view.container.querySelector("[data-stage]")?.id).toBe("stage-planning");
      expect(view.container.textContent).not.toContain("Too many requests");
      expect(findButton(view.container, "Refresh live stats").disabled).toBe(true);
      expect(findButton(view.container, "Synthesize decision").disabled).toBe(true);
      await act(() => current.resolve(Response.json({ experiment_id: "p-2", exposures_total: 0 })));
      expect(findButton(view.container, "Refresh live stats").disabled).toBe(false);
      expect(findButton(view.container, "Synthesize decision").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("ignores a live count labelled with another experiment's ID", async () => {
    vi.mocked(fetch).mockImplementation(async input => Response.json(String(input).endsWith("/live-stats")
      ? { experiment_id: "p-2", exposures_total: 42 } : defaultSensitivityData));
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      expect(view.container.querySelector("[data-stage]")?.id).toBe("stage-planning");
      expect(findButton(view.container, "Refresh live stats").disabled).toBe(false);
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

  it.each(["unsaved draft", "snapshot save failed"])("exports only the displayed analysis after %s", async (origin) => {
    const project = buildActiveProject();
    seedResultsStores({ activeProject: project });
    const projectId = origin === "unsaved draft" ? null : project.id;
    useAnalysisStore.getState().linkResultToProject(projectId, null);
    const exportText = vi.fn().mockResolvedValue("Exported.");
    useProjectStore.setState({ exportReport: exportText });
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await click(findButton(view.container, "Export"));
      for (const label of ["Export PDF", "CSV Data", "Excel Workbook"]) {
        expect.soft(findButton(view.container, label).disabled, label).toBe(true);
      }
      await click(findButton(view.container, "Export Markdown"));
      expect(exportText).toHaveBeenCalledWith(useAnalysisStore.getState().analysisResult!.report, "markdown", projectId, null);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["pdf", "Export PDF"],
    ["csv", "CSV Data"],
    ["xlsx", "Excel Workbook"]
  ])("downloads the selected historical run as %s", async (format, label) => {
    const project = { ...buildActiveProject(), last_analysis_run_id: "newer-run" };
    seedResultsStores({ activeProject: project, selectedHistoryRunId: "run-1", isReadOnlySession: true });
    mockReportApi();
    const view = await renderIntoDocument(<ResultsPanel />);
    try {
      await click(findButton(view.container, "Export"));
      await click(findButton(view.container, label));
      const downloads = vi.mocked(fetch).mock.calls
        .map(([url]) => new URL(String(url), window.location.href))
        .filter((url) => url.pathname === `/api/v1/projects/${project.id}/report/${format}`);
      expect(downloads.map((url) => url.searchParams.get("analysis_run_id"))).toEqual(["run-1"]);
    } finally {
      await view.unmount();
    }
  });
});
