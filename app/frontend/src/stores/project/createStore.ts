import { create } from "zustand";

import type { ProjectRecordResponse } from "../../lib/api";
import { deriveProjectState, toSavedProject, upsertSavedProject } from "./helpers";
import { createInitialProjectValues } from "./initialState";
import { createCrudActions } from "./slices/crud";
import { createExportsActions } from "./slices/exports";
import { createHealthAuthActions } from "./slices/healthAuth";
import { createHistoryActions } from "./slices/history";
import { createSelectionActions } from "./slices/selection";
import { createWorkspaceActions } from "./slices/workspace";
import type {
  ProjectLoads,
  ProjectStoreState,
  ProjectStoreValues,
  SyncPersistedProject
} from "./types";

export const useProjectStore = create<ProjectStoreState>((set, get) => {
  const projectLoads: ProjectLoads = { requested: null, selected: null };

  function applyStoreUpdate(
    update:
      | Partial<ProjectStoreValues>
      | ((state: ProjectStoreState) => Partial<ProjectStoreValues>)
  ) {
    const partial = typeof update === "function" ? update(get()) : update;
    // A new project error must never inherit the previous backup's retry behavior.
    if (partial.projectError !== undefined) partial.workspaceErrorSource ??= null;
    const nextState = {
      ...get(),
      ...partial
    };

    const derived = deriveProjectState(nextState);
    partial.writeSession = derived.canUseCompute && derived.canMutateBackend
      ? getSessionVersion()
      : null;
    set({ ...partial, ...derived });
  }

  const syncPersistedProject: SyncPersistedProject = (
    record: ProjectRecordResponse,
    savedSerializedForm: string,
    dirtyState
  ) => {
    const savedProjectId = typeof record.id === "string" ? record.id : null;
    const savedProject = toSavedProject(record);
    const persistedSnapshot =
      record.payload ? JSON.stringify(record.payload) : savedSerializedForm;

    applyStoreUpdate((state) => ({
      activeProjectId: savedProjectId,
      savedProjectSnapshot: persistedSnapshot,
      dirtyState: dirtyState ?? {
        currentSerializedForm: savedSerializedForm,
        savedSerializedForm
      },
      savedProjects: savedProject
        ? changeProjectList((projects) => upsertSavedProject(projects, savedProject))
        : state.savedProjects
    }));

    return { savedProjectId, savedProject };
  };

  const { invalidateSessionRequests, changeProjectList, captureProjectSelection, ...crudActions } =
    createCrudActions(applyStoreUpdate, get, syncPersistedProject, projectLoads, () => getSessionVersion());
  const { getSessionVersion, ...healthAuthActions } = createHealthAuthActions(applyStoreUpdate, get, invalidateSessionRequests);
  return {
    ...createInitialProjectValues(),
    ...createSelectionActions(applyStoreUpdate, get, projectLoads),
    ...crudActions,
    ...healthAuthActions,
    ...createWorkspaceActions(applyStoreUpdate, get, getSessionVersion),
    ...createHistoryActions(applyStoreUpdate, get, getSessionVersion),
    ...createExportsActions(applyStoreUpdate, get, changeProjectList, captureProjectSelection, getSessionVersion)
  };
});
