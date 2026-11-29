import { useState } from "react";

import { t } from "../../i18n";
import type { DecisionReadoutResponse, DecisionReason } from "../../lib/api";
import { formatPValue } from "../../lib/formatNumber";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import Icon from "../Icon";
import { formatEffect } from "./formatEffect";
import { fetchExperimentResult, formatCappedProbabilityPercent, formatSampleProgress, getDisplayedAnalysis } from "./resultsShared";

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

function formatNumber(value: number | null | undefined, digits = 4): string {
  if (value == null) {
    return "—";
  }
  return value.toFixed(digits);
}

function formatSignedPercent(value: number | null | undefined): string {
  // observed_effect_relative is already a percentage number (e.g. 20.0 -> "+20.00%").
  if (value == null) {
    return "—";
  }
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function assessmentNote(readout: DecisionReadoutResponse): string | undefined {
  if (readout.decision_status === "not_evaluable") return t("results.decision.notEvaluable");
}

function policySourceLabel(source: string): string {
  if (source === "design_mde_pct") return t("results.decision.sourceDesignMde");
  if (source === "explicit") return t("results.decision.sourceExplicit");
  return source;
}

export default function DecisionReadoutSection() {
  const analysisResult = useAnalysisStore((state) => state.analysisResult);
  const resultsProjectId = useAnalysisStore((state) => state.resultsProjectId);
  const selectedHistoryAnalysis = useProjectStore((state) => state.selectedHistoryRun?.analysis ?? null);
  const selectedHistoryProjectId = useProjectStore((state) => state.selectedHistoryRun?.project_id ?? null);
  const activeProjectId = useProjectStore((state) => state.activeProjectId);

  const displayedAnalysis = getDisplayedAnalysis(selectedHistoryAnalysis, analysisResult);
  if (!displayedAnalysis?.report) {
    return null;
  }
  const experimentId = selectedHistoryProjectId ?? resultsProjectId ?? activeProjectId;
  const variantNames = displayedAnalysis.report.experiment_design?.variants.map((variant) => variant.name) ?? [];
  return <DecisionReadoutCard key={experimentId ?? undefined} experimentId={experimentId} variantNames={variantNames} />;
}

function DecisionReadoutCard({ experimentId, variantNames }: { experimentId: string | null; variantNames: string[] }) {
  const [decision, setDecision] = useState<DecisionReadoutResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copyAttempt, setCopyAttempt] = useState<CopyAttempt | null>(null);
  const metricType = decision?.policy?.metric_type;

  async function refresh(): Promise<void> {
    if (!experimentId) {
      return;
    }
    setLoading(true);
    setError("");
    setCopyAttempt(null);
    try {
      setDecision(await fetchExperimentResult(experimentId, "decision", t("results.decision.serviceUnavailable")));
    } catch (requestError) {
      setDecision(null);
      setError(requestError instanceof Error ? requestError.message : t("results.decision.serviceUnavailable"));
    } finally {
      setLoading(false);
    }
  }

  function armName(arm: number): string {
    return variantNames[arm] ?? `#${arm + 1}`;
  }

  function renderReason(kind: "reason" | "blocker", item: DecisionReason): string {
    const params = item.params ?? {};
    const arm = params.arm != null ? armName(Number(params.arm)) : "";
    const p = formatPValue(params.p_value as number | undefined, "comparison");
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
    return t(`results.decision.${kind}.${item.code}`, {
      arm,
      floor: params.floor == null ? "" : String(params.floor),
      effect: formatSignedPercent(params.effect_relative as number | undefined),
      p,
      probability: formatCappedProbabilityPercent(params.probability as number | undefined),
      threshold: formatCappedProbabilityPercent(params.probability_threshold as number | undefined),
      fraction: formatSampleProgress(params.information_fraction as number | undefined),
      mwe: formatEffect(params.mwe as number | undefined, metricType, "percentagePoints"),
      ci_lower: formatEffect(params.ci_lower as number | undefined, metricType, "percentagePoints"),
      ci_upper: formatEffect(params.ci_upper as number | undefined, metricType, "percentagePoints"),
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

  return (
    <div className="card">
      <h3>{t("results.decision.title")}</h3>
      <p className="muted">{t("results.decision.description")}</p>

      {experimentId ? (
        <div className="actions" style={{ marginTop: "var(--space-4)" }}>
          <button className="btn secondary" type="button" onClick={() => void refresh()} disabled={loading}>
            {loading ? t("results.decision.refreshing") : t("results.decision.refresh")}
          </button>
        </div>
      ) : (
        <div className="callout" style={{ marginTop: "var(--space-4)" }}>
          <Icon name="info" className="icon icon-inline" />
          <span>{t("results.decision.saveFirst")}</span>
        </div>
      )}

      {error ? <div className="error">{error}</div> : null}

      {decision && verdictColors ? (
        <div style={{ marginTop: "var(--space-4)", display: "grid", gap: "var(--space-3)" }}>
          {decision.policy ? (
            <div className="callout" style={{ display: "grid", gap: "4px" }}>
              <strong>{t("results.decision.policyTitle")}</strong>
              <span className="muted">
                {t("results.decision.policyVersion", { version: decision.policy.version })}
              </span>
              {decision.policy.require_practical_evidence &&
              decision.policy.minimum_worthwhile_effect != null ? (
                <span>
                  {t("results.decision.policyMwe", {
                    mwe: formatEffect(decision.policy.minimum_worthwhile_effect, metricType, "percentagePoints"),
                    source: policySourceLabel(decision.policy.mwe_source)
                  })}
                </span>
              ) : (
                <span className="muted">{t("results.decision.policyNoMwe")}</span>
              )}
              {decision.policy.planned_power != null ? (
                <span className="muted">
                  {t("results.decision.policyPlannedPower", {
                    power: formatNumber(decision.policy.planned_power, 2)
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
    </div>
  );
}
