// @vitest-environment jsdom

import { act, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../hooks/useCalculationPreview", () => ({
  useCalculationPreview: vi.fn()
}));

import { useCalculationPreview } from "../hooks/useCalculationPreview";
import i18n from "../i18n";
import {
  cloneInitialState,
  sections,
  setSectionFieldValue,
  validateForm,
  validateStep,
  type DraftFieldValue,
  type FullPayload,
  type FullPayloadSectionKey
} from "../lib/experiment";
import { changeValue, click, flushEffects, renderIntoDocument } from "../test/dom";
import WizardDraftStep from "./WizardDraftStep";

function buildPreviewResult(overrides: Record<string, unknown> = {}) {
  return {
    calculation_summary: {
      metric_type: "binary" as const,
      baseline_value: 0.042,
      mde_pct: 5,
      mde_absolute: 0.0021,
      alpha: 0.05,
      power: 0.8
    },
    results: {
      sample_size_per_variant: 100,
      total_sample_size: 200,
      effective_daily_traffic: 5000,
      estimated_duration_days: 12
    },
    assumptions: [],
    warnings: [],
    bonferroni_note: null,
    cuped_std: null,
    cuped_sample_size_per_variant: null,
    cuped_variance_reduction_pct: null,
    cuped_duration_days: null,
    ...overrides
  };
}

function getSection(sectionKey: FullPayloadSectionKey) {
  const section = sections.find((item) => item.section === sectionKey);
  if (!section) {
    throw new Error(`Section not found: ${sectionKey}`);
  }
  return section;
}

function createStepProps(currentSection: FullPayloadSectionKey, form: FullPayload) {
  return {
    current: getSection(currentSection),
    form,
    canGoBack: true,
    activeProjectId: null,
    hasUnsavedChanges: false,
    canMutateBackend: true,
    isReadOnlySession: false,
    canUseCompute: true,
    backendMutationMessage: "",
    validationErrors: [],
    importingDraft: false,
    loading: false,
    saving: false,
    onUpdateSection: () => {},
    onBack: () => {},
    onNext: () => {},
    onSave: () => {},
    onStartNew: () => {},
    onOpenTemplateGallery: () => {},
    onImportDraft: () => {},
    onExportDraft: () => {}
  };
}

function WizardDraftStepHarness() {
  return <WizardDraftStepHarnessWithSection currentSection="metrics" />;
}

function WizardDraftStepHarnessWithSection({
  currentSection
}: {
  currentSection: FullPayloadSectionKey;
}) {
  const [form, setForm] = useState(cloneInitialState());

  function handleUpdate(section: FullPayloadSectionKey, key: string, value: DraftFieldValue) {
    setForm((current) => setSectionFieldValue(current, section, key, value));
  }

  return (
    <WizardDraftStep
      current={getSection(currentSection)}
      form={form}
      canGoBack={true}
      activeProjectId={null}
      hasUnsavedChanges={false}
      canMutateBackend={true}
      isReadOnlySession={false}
      canUseCompute={true}
      backendMutationMessage=""
      validationErrors={[]}
      importingDraft={false}
      loading={false}
      saving={false}
      onUpdateSection={handleUpdate}
      onBack={() => {}}
      onNext={() => {}}
      onSave={() => {}}
      onStartNew={() => {}}
      onOpenTemplateGallery={() => {}}
      onImportDraft={() => {}}
      onExportDraft={() => {}}
    />
  );
}

describe("WizardDraftStep", () => {
  beforeEach(() => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: buildPreviewResult(),
      isLoading: false,
      error: null
    });
  });

  it("shows live preview only on setup and metrics sections", async () => {
    const form = cloneInitialState();
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("setup", form)} />);
    try {
      await flushEffects();
      expect(view.container.querySelector(".live-preview-panel")).not.toBeNull();

      await view.rerender(<WizardDraftStep {...createStepProps("metrics", form)} />);
      await flushEffects();
      expect(view.container.querySelector(".live-preview-panel")).not.toBeNull();

      await view.rerender(<WizardDraftStep {...createStepProps("constraints", form)} />);
      await flushEffects();
      expect(view.container.querySelector(".live-preview-panel")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    {
      metricType: "ratio",
      issues: {
        baseline_value: "Базовое значение метрики-отношения должно быть больше 0.",
        std_dev: "Для метрики-отношения стандартное отклонение должно быть больше 0.",
        numerator_metric_name: "Укажите название метрики числителя длиной до 100 символов.",
        denominator_metric_name: "Укажите название метрики знаменателя длиной до 100 символов."
      }
    },
    {
      metricType: "count",
      issues: {
        baseline_value: "Базовое значение счётной метрики должно быть больше 0.",
        exposure_per_user: "Экспозиция на пользователя должна быть больше 0."
      }
    }
  ] as const)("marks invalid $metricType fields and lists the errors in Russian", async ({ metricType, issues }) => {
    const form = cloneInitialState();
    form.metrics.metric_type = metricType;
    form.metrics.baseline_value = 0;
    form.metrics.std_dev = 0;
    form.metrics.exposure_per_user = 0;
    const previousLanguage = i18n.language;
    await i18n.changeLanguage("ru");
    try {
      const view = await renderIntoDocument(
        <WizardDraftStep {...createStepProps("metrics", form)} validationErrors={validateForm(form)} />
      );
      try {
        for (const [field, message] of Object.entries(issues)) {
          const input = view.container.querySelector(`#metrics-${field}`);
          expect.soft(input?.getAttribute("aria-invalid")).toBe("true");
          expect.soft(view.container.querySelector('[role="alert"]')?.textContent).toContain(message);
          expect.soft(document.getElementById(input!.getAttribute("aria-describedby")!)?.textContent).toBe(message);
        }
      } finally {
        await view.unmount();
      }
    } finally {
      await i18n.changeLanguage(previousLanguage);
    }
  });

  it("reports each field once when focus moves through the metric form", async () => {
    const touched: string[] = [];
    const view = await renderIntoDocument(
      <WizardDraftStep
        {...createStepProps("metrics", cloneInitialState())}
        fieldTouches={{ fields: new Set(), onTouch: id => touched.push(id) }}
      />
    );
    try {
      const name = view.container.querySelector<HTMLInputElement>("#metrics-primary_metric_name")!;
      const metric = view.container.querySelector<HTMLSelectElement>("#metrics-metric_type")!;
      await act(async () => {
        name.focus();
        metric.focus();
        metric.blur();
      });
      expect(touched).toEqual([name.id, metric.id]);
    } finally {
      await view.unmount();
    }
  });

  it("shows a localized inline error for a touched textarea", async () => {
    const form = cloneInitialState();
    form.hypothesis.change_description = "";
    const props = createStepProps("hypothesis", form);
    const current = {
      ...props.current,
      fields: [{ key: "change_description", label: "Change description", kind: "textarea" as const }]
    };
    const previousLanguage = i18n.language;
    await i18n.changeLanguage("ru");
    try {
      const view = await renderIntoDocument(<WizardDraftStep {...props} current={current} />);
      try {
        const field = view.container.querySelector<HTMLTextAreaElement>("textarea#hypothesis-change_description")!;
        await act(async () => {
          field.focus();
          field.blur();
        });
        expect(field.getAttribute("aria-invalid")).toBe("true");
        expect(field.nextElementSibling?.textContent).toBe("Описание изменения обязательно.");
        expect(document.getElementById(field.getAttribute("aria-describedby")!)).toBe(field.nextElementSibling);
      } finally {
        await view.unmount();
      }
    } finally {
      await i18n.changeLanguage(previousLanguage);
    }
  });

  it("rechecks a touched baseline when the metric changes", async () => {
    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      const metric = view.container.querySelector<HTMLSelectElement>("#metrics-metric_type")!;
      const baseline = view.container.querySelector<HTMLInputElement>("#metrics-baseline_value")!;
      await changeValue(metric, "ratio");
      await changeValue(baseline, "0");
      await act(async () => {
        baseline.focus();
        baseline.blur();
      });
      expect(baseline.getAttribute("aria-invalid")).toBe("true");
      expect(view.container.textContent).toContain("Ratio baseline value must be greater than 0.");
      await changeValue(metric, "count");
      expect(view.container.textContent).toContain("Count baseline value must be greater than 0.");
      expect(view.container.textContent).not.toContain("Ratio baseline value must be greater than 0.");
      await changeValue(metric, "binary");
      await changeValue(baseline, "2");
      expect(baseline.getAttribute("aria-invalid")).toBe("true");
      await changeValue(metric, "ratio");
      expect(baseline.hasAttribute("aria-invalid")).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("keeps MDE and power slider controls synchronized", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await flushEffects();

      const mdeSlider = view.container.querySelector('input[aria-label="MDE % slider"]');
      const mdeNumber = view.container.querySelector("#metrics-mde_pct");

      if (!(mdeSlider instanceof HTMLInputElement)) {
        throw new Error("MDE slider was not rendered");
      }
      if (!(mdeNumber instanceof HTMLInputElement)) {
        throw new Error("MDE number input was not rendered");
      }

      await changeValue(mdeSlider, "7.5");
      await flushEffects();
      expect(mdeNumber.value).toBe("7.5");

      await changeValue(mdeNumber, "9.5");
      await flushEffects();
      expect(mdeSlider.value).toBe("9.5");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { step: "metrics", section: "metrics", key: "mde_pct", value: 0.01235, label: "0.01235%" },
    { step: "constraints", section: "metrics", key: "power", value: 0.99525, label: "99.525%" },
    { step: "constraints", section: "constraints", key: "credibility", value: 0.999975, label: "99.9975%" }
  ] as const)("accepts and reopens an exact $key outside the quick slider range", async ({ step, section, key, value, label }) => {
    const form = cloneInitialState();
    if (key === "credibility") form.constraints.analysis_mode = "bayesian";
    const onUpdateSection = vi.fn();
    const props = { ...createStepProps(step, form), onUpdateSection };
    const view = await renderIntoDocument(<WizardDraftStep {...props} />);
    try {
      const input = view.container.querySelector<HTMLInputElement>(`#${section}-${key}`)!;
      await changeValue(input, String(value));
      expect.soft(onUpdateSection).toHaveBeenCalledWith(section, key, value);

      await view.rerender(<WizardDraftStep {...props} form={setSectionFieldValue(form, section, key, value)} />);
      expect(input.valueAsNumber).toBe(value);
      expect.soft(input.validity.valid).toBe(true);
      expect(view.container.textContent).toContain(label);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { mode: "bayesian", section: "metrics", key: "alpha", invalid: 0, valid: 0.025 },
    { mode: "bayesian", section: "metrics", key: "power", invalid: 1, valid: 0.875 },
    { mode: "frequentist", section: "constraints", key: "credibility", invalid: 0.5, valid: 0.987 },
    { mode: "frequentist", section: "constraints", key: "desired_precision", invalid: -1, valid: 0.125 }
  ] as const)("can repair inactive $key on the constraints step in $mode mode", async ({ mode, section, key, invalid, valid }) => {
    const form = cloneInitialState();
    Object.assign(form.constraints, { analysis_mode: mode, desired_precision: 0.5 });
    const draft = setSectionFieldValue(form, section, key, invalid);
    const onUpdateSection = vi.fn();
    const props = { ...createStepProps("constraints", draft), onUpdateSection };
    const view = await renderIntoDocument(<WizardDraftStep {...props} />);
    try {
      expect.soft(validateStep("metrics", draft)).toEqual([]);
      expect.soft(validateStep("constraints", draft)).toHaveLength(1);
      const selector = `#${section}-${key}`;
      const input = view.container.querySelector<HTMLInputElement>(selector);
      expect(input?.getAttribute("aria-invalid")).toBe("true");
      const description = input!.getAttribute("aria-describedby");
      expect.soft(document.getElementById(description!)?.textContent).toBe(validateStep("constraints", draft)[0]);
      const slider = input!.parentElement!.querySelector('input[type="range"]');
      if (key === "power" || key === "credibility") {
        expect.soft(slider?.getAttribute("aria-describedby")).toBe(description);
      }
      await changeValue(input!, String(valid));
      expect(onUpdateSection).toHaveBeenCalledWith(section, key, valid);
      const corrected = setSectionFieldValue(draft, section, key, valid);
      await view.rerender(<WizardDraftStep {...props} form={corrected} />);
      expect(view.container.querySelector(selector)).toBe(input);
      expect(input!.hasAttribute("aria-describedby")).toBe(false);
      expect(slider?.hasAttribute("aria-describedby")).not.toBe(true);
      expect(validateStep("constraints", corrected)).toEqual([]);
    } finally {
      await view.unmount();
    }
  });

  it("adds guardrail rows, toggles metric-specific inputs, and hides the add button at three items", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Guardrail metrics");
      const firstGuardrailName = view.container.querySelector("#guardrail-metric-name-1");
      if (!(firstGuardrailName instanceof HTMLInputElement)) {
        throw new Error("First guardrail name input was not rendered");
      }

      expect(firstGuardrailName.value).toBe("Payment error rate");

      const addButton = Array.from(view.container.querySelectorAll("button")).find(
        (button) => button.textContent?.includes("Add guardrail metric")
      );
      if (!(addButton instanceof HTMLButtonElement)) {
        throw new Error("Add guardrail metric button was not rendered");
      }

      await click(addButton);
      await flushEffects();

      const metricTypeInputs = Array.from(
        view.container.querySelectorAll('select[aria-label^="Guardrail metric type"]')
      );
      const lastMetricType = metricTypeInputs[metricTypeInputs.length - 1];
      if (!(lastMetricType instanceof HTMLSelectElement)) {
        throw new Error("Guardrail metric type select was not rendered");
      }

      await changeValue(lastMetricType, "continuous");
      await flushEffects();

      expect(view.container.querySelector('input[aria-label="Guardrail baseline mean 3"]')).not.toBeNull();
      expect(view.container.querySelector('input[aria-label="Guardrail std dev 3"]')).not.toBeNull();
      expect(view.container.textContent).not.toContain("Add guardrail metric");
    } finally {
      await view.unmount();
    }
  });

  it("does not present an incompatible imported test as a selected z-test", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({ result: null, isLoading: false, error: null });
    const form = cloneInitialState();
    form.metrics.planned_test = "mann_whitney";
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("metrics", form)} />);
    try {
      const select = view.container.querySelector<HTMLSelectElement>("#metrics-planned_test")!;
      expect.soft(select.value).toBe("");
      expect.soft(select.getAttribute("aria-invalid")).toBe("true");
      expect(select.selectedOptions[0]?.textContent).toBe("Choose a planned analysis supported by this metric.");
      expect(document.getElementById(select.getAttribute("aria-describedby")!)?.textContent).toBe(select.selectedOptions[0].textContent);
    } finally {
      await view.unmount();
    }
  });

  it("offers metric-specific planned tests and reveals the TOST margin input", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await flushEffects();

      // Binary default: z-test + Fisher's exact, no margin input.
      const binaryPlannedTest = view.container.querySelector("#metrics-planned_test");
      if (!(binaryPlannedTest instanceof HTMLSelectElement)) {
        throw new Error("Planned test select was not rendered for the binary metric");
      }
      const binaryOptions = Array.from(binaryPlannedTest.options).map((option) => option.value);
      expect(binaryOptions).toEqual(["z_test", "fisher_exact"]);
      expect(view.container.querySelector("#metrics-equivalence_margin_pct")).toBeNull();

      const metricType = view.container.querySelector("#metrics-metric_type");
      if (!(metricType instanceof HTMLSelectElement)) {
        throw new Error("Metric type select was not rendered");
      }
      await changeValue(metricType, "continuous");
      await flushEffects();

      const continuousPlannedTest = view.container.querySelector("#metrics-planned_test");
      if (!(continuousPlannedTest instanceof HTMLSelectElement)) {
        throw new Error("Planned test select was not rendered for the continuous metric");
      }
      const continuousOptions = Array.from(continuousPlannedTest.options).map(
        (option) => option.value
      );
      expect(continuousOptions).toEqual(["z_test", "mann_whitney", "tost"]);
      expect(view.container.querySelector("#metrics-cuped_enabled")).not.toBeNull();
      await changeValue(continuousPlannedTest, "mann_whitney");
      expect.soft(view.container.querySelector("#metrics-cuped_enabled")).toBeNull();

      // The equivalence margin appears only once TOST is chosen.
      expect(view.container.querySelector("#metrics-equivalence_margin_pct")).toBeNull();
      await changeValue(continuousPlannedTest, "tost");
      await flushEffects();
      const tostSelects = view.container.querySelectorAll<HTMLSelectElement>("#metrics-planned_test");
      expect.soft(tostSelects).toHaveLength(1);
      expect.soft(tostSelects[0]?.value).toBe("tost");
      expect.soft(view.container.querySelector("#metrics-cuped_enabled")).toBeNull();
      expect.soft(Array.from(tostSelects[0]?.options ?? [], (option) => option.value)).toEqual(continuousOptions);
      const margin = view.container.querySelector<HTMLInputElement>("#metrics-equivalence_margin_pct")!;
      expect(margin).not.toBeNull();
      await act(async () => {
        margin.focus();
        margin.blur();
      });
      expect(margin.getAttribute("aria-invalid")).toBe("true");
      expect(margin.nextElementSibling?.textContent).toBe("Enter a positive equivalence margin for TOST.");
      await changeValue(margin, "0.5");
      expect(margin.hasAttribute("aria-invalid")).toBe(false);

      // Switching the metric type falls back to the default z plan (no stale rank/TOST choice).
      await changeValue(metricType, "binary");
      await flushEffects();
      const resetPlannedTest = view.container.querySelector("#metrics-planned_test");
      if (!(resetPlannedTest instanceof HTMLSelectElement)) {
        throw new Error("Planned test select disappeared after switching back to binary");
      }
      expect(resetPlannedTest.value).toBe("z_test");
      expect(view.container.querySelector("#metrics-equivalence_margin_pct")).toBeNull();

      await changeValue(resetPlannedTest, "fisher_exact");
      await flushEffects();
      const fisherSelects = view.container.querySelectorAll<HTMLSelectElement>("#metrics-planned_test");
      expect.soft(fisherSelects).toHaveLength(1);
      expect.soft(fisherSelects[0]?.value).toBe("fisher_exact");
      expect.soft(Array.from(fisherSelects[0]?.options ?? [], (option) => option.value)).toEqual(binaryOptions);
    } finally {
      await view.unmount();
    }
  });

  it("requires an explicit choice for unsupported guardrail types and harm directions", async () => {
    const draft = cloneInitialState();
    Object.assign(draft.metrics.guardrail_metrics[0], { metric_type: "ratio", direction: "unknown" });
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("metrics", draft)} />);
    try {
      for (const id of ["guardrail-metric-type-1", "guardrail-direction-1"]) {
        const select = view.container.querySelector<HTMLSelectElement>(`#${id}`)!;
        expect.soft(select.getAttribute("aria-invalid")).toBe("true");
        expect.soft(select.selectedOptions[0].disabled).toBe(true);
        expect.soft(select.selectedOptions[0].textContent).toBeTruthy();
        expect.soft(document.getElementById(select.getAttribute("aria-describedby")!)?.textContent)
          .toBe(select.selectedOptions[0].textContent);
      }
      expect(view.container.querySelector("#guardrail-baseline-mean-1, #guardrail-std-dev-1, #guardrail-baseline-rate-1")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("marks only the affected guardrail inputs and lists each diagnostic once", async () => {
    const form = cloneInitialState();
    Object.assign(form.metrics.guardrail_metrics[0], { non_inferiority_margin_pct: -1 });
    Object.assign(form.metrics.guardrail_metrics[1], { baseline_mean: "", std_dev: -1 });
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("metrics", form)} />);
    try {
      const invalid = Array.from(view.container.querySelectorAll('[id^="guardrail-"][aria-invalid="true"]'), field => field.id);
      expect.soft(invalid).toEqual(["guardrail-margin-1", "guardrail-baseline-mean-2", "guardrail-std-dev-2"]);
      const errors = Array.from(view.container.querySelectorAll("li"), item => item.textContent);
      expect.soft(errors).toContain("Guardrail tolerance must be zero or positive.");
      expect.soft(errors.filter(issue => issue === "Continuous guardrails require baseline mean and positive std dev.")).toHaveLength(1);
      for (const id of invalid) {
        const field = document.getElementById(id)!;
        expect.soft(document.getElementById(field.getAttribute("aria-describedby")!)?.textContent).toBe(
          id === "guardrail-margin-1" ? "Guardrail tolerance must be zero or positive."
            : "Continuous guardrails require baseline mean and positive std dev."
        );
      }
    } finally {
      await view.unmount();
    }
  });

  it("updates guardrail error descriptions after another field is corrected", async () => {
    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      const name = view.container.querySelector<HTMLInputElement>("#guardrail-metric-name-1")!;
      const rate = view.container.querySelector<HTMLInputElement>("#guardrail-baseline-rate-1")!;
      await changeValue(name, "");
      await changeValue(rate, "100");
      const message = (input: HTMLInputElement) => document.getElementById(input.getAttribute("aria-describedby")!)?.textContent;
      expect.soft(message(name)).toBe("Guardrail metric names are required.");
      expect.soft(message(rate)).toBe("Binary guardrails require a baseline % between 0 and 100.");
      await changeValue(name, "Payment failures");
      expect(name.hasAttribute("aria-describedby")).toBe(false);
      expect.soft(message(rate)).toBe("Binary guardrails require a baseline % between 0 and 100.");
      await changeValue(rate, "0.5");
      expect(rate.hasAttribute("aria-describedby")).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("keeps focus in the guardrail name while typing", async () => {
    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      const input = view.container.querySelector<HTMLInputElement>("#guardrail-metric-name-1")!;
      input.focus();
      await changeValue(input, "R");
      expect(document.activeElement).toBe(input);
      await changeValue(input, "Refunds");
      expect(view.container.querySelector<HTMLInputElement>("#guardrail-metric-name-1")?.value).toBe("Refunds");
    } finally {
      await view.unmount();
    }
  });

  it("edits the guardrail harm-direction and tolerance-margin and persists them", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await flushEffects();

      const direction = view.container.querySelector("#guardrail-direction-1");
      if (!(direction instanceof HTMLSelectElement)) {
        throw new Error("Guardrail direction select was not rendered");
      }
      // Defaults to the classic latency / error guardrail (an increase is harmful).
      expect(direction.value).toBe("increase_is_bad");

      await changeValue(direction, "decrease_is_bad");
      await flushEffects();
      const directionAfter = view.container.querySelector("#guardrail-direction-1");
      if (!(directionAfter instanceof HTMLSelectElement)) {
        throw new Error("Guardrail direction select disappeared after edit");
      }
      expect(directionAfter.value).toBe("decrease_is_bad");

      const margin = view.container.querySelector("#guardrail-margin-1");
      if (!(margin instanceof HTMLInputElement)) {
        throw new Error("Guardrail margin input was not rendered");
      }
      await changeValue(margin, "5");
      await flushEffects();
      const marginAfter = view.container.querySelector("#guardrail-margin-1");
      if (!(marginAfter instanceof HTMLInputElement)) {
        throw new Error("Guardrail margin input disappeared after edit");
      }
      expect(marginAfter.value).toBe("5");
    } finally {
      await view.unmount();
    }
  });

  it.each([6, 20, 21])("displays the imported look count or asks for a supported choice (%i)", async (looks) => {
    const form = cloneInitialState();
    form.constraints.n_looks = looks;
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("constraints", form)} />);
    try {
      const select = view.container.querySelector<HTMLSelectElement>("#constraints-n_looks")!;
      expect(select.value).toBe(looks > 20 ? "" : String(looks));
      expect(select.hasAttribute("aria-invalid")).toBe(looks > 20);
      expect(select.selectedOptions[0].disabled).toBe(looks > 20);
      expect(select.selectedOptions[0].textContent).toContain(looks > 20 ? "1 to 20" : String(looks));
      if (looks > 20) {
        expect(document.getElementById(select.getAttribute("aria-describedby")!)?.textContent).toBe(select.selectedOptions[0].textContent);
      } else {
        expect(select.hasAttribute("aria-describedby")).toBe(false);
      }
    } finally {
      await view.unmount();
    }
  });

  it("shows a custom randomization unit instead of silently selecting User", async () => {
    const form = cloneInitialState();
    form.setup.randomization_unit = "household";
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("setup", form)} />);
    try {
      const select = view.container.querySelector<HTMLSelectElement>("#setup-randomization_unit")!;
      expect(select.value).toBe("household");
      expect(select.selectedOptions[0].textContent).toBe("household");
      expect(select.hasAttribute("aria-invalid")).toBe(false);
      expect(view.container.querySelector("#setup-avg_cluster_size")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("requires an explicit repair of unsupported metric types and frameworks", async () => {
    const form = cloneInitialState();
    Object.assign(form.metrics, { metric_type: "invalid" });
    Object.assign(form.constraints, { analysis_mode: "invalid" });
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("metrics", form)} />);
    try {
      const metric = view.container.querySelector<HTMLSelectElement>("#metrics-metric_type")!;
      expect.soft(metric.value).toBe("");
      expect.soft(metric.selectedOptions[0].disabled).toBe(true);
      expect.soft(metric.getAttribute("aria-invalid")).toBe("true");
      await view.rerender(<WizardDraftStep {...createStepProps("constraints", form)} />);
      const group = view.container.querySelector('[role="radiogroup"]');
      expect(group?.getAttribute("aria-invalid")).toBe("true");
      expect(document.getElementById(group!.getAttribute("aria-labelledby")!)?.textContent).toBe("Analysis framework");
      expect(document.getElementById(group!.getAttribute("aria-describedby")!)?.textContent)
        .toBe("Choose a frequentist or Bayesian analysis.");
      expect(group?.querySelectorAll('input[name="analysis_mode"]:not(:checked)')).toHaveLength(2);
      form.constraints.analysis_mode = "frequentist";
      await view.rerender(<WizardDraftStep {...createStepProps("constraints", form)} />);
      expect(group?.hasAttribute("aria-invalid")).toBe(false);
      expect(group?.hasAttribute("aria-describedby")).toBe(false);
      expect(view.container.textContent).not.toContain("Choose a frequentist or Bayesian analysis.");
    } finally {
      await view.unmount();
    }
  });

  it("renders interim analyses control on constraints step", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const form = cloneInitialState();
    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("constraints", form)} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Interim analyses");
      const select = view.container.querySelector("#constraints-n_looks");
      if (!(select instanceof HTMLSelectElement)) {
        throw new Error("Interim analyses select was not rendered");
      }

      expect(select.value).toBe("1");
    } finally {
      await view.unmount();
    }
  });

  it("shows frequentist controls by default on constraints and switches to bayesian precision controls", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(
      <WizardDraftStepHarnessWithSection currentSection="constraints" />
    );
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Analysis framework");
      expect(view.container.querySelector("#metrics-alpha")).not.toBeNull();
      expect(view.container.querySelector("#metrics-power")).not.toBeNull();
      expect(view.container.querySelector("#constraints-desired_precision")).toBeNull();

      const bayesianRadio = view.container.querySelector('input[name="analysis_mode"][value="bayesian"]');
      if (!(bayesianRadio instanceof HTMLInputElement)) {
        throw new Error("Bayesian mode radio was not rendered");
      }

      await click(bayesianRadio);
      await flushEffects();

      expect(view.container.querySelector("#metrics-alpha")).toBeNull();
      expect(view.container.querySelector("#metrics-power")).toBeNull();
      expect(view.container.querySelector("#constraints-desired_precision")).not.toBeNull();
      expect(view.container.querySelector("#constraints-credibility")).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("shows CUPED controls only for continuous metrics and reveals inputs after enabling the toggle", async () => {
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: null,
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await flushEffects();

      expect(view.container.textContent).not.toContain("Enable CUPED variance reduction");

      const metricType = view.container.querySelector("#metrics-metric_type");
      if (!(metricType instanceof HTMLSelectElement)) {
        throw new Error("Metric type select was not rendered");
      }

      await changeValue(metricType, "continuous");
      await flushEffects();

      expect(view.container.textContent).toContain("Enable CUPED variance reduction");

      const toggle = view.container.querySelector('input[type="checkbox"]');
      if (!(toggle instanceof HTMLInputElement)) {
        throw new Error("CUPED toggle was not rendered");
      }

      await click(toggle);
      await flushEffects();

      expect(view.container.textContent).toContain("Pre-experiment std dev");
      expect(view.container.textContent).toContain("Correlation with outcome");
    } finally {
      await view.unmount();
    }
  });

  it("links errors to both CUPED inputs and accepts correlations inside the API bounds", async () => {
    const view = await renderIntoDocument(<WizardDraftStepHarness />);
    try {
      await changeValue(view.container.querySelector<HTMLSelectElement>("#metrics-metric_type")!, "continuous");
      await click(view.container.querySelector<HTMLInputElement>("#metrics-cuped_enabled")!);
      const std = view.container.querySelector<HTMLInputElement>("#metrics-cuped_pre_experiment_std")!;
      const correlation = view.container.querySelector<HTMLInputElement>("#metrics-cuped_correlation")!;
      await changeValue(std, "0");
      await changeValue(correlation, "-1");
      await act(async () => {
        std.focus();
        correlation.focus();
        correlation.blur();
      });
      for (const [input, error] of [
        [std, "CUPED pre-experiment std dev must be positive."],
        [correlation, "CUPED correlation must be between -1 and 1."]
      ] as const) {
        expect.soft(input.getAttribute("aria-invalid")).toBe("true");
        expect.soft(document.getElementById(input.getAttribute("aria-describedby")!)?.textContent).toBe(error);
      }
      await changeValue(std, "0.1");
      for (const valid of ["-0.995", "0", "0.995"]) {
        await changeValue(correlation, valid);
        expect.soft(correlation.checkValidity()).toBe(true);
        expect(correlation.value).toBe(valid);
      }
      for (const input of [std, correlation]) {
        expect(input.hasAttribute("aria-invalid")).toBe(false);
        expect(input.hasAttribute("aria-describedby")).toBe(false);
      }
    } finally {
      await view.unmount();
    }
  });

  it("renders CUPED preview details when the live calculation includes a CUPED comparison", async () => {
    const form = cloneInitialState();
    form.metrics.metric_type = "continuous";
    form.metrics.std_dev = 12;
    vi.mocked(useCalculationPreview).mockReturnValue({
      result: buildPreviewResult({
        calculation_summary: {
          metric_type: "continuous",
          baseline_value: 45,
          mde_pct: 4.4444,
          mde_absolute: 2,
          alpha: 0.05,
          power: 0.8
        },
        cuped_std: 10.3923,
        cuped_sample_size_per_variant: 75,
        cuped_variance_reduction_pct: 25,
        cuped_duration_days: 8
      }),
      isLoading: false,
      error: null
    });

    const view = await renderIntoDocument(<WizardDraftStep {...createStepProps("metrics", form)} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("CUPED sample size");
      expect(view.container.textContent).toContain("25% variance reduction");
    } finally {
      await view.unmount();
    }
  });
});
