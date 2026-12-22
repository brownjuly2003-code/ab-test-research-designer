/** Report/data exports and project comparison. */
import {
  compareMultipleProjectsRequest,
  compareProjectsRequest,
  downloadProjectReportDataRequest,
  downloadProjectReportPdfRequest,
  exportReportRequest,
  recordProjectExportRequest
} from "../../../lib/api";
import type { ExportFormat } from "../../../lib/experiment";
import { downloadFile, resolveErrorMessage } from "../helpers";
import type {
  ApplyStoreUpdate,
  ProjectStoreActions,
  ProjectStoreGet
} from "../types";
import type { ChangeProjectList } from "./crud";

export function createExportsActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  changeProjectList: ChangeProjectList,
  captureProjectSelection: () => () => boolean,
  getSessionVersion: () => number
): Pick<
  ProjectStoreActions,
  | "compareProjects"
  | "compareProject"
  | "exportReport"
  | "exportProjectPdf"
  | "exportProjectData"
> {
  let latestComparisonRequest = 0;

  function beginComparison(comparingProjectId: string | null) {
    const request = ++latestComparisonRequest;
    applyStoreUpdate({ loadingProjectComparison: true, comparingProjectId, projectComparisonError: "" });
    return request;
  }

  function isPendingComparison(request: number) {
    // Project and history selection changes can clear a pending comparison.
    return request === latestComparisonRequest && get().loadingProjectComparison;
  }

  function finishComparison(request: number) {
    if (isPendingComparison(request)) {
      applyStoreUpdate({ loadingProjectComparison: false, comparingProjectId: null });
    }
  }

  async function recordReportExport(
    projectId: string | null,
    format: ExportFormat,
    analysisRunId: string | null,
    label: string,
    writeSession: number | null,
    isCurrent: () => boolean
  ) {
    const downloaded = `Exported report as ${label}.`;
    if (!projectId || writeSession === null || get().writeSession !== writeSession) return downloaded;

    const previousExport = get().savedProjects.find((project) => project.id === projectId)?.last_exported_at;
    try {
      const { last_exported_at: exportedAt } = await recordProjectExportRequest(projectId, format, analysisRunId);
      if (writeSession !== getSessionVersion()) return downloaded;
      if (exportedAt) {
        applyStoreUpdate({
          savedProjects: changeProjectList((projects) => projects.map((project) => {
            if (project.id !== projectId) return project;
            // Concurrent exports return UTC ISO timestamps with microsecond precision.
            if (project.last_exported_at && project.last_exported_at !== previousExport && project.last_exported_at >= exportedAt) {
              return project;
            }
            return { ...project, last_exported_at: exportedAt };
          }))
        });
      }
      await get().refreshProjectHistory(projectId, true);
      if (writeSession !== getSessionVersion()) return downloaded;
      return `Exported report as ${label} and updated project export metadata.`;
    } catch (error) {
      if (writeSession !== getSessionVersion()) return downloaded;
      if (isCurrent() && get().activeProjectId === projectId) {
        const fallback = format === "pdf" ? "Unexpected PDF export metadata error" : "Unexpected export metadata error";
        applyStoreUpdate({ projectError: resolveErrorMessage(error, fallback) });
      }
      return `Exported report as ${label}, but project export metadata was not updated.`;
    }
  }

  async function runExport(fallback: string, download: (isCurrent: () => boolean) => Promise<string>) {
    const sameProject = captureProjectSelection();
    const { selectedHistoryRunId } = get();
    const isCurrent = () => sameProject() && get().selectedHistoryRunId === selectedHistoryRunId;
    get().clearProjectError();
    try {
      return await download(isCurrent);
    } catch (error) {
      if (isCurrent()) applyStoreUpdate({ projectError: resolveErrorMessage(error, fallback) });
      return null;
    }
  }

  return {
    compareProjects: async (projectIds) => {
      if (projectIds.length < 2) {
        return null;
      }

      const request = beginComparison(null);

      try {
        const comparison = await compareMultipleProjectsRequest(projectIds);
        if (!isPendingComparison(request)) return null;
        applyStoreUpdate({
          projectComparison: null,
          projectMultiComparison: comparison
        });
        return `Loaded comparison dashboard for ${projectIds.length} projects.`;
      } catch (error) {
        if (!isPendingComparison(request)) return null;
        applyStoreUpdate({
          projectMultiComparison: null,
          projectComparisonError: resolveErrorMessage(error, "Unexpected project comparison error")
        });
        return null;
      } finally {
        finishComparison(request);
      }
    },
    compareProject: async (candidateProjectId) => {
      const { activeProjectId, selectedHistoryRunId, savedProjects } = get();

      if (!activeProjectId) {
        return null;
      }

      const candidateName = savedProjects.find((project) => project.id === candidateProjectId)?.project_name ?? candidateProjectId;
      const request = beginComparison(candidateProjectId);
      const matchesSelection = () => {
        const current = get();
        return isPendingComparison(request) && current.activeProjectId === activeProjectId &&
          current.selectedHistoryRunId === selectedHistoryRunId;
      };

      try {
        const comparison = await compareProjectsRequest(
          activeProjectId,
          candidateProjectId,
          selectedHistoryRunId ?? undefined
        );
        if (!matchesSelection()) return null;
        applyStoreUpdate({
          projectComparison: comparison,
          projectMultiComparison: null
        });
        return `Loaded saved-project comparison against ${candidateName}.`;
      } catch (error) {
        if (!matchesSelection()) return null;
        applyStoreUpdate({
          projectComparison: null,
          projectMultiComparison: null,
          projectComparisonError: resolveErrorMessage(error, "Unexpected project comparison error")
        });
        return null;
      } finally {
        finishComparison(request);
      }
    },

    // Snapshot
    exportReport: (report, format, exportProjectId, linkedAnalysisRunId) =>
      runExport("Unexpected export error", async (isCurrent) => {
        const { writeSession } = get();
        const extension = format === "markdown" ? "md" : "html";
        const content = await exportReportRequest(report, format);
        downloadFile(
          content,
          `experiment-report.${extension}`,
          format === "markdown" ? "text/markdown" : "text/html"
        );

        return recordReportExport(exportProjectId, format, linkedAnalysisRunId, extension.toUpperCase(), writeSession, isCurrent);
      }),
    exportProjectPdf: (projectId, linkedAnalysisRunId) =>
      runExport("Unexpected PDF export error", async (isCurrent) => {
        const { writeSession } = get();
        const { blob, filename } = await downloadProjectReportPdfRequest(projectId, linkedAnalysisRunId);
        downloadFile(blob, filename, "application/pdf");

        return recordReportExport(projectId, "pdf", linkedAnalysisRunId, "PDF", writeSession, isCurrent);
      }),
    exportProjectData: (projectId, format, linkedAnalysisRunId) =>
      runExport(`Unexpected ${format.toUpperCase()} export error`, async () => {
        const { blob, filename } = await downloadProjectReportDataRequest(projectId, format, linkedAnalysisRunId);
        downloadFile(
          blob,
          filename,
          format === "csv"
            ? "text/csv"
            : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        );
        return `Exported project data as ${format.toUpperCase()}.`;
      })
  };
}
