import { t } from "../../i18n";

export function formatEffect(
  value: number | null | undefined,
  metricType: string | null | undefined,
  binaryUnit: "proportion" | "percentagePoints"
): string {
  if (value == null) return "—";
  if (metricType !== "binary") return value.toFixed(4);
  const points = binaryUnit === "proportion" ? value * 100 : value;
  return t("results.liveStats.percentagePoints", { value: points.toFixed(4) });
}
