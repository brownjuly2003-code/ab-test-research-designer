import type {
  AdditionalContextSection,
  CalculateRequest,
  DesignRequest,
  DraftFieldValue,
  DraftTransferFile,
  ExperimentInputPayload,
  ExportRequest,
  FullPayload,
  FullPayloadSectionKey,
  HydratableExperimentInput,
  LoadedPayload
} from "./types";
import { LEGACY_RESULTS_LINEAGE_DISCLOSURE } from "./types";
import { supportsCuped } from "./metricCapabilities";

export const browserDraftStorageKey = "ab-test-research-designer:draft:v1";
const draftSchemaVersion = 1;

const configuredApiBase = import.meta.env.VITE_API_BASE_URL?.trim();
const apiBase =
  configuredApiBase && configuredApiBase.length > 0
    ? configuredApiBase.replace(/\/$/, "")
    : import.meta.env.DEV
      ? "http://127.0.0.1:8008"
      : "";

export function apiUrl(path: string): string {
  return `${apiBase}${path}`;
}

export const initialState: FullPayload = {
  project: {
    project_name: "Checkout redesign",
    domain: "e-commerce",
    product_type: "web app",
    platform: "web",
    market: "US",
    project_description: "We want to test a simplified checkout flow."
  },
  hypothesis: {
    change_description: "Reduce checkout from 4 steps to 2",
    target_audience: "new users on web",
    business_problem: "checkout abandonment is high",
    hypothesis_statement: "If we simplify checkout, purchase conversion will increase because the flow becomes easier.",
    what_to_validate: "impact on conversion",
    desired_result: "statistically meaningful uplift"
  },
  setup: {
    experiment_type: "ab",
    randomization_unit: "user",
    traffic_split: "50,50",
    expected_daily_traffic: 12000,
    audience_share_in_test: 0.6,
    variants_count: 2,
    inclusion_criteria: "new users only",
    exclusion_criteria: "internal staff",
    avg_cluster_size: null,
    icc: null
  },
  metrics: {
    primary_metric_name: "purchase_conversion",
    metric_type: "binary",
    baseline_value: 0.042,
    expected_uplift_pct: 8,
    mde_pct: 5,
    alpha: 0.05,
    power: 0.8,
    numerator_metric_name: "",
    denominator_metric_name: "",
    std_dev: "",
    exposure_per_user: "",
    cuped_pre_experiment_std: "",
    cuped_correlation: "",
    cuped_enabled: false,
    planned_test: "z_test",
    equivalence_margin_pct: "",
    secondary_metrics: "add_to_cart_rate",
    guardrail_metrics: [
      {
        name: "Payment error rate",
        metric_type: "binary",
        baseline_rate: 2.4
      },
      {
        name: "Refund value",
        metric_type: "continuous",
        baseline_mean: 18,
        std_dev: 6.5
      }
    ]
  },
  constraints: {
    seasonality_present: true,
    active_campaigns_present: false,
    returning_users_present: true,
    interference_risk: "medium",
    technical_constraints: "legacy event logging",
    legal_or_ethics_constraints: "none",
    known_risks: "tracking quality",
    deadline_pressure: "medium",
    long_test_possible: true,
    n_looks: 1,
    analysis_mode: "frequentist",
    desired_precision: null,
    credibility: 0.95,
    holdout_fraction: null,
    mutually_exclusive_experiments: null
  },
  additional_context: {
    llm_context: "Previous tests showed mixed results. Team worries about event quality and segmentation."
  }
};

export function cloneInitialState(): FullPayload {
  return structuredClone(initialState);
}

type ImportedPayloadLike = {
  project: Partial<LoadedPayload["project"]>;
  hypothesis: Partial<LoadedPayload["hypothesis"]>;
  setup: Partial<LoadedPayload["setup"]>;
  metrics: Partial<LoadedPayload["metrics"]>;
  constraints: Partial<LoadedPayload["constraints"]>;
  additional_context?: Partial<LoadedPayload["additional_context"]>;
};

export function getSectionFieldValue(
  state: FullPayload,
  section: FullPayloadSectionKey,
  key: string
): unknown {
  return Reflect.get(state[section], key);
}

export function setSectionFieldValue(
  state: FullPayload,
  section: FullPayloadSectionKey,
  key: string,
  value: DraftFieldValue
): FullPayload {
  const nextState = structuredClone(state);
  Reflect.set(nextState[section], key, value);

  if (section === "setup" && key === "randomization_unit" && value !== "cluster") {
    // The average cluster size and ICC only size a cluster design; clear them when the unit is not a
    // cluster so a stale value never leaks into a non-cluster plan (mirrors the exposure_per_user reset).
    nextState.setup.avg_cluster_size = null;
    nextState.setup.icc = null;
  }

  if (section === "metrics" && key === "metric_type") {
    // The planned analysis method is metric-type specific (z/Fisher for binary, z/MW/TOST for
    // continuous), so switching the metric type falls back to the default z plan. The per-user
    // exposure only means something for count metrics, so it resets on every metric-type change.
    nextState.metrics.planned_test = "z_test";
    nextState.metrics.equivalence_margin_pct = "";
    nextState.metrics.exposure_per_user = "";
    // Ratio planning still needs a standard deviation, but only continuous metrics use CUPED.
    if (value === "binary" || value === "count") nextState.metrics.std_dev = "";
    if (value !== "continuous") {
      nextState.metrics.cuped_pre_experiment_std = "";
      nextState.metrics.cuped_correlation = "";
      nextState.metrics.cuped_enabled = false;
    }
  }

  return nextState;
}

export function parseTrafficSplit(raw: unknown, { keepInvalidWeights = false } = {}): number[] {
  if (Array.isArray(raw)) {
    return raw.map(Number);
  }

  const weights = String(raw)
    .split(",")
    .map((value) => Number(value.trim()));
  return keepInvalidWeights ? weights : weights.filter((value) => value > 0);
}

export function parseMetricList(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((value) => String(value).trim()).filter((value) => value.length > 0);
  }

  return String(raw ?? "")
    .split(",")
    .map((value) => value.trim())
    .filter((value) => value.length > 0);
}

export function buildApiPayload(state: FullPayload): ExperimentInputPayload {
  const {
    std_dev,
    exposure_per_user,
    cuped_pre_experiment_std,
    cuped_correlation,
    cuped_enabled,
    equivalence_margin_pct,
    secondary_metrics,
    guardrail_metrics,
    ...metrics
  } = state.metrics;
  // Count metrics have no test selector. The API resolves its Poisson plan from null.
  const plannedTest = metrics.metric_type === "count" ? null : metrics.planned_test;
  const useCuped = supportsCuped(metrics) && cuped_enabled;

  return {
    ...state,
    setup: {
      ...state.setup,
      traffic_split: parseTrafficSplit(state.setup.traffic_split)
    },
    metrics: {
      ...metrics,
      planned_test: plannedTest,
      numerator_metric_name: metrics.metric_type === "ratio" ? metrics.numerator_metric_name : "",
      denominator_metric_name: metrics.metric_type === "ratio" ? metrics.denominator_metric_name : "",
      std_dev: std_dev === "" ? null : Number(std_dev),
      // Per-user exposure only sizes count metrics; an empty field means "the user is the exposure
      // unit" (the backend defaults it to 1.0).
      exposure_per_user: metrics.metric_type === "count" && exposure_per_user !== "" ? Number(exposure_per_user) : null,
      // The margin only means something for a TOST equivalence plan; a stale value left over from
      // a previous selection must not leak into the payload.
      equivalence_margin_pct:
        plannedTest === "tost" && equivalence_margin_pct !== ""
          ? Number(equivalence_margin_pct)
          : null,
      cuped_pre_experiment_std:
        useCuped && cuped_pre_experiment_std !== ""
          ? Number(cuped_pre_experiment_std)
          : null,
      cuped_correlation:
        useCuped && cuped_correlation !== ""
          ? Number(cuped_correlation)
          : null,
      secondary_metrics: parseMetricList(secondary_metrics),
      guardrail_metrics: guardrail_metrics.map((guardrail) => {
        const direction = guardrail.direction ?? "increase_is_bad";
        const non_inferiority_margin_pct =
          guardrail.non_inferiority_margin_pct === "" || guardrail.non_inferiority_margin_pct === undefined
            ? undefined
            : Number(guardrail.non_inferiority_margin_pct);
        return guardrail.metric_type === "binary"
          ? {
              name: guardrail.name,
              metric_type: "binary" as const,
              baseline_rate:
                guardrail.baseline_rate === "" || guardrail.baseline_rate === undefined
                  ? undefined
                  : Number(guardrail.baseline_rate),
              direction,
              non_inferiority_margin_pct
            }
          : {
              name: guardrail.name,
              metric_type: guardrail.metric_type,
              baseline_mean:
                guardrail.baseline_mean === "" || guardrail.baseline_mean === undefined
                  ? undefined
                  : Number(guardrail.baseline_mean),
              std_dev:
                guardrail.std_dev === "" || guardrail.std_dev === undefined
                  ? undefined
                  : Number(guardrail.std_dev),
              direction,
              non_inferiority_margin_pct
            };
      })
    }
  };
}

export function buildAnalyzePayload(state: FullPayload): ExperimentInputPayload {
  return buildApiPayload(state);
}

export function buildCalculationPayload(state: FullPayload): CalculateRequest {
  const payload = buildApiPayload(state);

  // Ratio metrics are sized by the delta method (the per-user linearized value is treated as a
  // continuous metric with the supplied std_dev), so they flow through the planner like binary and
  // continuous. `canCompute` requires a positive baseline ratio and std_dev before this runs.
  const metricType = payload.metrics.metric_type;

  return {
    metric_type: metricType,
    baseline_value: payload.metrics.baseline_value,
    std_dev: payload.metrics.std_dev,
    exposure_per_user: payload.metrics.exposure_per_user,
    cuped_pre_experiment_std: payload.metrics.cuped_pre_experiment_std,
    cuped_correlation: payload.metrics.cuped_correlation,
    planned_test: payload.metrics.planned_test,
    equivalence_margin_pct: payload.metrics.equivalence_margin_pct,
    mde_pct: payload.metrics.mde_pct,
    alpha: payload.metrics.alpha,
    power: payload.metrics.power,
    expected_daily_traffic: payload.setup.expected_daily_traffic,
    audience_share_in_test: payload.setup.audience_share_in_test,
    traffic_split: payload.setup.traffic_split,
    variants_count: payload.setup.variants_count,
    randomization_unit: payload.setup.randomization_unit,
    avg_cluster_size: payload.setup.avg_cluster_size,
    icc: payload.setup.icc,
    seasonality_present: payload.constraints.seasonality_present,
    active_campaigns_present: payload.constraints.active_campaigns_present,
    long_test_possible: payload.constraints.long_test_possible,
    n_looks: payload.constraints.n_looks ?? 1,
    analysis_mode: payload.constraints.analysis_mode ?? "frequentist",
    desired_precision: payload.constraints.desired_precision ?? null,
    credibility: payload.constraints.credibility ?? 0.95,
    holdout_fraction: payload.constraints.holdout_fraction ?? null,
    mutually_exclusive_experiments: payload.constraints.mutually_exclusive_experiments ?? null
  };
}

export function buildCalculatePayload(state: FullPayload): CalculateRequest {
  return buildCalculationPayload(state);
}

export function buildDesignPayload(state: FullPayload): DesignRequest {
  return buildApiPayload(state);
}

export function buildExportPayload(result: ExportRequest): ExportRequest {
  return result;
}

export function buildDraftTransferFile(state: FullPayload): DraftTransferFile {
  const payload = buildApiPayload(state);
  const weights = parseTrafficSplit(state.setup.traffic_split, { keepInvalidWeights: true });
  // API normalization drops invalid entries. Preserve unfinished input so a
  // reload or JSON round trip cannot silently turn it into a different plan.
  const setup = weights.every(weight => Number.isInteger(weight) && weight > 0)
    ? payload.setup
    : { ...state.setup };
  return {
    schema_version: draftSchemaVersion,
    payload: { ...payload, setup }
  };
}

// Compare wizard values in the same representation as draft export. API
// normalization alone can make an unfinished edit look like the saved plan.
export function serializeProjectDraft(state: FullPayload): string {
  return JSON.stringify(buildDraftTransferFile(state).payload);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const invalidDraftFormat = "Imported JSON does not match the experiment payload format.";
export const invalidDraftJson = "Draft JSON is invalid.";

function draftNumber(value: unknown): number | "" {
  if (value == null || value === "") return "";
  const numeric = typeof value === "string" && value.trim() ? Number(value) : value;
  if (typeof numeric !== "number" || !Number.isFinite(numeric)) throw new Error(invalidDraftFormat);
  return numeric;
}

function hasPayloadSections(value: unknown): value is ImportedPayloadLike {
  if (!isRecord(value)) {
    return false;
  }

  return ["project", "hypothesis", "setup", "metrics", "constraints"].every(
    (key) => isRecord(value[key])
  );
}

// Normalize a fresh copy of each imported section. Number([0.95]) would pass the
// range check while leaving an array in the request sent to the calculator.
function normalizePlanNumbers<T extends object>(section: T, keys: (keyof T)[]) {
  for (const key of keys) {
    const value = draftNumber(section[key]);
    Reflect.set(section, key, value === "" ? null : value);
  }
}

function isText(value: unknown): value is string {
  return typeof value === "string";
}

// A select or text input can display a stringified array even though the API
// receives the original array. Check these fields before replacing the draft.
function checkImportedFields(payload: ImportedPayloadLike) {
  for (const section of ["project", "hypothesis", "setup", "constraints", "additional_context"] as const) {
    const source: unknown = payload[section];
    if (source == null) continue;
    if (!isRecord(source)) throw new Error(invalidDraftFormat);
    for (const [key, example] of Object.entries(initialState[section])) {
      if (key === "traffic_split" || !(key in source)) continue;
      if ((isText(example) || typeof example === "boolean") && typeof source[key] !== typeof example) {
        throw new Error(invalidDraftFormat);
      }
    }
  }
  const { primary_metric_name, numerator_metric_name, denominator_metric_name, secondary_metrics, guardrail_metrics } = payload.metrics;
  if (primary_metric_name !== undefined && !isText(primary_metric_name)) throw new Error(invalidDraftFormat);
  if (numerator_metric_name != null && !isText(numerator_metric_name)) throw new Error(invalidDraftFormat);
  if (denominator_metric_name != null && !isText(denominator_metric_name)) throw new Error(invalidDraftFormat);
  if (secondary_metrics !== undefined && !isText(secondary_metrics)
    && !(Array.isArray(secondary_metrics) && secondary_metrics.every(isText))) throw new Error(invalidDraftFormat);
  if (guardrail_metrics === undefined) return;
  if (!Array.isArray(guardrail_metrics)) throw new Error(invalidDraftFormat);
  for (const metric of guardrail_metrics) {
    if (isText(metric)) continue; // Legacy drafts store just the metric name.
    if (!isRecord(metric) || ![metric.name, metric.metric_type, metric.direction].every(item => item == null || isText(item))) {
      throw new Error(invalidDraftFormat);
    }
  }
}

function normalizeImportedPayload(payload: ImportedPayloadLike): LoadedPayload {
  const setup: LoadedPayload["setup"] = {
    ...initialState.setup,
    ...payload.setup
  };
  const metrics: LoadedPayload["metrics"] = {
    ...initialState.metrics,
    expected_uplift_pct: null,
    secondary_metrics: [],
    guardrail_metrics: [],
    ...payload.metrics
  };
  const constraints = { ...initialState.constraints, ...payload.constraints };
  normalizePlanNumbers(setup, ["expected_daily_traffic", "audience_share_in_test", "variants_count", "avg_cluster_size", "icc"]);
  normalizePlanNumbers(metrics, ["baseline_value", "expected_uplift_pct", "mde_pct", "alpha", "power"]);
  normalizePlanNumbers(constraints, ["n_looks", "credibility", "desired_precision", "holdout_fraction", "mutually_exclusive_experiments"]);
  if (Array.isArray(setup.traffic_split)) {
    setup.traffic_split = setup.traffic_split.map(draftNumber).join(",");
  } else if (typeof setup.traffic_split !== "string") {
    throw new Error(invalidDraftFormat);
  }

  return {
    project: {
      ...initialState.project,
      ...payload.project
    },
    hypothesis: {
      ...initialState.hypothesis,
      ...payload.hypothesis
    },
    setup,
    metrics,
    constraints,
    additional_context: {
      llm_context: "",
      ...(isRecord(payload.additional_context) ? payload.additional_context : {})
    }
  };
}

export function parseImportedDraft(raw: string): FullPayload {
  let parsed: unknown;

  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error(invalidDraftJson);
  }

  // A newer envelope can still contain every section this version recognizes.
  // Importing it would silently discard its extra data on the next autosave.
  if (isRecord(parsed) && "schema_version" in parsed && parsed.schema_version !== draftSchemaVersion) {
    throw new Error(invalidDraftFormat);
  }
  const directPayload = hasPayloadSections(parsed)
    ? parsed
    : isRecord(parsed) && hasPayloadSections(parsed.payload)
      ? parsed.payload
      : null;

  if (!directPayload) throw new Error(invalidDraftFormat);
  checkImportedFields(directPayload);

  return hydrateLoadedPayload(normalizeImportedPayload(directPayload));
}

export function hydrateLoadedPayload(
  payload: LoadedPayload | HydratableExperimentInput
): FullPayload {
  const observedResults = payload.additional_context?.observed_results;
  const normalizedObservedResults: AdditionalContextSection["observed_results"] =
    observedResults?.request?.metric_type && observedResults.analysis?.metric_type === observedResults.request.metric_type
    ? {
        ...observedResults,
        analysis: {
          ...observedResults.analysis,
          metric_type: observedResults.request.metric_type,
          lineage: LEGACY_RESULTS_LINEAGE_DISCLOSURE
        }
      }
    : undefined;
  const additionalContext: AdditionalContextSection = payload.additional_context
    ? {
        ...payload.additional_context,
        observed_results: normalizedObservedResults
      }
    : { llm_context: "" };
  const cupedPreExperimentStd = draftNumber(payload.metrics.cuped_pre_experiment_std);
  const cupedCorrelation = draftNumber(payload.metrics.cuped_correlation);
  const unit = payload.setup.randomization_unit.trim();

  return {
    ...payload,
    additional_context: additionalContext,
    setup: {
      ...payload.setup,
      randomization_unit: unit,
      avg_cluster_size: unit === "cluster" ? payload.setup.avg_cluster_size : null,
      icc: unit === "cluster" ? payload.setup.icc : null,
      traffic_split: Array.isArray(payload.setup.traffic_split)
        ? payload.setup.traffic_split.join(",")
        : String(payload.setup.traffic_split ?? "")
    },
    metrics: {
      ...payload.metrics,
      std_dev: draftNumber(payload.metrics.std_dev),
      exposure_per_user: draftNumber(payload.metrics.exposure_per_user),
      cuped_pre_experiment_std: cupedPreExperimentStd,
      cuped_correlation: cupedCorrelation,
      cuped_enabled: cupedPreExperimentStd !== "" || cupedCorrelation !== "",
      // There is no method selector for ratio or count. Discard stale choices from other metrics.
      planned_test: payload.metrics.metric_type === "ratio" || payload.metrics.metric_type === "count"
        ? "z_test" : payload.metrics.planned_test ?? "z_test",
      equivalence_margin_pct: draftNumber(payload.metrics.equivalence_margin_pct),
      secondary_metrics: parseMetricList(payload.metrics.secondary_metrics).join(", "),
      guardrail_metrics: Array.isArray(payload.metrics.guardrail_metrics)
        ? payload.metrics.guardrail_metrics.map((guardrail) => {
            if (typeof guardrail === "string") {
              return {
                name: guardrail,
                metric_type: "binary",
                direction: "increase_is_bad",
                non_inferiority_margin_pct: ""
              };
            }

            const direction = guardrail.direction ?? "increase_is_bad";
            const non_inferiority_margin_pct = draftNumber(guardrail.non_inferiority_margin_pct);
            return guardrail.metric_type === "binary"
              ? {
                  name: guardrail.name,
                  metric_type: "binary",
                  baseline_rate: draftNumber(guardrail.baseline_rate),
                  direction,
                  non_inferiority_margin_pct
                }
              : {
                  name: guardrail.name,
                  metric_type: guardrail.metric_type,
                  baseline_mean: draftNumber(guardrail.baseline_mean),
                  std_dev: draftNumber(guardrail.std_dev),
                  direction,
                  non_inferiority_margin_pct
                };
          })
        : []
    }
  };
}
