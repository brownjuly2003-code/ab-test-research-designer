import { describe, expect, it } from "vitest";

import sampleProject from "../fixtures/sample-project.json";

import {
  buildDraftTransferFile,
  buildApiPayload,
  buildCalculationPayload,
  cloneInitialState,
  getReviewSections,
  hydrateLoadedPayload,
  parseImportedDraft,
  parseMetricList,
  parseTrafficSplit,
  sections,
  setSectionFieldValue,
  validateField,
  validateForm,
  validateStep,
  type FullPayload
} from "./experiment";

describe("experiment helpers", () => {
  it("parses traffic split from a comma-separated string", () => {
    expect(parseTrafficSplit("50, 30,20")).toEqual([50, 30, 20]);
  });

  it("parses optional metric lists from comma-separated strings", () => {
    expect(parseMetricList("add_to_cart_rate, refund_rate , ")).toEqual([
      "add_to_cart_rate",
      "refund_rate"
    ]);
  });

  it("builds API payload with parsed traffic split, metric lists, and nullable std dev", () => {
    const state = cloneInitialState();
    state.setup.traffic_split = "60,40";
    state.metrics.std_dev = "";
    state.metrics.secondary_metrics = "add_to_cart_rate, checkout_start_rate";
    state.metrics.guardrail_metrics = [
      {
        name: "Bounce rate",
        metric_type: "binary",
        baseline_rate: 40
      }
    ];

    const payload = buildApiPayload(state);

    expect(payload.setup.traffic_split).toEqual([60, 40]);
    expect(payload.metrics.std_dev).toBeNull();
    expect(payload.metrics.secondary_metrics).toEqual(["add_to_cart_rate", "checkout_start_rate"]);
    expect(payload.metrics.guardrail_metrics).toEqual([
      {
        name: "Bounce rate",
        metric_type: "binary",
        baseline_rate: 40,
        direction: "increase_is_bad"
      }
    ]);
  });

  it("builds calculation payload from the normalized state", () => {
    const state = cloneInitialState();
    state.setup.traffic_split = "70,30";

    const payload = buildCalculationPayload(state);

    expect(payload.traffic_split).toEqual([70, 30]);
    expect(payload.metric_type).toBe("binary");
    expect(payload.long_test_possible).toBe(true);
  });

  it("forwards the randomization unit into the calculation payload so the live preview can warn on cluster designs", () => {
    const state = cloneInitialState();
    state.setup.randomization_unit = "cluster";

    const payload = buildCalculationPayload(state);

    expect(payload.randomization_unit).toBe("cluster");
  });

  it("forwards the cluster size and ICC into the calculation payload for a cluster design", () => {
    const state = cloneInitialState();
    state.setup.randomization_unit = "cluster";
    state.setup.avg_cluster_size = 100;
    state.setup.icc = 0.02;

    const payload = buildCalculationPayload(state);

    expect(payload.avg_cluster_size).toBe(100);
    expect(payload.icc).toBe(0.02);
  });

  it("clears the cluster size and ICC when the randomization unit is no longer a cluster", () => {
    let state = cloneInitialState();
    state.setup.randomization_unit = "cluster";
    state.setup.avg_cluster_size = 100;
    state.setup.icc = 0.02;

    state = setSectionFieldValue(state, "setup", "randomization_unit", "user");

    expect(state.setup.avg_cluster_size).toBeNull();
    expect(state.setup.icc).toBeNull();
  });

  it("shows the cluster size and ICC fields only for a cluster randomization unit", () => {
    const setupSection = sections.find((section) => section.section === "setup");
    const clusterFields = (setupSection?.fields ?? []).filter(
      (field) => field.key === "avg_cluster_size" || field.key === "icc"
    );
    expect(clusterFields).toHaveLength(2);

    const clusterState = cloneInitialState();
    clusterState.setup.randomization_unit = "cluster";
    const userState = cloneInitialState();
    userState.setup.randomization_unit = "user";

    for (const field of clusterFields) {
      expect(field.visibleWhen?.(clusterState)).toBe(true);
      expect(field.visibleWhen?.(userState)).toBe(false);
    }
  });

  it("drops inactive cluster fields on import and pinpoints both invalid values on a cluster design", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.setup, { avg_cluster_size: -1, icc: 2 });
    const draft = parseImportedDraft(JSON.stringify(raw));
    expect.soft(validateForm(draft)).toEqual([]);
    expect.soft(buildApiPayload(draft).setup).toMatchObject({ avg_cluster_size: null, icc: null });
    expect.soft(buildCalculationPayload(draft)).toMatchObject({ avg_cluster_size: null, icc: null });
    raw.setup.randomization_unit = "cluster";
    const cluster = parseImportedDraft(JSON.stringify(raw));
    expect.soft(validateField(cluster, "setup", "avg_cluster_size")).toBe("Average cluster size must be at least 1.");
    expect.soft(validateField(cluster, "setup", "icc")).toBe("ICC must be between 0 and 1, inclusive.");
  });

  it("keeps a cluster design intact when an imported unit has surrounding spaces", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.setup, { randomization_unit: " cluster ", avg_cluster_size: 12, icc: 0.08 });
    const draft = parseImportedDraft(JSON.stringify(raw));
    const cluster = { randomization_unit: "cluster", avg_cluster_size: 12, icc: 0.08 };
    expect.soft(draft.setup).toMatchObject(cluster);
    expect.soft(buildApiPayload(draft).setup).toMatchObject(cluster);
    expect.soft(buildCalculationPayload(draft)).toMatchObject(cluster);
    const review = getReviewSections(draft).find(section => section.section === "setup");
    expect(review?.items.find(item => item.key === "avg_cluster_size")?.value).toBe("12");
  });

  it("defaults holdout and mutual-exclusion to null in the calculation payload", () => {
    const payload = buildCalculationPayload(cloneInitialState());

    expect(payload.holdout_fraction).toBeNull();
    expect(payload.mutually_exclusive_experiments).toBeNull();
  });

  it("forwards holdout fraction and mutually exclusive experiments when set", () => {
    const state = cloneInitialState();
    state.constraints.holdout_fraction = 0.1;
    state.constraints.mutually_exclusive_experiments = 3;

    const payload = buildCalculationPayload(state);

    expect(payload.holdout_fraction).toBe(0.1);
    expect(payload.mutually_exclusive_experiments).toBe(3);
  });

  it("accepts an empty holdout / mutual-exclusion as valid", () => {
    expect(validateForm(cloneInitialState())).not.toContain("Holdout fraction must be between 0 and 1.");
  });

  it("flags an out-of-range holdout fraction and a sub-1 experiment count", () => {
    const state = cloneInitialState();
    state.constraints.holdout_fraction = 1;
    state.constraints.mutually_exclusive_experiments = 0;

    const issues = validateForm(state);

    expect(issues).toContain("Holdout fraction must be between 0 and 1.");
    expect(issues).toContain("Mutually exclusive experiments must be an integer of at least 1.");
  });

  it("includes CUPED fields in API and calculation payloads only when the UI toggle is enabled", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "continuous";
    state.metrics.baseline_value = 45;
    state.metrics.std_dev = 12;
    state.metrics.cuped_pre_experiment_std = 11.8;
    state.metrics.cuped_correlation = 0.5;
    state.metrics.cuped_enabled = true;

    const payload = buildApiPayload(state);
    const calculationPayload = buildCalculationPayload(state);

    expect(payload.metrics.cuped_pre_experiment_std).toBe(11.8);
    expect(payload.metrics.cuped_correlation).toBe(0.5);
    expect("cuped_enabled" in payload.metrics).toBe(false);
    expect(calculationPayload.cuped_pre_experiment_std).toBe(11.8);
    expect(calculationPayload.cuped_correlation).toBe(0.5);
  });

  it("defaults the planned test to z_test in both payloads", () => {
    const payload = buildApiPayload(cloneInitialState());
    const calculationPayload = buildCalculationPayload(cloneInitialState());

    expect(payload.metrics.planned_test).toBe("z_test");
    expect(payload.metrics.equivalence_margin_pct).toBeNull();
    expect(calculationPayload.planned_test).toBe("z_test");
    expect(calculationPayload.equivalence_margin_pct).toBeNull();
  });

  it("lets the API resolve the Poisson plan for count metrics after selection and re-import", () => {
    const count = setSectionFieldValue(cloneInitialState(), "metrics", "metric_type", "count");
    count.metrics.exposure_per_user = 1.5;
    const file = buildDraftTransferFile(count);
    const restored = parseImportedDraft(JSON.stringify(file));

    for (const draft of [count, restored]) {
      expect.soft(buildApiPayload(draft).metrics).toMatchObject({
        metric_type: "count", planned_test: null, exposure_per_user: 1.5
      });
      expect.soft(buildCalculationPayload(draft).planned_test).toBeNull();
    }
    expect(file.payload.metrics.planned_test).toBeNull();
    const binary = setSectionFieldValue(restored, "metrics", "metric_type", "binary");
    expect(buildApiPayload(binary).metrics.planned_test).toBe("z_test");
  });

  it.each(["tost", "mann_whitney"] as const)("keeps CUPED inputs out of a %s plan until z-test is selected again", (method) => {
    const draft = cloneInitialState();
    Object.assign(draft.metrics, {
      metric_type: "continuous", baseline_value: 100, std_dev: 20, equivalence_margin_pct: 2,
      cuped_enabled: true, cuped_pre_experiment_std: 15, cuped_correlation: ""
    });
    const alternative = setSectionFieldValue(draft, "metrics", "planned_test", method);
    expect.soft(validateStep("metrics", alternative)).toEqual([]);
    for (const payload of [buildApiPayload(alternative).metrics, buildCalculationPayload(alternative)]) {
      expect.soft(payload).toMatchObject({
        planned_test: method, cuped_pre_experiment_std: null, cuped_correlation: null
      });
    }
    const restored = setSectionFieldValue(alternative, "metrics", "planned_test", "z_test");
    expect(validateField(restored, "metrics", "cuped_correlation")).toBe("CUPED correlation must be between -1 and 1.");
    restored.metrics.cuped_correlation = 0;
    expect(buildCalculationPayload(restored)).toMatchObject({ cuped_pre_experiment_std: 15, cuped_correlation: 0 });
  });

  it("carries the equivalence margin only for a TOST plan", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "continuous";
    state.metrics.baseline_value = 100;
    state.metrics.std_dev = 20;
    state.metrics.planned_test = "tost";
    state.metrics.equivalence_margin_pct = 2;

    const tostPayload = buildCalculationPayload(state);
    expect(tostPayload.planned_test).toBe("tost");
    expect(tostPayload.equivalence_margin_pct).toBe(2);

    // A stale margin left over from a previous TOST selection must not leak into the payload.
    state.metrics.planned_test = "mann_whitney";
    const rankPayload = buildCalculationPayload(state);
    expect(rankPayload.planned_test).toBe("mann_whitney");
    expect(rankPayload.equivalence_margin_pct).toBeNull();
  });

  it("resets the planned test when the metric type changes", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "continuous";
    state.metrics.planned_test = "mann_whitney";
    state.metrics.equivalence_margin_pct = 2;

    const next = setSectionFieldValue(state, "metrics", "metric_type", "binary");

    expect(next.metrics.planned_test).toBe("z_test");
    expect(next.metrics.equivalence_margin_pct).toBe("");
  });

  it("hydrates legacy payloads without a planned test to the z_test default", () => {
    // The bundled sample project predates planned_test, so importing it exercises the legacy path.
    const hydrated = parseImportedDraft(JSON.stringify(sampleProject));

    expect(hydrated.metrics.planned_test).toBe("z_test");
    expect(hydrated.metrics.equivalence_margin_pct).toBe("");
  });

  it("builds a normalized draft transfer file", () => {
    const state = cloneInitialState();
    state.setup.traffic_split = "60,40";

    const draft = buildDraftTransferFile(state);

    expect(draft.schema_version).toBe(1);
    expect(draft.payload.setup.traffic_split).toEqual([60, 40]);
  });

  it("hydrates a saved payload back into wizard-friendly string fields", () => {
    const state = cloneInitialState();
    const normalized = buildApiPayload(state);

    const hydrated = hydrateLoadedPayload(normalized);

    expect(hydrated.setup.traffic_split).toBe("50,50");
    expect(hydrated.metrics.std_dev).toBe("");
    expect(hydrated.metrics.secondary_metrics).toBe("add_to_cart_rate");
    expect(hydrated.metrics.guardrail_metrics).toEqual([
      {
        name: "Payment error rate",
        metric_type: "binary",
        baseline_rate: 2.4,
        direction: "increase_is_bad",
        non_inferiority_margin_pct: ""
      },
      {
        name: "Refund value",
        metric_type: "continuous",
        baseline_mean: 18,
        std_dev: 6.5,
        direction: "increase_is_bad",
        non_inferiority_margin_pct: ""
      }
    ]);
  });

  it("hydrates legacy observed results without lineage as fail-closed partial", () => {
    const normalized = buildApiPayload(cloneInitialState());
    normalized.additional_context.observed_results = {
      request: {
        metric_type: "binary",
        binary: {
          control_conversions: 100,
          control_users: 1000,
          treatment_conversions: 120,
          treatment_users: 1000
        }
      },
      analysis: {
        metric_type: "binary",
        observed_effect: 2,
        observed_effect_relative: 20,
        control_rate: 10,
        treatment_rate: 12,
        ci_lower: -0.8,
        ci_upper: 4.8,
        ci_level: 0.95,
        p_value: 0.16,
        test_statistic: 1.4,
        is_significant: false,
        power_achieved: 0.29,
        verdict: "Not statistically significant",
        interpretation: "Legacy result"
      }
    };

    const hydrated = hydrateLoadedPayload(normalized);

    expect(hydrated.additional_context.observed_results?.analysis.lineage).toEqual({
      status: "partial",
      origin: "legacy_results",
      is_verifiable_evidence: false,
      available_references: [],
      missing_references: ["protocol", "metric", "query", "source", "runner"]
    });
  });

  it("hydrates persisted CUPED values back into wizard-friendly state and enables the toggle", () => {
    const state: Parameters<typeof buildApiPayload>[0] = {
      ...cloneInitialState(),
      metrics: {
        ...cloneInitialState().metrics,
        metric_type: "continuous",
        baseline_value: 45,
        std_dev: 12,
        cuped_pre_experiment_std: 11.8,
        cuped_correlation: 0.5,
        cuped_enabled: true
      }
    };
    const normalized = buildApiPayload(state);

    const hydrated = hydrateLoadedPayload(normalized);

    expect(hydrated.metrics.cuped_pre_experiment_std).toBe(11.8);
    expect(hydrated.metrics.cuped_correlation).toBe(0.5);
    expect(hydrated.metrics.cuped_enabled).toBe(true);
  });

  it("parses imported draft wrappers and restores wizard-friendly fields", () => {
    const imported = parseImportedDraft(
      JSON.stringify({
        schema_version: 1,
        payload: buildDraftTransferFile(cloneInitialState()).payload
      })
    );

    expect(imported.setup.traffic_split).toBe("50,50");
    expect(imported.metrics.secondary_metrics).toBe("add_to_cart_rate");
  });

  it("keeps unversioned draft wrappers readable and rejects unsupported versions", () => {
    const { payload } = buildDraftTransferFile(cloneInitialState());
    expect(parseImportedDraft(JSON.stringify({ payload })).setup.traffic_split).toBe("50,50");
    expect(() => parseImportedDraft(JSON.stringify({ schema_version: 2, payload }))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it("does not coerce missing imported CUPED fields to zero", () => {
    const imported = parseImportedDraft(JSON.stringify(sampleProject));
    const payload = buildApiPayload(imported);

    expect(imported.metrics.cuped_enabled).toBe(false);
    expect(imported.metrics.cuped_pre_experiment_std).toBe("");
    expect(imported.metrics.cuped_correlation).toBe("");
    expect(payload.metrics.cuped_pre_experiment_std).toBeNull();
    expect(payload.metrics.cuped_correlation).toBeNull();
  });

  it.each([true, false])("keeps omitted optional data out of an imported draft (wrapper: %s)", (wrapped) => {
    const raw = { ...buildApiPayload(cloneInitialState()), additional_context: undefined };
    delete raw.metrics.guardrail_metrics;
    delete raw.metrics.secondary_metrics;
    delete raw.metrics.expected_uplift_pct;
    const imported = parseImportedDraft(JSON.stringify(wrapped ? { schema_version: 1, payload: raw } : raw));
    expect(validateForm(imported)).toEqual([]);
    expect(buildApiPayload(imported)).toMatchObject({
      metrics: { guardrail_metrics: [], secondary_metrics: [], expected_uplift_pct: null },
      additional_context: { llm_context: "" }
    });
  });

  it.each([
    { guardrails: null }, { guardrails: {} }, { guardrails: [null] }, { guardrails: [[]] },
    { guardrails: [{ name: ["Refunds"], metric_type: "binary", baseline_rate: 2 }] },
    { guardrails: [{ name: "Refunds", metric_type: ["binary"], baseline_rate: 2 }] },
    { guardrails: [{ name: "Refunds", metric_type: "binary", baseline_rate: 2, direction: {} }] },
    { guardrails: [{ name: "Refunds", metric_type: "continuous", baseline_mean: [], std_dev: 1 }] },
    { guardrails: [{ name: "Refunds", metric_type: "continuous", baseline_mean: 0, std_dev: true }] },
    { guardrails: [{ name: "Errors", metric_type: "binary", baseline_rate: [5] }] },
    { guardrails: [{ name: "Errors", metric_type: "binary", baseline_rate: 5, non_inferiority_margin_pct: " " }] }
  ])("rejects malformed imported guardrail data $guardrails", ({ guardrails }) => {
    const payload = { ...sampleProject, metrics: { ...sampleProject.metrics, guardrail_metrics: guardrails } };
    expect(() => parseImportedDraft(JSON.stringify(payload))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it.each([
    { key: "std_dev", value: [2] },
    { key: "cuped_correlation", value: [] },
    { key: "cuped_pre_experiment_std", value: true },
    { key: "exposure_per_user", value: [1] },
    { key: "equivalence_margin_pct", value: " " }
  ])("does not turn a malformed $key into a number on import", ({ key, value }) => {
    const payload = { ...sampleProject, metrics: { ...sampleProject.metrics, [key]: value } };
    expect(() => parseImportedDraft(JSON.stringify(payload))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it("keeps legacy guardrail names editable and preserves numeric strings and zeroes", () => {
    const guardrails = ["Legacy", { name: "Refunds", metric_type: "continuous",
      baseline_mean: 0, std_dev: "1.25", non_inferiority_margin_pct: "0" }];
    const draft = parseImportedDraft(JSON.stringify({
      ...sampleProject, metrics: { ...sampleProject.metrics, guardrail_metrics: guardrails }
    }));
    expect(draft.metrics.guardrail_metrics).toMatchObject([
      { name: "Legacy", metric_type: "binary" },
      { name: "Refunds", metric_type: "continuous", baseline_mean: 0, std_dev: 1.25, non_inferiority_margin_pct: 0 }
    ]);
    expect(validateForm(draft)).toEqual(["Binary guardrails require a baseline % between 0 and 100."]);
  });

  it.each([
    ["project", "project_name", ["Checkout"]],
    ["hypothesis", "change_description", {}],
    ["setup", "inclusion_criteria", ["new users"]],
    ["metrics", "primary_metric_name", { name: "orders" }],
    ["metrics", "numerator_metric_name", ["orders"]],
    ["metrics", "denominator_metric_name", false],
    ["metrics", "secondary_metrics", ["refunds", { name: "orders" }]],
    ["metrics", "secondary_metrics", [["orders"]]],
    ["metrics", "secondary_metrics", null],
    ["metrics", "secondary_metrics", 42],
    ["constraints", "long_test_possible", [false]],
    ["constraints", "known_risks", true],
    ["additional_context", "llm_context", {}]
  ] as const)("rejects imported data that would be silently converted in %s.%s", (section, key, value) => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw[section]!, { [key]: value });
    expect(() => parseImportedDraft(JSON.stringify({ payload: raw }))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it("preserves optional event names and legacy secondary metric lists on import", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.metrics, {
      numerator_metric_name: null, denominator_metric_name: null, secondary_metrics: " orders, refunds "
    });
    const draft = parseImportedDraft(JSON.stringify(raw));
    expect(validateForm(draft)).toEqual([]);
    expect(buildApiPayload(draft).metrics.secondary_metrics).toEqual(["orders", "refunds"]);
  });

  it.each([
    ["metrics", "baseline_value", [0.04]],
    ["metrics", "expected_uplift_pct", {}],
    ["metrics", "mde_pct", true],
    ["metrics", "alpha", [0.05]],
    ["metrics", "power", [0.8]],
    ["constraints", "credibility", [0.95]],
    ["constraints", "desired_precision", [1]],
    ["constraints", "holdout_fraction", []],
    ["constraints", "mutually_exclusive_experiments", true],
    ["constraints", "n_looks", [6]],
    ["setup", "expected_daily_traffic", [12000]],
    ["setup", "audience_share_in_test", true],
    ["setup", "variants_count", [2]],
    ["setup", "avg_cluster_size", [4]],
    ["setup", "icc", []],
    ["setup", "traffic_split", [[50], 50]],
    ["setup", "traffic_split", [true, 1]],
    ["setup", "randomization_unit", ["cluster"]]
  ] as const)("rejects malformed imported planning fields %s.%s", (section, key, value) => {
    const raw = buildApiPayload(cloneInitialState());
    raw.setup.randomization_unit = "cluster";
    Object.assign(raw[section], { [key]: value });
    expect(() => parseImportedDraft(JSON.stringify({ payload: raw }))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it("normalizes numeric planning strings before preview, review and submission", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.setup, { randomization_unit: "cluster", avg_cluster_size: "4", icc: "0", traffic_split: ["1", "2"] });
    Object.assign(raw.metrics, { alpha: "0.04", power: "0.9", expected_uplift_pct: "0" });
    Object.assign(raw.constraints, { credibility: "0.95", n_looks: "6", holdout_fraction: "0" });
    const draft = parseImportedDraft(JSON.stringify(raw));
    expect.soft(validateForm(draft)).toEqual([]);
    expect.soft(buildCalculationPayload(draft)).toMatchObject({
      avg_cluster_size: 4, icc: 0, traffic_split: [1, 2],
      alpha: 0.04, power: 0.9, n_looks: 6, credibility: 0.95, holdout_fraction: 0
    });
    expect(buildApiPayload(draft).metrics.expected_uplift_pct).toBe(0);
  });

  it("rejects malformed imported draft json", () => {
    expect(() => parseImportedDraft("{bad json")).toThrow("Draft JSON is invalid.");
    expect(() => parseImportedDraft(JSON.stringify({ nope: true }))).toThrow(
      "Imported JSON does not match the experiment payload format."
    );
  });

  it("includes the final analysis in the sequential look count on review", () => {
    const draft = cloneInitialState();
    draft.constraints.n_looks = 6;
    const constraints = getReviewSections(draft).find(section => section.section === "constraints");
    expect(constraints?.items.find(item => item.key === "n_looks")?.value).toBe("6");
  });

  it("builds review sections with formatted values and required constraint fields", () => {
    const sections = getReviewSections(cloneInitialState());
    const constraints = sections.find((section) => section.title === "Constraints");
    const metrics = sections.find((section) => section.title === "Metrics");

    expect(constraints?.items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "Seasonality present", value: "Yes" }),
        expect.objectContaining({ label: "Legal / ethics constraints", value: "none" }),
        expect.objectContaining({ label: "Deadline pressure", value: "Medium" })
      ])
    );
    expect(metrics?.items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          label: "Guardrail metrics",
          value: expect.stringContaining("Payment error rate")
        })
      ])
    );
  });

  it("returns validation errors for mismatched variants and missing std dev", () => {
    const state = cloneInitialState();
    state.setup.traffic_split = "50,50";
    state.setup.variants_count = 3;
    state.metrics.metric_type = "continuous";
    state.metrics.std_dev = "";

    const errors = validateForm(state);

    expect(errors).toContain("Traffic split length must match variants count.");
    expect(errors).toContain("Continuous metrics require a positive std dev.");
  });

  it("validates a single field against the current form state", () => {
    const state = cloneInitialState();
    state.metrics.baseline_value = -5;

    expect(validateField(state, "metrics", "baseline_value")).toBe(
      "Binary baseline value must be between 0 and 1."
    );
    expect(validateField(state, "project", "domain")).toBeNull();
  });

  it.each([
    {
      metricType: "ratio",
      fields: {
        baseline_value: "Ratio baseline value must be greater than 0.",
        std_dev: "Ratio metrics require a positive std dev.",
        numerator_metric_name: "Enter a numerator metric name of up to 100 characters.",
        denominator_metric_name: "Enter a denominator metric name of up to 100 characters."
      }
    },
    {
      metricType: "count",
      fields: {
        baseline_value: "Count baseline value must be greater than 0.",
        exposure_per_user: "Exposure per user must be greater than 0."
      }
    },
    {
      metricType: "unsupported",
      fields: { metric_type: "Metric type must be binary, continuous, ratio, or count." }
    }
  ])("assigns $metricType validation errors to the metrics step and their fields", ({ metricType, fields }) => {
    const state = cloneInitialState();
    state.metrics.metric_type = metricType as FullPayload["metrics"]["metric_type"];
    state.metrics.baseline_value = 0;
    state.metrics.std_dev = 0;
    state.metrics.exposure_per_user = 0;

    expect(validateForm(state)).toEqual(Object.values(fields));
    expect.soft(validateStep("metrics", state)).toEqual(Object.values(fields));
    expect(validateStep("constraints", state)).toEqual([]);
    for (const [field, issue] of Object.entries(fields)) {
      expect.soft(validateField(state, "metrics", field)).toBe(issue);
    }
  });

  it("uses the only available ratio method when importing a stale TOST selection", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.metrics, {
      metric_type: "ratio", std_dev: 1, numerator_metric_name: "clicks", denominator_metric_name: "views",
      planned_test: "tost", equivalence_margin_pct: 2
    });
    const draft = parseImportedDraft(JSON.stringify(raw));
    expect.soft(draft.metrics.planned_test).toBe("z_test");
    expect.soft(validateForm(draft)).toEqual([]);
    expect.soft(buildApiPayload(draft).metrics).toMatchObject({ planned_test: "z_test", equivalence_margin_pct: null });
    expect(buildCalculationPayload(draft)).toMatchObject({ planned_test: "z_test", equivalence_margin_pct: null });
  });

  it("requires distinct ratio event names within the API character limit", () => {
    const state = cloneInitialState();
    const fields = ["numerator_metric_name", "denominator_metric_name"] as const;
    Object.assign(state.metrics, {
      metric_type: "ratio", std_dev: 1, numerator_metric_name: "clicks", denominator_metric_name: "clicks"
    });
    const duplicate = "Use different metrics for the numerator and denominator.";
    expect.soft(validateStep("review", state)).toEqual([duplicate]);
    for (const field of fields) expect.soft(validateField(state, "metrics", field)).toBe(duplicate);

    state.metrics.numerator_metric_name = " ";
    state.metrics.denominator_metric_name = "x".repeat(101);
    expect.soft(validateStep("metrics", state)).toHaveLength(2);
    const other = setSectionFieldValue(state, "metrics", "metric_type", "binary");
    expect.soft(buildApiPayload(other).metrics.denominator_metric_name).toBeFalsy();
    expect.soft(validateForm(other)).toEqual([]);
    state.metrics.numerator_metric_name = "clicks";
    state.metrics.denominator_metric_name = "📊".repeat(100);
    expect(validateForm(state)).toEqual([]);
    expect(buildApiPayload(state).metrics.denominator_metric_name).toBe(state.metrics.denominator_metric_name);
  });

  it.each([
    [0, "non_inferiority_margin_pct", -0.1, "Guardrail tolerance must be zero or positive."],
    [1, "non_inferiority_margin_pct", Infinity, "Guardrail tolerance must be zero or positive."],
    [1, "baseline_mean", -Infinity, "Continuous guardrails require baseline mean and positive std dev."],
    [1, "std_dev", Infinity, "Continuous guardrails require baseline mean and positive std dev."],
    [0, "name", "x".repeat(101), "Guardrail names cannot exceed 100 characters."],
    [0, "direction", "invalid", "Choose which direction signals harm for the guardrail."]
  ] as const)("rejects invalid guardrail %i %s before submission", (index, key, value, issue) => {
    const draft = cloneInitialState();
    Object.assign(draft.metrics.guardrail_metrics[index], { [key]: value });
    expect.soft(validateStep("metrics", draft)).toEqual([issue]);
    expect.soft(validateStep("review", draft)).toEqual([issue]);
    expect(validateField(draft, "metrics", "guardrail_metrics")).toBe(issue);
  });

  it("keeps an imported guardrail with an unsupported type invalid until corrected", () => {
    const raw = buildApiPayload(cloneInitialState());
    Object.assign(raw.metrics.guardrail_metrics![1], { metric_type: "ratio" });
    const draft = parseImportedDraft(JSON.stringify(raw));
    const review = getReviewSections(draft).find(section => section.section === "metrics");
    const guardrails = review?.items.find(item => item.key === "guardrail_metrics")?.value;
    expect(guardrails).toContain("Refund value (ratio)");
    expect(guardrails).not.toContain("Refund value (continuous");
    expect(validateStep("metrics", draft)).toEqual(["Guardrail metric type must be either binary or continuous."]);
    Object.assign(draft.metrics.guardrail_metrics[1], {
      metric_type: "continuous", name: "📊".repeat(100), baseline_mean: -2, non_inferiority_margin_pct: 0
    });
    expect(validateForm(draft)).toEqual([]);
    expect(buildApiPayload(draft).metrics.guardrail_metrics?.[1]).toMatchObject({
      name: "📊".repeat(100), baseline_mean: -2, non_inferiority_margin_pct: 0
    });
  });

  it("rejects a ratio guardrail without marking the ratio primary metric invalid", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "ratio";
    state.metrics.std_dev = 1;
    state.metrics.numerator_metric_name = "clicks";
    state.metrics.denominator_metric_name = "views";
    const guardrail = state.metrics.guardrail_metrics![0];
    guardrail.metric_type = "ratio" as typeof guardrail.metric_type;
    const issue = "Guardrail metric type must be either binary or continuous.";

    expect(validateStep("metrics", state)).toEqual([issue]);
    expect(validateField(state, "metrics", "guardrail_metrics")).toBe(issue);
    expect(validateField(state, "metrics", "metric_type")).toBeNull();
  });

  it("requires positive whole numbers for expected daily traffic and split weights", () => {
    const state = cloneInitialState();
    state.setup.expected_daily_traffic = 12000.5;
    state.setup.traffic_split = "50.5,49.5";

    const dailyTrafficIssue = "Expected daily traffic must be a positive whole number.";
    const trafficSplitIssue = "Traffic split must contain at least two positive whole-number weights.";
    expect(validateForm(state)).toEqual([trafficSplitIssue, dailyTrafficIssue]);
    expect(validateField(state, "setup", "expected_daily_traffic")).toBe(dailyTrafficIssue);
    expect(validateField(state, "setup", "traffic_split")).toBe(trafficSplitIssue);

    state.setup.expected_daily_traffic = 12001;
    state.setup.traffic_split = " 51 , 49 ";
    expect(validateForm(state)).toEqual([]);

    state.setup.expected_daily_traffic = 1;
    state.setup.traffic_split = "1,2";
    expect(validateForm(state)).toEqual([]);
  });

  it.each(["50,-1,50", "50,0,50", "50,abc,50", "50,,50", "50,50,"])(
    "flags invalid split weights in %s before API normalization",
    (raw) => {
      const state = cloneInitialState();
      state.setup.traffic_split = raw;

      expect(parseTrafficSplit(raw)).toEqual([50, 50]);
      expect(validateField(state, "setup", "traffic_split")).toBe(
        "Traffic split must contain at least two positive whole-number weights."
      );
    }
  );

  it.each(["50,-1,50", "50,0,50", "50,abc,50", "50,,50", "50,50,", "50,Infinity,50", ""])(
    "preserves unfinished traffic split %s through draft export and import",
    (raw) => {
      const state = cloneInitialState();
      state.setup.traffic_split = raw;
      const restored = parseImportedDraft(JSON.stringify(buildDraftTransferFile(state)));
      expect(restored.setup.traffic_split).toBe(raw);
      expect(validateField(restored, "setup", "traffic_split")).toBeTruthy();
    }
  );

  it("accepts the default initial state as valid", () => {
    expect(validateForm(cloneInitialState())).toEqual([]);
  });

  it("plans a count / rate metric end to end through the calculation payload", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "count";
    state.metrics.baseline_value = 0.3;
    state.metrics.exposure_per_user = 2;

    const payload = buildCalculationPayload(state);

    expect(payload.metric_type).toBe("count");
    expect(payload.baseline_value).toBe(0.3);
    expect(payload.exposure_per_user).toBe(2);
    // Count has no explicit planned test; the service resolves it to the Poisson rate plan.
    expect(payload.std_dev).toBeNull();
  });

  it("treats an empty exposure per user as the user-is-the-exposure-unit default", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "count";
    state.metrics.baseline_value = 0.3;
    state.metrics.exposure_per_user = "";

    expect(buildApiPayload(state).metrics.exposure_per_user).toBeNull();
    expect(validateForm(state)).toEqual([]);
  });

  it("clears std dev and CUPED when switching to a count metric", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "continuous";
    state.metrics.std_dev = 12.5;
    state.metrics.cuped_enabled = true;
    state.metrics.cuped_pre_experiment_std = 11;

    const next = setSectionFieldValue(state, "metrics", "metric_type", "count");

    expect(next.metrics.std_dev).toBe("");
    expect(next.metrics.cuped_enabled).toBe(false);
    expect(next.metrics.planned_test).toBe("z_test");
  });

  it("keeps the linearized std dev and drops hidden CUPED settings when switching to ratio", () => {
    const state = cloneInitialState();
    Object.assign(state.metrics, {
      metric_type: "continuous", std_dev: 0.27, cuped_enabled: true, cuped_pre_experiment_std: -1, cuped_correlation: 0.5
    });
    const next = setSectionFieldValue(state, "metrics", "metric_type", "ratio");
    expect.soft(next.metrics.cuped_enabled).toBe(false);
    expect(buildCalculationPayload(next)).toMatchObject({
      metric_type: "ratio", std_dev: 0.27, cuped_pre_experiment_std: null, cuped_correlation: null
    });
  });

  it("ignores hidden count and CUPED parameters in an imported ratio draft", () => {
    const draft = parseImportedDraft(JSON.stringify({
      ...sampleProject,
      metrics: {
        ...sampleProject.metrics, metric_type: "ratio", std_dev: 0.2,
        numerator_metric_name: "clicks", denominator_metric_name: "views",
        exposure_per_user: -1, cuped_pre_experiment_std: -2, cuped_correlation: 2
      }
    }));
    expect(validateStep("review", draft)).toEqual([]);
    expect(buildApiPayload(draft).metrics).toMatchObject({
      exposure_per_user: null, cuped_pre_experiment_std: null, cuped_correlation: null
    });
  });

  it("rejects a non-positive count baseline and a non-positive exposure", () => {
    const state = cloneInitialState();
    state.metrics.metric_type = "count";
    state.metrics.baseline_value = 0;
    state.metrics.exposure_per_user = -1;

    const errors = validateForm(state);

    expect(errors).toContain("Count baseline value must be greater than 0.");
    expect(errors).toContain("Exposure per user must be greater than 0.");
  });
});
