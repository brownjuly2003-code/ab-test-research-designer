/**
 * Operator webhook client (`/api/v1/webhooks*`). Requires admin session token.
 * DTO types come from the OpenAPI-generated contract (audit F-08 / plan step 8).
 */

import { apiUrl } from "../experiment";
import type {
  WebhookDeleteResponse,
  WebhookDeliveryListResponse,
  WebhookDeliveryRecord,
  WebhookListResponse,
  WebhookSubscriptionCreateRequest,
  WebhookSubscriptionRecord,
  WebhookTestResponse
} from "../generated/api-contract";
import { apiJsonRequest } from "./client";

export type {
  WebhookDeleteResponse,
  WebhookDeliveryListResponse,
  WebhookDeliveryRecord,
  WebhookListResponse,
  WebhookSubscriptionRecord,
  WebhookTestResponse
};

/** Stable alias used by UI forms — same shape as generated create request. */
export type WebhookCreateRequest = WebhookSubscriptionCreateRequest;

export type WebhookFormat = NonNullable<WebhookSubscriptionRecord["format"]>;
export type WebhookScope = NonNullable<WebhookSubscriptionRecord["scope"]>;
export type WebhookDeliveryStatus = WebhookDeliveryRecord["status"];

const deliveryStatuses: WebhookDeliveryStatus[] = ["pending", "delivered", "failed", "retrying"];

function validAttemptTime(value: unknown): boolean {
  return value == null || (typeof value === "string" && Number.isFinite(Date.parse(value)));
}

function validDeliveryResult(status: WebhookDeliveryStatus, code?: number | null): boolean {
  if (!deliveryStatuses.includes(status)) return false;
  if (code == null) return true;
  if (!Number.isInteger(code) || code < 100 || code > 599) return false;
  // WebhookService treats 2xx as delivered and only retries HTTP responses in the 5xx range.
  if (code >= 200 && code < 300) return status === "delivered";
  return status === "failed" || (status === "retrying" && code >= 500);
}

export type SlackStatusResponse = {
  configured: boolean;
  installed: boolean;
  team_id?: string | null;
  team_name?: string | null;
  installed_at?: string | null;
};

function validSubscription(row: WebhookSubscriptionRecord): boolean {
  return typeof row?.id === "string" && !!row.id.trim() &&
    typeof row.name === "string" && typeof row.target_url === "string" && !!row.target_url.trim() &&
    typeof row.created_at === "string" && typeof row.updated_at === "string" &&
    (row.format === "generic" || row.format === "slack") &&
    (row.scope === "global" || row.scope === "api_key") &&
    (row.enabled === undefined || typeof row.enabled === "boolean") &&
    (row.event_filter === undefined ||
      (Array.isArray(row.event_filter) && row.event_filter.every(value => typeof value === "string"))) &&
    (row.api_key_id == null || typeof row.api_key_id === "string") &&
    validAttemptTime(row.last_delivered_at) && validAttemptTime(row.last_error_at);
}

export async function listWebhooksRequest(): Promise<WebhookListResponse> {
  const list = await apiJsonRequest<WebhookListResponse>("/api/v1/webhooks", {
    auth: "admin",
    errorFallback: "Webhook list request failed"
  });
  // The subscriptions endpoint returns the entire list, unlike delivery history.
  if (!Array.isArray(list?.subscriptions) || !list.subscriptions.every(validSubscription) ||
      (list.total !== undefined && list.total !== list.subscriptions.length) ||
      new Set(list.subscriptions.map(row => row.id)).size !== list.subscriptions.length) {
    throw new SyntaxError("Invalid webhook subscription list");
  }
  return list;
}

export async function requestSlackStatus(): Promise<SlackStatusResponse> {
  // This read uses the API session, unlike the admin-only webhook endpoints.
  const status = await apiJsonRequest<SlackStatusResponse>("/api/v1/slack/status", {
    errorFallback: "Slack status request failed"
  });
  if (typeof status?.configured !== "boolean" || typeof status.installed !== "boolean" ||
      ![status.team_id, status.team_name, status.installed_at].every(value => value == null || typeof value === "string")) {
    throw new SyntaxError("Invalid Slack status");
  }
  return status;
}

export function slackInstallUrl(): string {
  return apiUrl("/slack/install");
}

export async function createWebhookRequest(
  payload: WebhookCreateRequest
): Promise<WebhookSubscriptionRecord> {
  const created = await apiJsonRequest<WebhookSubscriptionRecord>("/api/v1/webhooks", {
    method: "POST",
    body: payload,
    auth: "admin",
    errorFallback: "Webhook creation failed"
  });
  const events = (payload.event_filter ?? []).map(event => event.trim()).filter(Boolean);
  if (!validSubscription(created) || created.name !== payload.name || created.target_url !== payload.target_url.trim() ||
      created.format !== payload.format || created.scope !== payload.scope ||
      (created.api_key_id ?? null) !== (payload.api_key_id ?? null) ||
      (created.event_filter?.length ?? 0) !== events.length ||
      events.some((event, index) => event !== created.event_filter?.[index])) {
    throw new SyntaxError("Invalid webhook creation response");
  }
  return created;
}

export async function deleteWebhookRequest(subscriptionId: string): Promise<WebhookDeleteResponse> {
  const result = await apiJsonRequest<WebhookDeleteResponse>(`/api/v1/webhooks/${subscriptionId}`, {
    method: "DELETE",
    auth: "admin",
    errorFallback: "Webhook deletion failed"
  });
  if (result?.id !== subscriptionId || result.deleted !== true) {
    throw new SyntaxError("Invalid webhook deletion response");
  }
  return result;
}

export async function testWebhookRequest(subscriptionId: string): Promise<WebhookTestResponse> {
  const result = await apiJsonRequest<WebhookTestResponse>(`/api/v1/webhooks/${subscriptionId}/test`, {
    method: "POST",
    auth: "admin",
    errorFallback: "Webhook test delivery failed"
  });
  if (typeof result?.delivery_id !== "string" || !result.delivery_id.trim() ||
      !validDeliveryResult(result.status, result.response_code) || !validAttemptTime(result.last_attempt_at)) {
    throw new SyntaxError("Invalid webhook test result");
  }
  return result;
}

export async function listWebhookDeliveriesRequest(
  subscriptionId: string,
  options: { limit?: number; status?: WebhookDeliveryStatus } = {}
): Promise<WebhookDeliveryListResponse> {
  const params = new URLSearchParams();
  if (typeof options.limit === "number") {
    params.set("limit", String(options.limit));
  }
  if (options.status) {
    params.set("status", options.status);
  }

  const path =
    params.size > 0
      ? `/api/v1/webhooks/${subscriptionId}/deliveries?${params.toString()}`
      : `/api/v1/webhooks/${subscriptionId}/deliveries`;
  const history = await apiJsonRequest<WebhookDeliveryListResponse>(path, {
    auth: "admin",
    errorFallback: "Webhook delivery history failed"
  });
  // History is limited to a recent page, but a nonzero total must include at least one row.
  if (!Array.isArray(history?.deliveries) ||
      (history.total !== undefined && (!Number.isSafeInteger(history.total) ||
        history.total < history.deliveries.length || (history.total > 0 && !history.deliveries.length)))) {
    throw new SyntaxError("Invalid webhook delivery history");
  }
  const ids = new Set<string>();
  for (const row of history.deliveries) {
    if (
      typeof row?.id !== "string" || !row.id.trim() || ids.has(row.id) ||
      row.subscription_id !== subscriptionId || !Number.isInteger(row.event_id) ||
      !validDeliveryResult(row.status, row.response_code) || (options.status && row.status !== options.status) ||
      !Number.isInteger(row.attempt_count) || row.attempt_count < 0 ||
      !validAttemptTime(row.last_attempt_at) || (row.error_message != null && typeof row.error_message !== "string")
    ) {
      throw new SyntaxError("Invalid webhook delivery record");
    }
    ids.add(row.id);
  }
  return history;
}
