import { useState } from "react";

import { t } from "../../i18n";
import type { DecisionReadoutResponse, DecisionReason } from "../../lib/api";
import { formatNonzeroFixed } from "../../lib/formatNumber";
import ExperimentResultCard from "./ExperimentResultCard";
import { SRM_THRESHOLD } from "./experimentResultValidation";
import { formatEffect } from "./formatEffect";
import {
  comparisonPValue, decimalLabel, formatCappedProbabilityPercent, formatSampleProgress, percentLabel
} from "./resultsShared";
import { useDisplayedExperiment, useExperimentResult } from "./useExperimentResult";

type Verdict = DecisionReadoutResponse["verdict"];
type CopyAttempt = {
  readout: DecisionReadoutResponse;
  status: "pending" | "copied" | "failed";
};

// The execution surface has no shared "pill" colour modifiers, so the traffic light leans on the
// semantic colour tokens directly (colour + text label, never colour alone).
const VERDICT_COLORS: Record<Verdict, { accent: string; tint: string }> = {
  ship: { accent: "var(--color-success)", tint: "var(--color-success-light)" },
  keep_running: { accent: "var(--color-warning)", tint: "var(--color-warning-light)" },
  no_ship: { accent: "var(--color-danger)", tint: "var(--color-danger-light)" }
};

function formatSignedPercent(value: number | null | undefined): string {
  // observed_effect_relative is already a percentage number (e.g. 20.0 -> "+20.00%").
  if (value == null) {
    return "—";
  }
  return `${value > 0 ? "+" : ""}${percentLabel(formatNonzeroFixed(value, 2))}`;
}

function assessmentNote(readout: DecisionReadoutResponse): string | undefined {
  if (readout.decision_status === "not_evaluable") return t("results.decision.notEvaluable");
}

function policySourceLabel(source: string): string {
  if (source === "design_mde_pct") return t("results.decision.sourceDesignMde");
  if (source === "explicit") return t("results.decision.sourceExplicit");
  return source;
}

export default function DecisionReadoutSection({ probing = false }: { probing?: boolean }) {
  const experiment = useDisplayedExperiment();
  return experiment && <DecisionReadoutCard key={experiment.experimentId} {...experiment} probing={probing} />;
}

function DecisionReadoutCard({ experimentId, variantNames, probing }: {
  experimentId: string | null; variantNames: string[]; probing: boolean;
}) {
  const state = useExperimentResult(
    experimentId, "decision", t("results.decision.serviceUnavailable"), probing
  );
  const decision = state.result;
  const [copyAttempt, setCopyAttempt] = useState<CopyAttempt | null>(null);
  const metricType = decision?.policy?.metric_type;

  function armName(arm: number): string {
    return variantNames[arm] ?? `#${arm + 1}`;
  }

  function renderReason(kind: "reason" | "blocker", item: DecisionReason): string {
    const params = item.params ?? {};
    const arm = params.arm != null ? armName(Number(params.arm)) : "";
    // Older decision responses rounded a detected SRM's p-value up to the threshold.
    const p = item.code === "srm_mismatch" && params.p_value === SRM_THRESHOLD
      ? decimalLabel(`< ${SRM_THRESHOLD}`) : comparisonPValue(params.p_value as number | undefined);
    if (kind === "reason" && (item.code === "significant_win" || item.code === "significant_loss")
        && params.effect_relative == null) {
      if (typeof params.effect_absolute === "number") {
        return t(`results.decision.reason.${item.code}_absolute`, {
          arm, p, effect: formatEffect(params.effect_absolute, metricType, "percentagePoints")
        });
      }
      return item.code === "significant_win"
        ? t("results.decision.reason.significant_win_p_only", { arm, p })
        : t("results.decision.reason.significant_loss_without_effect", { arm });
    }
    if (kind === "blocker" && item.code === "guardrail_breach" && Array.isArray(params.arms) && params.arms.length) {
      return t("results.decision.blocker.guardrail_breach_arms", {
        metric: params.metric, arms: params.arms.map(armName)
      });
    }
    // The threshold must stay exact, and each bound must stay on its original side of it.
    const mwe = params.mwe as number | undefined;
    return t(`results.decision.${kind}.${item.code}`, {
      arm,
      floor: params.floor == null ? "" : String(params.floor),
      effect: formatSignedPercent(params.effect_relative as number | undefined),
      p,
      probability: formatCappedProbabilityPercent(params.probability as number | undefined),
      threshold: formatCappedProbabilityPercent(params.probability_threshold as number | undefined),
      fraction: formatSampleProgress(params.information_fraction as number | undefined),
      mwe: formatEffect(mwe, metricType, "percentagePoints", mwe),
      ci_lower: formatEffect(params.ci_lower as number | undefined, metricType, "percentagePoints", mwe),
      ci_upper: formatEffect(params.ci_upper as number | undefined, metricType, "percentagePoints", mwe),
      metric: params.metric != null ? String(params.metric) : ""
    });
  }

  function buildMarkdown(readout: DecisionReadoutResponse): string {
    const verdictLabel = t(`results.decision.verdict.${readout.verdict}`);
    const confidenceLabel = t(`results.decision.confidence.${readout.confidence}`);
    const lines: string[] = [
      `# ${t("results.decision.exportHeading")}`,
      "",
      `**${t("results.decision.verdictLabel")}:** ${verdictLabel} · ${t("results.decision.confidence.label")}: ${confidenceLabel}`
    ];
    const blockers = readout.blockers ?? [];
    const reasons = readout.reasons ?? [];
    const note = assessmentNote(readout);
    if (note) lines.push("", note);
    if (blockers.length > 0) {
      lines.push("", `## ${t("results.decision.blockersTitle")}`);
      blockers.forEach((blocker) => lines.push(`- ${renderReason("blocker", blocker)}`));
    }
    if (reasons.length > 0) {
      lines.push("", `## ${t("results.decision.reasonsTitle")}`);
      reasons.forEach((reason) => lines.push(`- ${renderReason("reason", reason)}`));
    }
    return lines.join("\n");
  }

  async function copyMarkdown(readout: DecisionReadoutResponse): Promise<void> {
    const markdown = buildMarkdown(readout);
    const attempt: CopyAttempt = { readout, status: "pending" };
    setCopyAttempt(attempt);
    let status: "copied" | "failed";
    try {
      await navigator.clipboard.writeText(markdown);
      status = "copied";
    } catch {
      status = "failed";
    }
    setCopyAttempt((current) => current === attempt ? { readout, status } : current);
  }

  function downloadMarkdown(readout: DecisionReadoutResponse): void {
    const blob = new Blob([buildMarkdown(readout)], { type: "text/markdown" });
    const objectUrl = window.URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = `decision-readout-${readout.experiment_id}.md`;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.URL.revokeObjectURL(objectUrl);
  }

  const verdictColors = decision ? VERDICT_COLORS[decision.verdict] : null;
  const copyStatus = copyAttempt?.readout === decision ? copyAttempt.status : null;
  const blockers = decision?.blockers ?? [];
  const reasons = decision?.reasons ?? [];
  const policyMwe = decision?.policy?.minimum_worthwhile_effect;

  return (
    <ExperimentResultCard
      section="decision" experimentId={experimentId} state={state} beforeRefresh={() => setCopyAttempt(null)}
    >
      {decision && verdictColors ? (
        <div style={{ marginTop: "var(--space-4)", display: "grid", gap: "var(--space-3)" }}>
          {decision.policy ? (
            <div className="callout" style={{ display: "grid", gap: "4px" }}>
              <strong>{t("results.decision.policyTitle")}</strong>
              <span className="muted">
                {t("results.decision.policyVersion", { version: decision.policy.version })}
              </span>
              {decision.policy.require_practical_evidence && policyMwe != null ? (
                <span>
                  {t("results.decision.policyMwe", {
                    mwe: formatEffect(policyMwe, metricType, "percentagePoints", policyMwe),
                    source: policySourceLabel(decision.policy.mwe_source)
                  })}
                </span>
              ) : (
                <span className="muted">{t("results.decision.policyNoMwe")}</span>
              )}
              {decision.policy.planned_power != null ? (
                <span className="muted">
                  {t("results.decision.policyPlannedPower", {
                    power: decimalLabel(String(decision.policy.planned_power))
                  })}
                </span>
              ) : null}
              <span className="muted">{t("results.decision.policyPowerNote")}</span>
            </div>
          ) : null}
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: "12px",
              padding: "var(--space-3)",
              borderRadius: "var(--radius-md, 10px)",
              borderLeft: `4px solid ${verdictColors.accent}`,
              background: verdictColors.tint
            }}
          >
            <span
              aria-hidden="true"
              style={{
                width: "12px",
                height: "12px",
                borderRadius: "999px",
                background: verdictColors.accent,
                flex: "0 0 auto"
              }}
            />
            <strong style={{ fontSize: "1.1rem", color: verdictColors.accent }}>
              {t(`results.decision.verdict.${decision.verdict}`)}
            </strong>
            <span className="pill">
              {t("results.decision.confidence.label")}: {t(`results.decision.confidence.${decision.confidence}`)}
            </span>
          </div>

          <p className="muted">{assessmentNote(decision) ?? t(`results.decision.verdictHint.${decision.verdict}`)}</p>

          {blockers.length > 0 ? (
            <div style={{ display: "grid", gap: "6px" }}>
              <strong>{t("results.decision.blockersTitle")}</strong>
              {blockers.map((blocker, index) => (
                <div className="error" key={`${blocker.code}-${index}`}>
                  {renderReason("blocker", blocker)}
                </div>
              ))}
            </div>
          ) : null}

          {reasons.length > 0 ? (
            <div style={{ display: "grid", gap: "6px" }}>
              <strong>{t("results.decision.reasonsTitle")}</strong>
              <ul style={{ margin: 0, paddingInlineStart: "1.2em", display: "grid", gap: "4px" }}>
                {reasons.map((reason, index) => (
                  <li className="muted" key={`${reason.code}-${index}`}>
                    {renderReason("reason", reason)}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="actions" style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <button className="btn ghost" type="button" onClick={() => void copyMarkdown(decision)}>
              {copyStatus === "copied" ? t("results.decision.export.copied") : t("results.decision.export.copy")}
            </button>
            <button className="btn ghost" type="button" onClick={() => downloadMarkdown(decision)}>
              {t("results.decision.export.download")}
            </button>
            <span role="status" className="muted">
              {copyStatus === "failed" && t("results.decision.export.copyFailed")}
            </span>
          </div>
        </div>
      ) : null}
    </ExperimentResultCard>
  );
}
