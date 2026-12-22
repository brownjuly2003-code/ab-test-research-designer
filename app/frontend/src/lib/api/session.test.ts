// @vitest-environment jsdom

import { afterEach, expect, it, vi } from "vitest";

import { buildApiRequestHeaders } from "../../components/results/resultsShared";
import {
  buildLlmHeaders,
  clearAdminSessionToken,
  clearApiSessionToken,
  clearLlmSessionConfig,
  getLlmSessionConfig,
  hasAdminSessionToken,
  hasApiSessionToken,
  setAdminSessionToken,
  setApiSessionToken,
  setLlmSessionProvider,
  setLlmSessionToken
} from "./client";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  document.documentElement.removeAttribute("lang");
});

it("reports missing session storage on writes while guest calls still work", () => {
  vi.stubGlobal("sessionStorage", undefined);
  expect(() => setApiSessionToken("candidate")).toThrow();
  expect(() => setAdminSessionToken("candidate")).toThrow();
  expect(() => setLlmSessionProvider("openai")).toThrow();
  expect(() => setLlmSessionToken("candidate")).toThrow();
  expect(clearApiSessionToken).toThrow();
  expect(clearAdminSessionToken).toThrow();
  expect(clearLlmSessionConfig).toThrow();
  expect(buildApiRequestHeaders()).not.toHaveProperty("Authorization");
  expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
});

it.each([
  ["API", setApiSessionToken],
  ["admin", setAdminSessionToken]
] as const)("does not replace an unreadable %s session", (_, save) => {
  save("original");
  const reject = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new DOMException("Session inaccessible", "SecurityError");
  });
  const writes = vi.spyOn(Storage.prototype, "setItem");
  expect(() => save("replacement")).toThrow();
  expect(writes).not.toHaveBeenCalled();
  reject.mockRestore();
  expect(sessionStorage.getItem(sessionStorage.key(0)!)).toBe("original");
});

it("detects discarded writes and deletions instead of claiming a credential was updated", () => {
  setAdminSessionToken("original");
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => undefined);
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => undefined);
  expect(() => setAdminSessionToken("candidate")).toThrow();
  expect(clearAdminSessionToken).toThrow();
  expect(hasAdminSessionToken()).toBe(true);
});

it("does not send an earlier provider's key to the next provider", () => {
  setLlmSessionProvider("anthropic");
  setLlmSessionToken("old-key");
  setLlmSessionProvider("anthropic");
  expect(getLlmSessionConfig().token).toBe("old-key");
  setLlmSessionProvider("openai");
  expect(getLlmSessionConfig()).toEqual({ provider: "openai", token: "" });
  expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
});

it("ignores an orphan key and drops it before selecting a provider", () => {
  sessionStorage.setItem("ab_llm_token", "unbound-key");
  expect(getLlmSessionConfig()).toEqual({ provider: "local", token: "" });
  setLlmSessionProvider("openai");
  expect(buildLlmHeaders("/api/v1/hypotheses/generate")).toEqual({});
});

it.each(["sessionStorage getter", "getItem"])("keeps guest requests usable when %s throws", source => {
  document.documentElement.lang = "fr";
  setApiSessionToken("guest-token");
  setAdminSessionToken("operator-token");
  setLlmSessionProvider("openai");
  setLlmSessionToken("provider-token");
  const deny = () => { throw new DOMException("Storage blocked", "SecurityError"); };
  const blocked = source === "getItem"
    ? vi.spyOn(Storage.prototype, "getItem").mockImplementation(deny)
    : vi.spyOn(window, "sessionStorage", "get").mockImplementation(deny);

  expect(hasApiSessionToken()).toBe(false);
  expect(hasAdminSessionToken()).toBe(false);
  expect(getLlmSessionConfig()).toEqual({ provider: "local", token: "" });
  expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
  const headers = { "Accept-Language": "fr", "Content-Type": "application/json" };
  expect(buildApiRequestHeaders()).toEqual(headers);

  blocked.mockRestore();
  expect(buildApiRequestHeaders()).toEqual({ ...headers, Authorization: "Bearer guest-token" });
  expect(hasAdminSessionToken()).toBe(true);
  expect(getLlmSessionConfig()).toEqual({ provider: "openai", token: "provider-token" });
});
