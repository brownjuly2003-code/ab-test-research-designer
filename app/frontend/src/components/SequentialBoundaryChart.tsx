import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";

import { formatCount, formatSequentialValue } from "../lib/formatNumber";
import styles from "./SequentialBoundaryChart.module.css";

export interface SequentialBoundaryChartProps {
  boundaries: Array<{
    look: number;
    alpha_spent: number;
    upper_boundary_z: number;
    lower_boundary_z: number;
    sample_size_cumulative: number;
  }>;
  currentLook?: number;
}

// Recharts gives an active hover priority over the keyboard selection.
function clearHover({ target }: { target: EventTarget }) {
  target.dispatchEvent(new MouseEvent("mouseout", { bubbles: true }));
}

function SequentialTooltip({
  active,
  payload,
  label
}: {
  active?: boolean;
  payload?: Array<{ payload?: SequentialBoundaryChartProps["boundaries"][number] }>;
  label?: number | string;
}) {
  const { t } = useTranslation();
  const row = payload?.[0]?.payload;
  if (!active || !row || typeof label !== "number") {
    return null;
  }

  const field = (name: string, value: string) => <div>{name} <bdi dir="ltr">{value}</bdi></div>;
  return (
    <div className={styles.tooltip}>
      <strong>{t("results.sequentialDesign.columns.look")} {label}</strong>
      {field(t("results.sequentialDesign.columns.lowerBoundary"), formatSequentialValue(row.lower_boundary_z, 2))}
      {field(t("results.sequentialDesign.columns.upperBoundary"), formatSequentialValue(row.upper_boundary_z, 2))}
      {field(t("results.sequentialDesign.columns.cumulativeAlphaSpent"), formatSequentialValue(row.alpha_spent, 4))}
      {Number.isSafeInteger(row.sample_size_cumulative) && row.sample_size_cumulative > 0 &&
        field(t("results.sequentialDesign.cumulativeSample"), formatCount(row.sample_size_cumulative))}
    </div>
  );
}

export default function SequentialBoundaryChart({
  boundaries,
  currentLook
}: SequentialBoundaryChartProps) {
  const { t } = useTranslation();
  const [compact, setCompact] = useState(false);
  const [slot, setSlot] = useState<HTMLDivElement | null>(null);
  const chartLabel = t("results.sequentialDesign.chartLabel", {
    looks: t("results.panel.looksCount", { count: boundaries.length })
  });
  return (
    <div role="img" aria-label={chartLabel} className={styles.chart}>
      {/* initialDimension height silences recharts' benign first-render width(-1)/height(-1) dev
          warning; width stays -1 so it is still measured (no first-frame resize). */}
      <ResponsiveContainer
        width="100%"
        height={240}
        initialDimension={{ width: -1, height: 240 }}
        onResize={width => setCompact(width < 360)}
        onFocusCapture={event => { if (event.target.matches(":focus-visible")) clearHover(event); }}
        onKeyDownCapture={event => {
          clearHover(event);
          // A font swap can push the compact readout below the viewport after focus.
          if (compact && event.key.startsWith("Arrow")) {
            (event.target as Element).scrollIntoView({ block: "nearest" });
          }
        }}
      >
        {/* Apply mouse moves in order so a deferred hover cannot undo a later arrow key. */}
        <LineChart aria-label={chartLabel} data={boundaries} throttledEvents={[]}
          margin={{ top: 8, right: 20, bottom: 8, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
          <XAxis
            dataKey="look"
            type="number"
            allowDecimals={false}
            domain={[1, Math.max(1, boundaries.length)]}
            stroke="var(--color-text-secondary)"
          />
          <YAxis stroke="var(--color-text-secondary)" width={52} />
          <Tooltip portal={compact ? slot : undefined} content={<SequentialTooltip />} />
          {[-1.96, 1.96].map(y => (
            <ReferenceLine key={y} y={y} stroke="var(--color-text-secondary)" strokeDasharray="4 4" />
          ))}
          {typeof currentLook === "number" ? (
            <ReferenceLine x={currentLook} stroke="var(--color-warning)" strokeDasharray="4 4" />
          ) : null}
          {["upper_boundary_z", "lower_boundary_z"].map(key => (
            <Line key={key} type="monotone" dataKey={key} stroke="var(--color-danger)"
              strokeWidth={2} dot={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <div ref={setSlot} className={styles.slot} />
    </div>
  );
}
