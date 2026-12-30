/**
 * Workspace backup import/export/validate client.
 */

import type {
  WorkspaceBundle,
  WorkspaceBundleInput,
  WorkspaceImportResponse,
  WorkspaceValidationResponse
} from "../experiment";
import { readJsonText } from "../jsonFile";
import { apiBlobRequest, apiJsonRequest } from "./client";

export type WorkspaceExportResponse = WorkspaceBundle;
export type WorkspaceValidationSummary = WorkspaceValidationResponse;
export type WorkspaceImportSummary = WorkspaceImportResponse;
type WorkspaceBackupInput = WorkspaceBundleInput | WorkspaceBundle | string;

export async function exportWorkspaceRequest(): Promise<WorkspaceBundle> {
  return apiJsonRequest<WorkspaceBundle>("/api/v1/workspace/export", {
    errorFallback: "Workspace export failed"
  });
}

export async function exportWorkspaceJsonRequest(): Promise<string> {
  const { blob } = await apiBlobRequest("/api/v1/workspace/export", {
    errorFallback: "Workspace export failed",
    fallbackFilename: "workspace-backup.json"
  });
  return readJsonText(blob);
}

export async function importWorkspaceRequest(
  bundle: WorkspaceBackupInput
): Promise<WorkspaceImportResponse> {
  return apiJsonRequest<WorkspaceImportResponse>("/api/v1/workspace/import", {
    method: "POST",
    body: bundle,
    errorFallback: "Workspace import failed"
  });
}

export async function validateWorkspaceRequest(
  bundle: WorkspaceBackupInput
): Promise<WorkspaceValidationResponse> {
  return apiJsonRequest<WorkspaceValidationResponse>("/api/v1/workspace/validate", {
    method: "POST",
    body: bundle,
    errorFallback: "Workspace validation failed"
  });
}
