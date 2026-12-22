// @vitest-environment jsdom

import { describe, expect, it, vi } from "vitest";

import i18n from "./index";

describe("overlapping language changes", () => {
  it.each([
    { slow: "ar", latest: "ru", status: 200 },
    { slow: "zh", latest: "de", status: 503 }
  ])("keeps $latest when the earlier $slow request finishes with $status", async ({ slow, latest, status }) => {
    const fetchCatalog = globalThis.fetch;
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      if (url === `/locales/${slow}.json`) {
        await pending;
        if (status !== 200) return new Response(null, { status });
      }
      return fetchCatalog(url, init);
    });
    const callback = vi.fn();
    const changed = vi.fn();
    i18n.on("languageChanged", changed);
    try {
      const earlier = i18n.changeLanguage(slow, callback);
      await i18n.changeLanguage(latest);
      expect(i18n.resolvedLanguage).toBe(latest);
      release();
      await earlier;
      expect(i18n.resolvedLanguage).toBe(latest);
      expect(localStorage.getItem("ab-test:language")).toBe(latest);
      expect(changed.mock.calls).toEqual([[latest]]);
      expect(callback).toHaveBeenCalledTimes(1);
    } finally {
      release();
      i18n.off("languageChanged", changed);
      fetchSpy.mockRestore();
    }
  });
});
