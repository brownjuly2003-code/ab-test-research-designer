// @vitest-environment jsdom

import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";

import i18n from "../../i18n";
import { setAdminSessionToken, setApiSessionToken } from "../../lib/api";
import { click, findButton, renderIntoDocument } from "../../test/dom";
import ApiKeysTab from "./ApiKeysTab";

async function openTab(reply: () => Response | Promise<Response>) {
  const authorizations: (string | null)[] = [];
  const fetchLocale = globalThis.fetch;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = new URL(input instanceof Request ? input.url : String(input), window.location.href).pathname;
    if (path.startsWith("/locales/")) return fetchLocale(input, init);
    if (path === "/api/v1/keys") return Response.json({ keys: [] });
    if (path === "/api/v1/webhooks") return Response.json({ subscriptions: [] });
    if (path !== "/api/v1/slack/status") throw new Error(`Unexpected path: ${path}`);
    authorizations.push(new Headers(init?.headers).get("Authorization"));
    return reply();
  });
  setAdminSessionToken("admin-test-value");
  const view = await renderIntoDocument(<ApiKeysTab />);
  const tile = view.container.querySelector<HTMLElement>('[data-testid="slack-app-tile"]')!;
  return { ...view, tile, authorizations };
}

afterEach(async () => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
  await i18n.changeLanguage("en");
});

it("uses the API session once while the language changes during and after a Slack check", async () => {
  setApiSessionToken("read-test-value");
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const { tile, authorizations, unmount } = await openTab(async () => (await pending).clone());
  try {
    expect(tile.textContent).toContain("Checking...");
    expect.soft(tile.textContent).not.toContain("Ready to install");
    await act(async () => { await i18n.changeLanguage("ru"); });
    await act(async () => { finish(Response.json({ configured: true, installed: true, team_name: "Research" })); });
    expect(tile.textContent).toContain(i18n.t("sidebarPanel.slackApp.installedWorkspace", { workspace: "Research" }));
    await act(async () => { await i18n.changeLanguage("en"); });
    expect(findButton(tile, "Reinstall Slack App").disabled).toBe(false);
    expect(authorizations).toEqual(["Bearer read-test-value"]);
  } finally {
    await unmount();
  }
});

it("explains missing API access without sending the admin token or claiming Slack is ready", async () => {
  const { tile, authorizations, unmount } = await openTab(() => Response.json({ detail: "Unauthorized" }, { status: 401 }));
  try {
    expect(authorizations).toEqual([null]);
    expect.soft(tile.textContent).toContain("API session token");
    expect.soft(tile.textContent).not.toContain("Not installed");
    expect.soft(tile.textContent).not.toContain("Ready to install");
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(authorizations).toEqual([null]);
    expect(tile.textContent).toContain(i18n.t("sidebarPanel.slackApp.sessionRequired"));
  } finally {
    await unmount();
  }
});

it("offers installation after the server confirms Slack is configured and not installed", async () => {
  const { tile, unmount } = await openTab(() => Response.json({ configured: true, installed: false }));
  try {
    expect(tile.textContent).toContain("Ready to install");
    expect(findButton(tile, "Install Slack App").disabled).toBe(false);
  } finally {
    await unmount();
  }
});

it.each([429, 503])("enables a manual Slack status retry after HTTP %i without polling", async status => {
  vi.useFakeTimers();
  const reply = vi.fn()
    .mockReturnValueOnce(Response.json({}, { status, headers: { "Retry-After": "30" } }))
    .mockReturnValueOnce(Response.json({ configured: false, installed: false }));
  const { tile, unmount } = await openTab(reply);
  try {
    expect(tile.textContent).toContain("Slack status unavailable.");
    const retry = findButton(tile, "Retry");
    expect(retry.disabled).toBe(true);
    await act(async () => { vi.advanceTimersByTime(29_999); });
    expect(retry.disabled).toBe(true);
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(retry.disabled).toBe(false);
    expect(reply).toHaveBeenCalledTimes(1);
    await click(retry);
    expect(reply).toHaveBeenCalledTimes(2);
    expect(tile.textContent).toContain("Set Slack client ID");
    expect(findButton(tile, "Install Slack App").disabled).toBe(true);
  } finally {
    await unmount();
  }
});

it.each([{}, { configured: "yes", installed: false }, { configured: true, installed: true, team_name: {} }])(
  "does not offer installation with an invalid Slack status (%j)", async body => {
    const { tile, unmount } = await openTab(() => Response.json(body));
    try {
      expect(tile.textContent).toContain("Slack status unavailable.");
      expect(tile.textContent).not.toContain("Ready to install");
      expect(tile.textContent).not.toContain("Install Slack App");
    } finally {
      await unmount();
    }
  }
);
