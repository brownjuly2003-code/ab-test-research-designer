/**
 * Project CRUD, history, revisions, comparison, and report download client.
 */

import {
  buildApiPayload,
  type ExportFormat,
  type FullPayload,
  type MetricType,
  type MultiProjectComparison,
  type ProjectComparison,
  type ProjectHistory,
  type ProjectRecordPayload,
  type ProjectRevisionHistory,
  type SavedProject
} from "../experiment";
import type {
  AnalysisRunRecord,
  ExportResponse,
  ProjectArchiveResponse as GeneratedProjectArchiveResponse,
  ProjectDeleteResponse as GeneratedProjectDeleteResponse,
  ProjectListResponse as GeneratedProjectListResponse
} from "../generated/api-contract";
import { apiBlobRequest, apiJsonRequest } from "./client";
import type { AnalysisResponse } from "./analysis";

export type ProjectRecordResponse = ProjectRecordPayload;
export type SaveProjectResponse = ProjectRecordPayload;
export type ArchiveProjectResponse = GeneratedProjectArchiveResponse;
export type DeleteProjectResponse = GeneratedProjectDeleteResponse;

export type ProjectHistoryRequestOptions = {
  analysisLimit?: number;
  analysisOffset?: number;
  exportLimit?: number;
  exportOffset?: number;
};

export type ProjectListRequestOptions = {
  allPages?: boolean;
  signal?: AbortSignal;
  includeArchived?: boolean;
  q?: string;
  status?: "active" | "archived" | "all";
  metricType?: MetricType | "all";
  sortBy?: "created_at" | "updated_at" | "name" | "duration_days";
  sortDir?: "asc" | "desc";
  limit?: number;
  offset?: number;
};

export type ProjectRevisionRequestOptions = {
  limit?: number;
  offset?: number;
};

export type CompareMultipleProjectsRequestOptions = {
  includeMonteCarlo?: boolean;
  monteCarloSimulations?: number;
  analysisRunIds?: Record<string, string>;
};

export async function saveProjectRequest(
  form: FullPayload,
  activeProjectId: string | null,
  errorFallback = "Project save failed"
): Promise<SaveProjectResponse> {
  const isUpdate = activeProjectId !== null;
  return apiJsonRequest<SaveProjectResponse>(
    isUpdate ? `/api/v1/projects/${activeProjectId}` : "/api/v1/projects",
    {
      method: isUpdate ? "PUT" : "POST",
      body: buildApiPayload(form),
      errorFallback
    }
  );
}

export async function listProjectsRequest(options: ProjectListRequestOptions = {}): Promise<SavedProject[]> {
  const params = new URLSearchParams();
  if (options.includeArchived) {
    params.set("include_archived", "true");
  }
  if (options.q && options.q.trim().length > 0) {
    params.set("q", options.q.trim());
  }
  if (options.status) {
    params.set("status", options.status);
  }
  if (options.metricType) {
    params.set("metric_type", options.metricType);
  }
  if (options.sortBy) {
    params.set("sort_by", options.sortBy);
  }
  if (options.sortDir) {
    params.set("sort_dir", options.sortDir);
  }
  if (typeof options.limit === "number") {
    params.set("limit", String(options.limit));
  }
  if (typeof options.offset === "number") {
    params.set("offset", String(options.offset));
  }

  const projects = new Map<string, SavedProject>();
  let offset = options.offset ?? 0;
  for (;;) {
    const path = params.size > 0 ? `/api/v1/projects?${params.toString()}` : "/api/v1/projects";
    const page = await apiJsonRequest<GeneratedProjectListResponse>(path, {
      signal: options.signal, errorFallback: "Project list request failed"
    });
    // A completed response may race cancellation. Never start the next page with a new session.
    options.signal?.throwIfAborted();
    // A broken page must not replace the last complete catalog with a partial one.
    const rows = page?.projects;
    if (
      !Array.isArray(rows) ||
      rows.some(row => typeof row?.id !== "string" || typeof row.project_name !== "string") ||
      (page.has_more !== undefined && typeof page.has_more !== "boolean") ||
      (page.offset !== undefined && page.offset !== offset) ||
      (page.has_more && !rows.length)
    ) {
      throw new SyntaxError("Invalid project list response");
    }
    if (!options.allPages) return rows;
    const previousSize = projects.size;
    for (const project of rows) projects.set(project.id, project);
    if (!page.has_more) return Array.from(projects.values());
    // Older responses may omit the offset. Stop if a cache keeps serving the same page.
    if (page.offset === undefined && projects.size === previousSize) {
      throw new SyntaxError("Invalid project list response");
    }
    offset += rows.length;
    params.set("offset", String(offset));
  }
}

export async function loadProjectRequest(projectId: string): Promise<ProjectRecordResponse> {
  return apiJsonRequest<ProjectRecordResponse>(`/api/v1/projects/${projectId}`, {
    errorFallback: "Project load failed"
  });
}

export function loadProjectAnalysisRunRequest(projectId: string, runId: string): Promise<AnalysisRunRecord> {
  return apiJsonRequest<AnalysisRunRecord>(`/api/v1/projects/${projectId}/analysis/${runId}`, {
    errorFallback: "Project analysis snapshot load failed"
  });
}

const HISTORY_PAGE_SIZE = 100;

// A newly saved item can shift a row onto the next page. Count unique IDs toward
// the visible window, and advance the API offset by the actual number returned.
class HistoryWindow<Row extends { id: string }> {
  readonly rows = new Map<string, Row>();
  nextLimit: number;

  constructor(readonly limit: number, public offset: number) {
    this.nextLimit = limit;
  }

  append(page: Row[], total: number) {
    if (!this.nextLimit) return;
    for (const row of page) this.rows.set(row.id, row);
    this.offset += page.length;
    this.nextLimit = page.length
      ? Math.max(0, Math.min(HISTORY_PAGE_SIZE, this.limit - this.rows.size, total - this.offset))
      : 0;
  }
}

export async function loadProjectHistoryRequest(
  projectId: string,
  options: ProjectHistoryRequestOptions = {}
): Promise<ProjectHistory> {
  const params = new URLSearchParams();

  if (typeof options.analysisLimit === "number") {
    params.set("analysis_limit", String(Math.min(options.analysisLimit, HISTORY_PAGE_SIZE)));
  }
  if (typeof options.analysisOffset === "number") {
    params.set("analysis_offset", String(options.analysisOffset));
  }
  if (typeof options.exportLimit === "number") {
    params.set("export_limit", String(Math.min(options.exportLimit, HISTORY_PAGE_SIZE)));
  }
  if (typeof options.exportOffset === "number") {
    params.set("export_offset", String(options.exportOffset));
  }

  const readPage = () => {
    const path = `/api/v1/projects/${projectId}/history${params.size ? `?${params}` : ""}`;
    return apiJsonRequest<ProjectHistory>(path, { errorFallback: "Project history load failed" });
  };
  const first = await readPage();
  const analysisLimit = options.analysisLimit ?? first.analysis_limit;
  const exportLimit = options.exportLimit ?? first.export_limit;
  if (analysisLimit <= HISTORY_PAGE_SIZE && exportLimit <= HISTORY_PAGE_SIZE) return first;

  const runs = new HistoryWindow<ProjectHistory["analysis_runs"][number]>(analysisLimit, first.analysis_offset);
  const exports = new HistoryWindow<ProjectHistory["export_events"][number]>(exportLimit, first.export_offset);
  let page = first;
  runs.append(page.analysis_runs, page.analysis_total);
  exports.append(page.export_events, page.export_total);
  while (runs.nextLimit || exports.nextLimit) {
    // Both limits must be positive. Read past the end of the completed list.
    params.set("analysis_limit", String(runs.nextLimit || 1));
    params.set("analysis_offset", String(runs.nextLimit ? runs.offset : page.analysis_total));
    params.set("export_limit", String(exports.nextLimit || 1));
    params.set("export_offset", String(exports.nextLimit ? exports.offset : page.export_total));
    page = await readPage();
    runs.append(page.analysis_runs, page.analysis_total);
    exports.append(page.export_events, page.export_total);
  }
  return {
    ...first, analysis_total: page.analysis_total, export_total: page.export_total,
    analysis_limit: analysisLimit, export_limit: exportLimit,
    analysis_runs: Array.from(runs.rows.values()), export_events: Array.from(exports.rows.values())
  };
}

export async function loadProjectRevisionsRequest(
  projectId: string,
  options: ProjectRevisionRequestOptions = {}
): Promise<ProjectRevisionHistory> {
  const params = new URLSearchParams();

  if (typeof options.limit === "number") {
    params.set("limit", String(Math.min(options.limit, HISTORY_PAGE_SIZE)));
  }
  if (typeof options.offset === "number") {
    params.set("offset", String(options.offset));
  }

  const readPage = () => {
    const path = `/api/v1/projects/${projectId}/revisions${params.size ? `?${params}` : ""}`;
    return apiJsonRequest<ProjectRevisionHistory>(path, { errorFallback: "Project revision history load failed" });
  };
  const first = await readPage();
  const limit = options.limit ?? first.limit;
  if (limit <= HISTORY_PAGE_SIZE) return first;

  const revisions = new HistoryWindow<ProjectRevisionHistory["revisions"][number]>(limit, first.offset);
  let page = first;
  revisions.append(page.revisions, page.total);
  while (revisions.nextLimit) {
    params.set("limit", String(revisions.nextLimit));
    params.set("offset", String(revisions.offset));
    page = await readPage();
    revisions.append(page.revisions, page.total);
  }
  return { ...first, limit, total: page.total, revisions: Array.from(revisions.rows.values()) };
}

export async function compareProjectsRequest(
  baseProjectId: string,
  candidateProjectId: string,
  baseRunId?: string,
  candidateRunId?: string
): Promise<ProjectComparison> {
  const params = new URLSearchParams({
    base_id: baseProjectId,
    candidate_id: candidateProjectId
  });
  if (baseRunId) {
    params.set("base_run_id", baseRunId);
  }
  if (candidateRunId) {
    params.set("candidate_run_id", candidateRunId);
  }
  return apiJsonRequest<ProjectComparison>(`/api/v1/projects/compare?${params.toString()}`, {
    errorFallback: "Project comparison failed"
  });
}

export async function compareMultipleProjectsRequest(
  projectIds: string[],
  options: CompareMultipleProjectsRequestOptions = {}
): Promise<MultiProjectComparison> {
  const params = new URLSearchParams();
  if (options.includeMonteCarlo) {
    params.set("include_monte_carlo", "true");
    if (typeof options.monteCarloSimulations === "number") {
      params.set("monte_carlo_simulations", String(options.monteCarloSimulations));
    }
  }
  const path = params.size > 0 ? `/api/v1/projects/compare?${params.toString()}` : "/api/v1/projects/compare";
  return apiJsonRequest<MultiProjectComparison>(path, {
    method: "POST",
    body: { project_ids: projectIds, analysis_run_ids: options.analysisRunIds },
    errorFallback: "Project comparison failed"
  });
}

export async function exportComparisonRequest(
  projectIds: string[],
  format: "markdown" | "pdf",
  analysisRunIds?: Record<string, string>
): Promise<string> {
  const data = await apiJsonRequest<ExportResponse>("/api/v1/export/comparison", {
    method: "POST",
    body: { project_ids: projectIds, analysis_run_ids: analysisRunIds, format },
    errorFallback: "Comparison export failed"
  });

  return String(data.content ?? "");
}

export async function archiveProjectRequest(projectId: string): Promise<ArchiveProjectResponse> {
  return apiJsonRequest<ArchiveProjectResponse>(`/api/v1/projects/${projectId}/archive`, {
    method: "POST",
    errorFallback: "Project archive failed"
  });
}

export async function deleteProjectRequest(projectId: string): Promise<DeleteProjectResponse> {
  return apiJsonRequest<DeleteProjectResponse>(`/api/v1/projects/${projectId}`, {
    method: "DELETE",
    errorFallback: "Project delete failed"
  });
}

export async function restoreProjectRequest(projectId: string): Promise<ProjectRecordResponse> {
  return apiJsonRequest<ProjectRecordResponse>(`/api/v1/projects/${projectId}/restore`, {
    method: "POST",
    errorFallback: "Project restore failed"
  });
}

export async function recordProjectAnalysisRequest(
  projectId: string,
  analysis: AnalysisResponse
): Promise<ProjectRecordResponse> {
  return apiJsonRequest<ProjectRecordResponse>(`/api/v1/projects/${projectId}/analysis`, {
    method: "POST",
    body: analysis,
    errorFallback: "Project analysis snapshot update failed"
  });
}

export async function recordProjectExportRequest(
  projectId: string,
  format: ExportFormat,
  analysisRunId: string | null = null
): Promise<ProjectRecordResponse> {
  return apiJsonRequest<ProjectRecordResponse>(`/api/v1/projects/${projectId}/exports`, {
    method: "POST",
    body: { format, analysis_run_id: analysisRunId },
    errorFallback: "Project export metadata update failed"
  });
}

function projectReportPath(projectId: string, format: "pdf" | "csv" | "xlsx", analysisRunId?: string | null): string {
  const path = `/api/v1/projects/${projectId}/report/${format}`;
  return analysisRunId == null ? path : `${path}?${new URLSearchParams({ analysis_run_id: analysisRunId })}`;
}

export async function downloadProjectReportPdfRequest(
  projectId: string,
  analysisRunId?: string | null
): Promise<{ blob: Blob; filename: string }> {
  return apiBlobRequest(projectReportPath(projectId, "pdf", analysisRunId), {
    errorFallback: "PDF export failed",
    fallbackFilename: "experiment-report.pdf"
  });
}

export async function downloadProjectReportDataRequest(
  projectId: string,
  format: "csv" | "xlsx",
  analysisRunId?: string | null
): Promise<{ blob: Blob; filename: string }> {
  const fallbackFilename = format === "csv" ? "experiment-report.csv" : "experiment-report.xlsx";
  return apiBlobRequest(projectReportPath(projectId, format, analysisRunId), {
    errorFallback: `${format.toUpperCase()} export failed`,
    fallbackFilename
  });
}
