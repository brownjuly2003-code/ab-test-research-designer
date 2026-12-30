import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import "../i18n";
import { useDialogFocus } from "../hooks/useDialogFocus";
import { useRetryMessage } from "../hooks/useRetryMessage";
import {
  createWebhookRequest,
  deleteWebhookRequest,
  listWebhookDeliveriesRequest,
  listWebhooksRequest,
  testWebhookRequest,
  type WebhookCreateRequest,
  type WebhookDeliveryRecord,
  type WebhookFormat,
  type WebhookScope,
  type WebhookSubscriptionRecord,
  type WebhookTestResponse
} from "../lib/api";
import { ApiHttpError, retryAfterDeadline, type RetryDeadline } from "../lib/api/client";
import { formatLocalizedTimestamp } from "../lib/formatDate";

type DeliveryTarget = Pick<WebhookSubscriptionRecord, "id" | "name">;
type Attempt = Pick<WebhookDeliveryRecord, "status" | "last_attempt_at">;
type RecordAttempts = (subscriptionId: string, attempts: readonly Attempt[]) => void;
type ChangeResult = {
  status: "created" | "deleted" | "createFailed" | "deleteFailed" | "unconfirmed";
  retry?: RetryDeadline | null;
};

function requestRejected(error: unknown): boolean {
  const status = error instanceof ApiHttpError ? error.status : undefined;
  return status !== undefined && status >= 400 && status < 500 && status !== 408;
}

function formatTimestamp(value: string | null | undefined, emptyLabel: string): string {
  if (!value) {
    return emptyLabel;
  }

  return formatLocalizedTimestamp(value);
}

// List, history and test responses can finish in any order. Each timestamp advances independently.
function withLatestAttempts(
  row: WebhookSubscriptionRecord,
  other?: Pick<WebhookSubscriptionRecord, "last_delivered_at" | "last_error_at">
): WebhookSubscriptionRecord {
  if (!other) return row;
  const merged = { ...row };
  for (const field of ["last_delivered_at", "last_error_at"] as const) {
    const time = other[field];
    if (time && (!row[field] || Date.parse(time) > Date.parse(row[field]))) merged[field] = time;
  }
  return merged;
}

function parseEventFilter(value: string): string[] {
  return value
    .split(/[,،，]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function WebhookManager() {
  const { t } = useTranslation();
  const [subscriptions, setSubscriptions] = useState<WebhookSubscriptionRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [listFailure, setListFailure] = useState<{ retry: RetryDeadline | null } | null>(null);
  const [change, setChange] = useState<ChangeResult | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [changing, setChanging] = useState(false);
  const [deliveryTarget, setDeliveryTarget] = useState<DeliveryTarget | null>(null);
  const [historyDelays, setHistoryDelays] = useState(() => new Map<string, RetryDeadline>());
  const [name, setName] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [secret, setSecret] = useState("");
  const [format, setFormat] = useState<WebhookFormat>("generic");
  const [eventFilter, setEventFilter] = useState("");
  const [scope, setScope] = useState<WebhookScope>("global");
  const [apiKeyId, setApiKeyId] = useState("");
  const mounted = useRef(false);
  const listRequestId = useRef(0);
  const listRetry = listFailure?.retry ?? null;
  const changeRetry = change?.retry ?? null;
  const wait = useRetryMessage((listRetry?.at ?? 0) > (changeRetry?.at ?? 0) ? listRetry : changeRetry);
  const needsCheck = change?.status === "unconfirmed";
  const changesDisabled = changing || needsCheck || !!wait;
  const events = parseEventFilter(eventFilter);
  // The server treats an empty array as a subscription to every event.
  const invalidFilter = !!eventFilter.trim() && !events.length;
  const canSubmit = !changesDisabled && !invalidFilter && !!name.trim() && !!targetUrl.trim() && !!secret.trim() &&
    (scope === "global" || !!apiKeyId.trim());

  const rememberHistoryDelay = useCallback((id: string, deadline: RetryDeadline) => {
    const now = Date.now();
    setHistoryDelays(current => new Map([...current].filter(([, value]) => value.at > now)).set(id, deadline));
  }, []);

  const loadSubscriptions = useCallback(async () => {
    if (!mounted.current) {
      return;
    }
    const requestId = ++listRequestId.current;
    setLoading(true);
    setListFailure(null);
    try {
      const response = await listWebhooksRequest();
      if (requestId === listRequestId.current) {
        setSubscriptions(current => {
          const byId = new Map(current.map(row => [row.id, row]));
          return response.subscriptions.map(row => withLatestAttempts(row, byId.get(row.id)));
        });
        setChange(current => current?.status === "unconfirmed" ? null : current);
        setDeliveryTarget(current => current && response.subscriptions.some(row => row.id === current.id) ? current : null);
      }
    } catch (loadError) {
      if (requestId === listRequestId.current) {
        setListFailure({ retry: retryAfterDeadline(loadError) });
      }
    } finally {
      if (requestId === listRequestId.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void loadSubscriptions();
    return () => {
      mounted.current = false;
      listRequestId.current += 1;
    };
  }, [loadSubscriptions]);

  function closeForm() {
    setCreateOpen(false);
    setName("");
    setTargetUrl("");
    setSecret("");
    setFormat("generic");
    setEventFilter("");
    setScope("global");
    setApiKeyId("");
  }

  function changeFailed(error: unknown, status: "createFailed" | "deleteFailed") {
    const rejected = requestRejected(error);
    if (!rejected) {
      // A read started before the write cannot establish whether the server applied it.
      listRequestId.current += 1;
      setLoading(false);
      if (status === "createFailed") closeForm();
    }
    setChange({ status: rejected ? status : "unconfirmed", retry: retryAfterDeadline(error) });
  }

  async function onCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    setChanging(true);
    setChange(null);

    try {
      const payload: WebhookCreateRequest = {
        name: name.trim(),
        target_url: targetUrl.trim(),
        secret: secret.trim(),
        format,
        event_filter: events,
        scope
      };
      if (scope === "api_key" && apiKeyId.trim()) {
        payload.api_key_id = apiKeyId.trim();
      }

      const created = await createWebhookRequest(payload);
      // The POST echoes the signing secret. Keep only the redacted record in the list.
      setSubscriptions(current => [{ ...created, secret: null }, ...current.filter(row => row.id !== created.id)]);
      closeForm();
      setChange({ status: "created" });
      void loadSubscriptions();
    } catch (createError) {
      changeFailed(createError, "createFailed");
    } finally {
      setChanging(false);
    }
  }

  const recordAttempts = useCallback<RecordAttempts>((subscriptionId, attempts) => {
    if (!attempts.length) return;
    setSubscriptions(current => current.map(row => {
      if (row.id !== subscriptionId) return row;
      return attempts.reduce((latest, { status, last_attempt_at }) => {
        if (!last_attempt_at || status === "pending") return latest;
        return withLatestAttempts(latest, status === "delivered"
          ? { last_delivered_at: last_attempt_at }
          : { last_error_at: last_attempt_at });
      }, row);
    }));
  }, []);

  async function onDelete(subscriptionId: string) {
    if (changesDisabled) return;
    setChanging(true);
    setChange(null);
    try {
      await deleteWebhookRequest(subscriptionId);
      setSubscriptions(current => current.filter(row => row.id !== subscriptionId));
      setChange({ status: "deleted" });
      setDeliveryTarget(current => current?.id === subscriptionId ? null : current);
      void loadSubscriptions();
    } catch (deleteError) {
      changeFailed(deleteError, "deleteFailed");
    } finally {
      setChanging(false);
    }
  }

  const changeNotice = change && (
    <div className="status" role={change.status === "created" || change.status === "deleted" ? "status" : "alert"}>
      {t(`webhooks.status.${change.status}`)}
    </div>
  );
  const waitNotice = wait && <div className="status" role="status">{wait}</div>;

  return (
    <>
      <div className="card" data-testid="webhook-manager">
        <div className="section-heading">
          <div>
            <h3>{t("webhooks.title")}</h3>
            <p className="muted">{t("webhooks.description")}</p>
          </div>
          <button
            className="btn secondary"
            type="button"
            disabled={changesDisabled}
            onClick={() => {
              setChange(null);
              setCreateOpen(true);
            }}
          >
            {t("webhooks.actions.create")}
          </button>
        </div>
        {!createOpen && changeNotice}
        {listFailure && <div className="status" role="alert">{t("webhooks.status.loadFailed")}</div>}
        {!createOpen && waitNotice}
        {(listFailure || needsCheck) && (
          <button
            className="btn secondary"
            type="button"
            disabled={loading || changing || !!wait}
            onClick={() => void loadSubscriptions()}
          >
            {t("webhooks.actions.refreshList")}
          </button>
        )}
        {loading && subscriptions.length === 0 ? (
          <p className="muted">{t("webhooks.loading")}</p>
        ) : subscriptions.length > 0 ? (
          <div style={{ display: "grid", gap: 12, overflowWrap: "anywhere" }}>
            {subscriptions.map((subscription) => (
              <div
                key={subscription.id}
                data-testid="webhook-subscription-row"
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: 16,
                  padding: 16,
                  background: "var(--panel)"
                }}
              >
                <div className="section-heading">
                  <div>
                    <h4 style={{ margin: 0, overflowWrap: "anywhere" }}><bdi>{subscription.name}</bdi></h4>
                    <p className="muted" style={{ margin: "6px 0 0" }}>
                      {t("webhooks.fields.scope")}:{" "}
                      {t(subscription.scope === "api_key" ? "webhooks.scopes.apiKey" : "webhooks.scopes.global")}
                    </p>
                  </div>
                  <div className="actions">
                    <span className="pill">
                      {subscription.enabled !== false ? t("webhooks.labels.enabled") : t("webhooks.labels.disabled")}
                    </span>
                    <span className="pill">{t(`webhooks.formats.${subscription.format}`)}</span>
                  </div>
                </div>
                <ul className="list">
                  <li>
                    <strong>{t("webhooks.labels.targetUrl")}:</strong> <code dir="ltr">{subscription.target_url}</code>
                  </li>
                  <li>
                    <strong>{t("webhooks.labels.events")}:</strong>{" "}
                    {subscription.event_filter && subscription.event_filter.length > 0
                      ? <bdi dir="ltr">{subscription.event_filter.join(", ")}</bdi>
                      : t("webhooks.labels.allEvents")}
                  </li>
                  {subscription.api_key_id ? (
                    <li>
                      <strong>{t("webhooks.labels.apiKeyId")}:</strong> <code dir="ltr">{subscription.api_key_id}</code>
                    </li>
                  ) : null}
                  <li>
                    <strong>{t("webhooks.labels.lastDelivered")}:</strong>{" "}
                    {formatTimestamp(subscription.last_delivered_at, t("webhooks.labels.never"))}
                  </li>
                  <li>
                    <strong>{t("webhooks.labels.lastError")}:</strong>{" "}
                    {formatTimestamp(subscription.last_error_at, t("webhooks.labels.never"))}
                  </li>
                </ul>
                <SubscriptionActions
                  subscriptionId={subscription.id}
                  changesDisabled={changesDisabled}
                  onAttempts={recordAttempts}
                  onDeliveries={() => setDeliveryTarget({ id: subscription.id, name: subscription.name })}
                  onDelete={() => onDelete(subscription.id)}
                />
              </div>
            ))}
          </div>
        ) : !listFailure && !needsCheck ? (
          <p className="muted">{t("webhooks.empty")}</p>
        ) : null}
      </div>

      {createOpen && (
        <CreateWebhookDialog onClose={closeForm}>
          <form onSubmit={(event) => void onCreateSubmit(event)} style={{ display: "grid", gap: 16 }}>
            <div className="field">
              <label htmlFor="webhook-name">{t("webhooks.fields.name")}</label>
              <input
                id="webhook-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder={t("webhooks.placeholders.name")}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="webhook-target-url">{t("webhooks.fields.targetUrl")}</label>
              <input
                id="webhook-target-url"
                value={targetUrl}
                onChange={(event) => setTargetUrl(event.target.value)}
                placeholder={t("webhooks.placeholders.targetUrl")}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="webhook-secret">{t("webhooks.fields.secret")}</label>
              <input
                id="webhook-secret"
                type="password"
                autoComplete="new-password"
                value={secret}
                onChange={(event) => setSecret(event.target.value)}
                placeholder={t("webhooks.placeholders.secret")}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="webhook-format">{t("webhooks.fields.format")}</label>
              <select
                id="webhook-format"
                value={format}
                onChange={(event) => setFormat(event.target.value as WebhookFormat)}
              >
                <option value="generic">{t("webhooks.formats.generic")}</option>
                <option value="slack">{t("webhooks.formats.slack")}</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="webhook-scope">{t("webhooks.fields.scope")}</label>
              <select
                id="webhook-scope"
                value={scope}
                onChange={(event) => setScope(event.target.value as WebhookScope)}
              >
                <option value="global">{t("webhooks.scopes.global")}</option>
                <option value="api_key">{t("webhooks.scopes.apiKey")}</option>
              </select>
            </div>
            {scope === "api_key" ? (
              <div className="field">
                <label htmlFor="webhook-api-key-id">{t("webhooks.fields.apiKeyId")}</label>
                <input
                  id="webhook-api-key-id"
                  value={apiKeyId}
                  onChange={(event) => setApiKeyId(event.target.value)}
                  placeholder={t("webhooks.placeholders.apiKeyId")}
                  required
                />
              </div>
            ) : null}
            <div className="field">
              <label htmlFor="webhook-event-filter">{t("webhooks.fields.eventFilter")}</label>
              <input
                id="webhook-event-filter"
                dir="ltr"
                value={eventFilter}
                onChange={(event) => setEventFilter(event.target.value)}
                placeholder={t("webhooks.placeholders.eventFilter")}
                aria-invalid={invalidFilter || undefined}
                aria-describedby={invalidFilter ? "webhook-filter-error" : undefined}
              />
              {invalidFilter && (
                <p id="webhook-filter-error" role="alert">{t("webhooks.status.invalidFilter")}</p>
              )}
            </div>
            {changeNotice}
            {waitNotice}
            <div className="actions">
              <button
                className="btn secondary"
                type="submit"
                disabled={!canSubmit}
              >
                {changing ? t("webhooks.actions.saving") : t("webhooks.actions.save")}
              </button>
            </div>
          </form>
        </CreateWebhookDialog>
      )}

      {deliveryTarget && (
        <DeliveryDrawer
          key={deliveryTarget.id}
          subscription={deliveryTarget}
          retry={historyDelays.get(deliveryTarget.id) ?? null}
          onAttempts={recordAttempts}
          onDelay={rememberHistoryDelay}
          onClose={() => setDeliveryTarget(null)}
        />
      )}
    </>
  );
}

function CreateWebhookDialog({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  const { t } = useTranslation();
  const { dialogRef, closeButtonRef } = useDialogFocus(onClose);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="webhook-create-title"
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(15, 23, 42, 0.45)",
        display: "grid",
        placeItems: "center",
        padding: 24,
        zIndex: 1002
      }}
    >
      <div
        ref={dialogRef}
        className="card"
        style={{ width: "min(100%, 560px)", maxHeight: "calc(100vh - 48px)", overflow: "auto" }}
      >
        <div className="section-heading">
          <div>
            <h3 id="webhook-create-title">{t("webhooks.createDialog.title")}</h3>
            <p className="muted">{t("webhooks.createDialog.description")}</p>
          </div>
          <button ref={closeButtonRef} className="btn ghost" type="button" onClick={onClose}>
            {t("webhooks.actions.close")}
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

const testMessages = {
  delivered: "webhooks.status.testSuccess",
  failed: "webhooks.status.testFailed",
  pending: "webhooks.status.testPending",
  retrying: "webhooks.status.testRetrying",
  unconfirmed: "webhooks.status.testUnconfirmed"
} as const;

type TestResult = {
  status: WebhookTestResponse["status"] | "unconfirmed";
  code?: number | null;
  retry?: RetryDeadline | null;
};

function SubscriptionActions({ subscriptionId, changesDisabled, onAttempts, onDeliveries, onDelete }: {
  subscriptionId: string;
  changesDisabled: boolean;
  onAttempts: RecordAttempts;
  onDeliveries: () => void;
  onDelete: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);
  const wait = useRetryMessage(result?.retry ?? null);

  async function onTest() {
    setBusy(true);
    setResult(null);
    try {
      const response = await testWebhookRequest(subscriptionId);
      onAttempts(subscriptionId, [response]);
      setResult({ status: response.status, code: response.response_code });
    } catch (error) {
      // A lost response or gateway error can follow a completed delivery.
      setResult({ status: requestRejected(error) ? "failed" : "unconfirmed", retry: retryAfterDeadline(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="actions">
        <button className="btn ghost" type="button" disabled={busy || !!wait} onClick={() => void onTest()}>
          {t("webhooks.actions.test")}
        </button>
        <button className="btn ghost" type="button" disabled={busy} onClick={onDeliveries}>
          {t("webhooks.actions.deliveries")}
        </button>
        <button
          className="btn ghost"
          type="button"
          disabled={busy || changesDisabled}
          onClick={() => {
            setBusy(true);
            void onDelete().finally(() => setBusy(false));
          }}
        >
          {t("webhooks.actions.delete")}
        </button>
      </div>
      {result && (
        <div className="status" role="status">
          {t(testMessages[result.status])}
          {result.code != null && <> <bdi>HTTP {result.code}</bdi></>}
          {wait && ` ${wait}`}
        </div>
      )}
    </>
  );
}

const deliveryColors = {
  pending: { background: "var(--color-surface-muted)" },
  delivered: { background: "var(--color-success-light)" },
  failed: { background: "var(--color-danger-light)", color: "var(--color-text-danger)" },
  retrying: { background: "var(--color-warning-light)" }
};

function DeliveryDrawer({ subscription, retry, onAttempts, onDelay, onClose }: {
  subscription: DeliveryTarget;
  retry: RetryDeadline | null;
  onAttempts: RecordAttempts;
  onDelay: (id: string, deadline: RetryDeadline) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { dialogRef, closeButtonRef } = useDialogFocus(onClose);
  const wait = useRetryMessage(retry);
  const [deliveries, setDeliveries] = useState<WebhookDeliveryRecord[] | "loading" | "unavailable">(
    wait ? "unavailable" : "loading"
  );

  useEffect(() => {
    if (deliveries !== "loading") return;
    let current = true;
    void listWebhookDeliveriesRequest(subscription.id)
      .then(history => {
        if (!current) return;
        setDeliveries(history.deliveries);
        onAttempts(subscription.id, history.deliveries);
      })
      .catch(error => {
        if (!current) return;
        const deadline = retryAfterDeadline(error);
        if (deadline) onDelay(subscription.id, deadline);
        setDeliveries("unavailable");
      });
    return () => { current = false; };
  }, [subscription.id, deliveries, onAttempts, onDelay]);

  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="webhook-deliveries-title"
      style={{
        position: "fixed",
        insetBlock: 0,
        insetInlineEnd: 0,
        width: "min(100%, 420px)",
        background: "var(--color-surface-elevated)",
        borderInlineStart: "1px solid var(--line)",
        boxShadow: "0 0 36px rgba(15, 23, 42, 0.14)",
        padding: 24,
        zIndex: 1002,
        overflow: "auto"
      }}
    >
      <div className="section-heading">
        <div>
          <h3 id="webhook-deliveries-title" style={{ overflowWrap: "anywhere" }}>
            {t("webhooks.drawer.title", { name: subscription.name })}
          </h3>
          <p className="muted">{t("webhooks.drawer.description")}</p>
        </div>
        <button ref={closeButtonRef} className="btn ghost" type="button" onClick={onClose} style={{ flexShrink: 0 }}>
          {t("webhooks.actions.close")}
        </button>
      </div>
      {deliveries === "unavailable" ? (
        <>
          <div className="status" role="alert">{t("webhooks.status.deliveriesFailed")}</div>
          {wait && <p className="muted" role="status">{wait}</p>}
          <button
            className="btn secondary"
            type="button"
            disabled={!!wait}
            onClick={() => {
              closeButtonRef.current?.focus();
              setDeliveries("loading");
            }}
          >
            {t("errorBoundary.retry")}
          </button>
        </>
      ) : deliveries === "loading" ? (
        <p className="muted" role="status">{t("webhooks.drawer.loading")}</p>
      ) : deliveries.length > 0 ? (
        <div style={{ display: "grid", gap: 12 }}>
          {deliveries.map((delivery) => (
            <div
              key={delivery.id}
              style={{
                border: "1px solid var(--line)",
                borderRadius: 16,
                padding: 16,
                background: "var(--panel)"
              }}
            >
              <div className="section-heading" style={{ flexWrap: "wrap", gap: 8 }}>
                <strong dir="ltr" style={{ overflowWrap: "anywhere" }}>{delivery.id}</strong>
                <span className="pill" style={deliveryColors[delivery.status]}>
                  {t(`webhooks.drawer.status.${delivery.status}`)}
                </span>
              </div>
              <ul className="list">
                {delivery.response_code != null && (
                  <li>
                    <strong>{t("webhooks.drawer.labels.responseCode")}:</strong> {delivery.response_code}
                  </li>
                )}
                <li>
                  <strong>{t("webhooks.drawer.labels.attempts")}:</strong> {String(delivery.attempt_count)}
                </li>
                <li>
                  <strong>{t("webhooks.drawer.labels.lastAttempt")}:</strong>{" "}
                  {formatTimestamp(delivery.last_attempt_at, t("webhooks.labels.never"))}
                </li>
                {delivery.error_message ? (
                  <li>
                    <strong>{t("webhooks.drawer.labels.error")}:</strong>{" "}
                    <bdi style={{ overflowWrap: "anywhere" }}>{delivery.error_message}</bdi>
                  </li>
                ) : null}
              </ul>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">{t("webhooks.drawer.empty")}</p>
      )}
    </div>
  );
}
