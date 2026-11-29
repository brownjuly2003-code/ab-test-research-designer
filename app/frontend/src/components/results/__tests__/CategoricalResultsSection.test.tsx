// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CategoricalResultsSection, { cramersVMagnitude, parseContingencyTable } from "../CategoricalResultsSection";
import i18n from "../../../i18n";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";

const gTestResponse = {
  test_type: "g_test", chi_square: 3.9620, degrees_of_freedom: 4, p_value: 0.411175,
  is_significant: false, cramers_v: 0.1054, n_total: 175, num_rows: 3, num_cols: 3,
  min_expected_count: 11.6286, low_expected_warning: false,
  verdict: "No significant association", interpretation: "G-test (likelihood-ratio) 3.9620 on 4 degrees of freedom..."
};

describe("parseContingencyTable", () => {
  it("parses rows of comma- or space-separated counts", () => {
    expect(parseContingencyTable("30, 70\n50 50")).toEqual([
      [30, 70],
      [50, 50]
    ]);
  });

  it("keeps explicit zero counts and accepts padded cells and a final spreadsheet line break", () => {
    expect(parseContingencyTable(" 10; 0; 30\r\n0\t  22   44  \r\n")).toEqual([
      [10, 0, 30],
      [0, 22, 44]
    ]);
  });

  it("rejects ragged rows, single columns, and non-integer or negative cells", () => {
    expect(parseContingencyTable("1 2 3\n4 5")).toBeNull(); // ragged
    expect(parseContingencyTable("1\n2")).toBeNull(); // single column
    expect(parseContingencyTable("1 2")).toBeNull(); // single row
    expect(parseContingencyTable("1 2\n3 -1")).toBeNull(); // negative
    expect(parseContingencyTable("1 2\n3 2.5")).toBeNull(); // non-integer
    expect(parseContingencyTable("")).toBeNull(); // empty
  });
});

describe("cramersVMagnitude", () => {
  it("classifies a 2x2 table by Cramér's V directly (min dimension 1)", () => {
    expect(cramersVMagnitude(0.05, 2, 2)).toBe("negligible");
    expect(cramersVMagnitude(0.2, 2, 2)).toBe("small");
    expect(cramersVMagnitude(0.4, 2, 2)).toBe("medium");
    expect(cramersVMagnitude(0.6, 2, 2)).toBe("large");
  });

  it("tightens the cut-offs as the table grows (w = V·√minDim)", () => {
    // df* = 2: small/medium boundary is 0.3/√2 ≈ 0.212
    expect(cramersVMagnitude(0.2, 3, 3)).toBe("small");
    expect(cramersVMagnitude(0.25, 3, 3)).toBe("medium");
  });
});

describe("CategoricalResultsSection", () => {
  beforeEach(async () => {
    // Deterministically load the default-language bundle before rendering so t() resolves keys
    // regardless of test-file run order (matches the i18n.test.tsx readiness pattern).
    await i18n.changeLanguage("en");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the contingency-table form", async () => {
    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Categorical outcome (chi-square)");
      expect(view.container.textContent).toContain("Contingency table");
      expect(findButton(view.container, "Run chi-square test")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("posts the parsed table and renders the chi-square result", async () => {
    const response = {
      test_type: "chi_square",
      chi_square: 20.0,
      degrees_of_freedom: 2,
      p_value: 0.000045,
      is_significant: true,
      cramers_v: 0.4082,
      n_total: 120,
      num_rows: 2,
      num_cols: 3,
      min_expected_count: 20.0,
      low_expected_warning: false,
      verdict: "Association detected",
      interpretation: "Chi-square 20.0000 on 2 degrees of freedom..."
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await flushEffects();
      const textarea = view.container.querySelector("textarea");
      expect(textarea).not.toBeNull();
      await changeValue(textarea as HTMLTextAreaElement, "10 20 30\n30 20 10");

      await click(findButton(view.container, "Run chi-square test"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(String(url)).toContain("/api/v1/results/categorical");
      const body = JSON.parse(String(requestInit.body));
      expect(body.table).toEqual([
        [10, 20, 30],
        [30, 20, 10]
      ]);
      expect(body.alpha).toBe(0.05);
      // Defaults to Pearson's chi-square.
      expect(body.test_type).toBe("chi_square");

      expect(view.container.textContent).toContain("Association detected");
      expect(view.container.textContent).toContain("20.0000");
      expect(view.container.textContent).toContain("0.408");
      expect(view.container.textContent).toContain("2×3");
      // Cramér's V 0.408 on a 2×3 table (min dimension 1) → w = 0.408 → "medium".
      expect(view.container.textContent).toContain("medium");
      // The statistic card is labelled "Chi-square" for the Pearson test.
      expect(view.container.textContent).toContain("Chi-square");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { alpha: 0.05, p: 0.0499999, significant: true, expected: "0.0499999" },
    { alpha: 0.05, p: 0.0500003, significant: false, expected: "0.0500003" },
    { alpha: 0.01, p: 0.0099998, significant: true, expected: "0.0099998" },
    { alpha: 0.01002, p: 0.01004, significant: false, expected: "0.01004" },
    { alpha: 0.01, p: 0.01, significant: true, expected: "< 0.01" },
    { alpha: 0.01, p: 0.01, significant: false, expected: "≥ 0.01" },
    { alpha: 0.001, p: 0.00098, significant: true, expected: "< 0.001" },
  ])("shows $expected in the p-value card for p=$p at alpha=$alpha", async ({ alpha, p, significant, expected }) => {
    const response = { ...gTestResponse, p_value: p, is_significant: significant };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(response)));
    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "g_test");
      await changeValue(view.container.querySelector("textarea")!, "10 20 30\n15 25 20\n12 18 25");
      await changeValue(view.container.querySelector<HTMLInputElement>("#categorical-alpha")!, String(alpha));
      await click(findButton(view.container, "Run chi-square test"));
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === i18n.t("results.categoricalResults.results.pValue"));
      expect(label?.nextElementSibling?.textContent).toBe(expected);
    } finally {
      await view.unmount();
    }
  });

  it("posts test_type g_test when the G-test is selected and labels the statistic 'G'", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => gTestResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await flushEffects();
      const select = view.container.querySelector("select") as HTMLSelectElement;
      expect(select).not.toBeNull();
      await changeValue(select, "g_test");

      const textarea = view.container.querySelector("textarea") as HTMLTextAreaElement;
      await changeValue(textarea, "10 20 30\n15 25 20\n12 18 25");

      await click(findButton(view.container, "Run chi-square test"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.test_type).toBe("g_test");

      expect(view.container.textContent).toContain("3.9620");
      // The statistic card is labelled "G statistic" for the likelihood-ratio test.
      expect(view.container.textContent).toContain("G statistic");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { issue: "another method", result: { ...gTestResponse, test_type: "chi_square" } },
    { issue: "missing statistics", result: { test_type: "g_test" } },
    { issue: "an impossible effect size", result: { ...gTestResponse, cramers_v: 1.1774 } },
    { issue: "a non-numeric p-value", result: { ...gTestResponse, p_value: "0.4" } }
  ])("rejects a response with $issue and accepts a valid retry", async ({ result }) => {
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...result, verdict: "Invalid categorical result" }))
      .mockResolvedValueOnce(Response.json(gTestResponse));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "g_test");
      await changeValue(view.container.querySelector("textarea")!, "10 20 30\n15 25 20\n12 18 25");
      const run = findButton(view.container, "Run chi-square test");
      await click(run);
      expect(view.container.querySelector(".error")?.textContent).toContain("Analysis is unavailable");
      expect(view.container.textContent).not.toContain("Invalid categorical result");
      await click(run);
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain(gTestResponse.verdict);
      expect(view.container.textContent).toContain("G statistic");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["ragged rows", "chi_square", "1 2 3\n4 5"],
    ["missing CSV cells in different columns", "chi_square", "10,,30,40\n11,22,,44"],
    ["leading and trailing TSV cells", "g_test", "\t20\t30\n11\t22\t"],
    ["blank cells between semicolons", "g_test", "10; ;30\n11;22; "],
    ["a TSV row of empty cells", "chi_square", "10\t20\n\t\n30\t40"]
  ])("shows a validation hint and blocks submission for %s", async (_label, method, input) => {
    const fetchMock = vi.fn().mockRejectedValue(new Error("Unexpected request"));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<CategoricalResultsSection />);
    try {
      await flushEffects();
      await changeValue(view.container.querySelector("select") as HTMLSelectElement, method);
      await changeValue(view.container.querySelector("textarea") as HTMLTextAreaElement, input);

      await click(findButton(view.container, "Run chi-square test"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("Each row must contain");
      expect(view.container.textContent).toContain("Fill in every cell");
    } finally {
      await view.unmount();
    }
  });
});
