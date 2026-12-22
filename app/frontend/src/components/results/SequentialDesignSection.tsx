import { Suspense } from "react";
import { useTranslation } from "react-i18next";

import { formatCount, formatSensitivityNumber, formatSequentialInflation, formatSequentialValue } from "../../lib/formatNumber";
import { sampleSizeBasis } from "../../lib/plannedDesign";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import Icon from "../Icon";
import { lazyPanel } from "../PanelRecovery";
import ScrollableTable from "../ScrollableTable";
import ChartLoading from "./ChartLoading";
import styles from "./SequentialDesignSection.module.css";

const SequentialBoundaryChart = lazyPanel(() => import("../SequentialBoundaryChart"));

type SequentialBoundary = {
  alpha_spent: number;
  info_fraction: number;
  look: number;
  lower_boundary_z: number;
  sample_size_cumulative: number;
  upper_boundary_z: number;
};

function boundaryNumber(value: unknown): number {
  return typeof value === "number" || (typeof value === "string" && value.trim() !== "")
    ? Number(value)
    : NaN;
}

function readSequentialBoundaries(rows: Record<string, unknown>[] | null | undefined): SequentialBoundary[] {
  if (!Array.isArray(rows) || rows.length < 2) return [];
  const boundaries: SequentialBoundary[] = [];
  let previousFraction = 0;
  let previousAlpha = 0;
  for (const [index, row] of rows.entries()) {
    if (!row || typeof row !== "object") return [];
    const look = boundaryNumber(row.look ?? index + 1);
    const fraction = boundaryNumber(row.info_fraction ?? look / rows.length);
    const alpha = boundaryNumber(row.alpha_spent ?? row.cumulative_alpha_spent);
    const upper = boundaryNumber(row.upper_boundary_z ?? row.z_boundary);
    const lower = boundaryNumber(row.lower_boundary_z ?? -upper);
    const final = index === rows.length - 1;
    if (look !== index + 1 || !(fraction > previousFraction && fraction <= 1) ||
        (final && fraction !== 1) || (row.is_final != null && row.is_final !== final) ||
        !(alpha >= previousAlpha && alpha <= 1) || !Number.isFinite(upper) || upper < 0 ||
        !Number.isFinite(lower) || lower > 0) return [];
    boundaries.push({
      look, info_fraction: fraction, alpha_spent: alpha, upper_boundary_z: upper, lower_boundary_z: lower,
      sample_size_cumulative: boundaryNumber(row.sample_size_cumulative)
    });
    previousFraction = fraction;
    previousAlpha = alpha;
  }
  return boundaries;
}

export default function SequentialDesignSection() {
  const { t } = useTranslation();
  const analysisResult = useAnalysisStore((state) => state.analysisResult);
  const selectedHistoryAnalysis = useProjectStore((state) => state.selectedHistoryRun?.analysis ?? null);
  const displayedAnalysis = selectedHistoryAnalysis ?? analysisResult;
  if (!displayedAnalysis?.report) {
    return null;
  }

  const {
    sequential_boundaries: rows,
    sequential_inflation_factor: inflation,
    sequential_adjusted_sample_size: sampleSize
  } = displayedAnalysis.calculations;
  const sequentialBoundaries = readSequentialBoundaries(rows);
  if (sequentialBoundaries.length === 0) {
    const hasPlan = rows?.length || inflation != null || sampleSize != null;
    return (
      <div className="callout">
        <Icon name="info" className="icon icon-inline" />
        <span>{hasPlan ? t("results.sequentialDesign.incomplete") : t("results.sequentialDesign.unavailable")}</span>
      </div>
    );
  }

  const { experiment_design: design, calculations } = displayedAnalysis.report;
  const basis = sampleSizeBasis(displayedAnalysis.calculations, design?.traffic_split, calculations, design?.variants?.length);
  const unit = basis === "average" ? t("livePreview.averageUsersPerVariant")
    : basis === "perVariant" ? t("results.sequentialDesign.perVariant") : "";

  const title = t("results.sequentialDesign.title");
  return (
    <div className="card">
      <h3>{title}</h3>
      {sampleSize != null && Number.isSafeInteger(sampleSize) && sampleSize > 0 ? (
        <p className="muted">
          {t("results.sequentialDesign.adjustedSampleSize")} <strong>{formatCount(sampleSize)}</strong>{unit && ` ${unit}`}
          {inflation != null && Number.isFinite(inflation) && inflation >= 1
            ? ` (${t("results.sequentialDesign.moreThanFixedHorizon", { percent: formatSequentialInflation(inflation) })})`
            : null}
        </p>
      ) : null}
      <div style={{ marginTop: "16px" }}>
        <Suspense fallback={<ChartLoading height="240px" />}>
          <SequentialBoundaryChart boundaries={sequentialBoundaries} />
        </Suspense>
      </div>
      <ScrollableTable
        className={styles.grid}
        label={title}
        columns={[
          t("results.sequentialDesign.columns.look"),
          t("results.sequentialDesign.columns.infoFraction"),
          t("results.sequentialDesign.columns.cumulativeAlphaSpent"),
          t("results.sequentialDesign.columns.lowerBoundary"),
          t("results.sequentialDesign.columns.upperBoundary")
        ]}
      >
        {sequentialBoundaries.map(boundary => (
          <tr key={boundary.look}>
            <th scope="row">{boundary.look}</th>
            <td>{formatSensitivityNumber(boundary.info_fraction, "percent")}</td>
            <td>{formatSequentialValue(boundary.alpha_spent, 4)}</td>
            <td>{formatSequentialValue(boundary.lower_boundary_z, 2)}</td>
            <td>{formatSequentialValue(boundary.upper_boundary_z, 2)}</td>
          </tr>
        ))}
      </ScrollableTable>
      <p className="muted" style={{ marginTop: "12px" }}>
        {t("results.sequentialDesign.footer")}
      </p>
    </div>
  );
}
