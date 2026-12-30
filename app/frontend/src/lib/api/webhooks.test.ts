import { afterEach, expect, it, vi } from "vitest";

import {
  createWebhookRequest,
  deleteWebhookRequest,
  listWebhookDeliveriesRequest,
  listWebhooksRequest,
  testWebhookRequest
} from "./webhooks";

const subscription = {
  id: "hook-1", name: "Alerts", target_url: "https://example.invalid/hook", format: "generic",
  scope: "global", created_at: "2026-04-21T08:00:00Z", updated_at: "2026-04-21T08:00:00Z"
} as const;

const creation = {
  name: subscription.name, target_url: subscription.target_url, format: subscription.format,
  secret: "test-only", scope: subscription.scope, event_filter: ["project.archive"]
};
const created = { ...subscription, event_filter: creation.event_filter };

const row = {
  id: "delivery-1", subscription_id: "hook-1", event_id: 42, status: "delivered",
  attempt_count: 1, response_code: 204, error_message: null
};

afterEach(() => { vi.restoreAllMocks(); });

it.each([
  { reason: "missing list", body: {} },
  { reason: "non-array list", body: { subscriptions: {} } },
  { reason: "partial list", body: { subscriptions: [], total: 1 } },
  { reason: "missing subscription", body: { subscriptions: [null] } },
  { reason: "duplicate IDs", body: { subscriptions: [subscription, subscription] } },
  { reason: "blank ID", body: { subscriptions: [{ ...subscription, id: " " }] } },
  { reason: "invalid name", body: { subscriptions: [{ ...subscription, name: {} }] } },
  { reason: "missing URL", body: { subscriptions: [{ ...subscription, target_url: null }] } },
  { reason: "unknown format", body: { subscriptions: [{ ...subscription, format: "unknown" }] } },
  { reason: "unknown scope", body: { subscriptions: [{ ...subscription, scope: "admin" }] } },
  { reason: "non-array events", body: { subscriptions: [{ ...subscription, event_filter: "all" }] } },
  { reason: "invalid event", body: { subscriptions: [{ ...subscription, event_filter: [null] }] } },
  { reason: "invalid key ID", body: { subscriptions: [{ ...subscription, api_key_id: {} }] } },
  { reason: "invalid timestamp", body: { subscriptions: [{ ...subscription, last_error_at: {} }] } },
  { reason: "unreadable delivery time", body: { subscriptions: [{ ...subscription, last_delivered_at: "invalid" }] } },
  { reason: "empty error time", body: { subscriptions: [{ ...subscription, last_error_at: "" }] } },
  { reason: "invalid flag", body: { subscriptions: [{ ...subscription, enabled: "false" }] } }
])("rejects a webhook list with $reason", async ({ body }) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(listWebhooksRequest()).rejects.toThrow(SyntaxError);
});

it("accepts a complete list including a subscription whose scoped key was deleted", async () => {
  const body = {
    subscriptions: [subscription, { ...subscription, id: "hook-2", scope: "api_key", api_key_id: null, enabled: false }],
    total: 2
  };
  vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json({ subscriptions: [] }))
    .mockResolvedValueOnce(Response.json(body));
  await expect(listWebhooksRequest()).resolves.toEqual({ subscriptions: [] });
  await expect(listWebhooksRequest()).resolves.toEqual(body);
});

it.each([
  null,
  { ...created, id: "" },
  { ...created, name: "Different" },
  { ...created, target_url: "https://example.invalid/different" },
  { ...created, format: "slack" },
  { ...created, scope: "api_key", api_key_id: "key-1" },
  { ...created, api_key_id: "key-1" },
  { ...created, event_filter: [] }
])("does not confirm a missing or unrelated created subscription (%j)", async body => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(createWebhookRequest(creation)).rejects.toThrow(SyntaxError);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("accepts a matching subscription with the server's trimmed URL and event filters", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(created));
  await expect(createWebhookRequest({
    ...creation, target_url: ` ${creation.target_url} `, event_filter: [" project.archive ", " "]
  })).resolves.toEqual(created);
});

it.each([null, { id: "hook-2", deleted: true }, { id: "hook-1", deleted: false }, { id: "hook-1", deleted: 1 }])(
  "does not confirm a deletion that fails to identify the deleted webhook (%j)", async body => {
    const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
    await expect(deleteWebhookRequest("hook-1")).rejects.toThrow(SyntaxError);
    expect(fetch).toHaveBeenCalledTimes(1);
  }
);

it("confirms the requested deletion", async () => {
  const result = { id: subscription.id, deleted: true };
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(result));
  await expect(deleteWebhookRequest(subscription.id)).resolves.toEqual(result);
});

it.each([
  { reason: "missing list", body: {} },
  { reason: "non-array list", body: { deliveries: {} } },
  { reason: "false empty result", body: { deliveries: [], total: 1 } },
  { reason: "too few total deliveries", body: { deliveries: [row], total: 0 } },
  { reason: "non-integer total", body: { deliveries: [row], total: "1" } },
  { reason: "missing record", body: { deliveries: [null] } },
  { reason: "mixed subscriptions", body: { deliveries: [row, { ...row, id: "delivery-2", subscription_id: "hook-2" }] } },
  { reason: "blank delivery ID", body: { deliveries: [{ ...row, id: " " }] } },
  { reason: "duplicate IDs", body: { deliveries: [row, row] } },
  { reason: "missing event", body: { deliveries: [{ ...row, event_id: null }] } },
  { reason: "unknown status", body: { deliveries: [{ ...row, status: "ok" }] } },
  { reason: "invalid attempt count", body: { deliveries: [{ ...row, attempt_count: -1 }] } },
  { reason: "invalid timestamp", body: { deliveries: [{ ...row, last_attempt_at: {} }] } },
  { reason: "unreadable attempt time", body: { deliveries: [{ ...row, last_attempt_at: "invalid" }] } },
  { reason: "invalid error text", body: { deliveries: [{ ...row, error_message: {} }] } },
  { reason: "invalid response code", body: { deliveries: [{ ...row, response_code: "ok" }] } },
  { reason: "inconsistent delivery status", body: { deliveries: [{ ...row, response_code: 502 }] } }
])("rejects a delivery history with $reason", async ({ body }) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(listWebhookDeliveriesRequest("hook-1")).rejects.toThrow(SyntaxError);
});

it("rejects a delivery belonging to a different status filter", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json({ deliveries: [row] }));
  await expect(listWebhookDeliveriesRequest("hook-1", { status: "failed" })).rejects.toThrow(SyntaxError);
});

it("accepts empty and limited histories for the requested subscription", async () => {
  const page = { deliveries: [row, { ...row, id: "delivery-2", status: "pending", attempt_count: 0, response_code: null }], total: 9 };
  vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json({ deliveries: [] }))
    .mockResolvedValueOnce(Response.json(page));
  await expect(listWebhookDeliveriesRequest("hook-1")).resolves.toEqual({ deliveries: [] });
  await expect(listWebhookDeliveriesRequest("hook-1", { limit: 2 })).resolves.toEqual(page);
});

it.each([
  { status: "failed", response_code: 204 },
  { status: "retrying", response_code: 200 },
  { status: "retrying", response_code: 404 },
  { status: "pending", response_code: 503 }
])("rejects $status with receiver HTTP $response_code in both test and history responses", async outcome => {
  const attempt = { ...outcome, last_attempt_at: "2026-04-21T09:11:00Z" };
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json({ delivery_id: row.id, ...attempt }))
    .mockResolvedValueOnce(Response.json({ deliveries: [{ ...row, ...attempt }] }));
  await expect.soft(testWebhookRequest(row.subscription_id)).rejects.toThrow(SyntaxError);
  await expect.soft(listWebhookDeliveriesRequest(row.subscription_id)).rejects.toThrow(SyntaxError);
  expect(fetch).toHaveBeenCalledTimes(2);
});

it.each([
  null,
  { status: "delivered", response_code: 204 },
  { delivery_id: " ", status: "failed" },
  { delivery_id: "test-1", status: "sent" },
  { delivery_id: "test-1", status: "failed", response_code: {} },
  { delivery_id: "test-1", status: "failed", response_code: 0 },
  { delivery_id: "test-1", status: "failed", response_code: 600 },
  { delivery_id: "test-1", status: "delivered", last_attempt_at: {} },
  { delivery_id: "test-1", status: "failed", last_attempt_at: "not a timestamp" },
  { delivery_id: "test-1", status: "delivered", response_code: 502 }
])("does not confirm a malformed webhook test result (%j)", async body => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(testWebhookRequest("hook-1")).rejects.toThrow(SyntaxError);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it.each([
  { delivery_id: "test-1", status: "delivered", response_code: 204, last_attempt_at: "2026-04-21T09:11:00.123456+00:00" },
  { delivery_id: "test-5", status: "delivered" },
  { delivery_id: "test-2", status: "failed", response_code: null },
  { delivery_id: "test-6", status: "failed", response_code: 404 },
  { delivery_id: "test-7", status: "failed", response_code: 503 },
  { delivery_id: "test-8", status: "retrying", response_code: null },
  { delivery_id: "test-3", status: "retrying", response_code: 503 },
  { delivery_id: "test-4", status: "pending", last_attempt_at: null }
])("keeps a valid $status result even when the operator request returns HTTP 200", async body => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(testWebhookRequest("hook-1")).resolves.toEqual(body);
});
