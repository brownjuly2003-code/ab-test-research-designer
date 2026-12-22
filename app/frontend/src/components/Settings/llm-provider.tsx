import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  clearLlmSessionConfig,
  getLlmSessionConfig,
  hasLlmStorageError,
  setLlmSessionProvider,
  setLlmSessionToken,
  type LlmProvider
} from "../../lib/api/client";

export default function LlmProviderSettings() {
  const { t } = useTranslation();
  const [{ provider, token }, setConfig] = useState(getLlmSessionConfig);
  const [storageError, setStorageError] = useState(hasLlmStorageError);

  useEffect(() => {
    function handleBeforeUnload() {
      try {
        clearLlmSessionConfig();
      } catch {
        // The browser can disable session storage while this tab is open.
      }
    }

    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, []);

  function updateSettings(write: () => void) {
    try {
      write();
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
    setConfig(getLlmSessionConfig());
  }

  const showWarning = provider !== "local" && token.trim().length === 0;

  return (
    <div className="card">
      <div className="section-heading">
        <div>
          <h3>{t("app.preferences.llm.title")}</h3>
          <p className="muted">{t("app.preferences.llm.description")}</p>
        </div>
      </div>
      <div className="field">
        <label htmlFor="llm-provider-select">{t("app.preferences.llm.providerLabel")}</label>
        <select
          id="llm-provider-select"
          value={provider}
          onChange={(event) => updateSettings(() => setLlmSessionProvider(event.target.value as LlmProvider))}
        >
          <option value="local">{t("app.preferences.llm.providers.local")}</option>
          <option value="openai">{t("app.preferences.llm.providers.openai")}</option>
          <option value="anthropic">{t("app.preferences.llm.providers.anthropic")}</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor="llm-provider-token">{t("app.preferences.llm.tokenLabel")}</label>
        <input
          id="llm-provider-token"
          type="password"
          value={token}
          disabled={provider === "local"}
          onChange={(event) => updateSettings(() => setLlmSessionToken(event.target.value))}
        />
      </div>
      <p className="muted">{t("app.preferences.llm.info")}</p>
      <div className="actions">
        <button
          className="btn ghost"
          type="button"
          disabled={!storageError && provider === "local" && token.trim().length === 0}
          onClick={() => updateSettings(clearLlmSessionConfig)}
        >
          {t("app.preferences.llm.useLocal")}
        </button>
      </div>
      {storageError && <div className="status" role="alert">{t("app.preferences.llm.storageFailed")}</div>}
      {showWarning ? <div className="status">{t("app.preferences.llm.tokenRequiredFallback")}</div> : null}
    </div>
  );
}
