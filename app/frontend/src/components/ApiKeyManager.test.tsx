// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    createApiKeyRequest: vi.fn(),
    deleteApiKeyRequest: vi.fn(),
    listApiKeysRequest: vi.fn(),
    revokeApiKeyRequest: vi.fn()
  };
});

import ApiKeyManager from "./ApiKeyManager";
import i18n from "../i18n";
import {
  createApiKeyRequest,
  listApiKeysRequest,
  revokeApiKeyRequest,
  type ApiKeyRecord
} from "../lib/api";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../test/dom";

const partnerKey = {
  id: "key-4",
  name: "Partner automation key",
  scope: "read",
  created_at: "2026-04-21T08:00:00Z",
  last_used_at: null,
  revoked_at: null,
  rate_limit_requests: null,
  rate_limit_window_seconds: null
} satisfies ApiKeyRecord;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((complete, fail) => { resolve = complete; reject = fail; });
  return { promise, resolve, reject };
}

describe("ApiKeyManager", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders the existing key list", async () => {
    vi.mocked(listApiKeysRequest).mockResolvedValue({
      keys: [
        {
          id: "key-1",
          name: "Partner read key",
          scope: "read",
          created_at: "2026-04-21T07:00:00Z",
          last_used_at: null,
          revoked_at: null,
          rate_limit_requests: null,
          rate_limit_window_seconds: null
        }
      ],
      total: 1
    });

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Partner read key");
      expect(view.container.textContent).toMatch(/Scope\s+Read|read/i);
      expect(view.container.textContent).toMatch(/Global default|глобальн/i);
    } finally {
      await view.unmount();
    }
  });

  it("creates a new key and reveals the plaintext value once", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [], total: 0 })
      .mockResolvedValueOnce({
        keys: [
          {
            id: "key-2",
            name: "Partner write key",
            scope: "write",
            created_at: "2026-04-21T08:00:00Z",
            last_used_at: null,
            revoked_at: null,
            rate_limit_requests: 25,
            rate_limit_window_seconds: 60
          }
        ],
        total: 1
      });
    vi.mocked(createApiKeyRequest).mockResolvedValue({
      id: "key-2",
      name: "Partner write key",
      scope: "write",
      created_at: "2026-04-21T08:00:00Z",
      last_used_at: null,
      revoked_at: null,
      rate_limit_requests: 25,
      rate_limit_window_seconds: 60,
      plaintext_key: "abk_secret_value"
    });

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await flushEffects();

      await click(findButton(view.container, "Create new"));
      await flushEffects();

      const nameInput = view.container.querySelector("#api-key-name");
      const scopeSelect = view.container.querySelector("#api-key-scope");
      const requestsInput = view.container.querySelector("#api-key-rate-limit-requests");
      const windowInput = view.container.querySelector("#api-key-rate-limit-window");

      if (!(nameInput instanceof HTMLInputElement)) {
        throw new Error("Name input was not rendered");
      }
      if (!(scopeSelect instanceof HTMLSelectElement)) {
        throw new Error("Scope select was not rendered");
      }
      if (!(requestsInput instanceof HTMLInputElement)) {
        throw new Error("Rate limit requests input was not rendered");
      }
      if (!(windowInput instanceof HTMLInputElement)) {
        throw new Error("Rate limit window input was not rendered");
      }

      await changeValue(nameInput, "Partner write key");
      await changeValue(scopeSelect, "write");
      await changeValue(requestsInput, "25");
      await changeValue(windowInput, "60");
      await click(findButton(view.container, "Create key"));
      await flushEffects();
      await flushEffects();

      expect(createApiKeyRequest).toHaveBeenCalledWith({
        name: "Partner write key",
        scope: "write",
        rate_limit_requests: 25,
        rate_limit_window_seconds: 60
      });
      expect(view.container.textContent).toContain("This secret is shown only once");
      expect(view.container.textContent).toContain("abk_secret_value");
      expect(view.container.textContent).toContain("Partner write key");
    } finally {
      await view.unmount();
    }
  });

  it.each(["empty list", "failure"])("preserves a newly created key when the initial list returns %s last", async (outcome) => {
    const initial = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest)
      .mockReturnValueOnce(initial.promise)
      .mockResolvedValueOnce({ keys: [partnerKey], total: 1 });
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "test-plaintext" });

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await click(findButton(view.container, "Create new"));
      await changeValue(view.container.querySelector<HTMLInputElement>("#api-key-name")!, partnerKey.name);
      await click(findButton(view.container, "Create key"));
      await flushEffects();
      expect(view.container.querySelector("h4")?.textContent).toBe(partnerKey.name);

      if (outcome === "failure") initial.reject(new Error("Initial list failed"));
      else initial.resolve({ keys: [], total: 0 });
      await flushEffects();
      expect(view.container.querySelector("h4")?.textContent).toBe(partnerKey.name);
      expect(view.container.textContent).not.toContain("Initial list failed");
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
    } finally {
      await view.unmount();
    }
  });

  it("does not reload API keys when a mutation from a closed manager completes", async () => {
    const revoked = deferred<Awaited<ReturnType<typeof revokeApiKeyRequest>>>();
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [partnerKey], total: 1 })
      .mockResolvedValue({ keys: [], total: 0 });
    vi.mocked(revokeApiKeyRequest).mockReturnValueOnce(revoked.promise);

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await click(findButton(view.container, "Revoke"));
      expect(revokeApiKeyRequest).toHaveBeenCalledWith(partnerKey.id);
      await view.rerender(<></>);
      await view.rerender(<ApiKeyManager />);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);

      revoked.resolve({ ...partnerKey, revoked_at: "2026-04-21T08:20:00Z" });
      await flushEffects();
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
    } finally {
      await view.unmount();
    }
  });

  it("translates the list fallback after a locale change without loading again", async () => {
    const initial = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest).mockReturnValueOnce(initial.promise);
    await i18n.changeLanguage("en");

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      initial.reject(null);
      await flushEffects();
      expect(view.container.textContent).toContain("API key list unavailable.");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
      expect(view.container.textContent).not.toContain("API key list unavailable.");
      expect(listApiKeysRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("revokes an active key and refreshes the list", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({
        keys: [
          {
            id: "key-3",
            name: "Partner write key",
            scope: "write",
            created_at: "2026-04-21T08:00:00Z",
            last_used_at: "2026-04-21T08:10:00Z",
            revoked_at: null,
            rate_limit_requests: null,
            rate_limit_window_seconds: null
          }
        ],
        total: 1
      })
      .mockResolvedValueOnce({
        keys: [
          {
            id: "key-3",
            name: "Partner write key",
            scope: "write",
            created_at: "2026-04-21T08:00:00Z",
            last_used_at: "2026-04-21T08:10:00Z",
            revoked_at: "2026-04-21T08:20:00Z",
            rate_limit_requests: null,
            rate_limit_window_seconds: null
          }
        ],
        total: 1
      });
    vi.mocked(revokeApiKeyRequest).mockResolvedValue({
      id: "key-3",
      name: "Partner write key",
      scope: "write",
      created_at: "2026-04-21T08:00:00Z",
      last_used_at: "2026-04-21T08:10:00Z",
      revoked_at: "2026-04-21T08:20:00Z",
      rate_limit_requests: null,
      rate_limit_window_seconds: null
    });

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await flushEffects();

      await click(findButton(view.container, "Revoke"));
      await flushEffects();
      await flushEffects();

      expect(revokeApiKeyRequest).toHaveBeenCalledWith("key-3");
      expect(view.container.textContent).toContain("Revoked");
      expect(view.container.textContent).toContain("Delete");
    } finally {
      await view.unmount();
    }
  });
});
