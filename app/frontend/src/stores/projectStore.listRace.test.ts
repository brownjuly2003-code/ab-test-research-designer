// @vitest-environment jsdom

import { beforeEach, expect, it, vi } from "vitest";

import { messageText } from "../hooks/useToast";
import {
  archiveProjectRequest,
  deleteProjectRequest,
  downloadProjectReportPdfRequest,
  listProjectsRequest,
  loadProjectHistoryRequest,
  recordProjectExportRequest,
  requestDiagnostics,
  requestHealth,
  restoreProjectRequest,
  saveProjectRequest,
  setApiSessionToken
} from "../lib/api";
import { ApiHttpError } from "../lib/api/client";
import { buildApiPayload, cloneInitialState, type SavedProject } from "../lib/experiment";
import type { ApiDiagnosticsResponse, ApiHealthResponse } from "../lib/types";
import { downloadFile } from "./project/helpers";
import { useProjectStore } from "./projectStore";

vi.mock("../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/api")>(),
  archiveProjectRequest: vi.fn(),
  deleteProjectRequest: vi.fn(),
  downloadProjectReportPdfRequest: vi.fn(),
  listProjectsRequest: vi.fn(),
  loadProjectHistoryRequest: vi.fn(),
  loadProjectRevisionsRequest: vi.fn(),
  recordProjectExportRequest: vi.fn(),
  requestDiagnostics: vi.fn(),
  requestHealth: vi.fn(),
  restoreProjectRequest: vi.fn(),
  saveProjectRequest: vi.fn()
}));
vi.mock("./project/helpers", async (importOriginal) => ({
  ...await importOriginal<typeof import("./project/helpers")>(),
  downloadFile: vi.fn()
}));

const project = useProjectStore.getState;

function row(id: string, name = id): SavedProject {
  return {
    id,
    project_name: name,
    created_at: "2026-03-07T10:00:00Z",
    updated_at: "2026-03-07T10:00:00Z",
    payload_schema_version: 1
  };
}

function holdProjectList() {
  let resolve!: (projects: SavedProject[]) => void;
  let reject!: (error: Error) => void;
  vi.mocked(listProjectsRequest).mockReturnValueOnce(new Promise((complete, fail) => {
    resolve = complete;
    reject = fail;
  }));
  return { done: project().refreshProjects(), resolve, reject };
}

beforeEach(() => {
  useProjectStore.setState(useProjectStore.getInitialState(), true);
  window.sessionStorage.clear();
  vi.resetAllMocks();
});

it("keeps the newest list when the older refresh finishes last", async () => {
  const older = holdProjectList();
  const newer = holdProjectList();
  newer.resolve([row("new")]);
  await newer.done;
  older.resolve([row("old")]);
  await older.done;

  expect(project().savedProjects).toEqual([row("new")]);
});

it.each(["clear", "replace", "refresh"] as const)(
  "stops a superseded catalog before it requests another page on %s", async action => {
    const api = await vi.importActual<typeof import("../lib/api")>("../lib/api");
    vi.mocked(listProjectsRequest).mockImplementation(api.listProjectsRequest);
    vi.mocked(requestHealth).mockResolvedValue(health);
    vi.mocked(requestDiagnostics).mockResolvedValue(readAccess);
    setApiSessionToken("old-session");
    const page = (id: string, has_more: boolean) => new Response(JSON.stringify({ projects: [row(id)], has_more }));
    let deliver!: (response: Response) => void;
    const requests = vi.spyOn(globalThis, "fetch")
      .mockReturnValueOnce(new Promise(resolve => { deliver = resolve; }))
      .mockResolvedValueOnce(page("current", true))
      .mockResolvedValueOnce(page("next", false))
      .mockResolvedValueOnce(page("unwanted", false));
    try {
      const obsolete = project().refreshProjects();
      project().updateApiTokenDraft("new-session");
      if (action === "clear") await project().clearRuntimeApiToken();
      if (action === "replace") await project().saveRuntimeApiToken();
      if (action === "refresh") await project().refreshProjects();
      // A response can finish just before fetch observes cancellation.
      deliver(page("old", true));
      await obsolete;
      const offsets = requests.mock.calls.map(([url]) => new URL(String(url), "http://localhost").searchParams.get("offset"));
      expect.soft(offsets).toEqual([null, null, "1"]);
      expect.soft(requests.mock.calls[0][1]?.signal?.aborted).toBe(true);
      expect.soft(requests.mock.calls[1][1]?.signal?.aborted).toBe(false);
      expect(project().savedProjects).toEqual([row("current"), row("next")]);
      expect(project()).toMatchObject({ projectError: "", loadingProjects: false });
    } finally {
      requests.mockRestore();
    }
  }
);

it("keeps the newest refresh loading when an older request fails", async () => {
  const older = holdProjectList();
  const newer = holdProjectList();
  older.reject(new Error("Earlier list failed"));
  await older.done;
  const { projectError, loadingProjects } = project();
  newer.resolve([]);
  await newer.done;

  expect({ projectError, loadingProjects }).toEqual({ projectError: "", loadingProjects: true });
  expect(project().loadingProjects).toBe(false);
});

it("keeps a project saved during the first refresh alongside other projects from the backend", async () => {
  const listing = holdProjectList();
  const draft = cloneInitialState();
  vi.mocked(saveProjectRequest).mockResolvedValueOnce({
    ...row("saved", "New saved name"),
    payload: buildApiPayload(draft)
  });
  expect((await project().saveProject(draft, null, null))?.savedProjectId).toBe("saved");
  listing.resolve([row("other"), row("saved", "Older saved name")]);
  await listing.done;

  expect(project().activeProject?.project_name).toBe("New saved name");
  expect(project().savedProjects.map(({ id }) => id).sort()).toEqual(["other", "saved"]);
});

it("keeps completed archive, restore and delete operations while refreshing other rows", async () => {
  const archivedAt = "2026-03-07T13:00:00Z";
  const removed = row("deleted");
  const archived = row("archived");
  const restored = { ...row("restored"), is_archived: true, archived_at: archivedAt };
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([removed, archived, restored, row("other")]);
  await project().loadProjects();
  const listing = holdProjectList();
  vi.mocked(deleteProjectRequest).mockResolvedValueOnce({ id: removed.id, deleted: true });
  vi.mocked(archiveProjectRequest).mockResolvedValueOnce({ id: archived.id, archived: true, archived_at: archivedAt });
  vi.mocked(restoreProjectRequest).mockResolvedValueOnce({
    ...row(restored.id), payload: buildApiPayload(cloneInitialState())
  });
  await project().deleteProject(removed.id);
  await project().archiveProject(archived.id);
  await project().restoreProject(restored.id);
  listing.resolve([removed, restored, row("other", "Changed on backend"), row(archived.id, "Renamed on backend")]);
  await listing.done;

  expect(project().archivedProjects).toMatchObject([
    { id: archived.id, project_name: "Renamed on backend", archived_at: archivedAt, is_archived: true }
  ]);
  expect(project().savedProjects[0]?.id).toBe(archived.id);
  expect(project().activeSavedProjects.map(({ id }) => id).sort()).toEqual(["other", "restored"]);
  expect(project().savedProjects.find(({ id }) => id === "other")?.project_name).toBe("Changed on backend");
});

it.each(["loaded", "unloaded"] as const)("combines a completed export with refreshed fields when the project is initially %s", async (state) => {
  vi.mocked(requestHealth).mockResolvedValueOnce(health);
  vi.mocked(requestDiagnostics).mockResolvedValueOnce(writeAccess);
  await project().refreshBackendState({ includeProjects: false });
  const saved = row("exported", "Name before refresh");
  if (state === "loaded") {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([saved]);
    await project().loadProjects();
  }
  const listing = holdProjectList();
  const exportedAt = "2026-03-07T13:00:00.000001+00:00";
  vi.mocked(downloadProjectReportPdfRequest).mockResolvedValueOnce({ blob: new Blob(), filename: "report.pdf" });
  vi.mocked(recordProjectExportRequest).mockResolvedValueOnce({
    ...saved, payload: buildApiPayload(cloneInitialState()), last_exported_at: exportedAt
  });
  expect(await project().exportProjectPdf(saved.id, null)).toContain("updated project export metadata");
  const listed = {
    ...row(saved.id, "Renamed on backend"),
    hypothesis: "Updated hypothesis",
    updated_at: "2026-03-07T12:00:00Z"
  };
  listing.resolve([listed]);
  await listing.done;

  expect(project().savedProjects).toEqual([{ ...listed, last_exported_at: exportedAt }]);
});

it("applies archive and delete by id before the first list has arrived", async () => {
  const listing = holdProjectList();
  const archivedAt = "2026-03-07T13:00:00Z";
  vi.mocked(archiveProjectRequest).mockResolvedValueOnce({ id: "a", archived: true, archived_at: archivedAt });
  vi.mocked(deleteProjectRequest).mockResolvedValueOnce({ id: "b", deleted: true });
  await project().archiveProject("a");
  await project().deleteProject("b");
  listing.resolve([row("a"), row("b"), row("other")]);
  await listing.done;

  expect(project().archivedProjects).toMatchObject([{ id: "a", archived_at: archivedAt }]);
  expect(project().activeSavedProjects.map(({ id }) => id)).toEqual(["other"]);
});

it.each(["clear", "replace"] as const)("keeps the active session if storage rejects token %s", async action => {
  setApiSessionToken("previous-session");
  useProjectStore.setState({
    activeProjectId: "previous",
    savedProjects: [row("previous")],
    apiTokenConfigured: true,
    apiTokenDraft: "new-credential"
  });
  const listing = holdProjectList();
  const blocked = vi.spyOn(Storage.prototype, action === "clear" ? "removeItem" : "setItem")
    .mockImplementation(() => { throw new DOMException("Blocked new-credential", "SecurityError"); });
  try {
    const result = await (action === "clear" ? project().clearRuntimeApiToken() : project().saveRuntimeApiToken());
    expect(result).toBeNull();
    expect(messageText(project().apiTokenStatus)).toContain("Could not update the API token");
    expect(messageText(project().apiTokenStatus)).not.toContain("new-credential");
    expect(project().apiTokenConfigured).toBe(true);
    expect(project().apiTokenDraft).toBe("new-credential");
    expect(project().savedProjects).toEqual([row("previous")]);
    expect(project().activeProjectId).toBe("previous");
    expect(requestDiagnostics).not.toHaveBeenCalled();
    listing.resolve([row("previous"), row("additional")]);
    await listing.done;
    expect(vi.mocked(listProjectsRequest).mock.calls[0][0]?.signal?.aborted).toBe(false);
    expect(project().savedProjects).toEqual([row("previous"), row("additional")]);
  } finally {
    blocked.mockRestore();
  }
});

const health = { status: "ok", service: "test", version: "1", git_sha: "test", environment: "test" };
const writeAccess = { auth: { enabled: true, session_can_write: true } } as ApiDiagnosticsResponse;
const readAccess = { auth: { enabled: true, session_can_write: false } } as ApiDiagnosticsResponse;

it.each(["guest offline", "guest diagnostics failed", "guest gained write", "writer offline", "writer lost access",
  "writer replaced", "writer rechecked", "unconfirmed"])(
  "downloads the PDF once and only records an export in the same confirmed write session (%s)",
  async scenario => {
    const saved = row("report");
    const guest = scenario.startsWith("guest");
    vi.mocked(requestHealth).mockResolvedValue(health);
    vi.mocked(requestDiagnostics).mockResolvedValue(guest ? readAccess : writeAccess);
    vi.mocked(listProjectsRequest).mockResolvedValue([saved]);
    if (scenario !== "unconfirmed") await project().refreshBackendState({ includeProjects: false });
    useProjectStore.setState({ activeProjectId: saved.id, savedProjects: [saved] });
    const file = { blob: new Blob(["report"]), filename: "report.pdf" };
    let release!: (result: typeof file) => void;
    vi.mocked(downloadProjectReportPdfRequest).mockReturnValueOnce(new Promise(resolve => { release = resolve; }));
    vi.mocked(recordProjectExportRequest).mockResolvedValueOnce({
      ...saved, payload: buildApiPayload(cloneInitialState()), last_exported_at: "2026-03-07T13:00:00Z"
    });
    vi.mocked(loadProjectHistoryRequest).mockResolvedValueOnce({
      project_id: saved.id,
      analysis_total: 0, analysis_limit: 3, analysis_offset: 0, analysis_runs: [],
      export_total: 0, export_limit: 3, export_offset: 0, export_events: []
    });

    const exporting = project().exportProjectPdf(saved.id, "run-1");
    if (scenario.endsWith("offline")) {
      vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Offline"));
      await project().loadBackendHealth();
    } else if (scenario === "guest diagnostics failed") {
      vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Unavailable"));
      await project().loadBackendDiagnostics();
    } else if (scenario === "writer replaced") {
      project().updateApiTokenDraft("replacement");
      await project().saveRuntimeApiToken();
    } else if (scenario !== "unconfirmed") {
      vi.mocked(requestDiagnostics).mockResolvedValueOnce(scenario === "writer lost access" ? readAccess : { ...writeAccess });
      await project().loadBackendDiagnostics();
    }
    release(file);
    const message = await exporting;
    const recorded = scenario === "writer rechecked";
    expect(downloadFile).toHaveBeenCalledExactlyOnceWith(file.blob, file.filename, "application/pdf");
    expect(downloadProjectReportPdfRequest).toHaveBeenCalledExactlyOnceWith(saved.id, "run-1");
    expect(recordProjectExportRequest).toHaveBeenCalledTimes(recorded ? 1 : 0);
    expect(loadProjectHistoryRequest).toHaveBeenCalledTimes(recorded ? 1 : 0);
    expect(message).toBe(recorded ? "Exported report as PDF and updated project export metadata." : "Exported report as PDF.");
    expect(project().projectError).toBe("");
    expect(project().projectHistoryError).toBe("");
    expect(project().activeProject?.last_exported_at).toBe(recorded ? "2026-03-07T13:00:00Z" : undefined);
  }
);

it.each(["success", "failure"])("keeps the download but ignores the previous session's metadata reply (%s)", async outcome => {
  const saved = row("report");
  const replacement = row(saved.id, "New session");
  vi.mocked(requestHealth).mockResolvedValue(health);
  vi.mocked(requestDiagnostics).mockResolvedValue(writeAccess);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([saved]).mockResolvedValueOnce([replacement]);
  await project().refreshBackendState();
  useProjectStore.setState({ activeProjectId: saved.id });
  vi.mocked(downloadProjectReportPdfRequest).mockResolvedValueOnce({ blob: new Blob(), filename: "report.pdf" });
  let signal!: () => void;
  const started = new Promise<void>(resolve => { signal = resolve; });
  let finish!: () => void;
  vi.mocked(recordProjectExportRequest).mockImplementationOnce(() => new Promise((resolve, reject) => {
    finish = () => outcome === "success"
      ? resolve({ ...saved, payload: buildApiPayload(cloneInitialState()), last_exported_at: "2026-03-07T12:00:00Z" })
      : reject(new Error("Old session failed"));
    signal();
  }));
  const exporting = project().exportProjectPdf(saved.id, "run-1");
  await started;
  project().updateApiTokenDraft("replacement");
  await project().saveRuntimeApiToken();
  project().loadProjectRevision("missing");
  finish();
  const message = await exporting;
  expect(downloadFile).toHaveBeenCalledTimes(1);
  expect(recordProjectExportRequest).toHaveBeenCalledTimes(1);
  expect(loadProjectHistoryRequest).not.toHaveBeenCalled();
  expect(project().savedProjects).toEqual([replacement]);
  expect(project().projectError).toBe("Saved revision not found.");
  expect(message).toBe("Exported report as PDF.");
});

it.each(["save", "clear"] as const)("never publishes the previous writer's access during a token %s", async action => {
  vi.mocked(requestHealth).mockResolvedValue(health);
  vi.mocked(requestDiagnostics).mockResolvedValueOnce(writeAccess).mockResolvedValueOnce(readAccess);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([row("previous")]).mockResolvedValueOnce([]);
  project().updateApiTokenDraft("first");
  await project().saveRuntimeApiToken();
  project().updateApiTokenDraft("replacement");
  expect(project().writeSession).not.toBeNull();
  const previousStatus = project().apiTokenStatus;
  expect(messageText(previousStatus)).toContain("Write-capable backend access");
  const exposed: Array<number | null> = [];
  const unsubscribe = useProjectStore.subscribe(state => {
    if (!state.savedProjects.length &&
        (state.canMutateBackend || state.writeSession !== null || state.apiTokenStatus === previousStatus)) {
      exposed.push(state.writeSession);
    }
  });
  try {
    await (action === "save" ? project().saveRuntimeApiToken() : project().clearRuntimeApiToken());
    expect(exposed).toEqual([]);
    expect(project().isReadOnlySession).toBe(true);
  } finally {
    unsubscribe();
  }
});

it.each(["pending", "unavailable", "recovered"] as const)(
  "ignores an older health reply for the same session while the newest check is %s", async outcome => {
    useProjectStore.setState({ backendDiagnostics: writeAccess });
    let finishOlder!: () => void;
    let finishNewer!: () => void;
    vi.mocked(requestHealth)
      .mockImplementationOnce(() => new Promise((resolve, reject) => {
        finishOlder = () => outcome === "recovered"
          ? reject(new ApiHttpError("Old outage", 503, 60))
          : resolve({ ...health, version: "obsolete" });
      }))
      .mockImplementationOnce(() => new Promise((resolve, reject) => {
        finishNewer = () => outcome === "unavailable"
          ? reject(new ApiHttpError("Current outage", 503, 60))
          : resolve(health);
      }));

    const older = project().loadBackendHealth();
    const newer = project().loadBackendHealth();
    if (outcome !== "pending") {
      finishNewer();
      await newer;
    }
    const current = project();
    finishOlder();
    const stale = await older;
    const afterOlder = project();
    if (outcome === "pending") {
      finishNewer();
      await newer;
    }

    expect(afterOlder).toBe(current);
    expect(stale).toBeNull();
    expect(project()).toMatchObject({
      backendHealth: outcome === "unavailable" ? null : health,
      loadingHealth: false,
      healthError: outcome === "unavailable" ? "Current outage" : "",
      healthRetry: outcome === "unavailable" ? { status: 503, at: expect.any(Number) } : null,
      canUseCompute: outcome !== "unavailable",
      writeSession: outcome === "unavailable" ? null : expect.any(Number)
    });
    expect(requestHealth).toHaveBeenCalledTimes(2);
  }
);

it("does not reload the catalog when an older startup check finishes after the newer refresh", async () => {
  let finishHealth!: (response: ApiHealthResponse) => void;
  vi.mocked(requestHealth)
    .mockReturnValueOnce(new Promise(resolve => { finishHealth = resolve; }))
    .mockResolvedValueOnce(health);
  vi.mocked(requestDiagnostics).mockResolvedValueOnce(writeAccess).mockResolvedValueOnce(readAccess);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([row("current")]).mockResolvedValueOnce([row("obsolete")]);

  const older = project().refreshBackendState();
  await vi.waitFor(() => expect(project().backendDiagnostics).toBe(writeAccess));
  await project().refreshBackendState();
  finishHealth({ ...health, version: "old" });
  await older;

  expect(listProjectsRequest).toHaveBeenCalledTimes(1);
  expect(project().savedProjects).toEqual([row("current")]);
  expect(project().backendDiagnostics).toBe(readAccess);
  expect(project().backendHealth).toBe(health);
});

it.each(["pending", "read-only", "unavailable", "recovered"] as const)(
  "ignores an older diagnostics reply for the same token while the newest check is %s", async outcome => {
    useProjectStore.setState({ backendHealth: health });
    let finishOlder!: () => void;
    let finishNewer!: () => void;
    vi.mocked(requestDiagnostics)
      .mockImplementationOnce(() => new Promise((resolve, reject) => {
        finishOlder = () => outcome === "recovered" ? reject(new Error("Old error")) : resolve(writeAccess);
      }))
      .mockImplementationOnce(() => new Promise((resolve, reject) => {
        finishNewer = () => outcome === "unavailable" ? reject(new Error("Offline"))
          : resolve(outcome === "recovered" ? writeAccess : readAccess);
      }));
    const older = project().loadBackendDiagnostics();
    const newer = project().loadBackendDiagnostics();
    if (outcome !== "pending") {
      finishNewer();
      await newer;
    }
    const current = project();
    finishOlder();
    const stale = await older;
    const afterOlder = project();
    finishNewer();
    await newer;

    expect(afterOlder).toBe(current);
    expect(stale).toBeNull();
    expect(project()).toMatchObject({
      backendDiagnostics: outcome === "unavailable" ? null : outcome === "recovered" ? writeAccess : readAccess,
      loadingDiagnostics: false,
      diagnosticsError: outcome === "unavailable" ? "Offline" : "",
      canMutateBackend: outcome === "recovered"
    });
    expect(requestDiagnostics).toHaveBeenCalledTimes(2);
  }
);

it.each(["read-only", "unavailable", "pending"] as const)(
  "reports current access when a newer check starts during the token's project refresh (%s)", async outcome => {
    vi.mocked(requestHealth).mockResolvedValueOnce(health);
    vi.mocked(requestDiagnostics).mockResolvedValueOnce(writeAccess);
    let loaded!: (rows: SavedProject[]) => void;
    let started!: () => void;
    const listing = new Promise<void>(resolve => { started = resolve; });
    vi.mocked(listProjectsRequest).mockImplementationOnce(() => new Promise(resolve => {
      loaded = resolve;
      started();
    }));
    project().updateApiTokenDraft("session");
    const saving = project().saveRuntimeApiToken();
    await listing;
    let finish!: () => void;
    vi.mocked(requestDiagnostics).mockImplementationOnce(() => new Promise((resolve, reject) => {
      finish = () => outcome === "unavailable" ? reject(new Error("Offline")) : resolve(readAccess);
    }));
    const newer = project().loadBackendDiagnostics();
    if (outcome !== "pending") {
      finish();
      await newer;
    }
    loaded([row("current")]);
    const message = await saving;
    const statusAtSave = project().apiTokenStatus;
    finish();
    await newer;
    expect(message).toContain(outcome === "read-only" ? "remains read-only" : "access is still not confirmed");
    expect(messageText(statusAtSave)).toBe(message);
    expect(messageText(project().apiTokenStatus)).toContain(outcome === "unavailable" ? "access is still not confirmed" : "remains read-only");
    expect(project().writeSession).toBeNull();
    expect(project().savedProjects).toEqual([row("current")]);
    expect(requestDiagnostics).toHaveBeenCalledTimes(2);
  }
);

it.each(["save", "clear"] as const)("ignores late health and diagnostics from a superseded %s", async first => {
  let finishHealth!: (response: ApiHealthResponse) => void;
  let finishDiagnostics!: (response: ApiDiagnosticsResponse) => void;
  vi.mocked(requestHealth)
    .mockReturnValueOnce(new Promise(resolve => { finishHealth = resolve; }))
    .mockResolvedValueOnce(health);
  vi.mocked(requestDiagnostics)
    .mockReturnValueOnce(new Promise(resolve => { finishDiagnostics = resolve; }))
    .mockResolvedValueOnce(readAccess);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([row("current")]).mockResolvedValueOnce([row("obsolete")]);
  project().updateApiTokenDraft("first");
  const older = first === "save" ? project().saveRuntimeApiToken() : project().clearRuntimeApiToken();
  project().updateApiTokenDraft("second");
  const message = await (first === "save" ? project().clearRuntimeApiToken() : project().saveRuntimeApiToken());
  expect(message).toBeTruthy();

  finishHealth({ ...health, version: "old" });
  finishDiagnostics(writeAccess);
  const staleMessage = await older;

  expect(messageText(project().apiTokenStatus)).toBe(message);
  expect(project()).toMatchObject({
    backendHealth: health,
    backendDiagnostics: readAccess,
    canMutateBackend: false,
    savedProjects: [row("current")]
  });
  expect(staleMessage).toBeNull();
  expect(listProjectsRequest).toHaveBeenCalledTimes(1);
});

it("keeps the new session loading without old write access when previous requests fail", async () => {
  useProjectStore.setState({ backendDiagnostics: writeAccess, canMutateBackend: true });
  vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Old health failed"));
  vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Old diagnostics failed"));
  const older = project().refreshBackendState();
  let finishHealth!: (response: ApiHealthResponse) => void;
  let finishDiagnostics!: (response: ApiDiagnosticsResponse) => void;
  vi.mocked(requestHealth).mockReturnValueOnce(new Promise(resolve => { finishHealth = resolve; }));
  vi.mocked(requestDiagnostics).mockReturnValueOnce(new Promise(resolve => { finishDiagnostics = resolve; }));
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([]);
  const clearing = project().clearRuntimeApiToken();
  await older;
  const pending = project();
  finishHealth(health);
  finishDiagnostics(readAccess);
  await clearing;

  expect(pending).toMatchObject({
    loadingHealth: true, loadingDiagnostics: true, healthError: "", diagnosticsError: "",
    backendDiagnostics: null, canMutateBackend: false
  });
});

it("keeps the storage error when an earlier save finishes after a rejected clear", async () => {
  vi.mocked(requestHealth).mockResolvedValueOnce(health);
  vi.mocked(requestDiagnostics).mockResolvedValueOnce(writeAccess);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([row("current")]);
  project().updateApiTokenDraft("current");
  const saving = project().saveRuntimeApiToken();
  const blocked = vi.spyOn(Storage.prototype, "removeItem")
    .mockImplementation(() => { throw new DOMException("Blocked", "SecurityError"); });
  try {
    expect(await project().clearRuntimeApiToken()).toBeNull();
  } finally {
    blocked.mockRestore();
  }
  const staleMessage = await saving;
  expect(messageText(project().apiTokenStatus)).toContain("Could not update the API token");
  expect(staleMessage).toBeNull();
  expect(project().canMutateBackend).toBe(true);
  expect(project().savedProjects).toEqual([row("current")]);
  vi.mocked(requestDiagnostics).mockResolvedValueOnce(readAccess);
  await project().loadBackendDiagnostics();
  expect(messageText(project().apiTokenStatus)).toContain("Could not update the API token");
  expect(project().isReadOnlySession).toBe(true);
});

it.each(["clear", "replace"] as const)("discards a previous session's list on token %s", async (action) => {
  setApiSessionToken("previous-session");
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([row("previous")]);
  await project().loadProjects();
  useProjectStore.setState({ activeProjectId: "previous" });
  const listing = holdProjectList();
  let rejectHealth!: (error: Error) => void;
  vi.mocked(requestHealth).mockReturnValueOnce(new Promise((_resolve, reject) => { rejectHealth = reject; }));
  vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Diagnostics unavailable"));
  project().updateApiTokenDraft("next-session");
  const changingToken = action === "clear" ? project().clearRuntimeApiToken() : project().saveRuntimeApiToken();
  const { savedProjects, loadingProjects } = project();
  listing.resolve([row("previous"), row("other-private-row")]);
  await listing.done;
  rejectHealth(new Error("Health unavailable"));
  await changingToken;

  expect(project().savedProjects).toEqual([]);
  expect({ savedProjects, loadingProjects }).toEqual({ savedProjects: [], loadingProjects: false });
  expect(project().activeProjectId).toBe(action === "clear" ? null : "previous");
  expect(listProjectsRequest).toHaveBeenCalledTimes(2);
});
