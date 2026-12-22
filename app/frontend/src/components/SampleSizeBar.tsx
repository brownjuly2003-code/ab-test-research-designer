import type { CSSProperties } from "react";
import { useTranslation } from "react-i18next";

import { formatCount, formatTrafficShare, trafficShares } from "../lib/formatNumber";

type SampleSizeBarProps = {
  totalSample: number;
  sampleSizePerVariant: number | null;
  projectFromSplit: boolean;
  variants: number;
  variantNames?: string[];
  trafficSplit?: number[];
};

const variantColors = [
  "var(--color-primary)",
  "var(--color-secondary)",
  "var(--color-warning)",
  "var(--color-info)",
  "var(--color-success)"
] as const;

const barShellStyle: CSSProperties = {
  display: "grid",
  gap: "12px"
};

const barStyle: CSSProperties = {
  display: "flex",
  minHeight: "18px",
  overflow: "hidden",
  borderRadius: "999px",
  background: "var(--color-surface-subtle)",
  border: "1px solid var(--color-border)"
};

const labelsStyle: CSSProperties = {
  display: "grid",
  gap: "8px",
  gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))"
};

const labelStyle: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "8px",
  fontSize: "var(--font-size-sm)",
  fontVariantNumeric: "tabular-nums"
};

const swatchStyle: CSSProperties = {
  width: "10px",
  height: "10px",
  borderRadius: "999px",
  flexShrink: 0
};

function allocateCounts(total: number, shares: number[]): number[] {
  // Give the remaining whole participants to the largest fractional shares.
  const quotas = shares.map(share => total * share);
  const counts = quotas.map(Math.floor);
  const remaining = total - counts.reduce((sum, n) => sum + n, 0);
  const remainders = quotas.map((quota, index) => ({ index, fraction: quota - counts[index] }));
  remainders.sort((left, right) => right.fraction - left.fraction);
  for (const { index } of remainders.slice(0, remaining)) counts[index] += 1;
  return counts;
}

export default function SampleSizeBar({
  totalSample,
  sampleSizePerVariant,
  projectFromSplit,
  variants,
  variantNames,
  trafficSplit
}: SampleSizeBarProps) {
  const { t } = useTranslation();
  const shares = trafficShares(trafficSplit, variants);
  const projectedCounts = projectFromSplit && Number.isSafeInteger(totalSample)
    ? allocateCounts(totalSample, shares)
    : null;
  const arms = shares.map((share, index) => {
    const name = variantNames?.[index] ?? t("results.sensitivityOverview.sampleSizeBreakdown.variant", { index: index + 1 });
    const traffic = t("results.sensitivityOverview.sampleSizeBreakdown.share", { share: formatTrafficShare(share) });
    const count = projectFromSplit ? projectedCounts?.[index] : sampleSizePerVariant;
    const users = count == null ? null : t("results.sensitivityOverview.sampleSizeBreakdown.users", {
      value: (projectedCounts ? "≈" : "") + formatCount(count)
    });
    return { share, label: users == null ? `${name}: ${traffic}` : `${name}: ${users} (${traffic})` };
  });

  return (
    <div style={barShellStyle}>
      <div style={{ color: "var(--color-text-secondary)", fontSize: "var(--font-size-sm)" }}>
        {t("results.comparison.details.totalSampleSize", { value: formatCount(totalSample) })}
      </div>
      {arms.length > 0 && (
        <div style={barStyle}>
          {arms.map(({ share, label }, index) => (
            <div key={index} style={{ flex: share, background: variantColors[index % variantColors.length] }} title={label} />
          ))}
        </div>
      )}
      <div style={labelsStyle}>
        {arms.map(({ label }, index) => (
          <div key={index} style={labelStyle}>
            <span style={{ ...swatchStyle, background: variantColors[index % variantColors.length] }} />
            <span>{label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
