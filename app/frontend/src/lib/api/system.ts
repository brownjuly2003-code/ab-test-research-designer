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
  return apiJsonRequest<AuditLogResponse>(path, {
    errorFallback: "Audit log request failed"
  });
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
  return apiBlobRequest(path, {
    errorFallback: "Audit export failed",
    fallbackFilename: "audit-log.csv"
  });
}
