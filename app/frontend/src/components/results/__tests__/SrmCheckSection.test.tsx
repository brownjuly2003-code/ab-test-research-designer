// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SrmCheckSection from "../SrmCheckSection";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";
import { isSrmCheckResult } from "../experimentResultValidation";
import { buildAnalysisResult, pendingResponse, resetResultsStores, seedResultsStores } from "./resultsTestUtils";

const balanced = {
  is_srm: false, chi_square: 0, p_value: 1, expected_counts: [50, 50], observed_counts: [50, 50],
  verdict: "Traffic matches the plan"
};

async function enterCounts(container: HTMLElement, ...counts: number[]) {
  const fields = container.querySelectorAll("input");
  for (const [index, count] of counts.entries()) {
    await changeValue(fields[index], String(count));
  }
}

describe("SrmCheckSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    resetResultsStores();
  });

  it("renders SRM form fields for each variant", async () => {
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Did traffic split as planned?");
      expect(view.container.textContent).toContain("Control");
      expect(view.container.textContent).toContain("Check for SRM");
    } finally {
      await view.unmount();
    }
  });

  it("shows a single inequality for a small sample-ratio mismatch p-value", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      is_srm: true, chi_square: 80, p_value: 0, expected_counts: [1000, 1000], observed_counts: [1200, 800],
      verdict: "Sample-ratio mismatch detected."
    })));
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      const [control, treatment] = view.container.querySelectorAll("input");
      await changeValue(control, "1200");
      await changeValue(treatment, "800");
      await click(findButton(view.container, "Check for SRM"));
      expect(view.container.textContent).toContain("Chi-square = 80, p < 0.001");
      await changeValue(control, "800");
      expect(view.container.querySelector(".callout")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "error"])("ignores a late %s after a count is edited and checked again", async outcome => {
    const previous = pendingResponse();
    const api = vi.fn<typeof fetch>().mockReturnValueOnce(previous.promise).mockResolvedValueOnce(Response.json(balanced));
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, 150, 50);
      const run = findButton(view.container, "Check for SRM");
      await click(run);
      expect(run.disabled).toBe(true);
      await changeValue(view.container.querySelector("input")!, "50");
      expect(run.disabled).toBe(false);
      await click(run);
      expect(api.mock.calls.map(([, init]) => JSON.parse(String(init?.body)).observed_counts)).toEqual([[150, 50], [50, 50]]);
      await act(() => previous.resolve(outcome === "success" ? Response.json({
        is_srm: true, chi_square: 50, p_value: 0, expected_counts: [100, 100], observed_counts: [150, 50],
        verdict: "Previous distribution"
      }) : Response.json({ detail: "Old check failed" }, { status: 422 })));
      expect(view.container.textContent).toContain(balanced.verdict);
      expect(view.container.textContent).not.toContain("Previous distribution");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["missing fields", {}],
    ["another sample", { ...balanced, observed_counts: [51, 49] }],
    ["another allocation", { ...balanced, expected_counts: [60, 40] }],
    ["an invalid p-value", { ...balanced, p_value: 2 }],
    ["a negative statistic", { ...balanced, chi_square: -1 }],
    ["a missing expected count", { ...balanced, expected_counts: [50] }],
    ["a verdict inconsistent with the p-value", { ...balanced, is_srm: true }]
  ])("rejects a successful response with %s and allows a retry", async (_reason, invalid) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(invalid)).mockResolvedValueOnce(Response.json(balanced)));
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, 50, 50);
      const run = findButton(view.container, "Check for SRM");
      await click(run);
      expect(view.container.querySelector(".error")?.textContent).toBe("SRM check unavailable.");
      expect(view.container.querySelector(".callout")).toBeNull();
      await click(run);
      expect(view.container.textContent).toContain(balanced.verdict);
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("requires at least one observed user and accepts rounded expectations with an empty arm", async () => {
    const plan = buildAnalysisResult();
    plan.report.experiment_design.traffic_split = [25, 75];
    seedResultsStores({ analysis: plan });
    const api = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      is_srm: false, chi_square: 1.6667, p_value: 0.196706, expected_counts: [1.2, 3.8], observed_counts: [0, 5],
      verdict: "Five users checked"
    }));
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      const run = findButton(view.container, "Check for SRM");
      await enterCounts(view.container, 0, 0);
      expect(run.disabled).toBe(true);
      await enterCounts(view.container, 0, 5);
      expect(run.disabled).toBe(false);
      await click(run);
      expect(JSON.parse(String(api.mock.calls[0][1]?.body))).toEqual({ observed_counts: [0, 5], expected_fractions: [0.25, 0.75] });
      expect(view.container.textContent).toContain("Five users checked");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { counts: [702, 584], expected: 643, chiSquare: 10.8274, detected: false, p: 0.001, label: "≥ 0.001" },
    { counts: [772, 648], expected: 710, chiSquare: 10.8282, detected: true, p: 0.001, label: "< 0.001" },
    { counts: [702, 584], expected: 643, chiSquare: 10.82737169517885, detected: false, p: 0.001000105040419702, label: "= 0.001000105040419702" },
    { counts: [772, 648], expected: 710, chiSquare: 10.828169014084507, detected: true, p: 0.0009996744621035905, label: "< 0.001" }
  ])("shows p $label for a p-value of $p with detected=$detected", async ({ counts, expected, chiSquare, detected, p, label }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      is_srm: detected, chi_square: chiSquare, p_value: p, expected_counts: [expected, expected], observed_counts: counts,
      verdict: "Decision at threshold"
    })));
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, ...counts);
      await click(findButton(view.container, "Check for SRM"));
      expect(view.container.querySelector(".callout strong")?.textContent).toBe(detected ? "SRM detected" : "No SRM detected");
      expect(view.container.textContent).toContain(`, p ${label}`);
    } finally {
      await view.unmount();
    }
  });

  it("shows a tiny positive expected count alongside the observed counts", async () => {
    const plan = buildAnalysisResult();
    plan.report.experiment_design.traffic_split = [99.99999999, 0.00000001];
    seedResultsStores({ analysis: plan });
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      is_srm: true, chi_square: 99999998.01, p_value: 0, expected_counts: [99.99999999, 1e-8], observed_counts: [99, 1],
      verdict: "Sample-ratio mismatch detected."
    })));
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, 99, 1);
      await click(findButton(view.container, "Check for SRM"));
      expect(view.container.textContent).toContain("Expected: [100, 1e-8] | Observed: [99, 1]");
    } finally {
      await view.unmount();
    }
  });

  it("validates expected counts against normalized request fractions", () => {
    const request = { observed_counts: [50, 50], expected_fractions: [0.4975, 0.4975] };

    expect(isSrmCheckResult(balanced, request)).toBe(true);
    expect(isSrmCheckResult({ ...balanced, expected_counts: [49.75, 49.75] }, request)).toBe(false);
  });

  it("preserves fractional expected counts for an odd sample size", async () => {
    const counts = [306, 393];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      is_srm: true, chi_square: 10.82832618025751, p_value: 0.0009995896093451348,
      expected_counts: [349.5, 349.5], observed_counts: counts, verdict: "Sample-ratio mismatch detected."
    })));
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, ...counts);
      await click(findButton(view.container, "Check for SRM"));
      expect(view.container.textContent).toContain("Expected: [349.5, 349.5] | Observed: [306, 393]");
    } finally {
      await view.unmount();
    }
  });

  it("rejects mismatched expected counts that have more than legacy precision", () => {
    const request = { observed_counts: [50, 50], expected_fractions: [0.5, 0.5] };

    expect(isSrmCheckResult({ ...balanced, expected_counts: [50.01, 49.99] }, request)).toBe(false);
  });

  it("keeps the check unavailable when a saved design omits the traffic split", async () => {
    const plan = buildAnalysisResult();
    Reflect.deleteProperty(plan.report.experiment_design, "traffic_split");
    seedResultsStores({ analysis: plan });
    const view = await renderIntoDocument(<SrmCheckSection />);
    try {
      await enterCounts(view.container, 50, 50);
      expect(findButton(view.container, "Check for SRM").disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });
});
