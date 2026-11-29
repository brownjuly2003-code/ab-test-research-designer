// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// recharts' ResponsiveContainer measures its parent, which is 0×0 in jsdom; inject a fixed size so the
// Kaplan–Meier chart actually renders (same shim as SequentialBoundaryChart.test.tsx).
vi.mock("recharts", async () => {
  const actual = await vi.importActual<typeof import("recharts")>("recharts");
  const React = await vi.importActual<typeof import("react")>("react");
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
      React.cloneElement(
        React.Children.only(children) as React.ReactElement<Record<string, unknown>>,
        { width: 720, height: 280 } as Record<string, unknown>
      )
  };
});

import SurvivalResultsSection, { buildSurvivalSeries, parseSurvivalArm } from "../SurvivalResultsSection";
import i18n from "../../../i18n";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";

const controlInput = "0 1\n3 0";
const treatmentInput = "2 1\n2 0";
const censoredInput = "2 0\n4 0";
const controlPoint = { time: 0, survival: 0.5, at_risk: 2, n_events: 1, std_error: 0.353553, ci_lower: 0, ci_upper: 1 };
// The original two-arm response has no method or summary arrays.
const legacyLogRank = {
  chi_square: 0.0588, degrees_of_freedom: 1, p_value: 0.808365, is_significant: false,
  observed_control: 1, expected_control: 0.8333, observed_treatment: 1, expected_treatment: 1.1667,
  n_control: 2, n_treatment: 2, control_curve: [controlPoint], treatment_curve: [{ ...controlPoint, time: 2 }],
  verdict: "No significant difference in survival", interpretation: "Two-arm log-rank test"
};
const twoArmSummaries = [
  { n: 2, observed: 1, expected: 0.8333 }, { n: 2, observed: 1, expected: 1.1667 }
];
const coxResult = {
  ...legacyLogRank, test_type: "cox", chi_square: 0.0583, p_value: 0.809221,
  arm_summaries: twoArmSummaries, additional_arm_curves: [],
  hazard_ratio: 0.7071, hazard_ratio_ci_lower: 0.0424, hazard_ratio_ci_upper: 11.7865,
  log_hazard_ratio: -0.346574, log_hazard_ratio_se: 1.4355, interpretation: "Cox proportional-hazards fit"
};
const weightedResult = {
  ...legacyLogRank, test_type: "fleming_harrington", fh_rho: 1, fh_gamma: 0,
  arm_summaries: twoArmSummaries, additional_arm_curves: [],
  chi_square: 0.1667, p_value: 0.683091, interpretation: "Fleming-Harrington G(1, 0)"
};
const threeArmResult = {
  ...legacyLogRank, test_type: "log_rank", chi_square: 1.2516, p_value: 0.534837, degrees_of_freedom: 2,
  expected_control: 0.5333, expected_treatment: 0.7333, additional_arm_curves: [[]],
  arm_summaries: [
    { n: 2, observed: 1, expected: 0.5333 }, { n: 2, observed: 1, expected: 0.7333 },
    { n: 2, observed: 0, expected: 0.7333 }
  ],
  interpretation: "Log-rank test across three arms"
};

describe("parseSurvivalArm", () => {
  it("parses durations with explicit event / censor flags", () => {
    expect(parseSurvivalArm("6 1\n6 0\n7 1")).toEqual({
      durations: [6, 6, 7],
      events_observed: [true, false, true]
    });
  });

  it("treats spreadsheet boolean flags like their numeric equivalents", () => {
    const rows = ['"1,5","TRUE"', "2\tfalse", "3;True", "4,25 FaLsE", "5"];
    expect(parseSurvivalArm(rows.join("\r\n"))).toEqual({
      durations: [1.5, 2, 3, 4.25, 5],
      events_observed: [true, false, true, false, true]
    });
  });

  it("treats a bare duration as an observed event", () => {
    expect(parseSurvivalArm("5\n8")).toEqual({
      durations: [5, 8],
      events_observed: [true, true]
    });
  });

  it.each([
    ['\uFEFF"Duration","Event"', '"2,5",TRUE', "3,0"],
    ['"duration",\t"event"', '"2,5",TRUE', "3,0"],
    [" time ; STATUS ", "2,5;1", "3;FALSE"],
    ["durations\tevents_observed", "2,5\tTrue", "3\t0"]
  ])("reads a survival table with header %j", (header, event, censored) => {
    expect(parseSurvivalArm(["", header, event, "", censored].join("\r\n"))).toEqual({
      durations: [2.5, 3], events_observed: [true, false]
    });
  });

  it("requires observations below a survival table header", () => {
    expect(parseSurvivalArm("duration,event\n")).toEqual({ error: "emptyArm" });
  });

  it.each([
    ["duration,event\n3", "invalidStatus", 2],
    ["duration;event\n2,0", "invalidStatus", 2],
    ["time\tstatus\n1\t1\n2\t", "invalidStatus", 3],
    ["duration,event\nduration,event", "invalidDuration", 2],
    ["1,1\ntime,status", "invalidDuration", 2],
    ["duration,censored\n1,1", "invalidDuration", 1],
    ["event,duration\n1,1", "invalidDuration", 1],
    ["time,status,arm\n1,1,A", "extraColumns", 1]
  ] as const)("reports the original row for invalid header or data in %j", (input, error, line) => {
    expect(parseSurvivalArm(input)).toMatchObject({ error, line });
  });

  it("preserves zero durations, censor flags and duration-only rows in a pasted table", () => {
    expect(parseSurvivalArm(" 0 , 0 \r\n 2.5\t1\r\n3; 0\r\n 4  \r\n")).toEqual({
      durations: [0, 2.5, 3, 4],
      events_observed: [false, true, false, true]
    });
  });

  it("reads decimal commas in tab and semicolon tables and preserves comma-separated flags", () => {
    expect(parseSurvivalArm(" 2,5\t0\r\n0,125; 1\r\n2,0\r\n3,1")).toEqual({
      durations: [2.5, 0.125, 2, 3],
      events_observed: [false, true, false, true]
    });
  });

  it("reads space-separated flags after decimal commas while preserving padded CSV", () => {
    const rows = [" 2,5  0 ", ",75 1", "+1,25e-1 0", "2,0", "3, 1", "4 , 0", '"6,5" ,1'];
    expect(parseSurvivalArm(rows.join("\n"))).toEqual({
      durations: [2.5, 0.75, 0.125, 2, 3, 4, 6.5],
      events_observed: [false, true, false, false, true, false, true]
    });
  });

  it("keeps quoted spreadsheet durations and censor flags in their original columns", () => {
    const rows = ['"2,5","0"', '1.25,"1"', '" 3,0 ";0', '"4,25"\t"1"', '"5,0"', '6,0', ' "7,5"   "0" '];
    expect(parseSurvivalArm(rows.join("\r\n"))).toEqual({
      durations: [2.5, 1.25, 3, 4.25, 5, 6, 7.5],
      events_observed: [false, true, false, true, true, false, false]
    });
  });

  it("reads decimal fractions without a leading zero in a single duration cell", () => {
    const rows = ['",5","1"', ",25\t0", "+,125;1", '",75"', ".5 0"];
    expect(parseSurvivalArm(rows.join("\n"))).toEqual({
      durations: [0.5, 0.25, 0.125, 0.75, 0.5],
      events_observed: [true, false, true, true, false]
    });
  });

  it.each([
    ["0x10", "invalidDuration"], ["0b10", "invalidDuration"], ["0o10", "invalidDuration"],
    ["1e-400", "durationOutOfRange"], ["1e309", "durationOutOfRange"], ["-1e-400", "invalidDuration"]
  ])("rejects invalid or out-of-range duration %s on its original row", (value, error) => {
    const prefix = "duration;event\n3;TRUE\n";
    const row = '"' + value + '";FALSE';
    expect(parseSurvivalArm(prefix + row)).toEqual({
      error, line: 3, start: prefix.length, end: prefix.length + row.length
    });
  });

  it("preserves representable decimal durations and exact zero with an exponent", () => {
    const rows = ["time;status", "0,0e-400;1", "+5e-324;0", "2.;1", ".25E+1;0"];
    expect(parseSurvivalArm(rows.join("\n"))).toEqual({
      durations: [0, Number.MIN_VALUE, 2, 2.5], events_observed: [true, false, true, false]
    });
  });

  it.each([
    ["a missing duration before a CSV flag", ",1", "invalidDuration", 1],
    ["a negative decimal fraction", "-,5;1", "invalidDuration", 1],
    ["a quoted empty duration", '"",1', "invalidDuration", 1],
    ["a row with only a quoted empty cell", '""', "invalidDuration", 1],
    ["a quoted empty status", '"2,5",""', "invalidStatus", 1],
    ["a misspelled boolean flag", "2 TRUE\n3 FASLE", "invalidStatus", 2],
    ["a boolean in the duration column", "TRUE,1", "invalidDuration", 1],
    ["a comma inside the quoted status", '2,"1,0"', "invalidStatus", 1],
    ["a semicolon inside the quoted status", '2,"1;0"', "invalidStatus", 1],
    ["an extra quoted column", '"2,5",0,"1"', "extraColumns", 1],
    ["an unclosed quoted duration", '3 0\n"2,5', "invalidDuration", 2],
    ["a quote inside a number", '2"3",1', "invalidDuration", 1],
    ["a missing flag after a decimal comma", "2,5\t", "invalidStatus", 1],
    ["a missing fractional part", "2,;1", "invalidDuration", 1],
    ["two decimal commas", "2,5,6;1", "invalidDuration", 1],
    ["an extra spreadsheet column", "2,5\t0\t1", "extraColumns", 1],
    ["an empty status", "5\t", "invalidStatus", 1],
    ["a gap between fields", "5, ,0", "extraColumns", 1],
    ["a bad space-separated flag after a decimal comma", "2,5 2", "invalidStatus", 1],
    ["an extra flag after a space-separated decimal", "2,5 0 1", "extraColumns", 1],
    ["a third column", "5 1 0", "extraColumns", 1],
    ["an empty spreadsheet row", "4 1\n\t\n5 0", "invalidDuration", 2]
  ] as const)("rejects %s", (_label, row, error, line) => {
    expect(parseSurvivalArm(row)).toMatchObject({ error, line });
  });

  it("maps CRLF and CR to textarea selection offsets, including blank lines", () => {
    expect(parseSurvivalArm("2\t1\r\n\r5,\r\n8")).toEqual({ error: "invalidStatus", line: 3, start: 5, end: 7 });
  });

  it.each([
    ["NEXT LINE", "\u0085"], ["LINE SEPARATOR", "\u2028"], ["PARAGRAPH SEPARATOR", "\u2029"]
  ])("preserves separate observations across Unicode %s", (_name, separator) => {
    expect(parseSurvivalArm(["5", "0"].join(separator))).toEqual({
      durations: [5, 0], events_observed: [true, true]
    });
  });

  it("locates an empty duration after mixed Unicode and CRLF line breaks", () => {
    expect(parseSurvivalArm("5\u2028\u2029\r\n\t1\u00854")).toEqual({
      error: "invalidDuration", line: 4, start: 4, end: 6
    });
  });

  it("rejects empty input, negative durations and invalid event flags", () => {
    expect(parseSurvivalArm("")).toEqual({ error: "emptyArm" });
    expect(parseSurvivalArm("-1 1")).toMatchObject({ error: "invalidDuration" });
    expect(parseSurvivalArm("5 2")).toMatchObject({ error: "invalidStatus" });
    expect(parseSurvivalArm("x 1")).toMatchObject({ error: "invalidDuration" });
  });
});

describe("buildSurvivalSeries", () => {
  it("merges both arms onto a shared carry-forward timeline starting at S(0)=1", () => {
    const control = [{ time: 2, survival: 0.8, at_risk: 5, n_events: 1, std_error: 0, ci_lower: 0, ci_upper: 1 }];
    const treatment = [{ time: 3, survival: 0.9, at_risk: 10, n_events: 1, std_error: 0, ci_lower: 0, ci_upper: 1 }];
    expect(buildSurvivalSeries([{ points: control, followUpEnd: 3 }, { points: treatment, followUpEnd: 3 }])).toEqual([
      { time: 0, survival: [1, 1] },
      { time: 2, survival: [0.8, 1] },
      { time: 3, survival: [0.8, 0.9] }
    ]);
  });

  it("keeps a fully censored arm at one through its last observation and ends the other arm at its final event", () => {
    const treatment = [{ ...controlPoint, time: 0 }, { ...controlPoint, time: 2, survival: 0 }];
    expect(buildSurvivalSeries([{ points: [], followUpEnd: 5 }, { points: treatment, followUpEnd: 2 }])).toEqual([
      { time: 0, survival: [1, 0.5] },
      { time: 2, survival: [1, 0] },
      { time: 5, survival: [1, null] }
    ]);
  });

  it("ends a censored control plateau before a later treatment event", () => {
    expect(buildSurvivalSeries([
      { points: [controlPoint], followUpEnd: 2 },
      { points: [{ ...controlPoint, time: 4 }], followUpEnd: 6 }
    ])).toEqual([
      { time: 0, survival: [0.5, 1] },
      { time: 2, survival: [0.5, 1] },
      { time: 4, survival: [null, 0.5] },
      { time: 6, survival: [null, 0.5] }
    ]);
  });
});

describe("SurvivalResultsSection", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the survival form with control and treatment inputs", async () => {
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Survival curves (log-rank family)");
      expect(view.container.querySelectorAll("textarea").length).toBe(2);
      expect(view.container.querySelector("select")).not.toBeNull();
      expect(findButton(view.container, "Add arm")).toBeTruthy();
      expect(findButton(view.container, "Run survival analysis")).toBeTruthy();
    } finally {
      await view.unmount();
    }
  });

  it("posts both arms and renders the log-rank result with the Kaplan–Meier curve", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => legacyLogRank }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      const [controlArea, treatmentArea] = Array.from(view.container.querySelectorAll("textarea"));
      await changeValue(controlArea as HTMLTextAreaElement, controlInput);
      await changeValue(treatmentArea as HTMLTextAreaElement, treatmentInput);

      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(String(url)).toContain("/api/v1/results/survival");
      const body = JSON.parse(String(requestInit.body));
      expect(body.control_arm.durations).toEqual([0, 3]);
      expect(body.treatment_arm.events_observed).toEqual([true, false]);
      expect(body.additional_arms).toEqual([]);
      expect(body.test_type).toBe("log_rank");
      expect(body.alpha).toBe(0.05);

      expect(view.container.textContent).toContain(legacyLogRank.verdict);
      expect(view.container.textContent).toContain("0.0588");
      const chart = view.container.querySelector('[role="application"][aria-label="Kaplan–Meier survival curves"]')!;
      const timeTicks = Array.from(chart.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value"), tick => tick.textContent);
      expect(timeTicks).toContain("3"); // Control was last observed at 3, after the last event at 2.
      // and the per-arm step-point data table equivalents render
      expect(view.container.querySelectorAll("table").length).toBe(2);
      expect(Array.from(view.container.querySelectorAll("thead th:last-child"), th => th.textContent))
        .toEqual(["95% CI", "95% CI"]);
      const [controlTable, treatmentTable] = view.container.querySelectorAll("table");
      const note = document.getElementById(controlTable.getAttribute("aria-describedby") ?? "");
      expect(note?.textContent).toBe("After the last event, follow-up continued through t = 3.");
      // The treatment arm's final event and censoring both occurred at time 2.
      expect(treatmentTable.hasAttribute("aria-describedby")).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { method: "log_rank", result: legacyLogRank, p: 0.01, significant: true, expected: "< 0.01" },
    { method: "log_rank", result: legacyLogRank, p: 0.01, significant: false, expected: "≥ 0.01" },
    { method: "fleming_harrington", result: weightedResult, p: 0.0099998, significant: true, expected: "0.0099998" },
    { method: "cox", result: coxResult, p: 0.0100002, significant: false, expected: "0.0100002" },
  ])("shows $expected in the $method p-value card", async ({ method, result, p, significant, expected }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...result, p_value: p, is_significant: significant
    })));
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, method);
      await changeValue(view.container.querySelector<HTMLInputElement>("#survival-alpha")!, "0.01");
      const [control, treatment] = view.container.querySelectorAll("textarea");
      await changeValue(control, controlInput);
      await changeValue(treatment, treatmentInput);
      await click(findButton(view.container, "Run survival analysis"));
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === i18n.t("results.survivalResults.results.pValue"));
      expect(label?.nextElementSibling?.textContent).toBe(expected);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { reported: 7.815, unrounded: 7.81496, compact: "7.81", hasDetail: true },
    { reported: 0.375, unrounded: 0.375, compact: "0.375", hasDetail: false },
    { reported: 7.815, unrounded: null, compact: "7.82", hasDetail: false }
  ])("shows $compact and offers extra digits when available (unrounded $unrounded)", async ({ reported, unrounded, compact, hasDetail }) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...weightedResult, chi_square: reported, chi_square_unrounded: unrounded
    })));
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "fleming_harrington");
      const [control, treatment] = view.container.querySelectorAll("textarea");
      await changeValue(control, controlInput);
      await changeValue(treatment, treatmentInput);
      await click(findButton(view.container, "Run survival analysis"));
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === i18n.t("results.survivalResults.statistic.chiSquare"));
      expect(label?.nextElementSibling?.textContent).toBe(compact);
      const details = label?.parentElement?.querySelector("details");
      if (hasDetail) {
        expect(details?.open).toBe(false);
        expect(details?.querySelector("summary")?.textContent).toBe("Unrounded χ²");
        expect(details?.textContent).toContain(String(unrounded));
      } else {
        expect(details).toBeNull();
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { issue: "a negative unrounded statistic", valid: legacyLogRank, invalid: { ...legacyLogRank, chi_square_unrounded: -1 } },
    { issue: "a missing expected count", valid: legacyLogRank, invalid: { ...legacyLogRank, expected_control: undefined } },
    { issue: "a missing curve bound", valid: legacyLogRank, invalid: {
      ...legacyLogRank, control_curve: [{ ...controlPoint, ci_lower: undefined }]
    } },
    { issue: "a log-rank response to a Cox request", valid: coxResult, invalid: legacyLogRank },
    { issue: "an incomplete hazard ratio interval", valid: coxResult, invalid: { ...coxResult, hazard_ratio_ci_upper: null } },
    { issue: "a hazard ratio on a log-rank response", valid: legacyLogRank, invalid: { ...legacyLogRank, hazard_ratio: 2 } },
    { issue: "different weights", valid: weightedResult, invalid: { ...weightedResult, fh_rho: 0, fh_gamma: 1 } },
    { issue: "the wrong control size", valid: legacyLogRank, invalid: { ...legacyLogRank, n_control: 3 } },
    { issue: "an incorrect risk set at a censoring tie", valid: legacyLogRank, invalid: {
      ...legacyLogRank, treatment_curve: [{ ...controlPoint, time: 2, at_risk: 1 }]
    } },
    { issue: "curves from swapped arms", valid: legacyLogRank, invalid: {
      ...legacyLogRank, control_curve: legacyLogRank.treatment_curve, treatment_curve: legacyLogRank.control_curve
    } },
    { issue: "missing per-arm summaries", valid: threeArmResult, invalid: { ...threeArmResult, arm_summaries: undefined } },
    { issue: "a contradictory arm summary", valid: threeArmResult, invalid: {
      ...threeArmResult, arm_summaries: [threeArmResult.arm_summaries[1], ...threeArmResult.arm_summaries.slice(1)]
    } },
    { issue: "a missing additional curve", valid: threeArmResult, invalid: { ...threeArmResult, additional_arm_curves: [] } },
    { issue: "an event in a fully censored arm", valid: threeArmResult, invalid: {
      ...threeArmResult, additional_arm_curves: [legacyLogRank.treatment_curve]
    } }
  ])("rejects $issue and renders the requested calculation on retry", async ({ valid, invalid }) => {
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...invalid, verdict: "Unexpected survival result" }))
      .mockResolvedValueOnce(Response.json(valid));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      if ("test_type" in valid) await changeValue(view.container.querySelector("select")!, valid.test_type);
      if (valid === threeArmResult) await click(findButton(view.container, "Add arm"));
      const [control, treatment, extra] = view.container.querySelectorAll("textarea");
      await changeValue(control, controlInput);
      await changeValue(treatment, treatmentInput);
      if (extra) await changeValue(extra, censoredInput);
      const run = findButton(view.container, "Run survival analysis");
      await click(run);
      expect(view.container.querySelector(".error")?.textContent).toContain("Analysis is unavailable");
      expect(view.container.querySelector("table")).toBeNull();
      expect(view.container.textContent).not.toContain("Unexpected survival result");
      await click(run);
      expect(fetchMock.mock.calls[1][1]?.body).toBe(fetchMock.mock.calls[0][1]?.body);
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain(valid.interpretation);
      expect(view.container.querySelector('[role="application"][aria-label="Kaplan–Meier survival curves"]')).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { arm: "Treatment arm", input: "  \n", hint: "at least one observation" },
    { arm: "Treatment arm", input: "5\t1\n\t0", line: 2, row: "\t0", hint: "non-negative duration" },
    { arm: "Control arm", input: "5,1,0\n2", line: 1, row: "5,1,0", hint: "extra columns" },
    { arm: "Arm 3", input: "\n2 0\n\n4;2\n9", line: 4, row: "4;2", hint: "censored" }
  ])("locates an invalid observation in $arm and blocks submission ($hint)", async ({ arm, input, line, row, hint }) => {
    const fetchMock = vi.fn().mockRejectedValue(new Error("Unexpected request"));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Add arm"));
      const fields = Array.from(view.container.querySelectorAll("textarea"));
      const invalid = fields.find(field => field.labels[0].textContent === arm)!;
      for (const field of fields) await changeValue(field, field === invalid ? input : "6 1");
      let descriptionOnFocus = "";
      invalid.addEventListener("focus", () => {
        const ids = invalid.getAttribute("aria-describedby")?.split(/\s+/) ?? [];
        descriptionOnFocus = ids.map(id => document.getElementById(id)?.textContent).join(" ");
      }, { once: true });

      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      const message = view.container.querySelector('[role="alert"]')!.textContent!;
      expect(message).toContain(arm);
      expect(message).toContain(hint);
      expect(document.activeElement).toBe(invalid);
      expect(descriptionOnFocus).toContain(message);
      expect(descriptionOnFocus).toContain("One subject per line");
      expect(Array.from(view.container.querySelectorAll('[aria-invalid="true"]'))).toEqual([invalid]);
      expect(invalid.value).toBe(input);
      if (line !== undefined) {
        expect(message).toContain(`line ${line}`);
        expect(invalid.value.slice(invalid.selectionStart, invalid.selectionEnd)).toBe(row);
      }
      await changeValue(invalid, "2 1");
      expect(view.container.querySelector('[aria-invalid="true"]')).toBeNull();
      expect(invalid.getAttribute("aria-describedby")).toBe("survival-data-help");
      expect(view.container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("renders the event-time risk sets for unsorted observations with tied events and early censoring", async () => {
    const result = {
      ...legacyLogRank, test_type: "log_rank", n_control: 4, observed_control: 3,
      expected_control: 2.8, expected_treatment: 1.2, chi_square: 0.1111, p_value: 0.738883,
      arm_summaries: [{ n: 4, observed: 3, expected: 2.8 }, { n: 2, observed: 1, expected: 1.2 }],
      additional_arm_curves: [],
      control_curve: [
        { time: 2, survival: 0.333333, at_risk: 3, n_events: 2, std_error: 0.272166, ci_lower: 0, ci_upper: 0.866768 },
        { time: 4, survival: 0, at_risk: 1, n_events: 1, std_error: 0, ci_lower: 0, ci_upper: 0 }
      ]
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result)));
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      const [control, treatment] = view.container.querySelectorAll("textarea");
      await changeValue(control, "4 1\n0 0\n2 1\n2 1");
      await changeValue(treatment, treatmentInput);
      await click(findButton(view.container, "Run survival analysis"));
      const rows = view.container.querySelector("table")!.tBodies[0].rows;
      expect(Array.from(rows, row => Array.from(row.cells, cell => cell.textContent))).toEqual([
        ["2", "3", "2", "0.333", "0.000 – 0.867"], ["4", "1", "1", "0.000", "0.000 – 0.000"]
      ]);
    } finally {
      await view.unmount();
    }
  });

  it("sends an added third arm and includes it in the chart and summary table", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => threeArmResult }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Add arm"));
      await flushEffects();
      const textareas = Array.from(view.container.querySelectorAll("textarea"));
      expect(textareas.length).toBe(3);
      await changeValue(textareas[0] as HTMLTextAreaElement, controlInput);
      await changeValue(textareas[1] as HTMLTextAreaElement, treatmentInput);
      await changeValue(textareas[2] as HTMLTextAreaElement, censoredInput);
      await changeValue(view.container.querySelector<HTMLInputElement>("#survival-alpha")!, "0.0600475");

      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.additional_arms).toEqual([{ durations: [2, 4], events_observed: [false, false] }]);
      expect(body.alpha).toBe(0.0600475);

      const chart = view.container.querySelector("figure")!;
      expect(chart.querySelectorAll(".recharts-line")).toHaveLength(3);
      expect(chart.querySelector(".recharts-legend-wrapper")?.textContent).toContain("Arm 3");

      // Per-arm summary table (only rendered for k > 2) plus three curve tables.
      expect(view.container.textContent).toContain("Per-arm events");
      expect(view.container.textContent).toContain("Arm 3");
      expect(view.container.querySelectorAll("table").length).toBe(4);
      const headers = Array.from(view.container.querySelectorAll("thead th:last-child"), th => th.textContent);
      expect(headers.slice(1)).toEqual(["93.99525% CI", "93.99525% CI", "93.99525% CI"]);
      const tables = view.container.querySelectorAll("table");
      expect(tables[3].tBodies[0].textContent).toBe("No events observed. Estimated survival remained 1 through t = 4.");
      expect(tables[3].getAttribute("aria-label")).toBe("Arm 3");
      expect(tables[1].tBodies[0].textContent).not.toContain("No events observed");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0.7071, 0.0424, 11.7865, "0.707 [0.0424, 11.8]", "0.0646", "93.54% CI"],
    [0.99999, 0.99998, 1.00001, "0.99999 [0.99998, 1.00001]", "0.012345678901234567", "98.7654321098765433% CI"],
    [1.00001, 0.99999, 1.00002, "1.00001 [0.99999, 1.00002]", "1e-3", "99.9% CI"],
    [1, 1, 1.2, "1 [1, 1.2]", "0.1", "90% CI"],
  ] as const)("sends test_type cox and renders %s in the hazard-ratio card", async (hr, lower, upper, expected, alpha, ci) => {
    const result = { ...coxResult, hazard_ratio: hr, hazard_ratio_ci_lower: lower, hazard_ratio_ci_upper: upper };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => result }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      const select = view.container.querySelector("select") as HTMLSelectElement;
      await changeValue(select, "cox");
      await flushEffects();
      // Cox is a two-arm regression: the add-arm button disappears, no FH exponent inputs.
      const buttonLabels = Array.from(view.container.querySelectorAll("button")).map((b) => b.textContent);
      expect(buttonLabels).not.toContain("Add arm");
      expect(view.container.querySelector("#survival-fh-rho")).toBeNull();

      await changeValue(view.container.querySelector<HTMLInputElement>("#survival-alpha")!, alpha);
      const [controlArea, treatmentArea] = Array.from(view.container.querySelectorAll("textarea"));
      await changeValue(controlArea as HTMLTextAreaElement, controlInput);
      await changeValue(treatmentArea as HTMLTextAreaElement, treatmentInput);
      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.test_type).toBe("cox");
      expect(body.additional_arms).toEqual([]);

      expect(body.alpha).toBe(Number(alpha));
      expect(Array.from(view.container.querySelectorAll("thead th:last-child"), cell => cell.textContent))
        .toEqual([ci, ci]);
      const label = Array.from(view.container.querySelectorAll(".card > strong"))
        .find(element => element.textContent === `Hazard ratio [${ci}]`);
      expect(label?.nextElementSibling?.textContent).toBe(expected);
      expect(view.container.textContent).toContain("Wald χ²");
    } finally {
      await view.unmount();
    }
  });

  it.each(["", "2 1\n4 0", "4;2"])("reports the Cox arm count before validating extra-arm input %j", async extraInput => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => ({}) }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Add arm"));
      await flushEffects();
      const select = view.container.querySelector("select") as HTMLSelectElement;
      await changeValue(select, "cox");
      await flushEffects();
      const textareas = Array.from(view.container.querySelectorAll("textarea"));
      await changeValue(textareas[0] as HTMLTextAreaElement, "1 1\n2 1");
      await changeValue(textareas[1] as HTMLTextAreaElement, "6 1\n6 0");
      await changeValue(textareas[2], extraInput);

      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.querySelector('[role="alert"]')?.textContent).toContain("exactly two arms");
      expect(document.activeElement).toBe(select);
      expect(textareas[2].value).toBe(extraInput);
    } finally {
      await view.unmount();
    }
  });

  it.each(["Control arm", "Treatment arm", "Arm 3"])("identifies %s when it exceeds the observation limit", async label => {
    const fetchMock = vi.fn(async () => Response.json(threeArmResult));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await click(findButton(view.container, "Add arm"));
      const fields = Array.from(view.container.querySelectorAll("textarea"));
      const oversized = fields.find(field => field.labels[0].textContent === label)!;
      for (const field of fields.slice(0, fields.indexOf(oversized))) await changeValue(field, controlInput);
      await changeValue(oversized, Array(1001).fill("2 0").join("\n"));
      // Later arms are empty so the alert identifies which field the form checked first.
      await click(findButton(view.container, "Run survival analysis"));
      expect(fetchMock.mock.calls.length).toBe(0);
      expect(document.activeElement).toBe(oversized);
      const message = view.container.querySelector('[role="alert"]')?.textContent;
      expect(message).toContain(label);
      expect(message).toContain("1,001");
      expect(message).toContain("1,000");
    } finally {
      await view.unmount();
    }
  });

  it("sends the Fleming-Harrington exponents when the weighted test is selected", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: false, json: async () => ({}) }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await flushEffects();
      const select = view.container.querySelector("select") as HTMLSelectElement;
      await changeValue(select, "fleming_harrington");
      await flushEffects();
      // The rho / gamma exponent inputs appear only on the weighted branch.
      expect(view.container.querySelector("#survival-fh-rho")).not.toBeNull();
      expect(view.container.querySelector("#survival-fh-gamma")).not.toBeNull();

      const [controlArea, treatmentArea] = Array.from(view.container.querySelectorAll("textarea"));
      await changeValue(controlArea as HTMLTextAreaElement, "1 1\n2 1");
      await changeValue(treatmentArea as HTMLTextAreaElement, "6 1\n6 0");
      await click(findButton(view.container, "Run survival analysis"));
      await flushEffects();

      const [, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      const body = JSON.parse(String(requestInit.body));
      expect(body.test_type).toBe("fleming_harrington");
      expect(body.fh_rho).toBe(1);
      expect(body.fh_gamma).toBe(0);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["fh-rho", "", "0", "fh_rho"],
    ["fh-rho", "-0.1", "0.25", "fh_rho"],
    ["fh-gamma", "", "4", "fh_gamma"],
    ["fh-gamma", "4.1", "1.75", "fh_gamma"],
    ["alpha", "", "0.0600475", "alpha"],
    ["alpha", "0.0009", "0.001", "alpha"],
    ["alpha", "0.101", "0.1", "alpha"]
  ])("blocks %s = '%s' and submits the corrected value %s", async (field, invalid, valid, key) => {
    const result = {
      ...weightedResult,
      interpretation: "Weighted survival result",
      fh_rho: key === "fh_rho" ? Number(valid) : weightedResult.fh_rho,
      fh_gamma: key === "fh_gamma" ? Number(valid) : weightedResult.fh_gamma
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<SurvivalResultsSection />);
    try {
      await changeValue(view.container.querySelector("select")!, "fleming_harrington");
      const [control, treatment] = view.container.querySelectorAll("textarea");
      await changeValue(control, controlInput);
      await changeValue(treatment, treatmentInput);
      const input = view.container.querySelector<HTMLInputElement>(`#survival-${field}`)!;
      const run = findButton(view.container, "Run survival analysis");
      await changeValue(input, invalid);
      await click(run);
      expect(fetchMock).not.toHaveBeenCalled();
      expect(input.validationMessage).not.toBe("");
      await changeValue(input, valid);
      await click(run);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))[key]).toBe(Number(valid));
      expect(view.container.textContent).toContain(result.interpretation);
    } finally {
      await view.unmount();
    }
  });

  it.each([["log_rank", legacyLogRank], ["cox", coxResult]] as const)(
    "omits hidden exponents when switching from Fleming-Harrington to %s", async (method, result) => {
      const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(result));
      vi.stubGlobal("fetch", fetchMock);
      const view = await renderIntoDocument(<SurvivalResultsSection />);
      try {
        const select = view.container.querySelector("select")!;
        await changeValue(select, "fleming_harrington");
        await changeValue(view.container.querySelector<HTMLInputElement>("#survival-fh-rho")!, "5");
        await changeValue(select, method);
        const [control, treatment] = view.container.querySelectorAll("textarea");
        await changeValue(control, controlInput);
        await changeValue(treatment, treatmentInput);
        await click(findButton(view.container, "Run survival analysis"));
        const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
        expect(body.test_type).toBe(method);
        expect(body).not.toHaveProperty("fh_rho");
        expect(body).not.toHaveProperty("fh_gamma");
        expect(view.container.textContent).toContain(result.interpretation);
      } finally {
        await view.unmount();
      }
    }
  );
});
