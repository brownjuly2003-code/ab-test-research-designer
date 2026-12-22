import type { RefObject } from "react";

import i18n, { t } from "../i18n";
import { getReviewSections, type FullPayload, type GuardrailMetricDraft, type ReviewItem } from "../lib/experiment";
import Spinner from "./Spinner";
import WizardBackendNotice from "./WizardBackendNotice";
import { translateValidationIssue } from "./wizardValidation";
import styles from "./WizardDraftStep.module.css";

// analysis_mode has no field.options in field-config.ts (its Draft-step UI is a bespoke radio
// pair, not the generic <select>), so its stored value needs its own translation lookup instead
// of the options-array mechanism the rest of the enum-backed fields use below.
const ANALYSIS_MODE_VALUE_KEYS: Record<string, string> = {
  frequentist: "wizardDraft.analysisFramework.frequentist",
  bayesian: "wizardDraft.analysisFramework.bayesian"
};

function describeGuardrails(metrics: GuardrailMetricDraft[]): string {
  const locale = i18n.resolvedLanguage;
  const numbers = new Intl.NumberFormat(locale === "ar" ? "ar-u-nu-latn" : locale, { maximumSignificantDigits: 17 });
  const number = (value: number | "" | undefined) => typeof value === "number" ? numbers.format(value) : "—";
  return metrics.map(metric => {
    const { name, metric_type: type, direction = "increase_is_bad", non_inferiority_margin_pct: margin } = metric;
    const harm = direction === "increase_is_bad" ? t("wizardReview.harmIncrease")
      : direction === "decrease_is_bad" ? t("wizardReview.harmDecrease") : direction;
    // The service treats an omitted margin as zero tolerance.
    const details = { harm, margin: number(margin === "" || margin == null ? 0 : margin) };
    if (type === "binary") {
      return t("wizardReview.binaryGuardrail", { name, ...details, rate: number(metric.baseline_rate) });
    }
    if (type === "continuous") {
      return t("wizardReview.continuousGuardrail", {
        name, ...details, mean: number(metric.baseline_mean), std: number(metric.std_dev)
      });
    }
    return `${name ?? "—"} (${type || "—"})`;
  }).join(" · ");
}

function translateReviewValue(item: ReviewItem): string {
  if (typeof item.rawValue === "boolean") {
    return item.rawValue ? t("wizardDraft.common.yes") : t("wizardDraft.common.no");
  }
  if (item.section === "constraints" && item.key === "analysis_mode") {
    const valueKey = ANALYSIS_MODE_VALUE_KEYS[String(item.rawValue ?? "")];
    if (valueKey) {
      return t(valueKey);
    }
  }
  if (item.options && item.options.length > 0) {
    const normalized = String(item.rawValue ?? "").trim();
    const match = item.options.find((option) => option.value === normalized);
    if (match) {
      return t(`wizardDraft.options.${item.section}.${item.key}.${match.value}`, { defaultValue: match.label });
    }
  }
  return item.value;
}

type WizardReviewStepProps = {
  headingRef?: RefObject<HTMLHeadingElement | null>;
  form: FullPayload;
  activeProjectId: string | null;
  hasUnsavedChanges: boolean;
  canMutateBackend: boolean;
  isReadOnlySession: boolean;
  canUseCompute: boolean;
  backendMutationMessage: string;
  validationErrors: string[];
  importingDraft: boolean;
  loading: boolean;
  saving: boolean;
  onBack: () => void;
  onSave: () => void;
  onStartNew: () => void;
  onImportDraft: () => void;
  onExportDraft: () => void;
  onRunAnalysis: () => void;
};

export default function WizardReviewStep({
  headingRef,
  form,
  activeProjectId,
  hasUnsavedChanges,
  canMutateBackend,
  isReadOnlySession,
  canUseCompute,
  backendMutationMessage,
  validationErrors,
  importingDraft,
  loading,
  saving,
  onBack,
  onSave,
  onStartNew,
  onImportDraft,
  onExportDraft,
  onRunAnalysis
}: WizardReviewStepProps) {
  const reviewSections = getReviewSections(form).map((section) => ({
    ...section,
    title: t(`wizardDraft.sections.${section.section}`, { defaultValue: section.title }),
    items: section.items.map((item) => ({
      ...item,
      label: t(`wizardDraft.fields.${item.section}.${item.key}`, { defaultValue: item.label }),
      value: item.key === "guardrail_metrics" ? describeGuardrails(form.metrics.guardrail_metrics) : translateReviewValue(item)
    }))
  }));
  const translatedValidationErrors = validationErrors.map(translateValidationIssue);

  return (
    <div className={`${styles.section} ${styles["step-content"]}`}>
      <h2 ref={headingRef} tabIndex={-1}>{t("wizardReview.title")}</h2>
      <div className="note">
        <strong>{activeProjectId ? t("wizardReview.savedProjectTitle") : t("wizardReview.newDraftTitle")}</strong>
        <div className="muted">
          {activeProjectId
            ? `${hasUnsavedChanges ? t("wizardReview.unsavedChangesPresent") : t("wizardReview.syncedWithLocalStorage")} ${t("wizardReview.description")}`
            : t("wizardReview.description")}
        </div>
      </div>
      {validationErrors.length > 0 ? (
        <div className="status" role="alert" aria-live="polite">
          <strong>{t("wizardReview.fixFields")}:</strong>
          <ul className="list">
            {translatedValidationErrors.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {!canUseCompute ? <WizardBackendNotice message={backendMutationMessage} /> : null}
      <div className="two-col">
        {reviewSections.map((section) => (
          <div key={section.title} className="card">
            <h3>{section.title}</h3>
            <ul className="list">
              {section.items.map((item) => (
                <li key={`${section.title}-${item.label}`}>
                  <strong>{item.label}:</strong> {item.value}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className={styles.footer}>
        <div className={styles["footer-tools"]}>
          <button className="btn ghost" disabled={loading || saving} onClick={onStartNew}>
            {t("wizardReview.newDraftButton")}
          </button>
          <button className="btn ghost" disabled={loading || saving || importingDraft} onClick={onImportDraft}>
            {importingDraft ? t("wizardReview.importing") : t("wizardReview.importDraft")}
          </button>
          <button className="btn ghost" disabled={loading || saving || importingDraft} onClick={onExportDraft}>
            {t("wizardReview.exportDraft")}
          </button>
        </div>
        <div className={["actions", styles["footer-nav"]].join(" ")}>
          <button className="btn secondary btn-back" disabled={loading} onClick={onBack}>
            {t("wizard.actions.back")}
          </button>
          {isReadOnlySession ? null : (
            <button
              className="btn ghost"
              disabled={!canMutateBackend || loading || saving}
              title={activeProjectId ? t("wizardReview.updateProjectTitle") : t("wizardReview.saveProjectTitle")}
              onClick={onSave}
            >
              {saving ? <><Spinner /> {t("wizardReview.saving")}</> : activeProjectId ? t("wizardReview.updateProject") : t("wizard.actions.save")}
            </button>
          )}
          <button
            className="btn primary"
            disabled={!canUseCompute || loading}
            title={t("wizardReview.runAnalysisTitle")}
            onClick={onRunAnalysis}
          >
            {loading ? <><Spinner /> {t("wizardReview.analyzing")}</> : t("wizard.actions.runAnalysis")}
          </button>
        </div>
      </div>
    </div>
  );
}
