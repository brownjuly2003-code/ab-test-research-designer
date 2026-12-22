/** Selection / dirty-state / comparison-clear actions. */
import { initialProjectComparison } from "../initialState";
import {
  initialProjectHistoryWindow,
  initialProjectRevisionWindow,
  type ApplyStoreUpdate,
  type ProjectLoads,
  type ProjectStoreActions,
  type ProjectStoreGet
} from "../types";

export function createSelectionActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  projectLoads: ProjectLoads
): Pick<
  ProjectStoreActions,
  "clearProjectError" | "clearComparison" | "markDraftChanged" | "resetProjectSelection"
> {
  return {
    clearProjectError: () => {
      applyStoreUpdate({ projectError: "" });
    },
    clearComparison: () => {
      applyStoreUpdate({ ...initialProjectComparison });
    },
    markDraftChanged: (serializedForm) => {
      applyStoreUpdate((state) => ({
        demoSnapshotRetry: null,
        selectedHistoryRun: null,
        ...initialProjectComparison,
        dirtyState:
          serializedForm === undefined
            ? state.dirtyState
            : {
                ...state.dirtyState,
                currentSerializedForm: serializedForm
              }
      }));
    },
    resetProjectSelection: (removedProjectId) => {
      if (removedProjectId === undefined || projectLoads.requested?.projectId === removedProjectId) {
        projectLoads.requested = null;
      }
      if (removedProjectId !== undefined && get().activeProjectId !== removedProjectId) return;
      projectLoads.selected = null;
      applyStoreUpdate({
        activeProjectId: null,
        savedProjectSnapshot: null,
        dirtyState: {
          currentSerializedForm: null,
          savedSerializedForm: null
        },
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
      });
    },

  };
}
