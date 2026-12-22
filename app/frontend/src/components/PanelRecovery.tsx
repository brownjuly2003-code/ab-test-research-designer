import { lazy, useState, type ComponentType } from "react";
import { useTranslation } from "react-i18next";

import { t } from "../i18n";
import {
  browserDraftStorageKey,
  buildDraftTransferFile,
  cloneInitialState,
  parseImportedDraft,
  serializeProjectDraft
} from "../lib/experiment";
import { useAnalysisStore } from "../stores/analysisStore";
import { useDraftStore } from "../stores/draftStore";
import { downloadFile } from "../stores/project/helpers";
import { useProjectStore } from "../stores/projectStore";
import InlineConfirmButton from "./InlineConfirmButton";

export function exportDraftFile() {
  const analysis = useAnalysisStore.getState();
  const draftStore = useDraftStore.getState();
  useProjectStore.getState().clearProjectError();
  analysis.clearFeedback();
  const safeName = String(draftStore.draft.project.project_name ?? "experiment-draft")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "experiment-draft";
  downloadFile(
    JSON.stringify(buildDraftTransferFile(draftStore.draft), null, 2),
    `${safeName}.json`,
    "application/json"
  );
  analysis.showStatus(t("wizardPanel.status.draftExported"), "success");
}

function canRestoreCurrentDraft() {
  try {
    const raw = window.localStorage.getItem(browserDraftStorageKey);
    const saved = raw ? parseImportedDraft(raw) : cloneInitialState();
    return serializeProjectDraft(saved) === serializeProjectDraft(useDraftStore.getState().draft);
  } catch {
    return false;
  }
}

export function PanelReloadActions({ protectDraft = true }: { protectDraft?: boolean }) {
  const { t } = useTranslation();
  const [blocked, setBlocked] = useState(false);
  // Unsaved manual results live in the report's forms, outside the exported draft.
  const currentReport = useAnalysisStore(state => Boolean(state.analysisResult?.report));
  const savedReport = useProjectStore(state => Boolean(state.selectedHistoryRun?.analysis.report));
  const confirmReload = protectDraft && (currentReport || savedReport);

  function reload() {
    if (!protectDraft || canRestoreCurrentDraft()) window.location.reload();
    else setBlocked(true);
  }

  return (
    <>
      {confirmReload && <p>{t("app.copyResultsBeforeReload")}</p>}
      {blocked && <p>{t("app.exportBeforeReload")}</p>}
      <div className="actions">
        {blocked && <button type="button" className="btn secondary" onClick={exportDraftFile}>{t("wizardReview.exportDraft")}</button>}
        {confirmReload ? (
          <InlineConfirmButton label={t("app.reloadPage")} onConfirm={reload} variant="warning" />
        ) : (
          <button type="button" className="btn secondary" onClick={reload}>{t("app.reloadPage")}</button>
        )}
      </div>
    </>
  );
}

function PanelLoadError({ protectDraft }: { protectDraft: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="callout" role="alert">
      <strong>{t("app.panelLoadFailed")}</strong>
      <PanelReloadActions protectDraft={protectDraft} />
    </div>
  );
}

// React and the browser can cache a failed module import until the page reloads.
// Keep the surrounding form and session controls mounted on a download failure.
export function lazyPanel<Props extends object>(
  load: () => Promise<{ default: ComponentType<Props> }>,
  { protectDraft = true } = {}
) {
  return lazy<ComponentType<Props>>(() => load().catch(() => ({
    default: () => <PanelLoadError protectDraft={protectDraft} />
  })));
}
