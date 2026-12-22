import type { CSSProperties } from "react";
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

import type { SensitivityCell } from "../lib/generated/api-contract";
import { formatCurveSampleSize, formatMde, formatSensitivityNumber } from "../lib/formatNumber";

export type ComparisonCurveSeries = {
  id: string;
  label: string;
  cells: SensitivityCell[];
  currentPower: number;
  metricType: "binary" | "continuous";
  sampleSizeUnit: string;
};

type PowerCurveChartProps = {
  cells?: SensitivityCell[];
  currentMde?: number;
  currentPower?: number;
  metricType?: "binary" | "continuous";
  sampleSizeUnit?: string;
  series?: ComparisonCurveSeries[];
};

type ChartRow = {
  mde: number;
  [key: string]: number;
};

const powerColors = [
  "var(--color-secondary)",
  "var(--color-primary)",
  "var(--color-warning)",
  "var(--color-info)"
] as const;

const tooltipStyle: CSSProperties = {
  border: "1px solid var(--color-border)",
  borderRadius: "var(--radius-md)",
  background: "var(--color-bg-card)",
  boxShadow: "var(--shadow-sm)",
  padding: "12px",
  minWidth: "220px"
};

const tooltipListStyle: CSSProperties = {
  display: "grid",
  gap: "6px",
  marginTop: "10px"
};

const tooltipRowStyle: CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  gap: "12px",
  fontSize: "var(--font-size-sm)"
};

function buildPowerKey(power: number): string {
  return `power_${String(power).replace(".", "_")}`;
}

function buildSampleKey(power: number): string {
  return `sample_${String(power).replace(".", "_")}`;
}

function buildChartData(cells: SensitivityCell[]): { data: ChartRow[]; powerLevels: number[] } {
  const rows = new Map<number, ChartRow>();
  const powerLevels = Array.from(new Set(cells.map((cell) => cell.power))).sort((left, right) => left - right);

  for (const cell of cells) {
    const existing = rows.get(cell.mde) ?? { mde: cell.mde };
    existing[buildPowerKey(cell.power)] = cell.power;
    existing[buildSampleKey(cell.power)] = cell.sample_size_per_variant;
    rows.set(cell.mde, existing);
  }

  return {
    data: Array.from(rows.values()).sort((left, right) => left.mde - right.mde),
    powerLevels
  };
}

function buildComparisonSeriesData(
  series: NonNullable<PowerCurveChartProps["series"]>
): ChartRow[] {
  const rows = new Map<number, ChartRow>();
  for (const [index, item] of series.entries()) {
    for (const cell of item.cells) {
      if (cell.power !== item.currentPower) {
        continue;
      }
      const row = rows.get(cell.mde) ?? { mde: cell.mde };
      row[`series_${index}`] = cell.sample_size_per_variant;
      rows.set(cell.mde, row);
    }
  }

  return Array.from(rows.values()).sort((left, right) => left.mde - right.mde);
}

function CustomTooltip({
  active,
  payload,
  label,
  powerLevels,
  metricType,
  sampleSizeUnit
}: {
  active?: boolean;
  payload?: Array<{ payload?: ChartRow }>;
  label?: number | string;
  powerLevels: number[];
  metricType: "binary" | "continuous";
  sampleSizeUnit: string;
}) {
  const { t } = useTranslation();
  if (!active || !payload?.length || typeof label !== "number") {
    return null;
  }

  const row = payload[0]?.payload;
  if (!row) {
    return null;
  }

  return (
    <div style={tooltipStyle}>
      <div style={{ fontWeight: 700 }}>MDE: {formatMde(label, metricType)}</div>
      <div style={tooltipListStyle}>
        {powerLevels.map((power, index) => {
          const sampleSize = row[buildSampleKey(power)];
          if (typeof sampleSize !== "number") {
            return null;
          }

          return (
            <div key={power} style={tooltipRowStyle}>
              <span style={{ color: powerColors[index % powerColors.length] }}>
                {t("results.sensitivityOverview.cards.powerMeta", { power: formatSensitivityNumber(power, "percent") })}
              </span>
              <span>{formatCurveSampleSize(sampleSize)} {sampleSizeUnit}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function PowerCurveChart({
  cells,
  currentMde,
  currentPower,
  metricType,
  sampleSizeUnit = "users / variant",
  series
}: PowerCurveChartProps) {
  const { t } = useTranslation();
  if (series?.length) {
    const data = buildComparisonSeriesData(series);
    const formatAxisMde = (value: number) => formatMde(value, series[0].metricType);

    return (
      <div style={{ display: "grid", gap: 12 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
          {series.map((item, index) => (
            <span
              key={item.id}
              className="pill"
              data-testid="power-curve-series"
              style={{ borderColor: powerColors[index % powerColors.length] }}
            >
              {item.label}
            </span>
          ))}
        </div>
        <div style={{ height: 280 }}>
          {/* initialDimension height (the fixed wrapper height) makes recharts' first render pass its
              own `width>0 || height>0` check, silencing the benign width(-1)/height(-1) dev warning;
              width stays -1 so it is still measured (no first-frame resize). */}
          <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: -1, height: 280 }}>
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
              <XAxis
                dataKey="mde"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={formatAxisMde}
                stroke="var(--color-text-secondary)"
              />
              <YAxis
                tickFormatter={formatCurveSampleSize}
                stroke="var(--color-text-secondary)"
              />
              <Tooltip
                labelFormatter={((value: number) => `MDE: ${formatAxisMde(value)}`) as never}
              />
              {series.map((item, index) => (
                <Line
                  key={item.id}
                  type="monotone"
                  dataKey={`series_${index}`}
                  name={item.label}
                  formatter={value => typeof value === "number" ? `${formatCurveSampleSize(value)} ${item.sampleSizeUnit}` : value}
                  stroke={powerColors[index % powerColors.length]}
                  connectNulls
                  dot={{ r: 3 }}
                  strokeWidth={2}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    );
  }

  if (!cells || currentMde == null || currentPower == null || !metricType) {
    return null;
  }

  const { data, powerLevels } = buildChartData(cells);

  return (
    <div style={{ height: 240 }}>
      {/* initialDimension height silences recharts' first-render width(-1)/height(-1) warning;
          width stays -1 so it is still measured (no first-frame resize). */}
      <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: -1, height: 240 }}>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
          <XAxis
            dataKey="mde"
            type="number"
            domain={["dataMin", "dataMax"]}
            niceTicks="none"
            ticks={data.map((row) => row.mde)}
            tickFormatter={(value: number) => formatMde(value, metricType)}
            stroke="var(--color-text-secondary)"
          />
          <YAxis
            tickFormatter={(value: number) => formatSensitivityNumber(value, "percent")}
            domain={[0.5, 1]}
            stroke="var(--color-text-secondary)"
          />
          <Tooltip
            content={
              <CustomTooltip
                powerLevels={powerLevels}
                metricType={metricType}
                sampleSizeUnit={sampleSizeUnit}
              />
            }
          />
          <ReferenceLine
            y={currentPower}
            strokeDasharray="4 4"
            stroke="var(--color-warning)"
            label={{
              value: t("results.decision.policyPlannedPower", { power: formatSensitivityNumber(currentPower, "percent") }),
              position: currentPower > 0.75 ? "insideTopRight" : "insideBottomRight",
              fill: "var(--color-text-secondary)", fontSize: 12
            }}
          />
          <ReferenceLine x={currentMde} stroke="var(--color-primary)" strokeDasharray="4 4" />
          {powerLevels.map((power, index) => (
            <Line
              key={power}
              type="monotone"
              dataKey={buildPowerKey(power)}
              stroke={powerColors[index % powerColors.length]}
              dot={false}
              strokeWidth={2}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
