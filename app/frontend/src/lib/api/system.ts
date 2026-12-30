/**
 * System / operator surfaces: health, diagnostics, templates, audit log.
 */

import type {
  ApiDiagnosticsResponse,
  ApiHealthResponse,
  AuditLogResponse,
  TemplateDeleteResponse,
  TemplateRecord
} from "../experiment";
import { apiBlobRequest, apiJsonRequest } from "./client";

export type DiagnosticsResponse = ApiDiagnosticsResponse;

export type AuditLogRequestOptions = {
  projectId?: string;
  action?: string;
};

type TemplateListResponse = {
  templates?: TemplateRecord[];
  total?: number;
};

export async function requestHealth(): Promise<ApiHealthResponse> {
  const health = await apiJsonRequest<ApiHealthResponse>("/health", {
    errorFallback: "Health check failed"
  });
  if (health?.status !== "ok" || [health.service, health.version, health.environment].some(field => typeof field !== "string")) {
    throw new SyntaxError("Invalid health response");
  }
  return health;
}

export async function requestDiagnostics(): Promise<ApiDiagnosticsResponse> {
  const data = await apiJsonRequest<ApiDiagnosticsResponse>("/api/v1/diagnostics", {
    errorFallback: "Diagnostics request failed"
  });
  // Missing auth flags must never look like an open backend. The sidebar also
  // reads these sections as soon as diagnostics become available.
  const auth = data?.auth;
  if (
    data?.status !== "ok" ||
    typeof auth?.enabled !== "boolean" ||
    (auth.session_can_write !== undefined && typeof auth.session_can_write !== "boolean") ||
    !Array.isArray(auth.accepted_headers) || !Array.isArray(auth.read_only_methods) ||
    [data.storage, data.frontend, data.llm, data.logging, data.guards, data.runtime].some(
      section => !section || typeof section !== "object" || Array.isArray(section)
    )
  ) {
    throw new SyntaxError("Invalid diagnostics response");
  }
  return data;
}

export async function listTemplatesRequest(): Promise<TemplateRecord[]> {
  const data = await apiJsonRequest<TemplateListResponse>("/api/v1/templates", {
    errorFallback: "Template list request failed"
  });

  return Array.isArray(data.templates) ? data.templates : [];
}

export async function useTemplateRequest(templateId: string): Promise<TemplateRecord> {
  return apiJsonRequest<TemplateRecord>(`/api/v1/templates/${templateId}/use`, {
    method: "POST",
    errorFallback: "Template apply failed"
  });
}

export async function deleteTemplateRequest(templateId: string): Promise<TemplateDeleteResponse> {
  return apiJsonRequest<TemplateDeleteResponse>(`/api/v1/templates/${templateId}`, {
    method: "DELETE",
    errorFallback: "Template delete failed"
  });
}

export async function listAuditLogRequest(options: AuditLogRequestOptions = {}): Promise<AuditLogResponse> {
  const params = new URLSearchParams();
  if (options.projectId) {
    params.set("project_id", options.projectId);
  }
  if (options.action) {
    params.set("action", options.action);
  }
  const path = params.size > 0 ? `/api/v1/audit?${params.toString()}` : "/api/v1/audit";
  const data = await apiJsonRequest<AuditLogResponse>(path, {
    errorFallback: "Audit log request failed"
  });
  // The first page can be shorter than the total, but a positive total always has rows.
  if (
    !Array.isArray(data?.entries) || !Number.isSafeInteger(data.total) ||
    data.total < data.entries.length || (!data.entries.length && data.total !== 0) ||
    !data.entries.every(entry =>
      Number.isSafeInteger(entry?.id) && typeof entry.ts === "string" && Number.isFinite(Date.parse(entry.ts)) &&
      typeof entry.action === "string" && entry.action.trim() &&
      [entry.actor, entry.project_id, entry.project_name].every(value => value == null || typeof value === "string") &&
      (!options.projectId || entry.project_id === options.projectId) &&
      (!options.action || entry.action === options.action)
    ) ||
    new Set(data.entries.map(entry => entry.id)).size !== data.entries.length
  ) {
    throw new SyntaxError("Invalid audit log response");
  }
  return data;
}

export async function exportAuditLogRequest(
  options: AuditLogRequestOptions = {}
): Promise<{ blob: Blob; filename: string }> {
  const params = new URLSearchParams();
  if (options.projectId) {
    params.set("project_id", options.projectId);
  }
  if (options.action) {
    params.set("action", options.action);
  }
  const path = params.size > 0 ? `/api/v1/audit/export?${params.toString()}` : "/api/v1/audit/export";
  const file = await apiBlobRequest(path, {
    errorFallback: "Audit export failed",
    fallbackFilename: "audit-log.csv"
  });
  // Inspect only the leading columns. Keep the original bytes and any additional fields.
  if (file.blob.type.split(";")[0].trim() !== "text/csv" ||
      !/^ts,action,project_id,project_name,actor(?:,|\r?\n|$)/.test(await file.blob.slice(0, 128).text())) {
    throw new SyntaxError("Invalid audit CSV response");
  }
  return file;
}
