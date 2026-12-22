import i18n, { t } from "../../i18n";
import type {
  LiveArmStat,
  LiveComparison,
  LiveCupedBlock,
  LiveCupedComparison,
  LiveEventTimingBlock,
  LiveExclusionBlock,
  LiveGuardrailBlock,
  LiveGuardrailComparison,
  LiveGuardrailMetricResult,
  LiveHoldoutArmStat,
  LiveHoldoutBlock,
  LiveIdentityResolutionBlock,
  LiveStratifiedBlock,
  LiveStratifiedComparison
} from "../../lib/api";
import { formatCount, formatNonzeroFixed, formatStat } from "../../lib/formatNumber";
import Icon from "../Icon";
import ExperimentResultCard from "./ExperimentResultCard";
import { formatEffect } from "./formatEffect";
import {
  comparisonPValue, decimalLabel, formatCappedProbabilityPercent, formatSampleProgress, percentLabel
} from "./resultsShared";
import { useDisplayedExperiment, useExperimentResult } from "./useExperimentResult";

const statRow = { display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center" } as const;
const statCallout = { display: "grid", gap: "6px" } as const;
const comparisonGroup = { display: "grid", gap: "4px", marginTop: "6px" } as const;

function formatPercent(fraction: number | null | undefined): string {
  if (fraction == null) {
    return "—";
  }
  return percentLabel((fraction * 100).toFixed(2));
}

function formatConversionRate(fraction: number | null | undefined): string {
  return fraction == null ? "—" : percentLabel(formatNonzeroFixed(fraction * 100, 2, 100));
}

function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value == null) {
    return "—";
  }
  return decimalLabel(formatNonzeroFixed(value, digits));
}

function formatLiveRatio(value: number | null | undefined): string {
  if (value == null) return "—";
  const compact = formatStat(value, 6);
  return decimalLabel(compact === "Infinity" || compact === "-Infinity" ? String(value) : compact);
}

function ratioFormatter(first: number | null | undefined, second: number | null | undefined) {
  if (first != null && second != null && first !== second && formatLiveRatio(first) === formatLiveRatio(second)) {
    return (value: number | null | undefined) => value == null ? "—" : decimalLabel(String(value));
  }
  return formatLiveRatio;
}

function armLine(arm: LiveArmStat | LiveHoldoutArmStat | null | undefined, metricType: string, formatRatio = formatLiveRatio): string {
  if (!arm) return "—";
  if (metricType === "ratio" && "variation_index" in arm) {
    // A ratio metric has no per-user conversion count; show exposed users and the ratio R̂.
    return t("results.liveStats.armRatio", {
      exposed: arm.exposed_users,
      ratio: formatRatio(arm.ratio)
    });
  }
  const base = t("results.liveStats.armExposures", {
    exposed: arm.exposed_users,
    converted: arm.converted_users
  });
  if (metricType === "binary") {
    return `${base} · ${formatConversionRate(arm.conversion_rate)}`;
  }
  return `${base} · ${t("results.liveStats.armMean", {
    mean: formatNumber(arm.mean),
    std: formatNumber(arm.std)
  })}`;
}

function ComparisonCard({
  comparison,
  metricType,
  variantNames
}: {
  comparison: LiveComparison;
  metricType: string;
  variantNames: string[];
}) {
  const controlName = variantNames[comparison.control.variation_index] ?? `#${comparison.control.variation_index + 1}`;
  const treatmentName = variantNames[comparison.treatment_index] ?? `#${comparison.treatment_index + 1}`;
  const applicability = comparison.per_look_applicability;
  const blocked = applicability?.action === "block";
  const { analysis, always_valid: alwaysValid } = comparison;
  const formatArmRatio = ratioFormatter(comparison.control.ratio, comparison.treatment.ratio);
  const formatAnalysisEffect = metricType === "ratio"
    ? ratioFormatter(analysis?.ci_lower, analysis?.ci_upper)
    : (value: number | null | undefined) => formatEffect(value, metricType, "percentagePoints");
  const formatSequenceBound = metricType === "ratio"
    ? ratioFormatter(alwaysValid?.ci_sequence_lower, alwaysValid?.ci_sequence_upper)
    : (value: number | null | undefined) => formatEffect(value, metricType, "proportion");

  return (
    <div
      className="callout"
      style={{
        marginTop: "var(--space-3)",
        borderColor: "var(--color-border-soft)",
        background: "var(--color-surface-muted)",
        display: "grid",
        gap: "6px"
      }}
    >
      <strong>{t("results.liveStats.comparisonTitle", { treatment: treatmentName, control: controlName })}</strong>
      <span className="muted">{controlName}: {armLine(comparison.control, metricType, formatArmRatio)}</span>
      <span className="muted">{treatmentName}: {armLine(comparison.treatment, metricType, formatArmRatio)}</span>
      {applicability?.reason_codes.map(code => (
        <span className="muted" key={code}>
          {t(`results.decision.reason.${code}`, { floor: applicability.required_floor ?? "" })}
        </span>
      ))}

      {comparison.status === "insufficient_data" || !analysis ? (
        <span className="muted">{comparison.note ?? t("results.liveStats.comparisonPending")}</span>
      ) : (
        <>
          <div style={{ ...statRow, marginTop: "2px" }}>
            {!blocked && (
              <span className={`pill ${analysis.is_significant ? "accent" : ""}`}>
                {analysis.is_significant
                  ? t("results.liveStats.significant")
                  : t("results.liveStats.notSignificant")}
              </span>
            )}
            <span className="muted">
              {t("results.liveStats.effectLine", {
                effect: formatAnalysisEffect(analysis.observed_effect),
                lower: formatAnalysisEffect(analysis.ci_lower),
                upper: formatAnalysisEffect(analysis.ci_upper),
                p: comparisonPValue(analysis.p_value)
              })}
            </span>
          </div>
          {comparison.probability_treatment_beats_control != null ? (
            <span className="muted">
              {t("results.liveStats.bayesianLine", {
                prob: formatCappedProbabilityPercent(comparison.probability_treatment_beats_control, "comparison")
              })}
            </span>
          ) : null}
          {comparison.sequential_significant != null ? (
            <span className="muted">
              {comparison.sequential_significant
                ? t("results.liveStats.sequentialCrossed")
                : t("results.liveStats.sequentialNotCrossed")}
            </span>
          ) : null}
          {alwaysValid?.status === "ok" ? (
            <div style={{ display: "grid", gap: "4px", marginTop: "2px" }}>
              <div style={statRow}>
                <span className="pill">{t("results.liveStats.alwaysValidLabel")}</span>
                {!blocked && (
                  <span className={`pill ${alwaysValid.is_significant ? "accent" : ""}`}>
                    {alwaysValid.is_significant
                      ? t("results.liveStats.alwaysValidSignificant")
                      : t("results.liveStats.alwaysValidNotSignificant")}
                  </span>
                )}
              </div>
              <span className="muted">
                {t("results.liveStats.alwaysValidLine", {
                  p: comparisonPValue(alwaysValid.always_valid_p_value),
                  level: formatPercent(alwaysValid.confidence_level),
                  lower: formatSequenceBound(alwaysValid.ci_sequence_lower),
                  upper: formatSequenceBound(alwaysValid.ci_sequence_upper)
                })}
              </span>
              {!blocked && (
                <span className="muted" style={{ fontSize: "0.85em" }}>
                  {t("results.liveStats.alwaysValidHint")}
                </span>
              )}
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

function CupedComparisonCard({
  comparison,
  variantNames,
  blocked
}: {
  comparison: LiveCupedComparison;
  variantNames: string[];
  blocked: boolean;
}) {
  const controlName =
    variantNames[comparison.control.variation_index] ?? `#${comparison.control.variation_index + 1}`;
  const treatmentName = variantNames[comparison.treatment_index] ?? `#${comparison.treatment_index + 1}`;

  return (
    <div style={comparisonGroup}>
      <span className="muted">
        {controlName}:{" "}
        {t("results.liveStats.cupedArmLine", {
          adjusted: formatNumber(comparison.control.adjusted_mean),
          raw: formatNumber(comparison.control.unadjusted_mean)
        })}
      </span>
      <span className="muted">
        {treatmentName}:{" "}
        {t("results.liveStats.cupedArmLine", {
          adjusted: formatNumber(comparison.treatment.adjusted_mean),
          raw: formatNumber(comparison.treatment.unadjusted_mean)
        })}
      </span>
      {comparison.status === "insufficient_data" || !comparison.analysis ? (
        <span className="muted">{comparison.note ?? t("results.liveStats.cupedComparisonPending")}</span>
      ) : (
        <div style={statRow}>
          {!blocked && (
            <span className={`pill ${comparison.analysis.is_significant ? "accent" : ""}`}>
              {comparison.analysis.is_significant
                ? t("results.liveStats.significant")
                : t("results.liveStats.notSignificant")}
            </span>
          )}
          <span className="muted">
            {t("results.liveStats.cupedAdjustedEffect", {
              effect: formatNumber(comparison.analysis.observed_effect, 4),
              lower: formatNumber(comparison.analysis.ci_lower, 4),
              upper: formatNumber(comparison.analysis.ci_upper, 4),
              p: comparisonPValue(comparison.analysis.p_value)
            })}
          </span>
        </div>
      )}
    </div>
  );
}

function CupedBlock({ cuped, variantNames, blockedArms }: {
  cuped: LiveCupedBlock;
  variantNames: string[];
  blockedArms: ReadonlySet<number>;
}) {
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.cupedTitle")}</strong>
      {cuped.status === "available" ? (
        <>
          {cuped.covariates && cuped.covariates.length > 1 ? (
            <>
              <span className="muted">
                {t("results.liveStats.cupedReductionMulti", {
                  n: cuped.num_covariates ?? cuped.covariates.length,
                  reduction: formatNumber(cuped.variance_reduction_pct)
                })}
              </span>
              <ul className="cuped-covariates" style={{ margin: 0, paddingLeft: "18px" }}>
                {cuped.covariates.map((covariate) => (
                  <li key={covariate.name} className="muted">
                    {t("results.liveStats.cupedCovariateLine", {
                      name: covariate.name,
                      theta: formatNumber(covariate.theta, 4)
                    })}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <span className="muted">
              {t("results.liveStats.cupedReduction", {
                theta: formatNumber(cuped.theta, 4),
                reduction: formatNumber(cuped.variance_reduction_pct)
              })}
            </span>
          )}
          <span className="muted">
            {t("results.liveStats.cupedCoverage", {
              covariate: cuped.covariate_users_total ?? 0,
              exposed: cuped.exposed_users_total ?? 0
            })}
          </span>
          {(cuped.comparisons ?? []).map((comparison) => (
            <CupedComparisonCard
              key={comparison.treatment_index}
              comparison={comparison}
              variantNames={variantNames}
              blocked={blockedArms.has(comparison.treatment_index)}
            />
          ))}
        </>
      ) : (
        <span className="muted">{cuped.note}</span>
      )}
    </div>
  );
}

function StratifiedComparisonCard({
  comparison,
  metricType,
  variantNames,
  blocked
}: {
  comparison: LiveStratifiedComparison;
  metricType: string;
  variantNames: string[];
  blocked: boolean;
}) {
  const controlName = variantNames[0] ?? "#1";
  const treatmentName = variantNames[comparison.treatment_index] ?? `#${comparison.treatment_index + 1}`;

  return (
    <div style={comparisonGroup}>
      <strong style={{ fontSize: "0.9em" }}>
        {t("results.liveStats.comparisonTitle", { treatment: treatmentName, control: controlName })}
      </strong>
      {comparison.status === "insufficient_data" ? (
        <span className="muted">{comparison.note ?? t("results.liveStats.stratifiedPending")}</span>
      ) : (
        <>
          <div style={statRow}>
            {!blocked && (
              <span className={`pill ${comparison.is_significant ? "accent" : ""}`}>
                {comparison.is_significant
                  ? t("results.liveStats.significant")
                  : t("results.liveStats.notSignificant")}
              </span>
            )}
            <span className="muted">
              {t("results.liveStats.stratifiedEffect", {
                effect: formatEffect(comparison.effect, metricType, "proportion"),
                lower: formatEffect(comparison.ci_lower, metricType, "proportion"),
                upper: formatEffect(comparison.ci_upper, metricType, "proportion"),
                p: comparisonPValue(comparison.p_value, comparison.alpha)
              })}
            </span>
          </div>
          <span className="muted">
            {t("results.liveStats.stratifiedReduction", {
              reduction: formatNumber(comparison.variance_reduction_pct),
              n: comparison.num_strata ?? 0
            })}
          </span>
          <ul className="stratified-strata" style={{ margin: 0, paddingLeft: "18px" }}>
            {(comparison.strata ?? []).map((stratum) => (
              <li key={stratum.stratum} className="muted">
                {t("results.liveStats.stratifiedStratumLine", {
                  stratum: stratum.stratum,
                  users: stratum.users,
                  effect: formatEffect(stratum.effect, metricType, "proportion")
                })}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function StratifiedBlock({
  stratified,
  metricType,
  variantNames,
  blockedArms
}: {
  stratified: LiveStratifiedBlock;
  metricType: string;
  variantNames: string[];
  blockedArms: ReadonlySet<number>;
}) {
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.stratifiedTitle")}</strong>
      {stratified.status === "available" ? (
        <>
          <span className="muted">
            {t("results.liveStats.stratifiedCoverage", {
              stratified: stratified.stratified_users_total ?? 0,
              exposed: stratified.exposed_users_total ?? 0,
              strata: stratified.num_strata ?? 0
            })}
          </span>
          {(stratified.comparisons ?? []).map((comparison) => (
            <StratifiedComparisonCard
              key={comparison.treatment_index}
              comparison={comparison}
              metricType={metricType}
              variantNames={variantNames}
              blocked={blockedArms.has(comparison.treatment_index)}
            />
          ))}
        </>
      ) : (
        <span className="muted">{stratified.note}</span>
      )}
    </div>
  );
}

function guardrailStatusPill(status: string): string {
  if (status === "breached") {
    return "pill warn";
  }
  if (status === "ok") {
    return "pill accent";
  }
  return "pill";
}

function guardrailStatusLabel(status: string): string {
  if (status === "breached") {
    return t("results.liveStats.guardrailBreached");
  }
  if (status === "warning") {
    return t("results.liveStats.guardrailWarning");
  }
  if (status === "ok") {
    return t("results.liveStats.guardrailOk");
  }
  return t("results.liveStats.guardrailPending");
}

function guardrailPoint(metricType: string, point: number | null | undefined): string {
  if (point == null) {
    return "—";
  }
  return metricType === "binary" ? formatPercent(point) : formatNumber(point, 4);
}

function GuardrailComparisonLine({
  comparison,
  metricType,
  variantNames
}: {
  comparison: LiveGuardrailComparison;
  metricType: string;
  variantNames: string[];
}) {
  const controlName =
    variantNames[comparison.control.variation_index] ?? `#${comparison.control.variation_index + 1}`;
  const treatmentName = variantNames[comparison.treatment_index] ?? `#${comparison.treatment_index + 1}`;

  return (
    <div style={{ display: "grid", gap: "2px", paddingLeft: "12px" }}>
      <span className="muted">
        {controlName}:{" "}
        {t("results.liveStats.guardrailArmLine", {
          exposed: comparison.control.exposed_users,
          point: guardrailPoint(metricType, comparison.control.point_estimate)
        })}
      </span>
      <span className="muted">
        {treatmentName}:{" "}
        {t("results.liveStats.guardrailArmLine", {
          exposed: comparison.treatment.exposed_users,
          point: guardrailPoint(metricType, comparison.treatment.point_estimate)
        })}
      </span>
      {comparison.status === "insufficient_data" ? (
        <span className="muted">{comparison.note ?? t("results.liveStats.guardrailPending")}</span>
      ) : (
        <div style={statRow}>
          <span className={guardrailStatusPill(comparison.status)}>
            {guardrailStatusLabel(comparison.status)}
          </span>
          <span className="muted">
            {t("results.liveStats.guardrailEffectLine", {
              harm: formatEffect(comparison.harm, metricType, "proportion", comparison.margin),
              lower: formatEffect(comparison.harm_lower_bound, metricType, "proportion", comparison.margin),
              p: comparisonPValue(comparison.p_value, comparison.alpha)
            })}
          </span>
        </div>
      )}
    </div>
  );
}

function GuardrailMetricCard({
  metric,
  variantNames
}: {
  metric: LiveGuardrailMetricResult;
  variantNames: string[];
}) {
  const directionLabel =
    metric.direction === "decrease_is_bad"
      ? t("results.liveStats.guardrailDecreaseIsBad")
      : t("results.liveStats.guardrailIncreaseIsBad");

  return (
    <div style={comparisonGroup}>
      <div style={statRow}>
        <strong style={{ fontSize: "0.9em" }}>{metric.name}</strong>
        <span className={guardrailStatusPill(metric.status)}>{guardrailStatusLabel(metric.status)}</span>
        <span className="muted" style={{ fontSize: "0.85em" }}>{directionLabel}</span>
      </div>
      {(metric.comparisons ?? []).map((comparison) => (
        <GuardrailComparisonLine
          key={comparison.treatment_index}
          comparison={comparison}
          metricType={metric.metric_type}
          variantNames={variantNames}
        />
      ))}
    </div>
  );
}

function GuardrailBlock({
  guardrail,
  variantNames
}: {
  guardrail: LiveGuardrailBlock | undefined;
  variantNames: string[];
}) {
  if (!guardrail) {
    return null;
  }
  return (
    <div className="callout" style={statCallout}>
      <div style={statRow}>
        <strong>{t("results.liveStats.guardrailTitle")}</strong>
        {guardrail.status !== "unavailable" ? (
          <span className={guardrailStatusPill(guardrail.status)}>
            {guardrailStatusLabel(guardrail.status)}
          </span>
        ) : null}
      </div>
      {guardrail.status === "unavailable" ? (
        <span className="muted">{guardrail.note}</span>
      ) : (
        (guardrail.metrics ?? []).map((metric) => (
          <GuardrailMetricCard key={metric.name} metric={metric} variantNames={variantNames} />
        ))
      )}
    </div>
  );
}

function HoldoutBlock({ holdout, metricType }: { holdout: LiveHoldoutBlock | undefined; metricType: string }) {
  if (!holdout) {
    return null;
  }
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.holdoutTitle")}</strong>
      {holdout.status === "ok" && holdout.analysis ? (
        <>
          <span className="muted">
            {t("results.liveStats.holdoutTreated")}: {armLine(holdout.treated, metricType)}
          </span>
          <span className="muted">
            {t("results.liveStats.holdoutHeldBack")}: {armLine(holdout.holdout, metricType)}
          </span>
          <div style={{ ...statRow, marginTop: "2px" }}>
            <span className={`pill ${holdout.analysis.is_significant ? "accent" : ""}`}>
              {holdout.analysis.is_significant
                ? t("results.liveStats.significant")
                : t("results.liveStats.notSignificant")}
            </span>
            <span className="muted">
              {t("results.liveStats.holdoutEffectLine", {
                effect: formatEffect(holdout.analysis.observed_effect, metricType, "percentagePoints"),
                lower: formatEffect(holdout.analysis.ci_lower, metricType, "percentagePoints"),
                upper: formatEffect(holdout.analysis.ci_upper, metricType, "percentagePoints"),
                p: comparisonPValue(holdout.analysis.p_value)
              })}
            </span>
          </div>
          {holdout.probability_treated_beats_holdout != null ? (
            <span className="muted">
              {t("results.liveStats.holdoutBayesianLine", {
                prob: formatCappedProbabilityPercent(holdout.probability_treated_beats_holdout, "comparison")
              })}
            </span>
          ) : null}
          {holdout.always_valid?.status === "ok" ? (
            <span className="muted">
              {t("results.liveStats.alwaysValidLine", {
                p: comparisonPValue(holdout.always_valid.always_valid_p_value),
                level: formatPercent(holdout.always_valid.confidence_level),
                lower: formatEffect(holdout.always_valid.ci_sequence_lower, metricType, "proportion"),
                upper: formatEffect(holdout.always_valid.ci_sequence_upper, metricType, "proportion")
              })}
            </span>
          ) : null}
        </>
      ) : (
        <span className="muted">{holdout.note}</span>
      )}
    </div>
  );
}

function EventTimingBlock({ eventTiming }: { eventTiming: LiveEventTimingBlock | undefined }) {
  if (!eventTiming || eventTiming.status !== "ok") {
    return null;
  }
  const late = eventTiming.late ?? 0;
  const outOfOrder = eventTiming.out_of_order ?? 0;
  // A clean event stream needs no callout — only surface the indicator when something is off-window.
  if (late === 0 && outOfOrder === 0) {
    return null;
  }
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.eventTimingTitle")}</strong>
      <span className="muted">
        {t("results.liveStats.eventTimingSummary", {
          late,
          outOfOrder,
          total: eventTiming.total ?? 0,
          horizon: eventTiming.horizon_days ?? 0
        })}
      </span>
      <span className="muted" style={{ fontSize: "0.85em" }}>
        {t("results.liveStats.eventTimingHint")}
      </span>
    </div>
  );
}

function IdentityResolutionBlock({
  identityResolution
}: {
  identityResolution: LiveIdentityResolutionBlock | undefined;
}) {
  // Only surface the indicator when identity resolution is active (links exist); a run with no
  // anonymous→canonical links needs no callout.
  if (!identityResolution || identityResolution.status !== "active") {
    return null;
  }
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.identityTitle")}</strong>
      <span className="muted">
        {t("results.liveStats.identitySummary", {
          linked: identityResolution.linked_identities ?? 0,
          merged: identityResolution.merged_users ?? 0,
          events: identityResolution.canonicalized_events ?? 0
        })}
      </span>
      <span className="muted" style={{ fontSize: "0.85em" }}>
        {t("results.liveStats.identityHint")}
      </span>
    </div>
  );
}

function ExclusionBlock({ exclusions }: { exclusions: LiveExclusionBlock | undefined }) {
  // Only surface the indicator when the bot / fraud filter actually removed someone; a run with
  // nothing filtered needs no callout.
  if (!exclusions || exclusions.status !== "active") {
    return null;
  }
  return (
    <div className="callout" style={statCallout}>
      <strong>{t("results.liveStats.exclusionTitle")}</strong>
      <span className="muted">
        {t("results.liveStats.exclusionSummary", {
          total: exclusions.total_filtered ?? 0,
          manual: exclusions.manual_filtered ?? 0,
          rateSpike: exclusions.rate_spike_filtered ?? 0
        })}
      </span>
      <span className="muted" style={{ fontSize: "0.85em" }}>
        {t("results.liveStats.exclusionHint")}
      </span>
    </div>
  );
}

export default function LiveStatsSection({ probing = false }: { probing?: boolean }) {
  const experiment = useDisplayedExperiment();
  return experiment && <LiveStatsCard key={experiment.experimentId} {...experiment} probing={probing} />;
}

function LiveStatsCard({ experimentId, variantNames, probing }: {
  experimentId: string | null; variantNames: string[]; probing: boolean;
}) {
  const state = useExperimentResult(
    experimentId, "live-stats", t("results.liveStats.serviceUnavailable"), probing
  );
  const stats = state.result;

  const srmPillClass =
    stats?.srm.status === "srm_detected" ? "pill warn" : stats?.srm.status === "ok" ? "pill accent" : "pill";
  const blockedArms = new Set(stats?.comparisons
    .filter(comparison => comparison.per_look_applicability?.action === "block")
    .map(comparison => comparison.treatment_index));
  const planned = stats?.sequential?.planned_sample_size_per_variant;
  const plannedLabel = planned == null ? "—" : i18n.resolvedLanguage === "en" ? planned : formatCount(planned);

  return (
    <ExperimentResultCard section="liveStats" experimentId={experimentId} state={state}>
      {stats ? (
        <div style={{ marginTop: "var(--space-4)", display: "grid", gap: "var(--space-3)" }}>
          <span className="muted">
            {t("results.liveStats.totals", {
              exposures: stats.exposures_total,
              conversions: stats.conversions_total,
              metric: stats.primary_metric_name
            })}
          </span>

          {stats.exposures_total === 0 ? (
            <div className="callout">
              <Icon name="info" className="icon icon-inline" />
              <span>{t("results.liveStats.noData")}</span>
            </div>
          ) : (
            <>
              <div className="callout" style={statCallout}>
                <div style={statRow}>
                  <strong>{t("results.liveStats.srmTitle")}</strong>
                  <span className={srmPillClass}>
                    {stats.srm.status === "srm_detected"
                      ? t("results.liveStats.srmDetected")
                      : stats.srm.status === "ok"
                        ? t("results.liveStats.srmOk")
                        : t("results.liveStats.srmInsufficient")}
                  </span>
                </div>
                <span className="muted">{t(`results.liveStats.srmExplanation.${stats.srm.status}`)}</span>
              </div>

              {stats.comparisons.map((comparison) => (
                <ComparisonCard
                  key={comparison.treatment_index}
                  comparison={comparison}
                  metricType={stats.metric_type}
                  variantNames={variantNames}
                />
              ))}

              <div className="callout" style={statCallout}>
                <strong>{t("results.liveStats.sequentialTitle")}</strong>
                {stats.sequential.status === "active" ? (
                  <span className="muted">
                    {t("results.liveStats.sequentialActive", {
                      fraction: formatSampleProgress(stats.sequential.information_fraction),
                      boundary: formatNumber(stats.sequential.current_boundary_z),
                      planned: plannedLabel
                    })}
                  </span>
                ) : (
                  <>
                    {stats.sequential.status === "fixed_horizon" && stats.sequential.information_fraction != null ? (
                      <span className="muted">
                        {t("results.liveStats.fixedHorizonProgress", {
                          fraction: formatSampleProgress(stats.sequential.information_fraction),
                          planned: plannedLabel
                        })}
                      </span>
                    ) : null}
                    <span className="muted">{stats.sequential.note}</span>
                  </>
                )}
                {stats.sequential.plan_stored === false &&
                stats.sequential.planned_sample_size_per_variant != null &&
                stats.exposures_total > 0 ? (
                  <span className="muted">{t("results.liveStats.planNotStored")}</span>
                ) : null}
              </div>

              <CupedBlock cuped={stats.cuped} variantNames={variantNames} blockedArms={blockedArms} />

              <StratifiedBlock stratified={stats.stratified} metricType={stats.metric_type} variantNames={variantNames} blockedArms={blockedArms} />

              <GuardrailBlock guardrail={stats.guardrail} variantNames={variantNames} />

              <HoldoutBlock holdout={stats.holdout} metricType={stats.metric_type} />

              <EventTimingBlock eventTiming={stats.event_timing} />
              <IdentityResolutionBlock identityResolution={stats.identity_resolution} />
              <ExclusionBlock exclusions={stats.exclusions} />
            </>
          )}

          <span className="muted" style={{ fontSize: "0.85em" }}>{stats.disclaimer}</span>
        </div>
      ) : null}
    </ExperimentResultCard>
  );
}
