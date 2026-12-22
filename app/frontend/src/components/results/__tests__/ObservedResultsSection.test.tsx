// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ObservedResultsSection from "../ObservedResultsSection";
import { clearApiSessionToken } from "../../../lib/api";
import { LEGACY_RESULTS_LINEAGE_DISCLOSURE, browserDraftStorageKey, cloneInitialState } from "../../../lib/experiment";
import { useAnalysisStore } from "../../../stores/analysisStore";
import { readDraftBootstrap, useDraftStore } from "../../../stores/draftStore";
import { changeValue, click, findButton, flushEffects, flushLazy, renderIntoDocument } from "../../../test/dom";
import { useProjectStore } from "../../../stores/projectStore";
import { buildActiveProject, buildAnalysisResult, buildProjectHistory, descriptiveTrimmedResult, pendingResponse, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

async function runBinaryAnalysis(container: HTMLElement) {
  for (const [field, value] of [
    ["control-conversions", "10"], ["control-users", "100"],
    ["treatment-conversions", "14"], ["treatment-users", "100"]
  ]) {
    await changeValue(container.querySelector<HTMLInputElement>(`#results-${field}`)!, value);
  }
  await click(findButton(container, "Analyze results"));
}

const binaryResult = {
  metric_type: "binary" as const, observed_effect: 4, observed_effect_relative: 40,
  control_rate: 10, treatment_rate: 14, ci_level: 0.95, ci_lower: -5, ci_upper: 13,
  p_value: 0.38, test_statistic: 0.87, is_significant: false, power_achieved: 0.14,
  verdict: "Inconclusive", interpretation: "Four percentage points."
};

describe("ObservedResultsSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
    useDraftStore.setState(useDraftStore.getInitialState(), true);
    localStorage.removeItem(browserDraftStorageKey);
    vi.unstubAllGlobals();
  });

  it.each([
    ["empty body", new Response(null, { status: 204 })],
    ["invalid JSON", new Response("<html>Unavailable</html>")],
    ["missing statistics", Response.json({ metric_type: "binary" })],
    ["different method", Response.json({ ...binaryResult, metric_type: "fisher_exact" })],
    ["partial inference", Response.json({ ...binaryResult, p_value: null })],
    ["invalid probability", Response.json({ ...binaryResult, p_value: 2 })],
    ["unsupported lineage", Response.json({ ...binaryResult, lineage: { ...LEGACY_RESULTS_LINEAGE_DISCLOSURE, is_verifiable_evidence: true } })]
  ] as const)("rejects an unusable analysis response (%s) and accepts a valid retry", async (_label, response) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(response).mockResolvedValueOnce(Response.json(binaryResult)));
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      await runBinaryAnalysis(view.container);
      expect(view.container.querySelector(".error")?.textContent).toBe("Results analysis unavailable.");
      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(findButton(view.container, "Save to project").disabled).toBe(true);
      await click(findButton(view.container, "Analyze results"));
      expect(view.container.querySelector(".error")).toBeNull();
      expect(onChange).toHaveBeenLastCalledWith(binaryResult);
      expect(findButton(view.container, "Save to project").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("saves the last successful input and result together after a malformed recalculation", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult))
      .mockResolvedValueOnce(Response.json(null)).mockResolvedValueOnce(Response.json(buildActiveProject()));
    vi.stubGlobal("fetch", fetchMock);
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      await runBinaryAnalysis(view.container);
      await changeValue(view.container.querySelector("#results-control-conversions")!, "12");
      await click(findButton(view.container, "Analyze results"));
      expect(view.container.querySelector(".error")?.textContent).toBe("Results analysis unavailable.");
      expect(onChange).toHaveBeenLastCalledWith(binaryResult);
      await click(findButton(view.container, "Save to project"));
      const saved = JSON.parse(String(fetchMock.mock.calls[2][1]?.body)).additional_context.observed_results;
      expect(saved.analysis).toEqual(binaryResult);
      expect(saved.request.binary.control_conversions).toBe(10);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { metricType: "binary", pValue: 0.05039, significant: true, lower: 0.000001, interval: "[0.000001 pp, 13.0000 pp]" },
    { metricType: "continuous", pValue: 0.05041, significant: false, lower: -0.000001, interval: "[-0.000001, 13.0000]" }
  ] as const)("shows the submitted threshold and confidence interval for $metricType", async ({
    metricType, pValue, significant, lower, interval
  }) => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType }) });
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...binaryResult, metric_type: metricType, p_value: pValue, is_significant: significant,
      ci_lower: lower, ci_level: 0.9496
    }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      const alphaInput = view.container.querySelector<HTMLInputElement>(`#results-alpha-${metricType}`)!;
      await changeValue(alphaInput, "0.0504");
      expect(alphaInput.validity.valid).toBe(true);
      if (metricType === "binary") {
        await runBinaryAnalysis(view.container);
      } else {
        for (const [field, value] of [
          ["control-mean", "10"], ["control-std", "0.000002"], ["control-n", "100"],
          ["treatment-mean", "14"], ["treatment-std", "0.000002"], ["treatment-n", "100"]
        ]) {
          await changeValue(view.container.querySelector<HTMLInputElement>(`#results-${field}`)!, value);
        }
        expect(view.container.querySelectorAll("input:invalid")).toHaveLength(0);
        await click(findButton(view.container, "Analyze results"));
      }
      expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))[metricType].alpha).toBe(0.0504);
      const cardValue = (title: string) => Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === title)?.nextElementSibling?.textContent;
      expect(cardValue("p-value")).toBe(String(pValue));
      expect(cardValue("94.96% CI")).toBe(interval);
      expect(view.container.querySelector('[role="img"]')?.getAttribute("aria-label")).toContain(
        `confidence interval from ${significant ? "+" : ""}${lower}`
      );

      await changeValue(alphaInput, significant ? "0.01" : "0.08");
      expect(cardValue("p-value")).toBe(String(pValue));
      expect(cardValue("94.96% CI")).toBe(interval);
    } finally {
      await view.unmount();
    }
  });

  it("restores the inputs for a damaged saved calculation and lets the user recalculate", async () => {
    const draft = cloneInitialState();
    const observed_results = {
      request: { metric_type: "binary", binary: { control_conversions: 10, control_users: 100, treatment_conversions: 14, treatment_users: 100 } },
      analysis: { ...binaryResult, power_achieved: "unavailable" }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify({ ...draft, additional_context: { ...draft.additional_context, observed_results } }));
    useDraftStore.getState().readDraftBootstrap();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult)));
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      expect(view.container.querySelector<HTMLInputElement>("#results-control-conversions")?.value).toBe("10");
      expect(view.container.querySelector(".error")?.textContent).toBe("Results analysis unavailable.");
      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(findButton(view.container, "Save to project").disabled).toBe(true);
      await click(findButton(view.container, "Analyze results"));
      expect(onChange).toHaveBeenLastCalledWith(binaryResult);
    } finally {
      await view.unmount();
    }
  });

  it("keeps confirmed observed results in the next project save and the restored browser draft", async () => {
    useDraftStore.getState().updateDraftField("project.project_name", "Current experiment");
    // Another tab can replace the stored copy while this wizard still has its own draft.
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(cloneInitialState()));
    const project = buildActiveProject();
    const analysis = { ...binaryResult, lineage: LEGACY_RESULTS_LINEAGE_DISCLOSURE };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(analysis))
      .mockResolvedValueOnce(Response.json(project)).mockResolvedValueOnce(Response.json(project))
      .mockResolvedValueOnce(Response.json(buildProjectHistory(buildAnalysisResult())))
      .mockResolvedValueOnce(Response.json({ project_id: project.id, revisions: [] }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await click(findButton(view.container, "Save to project"));
      const first = JSON.parse(String(fetchMock.mock.calls[1][1]?.body));
      expect(first.project.project_name).toBe("Current experiment");
      const saved = first.additional_context.observed_results;
      expect(saved.analysis).toEqual(analysis);
      expect(readDraftBootstrap().form.additional_context.observed_results).toEqual(saved);
      expect(useProjectStore.getState().hasUnsavedChanges).toBe(false);

      useDraftStore.getState().updateDraftField("project.project_name", "Renamed experiment");
      await act(async () => {
        const outcome = await useProjectStore.getState().saveProject(useDraftStore.getState().draft, null, null);
        expect(outcome?.savedProjectId).toBe(project.id);
      });
      expect(fetchMock.mock.calls[2][1]?.method).toBe("PUT");
      const next = JSON.parse(String(fetchMock.mock.calls[2][1]?.body));
      expect(next.project.project_name).toBe("Renamed experiment");
      expect(next.additional_context.observed_results).toEqual(saved);
    } finally {
      await view.unmount();
    }
  });

  it("preserves edits made while saving results and marks them as unsaved", async () => {
    const save = pendingResponse();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult)).mockReturnValueOnce(save.promise));
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await click(findButton(view.container, "Save to project"));
      useDraftStore.getState().updateDraftField("additional_context.llm_context", "Edited during save");
      expect(await useProjectStore.getState().saveProject(useDraftStore.getState().draft, null, null)).toBeNull();
      expect(fetch).toHaveBeenCalledTimes(2);
      await act(() => save.resolve(Response.json(buildActiveProject())));
      const { additional_context } = useDraftStore.getState().draft;
      expect(additional_context.llm_context).toBe("Edited during save");
      expect(additional_context.observed_results?.analysis).toEqual(binaryResult);
      expect(useProjectStore.getState().hasUnsavedChanges).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it.each(["failed save", "switched project", "restored revision"])("keeps the current draft intact after a %s", async (outcome) => {
    const save = pendingResponse();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult)).mockReturnValueOnce(save.promise));
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await click(findButton(view.container, "Save to project"));
      if (outcome === "switched project") {
        await act(() => seedResultsStores({ activeProject: buildActiveProject("p-2") }));
      } else if (outcome === "restored revision") {
        const revision = cloneInitialState();
        revision.project.project_name = "Restored revision";
        useDraftStore.getState().replaceDraft(revision, { markDirty: true });
      }
      const draft = useDraftStore.getState().draft;
      await act(() => save.resolve(outcome === "failed save"
        ? Response.json({ detail: "Save failed" }, { status: 500 })
        : Response.json(buildActiveProject())));
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(useProjectStore.getState().activeProjectId).toBe(outcome === "switched project" ? "p-2" : "p-1");
      if (outcome === "failed save") expect(view.container.textContent).toContain("Save failed");
      if (outcome === "restored revision") expect(useProjectStore.getState().hasUnsavedChanges).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it.each(["method", "conversions"] as const)("can rerun after editing %s while an observed analysis is pending", async (edit) => {
    const first = pendingResponse();
    const second = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
      .mockResolvedValueOnce(Response.json(buildActiveProject()));
    vi.stubGlobal("fetch", fetchMock);
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      await runBinaryAnalysis(view.container);
      const run = findButton(view.container, "Analyzing...");
      const changedMethod = edit === "method";
      if (changedMethod) {
        await click(findButton(view.container, "Fisher's exact (small samples)"));
      } else {
        await changeValue(view.container.querySelector("#results-treatment-conversions")!, "17");
      }
      expect(run.disabled).toBe(false);
      await click(run);
      const submitted = JSON.parse(String(fetchMock.mock.calls[1][1]?.body));
      expect(submitted.metric_type).toBe(changedMethod ? "fisher_exact" : "binary");
      expect(submitted.binary.treatment_conversions).toBe(changedMethod ? 14 : 17);

      await act(() => first.resolve(changedMethod
        ? Response.json({ ...binaryResult, verdict: "Superseded result" })
        : Response.json({ detail: "Superseded error" }, { status: 422 })));
      expect(run.disabled).toBe(true);
      expect(view.container.textContent).not.toContain("Superseded");
      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(findButton(view.container, "Save to project").disabled).toBe(true);

      const current = { ...binaryResult, metric_type: submitted.metric_type, verdict: "Updated result" };
      await act(() => second.resolve(Response.json(current)));
      expect(onChange).toHaveBeenLastCalledWith(current);
      await click(findButton(view.container, "Save to project"));
      const saved = JSON.parse(String(fetchMock.mock.calls[2][1]?.body)).additional_context.observed_results;
      expect(saved).toMatchObject({ request: submitted, analysis: current });
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "error"])("ignores a late analysis %s after switching projects", async (outcome) => {
    const first = pendingResponse();
    const second = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
      .mockResolvedValueOnce(Response.json({ ...buildActiveProject("p-2"), project_name: "Second project" }));
    vi.stubGlobal("fetch", fetchMock);
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      await runBinaryAnalysis(view.container);
      await act(() => seedResultsStores({ activeProject: buildActiveProject("p-2") }));
      await runBinaryAnalysis(view.container);
      await act(() => first.resolve(outcome === "success"
        ? Response.json({ ...binaryResult, verdict: "First project result" })
        : Response.json({ detail: "First project error" }, { status: 500 })));

      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(view.container.textContent).not.toContain("First project");
      expect(findButton(view.container, "Save to project").disabled).toBe(true);
      expect(findButton(view.container, "Analyzing...").disabled).toBe(true);

      const current = { ...binaryResult, verdict: "Second project result" };
      await act(() => second.resolve(Response.json(current)));
      expect(onChange).toHaveBeenLastCalledWith(current);
      await click(findButton(view.container, "Save to project"));
      const [url, init] = fetchMock.mock.calls[2];
      expect(String(url)).toMatch(/\/projects\/p-2$/);
      expect(JSON.parse(String(init?.body)).additional_context.observed_results.analysis).toEqual(current);
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "error"])("can save results in a new session before an old save returns (%s)", async outcome => {
    const oldSave = pendingResponse();
    const newSave = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult))
      .mockReturnValueOnce(oldSave.promise)
      .mockResolvedValueOnce(Response.json({ status: "ok", service: "test", version: "1", environment: "test" }))
      .mockResolvedValueOnce(Response.json({
        status: "ok", auth: { enabled: true, session_can_write: true, accepted_headers: [], read_only_methods: [] },
        storage: {}, frontend: {}, llm: {}, logging: {}, guards: {}, runtime: {}
      }))
      .mockResolvedValueOnce(Response.json({ projects: [buildActiveProject()] }))
      .mockReturnValueOnce(newSave.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await click(findButton(view.container, "Save to project"));
      await act(async () => {
        useProjectStore.getState().updateApiTokenDraft("replacement");
        await useProjectStore.getState().saveRuntimeApiToken();
      });
      expect(useProjectStore.getState().canMutateBackend).toBe(true);
      const saveButton = findButton(view.container, "Save to project");
      expect(saveButton.disabled).toBe(false);
      await click(saveButton);
      expect(fetchMock.mock.calls[5][1]?.method).toBe("PUT");
      await act(() => oldSave.resolve(outcome === "success"
        ? Response.json({ ...buildActiveProject(), project_name: "Previous session" })
        : Response.json({ detail: "Previous session failed" }, { status: 500 })));
      expect(view.container.textContent).not.toContain("Previous session");
      expect(findButton(view.container, "Saving...").disabled).toBe(true);
      await act(() => newSave.resolve(Response.json(buildActiveProject())));
      expect(view.container.textContent).toContain("Observed results were saved to project Stored checkout test.");
      expect(findButton(view.container, "Save to project").disabled).toBe(false);
    } finally {
      clearApiSessionToken();
      await view.unmount();
    }
  });

  it.each(["success", "error"])("ignores a late save %s after opening a history run", async (outcome) => {
    const save = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(binaryResult))
      .mockReturnValueOnce(save.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await click(findButton(view.container, "Save to project"));
      expect(fetchMock.mock.calls[1][1]?.method).toBe("PUT");
      await act(() => seedResultsStores({ selectedHistoryRunId: "run-1" }));
      await act(() => save.resolve(outcome === "success"
        ? Response.json({ ...buildActiveProject(), project_name: "Previous draft" })
        : Response.json({ detail: "Previous draft save failed" }, { status: 500 })));
      expect(view.container.textContent).not.toContain("Previous draft");
      expect(findButton(view.container, "Save to project").disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it("cannot save the previous project's result while the next project loads its plan", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json(binaryResult)));
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      await runBinaryAnalysis(view.container);
      expect(findButton(view.container, "Save to project").disabled).toBe(false);
      const nextProject = buildActiveProject("p-2");
      await act(() => useProjectStore.setState({ activeProject: nextProject, activeProjectId: nextProject.id }));
      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(view.container.textContent).not.toContain(binaryResult.interpretation);
      expect(view.container.querySelector<HTMLButtonElement>("button.btn.ghost:not(:disabled)")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["p-1", null])("keeps an unlinked plan from %s out of a newly opened project", async (originId) => {
    useAnalysisStore.setState({ resultsProjectId: null });
    useProjectStore.setState({ activeProjectId: originId, activeProject: originId ? buildActiveProject(originId) : null });
    const draft = cloneInitialState();
    draft.additional_context.observed_results = {
      request: { metric_type: "binary", binary: { control_conversions: 10, control_users: 100, treatment_conversions: 14, treatment_users: 100 } },
      analysis: binaryResult
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const onChange = vi.fn();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={onChange} />);
    try {
      expect(view.container.textContent).toContain(binaryResult.interpretation);
      await act(() => useProjectStore.setState({ activeProject: buildActiveProject("p-2"), activeProjectId: "p-2" }));
      expect(onChange).toHaveBeenLastCalledWith(null);
      expect(view.container.textContent).not.toContain(binaryResult.interpretation);
    } finally {
      localStorage.removeItem(browserDraftStorageKey);
      await view.unmount();
    }
  });

  it("keeps an in-flight calculation when its own draft is first saved as a project", async () => {
    useAnalysisStore.setState({ resultsProjectId: null });
    useProjectStore.setState({ activeProject: null, activeProjectId: null });
    const calculation = pendingResponse();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockReturnValueOnce(calculation.promise));
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await runBinaryAnalysis(view.container);
      await act(() => useProjectStore.setState({ isSavingProject: true, activeProject: buildActiveProject("p-1"), activeProjectId: "p-1" }));
      await act(() => useProjectStore.setState({ isSavingProject: false }));
      await act(() => useAnalysisStore.setState({ resultsProjectId: "p-1" }));
      await act(() => calculation.resolve(Response.json(binaryResult)));
      expect(view.container.textContent).toContain(binaryResult.interpretation);
      expect(findButton(view.container, "Save to project").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("renders the post-test form for actual results", async () => {
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Enter actual experiment results");
      expect(view.container.textContent).toContain("Control conversions");
      expect(view.container.textContent).toContain("Analyze results");
    } finally {
      await view.unmount();
    }
  });

  it.each(["binary", "continuous"] as const)("requires two observations in each arm before submitting a %s analysis", async (metricType) => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType }) });
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(Response.json({ ...binaryResult, metric_type: metricType }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      const input = (id: string) => view.container.querySelector<HTMLInputElement>(`#results-${id}`)!;
      const fields = metricType === "binary" ? ["conversions"] : ["mean", "std"];
      const sizeField = metricType === "binary" ? "users" : "n";
      for (const arm of ["control", "treatment"]) {
        for (const field of fields) await changeValue(input(`${arm}-${field}`), "1");
        await changeValue(input(`${arm}-${sizeField}`), "2");
      }
      const analyze = findButton(view.container, "Analyze results");
      for (const arm of ["control", "treatment"]) {
        const size = input(`${arm}-${sizeField}`);
        await changeValue(size, "1");
        await click(analyze);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(size.validity.rangeUnderflow).toBe(true);
        await changeValue(size, "2");
      }
      await click(analyze);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const request = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
      expect(request[metricType]).toMatchObject({ [`control_${sizeField}`]: 2, [`treatment_${sizeField}`]: 2 });
    } finally {
      await view.unmount();
    }
  });

  it("offers the Mann–Whitney test only for continuous plans, not binary", async () => {
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> no non-parametric toggle.
      expect(view.container.textContent).not.toContain("Mann–Whitney (non-parametric)");
    } finally {
      await view.unmount();
    }
  });

  it("offers Fisher's exact as the alternative test on a binary plan", async () => {
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> the exact small-sample alternative is offered.
      expect(view.container.textContent).toContain("Fisher's exact (small samples)");
      expect(view.container.textContent).not.toContain("Fisher's exact (small samples)Mann");
    } finally {
      await view.unmount();
    }
  });

  it("renders an undefined binary relative lift as n/a", async () => {
    const response = {
      metric_type: "binary",
      observed_effect: 1,
      observed_effect_relative: null,
      control_rate: 0,
      treatment_rate: 1,
      ci_lower: 0.4048,
      ci_upper: 1.8309,
      ci_level: 0.95,
      p_value: 0.0015,
      test_statistic: 3.17,
      is_significant: true,
      power_achieved: 0.88,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation: "Treatment improved conversion from a zero control rate."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      const byId = (id: string) => view.container.querySelector<HTMLInputElement>(`#${id}`)!;
      await changeValue(byId("results-control-conversions"), "0");
      await changeValue(byId("results-control-users"), "1000");
      await changeValue(byId("results-treatment-conversions"), "10");
      await changeValue(byId("results-treatment-users"), "1000");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      const relativeChangeCard = Array.from(view.container.querySelectorAll(".card")).find(
        (card) => card.querySelector("strong")?.textContent === "Relative change"
      );
      expect(relativeChangeCard?.textContent).toBe("Relative changen/a");
    } finally {
      await view.unmount();
    }
  });

  it("runs a Fisher's exact analysis from the 2x2 counts on a binary plan", async () => {
    const response = {
      metric_type: "fisher_exact",
      observed_effect: -63.3333,
      observed_effect_relative: -79.17,
      control_rate: 80,
      treatment_rate: 16.6667,
      ci_lower: -90,
      ci_upper: -36,
      ci_level: 0.95,
      p_value: 0.034965,
      test_statistic: 20,
      is_significant: true,
      power_achieved: 0.7,
      verdict: "Statistically significant change at alpha=0.050",
      interpretation:
        "Fisher's exact two-sided p-value 0.034965; result is statistically significant. Odds-ratio mid-p 95.0% CI [1.3420, 526.3952].",
      effect_size: 20,
      effect_size_label: "odds ratio",
      effect_size_ci_lower: 1.342,
      effect_size_ci_upper: 526.3952
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Fisher's exact (small samples)"));
      await flushEffects();

      const byId = (id: string) => view.container.querySelector<HTMLInputElement>(`#${id}`)!;
      await changeValue(byId("results-control-conversions"), "8");
      await changeValue(byId("results-control-users"), "10");
      await changeValue(byId("results-treatment-conversions"), "1");
      await changeValue(byId("results-treatment-users"), "6");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("fisher_exact");
      expect(body.binary).toEqual({
        control_conversions: 8,
        control_users: 10,
        treatment_conversions: 1,
        treatment_users: 6,
        alpha: 0.05
      });

      // The odds-ratio effect size is surfaced with its label and its mid-p confidence interval.
      expect(view.container.textContent).toContain("odds ratio");
      expect(view.container.textContent).toContain("Fisher's exact two-sided p-value");
      expect(view.container.textContent).toContain("1.3420");
      expect(view.container.textContent).toContain("526.3952");

      // Responses saved before the lineage contract existed still fail closed in the UI.
      const lineageDisclosure = view.container.querySelector(
        '[role="note"][aria-labelledby="observed-results-lineage-title"]'
      );
      expect(lineageDisclosure).not.toBeNull();
      expect(lineageDisclosure?.textContent).toContain("Partial evidence lineage");
      expect(lineageDisclosure?.textContent).toContain("0 of 5 required references available");
      for (const missingReference of ["Protocol", "Metric", "Query", "Source", "Runner"]) {
        expect(lineageDisclosure?.textContent).toContain(missingReference);
      }
      expect(lineageDisclosure?.textContent).toContain("not verifiable Trialmark evidence");
    } finally {
      await view.unmount();
    }
  });

  it("restores a rounded Fisher result with the confidence level of its saved request", async () => {
    const draft = cloneInitialState();
    draft.additional_context.observed_results = {
      request: { metric_type: "fisher_exact", binary: {
        control_conversions: 8, control_users: 10, treatment_conversions: 1, treatment_users: 6, alpha: 0.034965
      } },
      analysis: { ...binaryResult, metric_type: "fisher_exact", ci_level: 0.965, p_value: 0.034965, is_significant: false }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      expect(view.container.textContent).toContain("96.5035% CI");
      expect(view.container.textContent).toContain("≥ 0.034965");
      await changeValue(view.container.querySelector<HTMLInputElement>("#results-alpha-binary")!, "0.05");
      expect(view.container.textContent).toContain("96.5035% CI");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    {
      metricType: "fisher_exact", testLabel: "Fisher's exact (small samples)",
      controlConversions: "8", treatmentConversions: "0", pValue: 0.05039, significant: true,
      estimate: null, lower: 1.00001, upper: null, estimateLabel: "∞", interval: "94.96% CI: [1.00001, ∞]"
    },
    {
      metricType: "boschloo_exact", testLabel: "Boschloo's exact (unconditional)",
      controlConversions: "0", treatmentConversions: "6", pValue: 0.05041, significant: false,
      estimate: 0, lower: 0, upper: 0.99999, estimateLabel: "0", interval: "94.96% CI: [0, 0.99999]"
    },
    {
      metricType: "barnard_exact", testLabel: "Barnard's exact (unconditional)",
      controlConversions: "0", treatmentConversions: "0", pValue: 1, significant: false,
      estimate: null, lower: null, upper: null, estimateLabel: "—", interval: undefined
    },
    {
      metricType: "fisher_exact", testLabel: "Fisher's exact (small samples)",
      controlConversions: "20000", treatmentConversions: "0", users: "20001", pValue: 0, significant: true,
      estimate: null, lower: null, upper: null, estimateLabel: "∞", interval: undefined
    }
  ])("shows the odds ratio and submitted significance threshold for $metricType ($estimateLabel)", async ({
    metricType, testLabel, controlConversions, treatmentConversions, users = "10", pValue, significant,
    estimate, lower, upper, estimateLabel, interval
  }) => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...binaryResult, metric_type: metricType, p_value: pValue, is_significant: significant, ci_level: 0.9496,
      test_statistic: 0, effect_size: estimate, effect_size_ci_lower: lower, effect_size_ci_upper: upper,
      effect_size_label: "odds ratio"
    }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await click(findButton(view.container, testLabel));
      for (const [field, value] of [
        ["control-conversions", controlConversions], ["control-users", users],
        ["treatment-conversions", treatmentConversions], ["treatment-users", users], ["alpha-binary", "0.0504"]
      ]) {
        await changeValue(view.container.querySelector<HTMLInputElement>(`#results-${field}`)!, value);
      }
      await click(findButton(view.container, "Analyze results"));

      expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).binary.alpha).toBe(0.0504);
      const cardHeading = (title: string) => Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === title);
      const pValueLabel = pValue === 0 ? "< 0.001" : String(pValue);
      expect.soft(cardHeading("p-value")?.nextElementSibling?.textContent).toBe(pValueLabel);
      expect.soft(cardHeading("odds ratio")?.nextElementSibling?.textContent).toBe(estimateLabel);
      expect.soft(cardHeading("odds ratio")?.nextElementSibling?.nextElementSibling?.textContent).toBe(interval);
      expect.soft(cardHeading("Test statistic")).toBeUndefined();

      await changeValue(view.container.querySelector<HTMLInputElement>("#results-alpha-binary")!, "0.05");
      expect(cardHeading("p-value")?.nextElementSibling?.textContent).toBe(pValueLabel);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { test: "Mann–Whitney (non-parametric)", metricType: "mann_whitney" },
    { test: "Bootstrap / permutation", metricType: "bootstrap" },
    { test: "Quantile effect", metricType: "quantile", parameter: { field: "quantile", value: "0.995" } },
    { test: "Trimmed t (robust)", metricType: "trimmed_t", parameter: { field: "trim", value: "0.495" } }
  ] as const)("uses the submitted alpha for $metricType", async ({ test, metricType, parameter }) => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...binaryResult, metric_type: metricType, ci_level: 0.983326, p_value: 0.01667384780012071, is_significant: true
    }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await click(findButton(view.container, test));
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#results-mw-control")!, "1 2 3 4");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#results-mw-treatment")!, "5 6 7 8");
      const alpha = view.container.querySelector<HTMLInputElement>("#results-alpha-ranked")!;
      await changeValue(alpha, "0.016674");
      expect.soft(alpha.validity.valid).toBe(true);
      if (parameter) {
        const input = view.container.querySelector<HTMLInputElement>(`#results-${parameter.field}-ranked`)!;
        await changeValue(input, parameter.value);
        expect.soft(input.validity.valid).toBe(true);
      }

      await click(findButton(view.container, "Analyze results"));
      const request = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
      expect(request.metric_type).toBe(metricType);
      expect(request.ranked.alpha).toBe(0.016674);
      if (parameter) {
        expect(request.ranked[parameter.field]).toBe(Number(parameter.value));
      }
      const pValue = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === "p-value")?.nextElementSibling;
      expect.soft(pValue?.textContent).toBe("0.01667384780012071");
      expect.soft(view.container.textContent).toContain("98.3326% CI");
      await changeValue(alpha, "0.08");
      expect.soft(pValue?.textContent).toBe("0.01667384780012071");
      expect.soft(view.container.textContent).toContain("98.3326% CI");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["mann_whitney", undefined, 0.95, "95% CI", "≥ 0.05"],
    ["bootstrap", 0.016674, 0.9833, "98.3326% CI", "≥ 0.016674"],
    ["quantile", 0.016674, 0.9833, "98.3326% CI", "≥ 0.016674"],
    ["trimmed_t", 0.016674, 0.9833, "98.3326% CI", "≥ 0.016674"]
  ] as const)("restores the analyzed threshold and confidence level for %s", async (metricType, alpha, ciLevel, ciLabel, pLabel) => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.calculation_summary.alpha = 0.08;
    seedResultsStores({ analysis });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "continuous";
    draft.additional_context.observed_results = {
      request: {
        metric_type: metricType,
        ranked: { control_values: [1, 2, 3, 4], treatment_values: [5, 6, 7, 8], alpha }
      },
      analysis: { ...binaryResult, metric_type: metricType, ci_level: ciLevel, p_value: alpha ?? 0.05 }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      expect.soft(view.container.querySelector<HTMLInputElement>("#results-alpha-ranked")?.value).toBe(String(alpha ?? 0.05));
      expect.soft(view.container.textContent).toContain(ciLabel);
      expect(view.container.textContent).toContain(`p-value${pLabel}`);
    } finally {
      await view.unmount();
    }
  });

  it("runs a Mann–Whitney analysis from raw samples on a continuous plan", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const response = {
      metric_type: "mann_whitney",
      observed_effect: 5,
      observed_effect_relative: 90,
      ci_lower: 2,
      ci_upper: 8,
      ci_level: 0.95,
      p_value: 0.005075,
      test_statistic: 2.8022,
      is_significant: true,
      power_achieved: 0.8,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation: "Treatment median 10.5000 vs control 5.5000. Mann–Whitney U 87.5.",
      effect_size: 0.75,
      effect_size_label: "rank-biserial correlation"
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // Continuous plan -> the test selector is offered; switch to the non-parametric test.
      await click(findButton(view.container, "Mann–Whitney (non-parametric)"));
      await flushEffects();

      const textareas = view.container.querySelectorAll<HTMLTextAreaElement>("textarea");
      expect(textareas.length).toBe(2);
      await changeValue(textareas[0], "1, 2, 3, 4, 5, 6, 7, 8, 9, 10");
      await changeValue(textareas[1], "6 7 8 9 10 11 12 13 14 15");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("mann_whitney");
      expect(body.ranked.control_values).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
      expect(body.ranked.treatment_values).toEqual([6, 7, 8, 9, 10, 11, 12, 13, 14, 15]);

      // The non-parametric effect size is surfaced.
      expect(view.container.textContent).toContain("rank-biserial correlation");
      expect(view.container.textContent).toContain("Mann–Whitney U 87.5");
    } finally {
      await view.unmount();
    }
  });

  it.each(["binary", "count"] as const)("runs a Poisson rate analysis from events over exposure on a %s plan", async (plan) => {
    const analysis = buildAnalysisResult({ metricType: plan });
    analysis.calculations.calculation_summary.alpha = 0.016674;
    seedResultsStores({ analysis });
    const response = {
      metric_type: "count",
      observed_effect: 0.15,
      observed_effect_relative: 150,
      ci_lower: 0.034,
      ci_upper: 0.266,
      ci_level: 0.983326,
      p_value: 0.01667384780012071,
      test_statistic: 2.5,
      is_significant: true,
      power_achieved: 0.7,
      verdict: "Statistically significant change at alpha=0.016674",
      interpretation: "Rate ratio 2.5000. Poisson exact two-sided p-value 0.01667384780012071; result is statistically significant.",
      effect_size: 2.5,
      effect_size_label: "rate ratio"
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      const rateButton = findButton(view.container, "Rate (Poisson)");
      if (plan === "binary") {
        await click(rateButton);
        await flushEffects();
      }
      expect(rateButton.getAttribute("aria-pressed")).toBe("true");

      const byId = (id: string) => view.container.querySelector<HTMLInputElement>(`#${id}`)!;
      const alpha = byId("results-alpha-count");
      expect(alpha.value).toBe("0.016674");
      await changeValue(byId("results-control-events"), "10");
      await changeValue(byId("results-control-exposure"), "0.00005");
      await changeValue(byId("results-treatment-events"), "25");
      await changeValue(byId("results-treatment-exposure"), "0.00005");
      expect.soft(alpha.validity.valid).toBe(true);
      expect.soft(byId("results-control-exposure").validity.valid).toBe(true);
      expect.soft(byId("results-treatment-exposure").validity.valid).toBe(true);

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("count");
      expect(body.count).toEqual({
        control_events: 10,
        control_exposure: 0.00005,
        treatment_events: 25,
        treatment_exposure: 0.00005,
        alpha: 0.016674
      });

      expect(view.container.textContent).toContain("rate ratio");
      expect(view.container.textContent).toContain("Poisson exact two-sided p-value");
      const pValue = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === "p-value")?.nextElementSibling;
      expect(pValue?.textContent).toBe(String(response.p_value));
      expect(view.container.textContent).toContain("98.3326% CI");
      await changeValue(alpha, "0.01");
      expect(pValue?.textContent).toBe(String(response.p_value));
    } finally {
      await view.unmount();
    }
  });

  it("keeps a small saved rate change visible in both ratio cards", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "count" }) });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "count";
    const ratio = 100000 / 100001;
    draft.additional_context.observed_results = {
      request: {
        metric_type: "count",
        count: { control_events: 1, treatment_events: 1, control_exposure: 100000, treatment_exposure: 100001 }
      },
      analysis: {
        ...binaryResult, metric_type: "count", observed_effect: -1 / 10000100000,
        observed_effect_relative: -100 / 100001, control_rate: null, treatment_rate: null,
        test_statistic: ratio, effect_size: ratio, effect_size_label: "rate ratio"
      }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      const cardValue = (title: string) => Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === title)?.nextElementSibling?.textContent;
      expect.soft(cardValue("Test statistic")).toBe("0.99999");
      expect.soft(cardValue("rate ratio")).toBe("0.99999");
      expect(Number.parseFloat(cardValue("Relative change")!)).toBeCloseTo(-100 / 100001, 12);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0, 5, null, "—", "—"],
    [5, 0, 0, "0", "0"],
    [0, 0, null, "—", undefined]
  ] as const)("distinguishes a missing rate ratio from zero for saved event counts %i vs %i", async (
    control, treatment, ratio, statistic, estimate
  ) => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "count" }) });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "count";
    draft.additional_context.observed_results = {
      request: {
        metric_type: "count",
        count: { control_events: control, treatment_events: treatment, control_exposure: 10, treatment_exposure: 10 }
      },
      analysis: {
        ...binaryResult, metric_type: "count", observed_effect: (treatment - control) / 10,
        observed_effect_relative: control ? -100 : null, control_rate: null, treatment_rate: null,
        test_statistic: 0, effect_size: ratio, effect_size_label: control || treatment ? "rate ratio" : null
      }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      const cardValue = (title: string) => Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === title)?.nextElementSibling?.textContent;
      await changeValue(view.container.querySelector<HTMLInputElement>("#results-control-events")!, control ? "0" : "5");
      expect.soft(cardValue("Test statistic")).toBe(statistic);
      expect.soft(cardValue("rate ratio")).toBe(estimate);
      expect.soft(cardValue("Effect size")).toBeUndefined();
      expect.soft(cardValue("Relative change")).toBe(control ? "-100.00%" : "n/a");
    } finally {
      await view.unmount();
    }
  });

  it("distinguishes saved power close to one from certainty", async () => {
    const draft = cloneInitialState();
    draft.additional_context.observed_results = {
      request: { metric_type: "binary", binary: {
        control_conversions: 100, control_users: 1000, treatment_conversions: 200, treatment_users: 1000
      } },
      analysis: { ...binaryResult, power_achieved: 0.99996 }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      const power = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent?.startsWith("Power achieved"))?.nextElementSibling;
      expect(power?.textContent).toBe("0.99996");
    } finally {
      await view.unmount();
    }
  });

  it.each([undefined, 0.016674])("restores a saved Poisson calculation with alpha %s", async (savedAlpha) => {
    const analysis = buildAnalysisResult({ metricType: "count" });
    analysis.calculations.calculation_summary.alpha = 0.08;
    seedResultsStores({ analysis });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "count";
    const alpha = savedAlpha ?? 0.05;
    draft.additional_context.observed_results = {
      request: {
        metric_type: "count",
        count: { control_events: 10, treatment_events: 25, control_exposure: 100, treatment_exposure: 100, alpha: savedAlpha }
      },
      analysis: {
        ...binaryResult, metric_type: "count", ci_level: 1 - alpha, p_value: alpha, is_significant: true
      }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      expect(view.container.querySelector<HTMLInputElement>("#results-alpha-count")?.value).toBe(String(alpha));
      const pValue = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === "p-value")?.nextElementSibling;
      expect(pValue?.textContent).toBe(`< ${alpha}`);
      await click(findButton(view.container, "z-test (normal approximation)"));
      expect(pValue?.textContent).toBe(`< ${alpha}`);
    } finally {
      await view.unmount();
    }
  });

  it("keeps a saved binary result in percentage points when opening the Poisson form on a count plan", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "count" }) });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "count";
    draft.additional_context.observed_results = {
      request: { metric_type: "binary", binary: { control_conversions: 10, control_users: 100, treatment_conversions: 14, treatment_users: 100 } },
      analysis: {
        metric_type: "binary", observed_effect: 4, observed_effect_relative: 40,
        control_rate: 10, treatment_rate: 14, ci_level: 0.95, ci_lower: -5.2, ci_upper: 13.3,
        p_value: 0.05, test_statistic: 0.87, is_significant: false, power_achieved: 0.14,
        verdict: "Inconclusive", interpretation: "Observed conversion increased by four percentage points."
      }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      expect(view.container.querySelector<HTMLInputElement>("#results-control-conversions")?.value).toBe("10");
      await click(findButton(view.container, "Rate (Poisson)"));
      expect(view.container.querySelector("#results-control-events")).not.toBeNull();
      expect(view.container.textContent).toContain("+4.0000 pp");
      expect(view.container.textContent).toContain("[-5.2000 pp, 13.3000 pp]");
      expect(view.container.textContent).toContain("p-value≥ 0.05");
      expect(view.container.textContent).toContain("Effect in percentage points");
      expect(view.container.textContent).toContain("Control rate");
    } finally {
      localStorage.removeItem(browserDraftStorageKey);
      await view.unmount();
    }
  });

  it("shows a ratio disclaimer instead of silently rendering the binary conversions form", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "ratio" }) });
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The old bug: a ratio plan silently fell back to the binary 2x2-conversions form.
      expect(view.container.textContent).not.toContain("Control conversions");
      expect(view.container.textContent).not.toContain("Control users");
      // Instead a disclaimer points at the dedicated raw-pair ratio analyzer.
      expect(view.container.textContent).toContain("This plan's metric is a ratio.");
      // No Fisher's exact / Mann–Whitney alternative — neither applies to an unresolved ratio.
      expect(view.container.textContent).not.toContain("Fisher's exact (small samples)");
      expect(view.container.textContent).not.toContain("Mann–Whitney (non-parametric)");
    } finally {
      await view.unmount();
    }
  });

  it("defaults a ratio plan to the conscious continuous approximation and offers Rate (Poisson) alongside it", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "ratio" }) });
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Continuous (approximate)");
      expect(view.container.textContent).toContain("Rate (Poisson)");
      // Default selection renders the continuous summary-statistics fields, not the binary form.
      expect(view.container.textContent).toContain("Control mean");
    } finally {
      await view.unmount();
    }
  });

  it("runs a Poisson rate analysis on a ratio plan after consciously switching off the continuous default", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "ratio" }) });
    const response = {
      metric_type: "count",
      observed_effect: 0.15,
      observed_effect_relative: 150,
      ci_lower: 0.034,
      ci_upper: 0.266,
      ci_level: 0.95,
      p_value: 0.016674,
      test_statistic: 2.5,
      is_significant: true,
      power_achieved: 0.7,
      verdict: "Statistically significant change at alpha=0.050",
      interpretation: "Rate ratio 2.5000. Poisson exact two-sided p-value 0.016674; result is statistically significant.",
      effect_size: 2.5,
      effect_size_label: "rate ratio"
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Rate (Poisson)"));
      await flushEffects();

      const byId = (id: string) => view.container.querySelector<HTMLInputElement>(`#${id}`)!;
      await changeValue(byId("results-control-events"), "10");
      await changeValue(byId("results-control-exposure"), "100");
      await changeValue(byId("results-treatment-events"), "25");
      await changeValue(byId("results-treatment-exposure"), "100");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("count");
    } finally {
      await view.unmount();
    }
  });

  it("offers bootstrap / permutation on a continuous plan but not on a binary plan", async () => {
    const binaryView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> the continuous-only resampling test is hidden.
      expect(binaryView.container.textContent).not.toContain("Bootstrap / permutation");
    } finally {
      await binaryView.unmount();
    }

    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const continuousView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(continuousView.container.textContent).toContain("Bootstrap / permutation");
    } finally {
      await continuousView.unmount();
    }
  });

  it("runs a bootstrap / permutation analysis from raw samples on a continuous plan", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const response = {
      metric_type: "bootstrap",
      observed_effect: 6,
      observed_effect_relative: 41.38,
      ci_lower: 1.6,
      ci_upper: 10.4,
      ci_level: 0.95,
      p_value: 0.0095,
      test_statistic: 2.683,
      is_significant: true,
      power_achieved: 0.76,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation:
        "Mean difference +6.0000 with 95.0% percentile bootstrap CI [1.6000, 10.4000]. Permutation two-sided p-value 0.009500 over 2000 relabellings; result is statistically significant.",
      effect_size: 0.98,
      effect_size_label: "Cohen's d"
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // Continuous plan -> switch to the resampling test, which reuses the raw-sample textareas.
      await click(findButton(view.container, "Bootstrap / permutation"));
      await flushEffects();

      const textareas = view.container.querySelectorAll<HTMLTextAreaElement>("textarea");
      expect(textareas.length).toBe(2);
      await changeValue(textareas[0], "1 2 3 4 5 6 7 8 9 10");
      await changeValue(textareas[1], "7 8 9 10 11 12 13 14 15 16");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("bootstrap");
      expect(body.ranked.control_values).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
      expect(body.ranked.treatment_values).toEqual([7, 8, 9, 10, 11, 12, 13, 14, 15, 16]);

      // The Cohen's d effect size and the percentile-bootstrap prose are surfaced.
      expect(view.container.textContent).toContain("Cohen's d");
      expect(view.container.textContent).toContain("percentile bootstrap CI");
    } finally {
      await view.unmount();
    }
  });

  it("offers the quantile effect on a continuous plan but not on a binary plan", async () => {
    const binaryView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> the continuous-only quantile test is hidden.
      expect(binaryView.container.textContent).not.toContain("Quantile effect");
    } finally {
      await binaryView.unmount();
    }

    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const continuousView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(continuousView.container.textContent).toContain("Quantile effect");
    } finally {
      await continuousView.unmount();
    }
  });

  it("runs a quantile analysis from raw samples carrying the chosen quantile", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const response = {
      metric_type: "quantile",
      observed_effect: 6,
      observed_effect_relative: 100,
      ci_lower: 2.1,
      ci_upper: 9.8,
      ci_level: 0.95,
      p_value: 0.0125,
      test_statistic: 2.4,
      is_significant: true,
      power_achieved: 0.66,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation:
        "Treatment P90 quantile 15.0000 vs control 9.0000. Quantile shift +6.0000 with 95.0% percentile bootstrap CI [2.1000, 9.8000]. Permutation two-sided p-value 0.012500 over 2000 relabellings; result is statistically significant."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // Continuous plan -> switch to the quantile test, which reuses the raw-sample textareas plus a
      // quantile input.
      await click(findButton(view.container, "Quantile effect"));
      await flushEffects();

      const textareas = view.container.querySelectorAll<HTMLTextAreaElement>("textarea");
      expect(textareas.length).toBe(2);
      await changeValue(textareas[0], "1 2 3 4 5 6 7 8 9 10");
      await changeValue(textareas[1], "7 8 9 10 11 12 13 14 15 16");
      const quantileInput = view.container.querySelector<HTMLInputElement>("#results-quantile-ranked")!;
      expect(quantileInput).not.toBeNull();
      await changeValue(quantileInput, "0.9");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("quantile");
      expect(body.ranked.control_values).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
      expect(body.ranked.treatment_values).toEqual([7, 8, 9, 10, 11, 12, 13, 14, 15, 16]);
      expect(body.ranked.quantile).toBe(0.9);

      // The quantile prose is surfaced.
      expect(view.container.textContent).toContain("quantile");
      expect(view.container.textContent).toContain("percentile bootstrap CI");
    } finally {
      await view.unmount();
    }
  });

  it("offers the trimmed t-test on a continuous plan but not on a binary plan", async () => {
    const binaryView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> the continuous-only trimmed t-test is hidden.
      expect(binaryView.container.textContent).not.toContain("Trimmed t (robust)");
    } finally {
      await binaryView.unmount();
    }

    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const continuousView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(continuousView.container.textContent).toContain("Trimmed t (robust)");
    } finally {
      await continuousView.unmount();
    }
  });

  it("runs a trimmed-means analysis from raw samples carrying the trim fraction", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const response = {
      metric_type: "trimmed_t",
      observed_effect: 3,
      observed_effect_relative: 30,
      ci_lower: 2.4,
      ci_upper: 3.6,
      ci_level: 0.95,
      p_value: 0.000001,
      test_statistic: 10.1,
      is_significant: true,
      power_achieved: 0.99,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation:
        "Treatment 20%-trimmed mean 13.0000 vs control 10.0000 (effective n 6 vs 6 after trimming). Robust mean shift +3.0000 with 95.0% CI [2.4000, 3.6000]. Yuen–Welch two-sided t p-value 0.000001 on 10.0 df; result is statistically significant."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // Continuous plan -> switch to the trimmed t-test, which reuses the raw-sample textareas plus a
      // trim input.
      await click(findButton(view.container, "Trimmed t (robust)"));
      await flushEffects();

      const textareas = view.container.querySelectorAll<HTMLTextAreaElement>("textarea");
      expect(textareas.length).toBe(2);
      await changeValue(textareas[0], "1 2 3 4 5 6 7 8 9 10");
      await changeValue(textareas[1], "4 5 6 7 8 9 10 11 12 13");
      const trimInput = view.container.querySelector<HTMLInputElement>("#results-trim-ranked")!;
      expect(trimInput).not.toBeNull();
      await changeValue(trimInput, "0.1");

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("trimmed_t");
      expect(body.ranked.control_values).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
      expect(body.ranked.treatment_values).toEqual([4, 5, 6, 7, 8, 9, 10, 11, 12, 13]);
      expect(body.ranked.trim).toBe(0.1);

      // The trimmed-mean prose is surfaced.
      expect(view.container.textContent).toContain("trimmed mean");
    } finally {
      await view.unmount();
    }
  });

  it("restores a descriptive trimmed result and renders its effect without a confidence plot", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const draft = cloneInitialState();
    draft.additional_context.observed_results = {
      request: { metric_type: "trimmed_t", ranked: { control_values: Array(5).fill(5), treatment_values: Array(5).fill(8) } },
      analysis: descriptiveTrimmedResult
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain(descriptiveTrimmedResult.interpretation);
      expect(view.container.textContent).toContain("+3.0000");
      expect(view.container.textContent).toContain("60.00%");
      expect(view.container.textContent).not.toContain("Significant: No");
      expect(view.container.textContent).not.toContain("Forest plot");
      expect(view.container.querySelector("#results-trim-ranked")).not.toBeNull();
    } finally {
      localStorage.removeItem(browserDraftStorageKey);
      await view.unmount();
    }
  });

  it("offers the TOST equivalence test on a continuous plan but not on a binary plan", async () => {
    const binaryView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The default seeded plan is binary -> the continuous-only equivalence test is hidden.
      expect(binaryView.container.textContent).not.toContain("Equivalence (TOST)");
    } finally {
      await binaryView.unmount();
    }

    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const continuousView = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(continuousView.container.textContent).toContain("Equivalence (TOST)");
    } finally {
      await continuousView.unmount();
    }
  });

  it("runs a TOST equivalence analysis from summary statistics plus a margin", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const insideMargin = 0.00007999999999999999;
    const response = {
      metric_type: "equivalence",
      observed_effect: 0,
      observed_effect_relative: 0,
      ci_lower: -insideMargin,
      ci_upper: insideMargin,
      ci_level: 0.8992,
      p_value: 0.05039,
      test_statistic: -2.83,
      is_significant: true,
      power_achieved: 0.56,
      verdict: "Equivalent within ±0.00008 at alpha=0.0504",
      interpretation: "Equivalence demonstrated using the TOST decision interval."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // Continuous plan -> switch to the equivalence test, which reuses the continuous summary inputs
      // plus an equivalence-margin field.
      await click(findButton(view.container, "Equivalence (TOST)"));
      await flushEffects();

      const setNumber = async (id: string, value: string) => {
        const input = view.container.querySelector<HTMLInputElement>(id)!;
        expect(input).not.toBeNull();
        await changeValue(input, value);
      };
      await setNumber("#results-control-mean", "10");
      await setNumber("#results-control-std", "2");
      await setNumber("#results-control-n", "100");
      await setNumber("#results-treatment-mean", "10");
      await setNumber("#results-treatment-std", "2");
      await setNumber("#results-treatment-n", "100");
      await setNumber("#results-alpha-continuous", "0.0504");
      await setNumber("#results-equivalence-margin", "0.00008");
      expect.soft(view.container.querySelector<HTMLInputElement>("#results-equivalence-margin")?.validity.valid).toBe(true);

      await click(findButton(view.container, "Analyze results"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metric_type).toBe("equivalence");
      expect(body.continuous.equivalence_margin).toBe(0.00008);
      expect(body.continuous.alpha).toBe(0.0504);
      expect(body.continuous.control_mean).toBe(10);
      expect(body.continuous.treatment_mean).toBe(10);

      const cardValue = (title: string) => Array.from(view.container.querySelectorAll(".card > strong"))
        .find(heading => heading.textContent === title)?.nextElementSibling?.textContent;
      expect.soft(cardValue("p-value")).toBe("0.05039");
      expect.soft(cardValue("89.92% CI")).toBe(`[-${insideMargin}, ${insideMargin}]`);
      expect.soft(view.container.querySelector('[role="img"]')?.getAttribute("aria-label"))
        .toContain(`confidence interval from -${insideMargin} to +${insideMargin}`);

      await setNumber("#results-alpha-continuous", "0.01");
      await setNumber("#results-equivalence-margin", "0.5");
      expect(cardValue("p-value")).toBe("0.05039");
      expect(cardValue("89.92% CI")).toBe(`[-${insideMargin}, ${insideMargin}]`);
      expect(view.container.textContent).toContain("TOST decision interval");
    } finally {
      await view.unmount();
    }
  });

  it("restores the TOST margin and uses API default alpha for a legacy request", async () => {
    const analysis = buildAnalysisResult({ metricType: "continuous" });
    analysis.calculations.calculation_summary.alpha = 0.08;
    seedResultsStores({ analysis });
    const draft = cloneInitialState();
    draft.metrics.metric_type = "continuous";
    draft.additional_context.observed_results = {
      request: {
        metric_type: "equivalence",
        continuous: {
          control_mean: 1, treatment_mean: 1, control_std: 1, treatment_std: 1, control_n: 100, treatment_n: 100,
          equivalence_margin: 0.5
        }
      },
      analysis: {
        ...binaryResult, metric_type: "equivalence", ci_level: 0.9, p_value: 0.05, is_significant: false,
        observed_effect: -0.49999, ci_lower: -0.5000000000000001, ci_upper: -0.4999799999999999
      }
    };
    localStorage.setItem(browserDraftStorageKey, JSON.stringify(draft));
    useDraftStore.getState().readDraftBootstrap();
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      expect(view.container.querySelector<HTMLInputElement>("#results-alpha-continuous")?.value).toBe("0.05");
      expect(view.container.querySelector<HTMLInputElement>("#results-equivalence-margin")?.value).toBe("0.5");
      expect.soft(view.container.textContent).toContain("p-value≥ 0.05");
      expect(view.container.textContent).toContain("90% CI[-0.5000000000000001, -0.4999799999999999]");
      expect.soft(view.container.textContent).toContain("Effect-0.49999");
      const graph = view.container.querySelector('[role="img"]');
      expect.soft(graph?.getAttribute("aria-label")).toBe(
        "Forest plot with effect -0.49999 and confidence interval from -0.5000000000000001 to -0.4999799999999999"
      );
      expect(graph?.textContent).toBe("-0.49999");
    } finally {
      await view.unmount();
    }
  });

  it("guides the user through the chooser and applies its recommendation on a continuous plan", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "continuous" }) });
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The continuous default renders the difference t-test's continuous summary fields.
      expect(view.container.querySelector("#results-control-mean")).not.toBeNull();

      // The chooser is lazy-loaded; let its chunk resolve before interacting.
      await flushLazy();
      // Open the guided chooser and answer: detect a difference, skewed / outliers, compare the mean.
      await click(findButton(view.container, "Which test should I use?"));
      await flushEffects();
      const pick = async (id: string) => {
        const radio = view.container.querySelector<HTMLInputElement>(`#${id}`)!;
        expect(radio).not.toBeNull();
        await click(radio);
        await flushEffects();
      };
      await pick("chooser-goal-difference");
      await pick("chooser-distribution-skew_outliers");
      await pick("chooser-focus-mean");

      // The recommendation surfaces the robust trimmed t-test.
      expect(view.container.textContent).toContain("Recommended: Trimmed t (robust)");

      // Applying it switches the toggle to the trimmed t-test and its ranked raw-sample form.
      await click(findButton(view.container, "Use this test"));
      await flushEffects();
      expect(view.container.querySelectorAll("textarea").length).toBe(2);
      expect(view.container.querySelector("#results-trim-ranked")).not.toBeNull();
      expect(findButton(view.container, "Trimmed t (robust)").getAttribute("aria-pressed")).toBe("true");
    } finally {
      await view.unmount();
    }
  });

  it("recommends Fisher's exact through the chooser for small binary samples", async () => {
    // The default seeded plan is binary -> the one-question small-sample chooser applies.
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      // The chooser is lazy-loaded; let its chunk resolve before interacting.
      await flushLazy();
      await click(findButton(view.container, "Which test should I use?"));
      await flushEffects();
      const radio = view.container.querySelector<HTMLInputElement>("#chooser-binarySmall-yes")!;
      expect(radio).not.toBeNull();
      await click(radio);
      await flushEffects();

      expect(view.container.textContent).toContain("Recommended: Fisher's exact (small samples)");
      await click(findButton(view.container, "Use this test"));
      await flushEffects();
      expect(findButton(view.container, "Fisher's exact (small samples)").getAttribute("aria-pressed")).toBe("true");
    } finally {
      await view.unmount();
    }
  });

  it("hides the guided chooser on a ratio plan (its two options need different data)", async () => {
    seedResultsStores({ analysis: buildAnalysisResult({ metricType: "ratio" }) });
    const view = await renderIntoDocument(<ObservedResultsSection onResultsAnalysisChange={vi.fn()} />);
    try {
      await flushEffects();
      expect(view.container.textContent).not.toContain("Which test should I use?");
    } finally {
      await view.unmount();
    }
  });
});
