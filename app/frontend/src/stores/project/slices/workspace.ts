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
import { formatCount } from "../../../lib/formatNumber";
import { JsonEncodingError, readJsonText, stripJsonBom } from "../../../lib/jsonFile";
import { downloadFile, resolveErrorMessage } from "../helpers";
import type {
  ApplyStoreUpdate,
  ProjectStoreActions,
  ProjectStoreGet
} from "../types";

function workspaceCount(section: "projects" | "analysisRuns" | "exportEvents" | "revisions", count: number) {
  return t(`sidebarPanel.workspaceBackup.${section}`, { count, total: formatCount(count) });
}

function workspaceExportError(error: unknown): string {
  if (error instanceof JsonEncodingError) return t("sidebarPanel.workspaceBackup.invalidExportEncoding");
  if (error instanceof ApiHttpError && error.status === 409) {
    switch (error.code) {
      case "workspace_export_incompatible":
        return t("sidebarPanel.workspaceBackup.incompatibleExport");
      case "workspace_project_unknown_analysis_run":
        return t("sidebarPanel.workspaceBackup.missingProjectAnalysis");
      case "workspace_export_unknown_analysis_run":
        return t("sidebarPanel.workspaceBackup.missingExportAnalysis");
    }
  }
  return resolveErrorMessage(error, "Unexpected workspace export error");
}

function workspaceImportError(error: unknown): string {
  if (error instanceof JsonEncodingError) return t("sidebarPanel.workspaceBackup.invalidImportEncoding");
  if (!(error instanceof ApiHttpError)) return resolveErrorMessage(error, "Unexpected workspace import error");
  if (error.status === 413 && error.code === "request_body_too_large") {
    // The API reports the byte limit only in the detail text. Never suggest editing a signed backup.
    const limit = Number(/^Request body exceeds limit of (\d+) bytes(?:\.|$)/.exec(error.message)?.[1]);
    return Number.isSafeInteger(limit) && limit > 0
      ? t("sidebarPanel.workspaceBackup.tooLargeWithLimit", { limit: formatCount(limit) })
      : t("sidebarPanel.workspaceBackup.tooLarge");
  }
  if (error.status === 422 && error.code === "validation_error") {
    return t("sidebarPanel.workspaceBackup.invalidFormat");
  }
  if (error.status !== 400) return error.message;
  switch (error.code) {
    case "workspace_invalid_record":
      return t("sidebarPanel.workspaceBackup.invalidFormat");
    case "workspace_project_version_invalid":
      return t("sidebarPanel.workspaceBackup.invalidProjectVersion");
    case "workspace_schema_unsupported":
      return t("sidebarPanel.workspaceBackup.unsupportedSchema");
    case "workspace_integrity_required":
    case "workspace_integrity_checksum_missing":
      return t("sidebarPanel.workspaceBackup.missingIntegrity");
    case "workspace_integrity_counts_mismatch":
    case "workspace_integrity_checksum_mismatch":
      return t("sidebarPanel.workspaceBackup.integrityMismatch");
    case "workspace_signature_required":
      return t("sidebarPanel.workspaceBackup.signatureRequired");
    case "workspace_signature_mismatch":
      return t("sidebarPanel.workspaceBackup.signatureMismatch");
    case "workspace_signature_verification_unavailable":
      return t("sidebarPanel.workspaceBackup.signatureUnavailable");
    case "workspace_duplicate_project_id":
    case "workspace_duplicate_analysis_run_id":
    case "workspace_duplicate_export_event_id":
    case "workspace_duplicate_project_revision_id":
      return t("sidebarPanel.workspaceBackup.duplicateRecords");
    case "workspace_analysis_unknown_project":
    case "workspace_export_unknown_project":
    case "workspace_revision_unknown_project":
    case "workspace_project_unknown_analysis_run":
    case "workspace_export_unknown_analysis_run":
      return t("sidebarPanel.workspaceBackup.invalidLinks");
    default:
      return error.message;
  }
}

function hasBackupSections(backup: WorkspaceExportResponse, counts?: WorkspaceValidationSummary["counts"]) {
  const sections = ["projects", "analysis_runs", "export_events", "project_revisions"] as const;
  return sections.every(key => {
    const records = key === "project_revisions" && backup[key] === undefined ? [] : backup[key];
    return Array.isArray(records) && (counts === undefined || counts[key] === records.length);
  });
}

function isDigest(value: unknown) {
  return typeof value === "string" && /^[a-f\d]{64}$/i.test(value);
}

// Check the response shape before saving the original JSON. The server verifies
// the checksum and any signature during the import preflight.
function parseWorkspaceExport(raw: string): WorkspaceExportResponse | null {
  let backup: WorkspaceExportResponse;
  try {
    backup = JSON.parse(stripJsonBom(raw));
  } catch {
    return null;
  }
  if (typeof backup?.generated_at !== "string" || !backup.generated_at.trim()) return null;
  const { schema_version = 3, integrity } = backup;
  if (![1, 2, 3].includes(schema_version)) return null;
  if (integrity == null) return schema_version === 1 && hasBackupSections(backup) ? backup : null;
  const { counts, checksum_sha256, signature_hmac_sha256 } = integrity;
  if (!counts || !hasBackupSections(backup, counts) || !isDigest(checksum_sha256)) return null;
  if (signature_hmac_sha256 != null && !isDigest(signature_hmac_sha256)) return null;
  return backup;
}

function matchesBackup(backup: WorkspaceExportResponse, validation: WorkspaceValidationSummary) {
  const integrity = backup?.integrity;
  // Older backups may store the version as a decimal string. Compare the
  // parsed version only here, keeping the signed file intact for import.
  const { schema_version: schema = 3 } = backup ?? {};
  const integer = typeof schema === "string" && /^\p{White_Space}*\+?(\d+(?:_\d+)*)(?:\.0+)?\p{White_Space}*$/u.exec(schema);
  const version = integer ? Number(integer[1].replaceAll("_", "")) : schema;
  const { signature_verified = false } = validation ?? {};
  return validation?.status === "valid" && Number.isSafeInteger(version) && validation.schema_version === version &&
    isDigest(validation.checksum_sha256) &&
    (integrity ? validation.checksum_sha256 === integrity.checksum_sha256?.trim() : validation.schema_version === 1) &&
    signature_verified === Boolean(integrity?.signature_hmac_sha256?.trim()) &&
    validation.counts != null && hasBackupSections(backup, validation.counts);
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
        const bundle = parseWorkspaceExport(raw);
        if (!bundle) throw new Error(t("sidebarPanel.workspaceBackup.invalidExport"));
        const safeTimestamp = bundle.generated_at.replace(/[:]/g, "-");
        downloadFile(
          raw,
          `ab-test-workspace-${safeTimestamp}.json`,
          "application/json"
        );
        const signedBackup = Boolean(bundle.integrity?.signature_hmac_sha256);
        return t(signedBackup ? "sidebarPanel.workspaceBackup.exportedSigned" : "sidebarPanel.workspaceBackup.exported", {
          projects: workspaceCount("projects", bundle.projects.length)
        });
      } catch (error) {
        if (session !== getSessionVersion()) return null;
        applyStoreUpdate({ projectError: workspaceExportError(error), workspaceErrorSource: "export" });
        return null;
      } finally {
        if (session === getSessionVersion()) applyStoreUpdate({ exportingWorkspace: false });
      }
    },
    importWorkspace: async (source, { refreshSidebar = true } = {}) => {
      if (get().importingWorkspace || get().workspaceRetry) return null;
      const session = getSessionVersion();
      let raw: string | undefined;
      let validation: (WorkspaceValidationSummary & { expectedRevisions: number }) | undefined;

      function checkAccess() {
        if (session !== getSessionVersion() || !get().canMutateBackend) {
          throw new Error(t("sidebarPanel.workspaceBackup.accessChanged"));
        }
      }

      async function restore() {
        checkAccess();
        applyStoreUpdate({ importingWorkspace: true, workspaceRetry: null, projectError: "" });
        raw ??= typeof source === "string" ? source : await readJsonText(source);
        checkAccess();
        if (!validation) {
          let backup: WorkspaceExportResponse;
          try {
            backup = JSON.parse(stripJsonBom(raw));
          } catch {
            // The browser's syntax error can include text from the selected file.
            throw new Error(t("sidebarPanel.workspaceBackup.invalidJson"));
          }
          const reply = await validateWorkspaceRequest(raw);
          checkAccess();
          if (!matchesBackup(backup, reply)) {
            throw new Error(t("sidebarPanel.workspaceBackup.validationUnconfirmed"));
          }
          // Import creates one initial revision for each project without history.
          const projectsWithHistory = new Set(backup.project_revisions?.map(revision => revision.project_id));
          const initialRevisions = reply.counts.projects - projectsWithHistory.size;
          validation = { ...reply, expectedRevisions: reply.counts.project_revisions + initialRevisions };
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
            (revisions !== undefined && revisions !== validation.expectedRevisions)) {
          throw new Error(t("sidebarPanel.workspaceBackup.importUnconfirmed"));
        }
        const message = validation.signature_verified
          ? "sidebarPanel.workspaceBackup.importedSigned"
          : "sidebarPanel.workspaceBackup.imported";
        return t(message, {
          schema: validation.schema_version,
          checksum: validation.checksum_sha256.slice(0, 12),
          projects: workspaceCount("projects", result.imported_projects),
          analysisRuns: workspaceCount("analysisRuns", result.imported_analysis_runs),
          exportEvents: workspaceCount("exportEvents", result.imported_export_events),
          revisions: revisions === undefined
            ? t("sidebarPanel.workspaceBackup.revisionsUnavailable")
            : workspaceCount("revisions", revisions)
        });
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
            // Only definite HTTP rejections reach here as ApiHttpError. A lost
            // reply, 408 or 5xx becomes an unconfirmed import above.
            const unconfirmed = get().workspaceImportSubmitted && !(error instanceof ApiHttpError);
            applyStoreUpdate({
              projectError: workspaceImportError(error),
              workspaceErrorSource: unconfirmed ? null : "import"
            });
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
