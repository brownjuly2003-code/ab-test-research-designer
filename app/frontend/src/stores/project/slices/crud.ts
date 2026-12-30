/** Project list CRUD: load/save/archive/delete/restore. */
import { t } from "../../../i18n";
import {
  archiveProjectRequest,
  deleteProjectRequest,
  listProjectsRequest,
  loadProjectRequest,
  recordProjectAnalysisRequest,
  restoreProjectRequest,
  saveProjectRequest,
  type ProjectRecordResponse
} from "../../../lib/api";
import {
  hydrateLoadedPayload,
  serializeProjectDraft,
  type AnalysisResponsePayload,
  type FullPayload,
  type SavedProject
} from "../../../lib/experiment";
import { useDraftStore } from "../../draftStore";
import { plannedDesignSize } from "../../../lib/plannedDesign";
import {
  resolveErrorMessage,
  toSavedProject,
  upsertSavedProject
} from "../helpers";
import { initialProjectComparison } from "../initialState";
import {
  initialProjectHistoryWindow,
  initialProjectRevisionWindow,
  type ApplyStoreUpdate,
  type ProjectLoads,
  type ProjectStoreActions,
  type ProjectStoreGet,
  type SyncPersistedProject
} from "../types";

type ProjectListChange = (projects: SavedProject[]) => SavedProject[];
export type ChangeProjectList = (change: ProjectListChange) => SavedProject[];

export function createCrudActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  syncPersistedProject: SyncPersistedProject,
  projectLoads: ProjectLoads,
  getSessionVersion: () => number
): Pick<
  ProjectStoreActions,
  | "refreshProjects"
  | "loadProjects"
  | "loadProject"
  | "saveObservedResults"
  | "saveProject"
  | "persistAnalysisSnapshot"
  | "archiveProject"
  | "deleteProject"
  | "restoreProject"
> & { invalidateSessionRequests: () => void; changeProjectList: ChangeProjectList; captureProjectSelection: () => () => boolean } {
  let pendingList: { controller: AbortController; changes: ProjectListChange[] } | null = null;
  let loadedRevisionCount: number | undefined;

  const changeProjectList: ChangeProjectList = (change) => {
    pendingList?.changes.push(change);
    return change(get().savedProjects);
  };

  function captureProjectSelection() {
    const { activeProjectId } = get();
    const { draftGeneration } = useDraftStore.getState();
    const selection = projectLoads.selected;
    const session = getSessionVersion();
    return (expectedProjectId = activeProjectId) =>
      session === getSessionVersion() &&
      get().activeProjectId === expectedProjectId &&
      projectLoads.selected === selection &&
      useDraftStore.getState().draftGeneration === draftGeneration;
  }

  async function updateBackgroundProject(record: ProjectRecordResponse, originalId: string | null) {
    if (originalId !== null) {
      const listed = get().savedProjects.find(project => project.id === originalId);
      if (!listed) return false;
      if (listed.is_archived) {
        // The write predates the archive. Read its current name and revision from the archived row.
        await get().refreshProjects();
        return false;
      }
    }
    const savedProject = toSavedProject(record);
    if (savedProject) {
      applyStoreUpdate({
        savedProjects: changeProjectList((projects) => {
          const current = projects.find(project => project.id === savedProject.id);
          const knownRevision = current?.revision_count ?? 0;
          // A refresh may already include this write, later exports or a newer revision.
          if (current?.is_archived || (knownRevision > 0 && knownRevision >= (savedProject.revision_count ?? 0))) {
            return projects;
          }
          return upsertSavedProject(projects, savedProject);
        })
      });
    }
    return true;
  }

  function syncNewerProjectRevision(record: ProjectRecordResponse) {
    const { activeProject } = get();
    const { payload, revision_count: revisionCount } = record;
    if (
      !activeProject || record.id !== activeProject.id || !payload ||
      loadedRevisionCount === undefined || loadedRevisionCount < 1 ||
      revisionCount === undefined || revisionCount <= loadedRevisionCount ||
      revisionCount < (activeProject.revision_count ?? 0)
    ) return;

    // Compare drafts in the same form even when the server adds defaults to the payload.
    const savedSerializedForm = serializeProjectDraft(hydrateLoadedPayload(payload));
    const currentSerializedForm = serializeProjectDraft(useDraftStore.getState().draft);
    // If the list has already seen this commit, it may also have a later analysis or export.
    const latest = revisionCount === activeProject.revision_count ? { ...record, ...activeProject } : record;
    syncPersistedProject(latest, savedSerializedForm, { currentSerializedForm, savedSerializedForm });
  }

  async function recordAnalysisSnapshot(projectId: string, analysis: AnalysisResponsePayload) {
    const session = getSessionVersion();
    const previousRunId = get().savedProjects.find(project => project.id === projectId)?.last_analysis_run_id;
    const record = await recordProjectAnalysisRequest(projectId, analysis);
    if (session !== getSessionVersion()) return null;
    const { last_analysis_at, last_analysis_run_id } = record;
    if (last_analysis_run_id) {
      applyStoreUpdate({
        savedProjects: changeProjectList(projects => projects.map(project => {
          if (project.id !== projectId) return project;
          // Other completed writes may already have put a later run on this row.
          if (project.last_analysis_run_id !== previousRunId && project.last_analysis_at &&
              last_analysis_at && project.last_analysis_at > last_analysis_at) return project;
          return {
            ...project, last_analysis_at, last_analysis_run_id, has_analysis_snapshot: true,
            duration_days: plannedDesignSize(analysis.calculations).estimatedDurationDays
          };
        }))
      });
    }
    return last_analysis_run_id ?? null;
  }

  async function removeProject(projectId: string, action: "archive" | "delete") {
    const session = getSessionVersion();
    const ignored = { deleted: false, deletedActive: false };
    applyStoreUpdate({ projectError: "", deletingProjectId: projectId });
    try {
      let change: ProjectListChange;
      if (action === "archive") {
        const archived = await archiveProjectRequest(projectId);
        const archivedAt = archived?.archived_at ?? new Date().toISOString();
        change = (projects) => {
          const project = projects.find(({ id }) => id === projectId);
          return project
            ? upsertSavedProject(projects, { ...project, archived_at: archivedAt, is_archived: true, updated_at: archivedAt })
            : projects;
        };
      } else {
        await deleteProjectRequest(projectId);
        change = (projects) => projects.filter((project) => project.id !== projectId);
      }
      if (session !== getSessionVersion()) return ignored;
      applyStoreUpdate({ savedProjects: changeProjectList(change) });
      const deletedActive = get().activeProjectId === projectId;
      get().resetProjectSelection(projectId);
      return { deleted: true, deletedActive };
    } catch (error) {
      if (session === getSessionVersion()) {
        applyStoreUpdate({ projectError: resolveErrorMessage(error, `Unexpected project ${action} error`) });
      }
      return ignored;
    } finally {
      if (session === getSessionVersion()) applyStoreUpdate({ deletingProjectId: null });
    }
  }

  return {
    changeProjectList,
    captureProjectSelection,
    invalidateSessionRequests: () => {
      pendingList?.controller.abort();
      pendingList = null;
      projectLoads.requested = projectLoads.selected = null;
      // Rotate the request windows without discarding the displayed report or page sizes.
      // Subscribers must never see a new session with the previous token's diagnostics.
      applyStoreUpdate(state => ({
        backendDiagnostics: null,
        apiSession: getSessionVersion(),
        apiTokenStatus: "",
        savedProjects: [],
        loadingProjects: false,
        isSavingProject: false,
        importingWorkspace: false,
        workspaceImportSubmitted: false,
        exportingWorkspace: false,
        deletingProjectId: null,
        restoringProjectId: null,
        loadingProjectComparison: false,
        comparingProjectId: null,
        demoSnapshotRetry: null,
        projectHistoryWindow: { ...state.projectHistoryWindow },
        projectRevisionWindow: { ...state.projectRevisionWindow },
        loadingProjectHistory: false,
        loadingProjectRevisions: false
      }));
    },
    refreshProjects: async () => {
      pendingList?.controller.abort();
      const controller = new AbortController();
      const { signal } = controller;
      const changes: ProjectListChange[] = [];
      pendingList = { controller, changes };
      applyStoreUpdate({
        projectError: "",
        loadingProjects: true
      });

      try {
        const listed = await listProjectsRequest({ includeArchived: true, allPages: true, signal });
        if (signal.aborted) return true;
        // Replay completed actions against the listed rows, including ids we had not loaded yet.
        applyStoreUpdate({ savedProjects: changes.reduce((rows, change) => change(rows), listed) });
        return true;
      } catch (error) {
        // An obsolete failure must not trigger callers to clear the current request's error.
        if (signal.aborted) return true;
        applyStoreUpdate({
          projectError: resolveErrorMessage(error, "Unexpected project list error")
        });
        return false;
      } finally {
        if (!signal.aborted) {
          pendingList = null;
          applyStoreUpdate({ loadingProjects: false });
        }
      }
    },
    loadProjects: async () => {
      return await get().refreshProjects();
    },
    loadProject: async (projectId, onRecordLoaded, { guest = false } = {}) => {
      const load = { projectId };
      projectLoads.requested = load;
      get().clearProjectError();

      try {
        const data = await loadProjectRequest(projectId);
        if (projectLoads.requested !== load) {
          return null;
        }
        if (guest && (data.id !== projectId || !data.payload?.project)) {
          throw new SyntaxError("Invalid demo project");
        }
        const savedProject = toSavedProject(data);
        const resolvedProjectId = typeof data.id === "string" ? data.id : projectId;
        const loadedForm = serializeProjectDraft(hydrateLoadedPayload(data.payload));
        projectLoads.selected = load;
        loadedRevisionCount = data.revision_count;
        applyStoreUpdate((state) => ({
          activeProjectId: resolvedProjectId,
          savedProjectSnapshot: JSON.stringify(data.payload),
          dirtyState: {
            currentSerializedForm: loadedForm,
            savedSerializedForm: loadedForm
          },
          savedProjects: savedProject
            ? changeProjectList((projects) => upsertSavedProject(projects, savedProject))
            : state.savedProjects,
          projectHistory: null,
          demoSnapshotRetry: null,
          projectHistoryWindow: initialProjectHistoryWindow,
          projectHistoryError: "",
          loadingProjectHistory: false,
          projectRevisions: null,
          projectRevisionWindow: initialProjectRevisionWindow,
          projectRevisionsError: "",
          loadingProjectRevisions: false,
          selectedHistoryRun: null,
          ...initialProjectComparison
        }));

        onRecordLoaded?.(data);
        if (guest) return data;
        const { draftGeneration } = useDraftStore.getState();
        await Promise.all([
          get().refreshProjectHistory(resolvedProjectId, false, initialProjectHistoryWindow),
          get().refreshProjectRevisions(resolvedProjectId, false, initialProjectRevisionWindow)
        ]);

        // A later open only replaces this selection once its project record arrives.
        if (
          projectLoads.selected !== load ||
          get().activeProjectId !== resolvedProjectId ||
          useDraftStore.getState().draftGeneration !== draftGeneration
        ) {
          return null;
        }
        return data;
      } catch (error) {
        if (projectLoads.requested === load) {
          // The guest card owns its retry deadline and localized error.
          if (guest) throw error;
          applyStoreUpdate({
            projectError: resolveErrorMessage(error, "Unexpected project load error")
          });
        }
        return null;
      }
    },
    saveObservedResults: async (projectId, results) => {
      if (get().isSavingProject || get().activeProjectId !== projectId) return null;
      const session = getSessionVersion();
      const selectedLoad = projectLoads.selected;
      const { draft, draftGeneration } = useDraftStore.getState();
      applyStoreUpdate({ isSavingProject: true });
      const withResults = (form: FullPayload): FullPayload => ({
        ...form, additional_context: { ...form.additional_context, observed_results: results }
      });
      try {
        const submitted = withResults(draft);
        const record = await saveProjectRequest(submitted, projectId, t("results.observedResults.validation.saveUnavailable"));
        if (session !== getSessionVersion()) return null;
        if (get().activeProjectId !== projectId) {
          await updateBackgroundProject(record, projectId);
          return null;
        }
        if (projectLoads.selected !== selectedLoad) {
          syncNewerProjectRevision(record);
          return null;
        }

        const current = useDraftStore.getState();
        let updated = current.draft;
        const sameDraft = current.draftGeneration === draftGeneration;
        if (sameDraft) updated = current.draft === draft ? submitted : withResults(current.draft);
        const savedSerializedForm = serializeProjectDraft(submitted);
        const currentSerializedForm = updated === submitted ? savedSerializedForm : serializeProjectDraft(updated);
        if (sameDraft) current.replaceDraft(updated, { markDirty: currentSerializedForm !== savedSerializedForm });
        syncPersistedProject(record, savedSerializedForm, { currentSerializedForm, savedSerializedForm });
        return sameDraft ? record : null;
      } catch (error) {
        if (session !== getSessionVersion()) return null;
        throw error;
      } finally {
        if (session === getSessionVersion()) applyStoreUpdate({ isSavingProject: false });
      }
    },
    saveProject: async (draft, persistedAnalysis, currentAnalysisRunId) => {
      if (get().isSavingProject) return null;
      const { activeProjectId, dirtyState: submittedDirtyState, writeSession } = get();
      const session = getSessionVersion();
      const selectedLoad = projectLoads.selected;
      const isCurrent = captureProjectSelection();

      get().clearProjectError();
      applyStoreUpdate({ isSavingProject: true });

      try {
        const savedSerializedForm = serializeProjectDraft(draft);
        const data = await saveProjectRequest(draft, activeProjectId);
        if (session !== getSessionVersion()) return null;
        const savedProjectId = typeof data.id === "string" ? data.id : null;
        const reopenedSavedProject = projectLoads.selected !== selectedLoad && get().activeProjectId === savedProjectId;
        let refreshListAfterSave = false;
        if (isCurrent()) {
          const { currentSerializedForm } = get().dirtyState;
          const dirtyState = currentSerializedForm === submittedDirtyState.currentSerializedForm
            ? undefined
            : { currentSerializedForm, savedSerializedForm };
          refreshListAfterSave = !syncPersistedProject(data, savedSerializedForm, dirtyState).savedProject;
        } else if (reopenedSavedProject) {
          syncNewerProjectRevision(data);
        } else if (!await updateBackgroundProject(data, activeProjectId)) {
          return null;
        }
        let message = activeProjectId !== null
          ? `Project ${String(data.project_name)} updated locally.`
          : `Project saved locally with id ${String(data.id)}.`;
        let analysisRunId = currentAnalysisRunId;

        if (savedProjectId && persistedAnalysis && currentAnalysisRunId === null) {
          if (writeSession !== null && writeSession === get().writeSession) {
            try {
              analysisRunId = await recordAnalysisSnapshot(savedProjectId, persistedAnalysis);
            } catch (error) {
              if (isCurrent(savedProjectId)) {
                applyStoreUpdate({
                  projectError: resolveErrorMessage(error, "Unexpected analysis snapshot save error")
                });
              }
            }
          }
          message += analysisRunId
            ? " Latest analysis snapshot was recorded for this saved project."
            : " Current analysis is still local until the snapshot is recorded.";
        }

        if (!isCurrent(savedProjectId)) return null;
        if (refreshListAfterSave) {
          await get().refreshProjects();
          if (!isCurrent(savedProjectId)) return null;
        }
        if (savedProjectId) {
          await get().refreshProjectHistory(savedProjectId, true);
          if (!isCurrent(savedProjectId)) return null;
          await get().refreshProjectRevisions(savedProjectId, true);
        }
        if (!isCurrent(savedProjectId)) return null;
        get().clearComparison();

        return {
          message,
          savedProjectId,
          analysisRunId
        };
      } catch (error) {
        if (isCurrent()) {
          applyStoreUpdate({
            projectError: resolveErrorMessage(error, "Unexpected save error")
          });
        }
        return null;
      } finally {
        if (session === getSessionVersion()) applyStoreUpdate({ isSavingProject: false });
      }
    },
    persistAnalysisSnapshot: async (analysisResult, writeSession = get().writeSession) => {
      get().clearProjectError();
      get().markDraftChanged();

      // Stateless analysis stays available even when the original session cannot write.
      const projectId = writeSession !== null && writeSession === get().writeSession ? get().activeProjectId : null;
      if (!projectId || get().hasUnsavedChanges) {
        return {
          message: projectId
            ? t("wizardPanel.status.analysisCompletedUnsavedDraft")
            : t("wizardPanel.status.analysisCompletedGeneric"),
          projectId: null,
          analysisRunId: null
        };
      }

      const isCurrent = captureProjectSelection();
      try {
        const analysisRunId = await recordAnalysisSnapshot(projectId, analysisResult);
        if (!isCurrent()) return null;
        await get().refreshProjectHistory(projectId, true);
        if (!isCurrent()) return null;
        return {
          message: t("wizardPanel.status.analysisCompletedSnapshotSaved"),
          projectId,
          analysisRunId
        };
      } catch (error) {
        if (!isCurrent()) return null;
        applyStoreUpdate({
          projectError: resolveErrorMessage(error, "Unexpected analysis snapshot error")
        });
        return {
          message: t("wizardPanel.status.analysisCompletedSnapshotFailed"),
          projectId,
          analysisRunId: null
        };
      }
    },
    archiveProject: (projectId) => removeProject(projectId, "archive"),
    deleteProject: (projectId) => removeProject(projectId, "delete"),
    restoreProject: async (projectId) => {
      const session = getSessionVersion();
      applyStoreUpdate({ projectError: "", restoringProjectId: projectId });

      try {
        const restored = await restoreProjectRequest(projectId);
        if (session !== getSessionVersion()) return null;
        const savedProject = toSavedProject(restored);
        if (savedProject) {
          applyStoreUpdate({
            savedProjects: changeProjectList((projects) => upsertSavedProject(projects, savedProject))
          });
        }

        return restored;
      } catch (error) {
        if (session === getSessionVersion()) {
          applyStoreUpdate({ projectError: resolveErrorMessage(error, "Unexpected project restore error") });
        }
        return null;
      } finally {
        if (session === getSessionVersion()) applyStoreUpdate({ restoringProjectId: null });
      }
    },

  };
}
