// @vitest-environment jsdom

import { act } from "react";
import { expect, it, vi } from "vitest";
import i18n from "../i18n";
import { flushEffects, renderIntoDocument } from "../test/dom";
import ComparisonDashboard from "./ComparisonDashboard";
import PowerCurveChart from "./PowerCurveChart";
import SensitivityTable from "./SensitivityTable";
import PowerCurveSection from "./results/PowerCurveSection";
import { buildAnalysisResult, buildMultiProjectComparison, resetResultsStores, seedResultsStores } from "./results/__tests__/resultsTestUtils";

// Give real Recharts a viewport in jsdom and open its tooltip at the first MDE.
vi.mock("recharts", async () => {
  const actual = await vi.importActual<typeof import("recharts")>("recharts");
  const React = await vi.importActual<typeof import("react")>("react");
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
      React.cloneElement(children, { width: 720, height: 280 }),
    Tooltip: (props: React.ComponentProps<typeof actual.Tooltip>) =>
      <actual.Tooltip {...props} active defaultIndex={0} />
  };
});

const cells = [
  { mde: 0.00004, power: 0.8, sample_size_per_variant: 111, duration_days: 1 },
  { mde: 0.00004, power: 0.8002, sample_size_per_variant: 222, duration_days: 2 },
  { mde: 0.00008, power: 0.8, sample_size_per_variant: 333, duration_days: 3 },
  { mde: 0.00008, power: 0.8002, sample_size_per_variant: 444, duration_days: 4 }
];

const disjointSeries = [
  {
    id: "first", label: "First", currentPower: 0.8, metricType: "binary" as const,
    sampleSizeUnit: "users / variant",
    cells: [
      cells[0],
      { ...cells[1], mde: 0.00006 },
      { ...cells[2], mde: 0.0002 }
    ]
  },
  {
    id: "second", label: "Second", currentPower: 0.8002, metricType: "binary" as const,
    sampleSizeUnit: "users / variant",
    cells: [
      { ...cells[1], mde: 0.00008 },
      { ...cells[3], mde: 0.00036 }
    ]
  },
  {
    id: "third", label: "Third", currentPower: 0.8, metricType: "binary" as const,
    sampleSizeUnit: "users / variant",
    cells: [{ ...cells[0], mde: 0.00012, sample_size_per_variant: 555 }]
  }
];

it("shows each duration and highlights only the exact design cell", async () => {
  const view = await renderIntoDocument(
    <SensitivityTable cells={cells} currentMde={0.00004} currentPower={0.8002} metricType="binary" />
  );
  try {
    const entries = Array.from(view.container.querySelectorAll("td"));
    expect(view.container.querySelector("table")?.parentElement?.getAttribute("aria-label")).toBe("Sensitivity table");
    expect(entries.map(cell => cell.textContent)).toEqual(["1d", "2d", "3d", "4d"]);
    expect(entries.filter(cell => cell.style.fontWeight === "700").map(cell => cell.textContent)).toEqual(["2d"]);
    expect(Array.from(view.container.querySelectorAll("thead th"), th => th.textContent))
      .toEqual(["MDE", "80% power", "80.02% power"]);
  } finally {
    await view.unmount();
  }
});

it("renders distinct power lines and tooltips at a small nonzero MDE", async () => {
  const view = await renderIntoDocument(
    <PowerCurveChart cells={cells} currentMde={0.00004} currentPower={0.8002} metricType="binary" />
  );
  try {
    await flushEffects();
    const lines = Array.from(view.container.querySelectorAll(".recharts-line-curve"), line => line.getAttribute("d"));
    expect(lines).toHaveLength(2);
    expect(new Set(lines).size).toBe(2);
    expect(view.container.querySelector("svg.recharts-surface")?.textContent).toContain("Planned power: 80.02%");
    expect(view.container.querySelectorAll(".recharts-reference-line-line")).toHaveLength(2);
    expect(view.container.querySelector(".recharts-xAxis-tick-labels")?.textContent).toContain("0.00004%");
    const tooltip = view.container.querySelector(".recharts-tooltip-wrapper")?.textContent;
    expect(tooltip).toContain("MDE: 0.00004%");
    expect(tooltip).toContain("80% power111 users / variant");
    expect(tooltip).toContain("80.02% power222 users / variant");
  } finally {
    await view.unmount();
  }
});

it.each([
  [[80, 20], "z_test", {}, "users / variant on average"],
  [[4, 1], undefined, { planned_test: "z_test" }, "users / variant on average"],
  [[50, 50], "z_test", {}, "users / variant"],
  [[80, 20], "fisher_exact", {}, "users / variant"],
  [[80, 20], undefined, {}, "users"],
  [[80, 20], "z_test", { design_effect: 1 }, "users / variant"],
  [[80, 20], undefined, { planned_test: "z_test", clusters_per_variant: 15 }, "users / variant"]
] as const)("uses the recorded sizing basis for split %s, summary method %s and report evidence %o", async (split, method, report, unit) => {
  const analysis = buildAnalysisResult();
  analysis.report.experiment_design.traffic_split = [...split];
  analysis.calculations.calculation_summary.planned_test = method;
  Object.assign(analysis.report.calculations, report);
  seedResultsStores({ analysis, selectedHistoryRunId: "run-1" });

  const view = await renderIntoDocument(
    <PowerCurveSection sensitivityData={{ cells }} sensitivityLoading={false} sensitivityUnavailableMessage="" />
  );
  try {
    await flushEffects();
    expect(view.container.querySelector(".recharts-tooltip-wrapper")?.textContent)
      .toBe(`MDE: 0.00004%80% power111 ${unit}80.02% power222 ${unit}`);
  } finally {
    await view.unmount();
    resetResultsStores();
  }
});

it("spaces single-report MDE observations numerically and aligns the design reference", async () => {
  const uneven = [
    { ...cells[0], mde: 0.1 },
    { ...cells[2], mde: 0.5 },
    { ...cells[2], mde: 2.1, sample_size_per_variant: 555 }
  ];
  const view = await renderIntoDocument(
    <PowerCurveChart cells={uneven} currentMde={0.5} currentPower={0.8} metricType="binary" />
  );
  try {
    await flushEffects();
    const labels = view.container.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value");
    expect(Array.from(labels, label => label.textContent)).toEqual(["0.1%", "0.5%", "2.1%"]);
    const tickLines = view.container.querySelectorAll(".recharts-xAxis .recharts-cartesian-axis-tick-line");
    const [first, second, third] = Array.from(tickLines, line => Number(line.getAttribute("x1")));
    expect(third - second).toBeCloseTo(4 * (second - first));
    const reference = view.container.querySelector('.recharts-reference-line-line[stroke="var(--color-primary)"]');
    expect(Number(reference?.getAttribute("x1"))).toBeCloseTo(second);
    expect(Number(reference?.getAttribute("x2"))).toBeCloseTo(second);

    const plot = view.container.querySelector<SVGSVGElement>('svg[role="application"]')!;
    await act(async () => { plot.focus(); });
    await act(async () => { plot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
    const tooltip = view.container.querySelector(".recharts-tooltip-wrapper")?.textContent;
    expect(tooltip).toContain("MDE: 0.5%");
    expect(tooltip).toContain("80% power333 users / variant");
  } finally {
    await view.unmount();
  }
});

it("shows the measured point and reference for a single absolute MDE", async () => {
  const view = await renderIntoDocument(
    <PowerCurveChart cells={[cells[0]]} currentMde={0.00004} currentPower={0.8} metricType="continuous" />
  );
  try {
    await flushEffects();
    const dots = view.container.querySelectorAll(".recharts-line-dot");
    expect(dots).toHaveLength(1);
    const x = Number(dots[0].getAttribute("cx"));
    expect(x).toBeGreaterThan(0);
    const reference = view.container.querySelector('.recharts-reference-line-line[stroke="var(--color-primary)"]');
    expect(Number(reference?.getAttribute("x1"))).toBeCloseTo(x);
    expect(view.container.querySelector(".recharts-xAxis-tick-labels")?.textContent).toBe("0.00004");
    expect(view.container.querySelector(".recharts-tooltip-wrapper")?.textContent)
      .toBe("MDE: 0.0000480% power111 users / variant");
  } finally {
    await view.unmount();
  }
});

it("plots only the selected power per comparison project", async () => {
  const nearby = cells.map(cell => ({ ...cell, power: cell.power === 0.8 ? 0.8 : 0.80002 }));
  const view = await renderIntoDocument(
    <PowerCurveChart series={[
      { id: "project.1", label: "First", cells: nearby, currentPower: 0.8, metricType: "binary", sampleSizeUnit: "users / variant" },
      { id: "project[2]", label: "Second", cells: nearby, currentPower: 0.80002, metricType: "binary", sampleSizeUnit: "users / variant" }
    ]} />
  );
  try {
    await flushEffects();
    const tooltip = view.container.querySelector(".recharts-tooltip-wrapper")?.textContent;
    expect(tooltip).toContain("MDE: 0.00004");
    expect(tooltip).toContain("111 users / variant");
    expect(tooltip).toContain("222 users / variant");
  } finally {
    await view.unmount();
  }
});

it("keeps each comparison sample size unit with its series when project names match", async () => {
  const comparison = buildMultiProjectComparison();
  const [weighted, balanced, older] = comparison.projects;
  balanced.project_name = weighted.project_name;
  Object.assign(weighted.sensitivity!, { sample_size_basis: "average", current_power: 0.9 });
  Object.assign(balanced.sensitivity!, { sample_size_basis: "per_variant" });

  const view = await renderIntoDocument(<ComparisonDashboard comparison={comparison} onClose={vi.fn()} />);
  try {
    await flushEffects();
    const tooltipRows = view.container.querySelectorAll(".recharts-tooltip-item");
    const entries = Array.from(tooltipRows, row => [
      row.querySelector(".recharts-tooltip-item-name")?.textContent,
      row.querySelector(".recharts-tooltip-item-value")?.textContent
    ]);
    expect(entries).toHaveLength(3);
    expect(entries).toEqual(expect.arrayContaining([
      [`${weighted.project_name} · 90% power`, "160 users / variant on average"],
      [`${balanced.project_name} · 80% power`, "150 users / variant"],
      [`${older.project_name} · 80% power`, "135 users"]
    ]));
  } finally {
    await view.unmount();
  }
});

it("connects each comparison series and marks exact points on a numeric MDE scale", async () => {
  const view = await renderIntoDocument(<PowerCurveChart series={disjointSeries} />);
  try {
    await flushEffects();
    const curves = Array.from(view.container.querySelectorAll(".recharts-line-curve"), curve => curve.getAttribute("d"));
    expect(curves.filter(path => /^M[^M]*[LC][^M]*$/.test(path ?? ""))).toHaveLength(2);

    const dots = Array.from(view.container.querySelectorAll(".recharts-line-dot"));
    expect(dots).toHaveLength(5);
    const [first, second, , fourth] = dots.map(dot => Number(dot.getAttribute("cx"))).sort((a, b) => a - b);
    expect(fourth - second).toBeCloseTo(3 * (second - first));
  } finally {
    await view.unmount();
  }
});

it("shows only exact selected-power values when navigating comparison points", async () => {
  const view = await renderIntoDocument(<PowerCurveChart series={disjointSeries} />);
  try {
    await flushEffects();
    const chart = view.container.querySelector<SVGSVGElement>('svg[role="application"]')!;
    await act(async () => { chart.focus(); });
    const tooltip = () => view.container.querySelector(".recharts-tooltip-wrapper");
    expect(tooltip()?.querySelector(".recharts-tooltip-label")?.textContent).toBe("MDE: 0.00004%");
    expect(tooltip()?.querySelectorAll(".recharts-tooltip-item")).toHaveLength(1);
    expect(tooltip()?.textContent).toContain("111 users / variant");

    await act(async () => { chart.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
    expect(tooltip()?.querySelector(".recharts-tooltip-label")?.textContent).toBe("MDE: 0.00008%");
    expect(tooltip()?.querySelectorAll(".recharts-tooltip-item")).toHaveLength(1);
    expect(tooltip()?.textContent).toContain("222 users / variant");

    await act(async () => { chart.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
    expect(tooltip()?.querySelector(".recharts-tooltip-label")?.textContent).toBe("MDE: 0.00012%");
    expect(tooltip()?.querySelectorAll(".recharts-tooltip-item")).toHaveLength(1);
    expect(tooltip()?.textContent).toContain("555 users / variant");
  } finally {
    await view.unmount();
  }
});

it("localizes the sensitivity table's power levels and duration alongside its coordinates", async () => {
  const previous = i18n.language;
  const previousDocumentLanguage = document.documentElement.lang;
  await i18n.changeLanguage("ru");
  document.documentElement.lang = "ru";
  try {
    const view = await renderIntoDocument(
      <SensitivityTable cells={cells} currentMde={0.00004} currentPower={0.8002} metricType="continuous" />
    );
    try {
      expect(view.container.querySelector('th[scope="row"]')?.textContent).toBe("0,00004");
      expect(view.container.querySelector("thead th:last-child")?.textContent).toMatch(/^мощность 80,02\s%$/);
      expect(view.container.querySelector("td")?.textContent).toBe("1 дн.");
    } finally {
      await view.unmount();
    }
  } finally {
    document.documentElement.lang = previousDocumentLanguage;
    await i18n.changeLanguage(previous);
  }
});

it("keeps tiny Russian MDEs exact and groups days and samples in the table and tooltip", async () => {
  const previous = i18n.language;
  await i18n.changeLanguage("ru");
  const grid = [{ ...cells[0], duration_days: 78249.2, sample_size_per_variant: 1496117 }];
  try {
    const view = await renderIntoDocument(
      <>
        <SensitivityTable cells={grid} currentMde={0.00004} currentPower={0.8} metricType="binary" />
        <PowerCurveChart cells={grid} currentMde={0.00004} currentPower={0.8} metricType="binary" />
      </>
    );
    try {
      expect.soft(view.container.querySelector('th[scope="row"]')?.textContent).toBe("0,00004\u00a0%");
      expect.soft(view.container.querySelector("td")?.textContent).toBe("78\u00a0250 дн.");
      const tooltip = view.container.querySelector(".recharts-tooltip-wrapper")?.textContent;
      expect.soft(tooltip).toContain("MDE: 0,00004\u00a0%");
      expect(tooltip).toContain("1\u00a0496\u00a0117");
    } finally {
      await view.unmount();
    }
  } finally {
    await i18n.changeLanguage(previous);
  }
});

it("formats precise coordinates in the selected UI locale", async () => {
  const previous = document.documentElement.lang;
  document.documentElement.lang = "de";
  try {
    const view = await renderIntoDocument(
      <SensitivityTable cells={cells} currentMde={0.00004} currentPower={0.8002} metricType="continuous" />
    );
    try {
      expect(view.container.querySelector('th[scope="row"]')?.textContent).toBe("0,00004");
      expect(view.container.querySelector("thead th:last-child")?.textContent).toMatch(/^80,02\s% power$/);
    } finally {
      await view.unmount();
    }
  } finally {
    document.documentElement.lang = previous;
  }
});
