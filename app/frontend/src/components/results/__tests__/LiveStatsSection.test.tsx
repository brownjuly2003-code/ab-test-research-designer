// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import LiveStatsSection from "../LiveStatsSection";
import i18n, { t } from "../../../i18n";
import { click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";
import { pendingResponse, resetResultsStores, seedResultsStores } from "./resultsTestUtils";
import { useAnalysisStore } from "../../../stores/analysisStore";
import { useProjectStore } from "../../../stores/projectStore";

const liveStatsResponse = {
  experiment_id: "p-1",
  metric_type: "binary",
  primary_metric_name: "purchase_conversion",
  exposures_total: 10000,
  conversions_total: 1100,
  disclaimer: "MVP execution layer — a full plan -> run -> analyze cycle demonstration.",
  srm: {
    status: "ok",
    chi_square: 1.0,
    p_value: 0.32,
    is_srm: false,
    observed_counts: [5000, 5000],
    expected_counts: [5000, 5000],
    verdict: "No sample-ratio mismatch; traffic split matches the design."
  },
  comparisons: [
    {
      treatment_index: 1,
      status: "ok",
      control: { variation_index: 0, exposed_users: 5000, converted_users: 500, conversion_rate: 0.1 },
      treatment: { variation_index: 1, exposed_users: 5000, converted_users: 600, conversion_rate: 0.12 },
      analysis: {
        metric_type: "binary",
        observed_effect: 2.0,
        observed_effect_relative: 20.0,
        control_rate: 10.0,
        treatment_rate: 12.0,
        ci_lower: 0.8,
        ci_upper: 3.2,
        ci_level: 0.95,
        p_value: 0.0014,
        test_statistic: 3.2,
        is_significant: true,
        power_achieved: 0.9,
        verdict: "Statistically significant uplift",
        interpretation: "Treatment beats control."
      },
      probability_treatment_beats_control: 0.9996,
      sequential_significant: false,
      always_valid: {
        status: "ok",
        always_valid_p_value: 0.0123,
        confidence_level: 0.95,
        ci_sequence_lower: 0.004,
        ci_sequence_upper: 0.036,
        is_significant: true,
        mixture_variance: 0.000025,
        note: "Anytime-valid mSPRT view over the observed difference."
      },
      note: null
    }
  ],
  sequential: {
    status: "active",
    n_looks: 3,
    planned_sample_size_per_variant: 58919,
    total_exposed: 10000,
    information_fraction: 0.0849,
    current_boundary_z: 6.881,
    note: "O'Brien-Fleming sequential boundary at the current information fraction."
  },
  cuped: {
    status: "unavailable",
    note: "CUPED needs a per-user pre-experiment covariate, which the MVP does not ingest."
  },
  stratified: {
    status: "unavailable",
    note: "Post-stratification needs a per-user stratum."
  }
};

const cupedAvailableResponse = {
  ...liveStatsResponse,
  metric_type: "continuous",
  primary_metric_name: "aov",
  cuped: {
    status: "available",
    note: "CUPED-adjusted estimates over users with a pre-period covariate.",
    theta: 8.5,
    variance_reduction_pct: 81.43,
    covariate_users_total: 12,
    exposed_users_total: 12,
    comparisons: [
      {
        treatment_index: 1,
        status: "ok",
        control: {
          variation_index: 0,
          covariate_users: 6,
          unadjusted_mean: 25.0,
          adjusted_mean: 25.0,
          adjusted_std: 3.9
        },
        treatment: {
          variation_index: 1,
          covariate_users: 6,
          unadjusted_mean: 32.5,
          adjusted_mean: 32.5,
          adjusted_std: 1.44
        },
        analysis: {
          metric_type: "continuous",
          observed_effect: 7.5,
          observed_effect_relative: 30.0,
          control_rate: 25.0,
          treatment_rate: 32.5,
          ci_lower: 4.0,
          ci_upper: 11.0,
          ci_level: 0.95,
          p_value: 0.002,
          test_statistic: 4.1,
          is_significant: true,
          power_achieved: 0.95,
          verdict: "Significant adjusted uplift",
          interpretation: "Treatment beats control after CUPED."
        },
        note: null
      }
    ]
  }
};

const ratioResponse = {
  ...liveStatsResponse,
  metric_type: "ratio",
  primary_metric_name: "ctr",
  comparisons: [
    {
      treatment_index: 1,
      status: "ok",
      control: { variation_index: 0, exposed_users: 500, converted_users: 0, ratio: 0.2 },
      treatment: { variation_index: 1, exposed_users: 500, converted_users: 0, ratio: 0.3 },
      analysis: {
        metric_type: "ratio",
        observed_effect: 0.1,
        observed_effect_relative: 50.0,
        control_rate: null,
        treatment_rate: null,
        ci_lower: 0.05,
        ci_upper: 0.15,
        ci_level: 0.95,
        p_value: 0.0009,
        test_statistic: 3.3,
        is_significant: true,
        power_achieved: 0.92,
        verdict: "Statistically significant uplift",
        interpretation: "Treatment ratio beats control."
      },
      probability_treatment_beats_control: null,
      sequential_significant: null,
      always_valid: {
        status: "ok",
        always_valid_p_value: 0.01,
        confidence_level: 0.95,
        ci_sequence_lower: 0.02,
        ci_sequence_upper: 0.18,
        is_significant: true,
        mixture_variance: 0.0001,
        note: "Anytime-valid mSPRT view."
      },
      note: null
    }
  ],
  cuped: {
    status: "not_applicable",
    note: "Live CUPED applies to continuous metrics."
  }
};

const stratifiedAvailableResponse = {
  ...liveStatsResponse,
  stratified: {
    status: "available",
    note: "Post-stratified estimate over exposed users that carry a stratum.",
    num_strata: 2,
    stratified_users_total: 400,
    exposed_users_total: 420,
    comparisons: [
      {
        treatment_index: 1,
        status: "ok",
        effect: 0.08,
        standard_error: 0.02,
        test_statistic: 4.0,
        p_value: 0.0001,
        ci_lower: 0.04,
        ci_upper: 0.12,
        ci_level: 0.95,
        is_significant: true,
        variance_reduction_pct: 23.5,
        num_strata: 2,
        strata: [
          { stratum: "ios", users: 200, control_users: 100, treatment_users: 100, effect: 0.1 },
          { stratum: "android", users: 200, control_users: 100, treatment_users: 100, effect: 0.06 }
        ],
        note: null
      }
    ]
  }
};

const guardrailBreachedResponse = {
  ...liveStatsResponse,
  guardrail: {
    status: "breached",
    note: "A guardrail metric is significantly degraded beyond its tolerance margin.",
    any_breached: true,
    metrics: [
      {
        name: "error_rate",
        metric_type: "binary",
        direction: "increase_is_bad",
        margin_pct: null,
        status: "breached",
        comparisons: [
          {
            treatment_index: 1,
            status: "breached",
            control: { variation_index: 0, exposed_users: 5000, point_estimate: 0.02 },
            treatment: { variation_index: 1, exposed_users: 5000, point_estimate: 0.08 },
            effect: 0.06,
            harm: 0.06,
            harm_lower_bound: 0.052,
            margin: 0.0,
            p_value: 0.0001,
            is_breached: true,
            note: null
          }
        ]
      }
    ]
  }
};

const holdoutOkResponse = {
  ...liveStatsResponse,
  holdout: {
    status: "ok",
    note: "Cumulative effect of the rollout: the pooled treated arms vs the held-back holdout group.",
    treated: { label: "treated", exposed_users: 6000, converted_users: 700, conversion_rate: 0.1167 },
    holdout: { label: "holdout", exposed_users: 2000, converted_users: 50, conversion_rate: 0.025 },
    analysis: {
      metric_type: "binary",
      observed_effect: 9.1667,
      observed_effect_relative: 366.8,
      control_rate: 2.5,
      treatment_rate: 11.67,
      ci_lower: 8.0,
      ci_upper: 10.0,
      ci_level: 0.95,
      p_value: 0.0001,
      test_statistic: 12.0,
      is_significant: true,
      power_achieved: 0.99,
      verdict: "Significant cumulative effect",
      interpretation: "The rollout improves the metric over the holdout."
    },
    probability_treated_beats_holdout: 0.9999,
    always_valid: {
      status: "ok",
      always_valid_p_value: 0.0001,
      confidence_level: 0.95,
      ci_sequence_lower: 0.07,
      ci_sequence_upper: 0.11,
      is_significant: true,
      mixture_variance: 0.000025,
      note: "Anytime-valid mSPRT view."
    },
    treated_users_total: 6000,
    holdout_users_total: 2000
  }
};

function comparisonResponse(fields: Record<string, unknown>): Response {
  return Response.json({
    ...liveStatsResponse, comparisons: [{ ...liveStatsResponse.comparisons[0], ...fields }]
  });
}

const cupedResult = cupedAvailableResponse.cuped;
const stratifiedResult = stratifiedAvailableResponse.stratified;
const guardrailResult = guardrailBreachedResponse.guardrail;
const guardrailMetric = guardrailResult.metrics[0];
const guardrailComparison = guardrailMetric.comparisons[0];
const holdoutResult = holdoutOkResponse.holdout;

const continuousControl = { exposed_users: 6, converted_users: 6, mean: 25, std: 3.9 };
const continuousTreatment = { exposed_users: 6, converted_users: 6, mean: 32.5, std: 1.44 };
const continuousAnalysis = cupedResult.comparisons[0].analysis;
const continuousResponse = {
  ...cupedAvailableResponse,
  exposures_total: 12,
  conversions_total: 12,
  srm: { ...liveStatsResponse.srm, observed_counts: [6, 6], expected_counts: [6, 6], chi_square: 0, p_value: 1 },
  comparisons: [{
    ...liveStatsResponse.comparisons[0],
    control: { ...continuousControl, variation_index: 0 },
    treatment: { ...continuousTreatment, variation_index: 1 },
    analysis: continuousAnalysis,
    always_valid: { ...liveStatsResponse.comparisons[0].always_valid, ci_sequence_lower: 1, ci_sequence_upper: 14 }
  }],
  holdout: {
    ...holdoutResult,
    treated: { ...continuousTreatment, label: "treated" },
    holdout: { ...continuousControl, label: "holdout" },
    treated_users_total: 6,
    holdout_users_total: 6,
    analysis: continuousAnalysis,
    always_valid: { ...holdoutResult.always_valid, ci_sequence_lower: 2, ci_sequence_upper: 13 }
  }
};

describe("LiveStatsSection", () => {
  beforeAll(async () => {
    await i18n.changeLanguage("ru");
    expect(i18n.resolvedLanguage).toBe("ru");
    await i18n.changeLanguage("en");
  });

  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(async () => {
    resetResultsStores();
    vi.unstubAllGlobals();
    if (i18n.language !== "en") await i18n.changeLanguage("en");
  });

  it("renders the refresh control for a saved experiment", async () => {
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Live experiment results");
      expect(findButton(view.container, "Refresh live stats")).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("keeps a manual HTTP %i refresh on hold until the server deadline", async status => {
    const requests = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ detail: "Private live detail" }, { status, headers: { "Retry-After": "30" } }))
      .mockResolvedValueOnce(Response.json(liveStatsResponse));
    vi.stubGlobal("fetch", requests);
    vi.useFakeTimers();
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      const refresh = findButton(view.container, "Refresh live stats");
      await click(refresh);
      expect(refresh.disabled).toBe(true);
      expect(view.container.textContent).not.toContain("Private live detail");
      expect(view.container.querySelector('[role="status"]')?.textContent)
        .toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(refresh.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(refresh.disabled).toBe(false);
      expect(requests).toHaveBeenCalledTimes(1);
      await click(refresh);
      expect(view.container.textContent).toContain("purchase_conversion");
      expect(view.container.querySelector('[role="status"]')).toBeNull();
      expect(requests).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it.each([
    ["success", () => Response.json(liveStatsResponse)],
    ["throttle", () => new Response(null, { status: 503, headers: { "Retry-After": "30" } })],
    ["error", () => Response.json({ detail: "Experiment A unavailable" }, { status: 503 })]
  ] as const)("ignores a late %s after switching experiments", async (_, oldResponse) => {
    const first = pendingResponse();
    const second = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      await act(() => useAnalysisStore.setState({ resultsProjectId: "p-2" }));
      const refresh = findButton(view.container, "Refresh live stats");
      await click(refresh);
      expect(fetchMock.mock.calls.map(([url]) => new URL(String(url), document.baseURI).pathname)).toEqual([
        "/api/v1/experiments/p-1/live-stats", "/api/v1/experiments/p-2/live-stats"
      ]);

      await act(() => first.resolve(oldResponse()));
      expect(view.container.textContent).not.toContain("purchase_conversion");
      expect(view.container.textContent).not.toContain("Experiment A unavailable");
      expect(view.container.querySelector('[role="status"]')).toBeNull();
      expect(refresh.disabled).toBe(true);

      await act(() => second.resolve(Response.json({
        ...liveStatsResponse, experiment_id: "p-2", primary_metric_name: "signup_conversion"
      })));
      expect(view.container.textContent).toContain("signup_conversion");
      expect(refresh.disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["CUPED significance as text", { cuped: { ...cupedResult, comparisons: [{
      ...cupedResult.comparisons[0], analysis: { ...cupedResult.comparisons[0].analysis, is_significant: "false" }
    }] } }],
    ["CUPED without a control arm", { cuped: { ...cupedResult, comparisons: [{
      ...cupedResult.comparisons[0], control: null
    }] } }],
    ["CUPED with a nonnumeric coefficient", { cuped: { ...cupedResult, covariates: [
      { name: "spend", theta: 0.5 }, { name: "visits", theta: "0.1" }
    ] } }],
    ["post-stratified significance as text", { stratified: { ...stratifiedResult, comparisons: [{
      ...stratifiedResult.comparisons[0], is_significant: "false"
    }] } }],
    ["post-stratification with invalid alpha", { stratified: { ...stratifiedResult, comparisons: [{
      ...stratifiedResult.comparisons[0], alpha: 1.5
    }] } }],
    ["post-stratification with a missing stratum", { stratified: { ...stratifiedResult, comparisons: [{
      ...stratifiedResult.comparisons[0], strata: [null]
    }] } }],
    ["post-stratification with a nonnumeric interval", { stratified: { ...stratifiedResult, comparisons: [{
      ...stratifiedResult.comparisons[0], ci_upper: "0.12"
    }] } }]
  ] as const)("recovers from malformed adjusted results: %s", async (_, overrides) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...cupedAvailableResponse, ...overrides }))
      .mockResolvedValueOnce(Response.json({ ...cupedAvailableResponse, stratified: stratifiedResult })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.querySelector(".error")?.textContent).toBe("Live stats unavailable.");
      expect(view.container.querySelector(".pill.accent")).toBeNull();

      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain("Adjusted effect");
      expect(view.container.textContent).toContain("Post-stratified effect");
    } finally {
      await view.unmount();
    }
  });

  it.each(["ok", "insufficient_data"])("renders valid adjusted comparisons with status %s", async (status) => {
    const pending = status === "insufficient_data";
    const cupedComparison = cupedResult.comparisons[0];
    const stratifiedComparison = stratifiedResult.comparisons[0];
    const response = {
      ...cupedAvailableResponse,
      cuped: { ...cupedResult, comparisons: [{
        ...cupedComparison, status, note: "Waiting for CUPED data",
        analysis: pending ? null : { ...cupedComparison.analysis, is_significant: false }
      }] },
      stratified: { ...stratifiedResult, comparisons: [{
        ...stratifiedComparison, status, note: "Waiting for stratum data",
        effect: pending ? null : stratifiedComparison.effect,
        is_significant: pending ? null : false
      }] }
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json(response)));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.querySelector(".error")).toBeNull();
      for (const [title, note] of [["CUPED", "Waiting for CUPED data"], ["Post-stratification", "Waiting for stratum data"]]) {
        const card = Array.from(view.container.querySelectorAll(".callout"))
          .find(element => element.querySelector("strong")?.textContent === title);
        expect(card?.textContent).toContain(pending ? note : "Not significant");
        expect(card?.querySelector(".pill.accent")).toBeNull();
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["unknown harmful direction", { guardrail: { ...guardrailResult, metrics: [{ ...guardrailMetric, direction: "up" }] } }],
    ["missing guardrail arm", { guardrail: { ...guardrailResult, metrics: [{
      ...guardrailMetric, comparisons: [{ ...guardrailComparison, control: null }]
    }] } }],
    ["nonnumeric guardrail harm", { guardrail: { ...guardrailResult, metrics: [{
      ...guardrailMetric, comparisons: [{ ...guardrailComparison, harm: "0.06" }]
    }] } }],
    ["guardrail with nonnumeric alpha", { guardrail: { ...guardrailResult, metrics: [{
      ...guardrailMetric, comparisons: [{ ...guardrailComparison, alpha: "0.05" }]
    }] } }],
    ["guardrail with nonnumeric margin", { guardrail: { ...guardrailResult, metrics: [{
      ...guardrailMetric, comparisons: [{ ...guardrailComparison, margin: "0.01" }]
    }] } }],
    ["guardrail OK despite a reported breach", { guardrail: { ...guardrailResult, status: "ok" } }],
    ["breached comparison under a healthy metric", { guardrail: {
      ...guardrailResult, status: "ok", any_breached: false, metrics: [{ ...guardrailMetric, status: "ok" }]
    } }],
    ["breach flag contradicting the summary", { guardrail: { ...guardrailResult, any_breached: false } }],
    ["healthy guardrails without metrics", { guardrail: { status: "ok", note: "", any_breached: false, metrics: [] } }],
    ["healthy metric without comparisons", { guardrail: {
      ...guardrailResult, status: "ok", any_breached: false, metrics: [{ ...guardrailMetric, status: "ok", comparisons: [] }]
    } }],
    ["pending guardrail comparison reporting a breach", { guardrail: {
      status: "unavailable", note: "", metrics: [{ ...guardrailMetric, status: "insufficient_data",
        comparisons: [{ ...guardrailComparison, status: "insufficient_data", is_breached: true }] }]
    } }],
    ["holdout significance as text", { holdout: {
      ...holdoutResult, analysis: { ...holdoutResult.analysis, is_significant: "false" }
    } }],
    ["treated arm in the held-back group", { holdout: { ...holdoutResult, holdout: holdoutResult.treated } }],
    ["invalid holdout probability", { holdout: { ...holdoutResult, probability_treated_beats_holdout: 1.5 } }],
    ["holdout confidence bound as text", { holdout: {
      ...holdoutResult, always_valid: { ...holdoutResult.always_valid, ci_sequence_lower: "0.07" }
    } }]
  ] as const)("can refresh after malformed monitoring data: %s", async (_, override) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ ...liveStatsResponse, ...override }))
      .mockResolvedValueOnce(Response.json({ ...liveStatsResponse, guardrail: guardrailResult, holdout: holdoutResult })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      const refresh = findButton(view.container, "Refresh live stats");
      await click(refresh);
      expect(view.container.querySelector(".error")?.textContent).toBe("Live stats unavailable.");
      expect(view.container.textContent).not.toContain("purchase_conversion");
      await click(refresh);
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain("error_rate");
      expect(view.container.textContent).toContain("P(treated beats holdout)");
    } finally {
      await view.unmount();
    }
  });

  it("shows a guardrail warning alongside pending comparisons and an insufficient holdout", async () => {
    const warning = { ...guardrailComparison, status: "warning", is_breached: false, harm_lower_bound: -0.01, p_value: 0.12 };
    const pending = {
      ...guardrailComparison, treatment_index: 2,
      treatment: { variation_index: 2, exposed_users: 1, point_estimate: null },
      status: "insufficient_data", note: "Pending guardrail comparison", is_breached: null,
      effect: null, harm: null, harm_lower_bound: null, p_value: null
    };
    const guardrail = {
      ...guardrailResult, status: "warning", any_breached: false, metrics: [
        { ...guardrailMetric, status: "warning", comparisons: [pending, warning] },
        { ...guardrailMetric, name: "refunds", status: "insufficient_data", comparisons: [pending] }
      ]
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...liveStatsResponse, guardrail,
      holdout: { status: "insufficient_data", note: "Waiting for holdout users", analysis: null }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.querySelector(".error")).toBeNull();
      expect(view.container.textContent).toContain("Warning");
      expect(view.container.textContent).toContain("Pending guardrail comparison");
      expect(view.container.textContent).toContain("Waiting for holdout users");
      expect(view.container.textContent).not.toContain("P(treated beats holdout)");
    } finally {
      await view.unmount();
    }
  });

  it("shows the API notes when guardrails and holdout are unavailable", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...liveStatsResponse,
      guardrail: { status: "unavailable", note: "No guardrails configured", any_breached: false, metrics: [] },
      holdout: { status: "unavailable", note: "No holdout configured" }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.textContent).toContain("No guardrails configured");
      expect(view.container.textContent).toContain("No holdout configured");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["empty body", () => new Response(null), "Live stats unavailable."],
    ["incomplete stats", () => Response.json({ experiment_id: "p-1" }), "Live stats unavailable."],
    ["unknown metric type", () => Response.json({ ...liveStatsResponse, metric_type: "binray" }), "Live stats unavailable."],
    ["negative exposure count", () => Response.json({ ...liveStatsResponse, exposures_total: -1 }), "Live stats unavailable."],
    ["negative conversion count", () => Response.json({ ...liveStatsResponse, conversions_total: -1 }), "Live stats unavailable."],
    ["non-text disclaimer without data", () => Response.json({
      ...liveStatsResponse, exposures_total: 0, conversions_total: 0, comparisons: [], disclaimer: { detail: "offline" }
    }), "Live stats unavailable."],
    ["non-text SRM verdict", () => Response.json({
      ...liveStatsResponse, srm: { ...liveStatsResponse.srm, verdict: { detail: "offline" } }
    }), "Live stats unavailable."],
    ["unknown sample-ratio status", () => Response.json({
      ...liveStatsResponse, srm: { ...liveStatsResponse.srm, status: "timeout" }
    }), "Live stats unavailable."],
    ["balanced status contradicting the SRM flag", () => Response.json({
      ...liveStatsResponse, srm: { ...liveStatsResponse.srm, is_srm: true }
    }), "Live stats unavailable."],
    ["non-text comparison note", () => comparisonResponse({
      status: "insufficient_data", analysis: null, note: { detail: "offline" }
    }), "Live stats unavailable."],
    ["unknown comparison status", () => comparisonResponse({ status: "timeout" }), "Live stats unavailable."],
    ["wrong treatment label", () => comparisonResponse({ treatment_index: 2 }), "Live stats unavailable."],
    ["non-control baseline", () => comparisonResponse({
      control: { ...liveStatsResponse.comparisons[0].control, variation_index: 1 }
    }), "Live stats unavailable."],
    ["out-of-range significance probability", () => comparisonResponse({
      analysis: { ...liveStatsResponse.comparisons[0].analysis, p_value: -0.2 }
    }), "Live stats unavailable."],
    ["negative arm size", () => comparisonResponse({
      treatment: { ...liveStatsResponse.comparisons[0].treatment, exposed_users: -2 }
    }), "Live stats unavailable."],
    ["conversion rate above one", () => comparisonResponse({
      control: { ...liveStatsResponse.comparisons[0].control, conversion_rate: 1.2 }
    }), "Live stats unavailable."],
    ["missing sequential block", () => Response.json({ ...liveStatsResponse, sequential: null }), "Live stats unavailable."],
    ["progress beyond the plan", () => Response.json({
      ...liveStatsResponse, sequential: { ...liveStatsResponse.sequential, information_fraction: 1.05 }
    }), "Live stats unavailable."],
    ["text instead of a sample fraction", () => Response.json({
      ...liveStatsResponse, sequential: { ...liveStatsResponse.sequential, status: "fixed_horizon", information_fraction: "95%" }
    }), "Live stats unavailable."],
    ["non-numeric sequential boundary", () => Response.json({
      ...liveStatsResponse, sequential: { ...liveStatsResponse.sequential, current_boundary_z: "unavailable" }
    }), "Live stats unavailable."],
    ["invalid planned group size", () => Response.json({
      ...liveStatsResponse, sequential: { ...liveStatsResponse.sequential, planned_sample_size_per_variant: -1 }
    }), "Live stats unavailable."],
    ["missing comparison arm", () => comparisonResponse({ treatment: null }), "Live stats unavailable."],
    ["out-of-range win probability", () => comparisonResponse({ probability_treatment_beats_control: 1.01 }), "Live stats unavailable."],
    ["non-boolean significance", () => comparisonResponse({
      analysis: { ...liveStatsResponse.comparisons[0].analysis, is_significant: "false" }
    }), "Live stats unavailable."],
    ["unknown per-look action", () => comparisonResponse({
      per_look_applicability: { action: "unknown", reason_codes: [] }
    }), "Live stats unavailable."],
    ["non-boolean boundary crossing", () => comparisonResponse({ sequential_significant: "false" }), "Live stats unavailable."],
    ["non-boolean anytime-valid result", () => comparisonResponse({
      always_valid: { ...liveStatsResponse.comparisons[0].always_valid, is_significant: "false" }
    }), "Live stats unavailable."],
    ["HTML body", () => new Response("<html>Offline</html>"), "Live stats unavailable."],
    ["different experiment", () => Response.json({ ...liveStatsResponse, experiment_id: "p-2" }), "Live stats unavailable."],
    ["HTTP error", () => Response.json({ detail: "Stats temporarily offline" }, { status: 503 }), "Stats temporarily offline"]
  ] as const)("keeps refresh available after a bad response: %s", async (_, response, message) => {
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(response())
      .mockResolvedValueOnce(Response.json(liveStatsResponse));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.querySelector(".error")?.textContent).toBe(message);
      expect(view.container.textContent).not.toContain("purchase_conversion");

      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.textContent).toContain("purchase_conversion");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0.99997, "> 99.9%"], [0.00003, "< 0.01%"], [0.0001, "= 0.01%"],
    // Binary posteriors for 2/94 vs 7/94 and 10/80 vs 18/80 straddle the 95% decision threshold.
    [0.9499608850264429, "< 95.00%"], [0.95, "= 95.00%"], [0.9500065490286701, "> 95.00%"],
    [0.9497, "= 94.97%"], [0.9501, "= 95.01%"],
    [0.9899963203714882, "< 99.00%"], [0.99, "= 99.00%"], [0.9900060971629198, "> 99.00%"],
    [0.009999999999999998, "< 1.00%"], [0.01, "= 1.00%"], [0.010000000000000002, "> 1.00%"],
    [0.9999, "= 99.99%"], [0, "= 0.00%"], [1, "= 100.00%"]
  ] as const)("displays win probability %s for control and holdout", async (probability, expected) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({
      ...holdoutOkResponse,
      comparisons: [{ ...liveStatsResponse.comparisons[0], probability_treatment_beats_control: probability }],
      holdout: { ...holdoutResult, probability_treated_beats_holdout: probability }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.textContent).toContain(`P(treatment beats control) ${expected}`);
      expect(view.container.textContent).toContain(`P(treated beats holdout) ${expected}`);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    [0.00003, "< 0,01\u00a0%"], [0.01, "= 1,00\u00a0%"],
    [0.9499608850264429, "< 95,00\u00a0%"], [0.9900060971629198, "> 99,00\u00a0%"],
    [0.99997, "> 99,9\u00a0%"]
  ] as const)("displays Russian win probability %s for control and holdout", async (probability, expected) => {
    await i18n.changeLanguage("ru");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({
      ...holdoutOkResponse,
      comparisons: [{ ...liveStatsResponse.comparisons[0], probability_treatment_beats_control: probability }],
      holdout: { ...holdoutResult, probability_treated_beats_holdout: probability }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, t("results.liveStats.refresh")));
      expect.soft(view.container.textContent).toContain(`P(тест лучше контроля) ${expected}`);
      expect.soft(view.container.textContent).toContain(`P(выкатка лучше holdout) ${expected}`);
    } finally {
      await view.unmount();
    }
  });

  it("fetches live stats and renders SRM + comparison", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => liveStatsResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const requestedUrl = String(fetchMock.mock.calls[0]?.[0]);
      expect(requestedUrl).toContain("/api/v1/experiments/p-1/live-stats");

      const text = view.container.textContent ?? "";
      expect(text).toContain("Balanced"); // SRM ok label
      expect(text).toContain("Treatment vs Control"); // comparison title
      expect(text).toContain("Effect 2.0000 pp · CI [0.8000 pp, 3.2000 pp] · p = 0.0014");
      expect(text).toContain("confidence sequence [0.4000 pp, 3.6000 pp]");
      expect(text).toContain("Significant");
      expect(text).toContain("P(treatment beats control)");
      expect(text).toContain("CUPED");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["ok", "Распределение трафика соответствует плану."],
    ["srm_detected", "Проверьте распределение трафика и сбор данных, прежде чем доверять результатам."],
    ["insufficient_data", "Пока недостаточно показов для проверки распределения трафика."]
  ])("translates the cached %s sample-ratio explanation without another read", async (status, message) => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...liveStatsResponse,
      srm: { ...liveStatsResponse.srm, status, is_srm: status === "srm_detected", verdict: "Earlier server language" }
    }));
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      await i18n.changeLanguage("ru");
      await view.rerender(<LiveStatsSection />);
      expect(view.container.textContent).toContain(message);
      expect(view.container.textContent).not.toContain("Earlier server language");
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("localizes live counts, rates, intervals and p-values without rounding tiny conversions to zero", async () => {
    await i18n.changeLanguage("ru");
    const comparison = liveStatsResponse.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...holdoutOkResponse, exposures_total: 55000, conversions_total: 601,
      comparisons: [{
        ...comparison,
        control: { ...comparison.control, exposed_users: 50000, converted_users: 1, conversion_rate: 1 / 50000 }
      }]
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, t("results.liveStats.refresh")));
      const text = view.container.textContent;
      expect.soft(text).toContain("Показы — 55\u00a0000 · Конверсии — 601");
      expect.soft(text).toContain("Показы — 50\u00a0000 · Конверсии — 1 · 0,002\u00a0%");
      expect.soft(text).toContain("Показы — 6\u00a0000 · Конверсии — 700 · 11,67\u00a0%");
      expect.soft(text).toContain("Эффект 2,0000 п. п. · ДИ [0,8000 п. п., 3,2000 п. п.] · p = 0,0014");
      expect.soft(text).toContain("p = 0,0123 · доверит. последовательность 95,00\u00a0%");
      expect(text).toContain("граница z 6,88 · план 58\u00a0919/вариант");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { controlCount: 1, holdoutCount: 1, treatmentCount: 0, controlRate: "0.002%", holdoutRate: "0.004%", treatmentRate: "0.00%" },
    { controlCount: 49999, holdoutCount: 24999, treatmentCount: 50000, controlRate: "99.998%", holdoutRate: "99.996%", treatmentRate: "100.00%" }
  ])("preserves observed conversion rates near $treatmentRate in primary and holdout arms", async ({
    controlCount, holdoutCount, treatmentCount, controlRate, holdoutRate, treatmentRate
  }) => {
    const comparison = liveStatsResponse.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...holdoutOkResponse,
      comparisons: [{
        ...comparison,
        control: { ...comparison.control, exposed_users: 50000, converted_users: controlCount, conversion_rate: controlCount / 50000 },
        treatment: { ...comparison.treatment, exposed_users: 50000, converted_users: treatmentCount, conversion_rate: treatmentCount / 50000 }
      }],
      holdout: {
        ...holdoutResult,
        holdout: { ...holdoutResult.holdout, exposed_users: 25000, converted_users: holdoutCount, conversion_rate: holdoutCount / 25000 }
      }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      const text = view.container.textContent;
      expect.soft(text).toContain(`Control: 50000 exposed · ${controlCount} converted · ${controlRate}`);
      expect.soft(text).toContain(`Holdout (held back): 25000 exposed · ${holdoutCount} converted · ${holdoutRate}`);
      expect(text).toContain(`Treatment: 50000 exposed · ${treatmentCount} converted · ${treatmentRate}`);
      expect(text).toContain("Treated (rolled out): 6000 exposed · 700 converted · 11.67%");
    } finally {
      await view.unmount();
    }
  });

  it("preserves small continuous means and deviations in the primary and holdout arms", async () => {
    const comparison = continuousResponse.comparisons[0];
    const holdout = continuousResponse.holdout;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...continuousResponse,
      comparisons: [{ ...comparison, control: { ...comparison.control, mean: -1e-8, std: 2e-8 } }],
      holdout: { ...holdout, holdout: { ...holdout.holdout, mean: 3e-8, std: 4e-8 } }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      const text = view.container.textContent;
      expect(text).toContain("Control: 6 exposed · 6 converted · mean -1e-8 ± 2e-8");
      expect(text).toContain("Holdout (held back): 6 exposed · 6 converted · mean 3e-8 ± 4e-8");
      expect(text).toContain("Treatment: 6 exposed · 6 converted · mean 32.50 ± 1.44");
    } finally {
      await view.unmount();
    }
  });

  it("shows the required per-arm floor instead of winning badges on a blocked read", async () => {
    const comparison = {
      ...liveStatsResponse.comparisons[0],
      control: { variation_index: 0, exposed_users: 199, converted_users: 20, conversion_rate: 20 / 199 },
      treatment: { variation_index: 1, exposed_users: 201, converted_users: 120, conversion_rate: 120 / 201 },
      sequential_significant: null,
      per_look_applicability: { action: "block", required_floor: 200, reason_codes: ["PER_LOOK_N_BELOW_FLOOR"] }
    };
    const response = { ...liveStatsResponse, comparisons: [comparison] };
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => response })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      const card = Array.from(view.container.querySelectorAll(".callout"))
        .find(el => el.querySelector("strong")?.textContent === "Treatment vs Control");
      expect(card?.textContent).toContain("200 users in each arm");
      expect(card?.textContent).toContain("0.0014");
      expect(card?.textContent).toContain("0.0123");
      expect(card?.querySelector(".pill.accent")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["block", "warn", "allow"])("applies the primary %s action to adjusted significance badges", async (action) => {
    const response = {
      ...cupedAvailableResponse,
      stratified: stratifiedAvailableResponse.stratified,
      comparisons: [{
        ...cupedAvailableResponse.comparisons[0],
        per_look_applicability: { action, required_floor: 200, reason_codes: [] }
      }]
    };
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => response })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      const cards = Array.from(view.container.querySelectorAll(".callout"));
      for (const [title, effect, pValue] of [
        ["CUPED", "Adjusted effect", "p = 0.002"],
        ["Post-stratification", "Post-stratified effect", "p < 0.001"]
      ]) {
        const card = cards.find(el => el.querySelector("strong")?.textContent === title);
        expect(card?.textContent).toContain(effect);
        expect(card?.textContent).toContain(pValue);
        expect(card?.querySelector(".pill")?.textContent ?? null).toBe(action === "block" ? null : "Significant");
      }
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["fixed_horizon", 1, "en", "Fixed-horizon plan: <0.01%"],
    ["fixed_horizon", 4, "en", "Fixed-horizon plan: 0.01%"],
    ["fixed_horizon", 37999, "en", "Fixed-horizon plan: <95.00%"],
    ["fixed_horizon", 38000, "en", "Fixed-horizon plan: 95.00%"],
    ["active", 39999, "en", "Information <100.00% of plan"],
    ["active", 40000, "en", "Information 100.00% of plan"],
    ["active", 1, "ru", "Информация <0,01\u00a0% от плана"],
    ["fixed_horizon", 37999, "ru", "собрано <95,00\u00a0% плановой выборки"],
    ["fixed_horizon", 38000, "ru", "собрано 95,00\u00a0% плановой выборки"],
    ["active", 39999, "ru", "Информация <100,00\u00a0% от плана"],
    ["active", 40000, "ru", "Информация 100,00\u00a0% от плана"]
  ] as const)("shows sample progress for %s at %i participants in %s", async (status, total, language, expected) => {
    await i18n.changeLanguage(language);
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json({
      ...liveStatsResponse, exposures_total: total,
      sequential: {
        ...liveStatsResponse.sequential, status, n_looks: status === "active" ? 5 : 1,
        planned_sample_size_per_variant: 20000, total_exposed: total, information_fraction: total / 40000
      }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, t("results.liveStats.refresh")));
      expect(view.container.textContent).toContain(expected);
    } finally {
      await view.unmount();
    }
  });

  it("shows the planned-read progress for a fixed-horizon design", async () => {
    const fixedHorizon = {
      ...liveStatsResponse,
      sequential: {
        status: "fixed_horizon",
        n_looks: 1,
        planned_sample_size_per_variant: 146642,
        total_exposed: 4000,
        information_fraction: 0.0136,
        note: "Fixed-horizon design (n_looks=1): read the frequentist p-value only once at the planned sample size."
      }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => fixedHorizon }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Fixed-horizon plan");
      expect(text).toContain("146642/variant");
      expect(text).toContain("1.36%"); // share of the planned sample collected
    } finally {
      await view.unmount();
    }
  });

  it("says when the monitoring plan of a running experiment is not stored yet", async () => {
    const render = async (planStored: boolean) => {
      const response = {
        ...liveStatsResponse,
        sequential: { ...liveStatsResponse.sequential, plan_stored: planStored }
      };
      vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => response })));
      const view = await renderIntoDocument(<LiveStatsSection />);
      try {
        await flushEffects();
        await click(findButton(view.container, "Refresh live stats"));
        await flushEffects();
        await flushEffects();
        return view.container.textContent ?? "";
      } finally {
        await view.unmount();
      }
    };

    expect(await render(false)).toContain("The monitoring plan is not fixed yet");
    expect(await render(true)).not.toContain("The monitoring plan is not fixed yet");
  });

  it("surfaces the event-timing indicator when conversions are late or out-of-order", async () => {
    const withTiming = {
      ...liveStatsResponse,
      event_timing: {
        status: "ok",
        metric: "purchase_conversion",
        horizon_days: 14,
        in_window: 40,
        late: 7,
        out_of_order: 3,
        total: 50
      }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => withTiming }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Event timing");
      expect(text).toContain("7 late");
      expect(text).toContain("3 out-of-order");
    } finally {
      await view.unmount();
    }
  });

  it("surfaces the identity-resolution indicator when links are active", async () => {
    const withIdentity = {
      ...liveStatsResponse,
      identity_resolution: {
        status: "active",
        linked_identities: 4,
        canonicalized_events: 9,
        merged_users: 3
      }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => withIdentity }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Identity resolution");
      expect(text).toContain("4 identities linked");
      expect(text).toContain("3 users merged");
    } finally {
      await view.unmount();
    }
  });

  it("hides the identity-resolution indicator when no links exist", async () => {
    const withInactive = {
      ...liveStatsResponse,
      identity_resolution: { status: "inactive", linked_identities: 0 }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => withInactive }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      expect(view.container.textContent ?? "").not.toContain("Identity resolution");
    } finally {
      await view.unmount();
    }
  });

  it("surfaces the filtered-participants indicator when the bot/fraud filter is active", async () => {
    const withExclusions = {
      ...liveStatsResponse,
      exclusions: { status: "active", total_filtered: 5, manual_filtered: 2, rate_spike_filtered: 3 }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => withExclusions }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Filtered participants");
      expect(text).toContain("5 participants filtered");
      expect(text).toContain("2 deny-list");
    } finally {
      await view.unmount();
    }
  });

  it("hides the filtered-participants indicator when nothing is filtered", async () => {
    const withInactive = {
      ...liveStatsResponse,
      exclusions: { status: "inactive", total_filtered: 0 }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => withInactive }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      expect(view.container.textContent ?? "").not.toContain("Filtered participants");
    } finally {
      await view.unmount();
    }
  });

  it("renders the anytime-valid (mSPRT) block for a comparison", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => liveStatsResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Anytime-valid"); // block label
      expect(text).toContain("Significant at any look"); // is_significant verdict
      expect(text).toContain("Always-valid p ="); // p-value + confidence sequence line
      expect(text).toContain("continuous monitoring"); // localized hint
    } finally {
      await view.unmount();
    }
  });

  it("reports a tiny primary p-value and an anytime-valid p-value at the reporting threshold", async () => {
    const comparison = liveStatsResponse.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(comparisonResponse({
      analysis: { ...comparison.analysis, p_value: 0.00004 },
      always_valid: { ...comparison.always_valid, always_valid_p_value: 0.001 }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      expect(view.container.textContent).toContain("CI [0.8000 pp, 3.2000 pp] · p < 0.001");
      expect(view.container.textContent).toContain("Always-valid p = 0.001 ·");
    } finally {
      await view.unmount();
    }
  });

  it("renders the CUPED variance-reduction block when a covariate is available", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => cupedAvailableResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("variance reduction"); // cupedReduction line
      expect(text).toContain("pre-period covariate"); // cupedCoverage line
      expect(text).toContain("adjusted mean"); // cupedArmLine
      expect(text).toContain("Adjusted effect"); // cupedAdjustedEffect line
    } finally {
      await view.unmount();
    }
  });

  it("lists each covariate's coefficient when CUPED uses multiple covariates", async () => {
    const multiResponse = {
      ...cupedAvailableResponse,
      cuped: {
        ...cupedAvailableResponse.cuped,
        theta: null,
        num_covariates: 2,
        covariates: [
          { name: "spend", theta: 3.2 },
          { name: "visits", theta: 1.6 }
        ]
      }
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => multiResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("2 covariates"); // cupedReductionMulti line
      expect(text).toContain("spend"); // per-covariate coefficient line
      expect(text).toContain("visits");
    } finally {
      await view.unmount();
    }
  });

  it("renders ratio arms and the delta-method comparison", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => ratioResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("ratio 0.2"); // control arm ratio R̂
      expect(text).toContain("ratio 0.3"); // treatment arm ratio R̂
      expect(text).toContain("Significant");
      expect(text).toContain("Effect 0.1"); // delta-method ratio difference
      expect(text).toContain("confidence sequence [0.02, 0.18]");
      expect(text).not.toContain(" pp");
      // Bayesian P(B>A) is not shown for ratio metrics.
      expect(text).not.toContain("P(treatment beats control)");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    {
      name: "small nonzero values",
      ratios: [2.5e-9, 5.500000000000001e-9],
      effect: 3.0000000000000004e-9,
      bounds: [1.2108058562828431e-9, 4.789194143717157e-9],
      sequence: [2e-10, 5e-9],
      expected: ["ratio 2.5e-9", "ratio 5.5e-9", "Effect 3e-9 · CI [1.21081e-9, 4.78919e-9]", "confidence sequence [2e-10, 5e-9]"]
    },
    {
      name: "close ratios and bounds",
      ratios: [1000000000.1, 1000000000.4],
      effect: 0.300000015,
      bounds: [0.30000001, 0.30000002],
      sequence: [0.30000003, 0.30000004],
      expected: [
        "ratio 1000000000.1", "ratio 1000000000.4",
        "Effect 0.300000015 · CI [0.30000001, 0.30000002]", "confidence sequence [0.30000003, 0.30000004]"
      ]
    }
  ])("preserves $name in the live ratio summary", async ({ ratios, effect, bounds, sequence, expected }) => {
    const comparison = ratioResponse.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...ratioResponse,
      comparisons: [{
        ...comparison,
        control: { ...comparison.control, ratio: ratios[0] },
        treatment: { ...comparison.treatment, ratio: ratios[1] },
        analysis: { ...comparison.analysis, observed_effect: effect, ci_lower: bounds[0], ci_upper: bounds[1] },
        always_valid: { ...comparison.always_valid, ci_sequence_lower: sequence[0], ci_sequence_upper: sequence[1] }
      }]
    })));

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      for (const line of expected) expect(view.container.textContent).toContain(line);
    } finally {
      await view.unmount();
    }
  });

  it("preserves small CUPED coefficients, arm means and interval bounds", async () => {
    const comparison = cupedResult.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...cupedAvailableResponse,
      cuped: { ...cupedResult, theta: 2e-8, comparisons: [{
        ...comparison, control: { ...comparison.control, adjusted_mean: 1e-8, unadjusted_mean: 2e-8 },
        analysis: { ...comparison.analysis, observed_effect: 3e-8, ci_lower: -1e-8, ci_upper: 7e-8,
          p_value: 0.1, is_significant: false }
      }] }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      const text = view.container.textContent;
      expect(text).toContain("θ 2e-8");
      expect(text).toContain("Control: adjusted mean 1e-8 (raw 2e-8)");
      expect(text).toContain("Adjusted effect 3e-8 · CI [-1e-8, 7e-8]");
    } finally {
      await view.unmount();
    }
  });

  it("renders the post-stratification block with per-stratum effects", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({
      ok: true,
      json: async () => stratifiedAvailableResponse
    }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Post-stratification"); // block title
      expect(text).toContain("Post-stratified effect"); // stratifiedEffect line
      expect(text).toContain("Post-stratified effect 8.0000 pp · CI [4.0000 pp, 12.0000 pp]");
      expect(text).toContain("ios: 200 users · effect 10.0000 pp");
      expect(text).toContain("Variance reduction"); // stratifiedReduction line
      expect(text).toContain("ios"); // per-stratum breakdown
      expect(text).toContain("android");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { primary: continuousResponse, effect: "1e-8", lower: "5e-9", upper: "1.5e-8" },
    { primary: liveStatsResponse, effect: "0.000001 pp", lower: "5e-7 pp", upper: "0.0000015 pp" }
  ])("preserves small post-stratified effects in $primary.metric_type units", async ({ primary, effect, lower, upper }) => {
    const comparison = stratifiedResult.comparisons[0];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...primary,
      stratified: { ...stratifiedResult, comparisons: [{
        ...comparison, effect: 1e-8, ci_lower: 5e-9, ci_upper: 1.5e-8,
        strata: [{ ...comparison.strata[0], effect: 1e-8 }]
      }] }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      expect(view.container.textContent).toContain(`Post-stratified effect ${effect} · CI [${lower}, ${upper}]`);
      expect(view.container.textContent).toContain(`ios: 200 users · effect ${effect}`);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { p: 0.02499999, alpha: 0.025, breached: true, lower: 0.0100000001, shownLower: "1.00000001" },
    { p: 0.02500001, alpha: 0.025, breached: false, lower: 0.0099999999, shownLower: "0.99999999" },
    { p: 0.00004999999, alpha: 0.00005, breached: true, lower: 0.0100000001, shownLower: "1.00000001" },
    { p: 0.025000001, alpha: 0.025000001, breached: false, lower: 0.01, shownLower: "1.0000" },
    { p: 0.02499999, alpha: 0.025, breached: true, lower: 0.013000000000000001, margin: 0.013, shownLower: "1.3000000000000001" },
    { p: 0.025, alpha: 0.025, breached: false, lower: 0.013000000000000001, margin: 0.013000000000000001, shownLower: "1.3000000000000001" }
  ])("keeps live p=$p and the guardrail bound on their side of the thresholds", async ({
    p, alpha, breached, lower, margin = 0.01, shownLower
  }) => {
    const status = breached ? "breached" : "warning";
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
      ...liveStatsResponse,
      stratified: { ...stratifiedResult, comparisons: [{
        ...stratifiedResult.comparisons[0], alpha, p_value: p, is_significant: breached,
        ci_lower: breached ? 1e-8 : p === alpha ? 0 : -1e-8
      }] },
      guardrail: { ...guardrailResult, status, any_breached: breached, metrics: [{
        ...guardrailMetric, status, comparisons: [{
          ...guardrailComparison, alpha, p_value: p, status, is_breached: breached,
          margin, harm_lower_bound: lower
        }]
      }] }
    })));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      const rows = Array.from(view.container.querySelectorAll("span.muted"));
      for (const label of ["Post-stratified effect", "one-sided lower bound"]) {
        expect(rows.find(row => row.textContent?.includes(label))?.textContent).toContain(`p = ${p}`);
      }
      expect(view.container.textContent).toContain(`one-sided lower bound ${shownLower} pp`);
    } finally {
      await view.unmount();
    }
  });

  it("renders the guardrail block with a breached metric", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({
      ok: true,
      json: async () => guardrailBreachedResponse
    }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Guardrail metrics"); // block title
      expect(text).toContain("error_rate"); // metric name
      expect(text).toContain("Breached"); // status pill label
      expect(text).toContain("increase is harmful"); // harm-direction label
      expect(text).toContain("one-sided lower bound"); // guardrailEffectLine
      expect(text).toContain("Harm 6.0000 pp · one-sided lower bound 5.2000 pp · p < 0.001");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { primary: continuousResponse, guardrailType: "binary", effect: "7.5000", stratifiedEffect: "-0.0800", sequenceLower: "2.0000", harm: "6.0000 pp" },
    { primary: holdoutOkResponse, guardrailType: "continuous", effect: "2.0000 pp", stratifiedEffect: "-8.0000 pp", sequenceLower: "7.0000 pp", harm: "0.0600" }
  ])("uses the units of each metric with a $primary.metric_type primary and a $guardrailType guardrail", async ({
    primary, guardrailType, effect, stratifiedEffect, sequenceLower, harm
  }) => {
    const stratifiedComparison = stratifiedResult.comparisons[0];
    const payload = {
      ...primary,
      stratified: { ...stratifiedResult, comparisons: [{
        ...stratifiedComparison, effect: -0.08, ci_lower: -0.12, ci_upper: -0.04,
        strata: [{ stratum: "sparse", users: 1, effect: null }]
      }] },
      guardrail: { ...guardrailResult, metrics: [{ ...guardrailMetric, metric_type: guardrailType }] }
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(Response.json(payload)));
    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await click(findButton(view.container, "Refresh live stats"));
      const text = view.container.textContent;
      expect(text).toContain(`Effect ${effect} · CI`);
      expect(text).toContain(`Post-stratified effect ${stratifiedEffect} ·`);
      expect(text).toContain("sparse: 1 users · effect —");
      expect(text).not.toContain("— pp");
      expect(text).toContain(`confidence sequence [${sequenceLower},`);
      expect(text).toContain(`Harm ${harm} ·`);
    } finally {
      await view.unmount();
    }
  });

  it("renders the holdout block with a cumulative effect", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({
      ok: true,
      json: async () => holdoutOkResponse
    }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      const text = view.container.textContent ?? "";
      expect(text).toContain("Holdout (cumulative)"); // block title
      expect(text).toContain("Treated (rolled out)"); // treated label
      expect(text).toContain("Holdout (held back)"); // holdout label
      expect(text).toContain("Cumulative effect"); // holdoutEffectLine
      expect(text).toContain("Cumulative effect 9.1667 pp · CI [8.0000 pp, 10.0000 pp] · p < 0.001");
      expect(text).toContain("Always-valid p < 0.001 ·");
      expect(text).toContain("confidence sequence [7.0000 pp, 11.0000 pp]");
      expect(text).toContain("P(treated beats holdout)"); // holdoutBayesianLine
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["complete response", {}],
    ["omitted analysis blocks", { sequential: undefined, cuped: undefined, stratified: undefined }]
  ] as const)("shows an empty state when no exposures are recorded yet: %s", async (_, blocks) => {
    const empty = { ...liveStatsResponse, ...blocks, exposures_total: 0, conversions_total: 0, comparisons: [] };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => empty }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Refresh live stats"));
      await flushEffects();
      await flushEffects();

      expect(view.container.textContent).toContain("No exposures recorded yet");
    } finally {
      await view.unmount();
    }
  });

  it("shows the save-first hint when no experiment is saved", async () => {
    useAnalysisStore.setState({ ...useAnalysisStore.getState(), resultsProjectId: null });
    useProjectStore.setState({
      ...useProjectStore.getState(),
      activeProjectId: null,
      activeProject: null,
      selectedHistoryRun: null
    });

    const view = await renderIntoDocument(<LiveStatsSection />);
    try {
      await flushEffects();
      expect(view.container.textContent).toContain("Save this experiment first");
    } finally {
      await view.unmount();
    }
  });
});
