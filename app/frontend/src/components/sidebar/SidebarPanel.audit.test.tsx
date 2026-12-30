// @vitest-environment jsdom

import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";

import i18n, { t } from "../../i18n";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import { click, findButton, mockBlobDownloadGlobals, renderIntoDocument } from "../../test/dom";
import SidebarPanel from "../SidebarPanel";

const initialProject = useProjectStore.getState();
const initialAnalysis = useAnalysisStore.getState();
const event = { id: 17, ts: "2026-12-23T11:15:00Z", action: "project.update", actor: "operator" };

async function openAudit(reply: (path: string) => Response | Promise<Response>) {
  sessionStorage.setItem("ab-test:admin", "1");
  useProjectStore.setState({ canMutateBackend: true });
  const requests: string[] = [];
  const originalFetch = globalThis.fetch;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = new URL(input instanceof Request ? input.url : String(input), window.location.href).pathname;
    if (!path.startsWith("/api/v1/audit")) return originalFetch(input, init);
    requests.push(path);
    return reply(path);
  });
  const view = await renderIntoDocument(<SidebarPanel />);
  await click(findButton(view.container, "System"));
  return { ...view, requests };
}

afterEach(async () => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  useAnalysisStore.getState().clearFeedback();
  useProjectStore.setState(initialProject, true);
  useAnalysisStore.setState(initialAnalysis, true);
  await i18n.changeLanguage("en");
});

it.each([429, 503])("keeps the audit list delay after HTTP %i across tabs and languages", async status => {
  vi.useFakeTimers();
  let attempt = 0;
  const { container, requests, unmount } = await openAudit(() => ++attempt === 1
    ? Response.json({}, { status, headers: { "Retry-After": "30" } })
    : Response.json({ entries: [event], total: 20345 }));
  try {
    expect(findButton(container, "Refresh audit log").disabled).toBe(true);
    expect(container.querySelector<HTMLSelectElement>("#audit-project-filter")!.disabled).toBe(true);
    expect(container.textContent).toContain("Try again at");
    await click(findButton(container, "Projects"));
    await click(findButton(container, "System"));
    expect(requests).toEqual(["/api/v1/audit"]);
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(container.textContent).toContain("Повторите попытку в");
    const refresh = findButton(container, t("sidebarPanel.auditLog.refresh"));
    await act(async () => { vi.advanceTimersByTime(29_999); });
    expect(refresh.disabled).toBe(true);
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(refresh.disabled).toBe(false);
    expect(requests).toEqual(["/api/v1/audit"]);
    await click(refresh);
    expect(container.textContent).toContain("20\u00a0345");
    await act(async () => { await i18n.changeLanguage("en"); });
    expect(container.textContent).toContain("Showing 1 of 20,345 entries.");
    expect(container.textContent).toContain("operator");
    expect(requests).toHaveLength(2);
  } finally {
    await unmount();
  }
});

it.each(["before", "after"])("honors a pending read's Retry-After received %s returning to System", async timing => {
  vi.useFakeTimers();
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const { container, requests, unmount } = await openAudit(() => pending);
  try {
    await click(findButton(container, "Projects"));
    if (timing === "after") await click(findButton(container, "System"));
    await act(async () => {
      finish(Response.json({ detail: "Internal upstream error" }, { status: 503, headers: { "Retry-After": "15" } }));
    });
    if (timing === "before") await click(findButton(container, "System"));
    expect(requests).toEqual(["/api/v1/audit"]);
    const refresh = findButton(container, "Refresh audit log");
    expect(refresh.disabled).toBe(true);
    expect(container.textContent).toContain("Service temporarily unavailable. Try again at");
    expect(container.textContent).not.toContain("Internal upstream error");
    await act(async () => { vi.advanceTimersByTime(15_000); });
    expect(refresh.disabled).toBe(false);
    expect(requests).toHaveLength(1);
  } finally {
    await unmount();
  }
});

it("keeps a malformed audit response out of the table and localizes the error without a retry", async () => {
  const { container, requests, unmount } = await openAudit(() => Response.json({ entries: [], total: 17 }));
  try {
    expect(container.textContent).toContain("Audit log unavailable.");
    expect(container.textContent).not.toContain("Invalid audit log response");
    expect(container.textContent).not.toContain("No audit entries");
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(container.textContent).toContain("Журнал аудита недоступен.");
    expect(requests).toHaveLength(1);
  } finally {
    await unmount();
  }
});

it("waits for an audit CSV response and its retry deadline before allowing a fresh export", async () => {
  vi.useFakeTimers();
  mockBlobDownloadGlobals();
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  let exports = 0;
  const { container, requests, unmount } = await openAudit(path => {
    if (!path.endsWith("/export")) return Response.json({ entries: [event], total: 1 });
    if (++exports === 1) return pending;
    return new Response("ts,action,project_id,project_name,actor,key_id,request_id,payload_diff,ip_address\n", {
      headers: { "Content-Type": "text/csv" }
    });
  });
  try {
    const button = findButton(container, "Export audit CSV");
    await click(button);
    expect(button.disabled).toBe(true);
    await click(button);
    expect(exports).toBe(1);
    await act(async () => { finish(Response.json({}, { status: 503, headers: { "Retry-After": "15" } })); });
    expect(button.disabled).toBe(true);
    expect(container.textContent).toContain("Service temporarily unavailable. Try again at");
    expect(container.textContent).toContain("operator");
    await act(async () => { await i18n.changeLanguage("ru"); });
    expect(useAnalysisStore.getState().formatError?.()).toBe(t("sidebarPanel.status.auditExportFailed"));
    await act(async () => { vi.advanceTimersByTime(15_000); });
    expect(exports).toBe(1);
    expect(button.disabled).toBe(false);
    await click(button);
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
    await act(async () => { await i18n.changeLanguage("en"); });
    expect(useAnalysisStore.getState().formatStatus?.()).toBe("Audit log exported as CSV.");
    expect(requests).toEqual(["/api/v1/audit", "/api/v1/audit/export", "/api/v1/audit/export"]);
  } finally {
    await unmount();
  }
});
