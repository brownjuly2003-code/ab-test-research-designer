// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";

vi.mock("./lib/api", () => ({
  archiveProjectRequest: vi.fn(),
  clearAdminSessionToken: vi.fn(),
  clearApiSessionToken: vi.fn(),
  compareMultipleProjectsRequest: vi.fn(),
  compareProjectsRequest: vi.fn(),
  createApiKeyRequest: vi.fn(),
  deleteApiKeyRequest: vi.fn(),
  exportAuditLogRequest: vi.fn(),
  downloadProjectReportDataRequest: vi.fn(),
  downloadProjectReportPdfRequest: vi.fn(),
  deleteProjectRequest: vi.fn(),
  exportWorkspaceJsonRequest: vi.fn(),
  exportReportRequest: vi.fn(),
  hasAdminSessionToken: vi.fn(),
  hasApiSessionToken: vi.fn(),
  importWorkspaceRequest: vi.fn(),
  listApiKeysRequest: vi.fn(),
  listAuditLogRequest: vi.fn(),
  listTemplatesRequest: vi.fn(),
  revokeApiKeyRequest: vi.fn(),
  restoreProjectRequest: vi.fn(),
  setAdminSessionToken: vi.fn(),
  setApiSessionToken: vi.fn(),
  useTemplateRequest: vi.fn(),
  validateWorkspaceRequest: vi.fn(),
  listProjectsRequest: vi.fn(),
  loadProjectAnalysisRunRequest: vi.fn(),
  loadProjectHistoryRequest: vi.fn(),
  loadProjectRevisionsRequest: vi.fn(),
  loadProjectRequest: vi.fn(),
  recordProjectAnalysisRequest: vi.fn(),
  recordProjectExportRequest: vi.fn(),
  requestCalculation: vi.fn(),
  requestDiagnostics: vi.fn(),
  requestHealth: vi.fn(),
  requestAnalysis: vi.fn(),
  saveProjectRequest: vi.fn()
}));

import ruLocale from "../public/locales/ru.json";
import App from "./App";
import Accordion from "./components/Accordion";
import WizardDraftStep from "./components/WizardDraftStep";
import i18n from "./i18n";
import {
  type AnalysisResponse,
  archiveProjectRequest,
  clearAdminSessionToken,
  clearApiSessionToken,
  compareProjectsRequest,
  createApiKeyRequest,
  deleteApiKeyRequest,
  exportAuditLogRequest,
  downloadProjectReportDataRequest,
  downloadProjectReportPdfRequest,
  deleteProjectRequest,
  exportWorkspaceJsonRequest,
  exportReportRequest,
  importWorkspaceRequest,
  hasAdminSessionToken,
  listAuditLogRequest,
  listApiKeysRequest,
  listTemplatesRequest,
  hasApiSessionToken,
  revokeApiKeyRequest,
  restoreProjectRequest,
  setAdminSessionToken,
  setApiSessionToken,
  useTemplateRequest,
  validateWorkspaceRequest,
  listProjectsRequest,
  loadProjectAnalysisRunRequest,
  loadProjectHistoryRequest,
  loadProjectRevisionsRequest,
  loadProjectRequest,
  recordProjectAnalysisRequest,
  recordProjectExportRequest,
  requestCalculation,
  requestDiagnostics,
  requestHealth,
  requestAnalysis,
  saveProjectRequest
} from "./lib/api";
import { ApiHttpError } from "./lib/api/client";
import {
  buildApiPayload,
  buildDraftTransferFile,
  browserDraftStorageKey,
  cloneInitialState,
  sections,
  type FullPayload
} from "./lib/experiment";
import { useAnalysisStore } from "./stores/analysisStore";
import { useDraftStore } from "./stores/draftStore";
import { useProjectStore } from "./stores/projectStore";
import { changeFiles, changeValue, click, findButton, findButtonByAriaLabel, mockBlobDownloadGlobals, renderIntoDocument, waitForSelector } from "./test/dom";

const apiSessionTokenStorageKey = "ab-test-research-designer:api-token:v1";
const themeStorageKey = "ab-test-research-designer:theme:v1";

function buildAnalysisResult(adviceAvailable = false): AnalysisResponse {
  return {
    calculations: {
      calculation_summary: {
        metric_type: "binary",
        baseline_value: 0.042,
        mde_pct: 5,
        mde_absolute: 0.0021,
        alpha: 0.05,
        power: 0.8
      },
      results: {
        sample_size_per_variant: 100,
        total_sample_size: 300,
        effective_daily_traffic: 5000,
        estimated_duration_days: 12
      },
      assumptions: [],
      warnings: []
    },
    report: {
      executive_summary: "Deterministic summary",
      calculations: {
        sample_size_per_variant: 100,
        total_sample_size: 300,
        estimated_duration_days: 12,
        assumptions: []
      },
      experiment_design: {
        variants: [
          { name: "A", description: "current experience" },
          { name: "B", description: "new checkout" }
        ],
        randomization_unit: "user",
        traffic_split: [50, 50],
        target_audience: "new users on web",
        inclusion_criteria: "new users only",
        exclusion_criteria: "internal staff",
        recommended_duration_days: 12,
        stopping_conditions: ["planned duration reached"]
      },
      metrics_plan: {
        primary: ["purchase_conversion"],
        secondary: ["add_to_cart_rate"],
        guardrail: ["payment_error_rate"],
        diagnostic: ["assignment_rate"]
      },
      guardrail_metrics: [
        {
          name: "Payment error rate",
          metric_type: "binary",
          baseline: 2.4,
          detectable_mde_pp: 0.321,
          note: "With N=100 per variant, can detect >= 0.32 pp change at 80% power"
        }
      ],
      risks: {
        statistical: ["No major deterministic warnings identified at this stage."],
        product: ["Expected result depends on the hypothesis."],
        technical: ["legacy event logging"],
        operational: ["tracking quality"]
      },
      recommendations: {
        before_launch: ["Verify tracking"],
        during_test: ["Watch SRM"],
        after_test: ["Segment the result"]
      },
      open_questions: ["Will mobile respond differently?"]
    },
    advice: {
      available: adviceAvailable,
      provider: "local_orchestrator",
      model: adviceAvailable ? "Claude Sonnet 4.6" : "offline",
      advice: adviceAvailable
        ? {
            brief_assessment: "The experiment is feasible with careful monitoring.",
            key_risks: ["Tracking quality may skew results."],
            design_improvements: ["Validate assignment logging before launch."],
            metric_recommendations: ["Track checkout step completion by segment."],
            interpretation_pitfalls: ["Do not over-read the first 48 hours."],
            additional_checks: ["Verify exposure balance by traffic source."]
          }
        : null,
      raw_text: null,
      error: adviceAvailable ? null : "offline",
      error_code: adviceAvailable ? null : "request_error"
    }
  };
}

function buildLoadedPayload(): FullPayload {
  const state = cloneInitialState();
  state.project.project_name = "Loaded experiment";
  state.constraints.legal_or_ethics_constraints = "legal review required";
  state.constraints.deadline_pressure = "high";
  return state;
}

function buildProjectHistory(projectId = "p-1") {
  return {
    project_id: projectId,
    analysis_total: 1,
    analysis_limit: 3,
    analysis_offset: 0,
    export_total: 1,
    export_limit: 3,
    export_offset: 0,
    analysis_runs: [
      {
        id: "run-1",
        project_id: projectId,
        created_at: "2026-03-07T12:30:00Z",
        summary: {
          metric_type: "binary",
          sample_size_per_variant: 100,
          total_sample_size: 300,
          estimated_duration_days: 12,
          warnings_count: 1,
          advice_available: false
        },
        analysis: buildAnalysisResult()
      }
    ],
    export_events: [
      {
        id: "export-1",
        project_id: projectId,
        analysis_run_id: "run-1",
        format: "markdown" as const,
        created_at: "2026-03-07T12:45:00Z"
      }
    ]
  };
}

function buildProjectRevisions(projectId = "p-1") {
  return {
    project_id: projectId,
    total: 2,
    limit: 3,
    offset: 0,
    revisions: [
      {
        id: "rev-2",
        project_id: projectId,
        source: "update" as const,
        created_at: "2026-03-07T12:10:00Z",
        payload: buildApiPayload({
          ...buildLoadedPayload(),
          project: {
            ...buildLoadedPayload().project,
            project_name: "Loaded experiment v2"
          }
        })
      },
      {
        id: "rev-1",
        project_id: projectId,
        source: "create" as const,
        created_at: "2026-03-07T10:00:00Z",
        payload: buildApiPayload(buildLoadedPayload())
      }
    ]
  };
}

function buildDiagnostics() {
  return {
    status: "ok",
    generated_at: "2026-03-08T14:00:00Z",
    started_at: "2026-03-08T13:30:00Z",
    uptime_seconds: 1800,
    environment: "local",
    app_version: "0.1.0",
    app_git_sha: "0000000000ab",
    request_timing_headers_enabled: true,
    storage: {
      db_path: "D:/AB_TEST/app/backend/data/projects.sqlite3",
      db_parent_path: "D:/AB_TEST/app/backend/data",
      db_exists: true,
      db_size_bytes: 24576,
      disk_free_bytes: 987654321,
      schema_version: 3,
      sqlite_user_version: 3,
      busy_timeout_ms: 5000,
      journal_mode: "WAL",
      synchronous: "NORMAL",
      write_probe_ok: true,
      write_probe_detail: "BEGIN IMMEDIATE succeeded",
      projects_total: 2,
      archived_projects_total: 0,
      analysis_runs_total: 3,
      export_events_total: 1,
      project_revisions_total: 2,
      workspace_bundle_schema_version: 3,
      workspace_signature_enabled: false,
      latest_project_updated_at: "2026-03-08T13:55:00Z"
    },
    frontend: {
      serve_frontend_dist: true,
      dist_path: "D:/AB_TEST/app/frontend/dist",
      dist_exists: true
    },
    llm: {
      provider: "local_orchestrator",
      base_url: "http://localhost:8001",
      timeout_seconds: 60,
      max_attempts: 3,
      initial_backoff_seconds: 0.1,
      backoff_multiplier: 2
    },
    logging: {
      level: "INFO",
      format: "plain"
    },
    auth: {
      enabled: false,
      mode: "open",
      write_enabled: false,
      readonly_enabled: false,
      accepted_headers: ["Authorization: Bearer", "X-API-Key"],
      read_only_methods: ["GET", "HEAD", "OPTIONS"]
    },
    guards: {
      security_headers_enabled: true,
      rate_limit_enabled: true,
      rate_limit_requests: 240,
      rate_limit_window_seconds: 60,
      auth_failure_limit: 20,
      auth_failure_window_seconds: 60,
      max_request_body_bytes: 1048576,
      max_workspace_body_bytes: 8388608
    },
    network: {
      direct_peer: "127.0.0.1",
      forwarded_for_chain: [],
      trusted_proxy_hops: 0,
      trusted_proxies: [],
      resolved_client: "127.0.0.1",
      resolved_from: "direct_peer" as const
    },
    runtime: {
      total_requests: 4,
      success_responses: 4,
      client_error_responses: 0,
      server_error_responses: 0,
      auth_rejections: 0,
      rate_limited_responses: 0,
      request_body_rejections: 0,
      last_request_at: "2026-03-08T14:00:00Z",
      last_error_at: null,
      last_error_code: null,
      process_time_ms_count: 4,
      process_time_ms_avg: 12.5,
      process_time_ms_max: 30,
      error_rate: 0
    },
    webhooks: {
      pending: 0,
      retrying: 0,
      delivered: 0,
      failed: 0,
      oldest_due_age_seconds: null
    },
    topology: {
      supported: "single_instance",
      rate_limit_state: "in_process",
      runtime_counters_scope: "process",
      notes: "single-instance process scope"
    },
    retention: {
      exposures_days: 0,
      conversions_days: 0,
      audit_days: 0,
      webhook_deliveries_days: 0,
      auto_purge_enabled: false,
      notes: "retention windows off"
    }
  };
}

function buildReadonlyDiagnostics() {
  return {
    ...buildDiagnostics(),
    auth: {
      enabled: true,
      mode: "readonly",
      write_enabled: false,
      readonly_enabled: true,
      accepted_headers: ["Authorization: Bearer", "X-API-Key"],
      read_only_methods: ["GET", "HEAD", "OPTIONS"]
    }
  };
}

function buildProjectComparison() {
  return {
    base_project: {
      id: "p-1",
      project_name: "Stored checkout test",
      updated_at: "2026-03-07T10:00:00Z",
      analysis_created_at: "2026-03-07T12:30:00Z",
      last_analysis_at: "2026-03-07T12:30:00Z",
      analysis_run_id: "run-1",
      metric_type: "binary",
      primary_metric: "purchase_conversion",
      sample_size_per_variant: 100,
      total_sample_size: 300,
      estimated_duration_days: 12,
      warnings_count: 1,
      warning_codes: ["SEASONALITY_PRESENT"],
      risk_highlights: ["tracking quality"],
      assumptions: ["Baseline is stable"],
      advice_available: false,
      executive_summary: "Stored checkout summary",
      warning_severity: "medium",
      recommendation_highlights: ["Verify tracking", "Watch SRM"]
    },
    candidate_project: {
      id: "p-2",
      project_name: "Pricing challenger",
      updated_at: "2026-03-07T11:00:00Z",
      analysis_created_at: "2026-03-07T13:00:00Z",
      last_analysis_at: "2026-03-07T13:00:00Z",
      analysis_run_id: "run-2",
      metric_type: "binary",
      primary_metric: "purchase_conversion",
      sample_size_per_variant: 140,
      total_sample_size: 360,
      estimated_duration_days: 15,
      warnings_count: 2,
      warning_codes: ["LONG_DURATION", "LOW_TRAFFIC"],
      risk_highlights: ["tracking quality"],
      assumptions: ["Baseline is stable"],
      advice_available: false,
      executive_summary: "Pricing challenger summary",
      warning_severity: "high",
      recommendation_highlights: ["Validate traffic quality", "Watch SRM"]
    },
    deltas: {
      sample_size_per_variant: 40,
      total_sample_size: 60,
      estimated_duration_days: 3,
      warnings_count: 1
    },
    shared_warning_codes: [],
    base_only_warning_codes: ["SEASONALITY_PRESENT"],
    candidate_only_warning_codes: ["LONG_DURATION", "LOW_TRAFFIC"],
    shared_assumptions: ["Baseline is stable"],
    base_only_assumptions: [],
    candidate_only_assumptions: [],
    shared_risk_highlights: ["tracking quality"],
    base_only_risk_highlights: [],
    candidate_only_risk_highlights: [],
    metric_alignment_note: "Both snapshots evaluate the same primary metric and metric family.",
    highlights: [
      "Pricing challenger changes total sample size by +60 and estimated duration by +3 days versus Stored checkout test.",
      "Both snapshots evaluate the same primary metric and metric family."
    ],
    summary: "Pricing challenger needs larger total sample size and a longer test window than Stored checkout test."
  };
}

function buildWorkspaceBundle(options: { signed?: boolean } = {}) {
  return {
    schema_version: 3,
    generated_at: "2026-03-09T00:30:00Z",
    projects: [
      {
        id: "project-1",
        project_name: "Workspace project",
        payload_schema_version: 1,
        last_analysis_at: "2026-03-09T00:20:00Z",
        last_analysis_run_id: "run-1",
        last_exported_at: "2026-03-09T00:25:00Z",
        created_at: "2026-03-09T00:10:00Z",
        updated_at: "2026-03-09T00:25:00Z",
        payload: buildApiPayload(cloneInitialState())
      }
    ],
    analysis_runs: [
      {
        id: "run-1",
        project_id: "project-1",
        created_at: "2026-03-09T00:20:00Z",
        analysis: buildAnalysisResult()
      }
    ],
    export_events: [
      {
        id: "export-1",
        project_id: "project-1",
        analysis_run_id: "run-1",
        format: "markdown" as const,
        created_at: "2026-03-09T00:25:00Z"
      }
    ],
    project_revisions: [
      {
        id: "rev-1",
        project_id: "project-1",
        source: "create" as const,
        created_at: "2026-03-09T00:10:00Z",
        payload: buildApiPayload(cloneInitialState())
      }
    ],
    integrity: {
      counts: {
        projects: 1,
        analysis_runs: 1,
        export_events: 1,
        project_revisions: 1
      },
      checksum_sha256: "a".repeat(64),
      signature_hmac_sha256: options.signed ? "b".repeat(64) : undefined
    }
  };
}

function buildWorkspaceBackupJson() {
  return JSON.stringify(buildWorkspaceBundle())
    .replaceAll('"expected_daily_traffic":12000', '"expected_daily_traffic":9007199254740993')
    .replaceAll('"audience_share_in_test":0.6', '"audience_share_in_test":1.0');
}

function workspaceFileWithInvalidNameBytes() {
  const [start, end] = buildWorkspaceBackupJson().split("Workspace project");
  return new File([start, new Uint8Array([0xff]), end], "backup.json", { type: "application/json" });
}

const validatedWorkspace = {
  status: "valid", schema_version: 3, ...buildWorkspaceBundle().integrity, signature_verified: false
};
const importedWorkspace = {
  status: "imported", imported_projects: 1, imported_analysis_runs: 1,
  imported_export_events: 1, imported_project_revisions: 1
};

function delayedReply<T>(reply: T, error?: Error) {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  return {
    release,
    respond: async () => {
      await pending;
      if (error) throw error;
      return reply;
    }
  };
}

function buildTemplateRecord(
  overrides: Partial<{
    id: string;
    name: string;
    category: string;
    description: string;
    built_in: boolean;
    tags: string[];
    usage_count: number;
  }> = {}
) {
  const payload = buildApiPayload(cloneInitialState());
  payload.project.project_name = "";

  return {
    id: overrides.id ?? "checkout_conversion",
    name: overrides.name ?? "Checkout Conversion",
    category: overrides.category ?? "Revenue",
    description: overrides.description ?? "Test checkout changes against conversion.",
    built_in: overrides.built_in ?? true,
    payload,
    tags: overrides.tags ?? ["binary", "checkout"],
    usage_count: overrides.usage_count ?? 0
  };
}

function buildAuditLogResponse(projectId = "p-1") {
  return {
    total: 2,
    entries: [
      {
        id: 2,
        ts: "2026-03-07T12:45:00Z",
        action: "project.update",
        project_id: projectId,
        project_name: "Stored checkout test",
        actor: "api_key:rw",
        request_id: "req-2",
        payload_diff: {
          "metrics.mde_pct": [5, 7] as [number, number]
        },
        ip_address: "127.0.0.1"
      },
      {
        id: 1,
        ts: "2026-03-07T12:30:00Z",
        action: "project.create",
        project_id: projectId,
        project_name: "Stored checkout test",
        actor: "api_key:rw",
        request_id: "req-1",
        payload_diff: null,
        ip_address: "127.0.0.1"
      }
    ]
  };
}

type AppView = Awaited<ReturnType<typeof renderIntoDocument>>;

// Each flow must also work in isolation, before either lazy panel is cached.
async function flushEffects() {
  await act(async () => {
    await vi.dynamicImportSettled();
  });
}

async function startNewExperiment(view: AppView) {
  await click(findButton(view.container, "New experiment"));
  await flushEffects();
}

async function loadExample(view: AppView) {
  await click(findButton(view.container, "Load example"));
  await flushEffects();
}

async function openSystemTab(view: AppView) {
  await click(findButton(view.container, "System"));
  await flushEffects();
}

describe("App UI flow", () => {
  beforeEach(() => {
    mockBlobDownloadGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
    // Operator surfaces (System / API keys tabs) are gated behind admin mode in
    // the public app; opt the flow suite into them so the existing tab coverage
    // keeps exercising backend/diagnostics tiles. The public default (tabs
    // hidden) is covered by its own test below.
    window.sessionStorage.setItem("ab-test:admin", "1");
    vi.mocked(hasAdminSessionToken).mockImplementation(
      () => window.sessionStorage.getItem("ab-test-research-designer:admin-token:v1") !== null
    );
    vi.mocked(hasApiSessionToken).mockImplementation(
      () => window.sessionStorage.getItem(apiSessionTokenStorageKey) !== null
    );
    vi.mocked(setAdminSessionToken).mockImplementation((token: string) => {
      window.sessionStorage.setItem("ab-test-research-designer:admin-token:v1", token.trim());
    });
    vi.mocked(setApiSessionToken).mockImplementation((token: string) => {
      window.sessionStorage.setItem(apiSessionTokenStorageKey, token.trim());
    });
    vi.mocked(clearAdminSessionToken).mockImplementation(() => {
      window.sessionStorage.removeItem("ab-test-research-designer:admin-token:v1");
    });
    vi.mocked(clearApiSessionToken).mockImplementation(() => {
      window.sessionStorage.removeItem(apiSessionTokenStorageKey);
    });
    vi.mocked(compareProjectsRequest).mockReset();
    vi.mocked(createApiKeyRequest).mockReset();
    vi.mocked(deleteApiKeyRequest).mockReset();
    vi.mocked(exportAuditLogRequest).mockReset();
    vi.mocked(downloadProjectReportDataRequest).mockReset();
    vi.mocked(archiveProjectRequest).mockReset();
    vi.mocked(downloadProjectReportPdfRequest).mockReset();
    vi.mocked(deleteProjectRequest).mockReset();
    vi.mocked(exportWorkspaceJsonRequest).mockReset();
    vi.mocked(importWorkspaceRequest).mockReset();
    vi.mocked(listApiKeysRequest).mockReset();
    vi.mocked(listAuditLogRequest).mockResolvedValue(buildAuditLogResponse());
    vi.mocked(listTemplatesRequest).mockResolvedValue([]);
    vi.mocked(revokeApiKeyRequest).mockReset();
    vi.mocked(restoreProjectRequest).mockReset();
    vi.mocked(validateWorkspaceRequest).mockReset();
    vi.mocked(useTemplateRequest).mockReset();
    vi.mocked(listProjectsRequest).mockResolvedValue([]);
    vi.mocked(loadProjectAnalysisRunRequest).mockReset();
    vi.mocked(loadProjectHistoryRequest).mockReset();
    vi.mocked(loadProjectHistoryRequest).mockResolvedValue({
      project_id: "p-1",
      analysis_total: 0,
      analysis_limit: 3,
      analysis_offset: 0,
      export_total: 0,
      export_limit: 3,
      export_offset: 0,
      analysis_runs: [],
      export_events: []
    });
    vi.mocked(loadProjectRevisionsRequest).mockReset();
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValue({
      project_id: "p-1",
      total: 0,
      limit: 3,
      offset: 0,
      revisions: []
    });
    vi.mocked(loadProjectRequest).mockReset();
    vi.mocked(recordProjectAnalysisRequest).mockReset();
    vi.mocked(recordProjectExportRequest).mockReset();
    vi.mocked(requestCalculation).mockReset();
    vi.mocked(requestDiagnostics).mockResolvedValue(buildDiagnostics());
    vi.mocked(requestHealth).mockResolvedValue({
      status: "ok",
      service: "AB Test Research Designer API",
      version: "0.1.0",
      git_sha: "0000000000ab",
      environment: "local"
    });
    vi.mocked(requestAnalysis).mockReset();
    vi.mocked(saveProjectRequest).mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  it("shows onboarding first, keeps Projects active by default, and moves diagnostics behind the System tab", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Plan your A/B experiment");
      expect(view.container.textContent).toContain("Deterministic calculations. Local-first. No cloud required.");
      expect(view.container.textContent).toContain("New experiment");
      expect(view.container.textContent).toContain("Load example");
      expect(view.container.textContent).toContain("Import project");
      expect(view.container.textContent).toContain("Saved projects");
      expect(view.container.textContent).not.toContain("Runtime diagnostics");
      expect(view.container.textContent).not.toContain("How this UI is split");
      expect(vi.mocked(listProjectsRequest).mock.calls).toEqual([[
        { includeArchived: true, allPages: true, signal: expect.any(AbortSignal) }
      ]]);

      await openSystemTab(view);

      expect(view.container.textContent).toContain("Backend status");
      expect(view.container.textContent).toContain("Runtime diagnostics");
      expect(view.container.textContent).toContain("API session token");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { operator: true, writable: true },
    { operator: true, writable: false },
    { operator: false, writable: true },
    { operator: false, writable: false }
  ])("shows PostgreSQL diagnostics for operator=$operator and writable=$writable", async ({ operator, writable }) => {
    const diagnostics = operator ? buildDiagnostics() : buildReadonlyDiagnostics();
    vi.mocked(requestDiagnostics).mockResolvedValueOnce({
      ...diagnostics,
      storage: {
        ...diagnostics.storage,
        db_path: operator ? "postgresql://db.example/experiments" : null,
        db_parent_path: operator ? "db.example" : null,
        disk_free_bytes: operator ? 0 : null,
        journal_mode: "POSTGRES",
        synchronous: "READ COMMITTED",
        busy_timeout_ms: 0,
        write_probe_ok: writable,
        write_probe_detail: writable ? "BEGIN succeeded" : "Read-only transaction"
      }
    });
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      const text = view.container.textContent;
      expect(text).toContain("PostgreSQL: schema v3 | default isolation level READ COMMITTED");
      expect(text).not.toMatch(/SQLite|user_version|busy timeout|free disk/);
      if (operator) {
        expect(text).toContain("PostgreSQL URL: postgresql://db.example/experiments");
        expect(text).toContain("PostgreSQL host: db.example");
      } else {
        expect(text).not.toMatch(/PostgreSQL URL|PostgreSQL host/);
      }
      if (writable) {
        expect(text).toContain("PostgreSQL write probe: pass | BEGIN succeeded");
        expect(text).toContain("PostgreSQL writable");
      } else {
        expect(text).not.toContain("PostgreSQL writable");
        expect(text).toContain("PostgreSQL write probe: fail | Read-only transaction");
      }
    } finally {
      await view.unmount();
    }
  });

  it("keeps the SQLite settings and reports zero free bytes when the disk is full", async () => {
    const diagnostics = buildDiagnostics();
    diagnostics.storage.disk_free_bytes = 0;
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(diagnostics);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      const text = view.container.textContent;
      expect(text).toContain(`SQLite path: ${diagnostics.storage.db_path}`);
      expect(text).toContain(`SQLite parent: ${diagnostics.storage.db_parent_path}`);
      expect(text).toContain("SQLite mode: schema v3 | user_version 3 | WAL | NORMAL | busy timeout 5000ms");
      expect(text).toContain("free disk 0 B");
      expect(text).toContain("SQLite write probe: pass | BEGIN IMMEDIATE succeeded");
      expect(text).toContain("SQLite writable");
      expect(text).toContain("429 0");
      expect(text).toContain("body rejects 0");
      expect(text).not.toContain("PostgreSQL");
    } finally {
      await view.unmount();
    }
  });

  it("omits optional runtime counters absent from older diagnostics", async () => {
    const diagnostics = buildDiagnostics();
    vi.mocked(requestDiagnostics).mockResolvedValueOnce({
      ...diagnostics,
      runtime: { ...diagnostics.runtime, rate_limited_responses: undefined, request_body_rejections: undefined }
    });
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);
      const text = view.container.textContent;
      expect(text).toContain("4xx 0 | 5xx 0");
      expect(text).toContain("auth rejects 0");
      expect(text).not.toMatch(/429 |body rejects|undefined/);
    } finally {
      await view.unmount();
    }
  });

  it("updates diagnostic units in place when the operator switches languages", async () => {
    i18n.addResourceBundle("ru", "common", ruLocale);
    const diagnostics = buildDiagnostics();
    diagnostics.uptime_seconds = 7.5;
    diagnostics.storage.db_size_bytes = 1.5 * 1024 ** 2;
    diagnostics.storage.disk_free_bytes = 0;
    diagnostics.storage.analysis_runs_total = 12345;
    diagnostics.runtime.total_requests = 20063;
    diagnostics.runtime.success_responses = 20000;
    diagnostics.runtime.client_error_responses = 63;
    diagnostics.llm.timeout_seconds = 2.5;
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(diagnostics);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);
      expect(view.container.textContent).toContain("1.50 MB");
      await act(async () => { await i18n.changeLanguage("ru"); });

      const text = view.container.textContent;
      expect(text).toContain("Время работы: 7,5\u00a0с");
      expect(text).toContain("запусков анализа: 12\u00a0345");
      expect(text).toContain("20\u00a0063 запроса | успешных 20\u00a0000");
      expect(text).toContain("база данных 1,50\u00a0МБ | свободно на диске 0\u00a0Б");
      expect(text).toContain("ожидание блокировки 5\u00a0000\u00a0мс");
      expect(text).toContain("Проверка записи в SQLite: успешно");
      expect(text).toContain("2,5\u00a0с");
      expect(text).toContain("240/60\u00a0с");
      expect(text).toContain("20/60\u00a0с");
      expect(text).toContain("8,00\u00a0МБ");
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("hides the operator sidebar (saved projects, System, API keys) from the public app by default", async () => {
    window.sessionStorage.removeItem("ab-test:admin");
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      // Core planning surface is still present.
      expect(view.container.textContent).toContain("Plan your A/B experiment");
      expect(view.container.textContent).toContain("New experiment");
      expect(view.container.textContent).toContain("Load example");

      // The whole operator sidebar (project management + backend/diagnostics) is gone.
      const tabLabels = Array.from(view.container.querySelectorAll("button")).map(
        (button) => button.textContent?.trim()
      );
      expect(tabLabels).not.toContain("System");
      expect(tabLabels).not.toContain("API keys");
      expect(view.container.textContent).not.toContain("Saved projects");
      expect(view.container.textContent).not.toContain("Backend status");
      expect(view.container.textContent).not.toContain("Runtime diagnostics");
      expect(view.container.textContent).not.toContain("API session token");
      expect(requestHealth).toHaveBeenCalledTimes(1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
      expect(vi.mocked(listProjectsRequest).mock.calls).toEqual([[{ q: "Demo - ", allPages: true, signal: expect.any(AbortSignal) }]]);
    } finally {
      await view.unmount();
    }
  });

  it.each([true, false])("waits for confirmed workspace access on the landing page (write=$0)", async writable => {
    window.sessionStorage.removeItem("ab-test:admin");
    // The second case remounts with a previously writable session in the store.
    useProjectStore.setState({ backendDiagnostics: writable ? null : buildDiagnostics() });
    let fail!: (error: Error) => void;
    vi.mocked(requestDiagnostics)
      .mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }))
      .mockResolvedValue(writable ? buildDiagnostics() : buildReadonlyDiagnostics());
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const picker = findButton(view.container, "Import project");
      expect(picker.disabled).toBe(true);
      expect(findButton(view.container, "New experiment").disabled).toBe(false);
      expect(findButton(view.container, "Load example").disabled).toBe(false);
      await act(async () => { fail(new ApiHttpError("Private diagnostic detail", 503)); });
      expect(picker.disabled).toBe(true);
      expect(view.container.textContent).not.toContain("Private diagnostic detail");
      const retry = findButton(view.container, "Refresh diagnostics");
      await click(retry);
      await flushEffects();
      expect(retry.isConnected).toBe(false);
      if (writable) {
        expect(findButton(view.container, "Import project").disabled).toBe(false);
      } else {
        expect(view.container.textContent).not.toContain("Import project");
      }
      expect(requestDiagnostics).toHaveBeenCalledTimes(2);
      expect(requestHealth).toHaveBeenCalledTimes(1);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { health: 60, diagnostics: 15, reason: "Service temporarily unavailable" },
    { health: 15, diagnostics: 60, reason: "Too many requests" }
  ])("waits for both failed startup checks before a shared retry ($health, $diagnostics)", async ({ health, diagnostics, reason }) => {
    window.sessionStorage.removeItem("ab-test:admin");
    vi.mocked(requestHealth).mockRejectedValueOnce(new ApiHttpError("Private status", 503, health));
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new ApiHttpError("Private diagnostics", 429, diagnostics));
    const view = await renderIntoDocument(<App />);
    try {
      await loadExample(view);
      const retry = findButton(view.container, "Refresh backend status");
      expect(retry.disabled).toBe(true);
      expect(view.container.textContent).toContain(reason);
      expect(view.container.textContent).not.toContain("Private");
      await click(retry);
      expect(requestHealth).toHaveBeenCalledTimes(1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { health: false, diagnostics: true, review: true },
    { health: true, diagnostics: false, review: false },
    { health: true, diagnostics: true, review: true }
  ])("lets a guest retry failed startup checks (health=$health, diagnostics=$diagnostics) without losing edits", async ({ health, diagnostics, review }) => {
    window.sessionStorage.removeItem("ab-test:admin");
    if (health) vi.mocked(requestHealth).mockRejectedValueOnce(new Error("private health details"));
    if (diagnostics) vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("private diagnostics details"));
    vi.mocked(requestDiagnostics).mockResolvedValue(buildReadonlyDiagnostics());

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);
      const name = view.container.querySelector<HTMLInputElement>("#project-project_name")!;
      await changeValue(name, "Edited while offline");
      if (review) {
        for (const _section of sections) await click(findButton(view.container, "Next"));
        expect(findButton(view.container, "Run analysis").disabled).toBe(true);
      }
      expect(view.container.textContent).not.toMatch(/private (health|diagnostics) details/);
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
      const retry = findButton(view.container, health ? "Refresh backend status" : "Refresh diagnostics");
      await click(retry);
      await flushEffects();

      expect(requestHealth).toHaveBeenCalledTimes(health ? 2 : 1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(diagnostics ? 2 : 1);
      expect(vi.mocked(listProjectsRequest).mock.calls).toEqual([[{ q: "Demo - ", allPages: true, signal: expect.any(AbortSignal) }]]);
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
      expect(useProjectStore.getState().canUseCompute).toBe(true);
      expect(retry.isConnected).toBe(false);
      if (review) {
        expect(findButton(view.container, "Run analysis").disabled).toBe(false);
        expect(view.container.textContent).toContain("Edited while offline");
      } else {
        expect(name.value).toBe("Edited while offline");
      }
      expect(requestAnalysis).not.toHaveBeenCalled();
      expect(saveProjectRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { link: "run-1", expected: "run-1" },
    { link: null, expected: "newer" }
  ])("opens the cached public demo snapshot $expected for link $link", async ({ link, expected }) => {
    window.sessionStorage.removeItem("ab-test:admin");
    const demo = {
      id: "demo-1",
      project_name: "Demo - Checkout conversion",
      payload_schema_version: 1,
      last_analysis_run_id: link,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z"
    };
    vi.mocked(listProjectsRequest).mockResolvedValue([demo]);
    vi.mocked(loadProjectRequest).mockResolvedValue({
      ...demo,
      payload: buildApiPayload(buildLoadedPayload())
    });
    const history = buildProjectHistory(demo.id);
    history.analysis_runs.unshift({ ...history.analysis_runs[0], id: "newer", created_at: "2026-03-08T12:30:00Z" });
    history.analysis_total = history.analysis_runs.length;
    vi.mocked(loadProjectHistoryRequest).mockResolvedValue(history);
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValue(buildProjectRevisions(demo.id));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const demoButton = Array.from(view.container.querySelectorAll("button")).find(
        (button) => button.textContent?.includes("Checkout conversion")
      );
      if (!demoButton) {
        throw new Error("The public demo was not rendered");
      }
      await click(demoButton);
      await flushEffects();

      expect(view.container.textContent).toContain("Viewing historical analysis");
      expect(useProjectStore.getState().selectedHistoryRunId).toBe(expected);
      expect(loadProjectAnalysisRunRequest).not.toHaveBeenCalled();
      expect(loadProjectRevisionsRequest).not.toHaveBeenCalled();
      expect(useDraftStore.getState().draft.project.project_name).toBe("Loaded experiment");
    } finally {
      await view.unmount();
    }
  });

  it.each(["rate limit", "foreign project", "missing payload"])(
    "allows a guest to retry the same demo card without reloading the list (%s)",
    async problem => {
      window.sessionStorage.removeItem("ab-test:admin");
      const demo = {
        id: "demo-1", project_name: "Demo - Early checkout", payload_schema_version: 1,
        last_analysis_run_id: null, has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z"
      };
      const record = { ...demo, payload: buildApiPayload(buildLoadedPayload()) };
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([demo]);
      const load = vi.mocked(loadProjectRequest);
      if (problem === "rate limit") load.mockRejectedValueOnce(new ApiHttpError("Private server detail", 429, 30));
      else {
        const invalid = { ...record };
        if (problem === "foreign project") invalid.id = "other";
        else Reflect.deleteProperty(invalid, "payload");
        load.mockResolvedValueOnce(invalid);
      }
      load.mockResolvedValueOnce(record);
      const view = await renderIntoDocument(<App />);
      try {
        await flushEffects();
        const card = Array.from(view.container.querySelectorAll("button")).find(button => button.textContent?.includes("Early checkout"))!;
        const initial = useDraftStore.getState().draft;
        vi.useFakeTimers();
        await click(card);
        expect(useDraftStore.getState().draft).toBe(initial);
        expect(useProjectStore.getState().activeProjectId).toBeNull();
        expect(view.container.textContent).not.toContain("Private server detail");
        if (problem === "rate limit") {
          expect(card.disabled).toBe(true);
          await act(async () => { vi.advanceTimersByTime(29_999); });
          expect(card.disabled).toBe(true);
          await act(async () => { vi.advanceTimersByTime(1); });
        }
        expect(card.textContent).toContain("Retry");
        expect(card.textContent).toContain("Could not open this demo.");
        expect(card.disabled).toBe(false);
        expect(load).toHaveBeenCalledTimes(1);
        await click(card);
        expect(useProjectStore.getState().activeProjectId).toBe(demo.id);
        expect(load.mock.calls).toEqual([[demo.id], [demo.id]]);
        expect(listProjectsRequest).toHaveBeenCalledTimes(1);
        expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
        expect(importWorkspaceRequest).not.toHaveBeenCalled();
      } finally {
        vi.useRealTimers();
        await view.unmount();
      }
    }
  );

  it.each(["foreign page", "wrong offset", "empty page", "incomplete run", "wrong run", "foreign run"])(
    "keeps the demo draft and retries only the invalid snapshot read (%s)",
    async (problem) => {
      window.sessionStorage.removeItem("ab-test:admin");
      const detail = problem === "wrong run" || problem === "foreign run";
      const demo = {
        id: "demo-1", project_name: "Demo - Resilient preview", payload_schema_version: 1,
        last_analysis_run_id: detail ? "linked" : null, has_analysis_snapshot: true,
        created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z"
      };
      const page = buildProjectHistory(demo.id);
      const run = { ...page.analysis_runs[0], id: "linked" };
      const invalid = buildProjectHistory(demo.id);
      if (problem === "foreign page") invalid.project_id = "other";
      if (problem === "wrong offset") invalid.analysis_offset = 3;
      if (problem === "empty page") invalid.analysis_runs = [];
      if (problem === "incomplete run") Reflect.deleteProperty(invalid.analysis_runs[0].analysis.calculations, "results");
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([demo]);
      vi.mocked(loadProjectRequest).mockResolvedValueOnce({ ...demo, payload: buildApiPayload(buildLoadedPayload()) });
      vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(invalid).mockResolvedValueOnce(page);
      if (detail) {
        vi.mocked(loadProjectAnalysisRunRequest)
          .mockResolvedValueOnce(problem === "wrong run" ? page.analysis_runs[0] : { ...run, project_id: "other" })
          .mockResolvedValueOnce(run);
      }
      const view = await renderIntoDocument(<App />);
      try {
        await flushEffects();
        await click(Array.from(view.container.querySelectorAll("button")).find(button => button.textContent?.includes("Resilient preview"))!);
        await flushEffects();
        expect(useProjectStore.getState().selectedHistoryRunId).toBeNull();
        if (!detail) expect(useProjectStore.getState().projectHistory).toBeNull();
        const draft = useDraftStore.getState().draft;
        await click(findButton(view.container, "Open snapshot"));
        await flushEffects();
        expect(useProjectStore.getState().selectedHistoryRunId).toBe(detail ? "linked" : "run-1");
        expect(useDraftStore.getState().draft).toBe(draft);
        expect(loadProjectRequest).toHaveBeenCalledTimes(1);
        expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(detail ? 1 : 2);
        expect(loadProjectAnalysisRunRequest).toHaveBeenCalledTimes(detail ? 2 : 0);
        expect(requestAnalysis).not.toHaveBeenCalled();
      } finally {
        await view.unmount();
      }
    }
  );

  it.each(["loading", "retry", "invalid draft", "failed analysis"])(
    "keeps the guest snapshot tied to the current analysis attempt, regardless of feedback (%s)",
    async scenario => {
      window.sessionStorage.removeItem("ab-test:admin");
      const demo = {
        id: "demo-1", project_name: "Demo - Delayed history", payload_schema_version: 1,
        last_analysis_run_id: "run-1", has_analysis_snapshot: true,
        created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z"
      };
      const history = buildProjectHistory(demo.id);
      let release!: (value: typeof history) => void;
      const pending = new Promise<typeof history>(resolve => { release = resolve; });
      vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([demo]);
      vi.mocked(loadProjectRequest).mockResolvedValueOnce({ ...demo, payload: buildApiPayload(buildLoadedPayload()) });
      const reads = vi.mocked(loadProjectHistoryRequest);
      if (scenario === "retry") reads.mockRejectedValueOnce(new ApiHttpError("Gateway", 503));
      reads.mockReturnValueOnce(pending);
      const view = await renderIntoDocument(<App />);
      try {
        await flushEffects();
        await click(Array.from(view.container.querySelectorAll("button")).find(button => button.textContent?.includes("Delayed history"))!);
        await flushEffects();
        expect(reads).toHaveBeenCalledTimes(1);
        const draft = useDraftStore.getState().draft;
        const shortcut = (key: string) => act(async () => {
          window.dispatchEvent(new KeyboardEvent("keydown", { key, ctrlKey: true, bubbles: true }));
        });
        if (scenario === "failed analysis") {
          vi.mocked(requestAnalysis).mockRejectedValueOnce(new Error("Analysis unavailable"));
          await shortcut("Enter");
          expect(useAnalysisStore.getState().analysisError).toBe("Analysis unavailable");
        }
        if (scenario === "invalid draft") {
          await changeFiles(view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!, [new File(["{"], "bad.json")]);
        } else {
          await shortcut("s");
        }
        const toast = view.container.querySelector(scenario === "invalid draft" ? '[data-type="error"]' : '[data-type="warning"]');
        expect(toast?.textContent).toContain(scenario === "invalid draft" ? "Draft JSON is invalid." : "read-only mode");
        if (scenario === "retry") {
          expect(reads).toHaveBeenCalledTimes(1);
          await click(findButton(view.container, "Open snapshot"));
        }
        await act(async () => { release(history); });
        await flushEffects();
        const failed = scenario === "failed analysis";
        expect(useProjectStore.getState().selectedHistoryRunId).toBe(failed ? null : "run-1");
        expect(view.container.textContent?.includes("Viewing historical analysis")).toBe(!failed);
        expect(toast?.isConnected).toBe(true);
        expect(useDraftStore.getState().draft).toBe(draft);
        expect(reads).toHaveBeenCalledTimes(scenario === "retry" ? 2 : 1);
        expect(requestAnalysis).toHaveBeenCalledTimes(failed ? 1 : 0);
        expect(saveProjectRequest).not.toHaveBeenCalled();
        expect(recordProjectAnalysisRequest).not.toHaveBeenCalled();
      } finally {
        release(history);
        await view.unmount();
      }
    }
  );

  it("drops a pending demo snapshot retry as soon as the guest edits the draft", async () => {
    window.sessionStorage.removeItem("ab-test:admin");
    const demo = {
      id: "demo-1", project_name: "Demo - Legacy checkout", payload_schema_version: 1,
      last_analysis_run_id: null, has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z"
    };
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([demo]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({ ...demo, payload: buildApiPayload(buildLoadedPayload()) });
    vi.mocked(loadProjectHistoryRequest).mockRejectedValueOnce(new ApiHttpError("Gateway", 503));
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(Array.from(view.container.querySelectorAll("button")).find(button => button.textContent?.includes("Legacy checkout"))!);
      await flushEffects();
      const retry = findButton(view.container, "Open snapshot");
      expect(retry.disabled).toBe(false);
      await act(async () => { await useProjectStore.getState().refreshBackendState({ includeProjects: false }); });
      expect(retry.isConnected).toBe(true);
      const name = view.container.querySelector<HTMLInputElement>("#project-project_name")!;
      await changeValue(name, "My revised checkout");
      expect(retry.isConnected).toBe(false);
      expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(1);
      expect(useProjectStore.getState().selectedHistoryRun).toBeNull();
      expect(name.value).toBe("My revised checkout");
    } finally {
      await view.unmount();
    }
  });

  it("renders a skip link before the app shell and exposes the main region", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const firstElement = view.container.firstElementChild;
      if (!(firstElement instanceof HTMLAnchorElement)) {
        throw new Error("Skip link was not rendered as the first element");
      }

      expect(firstElement.getAttribute("href")).toBe("#main-content");
      expect(firstElement.textContent).toBe("Skip to main content");

      const mainRegion = view.container.querySelector("#main-content");
      if (!(mainRegion instanceof HTMLElement)) {
        throw new Error("Main region was not rendered");
      }

      expect(mainRegion.tagName).toBe("MAIN");
      expect(mainRegion.getAttribute("tabindex")).toBe("-1");
    } finally {
      await view.unmount();
    }
  });

  it("links the topbar to the theory page for the active language", async () => {
    // The suite-wide afterEach calls vi.unstubAllGlobals(), which removes the
    // locale-serving fetch stub from test/setup.ts once the first test finishes;
    // restub it here so changeLanguage("ru") can load its bundle instead of
    // silently falling back to English.
    vi.stubGlobal("fetch", async () =>
      new Response(JSON.stringify(ruLocale), {
        status: 200,
        headers: { "Content-Type": "application/json" }
      })
    );

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      let link = Array.from(view.container.querySelectorAll(".topbar-link")).find(
        (candidate) => candidate.textContent === "Theory"
      );
      if (!(link instanceof HTMLAnchorElement)) {
        throw new Error("Topbar theory link was not rendered");
      }

      expect(link.getAttribute("href")).toBe("/help.html");
      expect(link.textContent).toBe("Theory");

      await act(async () => {
        await i18n.changeLanguage("ru");
      });
      await flushEffects();

      link = Array.from(view.container.querySelectorAll(".topbar-link")).find(
        (candidate) => candidate.textContent === "Теория"
      );
      if (!(link instanceof HTMLAnchorElement)) {
        throw new Error("Topbar theory link disappeared after the language change");
      }

      expect(link.getAttribute("href")).toBe("/help.ru.html");
      expect(link.textContent).toBe("Теория");
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
      await view.unmount();
    }
  });

  it.each(["demo", "saved project"])("translates the open %s notification without restarting its timer", async source => {
    const demo = source === "demo";
    if (demo) window.sessionStorage.removeItem("ab-test:admin");
    const name = demo ? "Demo - Guest checkout" : "Stored checkout";
    const project = {
      id: "p-1", project_name: name, payload_schema_version: 1, has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z"
    };
    vi.mocked(listProjectsRequest).mockResolvedValue([project]);
    vi.mocked(loadProjectRequest).mockResolvedValue({ ...project, payload: buildApiPayload(buildLoadedPayload()) });
    useAnalysisStore.getState().clearFeedback();
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const button = demo
        ? Array.from(view.container.querySelectorAll("button")).find(item => item.textContent?.includes("Guest checkout"))!
        : findButton(view.container, name);
      vi.useFakeTimers();
      await click(button);
      const english = `Loaded project ${name} into the wizard.`;
      const russian = `Проект ${name} загружен в форму.`;
      const toasts = () => view.container.querySelectorAll('[role="alert"] > [role="status"]');
      const toast = toasts()[0];
      expect(toast.textContent).toContain(english);
      await act(async () => {
        vi.advanceTimersByTime(3000);
        await i18n.changeLanguage("ru");
      });
      expect(toasts()).toHaveLength(1);
      expect(toasts()[0]).toBe(toast);
      expect(toast.textContent).toContain(russian);
      expect(view.container.textContent).not.toContain(english);
      expect(loadProjectRequest).toHaveBeenCalledTimes(1);
      await act(async () => { vi.advanceTimersByTime(1999); });
      expect(toast.isConnected).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(toasts()).toHaveLength(0);
      expect(view.container.textContent).not.toContain(russian);
      expect(useAnalysisStore.getState().statusMessage).toBe("");
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      vi.useRealTimers();
      await i18n.changeLanguage("en");
    }
  });

  it("moves focus to the current step heading when the wizard step changes", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      let stepHeading = view.container.querySelector("h2");
      if (!(stepHeading instanceof HTMLHeadingElement)) {
        throw new Error("Step heading was not rendered");
      }

      expect(document.activeElement).toBe(stepHeading);

      await click(findButton(view.container, "Next"));
      await flushEffects();

      stepHeading = view.container.querySelector("h2");
      if (!(stepHeading instanceof HTMLHeadingElement)) {
        throw new Error("Updated step heading was not rendered");
      }

      expect(stepHeading.textContent).toBe("Hypothesis");
      expect(document.activeElement).toBe(stepHeading);
    } finally {
      await view.unmount();
    }
  });

  it("opens the template gallery and applies a built-in template to the wizard", async () => {
    vi.mocked(listTemplatesRequest).mockResolvedValueOnce([
      buildTemplateRecord(),
      buildTemplateRecord({ id: "onboarding_completion", name: "Onboarding Completion", category: "Engagement" }),
      buildTemplateRecord({ id: "pricing_sensitivity", name: "Pricing Sensitivity" }),
      buildTemplateRecord({ id: "feature_adoption", name: "Feature Adoption" }),
      buildTemplateRecord({ id: "latency_impact", name: "Latency Impact", category: "Performance" })
    ]);
    vi.mocked(useTemplateRequest).mockResolvedValueOnce(buildTemplateRecord({ usage_count: 1 }));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);

      const initialProjectName = view.container.querySelector("#project-project_name");
      if (!(initialProjectName instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(initialProjectName.value).toBe("Checkout redesign");

      await click(findButton(view.container, "Start from template"));
      await flushEffects();
      // Lazy-loaded gallery: wait until the dynamic chunk resolves and mounts.
      const dialog = await waitForSelector('[role="dialog"]');
      if (!(dialog instanceof HTMLDivElement)) {
        throw new Error("Template gallery dialog was not rendered");
      }

      expect(document.body.textContent).toContain("Experiment templates");
      expect(document.body.textContent).toContain("Checkout Conversion");
      expect(document.body.textContent).toContain("Onboarding Completion");
      expect(document.body.textContent).toContain("Pricing Sensitivity");
      expect(document.body.textContent).toContain("Feature Adoption");
      expect(document.body.textContent).toContain("Latency Impact");

      await click(findButtonByAriaLabel(view.container, "Use template Checkout Conversion"));
      await flushEffects();

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered after template apply");
      }

      expect(projectNameInput.value).toBe("");
      expect(document.querySelector('[role="dialog"]')).toBeNull();
      expect(view.container.textContent).toContain("Template Checkout Conversion loaded into the wizard.");
    } finally {
      await view.unmount();
    }
  });

  it("ignores a template response after the operator closes the gallery and edits the draft", async () => {
    const template = buildTemplateRecord({ name: "Pending checkout template" });
    vi.mocked(listTemplatesRequest).mockResolvedValue([template]);
    let finish!: (record: typeof template) => void;
    vi.mocked(useTemplateRequest).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const view = await renderIntoDocument(<App />);
    try {
      await startNewExperiment(view);
      await click(findButton(view.container, "Start from template"));
      await waitForSelector('[role="dialog"] button[aria-label^="Use template "]');
      const gallery = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      await click(findButtonByAriaLabel(gallery, `Use template ${template.name}`));
      expect(useTemplateRequest).toHaveBeenCalledWith(template.id);
      await click(findButton(gallery, "Close"));
      expect(gallery.isConnected).toBe(false);
      const name = view.container.querySelector<HTMLInputElement>("#project-project_name")!;
      await changeValue(name, "Edited after closing");
      expect(name.value).toBe("Edited after closing");
      await act(async () => finish(template));
      expect(name.value).toBe("Edited after closing");
      expect(view.container.textContent).not.toContain(`Template ${template.name} loaded into the wizard`);
    } finally {
      await view.unmount();
    }
  });

  it("exposes accordion state with linked ARIA attributes", async () => {
    const view = await renderIntoDocument(
      <Accordion title="Example section">
        <p>Accordion body</p>
      </Accordion>
    );
    try {
      await flushEffects();

      const toggle = view.container.querySelector("button");
      if (!(toggle instanceof HTMLButtonElement)) {
        throw new Error("Accordion toggle was not rendered");
      }

      expect(toggle.getAttribute("aria-expanded")).toBe("false");
      expect(toggle.id).not.toBe("");

      const panelId = toggle.getAttribute("aria-controls");
      if (!panelId) {
        throw new Error("Accordion toggle is missing aria-controls");
      }

      const panel = view.container.querySelector(`#${panelId}`);
      if (!(panel instanceof HTMLDivElement)) {
        throw new Error("Accordion panel was not rendered");
      }

      expect(panel.getAttribute("role")).toBe("region");
      expect(panel.getAttribute("aria-labelledby")).toBe(toggle.id);
      expect(panel.getAttribute("aria-hidden")).toBe("true");

      await click(toggle);
      await flushEffects();

      expect(toggle.getAttribute("aria-expanded")).toBe("true");
      expect(panel.getAttribute("aria-hidden")).toBe("false");
    } finally {
      await view.unmount();
    }
  });

  it("has no critical accessibility violations on initial render", async () => {
    document.documentElement.lang = "en";

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await flushEffects();

      const results = await axe(view.container, {
        runOnly: {
          type: "rule",
          values: ["button-name", "label", "aria-required-attr"]
        }
      });

      expect(results.violations).toHaveLength(0);
    } finally {
      await view.unmount();
    }
  });

  it("persists the selected theme and reapplies it on reload", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      await click(findButtonByAriaLabel(view.container, "Dark theme"));
      await flushEffects();

      expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
      expect(window.localStorage.getItem(themeStorageKey)).toBe("dark");
    } finally {
      await view.unmount();
    }

    const reloadedView = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
      expect(findButtonByAriaLabel(reloadedView.container, "Dark theme").getAttribute("aria-pressed")).toBe("true");

      const autoTheme = findButtonByAriaLabel(reloadedView.container, "Auto (follow system theme)");
      expect(autoTheme.textContent).toBe("Auto");
      await click(autoTheme);
      await flushEffects();

      expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
      expect(window.localStorage.getItem(themeStorageKey)).toBe("system");
    } finally {
      await reloadedView.unmount();
    }
  });

  it("loads the example payload from onboarding without creating a saved project", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      expect(saveProjectRequest).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("Example loaded - click Run analysis to see results");
      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(projectNameInput.value).toBe("Checkout redesign");
      expect(view.container.textContent).toContain("Working on a new draft");
      expect(view.container.textContent).not.toContain("Project id:");
    } finally {
      await view.unmount();
    }
  });

  it("loads saved projects on startup and can hydrate a selected project", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        revision_count: 2,
        last_revision_at: "2026-03-07T10:15:00Z",
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      revision_count: 2,
      last_revision_at: "2026-03-07T10:15:00Z",
      last_analysis_at: "2026-03-07T10:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: "2026-03-07T11:00:00Z",
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions("p-1"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Plan your A/B experiment");
      expect(view.container.textContent).toContain("Projects");
      expect(view.container.textContent).toContain("System");
      expect(view.container.textContent).toContain("1 saved");
      expect(view.container.textContent).toContain("1 without saved analysis");
      expect(view.container.textContent).not.toContain("Runtime diagnostics");
      expect(view.container.textContent).toContain("Stored checkout test");

      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      expect(view.container.textContent).toContain("Loaded project Stored checkout test into the wizard.");
      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(projectNameInput.value).toBe("Loaded experiment");
      expect(view.container.textContent).toContain("Project id: p-1");
      expect(view.container.textContent).toContain("All changes saved locally.");
      expect(view.container.textContent).toContain("All changes saved");
      expect(view.container.textContent).toContain("Last analysis:");
      expect(view.container.textContent).toContain("Last export:");
      expect(view.container.textContent).toContain("Snapshot stored:");
      expect(view.container.textContent).toContain("Saved revisions:");
      expect(view.container.textContent).toContain("Recent project history");
      expect(view.container.textContent).toContain("Saved revisions");
      expect(view.container.textContent).toContain("Showing 1 of 1 analysis run(s) and 1 of 1 export event(s).");
      expect(view.container.textContent).toContain("linked snapshot");

      await changeValue(projectNameInput, "Loaded experiment v2");
      await flushEffects();

      expect(view.container.textContent).toContain("Unsaved changes pending local update.");
      expect(view.container.textContent).toContain("Needs local update");
      await changeValue(projectNameInput, "Loaded experiment");
      await click(findButton(view.container, "Next"));
      await click(findButton(view.container, "Next"));
      const split = view.container.querySelector<HTMLInputElement>("#setup-traffic_split")!;
      expect(split.value).toBe("50,50");
      expect(useProjectStore.getState().hasUnsavedChanges).toBe(false);
      await changeValue(split, "50,0,50");
      expect(useProjectStore.getState().hasUnsavedChanges).toBe(true);
      await changeValue(split, "50,50");
      expect(useProjectStore.getState().hasUnsavedChanges).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("loads saved project revisions and can restore one into the wizard", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        revision_count: 2,
        last_revision_at: "2026-03-07T12:10:00Z",
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T12:10:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      revision_count: 2,
      last_revision_at: "2026-03-07T12:10:00Z",
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T12:10:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions("p-1"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      expect(view.container.textContent).toContain("Showing 2 of 2 revision(s).");

      await click(findButton(view.container, "Load into wizard"));
      await flushEffects();

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(projectNameInput.value).toBe("Loaded experiment v2");
      expect(view.container.textContent).toContain("Loaded update revision");
      expect(view.container.textContent).toContain("Needs local update");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["readOnly", "read-only mode for this session"],
    ["unavailable", "Backend is unavailable."],
    ["unconfirmed", "Backend auth state is not confirmed yet."]
  ] as const)("translates the %s access warning without changing permissions or retrying", async (reason, english) => {
    const serverDetail = "Upstream status: try later (E42)";
    if (reason === "unavailable") vi.mocked(requestHealth).mockRejectedValueOnce(new Error(serverDetail));
    if (reason === "unconfirmed") vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error(serverDetail));
    else vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);
      await openSystemTab(view);
      const draft = useDraftStore.getState().draft;
      const notice = Array.from(view.container.querySelectorAll(".callout span")).find(el => el.textContent?.includes(english));
      expect(notice).toBeDefined();
      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
      });
      const warnings = () => view.container.querySelectorAll('[role="status"][data-type="warning"]');
      const warning = warnings()[0];
      const inline = Array.from(view.container.querySelectorAll(".error")).find(el => el.textContent?.includes(english));
      expect(warning?.textContent).toContain(english);
      expect(inline).toBeDefined();

      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(warnings()).toHaveLength(1);
      expect(warnings()[0]).toBe(warning);
      expect(warning.textContent).not.toContain(english);
      const localized = ruLocale.backendAccess[reason];
      expect(warning.textContent).toContain(localized);
      expect(inline?.textContent).toBe(localized);
      expect(notice?.textContent).toBe(localized);
      if (reason !== "readOnly") expect(view.container.textContent).toContain(serverDetail);
      await click(warning.querySelector("button")!);
      await act(async () => { await i18n.changeLanguage("en"); });
      expect(warnings()).toHaveLength(0);
      expect(inline?.textContent).toContain(english);
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
      expect(useProjectStore.getState().canUseCompute).toBe(reason === "readOnly");
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(requestHealth).toHaveBeenCalledTimes(1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
      expect(saveProjectRequest).not.toHaveBeenCalled();
      expect(requestAnalysis).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it("reopens a dismissed guest warning on Ctrl+S and keeps one copy across languages", async () => {
    window.sessionStorage.removeItem("ab-test:admin");
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    const save = async () => act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
    });
    const warnings = () => view.container.querySelectorAll('[data-type="warning"]');
    try {
      await startNewExperiment(view);
      await save();
      const first = warnings()[0];
      expect(first?.textContent).toContain("read-only mode for this session");
      await click(first.querySelector("button")!);
      expect(warnings()).toHaveLength(0);
      await save();
      expect(warnings()).toHaveLength(1);
      const reopened = warnings()[0];
      expect(reopened).not.toBe(first);
      await act(async () => { await i18n.changeLanguage("ru"); });
      await save();
      expect(warnings()).toHaveLength(1);
      expect(warnings()[0]).toBe(reopened);
      expect(reopened.textContent).toContain(ruLocale.backendAccess.readOnly);
      expect(saveProjectRequest).not.toHaveBeenCalled();
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it.each(["health", "diagnostics", "draft error"])("retires only the obsolete access warning after recovery (%s)", async (scenario) => {
    window.sessionStorage.removeItem("ab-test:admin");
    const health = scenario === "health";
    if (health) vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Offline"));
    else vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Access unavailable"));
    vi.mocked(requestDiagnostics).mockResolvedValue(buildReadonlyDiagnostics());
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);
      const draft = useDraftStore.getState().draft;
      const save = async () => act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
      });
      await save();
      const warnings = () => view.container.querySelectorAll('[data-type="warning"]');
      const oldWarning = health ? "Backend is unavailable." : "Backend auth state is not confirmed yet.";
      expect(warnings()[0]?.textContent).toContain(oldWarning);
      if (scenario === "draft error") {
        await changeFiles(view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!, [new File(["{"], "bad.json")]);
      }
      const draftError = view.container.querySelector('[data-type="error"]');
      await click(findButton(view.container, health ? "Refresh backend status" : "Refresh diagnostics"));
      await flushEffects();

      expect(useProjectStore.getState().canUseCompute).toBe(true);
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
      expect(view.container.textContent).not.toContain(oldWarning);
      expect(warnings()).toHaveLength(0);
      if (scenario === "draft error") {
        expect(view.container.querySelector('[data-type="error"]')).toBe(draftError);
        expect(draftError?.textContent).toContain("Draft JSON is invalid.");
        expect(view.container.querySelector(".error")?.textContent).toBe("Draft JSON is invalid.");
      } else {
        expect(useAnalysisStore.getState().analysisError).toBe("");
      }
      await save();
      expect(warnings()).toHaveLength(1);
      expect(warnings()[0]?.textContent).toContain("read-only mode for this session");
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(requestHealth).toHaveBeenCalledTimes(health ? 2 : 1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(health ? 1 : 2);
      expect(saveProjectRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
    }
  });

  it.each(["write", "read-only"] as const)(
    "pauses project writes and Ctrl+S during renewed diagnostics until access is confirmed (%s)", async access => {
      const record = buildWorkspaceBundle().projects[0];
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([record]);
      const check = delayedReply(access === "write" ? buildDiagnostics() : buildReadonlyDiagnostics());
      const view = await renderIntoDocument(<App />);
      try {
        await loadExample(view);
        await openSystemTab(view);
        const name = view.container.querySelector<HTMLInputElement>("#project-project_name")!;
        const archive = () => findButtonByAriaLabel(view.container, "Archive Workspace project");
        expect(findButton(view.container, "Save project").disabled).toBe(false);
        expect(archive().disabled).toBe(false);
        vi.mocked(requestDiagnostics).mockImplementationOnce(check.respond);
        await click(findButton(view.container, "Refresh diagnostics"));
        await changeValue(name, "Edited during access check");
        expect.soft(findButton(view.container, "Save project").disabled).toBe(true);
        expect.soft(archive().disabled).toBe(true);
        expect.soft(useProjectStore.getState()).toMatchObject({
          canMutateBackend: false, isReadOnlySession: false, canUseCompute: true, writeSession: null
        });
        expect(view.container.textContent).not.toContain("Read-only API");
        await act(async () => {
          window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
        });
        expect.soft(saveProjectRequest).not.toHaveBeenCalled();
        expect.soft(view.container.querySelector('[data-type="warning"]')?.textContent).toContain("Checking");
        await act(async () => { check.release(); });
        expect(view.container.querySelector('[data-type="warning"]')).toBeNull();
        expect(archive().disabled).toBe(access === "read-only");
        expect(useProjectStore.getState().canMutateBackend).toBe(access === "write");
        expect(name.value).toBe("Edited during access check");
        expect(requestDiagnostics).toHaveBeenCalledTimes(2);
        expect(saveProjectRequest).not.toHaveBeenCalled();
      } finally {
        check.release();
        await view.unmount();
      }
    }
  );

  it("disables mutating actions when diagnostics report a read-only api session", async () => {
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        revision_count: 2,
        last_revision_at: "2026-03-07T10:15:00Z",
        last_analysis_at: "2026-03-07T10:30:00Z",
        last_analysis_run_id: "run-1",
        last_exported_at: null,
        has_analysis_snapshot: true,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);
      await openSystemTab(view);

      expect(view.container.textContent).toContain("Read-only API");
      expect(view.container.textContent).toContain("read-only mode for this session");
      // Write surfaces are hidden (not merely disabled) for a confirmed read-only session.
      const buttonLabels = Array.from(view.container.querySelectorAll("button")).map(
        (candidate) => candidate.textContent?.trim()
      );
      expect(buttonLabels).not.toContain("Save project");
      expect(findButton(view.container, "Import workspace JSON").disabled).toBe(true);
      expect(findButton(view.container, "Export workspace JSON").disabled).toBe(false);
      expect(findButtonByAriaLabel(view.container, "Archive Stored checkout test").disabled).toBe(true);

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }
      await flushEffects();

      // Stateless compute stays available to read-only sessions: analysis runs,
      // while the snapshot write is skipped quietly.
      vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
      expect(findButton(view.container, "Run analysis").disabled).toBe(false);
      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      expect(requestAnalysis).toHaveBeenCalledTimes(1);
      expect(recordProjectAnalysisRequest).not.toHaveBeenCalled();
      expect(saveProjectRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it("stores a browser-session token and rechecks backend access", async () => {
    vi.mocked(requestDiagnostics)
      .mockRejectedValueOnce(new Error("Unauthorized"))
      .mockResolvedValueOnce(buildReadonlyDiagnostics());
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([]);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      const tokenInput = view.container.querySelector("#api-session-token");
      if (!(tokenInput instanceof HTMLInputElement)) {
        throw new Error("API session token input was not rendered");
      }

      await changeValue(tokenInput, "readonly-secret");
      await click(findButton(view.container, "Save token"));
      await flushEffects();

      expect(hasApiSessionToken()).toBe(true);
      expect(view.container.textContent).toContain("Token accepted, but this backend session remains read-only.");
      expect(view.container.textContent).toContain("Token configured");
    } finally {
      await view.unmount();
    }
  });

  it("does not replay token confirmation cleared by a fresh application startup", async () => {
    const store = useProjectStore.getState();
    store.updateApiTokenDraft("previous-session");
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    await store.saveRuntimeApiToken();
    useAnalysisStore.getState().showStatus(useProjectStore.getState().apiTokenStatus);
    expect(useAnalysisStore.getState().statusMessage).toContain("remains read-only");

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);
      expect(view.container.querySelector("#api-session-token")?.closest(".card")?.textContent).toContain("Backend is open.");
      expect(useAnalysisStore.getState().statusMessage).toBe("");
      expect(view.container.querySelector('[data-type="info"]')?.textContent ?? "").not.toContain("remains read-only");
    } finally {
      await view.unmount();
    }
  });

  it("keeps token feedback current across a downgrade, failed diagnostics and recovery", async () => {
    const readonly = buildReadonlyDiagnostics();
    const writer = { ...readonly, auth: { ...readonly.auth, mode: "write", write_enabled: true, session_can_write: true } };
    const downgrade = delayedReply(readonly);
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);
      const token = view.container.querySelector<HTMLInputElement>("#api-session-token")!;
      const card = token.closest(".card")!;
      const refresh = () => click(findButton(view.container, "Refresh diagnostics"));
      vi.mocked(requestDiagnostics).mockResolvedValueOnce(writer);
      await changeValue(token, "current-session");
      await click(findButton(view.container, "Save token"));
      expect(card.textContent).toContain("Write-capable backend access");
      const notice = view.container.querySelector('[data-type="info"]');
      expect(notice?.textContent).toContain("Write-capable backend access");
      const draft = useDraftStore.getState().draft;
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect.soft(card.textContent).toContain("Токен принят. В этой сессии доступна запись.");
      expect.soft(notice?.textContent).toContain("Токен принят. В этой сессии доступна запись.");
      await act(async () => { await i18n.changeLanguage("en"); });

      vi.mocked(requestDiagnostics).mockImplementationOnce(downgrade.respond);
      await refresh();
      expect.soft(card.textContent).toContain("Verifying token");
      expect.soft(notice?.isConnected).toBe(false);
      expect.soft(useAnalysisStore.getState().statusMessage).not.toContain("Write-capable backend access");
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
      await act(async () => { downgrade.release(); });
      expect.soft(card.textContent).toContain("remains read-only");
      expect.soft(view.container.textContent?.includes("Write-capable backend access")).toBe(false);

      await act(async () => { useAnalysisStore.getState().showStatus("Unrelated feedback"); });
      vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Diagnostics offline"));
      await refresh();
      expect.soft(card.textContent).toContain("access is still not confirmed");
      expect.soft(view.container.textContent?.includes("Token accepted")).toBe(false);
      expect(view.container.textContent).toContain("Diagnostics offline");
      expect(useProjectStore.getState().writeSession).toBeNull();
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect.soft(card.textContent).toContain("Токен сохранён в браузере. Сервер пока не подтвердил доступ.");
      expect(view.container.textContent).toContain("Diagnostics offline");
      await act(async () => { await i18n.changeLanguage("en"); });

      vi.mocked(requestDiagnostics).mockResolvedValueOnce(writer);
      await refresh();
      expect(card.textContent).toContain("Write-capable backend access");
      expect(view.container.textContent).not.toContain("remains read-only");
      expect(view.container.textContent).not.toContain("access is still not confirmed");
      expect(view.container.textContent).toContain("Unrelated feedback");
      expect(useAnalysisStore.getState().statusMessage).toBe("Unrelated feedback");
      expect(useProjectStore.getState().canMutateBackend).toBe(true);
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(setApiSessionToken).toHaveBeenCalledTimes(1);
      expect(requestDiagnostics).toHaveBeenCalledTimes(5);
      expect(requestHealth).toHaveBeenCalledTimes(2);
      expect(listProjectsRequest).toHaveBeenCalledTimes(2);
    } finally {
      downgrade.release();
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it("filters saved projects in the sidebar by search query", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 14,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      },
      {
        id: "p-2",
        project_name: "Pricing experiment",
        hypothesis: "Pricing copy refresh will improve checkout intent.",
        metric_type: "continuous",
        duration_days: 9,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T11:00:00Z",
        updated_at: "2026-03-07T11:00:00Z"
      }
    ]);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const searchInput = view.container.querySelector("#saved-projects-search");
      if (!(searchInput instanceof HTMLInputElement)) {
        throw new Error("Saved projects search input was not rendered");
      }

      expect(view.container.textContent).toContain("Stored checkout test");
      expect(view.container.textContent).toContain("Pricing experiment");

      await changeValue(searchInput, "pricing");
      await act(async () => {
        await new Promise((resolve) => window.setTimeout(resolve, 350));
      });
      await flushEffects();

      expect(view.container.textContent).not.toContain("Stored checkout test");
      expect(view.container.textContent).toContain("Pricing experiment");
      expect(view.container.textContent).toContain("1 experiment shown.");
    } finally {
      await view.unmount();
    }
  });

  it("filters saved projects by status and metric type, then sorts by duration", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 14,
        payload_schema_version: 1,
        archived_at: null,
        is_archived: false,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      },
      {
        id: "p-2",
        project_name: "Pricing experiment",
        hypothesis: "Pricing copy refresh will improve checkout intent.",
        metric_type: "continuous",
        duration_days: 9,
        payload_schema_version: 1,
        archived_at: null,
        is_archived: false,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T11:00:00Z",
        updated_at: "2026-03-07T11:00:00Z"
      },
      {
        id: "p-3",
        project_name: "Archived checkout",
        hypothesis: "Archived hypothesis",
        metric_type: "binary",
        duration_days: 6,
        payload_schema_version: 1,
        archived_at: "2026-03-07T12:00:00Z",
        is_archived: true,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T12:00:00Z",
        updated_at: "2026-03-07T12:00:00Z"
      }
    ]);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const statusSelect = view.container.querySelector("#saved-projects-status");
      const metricTypeSelect = view.container.querySelector("#saved-projects-metric-type");
      const sortSelect = view.container.querySelector("#saved-projects-sort");
      if (!(statusSelect instanceof HTMLSelectElement) || !(metricTypeSelect instanceof HTMLSelectElement) || !(sortSelect instanceof HTMLSelectElement)) {
        throw new Error("Project filter controls were not rendered");
      }

      await changeValue(statusSelect, "all");
      await changeValue(metricTypeSelect, "binary");
      await changeValue(sortSelect, "duration_asc");
      await flushEffects();

      const projectButtons = Array.from(view.container.querySelectorAll("button"))
        .map((button) => button.textContent?.trim())
        .filter((label) => label === "Stored checkout test" || label === "Pricing experiment");
      expect(projectButtons).toEqual(["Stored checkout test"]);
      expect(view.container.textContent).toContain("Archived checkout");
      expect(view.container.textContent).not.toContain("Pricing experiment");
    } finally {
      await view.unmount();
    }
  });

  it("loads the audit log in the system tab, filters by project, and exports CSV", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 12,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_analysis_run_id: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(listAuditLogRequest)
      .mockResolvedValueOnce(buildAuditLogResponse())
      .mockResolvedValueOnce(buildAuditLogResponse("p-1"));
    vi.mocked(exportAuditLogRequest).mockResolvedValueOnce({
      blob: new Blob(["ts,action"], { type: "text/csv" }),
      filename: "audit-log.csv"
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      expect(view.container.textContent).toContain("Audit log");
      expect(view.container.textContent).toContain("project.update");
      expect(view.container.textContent).toContain("project.create");

      const filter = view.container.querySelector("#audit-project-filter");
      if (!(filter instanceof HTMLSelectElement)) {
        throw new Error("Audit project filter was not rendered");
      }

      await changeValue(filter, "p-1");
      await flushEffects();
      await click(findButton(view.container, "Export audit CSV"));
      await flushEffects();

      expect(listAuditLogRequest).toHaveBeenLastCalledWith({ projectId: "p-1" });
      expect(exportAuditLogRequest).toHaveBeenCalledWith({ projectId: "p-1" });
    } finally {
      await view.unmount();
    }
  });

  it("shows a project list skeleton while saved projects are loading", async () => {
    let resolveProjects: ((value: Awaited<ReturnType<typeof listProjectsRequest>>) => void) | undefined;
    const projectsPromise = new Promise<Awaited<ReturnType<typeof listProjectsRequest>>>((resolve) => {
      resolveProjects = resolve;
    });

    vi.mocked(listProjectsRequest).mockReturnValueOnce(projectsPromise);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await flushEffects();

      expect(view.container.querySelector(".project-list-skeleton")).not.toBeNull();
      expect(view.container.textContent).not.toContain("No saved projects available.");

      resolveProjects?.([]);
      await flushEffects();
      await flushEffects();
    } finally {
      await view.unmount();
    }
  });

  it.each(["projects", "system"])("downloads a workspace backup with read-only access from %s", async tab => {
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    const raw = buildWorkspaceBackupJson();
    vi.mocked(exportWorkspaceJsonRequest).mockResolvedValueOnce(raw);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      if (tab === "system") await openSystemTab(view);
      expect(useProjectStore.getState().isReadOnlySession).toBe(true);
      await click(findButton(view.container, "Export workspace JSON"));
      await flushEffects();

      expect(exportWorkspaceJsonRequest).toHaveBeenCalledTimes(1);
      expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
      expect(await (vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob).text()).toBe(raw);
      expect(view.container.textContent).toContain("Exported workspace backup with 1 project.");
      expect(findButton(view.container, "Import workspace JSON").disabled).toBe(true);
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      expect(useProjectStore.getState().canMutateBackend).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each(["unavailable", "unconfirmed"])("blocks workspace export when access is %s", async reason => {
    if (reason === "unavailable") {
      vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Offline"));
      vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
    } else {
      vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Sign in"));
    }
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Export workspace JSON"));
      await flushEffects();
      expect(exportWorkspaceJsonRequest).not.toHaveBeenCalled();
      expect(URL.createObjectURL).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it("exports the full workspace bundle from the sidebar with its original JSON numbers", async () => {
    const backupJson = "\uFEFF" + buildWorkspaceBackupJson();
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    vi.mocked(exportWorkspaceJsonRequest).mockImplementationOnce(actual.exportWorkspaceJsonRequest);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(backupJson)));
    mockBlobDownloadGlobals();

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Export workspace JSON"));
      await flushEffects();

      expect(exportWorkspaceJsonRequest).toHaveBeenCalledTimes(1);
      const [[backup]] = vi.mocked(URL.createObjectURL).mock.calls;
      if (!(backup instanceof Blob)) {
        throw new Error("Workspace export did not create a downloadable file");
      }
      const contents = await backup.text();
      expect(contents).toContain('"expected_daily_traffic":9007199254740993');
      expect(contents).toContain('"audience_share_in_test":1.0');
      const bytes = new Uint8Array(await backup.arrayBuffer());
      expect([...bytes]).toEqual([...new TextEncoder().encode(backupJson)]);
      expect(view.container.textContent).toContain("Exported workspace backup with 1 project.");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["en", "Export workspace JSON", "Exported signed workspace backup with 1 project."],
    ["ru", ruLocale.sidebarPanel.workspaceBackup.export, "Сохранена подписанная резервная копия. В ней 1\u00a0проект."]
  ])("surfaces when an exported workspace backup is signed (%s)", async (language, button, expected) => {
    vi.mocked(exportWorkspaceJsonRequest).mockResolvedValueOnce(JSON.stringify(buildWorkspaceBundle({ signed: true })));

    i18n.addResourceBundle("ru", "common", ruLocale);
    await i18n.changeLanguage(language);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, button));
      await flushEffects();

      expect(view.container.textContent).toContain(expected);
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    ["invalid JSON", "PRIVATE-EXAMPLE!"],
    ["missing projects", { projects: undefined }],
    ["missing analysis history", { analysis_runs: undefined }],
    ["invalid export history", { export_events: { length: 1 } }],
    ["missing revisions", { project_revisions: undefined }],
    ["different counts", { projects: [] }],
    ["missing integrity", { integrity: null }],
    ["missing legacy history", { schema_version: 1, integrity: undefined, export_events: undefined }],
    ["missing counts", { integrity: { checksum_sha256: "a".repeat(64) } }],
    ["invalid checksum", { integrity: { ...buildWorkspaceBundle().integrity, checksum_sha256: "abc" } }],
    ["invalid signature", { integrity: { ...buildWorkspaceBundle().integrity, signature_hmac_sha256: true } }],
    ["missing timestamp", { generated_at: "" }],
    ["unsupported schema", { schema_version: 4 }]
  ] as const)("rejects an invalid workspace export before downloading (%s)", async (_, change) => {
    const invalid = typeof change === "string" ? change : JSON.stringify({ ...buildWorkspaceBundle(), ...change });
    vi.mocked(exportWorkspaceJsonRequest).mockResolvedValueOnce(invalid);
    const store = useProjectStore.getState();
    const message = await store.exportWorkspace();

    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(message).toBeNull();
    expect(useProjectStore.getState()).toMatchObject({
      exportingWorkspace: false,
      projectError: "The server returned an invalid backup. No file was downloaded."
    });
    expect(validateWorkspaceRequest).not.toHaveBeenCalled();
  });

  it("blocks a workspace download if the response contains invalid UTF-8 in a project name", async () => {
    const response = workspaceFileWithInvalidNameBytes();
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    vi.mocked(exportWorkspaceJsonRequest).mockImplementationOnce(actual.exportWorkspaceJsonRequest);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(await response.arrayBuffer())));

    expect(await useProjectStore.getState().exportWorkspace()).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(useProjectStore.getState()).toMatchObject({
      exportingWorkspace: false,
      projectError: "The server returned a backup with invalid UTF-8. No file was downloaded."
    });
  });

  it("exports a workspace with no revision history when the declared count is zero", async () => {
    const { integrity } = buildWorkspaceBundle();
    const raw = JSON.stringify({
      ...buildWorkspaceBundle(), schema_version: 2, project_revisions: undefined,
      integrity: { ...integrity, counts: { ...integrity.counts, project_revisions: 0 } }
    });
    vi.mocked(exportWorkspaceJsonRequest).mockResolvedValueOnce(raw);
    expect(await useProjectStore.getState().exportWorkspace()).toContain("Exported workspace backup");
    expect(await (vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob).text()).toBe(raw);
    expect(validateWorkspaceRequest).not.toHaveBeenCalled();
  });

  it("preserves HTTP errors when the workspace export request fails", async () => {
    vi.mocked(exportWorkspaceJsonRequest).mockRejectedValueOnce(new ApiHttpError("Export unavailable", 503));
    expect(await useProjectStore.getState().exportWorkspace()).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(useProjectStore.getState()).toMatchObject({ exportingWorkspace: false, projectError: "Export unavailable" });
  });

  it.each([
    [409, "workspace_export_incompatible", "Incompatible data",
      "Проект или его история не соответствуют формату резервной копии. Сохраните копию исходной базы данных."],
    [409, "workspace_project_unknown_analysis_run", "Invalid last_analysis_run_id",
      "Последний расчёт проекта отсутствует или относится к другому проекту. Резервная копия не создана."],
    [409, "workspace_export_unknown_analysis_run", "Invalid analysis_run_id",
      "В истории экспорта указан расчёт, которого нет или который относится к другому проекту. Резервная копия не создана."],
    [409, "workspace_export_incompatible", undefined,
      "Проект или его история не соответствуют формату резервной копии. Сохраните копию исходной базы данных."],
    [409, "workspace_busy", "Another export is running", "Another export is running"],
    [503, "workspace_export_incompatible", "Service unavailable", "Service unavailable"]
  ] as const)("localizes only known workspace export conflicts (%i, %s, %s)", async (status, code, detail, expected) => {
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    vi.mocked(exportWorkspaceJsonRequest).mockImplementationOnce(actual.exportWorkspaceJsonRequest);
    const response = new Response(JSON.stringify({ error_code: code, detail }), { status });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response));
    i18n.addResourceBundle("ru", "common", ruLocale);
    await i18n.changeLanguage("ru");
    try {
      expect(await useProjectStore.getState().exportWorkspace()).toBeNull();
      expect(useProjectStore.getState()).toMatchObject({ exportingWorkspace: false, projectError: expected });
      expect(URL.createObjectURL).not.toHaveBeenCalled();
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
    } finally {
      await i18n.changeLanguage("en");
    }
  });

  it("allows a new workspace export after an incomplete response and saves the original legacy JSON", async () => {
    const legacy = JSON.stringify({ schema_version: 1, generated_at: "2026-03-09T00:30:00Z",
      projects: [], analysis_runs: [], export_events: [] }, null, 2);
    vi.mocked(exportWorkspaceJsonRequest).mockResolvedValueOnce("null").mockResolvedValueOnce(legacy);
    i18n.addResourceBundle("ru", "common", ruLocale);
    await i18n.changeLanguage("ru");
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const store = useProjectStore.getState();
      await act(async () => { expect(await store.exportWorkspace()).toBeNull(); });
      expect(useProjectStore.getState().projectError).toBe("Сервер вернул некорректную резервную копию. Файл не скачан.");
      expect(view.container.textContent).toContain("Файл не скачан.");
      await act(async () => { await store.importWorkspace("{"); });
      expect(view.container.textContent).toContain("Импорт не начался.");
      await act(async () => { expect(await store.exportWorkspace()).toContain("0\u00a0проектов"); });
      expect(useProjectStore.getState()).toMatchObject({ exportingWorkspace: false, projectError: "" });
      expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
      expect(await (vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob).text()).toBe(legacy);
      expect(view.container.textContent).not.toContain("Файл не скачан.");
      expect(view.container.textContent).toContain("Импорт не начался.");
      await act(async () => { await store.clearRuntimeApiToken(); });
      expect(view.container.textContent).not.toContain("Импорт не начался.");
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it.each(["success", "failure"])("isolates a previous session's workspace export on %s", async outcome => {
    const stale = delayedReply(JSON.stringify(buildWorkspaceBundle({ signed: true })),
      outcome === "failure" ? new Error("Old export failed") : undefined);
    const raw = buildWorkspaceBackupJson();
    const fresh = delayedReply(raw);
    vi.mocked(exportWorkspaceJsonRequest).mockImplementationOnce(stale.respond).mockImplementationOnce(fresh.respond);
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const previous = store.exportWorkspace();
    await store.clearRuntimeApiToken();
    const afterClear = useProjectStore.getState();
    const next = store.exportWorkspace();
    stale.release();
    const previousMessage = await previous;
    const whilePending = useProjectStore.getState();
    const earlyDownloads = vi.mocked(URL.createObjectURL).mock.calls.length;
    fresh.release();
    expect(await next).toContain("Exported workspace backup");
    expect.soft(afterClear.exportingWorkspace).toBe(false);
    expect.soft(previousMessage).toBeNull();
    expect.soft(earlyDownloads).toBe(0);
    expect.soft(whilePending).toMatchObject({ exportingWorkspace: true, projectError: "" });
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
    expect(await (vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob).text()).toBe(raw);
    expect(useProjectStore.getState().exportingWorkspace).toBe(false);
  });

  it.each(["validation", "write", "rejected", "rate limit", "lost reply", "projects", "diagnostics"] as const)(
    "isolates a previous session's workspace import during %s", async stage => {
      const store = useProjectStore.getState();
      await store.loadBackendDiagnostics();
      const error = stage === "rate limit" ? new ApiHttpError("Old limit", 429, 30)
        : stage === "rejected" ? new ApiHttpError("Old rejection", 403)
        : stage === "lost reply" ? new TypeError("Old network error") : undefined;
      const validation = delayedReply(validatedWorkspace);
      const write = delayedReply(importedWorkspace, error);
      const projects = delayedReply([]);
      const diagnostics = delayedReply(buildReadonlyDiagnostics());
      vi.mocked(validateWorkspaceRequest).mockResolvedValue(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockResolvedValue(importedWorkspace);
      if (stage === "validation") vi.mocked(validateWorkspaceRequest).mockImplementationOnce(validation.respond);
      else if (stage === "projects") vi.mocked(listProjectsRequest).mockImplementationOnce(projects.respond);
      else if (stage === "diagnostics") vi.mocked(requestDiagnostics).mockImplementationOnce(diagnostics.respond);
      else vi.mocked(importWorkspaceRequest).mockImplementationOnce(write.respond);
      const previous = store.importWorkspace(buildWorkspaceBackupJson());
      await flushEffects();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(stage === "validation" ? 0 : 1);
      expect(listProjectsRequest).toHaveBeenCalledTimes(["projects", "diagnostics"].includes(stage) ? 1 : 0);
      expect(requestDiagnostics).toHaveBeenCalledTimes(stage === "diagnostics" ? 2 : 1);
      store.updateApiTokenDraft("replacement");
      const message = stage === "rate limit" ? await store.clearRuntimeApiToken() : await store.saveRuntimeApiToken();
      const afterChange = useProjectStore.getState();
      vi.mocked(listProjectsRequest).mockClear();
      vi.mocked(requestDiagnostics).mockClear();
      store.loadProjectRevision("missing");
      validation.release();
      write.release();
      projects.release();
      diagnostics.release();
      expect.soft(await previous).toBeNull();
      expect.soft(message).toContain(stage === "validation" ? "Workspace import stopped" : "Import could not be confirmed");
      expect.soft(afterChange.importingWorkspace).toBe(false);
      expect.soft(useProjectStore.getState()).toMatchObject({
        workspaceRetry: null, projectError: "Saved revision not found.", canMutateBackend: true
      });
      expect.soft(listProjectsRequest).not.toHaveBeenCalled();
      expect.soft(requestDiagnostics).not.toHaveBeenCalled();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(stage === "validation" ? 0 : 1);
    }
  );

  it("keeps a new workspace import busy while the previous session's write finishes", async () => {
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const stale = delayedReply(importedWorkspace);
    const fresh = delayedReply(importedWorkspace);
    vi.mocked(validateWorkspaceRequest).mockResolvedValue(validatedWorkspace);
    vi.mocked(importWorkspaceRequest).mockImplementationOnce(stale.respond).mockImplementationOnce(fresh.respond);
    const previous = store.importWorkspace(buildWorkspaceBackupJson());
    await flushEffects();
    await store.clearRuntimeApiToken();
    const raw = JSON.stringify(buildWorkspaceBundle());
    const next = store.importWorkspace(raw);
    stale.release();
    const previousMessage = await previous;
    const busy = useProjectStore.getState().importingWorkspace;
    fresh.release();
    expect.soft(await next).toContain("Imported workspace backup");
    expect.soft(previousMessage).toBeNull();
    expect.soft(busy).toBe(true);
    expect(vi.mocked(importWorkspaceRequest).mock.calls).toEqual([[buildWorkspaceBackupJson()], [raw]]);
    expect(useProjectStore.getState().importingWorkspace).toBe(false);
  });

  it("keeps a workspace import in the same session when token storage fails", async () => {
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const write = delayedReply(importedWorkspace);
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
    vi.mocked(importWorkspaceRequest).mockImplementationOnce(write.respond);
    const pending = store.importWorkspace(buildWorkspaceBackupJson());
    await flushEffects();
    vi.mocked(setApiSessionToken).mockImplementationOnce(() => { throw new DOMException("Blocked", "SecurityError"); });
    store.updateApiTokenDraft("not-stored");
    expect(await store.saveRuntimeApiToken()).toBeNull();
    expect(useProjectStore.getState().importingWorkspace).toBe(true);
    write.release();
    expect(await pending).toContain("Imported workspace backup");
    expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
    expect(listProjectsRequest).toHaveBeenCalledTimes(1);
  });

  it.each(["pending", "read-only", "rate limit"] as const)(
    "keeps a manual access check authoritative when a workspace import finishes (%s)", async outcome => {
      const store = useProjectStore.getState();
      await store.refreshBackendState({ includeProjects: false });
      const write = delayedReply(importedWorkspace);
      vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockImplementationOnce(write.respond);
      const importing = store.importWorkspace(buildWorkspaceBackupJson());
      await flushEffects();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      const manual = delayedReply(buildReadonlyDiagnostics(),
        outcome === "rate limit" ? new ApiHttpError("Too many requests", 429, 45) : undefined);
      vi.mocked(requestDiagnostics).mockImplementationOnce(manual.respond);
      const checking = store.loadBackendDiagnostics();
      if (outcome !== "pending") {
        manual.release();
        await checking;
      }
      write.release();
      const result = await importing;
      const afterWrite = useProjectStore.getState();
      manual.release();
      await checking;
      expect(result).toContain("Imported workspace backup");
      expect.soft(requestDiagnostics).toHaveBeenCalledTimes(2);
      expect.soft(afterWrite.loadingDiagnostics).toBe(outcome === "pending");
      expect.soft(afterWrite.writeSession).toBeNull();
      expect.soft(useProjectStore.getState().canMutateBackend).toBe(false);
      if (outcome === "rate limit") expect(useProjectStore.getState().diagnosticsRetry?.status).toBe(429);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
    }
  );

  it("does not upload a workspace file if write access is lost while reading it", async () => {
    window.sessionStorage.removeItem("ab-test:admin");
    const file = new File([], "backup.json");
    let finish!: (raw: ArrayBuffer) => void;
    vi.spyOn(file, "arrayBuffer").mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const input = view.container.querySelector<HTMLInputElement>('input[aria-label="Import workspace file"]')!;
      await changeFiles(input, [file]);
      expect(useProjectStore.getState().importingWorkspace).toBe(true);
      vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
      await act(async () => { await useProjectStore.getState().loadBackendDiagnostics(); });
      await act(async () => { finish(new TextEncoder().encode(buildWorkspaceBackupJson()).buffer); });
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      expect(useProjectStore.getState().importingWorkspace).toBe(false);
      expect(view.container.textContent).toContain("Workspace import stopped");
    } finally {
      await view.unmount();
    }
  });

  it("keeps both workspace pickers closed during renewed diagnostics", async () => {
    const view = await renderIntoDocument(<App />);
    let finish!: (diagnostics: ReturnType<typeof buildDiagnostics>) => void;
    try {
      await flushEffects();
      await openSystemTab(view);
      vi.mocked(requestDiagnostics).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
      await click(findButton(view.container, "Refresh diagnostics"));
      expect(findButton(view.container, "Import project").disabled).toBe(true);
      expect(findButton(view.container, "Import workspace JSON").disabled).toBe(true);
      await click(findButton(view.container, "Projects"));
      expect(findButton(view.container, "Import workspace JSON").disabled).toBe(true);
      // A file picker opened before the refresh can still deliver a selection.
      const input = view.container.querySelector<HTMLInputElement>('aside input[aria-label="Import workspace file"]')!;
      const file = new File([buildWorkspaceBackupJson()], "backup.json");
      await changeFiles(input, [file]);
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
      await act(async () => { finish(buildDiagnostics()); });
      expect(findButton(view.container, "Import workspace JSON").disabled).toBe(false);
      expect(findButton(view.container, "Import project").disabled).toBe(false);
    } finally {
      finish?.(buildDiagnostics());
      await view.unmount();
    }
  });

  it("imports a workspace backup once when the file is selected again during reading", async () => {
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce({
      status: "valid",
      schema_version: 3,
      counts: {
        projects: 1,
        analysis_runs: 1,
        export_events: 1,
        project_revisions: 1
      },
      checksum_sha256: "a".repeat(64),
      signature_verified: false
    });
    vi.mocked(importWorkspaceRequest).mockResolvedValueOnce({
      status: "imported",
      imported_projects: 1,
      imported_analysis_runs: 1,
      imported_export_events: 1,
      imported_project_revisions: 1
    });
    vi.mocked(listProjectsRequest)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        {
          id: "p-imported",
          project_name: "Imported workspace project",
          payload_schema_version: 1,
          last_analysis_at: null,
          last_analysis_run_id: null,
          last_exported_at: null,
          has_analysis_snapshot: false,
          created_at: "2026-03-09T00:10:00Z",
          updated_at: "2026-03-09T00:10:00Z"
        }
      ]);

    const backupJson = buildWorkspaceBackupJson();
    const file = new File([backupJson], "workspace-backup.json", {
      type: "application/json"
    });
    let completeRead!: (bytes: ArrayBuffer) => void;
    const reading = new Promise<ArrayBuffer>((resolve) => { completeRead = resolve; });
    const read = vi.spyOn(file, "arrayBuffer").mockReturnValue(reading);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const input = view.container.parentElement?.querySelector('input[type="file"][aria-label="Import workspace file"]');
      if (!(input instanceof HTMLInputElement)) {
        throw new Error("Workspace import input was not rendered");
      }

      await changeFiles(input, [file]);
      await changeFiles(input, [file]);
      const readsWhilePending = read.mock.calls.length;
      await act(async () => { completeRead(new TextEncoder().encode(backupJson).buffer); });
      await flushEffects();

      expect(readsWhilePending).toBe(1);
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(1);
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      expect(vi.mocked(validateWorkspaceRequest).mock.calls[0]?.[0]).toBe(backupJson);
      expect(vi.mocked(importWorkspaceRequest).mock.calls[0]?.[0]).toBe(backupJson);
      expect(listProjectsRequest).toHaveBeenCalledTimes(2);
      expect(view.container.textContent).toContain(
        "Validated workspace backup (schema v3, checksum aaaaaaaaaaaa...). Imported workspace backup: 1 project, 1 analysis run, 1 export event, 1 revision."
      );
      expect(view.container.textContent).toContain("Imported workspace project");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["en", "Validated signed workspace backup (schema v3, checksum aaaaaaaaaaaa...)."],
    ["ru", "Подпись резервной копии проверена (схема v3, контрольная сумма aaaaaaaaaaaa…). " +
      "Результат импорта — 1\u00a0проект, 1\u00a0расчёт, 1\u00a0запись об экспорте и 1\u00a0версия проекта."]
  ])("reports a file read failure and lets the user retry with a signed backup (%s)", async (language, expected) => {
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce({
      status: "valid",
      schema_version: 3,
      counts: {
        projects: 1,
        analysis_runs: 1,
        export_events: 1,
        project_revisions: 1
      },
      checksum_sha256: "a".repeat(64),
      signature_verified: true
    });
    vi.mocked(importWorkspaceRequest).mockResolvedValueOnce({
      status: "imported",
      imported_projects: 1,
      imported_analysis_runs: 1,
      imported_export_events: 1,
      imported_project_revisions: 1
    });
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([]).mockResolvedValueOnce([]);

    const raw = "\uFEFF" + JSON.stringify(buildWorkspaceBundle({ signed: true }));
    const file = new File([raw], "workspace-backup.json", {
      type: "application/json"
    });
    vi.spyOn(file, "arrayBuffer").mockRejectedValueOnce(new Error("Backup file could not be read"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const input = view.container.parentElement?.querySelector('input[type="file"][aria-label="Import workspace file"]');
      if (!(input instanceof HTMLInputElement)) {
        throw new Error("Workspace import input was not rendered");
      }

      await changeFiles(input, [file]);
      await flushEffects();

      expect(view.container.textContent).toContain("Backup file could not be read");
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      i18n.addResourceBundle("ru", "common", ruLocale);
      await act(async () => { await i18n.changeLanguage(language); });
      await changeFiles(input, [file]);
      await flushEffects();
      expect(view.container.textContent).toContain(expected);
      expect(validateWorkspaceRequest).toHaveBeenCalledWith(raw);
      expect(importWorkspaceRequest).toHaveBeenCalledWith(raw);
      expect(view.container.textContent).not.toContain("Backup file could not be read");
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("rejects invalid UTF-8 in a workspace file before it can change a project name", async () => {
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const file = workspaceFileWithInvalidNameBytes();
    expect(await store.importWorkspace(file)).toBeNull();
    expect(validateWorkspaceRequest).not.toHaveBeenCalled();
    expect(importWorkspaceRequest).not.toHaveBeenCalled();
    expect(useProjectStore.getState().projectError).toBe("The backup is not valid UTF-8. Choose another exported file.");
    expect(useProjectStore.getState().importingWorkspace).toBe(false);
  });

  it.each([
    ["en", "The backup file contains invalid JSON. Nothing was imported."],
    ["ru", "В файле резервной копии ошибка JSON. Импорт не начался."]
  ])("reports invalid workspace JSON in %s without exposing file contents", async (language, expected) => {
    i18n.addResourceBundle("ru", "common", ruLocale);
    await i18n.changeLanguage(language);
    try {
      const store = useProjectStore.getState();
      await store.loadBackendDiagnostics();
      const file = new File(["PRIVATE-EXAMPLE!"], "backup.json", { type: "application/json" });
      expect(await store.importWorkspace(file)).toBeNull();
      expect(useProjectStore.getState().projectError).toBe(expected);
      expect(validateWorkspaceRequest).not.toHaveBeenCalled();
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      expect(useProjectStore.getState().importingWorkspace).toBe(false);
      expect(useProjectStore.getState().workspaceRetry).toBeNull();
    } finally {
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    [422, "validation_error", "invalidFormat"],
    [400, "workspace_invalid_record", "invalidFormat"],
    [400, "workspace_project_version_invalid", "invalidProjectVersion"],
    [400, "workspace_schema_unsupported", "unsupportedSchema"],
    [400, "workspace_integrity_required", "missingIntegrity"],
    [400, "workspace_integrity_checksum_missing", "missingIntegrity"],
    [400, "workspace_integrity_counts_mismatch", "integrityMismatch"],
    [400, "workspace_integrity_checksum_mismatch", "integrityMismatch"],
    [400, "workspace_signature_required", "signatureRequired"],
    [400, "workspace_signature_mismatch", "signatureMismatch"],
    [400, "workspace_signature_verification_unavailable", "signatureUnavailable"],
    [400, "workspace_duplicate_project_id", "duplicateRecords"],
    [400, "workspace_duplicate_analysis_run_id", "duplicateRecords"],
    [400, "workspace_duplicate_export_event_id", "duplicateRecords"],
    [400, "workspace_duplicate_project_revision_id", "duplicateRecords"],
    [400, "workspace_analysis_unknown_project", "invalidLinks"],
    [400, "workspace_export_unknown_project", "invalidLinks"],
    [400, "workspace_revision_unknown_project", "invalidLinks"],
    [400, "workspace_project_unknown_analysis_run", "invalidLinks"],
    [400, "workspace_export_unknown_analysis_run", "invalidLinks"],
    [400, "unknown_workspace_error", null],
    [400, "validation_error", null],
    [413, "other_upload_error", null],
    [422, "workspace_signature_mismatch", null],
    [503, "workspace_integrity_required", null]
  ] as const)("explains workspace validation rejections before writing (%i, %s)", async (status, code, key) => {
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    vi.mocked(validateWorkspaceRequest).mockImplementationOnce(actual.validateWorkspaceRequest);
    const detail = status === 422 && code === "validation_error"
      ? [{ loc: ["body", "generated_at"], msg: "Field required" }]
      : "Server explanation";
    const response = new Response(JSON.stringify({ error_code: code, detail }), { status });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response));
    i18n.addResourceBundle("ru", "common", ruLocale);
    await i18n.changeLanguage("ru");
    try {
      const store = useProjectStore.getState();
      await store.loadBackendDiagnostics();
      expect(await store.importWorkspace(buildWorkspaceBackupJson())).toBeNull();
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      expect(useProjectStore.getState()).toMatchObject({
        importingWorkspace: false, workspaceImportSubmitted: false, workspaceRetry: null,
        projectError: key ? ruLocale.sidebarPanel.workspaceBackup[key] : detail
      });
    } finally {
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    ["validate", "Request body exceeds limit of 32768 bytes", "32,768 bytes"],
    ["import", "Request body exceeds limit of 8388608 bytes", "8,388,608 bytes"],
    ["validate", "Request body exceeds limit of 9007199254740993 bytes", null],
    ["validate", "Limit on proxy 42 exceeded", null],
    ["validate", undefined, null]
  ] as const)("reports the workspace size limit without suggesting edits (%s, %s)", async (stage, detail, limit) => {
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    if (stage === "validate") {
      vi.mocked(validateWorkspaceRequest).mockImplementationOnce(actual.validateWorkspaceRequest);
    } else {
      vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockImplementationOnce(actual.importWorkspaceRequest);
    }
    const response = new Response(JSON.stringify({ error_code: "request_body_too_large", detail }), { status: 413 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response));
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    expect(await store.importWorkspace(buildWorkspaceBackupJson())).toBeNull();
    expect(importWorkspaceRequest).toHaveBeenCalledTimes(stage === "import" ? 1 : 0);
    expect(useProjectStore.getState()).toMatchObject({
      importingWorkspace: false, workspaceImportSubmitted: false, workspaceRetry: null,
      projectError: `The backup exceeds the import limit${limit ? ` (${limit})` : ""}. Keep the file unchanged and contact your administrator.`
    });
  });

  it("explains a signature rejection at workspace import and allows another file", async () => {
    const actual = await vi.importActual<typeof import("./lib/api")>("./lib/api");
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace)
      .mockResolvedValueOnce({ ...validatedWorkspace, signature_verified: true });
    vi.mocked(importWorkspaceRequest).mockImplementationOnce(actual.importWorkspaceRequest)
      .mockResolvedValueOnce(importedWorkspace);
    const response = new Response(JSON.stringify({ error_code: "workspace_signature_required" }), { status: 400 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response));
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const store = useProjectStore.getState();
      const raw = buildWorkspaceBackupJson();
      const rejection = "This server requires a signed backup. Choose a signed export.";
      await act(async () => { expect(await store.importWorkspace(raw)).toBeNull(); });
      expect(useProjectStore.getState()).toMatchObject({ projectError: rejection, workspaceRetry: null });
      expect(view.container.textContent).toContain(rejection);
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      const signed = JSON.stringify(buildWorkspaceBundle({ signed: true }));
      await act(async () => { expect(await store.importWorkspace(signed)).toContain("Validated signed workspace backup"); });
      expect(useProjectStore.getState().projectError).toBe("");
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(2);
      expect(vi.mocked(importWorkspaceRequest).mock.calls).toEqual([[raw], [signed]]);
      expect(view.container.textContent).not.toContain(rejection);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["missing response", null],
    ["rejected", { ...validatedWorkspace, status: "invalid" }],
    ["different schema", { ...validatedWorkspace, schema_version: 1 }],
    ["missing counts", { ...validatedWorkspace, counts: null }],
    ["different projects", { ...validatedWorkspace, counts: { ...validatedWorkspace.counts, projects: 0 } }],
    ["missing checksum", { ...validatedWorkspace, checksum_sha256: null }],
    ["different checksum", { ...validatedWorkspace, checksum_sha256: "c".repeat(64) }],
    ["unverified signature", validatedWorkspace],
    ["invalid signature flag", { ...validatedWorkspace, signature_verified: "false" }]
  ] as const)("stops workspace import after an inconsistent preflight (%s)", async (scenario, reply) => {
    const file = JSON.stringify(buildWorkspaceBundle({ signed: scenario === "unverified signature" }));
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(reply as Awaited<ReturnType<typeof validateWorkspaceRequest>>);
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    expect(await store.importWorkspace(file)).toBeNull();
    expect(validateWorkspaceRequest).toHaveBeenCalledWith(file);
    expect(importWorkspaceRequest).not.toHaveBeenCalled();
    expect(useProjectStore.getState().projectError).toContain("Backup validation could not be confirmed");
    expect(useProjectStore.getState().importingWorkspace).toBe(false);
  });

  it.each([
    [{}, "revision count unavailable"],
    [{ imported_project_revisions: 0 }, "0 revisions"]
  ] as const)("accepts a legacy empty workspace and reports the revision count from %j", async (revisions, expected) => {
    const raw = JSON.stringify({ schema_version: 1, projects: [], analysis_runs: [], export_events: [],
      generated_at: "2026-03-09T00:30:00Z" });
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce({
      status: "valid", schema_version: 1, checksum_sha256: "a".repeat(64),
      counts: { projects: 0, analysis_runs: 0, export_events: 0, project_revisions: 0 }
    });
    vi.mocked(importWorkspaceRequest).mockResolvedValueOnce({
      status: "imported", imported_projects: 0, imported_analysis_runs: 0, imported_export_events: 0, ...revisions
    });
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const message = await store.importWorkspace(raw);
    expect(message).toContain(`Imported workspace backup: 0 projects, 0 analysis runs, 0 export events, ${expected}.`);
    expect(importWorkspaceRequest).toHaveBeenCalledWith(raw);
  });

  it.each([2, 3])("checks the reported %i revisions when only one project has history", async reported => {
    const backup = buildWorkspaceBundle();
    const counts = { ...backup.integrity.counts, projects: 2, project_revisions: 2 };
    const raw = JSON.stringify({
      ...backup,
      projects: [...backup.projects, { ...backup.projects[0], id: "project-2", last_analysis_run_id: null }],
      project_revisions: [...backup.project_revisions, { ...backup.project_revisions[0], id: "rev-2" }],
      integrity: { ...backup.integrity, counts }
    });
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce({ ...validatedWorkspace, counts });
    vi.mocked(importWorkspaceRequest).mockResolvedValueOnce({
      ...importedWorkspace, imported_projects: 2, imported_project_revisions: reported
    });
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    const message = await store.importWorkspace(raw);
    if (reported === 3) {
      expect(message).toContain("3 revisions");
    } else {
      expect(message).toBeNull();
      expect(useProjectStore.getState().projectError).toContain("Import could not be confirmed");
    }
    expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
    expect(importWorkspaceRequest).toHaveBeenCalledWith(raw);
    expect(useProjectStore.getState().workspaceRetry).toBeNull();
  });

  it.each([
    { ...importedWorkspace, status: "failed" },
    { ...importedWorkspace, imported_analysis_runs: 2 },
    { ...importedWorkspace, imported_project_revisions: -1 },
    { ...importedWorkspace, imported_project_revisions: 2 },
    { ...importedWorkspace, imported_export_events: undefined },
    new SyntaxError("invalid response"),
    new ApiHttpError("Gateway error", 502)
  ])("warns about an unconfirmed workspace import without repeating it (%j)", async reply => {
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
    if (reply instanceof Error) vi.mocked(importWorkspaceRequest).mockRejectedValueOnce(reply);
    else vi.mocked(importWorkspaceRequest).mockResolvedValueOnce(reply as typeof importedWorkspace);
    const store = useProjectStore.getState();
    await store.loadBackendDiagnostics();
    expect(await store.importWorkspace(buildWorkspaceBackupJson())).toBeNull();
    expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
    expect(listProjectsRequest).toHaveBeenCalledTimes(1);
    expect(useProjectStore.getState().projectError).toContain("Import could not be confirmed");
    expect(useProjectStore.getState().importingWorkspace).toBe(false);
  });

  it("refreshes only demo cards after a guest workspace import", async () => {
    window.sessionStorage.removeItem("ab-test:admin");
    vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
    vi.mocked(importWorkspaceRequest).mockResolvedValueOnce(importedWorkspace);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      const input = view.container.querySelector<HTMLInputElement>('input[aria-label="Import workspace file"]')!;
      await changeFiles(input, [new File([buildWorkspaceBackupJson()], "backup.json")]);
      await flushEffects();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      expect(view.container.textContent).toContain("Imported workspace backup");
      expect(vi.mocked(listProjectsRequest).mock.calls.map(([options]) => options?.q)).toEqual(["Demo - ", "Demo - "]);
      expect(requestDiagnostics).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("resumes only the rate-limited workspace step once and preserves the original bytes", async () => {
    vi.useFakeTimers();
    try {
      const limited = new ApiHttpError("Too many requests", 429, 30);
      vi.mocked(validateWorkspaceRequest).mockRejectedValueOnce(limited).mockResolvedValueOnce(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockRejectedValueOnce(limited).mockResolvedValueOnce(importedWorkspace);
      const raw = buildWorkspaceBackupJson();
      const file = new File([raw], "backup.json");
      const read = vi.spyOn(file, "arrayBuffer").mockResolvedValueOnce(new TextEncoder().encode(raw).buffer);
      const store = useProjectStore.getState();
      await store.loadBackendDiagnostics();
      await store.importWorkspace(file);
      const check = useProjectStore.getState().workspaceRetry;
      expect(check?.fileName).toBe(file.name);
      expect(await check?.resume()).toBeNull();
      expect(await store.importWorkspace("another file")).toBeNull();
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(30_000);
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(1);
      await check?.resume();
      const write = useProjectStore.getState().workspaceRetry;
      expect(write).toBeTruthy();
      expect(await write?.resume()).toBeNull();
      vi.advanceTimersByTime(30_000);
      expect(await check?.resume()).toBeNull();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      const result = write?.resume();
      expect(await write?.resume()).toBeNull();
      expect(await result).toContain("Imported workspace backup: 1 project");
      expect(await write?.resume()).toBeNull();
      expect(useProjectStore.getState().workspaceRetry).toBeNull();
      expect(read).toHaveBeenCalledTimes(1);
      expect(vi.mocked(validateWorkspaceRequest).mock.calls).toEqual([[raw], [raw]]);
      expect(vi.mocked(importWorkspaceRequest).mock.calls).toEqual([[raw], [raw]]);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each(["write", "read-only", "session"] as const)(
    "holds a paused import through a pending diagnostics check and resumes only after confirmation (%s)", async access => {
      vi.mocked(validateWorkspaceRequest).mockResolvedValueOnce(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockRejectedValueOnce(new ApiHttpError("Rate limited", 429))
        .mockResolvedValueOnce(importedWorkspace);
      const store = useProjectStore.getState();
      await store.loadBackendDiagnostics();
      const raw = buildWorkspaceBackupJson();
      await store.importWorkspace(raw);
      const paused = useProjectStore.getState().workspaceRetry;
      expect(paused).toBeTruthy();
      const check = delayedReply(access === "read-only" ? buildReadonlyDiagnostics() : buildDiagnostics());
      vi.mocked(requestDiagnostics).mockImplementationOnce(check.respond);
      const checking = store.loadBackendDiagnostics();
      expect.soft(useProjectStore.getState().canMutateBackend).toBe(false);
      expect.soft(useProjectStore.getState().workspaceRetry).toBe(paused);
      expect(await paused?.resume()).toBeNull();
      if (access === "session") await store.clearRuntimeApiToken();
      check.release();
      await checking;
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      if (access === "write") {
        expect(await paused?.resume()).toContain("Imported workspace backup");
        expect(vi.mocked(importWorkspaceRequest).mock.calls).toEqual([[raw], [raw]]);
      } else {
        expect(await paused?.resume()).toBeNull();
        expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      }
      expect(useProjectStore.getState().workspaceRetry).toBeNull();
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(1);
    }
  );

  it.each(["cancel", "read-only", "session"] as const)(
    "invalidates a paused workspace import on %s even if write access returns", async reason => {
      vi.mocked(validateWorkspaceRequest).mockResolvedValue(validatedWorkspace);
      vi.mocked(importWorkspaceRequest).mockRejectedValueOnce(new ApiHttpError("Rate limited", 429))
        .mockResolvedValueOnce(importedWorkspace);
      const store = useProjectStore.getState();
      const raw = buildWorkspaceBackupJson();
      await store.loadBackendDiagnostics();
      await store.importWorkspace(raw);
      const paused = useProjectStore.getState().workspaceRetry;
      expect(paused).toBeTruthy();
      if (reason === "cancel") paused?.cancel();
      if (reason === "session") await store.clearRuntimeApiToken();
      if (reason === "read-only") {
        vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
        await store.loadBackendDiagnostics();
        await store.loadBackendDiagnostics();
      }
      expect(useProjectStore.getState().workspaceRetry).toBeNull();
      expect(await paused?.resume()).toBeNull();
      expect(importWorkspaceRequest).toHaveBeenCalledTimes(1);
      expect(await store.importWorkspace(raw)).toContain("Imported workspace backup");
      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(2);
    }
  );

  it("blocks workspace import when validation fails before SQLite writes begin", async () => {
    vi.mocked(validateWorkspaceRequest).mockRejectedValueOnce(
      new Error("Workspace validation failed (workspace_duplicate_project_id)")
    );

    const file = new File([JSON.stringify(buildWorkspaceBundle())], "workspace-backup.json", {
      type: "application/json"
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const input = view.container.parentElement?.querySelector('input[type="file"][aria-label="Import workspace file"]');
      if (!(input instanceof HTMLInputElement)) {
        throw new Error("Workspace import input was not rendered");
      }

      await changeFiles(input, [file]);
      await flushEffects();

      expect(validateWorkspaceRequest).toHaveBeenCalledTimes(1);
      expect(importWorkspaceRequest).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("Workspace validation failed (workspace_duplicate_project_id)");
    } finally {
      await view.unmount();
    }
  });

  it("compares the loaded project with another saved snapshot", async () => {
    const history = buildProjectHistory("p-1");
    history.analysis_total = 2;
    history.analysis_runs = [
      {
        ...history.analysis_runs[0],
        id: "run-older",
        created_at: "2026-03-07T11:15:00Z",
        summary: {
          ...history.analysis_runs[0].summary,
          total_sample_size: 260,
          estimated_duration_days: 11,
          warnings_count: 0
        }
      },
      history.analysis_runs[0]
    ];
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: "2026-03-07T12:30:00Z",
        last_analysis_run_id: "run-1",
        last_exported_at: null,
        has_analysis_snapshot: true,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      },
      {
        id: "p-2",
        project_name: "Pricing challenger",
        payload_schema_version: 1,
        last_analysis_at: "2026-03-07T13:00:00Z",
        last_analysis_run_id: "run-2",
        last_exported_at: null,
        has_analysis_snapshot: true,
        created_at: "2026-03-07T11:00:00Z",
        updated_at: "2026-03-07T11:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(history);
    vi.mocked(compareProjectsRequest).mockResolvedValueOnce(buildProjectComparison());

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();
      await click(findButton(view.container, "Open snapshot"));
      await flushEffects();

      await click(findButton(view.container, "Compare"));
      await flushEffects();

      expect(compareProjectsRequest).toHaveBeenCalledWith("p-1", "p-2", "run-older");
      expect(view.container.textContent).toContain("Viewing historical analysis");
      expect(view.container.textContent).toContain("Saved snapshot comparison");
      expect(view.container.textContent).toContain("Pricing challenger");
      expect(view.container.textContent).toContain("Candidate only: LONG_DURATION, LOW_TRAFFIC");
      expect(view.container.textContent).toContain("Assumptions overlap");
      expect(view.container.textContent).toContain("Recommendation highlights");
    } finally {
      await view.unmount();
    }
  });

  it("keeps a saved analysis snapshot open after revisions arrive and exports it without rerunning analysis", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: "2026-03-07T12:30:00Z",
        last_analysis_run_id: "run-1",
        last_exported_at: null,
        has_analysis_snapshot: true,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce(buildProjectHistory("p-1"))
      .mockResolvedValueOnce(buildProjectHistory("p-1"));
    let finishRevisions!: (revisions: ReturnType<typeof buildProjectRevisions>) => void;
    vi.mocked(loadProjectRevisionsRequest).mockReturnValueOnce(
      new Promise((resolve) => { finishRevisions = resolve; })
    );
    vi.mocked(exportReportRequest).mockResolvedValueOnce("# Historical Experiment Report");
    vi.mocked(recordProjectExportRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: "2026-03-07T13:00:00Z",
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();
      await click(findButton(view.container, "Open snapshot"));
      await flushEffects();
      expect(view.container.textContent).toContain("Viewing historical analysis");
      const snapshotStep = view.container.querySelector('[aria-current="step"]')?.getAttribute("data-step-index");
      const draftNameWhileRevisionsLoad = useDraftStore.getState().draft.project.project_name;
      await act(async () => { finishRevisions(buildProjectRevisions("p-1")); });

      expect(view.container.textContent).toContain("Viewing historical analysis");
      expect(snapshotStep).toBeDefined();
      expect(view.container.querySelector('[aria-current="step"]')?.getAttribute("data-step-index")).toBe(snapshotStep);
      expect(draftNameWhileRevisionsLoad).toBe("Loaded experiment");
      await click(findButton(view.container, "Export Markdown"));
      await flushEffects();

      expect(exportReportRequest).toHaveBeenCalledWith(
        buildProjectHistory("p-1").analysis_runs[0].analysis.report,
        "markdown"
      );
      expect(recordProjectExportRequest).toHaveBeenCalledWith("p-1", "markdown", "run-1");
      expect(view.container.textContent).toContain("Viewing historical analysis");
    } finally {
      await view.unmount();
    }
  });

  it("shows backend health errors when the API is unavailable", async () => {
    vi.mocked(requestHealth).mockRejectedValueOnce(new Error("fetch failed"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      expect(view.container.textContent).toContain("Backend status");
      expect(view.container.textContent).toContain("API unavailable. fetch failed");
    } finally {
      await view.unmount();
    }
  });

  it("shows backend diagnostics errors when the diagnostics endpoint is unavailable", async () => {
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("diagnostics failed"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await openSystemTab(view);

      expect(view.container.textContent).toContain("Runtime diagnostics");
      expect(view.container.textContent).toContain("Diagnostics unavailable. diagnostics failed");
    } finally {
      await view.unmount();
    }
  });

  it("restores an unsaved browser draft on startup", async () => {
    const restored = buildLoadedPayload();
    restored.project.project_name = "Browser draft";

    window.localStorage.setItem(
      browserDraftStorageKey,
      JSON.stringify(buildDraftTransferFile(restored))
    );

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Restored unsaved browser draft.");
      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(projectNameInput.value).toBe("Browser draft");
    } finally {
      await view.unmount();
    }
  });

  it("deletes a saved project from the sidebar and keeps the current form as draft after inline confirmation", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(archiveProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      archived: true,
      archived_at: "2026-03-07T10:30:00Z"
    });

    vi.useFakeTimers();
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      const archive = findButtonByAriaLabel(view.container, "Archive Stored checkout test");
      await click(archive);
      await flushEffects();

      expect(archive.textContent).toBe("Sure? (3)");
      expect(archive.getAttribute("aria-label")).toBe("Sure? (3) — Archive Stored checkout test");
      expect(archiveProjectRequest).not.toHaveBeenCalled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });

      await click(archive);
      await flushEffects();

      expect(archiveProjectRequest).toHaveBeenCalledWith("p-1");
      expect(view.container.textContent).toContain("Project Stored checkout test archived. Current form remains as a new local draft.");
      expect(view.container.textContent).not.toContain("Project id: p-1");
      expect(view.container.textContent).toContain("Archived projects");
      expect(view.container.textContent).toContain("Restore");
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("cancels archive confirmation after the countdown expires", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);

    vi.useFakeTimers();
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const archive = findButtonByAriaLabel(view.container, "Archive Stored checkout test");
      await click(archive);
      await flushEffects();

      expect(archive.textContent).toBe("Sure? (3)");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(3100);
      });
      await flushEffects();

      expect(archiveProjectRequest).not.toHaveBeenCalled();
      expect(findButtonByAriaLabel(view.container, "Archive Stored checkout test").textContent).toContain("Archive");
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("restores an archived project back into the active saved list", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        archived_at: "2026-03-07T10:30:00Z",
        is_archived: true,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:30:00Z"
      }
    ]);
    vi.mocked(restoreProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      archived_at: null,
      is_archived: false,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:35:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Archived projects");
      await click(findButton(view.container, "Restore"));
      await flushEffects();

      expect(restoreProjectRequest).toHaveBeenCalledWith("p-1");
      expect(view.container.textContent).toContain("Project Stored checkout test restored from archive.");
      expect(view.container.textContent).toContain("Saved projects");
    } finally {
      await view.unmount();
    }
  });

  it("permanently deletes a saved project from the sidebar", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(deleteProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      deleted: true
    });

    vi.useFakeTimers();
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const remove = findButtonByAriaLabel(view.container, "Delete Stored checkout test");
      await click(remove);
      await flushEffects();

      expect(remove.textContent).toBe("Sure? (3)");
      expect(remove.getAttribute("aria-label")).toBe("Sure? (3) — Delete Stored checkout test");
      expect(deleteProjectRequest).not.toHaveBeenCalled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });

      await click(remove);
      await flushEffects();

      expect(deleteProjectRequest).toHaveBeenCalledWith("p-1");
      expect(view.container.textContent).toContain("Project Stored checkout test deleted permanently.");
      expect(view.container.querySelector('button[aria-label="Delete Stored checkout test"]')).toBeNull();
      expect(view.container.querySelector('button[aria-label="Archive Stored checkout test"]')).toBeNull();
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("autosaves form changes into browser local storage", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      await changeValue(projectNameInput, "Autosaved checkout");
      await flushEffects();

      const stored = window.localStorage.getItem(browserDraftStorageKey);
      expect(stored).toBeTruthy();
      expect(stored).toContain("Autosaved checkout");
    } finally {
      await view.unmount();
    }
  });

  it("surfaces localStorage persistence failures instead of swallowing them silently", async () => {
    const quotaError = new Error("Quota exceeded");
    quotaError.name = "QuotaExceededError";
    const setItemSpy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw quotaError;
      });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      await changeValue(projectNameInput, "Quota warning");
      await flushEffects();

      expect(setItemSpy).toHaveBeenCalled();
      expect(useDraftStore.getState().draftStorageMessage).toBe("Storage full - draft not saved. Clear old data or use Export.");
      expect(view.container.textContent).not.toContain("Storage full - draft not saved.");
      expect(Array.from(view.container.querySelectorAll('[role="alert"]')).some(
        (alert) => alert.textContent?.includes("Draft not saved - browser storage full")
          && alert.textContent.includes("Export draft JSON")
      )).toBe(true);
    } finally {
      setItemSpy.mockRestore();
      await view.unmount();
    }
  });

  it("clears a localStorage warning after a later successful autosave", async () => {
    const quotaError = new Error("Quota exceeded");
    quotaError.name = "QuotaExceededError";
    const setItem = Storage.prototype.setItem;
    const setItemSpy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(function (this: Storage, key, value) {
        if (key === browserDraftStorageKey && value.includes("First failing save")) {
          throw quotaError;
        }
        setItem.call(this, key, value);
      });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      await changeValue(projectNameInput, "First failing save");
      await flushEffects();

      expect(localStorage.getItem(browserDraftStorageKey)).toBeNull();
      expect(view.container.textContent).toContain("Draft not saved - browser storage full");

      await changeValue(projectNameInput, "Second successful save");
      await flushEffects();

      expect(localStorage.getItem(browserDraftStorageKey)).toContain("Second successful save");
      expect(view.container.textContent).not.toContain("Draft not saved - browser storage full");
    } finally {
      setItemSpy.mockRestore();
      await view.unmount();
    }
  });

  it("keeps generic storage error details for non-quota localStorage failures", async () => {
    const setItemSpy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new Error("Storage backend unavailable");
      });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await startNewExperiment(view);

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      await changeValue(projectNameInput, "Generic storage warning");
      await flushEffects();

      expect(useDraftStore.getState().draftStorageMessage).toContain(
        "Browser draft could not be saved locally: Storage backend unavailable"
      );
      expect(view.container.textContent).not.toContain("Storage backend unavailable");
      expect(view.container.textContent).toContain("Could not save the draft");
      expect(view.container.textContent).toContain("Export draft JSON");
    } finally {
      setItemSpy.mockRestore();
      await view.unmount();
    }
  });

  it("updates the sidebar immediately after saving without reloading the project list", async () => {
    vi.mocked(saveProjectRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      payload: buildApiPayload(cloneInitialState())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      await click(findButton(view.container, "Save project"));
      await flushEffects();

      expect(saveProjectRequest).toHaveBeenCalledTimes(1);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
      expect(view.container.textContent).toContain("Project saved locally with id p-new.");
      expect(view.container.textContent).toContain("Checkout redesign");
      expect(view.container.textContent).toContain("Project id: p-new");
    } finally {
      await view.unmount();
    }
  });

  it("shows a save toast and auto-dismisses it after a successful save", async () => {
    vi.mocked(saveProjectRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      payload: buildApiPayload(cloneInitialState())
    });

    vi.useFakeTimers();
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      await click(findButton(view.container, "Save project"));
      await flushEffects();

      expect(Array.from(view.container.querySelectorAll('[role="alert"]')).some(
        (alert) => alert.textContent?.includes("Project saved") ?? false
      )).toBe(true);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      await flushEffects();

      expect(Array.from(view.container.querySelectorAll('[role="alert"]')).some(
        (alert) => alert.textContent?.includes("Project saved") ?? false
      )).toBe(false);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("keeps optional expected uplift empty instead of coercing it to zero", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 3; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      const expectedUpliftInput = view.container.querySelector("#metrics-expected_uplift_pct");
      if (!(expectedUpliftInput instanceof HTMLInputElement)) {
        throw new Error("Expected uplift input was not rendered");
      }

      await changeValue(expectedUpliftInput, "");
      await flushEffects();

      expect(expectedUpliftInput.value).toBe("");
      expect(window.localStorage.getItem(browserDraftStorageKey)).toContain('"expected_uplift_pct":null');
    } finally {
      await view.unmount();
    }
  });

  it("renders focusable tooltip guidance for setup and metric inputs", async () => {
    const tooltipTriggerSelector = 'button[type="button"]';
    const setupSection = sections.find((section) => section.section === "setup");
    const metricsSection = sections.find((section) => section.section === "metrics");
    const constraintsSection = sections.find((section) => section.section === "constraints");
    if (!setupSection || !metricsSection || !constraintsSection) {
      throw new Error("Wizard sections were not configured");
    }

    const form = cloneInitialState();
    const view = await renderIntoDocument(
      <WizardDraftStep
        current={setupSection}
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
        onUpdateSection={() => {}}
        onBack={() => {}}
        onNext={() => {}}
        onSave={() => {}}
        onStartNew={() => {}}
        onOpenTemplateGallery={() => {}}
        onImportDraft={() => {}}
        onExportDraft={() => {}}
      />
    );
    try {
      await flushEffects();

      for (const fieldId of [
        "setup-traffic_split",
        "setup-expected_daily_traffic",
        "setup-audience_share_in_test",
        "setup-variants_count"
      ]) {
        const label = view.container.querySelector(`label[for="${fieldId}"]`);
        if (!(label instanceof HTMLLabelElement)) {
          throw new Error(`Label was not rendered for ${fieldId}`);
        }

        expect(label.querySelector(tooltipTriggerSelector)).not.toBeNull();
      }

      await view.rerender(
        <WizardDraftStep
          current={metricsSection}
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
          onUpdateSection={() => {}}
          onBack={() => {}}
          onNext={() => {}}
          onSave={() => {}}
          onStartNew={() => {}}
          onOpenTemplateGallery={() => {}}
          onImportDraft={() => {}}
          onExportDraft={() => {}}
        />
      );
      await flushEffects();

      for (const fieldId of [
        "metrics-baseline_value",
        "metrics-expected_uplift_pct",
        "metrics-mde_pct"
      ]) {
        const label = view.container.querySelector(`label[for="${fieldId}"]`);
        if (!(label instanceof HTMLLabelElement)) {
          throw new Error(`Label was not rendered for ${fieldId}`);
        }

        expect(label.querySelector(tooltipTriggerSelector)).not.toBeNull();
      }

      await view.rerender(
        <WizardDraftStep
          current={constraintsSection}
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
          onUpdateSection={() => {}}
          onBack={() => {}}
          onNext={() => {}}
          onSave={() => {}}
          onStartNew={() => {}}
          onOpenTemplateGallery={() => {}}
          onImportDraft={() => {}}
          onExportDraft={() => {}}
        />
      );
      await flushEffects();

      for (const fieldId of ["metrics-alpha", "metrics-power"]) {
        const label = view.container.querySelector(`label[for="${fieldId}"]`);
        if (!(label instanceof HTMLLabelElement)) {
          throw new Error(`Label was not rendered for ${fieldId}`);
        }

        expect(label.querySelector(tooltipTriggerSelector)).not.toBeNull();
      }

      await view.rerender(
        <WizardDraftStep
          current={metricsSection}
          form={{
            ...form,
            metrics: {
              ...form.metrics,
              metric_type: "continuous"
            }
          }}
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
          onUpdateSection={() => {}}
          onBack={() => {}}
          onNext={() => {}}
          onSave={() => {}}
          onStartNew={() => {}}
          onOpenTemplateGallery={() => {}}
          onImportDraft={() => {}}
          onExportDraft={() => {}}
        />
      );
      await flushEffects();

      const stdDevLabel = view.container.querySelector('label[for="metrics-std_dev"]');
      if (!(stdDevLabel instanceof HTMLLabelElement)) {
        throw new Error("Std dev label was not rendered");
      }

      const baselineLabel = view.container.querySelector('label[for="metrics-baseline_value"]');
      if (!(baselineLabel instanceof HTMLLabelElement)) {
        throw new Error("Baseline value label was not rendered");
      }

      const baselineTrigger = baselineLabel.querySelector(tooltipTriggerSelector);
      if (!(baselineTrigger instanceof HTMLElement)) {
        throw new Error("Baseline tooltip trigger was not rendered");
      }

      expect(stdDevLabel.querySelector(tooltipTriggerSelector)).not.toBeNull();

      await act(async () => {
        baselineTrigger.focus();
      });
      await flushEffects();

      const tooltip = document.body.querySelector('[role="tooltip"]');
      expect(tooltip?.textContent).toContain("0.042 for 4.2%");

      await act(async () => {
        baselineTrigger.blur();
      });
      await flushEffects();

      expect(document.body.querySelector('[role="tooltip"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["valid", "malformed", "unreadable"])("ignores a late %s draft file after a manual edit", async (kind) => {
    const text = kind === "valid" ? JSON.stringify(buildDraftTransferFile(buildLoadedPayload())) : "{broken";
    const file = new File([text], `slow-${kind}-draft.json`, { type: "application/json" });
    let finish!: () => void;
    const reading = new Promise<void>(resolve => { finish = resolve; });
    file.arrayBuffer = async () => {
      await reading;
      if (kind === "unreadable") throw new DOMException("File unavailable", "NotReadableError");
      return new TextEncoder().encode(text).buffer;
    };
    const view = await renderIntoDocument(<App />);
    try {
      await startNewExperiment(view);
      const input = view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!;
      await changeFiles(input, [file]);
      expect(findButton(view.container, "Importing...").disabled).toBe(true);
      const name = view.container.querySelector<HTMLInputElement>("#project-project_name")!;
      await changeValue(name, "Edited during import");
      await act(async () => finish());
      expect(name.value).toBe("Edited during import");
      expect(localStorage.getItem(browserDraftStorageKey)).toContain("Edited during import");
      expect(view.container.textContent).not.toContain(file.name);
      expect(useAnalysisStore.getState().analysisError).toBeFalsy();
      expect(findButton(view.container, "Import draft JSON").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["{broken", "Draft JSON is invalid.", ruLocale.wizardDraft.validation.invalidDraftJson],
    ["{}", "Imported JSON does not match the experiment payload format.", ruLocale.wizardDraft.validation.invalidDraftFormat]
  ])("translates a draft import error in place for %s", async (text, english, russian) => {
    const file = new File([text], "invalid.json", { type: "application/json" });
    const read = vi.spyOn(file, "arrayBuffer");
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await startNewExperiment(view);
      const draft = useDraftStore.getState().draft;
      await changeFiles(view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!, [file]);
      const alerts = () => view.container.querySelectorAll('[role="alert"][data-type="error"]');
      const alert = alerts()[0];
      const inline = view.container.querySelector(".error");
      expect(alert?.textContent).toContain(english);
      expect(inline?.textContent).toBe(english);

      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(alerts()).toHaveLength(1);
      expect(alerts()[0]).toBe(alert);
      expect(alert.textContent).toContain(russian);
      expect(inline?.textContent).toBe(russian);
      expect(view.container.textContent).not.toContain(english);

      await click(alert.querySelector("button")!);
      await act(async () => { await i18n.changeLanguage("en"); });
      expect(alerts()).toHaveLength(0);
      expect(inline?.textContent).toBe(english);
      expect(read).toHaveBeenCalledTimes(1);
      expect(useDraftStore.getState().draft).toBe(draft);
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it("keeps the saved draft when an uploaded project name contains malformed UTF-8", async () => {
    const imported = buildLoadedPayload();
    imported.project.project_name = "Invalid name";
    const [start, end] = JSON.stringify(buildDraftTransferFile(imported)).split("Invalid name");
    const file = new File([start, new Uint8Array([0xff]), end], "damaged-draft.json");
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await startNewExperiment(view);
      await changeValue(view.container.querySelector<HTMLInputElement>("#project-project_name")!, "My draft");
      const before = localStorage.getItem(browserDraftStorageKey);
      expect(before).toContain("My draft");
      const draft = useDraftStore.getState().draft;
      await changeFiles(view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!, [file]);
      expect(useAnalysisStore.getState().analysisError).toBe("Choose a draft file saved in UTF-8. Your current draft is unchanged.");
      expect(findButton(view.container, "Import draft JSON").disabled).toBe(false);
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.querySelector(".error")?.textContent).toBe(ruLocale.wizardPanel.errors.invalidDraftEncoding);
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(localStorage.getItem(browserDraftStorageKey)).toBe(before);
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("shows a localized error without the file system exception when reading a draft fails", async () => {
    const file = new File([], "unreadable.json");
    file.arrayBuffer = async () => { throw new Error("Internal file path"); };
    const read = vi.spyOn(file, "arrayBuffer");
    i18n.addResourceBundle("ru", "common", ruLocale);
    const view = await renderIntoDocument(<App />);
    try {
      await startNewExperiment(view);
      const input = view.container.querySelector<HTMLInputElement>("#global-draft-import-input")!;
      const draft = useDraftStore.getState().draft;
      await changeFiles(input, [file]);
      expect(useAnalysisStore.getState().analysisError).toBe("Unexpected draft import error");
      expect(view.container.textContent).not.toContain("Internal file path");
      expect(useDraftStore.getState().draft).toBe(draft);
      expect(findButton(view.container, "Import draft JSON").disabled).toBe(false);
      const alert = view.container.querySelector('[role="alert"][data-type="error"]');
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(alert?.textContent).toContain(ruLocale.wizardPanel.errors.unexpectedDraftImport);
      expect(view.container.textContent).not.toContain("Internal file path");
      expect(read).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it("imports a draft json file and translates its success notification in place", async () => {
    const imported = buildLoadedPayload();
    imported.project.project_name = "Imported checkout";
    imported.setup.traffic_split = "30,70";

    const file = new File(
      [
        "\uFEFF" + JSON.stringify(buildDraftTransferFile(imported))
      ],
      "imported-draft.json",
      { type: "application/json" }
    );
    const read = vi.spyOn(file, "arrayBuffer");
    i18n.addResourceBundle("ru", "common", ruLocale);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const input = view.container.parentElement?.querySelector('input[type="file"][aria-label="Import draft file"]');
      if (!(input instanceof HTMLInputElement)) {
        throw new Error("Draft import input was not rendered");
      }

      await changeFiles(input, [file]);
      await flushEffects();

      const english = `Imported draft from ${file.name}. Save it to create a new local project record.`;
      const toasts = () => view.container.querySelectorAll('[role="status"][data-type="success"]');
      const toast = toasts()[0];
      expect(toast?.textContent).toContain(english);
      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      expect(projectNameInput.value).toBe("Imported checkout");
      expect(view.container.textContent).toContain("Working on a new draft");
      expect(view.container.textContent).not.toContain("Project id:");

      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(toast.textContent).toContain(`Черновик импортирован из ${file.name}.`);
      expect(toasts()).toHaveLength(1);
      expect(toasts()[0]).toBe(toast);
      expect(view.container.textContent).not.toContain(english);
      expect(read).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      useAnalysisStore.getState().clearFeedback();
      await i18n.changeLanguage("en");
    }
  });

  it("reaches the review step and renders the full deterministic report after analysis", async () => {
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      expect(view.container.textContent).toContain("Review inputs");
      expect(view.container.textContent).toContain("Legal / ethics constraints: none");
      expect(view.container.textContent).toContain("Deadline pressure: Medium");
      expect(view.container.textContent).toContain("Payment error rate");

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();

      expect(requestAnalysis).toHaveBeenCalledTimes(1);
      expect(view.container.textContent).toContain("Analysis completed.");
      expect(view.container.textContent).toContain("Deterministic summary");
      expect(view.container.textContent).toContain("Variant and rollout structure");
      expect(view.container.textContent).toContain("new checkout");
      expect(view.container.textContent).toContain("Primary, secondary, and guardrail coverage");
      expect(view.container.textContent).toContain("payment_error_rate");
      expect(view.container.textContent).toContain("Guardrail metrics");
      expect(view.container.textContent).toContain("Payment error rate");
      expect(view.container.textContent).toContain("0.321 pp");
      expect(view.container.textContent).toContain("Statistical and operational considerations");
      expect(view.container.textContent).toContain("legacy event logging");
      expect(view.container.textContent).toContain("During test");
      expect(view.container.textContent).toContain("Watch SRM");
      expect(view.container.textContent).toContain("After test");
      expect(view.container.textContent).toContain("Segment the result");
    } finally {
      await view.unmount();
    }
  });

  it("shows a results skeleton while analysis is running", async () => {
    let resolveAnalysis: ((value: AnalysisResponse) => void) | undefined;
    const analysisPromise = new Promise<AnalysisResponse>((resolve) => {
      resolveAnalysis = resolve;
    });

    vi.mocked(requestAnalysis).mockReturnValueOnce(analysisPromise);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();

      expect(view.container.querySelector(".results-skeleton")).not.toBeNull();
      expect(view.container.textContent).not.toContain("No analysis yet.");

      resolveAnalysis?.(buildAnalysisResult());
      await flushEffects();
      await flushEffects();

      expect(view.container.querySelector(".results-skeleton")).toBeNull();
      expect(view.container.textContent).toContain("Deterministic summary");
    } finally {
      await view.unmount();
    }
  });

  it.each(["result", "error"])("discards a late analysis %s after editing the draft", async (completion) => {
    let resolveAnalysis!: (result: AnalysisResponse) => void;
    let rejectAnalysis!: (error: Error) => void;
    vi.mocked(requestAnalysis).mockReturnValueOnce(new Promise((resolve, reject) => {
      resolveAnalysis = resolve;
      rejectAnalysis = reject;
    }));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);
      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true }));
      });
      expect(requestAnalysis).toHaveBeenCalledTimes(1);
      const signal = vi.mocked(requestAnalysis).mock.calls[0][1]?.signal;
      expect(useAnalysisStore.getState().isAnalyzing).toBe(true);

      const projectName = view.container.querySelector<HTMLInputElement>("#project-project_name");
      if (!projectName) throw new Error("Project name input was not rendered");
      await changeValue(projectName, "Updated checkout");
      const busyAfterEdit = useAnalysisStore.getState().isAnalyzing;

      await act(async () => {
        if (completion === "result") {
          resolveAnalysis(buildAnalysisResult());
        } else {
          rejectAnalysis(new Error("Analysis for the old draft failed"));
        }
      });

      expect(useAnalysisStore.getState().analysisResult).toBeNull();
      expect(useAnalysisStore.getState().analysisError).toBe("");
      expect(recordProjectAnalysisRequest).not.toHaveBeenCalled();
      expect(busyAfterEdit).toBe(false);
      expect(signal?.aborted).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it.each(["guest offline", "guest upgraded", "writer unconfirmed", "writer replaced", "writer downgraded", "writer rechecked"])(
    "keeps a delayed analysis visible and only saves it under the original write session (%s)",
    async scenario => {
      const saved = {
        id: "p-1", project_name: "Stored checkout test", payload_schema_version: 1,
        created_at: "2026-03-07T10:00:00Z", updated_at: "2026-03-07T10:00:00Z",
        payload: buildApiPayload(buildLoadedPayload())
      };
      const analysis = buildAnalysisResult();
      let release!: (value: AnalysisResponse) => void;
      if (scenario.startsWith("guest")) vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
      vi.mocked(listProjectsRequest).mockResolvedValue([saved]);
      vi.mocked(loadProjectRequest).mockResolvedValueOnce(saved);
      vi.mocked(requestAnalysis).mockReturnValueOnce(new Promise(resolve => { release = resolve; }));
      vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
        ...saved, last_analysis_run_id: "run-1", has_analysis_snapshot: true
      });
      const view = await renderIntoDocument(<App />);
      try {
        await flushEffects();
        await click(findButton(view.container, saved.project_name));
        await flushEffects();
        const project = useProjectStore.getState;
        const draft = useDraftStore.getState().draft;
        expect(project().hasUnsavedChanges).toBe(false);
        await act(async () => {
          window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true }));
        });
        expect(requestAnalysis).toHaveBeenCalledTimes(1);
        await act(async () => {
          if (scenario === "guest offline") {
            vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Offline"));
            await project().loadBackendHealth();
          } else if (scenario === "writer replaced") {
            project().updateApiTokenDraft("replacement");
            await project().saveRuntimeApiToken();
          } else {
            if (scenario === "writer unconfirmed") vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Unavailable"));
            if (scenario === "writer downgraded") vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildReadonlyDiagnostics());
            await project().loadBackendDiagnostics();
          }
        });
        const historyReads = vi.mocked(loadProjectHistoryRequest).mock.calls.length;
        await act(async () => { release(analysis); });
        await flushEffects();
        const recorded = scenario === "writer rechecked";
        expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(recorded ? 1 : 0);
        expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(historyReads + (recorded ? 1 : 0));
        expect(saveProjectRequest).not.toHaveBeenCalled();
        expect(useDraftStore.getState().draft).toBe(draft);
        expect(useAnalysisStore.getState().analysisResult).toBe(analysis);
        expect(useAnalysisStore.getState().resultsProjectId).toBe(recorded ? saved.id : null);
        expect(useAnalysisStore.getState().resultsAnalysisRunId).toBe(recorded ? "run-1" : null);
        expect(view.container.textContent).toContain("Deterministic summary");
        expect(project().projectError).toBe("");
      } finally {
        release(analysis);
        await view.unmount();
      }
    }
  );

  it("records an analysis snapshot for a saved project that is in sync", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce({
        project_id: "p-1",
        analysis_total: 0,
        analysis_limit: 3,
        analysis_offset: 0,
        export_total: 0,
        export_limit: 3,
        export_offset: 0,
        analysis_runs: [],
        export_events: []
      })
      .mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();

      expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(1);
      expect(recordProjectAnalysisRequest).toHaveBeenCalledWith("p-1", expect.any(Object));
      expect(loadProjectHistoryRequest).toHaveBeenCalledWith("p-1", { analysisLimit: 3, exportLimit: 3 });
      expect(view.container.textContent).toContain("Analysis completed and the latest snapshot was recorded for this saved project.");
      expect(view.container.textContent).toContain("Snapshot stored: Yes");
    } finally {
      await view.unmount();
    }
  });

  it.each(["analysis", "snapshot"])("keeps the newly opened project when the previous %s request finishes", async (stage) => {
    const records = ["First checkout", "Second checkout"].map((name, index) => {
      const payload = buildLoadedPayload();
      payload.project.project_name = name;
      return {
        id: `p-${index + 1}`,
        project_name: name,
        payload_schema_version: 1,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z",
        payload: buildApiPayload(payload)
      };
    });
    const [firstProject, secondProject] = records;
    const analysis = buildAnalysisResult();
    const snapshot = { ...firstProject, last_analysis_run_id: "run-1", has_analysis_snapshot: true };
    let finishAnalysis!: (result: AnalysisResponse) => void;
    let finishSnapshot!: (result: typeof snapshot) => void;
    vi.mocked(listProjectsRequest).mockResolvedValueOnce(records);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(firstProject).mockResolvedValueOnce(secondProject);
    if (stage === "analysis") {
      vi.mocked(requestAnalysis).mockReturnValueOnce(new Promise((resolve) => { finishAnalysis = resolve; }));
    } else {
      vi.mocked(requestAnalysis).mockResolvedValueOnce(analysis);
      vi.mocked(recordProjectAnalysisRequest).mockReturnValueOnce(new Promise((resolve) => { finishSnapshot = resolve; }));
    }

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "First checkout"));
      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }
      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      expect(requestAnalysis).toHaveBeenCalledTimes(1);
      const snapshotCount = stage === "snapshot" ? 1 : 0;
      expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(snapshotCount);

      await click(findButton(view.container, "Second checkout"));
      await flushEffects();
      await act(async () => {
        if (stage === "analysis") {
          finishAnalysis(analysis);
        } else {
          finishSnapshot(snapshot);
        }
      });

      expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(snapshotCount);
      expect(view.container.textContent).toContain("Project id: p-2");
      expect(view.container.querySelector<HTMLInputElement>("#project-project_name")?.value).toBe("Second checkout");
      expect(view.container.textContent).not.toContain("Deterministic summary");
      expect(useAnalysisStore.getState().statusMessage).toBe("Loaded project Second checkout into the wizard.");
      expect(useAnalysisStore.getState().resultsProjectId).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("records analysis history after saving a draft that was analyzed before persistence", async () => {
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(saveProjectRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      payload: buildApiPayload(cloneInitialState())
    });
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      payload: buildApiPayload(cloneInitialState())
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory("p-new"));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      await click(findButton(view.container, "Save project"));
      await flushEffects();

      expect(saveProjectRequest).toHaveBeenCalledTimes(1);
      expect(recordProjectAnalysisRequest).toHaveBeenCalledWith("p-new", expect.any(Object));
      expect(useAnalysisStore.getState().resultsAnalysisRunId).toBe("run-1");
      expect(view.container.textContent).toContain("Latest analysis snapshot was recorded for this saved project.");
      expect(view.container.textContent).toContain("Project id: p-new");
    } finally {
      await view.unmount();
    }
  });

  it.each(["editing the draft", "rerunning analysis"])("preserves the current analysis association after %s during a save", async (change) => {
    const originalAnalysis = buildAnalysisResult();
    const nextAnalysis = buildAnalysisResult();
    nextAnalysis.report.executive_summary = "Second analysis summary";
    vi.mocked(requestAnalysis).mockResolvedValueOnce(originalAnalysis).mockResolvedValueOnce(nextAnalysis);

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);
      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true }));
      });
      expect(useAnalysisStore.getState().analysisResult).toBe(originalAnalysis);

      const { draft } = useDraftStore.getState();
      const projectRecord = {
        id: "p-new",
        project_name: draft.project.project_name,
        payload_schema_version: 1,
        created_at: "2026-03-07T12:00:00Z",
        updated_at: "2026-03-07T12:00:00Z",
        payload: buildApiPayload(draft)
      };
      const originalSnapshot = { ...projectRecord, last_analysis_run_id: "run-1", has_analysis_snapshot: true };
      let finishSaveSnapshot!: (result: typeof originalSnapshot) => void;
      vi.mocked(saveProjectRequest).mockResolvedValueOnce(projectRecord);
      vi.mocked(recordProjectAnalysisRequest)
        .mockReturnValueOnce(new Promise((resolve) => { finishSaveSnapshot = resolve; }))
        .mockResolvedValueOnce({ ...originalSnapshot, last_analysis_run_id: "run-2" });

      await click(findButton(view.container, "Save project"));
      await flushEffects();
      expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(1);

      const rerunsAnalysis = change === "rerunning analysis";
      if (rerunsAnalysis) {
        await click(findButton(view.container, "Run analysis"));
        await flushEffects();
        expect(view.container.textContent).toContain("Second analysis summary");
        expect(useAnalysisStore.getState().resultsAnalysisRunId).toBe("run-2");
      } else {
        await click(findButton(view.container, "1. Project"));
        const projectName = view.container.querySelector<HTMLInputElement>("#project-project_name");
        if (!projectName) throw new Error("Project name input was not rendered");
        await changeValue(projectName, "Edited during save");
        expect(useAnalysisStore.getState().analysisResult).toBeNull();
      }

      await act(async () => finishSaveSnapshot(originalSnapshot));

      expect(useAnalysisStore.getState().resultsAnalysisRunId).toBe(rerunsAnalysis ? "run-2" : null);
      expect(useAnalysisStore.getState().analysisResult).toBe(rerunsAnalysis ? nextAnalysis : null);
    } finally {
      await view.unmount();
    }
  });

  it("links export metadata to the latest saved analysis run", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        payload_schema_version: 1,
        last_analysis_at: null,
        last_analysis_run_id: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce({
        project_id: "p-1",
        analysis_total: 0,
        analysis_limit: 3,
        analysis_offset: 0,
        export_total: 0,
        export_limit: 3,
        export_offset: 0,
        analysis_runs: [],
        export_events: []
      })
      .mockResolvedValueOnce(buildProjectHistory("p-1"))
      .mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(exportReportRequest).mockResolvedValueOnce("# Experiment Report");
    vi.mocked(recordProjectExportRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: "2026-03-07T12:45:00Z",
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      await click(findButton(view.container, "Export Markdown"));
      await flushEffects();

      expect(recordProjectExportRequest).toHaveBeenCalledWith("p-1", "markdown", "run-1");
      expect(view.container.textContent).toContain("updated project export metadata");
    } finally {
      await view.unmount();
    }
  });

  it("exports a saved analysis snapshot as PDF", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 12,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_analysis_run_id: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce({
        project_id: "p-1",
        analysis_total: 0,
        analysis_limit: 3,
        analysis_offset: 0,
        export_total: 0,
        export_limit: 3,
        export_offset: 0,
        analysis_runs: [],
        export_events: []
      })
      .mockResolvedValueOnce(buildProjectHistory("p-1"))
      .mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(downloadProjectReportPdfRequest).mockResolvedValueOnce({
      blob: new Blob(["pdf"], { type: "application/pdf" }),
      filename: "stored-checkout-test-report.pdf"
    });
    vi.mocked(recordProjectExportRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: "2026-03-07T12:45:00Z",
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      await click(findButton(view.container, "Export PDF"));
      await flushEffects();

      expect(downloadProjectReportPdfRequest).toHaveBeenCalledWith("p-1", "run-1");
      expect(recordProjectExportRequest).toHaveBeenCalledWith("p-1", "pdf", "run-1");
      expect(view.container.textContent).toContain("Exported report as PDF and updated project export metadata.");
    } finally {
      await view.unmount();
    }
  });

  it("exports saved project data as CSV and XLSX from the unified export control", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 12,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_analysis_run_id: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce({
        project_id: "p-1",
        analysis_total: 0,
        analysis_limit: 3,
        analysis_offset: 0,
        export_total: 0,
        export_limit: 3,
        export_offset: 0,
        analysis_runs: [],
        export_events: []
      })
      .mockResolvedValueOnce(buildProjectHistory("p-1"));
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-1",
      project_name: "Stored checkout test",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T10:00:00Z",
      updated_at: "2026-03-07T10:00:00Z",
      payload: buildApiPayload(buildLoadedPayload())
    });
    vi.mocked(downloadProjectReportDataRequest)
      .mockResolvedValueOnce({
        blob: new Blob(["csv"], { type: "text/csv" }),
        filename: "stored-checkout-test-report.csv"
      })
      .mockResolvedValueOnce({
        blob: new Blob(["xlsx"], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
        filename: "stored-checkout-test-report.xlsx"
      });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await click(findButton(view.container, "Stored checkout test"));
      await flushEffects();

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();
      await click(findButton(view.container, "Export"));
      await flushEffects();
      await click(findButton(view.container, "CSV Data"));
      await flushEffects();
      await click(findButton(view.container, "Excel Workbook"));
      await flushEffects();

      expect(downloadProjectReportDataRequest).toHaveBeenNthCalledWith(1, "p-1", "csv", "run-1");
      expect(downloadProjectReportDataRequest).toHaveBeenNthCalledWith(2, "p-1", "xlsx", "run-1");
    } finally {
      await view.unmount();
    }
  });

  it("shows std dev only for continuous metrics and hides it from binary review", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 3; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      expect(view.container.querySelector("#metrics-std_dev")).toBeNull();

      const metricType = view.container.querySelector("#metrics-metric_type");
      if (!(metricType instanceof HTMLSelectElement)) {
        throw new Error("Metric type select was not rendered");
      }

      await changeValue(metricType, "continuous");
      await flushEffects();

      const stdDevInput = view.container.querySelector("#metrics-std_dev");
      if (!(stdDevInput instanceof HTMLInputElement)) {
        throw new Error("Std dev input was not rendered for continuous metrics");
      }

      await changeValue(stdDevInput, "12");
      await flushEffects();

      await changeValue(metricType, "binary");
      await flushEffects();

      expect(view.container.querySelector("#metrics-std_dev")).toBeNull();
      expect(window.localStorage.getItem(browserDraftStorageKey)).toContain('"std_dev":null');

      for (let stepIndex = 0; stepIndex < 2; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      expect(view.container.textContent).toContain("Review inputs");
      expect(view.container.textContent).not.toContain("Std dev:");
    } finally {
      await view.unmount();
    }
  });

  it("shows validation errors in review instead of calling analysis for an invalid form", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      const projectNameInput = view.container.querySelector("#project-project_name");
      if (!(projectNameInput instanceof HTMLInputElement)) {
        throw new Error("Project name input was not rendered");
      }

      await changeValue(projectNameInput, "");

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();

      expect(requestAnalysis).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("Fix these fields before saving or running analysis:");
      expect(view.container.textContent).toContain("Project name is required.");
    } finally {
      await view.unmount();
    }
  });

  it("shows inline field validation on blur and marks the step tab", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 3; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      const baselineInput = view.container.querySelector("#metrics-baseline_value");
      if (!(baselineInput instanceof HTMLInputElement)) {
        throw new Error("Baseline input was not rendered");
      }

      await changeValue(baselineInput, "-5");
      await act(async () => {
        baselineInput.dispatchEvent(new FocusEvent("blur", { bubbles: true }));
      });

      expect(view.container.textContent).toContain("Binary baseline value must be between 0 and 1.");
      expect(baselineInput.getAttribute("aria-invalid")).toBe("true");
      expect(view.container.querySelector('.step[data-step-index="3"] [aria-label="This step has errors"]')).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("keeps the error indicator on the step that actually contains the invalid field", async () => {
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 3; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      const baselineInput = view.container.querySelector("#metrics-baseline_value");
      if (!(baselineInput instanceof HTMLInputElement)) {
        throw new Error("Baseline input was not rendered");
      }

      await changeValue(baselineInput, "-5");
      await act(async () => {
        baselineInput.dispatchEvent(new FocusEvent("blur", { bubbles: true }));
      });
      await flushEffects();

      await click(findButton(view.container, "Back"));
      await flushEffects();

      expect(view.container.querySelector('.step[data-step-index="3"] [aria-label="This step has errors"]')).not.toBeNull();
      expect(view.container.querySelector('.step[data-step-index="2"] [aria-label="This step has errors"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("supports keyboard shortcuts for navigation, analysis, export, and save", async () => {
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult());
    vi.mocked(exportReportRequest).mockResolvedValueOnce("# exported");
    vi.mocked(saveProjectRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: null,
      last_analysis_run_id: null,
      last_exported_at: null,
      has_analysis_snapshot: false,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:00:00Z",
      payload: buildApiPayload(cloneInitialState())
    });
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      id: "p-new",
      project_name: "Checkout redesign",
      payload_schema_version: 1,
      last_analysis_at: "2026-03-07T12:05:00Z",
      last_analysis_run_id: "run-1",
      last_exported_at: null,
      has_analysis_snapshot: true,
      created_at: "2026-03-07T12:00:00Z",
      updated_at: "2026-03-07T12:05:00Z",
      payload: buildApiPayload(cloneInitialState())
    });

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      expect(findButton(view.container, "Save project").title).toBe("Save project (Ctrl+S)");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
      });
      expect(view.container.querySelector(".step.active")?.textContent).toContain("2. Hypothesis");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
      });
      expect(view.container.querySelector(".step.active")?.textContent).toContain("1. Project");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true }));
      });
      await flushEffects();

      expect(requestAnalysis).toHaveBeenCalledTimes(1);
      expect(findButton(view.container, "Export Markdown").title).toBe("Export report (Ctrl+E)");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "e", ctrlKey: true, bubbles: true }));
      });
      await flushEffects();

      expect(exportReportRequest).toHaveBeenCalledWith(buildAnalysisResult().report, "markdown");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
      });
      await flushEffects();

      expect(saveProjectRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("opens shortcut help, focuses project search, closes on escape, and toggles theme from the keyboard", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      {
        id: "p-1",
        project_name: "Stored checkout test",
        hypothesis: "Checkout speed will improve with a shorter flow.",
        metric_type: "binary",
        duration_days: 12,
        payload_schema_version: 1,
        last_analysis_at: null,
        last_analysis_run_id: null,
        last_exported_at: null,
        has_analysis_snapshot: false,
        created_at: "2026-03-07T10:00:00Z",
        updated_at: "2026-03-07T10:00:00Z"
      }
    ]);
    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();

      const searchInput = view.container.querySelector("#saved-projects-search");
      if (!(searchInput instanceof HTMLInputElement)) {
        throw new Error("Saved projects search input was not rendered");
      }

      const initialTheme = document.documentElement.getAttribute("data-theme");

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "/", bubbles: true }));
      });
      expect(document.activeElement).toBe(searchInput);

      searchInput.blur();

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "?", bubbles: true }));
      });
      expect(document.body.textContent).toContain("Keyboard shortcuts");
      expect(document.querySelector('[role="dialog"]')).not.toBeNull();

      const dialogControl = document.activeElement!;
      await act(async () => {
        dialogControl.dispatchEvent(new KeyboardEvent("keydown", { key: "/", bubbles: true }));
        dialogControl.dispatchEvent(new KeyboardEvent("keydown", { key: "D", ctrlKey: true, shiftKey: true, bubbles: true }));
      });
      expect(document.activeElement).toBe(dialogControl);
      expect(document.documentElement.getAttribute("data-theme")).toBe(initialTheme);

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      });
      expect(document.querySelector('[role="dialog"]')).toBeNull();

      await act(async () => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "D", ctrlKey: true, shiftKey: true, bubbles: true }));
      });
      expect(document.documentElement.getAttribute("data-theme")).not.toBe(initialTheme);
    } finally {
      await view.unmount();
    }
  });

  it("renders the full AI advice payload when the orchestrator response is available", async () => {
    vi.mocked(requestAnalysis).mockResolvedValueOnce(buildAnalysisResult(true));

    const view = await renderIntoDocument(<App />);
    try {
      await flushEffects();
      await loadExample(view);

      for (let stepIndex = 0; stepIndex < 5; stepIndex += 1) {
        await click(findButton(view.container, "Next"));
      }

      await click(findButton(view.container, "Run analysis"));
      await flushEffects();

      expect(view.container.textContent).toContain("Provider: local_orchestrator | Model: Claude Sonnet 4.6");
      expect(view.container.textContent).toContain("The experiment is feasible with careful monitoring.");
      expect(view.container.textContent).toContain("Tracking quality may skew results.");
      expect(view.container.textContent).toContain("Track checkout step completion by segment.");
      expect(view.container.textContent).toContain("Do not over-read the first 48 hours.");
      expect(view.container.textContent).toContain("Verify exposure balance by traffic source.");
    } finally {
      await view.unmount();
    }
  });
});
