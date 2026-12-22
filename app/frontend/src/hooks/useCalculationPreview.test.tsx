// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", () => ({
  requestCalculation: vi.fn()
}));

import { requestCalculation } from "../lib/api";
import { buildApiPayload, cloneInitialState, parseImportedDraft, validateStep, type FullPayload } from "../lib/experiment";
import { renderIntoDocument, flushEffects } from "../test/dom";
import { useCalculationPreview } from "./useCalculationPreview";

function buildPreview(sampleSizePerVariant = 100, estimatedDurationDays = 12) {
  return {
    calculation_summary: {
      metric_type: "binary" as const,
      baseline_value: 0.042,
      mde_pct: 5,
      mde_absolute: 0.0021,
      alpha: 0.05,
      power: 0.8
    },
    results: {
      sample_size_per_variant: sampleSizePerVariant,
      total_sample_size: sampleSizePerVariant * 2,
      effective_daily_traffic: 5000,
      estimated_duration_days: estimatedDurationDays
    },
    assumptions: [],
    warnings: [],
    bonferroni_note: null
  };
}

function PreviewProbe({ draft, enabled }: { draft: FullPayload; enabled: boolean }) {
  const state = useCalculationPreview(draft, enabled);

  return (
    <div>
      <span data-testid="result">
        {state.result ? String(state.result.results.sample_size_per_variant) : ""}
      </span>
      <span data-testid="error">{state.error ?? ""}</span>
      <span data-testid="loading">{String(state.isLoading)}</span>
      <span data-testid="traffic-split">{state.trafficSplit?.join(",")}</span>
    </div>
  );
}

describe("useCalculationPreview", () => {
  beforeEach(() => {
    vi.mocked(requestCalculation).mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("waits for required fields before requesting a preview", async () => {
    vi.useFakeTimers();
    const invalidDraft = cloneInitialState();
    invalidDraft.setup.expected_daily_traffic = 0;
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview());

    const view = await renderIntoDocument(<PreviewProbe draft={invalidDraft} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).not.toHaveBeenCalled();

      const validDraft = cloneInitialState();
      await view.rerender(<PreviewProbe draft={validDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["setup", "avg_cluster_size", 0.5, 1],
    ["setup", "avg_cluster_size", Infinity, 1.5],
    ["setup", "icc", -0.1, 0],
    ["setup", "icc", 1.1, 1],
    ["constraints", "holdout_fraction", 1, 0],
    ["constraints", "holdout_fraction", -0.1, 0.99],
    ["constraints", "n_looks", 0, 1],
    ["constraints", "n_looks", 1.5, 6],
    ["constraints", "n_looks", 21, 20],
    ["constraints", "analysis_mode", "unknown", "frequentist"],
    ["constraints", "mutually_exclusive_experiments", 101, 100],
    ["constraints", "mutually_exclusive_experiments", 1.5, 1]
  ] as const)("waits for %s.%s to move from %s to %s", async (section, field, invalid, valid) => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview());
    const draft = cloneInitialState();
    draft.setup.randomization_unit = "cluster";
    Object.assign(draft[section], { [field]: invalid });
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      const issues = validateStep(section, draft);
      expect.soft(issues).toHaveLength(1);
      expect.soft(issues).toEqual(validateStep("review", draft));
      expect.soft(requestCalculation).not.toHaveBeenCalled();
      const corrected = structuredClone(draft);
      Object.assign(corrected[section], { [field]: valid });
      await view.rerender(<PreviewProbe draft={corrected} enabled={true} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect(validateStep("review", corrected)).toEqual([]);
      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({ [field]: valid });
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { expected_daily_traffic: 12000.5, traffic_split: "50,50" },
    { expected_daily_traffic: 12001, traffic_split: "50.5,49.5" },
    { expected_daily_traffic: 12001, traffic_split: "50,-1,50" },
    { expected_daily_traffic: 12001, traffic_split: "50,abc,50" },
    { expected_daily_traffic: 12001, traffic_split: "50,,50" }
  ])("waits for valid traffic and weights ($expected_daily_traffic, $traffic_split)", async (setup) => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview());

    const draft = cloneInitialState();
    Object.assign(draft.setup, setup);
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).not.toHaveBeenCalled();
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("false");

      const correctedDraft = structuredClone(draft);
      correctedDraft.setup.expected_daily_traffic = 12001;
      correctedDraft.setup.traffic_split = " 51 , 49 ";
      await view.rerender(<PreviewProbe draft={correctedDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        expected_daily_traffic: 12001,
        traffic_split: [51, 49]
      });
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");
    } finally {
      await view.unmount();
    }
  });

  it("waits for an imported draft to return to the supported variant count", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview());

    const importedPayload = buildApiPayload(cloneInitialState());
    importedPayload.setup.variants_count = 11;
    importedPayload.setup.traffic_split = Array(11).fill(1);
    const draft = parseImportedDraft(JSON.stringify(importedPayload));
    expect(draft.setup.variants_count).toBe(11);
    expect(draft.setup.traffic_split).toBe(importedPayload.setup.traffic_split.join(","));

    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).not.toHaveBeenCalled();
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("false");

      const correctedDraft = structuredClone(draft);
      const correctedWeights = importedPayload.setup.traffic_split.slice(0, 10);
      correctedDraft.setup.variants_count = 10;
      correctedDraft.setup.traffic_split = correctedWeights.join(",");
      await view.rerender(<PreviewProbe draft={correctedDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        variants_count: 10,
        traffic_split: correctedWeights
      });
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");
    } finally {
      await view.unmount();
    }
  });

  it("marks the previous result as updating during the debounce and calculates the latest inputs", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation)
      .mockResolvedValueOnce(buildPreview(100, 12))
      .mockResolvedValueOnce(buildPreview(140, 18));

    const view = await renderIntoDocument(<PreviewProbe draft={cloneInitialState()} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");

      const updatedDraft = cloneInitialState();
      updatedDraft.setup.expected_daily_traffic = 24000;
      updatedDraft.setup.traffic_split = "4,1";
      await view.rerender(<PreviewProbe draft={updatedDraft} enabled={true} />);

      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("true");
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");
      expect(view.container.querySelector('[data-testid="traffic-split"]')?.textContent).toBe("50,50");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(150);
      });

      const latestDraft = structuredClone(updatedDraft);
      latestDraft.setup.expected_daily_traffic = 32000;
      await view.rerender(<PreviewProbe draft={latestDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(299);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("true");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(2);
      expect(vi.mocked(requestCalculation).mock.calls[1]?.[0].expected_daily_traffic).toBe(32000);
      expect(view.container.querySelector('[data-testid="traffic-split"]')?.textContent).toBe("4,1");
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("140");
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("false");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the scheduled calculation when only the primary metric name changes", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview());

    const draft = cloneInitialState();
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(299);
      });

      const renamedDraft = structuredClone(draft);
      renamedDraft.metrics.primary_metric_name = "Signup conversion";
      await view.rerender(<PreviewProbe draft={renamedDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("100");

      await view.rerender(<PreviewProbe draft={draft} enabled={true} />);
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("false");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it.each(["success", "failure"])("ignores a cancelled request's late %s once inputs become invalid", async (outcome) => {
    vi.useFakeTimers();
    let settle!: () => void;
    vi.mocked(requestCalculation).mockReturnValueOnce(new Promise((resolve, reject) => {
      settle = () => outcome === "success" ? resolve(buildPreview()) : reject(new Error("offline"));
    }));

    const draft = cloneInitialState();
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      const signal = vi.mocked(requestCalculation).mock.calls[0]?.[1]?.signal;
      expect(signal?.aborted).toBe(false);

      const invalidDraft = structuredClone(draft);
      invalidDraft.setup.expected_daily_traffic = 0;
      await view.rerender(<PreviewProbe draft={invalidDraft} enabled={true} />);

      expect(signal?.aborted).toBe(true);
      expect(view.container.querySelector('[data-testid="loading"]')?.textContent).toBe("false");

      await act(async () => {
        settle();
        await vi.advanceTimersByTimeAsync(300);
      });

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("");
      expect(view.container.querySelector('[data-testid="error"]')?.textContent).toBe("");
    } finally {
      await view.unmount();
    }
  });

  it("aborts an in-flight preview request as soon as inputs change", async () => {
    vi.useFakeTimers();
    let firstSignal: AbortSignal | undefined;
    vi.mocked(requestCalculation)
      .mockImplementationOnce(async (_payload, options) => {
        firstSignal = options?.signal;

        return await new Promise((_, reject) => {
          firstSignal?.addEventListener(
            "abort",
            () => reject(new DOMException("The operation was aborted.", "AbortError")),
            { once: true }
          );
        });
      })
      .mockResolvedValueOnce(buildPreview(140, 18));

    const view = await renderIntoDocument(<PreviewProbe draft={cloneInitialState()} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(firstSignal?.aborted).toBe(false);

      const updatedDraft = cloneInitialState();
      updatedDraft.setup.expected_daily_traffic = 24000;
      await view.rerender(<PreviewProbe draft={updatedDraft} enabled={true} />);
      await flushEffects();

      expect(firstSignal?.aborted).toBe(true);
      expect(requestCalculation).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(2);
      expect(view.container.querySelector('[data-testid="result"]')?.textContent).toBe("140");
    } finally {
      await view.unmount();
    }
  });

  it("surfaces a muted preview error when the request fails", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockRejectedValueOnce(new Error("offline"));

    const view = await renderIntoDocument(<PreviewProbe draft={cloneInitialState()} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      // the hook exposes an i18n key; LivePreviewPanel translates it at render time
      expect(view.container.querySelector('[data-testid="error"]')?.textContent).toBe("livePreview.error");
    } finally {
      await view.unmount();
    }
  });

  it("forwards CUPED fields in the preview payload when the toggle is enabled", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview(75, 8));

    const draft = cloneInitialState();
    draft.metrics.metric_type = "continuous";
    draft.metrics.baseline_value = 45;
    draft.metrics.std_dev = 12;
    draft.metrics.cuped_pre_experiment_std = 11.8;
    draft.metrics.cuped_correlation = 0.5;
    draft.metrics.cuped_enabled = true;

    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        metric_type: "continuous",
        cuped_pre_experiment_std: 11.8,
        cuped_correlation: 0.5
      });
    } finally {
      await view.unmount();
    }
  });

  it("sizes a ratio metric via the delta-method path once baseline and std_dev are set", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview(20345, 1));

    const incompleteDraft = cloneInitialState();
    incompleteDraft.metrics.metric_type = "ratio";
    incompleteDraft.metrics.baseline_value = 0.05;
    incompleteDraft.metrics.std_dev = "";
    incompleteDraft.metrics.numerator_metric_name = "ad_clicks";
    incompleteDraft.metrics.denominator_metric_name = "ad_impressions";

    const view = await renderIntoDocument(<PreviewProbe draft={incompleteDraft} enabled={true} />);
    try {
      await flushEffects();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      // Without std_dev a ratio cannot be sized, so no request fires.
      expect(requestCalculation).not.toHaveBeenCalled();

      const validDraft = cloneInitialState();
      validDraft.metrics.metric_type = "ratio";
      validDraft.metrics.baseline_value = 0.05;
      validDraft.metrics.std_dev = 0.09;
      validDraft.metrics.numerator_metric_name = "ad_clicks";
      validDraft.metrics.denominator_metric_name = "ad_impressions";
      await view.rerender(<PreviewProbe draft={validDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        metric_type: "ratio",
        baseline_value: 0.05,
        std_dev: 0.09
      });
    } finally {
      await view.unmount();
    }
  });

  it("sizes a count / rate metric from the baseline event rate and per-user exposure", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview(1437, 1));

    const draft = cloneInitialState();
    draft.metrics.metric_type = "count";
    draft.metrics.baseline_value = 0.3;
    draft.metrics.exposure_per_user = 2;

    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await flushEffects();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        metric_type: "count",
        planned_test: null,
        baseline_value: 0.3,
        exposure_per_user: 2
      });
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { metrics: { metric_type: "continuous", std_dev: 20, planned_test: "tost", equivalence_margin_pct: Infinity },
      issue: "Enter a positive equivalence margin for TOST." },
    { metrics: { metric_type: "continuous", std_dev: 20, cuped_enabled: true, cuped_pre_experiment_std: 12, cuped_correlation: "" },
      issue: "CUPED correlation must be between -1 and 1." },
    { metrics: { metric_type: "continuous", std_dev: 20, cuped_enabled: true, cuped_pre_experiment_std: Infinity, cuped_correlation: 0 },
      issue: "CUPED pre-experiment std dev must be positive." },
    { metrics: { metric_type: "continuous", baseline_value: Infinity, std_dev: 20 },
      issue: "Continuous baseline value must be greater than 0." },
    { metrics: { metric_type: "ratio", std_dev: Infinity }, issue: "Ratio metrics require a positive std dev." },
    { metrics: { metric_type: "count", exposure_per_user: Infinity }, issue: "Exposure per user must be greater than 0." },
    { metrics: { metric_type: "count", baseline_value: Infinity }, issue: "Count baseline value must be greater than 0." },
    { metrics: { metric_type: "binary", mde_pct: Infinity }, issue: "MDE % must be greater than 0." }
  ] as const)("blocks invalid metric inputs in both preview and review ($issue)", async ({ metrics, issue }) => {
    vi.useFakeTimers();
    const draft = cloneInitialState();
    Object.assign(draft.metrics, metrics);
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect.soft(validateStep("metrics", draft)).toContain(issue);
      expect(requestCalculation).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["binary", "mann_whitney"], ["binary", "tost"], ["continuous", "fisher_exact"], ["continuous", "unknown"]
  ])("waits for a compatible plan on imported %s with %s", async (metric_type, planned_test) => {
    vi.useFakeTimers();
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.metrics, { metric_type, planned_test, std_dev: 2, equivalence_margin_pct: 1 });
    const draft = parseImportedDraft(JSON.stringify(raw));
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      const issue = "Choose a planned analysis supported by this metric.";
      expect.soft(validateStep("metrics", draft)).toEqual([issue]);
      expect.soft(validateStep("review", draft)).toEqual([issue]);
      expect.soft(requestCalculation).not.toHaveBeenCalled();
      const corrected = { ...draft, metrics: { ...draft.metrics, planned_test: "z_test" as const } };
      expect(validateStep("review", corrected)).toEqual([]);
    } finally {
      await view.unmount();
    }
  });

  it("waits for the equivalence margin before previewing a TOST plan", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview(1713, 30));

    const marginlessDraft = cloneInitialState();
    marginlessDraft.metrics.metric_type = "continuous";
    marginlessDraft.metrics.baseline_value = 100;
    marginlessDraft.metrics.std_dev = 20;
    marginlessDraft.metrics.planned_test = "tost";
    marginlessDraft.metrics.equivalence_margin_pct = "";

    const view = await renderIntoDocument(<PreviewProbe draft={marginlessDraft} enabled={true} />);
    try {
      await flushEffects();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      // The margin drives a TOST plan; without it the backend would 422, so no request fires.
      expect(validateStep("review", marginlessDraft)).toEqual(["Enter a positive equivalence margin for TOST."]);
      expect(requestCalculation).not.toHaveBeenCalled();

      const validDraft = structuredClone(marginlessDraft);
      validDraft.metrics.equivalence_margin_pct = 2;
      expect(validateStep("review", validDraft)).toEqual([]);
      await view.rerender(<PreviewProbe draft={validDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        metric_type: "continuous",
        planned_test: "tost",
        equivalence_margin_pct: 2
      });
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { mode: "bayesian", power: 0.8, credibility: 1, issue: "Credibility must be between 0.5 and 1." },
    { mode: "frequentist", power: 0.8, credibility: 0.5, issue: "Credibility must be between 0.5 and 1." },
    { mode: "bayesian", power: 1, credibility: 0.95, issue: "Power must be between 0 and 1." }
  ] as const)("requires valid planning probabilities for review and preview ($mode, $power, $credibility)", async ({ mode, power, credibility, issue }) => {
    vi.useFakeTimers();
    const draft = cloneInitialState();
    draft.metrics.power = power;
    Object.assign(draft.constraints, { analysis_mode: mode, desired_precision: 0.5, credibility });
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect.soft(validateStep("constraints", draft)).toContain(issue);
      expect(requestCalculation).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0.00019, 0.8, "Sequential analysis requires alpha of at least 0.0001 per comparison."],
    [0.05, 0.9999995, "Sequential analysis supports power up to 0.999999."],
    [0.05, 0.0125, "Power must exceed half the per-comparison alpha for sequential analysis."]
  ] as const)("checks sequential limits for three variants (alpha %s, power %s)", async (alpha, power, issue) => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValue(buildPreview());
    const draft = cloneInitialState();
    Object.assign(draft.setup, { variants_count: 3, traffic_split: "1,1,1" });
    Object.assign(draft.metrics, { alpha, power });
    expect(validateStep("review", draft)).toEqual([]);
    draft.constraints.n_looks = 2;
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect.soft(validateStep("constraints", draft)).toEqual([issue]);
      expect.soft(validateStep("review", draft)).toEqual([issue]);
      expect.soft(requestCalculation).not.toHaveBeenCalled();
      const corrected = { ...draft, metrics: { ...draft.metrics, alpha: 0.0002, power: 0.999999 } };
      await view.rerender(<PreviewProbe draft={corrected} enabled={true} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect(validateStep("review", corrected)).toEqual([]);
      expect(requestCalculation).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("waits for a positive or omitted optional precision in frequentist mode", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValue(buildPreview(10800, 8));
    const draft = cloneInitialState();
    draft.constraints.desired_precision = 0;
    const view = await renderIntoDocument(<PreviewProbe draft={draft} enabled={true} />);
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect.soft(validateStep("review", draft)).toContain("Desired precision must be greater than 0.");
      expect.soft(requestCalculation).not.toHaveBeenCalled();
      const corrected = { ...draft, constraints: { ...draft.constraints, desired_precision: null } };
      await view.rerender(<PreviewProbe draft={corrected} enabled={true} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
      expect(validateStep("constraints", corrected)).toEqual([]);
      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0][0].desired_precision).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("waits for desired precision in bayesian mode and forwards bayesian payload fields", async () => {
    vi.useFakeTimers();
    vi.mocked(requestCalculation).mockResolvedValueOnce(buildPreview(10800, 8));

    const incompleteDraft = cloneInitialState();
    incompleteDraft.constraints.analysis_mode = "bayesian";
    incompleteDraft.constraints.desired_precision = null;

    const view = await renderIntoDocument(<PreviewProbe draft={incompleteDraft} enabled={true} />);
    try {
      await flushEffects();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).not.toHaveBeenCalled();

      const validDraft = cloneInitialState();
      validDraft.constraints.analysis_mode = "bayesian";
      validDraft.constraints.desired_precision = 0.5;
      validDraft.constraints.credibility = 0.95;
      await view.rerender(<PreviewProbe draft={validDraft} enabled={true} />);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      await flushEffects();

      expect(requestCalculation).toHaveBeenCalledTimes(1);
      expect(vi.mocked(requestCalculation).mock.calls[0]?.[0]).toMatchObject({
        analysis_mode: "bayesian",
        desired_precision: 0.5,
        credibility: 0.95
      });
    } finally {
      await view.unmount();
    }
  });
});
