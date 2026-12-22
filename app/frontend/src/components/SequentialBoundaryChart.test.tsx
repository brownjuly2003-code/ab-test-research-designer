// @vitest-environment jsdom

import "vitest-axe/extend-expect";

vi.mock("recharts", async () => {
  const actual = await vi.importActual<typeof import("recharts")>("recharts");
  const React = await vi.importActual<typeof import("react")>("react");

  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
      React.cloneElement(React.Children.only(children) as React.ReactElement<Record<string, unknown>>, { width: 720, height: 240 } as Record<string, unknown>)
  };
});

import { act } from "react";
import { describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import * as matchers from "vitest-axe/matchers";

import i18n from "../i18n";
import { flushEffects, renderIntoDocument } from "../test/dom";
import SequentialBoundaryChart from "./SequentialBoundaryChart";

expect.extend(matchers);

type AxeMatcher = {
  toHaveNoViolations: () => void;
};

const boundaries = [
  { look: 1, alpha_spent: 0.0008, upper_boundary_z: 3.8, lower_boundary_z: -3.8, sample_size_cumulative: 2500 },
  { look: 2, alpha_spent: 0.0045, upper_boundary_z: 3.1, lower_boundary_z: -3.1, sample_size_cumulative: 5000 },
  { look: 3, alpha_spent: 0.017, upper_boundary_z: 2.5, lower_boundary_z: -2.5, sample_size_cumulative: 7500 },
  { look: 4, alpha_spent: 0.05, upper_boundary_z: 2.02, lower_boundary_z: -2.02, sample_size_cumulative: 10000 }
];

describe("SequentialBoundaryChart", () => {
  it("renders four sequential looks on the x-axis", async () => {
    const view = await renderIntoDocument(<SequentialBoundaryChart boundaries={boundaries} />);

    try {
      await flushEffects();

      expect(view.container.querySelectorAll(".recharts-cartesian-axis-tick").length).toBeGreaterThanOrEqual(4);
    } finally {
      await view.unmount();
    }
  });

  it("translates the chart name in place with the saved number of looks", async () => {
    const view = await renderIntoDocument(<SequentialBoundaryChart boundaries={boundaries.slice(0, 2)} />);
    try {
      const chart = view.container.querySelector('[role="img"]');
      expect(chart?.getAttribute("aria-label")).toContain("boundaries across 2 looks");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(chart?.getAttribute("aria-label")).toContain("2 этапа");
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("renders an extra reference line for the current look", async () => {
    const view = await renderIntoDocument(<SequentialBoundaryChart boundaries={boundaries} currentLook={2} />);

    try {
      await flushEffects();

      expect(view.container.querySelectorAll(".recharts-reference-line-line").length).toBe(3);
    } finally {
      await view.unmount();
    }
  });

  it("has no axe violations", async () => {
    const view = await renderIntoDocument(<SequentialBoundaryChart boundaries={boundaries} currentLook={3} />);

    try {
      await flushEffects();

      (expect(await axe(view.container)) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });
});
