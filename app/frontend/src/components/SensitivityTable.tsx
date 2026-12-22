import type { CSSProperties } from "react";
import { useTranslation } from "react-i18next";

import type { SensitivityCell } from "../lib/generated/api-contract";
import { formatCount, formatMde, formatSensitivityNumber } from "../lib/formatNumber";
import ScrollableTable from "./ScrollableTable";
import styles from "./SensitivityTable.module.css";

type SensitivityTableProps = {
  cells: SensitivityCell[];
  currentMde: number;
  currentPower: number;
  metricType: "binary" | "continuous";
};

function findCell(cells: SensitivityCell[], mde: number, power: number): SensitivityCell | undefined {
  return cells.find((cell) => cell.mde === mde && cell.power === power);
}

function resolveCellStyle(
  duration: number,
  minDuration: number,
  maxDuration: number,
  isCurrent: boolean
): CSSProperties {
  const range = Math.max(maxDuration - minDuration, 1);
  const position = (duration - minDuration) / range;
  const tone = isCurrent ? "primary" : position <= 0.33 ? "success" : position <= 0.66 ? "warning" : "danger";
  return {
    background: `var(--color-${tone}-light)`,
    color: isCurrent ? "var(--color-primary)" : "var(--color-text)",
    fontWeight: isCurrent ? 700 : undefined
  };
}

export default function SensitivityTable({
  cells,
  currentMde,
  currentPower,
  metricType
}: SensitivityTableProps) {
  const { t } = useTranslation();
  const mdeValues = Array.from(new Set(cells.map((cell) => cell.mde))).sort((left, right) => left - right);
  const powerLevels = Array.from(new Set(cells.map((cell) => cell.power))).sort((left, right) => left - right);
  const durations = cells.map((cell) => cell.duration_days);
  const minDuration = Math.min(...durations);
  const maxDuration = Math.max(...durations);

  return (
    <ScrollableTable
      className={styles.grid}
      label={t("results.sensitivityOverview.sensitivityTable.title")}
      columns={["MDE", ...powerLevels.map(power =>
        t("results.sensitivityOverview.cards.powerMeta", { power: formatSensitivityNumber(power, "percent") })
      )]}
    >
      {mdeValues.map((mde) => (
        <tr key={mde}>
          <th scope="row">
            {formatMde(mde, metricType)}
          </th>
          {powerLevels.map((power) => {
            const cell = findCell(cells, mde, power);
            if (!cell) {
              return (
                <td key={power}>
                  -
                </td>
              );
            }

            const isCurrent = mde === currentMde && power === currentPower;
            return (
              <td
                key={power}
                style={resolveCellStyle(cell.duration_days, minDuration, maxDuration, isCurrent)}
              >
                {t("sidebarPanel.common.daysShort", { value: formatCount(Math.ceil(cell.duration_days)) })}
              </td>
            );
          })}
        </tr>
      ))}
    </ScrollableTable>
  );
}
