// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import i18n from "../../../i18n";
import { changeValue, click, findButton, renderIntoDocument } from "../../../test/dom";
import CategoricalResultsSection from "../CategoricalResultsSection";
import OmnibusResultsSection from "../OmnibusResultsSection";
import PairedResultsSection from "../PairedResultsSection";
import RatioResultsSection from "../RatioResultsSection";
import SurvivalResultsSection from "../SurvivalResultsSection";
import { pendingResponse } from "./resultsTestUtils";

const sections = [
  { Section: PairedResultsSection, button: "Run paired test", method: "wilcoxon", inputs: ["1 2 3", "2 4 3"] },
  { Section: CategoricalResultsSection, button: "Run chi-square test", method: "g_test", inputs: ["5 8\n7 4"] },
  { Section: OmnibusResultsSection, button: "Run omnibus test", method: "kruskal_wallis", inputs: ["1 3 2\n4 2 5"] },
  { Section: SurvivalResultsSection, button: "Run survival analysis", method: "cox", inputs: ["1 1\n2 0", "2 1\n3 1"] }
];

describe("editing an analysis form", () => {
  beforeEach(async () => { await i18n.changeLanguage("en"); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each(sections)("keeps $method usable and ignores a late error from the previous method", async ({ Section, button, method, inputs }) => {
    const first = pendingResponse();
    const second = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<Section />);
    try {
      const fields = view.container.querySelectorAll("textarea");
      for (const [index, value] of inputs.entries()) await changeValue(fields[index], value);
      const run = findButton(view.container, button);
      await click(run);
      expect(run.disabled).toBe(true);
      await changeValue(view.container.querySelector("select")!, method);
      await click(run);
      await act(() => first.resolve(Response.json({ detail: "Previous method failed" }, { status: 422 })));
      expect(view.container.textContent).not.toContain("Previous method failed");
      expect(fetchMock).toHaveBeenCalledTimes(2);
      const init = fetchMock.mock.calls[1][1];
      expect(JSON.parse(String(init?.body)).test_type).toBe(method);
      expect(run.disabled).toBe(true);
      await act(() => second.resolve(Response.json({ detail: "Selected method failed" }, { status: 422 })));
      expect(view.container.querySelector(".error")?.textContent).toBe("Selected method failed");
      expect(run.disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each(sections)("reenables $button after a sample edit and discards the outdated response", async ({ Section, button, inputs }) => {
    const pending = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json({ detail: "Updated sample error" }, { status: 422 }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<Section />);
    try {
      const fields = view.container.querySelectorAll("textarea");
      for (const [index, value] of inputs.entries()) await changeValue(fields[index], value);
      const run = findButton(view.container, button);
      await click(run);
      await changeValue(fields[0], inputs[0].replace(/^\d+/, "9"));
      expect(run.disabled).toBe(false);
      await click(run);
      await act(() => pending.resolve(Response.json({ detail: "Outdated sample error" }, { status: 422 })));
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(view.container.querySelector(".error")?.textContent).toBe("Updated sample error");
      await changeValue(view.container.querySelector('input[id$="-alpha"]')!, "0.01");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["#survival-additional-0", "3 0\n4 1", { additional_arms: [{ durations: [3, 4], events_observed: [false, true] }] }],
    ["#survival-fh-rho", "0.5", { fh_rho: 0.5 }],
    ["#survival-fh-gamma", "2", { fh_gamma: 2 }]
  ] as const)("uses the updated %s value when rerunning a weighted survival test", async (selector, value, expected) => {
    const pending = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json({ detail: "Updated survival input" }, { status: 422 }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "fleming_harrington");
      await click(findButton(view.container, "Add arm"));
      for (const field of view.container.querySelectorAll("textarea")) await changeValue(field, "1 1\n2 0");
      const run = findButton(view.container, "Run survival analysis");
      await click(run);
      await changeValue(view.container.querySelector<HTMLInputElement | HTMLTextAreaElement>(selector)!, value);
      expect(run.disabled).toBe(false);
      await click(run);
      expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toMatchObject(expected);
      await act(() => pending.resolve(Response.json({ detail: "Outdated survival input" }, { status: 422 })));
      expect(view.container.querySelector(".error")?.textContent).toBe("Updated survival input");
    } finally {
      await view.unmount();
    }
  });

  it.each(["add", "remove"])("discards a survival request when the user chooses to %s an arm", async (operation) => {
    const pending = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValue(pending.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      if (operation === "remove") await click(findButton(view.container, "Add arm"));
      for (const field of view.container.querySelectorAll("textarea")) await changeValue(field, "1 1\n2 0");
      const run = findButton(view.container, "Run survival analysis");
      await click(run);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      await click(findButton(view.container, operation === "add" ? "Add arm" : "Remove this arm"));
      await act(() => pending.resolve(Response.json({ detail: "Old arm count" }, { status: 422 })));
      expect(view.container.textContent).not.toContain("Old arm count");
      expect(run.disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("keeps the latest paired result after returning to the original method", async () => {
    const first = pendingResponse();
    const current = {
      test_type: "paired_t", n_pairs: 3, effect: 1.6667, effect_label: "mean difference",
      ci_lower: 0.2324, ci_upper: 3.1009, ci_level: 0.95, p_value: 0.03775, test_statistic: 5,
      is_significant: true, effect_size: 2.8868, effect_size_label: "Cohen's dz",
      verdict: "Current paired result", interpretation: "Three paired observations"
    };
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockResolvedValueOnce(Response.json(current));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      const fields = view.container.querySelectorAll("textarea");
      await changeValue(fields[0], "1 2 3");
      await changeValue(fields[1], "2 4 3");
      const run = findButton(view.container, "Run paired test");
      const method = view.container.querySelector("select")!;
      await click(run);
      await changeValue(method, "wilcoxon");
      await changeValue(method, "paired_t");
      await changeValue(fields[1], "2 4 5");
      await click(run);
      await act(() => first.resolve(Response.json({ ...current, verdict: "Outdated paired result" })));
      expect(view.container.textContent).not.toContain("Outdated paired result");
      expect(view.container.textContent).toContain(current.verdict);
      await changeValue(view.container.querySelector("#paired-alpha")!, "0.01");
      expect(view.container.textContent).not.toContain(current.verdict);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { Section: PairedResultsSection, button: "Run paired test", effect: {
      test_type: "paired_t", n_pairs: 3, effect: 0.2, effect_label: "Mean difference",
      effect_size: 1.04, effect_size_label: "Cohen's dz"
    } },
    { Section: RatioResultsSection, button: "Run ratio test", effect: {
      metric_type: "ratio", observed_effect: 0.2, observed_effect_relative: 20, power_achieved: 0.8
    } }
  ])("displays the current result's alpha and fractional interval after $button", async ({ Section, button, effect }) => {
    const first = pendingResponse();
    const current = {
      ...effect, ci_lower: 0.01, ci_upper: 0.4, ci_level: 0.9354, p_value: 0.0645999,
      test_statistic: 1.8, is_significant: true, verdict: "Current result", interpretation: "Result details"
    };
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce(Response.json(current))
      .mockResolvedValueOnce(Response.json({ ...current, p_value: 0.0646, is_significant: false }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<Section />);
    try {
      for (const field of view.container.querySelectorAll("textarea")) await changeValue(field, "1 2 3");
      const run = findButton(view.container, button);
      await click(run);
      await changeValue(view.container.querySelector('input[id$="-alpha"]')!, "0.0646");
      expect(run.disabled).toBe(false);
      await click(run);
      await act(() => first.resolve(Response.json({ ...current, ci_level: 0.95, verdict: "Outdated result" })));

      expect(view.container.textContent).not.toContain("Outdated result");
      expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body)).alpha).toBe(0.0646);
      const pValue = () => Array.from(view.container.querySelectorAll("strong"))
        .find(label => label.textContent === "p-value")?.nextElementSibling?.textContent;
      expect.soft(pValue()).toBe("0.0645999");
      expect.soft(view.container.textContent).toContain("93.54% CI: [0.01, 0.4]");

      await click(run);
      expect(pValue()).toBe("≥ 0.0646");
    } finally {
      await view.unmount();
    }
  });
});
