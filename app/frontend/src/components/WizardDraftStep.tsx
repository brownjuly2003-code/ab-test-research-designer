import { useState, type RefObject } from "react";

import { t } from "../i18n";
import {
  getFieldValidationMessage,
  getSectionFieldValue,
  guardrailFieldIssues,
  maxSequentialLooks,
  planningParameterIssues,
  validateForm,
  type DraftFieldValue,
  type FullPayload,
  type FullPayloadSectionKey,
  type GuardrailMetricDraft,
  type SectionConfig
} from "../lib/experiment";
import { useCalculationPreview } from "../hooks/useCalculationPreview";
import { formatSensitivityNumber } from "../lib/formatNumber";
import { supportsCuped } from "../lib/metricCapabilities";
import HypothesisIdeationPanel from "./HypothesisIdeationPanel";
import LivePreviewPanel from "./LivePreviewPanel";
import SliderInput from "./SliderInput";
import Spinner from "./Spinner";
import Tooltip from "./Tooltip";
import WizardBackendNotice from "./WizardBackendNotice";
import { translateValidationIssue } from "./wizardValidation";
import styles from "./WizardDraftStep.module.css";

type WizardDraftStepProps = {
  headingRef?: RefObject<HTMLHeadingElement | null>;
  current: SectionConfig;
  form: FullPayload;
  canGoBack: boolean;
  activeProjectId: string | null;
  hasUnsavedChanges: boolean;
  canMutateBackend: boolean;
  isReadOnlySession: boolean;
  canUseCompute: boolean;
  backendMutationMessage: string;
  validationErrors: string[];
  fieldTouches?: { fields: ReadonlySet<string>; onTouch: (fieldId: string) => void };
  importingDraft: boolean;
  loading: boolean;
  saving: boolean;
  onUpdateSection: (section: FullPayloadSectionKey, key: string, value: DraftFieldValue) => void;
  onBack: () => void;
  onNext: () => void;
  onSave: () => void;
  onStartNew: () => void;
  onOpenTemplateGallery: () => void;
  onImportDraft: () => void;
  onExportDraft: () => void;
};

export default function WizardDraftStep({
  headingRef,
  current,
  form,
  canGoBack,
  activeProjectId,
  hasUnsavedChanges,
  canMutateBackend,
  isReadOnlySession,
  canUseCompute,
  backendMutationMessage,
  validationErrors,
  fieldTouches,
  importingDraft,
  loading,
  saving,
  onUpdateSection,
  onBack,
  onNext,
  onSave,
  onStartNew,
  onOpenTemplateGallery,
  onImportDraft,
  onExportDraft
}: WizardDraftStepProps) {
  const fields = current.fields
    .filter((field) => !(current.section === "metrics" && field.key === "guardrail_metrics"))
    .filter((field) => !(current.section === "constraints" && (field.key === "analysis_mode" || field.key === "n_looks")));
  const showLivePreview = current.section === "setup" || current.section === "metrics";
  const previewState = useCalculationPreview(form, showLivePreview);
  // A metric switch can change the rules for fields the user has already visited.
  const [localTouchedFields, setLocalTouchedFields] = useState(() => new Set<string>());
  const touchedFields = fieldTouches?.fields ?? localTouchedFields;
  const currentIssues = touchedFields.size ? validateForm(form) : [];
  const [editingFieldId, setEditingFieldId] = useState<string | null>(null);
  const planningIssues = current.section === "constraints" ? planningParameterIssues(form) : [];
  const guardrailMetrics = form.metrics.guardrail_metrics ?? [];
  const interimLooks = form.constraints.n_looks ?? 1;
  const { analysis_mode: analysisMode = "frequentist" } = form.constraints;
  const modeIssue = getFieldValidationMessage("constraints", "analysis_mode", planningIssues);
  const looksIssue = getFieldValidationMessage("constraints", "n_looks", planningIssues);
  const precisionUnit = form.metrics.metric_type === "binary" ? "pp" : "units";
  const cupedHasError = ["cuped_pre_experiment_std", "cuped_correlation"].some(
    key => getFieldValidationMessage("metrics", key, validationErrors)
  );
  const guardrailErrors = guardrailMetrics.map(guardrailFieldIssues);
  const guardrailIssues = [...new Set([
    ...validationErrors.filter(issue => getFieldValidationMessage("metrics", "guardrail_metrics", [issue])),
    ...guardrailErrors.flatMap(errors => Object.values(errors))
  ])];
  const translatedValidationErrors = validationErrors.map(translateValidationIssue);

  function readNextNumberValue(rawValue: string): number;
  function readNextNumberValue(rawValue: string, emptyValue: number | "" | null | undefined): number | "" | null;
  function readNextNumberValue(rawValue: string, emptyValue: ""): number | "";
  function readNextNumberValue(rawValue: string, emptyValue: null): number | null;
  function readNextNumberValue(rawValue: string, emptyValue: number): number;
  function readNextNumberValue(rawValue: string, emptyValue?: number | "" | null): number | "" | null {
    if (rawValue === "") {
      return emptyValue !== undefined ? emptyValue : 0;
    }

    return Number(rawValue);
  }

  function handleFieldBlur(fieldId: string) {
    setEditingFieldId(null);
    if (fieldTouches) {
      fieldTouches.onTouch(fieldId);
    } else {
      setLocalTouchedFields(current => current.has(fieldId) ? current : new Set(current).add(fieldId));
    }
  }

  function handleFieldChange(section: FullPayloadSectionKey, key: string, value: DraftFieldValue, fieldId: string) {
    setEditingFieldId(fieldId);
    onUpdateSection(section, key, value);
  }

  function updateGuardrail(index: number, key: keyof GuardrailMetricDraft, value: GuardrailMetricDraft[keyof GuardrailMetricDraft]) {
    const nextGuardrails: GuardrailMetricDraft[] = guardrailMetrics.map((guardrail, guardrailIndex) => {
      if (guardrailIndex !== index) {
        return guardrail;
      }

      if (key === "metric_type") {
        // Preserve the harm direction and margin across a metric-type switch (they are independent
        // of whether the guardrail is binary or continuous).
        const shared = {
          name: guardrail.name,
          direction: guardrail.direction ?? "increase_is_bad",
          non_inferiority_margin_pct: guardrail.non_inferiority_margin_pct ?? ""
        };
        return value === "continuous"
          ? {
              ...shared,
              metric_type: "continuous" as const,
              baseline_mean: guardrail.baseline_mean ?? "",
              std_dev: guardrail.std_dev ?? ""
            }
          : {
              ...shared,
              metric_type: "binary" as const,
              baseline_rate: guardrail.baseline_rate ?? ""
            };
      }

      return {
        ...guardrail,
        [key]: value
      };
    });

    onUpdateSection("metrics", "guardrail_metrics", nextGuardrails);
  }

  function guardrailValidation(index: number, key: keyof GuardrailMetricDraft) {
    const issue = guardrailErrors[index][key];
    return issue ? { "aria-invalid": true, "aria-describedby": `guardrail-error-${guardrailIssues.indexOf(issue)}` } : {};
  }

  function guardrailNumber(
    index: number,
    key: "baseline_rate" | "baseline_mean" | "std_dev" | "non_inferiority_margin_pct",
    idSuffix: string,
    label: string,
    ariaLabel = label
  ) {
    const id = `guardrail-${idSuffix}-${index + 1}`;
    return (
      <div className="field">
        <label htmlFor={id}>{t(`wizardDraft.guardrails.${label}`)}</label>
        <input
          id={id}
          {...guardrailValidation(index, key)}
          aria-label={t(`wizardDraft.guardrails.${ariaLabel}AriaLabel`, { index: index + 1 })}
          type="number"
          step="any"
          min={key === "non_inferiority_margin_pct" ? 0 : undefined}
          value={String(guardrailMetrics[index][key] ?? "")}
          onChange={(event) => updateGuardrail(index, key, readNextNumberValue(event.target.value, ""))}
        />
      </div>
    );
  }

  function addGuardrail() {
    onUpdateSection("metrics", "guardrail_metrics", [
      ...guardrailMetrics,
      {
        name: "",
        metric_type: "binary",
        baseline_rate: "",
        direction: "increase_is_bad",
        non_inferiority_margin_pct: ""
      }
    ]);
  }

  function removeGuardrail(index: number) {
    onUpdateSection(
      "metrics",
      "guardrail_metrics",
      guardrailMetrics.filter((_, guardrailIndex) => guardrailIndex !== index)
    );
  }

  return (
    <div className={`${styles.section} ${styles["step-content"]}`}>
      <h2 ref={headingRef} tabIndex={-1}>{t(`wizardDraft.sections.${current.section}`)}</h2>
      <div className="note">
        <strong>{activeProjectId ? t("wizardDraft.note.editingSavedProject") : t("wizardDraft.note.workingOnNewDraft")}</strong>
        <div className="muted">
          {activeProjectId
            ? t("wizardDraft.note.projectIdStatus", {
                projectId: activeProjectId,
                status: hasUnsavedChanges
                  ? t("wizardDraft.note.unsavedChangesPending")
                  : t("wizardDraft.note.allChangesSaved")
              })
            : t("wizardDraft.note.savingCreatesProject")}
        </div>
      </div>
      {validationErrors.length > 0 ? (
        <div className="status" role="alert" aria-live="polite">
          <strong>{t("wizardDraft.fixFields")}:</strong>
          <ul className="list">
            {translatedValidationErrors.map((issue, index) => (
              <li key={issue} id={`wizard-error-${index}`}>{issue}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {!canUseCompute ? <WizardBackendNotice message={backendMutationMessage} /> : null}
      <div className={styles.fields}>
        {current.section === "hypothesis" ? (
          <HypothesisIdeationPanel
            form={form}
            disabled={!canUseCompute}
            onApply={(candidate) => {
              handleFieldChange("hypothesis", "change_description", candidate.change, "hypothesis-change_description");
              if (candidate.rationale) {
                handleFieldChange("hypothesis", "hypothesis_statement", candidate.rationale, "hypothesis-hypothesis_statement");
              }
              if (candidate.primary_metric) {
                handleFieldChange("metrics", "primary_metric_name", candidate.primary_metric, "metrics-primary_metric_name");
              }
            }}
          />
        ) : null}
        {current.section === "constraints" ? (
          <div className={["field", styles.full, styles["guardrail-section"]].join(" ")}>
            <div className={styles["guardrail-header"]}>
              <div>
                <span className={styles["guardrail-title"]} id="analysis-mode-title">
                  {t("wizardDraft.analysisFramework.title")}
                </span>
                <p className={styles["guardrail-hint"]}>
                  {t("wizardDraft.analysisFramework.description")}
                </p>
              </div>
            </div>
            <div
              role="radiogroup"
              aria-labelledby="analysis-mode-title"
              aria-invalid={modeIssue ? true : undefined}
              aria-describedby={modeIssue ? "analysis-mode-error" : undefined}
              style={{
                display: "grid",
                gap: "12px",
                gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))"
              }}
            >
              <label
                style={{
                  display: "grid",
                  gap: "8px",
                  padding: "14px",
                  borderRadius: "var(--radius-md)",
                  border: "1px solid var(--color-border-soft)",
                  background: "var(--color-surface-elevated)",
                  cursor: "pointer"
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: "10px" }}>
                  <input
                    id="constraints-analysis_mode-frequentist"
                    type="radio"
                    name="analysis_mode"
                    value="frequentist"
                    checked={analysisMode === "frequentist"}
                    onChange={() => handleFieldChange("constraints", "analysis_mode", "frequentist", "constraints-analysis_mode")}
                  />
                  <strong>{t("wizardDraft.analysisFramework.frequentist")}</strong>
                </span>
                <span className="muted">{t("wizardDraft.analysisFramework.frequentistDescription")}</span>
              </label>
              <label
                style={{
                  display: "grid",
                  gap: "8px",
                  padding: "14px",
                  borderRadius: "var(--radius-md)",
                  border: "1px solid var(--color-border-soft)",
                  background: "var(--color-surface-elevated)",
                  cursor: "pointer"
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: "10px" }}>
                  <input
                    id="constraints-analysis_mode-bayesian"
                    type="radio"
                    name="analysis_mode"
                    value="bayesian"
                    checked={analysisMode === "bayesian"}
                    onChange={() => handleFieldChange("constraints", "analysis_mode", "bayesian", "constraints-analysis_mode")}
                  />
                  <strong>{t("wizardDraft.analysisFramework.bayesian")}</strong>
                </span>
                <span className="muted">{t("wizardDraft.analysisFramework.bayesianDescription")}</span>
              </label>
            </div>
            {modeIssue && <span id="analysis-mode-error" className={styles["field-error"]}>{translateValidationIssue(modeIssue)}</span>}
          </div>
        ) : null}
        {fields.map((field) => {
          const targetSection = field.section ?? current.section;
          const fieldId = `${String(targetSection)}-${field.key}`;
          const inactive = field.visibleWhen && !field.visibleWhen(form);
          const repairIssue = inactive ? getFieldValidationMessage(targetSection, field.key, planningIssues) : null;
          // A submitted setting from the other framework stays editable through the last keystroke.
          const keepEditing = current.section === "constraints" && fieldId === editingFieldId;
          if (inactive && !repairIssue && !keepEditing) return null;
          const value = getSectionFieldValue(form, targetSection, field.key);
          const fieldType = field.kind ?? "text";
          const fieldError = repairIssue || (touchedFields.has(fieldId)
            ? getFieldValidationMessage(targetSection, field.key, currentIssues) : null);
          const globalFieldError = getFieldValidationMessage(targetSection, field.key, validationErrors);
          const errorId = fieldError ? `${fieldId}-error`
            : globalFieldError ? `wizard-error-${validationErrors.indexOf(globalFieldError)}` : undefined;
          const validationProps = { "aria-invalid": errorId ? true : undefined, "aria-describedby": errorId };
          const translatedFieldLabel = t(`wizardDraft.fields.${String(targetSection)}.${field.key}`, { defaultValue: field.label });
          const inlineError = fieldError && (
            <span id={errorId} className={styles["field-error"]}>{translateValidationIssue(fieldError)}</span>
          );
          const translatedHelpText = field.helpText
            ? t(`wizardDraft.helpText.${field.key}`, { defaultValue: field.helpText })
            : null;
          const filled =
            typeof value === "boolean"
              ? true
              : Array.isArray(value)
                ? value.length > 0
                : String(value ?? "").trim().length > 0;
          const fieldClassName = [
            "field",
            field.fullWidth ? styles.full : "",
            errorId ? styles["error-state"] : "",
            filled ? styles.filled : ""
          ]
            .filter(Boolean)
            .join(" ");
          const label = (
            <span className={styles["field-label"]}>
              <span>
                {targetSection === "constraints" && field.key === "desired_precision"
                  ? `${translatedFieldLabel} (${precisionUnit})`
                  : translatedFieldLabel}
              </span>
              {translatedHelpText ? <Tooltip content={translatedHelpText} /> : null}
            </span>
          );

          if (fieldType === "textarea") {
            return (
              <div key={fieldId} className={fieldClassName}>
                <label htmlFor={fieldId}>{label}</label>
                <textarea
                  id={fieldId}
                  {...validationProps}
                  value={String(value ?? "")}
                  onChange={(event) => handleFieldChange(targetSection, field.key, event.target.value, fieldId)}
                  onBlur={() => handleFieldBlur(fieldId)}
                />
                {inlineError}
              </div>
            );
          }

          if (fieldType === "boolean") {
            return (
              <div key={fieldId} className={fieldClassName}>
                <label htmlFor={fieldId}>{label}</label>
                <select
                  id={fieldId}
                  {...validationProps}
                  value={String(value)}
                  onChange={(event) => handleFieldChange(targetSection, field.key, event.target.value === "true", fieldId)}
                  onBlur={() => handleFieldBlur(fieldId)}
                >
                  <option value="true">{t("wizardDraft.common.yes")}</option>
                  <option value="false">{t("wizardDraft.common.no")}</option>
                </select>
                {inlineError}
              </div>
            );
          }

          if (Array.isArray(field.options) && field.options.length > 0) {
            const custom = !field.options.some(option => option.value === value);
            const unsupported = custom && (field.key === "planned_test" || field.key === "metric_type");
            return (
              <div key={fieldId} className={fieldClassName}>
                <label htmlFor={fieldId}>{label}</label>
                <select
                  id={fieldId}
                  aria-invalid={errorId || unsupported ? true : undefined}
                  aria-describedby={errorId ?? (unsupported ? `${fieldId}-unsupported` : undefined)}
                  value={unsupported ? "" : String(value ?? "")}
                  onChange={(event) => handleFieldChange(targetSection, field.key, event.target.value, fieldId)}
                  onBlur={() => handleFieldBlur(fieldId)}
                >
                  {unsupported && <option id={`${fieldId}-unsupported`} value="" disabled>{t(field.key === "metric_type"
                    ? "wizardDraft.validation.primaryMetricType" : "wizardDraft.validation.plannedTestMismatch")}</option>}
                  {custom && !unsupported && <option value={String(value ?? "")}>{String(value ?? "")}</option>}
                  {field.options.map((option) => (
                    <option key={option.value} value={option.value}>
                      {t(`wizardDraft.options.${String(targetSection)}.${field.key}.${option.value}`, { defaultValue: option.label })}
                    </option>
                  ))}
                </select>
                {inlineError}
              </div>
            );
          }

          const mde = fieldId === "metrics-mde_pct";
          const power = fieldId === "metrics-power";
          if (typeof value === "number" && (mde || power || fieldId === "constraints-credibility")) {
            const range = mde
              ? { min: 0.1, max: form.metrics.metric_type === "continuous" ? 50 : 20, step: 0.1, unit: "%" }
              : { min: power ? 0.7 : 0.8, max: 0.99, step: 0.01 };
            return (
              <div key={fieldId} className={fieldClassName}>
                <SliderInput
                  id={fieldId}
                  label={translatedFieldLabel}
                  helpText={translatedHelpText ?? undefined}
                  value={value}
                  {...range}
                  formatValue={(nextValue) => mde
                    ? `${formatSensitivityNumber(nextValue)}%`
                    : formatSensitivityNumber(nextValue, "percent")}
                  errorId={errorId}
                  onBlur={() => handleFieldBlur(fieldId)}
                  onChange={(nextValue) => handleFieldChange(targetSection, field.key, nextValue, fieldId)}
                />
                {inlineError}
              </div>
            );
          }

          return (
            <div key={fieldId} className={fieldClassName}>
              <label htmlFor={fieldId}>{label}</label>
              <input
                id={fieldId}
                type={fieldType === "number" ? "number" : "text"}
                step={fieldType === "number" ? "any" : undefined}
                {...validationProps}
                value={String(value ?? "")}
                onChange={(event) =>
                  handleFieldChange(
                    targetSection,
                    field.key,
                    fieldType === "number"
                      ? readNextNumberValue(event.target.value, field.emptyValue)
                      : event.target.value,
                    fieldId
                  )
                }
                onBlur={() => handleFieldBlur(fieldId)}
              />
              {inlineError}
            </div>
          );
        })}
      {current.section === "constraints" ? (
          <div className={["field", styles.full].join(" ")}>
            <label htmlFor="constraints-n_looks">
              <span className={styles["field-label"]}>
                <span>{t("wizardDraft.interimAnalyses.title")}</span>
                <Tooltip content={t("wizardDraft.interimAnalyses.tooltip")} />
              </span>
            </label>
            <select
              id="constraints-n_looks"
              aria-invalid={looksIssue ? true : undefined}
              aria-describedby={looksIssue ? "looks-error" : undefined}
              value={looksIssue ? "" : String(interimLooks)}
              onChange={(event) => handleFieldChange("constraints", "n_looks", Number(event.target.value), "constraints-n_looks")}
              onBlur={() => handleFieldBlur("constraints-n_looks")}
            >
              {looksIssue && <option id="looks-error" value="" disabled>{translateValidationIssue(looksIssue)}</option>}
              {Array.from({ length: maxSequentialLooks }, (_, i) => (
                <option key={i} value={i + 1}>
                  {i < 5 ? t(`wizardDraft.interimAnalyses.options.${i + 1}`)
                    : t("wizardDraft.interimAnalyses.total", { total: i + 1 })}
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </div>
      {current.section === "metrics" && supportsCuped(form.metrics) ? (
        <div
          className={[
            "field",
            styles.full,
            styles["cuped-section"],
            cupedHasError ? styles["error-state"] : ""
          ].filter(Boolean).join(" ")}
        >
          <div className={styles["cuped-header"]}>
            <div>
              <label className={styles["guardrail-title"]} htmlFor="metrics-cuped_enabled">
                {t("wizardDraft.cuped.title")}
              </label>
              <p className={styles["guardrail-hint"]}>
                {t("wizardDraft.cuped.description")}
              </p>
            </div>
            <span className={styles["optional-badge"]}>{t("wizardDraft.common.optional")}</span>
          </div>
          <label className={styles["cuped-toggle"]} htmlFor="metrics-cuped_enabled">
            <input
              id="metrics-cuped_enabled"
              type="checkbox"
              checked={form.metrics.cuped_enabled}
              onChange={(event) => handleFieldChange("metrics", "cuped_enabled", event.target.checked, "metrics-cuped_enabled")}
            />
            <span>{t("wizardDraft.cuped.enable")}</span>
            <Tooltip content={t("wizardDraft.cuped.enableTooltip")} />
          </label>
          {form.metrics.cuped_enabled ? (
            <div className={styles["cuped-fields"]}>
              {([
                ["cuped_pre_experiment_std", t("wizardDraft.cuped.preExperimentStdDev"), t("wizardDraft.cuped.preExperimentStdDevTooltip")],
                ["cuped_correlation", t("wizardDraft.cuped.correlationWithOutcome"), t("wizardDraft.cuped.correlationWithOutcomeTooltip")]
              ] as const).map(([key, title, hint]) => {
                const id = `metrics-${key}`;
                const error = getFieldValidationMessage("metrics", key, touchedFields.has(id) ? currentIssues : validationErrors);
                return (
                  <div key={key} className={error ? `field ${styles["error-state"]}` : "field"}>
                    <label htmlFor={id}>
                      <span className={styles["field-label"]}>
                        <span>{title}</span>
                        <Tooltip content={hint} />
                      </span>
                    </label>
                    <input
                      id={id}
                      type="number"
                      step="any"
                      aria-invalid={error ? true : undefined}
                      aria-describedby={error ? `${id}-error` : undefined}
                      value={form.metrics[key]}
                      onChange={(event) => handleFieldChange("metrics", key, readNextNumberValue(event.target.value, ""), id)}
                      onBlur={() => handleFieldBlur(id)}
                    />
                    {error && <span id={`${id}-error`} className={styles["field-error"]}>{translateValidationIssue(error)}</span>}
                  </div>
                );
              })}
            </div>
          ) : null}
        </div>
      ) : null}
      {current.section === "metrics" ? (
        <div
          className={[
            "field",
            styles.full,
            styles["guardrail-section"],
            guardrailIssues.length > 0 ? styles["error-state"] : ""
          ].join(" ")}
        >
          <div className={styles["guardrail-header"]}>
            <div>
              <label className={styles["guardrail-title"]} htmlFor="guardrail-metric-name-1">
                {t("wizardDraft.guardrails.title")}
              </label>
              <p className={styles["guardrail-hint"]}>
                {t("wizardDraft.guardrails.description")}
              </p>
            </div>
            <span className={styles["optional-badge"]}>{t("wizardDraft.common.optional")}</span>
          </div>
          <div className={styles["guardrail-list"]}>
            {guardrailMetrics.map((guardrail, index) => (
              <div key={index} className={styles["guardrail-item"]}>
                <div className={styles["guardrail-row"]}>
                  <div className="field">
                    <label htmlFor={`guardrail-metric-name-${index + 1}`}>{t("wizardDraft.guardrails.metricName")}</label>
                    <input
                      id={`guardrail-metric-name-${index + 1}`}
                      {...guardrailValidation(index, "name")}
                      aria-label={t("wizardDraft.guardrails.metricNameAriaLabel", { index: index + 1 })}
                      value={guardrail.name}
                      onChange={(event) => updateGuardrail(index, "name", event.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor={`guardrail-metric-type-${index + 1}`}>{t("wizardDraft.guardrails.metricType")}</label>
                    <select
                      id={`guardrail-metric-type-${index + 1}`}
                      aria-label={t("wizardDraft.guardrails.metricTypeAriaLabel", { index: index + 1 })}
                      {...guardrailValidation(index, "metric_type")}
                      value={guardrailErrors[index].metric_type ? "" : guardrail.metric_type}
                      onChange={(event) => updateGuardrail(index, "metric_type", event.target.value)}
                    >
                      {guardrailErrors[index].metric_type && <option disabled value="">{t("wizardDraft.validation.guardrailMetricType")}</option>}
                      <option value="binary">{t("wizardDraft.guardrails.binaryPct")}</option>
                      <option value="continuous">{t("wizardDraft.guardrails.continuous")}</option>
                    </select>
                  </div>
                  <button
                    className="btn ghost"
                    type="button"
                    aria-label={t("wizardDraft.guardrails.removeAriaLabel", { index: index + 1 })}
                    onClick={() => removeGuardrail(index)}
                  >
                    {t("wizardDraft.guardrails.remove")}
                  </button>
                </div>
                <div className={styles["guardrail-metric-fields"]}>
                  {guardrail.metric_type === "binary" && guardrailNumber(index, "baseline_rate", "baseline-rate", "baselinePct", "baselineRate")}
                  {guardrail.metric_type === "continuous" && (
                    <>
                      {guardrailNumber(index, "baseline_mean", "baseline-mean", "baselineMean")}
                      {guardrailNumber(index, "std_dev", "std-dev", "stdDev")}
                    </>
                  )}
                  <div className="field">
                    <label htmlFor={`guardrail-direction-${index + 1}`}>{t("wizardDraft.guardrails.direction")}</label>
                    <select
                      id={`guardrail-direction-${index + 1}`}
                      aria-label={t("wizardDraft.guardrails.directionAriaLabel", { index: index + 1 })}
                      {...guardrailValidation(index, "direction")}
                      value={guardrailErrors[index].direction ? "" : guardrail.direction ?? "increase_is_bad"}
                      onChange={(event) => updateGuardrail(index, "direction", event.target.value)}
                    >
                      {guardrailErrors[index].direction && <option disabled value="">{t("wizardDraft.validation.guardrailDirection")}</option>}
                      <option value="increase_is_bad">{t("wizardDraft.guardrails.increaseIsBad")}</option>
                      <option value="decrease_is_bad">{t("wizardDraft.guardrails.decreaseIsBad")}</option>
                    </select>
                  </div>
                  {guardrailNumber(index, "non_inferiority_margin_pct", "margin", "marginPct", "margin")}
                </div>
              </div>
            ))}
          </div>
          {guardrailMetrics.length < 3 ? (
            <button className="btn secondary" type="button" onClick={addGuardrail}>
              {t("wizardDraft.guardrails.add")}
            </button>
          ) : null}
          {guardrailIssues.length > 0 ? (
            <ul className={`list ${styles["guardrail-errors"]}`}>
              {guardrailIssues.map((issue, index) => (
                <li key={issue} id={`guardrail-error-${index}`}>{translateValidationIssue(issue)}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {showLivePreview ? (
        <LivePreviewPanel
          result={previewState.result}
          trafficSplit={previewState.trafficSplit}
          isLoading={previewState.isLoading}
          error={previewState.error}
        />
      ) : null}

      <div className={styles.footer}>
        <div className={styles["footer-tools"]}>
          <button className="btn ghost" disabled={loading || saving} onClick={onStartNew}>
            {t("wizardDraft.buttons.newDraft")}
          </button>
          {current.section === "project" ? (
            <button className="btn ghost" disabled={loading || saving} onClick={onOpenTemplateGallery}>
              {t("wizardDraft.buttons.startFromTemplate")}
            </button>
          ) : null}
          <button className="btn ghost" disabled={loading || saving || importingDraft} onClick={onImportDraft}>
            {importingDraft ? <><Spinner /> {t("wizardDraft.buttons.importing")}</> : t("wizardDraft.buttons.importDraft")}
          </button>
          <button className="btn ghost" disabled={loading || saving || importingDraft} onClick={onExportDraft}>
            {t("wizardDraft.buttons.exportDraft")}
          </button>
        </div>
        <div className={["actions", styles["footer-nav"]].join(" ")}>
          <button className="btn secondary btn-back" disabled={!canGoBack || loading} onClick={onBack}>
            {t("wizard.actions.back")}
          </button>
          {isReadOnlySession ? null : (
            <button
              className="btn ghost"
              disabled={!canMutateBackend || loading || saving}
              title={activeProjectId ? t("wizardDraft.buttons.updateProjectTitle") : t("wizardDraft.buttons.saveProjectTitle")}
              onClick={onSave}
            >
              {saving ? <><Spinner /> {t("wizardDraft.buttons.saving")}</> : activeProjectId ? t("wizardDraft.buttons.updateProject") : t("wizard.actions.save")}
            </button>
          )}
          <button className="btn primary" disabled={loading} onClick={onNext}>
            {t("wizard.actions.next")}
          </button>
        </div>
      </div>
    </div>
  );
}
