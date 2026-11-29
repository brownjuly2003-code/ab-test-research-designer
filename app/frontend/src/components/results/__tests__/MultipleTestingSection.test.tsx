// @vitest-environment jsdom

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import MultipleTestingSection from "../MultipleTestingSection";
import { changeValue, click, findButton, findButtonByAriaLabel, flushEffects, renderIntoDocument } from "../../../test/dom";
import { pendingResponse } from "./resultsTestUtils";

const bh = {
  method: "bh", level: 0.05, num_tests: 2, num_rejected: 1, threshold_rank: 1, critical_value: 0.001,
  results: [
    { label: "Checkout", p_value: 0.001, adjusted_p_value: 0.002, rejected: true },
    { label: "Bounce", p_value: 0.6, adjusted_p_value: 0.6, rejected: false }
  ]
};

async function enterMetric(container: HTMLElement, row: number, label: string, pValue: string) {
  await changeValue(container.querySelector<HTMLInputElement>(`#mt-label-${row}`)!, label);
  await changeValue(container.querySelector<HTMLInputElement>(`#mt-pvalue-${row}`)!, pValue);
}

async function enterBattery(container: HTMLElement) {
  await enterMetric(container, 0, "Checkout", "0.001");
  await enterMetric(container, 1, "Bounce", "0.6");
}

describe("MultipleTestingSection", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the correction form with the run button disabled until a metric is entered", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Correct for testing many metrics");
      expect(findButton(view.container, "Apply correction").disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it("posts the battery and renders the decision table", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(Response.json(bh));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await flushEffects();
      await enterBattery(view.container);

      const runButton = findButton(view.container, "Apply correction");
      expect(runButton.disabled).toBe(false);

      await click(runButton);
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.metrics).toEqual([{ label: "Checkout", p_value: 0.001 }, { label: "Bounce", p_value: 0.6 }]);
      expect(body.method).toBe("bh");

      expect(view.container.textContent).toContain("1 of 2 metrics");
      expect(view.container.textContent).toContain("Checkout");
      expect(view.container.textContent).toContain("Significant");
    } finally {
      await view.unmount();
    }
  });

  it("identifies each field and removal button by its current row", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      const field = (name: string) => view.container.querySelector<HTMLInputElement>(`input[aria-label="${name}"]`);
      for (const row of [1, 2, 3]) {
        expect(field(`Metric, row ${row}`)).toBeInstanceOf(HTMLInputElement);
        expect(field(`p-value, row ${row}`)).toBeInstanceOf(HTMLInputElement);
        expect(findButtonByAriaLabel(view.container, `Remove metric, row ${row}`)).toBeTruthy();
      }
      await enterMetric(view.container, 2, "Revenue", "0.04");
      await click(findButtonByAriaLabel(view.container, "Remove metric, row 2"));
      expect(field("Metric, row 2")?.value).toBe("Revenue");
      expect(field("p-value, row 2")?.value).toBe("0.04");
      expect(field("Metric, row 3")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("moves focus to the added or adjacent metric after a row action", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      const add = findButton(view.container, "Add metric");
      add.focus();
      await click(add);
      expect(document.activeElement?.id).toBe("mt-label-3");

      const last = findButtonByAriaLabel(view.container, "Remove metric, row 4");
      last.focus();
      await click(last);
      expect(document.activeElement?.id).toBe("mt-label-2");

      const middle = findButtonByAriaLabel(view.container, "Remove metric, row 2");
      middle.focus();
      await click(middle);
      expect(document.activeElement?.id).toBe("mt-label-1");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["Revenue", "", "pvalue", "Enter a p-value from 0 to 1 inclusive in row 3."],
    ["", "0.2", "label", "Enter a metric name in row 3."],
    ["Revenue", "1.1", "pvalue", "Enter a p-value from 0 to 1 inclusive in row 3."],
    ["Revenue", "-0.1", "pvalue", "Enter a p-value from 0 to 1 inclusive in row 3."]
  ])(
    "identifies the field that blocks correction (%s, %s)", async (label, pValue, field, message) => {
      const view = await renderIntoDocument(<MultipleTestingSection />);
      try {
        await enterBattery(view.container);
        await enterMetric(view.container, 2, label, pValue);
        const run = findButton(view.container, "Apply correction");
        expect(run.disabled).toBe(true);
        const input = view.container.querySelector<HTMLInputElement>(`#mt-${field}-2`)!;
        expect(input.getAttribute("aria-invalid")).toBe("true");
        const hint = document.getElementById(input.getAttribute("aria-describedby")!);
        expect(hint?.textContent).toBe(message);
        expect(hint?.getAttribute("href")).toBe(`#${input.id}`);
        expect(view.container.textContent).not.toContain("Add at least one metric.");
        await enterMetric(view.container, 2, "", "");
        expect(run.disabled).toBe(false);
        expect(input.hasAttribute("aria-describedby")).toBe(false);
        expect(input.hasAttribute("aria-invalid")).toBe(false);
      } finally {
        await view.unmount();
      }
    }
  );

  it("keeps errors for different rows and the level linked to their own inputs after removal", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterMetric(view.container, 1, "", "0");
      await enterMetric(view.container, 2, "Revenue", "1.1");
      await changeValue(view.container.querySelector<HTMLInputElement>("#mt-level")!, "1");
      await click(findButtonByAriaLabel(view.container, "Remove metric, row 1"));
      const links = Array.from(view.container.querySelectorAll('a[href^="#mt-"]'));
      expect(links.map(link => [link.getAttribute("href"), link.textContent])).toEqual([
        ["#mt-label-0", "Enter a metric name in row 1."],
        ["#mt-pvalue-1", "Enter a p-value from 0 to 1 inclusive in row 2."],
        ["#mt-level", "Enter a significance level greater than 0 and less than 1."]
      ]);
      for (const link of links) {
        const input = view.container.querySelector(link.getAttribute("href")!);
        expect(input?.getAttribute("aria-describedby")).toBe(link.id);
        expect(input?.getAttribute("aria-invalid")).toBe("true");
      }
      await enterMetric(view.container, 0, "Orders", "0");
      expect(view.container.querySelectorAll('a[href^="#mt-"]')).toHaveLength(2);
      expect(findButton(view.container, "Apply correction").disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it("validates the name limit in Unicode characters after trimming and points to the affected row", async () => {
    const label = "📈".repeat(200);
    const api = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      method: "bh", level: 0.05, num_tests: 1, num_rejected: 0, threshold_rank: 0, critical_value: 0,
      results: [{ label, p_value: 1, adjusted_p_value: 1, rejected: false }]
    }));
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterMetric(view.container, 1, label + "x", "1");
      const run = findButton(view.container, "Apply correction");
      const field = view.container.querySelector<HTMLInputElement>("#mt-label-1")!;
      expect(run.disabled).toBe(true);
      expect(field.getAttribute("aria-invalid")).toBe("true");
      expect(document.getElementById(field.getAttribute("aria-describedby")!)?.textContent)
        .toBe("Shorten the metric name in row 2 to 200 characters or fewer.");
      await click(run);
      expect(api).not.toHaveBeenCalled();

      await changeValue(field, "  " + label + "  ");
      expect(field.hasAttribute("aria-describedby")).toBe(false);
      expect(run.disabled).toBe(false);
      await click(run);
      expect(JSON.parse(String(api.mock.calls[0][1]?.body)).metrics).toEqual([{ label, p_value: 1 }]);
      expect(view.container.querySelector("tbody td")?.textContent).toBe(label);
    } finally {
      await view.unmount();
    }
  });

  it("caps the form at 100 metric rows and restores the add button after removal", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      const add = findButton(view.container, "Add metric");
      const rows = () => view.container.querySelectorAll('input[id^="mt-label-"]').length;
      const initialRows = rows();
      await act(() => {
        for (let count = initialRows; count < 101; count++) add.click();
      });
      expect(rows()).toBe(100);
      expect(add.disabled).toBe(true);
      expect(view.container.textContent).toContain("You can add up to 100 metrics.");
      await enterMetric(view.container, 99, "Revenue", "0.03");
      expect(findButton(view.container, "Apply correction").disabled).toBe(false);

      await click(findButtonByAriaLabel(view.container, "Remove metric, row 1"));
      expect(rows()).toBe(99);
      expect(add.disabled).toBe(false);
      expect(view.container.textContent).not.toContain("You can add up to 100 metrics.");
      await click(add);
      expect(rows()).toBe(100);
    } finally {
      await view.unmount();
    }
  });

  it("explains the level limits and enables correction after the level is fixed", async () => {
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterMetric(view.container, 0, "Revenue", "0");
      const level = view.container.querySelector<HTMLInputElement>("#mt-level")!;
      const run = findButton(view.container, "Apply correction");
      const hint = "Enter a significance level greater than 0 and less than 1.";
      for (const invalid of ["0", "1", ""]) {
        await changeValue(level, invalid);
        expect(run.disabled).toBe(true);
        expect(view.container.textContent).toContain(hint);
      }
      await changeValue(level, "0.01");
      expect(run.disabled).toBe(false);
      expect(view.container.textContent).not.toContain(hint);
    } finally {
      await view.unmount();
    }
  });

  it.each(["name", "p-value", "level", "method", "add", "remove"])("clears the table on a %s edit", async edit => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json(bh)));
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterBattery(view.container);
      await click(findButton(view.container, "Apply correction"));
      expect(view.container.querySelectorAll("tbody tr")).toHaveLength(2);
      const edits: Record<string, () => Promise<void>> = {
        name: () => changeValue(view.container.querySelector<HTMLInputElement>("#mt-label-0")!, "Orders"),
        "p-value": () => changeValue(view.container.querySelector<HTMLInputElement>("#mt-pvalue-0")!, "0.1"),
        level: () => changeValue(view.container.querySelector<HTMLInputElement>("#mt-level")!, "0.01"),
        method: () => changeValue(view.container.querySelector<HTMLSelectElement>("#mt-method")!, "holm"),
        add: () => click(findButton(view.container, "Add metric")),
        remove: () => click(findButtonByAriaLabel(view.container, "Remove metric, row 1"))
      };
      await edits[edit]();
      expect(view.container.querySelector("table")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "error"])("ignores a late %s after changing the method and level", async outcome => {
    const previous = pendingResponse();
    const holm = {
      ...bh, method: "holm", level: 0.001, num_rejected: 0, threshold_rank: 0, critical_value: 0,
      results: bh.results.map(metric => ({ ...metric, rejected: false }))
    };
    const api = vi.fn<typeof fetch>().mockReturnValueOnce(previous.promise).mockResolvedValueOnce(Response.json(holm));
    vi.stubGlobal("fetch", api);
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterBattery(view.container);
      const run = findButton(view.container, "Apply correction");
      await click(run);
      expect(run.disabled).toBe(true);
      await changeValue(view.container.querySelector<HTMLSelectElement>("#mt-method")!, "holm");
      await changeValue(view.container.querySelector<HTMLInputElement>("#mt-level")!, "0.001");
      expect(run.disabled).toBe(false);
      await click(run);
      expect(JSON.parse(String(api.mock.calls[1][1]?.body))).toMatchObject({ method: "holm", level: 0.001 });
      await act(() => previous.resolve(outcome === "success" ? Response.json(bh) : Response.json({ detail: "Old failure" }, { status: 422 })));
      expect(view.container.querySelector(".callout strong")?.textContent).toContain("0 of 2");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["wrong method", { ...bh, method: "holm" }],
    ["wrong level", { ...bh, level: 0.01 }],
    ["missing row", { ...bh, results: bh.results.slice(0, 1) }],
    ["reordered rows", { ...bh, results: [...bh.results].reverse() }],
    ["changed p-value", { ...bh, results: [{ ...bh.results[0], p_value: 0.0013 }, bh.results[1]] }],
    ["invalid adjusted p-value", { ...bh, results: [bh.results[0], { ...bh.results[1], adjusted_p_value: 3 }] }],
    ["wrong decision count", { ...bh, num_rejected: 2, threshold_rank: 2 }],
    ["wrong cutoff", { ...bh, critical_value: 0.2 }],
    ["inconsistent decision", { ...bh, results: [{ ...bh.results[0], adjusted_p_value: 0.3 }, bh.results[1]] }],
    ["a precise adjusted p-value above the level marked significant", {
      ...bh, results: [{ ...bh.results[0], adjusted_p_value: 0.0500001 }, bh.results[1]]
    }],
    ["missing statistics", {}]
  ])("rejects a response with %s and allows a retry", async (_reason, invalid) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(invalid)).mockResolvedValueOnce(Response.json(bh)));
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterBattery(view.container);
      const run = findButton(view.container, "Apply correction");
      await click(run);
      expect(view.container.querySelector(".error")?.textContent).toBe("Multiple-testing correction unavailable.");
      expect(view.container.querySelector("table")).toBeNull();
      await click(run);
      expect(view.container.querySelectorAll("tbody tr")).toHaveLength(2);
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([[0.0249999, 0.0500004, 0.05], [2e-7, 6e-7, 5e-7]])(
    "shows distinct raw and adjusted values on both sides of the level (%s, %s, %s)", async (first, second, level) => {
      vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
        ...bh, level, critical_value: first,
        results: [
          { label: "A", p_value: first, adjusted_p_value: first * 2, rejected: true },
          { label: "B", p_value: second, adjusted_p_value: second, rejected: false }
        ]
      })));
      const view = await renderIntoDocument(<MultipleTestingSection />);
      try {
        await enterMetric(view.container, 0, "A", String(first));
        await enterMetric(view.container, 1, "B", String(second));
        await changeValue(view.container.querySelector<HTMLInputElement>("#mt-level")!, String(level));
        await click(findButton(view.container, "Apply correction"));
        expect(Array.from(view.container.querySelectorAll("tbody tr"), row => Array.from(row.children, cell => cell.textContent)))
          .toEqual([
            ["A", String(first), String(first * 2), "Significant"],
            ["B", String(second), String(second), "Not significant"]
          ]);
      } finally {
        await view.unmount();
      }
    }
  );

  it("keeps the decision interpretable when an older server rounds the adjusted value to the level", async () => {
    const p = 0.0500004;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...bh, num_tests: 1, num_rejected: 0, threshold_rank: 0, critical_value: 0,
      results: [{ label: "Revenue", p_value: p, adjusted_p_value: 0.05, rejected: false }]
    })));
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterMetric(view.container, 0, "Revenue", String(p));
      await click(findButton(view.container, "Apply correction"));
      expect(Array.from(view.container.querySelectorAll("tbody td"), cell => cell.textContent))
        .toEqual(["Revenue", String(p), "> 0.05", "Not significant"]);
    } finally {
      await view.unmount();
    }
  });

  it("shows the submitted level and the largest rejected raw p-value when the API rounds the cutoff", async () => {
    const metrics = [
      { label: "Clicks", p_value: 0.0000002, adjusted_p_value: 0, rejected: true },
      { label: "Clicks", p_value: 0.0000006, adjusted_p_value: 0.000001, rejected: false }
    ];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...bh, level: 0.0000005, critical_value: 0, results: metrics
    })));
    const view = await renderIntoDocument(<MultipleTestingSection />);
    try {
      await enterMetric(view.container, 0, "Clicks", "0.0000002");
      await enterMetric(view.container, 1, "Clicks", "0.0000006");
      await changeValue(view.container.querySelector<HTMLInputElement>("#mt-level")!, "0.0000005");
      await click(findButton(view.container, "Apply correction"));
      const summary = view.container.querySelector(".callout")!.textContent!;
      expect(Number(/at level ([\d.e+-]+)\./.exec(summary)?.[1])).toBe(0.0000005);
      expect(Number(/at or below ([\d.e+-]+)\./.exec(summary)?.[1])).toBe(0.0000002);
      expect(Array.from(view.container.querySelectorAll("tbody tr"), row => row.lastElementChild?.textContent))
        .toEqual(["Significant", "Not significant"]);
      expect(view.container.querySelector("tbody tr td:nth-child(3)")?.textContent).toBe("≤ 5e-7");
    } finally {
      await view.unmount();
    }
  });
});
