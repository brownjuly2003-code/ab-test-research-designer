// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  browserDraftStorageKey,
  buildDraftTransferFile,
  cloneInitialState
} from "../lib/experiment";

function createQuotaExceededError() {
  const error = new Error("Quota exceeded");
  error.name = "QuotaExceededError";
  return error;
}

async function loadDraftStore() {
  vi.resetModules();
  return await import("./draftStore");
}

function failNextDraftStorageRead(source: "localStorage" | "getItem") {
  const failRead = () => {
    throw new Error("Storage temporarily unreadable");
  };

  if (source === "localStorage") {
    vi.spyOn(window, "localStorage", "get").mockImplementationOnce(failRead);
  } else {
    vi.spyOn(Storage.prototype, "getItem").mockImplementationOnce(failRead);
  }
}

describe("draftStore", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it("initializes the default draft when browser storage is empty", async () => {
    const { readDraftBootstrap, useDraftStore } = await loadDraftStore();

    const bootstrap = readDraftBootstrap();

    expect(bootstrap.warningLevel).toBeNull();
    expect(bootstrap.warningMessage).toBeNull();
    expect(bootstrap.form.project.project_name).toBe("Checkout redesign");
    expect(useDraftStore.getState().draft.project.project_name).toBe("Checkout redesign");
  });

  it("does not write a synthetic browser draft on module load when storage is empty", async () => {
    await loadDraftStore();

    expect(window.localStorage.getItem(browserDraftStorageKey)).toBeNull();
  });

  it("does not create a draft just because the app hydrated or remounted", async () => {
    const { useDraftStore } = await loadDraftStore();
    expect(useDraftStore.getState().readDraftBootstrap().restored).toBe(false);
    expect(useDraftStore.getState().readDraftBootstrap().restored).toBe(false);
    expect(localStorage.getItem(browserDraftStorageKey)).toBeNull();
  });

  it("preserves the original bytes of a readable legacy draft until an edit", async () => {
    const draft = cloneInitialState();
    draft.project.project_name = "Saved in an earlier release";
    const legacy = JSON.stringify(draft, null, 2);
    localStorage.setItem(browserDraftStorageKey, legacy);
    const { useDraftStore } = await loadDraftStore();
    expect(useDraftStore.getState().readDraftBootstrap().restored).toBe(true);
    expect(localStorage.getItem(browserDraftStorageKey)).toBe(legacy);
    useDraftStore.getState().updateDraftField("project.project_name", "First edit");
    expect(localStorage.getItem(browserDraftStorageKey)).toContain("First edit");
  });

  it("restores a previously saved browser draft", async () => {
    const restoredDraft = cloneInitialState();
    restoredDraft.project.project_name = "Recovered draft";

    window.localStorage.setItem(
      browserDraftStorageKey,
      JSON.stringify(buildDraftTransferFile(restoredDraft))
    );

    const { readDraftBootstrap, useDraftStore } = await loadDraftStore();
    const bootstrap = readDraftBootstrap();

    expect(bootstrap.restored).toBe(true);
    expect(bootstrap.warningLevel).toBeNull();
    expect(bootstrap.warningMessage).toBeNull();
    expect(bootstrap.form.project.project_name).toBe("Recovered draft");
    expect(useDraftStore.getState().draft.project.project_name).toBe("Recovered draft");
  });

  it("saves and restores an invalid edit even if its filtered weights match the baseline", async () => {
    const { useDraftStore } = await loadDraftStore();
    useDraftStore.getState().updateDraftField("setup.traffic_split", "50,0,50");
    expect(useDraftStore.getState().isDirty).toBe(true);
    const bootstrap = useDraftStore.getState().readDraftBootstrap();
    expect(bootstrap.restored).toBe(true);
    expect(bootstrap.form.setup.traffic_split).toBe("50,0,50");
  });

  it.each(["localStorage", "getItem"] as const)("keeps the stored draft when %s throws during module load", async (source) => {
    const draft = cloneInitialState();
    draft.project.project_name = "Draft saved before reload";
    const stored = JSON.stringify(buildDraftTransferFile(draft));
    window.localStorage.setItem(browserDraftStorageKey, stored);
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
    const removeItemSpy = vi.spyOn(Storage.prototype, "removeItem");
    failNextDraftStorageRead(source);

    const { useDraftStore } = await loadDraftStore();

    expect(useDraftStore.getState().draftStorageMessage).toContain("Storage temporarily unreadable");
    useDraftStore.getState().updateDraftField("project.project_name", "Temporary edit");

    expect(useDraftStore.getState().draft.project.project_name).toBe("Temporary edit");
    expect(useDraftStore.getState().isDirty).toBe(true);
    expect(window.localStorage.getItem(browserDraftStorageKey)).toBe(stored);
    expect(setItemSpy).not.toHaveBeenCalled();
    expect(removeItemSpy).not.toHaveBeenCalled();
    expect(useDraftStore.getState().draftStorageMessage).toContain("Changes are only kept in this tab");

    const restored = useDraftStore.getState().readDraftBootstrap();
    expect(restored.restored).toBe(true);
    expect(useDraftStore.getState().draft.project.project_name).toBe("Draft saved before reload");
    expect(useDraftStore.getState().draftStorageWarning).toBeNull();
    useDraftStore.getState().updateDraftField("project.project_name", "Saved after recovery");
    expect(window.localStorage.getItem(browserDraftStorageKey)).toContain("Saved after recovery");
  });

  it.each(["localStorage", "getItem"] as const)("keeps the stored draft when %s throws during hydration", async (source) => {
    const { useDraftStore } = await loadDraftStore();
    const draft = cloneInitialState();
    draft.project.project_name = "Draft saved before hydration";
    const stored = JSON.stringify(buildDraftTransferFile(draft));
    window.localStorage.setItem(browserDraftStorageKey, stored);
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
    const removeItemSpy = vi.spyOn(Storage.prototype, "removeItem");
    failNextDraftStorageRead(source);

    const failed = useDraftStore.getState().readDraftBootstrap();

    expect(failed.restored).toBe(false);
    expect(failed.warningLevel).toBe("unavailable");
    expect(failed.warningMessage).toContain("Storage temporarily unreadable");
    useDraftStore.getState().clearDraftStorageWarning();
    const replacement = cloneInitialState();
    replacement.project.project_name = "Replacement in memory";
    useDraftStore.getState().replaceDraft(replacement);
    expect(useDraftStore.getState().draft.project.project_name).toBe("Replacement in memory");
    expect(window.localStorage.getItem(browserDraftStorageKey)).toBe(stored);

    useDraftStore.getState().resetDraft();
    expect(useDraftStore.getState().draft.project.project_name).toBe("Checkout redesign");
    expect(setItemSpy).not.toHaveBeenCalled();
    expect(removeItemSpy).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(browserDraftStorageKey)).toBe(stored);
    const restored = useDraftStore.getState().readDraftBootstrap();
    expect(restored.restored).toBe(true);
    expect(useDraftStore.getState().draft.project.project_name).toBe("Draft saved before hydration");
    expect(useDraftStore.getState().draftStorageWarning).toBeNull();
  });

  it.each([
    { request: { metric_type: "binary" }, analysis: null },
    { analysis: { metric_type: "binary" } },
    { request: {}, analysis: {} }
  ])("recovers the rest of a browser draft with an incomplete observed-results record %#", async (observed_results) => {
    const draft = cloneInitialState();
    draft.project.project_name = "Recovered experiment";
    const stored = JSON.stringify({ ...draft, additional_context: { llm_context: "Research notes", observed_results } });
    localStorage.setItem(browserDraftStorageKey, stored);

    const { readDraftBootstrap } = await loadDraftStore();
    const recovered = readDraftBootstrap();
    expect(recovered.restored).toBe(true);
    expect(recovered.form.project.project_name).toBe("Recovered experiment");
    expect(recovered.form.additional_context.llm_context).toBe("Research notes");
    expect(recovered.form.additional_context.observed_results).toBeUndefined();
    expect(localStorage.getItem(browserDraftStorageKey)).toBe(stored);
  });

  it("cleans up corrupted storage payloads and surfaces a restore warning", async () => {
    const removeItemSpy = vi.spyOn(Storage.prototype, "removeItem");
    window.localStorage.setItem(browserDraftStorageKey, "{broken-json");

    const { useDraftStore } = await loadDraftStore();

    expect(removeItemSpy).toHaveBeenCalledWith(browserDraftStorageKey);
    expect(window.localStorage.getItem(browserDraftStorageKey)).not.toBe("{broken-json");
    expect(useDraftStore.getState().draftStorageWarning).toBe("cleared");
    expect(useDraftStore.getState().draftStorageMessage).toContain(
      "Stored browser draft could not be restored:"
    );
    useDraftStore.getState().readDraftBootstrap();
    expect(useDraftStore.getState().draftStorageWarning).toBe("cleared");

    useDraftStore.getState().updateDraftField("project.project_name", "Saved after corrupt draft");
    expect(window.localStorage.getItem(browserDraftStorageKey)).toContain("Saved after corrupt draft");
  });

  it("protects a readable JSON document that this version cannot import", async () => {
    const stored = JSON.stringify({ schema_version: 2, payload: { project: { project_name: "Older work" } } });
    localStorage.setItem(browserDraftStorageKey, stored);
    const { useDraftStore } = await loadDraftStore();
    const bootstrap = useDraftStore.getState().readDraftBootstrap();
    expect(bootstrap.restored).toBe(false);
    expect(bootstrap.warningLevel).toBe("unavailable");
    useDraftStore.getState().clearDraftStorageWarning();
    useDraftStore.getState().updateDraftField("project.project_name", "Current work");
    expect(localStorage.getItem(browserDraftStorageKey)).toBe(stored);
  });

  it("does not downgrade a newer browser draft with familiar payload sections", async () => {
    const stored = JSON.stringify({
      ...buildDraftTransferFile(cloneInitialState()),
      schema_version: 2,
      extra: { notes: "Only supported by a newer release" }
    });
    localStorage.setItem(browserDraftStorageKey, stored);
    const { useDraftStore } = await loadDraftStore();
    const bootstrap = useDraftStore.getState().readDraftBootstrap();
    useDraftStore.getState().clearDraftStorageWarning();
    useDraftStore.getState().updateDraftField("project.project_name", "Work in this tab");
    expect(localStorage.getItem(browserDraftStorageKey)).toBe(stored);
    expect(bootstrap.restored).toBe(false);
    expect(bootstrap.warningLevel).toBe("unavailable");
  });

  it("detects a silently discarded draft write and clears the warning after a confirmed edit", async () => {
    const { useDraftStore } = await loadDraftStore();
    useDraftStore.getState().updateDraftField("project.project_name", "Last confirmed edit");
    vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => undefined);
    useDraftStore.getState().updateDraftField("project.project_name", "Missing edit");
    expect(useDraftStore.getState().draftStorageWarning).toBeTruthy();
    expect(localStorage.getItem(browserDraftStorageKey)).toContain("Last confirmed edit");
    useDraftStore.getState().updateDraftField("project.project_name", "Retry saved");
    expect(localStorage.getItem(browserDraftStorageKey)).toContain("Retry saved");
    expect(useDraftStore.getState().draftStorageWarning).toBeNull();
  });

  it("surfaces quota warnings and clears them after a later successful autosave", async () => {
    const originalSetItem = Storage.prototype.setItem;
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
    setItemSpy
      .mockImplementationOnce(() => {
        throw createQuotaExceededError();
      })
      .mockImplementation(function (this: Storage, key: string, value: string) {
        return originalSetItem.call(this, key, value);
      });

    const { useDraftStore } = await loadDraftStore();

    useDraftStore.getState().updateDraftField("project.project_name", "Will fail once");

    expect(useDraftStore.getState().draftStorageWarning).toBe("full");
    expect(useDraftStore.getState().draftStorageMessage).toBe(
      "Storage full - draft not saved. Clear old data or use Export."
    );

    useDraftStore.getState().updateDraftField("project.project_name", "Saved after retry");

    expect(useDraftStore.getState().draft.project.project_name).toBe("Saved after retry");
    expect(useDraftStore.getState().draftStorageWarning).toBeNull();
    expect(useDraftStore.getState().draftStorageMessage).toBeNull();
    expect(window.localStorage.getItem(browserDraftStorageKey)).toContain("Saved after retry");
  });

  it("marks external replacements as dirty and resetDraft returns to a clean baseline", async () => {
    const replacement = cloneInitialState();
    replacement.project.project_name = "Imported draft";

    const { useDraftStore } = await loadDraftStore();

    expect(useDraftStore.getState().isDirty).toBe(false);

    useDraftStore.getState().replaceDraft(replacement, { markDirty: true });

    expect(useDraftStore.getState().draft.project.project_name).toBe("Imported draft");
    expect(useDraftStore.getState().isDirty).toBe(true);

    useDraftStore.getState().resetDraft();

    expect(useDraftStore.getState().draft.project.project_name).toBe("Checkout redesign");
    expect(useDraftStore.getState().isDirty).toBe(false);
  });

  it("rejects invalid imported JSON text", async () => {
    const { useDraftStore } = await loadDraftStore();

    expect(() => useDraftStore.getState().parseImportedDraftText("{not-json")).toThrow(
      "Draft JSON is invalid."
    );
  });

  it("parses valid imported JSON text into a wizard-ready draft", async () => {
    const importedDraft = cloneInitialState();
    importedDraft.project.project_name = "Imported draft";
    importedDraft.setup.traffic_split = "60,40";

    const { useDraftStore } = await loadDraftStore();
    const parsed = useDraftStore.getState().parseImportedDraftText(
      JSON.stringify(buildDraftTransferFile(importedDraft))
    );

    expect(parsed.project.project_name).toBe("Imported draft");
    expect(parsed.setup.traffic_split).toBe("60,40");
  });
});
