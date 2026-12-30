/**
 * Operator API-key client (`/api/v1/keys*`). Requires admin session token.
 * DTO types come from the OpenAPI-generated contract (audit F-08 / plan step 8).
 */

import type {
  ApiKeyCreateRequest,
  ApiKeyCreateResponse,
  ApiKeyDeleteResponse,
  ApiKeyListResponse,
  ApiKeyRecord
} from "../generated/api-contract";
import { apiJsonRequest } from "./client";

export type {
  ApiKeyCreateRequest,
  ApiKeyCreateResponse,
  ApiKeyDeleteResponse,
  ApiKeyListResponse,
  ApiKeyRecord
};

/** Issued key scopes only — matches generated `ApiKeyRecord.scope`. */
export type ApiKeyScope = ApiKeyRecord["scope"];

function hasText(value: unknown): boolean {
  return typeof value === "string" && value.trim().length > 0;
}

function validKeyRecord(key: ApiKeyRecord): boolean {
  return hasText(key?.id) && typeof key.name === "string" &&
    (key.scope === "read" || key.scope === "write") && typeof key.created_at === "string" &&
    [key.role, key.last_used_at, key.revoked_at].every(value => value == null || typeof value === "string") &&
    [key.rate_limit_requests, key.rate_limit_window_seconds].every(
      value => value == null || (Number.isSafeInteger(value) && value > 0)
    );
}

export async function listApiKeysRequest(adminToken?: string): Promise<ApiKeyListResponse> {
  const data = await apiJsonRequest<ApiKeyListResponse>("/api/v1/keys", {
    auth: "admin",
    adminToken,
    errorFallback: "API key list request failed"
  });
  // This unpaginated list also verifies a candidate admin token before we store it.
  if (!Array.isArray(data?.keys) || !data.keys.every(validKeyRecord) ||
      new Set(data.keys.map(key => key.id)).size !== data.keys.length ||
      (data.total !== undefined && data.total !== data.keys.length)) {
    throw new SyntaxError("Invalid API key list");
  }
  return data;
}

export async function createApiKeyRequest(payload: ApiKeyCreateRequest): Promise<ApiKeyCreateResponse> {
  const created = await apiJsonRequest<ApiKeyCreateResponse>("/api/v1/keys", {
    method: "POST",
    body: payload,
    auth: "admin",
    errorFallback: "API key creation failed"
  });
  if (!validKeyRecord(created) || !hasText(created.plaintext_key) || created.revoked_at != null ||
      created.name !== payload.name || created.scope !== payload.scope ||
      (created.role ?? null) !== (payload.role ?? null) ||
      (created.rate_limit_requests ?? null) !== (payload.rate_limit_requests ?? null) ||
      (created.rate_limit_window_seconds ?? null) !== (payload.rate_limit_window_seconds ?? null)) {
    throw new SyntaxError("Invalid API key creation response");
  }
  return created;
}

export async function revokeApiKeyRequest(apiKeyId: string): Promise<ApiKeyRecord> {
  const revoked = await apiJsonRequest<ApiKeyRecord>(`/api/v1/keys/${apiKeyId}/revoke`, {
    method: "POST",
    auth: "admin",
    errorFallback: "API key revoke failed"
  });
  if (!validKeyRecord(revoked) || revoked.id !== apiKeyId || !hasText(revoked.revoked_at)) {
    throw new SyntaxError("Invalid API key revocation response");
  }
  return revoked;
}

export async function deleteApiKeyRequest(apiKeyId: string): Promise<ApiKeyDeleteResponse> {
  const result = await apiJsonRequest<ApiKeyDeleteResponse>(`/api/v1/keys/${apiKeyId}`, {
    method: "DELETE",
    auth: "admin",
    errorFallback: "API key delete failed"
  });
  if (result?.id !== apiKeyId || result.deleted !== true) {
    throw new SyntaxError("Invalid API key deletion response");
  }
  return result;
}
