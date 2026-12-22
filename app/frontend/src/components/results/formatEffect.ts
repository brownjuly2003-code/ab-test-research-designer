import { t } from "../../i18n";
import { formatNonzeroFixed } from "../../lib/formatNumber";
import { decimalLabel } from "./resultsShared";

export function formatEffect(
  value: number | null | undefined,
  metricType: string | null | undefined,
  binaryUnit: "proportion" | "percentagePoints",
  boundary?: number | null
): string {
  if (value == null) return "—";
  const toPoints = metricType === "binary" && binaryUnit === "proportion";
  const scaled = toPoints ? value * 100 : value;
  let formatted = formatNonzeroFixed(scaled, 4);
  if (boundary != null) {
    // Compare in the metric's natural units. Multiplying adjacent proportions by 100
    // in binary arithmetic can map them to the same number of percentage points.
    const [digits, exponent = "0"] = formatted.split("e");
    const displayed = toPoints ? Number(`${digits}e${Number(exponent) - 2}`) : Number(formatted);
    if (Math.sign(value - boundary) !== Math.sign(displayed - boundary)) {
      formatted = toPoints ? new Intl.NumberFormat("en", {
        style: "percent", maximumSignificantDigits: 17, useGrouping: false,
        notation: scaled !== 0 && Math.abs(scaled) < 1e-6 ? "scientific" : "standard"
      }).format(value).replace("%", "") : String(value);
    }
  }
  const label = decimalLabel(formatted);
  return metricType === "binary" ? t("results.liveStats.percentagePoints", { value: label }) : label;
}
