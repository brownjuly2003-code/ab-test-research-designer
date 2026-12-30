import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import "../i18n";
import { useRetryMessage } from "../hooks/useRetryMessage";
import {
  createApiKeyRequest,
  deleteApiKeyRequest,
  listApiKeysRequest,
  revokeApiKeyRequest,
  type ApiKeyRecord
} from "../lib/api";
import { ApiConnectionError, ApiFallbackError, ApiHttpError, retryAfterDeadline } from "../lib/api/client";
import { formatLocalizedTimestamp } from "../lib/formatDate";
import InlineConfirmButton from "./InlineConfirmButton";

function formatTimestamp(value: string | null | undefined, emptyLabel: string): string {
  if (!value) {
    return emptyLabel;
  }

  return formatLocalizedTimestamp(value);
}

function keyFailure(action: "load" | "create" | "revoke" | "delete", error: unknown) {
  const httpError = error instanceof ApiHttpError ? error : null;
  const status = httpError?.status ?? 0;
  // A write can commit before an audit failure, gateway timeout or lost response.
  const unconfirmed = action !== "load" && (
    error instanceof SyntaxError || error instanceof ApiConnectionError || status === 408 || status >= 500
  );
  return { action, unconfirmed, error: httpError, retry: retryAfterDeadline(error) };
}

type KeyFailure = ReturnType<typeof keyFailure>;

export default function ApiKeyManager() {
  const { t } = useTranslation();
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [listFailure, setListFailure] = useState<KeyFailure | null>(null);
  const [changeFailure, setChangeFailure] = useState<KeyFailure | null>(null);
  const [checkCreationAfter, setCheckCreationAfter] = useState<number | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [actionKeyId, setActionKeyId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [scope, setScope] = useState<"read" | "write">("read");
  const [rateLimitRequests, setRateLimitRequests] = useState("");
  const [rateLimitWindowSeconds, setRateLimitWindowSeconds] = useState("");
  const [secret, setSecret] = useState<{ id: string; value: string; copyStatus: string } | null>(null);
  const latestCopy = useRef(0);
  const listRetry = listFailure?.retry ?? null;
  const changeRetry = changeFailure?.retry ?? null;
  const wait = useRetryMessage((listRetry?.at ?? 0) > (changeRetry?.at ?? 0) ? listRetry : changeRetry);
  const busy = creating || actionKeyId !== null || !!wait;
  const canSubmit = !busy && !!name.trim() && checkCreationAfter === null;
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const openButtonRef = useRef<HTMLButtonElement | null>(null);
  const restoreFocusRef = useRef<HTMLElement | null>(null);
  const mounted = useRef(false);
  const latestLoad = useRef(0);

  const loadKeys = useCallback(async () => {
    if (!mounted.current) return;
    const request = ++latestLoad.current;
    setLoading(true);
    setListFailure(null);
    try {
      const response = await listApiKeysRequest();
      if (request === latestLoad.current) {
        setKeys(response.keys);
        // Only a read started after the uncertain write can settle it, even when another key changes.
        setCheckCreationAfter(previous => previous !== null && request > previous ? null : previous);
        setSecret(current => current && response.keys.some(key => key.id === current.id && !key.revoked_at)
          ? current : null);
        return true;
      }
    } catch (loadError) {
      if (request === latestLoad.current) {
        setListFailure(keyFailure("load", loadError));
      }
    } finally {
      if (request === latestLoad.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void loadKeys();
    return () => {
      mounted.current = false;
      latestLoad.current += 1;
    };
  }, [loadKeys]);

  useEffect(() => {
    if (!createOpen) {
      return;
    }

    restoreFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : openButtonRef.current;

    const dialog = dialogRef.current;
    const queryFocusable = () =>
      Array.from(
        dialog?.querySelectorAll<HTMLElement>(
          "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])"
        ) ?? []
      ).filter((element) => !element.hasAttribute("disabled"));

    const initialFocusable = queryFocusable()[0];
    initialFocusable?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setCreateOpen(false);
        return;
      }
      if (event.key !== "Tab") {
        return;
      }

      const focusable = queryFocusable();
      if (focusable.length === 0) {
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      restoreFocusRef.current?.focus();
    };
  }, [createOpen]);

  async function onCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    setCreating(true);
    setChangeFailure(null);

    try {
      const { plaintext_key, ...created } = await createApiKeyRequest({
        name: name.trim(),
        scope,
        rate_limit_requests: rateLimitRequests.trim() ? Number(rateLimitRequests) : undefined,
        rate_limit_window_seconds: rateLimitWindowSeconds.trim()
          ? Number(rateLimitWindowSeconds)
          : undefined
      });
      // Keep the confirmed change if the following list refresh fails. Never cache the secret in the list.
      setKeys(current => [created, ...current.filter(key => key.id !== created.id)]);
      setSecret({ id: created.id, value: plaintext_key, copyStatus: "" });
      setCreateOpen(false);
      setName("");
      setScope("read");
      setRateLimitRequests("");
      setRateLimitWindowSeconds("");
      // Let the dialog restore focus to its opener as soon as creation is confirmed.
      void loadKeys();
    } catch (createError) {
      const failure = keyFailure("create", createError);
      if (failure.unconfirmed) setCheckCreationAfter(latestLoad.current);
      setChangeFailure(failure);
    } finally {
      setCreating(false);
    }
  }

  async function onRevoke(apiKeyId: string) {
    try {
      setActionKeyId(apiKeyId);
      setChangeFailure(null);
      const revoked = await revokeApiKeyRequest(apiKeyId);
      setSecret(current => current?.id === apiKeyId ? null : current);
      setKeys(current => current.map(key => key.id === apiKeyId ? revoked : key));
      await loadKeys();
    } catch (revokeError) {
      setChangeFailure(keyFailure("revoke", revokeError));
    } finally {
      setActionKeyId(null);
    }
  }

  async function onDelete(apiKeyId: string) {
    try {
      setActionKeyId(apiKeyId);
      setChangeFailure(null);
      await deleteApiKeyRequest(apiKeyId);
      setKeys(current => current.filter(key => key.id !== apiKeyId));
      await loadKeys();
    } catch (deleteError) {
      setChangeFailure(keyFailure("delete", deleteError));
    } finally {
      setActionKeyId(null);
    }
  }

  async function copyPlaintextKey() {
    if (!secret) return;
    const request = ++latestCopy.current;
    let copyStatus = "apiKeys.status.clipboardUnavailable";
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(secret.value);
        copyStatus = "apiKeys.status.copied";
      } catch {
        copyStatus = "apiKeys.status.copyFailed";
      }
    }
    if (request === latestCopy.current) {
      setSecret(current => current?.id === secret.id ? { ...current, copyStatus } : current);
    }
  }

  function failureMessage({ action, error }: KeyFailure) {
    const fallback = t(`apiKeys.status.${action}Failed`);
    return error instanceof ApiFallbackError ? error.formatMessage(fallback) : error?.message || fallback;
  }

  async function refreshList() {
    setCreateOpen(false);
    if (await loadKeys()) {
      setChangeFailure(current => current === changeFailure && current?.unconfirmed ? null : current);
    }
  }

  const changeInDialog = createOpen && (changeFailure?.action === "create" || checkCreationAfter !== null);
  const needsCheck = checkCreationAfter !== null || changeFailure?.unconfirmed;
  const changeNotice = (
    <>
      {changeFailure && !changeFailure.unconfirmed && (
        <div className="status" role="alert">{failureMessage(changeFailure)}</div>
      )}
      {needsCheck && (
        <div className="status" role="alert">
          {t("apiKeys.status.unconfirmed")}
          {checkCreationAfter !== null && <> {t("apiKeys.status.lostSecret")}</>}
        </div>
      )}
    </>
  );
  const waitNotice = wait && <div className="status" role="status">{wait}</div>;
  const refreshButton = (listFailure || needsCheck) && (
    <button type="button" className="btn secondary" disabled={busy || loading} onClick={() => void refreshList()}>
      {t("apiKeys.actions.refreshList")}
    </button>
  );
  const notUsedYet = t("apiKeys.labels.notUsedYet");

  return (
    <>
      <div className="card">
        <div className="section-heading">
          <div>
            <h3>{t("apiKeys.title")}</h3>
            <p className="muted">{t("apiKeys.description")}</p>
          </div>
          <button
            ref={openButtonRef}
            className="btn secondary"
            type="button"
            disabled={busy}
            onClick={() => setCreateOpen(true)}
          >
            {t("apiKeys.actions.createNew")}
          </button>
        </div>
        {listFailure && <div className="status" role="status">{failureMessage(listFailure)}</div>}
        {!changeInDialog && changeNotice}
        {!createOpen && waitNotice}
        {!createOpen && refreshButton}
        {loading ? (
          <p className="muted">{t("apiKeys.loading")}</p>
        ) : keys.length > 0 ? (
          <div style={{ display: "grid", gap: 12 }}>
            {keys.map((key) => (
              <div
                key={key.id}
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: 16,
                  padding: 16,
                  background: "var(--panel)"
                }}
              >
                <div className="section-heading">
                  <div>
                    <h4 style={{ margin: 0 }}>{key.name}</h4>
                    <p className="muted" style={{ margin: "6px 0 0" }}>
                      {t("apiKeys.labels.scopeCreated", {
                        scope: t(`apiKeys.scopes.${key.scope}`),
                        created: formatTimestamp(key.created_at, notUsedYet)
                      })}
                    </p>
                  </div>
                  <div className="actions">
                    <span className="pill">{t(`apiKeys.scopes.${key.scope}`)}</span>
                    {key.revoked_at ? (
                      <span className="pill">{t("apiKeys.labels.revoked")}</span>
                    ) : (
                      <span className="pill">{t("apiKeys.labels.active")}</span>
                    )}
                  </div>
                </div>
                <ul className="list">
                  <li>
                    <strong>{t("apiKeys.labels.id")}:</strong> <code>{key.id}</code>
                  </li>
                  <li>
                    <strong>{t("apiKeys.labels.lastUsed")}:</strong>{" "}
                    {formatTimestamp(key.last_used_at, notUsedYet)}
                  </li>
                  <li>
                    <strong>{t("apiKeys.labels.rateLimitOverride")}:</strong>{" "}
                    {key.rate_limit_requests && key.rate_limit_window_seconds
                      ? t("apiKeys.labels.rateLimitValue", {
                          requests: String(key.rate_limit_requests),
                          seconds: String(key.rate_limit_window_seconds)
                        })
                      : t("apiKeys.labels.globalDefault")}
                  </li>
                  {key.revoked_at ? (
                    <li>
                      <strong>{t("apiKeys.labels.revokedAt")}:</strong>{" "}
                      {formatTimestamp(key.revoked_at, notUsedYet)}
                    </li>
                  ) : null}
                </ul>
                <div className="actions">
                  {!key.revoked_at ? (
                    <button
                      className="btn ghost"
                      type="button"
                      disabled={busy}
                      onClick={() => void onRevoke(key.id)}
                    >
                      {actionKeyId === key.id
                        ? t("apiKeys.actions.revoking")
                        : t("apiKeys.actions.revoke")}
                    </button>
                  ) : (
                    <InlineConfirmButton
                      label={
                        actionKeyId === key.id
                          ? t("apiKeys.actions.deleting")
                          : t("apiKeys.actions.delete")
                      }
                      disabled={busy}
                      onConfirm={() => void onDelete(key.id)}
                    />
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : !listFailure && !changeFailure ? (
          <p className="muted">{t("apiKeys.empty")}</p>
        ) : null}
      </div>

      {secret ? (
        <div className="card">
          <h3>{t("apiKeys.plaintext.title")}</h3>
          <p style={{ overflowWrap: "anywhere" }}>
            <strong>{t("apiKeys.labels.id")}:</strong> <bdi>{secret.id}</bdi>
          </p>
          <p className="muted">{t("apiKeys.plaintext.warning")}</p>
          <div
            style={{
              border: "1px solid rgba(217, 119, 6, 0.25)",
              background: "rgba(254, 243, 199, 0.55)",
              borderRadius: 16,
              padding: 16,
              display: "grid",
              gap: 12
            }}
          >
            <code style={{ wordBreak: "break-all" }}>{secret.value}</code>
            <div className="actions">
              <button className="btn secondary" type="button" onClick={() => void copyPlaintextKey()}>
                {t("apiKeys.actions.copyKey")}
              </button>
            </div>
            {secret.copyStatus ? <div className="status" role="status">{t(secret.copyStatus)}</div> : null}
          </div>
        </div>
      ) : null}

      {createOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="api-key-create-title"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(15, 23, 42, 0.45)",
            display: "grid",
            placeItems: "center",
            padding: 24,
            // The modal owns input above the sticky header and notification stack.
            zIndex: 1002
          }}
        >
          <div
            ref={dialogRef}
            className="card"
            style={{
              width: "min(100%, 520px)",
              maxHeight: "calc(100vh - 48px)",
              overflow: "auto"
            }}
          >
            <div className="section-heading">
              <div>
                <h3 id="api-key-create-title">{t("apiKeys.createDialog.title")}</h3>
                <p className="muted">{t("apiKeys.createDialog.description")}</p>
              </div>
              <button className="btn ghost" type="button" onClick={() => setCreateOpen(false)}>
                {t("apiKeys.actions.close")}
              </button>
            </div>
            <form onSubmit={(event) => void onCreateSubmit(event)} style={{ display: "grid", gap: 16 }}>
              <div className="field">
                <label htmlFor="api-key-name">{t("apiKeys.fields.name")}</label>
                <input
                  id="api-key-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder={t("apiKeys.placeholders.name")}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="api-key-scope">{t("apiKeys.fields.scope")}</label>
                <select
                  id="api-key-scope"
                  value={scope}
                  onChange={(event) => setScope(event.target.value as "read" | "write")}
                >
                  <option value="read">{t("apiKeys.scopes.read")}</option>
                  <option value="write">{t("apiKeys.scopes.write")}</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="api-key-rate-limit-requests">
                  {t("apiKeys.fields.rateLimitRequests")}
                </label>
                <input
                  id="api-key-rate-limit-requests"
                  type="number"
                  min="1"
                  value={rateLimitRequests}
                  onChange={(event) => setRateLimitRequests(event.target.value)}
                  placeholder={t("apiKeys.placeholders.rateLimitDefault")}
                />
              </div>
              <div className="field">
                <label htmlFor="api-key-rate-limit-window">
                  {t("apiKeys.fields.rateLimitWindow")}
                </label>
                <input
                  id="api-key-rate-limit-window"
                  type="number"
                  min="1"
                  value={rateLimitWindowSeconds}
                  onChange={(event) => setRateLimitWindowSeconds(event.target.value)}
                  placeholder={t("apiKeys.placeholders.rateLimitDefault")}
                />
              </div>
              {changeInDialog && changeNotice}
              {waitNotice}
              <div className="actions">
                {refreshButton}
                <button className="btn secondary" type="submit" disabled={!canSubmit}>
                  {creating ? t("apiKeys.actions.creating") : t("apiKeys.actions.createKey")}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </>
  );
}
