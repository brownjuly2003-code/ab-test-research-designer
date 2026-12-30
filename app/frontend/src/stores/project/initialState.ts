import { hasApiSessionToken } from "../../lib/api";
import { deriveProjectState } from "./helpers";
import {
  initialProjectHistoryWindow,
  initialProjectRevisionWindow,
  type ProjectStoreValues
} from "./types";

export const initialProjectComparison = {
  projectComparison: null,
  projectMultiComparison: null,
  projectComparisonError: "",
  loadingProjectComparison: false,
  comparingProjectId: null
};

export function createInitialProjectValues(): ProjectStoreValues {
  const baseState: Omit<
    ProjectStoreValues,
    | "activeProject"
    | "activeSavedProjects"
    | "archivedProjects"
    | "hasUnsavedChanges"
    | "selectedHistoryRunId"
    | "canMutateBackend"
    | "isReadOnlySession"
    | "canUseCompute"
    | "backendMutationMessage"
  > = {
    loadingHealth: false,
    loadingDiagnostics: false,
    loadingProjects: false,
    deletingProjectId: null,
    restoringProjectId: null,
    isSavingProject: false,
    importingWorkspace: false,
    workspaceImportSubmitted: false,
    workspaceRetry: null,
    exportingWorkspace: false,
    backendHealth: null,
    backendDiagnostics: null,
    writeSession: null,
    healthError: "",
    diagnosticsError: "",
    healthRetry: null,
    diagnosticsRetry: null,
    projectError: "",
    workspaceErrorSource: null,
    savedProjects: [],
    activeProjectId: null,
    savedProjectSnapshot: null,
    dirtyState: {
      currentSerializedForm: null,
      savedSerializedForm: null
    },
    projectHistory: null,
    demoSnapshotRetry: null,
    projectHistoryError: "",
    loadingProjectHistory: false,
    projectHistoryWindow: initialProjectHistoryWindow,
    projectRevisions: null,
    projectRevisionsError: "",
    loadingProjectRevisions: false,
    projectRevisionWindow: initialProjectRevisionWindow,
    selectedHistoryRun: null,
    ...initialProjectComparison,
    apiTokenDraft: "",
    apiTokenConfigured: hasApiSessionToken(),
    apiSession: 0,
    apiTokenStatus: ""
  };

  return {
    ...baseState,
    ...deriveProjectState(baseState)
  };
}
