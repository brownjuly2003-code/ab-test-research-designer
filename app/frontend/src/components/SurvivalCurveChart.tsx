import { type MouseEvent as ReactMouseEvent, type PointerEvent, useEffect, useRef, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import { formatSurvivalEstimate } from "../lib/formatNumber";
import styles from "./SurvivalCurveChart.module.css";

// Rows include event times and the end of each arm's follow-up. Null ends that arm's line.
export type SurvivalSeriesPoint = {
  time: number;
  survival: (number | null)[];
};

const curveColors = [
  "var(--color-text-secondary)", "var(--color-primary)", "var(--color-info)",
  "var(--color-warning)", "var(--color-success)"
];

export interface SurvivalCurveChartProps {
  series: SurvivalSeriesPoint[];
  armLabels: string[];
  ariaLabel: string;
  timeAxisLabel: string;
  survivalAxisLabel: string;
}

export default function SurvivalCurveChart({
  series,
  armLabels,
  ariaLabel,
  timeAxisLabel,
  survivalAxisLabel
}: SurvivalCurveChartProps) {
  const maxTime = series.reduce((max, point) => (point.time > max ? point.time : max), 0);
  // No intermediate time is representable on this interval. Automatic tick spacing can round to zero.
  const timeTicks = maxTime <= Number.MIN_VALUE ? series.map(point => point.time) : undefined;
  const [legendContainer, setLegendContainer] = useState<HTMLDivElement | null>(null);
  const [tooltipContainer, setTooltipContainer] = useState<HTMLDivElement | null>(null);
  const [compact, setCompact] = useState(false);
  const chartRef = useRef<HTMLElement>(null);
  const keyboardNavigation = useRef(false);
  const [tooltipMode, setTooltipMode] = useState<"hover" | "tap" | "dismissed">("hover");

  useEffect(() => {
    if (tooltipMode !== "tap") return;
    function handleClick(event: MouseEvent) {
      if (event.target instanceof Node && !chartRef.current?.contains(event.target)) {
        setTooltipMode("dismissed");
      }
    }
    // Wait for the click so collapsing the tooltip cannot move the tapped control before activation.
    document.addEventListener("click", handleClick, true);
    return () => document.removeEventListener("click", handleClick, true);
  }, [tooltipMode]);

  function handlePlotPointer(event: PointerEvent<HTMLDivElement>) {
    // The tooltip and legend portals also bubble React events through the plot.
    if (!(event.target instanceof Node) || !event.currentTarget.contains(event.target)) return;
    const mode = event.type === "pointerdown" && event.pointerType === "touch" ? "tap" : "hover";
    if (tooltipMode !== mode) setTooltipMode(mode);
  }

  function handleChartMouse(event: ReactMouseEvent<HTMLDivElement>) {
    if (!keyboardNavigation.current) return;
    // Scrolling a focused chart under a stationary pointer generates hover events.
    if (event.type === "mouseenter" || (event.movementX === 0 && event.movementY === 0)) {
      event.stopPropagation();
    } else {
      keyboardNavigation.current = false;
    }
  }

  return (
    <figure className={styles.figure} ref={chartRef}>
      {/* initialDimension height silences recharts' benign first-render width(-1)/height(-1) dev
          warning; width stays -1 so it is still measured (no first-frame resize). */}
      <ResponsiveContainer
        className={styles.plot}
        width="100%"
        height={280}
        initialDimension={{ width: -1, height: 280 }}
        onResize={width => setCompact(width < 320)}
        onFocus={event => {
          keyboardNavigation.current = event.target.matches(":focus-visible");
          if (tooltipMode === "dismissed") setTooltipMode("hover");
        }}
        onBlur={() => { keyboardNavigation.current = false; }}
        onKeyDown={event => {
          if (event.key === "ArrowLeft" || event.key === "ArrowRight") keyboardNavigation.current = true;
          if (event.key !== "Escape") setTooltipMode("hover");
        }}
        onPointerDownCapture={() => { keyboardNavigation.current = false; }}
        onMouseEnter={handleChartMouse}
        onMouseMoveCapture={handleChartMouse}
        onPointerDown={handlePlotPointer}
        onPointerMove={handlePlotPointer}
      >
        <LineChart aria-label={ariaLabel} data={series} margin={{ top: 8, right: 20, bottom: 24, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
          <XAxis
            dataKey="time"
            type="number"
            domain={[0, maxTime || 1]}
            ticks={timeTicks}
            niceTicks={timeTicks ? "none" : "auto"}
            stroke="var(--color-text-secondary)"
            label={{ value: timeAxisLabel, position: "insideBottom", offset: -12, fill: "var(--color-text-secondary)" }}
          />
          <YAxis
            domain={[0, 1]}
            ticks={[0, 0.25, 0.5, 0.75, 1]}
            tickFormatter={(value: number) => value.toFixed(2)}
            stroke="var(--color-text-secondary)"
            width={52}
            label={{ value: survivalAxisLabel, angle: -90, position: "insideLeft", textAnchor: "middle", fill: "var(--color-text-secondary)" }}
          />
          <Tooltip
            trigger={tooltipMode === "hover" ? "hover" : "click"}
            active={tooltipMode === "dismissed" ? false : undefined}
            itemSorter={({ name }) => armLabels.indexOf(String(name))}
            portal={compact ? tooltipContainer : undefined}
            wrapperClassName={styles.tooltip}
            contentStyle={{
              backgroundColor: "var(--color-bg-card)",
              borderColor: "var(--color-border)",
              color: "var(--color-text)",
              ...(compact ? { whiteSpace: "normal", overflowWrap: "anywhere" } : {})
            }}
            formatter={(value) => (typeof value === "number" ? formatSurvivalEstimate(value, 4) : String(value))}
          />
          {legendContainer && <Legend itemSorter={null} portal={legendContainer} />}
          {armLabels.map((label, index) => (
            <Line
              key={label}
              type="stepAfter"
              dataKey={`survival[${index}]`}
              name={label}
              stroke={curveColors[index % curveColors.length]}
              strokeDasharray={index >= curveColors.length ? "6 4" : undefined}
              strokeWidth={2}
              legendType="plainline"
              dot={series[1]?.survival[index] == null}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <div className={styles.tooltipSlot} ref={setTooltipContainer} />
      <div ref={setLegendContainer} />
    </figure>
  );
}
