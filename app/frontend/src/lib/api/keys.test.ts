import { afterEach, expect, it, vi } from "vitest";

import { createApiKeyRequest, deleteApiKeyRequest, listApiKeysRequest, revokeApiKeyRequest } from "./keys";

const request = { name: "Partner", scope: "read", rate_limit_requests: 15, rate_limit_window_seconds: 60 } as const;
const record = { ...request, id: "partner", created_at: "2026-12-22T12:00:00Z" };
const created = { ...record, plaintext_key: "one-time-test-value" };
const revoked = { ...record, revoked_at: "2026-12-22T12:15:00Z" };

afterEach(() => { vi.restoreAllMocks(); });

it.each([
  { reason: "empty key ID", body: { keys: [{ ...record, id: " " }] } },
  { reason: "duplicate key ID", body: { keys: [record, revoked] } }
])("rejects a list with $reason", async ({ body }) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(listApiKeysRequest()).rejects.toThrow(SyntaxError);
});

it.each([
  { reason: "no result", body: null },
  { reason: "no secret", body: record },
  { reason: "empty secret", body: { ...created, plaintext_key: " " } },
  { reason: "invalid secret", body: { ...created, plaintext_key: {} } },
  { reason: "another name", body: { ...created, name: "Other" } },
  { reason: "wrong scope", body: { ...created, scope: "write" } },
  { reason: "unexpected role", body: { ...created, role: "reviewer" } },
  { reason: "different limit", body: { ...created, rate_limit_requests: 30 } },
  { reason: "missing window", body: { ...created, rate_limit_window_seconds: null } },
  { reason: "revoked key", body: { ...created, revoked_at: revoked.revoked_at } }
])("does not confirm creation with $reason", async ({ body }) => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(createApiKeyRequest(request)).rejects.toThrow(SyntaxError);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it.each([
  { reason: "key still active", body: record },
  { reason: "blank revocation time", body: { ...record, revoked_at: " " } },
  { reason: "different ID", body: { ...revoked, id: "other" } }
])("does not confirm revocation with $reason", async ({ body }) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(revokeApiKeyRequest(record.id)).rejects.toThrow(SyntaxError);
});

it.each([null, { id: "other", deleted: true }, { id: record.id, deleted: false }, { id: record.id, deleted: 1 }])(
  "rejects an unconfirmed deletion (%j)", async body => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
    await expect(deleteApiKeyRequest(record.id)).rejects.toThrow(SyntaxError);
  }
);

it("accepts the issued record, revocation and deletion for the requested key", async () => {
  const issued = { ...created, role: null, last_used_at: null, revoked_at: null };
  const deleted = { id: record.id, deleted: true };
  vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json(issued))
    .mockResolvedValueOnce(Response.json(revoked))
    .mockResolvedValueOnce(Response.json(deleted));
  await expect(createApiKeyRequest(request)).resolves.toEqual(issued);
  await expect(revokeApiKeyRequest(record.id)).resolves.toEqual(revoked);
  await expect(deleteApiKeyRequest(record.id)).resolves.toEqual(deleted);
});
