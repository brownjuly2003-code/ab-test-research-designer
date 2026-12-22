// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PairedResultsSection from "../PairedResultsSection";
import i18n from "../../../i18n";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";

const wilcoxonResult = {
  test_type: "wilcoxon", n_pairs: 4, effect: 0.5, effect_label: "Hodges–Lehmann pseudomedian",
  ci_lower: 0, ci_upper: 1, ci_level: 0.95, p_value: 0.345779, test_statistic: 0, is_significant: false,
  effect_size: 1, effect_size_label: "rank-biserial correlation", n_zero_differences: 2,
  verdict: "Wilcoxon result", interpretation: "Two non-zero differences"
};
const mcnemarResult = {
  test_type: "mcnemar", n_pairs: 4, effect: 0.5, effect_label: "marginal proportion difference",
  ci_lower: 0.010009, ci_upper: 0.989991, ci_level: 0.95, p_value: 0.5, test_statistic: 0,
  is_significant: false, effect_size: null, effect_size_label: "odds ratio", method: "exact",
  discordant_positive: 2, discordant_negative: 0, n_discordant: 2,
  verdict: "McNemar result", interpretation: "Two pairs switched to success"
};

describe("PairedResultsSection", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the paired-samples form with a test selector", async () => {
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Paired samples");
      expect(view.container.querySelector("select")).not.toBeNull();
      expect(view.container.querySelectorAll("textarea")).toHaveLength(2);
      expect(findButton(view.container, "Run paired test")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("posts the parsed paired samples and renders the result", async () => {
    const response = {
      test_type: "paired_t",
      n_pairs: 10,
      effect: 1.7,
      effect_label: "mean difference",
      ci_lower: 1.0214,
      ci_upper: 2.3786,
      ci_level: 0.95,
      p_value: 0.000307,
      test_statistic: 5.6667,
      is_significant: true,
      effect_size: 1.792,
      effect_size_label: "Cohen's dz",
      method: null,
      n_zero_differences: null,
      n_discordant: null,
      discordant_positive: null,
      discordant_negative: null,
      verdict: "Statistically significant uplift at alpha=0.050",
      interpretation: "Treatment mean 13.1000 vs control 11.4000..."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await flushEffects();
      const textareas = view.container.querySelectorAll("textarea");
      await changeValue(textareas[0] as HTMLTextAreaElement, "10 12 9 15 11 14 8 13 10 12");
      await changeValue(textareas[1] as HTMLTextAreaElement, "12 15 10 16 13 14 11 15 12 13");

      await click(findButton(view.container, "Run paired test"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(String(url)).toContain("/api/v1/results/paired");
      const body = JSON.parse(String(requestInit.body));
      expect(body.test_type).toBe("paired_t");
      expect(body.control_values).toHaveLength(10);
      expect(body.treatment_values).toHaveLength(10);
      expect(body.alpha).toBe(0.05);

      expect(view.container.textContent).toContain("Statistically significant uplift");
      expect(view.container.textContent).toContain("mean difference");
      expect(view.container.textContent).toContain("Cohen's dz");
    } finally {
      await view.unmount();
    }
  });

  it("keeps nonzero paired effects and interval bounds compact", async () => {
    const result = {
      test_type: "paired_t", n_pairs: 4, effect: 2.5000000000000002e-200, effect_label: "mean difference",
      ci_lower: 4.45739743239121e-201, ci_upper: 4.554260256760878e-200, ci_level: 0.95,
      p_value: 0.030466291662170977, test_statistic: 3.872983346207417, is_significant: true,
      effect_size: 1.9364916731037085, effect_size_label: "Cohen's dz",
      verdict: "Statistically significant uplift", interpretation: "Positive mean difference"
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result)));
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-control")!, "0 0 0 0");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-treatment")!, "1e-200 2e-200 3e-200 4e-200");
      await click(findButton(view.container, "Run paired test"));
      const cards = Array.from(view.container.querySelectorAll(".card > strong"));
      expect(cards.find(label => label.textContent === "mean difference")?.nextElementSibling?.textContent)
        .toMatch(/^2\.5e-200 .*\[4\.4574e-201, 4\.55426e-200\]$/);
      expect(cards.find(label => label.textContent === "Test statistic")?.nextElementSibling?.textContent).toBe("3.87298");
      expect(cards.find(label => label.textContent === "Cohen's dz")?.nextElementSibling?.textContent).toBe("1.93649");
    } finally {
      await view.unmount();
    }
  });

  it("keeps a narrow paired interval distinct and the effect inside its bounds", async () => {
    const result = {
      ...wilcoxonResult, effect: 1000000000.25, ci_lower: 1000000000.1, ci_upper: 1000000000.4,
      p_value: 0.10034824646229064, effect_size: 1, n_zero_differences: 0
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result)));
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "wilcoxon");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-control")!, "0 0 0 0");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-treatment")!, "1000000000.1 1000000000.2 1000000000.3 1000000000.4");
      await click(findButton(view.container, "Run paired test"));
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === result.effect_label);
      expect(label?.nextElementSibling?.textContent)
        .toBe("1000000000.25 95% CI: [1000000000.1, 1000000000.4]");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { issue: "a result from a different method", invalid: mcnemarResult, valid: wilcoxonResult },
    { issue: "missing statistics", invalid: { test_type: "mcnemar" }, valid: mcnemarResult },
    { issue: "an invalid p-value", invalid: { ...wilcoxonResult, p_value: -0.1 }, valid: wilcoxonResult },
    { issue: "a reversed interval", invalid: { ...mcnemarResult, ci_upper: -1 }, valid: mcnemarResult },
    { issue: "an invalid rank correlation", invalid: { ...wilcoxonResult, effect_size: 1.5 }, valid: wilcoxonResult },
    { issue: "too many zero differences", invalid: { ...wilcoxonResult, n_zero_differences: 5 }, valid: wilcoxonResult },
    { issue: "inconsistent discordant counts", invalid: { ...mcnemarResult, n_discordant: 3 }, valid: mcnemarResult }
  ])("rejects $issue and displays the valid retry", async ({ invalid, valid }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...invalid, verdict: "Invalid paired result" }))
      .mockResolvedValueOnce(Response.json(valid)));
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, valid.test_type);
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-control")!, "0 0 1 1");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-treatment")!, "1 1 1 1");
      const run = findButton(view.container, "Run paired test");
      await click(run);
      expect(view.container.textContent).not.toContain("Invalid paired result");
      expect(view.container.querySelector(".error")?.textContent).toContain("Analysis is unavailable");
      await click(run);
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain(valid.verdict);
      if (valid.test_type === "mcnemar") {
        expect(view.container.textContent).toContain("2 / 0 (2)");
        expect(view.container.textContent).not.toContain("odds ratio");
      } else {
        expect(view.container.textContent).toContain("rank-biserial correlation");
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    {
      control: "0 1", treatment: "0 1", counts: "0 / 0 (0)",
      result: { ...mcnemarResult, n_pairs: 2, n_discordant: 0, discordant_positive: 0, effect: 0,
        ci_lower: 0, ci_upper: 0, p_value: 1, interpretation: "No discordant pairs" }
    },
    {
      control: Array(26).fill(1).join(" "), treatment: Array(26).fill(0).join(" "), counts: "0 / 26 (26)",
      result: { ...mcnemarResult, method: "chi_square", n_pairs: 26, n_discordant: 26, discordant_positive: 0,
        discordant_negative: 26, effect: -1, ci_lower: -1, ci_upper: -1, effect_size: 0, test_statistic: 24.0385,
        p_value: 0.000001, is_significant: true, interpretation: "All 26 pairs switched away" }
    }
  ])("renders McNemar discordant counts $counts and the corresponding odds ratio", async ({ control, treatment, counts, result }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result)));
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "mcnemar");
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-control")!, control);
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-treatment")!, treatment);
      await click(findButton(view.container, "Run paired test"));
      expect(view.container.textContent).toContain(counts);
      const oddsLabel = Array.from(view.container.querySelectorAll("strong")).find(label => label.textContent === "odds ratio");
      expect(oddsLabel?.nextElementSibling?.textContent).toBe(result.effect_size === null ? undefined : "0");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["10,,30,40", "11,22,,44"],
    ["10\r\n\r\n30\r\n40", "11\r\n22\r\n\r\n44"],
    ["10\t\t30\t40", "11\t22\t\t44"],
    [";20;30", "11;22;"]
  ])("rejects missing observations even when the remaining lists have equal lengths (%j)", async (control, treatment) => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(Response.json({}, { status: 422 }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-control")!, control);
      await changeValue(view.container.querySelector<HTMLTextAreaElement>("#paired-treatment")!, treatment);
      await click(findButton(view.container, "Run paired test"));
      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.querySelector(".error")?.textContent).toContain("empty cells or rows");
    } finally {
      await view.unmount();
    }
  });

  it("shows a length-mismatch hint and does not call the API", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => ({}) }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<PairedResultsSection />);
    try {
      await flushEffects();
      const textareas = view.container.querySelectorAll("textarea");
      await changeValue(textareas[0] as HTMLTextAreaElement, "1 2 3");
      await changeValue(textareas[1] as HTMLTextAreaElement, "1 2");

      await click(findButton(view.container, "Run paired test"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("same number of paired values");
    } finally {
      await view.unmount();
    }
  });
});
