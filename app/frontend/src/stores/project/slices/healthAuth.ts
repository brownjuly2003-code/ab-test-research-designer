/** Backend health, diagnostics, and session API token. */
import { t } from "../../../i18n";
import {
  clearApiSessionToken,
  hasApiSessionToken,
  requestDiagnostics,
  requestHealth,
  setApiSessionToken
} from "../../../lib/api";
import { retryAfterDeadline } from "../../../lib/api/client";
import type { ApiDiagnosticsResponse } from "../../../lib/experiment";
import { resolveErrorMessage } from "../helpers";
import type {
  ApplyStoreUpdate,
  ProjectStoreActions,
  ProjectStoreGet
} from "../types";

const storageFailed = () => t("sidebarPanel.status.apiTokenStorageFailed");
const tokenStatus = (key: string) => () => t(`sidebarPanel.apiSessionToken.${key}`);
const checkingToken = tokenStatus("checking");
const clearedToken = tokenStatus("cleared");

function tokenAccessStatus(diagnostics: ApiDiagnosticsResponse | null) {
  const auth = diagnostics?.auth;
  return tokenStatus(!auth ? "unconfirmed" : !auth.enabled ? "open" : auth.session_can_write ? "writer" : "readOnly");
}

export function createHealthAuthActions(
  applyStoreUpdate: ApplyStoreUpdate,
  get: ProjectStoreGet,
  invalidateSessionRequests: () => void
): Pick<
  ProjectStoreActions,
  | "loadBackendHealth"
  | "loadBackendDiagnostics"
  | "refreshBackendState"
  | "updateApiTokenDraft"
  | "saveRuntimeApiToken"
  | "clearRuntimeApiToken"
> & { getSessionVersion: () => number } {
  // A rejected storage operation supersedes feedback but leaves the current session valid.
  let tokenAction = 0;
  let sessionVersion = 0;
  let healthRequest = 0;
  let diagnosticsRequest = 0;
  let backendRefresh = 0;

  // A refresh can update access feedback, but never replace a storage error or a cleared token.
  function refreshTokenStatus(status: () => string) {
    const { apiTokenConfigured, apiTokenStatus } = get();
    return apiTokenConfigured && apiTokenStatus !== storageFailed ? { apiTokenStatus: status } : {};
  }

  async function changeSession(token: string | null) {
    get().clearProjectError();
    if (token === "") return null;
    const action = ++tokenAction;
    try {
      if (token) setApiSessionToken(token);
      else clearApiSessionToken();
    } catch {
      applyStoreUpdate({ apiTokenStatus: storageFailed });
      return null;
    }

    const { importingWorkspace, workspaceImportSubmitted } = get();
    sessionVersion += 1;
    invalidateSessionRequests();
    applyStoreUpdate({
      apiTokenConfigured: hasApiSessionToken(),
      apiTokenDraft: "",
      apiTokenStatus: token ? checkingToken : clearedToken
    });
    if (!token) get().resetProjectSelection();
    const diagnostics = await get().refreshBackendState({ suppressProjectErrors: true });
    if (action !== tokenAction) return null;

    const status = token ? tokenAccessStatus(diagnostics) : clearedToken;
    // A submitted import may already have committed, even if its reply never arrives.
    const notice = importingWorkspace ? () => status() + " " + t(workspaceImportSubmitted
      ? "sidebarPanel.workspaceBackup.importUnconfirmed"
      : "sidebarPanel.workspaceBackup.accessChanged") : status;
    applyStoreUpdate({ apiTokenStatus: notice });
    return notice();
  }

  return {
    getSessionVersion: () => sessionVersion,
    loadBackendHealth: async () => {
      const session = sessionVersion;
      const request = ++healthRequest;
      const isCurrent = () => session === sessionVersion && request === healthRequest;
      applyStoreUpdate({ loadingHealth: true });

      try {
        const health = await requestHealth();
        if (!isCurrent()) return null;
        applyStoreUpdate({
          loadingHealth: false,
          backendHealth: health,
          healthRetry: null,
          healthError: ""
        });
        return health;
      } catch (error) {
        if (!isCurrent()) return null;
        applyStoreUpdate({
          loadingHealth: false,
          backendHealth: null,
          healthRetry: retryAfterDeadline(error),
          healthError: resolveErrorMessage(error, "Unexpected backend health error")
        });
        return null;
      }
    },
    loadBackendDiagnostics: async () => {
      const session = sessionVersion;
      const request = ++diagnosticsRequest;
      const isCurrent = () => session === sessionVersion && request === diagnosticsRequest;
      applyStoreUpdate({ loadingDiagnostics: true, ...refreshTokenStatus(checkingToken) });

      try {
        const diagnostics = await requestDiagnostics();
        if (!isCurrent()) return null;
        applyStoreUpdate({
          loadingDiagnostics: false,
          backendDiagnostics: diagnostics,
          ...refreshTokenStatus(tokenAccessStatus(diagnostics)),
          diagnosticsRetry: null,
          diagnosticsError: ""
        });
        return diagnostics;
      } catch (error) {
        if (!isCurrent()) return null;
        applyStoreUpdate({
          loadingDiagnostics: false,
          backendDiagnostics: null,
          ...refreshTokenStatus(tokenAccessStatus(null)),
          diagnosticsRetry: retryAfterDeadline(error),
          diagnosticsError: resolveErrorMessage(error, "Unexpected backend diagnostics error")
        });
        return null;
      }
    },
    refreshBackendState: async (options = {}) => {
      const session = sessionVersion;
      const refresh = ++backendRefresh;
      get().clearProjectError();
      const [health, diagnostics] = await Promise.all([
        get().loadBackendHealth(),
        get().loadBackendDiagnostics()
      ]);

      if (session !== sessionVersion) return null;
      // One check can have succeeded before a newer refresh superseded the pair.
      if (refresh === backendRefresh && options.includeProjects !== false && (health || diagnostics)) {
        const loaded = await get().refreshProjects();
        if (session !== sessionVersion) return null;
        if (refresh === backendRefresh && !loaded && options.suppressProjectErrors) {
          get().clearProjectError();
        }
      }

      // A manual check can supersede these diagnostics while the catalog is loading.
      return get().loadingDiagnostics ? null : get().backendDiagnostics;
    },
    updateApiTokenDraft: (value) => {
      applyStoreUpdate({ apiTokenDraft: value });
    },
    saveRuntimeApiToken: () => changeSession(get().apiTokenDraft.trim()),
    clearRuntimeApiToken: () => changeSession(null)
  };
}
