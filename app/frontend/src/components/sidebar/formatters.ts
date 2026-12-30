import { formatLocalizedTimestamp } from "../../lib/formatDate";

export function formatProjectTimestamp(timestamp: string): string {
  return formatLocalizedTimestamp(timestamp);
}

export function formatOptionalTimestamp(timestamp: string | null | undefined, emptyLabel: string): string {
  return timestamp ? formatProjectTimestamp(timestamp) : emptyLabel;
}

function formatUnit(value: number, locale: string, options: Intl.NumberFormatOptions): string {
  const formatted = new Intl.NumberFormat(locale, {
    style: "unit",
    numberingSystem: "latn",
    ...options
  }).format(value);
  return locale === "ru" ? formatted.replaceAll(" ", "\u00a0") : formatted;
}

export function formatTimeUnit(
  value: number,
  unit: "millisecond" | "second" | "minute" | "hour",
  locale = "en",
  digits?: number
): string {
  return formatUnit(value, locale, {
    unit,
    unitDisplay: "narrow",
    useGrouping: locale !== "en",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits ?? 20
  });
}

export function formatUptime(seconds: number, locale = "en"): string {
  if (!(seconds >= 0)) {
    return formatTimeUnit(0, "second", locale);
  }

  if (seconds < 60) {
    return formatTimeUnit(seconds, "second", locale, 1);
  }

  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = Math.floor(seconds % 60);
  if (minutes < 60) {
    return `${formatTimeUnit(minutes, "minute", locale)} ${formatTimeUnit(remainingSeconds, "second", locale)}`;
  }

  const hours = Math.floor(minutes / 60);
  const remainingMinutes = minutes % 60;
  return `${formatTimeUnit(hours, "hour", locale)} ${formatTimeUnit(remainingMinutes, "minute", locale)}`;
}

const byteUnits = [
  ["byte", "B"],
  ["kilobyte", "KB"],
  ["megabyte", "MB"],
  ["gigabyte", "GB"],
  ["terabyte", "TB"]
] as const;

export function formatBytes(bytes: number, locale = "en"): string {
  if (!(bytes >= 0)) {
    return "n/a";
  }

  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < byteUnits.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  const digits = unitIndex === 0 ? 0 : value >= 10 ? 1 : 2;
  const [unit, label] = byteUnits[unitIndex];
  if (locale === "en") {
    return `${value.toFixed(digits)} ${label}`;
  }
  return formatUnit(value, locale, {
    unit,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  });
}

export function formatRevisionSource(
  source: string,
  labels: {
    importedWorkspaceSnapshot: string;
    projectUpdate: string;
    initialSave: string;
  }
): string {
  if (source === "workspace_import") {
    return labels.importedWorkspaceSnapshot;
  }
  return source === "update" ? labels.projectUpdate : labels.initialSave;
}

export function downloadBlob(blob: Blob, filename: string) {
  const objectUrl = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.click();
  window.URL.revokeObjectURL(objectUrl);
}
