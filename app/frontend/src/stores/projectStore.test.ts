// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", () => ({
  archiveProjectRequest: vi.fn(),
  clearApiSessionToken: vi.fn(),
  compareMultipleProjectsRequest: vi.fn(),
  compareProjectsRequest: vi.fn(),
  downloadProjectReportPdfRequest: vi.fn(),
  deleteProjectRequest: vi.fn(),
  exportReportRequest: vi.fn(),
  exportWorkspaceRequest: vi.fn(),
  hasApiSessionToken: vi.fn(),
  importWorkspaceRequest: vi.fn(),
  listProjectsRequest: vi.fn(),
  loadProjectHistoryRequest: vi.fn(),
  loadProjectRevisionsRequest: vi.fn(),
  loadProjectRequest: vi.fn(),
  recordProjectAnalysisRequest: vi.fn(),
  recordProjectExportRequest: vi.fn(),
  requestDiagnostics: vi.fn(),
  requestHealth: vi.fn(),
  restoreProjectRequest: vi.fn(),
  saveProjectRequest: vi.fn(),
  setApiSessionToken: vi.fn(),
  validateWorkspaceRequest: vi.fn()
}));

import {
  archiveProjectRequest,
  compareProjectsRequest,
  deleteProjectRequest,
  hasApiSessionToken,
  listProjectsRequest,
  loadProjectHistoryRequest,
  loadProjectRevisionsRequest,
  loadProjectRequest,
  recordProjectAnalysisRequest,
  requestDiagnostics,
  requestHealth,
  restoreProjectRequest,
  saveProjectRequest
} from "../lib/api";
import {
  buildApiPayload,
  cloneInitialState,
  type AnalysisResponsePayload
} from "../lib/experiment";

function buildAnalysisResult(): AnalysisResponsePayload {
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
      guardrail_metrics: [],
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
      available: false,
      provider: "offline",
      model: "offline",
      advice: null,
      raw_text: null,
      error: "offline",
      error_code: "request_error"
    }
  };
}

function buildSavedProject(id = "p-1", projectName = "Stored checkout test") {
  return {
    id,
    project_name: projectName,
    payload_schema_version: 1,
    revision_count: 1,
    last_revision_at: "2026-03-07T10:05:00Z",
    archived_at: null,
    is_archived: false,
    last_analysis_at: null,
    last_analysis_run_id: null,
    last_exported_at: null,
    has_analysis_snapshot: false,
    created_at: "2026-03-07T10:00:00Z",
    updated_at: "2026-03-07T10:00:00Z"
  };
}

function buildProjectRecord(id = "p-1", projectName = "Stored checkout test") {
  return {
    ...buildSavedProject(id, projectName),
    payload: buildApiPayload(cloneInitialState())
  };
}

function buildHealth() {
  return {
    status: "ok",
    service: "AB Test Research Designer API",
    version: "0.1.0",
    git_sha: "0000000000ab",
    environment: "local"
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

function buildProjectHistory(projectId = "p-1") {
  return {
    project_id: projectId,
    analysis_total: 1,
    analysis_limit: 3,
    analysis_offset: 0,
    export_total: 0,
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
          warnings_count: 0,
          advice_available: false
        },
        analysis: buildAnalysisResult()
      }
    ],
    export_events: []
  };
}

function buildProjectRevisions(projectId = "p-1") {
  return {
    project_id: projectId,
    total: 1,
    limit: 3,
    offset: 0,
    revisions: [
      {
        id: "rev-1",
        project_id: projectId,
        source: "create" as const,
        created_at: "2026-03-07T10:00:00Z",
        payload: buildApiPayload(cloneInitialState())
      }
    ]
  };
}

async function loadProjectStoreModule() {
  vi.resetModules();
  const store = await import("./projectStore");

  return {
    useProjectStore: store.useProjectStore
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe("projectStore", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.mocked(hasApiSessionToken).mockReturnValue(false);
    vi.mocked(requestHealth).mockReset();
    vi.mocked(requestDiagnostics).mockReset();
    vi.mocked(listProjectsRequest).mockReset();
    vi.mocked(loadProjectRequest).mockReset();
    vi.mocked(loadProjectHistoryRequest).mockReset();
    vi.mocked(loadProjectRevisionsRequest).mockReset();
    vi.mocked(saveProjectRequest).mockReset();
    vi.mocked(recordProjectAnalysisRequest).mockReset();
    vi.mocked(archiveProjectRequest).mockReset();
    vi.mocked(restoreProjectRequest).mockReset();
    vi.mocked(compareProjectsRequest).mockReset();
    vi.mocked(deleteProjectRequest).mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("refreshes the saved-project list when health succeeds even if diagnostics fail", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("diagnostics failed"));
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject()]);

    await useProjectStore.getState().refreshBackendState();

    expect(requestHealth).toHaveBeenCalledTimes(1);
    expect(requestDiagnostics).toHaveBeenCalledTimes(1);
    expect(listProjectsRequest).toHaveBeenCalledWith({ includeArchived: true, allPages: true, signal: expect.any(AbortSignal) });
    expect(useProjectStore.getState().savedProjects).toHaveLength(1);
    expect(useProjectStore.getState().diagnosticsError).toBe("diagnostics failed");
  });

  it.each(["success", "failure"])("discards a pending project open on token replacement (%s)", async result => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const record = deferred<ReturnType<typeof buildProjectRecord>>();
    vi.mocked(loadProjectRequest).mockReturnValueOnce(record.promise);
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("No access"));
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject("p-2")]);
    const hydrate = vi.fn();
    const opening = project().loadProject("p-1", hydrate);
    project().updateApiTokenDraft("replacement");
    await project().saveRuntimeApiToken();
    if (result === "failure") record.reject(new Error("Earlier project failed"));
    else record.resolve(buildProjectRecord());
    expect(await opening).toBeNull();
    expect(hydrate).not.toHaveBeenCalled();
    expect(project().activeProjectId).toBeNull();
    expect(project().savedProjects).toEqual([buildSavedProject("p-2")]);
    expect(project().projectError).toBe("");
    expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
    expect(loadProjectRevisionsRequest).not.toHaveBeenCalled();
  });

  it.each(["success", "failure"])("keeps displayed history and revisions across token replacement (%s)", async result => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const history = buildProjectHistory();
    const revisions = buildProjectRevisions();
    const olderHistory = deferred<typeof history>();
    const olderRevisions = deferred<typeof revisions>();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(history).mockReturnValueOnce(olderHistory.promise);
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(revisions).mockReturnValueOnce(olderRevisions.promise);
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("No access"));
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject()]);
    await project().loadProject("p-1");
    expect(project().openHistoryRun("run-1")).toBe(true);
    const reads = Promise.all([project().loadMoreAnalysisHistory("p-1"), project().loadMoreProjectRevisions("p-1")]);
    const { projectHistoryWindow, projectRevisionWindow } = project();
    project().updateApiTokenDraft("replacement");
    await project().saveRuntimeApiToken();
    const pending = project();
    if (result === "failure") {
      olderHistory.reject(new Error("Old history error"));
      olderRevisions.reject(new Error("Old revisions error"));
    } else {
      olderHistory.resolve({ ...history, analysis_total: 0, analysis_runs: [] });
      olderRevisions.resolve({ ...revisions, total: 0, revisions: [] });
    }
    expect(await reads).toEqual([false, false]);
    expect(pending.loadingProjectHistory).toBe(false);
    expect(pending.loadingProjectRevisions).toBe(false);
    expect(project().projectHistoryWindow).toEqual(projectHistoryWindow);
    expect(project().projectRevisionWindow).toEqual(projectRevisionWindow);
    expect(project().projectHistory).toBe(history);
    expect(project().projectRevisions).toBe(revisions);
    expect(project().selectedHistoryRun).toBe(history.analysis_runs[0]);
    expect(project().projectHistoryError).toBe("");
    expect(project().projectRevisionsError).toBe("");
  });

  it.each(["success", "failure", "retry"])("retires a guest snapshot request on token replacement (%s)", async result => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const demo = { ...buildProjectRecord(), last_analysis_run_id: "run-1", has_analysis_snapshot: true };
    const history = deferred<ReturnType<typeof buildProjectHistory>>();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(demo);
    vi.mocked(loadProjectHistoryRequest).mockReturnValueOnce(history.promise);
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("No access"));
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([demo]);
    await project().loadProject(demo.id, undefined, { guest: true });
    const opening = project().openDemoSnapshot(demo, () => true);
    if (result === "retry") {
      history.reject(new Error("Failed before token change"));
      await opening;
      expect(project().demoSnapshotRetry).not.toBeNull();
    }
    const retry = project().demoSnapshotRetry;
    project().updateApiTokenDraft("replacement");
    await project().saveRuntimeApiToken();
    if (result === "success") history.resolve(buildProjectHistory());
    else if (result === "failure") history.reject(new Error("Failed after token change"));
    else retry?.resume();
    await opening;
    expect(project().activeProjectId).toBe(demo.id);
    expect(project().projectHistory).toBeNull();
    expect(project().selectedHistoryRun).toBeNull();
    expect(project().demoSnapshotRetry).toBeNull();
    expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(1);
  });

  it("loads a project together with history and revisions", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());

    const loaded = await useProjectStore.getState().loadProject("p-1");

    expect(loaded?.id).toBe("p-1");
    expect(useProjectStore.getState().activeProjectId).toBe("p-1");
    expect(useProjectStore.getState().activeProject?.project_name).toBe("Stored checkout test");
    expect(useProjectStore.getState().savedProjectSnapshot).toBe(
      JSON.stringify(buildApiPayload(cloneInitialState()))
    );
    expect(useProjectStore.getState().projectHistory?.project_id).toBe("p-1");
    expect(useProjectStore.getState().projectRevisions?.project_id).toBe("p-1");
  });

  it("keeps the active project's history and revisions when old refreshes finish", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const previousHistory = deferred<ReturnType<typeof buildProjectHistory>>();
    const previousRevisions = deferred<ReturnType<typeof buildProjectRevisions>>();
    vi.mocked(loadProjectRequest)
      .mockResolvedValueOnce(buildProjectRecord())
      .mockResolvedValueOnce(buildProjectRecord("p-2"));
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce(buildProjectHistory())
      .mockReturnValueOnce(previousHistory.promise)
      .mockResolvedValueOnce(buildProjectHistory("p-2"));
    vi.mocked(loadProjectRevisionsRequest)
      .mockResolvedValueOnce(buildProjectRevisions())
      .mockReturnValueOnce(previousRevisions.promise)
      .mockResolvedValueOnce(buildProjectRevisions("p-2"));

    await useProjectStore.getState().loadProject("p-1");
    const historyRefresh = useProjectStore.getState().refreshProjectHistory("p-1");
    const revisionRefresh = useProjectStore.getState().refreshProjectRevisions("p-1");
    await useProjectStore.getState().loadProject("p-2");
    expect(useProjectStore.getState().openHistoryRun("run-1")).toBe(true);

    previousHistory.resolve(buildProjectHistory());
    previousRevisions.reject(new Error("old revision request failed"));
    await Promise.all([historyRefresh, revisionRefresh]);

    expect(useProjectStore.getState().selectedHistoryRun?.project_id).toBe("p-2");
    expect(useProjectStore.getState().projectRevisions?.project_id).toBe("p-2");
    expect(useProjectStore.getState().projectRevisionsError).toBe("");
  });

  it("keeps the opened snapshot when newer runs push it off the visible page", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const history = buildProjectHistory();
    const selected = history.analysis_runs[0];
    const newerRuns = ["4", "3", "2"].map(id => ({ ...selected, id: `run-${id}` }));
    const page = { ...history, analysis_total: 4, analysis_runs: newerRuns };
    const refreshed = { ...selected, created_at: "2026-03-07T12:31:00Z" };
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce(history)
      .mockResolvedValueOnce(page)
      .mockResolvedValueOnce({ ...page, analysis_runs: [...newerRuns, refreshed] })
      .mockResolvedValueOnce({ ...page, analysis_total: 3 });
    useProjectStore.setState({ activeProjectId: "p-1" });
    const state = useProjectStore.getState();
    await state.refreshProjectHistory("p-1");
    expect(state.openHistoryRun(selected.id)).toBe(true);
    await state.refreshProjectHistory("p-1");
    expect(useProjectStore.getState().projectHistory).toBe(page);
    expect(useProjectStore.getState().selectedHistoryRun).toBe(selected);
    expect(useProjectStore.getState().selectedHistoryRunId).toBe(selected.id);

    await state.loadMoreAnalysisHistory("p-1");
    expect(useProjectStore.getState().selectedHistoryRun).toBe(refreshed);
    await state.refreshProjectHistory("p-1");
    expect(useProjectStore.getState().selectedHistoryRun).toBeNull();
    expect(useProjectStore.getState().selectedHistoryRunId).toBeNull();
  });

  it.each([
    { failure: "offline", status: 0, retain: true },
    { failure: "overloaded", status: 503, retain: true },
    { failure: "rate limited", status: 429, retain: true },
    { failure: "forbidden", status: 403, retain: false },
    { failure: "deleted", status: 404, retain: false }
  ])("retains loaded history and revisions only for temporary refresh failures ($failure)", async ({ failure, status, retain }) => {
    const { useProjectStore } = await loadProjectStoreModule();
    const api = await vi.importActual<typeof import("../lib/api")>("../lib/api");
    const history = buildProjectHistory();
    const revisions = buildProjectRevisions();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(history).mockImplementationOnce(api.loadProjectHistoryRequest);
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(revisions).mockImplementationOnce(api.loadProjectRevisionsRequest);
    await useProjectStore.getState().loadProject("p-1");
    expect(useProjectStore.getState().openHistoryRun("run-1")).toBe(true);

    const fetchRequest = vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      if (!status) throw new TypeError(failure);
      return Response.json({ detail: failure }, { status });
    });
    try {
      const state = useProjectStore.getState();
      expect(await state.refreshProjectHistory("p-1")).toBe(false);
      expect(await state.refreshProjectRevisions("p-1")).toBe(false);
      const updated = useProjectStore.getState();
      expect(updated.projectHistoryError).toBe(failure);
      expect(updated.projectRevisionsError).toBe(failure);
      expect(updated.projectHistory).toBe(retain ? history : null);
      expect(updated.projectRevisions).toBe(retain ? revisions : null);
      expect(updated.selectedHistoryRun).toBe(retain ? history.analysis_runs[0] : null);
      expect(updated.selectedHistoryRunId).toBe(retain ? "run-1" : null);
    } finally {
      fetchRequest.mockRestore();
    }
  });

  it("keeps the wider history window when its response arrives before the smaller window", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const smallerHistory = deferred<ReturnType<typeof buildProjectHistory>>();
    const widerHistory = { ...buildProjectHistory(), analysis_limit: 8, analysis_total: 8 };
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest)
      .mockResolvedValueOnce(buildProjectHistory())
      .mockReturnValueOnce(smallerHistory.promise)
      .mockResolvedValueOnce(widerHistory);
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());

    await useProjectStore.getState().loadProject("p-1");
    const smallerRefresh = useProjectStore.getState().refreshProjectHistory("p-1", true);
    await useProjectStore.getState().loadMoreAnalysisHistory("p-1");
    smallerHistory.resolve(buildProjectHistory());
    await smallerRefresh;

    expect(loadProjectHistoryRequest).toHaveBeenLastCalledWith(
      "p-1",
      expect.objectContaining({ analysisLimit: 8 })
    );
    expect(useProjectStore.getState().projectHistory).toBe(widerHistory);
  });

  it("lets the newest revision request settle the loading state after a silent refresh", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const visibleRevisions = deferred<ReturnType<typeof buildProjectRevisions>>();
    const silentRevisions = deferred<ReturnType<typeof buildProjectRevisions>>();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest)
      .mockResolvedValueOnce(buildProjectRevisions())
      .mockReturnValueOnce(visibleRevisions.promise)
      .mockReturnValueOnce(silentRevisions.promise);

    await useProjectStore.getState().loadProject("p-1");
    const visibleRefresh = useProjectStore.getState().loadMoreProjectRevisions("p-1");
    const silentRefresh = useProjectStore.getState().refreshProjectRevisions("p-1", true);
    visibleRevisions.reject(new Error("superseded revision request failed"));
    await visibleRefresh;

    const pendingState = useProjectStore.getState();
    silentRevisions.reject(new Error("current revision request failed"));
    await silentRefresh;

    expect(pendingState.loadingProjectRevisions).toBe(true);
    expect(pendingState.projectRevisionsError).toBe("");
    expect(useProjectStore.getState().projectRevisionsError).toBe("current revision request failed");
    expect(useProjectStore.getState().loadingProjectRevisions).toBe(false);
  });

  it("keeps the wider revision window loaded while the project's history is still opening", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const pendingHistory = deferred<ReturnType<typeof buildProjectHistory>>();
    const widerRevisions = { ...buildProjectRevisions(), total: 8, limit: 8 };
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockReturnValueOnce(pendingHistory.promise);
    vi.mocked(loadProjectRevisionsRequest).mockImplementation(async (_projectId, options) =>
      options?.limit === 8 ? widerRevisions : buildProjectRevisions()
    );

    const projectLoad = useProjectStore.getState().loadProject("p-1");
    await vi.waitFor(() => expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(1));
    await useProjectStore.getState().refreshProjectRevisions("p-1");
    await useProjectStore.getState().loadMoreProjectRevisions("p-1");
    pendingHistory.resolve(buildProjectHistory());
    await projectLoad;

    expect(useProjectStore.getState().projectRevisions?.limit).toBe(8);
  });

  it("treats a revision with explicit empty results like the same project without results", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const revisions = buildProjectRevisions();
    revisions.revisions[0].payload.additional_context.observed_results = null;
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(revisions);
    await useProjectStore.getState().loadProject("p-1");
    expect(useProjectStore.getState().loadProjectRevision("rev-1")).not.toBeNull();
    expect(useProjectStore.getState().hasUnsavedChanges).toBe(false);
  });

  it("does not rehydrate the current project over a revision restored while history loads", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const { useDraftStore } = await import("./draftStore");
    const pendingHistory = deferred<ReturnType<typeof buildProjectHistory>>();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockReturnValueOnce(pendingHistory.promise);
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());

    const projectLoad = useProjectStore.getState().loadProject("p-1");
    await vi.waitFor(() => expect(useProjectStore.getState().projectRevisions).not.toBeNull());
    const revision = useProjectStore.getState().loadProjectRevision("rev-1");
    expect(revision).not.toBeNull();
    useDraftStore.getState().replaceDraft(revision!.draft, { markDirty: true });
    pendingHistory.resolve(buildProjectHistory());

    expect(await projectLoad).toBeNull();
    expect(useProjectStore.getState().activeProjectId).toBe("p-1");
    expect(useProjectStore.getState().projectHistory?.project_id).toBe("p-1");
  });

  it("does not finish opening an old project after a newer project has opened", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const previousHistory = deferred<ReturnType<typeof buildProjectHistory>>();
    vi.mocked(loadProjectRequest)
      .mockResolvedValueOnce(buildProjectRecord())
      .mockResolvedValueOnce(buildProjectRecord("p-2"));
    vi.mocked(loadProjectHistoryRequest)
      .mockReturnValueOnce(previousHistory.promise)
      .mockResolvedValueOnce(buildProjectHistory("p-2"));
    vi.mocked(loadProjectRevisionsRequest)
      .mockResolvedValueOnce(buildProjectRevisions())
      .mockResolvedValueOnce(buildProjectRevisions("p-2"));

    const previousLoad = useProjectStore.getState().loadProject("p-1");
    await vi.waitFor(() => expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(1));
    const currentLoad = await useProjectStore.getState().loadProject("p-2");
    previousHistory.resolve(buildProjectHistory());

    expect(currentLoad?.id).toBe("p-2");
    expect(await previousLoad).toBeNull();
    expect(useProjectStore.getState().projectHistory?.project_id).toBe("p-2");
    expect(useProjectStore.getState().projectRevisions?.project_id).toBe("p-2");
  });

  it("does not restore an unfinished project open after starting a new draft", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const pendingProject = deferred<ReturnType<typeof buildProjectRecord>>();
    vi.mocked(loadProjectRequest).mockReturnValueOnce(pendingProject.promise);
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());

    const projectLoad = useProjectStore.getState().loadProject("p-1");
    useProjectStore.getState().resetProjectSelection();
    pendingProject.resolve(buildProjectRecord());

    expect(await projectLoad).toBeNull();
    expect(useProjectStore.getState().activeProjectId).toBeNull();
    expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
  });

  it.each(["archiveProject", "deleteProject"] as const)(
    "%s cancels a delayed open of the removed project",
    async (remove) => {
      const { useProjectStore } = await loadProjectStoreModule();
      const state = useProjectStore.getState;
      const pending = deferred<ReturnType<typeof buildProjectRecord>>();
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject("p-1"), buildSavedProject("p-2")]);
      await state().loadProjects();
      vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord("p-1")).mockReturnValueOnce(pending.promise);
      vi.mocked(loadProjectHistoryRequest).mockResolvedValue(buildProjectHistory("p-1"));
      vi.mocked(loadProjectRevisionsRequest).mockResolvedValue(buildProjectRevisions("p-1"));
      await state().loadProject("p-1");
      const hydrate = vi.fn();
      const opening = state().loadProject("p-2", hydrate);
      await state()[remove]("p-2");
      pending.resolve(buildProjectRecord("p-2"));

      expect(await opening).toBeNull();
      expect(hydrate).not.toHaveBeenCalled();
      expect(state().activeProjectId).toBe("p-1");
      expect(state().activeSavedProjects.map(p => p.id)).toEqual(["p-1"]);
      expect(state().archivedProjects.map(p => p.id)).toEqual(remove === "archiveProject" ? ["p-2"] : []);
    }
  );

  it.each(["archiveProject", "deleteProject"] as const)(
    "%s permits a pending open of another project when removing the active one",
    async (remove) => {
      const { useProjectStore } = await loadProjectStoreModule();
      const state = useProjectStore.getState;
      const pending = deferred<ReturnType<typeof buildProjectRecord>>();
      vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord("p-1")).mockReturnValueOnce(pending.promise);
      vi.mocked(loadProjectHistoryRequest).mockImplementation(async id => buildProjectHistory(id));
      vi.mocked(loadProjectRevisionsRequest).mockImplementation(async id => buildProjectRevisions(id));
      await state().loadProject("p-1");
      const opening = state().loadProject("p-2");
      await state()[remove]("p-1");
      expect(state().activeProjectId).toBeNull();
      pending.resolve(buildProjectRecord("p-2"));

      expect((await opening)?.id).toBe("p-2");
      expect(state().projectHistory?.project_id).toBe("p-2");
    }
  );

  it("marks loaded projects as dirty and clears history selection on draft edits", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());

    await useProjectStore.getState().loadProject("p-1");
    expect(useProjectStore.getState().openHistoryRun("run-1")).toBe(true);
    expect(useProjectStore.getState().selectedHistoryRunId).toBe("run-1");

    const changedDraft = cloneInitialState();
    changedDraft.project.project_name = "Loaded experiment v2";
    useProjectStore.getState().markDraftChanged(JSON.stringify(buildApiPayload(changedDraft)));

    expect(useProjectStore.getState().selectedHistoryRunId).toBeNull();
    expect(useProjectStore.getState().hasUnsavedChanges).toBe(true);
  });

  it("keeps a completed analysis local until write access is confirmed", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    await project().loadProject("p-1", undefined, { guest: true });
    const outcome = await project().persistAnalysisSnapshot(buildAnalysisResult());
    expect(recordProjectAnalysisRequest).not.toHaveBeenCalled();
    expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
    expect(outcome).toMatchObject({ projectId: null, analysisRunId: null });
    expect(project().projectError).toBe("");
  });

  it.each(["analysis", "save"])("discards the previous session's snapshot reply during %s", async source => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const record = buildProjectRecord();
    const replacement = buildSavedProject(record.id, "New session");
    const started = deferred<void>();
    const snapshot = deferred<Awaited<ReturnType<typeof recordProjectAnalysisRequest>>>();
    vi.mocked(requestHealth).mockResolvedValue(buildHealth());
    vi.mocked(requestDiagnostics).mockResolvedValue(buildDiagnostics());
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([replacement]);
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(record);
    vi.mocked(saveProjectRequest).mockResolvedValueOnce(record);
    vi.mocked(recordProjectAnalysisRequest).mockImplementationOnce(() => {
      started.resolve();
      return snapshot.promise;
    });
    await project().refreshBackendState({ includeProjects: false });
    await project().loadProject(record.id, undefined, { guest: true });
    const analysis = buildAnalysisResult();
    const saving = source === "analysis"
      ? project().persistAnalysisSnapshot(analysis)
      : project().saveProject(cloneInitialState(), analysis, null);
    await started.promise;
    project().updateApiTokenDraft("replacement");
    await project().saveRuntimeApiToken();
    snapshot.resolve({ ...record, last_analysis_run_id: "old-run" });
    expect(await saving).toBeNull();
    expect(project().savedProjects).toEqual([replacement]);
    expect(project().isSavingProject).toBe(false);
    expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
    expect(loadProjectRevisionsRequest).not.toHaveBeenCalled();
  });

  it("stops a save before reading revisions when its history belongs to the previous session", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const record = buildProjectRecord();
    const pending = deferred<ReturnType<typeof buildProjectHistory>>();
    const started = deferred<void>();
    vi.mocked(requestHealth).mockResolvedValue(buildHealth());
    vi.mocked(requestDiagnostics).mockResolvedValue(buildDiagnostics());
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject()]);
    vi.mocked(saveProjectRequest).mockResolvedValueOnce(record);
    vi.mocked(loadProjectHistoryRequest).mockImplementationOnce(() => {
      started.resolve();
      return pending.promise;
    });
    await project().refreshBackendState({ includeProjects: false });
    const saving = project().saveProject(cloneInitialState(), null, null);
    await started.promise;
    project().updateApiTokenDraft("replacement");
    await project().saveRuntimeApiToken();
    pending.resolve(buildProjectHistory());
    expect(await saving).toBeNull();
    expect(loadProjectRevisionsRequest).not.toHaveBeenCalled();
    expect(project().projectHistory).toBeNull();
    expect(project().projectRevisionsError).toBe("");
  });

  it.each(["replaced", "cleared", "offline", "unconfirmed", "rechecked"])(
    "uses only the original write session for the snapshot after a delayed project save (%s)",
    async scenario => {
      const { useProjectStore } = await loadProjectStoreModule();
      const project = useProjectStore.getState;
      const pending = deferred<ReturnType<typeof buildProjectRecord>>();
      const saved = buildProjectRecord("p-new");
      vi.mocked(requestHealth).mockResolvedValue(buildHealth());
      vi.mocked(requestDiagnostics).mockResolvedValue(buildDiagnostics());
      vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject("other")]);
      vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
      vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
        ...saved, last_analysis_run_id: "run-1", has_analysis_snapshot: true
      });
      vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory(saved.id));
      vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions(saved.id));
      await project().refreshBackendState({ includeProjects: false });
      const saving = project().saveProject(cloneInitialState(), buildAnalysisResult(), null);
      if (scenario === "replaced") {
        project().updateApiTokenDraft("replacement");
        await project().saveRuntimeApiToken();
      } else if (scenario === "cleared") {
        await project().clearRuntimeApiToken();
      } else if (scenario === "offline") {
        vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Offline"));
        await project().loadBackendHealth();
      } else {
        if (scenario === "unconfirmed") vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Unavailable"));
        await project().loadBackendDiagnostics();
      }
      pending.resolve(saved);
      const outcome = await saving;
      const recorded = scenario === "rechecked";
      expect(saveProjectRequest).toHaveBeenCalledTimes(1);
      expect(recordProjectAnalysisRequest).toHaveBeenCalledTimes(recorded ? 1 : 0);
      expect(project().isSavingProject).toBe(false);
      expect(project().projectError).toBe("");
      if (scenario === "cleared" || scenario === "replaced") {
        expect(outcome).toBeNull();
        expect(project().activeProjectId).toBeNull();
        expect(project().savedProjects).toEqual([buildSavedProject("other")]);
        expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
        expect(loadProjectRevisionsRequest).not.toHaveBeenCalled();
      } else {
        expect(outcome?.savedProjectId).toBe(saved.id);
        expect(outcome?.analysisRunId).toBe(recorded ? "run-1" : null);
        expect(outcome?.message).toContain(recorded ? "Latest analysis snapshot was recorded" : "Current analysis is still local");
      }
    }
  );

  it("saves a new project and records the latest analysis snapshot", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildDiagnostics());
    await useProjectStore.getState().refreshBackendState({ includeProjects: false });
    vi.mocked(saveProjectRequest).mockResolvedValueOnce(buildProjectRecord("p-new", "Checkout redesign"));
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      ...buildProjectRecord("p-new", "Checkout redesign"),
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-1",
      has_analysis_snapshot: true
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory("p-new"));
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions("p-new"));

    const draft = cloneInitialState();
    const outcome = await useProjectStore.getState().saveProject(draft, buildAnalysisResult(), null);

    expect(saveProjectRequest).toHaveBeenCalledWith(draft, null);
    expect(recordProjectAnalysisRequest).toHaveBeenCalledWith("p-new", expect.any(Object));
    expect(outcome?.savedProjectId).toBe("p-new");
    expect(outcome?.analysisRunId).toBe("run-1");
    expect(outcome?.message).toContain("Latest analysis snapshot was recorded");
    expect(useProjectStore.getState().activeProjectId).toBe("p-new");
    expect(useProjectStore.getState().projectHistory?.project_id).toBe("p-new");
  });

  it("updates an existing project and clears the dirty state", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValue(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValue(buildProjectRevisions());

    const updatedDraft = cloneInitialState();
    updatedDraft.project.project_name = "Loaded experiment v2";
    vi.mocked(saveProjectRequest).mockResolvedValueOnce({
      ...buildProjectRecord("p-1", "Loaded experiment v2"),
      updated_at: "2026-03-07T11:15:00Z",
      payload: buildApiPayload(updatedDraft)
    });

    await useProjectStore.getState().loadProject("p-1");
    useProjectStore.getState().markDraftChanged(JSON.stringify(buildApiPayload(updatedDraft)));
    expect(useProjectStore.getState().hasUnsavedChanges).toBe(true);

    const outcome = await useProjectStore.getState().saveProject(updatedDraft, null, null);

    expect(saveProjectRequest).toHaveBeenCalledWith(updatedDraft, "p-1");
    expect(outcome?.message).toContain("updated locally");
    expect(useProjectStore.getState().activeProject?.project_name).toBe("Loaded experiment v2");
    expect(useProjectStore.getState().savedProjectSnapshot).toBe(
      JSON.stringify(buildApiPayload(updatedDraft))
    );
    expect(useProjectStore.getState().hasUnsavedChanges).toBe(false);
  });

  it.each([
    ["load", "run-listed", 18],
    ["save", "run-listed", 18],
    ["restore", "run-listed", 18],
    ["load", null, 18],
    ["restore", null, 18],
    ["load", "run-new", null],
    ["save", "run-new", null],
    ["restore", "run-new", null]
  ])("keeps project list metadata after %s returns %s", async (action, runId, duration) => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const draft = cloneInitialState();
    draft.hypothesis.hypothesis_statement = "New hypothesis from the project record";
    draft.metrics.metric_type = "continuous";
    const record = {
      ...buildProjectRecord(),
      last_analysis_run_id: runId,
      has_analysis_snapshot: true,
      payload: buildApiPayload(draft)
    };
    vi.mocked(loadProjectHistoryRequest).mockResolvedValue(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValue(buildProjectRevisions());
    if (action === "save") {
      vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
      await project().loadProject(record.id);
    }
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([{
      ...buildSavedProject(),
      hypothesis: "Previous hypothesis from the list",
      metric_type: "binary",
      duration_days: 18,
      last_analysis_run_id: runId === null ? null : "run-listed",
      has_analysis_snapshot: true,
      is_archived: action === "restore"
    }]);
    await project().refreshProjects();

    if (action === "load") {
      vi.mocked(loadProjectRequest).mockResolvedValueOnce(record);
      await project().loadProject(record.id);
    } else if (action === "save") {
      vi.mocked(saveProjectRequest).mockResolvedValueOnce(record);
      await project().saveProject(draft, null, null);
    } else {
      vi.mocked(restoreProjectRequest).mockResolvedValueOnce(record);
      await project().restoreProject(record.id);
    }

    expect(project().activeSavedProjects.filter((entry) => entry.metric_type === "continuous")).toEqual([
      expect.objectContaining({
        id: record.id,
        hypothesis: draft.hypothesis.hypothesis_statement,
        duration_days: duration,
        last_analysis_run_id: runId
      })
    ]);
  });

  it("persists analysis snapshots once the project has been saved", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildDiagnostics());
    await useProjectStore.getState().refreshBackendState({ includeProjects: false });
    vi.mocked(saveProjectRequest).mockResolvedValueOnce(buildProjectRecord("p-new", "Checkout redesign"));
    vi.mocked(loadProjectHistoryRequest).mockResolvedValue(buildProjectHistory("p-new"));
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValue(buildProjectRevisions("p-new"));
    vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
      ...buildProjectRecord("p-new", "Checkout redesign"),
      last_analysis_at: "2026-03-07T12:30:00Z",
      last_analysis_run_id: "run-2",
      has_analysis_snapshot: true
    });

    const draft = cloneInitialState();
    await useProjectStore.getState().saveProject(draft, null, null);
    const outcome = await useProjectStore.getState().persistAnalysisSnapshot(buildAnalysisResult());

    expect(recordProjectAnalysisRequest).toHaveBeenCalledWith("p-new", expect.any(Object));
    expect(outcome).toEqual({
      message: "Analysis completed and the latest snapshot was recorded for this saved project.",
      projectId: "p-new",
      analysisRunId: "run-2"
    });
    expect(useProjectStore.getState().activeProjectId).toBe("p-new");
    expect(useProjectStore.getState().activeProject?.has_analysis_snapshot).toBe(true);
    expect(useProjectStore.getState().projectHistory?.project_id).toBe("p-new");
  });

  it.each([
    ["archiveProject", "success"], ["archiveProject", "failure"],
    ["deleteProject", "success"], ["deleteProject", "failure"],
    ["restoreProject", "success"], ["restoreProject", "failure"]
  ] as const)("ignores a previous session's %s reply (%s)", async (action, outcome) => {
    const { useProjectStore } = await loadProjectStoreModule();
    const project = useProjectStore.getState;
    const previous = deferred<void>();
    const current = deferred<never>();
    const progress = action === "restoreProject" ? "restoringProjectId" : "deletingProjectId";
    if (action === "restoreProject") {
      vi.mocked(restoreProjectRequest)
        .mockReturnValueOnce(previous.promise.then(() => buildProjectRecord("p-1", "Old project")))
        .mockReturnValueOnce(current.promise);
    } else if (action === "archiveProject") {
      vi.mocked(archiveProjectRequest)
        .mockReturnValueOnce(previous.promise.then(() => ({ id: "p-1", archived: true, archived_at: "2026-03-07T13:00:00Z" })))
        .mockReturnValueOnce(current.promise);
    } else {
      vi.mocked(deleteProjectRequest)
        .mockReturnValueOnce(previous.promise.then(() => ({ id: "p-1", deleted: true })))
        .mockReturnValueOnce(current.promise);
    }
    const pending = project()[action]("p-1");
    expect(project()[progress]).toBe("p-1");
    vi.mocked(requestHealth).mockResolvedValueOnce(buildHealth());
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(buildDiagnostics());
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([buildSavedProject("p-1", "Current"), buildSavedProject("p-2")]);
    project().updateApiTokenDraft("replacement");
    const switching = project().saveRuntimeApiToken();
    expect.soft(project()[progress]).toBeNull();
    await switching;

    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord("p-1", "Current"));
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());
    await project().loadProject("p-1");
    project().markDraftChanged("New edit");
    const { savedProjects, dirtyState, projectHistory, projectRevisions } = project();
    const next = project()[action]("p-2");
    if (outcome === "success") previous.resolve();
    else previous.reject(new Error("Previous session failed"));

    const ignored = action === "restoreProject" ? null : { deleted: false, deletedActive: false };
    expect.soft(await pending).toEqual(ignored);
    expect.soft(project()[progress]).toBe("p-2");
    expect.soft(project().projectError).toBe("");
    expect.soft(project().savedProjects).toBe(savedProjects);
    expect.soft(project().activeProjectId).toBe("p-1");
    expect.soft(project().dirtyState).toBe(dirtyState);
    expect.soft(project().projectHistory).toBe(projectHistory);
    expect.soft(project().projectRevisions).toBe(projectRevisions);
    current.reject(new Error("Current session failed"));
    expect(await next).toEqual(ignored);
    expect(project().projectError).toBe("Current session failed");
    expect(project()[progress]).toBeNull();
  });

  it("archives the active project and resets the current selection", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());
    vi.mocked(archiveProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      archived: true,
      archived_at: "2026-03-07T13:00:00Z"
    });

    await useProjectStore.getState().loadProject("p-1");
    const outcome = await useProjectStore.getState().archiveProject("p-1");

    expect(outcome).toEqual({ deleted: true, deletedActive: true });
    expect(useProjectStore.getState().activeProjectId).toBeNull();
    expect(useProjectStore.getState().projectHistory).toBeNull();
    expect(useProjectStore.getState().projectRevisions).toBeNull();
  });

  it("deletes the active project instead of archiving it", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(buildProjectRecord());
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce(buildProjectHistory());
    vi.mocked(loadProjectRevisionsRequest).mockResolvedValueOnce(buildProjectRevisions());
    vi.mocked(deleteProjectRequest).mockResolvedValueOnce({
      id: "p-1",
      deleted: true
    });

    await useProjectStore.getState().loadProject("p-1");
    const outcome = await useProjectStore.getState().deleteProject("p-1");

    expect(deleteProjectRequest).toHaveBeenCalledWith("p-1");
    expect(archiveProjectRequest).not.toHaveBeenCalled();
    expect(outcome).toEqual({ deleted: true, deletedActive: true });
    expect(useProjectStore.getState().activeProjectId).toBeNull();
    expect(useProjectStore.getState().savedProjects).toHaveLength(0);
    expect(useProjectStore.getState().projectHistory).toBeNull();
    expect(useProjectStore.getState().projectRevisions).toBeNull();
  });

  it("restores an archived project back into the saved-project list", async () => {
    const { useProjectStore } = await loadProjectStoreModule();
    vi.mocked(restoreProjectRequest).mockResolvedValueOnce({
      ...buildProjectRecord("p-archived", "Archived experiment"),
      archived_at: null,
      is_archived: false
    });

    const restored = await useProjectStore.getState().restoreProject("p-archived");

    expect(restored?.id).toBe("p-archived");
    expect(useProjectStore.getState().savedProjects.some((project) => project.id === "p-archived")).toBe(true);
  });
});
