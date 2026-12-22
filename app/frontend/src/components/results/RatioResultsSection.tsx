import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { ResultsAnalysisResponse } from "../../lib/experiment";
import { formatPValueAtAlpha, formatStat } from "../../lib/formatNumber";
import Icon from "../Icon";
import { isResultsAnalysis } from "./experimentResultValidation";
import { parseNumericCells } from "./observedResultsShared";
import { useResultsRequest } from "./useResultsRequest";

type RatioResultsSectionProps = {
  onResultsAnalysisChange?: (analysis: ResultsAnalysisResponse | null) => void;
};

function formatResultNumber(value: number | null): string {
  return value == null ? "—" : formatStat(value, 6);
}

export default function RatioResultsSection({ onResultsAnalysisChange }: RatioResultsSectionProps) {
  const { t } = useTranslation();
  const [controlNumeratorsText, setControlNumeratorsText] = useState("");
  const [controlDenominatorsText, setControlDenominatorsText] = useState("");
  const [treatmentNumeratorsText, setTreatmentNumeratorsText] = useState("");
  const [treatmentDenominatorsText, setTreatmentDenominatorsText] = useState("");
  const [alpha, setAlpha] = useState("0.05");
  const parsedAlpha = Number(alpha);
  const alphaValue = Number.isFinite(parsedAlpha) ? parsedAlpha : 0.05;
  const { analysis, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<ResultsAnalysisResponse>(
    "/api/v1/results/ratio", t("results.ratioResults.validation.analysisUnavailable"), {
      isAnalysis: value => isResultsAnalysis(value, "ratio"),
      onAnalysisChange: onResultsAnalysisChange
    }
  );

  function changeInput(setValue: (value: string) => void, value: string) {
    setValue(value);
    if (analysis || loading || error) resetAnalysis();
  }

  function runAnalysis() {
    const controlNumerators = parseNumericCells(controlNumeratorsText);
    const controlDenominators = parseNumericCells(controlDenominatorsText);
    const treatmentNumerators = parseNumericCells(treatmentNumeratorsText);
    const treatmentDenominators = parseNumericCells(treatmentDenominatorsText);
    if (
      controlNumerators === null ||
      controlDenominators === null ||
      treatmentNumerators === null ||
      treatmentDenominators === null
    ) {
      resetAnalysis(t("results.ratioResults.validation.parseError"));
      return;
    }
    if (
      controlNumerators.length !== controlDenominators.length ||
      treatmentNumerators.length !== treatmentDenominators.length
    ) {
      resetAnalysis(t("results.ratioResults.validation.lengthMismatch"));
      return;
    }
    return submitAnalysis({
      control_arm: { numerators: controlNumerators, denominators: controlDenominators },
      treatment_arm: { numerators: treatmentNumerators, denominators: treatmentDenominators },
      alpha: alphaValue
    });
  }

  const armFields: Array<{
    id: string;
    labelKey: string;
    value: string;
    onChange: (value: string) => void;
  }> = [
    { id: "ratio-control-numerators", labelKey: "results.ratioResults.controlNumeratorsLabel", value: controlNumeratorsText, onChange: setControlNumeratorsText },
    { id: "ratio-control-denominators", labelKey: "results.ratioResults.controlDenominatorsLabel", value: controlDenominatorsText, onChange: setControlDenominatorsText },
    { id: "ratio-treatment-numerators", labelKey: "results.ratioResults.treatmentNumeratorsLabel", value: treatmentNumeratorsText, onChange: setTreatmentNumeratorsText },
    { id: "ratio-treatment-denominators", labelKey: "results.ratioResults.treatmentDenominatorsLabel", value: treatmentDenominatorsText, onChange: setTreatmentDenominatorsText }
  ];
  const lower = analysis?.ci_lower;
  const upper = analysis?.ci_upper;
  const formatEstimate = lower != null && upper != null && lower !== upper
    && formatResultNumber(lower) === formatResultNumber(upper)
    ? String
    : formatResultNumber;
  const power = analysis?.power_achieved ?? null;
  const compactPower = formatResultNumber(power);
  const displayedPower = compactPower === "1" && power !== 1 ? String(power) : compactPower;

  return (
    <div className="card">
      <h3>{t("results.ratioResults.title")}</h3>
      <p className="muted">{t("results.ratioResults.description")}</p>
      <div style={{ display: "grid", gap: "var(--space-3)", marginTop: "var(--space-4)" }}>
        <div style={{ display: "grid", gap: "var(--space-3)", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
          {armFields.map((field) => (
            <div className="field" key={field.id}>
              <label htmlFor={field.id}>{t(field.labelKey)}</label>
              <textarea
                id={field.id}
                rows={5}
                value={field.value}
                placeholder={t("results.ratioResults.valuesPlaceholder")}
                onChange={(event) => changeInput(field.onChange, event.target.value)}
              />
            </div>
          ))}
        </div>
        <p className="muted">{t("results.ratioResults.valuesHelp")}</p>
        <div className="field" style={{ maxWidth: "220px" }}>
          <label htmlFor="ratio-alpha">{t("results.ratioResults.alphaLabel")}</label>
          <input id="ratio-alpha" type="number" min="0.001" max="0.1" step="0.001" value={alpha} onChange={(event) => changeInput(setAlpha, event.target.value)} />
        </div>
      </div>
      <div className="actions" style={{ marginTop: "var(--space-4)" }}>
        <button className="btn secondary" type="button" onClick={() => void runAnalysis()} disabled={loading}>
          {loading ? t("results.ratioResults.analyzing") : t("results.ratioResults.analyzeButton")}
        </button>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {analysis ? (
        <div style={{ display: "grid", gap: "var(--space-4)", marginTop: "var(--space-4)" }}>
          <div className="callout" style={{ borderColor: analysis.is_significant ? "var(--color-success)" : "var(--color-warning)", background: analysis.is_significant ? "var(--color-success-light)" : "var(--color-warning-light)" }}>
            <Icon name={analysis.is_significant ? "check" : "info"} className="icon icon-inline" />
            <div style={{ display: "grid", gap: "6px" }}><strong>{analysis.verdict}</strong><span>{analysis.interpretation}</span></div>
          </div>
          <div style={{ display: "grid", gap: "var(--space-3)", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))" }}>
            <div className="card">
              <strong>{t("results.ratioResults.results.effect")}</strong>
              <div style={{ marginTop: "8px" }}>{formatEstimate(analysis.observed_effect)} <span className="muted">
                {t("results.observedResults.cards.ciLabel", { percent: formatStat(analysis.ci_level * 100, 15) })}: [{formatEstimate(analysis.ci_lower)}, {formatEstimate(analysis.ci_upper)}]
              </span></div>
            </div>
            <div className="card"><strong>{t("results.ratioResults.results.relativeEffect")}</strong><div style={{ marginTop: "8px" }}>{analysis.observed_effect_relative == null ? "—" : `${formatResultNumber(analysis.observed_effect_relative)}%`}</div></div>
            <div className="card">
              <strong>{t("results.ratioResults.results.pValue")}</strong>
              <div style={{ marginTop: "8px" }}>{analysis.p_value == null || analysis.is_significant == null
                ? "—" : formatPValueAtAlpha(analysis.p_value, alphaValue, analysis.is_significant)}</div>
            </div>
            <div className="card"><strong>{t("results.ratioResults.results.testStatistic")}</strong><div style={{ marginTop: "8px" }}>{formatResultNumber(analysis.test_statistic)}</div></div>
            <div className="card"><strong>{t("results.ratioResults.results.power")}</strong><div style={{ marginTop: "8px" }}>{displayedPower}</div></div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
