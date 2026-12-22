// @vitest-environment jsdom

import "../i18n";

import { describe, expect, it } from "vitest";

import LivePreviewPanel from "./LivePreviewPanel";
import type { CalculationResponse } from "../lib/experiment";
import { renderIntoDocument } from "../test/dom";

function makeResult(overrides: Partial<Record<string, unknown>> = {}): CalculationResponse {
  return {
    calculation_summary: { planned_test: "z_test" },
    results: {
      sample_size_per_variant: 2980,
      estimated_duration_days: 12,
      allocated_daily_traffic: null
    },
    cuped_sample_size_per_variant: null,
    cuped_variance_reduction_pct: null,
    bonferroni_note: null,
    design_effect: null,
    avg_cluster_size: null,
    clusters_per_variant: null,
    ...overrides
  } as unknown as CalculationResponse;
}

describe("LivePreviewPanel", () => {
  it.each([
    [64.00000000000001, "64%"],
    [0.01, "0.01%"],
    [99.99999850988388, "99.9999985%"]
  ] as const)("shows meaningful CUPED variance reduction for %s", async (reduction, label) => {
    const result = makeResult({ cuped_sample_size_per_variant: 1073, cuped_variance_reduction_pct: reduction });
    const view = await renderIntoDocument(<LivePreviewPanel result={result} isLoading={false} error={null} />);
    try {
      expect(view.container.querySelector(".preview-badge")?.textContent).toBe(`${label} variance reduction`);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [[4, 1], null, "users / variant on average"],
    [[1, 1], null, "users / variant"],
    [[4, 1], 2.98, "users / variant"]
  ] as const)("labels the sizing units for traffic %s and design effect %s", async (split, designEffect, unit) => {
    const result = makeResult({ design_effect: designEffect, cuped_sample_size_per_variant: 2235 });
    const view = await renderIntoDocument(
      <LivePreviewPanel result={result} trafficSplit={[...split]} isLoading={false} error={null} />
    );
    try {
      const labels = Array.from(view.container.querySelectorAll(".preview-unit"), item => item.textContent);
      expect(labels).toEqual([unit, "based on current traffic", unit]);
    } finally {
      await view.unmount();
    }
  });

  it("labels an unequal estimate with no recorded method without implying a per-variant count", async () => {
    const result = makeResult({ calculation_summary: {}, cuped_sample_size_per_variant: 2235 });
    const view = await renderIntoDocument(
      <LivePreviewPanel result={result} trafficSplit={[4, 1]} isLoading={false} error={null} />
    );
    try {
      expect(view.container.querySelector(".preview-title")?.textContent).toBe("Sample size");
      const labels = Array.from(view.container.querySelectorAll(".preview-unit"), item => item.textContent);
      expect(labels).toEqual(["users", "based on current traffic", "users"]);
    } finally {
      await view.unmount();
    }
  });

  it("preserves a daily allocation below one user", async () => {
    const result = makeResult();
    result.results.allocated_daily_traffic = 0.125;
    const view = await renderIntoDocument(<LivePreviewPanel result={result} isLoading={false} error={null} />);
    try {
      expect(view.container.textContent).toContain("0.125");
    } finally {
      await view.unmount();
    }
  });

  it("shows the updating status while waiting for the first estimate", async () => {
    const view = await renderIntoDocument(<LivePreviewPanel result={null} isLoading={true} error={null} />);

    try {
      expect(view.container.querySelector(".live-preview-status")?.textContent).toContain("Updating");
      expect(view.container.querySelector(".live-preview-message")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("shows the sequential maximum when the plan has interim looks", async () => {
    const view = await renderIntoDocument(
      <LivePreviewPanel
        result={makeResult({
          sequential_adjusted_sample_size: 3093,
          sequential_total_sample_size: 6186,
          sequential_duration_days: 13
        })}
        isLoading={false}
        error={null}
      />
    );

    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("3,093");
      expect(text).not.toContain("2,980");
      expect(text).toContain("13 days");
      expect(text).toContain("sequential maximum");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the fixed-horizon numbers without interim looks", async () => {
    const view = await renderIntoDocument(<LivePreviewPanel result={makeResult()} isLoading={false} error={null} />);

    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("2,980");
      expect(text).toContain("12 days");
      expect(text).not.toContain("sequential maximum");
    } finally {
      await view.unmount();
    }
  });

  it("renders a cluster design-effect badge when a cluster design is planned", async () => {
    const view = await renderIntoDocument(
      <LivePreviewPanel
        result={makeResult({ design_effect: 2.98, clusters_per_variant: 30, avg_cluster_size: 100 })}
        isLoading={false}
        error={null}
      />
    );

    try {
      const text = view.container.textContent ?? "";
      expect(text).toContain("Design effect 2.98");
      expect(text).toContain("30 clusters");
    } finally {
      await view.unmount();
    }
  });

  it("omits the cluster badge for a non-cluster design", async () => {
    const view = await renderIntoDocument(
      <LivePreviewPanel result={makeResult()} isLoading={false} error={null} />
    );

    try {
      expect(view.container.textContent ?? "").not.toContain("Design effect");
    } finally {
      await view.unmount();
    }
  });
});
