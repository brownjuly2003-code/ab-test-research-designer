// @vitest-environment jsdom

import { beforeEach, expect, it, vi } from "vitest";

import { buildAnalysisResult } from "../components/results/__tests__/resultsTestUtils";
import {
  archiveProjectRequest,
  downloadProjectReportDataRequest,
  downloadProjectReportPdfRequest,
  exportReportRequest,
  listProjectsRequest,
  loadProjectHistoryRequest,
  loadProjectRequest,
  loadProjectRevisionsRequest,
  recordProjectAnalysisRequest,
  recordProjectExportRequest,
  requestDiagnostics,
  requestHealth,
  saveProjectRequest,
  type ProjectRecordResponse
} from "../lib/api";
import { buildApiPayload, cloneInitialState, hydrateLoadedPayload, type SavedObservedResults } from "../lib/experiment";
import type { ApiDiagnosticsResponse } from "../lib/types";
import { useDraftStore } from "./draftStore";
import { downloadFile } from "./project/helpers";
import { useProjectStore } from "./projectStore";

vi.mock("../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/api")>(),
  archiveProjectRequest: vi.fn(),
  deleteProjectRequest: vi.fn(),
  downloadProjectReportDataRequest: vi.fn(),
  downloadProjectReportPdfRequest: vi.fn(),
  exportReportRequest: vi.fn(),
  listProjectsRequest: vi.fn(),
  loadProjectRequest: vi.fn(),
  loadProjectHistoryRequest: vi.fn(),
  loadProjectRevisionsRequest: vi.fn(),
  recordProjectAnalysisRequest: vi.fn(),
  recordProjectExportRequest: vi.fn(),
  requestDiagnostics: vi.fn(),
  requestHealth: vi.fn(),
  saveProjectRequest: vi.fn()
}));
vi.mock("./project/helpers", async (importOriginal) => ({
  ...await importOriginal<typeof import("./project/helpers")>(),
  downloadFile: vi.fn()
}));

const project = useProjectStore.getState;
const draft = useDraftStore.getState;
const binaryResults: SavedObservedResults = {
  request: {
    metric_type: "binary",
    binary: { control_conversions: 10, control_users: 100, treatment_conversions: 14, treatment_users: 100 }
  },
  analysis: {
    metric_type: "binary", observed_effect: 4, observed_effect_relative: 40,
    ci_level: 0.95, ci_lower: -5, ci_upper: 13, p_value: 0.38, test_statistic: 0.87,
    is_significant: false, power_achieved: 0.14, verdict: "Inconclusive", interpretation: "Four percentage points."
  }
};

function projectRecord(id: string, name: string): ProjectRecordResponse {
  const form = cloneInitialState();
  form.project.project_name = name;
  return {
    id,
    project_name: name,
    payload: buildApiPayload(form),
    payload_schema_version: 1,
    created_at: "2026-03-07T10:00:00Z",
    updated_at: "2026-03-07T10:00:00Z"
  };
}

function projectHistory(projectId: string) {
  return {
    project_id: projectId,
    analysis_total: 0,
    analysis_limit: 3,
    analysis_offset: 0,
    export_total: 0,
    export_limit: 3,
    export_offset: 0,
    analysis_runs: [],
    export_events: []
  };
}

function deferred<T>() {
  let resolve!: (result: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((complete, fail) => { resolve = complete; reject = fail; });
  return { promise, resolve, reject };
}

async function openProject(id: string, name: string, revisionCount?: number) {
  const record = projectRecord(id, name);
  if (revisionCount !== undefined) {
    record.revision_count = revisionCount;
    record.last_revision_at = record.updated_at;
  }
  vi.mocked(loadProjectRequest).mockResolvedValueOnce(record);
  await project().loadProject(id, (record) => draft().replaceDraft(hydrateLoadedPayload(record.payload)));
}

function renameDraft(name: string) {
  draft().updateDraftField("project.project_name", name);
  project().markDraftChanged(JSON.stringify(buildApiPayload(draft().draft)));
}

async function holdExportMetadata(format: "markdown" | "html" | "pdf") {
  const recording = deferred<ProjectRecordResponse>();
  const started = deferred<void>();
  vi.mocked(recordProjectExportRequest).mockImplementationOnce(() => {
    started.resolve(undefined);
    return recording.promise;
  });
  vi.mocked(exportReportRequest).mockResolvedValue("report");
  vi.mocked(downloadProjectReportPdfRequest).mockResolvedValue({ blob: new Blob(), filename: "report.pdf" });
  const done = format === "pdf"
    ? project().exportProjectPdf("p-1", "run-1")
    : project().exportReport(buildAnalysisResult().report, format, "p-1", "run-1");
  await started.promise;
  return {
    done,
    fail: recording.reject,
    finish(last_exported_at: string) {
      recording.resolve({ ...projectRecord("p-1", "First project"), last_exported_at });
    }
  };
}

beforeEach(() => {
  useProjectStore.setState({
    ...useProjectStore.getInitialState(),
    backendHealth: { status: "ok", service: "test", version: "1", git_sha: "test", environment: "test" },
    backendDiagnostics: { auth: { enabled: false } } as ApiDiagnosticsResponse
  }, true);
  project().resetProjectSelection();
  useDraftStore.setState(useDraftStore.getInitialState(), true);
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.resetAllMocks();
  vi.mocked(requestHealth).mockResolvedValue(project().backendHealth!);
  vi.mocked(requestDiagnostics).mockResolvedValue(project().backendDiagnostics!);
  vi.mocked(loadProjectHistoryRequest).mockImplementation(async (projectId) => projectHistory(projectId));
  vi.mocked(loadProjectRevisionsRequest).mockImplementation(async (projectId) => ({
    project_id: projectId,
    total: 0,
    limit: 3,
    offset: 0,
    revisions: []
  }));
});

it.each([null, "p-1"])("keeps the newly opened draft after a save started on %s", async (originalProjectId) => {
  if (originalProjectId) {
    await openProject(originalProjectId, "Original project");
  }
  renameDraft("Saved project");
  const savedRecord = projectRecord(originalProjectId ?? "p-new", "Saved project");
  const pendingSave = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);

  const saving = project().saveProject(draft().draft, null, null);
  await openProject("p-2", "Second project");
  renameDraft("Second project with unsaved edits");
  const { dirtyState, savedProjectSnapshot } = project();

  pendingSave.resolve(savedRecord);
  const outcome = await saving;

  expect(project().activeProjectId).toBe("p-2");
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().hasUnsavedChanges).toBe(true);
  expect(draft().draft.project.project_name).toBe("Second project with unsaved edits");
  expect(project().projectHistory?.project_id).toBe("p-2");
  expect(project().projectRevisions?.project_id).toBe("p-2");
  expect(project().savedProjects.find(({ id }) => id === savedRecord.id)?.project_name).toBe("Saved project");
  expect(outcome).toBeNull();
});

it.each([2, 3, undefined])("keeps the reopened project's summary when a project save returns revision %s", async (revisionCount) => {
  await openProject("p-2", "Another project");
  await openProject("p-1", "Original project", 1);
  renameDraft("Submitted name");
  const savedRecord = { ...projectRecord("p-1", "Submitted name"), revision_count: revisionCount };
  const pendingSave = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);
  const saving = project().saveProject(draft().draft, null, null);

  await openProject("p-1", "Reopened project", 3);
  renameDraft("Reopened project with unsaved edits");
  const { activeProject, dirtyState, savedProjectSnapshot, savedProjects } = project();
  pendingSave.resolve(savedRecord);

  expect(await saving).toBeNull();
  expect(project().activeProject).toBe(activeProject);
  expect(project().savedProjects).toBe(savedProjects);
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().hasUnsavedChanges).toBe(true);
});

it.each([
  ["archiveProject", "project"], ["deleteProject", "project"],
  ["archiveProject", "observations"], ["deleteProject", "observations"]
] as const)("keeps the result of %s when a committed %s update arrives late", async (remove, kind) => {
  await openProject("p-1", "Original project", 1);
  renameDraft("Saved before removal");
  const pending = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
  const saving = kind === "project"
    ? project().saveProject(draft().draft, buildAnalysisResult(), null)
    : project().saveObservedResults("p-1", binaryResults);
  const archivedAt = "2026-03-07T10:05:00Z";
  vi.mocked(archiveProjectRequest).mockResolvedValueOnce({ id: "p-1", archived: true, archived_at: archivedAt });
  await project()[remove]("p-1");
  const saved = { ...projectRecord("p-1", "Saved before removal"), revision_count: 2 };
  vi.mocked(listProjectsRequest).mockResolvedValueOnce(remove === "archiveProject" ? [{
    ...saved, archived_at: archivedAt, is_archived: true, updated_at: archivedAt
  }] : []);
  pending.resolve(saved);

  expect(await saving).toBeNull();
  expect(project().activeSavedProjects).toEqual([]);
  if (remove === "archiveProject") {
    expect(project().archivedProjects).toMatchObject([{
      project_name: "Saved before removal", revision_count: 2, archived_at: archivedAt, updated_at: archivedAt
    }]);
  } else {
    expect(project().savedProjects).toEqual([]);
  }
  expect(recordProjectAnalysisRequest).not.toHaveBeenCalled();
});

it.each(["project", "observations"] as const)("preserves a newer listed revision when a background %s update returns", async kind => {
  await openProject("p-1", "Original", 1);
  const pending = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
  const saving = kind === "project"
    ? project().saveProject(draft().draft, null, null)
    : project().saveObservedResults("p-1", binaryResults);
  await openProject("p-2", "Other project", 1);
  const newest = { ...projectRecord("p-1", "Newer remote revision"), revision_count: 3 };
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([newest, project().activeProject!]);
  await project().refreshProjects();
  pending.resolve({ ...projectRecord("p-1", "Earlier save"), revision_count: 2 });

  expect(await saving).toBeNull();
  expect(project().savedProjects.find(row => row.id === "p-1")?.project_name).toBe("Newer remote revision");
  expect(project().activeProjectId).toBe("p-2");
});

it("keeps the newly opened project when the previous save finishes recording an analysis", async () => {
  await openProject("p-1", "First project");
  const analysis = buildAnalysisResult();
  const savedRecord = projectRecord("p-1", "First project");
  const recording = deferred<ProjectRecordResponse>();
  const recordingStarted = deferred<void>();
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(savedRecord);
  vi.mocked(recordProjectAnalysisRequest).mockImplementationOnce(() => {
    recordingStarted.resolve(undefined);
    return recording.promise;
  });
  const saving = project().saveProject(draft().draft, analysis, null);
  await recordingStarted.promise;
  await openProject("p-2", "Second project");

  recording.resolve({ ...savedRecord, last_analysis_run_id: "run-1", has_analysis_snapshot: true });
  const outcome = await saving;

  expect(project().activeProjectId).toBe("p-2");
  expect(recordProjectAnalysisRequest).toHaveBeenCalledWith("p-1", analysis);
  expect(project().savedProjects.find(({ id }) => id === "p-1")?.last_analysis_run_id).toBe("run-1");
  expect(outcome).toBeNull();
});

it("does not return a completed save for the previous draft after switching during history refresh", async () => {
  await openProject("p-1", "First project");
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(projectRecord("p-1", "First project"));
  const history = deferred<ReturnType<typeof projectHistory>>();
  const refreshStarted = deferred<void>();
  vi.mocked(loadProjectHistoryRequest).mockImplementationOnce(() => {
    refreshStarted.resolve(undefined);
    return history.promise;
  });
  const saving = project().saveProject(draft().draft, null, null);
  await refreshStarted.promise;
  await openProject("p-2", "Second project");

  history.resolve(projectHistory("p-1"));

  expect(await saving).toBeNull();
  expect(project().projectHistory?.project_id).toBe("p-2");
  expect(project().projectRevisions?.project_id).toBe("p-2");
});

it.each([null, "p-1"])("keeps edits made after submitting the draft for %s", async (projectId) => {
  if (projectId) {
    await openProject(projectId, "First project");
  }
  renameDraft("Submitted name");
  const savedRecord = projectRecord(projectId ?? "p-new", "Submitted name");
  const pendingSave = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);

  const saving = project().saveProject(draft().draft, null, null);
  renameDraft("Name edited while saving");
  const { currentSerializedForm } = project().dirtyState;
  pendingSave.resolve(savedRecord);

  expect((await saving)?.savedProjectId).toBe(savedRecord.id);
  expect(project().activeProjectId).toBe(savedRecord.id);
  expect(project().savedProjectSnapshot).toBe(JSON.stringify(savedRecord.payload));
  expect(project().dirtyState.currentSerializedForm).toBe(currentSerializedForm);
  expect(project().hasUnsavedChanges).toBe(true);
});

it.each(["created", "reopened", "failed"])("ignores an old session's observed results save (%s)", async outcome => {
  const original = projectRecord("p-1", "Original");
  renameDraft(original.project_name);
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(original);
  await project().saveProject(draft().draft, null, null);
  const pending = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
  const saving = project().saveObservedResults("p-1", binaryResults);
  const [submitted] = vi.mocked(saveProjectRequest).mock.calls[1];

  vi.mocked(listProjectsRequest).mockResolvedValueOnce([projectRecord("p-1", "Current")]);
  project().updateApiTokenDraft("replacement");
  await project().saveRuntimeApiToken();
  if (outcome === "reopened") await openProject("p-1", "Current", 2);
  renameDraft("Unsaved edit");
  const currentDraft = draft().draft;
  const { savedProjectSnapshot, dirtyState, savedProjects } = project();
  if (outcome === "failed") pending.reject(new Error("Old session failed"));
  else pending.resolve({ ...original, payload: buildApiPayload(submitted), revision_count: 3 });

  await expect(saving).resolves.toBeNull();
  expect(draft().draft).toBe(currentDraft);
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().savedProjects).toBe(savedProjects);
  expect(project().hasUnsavedChanges).toBe(true);
});

it.each(["project", "observations"])("allows a new save while the previous session's %s save is pending", async kind => {
  await openProject("p-1", "Original");
  const previous = deferred<ProjectRecordResponse>();
  const current = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(previous.promise).mockReturnValueOnce(current.promise);
  const saving = kind === "project"
    ? project().saveProject(draft().draft, null, null)
    : project().saveObservedResults("p-1", binaryResults);
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([projectRecord("p-1", "Current")]);
  project().updateApiTokenDraft("replacement");
  const switching = project().saveRuntimeApiToken();
  expect.soft(project().isSavingProject).toBe(false);
  await switching;
  renameDraft("New edit");
  const next = project().saveProject(draft().draft, null, null);

  previous.resolve(projectRecord("p-1", "Original"));
  expect(await saving).toBeNull();
  expect(project().isSavingProject).toBe(true);
  current.resolve(projectRecord("p-1", "New edit"));
  expect((await next)?.savedProjectId).toBe("p-1");
  expect(project().activeProject?.project_name).toBe("New edit");
  expect(project().isSavingProject).toBe(false);
});

it.each([2, 3, undefined])("keeps the reopened project's baseline and edits when an observed results save returns revision %s", async (revisionCount) => {
  await openProject("p-2", "Another project");
  await openProject("p-1", "Original project", 1);
  const pendingSave = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);
  const saving = project().saveObservedResults("p-1", binaryResults);
  const [submitted] = vi.mocked(saveProjectRequest).mock.calls[0];
  const savedRecord = {
    ...projectRecord("p-1", "Original project"),
    payload: buildApiPayload(submitted),
    revision_count: revisionCount
  };

  await openProject("p-1", "Reopened project", 3);
  renameDraft("Reopened project with unsaved edits");
  const reopenedDraft = draft().draft;
  const { savedProjectSnapshot, dirtyState, savedProjects, projectHistory, projectRevisions } = project();
  pendingSave.resolve(savedRecord);

  expect(await saving).toBeNull();
  expect(project().activeProjectId).toBe("p-1");
  expect(draft().draft).toBe(reopenedDraft);
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().hasUnsavedChanges).toBe(true);
  expect(project().savedProjects).toBe(savedProjects);
  expect(project().projectHistory).toBe(projectHistory);
  expect(project().projectRevisions).toBe(projectRevisions);
  expect(project().isSavingProject).toBe(false);
});

it.each([
  ["project", true],
  ["observed results", true],
  ["project", false]
] as const)(
  "adopts a newer persisted revision after reopening during %s save (dirty: %s)",
  async (kind, expectDirty) => {
    await openProject("p-1", "Original project", 1);
    if (kind === "project" && expectDirty) renameDraft("Submitted name");
    const pendingSave = deferred<ProjectRecordResponse>();
    vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);
    const saving = kind === "project"
      ? project().saveProject(draft().draft, null, null)
      : project().saveObservedResults("p-1", binaryResults);
    const [submitted] = vi.mocked(saveProjectRequest).mock.calls[0];
    const updatedAt = "2026-03-07T10:01:00Z";
    const payload = buildApiPayload(submitted);
    if (kind === "project") payload.additional_context.observed_results = null;
    const savedRecord = {
      ...projectRecord("p-1", submitted.project.project_name),
      payload,
      revision_count: 2,
      last_revision_at: updatedAt,
      updated_at: updatedAt
    };

    await openProject("p-1", "Original project", 1);
    expect(project().hasUnsavedChanges).toBe(false);
    if (kind === "observed results") renameDraft("Edited after reopening");
    const reopenedDraft = draft().draft;
    const { projectHistory, projectRevisions } = project();
    pendingSave.resolve(savedRecord);

    expect(await saving).toBeNull();
    expect(draft().draft).toBe(reopenedDraft);
    expect(project().activeProject).toMatchObject({
      project_name: savedRecord.project_name, revision_count: 2, last_revision_at: updatedAt
    });
    expect(project().savedProjectSnapshot).toBe(JSON.stringify(savedRecord.payload));
    expect(project().dirtyState).toEqual({
      currentSerializedForm: JSON.stringify(buildApiPayload(reopenedDraft)),
      savedSerializedForm: JSON.stringify(buildApiPayload(hydrateLoadedPayload(savedRecord.payload)))
    });
    expect(project().hasUnsavedChanges).toBe(expectDirty);
    expect(project().projectHistory).toBe(projectHistory);
    expect(project().projectRevisions).toBe(projectRevisions);
  }
);

it.each(["load", "save", "edit during save"])("recognizes a reverted field after %s with server defaults", async (kind) => {
  const record = projectRecord("p-1", "Original");
  record.payload.additional_context = { ...record.payload.additional_context, observed_results: null };
  if (kind === "load") {
    vi.mocked(loadProjectRequest).mockResolvedValueOnce(record);
    await project().loadProject("p-1", data => draft().replaceDraft(hydrateLoadedPayload(data.payload)));
  } else {
    await openProject("p-1", "Original");
    const pending = deferred<ProjectRecordResponse>();
    vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
    const saving = project().saveProject(draft().draft, null, null);
    if (kind === "edit during save") renameDraft("Changed");
    pending.resolve(record);
    await saving;
  }
  if (kind !== "edit during save") renameDraft("Changed");
  expect(project().hasUnsavedChanges).toBe(true);
  renameDraft("Original");
  expect(project().hasUnsavedChanges).toBe(false);
  expect(project().savedProjectSnapshot).toBe(JSON.stringify(record.payload));
});

it.each(["reopen", "observed results"])("keeps unfinished weights dirty across a pending %s save", async (kind) => {
  await openProject("p-1", "Traffic plan", 1);
  const pending = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pending.promise);
  const saving = kind === "reopen"
    ? project().saveProject(draft().draft, null, null)
    : project().saveObservedResults("p-1", binaryResults);
  const [submitted] = vi.mocked(saveProjectRequest).mock.calls[0];
  if (kind === "reopen") await openProject("p-1", "Traffic plan", 1);
  draft().updateDraftField("setup.traffic_split", "50,0,50");
  pending.resolve({
    ...projectRecord("p-1", "Traffic plan"),
    payload: buildApiPayload(submitted),
    revision_count: 2
  });
  await saving;
  expect(draft().draft.setup.traffic_split).toBe("50,0,50");
  expect(project().hasUnsavedChanges).toBe(true);
  expect(draft().isDirty).toBe(true);
});

it("keeps the analysis already listed for a newly committed project revision", async () => {
  await openProject("p-1", "Original", 1);
  renameDraft("Saved name");
  const pendingSave = deferred<ProjectRecordResponse>();
  vi.mocked(saveProjectRequest).mockReturnValueOnce(pendingSave.promise);
  const saving = project().saveProject(draft().draft, null, null);

  await openProject("p-1", "Original", 1);
  const record = { ...projectRecord("p-1", "Saved name"), revision_count: 2 };
  const listed = {
    ...project().savedProjects[0], project_name: "Saved name", revision_count: 2,
    last_analysis_run_id: "new-run", has_analysis_snapshot: true, duration_days: 12
  };
  vi.mocked(listProjectsRequest).mockResolvedValueOnce([listed]);
  await project().refreshProjects();
  pendingSave.resolve(record);

  expect(await saving).toBeNull();
  expect(project().savedProjectSnapshot).toBe(JSON.stringify(record.payload));
  expect(project().hasUnsavedChanges).toBe(true);
  expect(project().activeProject).toEqual(listed);
});

it("keeps draft edits made while recording a snapshot during a save", async () => {
  await openProject("p-1", "First project");
  const savedRecord = projectRecord("p-1", "Submitted name");
  const recording = deferred<ProjectRecordResponse>();
  const recordingStarted = deferred<void>();
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(savedRecord);
  vi.mocked(recordProjectAnalysisRequest).mockImplementationOnce(() => {
    recordingStarted.resolve(undefined);
    return recording.promise;
  });
  renameDraft("Submitted name");
  const saving = project().saveProject(draft().draft, buildAnalysisResult(), null);
  await recordingStarted.promise;
  renameDraft("Name edited while recording analysis");
  const { currentSerializedForm } = project().dirtyState;

  recording.resolve({ ...savedRecord, last_analysis_run_id: "run-1" });

  expect((await saving)?.analysisRunId).toBe("run-1");
  expect(project().savedProjectSnapshot).toBe(JSON.stringify(savedRecord.payload));
  expect(project().dirtyState.currentSerializedForm).toBe(currentSerializedForm);
  expect(project().hasUnsavedChanges).toBe(true);
});

it("keeps draft edits made while recording a snapshot after running analysis", async () => {
  await openProject("p-1", "First project");
  const { savedProjectSnapshot } = project();
  const recording = deferred<ProjectRecordResponse>();
  vi.mocked(recordProjectAnalysisRequest).mockReturnValueOnce(recording.promise);

  const saving = project().persistAnalysisSnapshot(buildAnalysisResult());
  renameDraft("Name edited while recording analysis");
  const { currentSerializedForm } = project().dirtyState;
  recording.resolve({ ...projectRecord("p-1", "First project"), last_analysis_run_id: "run-1" });
  await saving;

  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState.currentSerializedForm).toBe(currentSerializedForm);
  expect(project().hasUnsavedChanges).toBe(true);
  expect(project().activeProject?.last_analysis_run_id).toBe("run-1");
});

it.each(["run", "save"] as const)("keeps newer project details when the snapshot from %s arrives late", async (action) => {
  await openProject("p-1", "Original");
  const snapshot = deferred<ProjectRecordResponse>();
  const started = deferred<void>();
  vi.mocked(recordProjectAnalysisRequest).mockImplementationOnce(() => {
    started.resolve(undefined);
    return snapshot.promise;
  });
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(projectRecord("p-1", "Original"));
  const analysis = buildAnalysisResult();
  const pending = action === "run" ? project().persistAnalysisSnapshot(analysis) : project().saveProject(draft().draft, analysis, null);
  await started.promise;
  await openProject("p-1", "Renamed in another tab");
  snapshot.resolve({
    ...projectRecord("p-1", "Original"),
    last_analysis_run_id: "run-1", last_analysis_at: "2026-03-07T12:00:00Z", has_analysis_snapshot: true
  });
  await pending;

  expect(project().activeProject).toMatchObject({
    project_name: "Renamed in another tab", last_analysis_run_id: "run-1", has_analysis_snapshot: true,
    duration_days: analysis.report.calculations.estimated_duration_days
  });
});

it.each([
  { total: 336, days: 15 },
  { total: null, days: 12 }
])("shows the planned $days days on the project card after recording a snapshot", async ({ total, days }) => {
  await openProject("p-1", "Stored plan");
  const analysis = buildAnalysisResult();
  analysis.calculations.sequential_total_sample_size = total;
  analysis.calculations.sequential_duration_days = 15;
  analysis.report.calculations.estimated_duration_days = 9;
  vi.mocked(recordProjectAnalysisRequest).mockResolvedValueOnce({
    ...projectRecord("p-1", "Stored plan"), last_analysis_run_id: "run-1"
  });

  await project().persistAnalysisSnapshot(analysis);
  expect(project().activeProject).toMatchObject({ last_analysis_run_id: "run-1", duration_days: days });
});

it("does not reinsert a deleted project when its recorded snapshot arrives", async () => {
  await openProject("p-1", "Deleted");
  const snapshot = deferred<ProjectRecordResponse>();
  vi.mocked(recordProjectAnalysisRequest).mockReturnValueOnce(snapshot.promise);
  const pending = project().persistAnalysisSnapshot(buildAnalysisResult());
  await project().deleteProject("p-1");
  snapshot.resolve({ ...projectRecord("p-1", "Deleted"), last_analysis_run_id: "run-1" });

  expect(await pending).toBeNull();
  expect(project().savedProjects).toEqual([]);
});

it("keeps the later snapshot when an earlier analysis response arrives last", async () => {
  await openProject("p-1", "Two runs");
  const earlier = deferred<ProjectRecordResponse>();
  const record = { ...projectRecord("p-1", "Two runs"), has_analysis_snapshot: true };
  vi.mocked(recordProjectAnalysisRequest)
    .mockReturnValueOnce(earlier.promise)
    .mockResolvedValueOnce({ ...record, last_analysis_run_id: "later", last_analysis_at: "2026-03-07T12:00:00.000002+00:00" });
  const first = project().persistAnalysisSnapshot(buildAnalysisResult());
  await project().persistAnalysisSnapshot(buildAnalysisResult());
  earlier.resolve({ ...record, last_analysis_run_id: "earlier", last_analysis_at: "2026-03-07T12:00:00.000001+00:00" });
  await first;

  expect(project().activeProject?.last_analysis_run_id).toBe("later");
});

it.each(["markdown", "html"] as const)("keeps the %s download without recording metadata after losing diagnostics", async format => {
  await openProject("p-1", "Stored report");
  const response = deferred<string>();
  vi.mocked(exportReportRequest).mockReturnValueOnce(response.promise);
  const history = project().projectHistory;
  const exporting = project().exportReport(buildAnalysisResult().report, format, "p-1", "run-1");
  useProjectStore.setState({ backendDiagnostics: null });
  project().clearProjectError();
  expect(project().canMutateBackend).toBe(false);
  response.resolve("completed report");
  const message = await exporting;

  expect(downloadFile).toHaveBeenCalledTimes(1);
  expect(recordProjectExportRequest).not.toHaveBeenCalled();
  expect(message).toBe(`Exported report as ${format === "markdown" ? "MD" : "HTML"}.`);
  expect(project().projectHistory).toBe(history);
  expect(project().projectError).toBe("");
});

it.each(["markdown", "html", "pdf"] as const)("keeps the second project's draft and history after a late %s export", async (format) => {
  await openProject("p-1", "First project");
  const exporting = await holdExportMetadata(format);
  await openProject("p-2", "Second project");
  renameDraft("Unsaved second project");
  const { dirtyState, savedProjectSnapshot, projectHistory } = project();
  const exportedAt = "2026-03-07T12:00:00Z";

  exporting.finish(exportedAt);
  await exporting.done;

  expect(downloadFile).toHaveBeenCalledOnce();
  expect(recordProjectExportRequest).toHaveBeenCalledWith("p-1", format, "run-1");
  expect(project().activeProjectId).toBe("p-2");
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().hasUnsavedChanges).toBe(true);
  expect(project().projectHistory).toBe(projectHistory);
  expect(project().savedProjects.find(({ id }) => id === "p-1")?.last_exported_at).toBe(exportedAt);
});

it("keeps a newer save and subsequent typing when metadata from an older report arrives", async () => {
  await openProject("p-1", "First project");
  const exporting = await holdExportMetadata("markdown");
  renameDraft("New saved name");
  vi.mocked(saveProjectRequest).mockResolvedValueOnce(projectRecord("p-1", "New saved name"));
  await project().saveProject(draft().draft, null, null);
  renameDraft("Still typing");
  const { dirtyState, savedProjectSnapshot } = project();

  exporting.finish("2026-03-07T12:00:00Z");
  await exporting.done;

  expect(project().activeProject?.project_name).toBe("New saved name");
  expect(project().savedProjectSnapshot).toBe(savedProjectSnapshot);
  expect(project().dirtyState).toEqual(dirtyState);
  expect(project().hasUnsavedChanges).toBe(true);
});

it("keeps the latest export time when export metadata arrives out of order", async () => {
  await openProject("p-1", "First project");
  const first = await holdExportMetadata("html");
  const second = await holdExportMetadata("pdf");
  const latest = "2026-03-07T12:01:00.000002+00:00";
  second.finish(latest);
  await second.done;
  first.finish("2026-03-07T12:01:00.000001+00:00");
  await first.done;

  expect(project().activeProject?.last_exported_at).toBe(latest);
});

it("keeps the open project's own error if recording another project's export fails", async () => {
  await openProject("p-1", "First project");
  const exporting = await holdExportMetadata("pdf");
  await openProject("p-2", "Second project");
  await project().loadProjectRevision("missing-revision");
  expect(project().projectError).toBe("Saved revision not found.");

  exporting.fail(new Error("First project export failed"));

  expect(await exporting.done).toContain("metadata was not updated");
  expect(project().projectError).toBe("Saved revision not found.");
});

it.each(["markdown", "html", "pdf", "csv", "xlsx"] as const)("keeps the open project's error when a %s download fails after switching projects", async (format) => {
  await openProject("p-1", "First project");
  const response = deferred<never>();
  vi.mocked(exportReportRequest).mockReturnValueOnce(response.promise);
  vi.mocked(downloadProjectReportPdfRequest).mockReturnValueOnce(response.promise);
  vi.mocked(downloadProjectReportDataRequest).mockReturnValueOnce(response.promise);
  let exporting: Promise<string | null>;
  if (format === "markdown" || format === "html") {
    exporting = project().exportReport(buildAnalysisResult().report, format, "p-1", "run-1");
  } else if (format === "pdf") {
    exporting = project().exportProjectPdf("p-1", "run-1");
  } else {
    exporting = project().exportProjectData("p-1", format, "run-1");
  }

  await openProject("p-2", "Second project");
  project().loadProjectRevision("missing-revision");
  response.reject(new Error("First project download failed"));

  expect(await exporting).toBeNull();
  expect(project().projectError).toBe("Saved revision not found.");
  expect(downloadFile).not.toHaveBeenCalled();
  expect(recordProjectExportRequest).not.toHaveBeenCalled();
});

it("reports a download failure for the unsaved analysis still on screen", async () => {
  vi.mocked(exportReportRequest).mockRejectedValueOnce(new Error("Report unavailable"));
  const exported = await project().exportReport(buildAnalysisResult().report, "markdown", null, null);
  expect(exported).toBeNull();
  expect(project().projectError).toBe("Report unavailable");
});

it("keeps a reopened project's error when an older export finishes recording", async () => {
  await openProject("p-1", "First project");
  const exporting = await holdExportMetadata("pdf");
  await openProject("p-1", "First project reopened");
  project().loadProjectRevision("missing-revision");
  exporting.fail(new Error("Older export metadata failed"));

  expect(await exporting.done).toContain("metadata was not updated");
  expect(project().projectError).toBe("Saved revision not found.");
});
