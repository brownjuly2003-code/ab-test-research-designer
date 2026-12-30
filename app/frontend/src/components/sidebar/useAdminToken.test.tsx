// @vitest-environment jsdom

import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";

import ruLocale from "../../../public/locales/ru.json";
import i18n, { t } from "../../i18n";
import { listApiKeysRequest, setAdminSessionToken } from "../../lib/api";
import { renderIntoDocument } from "../../test/dom";
import { useAdminToken, type AdminToken } from "./useAdminToken";

const existingToken = "existing-test-token";
const candidateToken = "candidate-test-token";
const storageFailure = "sidebarPanel.status.adminTokenStorageFailed";

async function renderAdminToken() {
  let token!: AdminToken;
  const setActiveTab = vi.fn();

  function Harness() {
    token = useAdminToken("system", setActiveTab);
    return null;
  }

  const view = await renderIntoDocument(<Harness />);
  await act(async () => token.setDraft(candidateToken));
  return { getToken: () => token, setActiveTab, unmount: view.unmount };
}

function readAuthorization(init?: RequestInit) {
  return new Headers(init?.headers).get("Authorization");
}

afterEach(async () => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  await i18n.changeLanguage("en");
});

const key = { id: "test-id", name: "Reports", scope: "read", created_at: "2026-12-22T13:00:00Z" };

it.each([
  { reason: "null body", body: null },
  { reason: "missing list", body: { detail: "No list" } },
  { reason: "non-array list", body: { keys: {} } },
  { reason: "incomplete list", body: { keys: [], total: 1 } },
  { reason: "null entry", body: { keys: [null] } },
  { reason: "invalid name", body: { keys: [{ ...key, name: {} }] } },
  { reason: "unknown scope", body: { keys: [{ ...key, scope: "other" }] } },
  { reason: "invalid timestamp type", body: { keys: [{ ...key, revoked_at: true }] } },
  { reason: "invalid limit", body: { keys: [{ ...key, rate_limit_requests: "10" }] } }
])("keeps the working admin session on a malformed success response ($reason)", async ({ body }) => {
  setAdminSessionToken(existingToken);
  const view = await renderAdminToken();
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json(body))
    .mockResolvedValueOnce(Response.json({ keys: [] }));

  try {
    await act(async () => view.getToken().onSave());
    await listApiKeysRequest();
    expect(readAuthorization(fetch.mock.calls[1]?.[1])).toBe(`Bearer ${existingToken}`);
    expect(view.getToken()).toMatchObject({
      configured: true, draft: candidateToken, status: t("sidebarPanel.status.adminTokenVerificationFailed")
    });
    expect(view.setActiveTab).not.toHaveBeenCalled();
  } finally {
    await view.unmount();
  }
});

it("translates the pending, accepted and cleared admin status without another verification", async () => {
  i18n.addResourceBundle("ru", "common", ruLocale);
  const view = await renderAdminToken();
  let finish!: (response: Response) => void;
  const fetch = vi.spyOn(globalThis, "fetch").mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));

  try {
    let saving!: Promise<void>;
    await act(async () => { saving = view.getToken().onSave(); });
    const pending = view.getToken().status;
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(view.getToken().status).toBe(ruLocale.sidebarPanel.status.verifyingAdminToken);
    expect(view.getToken().status).not.toBe(pending);
    await act(async () => {
      finish(Response.json({ keys: [key], total: 1 }));
      await saving;
    });
    expect(view.getToken()).toMatchObject({ configured: true, draft: "", status: ruLocale.sidebarPanel.status.adminTokenAccepted });
    expect(view.setActiveTab).toHaveBeenCalledExactlyOnceWith("apiKeys");
    await act(async () => { await i18n.changeLanguage("en"); });
    expect(view.getToken().status).toBe(t("sidebarPanel.status.adminTokenAccepted"));
    await act(async () => view.getToken().onClear());
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(view.getToken()).toMatchObject({ configured: false, status: ruLocale.sidebarPanel.status.adminTokenCleared });
    expect(fetch).toHaveBeenCalledTimes(1);
  } finally {
    await view.unmount();
  }
});

it.each([
  { body: { detail: "Operator access required" }, message: "Operator access required" },
  { body: { error_code: "denied" }, message: ruLocale.sidebarPanel.status.adminTokenVerificationFailed + " (denied)" }
])("keeps server details and translates the verification fallback for $body", async ({ body, message }) => {
  i18n.addResourceBundle("ru", "common", ruLocale);
  const view = await renderAdminToken();
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body, { status: 403 }));
  try {
    await act(async () => view.getToken().onSave());
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(view.getToken()).toMatchObject({ configured: false, draft: candidateToken, status: message });
    expect(fetch).toHaveBeenCalledTimes(1);
  } finally {
    await view.unmount();
  }
});

it("shares an unfinished check when the same admin token is submitted again after edits", async () => {
  const view = await renderAdminToken();
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockImplementation(async () => (await pending).clone());
  try {
    let first!: Promise<void>;
    let repeated!: Promise<void>;
    await act(async () => { first = view.getToken().onSave(); });
    await act(async () => view.getToken().setDraft("unsaved-test-token"));
    expect(view.getToken().canSave).toBe(true);
    await act(async () => view.getToken().setDraft(` ${candidateToken} `));
    await act(async () => { repeated = view.getToken().onSave(); });
    await act(async () => {
      finish(Response.json({ keys: [] }));
      await Promise.all([first, repeated]);
    });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(view.getToken()).toMatchObject({ configured: true, draft: "" });
    expect(view.setActiveTab).toHaveBeenCalledExactlyOnceWith("apiKeys");

    await act(async () => view.getToken().setDraft(candidateToken));
    await act(async () => view.getToken().onSave());
    expect(fetch).toHaveBeenCalledTimes(2);
  } finally {
    await view.unmount();
  }
});

it.each(["cleared", "replaced"])("checks the token anew after the admin session is %s", async action => {
  setAdminSessionToken(existingToken);
  const view = await renderAdminToken();
  let finish!: (response: Response) => void;
  const fetch = vi.spyOn(globalThis, "fetch").mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  if (action === "replaced") fetch.mockResolvedValueOnce(Response.json({ keys: [] }));
  fetch.mockResolvedValueOnce(Response.json({ detail: "Current check rejected" }, { status: 403 }));
  try {
    let previous!: Promise<void>;
    let current!: Promise<void>;
    await act(async () => { previous = view.getToken().onSave(); });
    if (action === "cleared") {
      await act(async () => view.getToken().onClear());
    } else {
      await act(async () => view.getToken().setDraft("replacement-test-token"));
      await act(async () => view.getToken().onSave());
    }
    await act(async () => view.getToken().setDraft(candidateToken));
    await act(async () => { current = view.getToken().onSave(); });
    await act(async () => {
      finish(Response.json({ keys: [] }));
      await Promise.all([previous, current]);
    });
    expect(view.getToken()).toMatchObject({
      configured: action === "replaced", draft: candidateToken, status: "Current check rejected"
    });
    expect(view.setActiveTab).toHaveBeenCalledTimes(action === "replaced" ? 1 : 0);
    expect(fetch.mock.calls.filter(([, init]) => readAuthorization(init) === `Bearer ${candidateToken}`)).toHaveLength(2);
  } finally {
    await view.unmount();
  }
});

it.each([403, 503])("keeps a longer client delay when the current check returns HTTP %i", async status => {
  vi.useFakeTimers();
  const view = await renderAdminToken();
  let finishFirst!: (response: Response) => void;
  let finishLast!: (response: Response) => void;
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockReturnValueOnce(new Promise(resolve => { finishFirst = resolve; }))
    .mockReturnValueOnce(new Promise(resolve => { finishLast = resolve; }));
  try {
    let first!: Promise<void>;
    let last!: Promise<void>;
    await act(async () => { first = view.getToken().onSave(); });
    await act(async () => view.getToken().setDraft("new-test-token"));
    await act(async () => { last = view.getToken().onSave(); });
    await act(async () => {
      finishFirst(Response.json({}, { status: 429, headers: { "Retry-After": "30" } }));
      await first;
    });
    await act(async () => {
      finishLast(Response.json({ detail: "Latest response" }, { status, headers: { "Retry-After": "10" } }));
      await last;
    });
    await act(async () => { vi.advanceTimersByTime(10_000); });
    expect(view.getToken()).toMatchObject({ draft: "new-test-token", status: "Latest response", canSave: false });
    expect(view.getToken().wait).toContain("Too many requests.");
    await act(async () => { vi.advanceTimersByTime(20_000); });
    expect(view.getToken().canSave).toBe(true);
    expect(fetch).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
    await view.unmount();
  }
});

it("preserves the admin session and draft when clearing fails during verification", async () => {
  setAdminSessionToken(existingToken);
  const view = await renderAdminToken();
  let finishVerification!: (response: Response) => void;
  const pendingResponse = new Promise<Response>(resolve => { finishVerification = resolve; });
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockReturnValueOnce(pendingResponse)
    .mockImplementation(async () => Response.json({ keys: [] }));
  const removeItem = vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
    throw new DOMException(`Storage denied access to ${existingToken}`, "SecurityError");
  });

  try {
    let pendingSave!: Promise<void>;
    await act(async () => { pendingSave = view.getToken().onSave(); });
    expect(readAuthorization(fetch.mock.calls[0]?.[1])).toBe(`Bearer ${candidateToken}`);
    await act(async () => view.getToken().onClear());
    removeItem.mockRestore();
    await act(async () => {
      finishVerification(Response.json({ keys: [] }));
      await pendingSave;
    });

    expect(view.getToken()).toMatchObject({ configured: true, draft: candidateToken, status: t(storageFailure) });
    expect(view.setActiveTab).not.toHaveBeenCalled();
    await listApiKeysRequest();
    expect(readAuthorization(fetch.mock.calls[1]?.[1])).toBe(`Bearer ${existingToken}`);
  } finally {
    await view.unmount();
  }
});

it("preserves the admin session and draft when saving a verified token fails", async () => {
  setAdminSessionToken(existingToken);
  const view = await renderAdminToken();
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () => Response.json({ keys: [] }));
  const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error(`Storage denied access to ${candidateToken}`);
  });

  try {
    await act(async () => view.getToken().onSave());

    expect(setItem).toHaveBeenCalledTimes(1);
    expect(view.getToken()).toMatchObject({ configured: true, draft: candidateToken, status: t(storageFailure) });
    expect(view.setActiveTab).not.toHaveBeenCalled();
    await listApiKeysRequest();
    expect(fetch.mock.calls.map(([, init]) => readAuthorization(init))).toEqual([
      `Bearer ${candidateToken}`,
      `Bearer ${existingToken}`
    ]);
  } finally {
    await view.unmount();
  }
});
