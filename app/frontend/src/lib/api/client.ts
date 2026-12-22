/**
 * Shared HTTP primitives for the frontend API client.
 * Domain modules import from here; consumers use `lib/api` facade.
 */

import { apiUrl, type ApiErrorResponse } from "../experiment";

const apiSessionTokenStorageKey = "ab-test-research-designer:api-token:v1";
const adminSessionTokenStorageKey = "ab-test-research-designer:admin-token:v1";
const llmProviderSessionStorageKey = "ab_llm_provider";
const llmTokenSessionStorageKey = "ab_llm_token";

export type LlmProvider = "local" | "openai" | "anthropic";
export type LlmSessionConfig = {
  provider: LlmProvider;
  token: string;
};

export type RequestOptions = {
  signal?: AbortSignal;
};

export type ApiAuthMode = "session" | "admin";

export type ApiJsonRequestOptions = {
  method?: string;
  /** Object/array is JSON.stringified; string body is sent as-is. */
  body?: unknown;
  headers?: Record<string, string>;
  auth?: ApiAuthMode;
  /** Verify an admin credential before saving it to the browser session. */
  adminToken?: string;
  signal?: AbortSignal;
  errorFallback: string;
};

export type ApiBlobRequestOptions = {
  auth?: ApiAuthMode;
  headers?: Record<string, string>;
  errorFallback: string;
  fallbackFilename: string;
};

export type ApiBinaryJsonRequestOptions = {
  body: Blob;
  headers?: Record<string, string>;
  auth?: ApiAuthMode;
  signal?: AbortSignal;
  errorFallback: string;
};

function readSessionValue(key: string): string {
  try {
    return String(globalThis.sessionStorage?.getItem(key) ?? "").trim();
  } catch {
    // The browser can deny access to the storage object itself.
    return "";
  }
}

function writeSessionValue(storage: Storage, key: string, value: string | null) {
  // Do not replace a session we cannot read, or claim a discarded write succeeded.
  if (storage.getItem(key) === value) return;
  if (value === null) storage.removeItem(key);
  else storage.setItem(key, value);
  if (storage.getItem(key) !== value) throw new Error("Session storage did not retain the change");
}

let llmUpdateFailed = false;

export function getLlmSessionConfig(): LlmSessionConfig {
  const provider = readSessionValue(llmProviderSessionStorageKey).toLowerCase();
  if (provider !== "openai" && provider !== "anthropic") return { provider: "local", token: "" };
  return { provider, token: readSessionValue(llmTokenSessionStorageKey) };
}

export function hasLlmStorageError() {
  return llmUpdateFailed;
}

function updateLlmSession(write: (storage: Storage) => void) {
  // Fail closed even if a blocked storage getter starts working again.
  llmUpdateFailed = true;
  write(globalThis.sessionStorage);
  llmUpdateFailed = false;
}

export function setLlmSessionProvider(provider: LlmProvider): void {
  if (provider === "local") return clearLlmSessionConfig();
  const needsNewKey = llmUpdateFailed;
  updateLlmSession(storage => {
    if (needsNewKey || storage.getItem(llmProviderSessionStorageKey) !== provider) {
      writeSessionValue(storage, llmTokenSessionStorageKey, null);
      writeSessionValue(storage, llmProviderSessionStorageKey, provider);
    }
  });
}

export function setLlmSessionToken(token: string): void {
  updateLlmSession(storage => writeSessionValue(storage, llmTokenSessionStorageKey, token.trim() || null));
}

export function clearLlmSessionConfig(): void {
  updateLlmSession(storage => {
    writeSessionValue(storage, llmTokenSessionStorageKey, null);
    writeSessionValue(storage, llmProviderSessionStorageKey, null);
  });
}

export function hasApiSessionToken(): boolean {
  return readSessionValue(apiSessionTokenStorageKey).length > 0;
}

export function hasAdminSessionToken(): boolean {
  return readSessionValue(adminSessionTokenStorageKey).length > 0;
}

export function setApiSessionToken(token: string): void {
  writeSessionValue(globalThis.sessionStorage, apiSessionTokenStorageKey, token.trim() || null);
}

export function clearApiSessionToken(): void {
  writeSessionValue(globalThis.sessionStorage, apiSessionTokenStorageKey, null);
}

export function setAdminSessionToken(token: string): void {
  writeSessionValue(globalThis.sessionStorage, adminSessionTokenStorageKey, token.trim() || null);
}

export function clearAdminSessionToken(): void {
  writeSessionValue(globalThis.sessionStorage, adminSessionTokenStorageKey, null);
}

function currentLanguageHeader(): Record<string, string> {
  if (typeof document === "undefined") {
    return {};
  }
  const language = document.documentElement.lang?.trim();
  return language ? { "Accept-Language": language } : {};
}

function buildHeaders(
  additionalHeaders: Record<string, string> = {},
  token: string = readSessionValue(apiSessionTokenStorageKey)
): Record<string, string> {
  const headers = { ...currentLanguageHeader(), ...additionalHeaders };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

export function buildApiRequestHeaders(): Record<string, string> {
  return buildHeaders({ "Content-Type": "application/json" });
}

function buildAdminHeaders(additionalHeaders: Record<string, string> = {}, token = readSessionValue(adminSessionTokenStorageKey)): Record<string, string> {
  return buildHeaders(additionalHeaders, token);
}

export function buildLlmHeaders(path: string): Record<string, string> {
  if (llmUpdateFailed || (
    path !== "/api/v1/analyze" &&
    path !== "/api/v1/hypotheses/generate" &&
    !path.startsWith("/api/v1/llm/")
  )) {
    return {};
  }

  const config = getLlmSessionConfig();
  if ((config.provider === "openai" || config.provider === "anthropic") && config.token) {
    return {
      "X-AB-LLM-Provider": config.provider,
      "X-AB-LLM-Token": config.token
    };
  }

  return {};
}

async function readJson<T>(response: Response): Promise<T> {
  const data: T = await response.json();
  return data;
}

export class ApiConnectionError extends TypeError {}

export class ApiHttpError extends Error {
  constructor(message: string, readonly status?: number, readonly retryAfterSeconds?: number) {
    super(message);
  }
}

export function isTemporaryRefreshError(error: unknown): boolean {
  if (error instanceof ApiConnectionError) return true;
  if (!(error instanceof ApiHttpError) || error.status === undefined) return false;
  return error.status === 408 || error.status === 429 || error.status >= 500;
}

export type RetryDeadline = { at: number; status: 429 | 503 };

export function retryAfterDeadline(error: unknown): RetryDeadline | null {
  if (!(error instanceof ApiHttpError) || !error.retryAfterSeconds) return null;
  if (error.status !== 429 && error.status !== 503) return null;
  return { at: Date.now() + error.retryAfterSeconds * 1000, status: error.status };
}

export class ApiFallbackError extends ApiHttpError {
  readonly code?: string;

  constructor(fallback: string, code?: string, status?: number, retryAfterSeconds?: number) {
    super(fallback, status, retryAfterSeconds);
    this.code = code;
    this.message = this.formatMessage(fallback);
  }

  formatMessage(fallback: string): string {
    return this.code ? `${fallback} (${this.code})` : fallback;
  }
}

function retryDelay(response: Response): number | undefined {
  const value = response.headers.get("Retry-After")?.trim();
  if (!value || (response.status !== 429 && response.status !== 503)) return;
  const now = Date.now();
  // Date.parse also accepts invalid delays such as "1.25" as calendar dates.
  const seconds = /^\d+$/.test(value) ? Number(value)
    : value.endsWith(" GMT") ? Math.ceil((Date.parse(value) - now) / 1000) : NaN;
  if (seconds > 0 && Number.isFinite(new Date(now + seconds * 1000).getTime())) return seconds;
}

function getResponseError(payload: ApiErrorResponse | null, response: Response, fallback: string): Error {
  const seconds = retryDelay(response);
  if (payload?.error_code === "rate_limited" || payload?.error_code === "auth_rate_limited") {
    const detail = typeof payload.detail === "string" && payload.detail.length > 0 ? payload.detail : "Too many requests";
    return new ApiHttpError(
      seconds ? `${detail}. Retry after ${seconds}s.` : detail,
      response.status,
      seconds
    );
  }
  if (payload?.error_code === "request_body_too_large") {
    if (typeof payload.detail === "string" && payload.detail.length > 0) {
      return new ApiHttpError(`${payload.detail}. Reduce the payload size or raise the backend limit.`, response.status);
    }
    return new ApiHttpError("Request payload is too large for the current backend limit.", response.status);
  }
  if (typeof payload?.detail === "string" && payload.detail.trim()) {
    return new ApiHttpError(payload.detail, response.status, seconds);
  }
  const code = typeof payload?.error_code === "string" ? payload.error_code : undefined;
  return new ApiFallbackError(fallback, code, response.status, seconds);
}

/**
 * Shared typed JSON request primitive for the frontend API client.
 * All JSON endpoints go through here so auth headers, error parsing,
 * and response typing stay in one place (audit F-11).
 */
export async function apiJsonRequest<T>(path: string, options: ApiJsonRequestOptions): Promise<T> {
  const {
    method = "GET",
    body,
    headers: extraHeaders = {},
    auth = "session",
    signal,
    errorFallback
  } = options;

  const withContentType =
    body !== undefined && !("Content-Type" in extraHeaders)
      ? { "Content-Type": "application/json", ...extraHeaders }
      : extraHeaders;

  const headers =
    auth === "admin" ? buildAdminHeaders(withContentType, options.adminToken) : buildHeaders(withContentType);

  const init: RequestInit = { method, headers, signal };
  if (body !== undefined) {
    init.body = typeof body === "string" ? body : JSON.stringify(body);
  }

  const url = apiUrl(path);
  try {
    const response = await fetch(url, init);
    if (!response.ok) {
      const data = await readJson<ApiErrorResponse>(response).catch(() => null);
      throw getResponseError(data, response, errorFallback);
    }
    return await readJson<T>(response);
  } catch (error) {
    if (error instanceof TypeError) throw new ApiConnectionError(error.message);
    throw error;
  }
}

export function downloadFilename(headers: Headers, fallback: string): string {
  const disposition = headers.get("content-disposition") ?? "";
  const quoted = /(?:^|;)\s*filename="([^"]+)"/i.exec(disposition);
  const extended = /(?:^|;)\s*filename\*=UTF-8'[^']*'([^;\s"]+)/i.exec(
    quoted ? disposition.replace(quoted[0], "") : disposition
  );
  if (extended) {
    try {
      return decodeURIComponent(extended[1]);
    } catch {
      // A malformed extended value can still have a usable quoted fallback.
    }
  }
  return quoted?.[1] ?? fallback;
}

/** Download endpoints that return a binary body + optional Content-Disposition filename. */
export async function apiBlobRequest(
  path: string,
  options: ApiBlobRequestOptions
): Promise<{ blob: Blob; filename: string }> {
  const { auth = "session", headers: extraHeaders = {}, errorFallback, fallbackFilename } = options;
  const headers =
    auth === "admin" ? buildAdminHeaders(extraHeaders) : buildHeaders(extraHeaders);

  const response = await fetch(apiUrl(path), { headers });

  if (!response.ok) {
    const data = await response.json().catch(() => ({} as ApiErrorResponse));
    throw getResponseError(data, response, errorFallback);
  }

  const blob = await response.blob();
  return { blob, filename: downloadFilename(response.headers, fallbackFilename) };
}

/** Upload a binary artifact and decode the endpoint's typed JSON response. */
export async function apiBinaryJsonRequest<T>(
  path: string,
  options: ApiBinaryJsonRequestOptions
): Promise<T> {
  const {
    body,
    headers: extraHeaders = {},
    auth = "session",
    signal,
    errorFallback
  } = options;
  const withContentType =
    "Content-Type" in extraHeaders
      ? extraHeaders
      : { "Content-Type": "application/octet-stream", ...extraHeaders };
  const headers =
    auth === "admin" ? buildAdminHeaders(withContentType) : buildHeaders(withContentType);

  const response = await fetch(apiUrl(path), { method: "POST", headers, body, signal });
  const data = await readJson<T & ApiErrorResponse>(response);

  if (!response.ok) {
    throw getResponseError(data, response, errorFallback);
  }

  return data;
}
