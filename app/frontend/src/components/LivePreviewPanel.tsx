import { useTranslation } from "react-i18next";

import type { CalculationResponse } from "../lib/experiment";
import { formatCount, formatDailyTraffic, formatReductionPercent } from "../lib/formatNumber";
import { plannedDesignSize, sampleSizeBasis } from "../lib/plannedDesign";
import Spinner from "./Spinner";

type LivePreviewPanelProps = {
  result: CalculationResponse | null;
  trafficSplit?: number[];
  isLoading: boolean;
  error: string | null;
};

export default function LivePreviewPanel({ result, trafficSplit, isLoading, error }: LivePreviewPanelProps) {
  const { t } = useTranslation();
  // With interim looks the preview shows the sequential maximum, like the report will.
  const planned = result ? plannedDesignSize(result) : null;
  const basis = result ? sampleSizeBasis(result, trafficSplit) : "unknown";
  const sampleSizeTitle = t({
    average: "results.sensitivityOverview.sampleSizeBreakdown.average",
    perVariant: "livePreview.sampleSizeTitle",
    unknown: "livePreview.sampleSize"
  }[basis]);
  const sampleSizeUnit = t({
    average: "livePreview.averageUsersPerVariant",
    perVariant: "livePreview.usersPerVariant",
    unknown: "livePreview.users"
  }[basis]);
  const hasCupedEstimate = result?.cuped_sample_size_per_variant !== null && result?.cuped_sample_size_per_variant !== undefined;
  const hasClusterDesign =
    result?.design_effect !== null &&
    result?.design_effect !== undefined &&
    result?.clusters_per_variant !== null &&
    result?.clusters_per_variant !== undefined;

  function formatDuration(days: number): string {
    if (days < 1) {
      return t("livePreview.underOneDay");
    }

    return t("livePreview.days", { count: days });
  }

  return (
    <div className="live-preview-panel" aria-live="polite">
      <div className="live-preview-header">
        <span className="live-preview-label">{t("livePreview.label")}</span>
        {isLoading ? (
          <span className="live-preview-status">
            <Spinner />
            {t("livePreview.updating")}
          </span>
        ) : null}
      </div>

      {error ? (
        <span className="live-preview-message live-preview-error">{t(error)}</span>
      ) : result && planned ? (
        <>
          <div className="live-preview-cards">
            <div className="live-preview-card">
              <span className="preview-title">{sampleSizeTitle}</span>
              <span className="preview-value">{formatCount(planned.sampleSizePerVariant)}</span>
              <span className="preview-unit">
                {planned.sequential
                  ? `${sampleSizeUnit} · ${t("results.sequentialDesign.maximumLabel")}`
                  : sampleSizeUnit}
              </span>
            </div>
            <div className="live-preview-card">
              <span className="preview-title">{t("livePreview.durationTitle")}</span>
              <span className="preview-value">{formatDuration(planned.estimatedDurationDays)}</span>
              <span className="preview-unit">
                {planned.sequential
                  ? `${t("livePreview.durationMeta")} · ${t("results.sequentialDesign.maximumLabel")}`
                  : t("livePreview.durationMeta")}
              </span>
            </div>
            {hasCupedEstimate ? (
              <div className="live-preview-card">
                <span className="preview-title">{t("livePreview.cupedTitle")}</span>
                <span className="preview-value">{result.cuped_sample_size_per_variant != null ? formatCount(result.cuped_sample_size_per_variant) : ""}</span>
                <span className="preview-unit">{sampleSizeUnit}</span>
              </div>
            ) : null}
            {result.results.allocated_daily_traffic !== null && result.results.allocated_daily_traffic !== undefined ? (
              <div className="live-preview-card">
                <span className="preview-title">{t("livePreview.allocatedTrafficTitle")}</span>
                <span className="preview-value">{formatDailyTraffic(result.results.allocated_daily_traffic)}</span>
                <span className="preview-unit">{t("livePreview.allocatedTrafficUnit")}</span>
              </div>
            ) : null}
          </div>
          {hasCupedEstimate && result.cuped_variance_reduction_pct !== null && result.cuped_variance_reduction_pct !== undefined ? (
            <span className="preview-badge">{t("livePreview.varianceReductionBadge", { pct: formatReductionPercent(result.cuped_variance_reduction_pct) })}</span>
          ) : null}
          {result.bonferroni_note ? <span className="preview-badge">{t("livePreview.bonferroniBadge")}</span> : null}
          {hasClusterDesign ? (
            <span className="preview-badge">
              {t("livePreview.clusterDesignBadge", {
                deff: result.design_effect?.toFixed(2),
                clusters: planned.clustersPerVariant != null ? formatCount(planned.clustersPerVariant) : "",
                size: result.avg_cluster_size
              })}
            </span>
          ) : null}
        </>
      ) : !isLoading ? (
        <span className="live-preview-message">{t("livePreview.emptyHint")}</span>
      ) : null}
    </div>
  );
}
