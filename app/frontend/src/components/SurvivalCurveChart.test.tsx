// @vitest-environment jsdom

import "vitest-axe/extend-expect";

vi.mock("recharts", async () => {
  const actual = await vi.importActual<typeof import("recharts")>("recharts");
  const React = await vi.importActual<typeof import("react")>("react");

  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
      React.cloneElement(React.Children.only(children) as React.ReactElement<Record<string, unknown>>, { width: 720, height: 280 } as Record<string, unknown>)
  };
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import * as matchers from "vitest-axe/matchers";

import { flushEffects, renderIntoDocument } from "../test/dom";
import SurvivalCurveChart from "./SurvivalCurveChart";

expect.extend(matchers);

type AxeMatcher = {
  toHaveNoViolations: () => void;
};

const series = [
  { time: 0, survival: [1, 1] },
  { time: 6, survival: [0.9, 0.857143] },
  { time: 10, survival: [0.72, 0.752941] },
  { time: 23, survival: [0.1, 0.448179] }
];

describe("SurvivalCurveChart", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("names the keyboard-focusable plot and shows a point for an arm observed only at time zero", async () => {
    const view = await renderIntoDocument(
      <SurvivalCurveChart
        series={[
          { time: 0, survival: [0.5, 1] },
          { time: 0.25, survival: [null, 0.5] }
        ]}
        armLabels={["Control", "Treatment"]}
        ariaLabel="Kaplan-Meier survival curves"
        timeAxisLabel="Time"
        survivalAxisLabel="Survival S(t)"
      />
    );
    try {
      await flushEffects();
      const plot = view.container.querySelector('svg[role="application"][tabindex="0"]')!;
      expect(plot.getAttribute("aria-label")).toBe("Kaplan-Meier survival curves");
      expect(plot.closest('[role="img"]')).toBeNull();
      expect(plot.querySelectorAll(".recharts-line-dot")).toHaveLength(1);
      const ticks = plot.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value");
      expect(ticks[ticks.length - 1]?.textContent).toBe("0.25");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { interval: "zero", times: [0], labels: ["0"] },
    { interval: "the smallest positive duration", times: [0, Number.MIN_VALUE], labels: ["0", "5e-324"] }
  ])("labels only observable times when follow-up is $interval", async ({ times, labels }) => {
    const view = await renderIntoDocument(
      <SurvivalCurveChart
        series={times.map(time => ({ time, survival: [0.5, 0] }))}
        armLabels={["Control", "Treatment"]}
        ariaLabel="Kaplan-Meier survival curves"
        timeAxisLabel="Time"
        survivalAxisLabel="Survival S(t)"
      />
    );
    try {
      await flushEffects();
      const ticks = view.container.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value");
      expect(Array.from(ticks, tick => tick.textContent)).toEqual(labels);
    } finally {
      await view.unmount();
    }
  });

  it("has no axe violations", async () => {
    const view = await renderIntoDocument(
      <SurvivalCurveChart
        series={series}
        armLabels={["Control", "Treatment"]}
        ariaLabel="Kaplan-Meier survival curves"
        timeAxisLabel="Time"
        survivalAxisLabel="Survival S(t)"
      />
    );
    try {
      await flushEffects();
      (expect(await axe(view.container)) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });
});
