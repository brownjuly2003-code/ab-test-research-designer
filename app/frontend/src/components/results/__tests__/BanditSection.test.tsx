// @vitest-environment jsdom

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import BanditSection from "../BanditSection";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";
import { buildAnalysisResult, pendingResponse } from "./resultsTestUtils";

const banditResponse = {
  arm_allocation: [0.18, 0.82],
  best_arm_index: 1,
  best_arm_allocation: 0.82,
  probability_best_arm: 0.95,
  final_bandit_regret: 4.2,
  final_uniform_regret: 21,
  regret_curve: [
    { step: 1, bandit_cumulative_regret: 0.02, uniform_cumulative_regret: 0.03 },
    { step: 2000, bandit_cumulative_regret: 4.2, uniform_cumulative_regret: 21 }
  ],
  num_simulations: 400,
  horizon: 2000
};

describe("BanditSection", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the simulation form for binary metrics", async () => {
    const view = await renderIntoDocument(<BanditSection displayedAnalysis={buildAnalysisResult()} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Bandit vs fixed split");
      expect(view.container.textContent).toContain("Control conversion (%)");
      expect(view.container.textContent).toContain("Simulate bandit");
    } finally {
      await view.unmount();
    }
  });

  it("shows the binary-only notice for continuous metrics", async () => {
    const view = await renderIntoDocument(<BanditSection displayedAnalysis={buildAnalysisResult({ metricType: "continuous" })} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("binary (conversion) metrics only");
      expect(view.container.textContent).not.toContain("Simulate bandit");
    } finally {
      await view.unmount();
    }
  });

  it("shows the assumed best rate and hides the allocation while repeating a simulation", async () => {
    const pending = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(banditResponse)).mockReturnValueOnce(pending.promise);
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<BanditSection displayedAnalysis={buildAnalysisResult()} />);
    try {
      await click(findButton(view.container, "Simulate bandit"));

      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(view.container.textContent).toContain("Highest assumed conversion rate: Treatment");
      expect(view.container.textContent).toContain("Expected traffic allocation");
      await click(findButton(view.container, "Simulate bandit"));
      expect(view.container.textContent).not.toContain("Expected traffic allocation");
      await act(() => pending.resolve(Response.json(banditResponse)));
      expect(view.container.textContent).toContain("Expected traffic allocation");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["rate", "#bandit-rate-0", "4.1"],
    ["horizon", "#bandit-horizon", "250"]
  ])("ignores a late result and clears completed output after editing the %s", async (_, selector, value) => {
    const pending = pendingResponse();
    const horizon = selector === "#bandit-horizon" ? 250 : 2000;
    const current = { ...banditResponse, horizon, regret_curve: [
      banditResponse.regret_curve[0], { ...banditResponse.regret_curve[1], step: horizon }
    ] };
    const api = vi.fn<typeof fetch>().mockReturnValueOnce(pending.promise).mockResolvedValueOnce(Response.json(current));
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<BanditSection displayedAnalysis={buildAnalysisResult()} />);
    try {
      await click(findButton(view.container, "Simulate bandit"));
      await changeValue(view.container.querySelector<HTMLInputElement>(selector)!, value);
      await click(findButton(view.container, "Simulate bandit"));
      expect(api).toHaveBeenCalledTimes(2);
      expect(view.container.textContent).toContain("Expected traffic allocation");
      await act(() => pending.resolve(Response.json({ detail: "Obsolete simulation" }, { status: 503 })));
      expect(view.container.textContent).not.toContain("Obsolete simulation");
      await changeValue(view.container.querySelector<HTMLInputElement>(selector)!, "");
      expect(view.container.textContent).not.toContain("Expected traffic allocation");
      expect(findButton(view.container, "Simulate bandit").disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["an empty payload", {}],
    ["another horizon", { ...banditResponse, horizon: 1500 }],
    ["another arm count", { ...banditResponse, arm_allocation: [0.18, 0.8, 0.02] }],
    ["another best rate", { ...banditResponse, best_arm_index: 0, best_arm_allocation: 0.18 }],
    ["invalid probability", { ...banditResponse, probability_best_arm: 1.05 }],
    ["unnormalized traffic", { ...banditResponse, arm_allocation: [0.25, 0.82] }],
    ["inconsistent final regret", { ...banditResponse, final_uniform_regret: 11 }],
    ["missing final step", { ...banditResponse, regret_curve: banditResponse.regret_curve.slice(0, 1) }]
  ])("rejects a simulation with %s before displaying the chart", async (_, invalid) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(invalid)).mockResolvedValueOnce(Response.json(banditResponse)));
    const view = await renderIntoDocument(<BanditSection displayedAnalysis={buildAnalysisResult()} />);
    try {
      await click(findButton(view.container, "Simulate bandit"));
      expect(view.container.querySelector(".error")?.textContent).toBe("Bandit simulation unavailable.");
      expect(view.container.textContent).not.toContain("Expected traffic allocation");
      await click(findButton(view.container, "Simulate bandit"));
      expect(view.container.textContent).toContain("Expected traffic allocation");
    } finally {
      await view.unmount();
    }
  });
});
