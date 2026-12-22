import { t } from "../../i18n";
import type { HydratableExperimentInput, MetricType, SavedProject } from "../../lib/experiment";
import type { ProjectStoreValues } from "./types";

export function toSavedProject(project: {
  id?: string;
  project_name?: string;
  hypothesis?: string | null;
  metric_type?: MetricType | null;
  duration_days?: number | null;
  payload?: HydratableExperimentInput;
  created_at?: string;
  updated_at?: string;
  payload_schema_version?: number;
  revision_count?: number;
  last_revision_at?: string | null;
  archived_at?: string | null;
  is_archived?: boolean;
  last_analysis_at?: string | null;
  last_analysis_run_id?: string | null;
  last_exported_at?: string | null;
  has_analysis_snapshot?: boolean;
}): SavedProject | null {
  if (
    typeof project.id !== "string" ||
    typeof project.project_name !== "string" ||
    typeof project.created_at !== "string" ||
    typeof project.updated_at !== "string"
  ) {
    return null;
  }

  return {
    id: project.id,
    project_name: project.project_name,
    hypothesis: project.hypothesis ?? project.payload?.hypothesis?.hypothesis_statement ?? null,
    metric_type: project.metric_type ?? project.payload?.metrics?.metric_type ?? null,
    duration_days: project.duration_days ?? null,
    created_at: project.created_at,
    updated_at: project.updated_at,
    payload_schema_version: project.payload_schema_version ?? 1,
    archived_at: project.archived_at ?? null,
    is_archived: project.is_archived ?? false,
    revision_count: project.revision_count ?? 0,
    last_revision_at: project.last_revision_at ?? null,
    last_analysis_at: project.last_analysis_at ?? null,
    last_analysis_run_id: project.last_analysis_run_id ?? null,
    last_exported_at: project.last_exported_at ?? null,
    has_analysis_snapshot: project.has_analysis_snapshot ?? false
  };
}

export function resolveErrorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export function downloadFile(content: BlobPart, filename: string, type: string) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function upsertSavedProject(projects: SavedProject[], project: SavedProject): SavedProject[] {
  // Imported history can have a duration before the first new save assigns a run ID.
  const previous = projects.find((candidate) => candidate.id === project.id);
  const sameSnapshot = previous && previous.last_analysis_run_id === project.last_analysis_run_id && (
    project.last_analysis_run_id != null ||
    (project.has_analysis_snapshot && previous.has_analysis_snapshot && previous.last_analysis_at === project.last_analysis_at)
  );
  const duration = sameSnapshot ? previous.duration_days : null;
  const updated = { ...project, duration_days: project.duration_days ?? duration ?? null };
  return [updated, ...projects.filter((candidate) => candidate.id !== project.id)].sort((left, right) =>
    right.updated_at.localeCompare(left.updated_at)
  );
}

// Keep the reason for the blocked action stable while the display language changes.
const accessMessages = {
  checking: () => t("backendAccess.checking"),
  unavailable: () => t("backendAccess.unavailable"),
  unconfirmed: () => t("backendAccess.unconfirmed"),
  readOnly: () => t("backendAccess.readOnly")
};

export function deriveProjectState(
  state: Pick<
    ProjectStoreValues,
    | "savedProjects"
    | "activeProjectId"
    | "dirtyState"
    | "selectedHistoryRun"
    | "backendHealth"
    | "backendDiagnostics"
    | "loadingDiagnostics"
    | "workspaceRetry"
  >
): Pick<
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
  | "workspaceRetry"
> {
  const activeProject =
    state.activeProjectId !== null
      ? state.savedProjects.find((project) => project.id === state.activeProjectId) ?? null
      : null;
  const activeSavedProjects = state.savedProjects.filter((project) => !project.is_archived);
  const archivedProjects = state.savedProjects.filter((project) => project.is_archived);
  const hasUnsavedChanges =
    state.activeProjectId !== null &&
    state.dirtyState.savedSerializedForm !== null &&
    state.dirtyState.currentSerializedForm !== state.dirtyState.savedSerializedForm;
  const backendAuth = state.backendDiagnostics?.auth ?? null;
  const canWrite = Boolean(backendAuth && (!backendAuth.enabled || backendAuth.session_can_write));
  const canUseCompute = Boolean(state.backendHealth && backendAuth);
  const backendMutationMessage =
    !state.backendHealth
      ? accessMessages.unavailable
      : !backendAuth
        ? accessMessages.unconfirmed
        : !canWrite
          ? accessMessages.readOnly
          : state.loadingDiagnostics ? accessMessages.checking : "";

  return {
    activeProject,
    activeSavedProjects,
    archivedProjects,
    hasUnsavedChanges,
    selectedHistoryRunId: state.selectedHistoryRun?.id ?? null,
    // Rechecking a writer pauses new writes without losing a file held after a 429.
    canMutateBackend: canWrite && !state.loadingDiagnostics,
    workspaceRetry: canWrite ? state.workspaceRetry : null,
    isReadOnlySession: canUseCompute && !canWrite,
    canUseCompute,
    backendMutationMessage
  };
}
