/** Project analysis history and revision windows. */
import {
  loadProjectAnalysisRunRequest,
  loadProjectHistoryRequest,
  loadProjectRevisionsRequest
} from "../../../lib/api";
import { isTemporaryRefreshError, retryAfterDeadline } from "../../../lib/api/client";
import { hydrateLoadedPayload, serializeProjectDraft, type ProjectHistory } from "../../../lib/experiment";
import { resolveErrorMessage } from "../helpers";
import { initialProjectComparison } from "../initialState";
import type {
  ApplyStoreUpdate,
  ProjectStoreActions,
  ProjectStoreGet
} from "../types";

export function createHistoryActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  getSessionVersion: () => number
): Pick<
  ProjectStoreActions,
  | "openDemoSnapshot"
  | "refreshProjectHistory"
  | "loadMoreAnalysisHistory"
  | "loadMoreExportHistory"
  | "openHistoryRun"
  | "clearHistoryRunSelection"
  | "refreshProjectRevisions"
  | "loadMoreProjectRevisions"
  | "loadProjectRevision"
> {
  return {
    openDemoSnapshot: async ({ id, last_analysis_run_id: linked, has_analysis_snapshot }, canOpen) => {
      if (!linked && !has_analysis_snapshot) return;
      const session = getSessionVersion();
      const isCurrent = () => session === getSessionVersion() && canOpen();

      const validRun = (run: ProjectHistory["analysis_runs"][number]) =>
        run.project_id === id && typeof run.id === "string" && run.id &&
        run.analysis?.calculations?.results && run.analysis.report;

      async function open() {
        if (!isCurrent()) return;
        applyStoreUpdate({ demoSnapshotRetry: null });
        try {
          // Keep the first page for the report. A linked run can be older than that page.
          let history = get().projectHistory;
          if (!history) {
            history = await loadProjectHistoryRequest(id, get().projectHistoryWindow);
            if (!isCurrent()) return;
            if (history.project_id !== id || history.analysis_offset !== 0 ||
                !history.analysis_runs.length || !history.analysis_runs.every(validRun)) {
              throw new SyntaxError("Invalid demo history");
            }
            applyStoreUpdate({ projectHistory: history });
          }
          const runId = linked ?? history.analysis_runs[0].id;
          if (get().openHistoryRun(runId)) return;
          const run = await loadProjectAnalysisRunRequest(id, runId);
          if (run.id !== runId || !validRun(run)) throw new SyntaxError("Invalid demo snapshot");
          if (isCurrent()) get().openHistoryRun(run);
        } catch (error) {
          if (!isCurrent()) return;
          const deadline = retryAfterDeadline(error);
          const pending = {
            deadline,
            resume: () => {
              if (get().demoSnapshotRetry === pending && (!deadline || deadline.at <= Date.now())) void open();
            }
          };
          applyStoreUpdate({ demoSnapshotRetry: pending });
        }
      }
      await open();
    },
    refreshProjectHistory: async (projectId, silent = false, overrides, offsets) => {
      if (get().activeProjectId !== projectId) {
        return false;
      }
      const nextWindow = {
        analysisLimit: overrides?.analysisLimit ?? get().projectHistoryWindow.analysisLimit,
        exportLimit: overrides?.exportLimit ?? get().projectHistoryWindow.exportLimit
      };
      // Every refresh publishes its own window. Opening or resetting a project replaces it.
      const isCurrent = () =>
        get().activeProjectId === projectId && get().projectHistoryWindow === nextWindow;

      applyStoreUpdate({
        projectHistoryWindow: nextWindow,
        projectHistoryError: "",
        ...(silent ? {} : { loadingProjectHistory: true })
      });

      try {
        const history = await loadProjectHistoryRequest(projectId, {
          analysisLimit: nextWindow.analysisLimit,
          exportLimit: nextWindow.exportLimit,
          analysisOffset: offsets?.analysisOffset,
          exportOffset: offsets?.exportOffset
        });
        if (!isCurrent()) {
          return false;
        }
        const selected = get().selectedHistoryRun;
        const pageIsPartial = history.analysis_runs.length < history.analysis_total;
        const updatedSelection = selected && selected.project_id === projectId
          ? history.analysis_runs.find(run => run.id === selected.id) ?? (pageIsPartial ? selected : null)
          : null;
        applyStoreUpdate({ projectHistory: history, selectedHistoryRun: updatedSelection });
        return true;
      } catch (error) {
        if (!isCurrent()) {
          return false;
        }
        applyStoreUpdate({
          ...(!isTemporaryRefreshError(error) && { projectHistory: null, selectedHistoryRun: null }),
          projectHistoryError: resolveErrorMessage(error, "Unexpected project history error")
        });
        return false;
      } finally {
        if (isCurrent() && get().loadingProjectHistory) {
          applyStoreUpdate({ loadingProjectHistory: false });
        }
      }
    },
    loadMoreAnalysisHistory: async (projectId) => {
      return await get().refreshProjectHistory(projectId, false, {
        analysisLimit: get().projectHistoryWindow.analysisLimit + 5
      });
    },
    loadMoreExportHistory: async (projectId) => {
      return await get().refreshProjectHistory(projectId, false, {
        exportLimit: get().projectHistoryWindow.exportLimit + 5
      });
    },
    openHistoryRun: (run) => {
      const { projectHistory, activeProjectId } = get();
      const targetRun = typeof run === "string" ? projectHistory?.analysis_runs.find(row => row.id === run) : run;
      if (!targetRun || targetRun.project_id !== activeProjectId) {
        return false;
      }

      applyStoreUpdate({
        selectedHistoryRun: targetRun,
        ...initialProjectComparison
      });
      return true;
    },
    clearHistoryRunSelection: () => {
      const { selectedHistoryRunId, comparingProjectId } = get();
      if (!selectedHistoryRunId) {
        return false;
      }

      applyStoreUpdate({
        selectedHistoryRun: null,
        ...(comparingProjectId !== null && { loadingProjectComparison: false, comparingProjectId: null })
      });
      return true;
    },

    // Revisions
    refreshProjectRevisions: async (projectId, silent = false, overrides, options) => {
      if (get().activeProjectId !== projectId) {
        return false;
      }
      const nextWindow = {
        limit: overrides?.limit ?? get().projectRevisionWindow.limit
      };
      const isCurrent = () =>
        get().activeProjectId === projectId && get().projectRevisionWindow === nextWindow;

      applyStoreUpdate({
        projectRevisionWindow: nextWindow,
        projectRevisionsError: "",
        ...(silent ? {} : { loadingProjectRevisions: true })
      });

      try {
        const revisions = await loadProjectRevisionsRequest(projectId, {
          limit: nextWindow.limit,
          offset: options?.offset
        });
        if (!isCurrent()) {
          return false;
        }
        applyStoreUpdate({ projectRevisions: revisions });
        return true;
      } catch (error) {
        if (!isCurrent()) {
          return false;
        }
        applyStoreUpdate({
          ...(!isTemporaryRefreshError(error) && { projectRevisions: null }),
          projectRevisionsError: resolveErrorMessage(error, "Unexpected project revision error")
        });
        return false;
      } finally {
        if (isCurrent() && get().loadingProjectRevisions) {
          applyStoreUpdate({ loadingProjectRevisions: false });
        }
      }
    },
    loadMoreProjectRevisions: async (projectId) => {
      return await get().refreshProjectRevisions(projectId, false, {
        limit: get().projectRevisionWindow.limit + 5
      });
    },
    loadProjectRevision: (revisionId) => {
      get().clearProjectError();
      const revision = get().projectRevisions?.revisions.find((item) => item.id === revisionId);

      if (!revision) {
        applyStoreUpdate({
          projectError: "Saved revision not found."
        });
        return null;
      }

      const draft = hydrateLoadedPayload(revision.payload);
      applyStoreUpdate((state) => ({
        selectedHistoryRun: null,
        ...initialProjectComparison,
        dirtyState: {
          ...state.dirtyState,
          currentSerializedForm: serializeProjectDraft(draft)
        }
      }));

      return {
        draft,
        message:
          `Loaded ${revision.source.replace("_", " ")} revision from ${revision.created_at}. ` +
          "Save the project to persist it as the latest local version."
      };
    },

  };
}
