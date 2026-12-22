import type {
  BanditSimulationRequest, BanditSimulationResponse,
  CategoricalResultsRequest, CategoricalResultsResponse, ExperimentAssignmentResponse, MultipleTestingRequest, MultipleTestingResponse,
  OmnibusResultsRequest, OmnibusResultsResponse,
  PairedResultsRequest, PairedResultsResponse, SrmCheckRequest, SrmCheckResponse, SurvivalArm, SurvivalResultsRequest, SurvivalResultsResponse
} from "../../lib/generated/api-contract";
import { isPlanningMetricType } from "../../lib/metricCapabilities";
import { LEGACY_RESULTS_LINEAGE_DISCLOSURE, type ResultsAnalysisResponse } from "../../lib/types";

type Fields = Record<string, unknown>;

function isRecord(value: unknown): value is Fields {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasOptionalNumbers(fields: Fields, keys: string[]): boolean {
  return keys.every((key) => fields[key] == null || Number.isFinite(fields[key]));
}

function isInUnitInterval(value: unknown): value is number {
  return typeof value === "number" && value >= 0 && value <= 1;
}

function isOptionalProbability(value: unknown): boolean {
  return value == null || isInUnitInterval(value);
}

function isOptionalOpenProbability(value: unknown): boolean {
  return value == null || (typeof value === "number" && value > 0 && value < 1);
}

function hasLegacyLineage(value: unknown): boolean {
  if (value === undefined) return true;
  const expected = LEGACY_RESULTS_LINEAGE_DISCLOSURE;
  return isRecord(value) && value.status === expected.status && value.origin === expected.origin
    && value.is_verifiable_evidence === false
    && Array.isArray(value.available_references) && value.available_references.length === 0
    && Array.isArray(value.missing_references) && value.missing_references.length === expected.missing_references.length
    && value.missing_references.every((ref, index) => ref === expected.missing_references[index]);
}

export function isResultsAnalysis<Metric extends ResultsAnalysisResponse["metric_type"]>(
  value: unknown, requestedMetric: Metric
): value is ResultsAnalysisResponse & { metric_type: Metric } {
  if (!isRecord(value) || value.metric_type !== requestedMetric
    || !Number.isFinite(value.observed_effect) || !isInUnitInterval(value.ci_level)
    || !(value.observed_effect_relative === null || Number.isFinite(value.observed_effect_relative))
    || typeof value.verdict !== "string" || typeof value.interpretation !== "string"
    || (value.effect_size_label != null && typeof value.effect_size_label !== "string")
    || !hasOptionalNumbers(value, ["control_rate", "treatment_rate", "effect_size", "effect_size_ci_lower", "effect_size_ci_upper"])
    || !hasLegacyLineage(value.lineage)) return false;

  const { ci_lower, ci_upper, p_value, test_statistic, power_achieved, is_significant } = value;
  // Yuen–Welch can return a measured difference even when none of the inferential statistics exist.
  if (requestedMetric === "trimmed_t" && is_significant === null) {
    return [ci_lower, ci_upper, p_value, test_statistic, power_achieved].every(field => field === null);
  }
  return typeof is_significant === "boolean" && [ci_lower, ci_upper, test_statistic].every(Number.isFinite)
    && isInUnitInterval(p_value) && isInUnitInterval(power_achieved);
}

function isIntegerAtLeast(value: unknown, minimum: number): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= minimum;
}

export type AssignmentResult = Pick<ExperimentAssignmentResponse,
  "experiment_id" | "user_id" | "variation_index" | "in_experiment" | "hash" | "sticky" | "targeting_excluded" | "namespace_excluded"
>;

export function isAssignmentResult(value: unknown, experimentId: string | null, userId: string): value is AssignmentResult {
  if (!experimentId || !isRecord(value) || value.experiment_id !== experimentId || value.user_id !== userId
    || typeof value.in_experiment !== "boolean" || !isOptionalProbability(value.hash)
    || ![value.sticky, value.targeting_excluded, value.namespace_excluded].every(flag => flag === undefined || typeof flag === "boolean")) return false;
  if (value.in_experiment) {
    return !value.targeting_excluded && !value.namespace_excluded && isIntegerAtLeast(value.variation_index, 0)
      && (value.sticky === true || (isIntegerAtLeast(value.num_variations, 1) && value.variation_index < value.num_variations));
  }
  const reasons = [value.targeting_excluded, value.namespace_excluded, value.sticky];
  return value.variation_index === -1 && reasons.filter(Boolean).length <= 1;
}

export function isCategoricalAnalysis(
  value: unknown, requestedTest: NonNullable<CategoricalResultsRequest["test_type"]>
): value is CategoricalResultsResponse {
  return isRecord(value) && value.test_type === requestedTest
    && isIntegerAtLeast(value.num_rows, 2) && isIntegerAtLeast(value.num_cols, 2)
    && value.degrees_of_freedom === (value.num_rows - 1) * (value.num_cols - 1)
    && isIntegerAtLeast(value.n_total, 1)
    && [value.chi_square, value.min_expected_count].every(n => typeof n === "number" && Number.isFinite(n) && n >= 0)
    && isInUnitInterval(value.p_value) && isInUnitInterval(value.cramers_v)
    && typeof value.is_significant === "boolean" && typeof value.low_expected_warning === "boolean"
    && typeof value.verdict === "string" && typeof value.interpretation === "string";
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function isOmnibusAnalysis(value: unknown, request: OmnibusResultsRequest): value is OmnibusResultsResponse {
  const { groups, test_type } = request;
  const total = groups.reduce((sum, group) => sum + group.length, 0);
  if (!isRecord(value) || value.test_type !== test_type || value.num_groups !== groups.length || value.n_total !== total
    || value.df_numerator !== groups.length - 1 || !isFiniteNumber(value.test_statistic) || value.test_statistic < 0
    || !isInUnitInterval(value.p_value) || !isInUnitInterval(value.effect_size) || typeof value.effect_size_label !== "string"
    || typeof value.is_significant !== "boolean" || typeof value.verdict !== "string" || typeof value.interpretation !== "string"
    || !Array.isArray(value.group_summaries) || value.group_summaries.length !== groups.length) return false;

  const isWelch = test_type === "welch_anova";
  const denominator = value.df_denominator;
  const validDenominator = isWelch ? isFiniteNumber(denominator) && denominator > 0 : denominator == null;
  if (!validDenominator) return false;
  return value.group_summaries.every((summary: unknown, index) => {
    if (!isRecord(summary) || summary.n !== groups[index].length) return false;
    if (isWelch) {
      return isFiniteNumber(summary.mean) && isFiniteNumber(summary.std) && summary.std >= 0
        && summary.median == null && summary.mean_rank == null;
    }
    return isFiniteNumber(summary.median) && isFiniteNumber(summary.mean_rank) && summary.mean_rank >= 1
      && summary.mean_rank <= total && summary.mean == null && summary.std == null;
  });
}

function isNonnegativeNumber(value: unknown): value is number {
  return isFiniteNumber(value) && value >= 0;
}

export function isBanditSimulation(value: unknown, request: BanditSimulationRequest): value is BanditSimulationResponse {
  const { arm_rates, horizon } = request;
  const bestIndex = arm_rates.indexOf(Math.max(...arm_rates));
  if (!isRecord(value) || value.horizon !== horizon || !isIntegerAtLeast(value.num_simulations, 1)
    || (request.num_simulations !== undefined && value.num_simulations !== request.num_simulations)
    || value.best_arm_index !== bestIndex || !isInUnitInterval(value.probability_best_arm)
    || !Array.isArray(value.arm_allocation) || value.arm_allocation.length !== arm_rates.length
    || !value.arm_allocation.every(isInUnitInterval) || value.best_arm_allocation !== value.arm_allocation[bestIndex]
    || Math.abs(value.arm_allocation.reduce((sum, share) => sum + share, 0) - 1) > 1e-9
    || !Array.isArray(value.regret_curve) || value.regret_curve[0]?.step !== 1) return false;

  let step = 0;
  let banditRegret = 0;
  let uniformRegret = 0;
  for (const point of value.regret_curve) {
    if (!isRecord(point) || !isIntegerAtLeast(point.step, step + 1) || point.step > horizon
      || !isNonnegativeNumber(point.bandit_cumulative_regret) || point.bandit_cumulative_regret < banditRegret
      || !isNonnegativeNumber(point.uniform_cumulative_regret) || point.uniform_cumulative_regret < uniformRegret) return false;
    step = point.step;
    banditRegret = point.bandit_cumulative_regret;
    uniformRegret = point.uniform_cumulative_regret;
  }
  return step === horizon && value.final_bandit_regret === banditRegret && value.final_uniform_regret === uniformRegret;
}

// Older releases returned adjusted p-values and cutoffs rounded to six decimal places.
function legacyMultipleTestingTolerance(value: number): number {
  return value === Number(value.toFixed(6)) ? 0.5e-6 + Number.EPSILON : 0;
}

export function isMultipleTestingResult(value: unknown, request: Required<MultipleTestingRequest>): value is MultipleTestingResponse {
  if (!isRecord(value) || value.method !== request.method || value.level !== request.level
    || value.num_tests !== request.metrics.length || !isInUnitInterval(value.critical_value)
    || !Array.isArray(value.results) || value.results.length !== request.metrics.length) return false;

  let rejected = 0;
  let largestRejected = 0;
  let smallestRetained = Infinity;
  for (const [index, metric] of request.metrics.entries()) {
    const row: unknown = value.results[index];
    if (!isRecord(row) || row.label !== metric.label || row.p_value !== metric.p_value
      || !isInUnitInterval(row.adjusted_p_value) || typeof row.rejected !== "boolean") return false;
    const tolerance = legacyMultipleTestingTolerance(row.adjusted_p_value);
    if (metric.p_value - row.adjusted_p_value > tolerance) return false;
    if (row.rejected !== (row.adjusted_p_value <= request.level)
      && (tolerance === 0 || Math.abs(row.adjusted_p_value - request.level) > tolerance)) return false;
    if (row.rejected) {
      rejected++;
      largestRejected = Math.max(largestRejected, metric.p_value);
    } else {
      smallestRetained = Math.min(smallestRetained, metric.p_value);
    }
  }
  return value.num_rejected === rejected && value.threshold_rank === rejected
    && (rejected === 0 ? value.critical_value === 0
      : largestRejected < smallestRetained && Math.abs(value.critical_value - largestRejected) <= legacyMultipleTestingTolerance(value.critical_value));
}

export const SRM_THRESHOLD = 0.001;

export function isSrmCheckResult(value: unknown, request: SrmCheckRequest): value is SrmCheckResponse {
  if (!isRecord(value) || !isNonnegativeNumber(value.chi_square) || !isInUnitInterval(value.p_value)
    || typeof value.is_srm !== "boolean" || typeof value.verdict !== "string") return false;
  // Legacy responses could round p to the threshold after deciding.
  if (value.p_value !== SRM_THRESHOLD && value.is_srm !== (value.p_value < SRM_THRESHOLD)) return false;

  const { observed_counts, expected_counts } = value;
  if (!Array.isArray(observed_counts) || observed_counts.length !== request.observed_counts.length
    || !observed_counts.every((count, index) => count === request.observed_counts[index])
    || !Array.isArray(expected_counts) || expected_counts.length !== request.expected_fractions.length
    || !expected_counts.every(isNonnegativeNumber)) return false;

  const total = request.observed_counts.reduce((sum, count) => sum + count, 0);
  const fractionTotal = request.expected_fractions.reduce((sum, fraction) => sum + fraction, 0);
  const legacyTolerance = expected_counts.every(count => count === Number(count.toFixed(1))) ? 0.05 : 0;
  return expected_counts.every((count, index) => {
    const expected = (request.expected_fractions[index] / fractionTotal) * total;
    const roundingTolerance = Number.EPSILON * expected * observed_counts.length * 2;
    return Math.abs(count - expected) <= roundingTolerance + legacyTolerance;
  });
}

function matchesSurvivalCurve(curve: unknown, arm: SurvivalArm): boolean {
  if (!Array.isArray(curve)) return false;
  const countsByTime = new Map<number, { subjects: number; events: number }>();
  arm.durations.forEach((time, index) => {
    const counts = countsByTime.get(time) ?? { subjects: 0, events: 0 };
    counts.subjects++;
    if (arm.events_observed[index]) counts.events++;
    countsByTime.set(time, counts);
  });

  let atRisk = arm.durations.length;
  let pointIndex = 0;
  let previousSurvival = 1;
  for (const [time, counts] of Array.from(countsByTime).sort(([a], [b]) => a - b)) {
    if (counts.events > 0) {
      const point: unknown = curve[pointIndex++];
      if (!isRecord(point) || point.time !== time || point.at_risk !== atRisk || point.n_events !== counts.events
        || !isInUnitInterval(point.survival) || point.survival > previousSurvival || !isNonnegativeNumber(point.std_error)
        || !isInUnitInterval(point.ci_lower) || point.ci_lower > point.survival
        || !isInUnitInterval(point.ci_upper) || point.ci_upper < point.survival) return false;
      previousSurvival = point.survival;
    }
    // Subjects censored at this time still belong to the risk set for this step.
    atRisk -= counts.subjects;
  }
  return pointIndex === curve.length;
}

function matchesSurvivalMethod(value: Fields, request: SurvivalResultsRequest): boolean {
  const method = request.test_type ?? "log_rank";
  const legacyLogRank = value.test_type === undefined && method === "log_rank" && !request.additional_arms?.length;
  if (value.test_type !== method && !legacyLogRank) return false;
  if (method === "fleming_harrington") {
    if (value.fh_rho !== (request.fh_rho ?? 1) || value.fh_gamma !== (request.fh_gamma ?? 0)) return false;
  } else if (value.fh_rho != null || value.fh_gamma != null) return false;

  const { hazard_ratio, hazard_ratio_ci_lower, hazard_ratio_ci_upper, log_hazard_ratio, log_hazard_ratio_se } = value;
  if (method === "cox") {
    // Older API responses may contain positive estimates or bounds rounded to zero.
    return isNonnegativeNumber(hazard_ratio) && isNonnegativeNumber(hazard_ratio_ci_lower)
      && isFiniteNumber(hazard_ratio_ci_upper) && hazard_ratio_ci_lower <= hazard_ratio && hazard_ratio <= hazard_ratio_ci_upper
      && isFiniteNumber(log_hazard_ratio) && isNonnegativeNumber(log_hazard_ratio_se);
  }
  return [hazard_ratio, hazard_ratio_ci_lower, hazard_ratio_ci_upper, log_hazard_ratio, log_hazard_ratio_se]
    .every(field => field == null);
}

export function isSurvivalAnalysis(value: unknown, request: SurvivalResultsRequest): value is SurvivalResultsResponse {
  const arms = [request.control_arm, request.treatment_arm, ...(request.additional_arms ?? [])];
  if (!isRecord(value) || !matchesSurvivalMethod(value, request) || value.degrees_of_freedom !== arms.length - 1
    || !isNonnegativeNumber(value.chi_square) || (value.chi_square_unrounded != null && !isNonnegativeNumber(value.chi_square_unrounded))
    || !isInUnitInterval(value.p_value) || typeof value.is_significant !== "boolean"
    || typeof value.verdict !== "string" || typeof value.interpretation !== "string") return false;

  const { arm_summaries = [], additional_arm_curves = [] } = value;
  if (!Array.isArray(additional_arm_curves) || additional_arm_curves.length !== arms.length - 2
    || !Array.isArray(arm_summaries)) return false;
  const useFlatSummaries = arms.length === 2 && arm_summaries.length === 0;
  if (!useFlatSummaries && arm_summaries.length !== arms.length) return false;
  const curves = [value.control_curve, value.treatment_curve, ...additional_arm_curves];
  const primary = [
    { n: value.n_control, observed: value.observed_control, expected: value.expected_control },
    { n: value.n_treatment, observed: value.observed_treatment, expected: value.expected_treatment }
  ];
  return arms.every((arm, index) => {
    const flat = primary[index];
    const summary: unknown = useFlatSummaries ? flat : arm_summaries[index];
    return isRecord(summary) && summary.n === arm.durations.length
      && summary.observed === arm.events_observed.reduce((count, event) => count + Number(event), 0)
      && isNonnegativeNumber(summary.expected)
      && (!flat || (summary.n === flat.n && summary.observed === flat.observed && summary.expected === flat.expected))
      && matchesSurvivalCurve(curves[index], arm);
  });
}

export function isPairedAnalysis(
  value: unknown, requestedTest: PairedResultsRequest["test_type"]
): value is PairedResultsResponse {
  if (!isRecord(value) || value.test_type !== requestedTest || !isIntegerAtLeast(value.n_pairs, 2)
    || !isFiniteNumber(value.effect) || typeof value.effect_label !== "string" || !isFiniteNumber(value.test_statistic)
    || !isFiniteNumber(value.ci_lower) || !isFiniteNumber(value.ci_upper) || value.ci_lower > value.ci_upper
    || !isInUnitInterval(value.ci_level) || !isInUnitInterval(value.p_value)
    || typeof value.is_significant !== "boolean"
    || typeof value.verdict !== "string" || typeof value.interpretation !== "string") return false;

  const { effect_size, effect_size_label, n_zero_differences, n_discordant, discordant_positive, discordant_negative } = value;
  if ((effect_size != null || effect_size_label != null) && typeof effect_size_label !== "string") return false;
  if (requestedTest === "mcnemar") {
    return (value.method === "exact" || value.method === "chi_square") && n_zero_differences == null
      && isIntegerAtLeast(discordant_positive, 0) && isIntegerAtLeast(discordant_negative, 0)
      && n_discordant === discordant_positive + discordant_negative && n_discordant <= value.n_pairs
      && (discordant_negative === 0 ? effect_size == null : isFiniteNumber(effect_size) && effect_size >= 0);
  }
  if (!isFiniteNumber(effect_size) || value.method != null
    || n_discordant != null || discordant_positive != null || discordant_negative != null) return false;
  if (requestedTest === "wilcoxon") {
    // The signed-rank test needs at least two non-zero differences.
    return Math.abs(effect_size) <= 1 && isIntegerAtLeast(n_zero_differences, 0) && n_zero_differences <= value.n_pairs - 2;
  }
  return n_zero_differences == null;
}

function hasDecisionReasons(value: unknown): value is Fields[] | undefined {
  if (value === undefined) return true;
  return Array.isArray(value) && value.every((reason) => {
    if (!isRecord(reason) || typeof reason.code !== "string") return false;
    const params = reason.params;
    return params === undefined || (isRecord(params) && isOptionalProbability(params.probability)
      && isOptionalProbability(params.probability_threshold)
      && isOptionalProbability(params.information_fraction)
      && (params.arm == null || isIntegerAtLeast(params.arm, 1))
      && (params.floor == null || isIntegerAtLeast(params.floor, 1))
      && (params.metric == null || typeof params.metric === "string")
      && (reason.code !== "guardrail_breach" || params.arms == null || (Array.isArray(params.arms)
        && params.arms.every(arm => isIntegerAtLeast(arm, 1))))
      && hasOptionalNumbers(params, ["effect_relative", "effect_absolute", "p_value", "mwe", "ci_lower", "ci_upper"]));
  });
}

function hasDecisionPolicy(policy: unknown): boolean {
  if (policy == null) return true;
  if (!isRecord(policy)) return false;
  const { version, metric_type, mwe_source, require_practical_evidence, minimum_worthwhile_effect } = policy;
  // Earlier reports can omit policy fields. An enabled gate needs a usable threshold.
  return (version === undefined || typeof version === "string")
    && (mwe_source === undefined || typeof mwe_source === "string")
    && (metric_type == null || (typeof metric_type === "string" && isPlanningMetricType(metric_type)))
    && isOptionalOpenProbability(policy.planned_power)
    && (require_practical_evidence === undefined || typeof require_practical_evidence === "boolean")
    && (minimum_worthwhile_effect == null ? !require_practical_evidence
      : isFiniteNumber(minimum_worthwhile_effect) && (!require_practical_evidence || minimum_worthwhile_effect > 0));
}

export function hasDecisionFields(data: Fields): boolean {
  const { verdict, confidence, decision_status, blockers } = data;
  return (verdict === "ship" || verdict === "no_ship" || verdict === "keep_running")
    && (confidence === "high" || confidence === "medium" || confidence === "low")
    && (decision_status === undefined || decision_status === "evaluable" || decision_status === "not_evaluable")
    && (decision_status !== "not_evaluable" || verdict !== "ship")
    && hasDecisionReasons(data.reasons) && hasDecisionReasons(blockers)
    && (!blockers?.length || verdict === "no_ship")
    && hasDecisionPolicy(data.policy);
}

function hasArmCounts(arm: Fields): boolean {
  return isIntegerAtLeast(arm.exposed_users, 0) && isIntegerAtLeast(arm.converted_users, 0)
    && isOptionalProbability(arm.conversion_rate) && hasOptionalNumbers(arm, ["mean", "std"]);
}

function hasPrimaryArm(arm: unknown, index: number): boolean {
  return isRecord(arm) && arm.variation_index === index && hasArmCounts(arm) && hasOptionalNumbers(arm, ["ratio"]);
}

function hasAnytimeResult(value: unknown): boolean {
  if (value == null) return true;
  if (!isRecord(value) || typeof value.status !== "string") return false;
  return value.status !== "ok" || (typeof value.is_significant === "boolean" && hasOptionalNumbers(value, [
    "always_valid_p_value", "confidence_level", "ci_sequence_lower", "ci_sequence_upper"
  ]));
}

function hasPerLookAction(value: unknown): boolean {
  if (value == null) return true;
  return isRecord(value) && (value.action === "allow" || value.action === "warn" || value.action === "block")
    && Array.isArray(value.reason_codes) && value.reason_codes.every((code) => typeof code === "string");
}

function hasAnalysis(value: unknown): boolean {
  return isRecord(value) && typeof value.is_significant === "boolean" && isInUnitInterval(value.p_value)
    && [value.observed_effect, value.ci_lower, value.ci_upper].every(Number.isFinite);
}

function hasLiveComparison(value: unknown): boolean {
  if (!isRecord(value) || !hasComparisonHeader(value)) return false;
  const { analysis, sequential_significant: crossed } = value;
  return hasPrimaryArm(value.control, 0) && hasPrimaryArm(value.treatment, value.treatment_index)
    && isOptionalProbability(value.probability_treatment_beats_control)
    && (analysis == null || hasAnalysis(analysis))
    && (crossed == null || typeof crossed === "boolean")
    && hasAnytimeResult(value.always_valid) && hasPerLookAction(value.per_look_applicability);
}

function hasBlockHeader(value: unknown): value is Fields {
  return isRecord(value) && typeof value.status === "string" && typeof value.note === "string";
}

function hasSequentialFields(value: unknown): boolean {
  if (!hasBlockHeader(value)) return false;
  const planned = value.planned_sample_size_per_variant;
  return (planned == null || (typeof planned === "number" && Number.isInteger(planned) && planned > 0))
    && isOptionalProbability(value.information_fraction)
    && (value.current_boundary_z == null || Number.isFinite(value.current_boundary_z));
}

function hasRecordList(value: unknown, check: (item: Fields) => boolean): boolean {
  return value == null || (Array.isArray(value) && value.every(item => isRecord(item) && check(item)));
}

function hasComparisonHeader(value: Fields): value is Fields & { treatment_index: number } {
  return isIntegerAtLeast(value.treatment_index, 1) && (value.status === "ok" || value.status === "insufficient_data")
    && (value.note == null || typeof value.note === "string");
}

function hasCupedArm(value: unknown): boolean {
  return isRecord(value) && Number.isInteger(value.variation_index)
    && hasOptionalNumbers(value, ["adjusted_mean", "unadjusted_mean"]);
}

function hasCupedFields(block: unknown): boolean {
  if (!hasBlockHeader(block)) return false;
  if (block.status !== "available") return true;
  return hasOptionalNumbers(block, ["theta", "variance_reduction_pct", "num_covariates", "covariate_users_total", "exposed_users_total"])
    && hasRecordList(block.covariates, covariate => typeof covariate.name === "string" && Number.isFinite(covariate.theta))
    && hasRecordList(block.comparisons, comparison => hasComparisonHeader(comparison)
      && hasCupedArm(comparison.control) && hasCupedArm(comparison.treatment)
      && (comparison.status === "insufficient_data" || hasAnalysis(comparison.analysis)));
}

function hasStratifiedComparison(value: Fields): boolean {
  if (!hasComparisonHeader(value)) return false;
  if (value.status === "insufficient_data") return true;
  return typeof value.is_significant === "boolean" && isOptionalOpenProbability(value.alpha)
    && [value.effect, value.ci_lower, value.ci_upper, value.p_value].every(Number.isFinite)
    && hasOptionalNumbers(value, ["variance_reduction_pct", "num_strata"])
    && hasRecordList(value.strata, stratum => typeof stratum.stratum === "string"
      && Number.isInteger(stratum.users) && hasOptionalNumbers(stratum, ["effect"]));
}

function hasStratifiedFields(block: unknown): boolean {
  if (!hasBlockHeader(block)) return false;
  if (block.status !== "available") return true;
  return hasOptionalNumbers(block, ["stratified_users_total", "exposed_users_total", "num_strata"])
    && hasRecordList(block.comparisons, hasStratifiedComparison);
}

const guardrailOutcomes = ["breached", "warning", "ok"];

function hasGuardrailSummary(
  status: unknown, children: unknown, pendingStatus: string, checkChild: (child: Fields) => boolean
): boolean {
  if (children == null) return status === pendingStatus;
  if (!Array.isArray(children) || !children.every(child => isRecord(child) && checkChild(child))) return false;
  // The backend reports the worst evaluated child. Pending children have no severity.
  const worst = guardrailOutcomes.find(outcome => children.some(child => child.status === outcome));
  return status === (worst ?? pendingStatus);
}

function hasGuardrailArm(arm: unknown): boolean {
  return isRecord(arm) && Number.isInteger(arm.variation_index) && Number.isInteger(arm.exposed_users)
    && hasOptionalNumbers(arm, ["point_estimate"]);
}

function hasGuardrailComparison(value: Fields): boolean {
  if (!Number.isInteger(value.treatment_index) || !hasGuardrailArm(value.control) || !hasGuardrailArm(value.treatment)) {
    return false;
  }
  if (value.is_breached != null && value.is_breached !== (value.status === "breached")) return false;
  if (value.status === "insufficient_data") return value.note == null || typeof value.note === "string";
  return typeof value.status === "string" && guardrailOutcomes.includes(value.status)
    && isOptionalOpenProbability(value.alpha) && hasOptionalNumbers(value, ["margin"])
    && [value.harm, value.harm_lower_bound, value.p_value].every(Number.isFinite);
}

function hasGuardrailMetric(metric: Fields): boolean {
  return typeof metric.name === "string" && (metric.metric_type === "binary" || metric.metric_type === "continuous")
    && (metric.direction === "increase_is_bad" || metric.direction === "decrease_is_bad")
    && hasGuardrailSummary(metric.status, metric.comparisons, "insufficient_data", hasGuardrailComparison);
}

function hasGuardrailFields(block: unknown): boolean {
  return block == null || (hasBlockHeader(block)
    && (block.any_breached === undefined || block.any_breached === (block.status === "breached"))
    && hasGuardrailSummary(block.status, block.metrics, "unavailable", hasGuardrailMetric));
}

function hasHoldoutArm(arm: unknown, label: string): boolean {
  return isRecord(arm) && arm.label === label && hasArmCounts(arm);
}

function hasHoldoutFields(block: unknown): boolean {
  if (block == null) return true;
  if (!hasBlockHeader(block)) return false;
  if (block.status === "insufficient_data" || block.status === "unavailable") return true;
  return block.status === "ok" && hasHoldoutArm(block.treated, "treated") && hasHoldoutArm(block.holdout, "holdout")
    && hasAnalysis(block.analysis) && hasAnytimeResult(block.always_valid)
    && isOptionalProbability(block.probability_treated_beats_holdout);
}

export function hasLiveStatsFields(data: Fields): boolean {
  const { srm, disclaimer } = data;
  if (typeof data.metric_type !== "string" || !isPlanningMetricType(data.metric_type) || typeof data.primary_metric_name !== "string"
    || !isIntegerAtLeast(data.exposures_total, 0) || !isIntegerAtLeast(data.conversions_total, 0)
    || (disclaimer !== undefined && typeof disclaimer !== "string")
    || !isRecord(srm) || (srm.status !== "ok" && srm.status !== "srm_detected" && srm.status !== "insufficient_data")
    || (srm.is_srm !== undefined && srm.is_srm !== (srm.status === "srm_detected"))
    || !Array.isArray(data.comparisons) || !data.comparisons.every(hasLiveComparison)) {
    return false;
  }
  // With zero exposures the card shows totals only. Older reads can omit the analysis blocks.
  return data.exposures_total === 0 || (
    typeof srm.verdict === "string" && hasSequentialFields(data.sequential)
    && hasCupedFields(data.cuped) && hasStratifiedFields(data.stratified)
    && hasGuardrailFields(data.guardrail) && hasHoldoutFields(data.holdout)
  );
}
