// Locale-aware integer grouping for displayed counts (sample sizes, traffic, user totals).
//
// Two reasons this exists rather than a bare `value.toLocaleString()`:
//   1. Consistency — every count in the UI groups thousands the same way (some call sites used a
//      raw `String(n)` with no grouping, others `toLocaleString()`), so "20345" and "20,345" no
//      longer appear for the same quantity on the same screen.
//   2. Locale correctness — the grouping locale follows the *selected UI language*
//      (`document.documentElement.lang`), not the browser's default, matching how the help pages
//      format numbers. Arabic is pinned to Western (Latin) digits via the `-u-nu-latn` extension,
//      the same choice the localized help widgets make, so a count reads "20,345" and not
//      "٢٠٬٣٤٥" inside an otherwise Latin-digit metric card.
function resolveLocale(locale?: string): string | undefined {
  const lang = locale ?? (typeof document !== "undefined" ? document.documentElement.lang?.trim() : undefined);
  if (!lang) {
    return undefined;
  }
  // Arabic: keep Western digits so counts match the rest of the numeric UI (see help pages).
  return lang === "ar" || lang.startsWith("ar-") ? "ar-u-nu-latn" : lang;
}

// Grouped integer, e.g. 20345 -> "20,345" (en) / "20 345" (ru) / "20.345" (de). Non-finite input
// falls back to a plain string so a bad value never renders as "NaN,NaN".
export function formatCount(value: number, locale?: string): string {
  if (!Number.isFinite(value)) {
    return String(value);
  }
  return new Intl.NumberFormat(resolveLocale(locale), { maximumFractionDigits: 0 }).format(value);
}

export function formatDailyTraffic(value: number): string {
  const precision = value > 0 && value < 1 ? { maximumSignificantDigits: 4 } : { maximumFractionDigits: 3 };
  return new Intl.NumberFormat(resolveLocale(), precision).format(value);
}

/** CUPED labels supply the percent sign. Keep partial reductions distinct from 0% and 100%. */
export function formatReductionPercent(value: number): string {
  const precision: Intl.NumberFormatOptions = value > 0 && value < 1
    ? { maximumSignificantDigits: 2, notation: value < 1e-6 ? "scientific" : "standard" }
    : { maximumFractionDigits: value > 99 && value < 100 ? 1 - Math.floor(Math.log10(100 - value)) : 0 };
  return new Intl.NumberFormat(resolveLocale(), precision).format(value);
}

export function trafficShares(weights?: readonly number[] | null, variantCount?: number): number[] {
  if (!Array.isArray(weights) || weights.length < 2 || (variantCount && variantCount !== weights.length) ||
      !weights.every(weight => Number.isFinite(weight) && weight > 0)) return [];

  const total = weights.reduce((sum, weight) => sum + weight, 0);
  if (Number.isFinite(total)) return weights.map(weight => weight / total);
  const largest = weights.reduce((max, weight) => Math.max(max, weight), 0);
  const scaled = weights.map(weight => weight / largest);
  const scaledTotal = scaled.reduce((sum, weight) => sum + weight, 0);
  return scaled.map(weight => weight / scaledTotal);
}

export function formatTrafficShare(share: number): string {
  // Every valid split has at least two positive arms, even if a ratio underflows or rounds to one.
  const options = { style: "percent" } as const;
  if (share === 0 || share === 1) {
    const formatter = new Intl.NumberFormat(resolveLocale(), { ...options, maximumFractionDigits: 2 });
    return share === 0 ? `<${formatter.format(0.0001)}` : `>${formatter.format(0.9999)}`;
  }
  const precision: Intl.NumberFormatOptions = share <= 0.00005
    ? { maximumSignificantDigits: 2, notation: share < 1e-8 ? "scientific" : "standard" }
    : { maximumFractionDigits: share >= 0.99995 ? 1 - Math.floor(Math.log10((1 - share) * 100)) : 2 };
  return new Intl.NumberFormat(resolveLocale(), { ...options, ...precision }).format(share);
}

// Sensitivity coordinates identify individual grid cells, including adjacent powers and tiny MDEs.
export function formatSensitivityNumber(value: number, style: "decimal" | "percent" | "unit" = "decimal"): string {
  return new Intl.NumberFormat(resolveLocale(), {
    style,
    unit: "percent",
    maximumSignificantDigits: 17,
    notation: value !== 0 && Math.abs(value) < 1e-6 ? "scientific" : "standard"
  }).format(value);
}

// Saved boundaries can be asymmetric and carry more digits than the usual Z or alpha labels.
export function formatSequentialValue(value: number, minimumFractionDigits: 2 | 4): string {
  return new Intl.NumberFormat(resolveLocale(), {
    minimumFractionDigits,
    maximumFractionDigits: 20,
    notation: value !== 0 && Math.abs(value) < 1e-6 ? "scientific" : "standard"
  }).format(value || 0);
}

export function formatSequentialInflation(factor: number): string {
  // The API supplies a four-decimal multiplier. Don't expose subtraction noise in the percent.
  const precision = factor > 1 && factor < 1.0001 ? { maximumSignificantDigits: 2 } : { maximumFractionDigits: 2 };
  return new Intl.NumberFormat(resolveLocale(), { style: "percent", ...precision }).format(factor - 1);
}

// Relative MDEs already use percent units. Dividing by 100 to use the percent style can change the last digit.
export function formatMde(value: number, metricType: "binary" | "continuous"): string {
  return formatSensitivityNumber(value, metricType === "binary" ? "unit" : "decimal");
}

export function formatCurveSampleSize(value: number): string {
  return new Intl.NumberFormat(resolveLocale(), {
    maximumFractionDigits: value >= 100 ? 0 : 2
  }).format(value);
}

// Significant-figures formatter for the small, few-digit statistics shown in result cards — test
// statistics, effect sizes, hazard ratios, rates, achieved power. It trims trailing zeros so a value
// never advertises more precision than it carries (0.2000 -> "0.2", 12.3456 -> "12.3"), while small
// magnitudes keep their meaningful digits (0.012345 -> "0.0123"). This is the decimal counterpart to
// formatCount (which groups integer counts); statistics keep a "." decimal separator to match the
// rest of the numeric result UI. Non-finite input falls back to a plain string.
export function formatStat(value: number, sig = 3): string {
  if (!Number.isFinite(value)) {
    return String(value);
  }
  if (value === 0) {
    return "0";
  }
  // `toPrecision` yields `sig` significant digits; the Number() round-trip drops trailing zeros and,
  // across the magnitudes shown here (roughly 1e-4 .. 1e4) never leaves exponential notation.
  return String(Number(value.toPrecision(sig)));
}

/** Preserve nonzero estimates and the position relative to a symmetric decision boundary. */
export function formatNonzeroFixed(value: number, decimals: number, symmetricBoundary?: number): string {
  const rounded = value.toFixed(decimals);
  const formatted = value !== 0 && Number(rounded) === 0 ? formatStat(value, 15) : rounded;
  if (symmetricBoundary !== undefined
      && Math.sign(Math.abs(value) - symmetricBoundary) !== Math.sign(Math.abs(Number(formatted)) - symmetricBoundary)) {
    return String(value);
  }
  return formatted;
}

/** Decimal complement of an observed-results alpha in the supported range 0.001–0.1. */
export function formatObservedConfidencePercent(alpha: number): string {
  const fraction = String(alpha).slice(2);
  const scale = 10n ** BigInt(fraction.length);
  const digits = (scale - BigInt(fraction)).toString().padEnd(2, "0");
  return digits.length > 2 ? `${digits.slice(0, 2)}.${digits.slice(2)}` : digits;
}

/** Keep odds and hazard ratios distinguishable from a null effect at 1. */
export function formatRatio(value: number | null | undefined): string {
  if (value == null) return "-";
  let digits = 3;
  let compact = formatStat(value, digits);
  while (value !== 1 && compact === "1") {
    digits += 1;
    compact = formatStat(value, digits);
  }
  return compact;
}

/** Keep the first Kaplan–Meier step at or below 50% identifiable in a displayed curve. */
export function formatSurvivalEstimate(value: number, decimals: number): string {
  let rounded = value.toFixed(decimals);
  while (value !== 0.5 && Number(rounded) === 0.5) {
    decimals += 1;
    rounded = value.toFixed(decimals);
  }
  return rounded;
}

// p-value formatter. Shows "< 0.001" for very small values — a plain toFixed(6) collapsed a genuine
// 1e-9 to a misleading "0.000000" that reads as exactly zero — and otherwise up to four decimals with
// trailing zeros trimmed (0.032000 -> "0.032", 0.0012 -> "0.0012"). Non-finite input falls back to a
// plain string.
export function formatPValue(
  value: number | null | undefined, notation: "value" | "comparison" = "value", alpha?: number | null
): string {
  if (value != null && !Number.isFinite(value)) {
    return String(value);
  }
  if (value == null || value < 0 || value > 1) {
    return "—";
  }
  if (value < 0.001 && (alpha == null || alpha >= 0.001)) return "< 0.001";
  if (value === 0) return `< ${alpha}`;
  const rounded = Number(value.toFixed(4));
  const preserve = value < 0.001 || (alpha != null && Math.sign(rounded - alpha) !== Math.sign(value - alpha));
  const formatted = String(preserve ? value : rounded);
  return notation === "comparison" ? `= ${formatted}` : formatted;
}

export function formatPValueAtAlpha(
  p: number, alpha: number, significant: boolean, notation: "value" | "comparison" = "value"
): string {
  // Older servers rounded p after deciding. At the boundary only the verdict's bound is reliable.
  if (p === alpha || significant !== (p < alpha)) {
    return significant ? `< ${alpha}` : `≥ ${alpha}`;
  }
  return formatPValue(p, notation, alpha);
}
