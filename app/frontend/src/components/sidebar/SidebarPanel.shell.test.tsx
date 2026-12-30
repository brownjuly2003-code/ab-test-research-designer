// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    exportAuditLogRequest: vi.fn(),
    listAuditLogRequest: vi.fn()
  };
});

import { exportAuditLogRequest, hasAdminSessionToken, listApiKeysRequest, listAuditLogRequest, setAdminSessionToken, setApiSessionToken } from "../../lib/api";
import type { AuditLogResponse } from "../../lib/types";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useProjectStore } from "../../stores/projectStore";
import { changeValue, click, findButton, flushEffects, mockBlobDownloadGlobals, renderIntoDocument, waitForSelector } from "../../test/dom";
import SidebarPanel from "../SidebarPanel";

const initialAnalysisState = useAnalysisStore.getState();
const initialProjectState = useProjectStore.getState();

// The list applies a search after typing settles.
const SEARCH_DEBOUNCE_MS = 300;

function baseProject(id: string, name: string) {
  return {
    id,
    project_name: name,
    hypothesis: "Checkout speed improves conversion.",
    metric_type: "binary" as const,
    duration_days: 12,
    payload_schema_version: 1,
    created_at: "2026-03-07T10:00:00Z",
    updated_at: "2026-03-07T12:00:00Z",
    archived_at: null,
    is_archived: false,
    revision_count: 2,
    last_revision_at: "2026-03-07T11:00:00Z",
    last_analysis_at: "2026-03-07T12:10:00Z",
    last_analysis_run_id: "run-1",
    last_exported_at: null,
    has_analysis_snapshot: true
  };
}

function seedProjects() {
  const savedProjects = [baseProject("p-1", "Stored checkout test"), baseProject("p-2", "Pricing layout test")];
  useProjectStore.setState({
    ...useProjectStore.getState(),
    loadingProjects: false,
    savedProjects,
    activeSavedProjects: savedProjects,
    archivedProjects: [],
    canMutateBackend: true
  });
}

async function advanceDebounce() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, SEARCH_DEBOUNCE_MS + 50));
  });
}

function searchInput(container: HTMLElement): HTMLInputElement {
  const input = container.querySelector("#saved-projects-search");
  if (!(input instanceof HTMLInputElement)) {
    throw new Error("Saved-project search box was not rendered");
  }
  return input;
}

function auditFilter(container: HTMLElement): HTMLSelectElement {
  const select = container.querySelector("#audit-project-filter");
  if (!(select instanceof HTMLSelectElement)) {
    throw new Error("Audit-log project filter was not rendered");
  }
  return select;
}

function auditPage(projectId: string, total = 1): AuditLogResponse {
  return {
    entries: [{ id: 1, ts: "2026-03-07T12:00:00Z", action: "project.update", project_id: projectId, actor: `actor-${projectId}` }],
    total
  };
}

function pendingAuditPage() {
  let resolve!: (page: AuditLogResponse) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<AuditLogResponse>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

function delayTokenVerification() {
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const keyRequests: (string | null)[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/v1/keys")) {
      const authorization = new Headers(init?.headers).get("Authorization");
      keyRequests.push(authorization);
      if (authorization === "Bearer pending-test-token") return pending;
    }
    return Response.json({ keys: [], subscriptions: [] });
  });
  return { finish, keyRequests };
}

async function submitAdminToken(container: HTMLElement, token: string) {
  const input = container.querySelector<HTMLInputElement>("#api-admin-token")!;
  await changeValue(input, token);
  await click(findButton(container, "Save admin token"));
}

/**
 * The sidebar renders exactly one tab at a time, so a tab's component unmounts the moment the
 * operator visits another one. Anything the operator typed has to outlive that unmount, which is
 * why the filter and audit-log state sits in the shell rather than inside the tab components.
 */
describe("SidebarPanel tab state", () => {
  beforeEach(() => {
    document.documentElement.lang = "en";
    window.sessionStorage.setItem("ab-test:admin", "1");
    useAnalysisStore.setState(initialAnalysisState, true);
    useProjectStore.setState(initialProjectState, true);
    seedProjects();
    vi.mocked(listAuditLogRequest).mockResolvedValue({ total: 0, entries: [] });
  });

  afterEach(() => {
    window.sessionStorage.clear();
    useAnalysisStore.setState(initialAnalysisState, true);
    useProjectStore.setState(initialProjectState, true);
    vi.clearAllMocks();
    vi.unstubAllGlobals();
  });

  it("uses the metric filter's localized count label on a saved project card", async () => {
    const project = { ...baseProject("p-count", "Checkout clicks"), metric_type: "count" as const };
    useProjectStore.setState({ savedProjects: [project], activeSavedProjects: [project] });
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      const label = view.container.querySelector("#saved-projects-metric-type option[value=count]")?.textContent;
      expect(label).toBe("Count");
      expect(view.container.textContent).toContain(`Checkout speed improves conversion. | ${label} | `);
    } finally {
      await view.unmount();
    }
  });

  it("keeps admin access cleared when a previous verification succeeds late", async () => {
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      expect(check.keyRequests).toEqual(["Bearer pending-test-token"]);
      await click(findButton(view.container, "Clear admin token"));
      await act(async () => check.finish(Response.json({ keys: [] })));

      expect(view.container.textContent).toContain("Admin token cleared from this browser session.");
      expect(hasAdminSessionToken()).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("blocks duplicate admin checks while pending and until HTTP %i Retry-After expires", async status => {
    vi.useFakeTimers();
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      const save = findButton(view.container, "Save admin token");
      const input = view.container.querySelector<HTMLInputElement>("#api-admin-token")!;
      expect.soft(save.disabled).toBe(true);
      await click(save);
      expect.soft(check.keyRequests).toHaveLength(1);
      await act(async () => check.finish(Response.json({}, { status, headers: { "Retry-After": "30" } })));
      expect.soft(view.container.textContent).toContain(status === 429 ? "Too many requests." : "Service temporarily unavailable.");
      expect.soft(save.disabled).toBe(true);
      expect(input.value).toBe("pending-test-token");
      expect(input.disabled).toBe(false);
      expect(findButton(view.container, "Clear admin token").disabled).toBe(false);
      await changeValue(input, "new-test-token");
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect.soft(save.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(save.disabled).toBe(false);
      expect(check.keyRequests).toEqual(["Bearer pending-test-token"]);
      await click(save);
      expect(check.keyRequests[1]).toBe("Bearer new-test-token");
      expect(hasAdminSessionToken()).toBe(true);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it.each([
    { status: 429, clear: false, message: "Too many requests." },
    { status: 503, clear: true, message: "Service temporarily unavailable." }
  ])("honors a late HTTP $status delay without restoring the previous admin draft", async ({ status, clear, message }) => {
    vi.useFakeTimers();
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      const input = view.container.querySelector<HTMLInputElement>("#api-admin-token")!;
      const save = findButton(view.container, "Save admin token");
      if (clear) await click(findButton(view.container, "Clear admin token"));
      await changeValue(input, "new-test-token");
      await act(async () => check.finish(Response.json({ detail: "Previous check" }, {
        status, headers: { "Retry-After": "30" }
      })));

      expect(input.value).toBe("new-test-token");
      expect(view.container.textContent).not.toContain("Previous check");
      expect(view.container.textContent).toContain(message);
      expect(save.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(30_000); });
      expect(save.disabled).toBe(false);
      expect(check.keyRequests).toEqual(["Bearer pending-test-token"]);
      expect(hasAdminSessionToken()).toBe(false);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("uses the candidate only for verification and keeps the latest accepted admin token", async () => {
    setAdminSessionToken("existing-test-token");
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      // A normal management request still uses the accepted session.
      const ordinaryRequest = listApiKeysRequest();
      expect(check.keyRequests).toEqual(["Bearer pending-test-token", "Bearer existing-test-token"]);
      await ordinaryRequest;

      await submitAdminToken(view.container, "new-test-token");
      await act(async () => check.finish(Response.json({ detail: "Rejected previous token" }, { status: 401 })));
      await listApiKeysRequest();
      expect(check.keyRequests[check.keyRequests.length - 1]).toBe("Bearer new-test-token");
      expect(view.container.textContent).not.toContain("Rejected previous token");
    } finally {
      await view.unmount();
    }
  });

  it.each([true, false])("isolates the open managers when verification finishes (token changed: %s)", async changed => {
    setAdminSessionToken("existing-test-token");
    let finishCheck!: (response: Response) => void;
    let finishList!: (response: Response) => void;
    const check = new Promise<Response>(resolve => { finishCheck = resolve; });
    const oldList = new Promise<Response>(resolve => { finishList = resolve; });
    const key = { id: "k1", name: "Original key", scope: "read", created_at: "2026-12-01T00:00:00Z" };
    const subscription = {
      id: "s1", name: "Original subscription", format: "generic", scope: "global",
      target_url: "https://example.com/hook", created_at: key.created_at, updated_at: key.created_at
    };
    let keyReads = 0;
    let slackReads = 0;
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      const replaced = new Headers(init?.headers).get("Authorization") === "Bearer new-test-token";
      if (url.endsWith("/api/v1/keys")) {
        if (++keyReads === 1) return check;
        return Response.json({ keys: [replaced ? { ...key, name: "Replacement key" } : key] });
      }
      if (url.endsWith("/api/v1/webhooks")) {
        return replaced ? Response.json({ subscriptions: [{ ...subscription, name: "Replacement subscription" }] }) : oldList;
      }
      if (url.endsWith("/api/v1/slack/status")) slackReads += 1;
      return Response.json({ configured: false, installed: false });
    });
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, changed ? "new-test-token" : " existing-test-token ");
      await click(findButton(view.container, "API keys"));
      expect(await waitForSelector('[data-testid="webhook-manager"]')).toBeTruthy();
      expect(await waitForSelector("aside h4")).toBeTruthy();
      expect(view.container.textContent).toContain("Original key");
      await click(findButton(view.container, "Create new"));
      const input = view.container.querySelector<HTMLInputElement>("#api-key-name")!;
      await changeValue(input, "Unsubmitted name");

      await act(async () => finishCheck(Response.json({ keys: [] })));
      await act(async () => finishList(Response.json({ subscriptions: [subscription] })));

      expect(view.container.textContent).toContain(changed ? "Replacement key" : "Original key");
      expect(view.container.textContent).toContain(changed ? "Replacement subscription" : "Original subscription");
      expect(view.container.textContent).not.toContain(changed ? "Original subscription" : "Replacement subscription");
      expect(view.container.querySelector<HTMLInputElement>("#api-key-name")?.value).toBe(changed ? undefined : "Unsubmitted name");
      expect(keyReads).toBe(changed ? 3 : 2);
      expect(slackReads).toBe(1);
    } finally {
      await view.unmount();
    }
  });

  it("keeps the saved admin session when a replacement is rejected", async () => {
    setAdminSessionToken("existing-test-token");
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      await act(async () => check.finish(Response.json({ detail: "Token rejected" }, { status: 401 })));
      expect(view.container.textContent).toContain("Token rejected");
      await listApiKeysRequest();
      expect(check.keyRequests).toEqual(["Bearer pending-test-token", "Bearer existing-test-token"]);
    } finally {
      await view.unmount();
    }
  });

  it("keeps a newer draft when verification of the previous input finishes", async () => {
    const check = delayTokenVerification();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await submitAdminToken(view.container, "pending-test-token");
      const input = view.container.querySelector<HTMLInputElement>("#api-admin-token")!;
      await changeValue(input, "unsaved-test-token");
      await act(async () => check.finish(Response.json({ keys: [] })));
      expect(view.container.querySelector("#api-admin-token")).toBe(input);
      expect(input.value).toBe("unsaved-test-token");
      expect(hasAdminSessionToken()).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it.each([false, true])("clears a pending search immediately (sort changed: %s)", async (changeSort) => {
    vi.useFakeTimers();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      const sort = view.container.querySelector<HTMLSelectElement>("#saved-projects-sort")!;
      if (changeSort) await changeValue(sort, "name_asc");
      await changeValue(searchInput(view.container), "Pricing");
      const clear = findButton(view.container, "Clear filters");
      expect(clear.disabled).toBe(false);
      await click(clear);
      expect(sort.value).toBe("updated_desc");
      expect(searchInput(view.container).value).toBe("");
      await act(async () => { await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS); });
      expect(findButton(view.container, "Stored checkout test")).toBeTruthy();
      expect(clear.disabled).toBe(true);
    } finally {
      await view.unmount();
      vi.useRealTimers();
    }
  });

  it("keeps a pending search across a trip to the System tab and applies it to the list", async () => {
    vi.useFakeTimers();
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await changeValue(searchInput(view.container), "Pricing");
      await click(findButton(view.container, "System"));
      await click(findButton(view.container, "Projects"));
      expect(searchInput(view.container).value).toBe("Pricing");
      expect(findButton(view.container, "Stored checkout test")).toBeTruthy();
      await act(async () => { await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS); });
      expect(view.container.querySelector('[data-project-id="p-1"]')).toBeNull();
      expect(findButton(view.container, "Pricing layout test")).toBeTruthy();
    } finally {
      await view.unmount();
      vi.useRealTimers();
    }
  });

  it("disables only unselected projects at the five-project comparison limit", async () => {
    const projects = Array.from({ length: 6 }, (_, i) => baseProject(`p-${i}`, `Study ${i}`));
    useProjectStore.setState({ savedProjects: projects, activeSavedProjects: projects });
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      const boxes = Array.from(view.container.querySelectorAll<HTMLInputElement>('[data-testid="project-compare-checkbox"]'));
      expect(boxes).toHaveLength(6);
      for (const box of boxes.slice(0, 5)) await click(box);
      expect(boxes[5].disabled).toBe(true);
      expect(boxes[0].disabled).toBe(false);
      await click(boxes[0]);
      expect(boxes[5].disabled).toBe(false);
      await click(boxes[5]);
      expect(boxes[5].checked).toBe(true);
      expect(boxes[0].disabled).toBe(true);
    } finally {
      await view.unmount();
    }
  });

  it("keeps comparison choices when sorted and drops projects that stop qualifying", async () => {
    const projects = useProjectStore.getState().savedProjects;
    const view = await renderIntoDocument(<SidebarPanel />);
    const box = (id: string) => view.container.querySelector<HTMLInputElement>(`[data-project-id="${id}"][type="checkbox"]`);
    try {
      await click(box("p-1")!);
      await click(box("p-2")!);
      await changeValue(view.container.querySelector<HTMLSelectElement>("#saved-projects-sort")!, "name_asc");
      expect(box("p-1")?.checked).toBe(true);
      expect(box("p-2")?.checked).toBe(true);
      await changeValue(searchInput(view.container), "Pricing");
      await advanceDebounce();
      expect(box("p-1")).toBeNull();
      expect(box("p-2")?.checked).toBe(true);
      await click(findButton(view.container, "Clear filters"));
      expect(box("p-1")?.checked).toBe(false);
      await click(box("p-1")!);
      await act(async () => useProjectStore.setState({ savedProjects: [
        { ...projects[0], is_archived: true }, { ...projects[1], has_analysis_snapshot: false }
      ] }));
      expect(box("p-1")).toBeNull();
      expect(box("p-2")).toBeNull();
      await act(async () => useProjectStore.setState({ savedProjects: projects }));
      expect(box("p-1")?.checked).toBe(false);
      expect(box("p-2")?.checked).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("lists projects without an archive flag as active", async () => {
    const project = { ...baseProject("older", "Older study"), is_archived: undefined };
    useProjectStore.setState({ savedProjects: [project], activeSavedProjects: [project] });
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      expect(findButton(view.container, "Older study")).toBeTruthy();
      await changeValue(view.container.querySelector<HTMLSelectElement>("#saved-projects-status")!, "archived");
      expect(view.container.querySelector('[data-project-id="older"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("keeps the saved-project search query across a trip to the System tab", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      await changeValue(searchInput(view.container), "checkout");
      await advanceDebounce();
      expect(searchInput(view.container).value).toBe("checkout");

      await click(findButton(view.container, "System"));
      await flushEffects();
      expect(view.container.querySelector("#saved-projects-search")).toBeNull();

      await click(findButton(view.container, "Projects"));
      await flushEffects();

      expect(searchInput(view.container).value).toBe("checkout");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the audit-log project filter across a trip to the Projects tab", async () => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      await click(findButton(view.container, "System"));
      await flushEffects();

      await changeValue(auditFilter(view.container), "p-1");
      await flushEffects();
      expect(vi.mocked(listAuditLogRequest)).toHaveBeenCalledWith({ projectId: "p-1" });

      await click(findButton(view.container, "Projects"));
      await flushEffects();

      await click(findButton(view.container, "System"));
      await flushEffects();

      expect(auditFilter(view.container).value).toBe("p-1");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the audit filter and CSV scoped to a project removed from the saved list", async () => {
    mockBlobDownloadGlobals();
    vi.mocked(listAuditLogRequest).mockResolvedValueOnce(auditPage("p-2")).mockResolvedValueOnce(auditPage("p-1"));
    vi.mocked(exportAuditLogRequest).mockResolvedValueOnce({ blob: new Blob(["history"]), filename: "audit-log.csv" });
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      await act(async () => useProjectStore.setState(state => ({
        savedProjects: state.savedProjects.filter(project => project.id !== "p-1")
      })));
      const filter = auditFilter(view.container);
      expect(filter.value).toBe("p-1");
      expect(filter.selectedOptions[0].textContent).toContain("p-1");
      expect(view.container.textContent).toContain("actor-p-1");
      await click(findButton(view.container, "Export audit CSV"));
      expect(exportAuditLogRequest).toHaveBeenCalledWith({ projectId: "p-1" });
      await changeValue(filter, "");
      expect(listAuditLogRequest).toHaveBeenLastCalledWith({});
      expect(filter.querySelector('option[value="p-1"]')).toBeNull();
    } finally {
      await view.unmount();
      vi.restoreAllMocks();
    }
  });

  it.each(["clear", "replace"])("discards audit rows, filter and pending refresh on token %s", async action => {
    setApiSessionToken("first-session");
    useProjectStore.setState({ apiTokenConfigured: true });
    vi.stubGlobal("fetch", async () => new Response(null, { status: 401 }));
    const earlier = pendingAuditPage();
    const current = pendingAuditPage();
    vi.mocked(listAuditLogRequest)
      .mockResolvedValueOnce(auditPage("p-2"))
      .mockResolvedValueOnce(auditPage("p-1", 42))
      .mockReturnValueOnce(earlier.promise)
      .mockReturnValueOnce(current.promise);
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      await click(findButton(view.container, "Refresh audit log"));
      expect(view.container.textContent).toContain("actor-p-1");
      await act(async () => {
        const project = useProjectStore.getState();
        if (action === "clear") await project.clearRuntimeApiToken();
        else {
          project.updateApiTokenDraft("second-session");
          await project.saveRuntimeApiToken();
        }
      });
      expect(view.container.textContent).not.toContain("actor-p-1");
      expect(view.container.textContent).not.toContain("Showing 1 of 42");
      expect(view.container.textContent).toContain("Loading audit log...");
      expect(listAuditLogRequest).toHaveBeenCalledTimes(4);
      expect(listAuditLogRequest).toHaveBeenLastCalledWith({});

      await act(async () => current.resolve(auditPage("current")));
      await act(async () => earlier.resolve(auditPage("late")));
      await act(async () => seedProjects());
      expect(auditFilter(view.container).value).toBe("");
      expect(view.container.textContent).toContain("actor-current");
      expect(view.container.textContent).not.toContain("actor-late");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the audit filter and page when the browser rejects a replacement token", async () => {
    vi.mocked(listAuditLogRequest).mockResolvedValueOnce(auditPage("p-2")).mockResolvedValueOnce(auditPage("p-1"));
    const view = await renderIntoDocument(<SidebarPanel />);
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      await changeValue(view.container.querySelector<HTMLInputElement>("#api-session-token")!, "replacement");
      await click(findButton(view.container, "Save token"));
      expect(view.container.textContent).toContain("Could not update the API token");
      expect(auditFilter(view.container).value).toBe("p-1");
      expect(view.container.textContent).toContain("actor-p-1");
      expect(listAuditLogRequest).toHaveBeenCalledTimes(2);
    } finally {
      write.mockRestore();
      await view.unmount();
    }
  });

  it.each(["success", "failure"])("ignores an audit export's late %s after a session change", async outcome => {
    mockBlobDownloadGlobals();
    vi.stubGlobal("fetch", async () => new Response(null, { status: 401 }));
    let finish!: () => void;
    vi.mocked(exportAuditLogRequest).mockReturnValueOnce(new Promise((resolve, reject) => {
      finish = () => outcome === "success"
        ? resolve({ blob: new Blob(["old session"]), filename: "old.csv" })
        : reject(new Error("Old export failed"));
    }));
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      await click(findButton(view.container, "Export audit CSV"));
      expect(exportAuditLogRequest).toHaveBeenCalledWith({ projectId: "p-1" });
      await act(async () => {
        await useProjectStore.getState().clearRuntimeApiToken();
        useAnalysisStore.getState().showStatus("Current session");
        finish();
      });
      expect(URL.createObjectURL).not.toHaveBeenCalled();
      expect(useAnalysisStore.getState().statusMessage).toBe("Current session");
      expect(useAnalysisStore.getState().error).toBe("");
    } finally {
      await view.unmount();
      vi.restoreAllMocks();
    }
  });

  it("keeps the selected project's audit rows and total when an older request finishes last", async () => {
    const older = pendingAuditPage();
    vi.mocked(listAuditLogRequest)
      .mockReturnValueOnce(older.promise)
      .mockResolvedValueOnce(auditPage("p-1", 4));
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      expect(view.container.textContent).toContain("actor-p-1");
      await act(async () => older.resolve(auditPage("p-2")));
      expect(view.container.textContent).toContain("Showing 1 of 4 entries.");
      expect(view.container.textContent).toContain("actor-p-1");
      expect(view.container.textContent).not.toContain("actor-p-2");
    } finally {
      await view.unmount();
    }
  });

  it("keeps same-filter rows during refresh and hides them as soon as the audit filter changes", async () => {
    const refresh = pendingAuditPage();
    const filtered = pendingAuditPage();
    vi.mocked(listAuditLogRequest)
      .mockResolvedValueOnce(auditPage("p-2"))
      .mockReturnValueOnce(refresh.promise)
      .mockReturnValueOnce(filtered.promise);
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await click(findButton(view.container, "Refresh audit log"));
      expect(view.container.textContent).toContain("actor-p-2");
      await changeValue(auditFilter(view.container), "p-1");
      expect(view.container.textContent).toContain("Loading audit log...");
      expect(view.container.textContent).not.toContain("actor-p-2");

      await act(async () => refresh.reject(new Error("Old refresh failed")));
      expect(view.container.textContent).not.toContain("Old refresh failed");
      expect(view.container.textContent).toContain("Loading audit log...");
      await act(async () => filtered.resolve(auditPage("p-1")));
      expect(view.container.textContent).toContain("actor-p-1");
      expect(findButton(view.container, "Refresh audit log").disabled).toBe(false);
    } finally {
      await view.unmount();
    }
  });

  it("shows a single error for the current audit filter and retries it", async () => {
    vi.mocked(listAuditLogRequest)
      .mockResolvedValueOnce(auditPage("p-2"))
      .mockRejectedValueOnce(null)
      .mockResolvedValueOnce(auditPage("p-1"));
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await click(findButton(view.container, "System"));
      await changeValue(auditFilter(view.container), "p-1");
      expect(view.container.textContent?.match(/Audit log unavailable\./g)).toHaveLength(1);
      expect(view.container.textContent).not.toContain("actor-p-2");
      await click(findButton(view.container, "Refresh audit log"));
      expect(listAuditLogRequest).toHaveBeenLastCalledWith({ projectId: "p-1" });
      expect(view.container.textContent).not.toContain("Audit log unavailable.");
      expect(view.container.textContent).toContain("actor-p-1");
    } finally {
      await view.unmount();
    }
  });
});

/**
 * The hidden <input type="file"> is rendered once, by the shell. Both tabs expose an "Import"
 * button, and both must reach that one input — a ref created per tab would point at nothing.
 */
describe("SidebarPanel workspace import", () => {
  beforeEach(() => {
    document.documentElement.lang = "en";
    window.sessionStorage.setItem("ab-test:admin", "1");
    useAnalysisStore.setState(initialAnalysisState, true);
    useProjectStore.setState(initialProjectState, true);
    seedProjects();
    vi.mocked(listAuditLogRequest).mockResolvedValue({ total: 0, entries: [] });
  });

  afterEach(() => {
    window.sessionStorage.clear();
    useAnalysisStore.setState(initialAnalysisState, true);
    useProjectStore.setState(initialProjectState, true);
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  it.each([
    ["Projects", false],
    ["System", true]
  ])("opens the file picker from the %s tab", async (tabLabel, switchTab) => {
    const view = await renderIntoDocument(<SidebarPanel />);
    try {
      await flushEffects();

      if (switchTab) {
        await click(findButton(view.container, tabLabel));
        await flushEffects();
      }

      expect(findButton(view.container, "Projects").getAttribute("aria-pressed")).toBe(String(!switchTab));
      expect(findButton(view.container, "System").getAttribute("aria-pressed")).toBe(String(switchTab));
      const fileInput = view.container.querySelector('input[type="file"]');
      if (!(fileInput instanceof HTMLInputElement)) {
        throw new Error("Hidden workspace-import file input was not rendered");
      }
      const openPicker = vi.spyOn(fileInput, "click").mockImplementation(() => {});

      await click(findButton(view.container, "Import workspace JSON"));

      expect(openPicker).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });
});
