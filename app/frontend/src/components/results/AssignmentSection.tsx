import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { ExperimentAssignmentRequest } from "../../lib/generated/api-contract";
import { formatStat } from "../../lib/formatNumber";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import Icon from "../Icon";
import { isAssignmentResult, type AssignmentResult } from "./experimentResultValidation";
import { getDisplayedAnalysis } from "./resultsShared";
import { useResultsRequest } from "./useResultsRequest";

export default function AssignmentSection() {
  const analysisResult = useAnalysisStore((state) => state.analysisResult);
  const resultsProjectId = useAnalysisStore((state) => state.resultsProjectId);
  const selectedHistoryAnalysis = useProjectStore((state) => state.selectedHistoryRun?.analysis ?? null);
  const selectedHistoryProjectId = useProjectStore((state) => state.selectedHistoryRun?.project_id ?? null);
  const activeProjectId = useProjectStore((state) => state.activeProjectId);

  const displayedAnalysis = getDisplayedAnalysis(selectedHistoryAnalysis, analysisResult);
  const experimentId = selectedHistoryProjectId ?? resultsProjectId ?? activeProjectId;
  const [userId, setUserId] = useState("");
  if (!displayedAnalysis?.report) return null;
  const variantNames = displayedAnalysis.report.experiment_design?.variants.map((variant) => variant.name) ?? [];
  return <AssignmentCard key={experimentId} experimentId={experimentId} variantNames={variantNames} userId={userId} setUserId={setUserId} />;
}

function AssignmentCard({ experimentId, variantNames, userId, setUserId }: {
  experimentId: string | null; variantNames: string[]; userId: string; setUserId: (value: string) => void;
}) {
  const { t } = useTranslation();
  const [attributesText, setAttributesText] = useState("");
  const { analysis: result, loading, error, resetAnalysis, submitAnalysis } = useResultsRequest<AssignmentResult, ExperimentAssignmentRequest>(
    `/api/v1/experiments/${encodeURIComponent(experimentId ?? "")}/assign`, t("results.assignment.serviceUnavailable"),
    { isAnalysis: (value, body) => isAssignmentResult(value, experimentId, body.user_id) }
  );

  const canAssign = Boolean(experimentId) && userId.trim() !== "" && !loading;

  async function assignUser(): Promise<void> {
    if (!canAssign) {
      return;
    }
    const requestBody: ExperimentAssignmentRequest = { user_id: userId.trim() };
    if (attributesText.trim() !== "") {
      try {
        const parsed = JSON.parse(attributesText);
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("not an object");
        }
        requestBody.attributes = parsed as Record<string, unknown>;
      } catch {
        resetAnalysis(t("results.assignment.attributesInvalid"));
        return;
      }
    }
    await submitAnalysis(requestBody);
  }

  const assignedVariantName =
    result && result.in_experiment
      ? variantNames[result.variation_index] ?? `#${result.variation_index + 1}`
      : "";

  return (
    <div className="card">
      <h3>{t("results.assignment.title")}</h3>
      <p className="muted">{t("results.assignment.description")}</p>

      {experimentId ? (
        <>
          <div className="field" style={{ marginTop: "var(--space-4)" }}>
            <label htmlFor="assignment-user-id">{t("results.assignment.userIdLabel")}</label>
            <input
              id="assignment-user-id"
              type="text"
              autoComplete="off"
              placeholder={t("results.assignment.userIdPlaceholder")}
              value={userId}
              onChange={(event) => {
                setUserId(event.target.value);
                resetAnalysis();
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && canAssign) {
                  void assignUser();
                }
              }}
            />
          </div>
          <div className="field" style={{ marginTop: "var(--space-3)" }}>
            <label htmlFor="assignment-attributes">{t("results.assignment.attributesLabel")}</label>
            <textarea
              id="assignment-attributes"
              rows={2}
              autoComplete="off"
              placeholder={t("results.assignment.attributesPlaceholder")}
              value={attributesText}
              onChange={(event) => {
                setAttributesText(event.target.value);
                resetAnalysis();
              }}
            />
          </div>
          <div className="actions">
            <button className="btn secondary" type="button" onClick={() => void assignUser()} disabled={!canAssign}>
              {loading ? t("results.assignment.assigning") : t("results.assignment.assignButton")}
            </button>
          </div>
        </>
      ) : (
        <div className="callout" style={{ marginTop: "var(--space-4)" }}>
          <Icon name="info" className="icon icon-inline" />
          <span>{t("results.assignment.saveFirst")}</span>
        </div>
      )}

      {error ? <div className="error" role="alert">{error}</div> : null}

      {result && !loading ? (
        <div
          className="callout"
          style={{
            marginTop: "var(--space-4)",
            borderColor: "var(--color-border-soft)",
            background: "var(--color-surface-muted)"
          }}
        >
          <Icon name={result.in_experiment ? "check" : "info"} className="icon icon-inline" />
          <div style={{ display: "grid", gap: "6px" }}>
            {result.in_experiment ? (
              <strong>{t("results.assignment.assignedTo", { variant: assignedVariantName })}</strong>
            ) : result.targeting_excluded ? (
              <strong>{t("results.assignment.targetingExcluded")}</strong>
            ) : result.namespace_excluded ? (
              <strong>{t("results.assignment.namespaceExcluded")}</strong>
            ) : (
              <strong>{t(result.sticky ? "results.assignment.recordedHoldout" : "results.assignment.holdout")}</strong>
            )}
            <span className="muted">
              {t("results.assignment.bucketLine", {
                user: result.user_id,
                bucket: result.hash != null ? formatStat(result.hash, 4) : "—"
              })}
            </span>
            {result.sticky && result.in_experiment ? <span className="muted">{t("results.assignment.stickyNote")}</span> : null}
            <span className="muted">{t("results.assignment.growthbookNote")}</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
