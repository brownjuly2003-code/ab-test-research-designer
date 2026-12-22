// @vitest-environment jsdom

import "vitest-axe/extend-expect";

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import * as matchers from "vitest-axe/matchers";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    exportAuditLogRequest: vi.fn(),
    listAuditLogRequest: vi.fn(),
    listTemplatesRequest: vi.fn(),
    useTemplateRequest: vi.fn()
  };
});

import ShortcutHelp from "../components/ShortcutHelp";
import SidebarPanel from "../components/SidebarPanel";
import TemplateGallery from "../components/TemplateGallery";
import { listAuditLogRequest, listTemplatesRequest, useTemplateRequest } from "../lib/api";
import { buildApiPayload, cloneInitialState, type TemplateRecord } from "../lib/experiment";
import { useAnalysisStore } from "../stores/analysisStore";
import { useDraftStore } from "../stores/draftStore";
import { useProjectStore } from "../stores/projectStore";
import { useWizardStore } from "../stores/wizardStore";
import { click, findButtonByAriaLabel, flushEffects, renderIntoDocument } from "./dom";

expect.extend(matchers);

const initialAnalysisState = useAnalysisStore.getState();
const initialDraftState = useDraftStore.getState();
const initialProjectState = useProjectStore.getState();
const initialWizardState = useWizardStore.getState();
const checkoutTemplate: TemplateRecord = {
  id: "checkout_conversion",
  name: "Checkout Conversion",
  category: "Revenue",
  description: "Test checkout changes against conversion.",
  built_in: true,
  payload: buildApiPayload(cloneInitialState()),
  tags: ["binary", "checkout"],
  usage_count: 3
};

type AxeMatcher = {
  toHaveNoViolations: () => void;
};

function seedSidebarState() {
  const savedProjects = [
    {
      id: "p-1",
      project_name: "Stored checkout test",
      hypothesis: "Checkout speed improves conversion.",
      metric_type: "binary" as const,
      duration_days: 12,
      payload_schema_version: 1,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      archived_at: null,
      is_archived: false,
      revision_count: 2,
      last_revision_at: "2026-03-07T11:00:00Z",
      last_analysis_at: "2026-03-07T12:10:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: "2026-03-07T12:20:00Z",
      has_analysis_snapshot: true
    },
    {
      id: "p-2",
      project_name: "Archived pricing test",
      hypothesis: "Pricing layout changes conversion.",
      metric_type: "continuous" as const,
      duration_days: 15,
      payload_schema_version: 1,
      created_at: "2026-03-05T10:00:00Z",
      updated_at: "2026-03-06T12:00:00Z",
      archived_at: "2026-03-08T09:00:00Z",
      is_archived: true,
      revision_count: 1,
      last_revision_at: "2026-03-06T11:00:00Z",
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false
    }
  ];

  useProjectStore.setState({
    ...useProjectStore.getState(),
    loadingHealth: false,
    loadingDiagnostics: false,
    loadingProjects: false,
    deletingProjectId: null,
    restoringProjectId: null,
    importingWorkspace: false,
    exportingWorkspace: false,
    backendHealth: {
      status: "ok",
      service: "AB Test Research Designer API",
      version: "0.1.0",
      git_sha: "0000000000ab",
      environment: "local"
    },
    backendDiagnostics: null,
    healthError: "",
    diagnosticsError: "",
    projectError: "",
    savedProjects,
    activeSavedProjects: savedProjects.filter((project) => !project.is_archived),
    archivedProjects: savedProjects.filter((project) => project.is_archived),
    activeProjectId: null,
    activeProject: null,
    savedProjectSnapshot: null,
    hasUnsavedChanges: false,
    projectHistory: null,
    projectHistoryError: "",
    loadingProjectHistory: false,
    projectRevisions: null,
    projectRevisionsError: "",
    loadingProjectRevisions: false,
    selectedHistoryRunId: null,
    selectedHistoryRun: null,
    projectComparison: null,
    projectComparisonError: "",
    loadingProjectComparison: false,
    comparingProjectId: null,
    apiTokenDraft: "",
    apiTokenConfigured: false,
    apiTokenStatus: "",
    canMutateBackend: true,
    backendMutationMessage: ""
  });
  useAnalysisStore.setState({
    ...useAnalysisStore.getState(),
    statusMessage: "",
    analysisError: ""
  });
}

describe("Sidebar and modal accessibility", () => {
  beforeEach(() => {
    document.documentElement.lang = "en";
    // Operator tabs (System / API keys) are gated behind admin mode; opt in so
    // the sidebar a11y coverage can reach the backend/workspace controls.
    window.sessionStorage.setItem("ab-test:admin", "1");
    useAnalysisStore.setState(initialAnalysisState, true);
    useDraftStore.setState(initialDraftState, true);
    useProjectStore.setState(initialProjectState, true);
    useWizardStore.setState(initialWizardState, true);
    seedSidebarState();
    vi.mocked(listAuditLogRequest).mockResolvedValue({
      total: 0,
      entries: []
    });
    vi.mocked(listTemplatesRequest).mockResolvedValue([checkoutTemplate]);
  });

  afterEach(() => {
    window.localStorage.clear();
    useAnalysisStore.setState(initialAnalysisState, true);
    useDraftStore.setState(initialDraftState, true);
    useProjectStore.setState(initialProjectState, true);
    useWizardStore.setState(initialWizardState, true);
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  it("has no critical or serious accessibility violations on the Projects tab", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it("has no critical or serious accessibility violations on the System tab", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      const systemButton = Array.from(view.container.querySelectorAll("button")).find(
        (button) => button.textContent?.trim() === "System"
      );
      if (!(systemButton instanceof HTMLButtonElement)) {
        throw new Error("System tab button was not rendered");
      }

      await click(systemButton);
      await flushEffects();

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it("has no critical or serious accessibility violations when the template gallery is open", async () => {
    const view = await renderIntoDocument(
      <TemplateGallery
        onClose={vi.fn()}
        onApplyTemplate={vi.fn()}
      />
    );
    try {
      await flushEffects();

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it.each(["shortcut help", "template gallery"])("keeps focus and uses the current Escape handler when %s rerenders", async (name) => {
    const opener = document.body.appendChild(document.createElement("button"));
    opener.focus();
    const initialClose = vi.fn();
    const latestClose = vi.fn();
    const dialog = (onClose: () => void) => name === "shortcut help"
      ? <ShortcutHelp onClose={onClose} />
      : <TemplateGallery onClose={onClose} onApplyTemplate={vi.fn()} />;
    const view = await renderIntoDocument(dialog(initialClose));
    try {
      const panel = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      expect(panel.contains(document.activeElement)).toBe(true);
      panel.focus();
      await view.rerender(dialog(latestClose));
      expect(document.activeElement).toBe(panel);
      await act(async () => panel.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
      expect(latestClose).toHaveBeenCalledOnce();
      expect(initialClose).not.toHaveBeenCalled();
      if (name === "template gallery") expect(listTemplatesRequest).toHaveBeenCalledTimes(1);
      await view.rerender(<></>);
      expect(document.activeElement).toBe(opener);
    } finally {
      await view.unmount();
      opener.remove();
    }
  });

  it("allows one template application at a time and enables the choices again on failure", async () => {
    const second = { ...checkoutTemplate, id: "second", name: "Second template" };
    vi.mocked(listTemplatesRequest).mockResolvedValueOnce([checkoutTemplate, second]);
    let reject!: (reason: Error) => void;
    vi.mocked(useTemplateRequest).mockReturnValueOnce(new Promise<TemplateRecord>((_, fail) => { reject = fail; }));
    const onApply = vi.fn();
    const view = await renderIntoDocument(<TemplateGallery onClose={vi.fn()} onApplyTemplate={onApply} />);
    try {
      const firstButton = findButtonByAriaLabel(view.container, `Use template ${checkoutTemplate.name}`);
      const secondButton = findButtonByAriaLabel(view.container, `Use template ${second.name}`);
      await click(firstButton);
      expect(secondButton.disabled).toBe(true);
      await act(async () => reject(new Error("Try again")));
      expect(view.container.textContent).toContain("Try again");
      expect(secondButton.disabled).toBe(false);
      vi.mocked(useTemplateRequest).mockResolvedValueOnce(second);
      await click(secondButton);
      expect(onApply).toHaveBeenCalledWith(expect.anything(), second.name);
    } finally {
      await view.unmount();
    }
  });

  it("has no critical or serious accessibility violations when shortcut help is open", async () => {
    const view = await renderIntoDocument(<ShortcutHelp onClose={vi.fn()} />);
    try {
      await flushEffects();

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it("has no critical or serious accessibility violations when project filters are visible", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      expect(view.container.querySelector("#saved-projects-search")).not.toBeNull();

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });

  it("renders compare controls with stable test ids", async () => {
    const projectState = useProjectStore.getState();
    const savedProjects = projectState.savedProjects.map((project) =>
      project.id === "p-2"
        ? {
            ...project,
            archived_at: null,
            is_archived: false,
            has_analysis_snapshot: true,
            last_analysis_at: "2026-03-08T12:10:00Z"
          }
        : project
    );

    useProjectStore.setState({
      ...projectState,
      savedProjects,
      activeSavedProjects: savedProjects,
      archivedProjects: []
    });

    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      const panel = view.container.querySelector('[data-testid="project-compare-panel"]');
      expect(panel).not.toBeNull();

      const checkboxes = panel?.querySelectorAll('[data-testid="project-compare-checkbox"]') ?? [];
      expect(checkboxes).toHaveLength(2);
      expect(checkboxes[0]?.getAttribute("data-project-id")).toBe("p-1");
      expect(checkboxes[1]?.getAttribute("data-project-id")).toBe("p-2");

      const submit = panel?.querySelector('[data-testid="project-compare-submit"]');
      expect(submit).not.toBeNull();
      expect(submit?.getAttribute("id")).toBe("compare-selected-projects-button");
    } finally {
      await view.unmount();
    }
  });

  it("has no critical or serious accessibility violations for workspace backup controls", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      const systemButton = Array.from(view.container.querySelectorAll("button")).find(
        (button) => button.textContent?.trim() === "System"
      );
      if (!(systemButton instanceof HTMLButtonElement)) {
        throw new Error("System tab button was not rendered");
      }

      await click(systemButton);
      await flushEffects();

      expect(view.container.textContent).toContain("Workspace backup");

      const results = await axe(view.container);

      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "critical" || violation.impact === "serious"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await view.unmount();
    }
  });
});
