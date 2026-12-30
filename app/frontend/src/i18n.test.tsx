// @vitest-environment jsdom

import { act } from "react";
import { I18nextProvider, useTranslation } from "react-i18next";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import i18n, { SUPPORTED_LANGUAGES } from "./i18n";
import { formatCount, formatMde } from "./lib/formatNumber";
import { flushEffects, renderIntoDocument } from "./test/dom";

function I18nProbe() {
  const { t } = useTranslation();

  return <div>{t("app.title")}</div>;
}

function countKeys(messages: object, prefix = ""): string[] {
  return Object.entries(messages).flatMap(([key, value]) => {
    const path = prefix + key;
    if (typeof value === "object" && value !== null) return countKeys(value, path + ".");
    return path.endsWith("_one") ? [path.slice(0, -4)] : [];
  });
}

describe("frontend i18n", () => {
  beforeEach(async () => {
    window.localStorage.clear();
    await i18n.changeLanguage("en");
  });

  afterEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("supports all shipped locales", () => {
    expect(i18n.options.supportedLngs).toEqual(expect.arrayContaining(["en", "ru", "de", "es", "fr", "zh", "ar"]));
  });

  it.each([
    { query: "?lang=", expected: "de" },
    { query: "?lang=it", expected: "en" }
  ])("resolves $query against the saved preference and remembers $expected", async ({ query, expected }) => {
    const previousUrl = window.location.href;
    window.localStorage.setItem("ab-test:language", "de-AT");
    window.history.replaceState(null, "", query);
    try {
      await i18n.changeLanguage();
      expect(i18n.resolvedLanguage).toBe(expected);
      expect(window.localStorage.getItem("ab-test:language")).toBe(expected);
    } finally {
      window.history.replaceState(null, "", previousUrl);
    }
  });

  it("loads a target locale asynchronously before switching language", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    fetchSpy.mockClear();

    try {
      await act(async () => {
        await i18n.changeLanguage("fr");
      });

      expect(fetchSpy).toHaveBeenCalledWith("/locales/fr.json", { signal: expect.any(AbortSignal) });
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("uses the new document locale for numbers as soon as a language change is announced", async () => {
    const updates: string[][] = [];
    const onChange = (language: string) => {
      const { lang, dir } = document.documentElement;
      updates.push([language, lang, dir, formatMde(0.1, "binary").replaceAll("\u200e", ""), formatCount(164748)]);
    };
    i18n.on("languageChanged", onChange);
    try {
      await i18n.changeLanguage("ar");
      await i18n.changeLanguage("es");
      await i18n.changeLanguage("en");
      expect(updates).toEqual([
        ["ar", "ar", "rtl", "0.1%", "164,748"],
        ["es", "es", "ltr", "0,1\u00a0%", "164.748"],
        ["en", "en", "ltr", "0.1%", "164,748"]
      ]);
    } finally {
      i18n.off("languageChanged", onChange);
    }
  });

  it.each([
    { locale: "ru", expectedTitle: "Конструктор исследований A/B-тестов" },
    { locale: "de", expectedTitle: "A/B-Test-Forschungsdesigner" },
    { locale: "es", expectedTitle: "Diseñador de investigación de pruebas A/B" },
    { locale: "fr", expectedTitle: "Concepteur de recherche pour tests A/B" },
    { locale: "zh", expectedTitle: "A/B 实验研究设计器" },
    { locale: "ar", expectedTitle: "مصمم أبحاث اختبارات A/B" }
  ] as const)("renders translated text after changeLanguage('$locale')", async ({ locale, expectedTitle }) => {
    const view = await renderIntoDocument(
      <I18nextProvider i18n={i18n}>
        <I18nProbe />
      </I18nextProvider>
    );

    try {
      expect(view.container.textContent).toContain("AB Test Research Designer");

      await act(async () => {
        await i18n.changeLanguage(locale);
      });
      await flushEffects();

      expect(view.container.textContent).toContain(expectedTitle);
    } finally {
      await view.unmount();
    }
  });

  it.each(SUPPORTED_LANGUAGES)("localizes signed and unsigned workspace summaries in %s", async locale => {
    await i18n.changeLanguage(locale);
    const prefix = "sidebarPanel.workspaceBackup.";
    const values = {
      schema: 3, checksum: "a1b2c3d4e5f6",
      projects: formatCount(12_345), analysisRuns: "41", exportEvents: "18", revisions: "72"
    };
    for (const key of ["exported", "imported"]) {
      const messages = [key, key + "Signed"].map(name => {
        const { res, usedLng } = i18n.t(prefix + name, { ...values, returnDetails: true });
        expect(usedLng).toBe(locale);
        expect(res).toContain(values.projects);
        if (key === "imported") {
          for (const value of Object.values(values)) expect(res).toContain(String(value));
        }
        expect(res).not.toContain("{{");
        return res;
      });
      expect(messages[0]).not.toEqual(messages[1]);
    }
  });

  it.each(SUPPORTED_LANGUAGES)("keeps count labels in %s for every plural category", async locale => {
    await i18n.changeLanguage(locale);
    const keys = countKeys(i18n.getResourceBundle("en", "common"));
    expect(keys).toContain("results.panel.variantsCount");
    const fallbacks: string[] = [];
    for (const count of [0, 1, 1.5, 2, 3, 11, 100, 1_000_000]) {
      for (const key of keys) {
        const { res, usedLng } = i18n.t(key, { count, visible: 42, total: count, returnDetails: true });
        if (usedLng !== locale) fallbacks.push(`${key} (${count} → ${usedLng})`);
        expect(res, key).toContain(String(count));
        if (key === "sidebarPanel.auditLog.showingEntries") expect(res).toContain("42");
        expect(res, key).not.toContain("{{");
      }
    }
    expect(fallbacks).toEqual([]);
  });
});
