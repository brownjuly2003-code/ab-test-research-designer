// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OmnibusResultsSection, { parseGroups } from "../OmnibusResultsSection";
import i18n from "../../../i18n";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";

const groupsInput = [
  "5.1 4.8 6.2 5.5 4.9 5.7 6.0 5.3",
  "6.5 7.1 6.8 7.4 6.9 7.7 6.2 7.0 7.3",
  "5.9 6.3 6.7 5.5 6.1 6.4 7.2"
].join("\n");
const welchResult = {
  test_type: "welch_anova", test_statistic: 20.6234, df_numerator: 2, df_denominator: 13.2251,
  p_value: 0.000086, is_significant: true, effect_size: 0.6578, effect_size_label: "eta squared (η²)",
  num_groups: 3, n_total: 24,
  group_summaries: [
    { n: 8, mean: 5.4375, std: 0.5069, median: null, mean_rank: null },
    { n: 9, mean: 6.9889, std: 0.4595, median: null, mean_rank: null },
    { n: 7, mean: 6.3, std: 0.5508, median: null, mean_rank: null }
  ],
  verdict: "At least one group differs at alpha=0.050",
  interpretation: "Welch's ANOVA F 20.6234 on 2 and 13.2251 degrees of freedom..."
};
const kruskalResult = {
  test_type: "kruskal_wallis", test_statistic: 15.3559, df_numerator: 2, df_denominator: null,
  p_value: 0.000463, is_significant: true, effect_size: 0.6676, effect_size_label: "epsilon squared (ε²)",
  num_groups: 3, n_total: 24,
  group_summaries: [
    { n: 8, median: 5.4, mean_rank: 5.375 },
    { n: 9, median: 7, mean_rank: 18.8333 },
    { n: 7, median: 6.3, mean_rank: 12.5 }
  ],
  verdict: "At least one group differs at alpha=0.050",
  interpretation: "Kruskal–Wallis H 15.3559 on 2 degrees of freedom..."
};

describe("parseGroups", () => {
  it("parses one group per line into numeric arrays", () => {
    expect(parseGroups("1 2 3\n4,5,6")).toEqual([
      [1, 2, 3],
      [4, 5, 6]
    ]);
  });

  it("rejects fewer than two groups or a group with fewer than two values", () => {
    expect(parseGroups("1 2 3")).toBeNull();
    expect(parseGroups("1 2\n3")).toBeNull();
    expect(parseGroups("1 x\n3 4")).toBeNull();
  });
});

describe("OmnibusResultsSection", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the omnibus form with a test selector", async () => {
    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Multiple groups (omnibus)");
      expect(view.container.querySelector("select")).not.toBeNull();
      expect(view.container.querySelector("textarea")).not.toBeNull();
      expect(findButton(view.container, "Run omnibus test")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("posts the parsed groups and renders the Welch result with a per-group summary", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => welchResult }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await flushEffects();
      const textarea = view.container.querySelector("textarea") as HTMLTextAreaElement;
      await changeValue(textarea, groupsInput);

      await click(findButton(view.container, "Run omnibus test"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(String(url)).toContain("/api/v1/results/omnibus");
      const body = JSON.parse(String(requestInit.body));
      expect(body.test_type).toBe("welch_anova");
      expect(body.groups).toHaveLength(3);
      expect(body.groups.map((group: number[]) => group.length)).toEqual([8, 9, 7]);
      expect(body.alpha).toBe(0.05);

      expect(view.container.textContent).toContain("At least one group differs");
      expect(view.container.textContent).toContain("eta squared");
      // per-group summary table rendered (mean column value, formatStat 4 sig figs: 5.4375 -> "5.438")
      expect(view.container.querySelector("table")).not.toBeNull();
      expect(view.container.textContent).toContain("5.438");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { method: welchResult, alpha: 0.05, p: 0.0499999, significant: true, expected: "0.0499999" },
    { method: kruskalResult, alpha: 0.01, p: 0.0100001, significant: false, expected: "0.0100001" },
    { method: welchResult, alpha: 0.01, p: 0.01, significant: true, expected: "< 0.01" },
    { method: kruskalResult, alpha: 0.01, p: 0.01, significant: false, expected: "≥ 0.01" },
  ])("shows $expected in the $method.test_type p-value card", async ({ method, alpha, p, significant, expected }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...method, p_value: p, is_significant: significant
    })));
    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, method.test_type);
      await changeValue(view.container.querySelector("textarea")!, groupsInput);
      await changeValue(view.container.querySelector<HTMLInputElement>("#omnibus-alpha")!, String(alpha));
      await click(findButton(view.container, "Run omnibus test"));
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === i18n.t("results.omnibusResults.results.pValue"));
      expect(label?.nextElementSibling?.textContent).toBe(expected);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { issue: "wrong method", valid: welchResult, invalid: kruskalResult },
    { issue: "missing summaries", valid: welchResult, invalid: { ...welchResult, group_summaries: null } },
    { issue: "missing Welch denominator", valid: welchResult, invalid: { ...welchResult, df_denominator: null } },
    { issue: "swapped group sizes", valid: welchResult, invalid: {
      ...welchResult, group_summaries: [welchResult.group_summaries[1], welchResult.group_summaries[0], welchResult.group_summaries[2]]
    } },
    { issue: "wrong sample total", valid: kruskalResult, invalid: { ...kruskalResult, n_total: 23 } },
    { issue: "Welch summaries for a rank test", valid: kruskalResult, invalid: { ...kruskalResult, group_summaries: welchResult.group_summaries } },
    { issue: "out-of-range p-value", valid: kruskalResult, invalid: { ...kruskalResult, p_value: 1.1 } }
  ])("rejects $issue and renders the correct summaries on retry", async ({ valid, invalid }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...invalid, verdict: "Unexpected result" }))
      .mockResolvedValueOnce(Response.json(valid)));
    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, valid.test_type);
      await changeValue(view.container.querySelector("textarea")!, groupsInput);
      const run = findButton(view.container, "Run omnibus test");
      await click(run);
      expect(view.container.querySelector("table")).toBeNull();
      expect(view.container.querySelector(".error")?.textContent).toContain("Analysis is unavailable");
      expect(view.container.textContent).not.toContain("Unexpected result");
      await click(run);
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain(valid.verdict);
      const cells = view.container.querySelectorAll("tbody tr:first-child td");
      const expected = valid.test_type === "welch_anova" ? ["1", "8", "5.438", "0.5069"] : ["1", "8", "5.4", "5.375"];
      expect(Array.from(cells, cell => cell.textContent)).toEqual(expected);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { method: welchResult, denominator: 2, summary: { n: 2, mean: 0, std: 0 }, spread: "0" },
    { method: kruskalResult, denominator: null, summary: { n: 2, median: 0, mean_rank: 2.5 }, spread: "2.5" }
  ])("displays zero effect for identical groups with $method.test_type", async ({ method, denominator, summary, spread }) => {
    const result = {
      ...method, test_statistic: 0, effect_size: 0, p_value: 1, is_significant: false,
      df_numerator: 1, df_denominator: denominator, n_total: 4, num_groups: 2, group_summaries: [summary, summary],
      verdict: "No significant difference between groups", interpretation: "Identical samples"
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result)));
    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, method.test_type);
      await changeValue(view.container.querySelector("textarea")!, "-0.00001 0.00001\n-0.00001 0.00001");
      await click(findButton(view.container, "Run omnibus test"));
      expect(view.container.textContent).toContain(result.verdict);
      expect(Array.from(view.container.querySelectorAll("tbody tr:first-child td"), cell => cell.textContent))
        .toEqual(["1", "2", "0", spread]);
    } finally {
      await view.unmount();
    }
  });

  it("shows a parse hint and does not call the API for a single group", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => ({}) }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<OmnibusResultsSection />);
    try {
      await flushEffects();
      const textarea = view.container.querySelector("textarea") as HTMLTextAreaElement;
      await changeValue(textarea, "1 2 3 4");

      await click(findButton(view.container, "Run omnibus test"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("at least two groups");
    } finally {
      await view.unmount();
    }
  });
});
