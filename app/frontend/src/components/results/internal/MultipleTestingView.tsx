import { useLayoutEffect, useRef } from "react";

import { t } from "../../../i18n";
import type { MultipleTestingResponse } from "../../../lib/api";
import Icon from "../../Icon";

export type MetricRow = {
  id: number;
  label: string;
  // A number input exposes an empty string for both an empty field and unfinished text such as "1e".
  pValue: string | null; // null retains the browser's badInput state.
};

type MultipleTestingViewProps = {
  metrics: MetricRow[];
  maxMetrics: number;
  fieldErrors: ReadonlyMap<string, string>;
  method: "bh" | "holm";
  level: string;
  onChangeMetric: (index: number, change: Partial<Pick<MetricRow, "label" | "pValue">>) => void;
  onAddMetric: () => void;
  onRemoveMetric: (index: number) => void;
  onChangeMethod: (value: "bh" | "holm") => void;
  onChangeLevel: (value: string) => void;
  onRun: () => void;
  canRun: boolean;
  loading: boolean;
  error: string;
  result: MultipleTestingResponse | null;
};

const cellStyle = { padding: "8px 12px", borderBottom: "1px solid var(--color-border-soft)", textAlign: "left" as const };

function controlInRow(control: string, index: number): string {
  return t("results.multipleTesting.controlInRow", { control, row: index + 1 });
}

function formatAdjustedPValue(metric: MultipleTestingResponse["results"][number], level: number): string {
  // Older servers rounded to six decimals after deciding. Show the known bound when rounding hides the decision.
  if (metric.rejected !== (metric.adjusted_p_value <= level)) {
    return metric.rejected ? `≤ ${level}` : `> ${level}`;
  }
  if (metric.adjusted_p_value === 0 && metric.p_value > 0) return `≤ ${Math.min(level, 0.5e-6)}`;
  return String(metric.adjusted_p_value);
}

export default function MultipleTestingView({
  metrics,
  maxMetrics,
  fieldErrors,
  method,
  level,
  onChangeMetric,
  onAddMetric,
  onRemoveMetric,
  onChangeMethod,
  onChangeLevel,
  onRun,
  canRun,
  loading,
  error,
  result
}: MultipleTestingViewProps) {
  const rowsRef = useRef<HTMLDivElement>(null);
  const rowToFocus = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (rowToFocus.current === null) return;
    const index = Math.min(rowToFocus.current, metrics.length - 1);
    rowsRef.current?.querySelector<HTMLInputElement>(`#mt-label-${index}`)?.focus();
    rowToFocus.current = null;
  }, [metrics.length]);

  const metricLabel = t("results.multipleTesting.columns.metric");
  const pValueLabel = t("results.observedResults.cards.pValue");
  const removeLabel = t("results.multipleTesting.removeMetric");
  function fieldAttributes(id: string) {
    return fieldErrors.has(id) ? { id, "aria-invalid": true, "aria-describedby": `${id}-error` } : { id };
  }

  // Raw p-values retain the precision of the submitted metrics even when the API rounds the cutoff.
  const cutoff = result?.results.reduce((max, metric) => metric.rejected ? Math.max(max, metric.p_value) : max, 0);
  return (
    <div className="card">
      <h3>{t("results.multipleTesting.title")}</h3>
      <p className="muted">{t("results.multipleTesting.description")}</p>

      <div ref={rowsRef} style={{ display: "grid", gap: "8px", marginTop: "var(--space-3)" }}>
        {metrics.map((metric, index) => (
          <div key={metric.id} style={{ display: "grid", gridTemplateColumns: "1fr 140px auto", gap: "8px", alignItems: "end" }}>
            <div className="field">
              {index === 0 ? <label htmlFor={`mt-label-${index}`}>{metricLabel}</label> : null}
              <input
                {...fieldAttributes(`mt-label-${index}`)} type="text" placeholder={t("results.multipleTesting.metricLabelPlaceholder")}
                aria-label={controlInRow(metricLabel, index)}
                value={metric.label} onChange={(event) => onChangeMetric(index, { label: event.target.value })}
              />
            </div>
            <div className="field">
              {index === 0 ? <label htmlFor={`mt-pvalue-${index}`}>{pValueLabel}</label> : null}
              <input
                {...fieldAttributes(`mt-pvalue-${index}`)} type="number" min="0" max="1" step="any" inputMode="decimal"
                aria-label={controlInRow(pValueLabel, index)} placeholder={t("results.multipleTesting.pValuePlaceholder")}
                value={metric.pValue ?? ""} onInput={(event) => {
                  const input = event.currentTarget;
                  onChangeMetric(index, { pValue: input.validity.badInput ? null : input.value });
                }}
              />
            </div>
            <button className="btn ghost" type="button" disabled={metrics.length <= 1} aria-label={controlInRow(removeLabel, index)}
              onClick={() => {
                rowToFocus.current = index;
                onRemoveMetric(index);
              }}>
              <Icon name="trash" className="icon icon-inline" />
            </button>
          </div>
        ))}
      </div>

      <div className="actions" style={{ marginTop: "var(--space-2)" }}>
        <button className="btn ghost" type="button" disabled={metrics.length >= maxMetrics}
          onClick={() => {
            rowToFocus.current = metrics.length;
            onAddMetric();
          }}>
          <Icon name="plus" className="icon icon-inline" />
          {t("results.multipleTesting.addMetric")}
        </button>
        {metrics.length >= maxMetrics && <span className="muted">{t("results.multipleTesting.metricLimit", { limit: maxMetrics })}</span>}
      </div>

      <div className="two-col" style={{ marginTop: "var(--space-3)" }}>
        <div className="field">
          <label htmlFor="mt-method">{t("results.multipleTesting.methodLabel")}</label>
          <select id="mt-method" value={method} onChange={(event) => onChangeMethod(event.target.value === "holm" ? "holm" : "bh")}>
            <option value="bh">{t("results.multipleTesting.method.bh")}</option>
            <option value="holm">{t("results.multipleTesting.method.holm")}</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="mt-level">{method === "bh" ? t("results.multipleTesting.levelLabelFdr") : t("results.multipleTesting.levelLabelFwer")}</label>
          <input {...fieldAttributes("mt-level")} type="number" min="0" max="1" step="any" inputMode="decimal" value={level} onChange={(event) => onChangeLevel(event.target.value)} />
        </div>
      </div>

      <div className="actions" style={{ marginTop: "var(--space-3)" }}>
        <button className="btn secondary" type="button" onClick={onRun} disabled={!canRun || loading}>
          {loading ? t("results.multipleTesting.running") : t("results.multipleTesting.runButton")}
        </button>
        {!canRun && fieldErrors.size === 0 && <span className="muted">{t("results.multipleTesting.needMetrics")}</span>}
        {fieldErrors.size > 0 && (
          <ul>
            {Array.from(fieldErrors, ([id, message]) => (
              <li key={id}><a href={`#${id}`} id={`${id}-error`}>{message}</a></li>
            ))}
          </ul>
        )}
      </div>

      {error ? <div className="error">{error}</div> : null}

      {result ? (
        <div style={{ marginTop: "var(--space-4)" }}>
          <div className="callout" style={{ background: "var(--color-surface-muted)", borderColor: "var(--color-border-soft)" }}>
            <Icon name="info" className="icon icon-inline" />
            <div style={{ display: "grid", gap: "4px" }}>
              <strong>{t("results.multipleTesting.summary", { rejected: String(result.num_rejected), total: String(result.num_tests), level: String(result.level) })}</strong>
              {result.num_rejected > 0 ? <span>{t("results.multipleTesting.criticalValue", { value: String(cutoff) })}</span> : null}
            </div>
          </div>
          <div style={{ overflowX: "auto", marginTop: "var(--space-3)" }}>
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  <th style={cellStyle}>{metricLabel}</th>
                  <th style={cellStyle}>{pValueLabel}</th>
                  <th style={cellStyle}>{t("results.multipleTesting.columns.adjusted")}</th>
                  <th style={cellStyle}>{t("results.multipleTesting.columns.decision")}</th>
                </tr>
              </thead>
              <tbody>
                {result.results.map((metric, index) => (
                  <tr key={`${metric.label}-${index}`} style={metric.rejected ? { fontWeight: 600 } : undefined}>
                    <td style={cellStyle}>{metric.label}</td>
                    <td style={cellStyle}>{String(metric.p_value)}</td>
                    <td style={cellStyle}>{formatAdjustedPValue(metric, result.level)}</td>
                    <td style={cellStyle}>
                      {metric.rejected ? (
                        <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", color: "var(--color-success)" }}>
                          <Icon name="check" className="icon icon-inline" />
                          {t("results.multipleTesting.decision.significant")}
                        </span>
                      ) : (
                        <span className="muted">{t("results.multipleTesting.decision.notSignificant")}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
