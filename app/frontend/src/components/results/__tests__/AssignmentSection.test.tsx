// @vitest-environment jsdom

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AssignmentSection from "../AssignmentSection";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../../../test/dom";
import { pendingResponse, resetResultsStores, seedResultsStores } from "./resultsTestUtils";
import { useAnalysisStore } from "../../../stores/analysisStore";
import { useProjectStore } from "../../../stores/projectStore";

const assignResponse = {
  experiment_id: "p-1",
  user_id: "user-99",
  seed: "p-1",
  variation_index: 1,
  in_experiment: true,
  hash: 0.8123,
  num_variations: 2,
  coverage: 1.0,
  weights: [0.5, 0.5],
  hash_version: 2,
  growthbook: {
    key: "p-1",
    variationId: 1,
    inExperiment: true,
    hashUsed: true,
    hashAttribute: "id",
    hashValue: "user-99",
    bucket: 0.8123
  }
};

describe("AssignmentSection", () => {
  beforeEach(() => {
    resetResultsStores();
    seedResultsStores();
  });

  afterEach(() => {
    resetResultsStores();
    vi.unstubAllGlobals();
  });

  it("renders the assignment form for a saved experiment", async () => {
    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Assign a user");
      expect(view.container.querySelector("#assignment-user-id")).not.toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("assigns a user and shows the resulting variation", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => assignResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();
      const input = view.container.querySelector("#assignment-user-id") as HTMLInputElement;
      await changeValue(input, "user-99");
      await click(findButton(view.container, "Assign"));
      await flushEffects();
      await flushEffects();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const requestedUrl = String(fetchMock.mock.calls[0]?.[0]);
      expect(requestedUrl).toContain("/api/v1/experiments/p-1/assign");
      expect(view.container.textContent).toContain("Assigned to Treatment");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    ["empty body", () => new Response(null)],
    ["empty object", () => Response.json({})],
    ["another experiment", () => Response.json({ ...assignResponse, experiment_id: "p-2" })],
    ["another user", () => Response.json({ ...assignResponse, user_id: "other" })],
    ["negative assigned variation", () => Response.json({ ...assignResponse, variation_index: -1 })],
    ["malformed exclusion", () => Response.json({ ...assignResponse, namespace_excluded: "false" })]
  ] as const)("shows an error for %s and accepts a valid retry", async (_, invalidResponse) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>()
      .mockResolvedValueOnce(invalidResponse())
      .mockResolvedValueOnce(Response.json(assignResponse)));
    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await changeValue(view.container.querySelector("input")!, "user-99");
      await click(findButton(view.container, "Assign"));
      expect(view.container.querySelector(".error")?.textContent).toBe("Assignment unavailable.");
      expect(view.container.querySelector(".callout")).toBeNull();
      await click(findButton(view.container, "Assign"));
      expect(view.container.textContent).toContain("Assigned to Treatment");
      expect(view.container.querySelector(".error")).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["switch experiment", "edit user", "edit attributes"])("ignores an obsolete assignment after %s", async change => {
    const earlier = pendingResponse();
    const current = pendingResponse();
    const fetchMock = vi.fn<typeof fetch>().mockReturnValueOnce(earlier.promise).mockReturnValueOnce(current.promise);
    vi.stubGlobal("fetch", fetchMock);
    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      const input = () => view.container.querySelector("input")!;
      await changeValue(input(), "user-99");
      await click(findButton(view.container, "Assign"));
      if (change === "switch experiment") await act(() => useAnalysisStore.setState({ resultsProjectId: "p-2" }));
      if (change === "edit user") await changeValue(input(), "next-user");
      if (change === "edit attributes") await changeValue(view.container.querySelector("textarea")!, '{"plan":"pro"}');
      await click(findButton(view.container, "Assign"));
      expect(fetchMock).toHaveBeenCalledTimes(2);

      await act(() => earlier.resolve(Response.json(assignResponse)));
      expect(view.container.querySelector(".callout")).toBeNull();
      expect(findButton(view.container, "Assigning...").disabled).toBe(true);
      await act(() => current.resolve(Response.json({
        ...assignResponse, user_id: input().value, experiment_id: change === "switch experiment" ? "p-2" : "p-1"
      })));
      expect(view.container.textContent).toContain("Assigned to Treatment");
    } finally {
      await view.unmount();
    }
  });

  it("shows the sticky note when the assignment came from a recorded exposure", async () => {
    const stickyResponse = { ...assignResponse, sticky: true };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => stickyResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();
      const input = view.container.querySelector("#assignment-user-id") as HTMLInputElement;
      await changeValue(input, "user-99");
      await click(findButton(view.container, "Assign"));
      await flushEffects();
      await flushEffects();

      expect(view.container.textContent).toContain("Sticky:");
    } finally {
      await view.unmount();
    }
  });

  it("distinguishes a namespace exclusion from a holdout", async () => {
    const nsResponse = { ...assignResponse, in_experiment: false, variation_index: -1, namespace_excluded: true };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => nsResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();
      const input = view.container.querySelector("#assignment-user-id") as HTMLInputElement;
      await changeValue(input, "user-99");
      await click(findButton(view.container, "Assign"));
      await flushEffects();
      await flushEffects();

      expect(view.container.textContent).toContain("Mutually excluded");
    } finally {
      await view.unmount();
    }
  });

  it("sends attributes and distinguishes a targeting exclusion", async () => {
    const targetedResponse = {
      ...assignResponse,
      in_experiment: false,
      variation_index: -1,
      targeting_excluded: true
    };
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => targetedResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();
      await changeValue(view.container.querySelector("#assignment-user-id") as HTMLInputElement, "user-99");
      await changeValue(
        view.container.querySelector("#assignment-attributes") as HTMLTextAreaElement,
        '{"country": "CA"}'
      );
      await click(findButton(view.container, "Assign"));
      await flushEffects();
      await flushEffects();

      const options = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined;
      const requestBody = JSON.parse(String(options?.body));
      expect(requestBody.attributes).toEqual({ country: "CA" });
      expect(view.container.textContent).toContain("Not eligible");
    } finally {
      await view.unmount();
    }
  });

  it("rejects invalid attributes JSON before calling the API", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, json: async () => assignResponse }));
    vi.stubGlobal("fetch", fetchMock);

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();
      await changeValue(view.container.querySelector("#assignment-user-id") as HTMLInputElement, "user-99");
      await changeValue(
        view.container.querySelector("#assignment-attributes") as HTMLTextAreaElement,
        "{not json"
      );
      await click(findButton(view.container, "Assign"));
      await flushEffects();

      expect(fetchMock).not.toHaveBeenCalled();
      expect(view.container.textContent).toContain("valid JSON object");
    } finally {
      await view.unmount();
    }
  });

  it("shows the save-first hint when no experiment is saved", async () => {
    useAnalysisStore.setState({ ...useAnalysisStore.getState(), resultsProjectId: null });
    useProjectStore.setState({
      ...useProjectStore.getState(),
      activeProjectId: null,
      activeProject: null,
      selectedHistoryRun: null
    });

    const view = await renderIntoDocument(<AssignmentSection />);
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Save this experiment first");
      expect(view.container.querySelector("#assignment-user-id")).toBeNull();
    } finally {
      await view.unmount();
    }
  });
});
