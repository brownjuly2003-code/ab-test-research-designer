// @vitest-environment jsdom

import "vitest-axe/extend-expect";

vi.mock("recharts", async () => {
  const stubs = await import("../test/recharts-stub");
  return { ...stubs, ComposedChart: vi.fn(stubs.ComposedChart), XAxis: vi.fn(stubs.XAxis) };
});

import { ComposedChart, XAxis } from "recharts";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import * as matchers from "vitest-axe/matchers";

import { flushEffects, renderIntoDocument } from "../test/dom";
import PosteriorPlot from "./PosteriorPlot";

expect.extend(matchers);

type AxeMatcher = {
  toHaveNoViolations: () => void;
};

describe("PosteriorPlot", () => {
  let consoleErrorSpy: ReturnType<typeof vi.spyOn>;
  let consoleWarnSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
  });

  afterEach(() => {
    consoleErrorSpy.mockRestore();
    consoleWarnSpy.mockRestore();
    vi.unstubAllGlobals();
  });

  it("renders the posterior chart with an accessible label and no axe violations", async () => {
    const view = await renderIntoDocument(
      <PosteriorPlot
        posteriorMean={0.042}
        posteriorStd={0.0031}
        credibilityInterval={{ lower: 0.036, upper: 0.048, level: 0.95 }}
        priorMean={0.04}
        priorStd={0.005}
        metricType="binary"
      />
    );

    try {
      await flushEffects();

      const image = view.container.querySelector('[role="img"]');

      expect(image?.getAttribute("aria-label")).toContain("95% credibility interval");
      (expect(await axe(view.container)) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it("announces the full credibility and both bounds of a narrow interval", async () => {
    const view = await renderIntoDocument(
      <PosteriorPlot posteriorMean={120} posteriorStd={0.03} metricType="continuous"
        credibilityInterval={{ lower: 119.876543211, upper: 120.123456789, level: 0.999975 }} />
    );
    try {
      expect(view.container.querySelector('[role="img"]')?.getAttribute("aria-label")).toContain(
        "99.9975% credibility interval from 119.876543211 to 120.123456789"
      );
      const formatTick = vi.mocked(XAxis).mock.lastCall?.[0].tickFormatter;
      expect([formatTick?.(119.95, 0), formatTick?.(120, 1), formatTick?.(120.05, 2)])
        .toEqual(["119.95", "120", "120.05"]);
    } finally {
      await view.unmount();
    }
  });

  it("plots both bounds beyond four standard deviations and keeps the axis magnitude", async () => {
    const view = await renderIntoDocument(
      <PosteriorPlot posteriorMean={120} posteriorStd={1} metricType="continuous"
        credibilityInterval={{ lower: 115, upper: 125, level: 0.9999994 }} />
    );
    try {
      const data = vi.mocked(ComposedChart).mock.lastCall?.[0].data as { x: number }[];
      expect.soft(data[0].x).toBeLessThanOrEqual(115);
      expect.soft(data[data.length - 1].x).toBeGreaterThanOrEqual(125);
      const formatTick = vi.mocked(XAxis).mock.lastCall?.[0].tickFormatter;
      expect(formatTick?.(120, 0)).toBe("120");
    } finally {
      await view.unmount();
    }
  });

  it("renders without runtime warnings for valid posterior inputs", async () => {
    const view = await renderIntoDocument(
      <PosteriorPlot
        posteriorMean={0.045}
        posteriorStd={0.004}
        credibilityInterval={{ lower: 0.038, upper: 0.052, level: 0.95 }}
        priorMean={0.041}
        priorStd={0.006}
        metricType="binary"
      />
    );

    try {
      await flushEffects();

      expect(consoleErrorSpy).not.toHaveBeenCalled();
      expect(consoleWarnSpy).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });
});
