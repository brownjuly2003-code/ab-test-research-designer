// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import DecisionReadoutSection from "../DecisionReadoutSection";
import { click, findButton, flushEffects, mockBlobDownloadGlobals, renderIntoDocument } from "../../../test/dom";
import { pendingResponse, resetResultsStores, seedResultsStores } from "./resultsTestUtils";
import { useAnalysisStore } from "../../../stores/analysisStore";
import { useProjectStore } from "../../../stores/projectStore";

const shipDecision = {
  experiment_id: "p-1",
  verdict: "ship",
  confidence: "high",
  reasons: [
    { code: "significant_win", params: { arm: 1, effect_relative: 20.0, p_value: 0.0014 } },
    { code: "bayesian_win", params: { arm: 1, probability: 0.9996 } }
  ],
  blockers: []
};

const blockedDecision = {
  experiment_id: "p-1",
  verdict: "no_ship",
  confidence: "low",
  reasons: [{ code: "blocked_untrustworthy", params: {} }],
  blockers: [{ code: "srm_mismatch", params: { p_value: 0.0002 } }]
};

const nearCertainWinDecision = {
  experiment_id: "p-1",
  verdict: "ship",
  confidence: "high",
  reasons: [{ code: "bayesian_win", params: { arm: 1, probability: 0.99998 } }],
  blockers: []
};

const keepRunningDecision = {
  experiment_id: "p-1",
  verdict: "keep_running",
  confidence: "low",
  reasons: [
    { code: "inconclusive_ci", params: { arm: 1 } },
    { code: "info_fraction_incomplete", params: { information_fraction: 0.4 } }
  ],
  blockers: []
};

async function renderWithDecision(decision: unknown) {
  const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => decision }));
  vi.stubGlobal("fetch", fetchMock);
  const view = await renderIntoDocument(<DecisionReadoutSection />);
  await flushEffects();
  await click(findButton(view.container, "Synthesize decision"));
  await flushEffects();
  await flushEffects();
  return { view, fetchMock };
}

describe("DecisionReadoutSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders the synthesize control for a saved experiment", async () => {
    const view = await renderIntoDocument(<DecisionReadoutSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Decision readout");
      expect(findButton(view.container, "Synthesize decision")).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["success", () => Response.json(shipDecision)],
    ["error", () => Response.json({ detail: "Experiment A unavailable" }, { status: 503 })]
  ] as const)("ignores a late %s after switching experiments", async (_, oldResponse) => {
    const first = pendingResponse();
    const second = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<DecisionReadoutSection />);
    try {
      await click(findButton(view.container, "Synthesize decision"));
      await act(() => useAnalysisStore.setState({ resultsProjectId: "p-2" }));
      const refresh = findButton(view.container, "Synthesize decision");
      await click(refresh);
      expect(fetchMock.mock.calls.map(([url]) => new URL(String(url), document.baseURI).pathname)).toEqual([
        "/api/v1/experiments/p-1/decision", "/api/v1/experiments/p-2/decision"
      ]);

      await act(() => first.resolve(oldResponse()));
      expect(view.container.textContent).not.toContain("Ship it");
      expect(view.container.textContent).not.toContain("Experiment A unavailable");
      expect(view.container.textContent).not.toContain("Copy as Markdown");
      expect(view.container.textContent).not.toContain("Download .md");
      expect(refresh.disabled).toBe(true);

      await act(() => second.resolve(Response.json({ ...blockedDecision, experiment_id: "p-2" })));
      expect(view.container.textContent).toContain("Don't ship");
      expect(findButton(view.container, "Copy as Markdown").disabled).toBe(false);
      expect(findButton(view.container, "Download .md").disabled).toBe(false);
      expect(refresh.disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["empty body", () => new Response(null), "Decision readout unavailable."],
    ["incomplete verdict", () => Response.json({ experiment_id: "p-1" }), "Decision readout unavailable."],
    ["unknown confidence", () => Response.json({ ...shipDecision, confidence: "unknown" }), "Decision readout unavailable."],
    ["unknown decision status", () => Response.json({ ...shipDecision, decision_status: "unknown" }), "Decision readout unavailable."],
    ["invalid blocker", () => Response.json({ ...shipDecision, blockers: [null] }), "Decision readout unavailable."],
    ["invalid guardrail arm", () => Response.json({
      ...blockedDecision, blockers: [{ code: "guardrail_breach", params: { metric: "errors", arms: [0] } }]
    }), "Decision readout unavailable."],
    ["out-of-range win probability", () => Response.json({
      ...shipDecision, reasons: [{ code: "bayesian_win", params: { arm: 1, probability: -0.01 } }]
    }), "Decision readout unavailable."],
    ["non-numeric p-value", () => Response.json({
      ...shipDecision, reasons: [{ code: "significant_win", params: { p_value: "unknown" } }]
    }), "Decision readout unavailable."],
    ["non-numeric absolute effect", () => Response.json({
      ...shipDecision, reasons: [{ code: "significant_win", params: { effect_absolute: "4 pp" } }]
    }), "Decision readout unavailable."],
    ["different experiment", () => Response.json({ ...shipDecision, experiment_id: "p-2" }), "Decision readout unavailable."],
    ["HTTP error", () => Response.json({ detail: "Decision temporarily offline" }, { status: 503 }), "Decision temporarily offline"]
  ] as const)("clears the old verdict and allows a retry after a bad response: %s", async (_, response, message) => {
    const { view, fetchMock } = await renderWithDecision(shipDecision);
    try {
      fetchMock.mockResolvedValueOnce(response());
      await click(findButton(view.container, "Synthesize decision"));
      expect(view.container.querySelector(".error")?.textContent).toBe(message);
      expect(view.container.textContent).not.toContain("Ship it");
      expect(view.container.textContent).not.toContain("Copy as Markdown");

      fetchMock.mockResolvedValueOnce(Response.json(keepRunningDecision));
      await click(findButton(view.container, "Synthesize decision"));
      expect(view.container.textContent).toContain("Keep running");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("renders a ship verdict with localized win reasons resolved to variant names", async () => {
    const { view, fetchMock } = await renderWithDecision(shipDecision);
    try {
      const requestedUrl = String(fetchMock.mock.calls[0]?.[0]);
      expect(requestedUrl).toContain("/api/v1/experiments/p-1/decision");

      const text = view.container.textContent ?? "";
      expect(text).toContain("Ship it");
      expect(text).toContain("Confidence: High");
      // arm index 1 resolves to the seeded "Treatment" variant name; effect formats as +20.00%.
      expect(text).toContain("Treatment is a significant winner (+20.00% relative effect");
      expect(text).toContain("Treatment beats control with probability 99.96%");
      expect(findButton(view.container, "Copy as Markdown")).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [{ effect_relative: null, effect_absolute: 4 }, "4.0000 pp absolute effect, p < 0.001"],
    [{ effect_relative: null }, "p < 0.001"],
    [{ effect_relative: 20, effect_absolute: 4 }, "+20.00% relative effect, p < 0.001"]
  ] as const)("renders available win evidence in the card and Markdown for %j", async (effects, expected) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...shipDecision,
      policy: { version: "practical_v1", metric_type: "binary" },
      reasons: [{ code: "significant_win", params: { arm: 1, p_value: 0.00001, ...effects } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      for (const output of [view.container.textContent, writeText.mock.calls[0][0]]) {
        expect(output).toContain(`Treatment is a significant winner (${expected}).`);
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [{ effect_absolute: -3 }, "Treatment is significantly worse than control (-3.0000 absolute effect)."],
    [{}, "Treatment is significantly worse than control."],
    [{ effect_relative: -25 }, "Treatment is significantly worse than control (-25.00% relative effect)."]
  ])("renders available loss evidence in the card and Markdown for %j", async (effects, expected) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...blockedDecision, policy: { metric_type: "continuous" }, blockers: [],
      reasons: [{ code: "significant_loss", params: { arm: 1, ...effects } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      expect(view.container.textContent).toContain(expected);
      expect(writeText.mock.calls[0][0]).toContain(expected);
    } finally {
      await view.unmount();
    }
  });

  it("names treatments that breached a guardrail in the card and Markdown", async () => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...blockedDecision, confidence: "high", reasons: [{ code: "guardrail_vetoed", params: {} }],
      blockers: [{ code: "guardrail_breach", params: { metric: "error_rate", arms: [1, 3] } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      for (const output of [view.container.textContent, writeText.mock.calls[0][0]]) {
        expect(output).toContain('Guardrail "error_rate" worsened beyond its tolerance for Treatment and #4.');
      }
      expect(view.container.textContent).not.toContain("No treatment is a trustworthy improvement");
    } finally {
      await view.unmount();
    }
  });

  it("surfaces a blocker prominently and forces a no-ship verdict", async () => {
    const { view } = await renderWithDecision(blockedDecision);
    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("Don't ship");
      expect(text).toContain("Blockers");
      expect(text).toContain("Sample-ratio mismatch (p < 0.001)");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["bayesian_probability_below_threshold", "The probability that Treatment beats control is below the required 95.00%."],
    ["sequential_not_crossed", "Sequential monitoring has yet to confirm the significant primary result for Treatment at this read."]
  ])("explains a final read with %s in the card and Markdown", async (code, expected) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const params = code === "sequential_not_crossed" ? { arm: 1 } : {
      arm: 1, probability: 0.94968358, probability_threshold: 0.95
    };
    const { view } = await renderWithDecision({
      ...keepRunningDecision, verdict: "no_ship", confidence: "medium",
      reasons: [{ code, params }, { code: "info_fraction_complete_no_winner", params: {} }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      for (const output of [view.container.textContent, writeText.mock.calls[0][0]]) {
        expect(output).toContain(expected);
        expect(output).toContain("The planned sample is complete. No variant met the criteria for rollout.");
        expect(output).not.toContain("keep collecting");
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { metricType: "binary", unit: " pp", source: "design_mde_pct", sourceLabel: "design MDE" },
    { metricType: "continuous", unit: "", source: "explicit", sourceLabel: "explicit threshold" },
    { metricType: "ratio", unit: "", source: "design_mde_pct", sourceLabel: "design MDE" },
    { metricType: undefined, unit: "", source: "legacy", sourceLabel: "legacy" }
  ])("shows the practical threshold in the analysis units for $metricType in the card and Markdown", async ({
    metricType, unit, source, sourceLabel
  }) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...shipDecision, verdict: "no_ship",
      policy: {
        version: "practical_v1", require_practical_evidence: true, practical_rule: "ci_lower_above",
        mwe_scale: "absolute_analysis_units", metric_type: metricType, minimum_worthwhile_effect: 2, mwe_source: source
      },
      reasons: [shipDecision.reasons[0], {
        code: "practical_threshold_uncertain", params: { arm: 1, mwe: 2, ci_lower: 0.7737, ci_upper: 3.2275 }
      }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      const [markdown] = writeText.mock.calls[0];
      expect.soft(view.container.textContent).toContain(`Minimum worthwhile effect: 2.0000${unit} (from ${sourceLabel})`);
      for (const output of [view.container.textContent, markdown]) {
        expect.soft(output).toContain("+20.00% relative effect");
        expect.soft(output).toContain(`CI [0.7737${unit}, 3.2275${unit}] still crosses the minimum worthwhile effect (2.0000${unit})`);
      }
    } finally {
      await view.unmount();
    }
  });

  it("confirms the Markdown copy after writing the displayed verdict and blocker", async () => {
    let finishWrite!: () => void;
    const writeText = vi.fn((_markdown: string) => new Promise<void>((resolve) => {
      finishWrite = resolve;
    }));
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision(blockedDecision);
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      expect(writeText).toHaveBeenCalledTimes(1);
      const [markdown] = writeText.mock.calls[0];
      expect(markdown).toContain("**Verdict:** Don't ship");
      expect(markdown).toContain("## Blockers\n- Sample-ratio mismatch (p < 0.001)");
      expect(view.container.textContent).not.toContain("Copied");
      await act(async () => { finishWrite(); });
      expect(findButton(view.container, "Copied")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("keeps a refreshed verdict ready to copy when the previous write succeeds late", async () => {
    let finishWrite!: () => void;
    const writeText = vi.fn((_markdown: string) => new Promise<void>((resolve) => {
      finishWrite = resolve;
    }));
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view, fetchMock } = await renderWithDecision(shipDecision);
    try {
      const refresh = pendingResponse();
      fetchMock.mockReturnValueOnce(refresh.promise);
      await click(findButton(view.container, "Synthesize decision"));
      await click(findButton(view.container, "Copy as Markdown"));
      expect(writeText.mock.calls[0][0]).toContain("**Verdict:** Ship it");

      await act(async () => { refresh.resolve(Response.json(blockedDecision)); });
      expect(view.container.textContent).toContain("Don't ship");
      await act(async () => { finishWrite(); });
      expect(view.container.textContent).not.toContain("Copied");
      expect(findButton(view.container, "Copy as Markdown").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("preserves the refreshed verdict's copy confirmation when the previous write fails late", async () => {
    let denyOldWrite!: (error: Error) => void;
    const writeText = vi.fn<(markdown: string) => Promise<void>>()
      .mockImplementationOnce(() => new Promise<void>((_, reject) => { denyOldWrite = reject; }))
      .mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view, fetchMock } = await renderWithDecision(shipDecision);
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      fetchMock.mockResolvedValueOnce(Response.json(blockedDecision));
      await click(findButton(view.container, "Synthesize decision"));
      await click(findButton(view.container, "Copy as Markdown"));
      expect(writeText.mock.calls[1][0]).toContain("**Verdict:** Don't ship");
      expect(findButton(view.container, "Copied")).toBeTruthy();

      await act(async () => { denyOldWrite(new Error("Permission denied")); });
      expect(view.container.textContent).not.toContain("Couldn’t copy");
      expect(findButton(view.container, "Copied")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["unavailable", undefined],
    ["denied", { writeText: vi.fn().mockRejectedValue(new Error("Permission denied")) }]
  ] as const)("offers the Markdown download when clipboard access is %s", async (_, clipboard) => {
    vi.stubGlobal("navigator", { clipboard });
    mockBlobDownloadGlobals();
    const { view } = await renderWithDecision(blockedDecision);
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      expect(view.container.textContent).not.toContain("Copied");
      expect(view.container.querySelector('[role="status"]')?.textContent)
        .toContain("Couldn’t copy. You can download the .md file.");
      await click(findButton(view.container, "Download .md"));
      const [download] = vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts as HTMLAnchorElement[];
      expect(download.download).toBe("decision-readout-p-1.md");
      const [[blob]] = vi.mocked(URL.createObjectURL).mock.calls;
      expect(blob).toBeInstanceOf(Blob);
      expect(await (blob as Blob).text()).toContain("**Verdict:** Don't ship");

      vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
      await click(findButton(view.container, "Copy as Markdown"));
      expect(findButton(view.container, "Copied")).toBeTruthy();
      expect(view.container.textContent).not.toContain("Couldn’t copy");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [37999, "<95.00%"], [39999, "<100.00%"]
  ] as const)("keeps sample progress below the threshold in the card and Markdown at %i users", async (total, label) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...keepRunningDecision, reasons: [{ code: "info_fraction_incomplete", params: { information_fraction: total / 40000 } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      for (const output of [view.container.textContent, writeText.mock.calls[0][0]]) {
        expect(output).toContain(`Only ${label} of the planned sample`);
      }
    } finally {
      await view.unmount();
    }
  });

  it("caps a near-certain win probability instead of showing a false 100.00%", async () => {
    const { view } = await renderWithDecision(nearCertainWinDecision);
    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("Treatment beats control with probability >99.9%");
      expect(text).not.toContain("100.00%");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0.00004, "p < 0.001"],
    [0, "p < 0.001"],
    [0.001, "p = 0.001"],
    [-0.01, "p —"],
    [1.01, "p —"],
    [null, "p —"]
  ] as const)("reports a winning comparison with p-value %s in the card and Markdown", async (pValue, label) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { view } = await renderWithDecision({
      ...shipDecision, reasons: [{ code: "significant_win", params: { arm: 1, effect_relative: 26, p_value: pValue } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      for (const output of [view.container.textContent, writeText.mock.calls[0][0]]) {
        expect(output).toContain(`+26.00% relative effect, ${label})`);
      }
    } finally {
      await view.unmount();
    }
  });

  it("explains a nonsignificant primary test using its p-value", async () => {
    const { view } = await renderWithDecision({
      ...keepRunningDecision, reasons: [{ code: "primary_not_significant", params: { arm: 1, p_value: 0.050399 } }]
    });
    try {
      expect(view.container.textContent).toContain("The primary test found no significant effect for Treatment (p = 0.0504).");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["legacy", keepRunningDecision],
    ["evaluable", { ...keepRunningDecision, decision_status: "evaluable" }]
  ] as const)("renders the usual keep-running hint for a %s readout", async (_, decision) => {
    const { view } = await renderWithDecision(decision);
    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("Keep running");
      expect(text).toContain("The result is not conclusive yet");
      expect(text).toContain("confidence interval still includes zero");
      expect(text).toContain("Only 40.00% of the planned sample");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { verdict: "keep_running", label: "Keep running", confidence: "low", confidenceLabel: "Low", blockers: [] },
    { verdict: "no_ship", label: "Don't ship", confidence: "high", confidenceLabel: "High",
      blockers: [{ code: "guardrail_breach", params: { metric: "latency" } }] }
  ])("explains a below-floor read with verdict $verdict in the card and Markdown", async (example) => {
    const writeText = vi.fn<(markdown: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    // The decision endpoint reports the floor reason for 199/201 users. Arm counts travel in live stats.
    const { view } = await renderWithDecision({
      experiment_id: "p-1", decision_status: "not_evaluable", verdict: example.verdict,
      confidence: example.confidence, blockers: example.blockers,
      reasons: [{ code: "PER_LOOK_N_BELOW_FLOOR", params: { arm: 1, floor: 200 } }]
    });
    try {
      await click(findButton(view.container, "Copy as Markdown"));
      const [markdown] = writeText.mock.calls[0];
      for (const output of [view.container.textContent, markdown]) {
        expect.soft(output).toContain("The effect on the primary metric cannot be assessed at this look.");
        expect(output).toContain(example.label);
        expect(output).toContain(`Confidence: ${example.confidenceLabel}`);
        expect(output).toContain("at least 200 users in each arm");
        if (example.blockers.length) expect(output).toContain('Guardrail "latency"');
      }
      expect(view.container.textContent).not.toContain("The result is not conclusive yet");
    } finally {
      await view.unmount();
    }
  });

  it("shows the save-first hint when no experiment is saved", async () => {
    useAnalysisStore.setState({ ...useAnalysisStore.getState(), resultsProjectId: null });
    useProjectStore.setState({
      ...useProjectStore.getState(),
      activeProjectId: null,
      activeProject: null,
      selectedHistoryRun: null
    });

    const view = await renderIntoDocument(<DecisionReadoutSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Save this experiment first");
    } finally {
      await view.unmount();
    }
  });
});
