import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { CategoricalResultsResponse } from "../../lib/generated/api-contract";
import { formatPValueAtAlpha, formatStat } from "../../lib/formatNumber";
import Icon from "../Icon";
import { isCategoricalAnalysis } from "./experimentResultValidation";
import { parseNumericCells } from "./observedResultsShared";
import { useResultsRequest } from "./useResultsRequest";

/**
 * Parse a pasted contingency table: one group per line (rows), counts per outcome level separated by
 * commas, whitespace or semicolons. Returns ``null`` for fewer than two rows or columns, ragged rows,
 * or a missing, non-integer or negative count so the caller can show a hint. The
 * server re-validates and owns the statistical degeneracy checks (empty row/column, cap).
 */
export function parseContingencyTable(raw: string): number[][] | null {
  const rows: number[][] = [];
  for (const line of raw.split(/\r\n|[\r\n]/)) {
    // Ignore blank lines, but keep tabs: a tab-only line contains empty spreadsheet cells.
    if (line.trim() === "" && !line.includes("\t")) continue;
    const row = parseNumericCells(line);
    if (!row || row.some(value => !Number.isInteger(value) || value < 0)) {
      return null;
    }
    if (rows.length > 0 && row.length !== rows[0].length) {
      return null;
    }
    rows.push(row);
  }
  return rows.length >= 2 ? rows : null;
}

/**
 * Qualitative magnitude of a Cramér's V effect size, so the raw number reads as meaning rather than an
 * opaque decimal. Uses Cohen's degrees-of-freedom-aware convention: w = V·√(min(r−1, c−1)) classified
 * against the standard w cut-offs 0.1 / 0.3 / 0.5 (Cohen, 1988). This reduces to V's own 0.1/0.3/0.5
 * cut-offs for a 2×2 table and tightens them as the table grows, matching Cohen's published V table.
 */
export function cramersVMagnitude(
  cramersV: number,
  numRows: number,
  numCols: number
): "negligible" | "small" | "medium" | "large" {
  const minDimension = Math.max(1, Math.min(numRows - 1, numCols - 1));
  const w = cramersV * Math.sqrt(minDimension);
  if (w < 0.1) {
    return "negligible";
  }
  if (w < 0.3) {
    return "small";
  }
  if (w < 0.5) {
    return "medium";
  }
  return "large";
}

type CategoricalTestType = "chi_square" | "g_test";

const CATEGORICAL_TEST_TYPES: CategoricalTestType[] = ["chi_square", "g_test"];

export default function CategoricalResultsSection() {
  const { t } = useTranslation();
  const [testType, setTestType] = useState<CategoricalTestType>("chi_square");
  const [tableText, setTableText] = useState("");
  const [alpha, setAlpha] = useState("0.05");
  const { analysis, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<CategoricalResultsResponse>(
    "/api/v1/results/categorical", t("results.categoricalResults.validation.analysisUnavailable"),
    { isAnalysis: value => isCategoricalAnalysis(value, testType) }
  );

  function runAnalysis() {
    if (tableText.trim().length === 0) {
      resetAnalysis(t("results.categoricalResults.validation.empty"));
      return;
    }
    const table = parseContingencyTable(tableText);
    if (!table) {
      resetAnalysis(t("results.categoricalResults.validation.parseError"));
      return;
    }
    const alphaValue = Number(alpha);
    return submitAnalysis({
      table,
      test_type: testType,
      alpha: Number.isFinite(alphaValue) ? alphaValue : 0.05
    });
  }

  return (
    <div className="card">
      <h3>{t("results.categoricalResults.title")}</h3>
      <p className="muted">{t("results.categoricalResults.description")}</p>
      <div onChange={() => resetAnalysis()} style={{ display: "grid", gap: "var(--space-3)", marginTop: "var(--space-4)" }}>
        <div className="field" style={{ maxWidth: "320px" }}>
          <label htmlFor="categorical-test-type">{t("results.categoricalResults.testTypeLabel")}</label>
          <select
            id="categorical-test-type"
            value={testType}
            onChange={(event) => setTestType(event.target.value as CategoricalTestType)}
          >
            {CATEGORICAL_TEST_TYPES.map((value) => (
              <option key={value} value={value}>
                {t(`results.categoricalResults.testType.${value}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="categorical-table">{t("results.categoricalResults.tableLabel")}</label>
          <textarea id="categorical-table" rows={5} value={tableText} placeholder={t("results.categoricalResults.tablePlaceholder")} onChange={(event) => setTableText(event.target.value)} />
          <p className="muted" style={{ marginTop: "var(--space-2)" }}>{t("results.categoricalResults.tableHelp")}</p>
        </div>
        <div className="field" style={{ maxWidth: "220px" }}>
          <label htmlFor="categorical-alpha">{t("results.categoricalResults.alphaLabel")}</label>
          <input id="categorical-alpha" type="number" min="0.001" max="0.1" step="0.001" value={alpha} onChange={(event) => setAlpha(event.target.value)} />
        </div>
      </div>
      <div className="actions" style={{ marginTop: "var(--space-4)" }}>
        <button className="btn secondary" type="button" onClick={() => void runAnalysis()} disabled={loading}>
          {loading ? t("results.categoricalResults.analyzing") : t("results.categoricalResults.analyzeButton")}
        </button>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {analysis ? (
        <div style={{ display: "grid", gap: "var(--space-4)", marginTop: "var(--space-4)" }}>
          <div className="callout" style={{ borderColor: analysis.is_significant ? "var(--color-success)" : "var(--color-warning)", background: analysis.is_significant ? "var(--color-success-light)" : "var(--color-warning-light)" }}>
            <Icon name={analysis.is_significant ? "check" : "info"} className="icon icon-inline" />
            <div style={{ display: "grid", gap: "6px" }}><strong>{analysis.verdict}</strong><span>{analysis.interpretation}</span></div>
          </div>
          {analysis.low_expected_warning ? (
            <div className="callout" style={{ borderColor: "var(--color-warning)", background: "var(--color-warning-light)" }}>
              <Icon name="info" className="icon icon-inline" />
              <span>{t("results.categoricalResults.lowExpectedWarning")}</span>
            </div>
          ) : null}
          <div style={{ display: "grid", gap: "var(--space-3)", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))" }}>
            <div className="card"><strong>{t(`results.categoricalResults.statistic.${analysis.test_type}`)}</strong><div style={{ marginTop: "8px" }}>{formatStat(analysis.chi_square)}</div></div>
            <div className="card"><strong>{t("results.categoricalResults.results.degreesOfFreedom")}</strong><div style={{ marginTop: "8px" }}>{analysis.degrees_of_freedom}</div></div>
            <div className="card"><strong>{t("results.categoricalResults.results.pValue")}</strong><div style={{ marginTop: "8px" }}>{formatPValueAtAlpha(analysis.p_value, Number(alpha), analysis.is_significant)}</div></div>
            <div className="card"><strong>{t("results.categoricalResults.results.cramersV")}</strong><div style={{ marginTop: "8px" }}>{formatStat(analysis.cramers_v)} <span className="muted">· {t(`results.categoricalResults.magnitude.${cramersVMagnitude(analysis.cramers_v, analysis.num_rows, analysis.num_cols)}`)}</span></div></div>
            <div className="card"><strong>{t("results.categoricalResults.results.sampleSize")}</strong><div style={{ marginTop: "8px" }}>{analysis.n_total}</div></div>
            <div className="card"><strong>{t("results.categoricalResults.results.shape")}</strong><div style={{ marginTop: "8px" }}>{analysis.num_rows}×{analysis.num_cols}</div></div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
