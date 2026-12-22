import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useRetryMessage } from "../hooks/useRetryMessage";
import { isAdminMode } from "../lib/adminMode";
import { listProjectsRequest } from "../lib/api";
import { isTemporaryRefreshError, retryAfterDeadline, type RetryDeadline } from "../lib/api/client";
import type { SavedProject } from "../lib/experiment";
import { useProjectStore } from "../stores/projectStore";
import styles from "./EmptyState.module.css";
import WizardBackendNotice from "./WizardBackendNotice";

const DEMO_PROJECT_PREFIX = "Demo - ";
const DEMO_BATCH_SIZE = 4;

type EmptyStateProps = {
  onNewExperiment: () => void;
  onLoadExample: () => void;
  onImportProject: () => void;
  onOpenDemo: (projectId: string, projectName: string) => Promise<void>;
};

export default function EmptyState({
  onNewExperiment,
  onLoadExample,
  onImportProject,
  onOpenDemo
}: EmptyStateProps) {
  const { t } = useTranslation();
  const [admin] = useState(isAdminMode);
  const canImport = useProjectStore((state) => state.canMutateBackend);
  const isReadOnlySession = useProjectStore((state) => state.isReadOnlySession);
  const importingWorkspace = useProjectStore((state) => state.importingWorkspace || !!state.workspaceRetry);
  const [demoProjects, setDemoProjects] = useState<SavedProject[]>([]);
  const [visibleCount, setVisibleCount] = useState(DEMO_BATCH_SIZE);
  const firstNewCard = useRef<HTMLButtonElement>(null);
  const [openingDemoId, setOpeningDemoId] = useState<string | null>(null);
  const [failedCard, setFailedCard] = useState<{ id: string; retry: RetryDeadline | null } | null>(null);
  const cardWait = useRetryMessage(failedCard?.retry ?? null);
  const [demoFailure, setDemoFailure] = useState<{ retry: RetryDeadline | null; pending: boolean } | null>(null);
  const retryMessage = useRetryMessage(demoFailure?.retry ?? null);
  const [attempt, setAttempt] = useState(0);

  const loadDemos = useEffectEvent(async (signal: AbortSignal) => {
    if (demoFailure?.retry && demoFailure.retry.at > Date.now()) return;
    if (demoFailure) setDemoFailure({ retry: null, pending: true });
    try {
      const projects = await listProjectsRequest({ q: DEMO_PROJECT_PREFIX, allPages: true, signal });
      if (signal.aborted) return;
      setDemoProjects(projects.filter(project => project.project_name.startsWith(DEMO_PROJECT_PREFIX) && !project.is_archived));
      setDemoFailure(null);
    } catch (error) {
      if (signal.aborted) return;
      if (isTemporaryRefreshError(error) || error instanceof SyntaxError) {
        setDemoFailure({ retry: retryAfterDeadline(error), pending: false });
      } else {
        // If read access has gone away, remove even previously visible cards.
        setDemoProjects([]);
        setDemoFailure(null);
      }
    }
  });

  useEffect(() => {
    // Demo cards are the guest landing surface; the operator (`?admin=1`) already
    // has the full project list in the sidebar.
    if (admin || importingWorkspace) {
      return;
    }
    const controller = new AbortController();
    void loadDemos(controller.signal);
    return () => controller.abort();
  }, [admin, importingWorkspace, attempt]);

  useEffect(() => {
    if (visibleCount > DEMO_BATCH_SIZE) firstNewCard.current?.focus();
  }, [visibleCount]);

  async function openDemo(project: SavedProject) {
    if (failedCard?.retry && failedCard.retry.at > Date.now()) return;
    setFailedCard(null);
    setOpeningDemoId(project.id);
    try {
      await onOpenDemo(project.id, project.project_name);
    } catch (error) {
      setFailedCard({ id: project.id, retry: retryAfterDeadline(error) });
    } finally {
      setOpeningDemoId(null);
    }
  }

  function metricTypeLabel(metricType: SavedProject["metric_type"]): string | null {
    if (!metricType) {
      return null;
    }
    return t(`projectListFilters.metricType.${metricType}`);
  }

  const hasDemos = demoProjects.length > 0;

  return (
    <section className={styles.root} aria-label={t("empty_state.ariaLabel")}>
      <div className={styles.copy}>
        <span className={styles.eyebrow}>{t("empty_state.eyebrow")}</span>
        <h1 className={styles.title}>{t("empty_state.title")}</h1>
        <p className={styles.subtitle}>{t("empty_state.subtitle")}</p>

        <div className={styles.actions}>
          <button type="button" className={`btn primary ${styles.primary}`} onClick={onNewExperiment}>
            {t("empty_state.new_experiment")}
          </button>
          <button type="button" className={`btn secondary ${styles.secondary}`} onClick={onLoadExample}>
            {t("empty_state.load_example")}
          </button>
        </div>

        {isReadOnlySession ? null : (
          <button type="button" className={styles.importLink} onClick={onImportProject} disabled={!canImport || importingWorkspace}>
            {t("empty_state.import_project")}
          </button>
        )}
      </div>

      {!admin && <WizardBackendNotice />}

      {demoFailure && (
        <div className="callout">
          <div role="status">
            {demoFailure.pending ? t("sidebarPanel.savedProjects.loading") : t("empty_state.demos.unavailable")}
            {retryMessage && <> {retryMessage}</>}
          </div>
          <div className={styles.actions}>
            <button
              type="button"
              className="btn secondary"
              disabled={demoFailure.pending || importingWorkspace || !!retryMessage}
              onClick={() => setAttempt(value => value + 1)}
            >
              {t("errorBoundary.retry")}
            </button>
          </div>
        </div>
      )}

      {hasDemos ? (
        <section className={styles.demos} aria-label={t("empty_state.demos.heading")}>
          <div className={styles.demosHeading}>
            <h2 className={styles.demosTitle}>{t("empty_state.demos.heading")}</h2>
            <p className={styles.demosSubtitle}>{t("empty_state.demos.subtitle")}</p>
          </div>
          <div className={styles.demoGrid}>
            {demoProjects.slice(0, visibleCount).map((project, index) => (
              <button
                key={project.id}
                ref={index === visibleCount - DEMO_BATCH_SIZE ? firstNewCard : null}
                type="button"
                className={styles.demoCard}
                disabled={openingDemoId !== null || !!cardWait}
                onClick={() => void openDemo(project)}
              >
                <span className={styles.demoTags}>
                  {metricTypeLabel(project.metric_type) ? (
                    <span className={styles.demoTag}>{metricTypeLabel(project.metric_type)}</span>
                  ) : null}
                  {project.has_analysis_snapshot ? (
                    <span className={styles.demoTagQuiet}>{t("empty_state.demos.analyzed")}</span>
                  ) : null}
                </span>
                <span className={styles.demoName}>
                  {project.project_name.slice(DEMO_PROJECT_PREFIX.length) || project.project_name}
                </span>
                {failedCard?.id === project.id
                  ? <span role="status">{cardWait || t("empty_state.demos.openFailed")}</span>
                  : project.hypothesis && <span className={styles.demoHypothesis}>{project.hypothesis}</span>}
                <span className={styles.demoMeta}>
                  {typeof project.duration_days === "number"
                    ? t("empty_state.demos.durationDays", { count: project.duration_days })
                    : null}
                  <span className={styles.demoOpen}>
                    {openingDemoId === project.id ? t("empty_state.demos.opening")
                      : failedCard?.id === project.id ? t("errorBoundary.retry") : t("empty_state.demos.open")}
                  </span>
                </span>
              </button>
            ))}
          </div>
          {visibleCount < demoProjects.length && (
            <div className={styles.actions}>
              <button
                type="button"
                className="btn secondary"
                disabled={openingDemoId !== null}
                onClick={() => setVisibleCount(count => count + DEMO_BATCH_SIZE)}
              >
                {t("empty_state.demos.showMore")}
              </button>
            </div>
          )}
          <p className={styles.facts}>{t("empty_state.facts")}</p>
        </section>
      ) : (
        /* Illustrative sample of the plan the tool produces; decorative, hidden from a11y tree. */
        <aside className={styles.preview} aria-hidden="true">
          <div className={styles.previewSplit}>
            <span className={styles.segA}>A</span>
            <span className={styles.segB}>B</span>
          </div>
          <dl className={styles.previewRows}>
            <div className={styles.previewRow}>
              <dt>{t("results.sample_size_per_variant")}</dt>
              <dd>4,317</dd>
            </div>
            <div className={styles.previewRow}>
              <dt>{t("results.duration_days")}</dt>
              <dd>14</dd>
            </div>
            <div className={styles.previewRow}>
              <dt>{t("results.total_sample_size")}</dt>
              <dd>12,951</dd>
            </div>
          </dl>
        </aside>
      )}
    </section>
  );
}
