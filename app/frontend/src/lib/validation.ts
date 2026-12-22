import type { FullPayload, FullPayloadSectionKey, GuardrailMetricDraft, WizardStepKey } from "./types";
import { plannedTestOptions } from "./field-config";
import { requiresStdDevForPlanning, supportsCuped } from "./metricCapabilities";
import { invalidDraftFormat, invalidDraftJson, parseTrafficSplit } from "./payload";

// Validation returns English diagnostics to existing callers. The same keys select
// localized messages in the wizard and its review step.
export const validationMessages = {
  invalidDraftFormat,
  invalidDraftJson,
  projectNameRequired: "Project name is required.",
  changeDescriptionRequired: "Change description is required.",
  trafficSplitPositive: "Traffic split must contain at least two positive whole-number weights.",
  trafficSplitLength: "Traffic split length must match variants count.",
  expectedDailyTrafficPositive: "Expected daily traffic must be a positive whole number.",
  audienceShareRange: "Audience share in test must be between 0 and 1.",
  variantsCountRange: "Variants count must be an integer between 2 and 10.",
  clusterSizeMin: "Average cluster size must be at least 1.",
  iccRange: "ICC must be between 0 and 1, inclusive.",
  mutuallyExclusiveMax: "No more than 100 experiments can be mutually exclusive.",
  primaryMetricRequired: "Primary metric name is required.",
  binaryBaselineRange: "Binary baseline value must be between 0 and 1.",
  continuousBaselinePositive: "Continuous baseline value must be greater than 0.",
  ratioBaselinePositive: "Ratio baseline value must be greater than 0.",
  countBaselinePositive: "Count baseline value must be greater than 0.",
  exposurePerUserPositive: "Exposure per user must be greater than 0.",
  tostMarginPositive: "Enter a positive equivalence margin for TOST.",
  plannedTestMismatch: "Choose a planned analysis supported by this metric.",
  mdePositive: "MDE % must be greater than 0.",
  alphaRange: "Alpha must be between 0 and 1.",
  powerRange: "Power must be between 0 and 1.",
  continuousStdPositive: "Continuous metrics require a positive std dev.",
  ratioStdPositive: "Ratio metrics require a positive std dev.",
  numeratorName: "Enter a numerator metric name of up to 100 characters.",
  denominatorName: "Enter a denominator metric name of up to 100 characters.",
  distinctRatioMetrics: "Use different metrics for the numerator and denominator.",
  cupedStdPositive: "CUPED pre-experiment std dev must be positive.",
  cupedCorrelationRange: "CUPED correlation must be between -1 and 1.",
  desiredPrecisionPositive: "Desired precision must be greater than 0.",
  analysisMode: "Choose a frequentist or Bayesian analysis.",
  lookCount: "Choose 1 to 20 analyses, including the final analysis.",
  sequentialAlpha: "Sequential analysis requires alpha of at least 0.0001 per comparison.",
  sequentialPowerMax: "Sequential analysis supports power up to 0.999999.",
  sequentialPowerMin: "Power must exceed half the per-comparison alpha for sequential analysis.",
  credibilityRange: "Credibility must be between 0.5 and 1.",
  holdoutFractionRange: "Holdout fraction must be between 0 and 1.",
  mutuallyExclusiveMin: "Mutually exclusive experiments must be an integer of at least 1.",
  guardrailsMax: "Guardrail metrics cannot exceed 3 items.",
  guardrailNameRequired: "Guardrail metric names are required.",
  guardrailNameLength: "Guardrail names cannot exceed 100 characters.",
  guardrailMargin: "Guardrail tolerance must be zero or positive.",
  guardrailDirection: "Choose which direction signals harm for the guardrail.",
  guardrailBinaryBaselineRange: "Binary guardrails require a baseline % between 0 and 100.",
  guardrailContinuousFields: "Continuous guardrails require baseline mean and positive std dev.",
  guardrailMetricType: "Guardrail metric type must be either binary or continuous.",
  primaryMetricType: "Metric type must be binary, continuous, ratio, or count.",
  metricType: "Metric type must be either binary or continuous."
};
const messages = validationMessages;

function readString<T extends object, K extends keyof T>(section: T, key: K): string {
  return String(section[key] ?? "").trim();
}

function readNumber<T extends object, K extends keyof T>(section: T, key: K): number {
  const value = section[key];
  return typeof value === "number" ? value : Number(value);
}

export function isPositiveInteger(value: number): boolean {
  return Number.isInteger(value) && value > 0;
}

export function isSupportedVariantCount(value: number): boolean {
  return Number.isInteger(value) && value >= 2 && value <= 10;
}

// Older projects can store more looks than the sequential sizing service supports.
export const maxSequentialLooks = 20;

// Both modes submit these settings, including any optional precision left in the draft.
export function planningParameterIssues(state: FullPayload): string[] {
  const issues: string[] = [];
  const { analysis_mode: mode = "frequentist", n_looks: looks = 1 } = state.constraints;
  if (mode !== "frequentist" && mode !== "bayesian") issues.push(messages.analysisMode);
  if (!isPositiveInteger(looks) || looks > maxSequentialLooks) issues.push(messages.lookCount);
  const alpha = readNumber(state.metrics, "alpha");
  const power = readNumber(state.metrics, "power");
  const credibility = state.constraints.credibility === undefined ? 0.95 : readNumber(state.constraints, "credibility");
  const precision = Number(state.constraints.desired_precision);
  if (!(alpha > 0 && alpha < 1)) issues.push(messages.alphaRange);
  if (!(power > 0 && power < 1)) issues.push(messages.powerRange);
  // CalculationRequest checks the sequential sizing limits after Bonferroni adjustment.
  const variants = readNumber(state.setup, "variants_count");
  if (looks > 1 && isSupportedVariantCount(variants) && alpha > 0 && alpha < 1) {
    const perComparison = alpha / (variants - 1);
    if (perComparison < 0.0001) issues.push(messages.sequentialAlpha);
    if (power > 0.999999 && power < 1) issues.push(messages.sequentialPowerMax);
    if (power > 0 && power <= perComparison / 2) issues.push(messages.sequentialPowerMin);
  }
  if (!(credibility > 0.5 && credibility < 1)) issues.push(messages.credibilityRange);
  const checkPrecision = mode === "bayesian" || state.constraints.desired_precision != null;
  if (checkPrecision && !(Number.isFinite(precision) && precision > 0)) {
    issues.push(messages.desiredPrecisionPositive);
  }
  return issues;
}

function isPositive(value: number): boolean {
  return Number.isFinite(value) && value > 0;
}

// Preview and submission use the same numeric inputs. Event names are only
// required when saving or analyzing a ratio project.
export function metricPlanningIssues(metrics: FullPayload["metrics"]): string[] {
  const issues: string[] = [];
  const type = metrics.metric_type;
  const baseline = Number(metrics.baseline_value);
  if ((type === "binary" || type === "continuous") &&
      !plannedTestOptions[type].some(option => option.value === metrics.planned_test)) {
    issues.push(messages.plannedTestMismatch);
  }
  if (!isPositive(Number(metrics.mde_pct))) issues.push(messages.mdePositive);
  if (type === "binary") {
    if (!(baseline > 0 && baseline < 1)) issues.push(messages.binaryBaselineRange);
  } else if (type === "continuous" || type === "ratio") {
    if (!isPositive(baseline)) {
      issues.push(type === "continuous" ? messages.continuousBaselinePositive : messages.ratioBaselinePositive);
    }
    if (requiresStdDevForPlanning(type) && !isPositive(Number(metrics.std_dev))) {
      issues.push(type === "continuous" ? messages.continuousStdPositive : messages.ratioStdPositive);
    }
    if (type === "continuous" && metrics.planned_test === "tost" && !isPositive(Number(metrics.equivalence_margin_pct))) {
      issues.push(messages.tostMarginPositive);
    }
    if (supportsCuped(metrics) && metrics.cuped_enabled) {
      if (!isPositive(Number(metrics.cuped_pre_experiment_std))) {
        issues.push(messages.cupedStdPositive);
      }
      const correlation = metrics.cuped_correlation;
      if (correlation === "" || correlation == null || !(correlation > -1 && correlation < 1)) {
        issues.push(messages.cupedCorrelationRange);
      }
    }
  } else if (type === "count") {
    if (!isPositive(baseline)) issues.push(messages.countBaselinePositive);
    const exposure = metrics.exposure_per_user;
    if (exposure !== "" && exposure != null && !isPositive(Number(exposure))) {
      issues.push(messages.exposurePerUserPositive);
    }
  } else {
    issues.push(messages.primaryMetricType);
  }
  return issues;
}

const fieldIssueLookup: Record<string, string[]> = {
  "project.project_name": [messages.projectNameRequired],
  "hypothesis.change_description": [messages.changeDescriptionRequired],
  "setup.traffic_split": [
    messages.trafficSplitPositive,
    messages.trafficSplitLength
  ],
  "setup.expected_daily_traffic": [messages.expectedDailyTrafficPositive],
  "setup.audience_share_in_test": [messages.audienceShareRange],
  "setup.variants_count": [messages.variantsCountRange],
  "setup.avg_cluster_size": [messages.clusterSizeMin],
  "setup.icc": [messages.iccRange],
  "metrics.primary_metric_name": [messages.primaryMetricRequired],
  "metrics.metric_type": [messages.primaryMetricType],
  "metrics.baseline_value": [
    messages.binaryBaselineRange,
    messages.continuousBaselinePositive,
    messages.ratioBaselinePositive,
    messages.countBaselinePositive
  ],
  "metrics.exposure_per_user": [messages.exposurePerUserPositive],
  "metrics.planned_test": [messages.plannedTestMismatch],
  "metrics.equivalence_margin_pct": [messages.tostMarginPositive],
  "metrics.numerator_metric_name": [messages.numeratorName, messages.distinctRatioMetrics],
  "metrics.denominator_metric_name": [messages.denominatorName, messages.distinctRatioMetrics],
  "metrics.mde_pct": [messages.mdePositive],
  "metrics.alpha": [messages.alphaRange, messages.sequentialAlpha],
  "metrics.power": [messages.powerRange, messages.sequentialPowerMin, messages.sequentialPowerMax],
  "metrics.std_dev": [
    messages.continuousStdPositive,
    messages.ratioStdPositive
  ],
  "metrics.cuped_pre_experiment_std": [messages.cupedStdPositive],
  "metrics.cuped_correlation": [messages.cupedCorrelationRange],
  "constraints.analysis_mode": [messages.analysisMode],
  "constraints.n_looks": [messages.lookCount],
  "constraints.desired_precision": [messages.desiredPrecisionPositive],
  "constraints.credibility": [messages.credibilityRange],
  "constraints.holdout_fraction": [messages.holdoutFractionRange],
  "constraints.mutually_exclusive_experiments": [
    messages.mutuallyExclusiveMin,
    messages.mutuallyExclusiveMax
  ],
  "metrics.guardrail_metrics": [
    messages.guardrailsMax,
    messages.guardrailNameRequired,
    messages.guardrailNameLength,
    messages.guardrailMargin,
    messages.guardrailDirection,
    messages.guardrailBinaryBaselineRange,
    messages.guardrailContinuousFields,
    messages.guardrailMetricType
  ]
};

const stepSections: WizardStepKey[] = [
  "project",
  "hypothesis",
  "setup",
  "metrics",
  "constraints",
  "review"
];

function resolveStepKey(step: number | WizardStepKey): WizardStepKey {
  if (typeof step === "number") {
    return stepSections[step] ?? "review";
  }

  return step;
}

function fieldStep(field: string): string {
  if (field === "metrics.alpha" || field === "metrics.power" || field.startsWith("additional_context.")) {
    return "constraints";
  }
  return field.split(".")[0];
}

export function trafficPlanningIssues(state: FullPayload): string[] {
  const issues: string[] = [];
  const trafficSplit = parseTrafficSplit(state.setup.traffic_split, { keepInvalidWeights: true });
  const variantsCount = readNumber(state.setup, "variants_count");
  const expectedDailyTraffic = readNumber(state.setup, "expected_daily_traffic");
  const audienceShareInTest = readNumber(state.setup, "audience_share_in_test");
  const holdoutFractionRaw = state.constraints.holdout_fraction;
  const holdoutFraction =
    holdoutFractionRaw === null || holdoutFractionRaw === undefined || (holdoutFractionRaw as unknown) === ""
      ? null
      : Number(holdoutFractionRaw);
  const mutuallyExclusiveRaw = state.constraints.mutually_exclusive_experiments;
  const mutuallyExclusive =
    mutuallyExclusiveRaw === null || mutuallyExclusiveRaw === undefined || (mutuallyExclusiveRaw as unknown) === ""
      ? null
      : Number(mutuallyExclusiveRaw);
  const { avg_cluster_size, icc } = state.setup;
  if (state.setup.randomization_unit === "cluster") {
    if (avg_cluster_size != null && !(Number.isFinite(avg_cluster_size) && avg_cluster_size >= 1)) {
      issues.push(messages.clusterSizeMin);
    }
    if (icc != null && !(icc >= 0 && icc <= 1)) {
      issues.push(messages.iccRange);
    }
  }
  if (!isSupportedVariantCount(variantsCount)) {
    issues.push(messages.variantsCountRange);
  }
  if (trafficSplit.length < 2 || !trafficSplit.every(isPositiveInteger)) {
    issues.push(messages.trafficSplitPositive);
  } else if (Number.isInteger(variantsCount) && trafficSplit.length !== variantsCount) {
    issues.push(messages.trafficSplitLength);
  }
  if (!isPositiveInteger(expectedDailyTraffic)) {
    issues.push(messages.expectedDailyTrafficPositive);
  }
  if (!(audienceShareInTest > 0 && audienceShareInTest <= 1)) {
    issues.push(messages.audienceShareRange);
  }
  if (holdoutFraction !== null && !(holdoutFraction >= 0 && holdoutFraction < 1)) {
    issues.push(messages.holdoutFractionRange);
  }
  if (mutuallyExclusive !== null && !(Number.isInteger(mutuallyExclusive) && mutuallyExclusive >= 1)) {
    issues.push(messages.mutuallyExclusiveMin);
  } else if (mutuallyExclusive !== null && mutuallyExclusive > 100) {
    issues.push(messages.mutuallyExclusiveMax);
  }
  return issues;
}

export function guardrailFieldIssues(metric: GuardrailMetricDraft) {
  const errors: Partial<Record<keyof GuardrailMetricDraft, string>> = {};
  if (typeof metric.name !== "string" || !metric.name.trim()) {
    errors.name = messages.guardrailNameRequired;
  } else if ([...metric.name].length > 100) {
    errors.name = messages.guardrailNameLength;
  }
  const margin = metric.non_inferiority_margin_pct;
  if (margin != null && margin !== "" && (!Number.isFinite(margin) || margin < 0)) {
    errors.non_inferiority_margin_pct = messages.guardrailMargin;
  }
  if (metric.direction != null && metric.direction !== "increase_is_bad" && metric.direction !== "decrease_is_bad") {
    errors.direction = messages.guardrailDirection;
  }
  if (metric.metric_type === "binary") {
    const rate = Number(metric.baseline_rate);
    if (!(rate > 0 && rate < 100)) errors.baseline_rate = messages.guardrailBinaryBaselineRange;
  } else if (metric.metric_type === "continuous") {
    if (!Number.isFinite(metric.baseline_mean)) errors.baseline_mean = messages.guardrailContinuousFields;
    if (!isPositive(Number(metric.std_dev))) errors.std_dev = messages.guardrailContinuousFields;
  } else {
    errors.metric_type = messages.guardrailMetricType;
  }
  return errors;
}

export function validateForm(state: FullPayload): string[] {
  const issues: string[] = [];
  const guardrailMetrics = state.metrics.guardrail_metrics ?? [];
  if (!readString(state.project, "project_name")) {
    issues.push(messages.projectNameRequired);
  }
  if (!readString(state.hypothesis, "change_description")) {
    issues.push(messages.changeDescriptionRequired);
  }
  if (!readString(state.metrics, "primary_metric_name")) {
    issues.push(messages.primaryMetricRequired);
  }
  issues.push(...trafficPlanningIssues(state), ...planningParameterIssues(state), ...metricPlanningIssues(state.metrics));

  if (state.metrics.metric_type === "ratio") {
    // The API limits each event name to 100 Unicode code points, not UTF-16 units.
    const { numerator_metric_name: numerator, denominator_metric_name: denominator } = state.metrics;
    const validName = (name: unknown) => typeof name === "string" && name.trim() !== "" && [...name].length <= 100;
    const validNumerator = validName(numerator);
    const validDenominator = validName(denominator);
    if (!validNumerator) issues.push(messages.numeratorName);
    if (!validDenominator) issues.push(messages.denominatorName);
    if (validNumerator && validDenominator && numerator === denominator) issues.push(messages.distinctRatioMetrics);
  }

  if (guardrailMetrics.length > 3) {
    issues.push(messages.guardrailsMax);
  }

  issues.push(...new Set(guardrailMetrics.flatMap(metric => Object.values(guardrailFieldIssues(metric)))));

  return issues;
}

export function validateStep(step: number | WizardStepKey, draft: FullPayload): string[] {
  const stepKey = resolveStepKey(step);
  const issues = validateForm(draft);

  if (stepKey === "review") {
    return issues;
  }

  return issues.filter((issue) =>
    Object.entries(fieldIssueLookup).some(
      ([field, patterns]) => fieldStep(field) === stepKey && patterns.includes(issue)
    )
  );
}

export function isStepValid(step: number | WizardStepKey, draft: FullPayload): boolean {
  return validateStep(step, draft).length === 0;
}

export function getFieldValidationMessage(
  section: FullPayloadSectionKey,
  key: string,
  issues: string[]
): string | null {
  const patterns = fieldIssueLookup[`${String(section)}.${key}`];
  if (!patterns) {
    return null;
  }

  return issues.find((issue) => patterns.includes(issue)) ?? null;
}

export function validateField(
  state: FullPayload,
  section: FullPayloadSectionKey,
  key: string
): string | null {
  return getFieldValidationMessage(section, key, validateForm(state));
}
