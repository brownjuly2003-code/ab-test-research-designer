import { useEffect, useMemo, useState } from "react";

import type { MetricType } from "../../lib/types";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";

export type ProjectStatusFilter = "active" | "archived" | "all";
// Derived from the generated contract, not restated: a metric family the backend can save
// must be a family the sidebar can filter by. Spelling the union out by hand is what let a
// saved count project 400 the whole project list.
export type ProjectMetricTypeFilter = "all" | MetricType;
export type ProjectSortBy = "updated_desc" | "name_asc" | "duration_asc";

const MAX_COMPARISON_PROJECTS = 5;
const MIN_COMPARISON_PROJECTS = 2;

/**
 * Saved-project list filtering plus the multi-comparison selection.
 *
 * Lives in the sidebar shell rather than in ProjectsTab: the tab unmounts whenever the
 * operator visits System or API keys, and a search query must survive that round trip.
 */
export function useProjectFilters() {
  const allSavedProjects = useProjectStore((state) => state.savedProjects);
  const compareProjects = useProjectStore((state) => state.compareProjects);
  const showStatus = useAnalysisStore((state) => state.showStatus);

  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [status, setStatus] = useState<ProjectStatusFilter>("active");
  const [metricType, setMetricType] = useState<ProjectMetricTypeFilter>("all");
  const [sortBy, setSortBy] = useState<ProjectSortBy>("updated_desc");
  const [selectedComparisonProjectIds, setSelectedComparisonProjectIds] = useState<string[]>([]);

  useEffect(() => {
    const normalizedQuery = query.trim().toLowerCase();
    if (!normalizedQuery) {
      setAppliedQuery("");
      return;
    }
    const timer = window.setTimeout(() => setAppliedQuery(normalizedQuery), 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  const filteredProjects = useMemo(() => {
    const matches = allSavedProjects.filter((project) => {
      if (status !== "all" && Boolean(project.is_archived) !== (status === "archived")) return false;
      if (metricType !== "all" && project.metric_type !== metricType) return false;
      return !appliedQuery || project.project_name.toLowerCase().includes(appliedQuery)
        || (project.hypothesis ?? "").toLowerCase().includes(appliedQuery);
    });
    return matches.sort((left, right) => {
      if (sortBy === "name_asc") {
        return left.project_name.localeCompare(right.project_name);
      }
      if (sortBy === "duration_asc") {
        return (left.duration_days ?? Number.MAX_SAFE_INTEGER) - (right.duration_days ?? Number.MAX_SAFE_INTEGER);
      }
      return right.updated_at.localeCompare(left.updated_at);
    });
  }, [allSavedProjects, appliedQuery, metricType, sortBy, status]);
  const compareCandidateIds = useMemo(
    () => new Set(filteredProjects
      .filter((project) => project.has_analysis_snapshot && !project.is_archived)
      .map((project) => project.id)),
    [filteredProjects]
  );
  const comparisonLimitReached = selectedComparisonProjectIds.length >= MAX_COMPARISON_PROJECTS;
  const canCompareSelected =
    selectedComparisonProjectIds.length >= MIN_COMPARISON_PROJECTS &&
    selectedComparisonProjectIds.length <= MAX_COMPARISON_PROJECTS;
  const showArchivedSection = status === "active" && !appliedQuery && metricType === "all";

  useEffect(() => {
    setSelectedComparisonProjectIds((current) => {
      const next = current.filter((projectId) => compareCandidateIds.has(projectId));
      return next.length === current.length ? current : next;
    });
  }, [compareCandidateIds]);

  function resetFilters() {
    setQuery("");
    setStatus("active");
    setMetricType("all");
    setSortBy("updated_desc");
  }

  function toggleComparisonSelection(projectId: string, selected: boolean) {
    setSelectedComparisonProjectIds((current) => {
      if (selected) {
        return current.includes(projectId) || current.length >= MAX_COMPARISON_PROJECTS
          ? current
          : [...current, projectId];
      }
      return current.filter((candidateId) => candidateId !== projectId);
    });
  }

  async function onCompareSelectedProjects() {
    if (!canCompareSelected) {
      return;
    }
    const message = await compareProjects(selectedComparisonProjectIds);
    if (message) {
      showStatus(message, "info");
    }
  }

  return {
    query,
    status,
    metricType,
    sortBy,
    setQuery,
    setStatus,
    setMetricType,
    setSortBy,
    resetFilters,
    filteredProjects,
    compareCandidateIds,
    comparisonLimitReached,
    canCompareSelected,
    showArchivedSection,
    selectedComparisonProjectIds,
    toggleComparisonSelection,
    onCompareSelectedProjects
  };
}

export type ProjectFilters = ReturnType<typeof useProjectFilters>;
