// @vitest-environment jsdom

import "../i18n";

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import EmptyState from "./EmptyState";
import { listProjectsRequest } from "../lib/api";
import { ApiConnectionError, ApiHttpError } from "../lib/api/client";
import type { SavedProject } from "../lib/experiment";
import { useProjectStore } from "../stores/projectStore";
import { click, findButton, flushEffects, renderIntoDocument } from "../test/dom";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    listProjectsRequest: vi.fn()
  };
});

const initialProjectState = useProjectStore.getState();

function buildDemoProject(overrides: Partial<SavedProject> = {}): SavedProject {
  return {
    id: "demo-1",
    project_name: "Demo - Checkout Conversion",
    hypothesis: "If we simplify checkout, conversion will increase.",
    metric_type: "binary",
    duration_days: 41,
    payload_schema_version: 1,
    archived_at: null,
    is_archived: false,
    revision_count: 1,
    last_revision_at: null,
    last_analysis_at: "2026-07-01T10:00:00Z",
    last_analysis_run_id: "run-1",
    last_exported_at: null,
    has_analysis_snapshot: true,
    created_at: "2026-07-01T09:00:00Z",
    updated_at: "2026-07-01T10:00:00Z",
    ...overrides
  };
}

function renderProps(overrides: Partial<Parameters<typeof EmptyState>[0]> = {}) {
  return {
    onNewExperiment: vi.fn(),
    onLoadExample: vi.fn(),
    onImportProject: vi.fn(),
    onOpenDemo: vi.fn(),
    ...overrides
  };
}

afterEach(() => {
  useProjectStore.setState(initialProjectState, true);
  window.sessionStorage.removeItem("ab-test:admin");
  vi.mocked(listProjectsRequest).mockReset();
});

describe("EmptyState landing", () => {
  it("renders demo project cards from the backend list and opens one on click", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      buildDemoProject(),
      buildDemoProject({
        id: "demo-2",
        project_name: "Demo - Feed Ad Click-Through Ratio",
        metric_type: "ratio",
        has_analysis_snapshot: false
      }),
      buildDemoProject({ id: "not-a-demo", project_name: "My private project" }),
      buildDemoProject({ id: "demo-archived", project_name: "Demo - Old", is_archived: true })
    ]);
    const props = renderProps();

    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Checkout Conversion");
      expect(view.container.textContent).toContain("Feed Ad Click-Through Ratio");
      // Non-demo and archived projects never surface on the public landing.
      expect(view.container.textContent).not.toContain("My private project");
      expect(view.container.textContent).not.toContain("Demo - Old");
      expect(view.container.textContent).toContain("41 days");
      expect(view.container.textContent).toContain("Saved analysis");

      const card = Array.from(view.container.querySelectorAll("button")).find((candidate) =>
        candidate.textContent?.includes("Checkout Conversion")
      );
      expect(card).toBeDefined();
      await click(card as HTMLButtonElement);
      expect(props.onOpenDemo).toHaveBeenCalledWith("demo-1", "Demo - Checkout Conversion");
    } finally {
      await view.unmount();
    }
  });

  it("reveals older demos four at a time without fetching again or losing keyboard focus", async () => {
    const demos = Array.from({ length: 9 }, (_, index) =>
      buildDemoProject({ id: String(index + 1), project_name: `Demo - Experiment ${index + 1}` })
    );
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      buildDemoProject({ id: "archived", project_name: "Demo - Archived", is_archived: true }),
      ...demos,
      buildDemoProject({ id: "private", project_name: "Private project" })
    ]);
    const props = renderProps();
    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      const cards = () => [...view.container.querySelectorAll("button")].filter(button => button.textContent?.includes("Open demo"));
      expect(cards()).toHaveLength(4);
      expect(view.container.textContent).not.toContain("Experiment 5");
      const more = findButton(view.container, "Show more demos");
      await click(more);
      expect(cards()).toHaveLength(8);
      expect(cards()[4]).toBe(document.activeElement);
      expect(view.container.textContent).not.toContain("Experiment 9");
      await click(more);
      expect(cards()).toHaveLength(9);
      expect(cards()[8]).toBe(document.activeElement);
      expect(view.container.textContent).not.toMatch(/Show more demos|Archived|Private project/);
      await click(cards()[8]);
      expect(props.onOpenDemo).toHaveBeenCalledWith("9", "Demo - Experiment 9");
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("falls back to the decorative preview when no demos are available", async () => {
    vi.mocked(listProjectsRequest).mockRejectedValueOnce(new Error("Unauthorized"));
    const props = renderProps();

    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      await flushEffects();

      expect(view.container.textContent).not.toContain("Open demo");
      expect(view.container.textContent).toContain("4,317");
    } finally {
      await view.unmount();
    }
  });

  it.each([null, 401, 403])("keeps the preview quiet when the demo list is empty or private (%s)", async status => {
    if (status) vi.mocked(listProjectsRequest).mockRejectedValueOnce(new ApiHttpError("Restricted", status));
    else vi.mocked(listProjectsRequest).mockResolvedValueOnce([]);
    const view = await renderIntoDocument(<EmptyState {...renderProps()} />);
    try {
      expect(view.container.textContent).toContain("4,317");
      expect(view.container.textContent).not.toMatch(/Restricted|Retry|unavailable/);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it.each([new ApiConnectionError("Private details"), new ApiHttpError("Private details", 503)])(
    "lets guests retry a failed demo list once and open a recovered card (%s)", async error => {
      let finish!: (projects: SavedProject[]) => void;
      const pending = new Promise<SavedProject[]>(resolve => { finish = resolve; });
      vi.mocked(listProjectsRequest).mockRejectedValueOnce(error).mockReturnValueOnce(pending);
      const props = renderProps();
      const view = await renderIntoDocument(<EmptyState {...props} />);
      try {
        expect(view.container.querySelector('[role="status"]')?.textContent).toContain("Could not load demo projects.");
        expect(view.container.textContent).not.toContain("Private details");
        const retry = findButton(view.container, "Retry");
        await click(retry);
        expect(retry.disabled).toBe(true);
        expect(view.container.querySelector('[role="status"]')?.textContent).toContain("Loading");
        await click(retry);
        expect(listProjectsRequest).toHaveBeenCalledTimes(2);
        expect(listProjectsRequest).toHaveBeenLastCalledWith({ q: "Demo - ", allPages: true, signal: expect.any(AbortSignal) });
        expect(findButton(view.container, "Load example").disabled).toBe(false);
        finish([buildDemoProject()]);
        await flushEffects();
        expect(retry.isConnected).toBe(false);
        const card = view.container.querySelector<HTMLButtonElement>('section[aria-label="Explore live demo projects"] button');
        expect(card?.textContent).toContain("Checkout Conversion");
        await click(card!);
        expect(props.onOpenDemo).toHaveBeenCalledWith("demo-1", "Demo - Checkout Conversion");
        expect(listProjectsRequest).toHaveBeenCalledTimes(2);
      } finally {
        finish([]);
        await view.unmount();
      }
    }
  );

  it.each([429, 503])("keeps the %i retry deadline across an import and waits for an explicit retry", async status => {
    vi.useFakeTimers();
    vi.mocked(listProjectsRequest).mockRejectedValueOnce(new ApiHttpError("Private", status, 30)).mockResolvedValueOnce([]);
    const view = await renderIntoDocument(<EmptyState {...renderProps()} />);
    try {
      const retry = findButton(view.container, "Retry");
      expect(retry.disabled).toBe(true);
      expect(view.container.textContent).toContain(status === 429 ? "Too many requests" : "Service temporarily unavailable");
      if (status === 503) expect(view.container.textContent).not.toContain("Too many requests");
      await act(async () => { useProjectStore.setState({ importingWorkspace: true }); });
      await act(async () => { useProjectStore.setState({ importingWorkspace: false }); });
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(retry.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(retry.disabled).toBe(false);
      expect(listProjectsRequest).toHaveBeenCalledTimes(1);
      await click(retry);
      expect(retry.isConnected).toBe(false);
      expect(view.container.textContent).toContain("4,317");
      expect(listProjectsRequest).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("cancels page reads on import and unmount, ignoring a late success from the old catalog", async () => {
    let finish!: (projects: SavedProject[]) => void;
    vi.mocked(listProjectsRequest)
      .mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce([buildDemoProject()]);
    const view = await renderIntoDocument(<EmptyState {...renderProps()} />);
    const calls = vi.mocked(listProjectsRequest).mock.calls;
    try {
      await act(async () => { useProjectStore.setState({ importingWorkspace: true }); });
      expect(calls[0][0]?.signal?.aborted).toBe(true);
      await act(async () => { useProjectStore.setState({ importingWorkspace: false }); });
      expect(calls[1][0]?.signal?.aborted).toBe(false);
      await act(async () => { finish([buildDemoProject({ project_name: "Demo - Stale" })]); });
      expect(view.container.textContent).toContain("Checkout Conversion");
      expect(view.container.textContent).not.toContain("Stale");
    } finally {
      finish([]);
      await view.unmount();
    }
    expect(calls[1][0]?.signal?.aborted).toBe(true);
  });

  it("ignores a stale failure during import and keeps the imported cards after a temporary refresh error", async () => {
    let fail!: (error: Error) => void;
    vi.mocked(listProjectsRequest)
      .mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }))
      .mockResolvedValueOnce([buildDemoProject()])
      .mockRejectedValueOnce(new ApiHttpError("Unavailable", 500))
      .mockRejectedValueOnce(new ApiHttpError("Restricted", 403));
    const view = await renderIntoDocument(<EmptyState {...renderProps()} />);
    try {
      await act(async () => { useProjectStore.setState({ importingWorkspace: true }); });
      await act(async () => { fail(new ApiHttpError("Stale", 429, 60)); });
      expect(view.container.textContent).not.toContain("Retry");
      await act(async () => { useProjectStore.setState({ importingWorkspace: false }); });
      expect(view.container.textContent).toContain("Checkout Conversion");
      await act(async () => { useProjectStore.setState({ importingWorkspace: true }); });
      await act(async () => { useProjectStore.setState({ importingWorkspace: false }); });
      expect(view.container.textContent).toContain("Checkout Conversion");
      await click(findButton(view.container, "Retry"));
      expect(view.container.textContent).not.toMatch(/Checkout Conversion|Retry|Restricted/);
    } finally {
      await view.unmount();
    }
  });

  it("keeps demo cards disabled until opening the chosen project finishes", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([
      buildDemoProject(), buildDemoProject({ id: "demo-2", project_name: "Demo - Second" })
    ]);
    let finish!: () => void;
    const opening = new Promise<void>(resolve => { finish = resolve; });
    const props = renderProps({ onOpenDemo: vi.fn().mockReturnValue(opening) });
    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      const cards = Array.from(view.container.querySelectorAll<HTMLButtonElement>('section[aria-label="Explore live demo projects"] button'));
      expect(cards).toHaveLength(2);
      await click(cards[0]);
      expect(cards[0].textContent).toContain("Opening…");
      expect(cards.every(card => card.disabled)).toBe(true);
      await click(cards[1]);
      expect(props.onOpenDemo).toHaveBeenCalledTimes(1);
      finish();
      await flushEffects();
      expect(cards.every(card => !card.disabled)).toBe(true);
    } finally {
      finish();
      await view.unmount();
    }
  });

  it("hides the workspace import link for a read-only session", async () => {
    vi.mocked(listProjectsRequest).mockResolvedValueOnce([]);
    useProjectStore.setState({ isReadOnlySession: true });
    const props = renderProps();

    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      await flushEffects();

      expect(view.container.textContent).not.toContain("Import project");
      expect(view.container.textContent).toContain("New experiment");
    } finally {
      await view.unmount();
    }
  });

  it("does not fetch the demo list in operator mode", async () => {
    window.sessionStorage.setItem("ab-test:admin", "1");
    const props = renderProps();

    const view = await renderIntoDocument(<EmptyState {...props} />);
    try {
      await flushEffects();

      expect(listProjectsRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });
});
