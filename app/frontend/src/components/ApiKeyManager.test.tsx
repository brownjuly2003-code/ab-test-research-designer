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
  deleteApiKeyRequest,
  listApiKeysRequest,
  revokeApiKeyRequest,
  type ApiKeyRecord
} from "../lib/api";
import { ApiConnectionError, ApiFallbackError, ApiHttpError } from "../lib/api/client";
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

const revokedKey = { ...partnerKey, revoked_at: "2026-04-21T08:20:00Z" };
const otherKey = { ...partnerKey, id: "key-5", name: "Another partner" };

async function submitKey(container: HTMLElement, name = partnerKey.name) {
  await click(findButton(container, "Create new"));
  await changeValue(container.querySelector<HTMLInputElement>("#api-key-name")!, name);
  await click(findButton(container, "Create key"));
}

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

  it("keeps a confirmed creation alongside earlier keys if the list refresh fails", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [otherKey] })
      .mockRejectedValueOnce(new SyntaxError());
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "one-time-test-value" });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      const names = Array.from(view.container.querySelectorAll("h4"), heading => heading.textContent);
      expect(names).toEqual([partnerKey.name, otherKey.name]);
      expect(view.container.textContent).toContain("one-time-test-value");
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
    } finally {
      await view.unmount();
    }
  });

  it("returns keyboard focus to the opener while a confirmed key refresh is pending", async () => {
    const refresh = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest).mockResolvedValueOnce({ keys: [] }).mockReturnValueOnce(refresh.promise);
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "focus-test-value" });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      const opener = findButton(view.container, "Create new");
      opener.focus();
      await submitKey(view.container);
      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
      expect(document.activeElement === opener).toBe(true);
    } finally {
      refresh.resolve({ keys: [partnerKey] });
      await flushEffects();
      await view.unmount();
    }
  });

  it("hides a revoked secret before the next list arrives and keeps the revocation if it fails", async () => {
    const refresh = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [] })
      .mockResolvedValueOnce({ keys: [partnerKey] })
      .mockReturnValueOnce(refresh.promise);
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "one-time-test-value" });
    vi.mocked(revokeApiKeyRequest).mockResolvedValue(revokedKey);

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      expect(view.container.textContent).toContain("one-time-test-value");
      await click(findButton(view.container, "Revoke"));
      expect(revokeApiKeyRequest).toHaveBeenCalledExactlyOnceWith(partnerKey.id);
      expect(view.container.textContent).not.toContain("one-time-test-value");
      expect(view.container.textContent).not.toContain(i18n.t("apiKeys.actions.copyKey"));
      refresh.reject(new SyntaxError());
      await flushEffects();
      expect(view.container.textContent).toContain(i18n.t("apiKeys.labels.revoked"));
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
      expect(view.container.textContent).not.toContain("one-time-test-value");
    } finally {
      await view.unmount();
    }
  });

  it("keeps a confirmed deletion when the list refresh fails", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [revokedKey, otherKey] })
      .mockRejectedValueOnce(new SyntaxError());
    vi.mocked(deleteApiKeyRequest).mockResolvedValue({ id: partnerKey.id, deleted: true });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      const remove = findButton(view.container, "Delete");
      await click(remove);
      await click(remove);
      expect(deleteApiKeyRequest).toHaveBeenCalledExactlyOnceWith(partnerKey.id);
      expect(view.container.textContent).not.toContain(partnerKey.name);
      expect(view.container.textContent).toContain(otherKey.name);
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
    } finally {
      await view.unmount();
    }
  });

  it("never offers to copy a secret once the server reports its revocation", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [] })
      .mockResolvedValueOnce({ keys: [revokedKey] });
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "expired-test-value" });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      expect(view.container.textContent).toContain(i18n.t("apiKeys.labels.revoked"));
      expect(view.container.textContent).not.toContain("expired-test-value");
    } finally {
      await view.unmount();
    }
  });

  it("prevents overlapping changes and keeps the secret of a different active key", async () => {
    const revoking = deferred<ApiKeyRecord>();
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [partnerKey] })
      .mockResolvedValueOnce({ keys: [partnerKey, otherKey] })
      .mockResolvedValueOnce({ keys: [revokedKey, otherKey] });
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...otherKey, plaintext_key: "active-test-value" });
    vi.mocked(revokeApiKeyRequest).mockReturnValueOnce(revoking.promise);
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container, otherKey.name);
      await click(findButton(view.container, "Revoke"));
      expect(findButton(view.container, "Revoking...").disabled).toBe(true);
      expect(findButton(view.container, "Revoke").disabled).toBe(true);
      expect(findButton(view.container, "Create new").disabled).toBe(true);
      revoking.resolve(revokedKey);
      await flushEffects();
      expect(findButton(view.container, "Revoke").disabled).toBe(false);
      expect(view.container.textContent).toContain("active-test-value");
    } finally {
      await view.unmount();
    }
  });

  it("keeps copy feedback with its own key and translates it without copying again", async () => {
    const copied = deferred<void>();
    const writeText = vi.fn().mockReturnValueOnce(copied.promise).mockResolvedValue(undefined);
    const original = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [] })
      .mockResolvedValueOnce({ keys: [partnerKey] })
      .mockResolvedValueOnce({ keys: [otherKey, partnerKey] });
    vi.mocked(createApiKeyRequest)
      .mockResolvedValueOnce({ ...partnerKey, plaintext_key: "first-test-value" })
      .mockResolvedValueOnce({ ...otherKey, plaintext_key: "second-test-value" });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      await click(findButton(view.container, "Copy key"));
      await submitKey(view.container, otherKey.name);
      copied.resolve();
      await flushEffects();
      expect(view.container.textContent).not.toContain(i18n.t("apiKeys.status.copied"));
      expect(view.container.textContent).not.toContain("first-test-value");
      await click(findButton(view.container, "Copy key"));
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.copied"));
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.copied"));
      expect(writeText.mock.calls).toEqual([["first-test-value"], ["second-test-value"]]);
    } finally {
      await view.unmount();
      if (original) Object.defineProperty(navigator, "clipboard", original);
      else Reflect.deleteProperty(navigator, "clipboard");
      await i18n.changeLanguage("en");
    }
  });

  it.each([null, new SyntaxError("Invalid list")])("translates list errors without reloading or showing an empty list (%s)", async failure => {
    const initial = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest).mockReturnValueOnce(initial.promise);
    await i18n.changeLanguage("en");

    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      initial.reject(failure);
      await flushEffects();
      expect(view.container.textContent).toContain("API key list unavailable.");
      expect(view.container.textContent).not.toContain(i18n.t("apiKeys.empty"));
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
      expect(view.container.textContent).not.toContain("API key list unavailable.");
      expect(listApiKeysRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it("shows the empty list message after a confirmed empty response", async () => {
    vi.mocked(listApiKeysRequest).mockResolvedValueOnce({ keys: [], total: 0 });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      expect(view.container.textContent).toContain(i18n.t("apiKeys.empty"));
      expect(view.container.textContent).not.toContain(i18n.t("apiKeys.status.loadFailed"));
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("waits out a %i before a manual list refresh without repeating creation", async status => {
    vi.useFakeTimers();
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [] })
      .mockRejectedValueOnce(new ApiFallbackError("List failed", "busy", status, 30))
      .mockResolvedValueOnce({ keys: [partnerKey, otherKey] });
    vi.mocked(createApiKeyRequest).mockResolvedValue({ ...partnerKey, plaintext_key: "test-value" });
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      const button = findButton(view.container, "Refresh key list");
      expect(button.disabled).toBe(true);
      expect(view.container.textContent).toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      expect(view.container.textContent).toContain("API key list unavailable. (busy)");
      expect(view.container.textContent).toContain("test-value");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed") + " (busy)");
      expect(button.textContent).toBe("Обновить список ключей");
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(button.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(button.disabled).toBe(false);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
      await click(button);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(3);
      expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
      expect(view.container.textContent).toContain(otherKey.name);
      expect(view.container.textContent).toContain("test-value");
      expect(view.container.textContent).not.toContain("(busy)");
    } finally {
      vi.useRealTimers();
      await view.unmount();
      await i18n.changeLanguage("en");
    }
  });

  it.each([
    new SyntaxError("Invalid response"),
    new ApiConnectionError("Network offline"),
    new ApiHttpError("Request timed out", 408),
    new ApiHttpError("Audit unavailable", 500),
    new ApiFallbackError("Proxy failure", undefined, 502),
    new ApiHttpError("Gateway timeout", 504)
  ])(
    "keeps the form after an unconfirmed creation and checks the list without a second write (%s)", async cause => {
      vi.mocked(listApiKeysRequest)
        .mockResolvedValueOnce({ keys: [] })
        .mockResolvedValueOnce({ keys: [partnerKey] });
      vi.mocked(createApiKeyRequest).mockRejectedValueOnce(cause);
      const view = await renderIntoDocument(<ApiKeyManager />);
      try {
        await submitKey(view.container);
        const dialog = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
        expect(dialog.querySelector<HTMLInputElement>("#api-key-name")?.value).toBe(partnerKey.name);
        expect(dialog.textContent).toContain("Could not confirm the change");
        expect(view.container.textContent).not.toContain(cause.message);
        expect(view.container.textContent).not.toContain(i18n.t("apiKeys.plaintext.title"));
        await act(async () => {
          dialog.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
        });
        expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
        expect(findButton(dialog, "Create key").disabled).toBe(true);
        expect(listApiKeysRequest).toHaveBeenCalledTimes(1);
        await click(findButton(dialog, "Refresh key list"));
        expect(dialog.isConnected).toBe(false);
        expect(view.container.querySelector("h4")?.textContent).toBe(partnerKey.name);
        expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
        expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
        await click(findButton(view.container, "Create new"));
        expect(view.container.querySelector<HTMLInputElement>("#api-key-name")?.value).toBe(partnerKey.name);
        expect(findButton(view.container, "Create key").disabled).toBe(false);
      } finally {
        await view.unmount();
      }
    }
  );

  it("keeps a creation unresolved through a late initial list and a different key's revocation", async () => {
    const initial = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest)
      .mockReturnValueOnce(initial.promise)
      .mockRejectedValueOnce(new ApiConnectionError("List unavailable"))
      .mockResolvedValueOnce({ keys: [revokedKey, otherKey] });
    vi.mocked(createApiKeyRequest).mockRejectedValueOnce(new ApiHttpError("Gateway timeout", 504));
    vi.mocked(revokeApiKeyRequest).mockResolvedValueOnce(revokedKey);
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container, otherKey.name);
      await click(findButton(view.container, "Close"));
      initial.resolve({ keys: [partnerKey] });
      await flushEffects();
      await click(findButton(view.container, "Revoke"));
      expect(revokeApiKeyRequest).toHaveBeenCalledExactlyOnceWith(partnerKey.id);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(2);
      await click(findButton(view.container, "Create new"));
      const dialog = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      expect(findButton(dialog, "Create key").disabled).toBe(true);
      expect(dialog.textContent).toContain("Could not confirm the change");
      await click(findButton(dialog, "Refresh key list"));
      expect(view.container.textContent).toContain(otherKey.name);
      expect(view.container.textContent).not.toContain("Could not confirm the change");
      expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(3);
    } finally {
      await view.unmount();
    }
  });

  it("identifies the previous secret when the next key was issued without its response", async () => {
    vi.mocked(listApiKeysRequest)
      .mockResolvedValueOnce({ keys: [] })
      .mockResolvedValueOnce({ keys: [partnerKey] })
      .mockResolvedValueOnce({ keys: [otherKey, partnerKey] });
    vi.mocked(createApiKeyRequest)
      .mockResolvedValueOnce({ ...partnerKey, plaintext_key: "first-test-value" })
      .mockRejectedValueOnce(new ApiConnectionError("Interrupted"));
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      await submitKey(view.container, otherKey.name);
      const alert = view.container.querySelector('[role="dialog"] [role="alert"]');
      expect.soft(alert?.textContent).toContain("revoke it before creating a replacement");
      await click(findButton(view.container, "Refresh key list"));
      const card = findButton(view.container, "Copy key").closest(".card");
      expect(card?.textContent).toContain("first-test-value");
      expect(card?.textContent).toContain(partnerKey.id);
      expect(card?.textContent).not.toContain(otherKey.id);
      expect(createApiKeyRequest).toHaveBeenCalledTimes(2);
    } finally {
      await view.unmount();
    }
  });

  it("allows resubmission after a rate limit expires without requiring a list refresh", async () => {
    vi.useFakeTimers();
    vi.mocked(listApiKeysRequest).mockResolvedValue({ keys: [] });
    vi.mocked(createApiKeyRequest).mockRejectedValueOnce(new ApiHttpError("Too many requests", 429, 30));
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      const submit = findButton(view.container, "Create key");
      expect(submit.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(30_000); });
      expect(submit.disabled).toBe(false);
      expect(view.container.textContent).not.toContain("Refresh key list");
      expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
      expect(listApiKeysRequest).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("keeps a server rejection visible inside the dialog even if an older list fails", async () => {
    const pending = deferred<Awaited<ReturnType<typeof listApiKeysRequest>>>();
    vi.mocked(listApiKeysRequest).mockReturnValueOnce(pending.promise);
    vi.mocked(createApiKeyRequest).mockRejectedValueOnce(new ApiHttpError("Operator access required", 403));
    const view = await renderIntoDocument(<ApiKeyManager />);
    try {
      await submitKey(view.container);
      expect(findButton(view.container, "Create key").disabled).toBe(false);
      pending.reject(new SyntaxError("Old list"));
      await flushEffects();
      await act(async () => { await i18n.changeLanguage("ru"); });
      const dialog = view.container.querySelector('[role="dialog"]');
      expect(dialog?.textContent).toContain("Operator access required");
      expect(view.container.textContent).toContain(i18n.t("apiKeys.status.loadFailed"));
      expect(createApiKeyRequest).toHaveBeenCalledTimes(1);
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
