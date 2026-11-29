import { useId, useState } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";

import type { SurvivalArm, SurvivalCurvePoint, SurvivalResultsRequest, SurvivalResultsResponse } from "../../lib/generated/api-contract";
import { formatCount, formatPValueAtAlpha, formatStat, formatSurvivalEstimate } from "../../lib/formatNumber";
import Icon from "../Icon";
import SurvivalCurveChart, { type SurvivalSeriesPoint } from "../SurvivalCurveChart";
import { isSurvivalAnalysis } from "./experimentResultValidation";
import { useResultsRequest } from "./useResultsRequest";

type SurvivalInputError =
  | { error: "emptyArm" }
  | { error: "invalidDuration" | "durationOutOfRange" | "invalidStatus" | "extraColumns"; line: number; start: number; end: number };

function splitOutsideQuotes(line: string, separator: RegExp): string[] {
  const fields: string[] = [];
  let start = 0;
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    if (line[i] === '"') {
      quoted = !quoted;
    } else if (!quoted && separator.test(line[i])) {
      fields.push(line.slice(start, i));
      start = i + 1;
    }
  }
  fields.push(line.slice(start));
  return fields;
}

function splitSurvivalObservation(line: string): string[] {
  // A tab or semicolon takes precedence so decimal commas stay in spreadsheet cells.
  let fields = splitOutsideQuotes(line, /[;\t]/);
  // "2,5 0" has a separate status field. A bare "2,0" is CSV for time 2, censored.
  if (fields.length === 1 && !/^\s*[+-]?\d*,\d+(?:e[+-]?\d+)?\s+\S/i.test(line)) {
    fields = splitOutsideQuotes(line, /,/);
  }
  return fields.length === 1 ? splitOutsideQuotes(line, /\s/).filter(Boolean) : fields;
}

function survivalCellText(field: string): string {
  return field.trim().replace(/^"([^"]*)"$/, "$1").trim();
}

function survivalHeaderSeparator(line: string): RegExp | undefined {
  return [/,/, /;/, /\t/].find(separator => {
    const fields = splitOutsideQuotes(line, separator);
    return fields.length === 2
      && /^(?:time|durations?)$/i.test(survivalCellText(fields[0]))
      && /^(?:event|status|events?_observed)$/i.test(survivalCellText(fields[1]));
  });
}

/**
 * Parse one pasted survival arm: one subject per line, ``duration status``, where ``status`` is 1 or TRUE
 * for an observed event and 0 or FALSE for a right-censored observation. A line
 * with only a duration is treated as an observed event in input without a header. Reject empty cells and extra columns so that
 * a status cannot shift into the duration column or disappear from the submitted observation.
 */
export function parseSurvivalArm(raw: string): SurvivalArm | SurvivalInputError {
  const durations: number[] = [];
  const events: boolean[] = [];
  let tableSeparator: RegExp | undefined;
  let nextStart = 0;
  for (const [index, line] of raw.split(/\r\n|[\r\n\u0085\u2028\u2029]/).entries()) {
    const start = nextStart;
    // Textarea selections count each line break as one character, including pasted CRLF.
    nextStart += line.length + 1;
    if (durations.length === 0 && !tableSeparator) {
      tableSeparator = survivalHeaderSeparator(line);
      if (tableSeparator) continue;
    }
    const fields = tableSeparator ? splitOutsideQuotes(line, tableSeparator) : splitSurvivalObservation(line);
    if (fields.length < 2 && !line.trim()) continue;
    const location = { line: index + 1, start, end: start + line.length };
    if (fields.length > 2) return { error: "extraColumns", ...location };
    const [durationText, status] = fields.map(survivalCellText);
    const decimal = durationText.replace(/,(?=\d)/, ".");
    const parts = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:e[+-]?\d+)?$/i.exec(decimal);
    if (!parts) return { error: "invalidDuration", ...location };
    const nonzero = /[1-9]/.test(parts[1]);
    if (nonzero && decimal.startsWith("-")) {
      return { error: "invalidDuration", ...location };
    }
    const duration = Number(decimal);
    if (!Number.isFinite(duration) || (duration === 0 && nonzero)) {
      return { error: "durationOutOfRange", ...location };
    }
    const flag = status?.toLowerCase();
    const observed = flag === "1" || flag === "true" || (flag === undefined && !tableSeparator);
    if (!observed && flag !== "0" && flag !== "false") {
      return { error: "invalidStatus", ...location };
    }
    durations.push(duration);
    events.push(observed);
  }
  return durations.length > 0 ? { durations, events_observed: events } : { error: "emptyArm" };
}

/** Carry each Kaplan–Meier estimate forward only through that arm's last observation. */
export function buildSurvivalSeries(
  arms: { points: SurvivalCurvePoint[]; followUpEnd: number }[]
): SurvivalSeriesPoint[] {
  const steps = arms.map(arm => new Map(arm.points.map(point => [point.time, point.survival])));
  const times = new Set([0, ...arms.map(arm => arm.followUpEnd)]);
  for (const curve of steps) {
    for (const time of curve.keys()) times.add(time);
  }
  const estimates = arms.map(() => 1);
  return Array.from(times).sort((a, b) => a - b).map(time => {
    const survival = arms.map((arm, index) => {
      estimates[index] = steps[index].get(time) ?? estimates[index];
      return time <= arm.followUpEnd ? estimates[index] : null;
    });
    return { time, survival };
  });
}

function lastObservation(arm: SurvivalArm): number {
  return arm.durations.reduce((last, time) => Math.max(last, time), 0);
}

function formatSurvivalConfidencePercent(alpha: number): string {
  // Submitted alpha is 0.001–0.1. Subtract in decimal units to preserve the digits sent to the API.
  const fraction = String(alpha).slice(2);
  const scale = 10n ** BigInt(fraction.length);
  const digits = (scale - BigInt(fraction)).toString().padEnd(2, "0");
  return digits.length > 2 ? `${digits.slice(0, 2)}.${digits.slice(2)}` : digits;
}

function formatRatio(value: number | null | undefined): string {
  if (value == null) return "-";
  let digits = 3;
  let compact = formatStat(value, digits);
  while (value !== 1 && compact === "1") {
    digits += 1;
    compact = formatStat(value, digits);
  }
  return compact;
}

function formatSurvivalBound(value: number): string {
  const fixed = formatSurvivalEstimate(value, 3);
  if (value > 0 && value < 1 && (fixed === "0.000" || fixed === "1.000")) return formatRatio(value);
  return fixed;
}

function formatExpectedEvents(expected: number, observed: number): string {
  let decimals = 2;
  let fixed = expected.toFixed(decimals);
  if (expected > 0 && Number(fixed) === 0) return formatStat(expected);
  while (expected !== observed && Number(fixed) === observed) {
    decimals += 1;
    fixed = expected.toFixed(decimals);
  }
  return fixed;
}

function CurveTable({ points, caption, ciLabel, followUpEnd }: {
  points: SurvivalCurvePoint[];
  caption: string;
  ciLabel: string;
  followUpEnd: number;
}) {
  const { t } = useTranslation();
  const followUpNoteId = useId();
  const hasLaterFollowUp = points.length > 0 && followUpEnd > points[points.length - 1].time;
  return (
    <div className="card">
      <strong>{caption}</strong>
      <div style={{ overflowX: "auto", marginTop: "var(--space-3)" }}>
        <table aria-label={caption} aria-describedby={hasLaterFollowUp ? followUpNoteId : undefined}>
          <thead>
            <tr>
              <th>{t("results.survivalResults.curve.time")}</th>
              <th>{t("results.survivalResults.curve.atRisk")}</th>
              <th>{t("results.survivalResults.curve.events")}</th>
              <th>{t("results.survivalResults.curve.survival")}</th>
              <th>{ciLabel}</th>
            </tr>
          </thead>
          <tbody>
            {points.length === 0 && (
              <tr>
                <td colSpan={5}>{t("results.survivalResults.curve.noEvents", { time: followUpEnd })}</td>
              </tr>
            )}
            {points.map((point, index) => (
              <tr key={index}>
                <td>{point.time}</td>
                <td>{point.at_risk}</td>
                <td>{point.n_events}</td>
                <td>{formatSurvivalEstimate(point.survival, 3)}</td>
                <td>
                  {formatSurvivalBound(point.ci_lower)} – {formatSurvivalBound(point.ci_upper)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hasLaterFollowUp && (
        <p id={followUpNoteId} className="muted">
          {t("results.survivalResults.curve.followUpAfterLastEvent", { time: followUpEnd })}
        </p>
      )}
    </div>
  );
}

// Total arms are capped server-side at MAX_SURVIVAL_ARMS = 10 (control + treatment + 8 additional).
const MAX_ADDITIONAL_ARMS = 8;
// Matches MAX_OBSERVED_SAMPLE_SIZE on each SurvivalArm in the API schema.
const MAX_OBSERVATIONS_PER_ARM = 1000;

type SurvivalTestType = NonNullable<SurvivalResultsRequest["test_type"]>;

type SurvivalFieldError =
  | { error: "coxTwoArmsOnly" }
  | { error: "armTooLarge"; armIndex: number; total: number }
  | (SurvivalInputError & { armIndex: number });

export default function SurvivalResultsSection() {
  const { t, i18n } = useTranslation();
  const [controlText, setControlText] = useState("");
  const [treatmentText, setTreatmentText] = useState("");
  const [additionalArmsText, setAdditionalArmsText] = useState<string[]>([]);
  const [testType, setTestType] = useState<SurvivalTestType>("log_rank");
  const [fhRho, setFhRho] = useState("1");
  const [fhGamma, setFhGamma] = useState("0");
  const [alpha, setAlpha] = useState("0.05");
  const [fieldError, setFieldError] = useState<SurvivalFieldError & { fieldId: string }>();
  const [followUpEnd, setFollowUpEnd] = useState<{ control: number; treatment: number; additional: number[] }>({
    control: 0, treatment: 0, additional: []
  });
  const { analysis, loading, error: requestError, resetAnalysis, submitAnalysis } = useResultsRequest<SurvivalResultsResponse, SurvivalResultsRequest>(
    "/api/v1/results/survival", t("results.survivalResults.validation.analysisUnavailable"), { isAnalysis: isSurvivalAnalysis }
  );

  function clearResult() {
    setFieldError(undefined);
    resetAnalysis();
  }

  function reportFieldError(field: HTMLElement, issue: SurvivalFieldError) {
    // Focus must see the error description even on the first invalid submission.
    flushSync(() => {
      setFieldError({ ...issue, fieldId: field.id });
      resetAnalysis();
    });
    field.focus();
  }

  function fieldAttributes(id: string, help?: string) {
    const invalid = id === fieldError?.fieldId;
    return {
      id,
      "aria-invalid": invalid || undefined,
      "aria-describedby": invalid ? ["survival-error", help].filter(Boolean).join(" ") : help
    };
  }

  function runAnalysis(form: HTMLFormElement) {
    if (testType === "cox" && additionalArmsText.length > 0) {
      const method = form.querySelector<HTMLSelectElement>("#survival-test-type")!;
      reportFieldError(method, { error: "coxTwoArmsOnly" });
      return;
    }
    const fields = form.querySelectorAll("textarea");
    const arms: SurvivalArm[] = [];
    for (const [armIndex, field] of fields.entries()) {
      const parsed = parseSurvivalArm(field.value);
      if ("error" in parsed) {
        reportFieldError(field, { ...parsed, armIndex });
        if (parsed.error === "emptyArm") {
          field.select();
        } else {
          field.setSelectionRange(parsed.start, parsed.end);
        }
        return;
      }
      if (parsed.durations.length > MAX_OBSERVATIONS_PER_ARM) {
        reportFieldError(field, { error: "armTooLarge", armIndex, total: parsed.durations.length });
        return;
      }
      arms.push(parsed);
    }
    const [control, treatment, ...additional] = arms;
    setFieldError(undefined);
    setFollowUpEnd({
      control: lastObservation(control),
      treatment: lastObservation(treatment),
      additional: additional.map(lastObservation)
    });
    return submitAnalysis({
      control_arm: control,
      treatment_arm: treatment,
      additional_arms: additional,
      test_type: testType,
      ...(testType === "fleming_harrington" ? { fh_rho: Number(fhRho), fh_gamma: Number(fhGamma) } : {}),
      alpha: Number(alpha)
    });
  }

  const armLabels = [
    t("results.survivalResults.controlLabel"),
    t("results.survivalResults.treatmentLabel"),
    ...additionalArmsText.map((_, index) => t("results.survivalResults.additionalArmLabel", { index: index + 3 }))
  ];
  const [controlLabel, treatmentLabel] = armLabels;
  const locale = i18n.resolvedLanguage;
  const limit = formatCount(MAX_OBSERVATIONS_PER_ARM, locale);
  const error = fieldError ? t(`results.survivalResults.validation.${fieldError.error}`, {
    arm: "armIndex" in fieldError ? armLabels[fieldError.armIndex] : undefined,
    line: "line" in fieldError ? formatCount(fieldError.line, locale) : undefined,
    total: "total" in fieldError ? formatCount(fieldError.total, locale) : undefined,
    limit
  }) : requestError;
  const ciLabel = analysis ? t("results.survivalResults.curve.ci", {
    percent: formatSurvivalConfidencePercent(Number(alpha))
  }) : "";
  const unroundedChiSquare = analysis?.chi_square_unrounded;
  const chiSquareText = analysis ? formatStat(unroundedChiSquare ?? analysis.chi_square) : "";
  const curves = analysis ? [
    { label: controlLabel, points: analysis.control_curve, followUpEnd: followUpEnd.control },
    { label: treatmentLabel, points: analysis.treatment_curve, followUpEnd: followUpEnd.treatment },
    ...(analysis.additional_arm_curves ?? []).map((points, index) => ({
      label: armLabels[index + 2],
      points,
      followUpEnd: followUpEnd.additional[index]
    }))
  ] : [];

  return (
    <form className="card" onSubmit={(event) => {
      event.preventDefault();
      void runAnalysis(event.currentTarget);
    }}>
      <h3>{t("results.survivalResults.title")}</h3>
      <p className="muted">{t("results.survivalResults.description")}</p>
      <div onChange={clearResult} style={{ display: "grid", gap: "var(--space-3)", marginTop: "var(--space-4)" }}>
        <div className="field">
          <label htmlFor="survival-control">{controlLabel}</label>
          <textarea
            {...fieldAttributes("survival-control", "survival-data-help")}
            rows={5}
            value={controlText}
            placeholder={t("results.survivalResults.controlPlaceholder")}
            onChange={(event) => setControlText(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="survival-treatment">{treatmentLabel}</label>
          <textarea
            {...fieldAttributes("survival-treatment", "survival-data-help")}
            rows={5}
            value={treatmentText}
            placeholder={t("results.survivalResults.treatmentPlaceholder")}
            onChange={(event) => setTreatmentText(event.target.value)}
          />
        </div>
        {additionalArmsText.map((text, index) => (
          <div className="field" key={index}>
            <label htmlFor={`survival-additional-${index}`}>
              {armLabels[index + 2]}
            </label>
            <textarea
              {...fieldAttributes(`survival-additional-${index}`, "survival-data-help")}
              rows={5}
              value={text}
              placeholder={t("results.survivalResults.treatmentPlaceholder")}
              onChange={(event) =>
                setAdditionalArmsText((current) =>
                  current.map((value, i) => (i === index ? event.target.value : value))
                )
              }
            />
            <div className="actions" style={{ marginTop: "var(--space-2)" }}>
              <button
                className="btn ghost"
                type="button"
                onClick={() => {
                  setAdditionalArmsText((current) => current.filter((_, i) => i !== index));
                  clearResult();
                }}
              >
                {t("results.survivalResults.removeArm")}
              </button>
            </div>
          </div>
        ))}
        {additionalArmsText.length < MAX_ADDITIONAL_ARMS && testType !== "cox" ? (
          <div className="actions">
            <button
              className="btn ghost"
              type="button"
              onClick={() => {
                setAdditionalArmsText((current) => [...current, ""]);
                clearResult();
              }}
            >
              {t("results.survivalResults.addArm")}
            </button>
          </div>
        ) : null}
        <p className="muted" id="survival-data-help">
          {t("results.survivalResults.dataHelp", { limit })}
        </p>
        <div className="field" style={{ maxWidth: "320px" }}>
          <label htmlFor="survival-test-type">{t("results.survivalResults.testTypeLabel")}</label>
          <select
            {...fieldAttributes("survival-test-type", testType === "cox" ? "survival-cox-help" : undefined)}
            value={testType}
            onChange={(event) => setTestType(event.target.value as SurvivalTestType)}
          >
            <option value="log_rank">{t("results.survivalResults.testType.log_rank")}</option>
            <option value="fleming_harrington">{t("results.survivalResults.testType.fleming_harrington")}</option>
            <option value="cox">{t("results.survivalResults.testType.cox")}</option>
          </select>
        </div>
        {testType === "cox" ? <p className="muted" id="survival-cox-help">{t("results.survivalResults.coxHelp")}</p> : null}
        {testType === "fleming_harrington" ? (
          <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap" }}>
            <div className="field" style={{ maxWidth: "160px" }}>
              <label htmlFor="survival-fh-rho">{t("results.survivalResults.rhoLabel")}</label>
              <input
                id="survival-fh-rho"
                type="number"
                min="0"
                max="4"
                step="any"
                required
                value={fhRho}
                onChange={(event) => setFhRho(event.target.value)}
              />
            </div>
            <div className="field" style={{ maxWidth: "160px" }}>
              <label htmlFor="survival-fh-gamma">{t("results.survivalResults.gammaLabel")}</label>
              <input
                id="survival-fh-gamma"
                type="number"
                min="0"
                max="4"
                step="any"
                required
                value={fhGamma}
                onChange={(event) => setFhGamma(event.target.value)}
              />
            </div>
            <p className="muted" style={{ alignSelf: "end" }}>{t("results.survivalResults.fhHelp")}</p>
          </div>
        ) : null}
        <div className="field" style={{ maxWidth: "220px" }}>
          <label htmlFor="survival-alpha">{t("results.survivalResults.alphaLabel")}</label>
          <input
            id="survival-alpha"
            type="number"
            min="0.001"
            max="0.1"
            step="any"
            required
            value={alpha}
            onChange={(event) => setAlpha(event.target.value)}
          />
        </div>
      </div>
      <div className="actions" style={{ marginTop: "var(--space-4)" }}>
        <button className="btn secondary" type="submit" disabled={loading}>
          {loading ? t("results.survivalResults.analyzing") : t("results.survivalResults.analyzeButton")}
        </button>
      </div>
      {error ? <div className="error" role="alert" id="survival-error">{error}</div> : null}
      {analysis ? (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: "var(--space-4)", marginTop: "var(--space-4)" }}>
          <div
            className="callout"
            style={{
              borderColor: analysis.is_significant ? "var(--color-success)" : "var(--color-warning)",
              background: analysis.is_significant ? "var(--color-success-light)" : "var(--color-warning-light)"
            }}
          >
            <Icon name={analysis.is_significant ? "check" : "info"} className="icon icon-inline" />
            <div style={{ display: "grid", gap: "6px" }}>
              <strong>{analysis.verdict}</strong>
              <span>{analysis.interpretation}</span>
            </div>
          </div>
          <div style={{ display: "grid", gap: "var(--space-3)", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))" }}>
            {analysis.hazard_ratio != null ? (
              <div className="card">
                <strong>{t("results.survivalResults.results.hazardRatio", { ci: ciLabel })}</strong>
                <div style={{ marginTop: "8px" }}>
                  {formatRatio(analysis.hazard_ratio)}{" "}
                  <span className="muted">
                    [{formatRatio(analysis.hazard_ratio_ci_lower)}, {formatRatio(analysis.hazard_ratio_ci_upper)}]
                  </span>
                </div>
              </div>
            ) : null}
            <div className="card">
              <strong>
                {analysis.test_type === "cox"
                  ? t("results.survivalResults.statistic.waldChiSquare")
                  : t("results.survivalResults.statistic.chiSquare")}
              </strong>
              <div style={{ marginTop: "8px" }}>{chiSquareText}</div>
              {unroundedChiSquare != null && String(unroundedChiSquare) !== chiSquareText && (
                <details style={{ marginTop: "var(--space-2)", fontSize: "var(--font-size-sm)", overflowWrap: "anywhere" }}>
                  <summary style={{ cursor: "pointer" }}>{t("results.survivalResults.statistic.unrounded")}</summary>
                  <bdi dir="ltr">{String(unroundedChiSquare)}</bdi>
                </details>
              )}
            </div>
            <div className="card">
              <strong>{t("results.survivalResults.results.degreesOfFreedom")}</strong>
              <div style={{ marginTop: "8px" }}>{analysis.degrees_of_freedom}</div>
            </div>
            <div className="card">
              <strong>{t("results.survivalResults.results.pValue")}</strong>
              <div style={{ marginTop: "8px" }}>{formatPValueAtAlpha(analysis.p_value, Number(alpha), analysis.is_significant)}</div>
            </div>
            <div className="card">
              <strong>{t("results.survivalResults.results.observedControl")}</strong>
              <div style={{ marginTop: "8px" }}>
                {analysis.observed_control} / {formatExpectedEvents(analysis.expected_control, analysis.observed_control)}
              </div>
            </div>
            <div className="card">
              <strong>{t("results.survivalResults.results.observedTreatment")}</strong>
              <div style={{ marginTop: "8px" }}>
                {analysis.observed_treatment} / {formatExpectedEvents(analysis.expected_treatment, analysis.observed_treatment)}
              </div>
            </div>
            <div className="card">
              <strong>{t("results.survivalResults.results.sampleSize")}</strong>
              <div style={{ marginTop: "8px" }}>
                {analysis.n_control} / {analysis.n_treatment}
              </div>
            </div>
          </div>
          {analysis.arm_summaries && analysis.arm_summaries.length > 2 ? (
            <div className="card">
              <strong>{t("results.survivalResults.armSummaries.title")}</strong>
              <div style={{ overflowX: "auto", marginTop: "var(--space-3)" }}>
                <table>
                  <thead>
                    <tr>
                      <th>{t("results.survivalResults.armSummaries.arm")}</th>
                      <th>{t("results.survivalResults.armSummaries.n")}</th>
                      <th>{t("results.survivalResults.armSummaries.observedExpected")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analysis.arm_summaries.map((summary, index) => (
                      <tr key={index}>
                        <td>{curves[index].label}</td>
                        <td>{summary.n}</td>
                        <td>
                          {summary.observed} / {formatExpectedEvents(summary.expected, summary.observed)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
          <SurvivalCurveChart
            series={buildSurvivalSeries(curves)}
            armLabels={curves.map(arm => arm.label)}
            ariaLabel={t("results.survivalResults.chart.ariaLabel")}
            timeAxisLabel={t("results.survivalResults.chart.timeAxis")}
            survivalAxisLabel={t("results.survivalResults.chart.survivalAxis")}
          />
          <div style={{ display: "grid", gap: "var(--space-3)", gridTemplateColumns: "repeat(auto-fit, minmax(min(280px, 100%), 1fr))" }}>
            {curves.map(arm => (
              <CurveTable
                key={arm.label}
                points={arm.points}
                caption={arm.label}
                ciLabel={ciLabel}
                followUpEnd={arm.followUpEnd}
              />
            ))}
          </div>
        </div>
      ) : null}
    </form>
  );
}
