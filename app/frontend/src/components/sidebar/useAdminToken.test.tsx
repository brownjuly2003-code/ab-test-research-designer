// @vitest-environment jsdom

import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { t } from "../../i18n";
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

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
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
