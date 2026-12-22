/** Full workspace backup export / import. */
import { t } from "../../../i18n";
import {
  exportWorkspaceJsonRequest,
  importWorkspaceRequest,
  validateWorkspaceRequest,
  type WorkspaceExportResponse,
  type WorkspaceValidationSummary
} from "../../../lib/api";
import { ApiHttpError, retryAfterDeadline } from "../../../lib/api/client";
import { downloadFile, resolveErrorMessage } from "../helpers";
import type {
  ApplyStoreUpdate,
  ProjectStoreActions,
  ProjectStoreGet
} from "../types";

function matchesBackup(backup: WorkspaceExportResponse, validation: WorkspaceValidationSummary) {
  const integrity = backup?.integrity;
  const sections = ["projects", "analysis_runs", "export_events", "project_revisions"] as const;
  const { signature_verified = false } = validation ?? {};
  return validation?.status === "valid" && validation.schema_version === (backup?.schema_version ?? 3) &&
    typeof validation.checksum_sha256 === "string" && /^[a-f\d]{64}$/i.test(validation.checksum_sha256) &&
    (integrity ? validation.checksum_sha256 === integrity.checksum_sha256?.trim() : validation.schema_version === 1) &&
    signature_verified === Boolean(integrity?.signature_hmac_sha256?.trim()) &&
    sections.every(key => {
      const records = key === "project_revisions" ? backup[key] ?? [] : backup[key];
      return Array.isArray(records) && validation.counts?.[key] === records.length;
    });
}

export function createWorkspaceActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  getSessionVersion: () => number
): Pick<ProjectStoreActions, "exportWorkspace" | "importWorkspace"> {
  return {
    exportWorkspace: async () => {
      const session = getSessionVersion();
      applyStoreUpdate({ exportingWorkspace: true, projectError: "" });

      try {
        const raw = await exportWorkspaceJsonRequest();
        if (session !== getSessionVersion()) return null;
        const bundle: WorkspaceExportResponse = JSON.parse(raw);
        const safeTimestamp = bundle.generated_at.replace(/[:]/g, "-");
        downloadFile(
          raw,
          `ab-test-workspace-${safeTimestamp}.json`,
          "application/json"
        );
        const signedBackup = Boolean(bundle.integrity?.signature_hmac_sha256);
        return `Exported ${signedBackup ? "signed " : ""}workspace backup with ${String(bundle.projects.length)} project(s).`;
      } catch (error) {
        if (session !== getSessionVersion()) return null;
        applyStoreUpdate({
          projectError: resolveErrorMessage(error, "Unexpected workspace export error")
        });
        return null;
      } finally {
        if (session === getSessionVersion()) applyStoreUpdate({ exportingWorkspace: false });
      }
    },
    importWorkspace: async (source, { refreshSidebar = true } = {}) => {
      if (get().importingWorkspace || get().workspaceRetry) return null;
      const session = getSessionVersion();
      let raw: string | undefined;
      let validation: WorkspaceValidationSummary | undefined;

      function checkAccess() {
        if (session !== getSessionVersion() || !get().canMutateBackend) {
          throw new Error(t("sidebarPanel.workspaceBackup.accessChanged"));
        }
      }

      async function restore() {
        checkAccess();
        applyStoreUpdate({ importingWorkspace: true, workspaceRetry: null, projectError: "" });
        raw ??= typeof source === "string" ? source : await source.text();
        checkAccess();
        if (!validation) {
          const backup: WorkspaceExportResponse = JSON.parse(raw);
          const reply = await validateWorkspaceRequest(raw);
          checkAccess();
          if (!matchesBackup(backup, reply)) {
            throw new Error(t("sidebarPanel.workspaceBackup.validationUnconfirmed"));
          }
          validation = reply;
        }
        // A lost response can follow a committed write. Reconcile the project list
        // and warn before another attempt creates a second copy.
        const submitted = importWorkspaceRequest(raw);
        applyStoreUpdate({ workspaceImportSubmitted: true });
        const result = await submitted.catch((error: unknown) => {
          if (error instanceof ApiHttpError && error.status && error.status < 500 && error.status !== 408) throw error;
          return null;
        });
        if (session !== getSessionVersion()) return null;
        // Guest cards refresh their own filtered list when the import finishes.
        if (refreshSidebar) {
          await get().refreshProjects();
          if (session !== getSessionVersion()) return null;
          // A manual check can still be running or have revoked access during the write.
          if (get().canMutateBackend) await get().loadBackendDiagnostics();
          if (session !== getSessionVersion()) return null;
        }
        const counts = validation.counts;
        const revisions = result?.imported_project_revisions;
        if (result?.status !== "imported" || result.imported_projects !== counts.projects ||
            result.imported_analysis_runs !== counts.analysis_runs || result.imported_export_events !== counts.export_events ||
            (revisions !== undefined && (!Number.isSafeInteger(revisions) || revisions < counts.project_revisions))) {
          throw new Error(t("sidebarPanel.workspaceBackup.importUnconfirmed"));
        }
        const shortChecksum = validation.checksum_sha256.slice(0, 12);
        const validationLabel = validation.signature_verified ? "Validated signed workspace backup" : "Validated workspace backup";

        return `${validationLabel} (schema v${String(validation.schema_version)}, checksum ${shortChecksum}...). ` +
          `Imported workspace backup: ${String(result.imported_projects)} project(s), ` +
          `${String(result.imported_analysis_runs)} analysis run(s), ` +
          `${String(result.imported_export_events)} export event(s), ` +
          `${String(result.imported_project_revisions ?? 0)} revision(s).`;
      }

      async function attempt(): Promise<string | null> {
        try {
          return await restore();
        } catch (error) {
          if (session !== getSessionVersion()) return null;
          // A 429 is rejected before the route runs. Retain only this file's
          // exact text and completed preflight, and never retry on a timer.
          if (error instanceof ApiHttpError && error.status === 429) {
            const deadline = retryAfterDeadline(error);
            const pending = {
              deadline,
              fileName: typeof source === "string" ? "" : source.name,
              resume: async () => {
                if (get().workspaceRetry !== pending || !get().canMutateBackend || (deadline && deadline.at > Date.now())) return null;
                return attempt();
              },
              cancel: () => {
                if (get().workspaceRetry === pending) applyStoreUpdate({ workspaceRetry: null });
              }
            };
            applyStoreUpdate({ workspaceRetry: pending });
          } else {
            applyStoreUpdate({ projectError: resolveErrorMessage(error, "Unexpected workspace import error") });
          }
          return null;
        } finally {
          if (session === getSessionVersion()) {
            applyStoreUpdate({ importingWorkspace: false, workspaceImportSubmitted: false });
          }
        }
      }
      return attempt();
    }
  };
}
