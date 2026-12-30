import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { interruptModule } from "./interruptedModule";

test("keeps an untouched landing page on reload without creating a draft", async ({ page }) => {
  await page.goto("/");
  const landing = page.getByRole("heading", { name: "Plan your A/B experiment" });
  await expect(landing).toBeVisible();
  await page.reload();
  await expect(landing).toBeVisible({ timeout: 3000 });
  expect(await page.evaluate(() => localStorage.getItem("ab-test-research-designer:draft:v1"))).toBeNull();
});

for (const panel of ["results", "admin"] as const) {
  test(`keeps the guest landing independent of the ${panel} scripts`, async ({ page }) => {
    await page.goto("/");
    const start = page.getByRole("button", { name: /^New experiment/ });
    await expect(start).toBeVisible();
    const initial = new Set(await page.evaluate(() => performance.getEntriesByType("resource").map(entry => entry.name)));

    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/assets/*.js", async route => {
      if (!initial.has(route.request().url())) await pending;
      await route.continue();
    });
    const content = panel === "admin"
      ? page.getByRole("button", { name: "System", exact: true })
      : page.getByText(/^No analysis yet\./);
    const loading = page.getByRole("main").getByRole("status").filter({
      hasText: panel === "admin" ? "Loading project tools" : "Loading results"
    });
    const name = page.locator("#project-project_name");
    try {
      if (panel === "admin") {
        await page.goto("/?admin=1", { waitUntil: "commit" });
        await expect(start).toBeEnabled();
      } else {
        await start.click();
        await name.fill("Edited before the report loaded");
      }
      await expect(loading).toBeVisible({ timeout: 2500 });
      await expect(content).toHaveCount(0);
    } finally {
      release();
    }
    await expect(content).toBeVisible();
    await expect(loading).toHaveCount(0);
    if (panel === "results") await expect(name).toHaveValue("Edited before the report loaded");
  });
}

for (const asset of ["index", "vendor"]) {
  test(`retries the initial ${asset} script on the same URL without losing a draft`, async ({ page }) => {
    const key = "ab-test-research-designer:draft:v1";
    const payload = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    payload.project.project_name = "Interrupted startup";
    const saved = JSON.stringify({ schema_version: 1, payload });
    await page.goto("/");
    await page.evaluate(({ key, saved }) => localStorage.setItem(key, saved), { key, saved });
    const url = "/?lang=ru-RU#main-content";
    const script = `**/assets/${asset}-*.js`;
    await page.route(script, route => route.abort());
    await page.goto(url);
    const failure = page.getByRole("alert").filter({ hasText: "Не удалось" });
    const reload = failure.getByRole("button", { name: "Перезагрузить страницу" });
    await expect(reload).toBeVisible({ timeout: 3000 });
    await expect(page.getByRole("status")).toHaveCount(0);
    expect(await page.evaluate(id => localStorage.getItem(id), key)).toBe(saved);
    await page.unroute(script);
    await reload.press("Enter");
    await expect(page.locator("#project-project_name")).toHaveValue("Interrupted startup");
    await expect(page).toHaveURL(url);
    await expect(page.locator("html")).toHaveAttribute("lang", "ru");
    await expect(failure).toHaveCount(0);
  });
}

test("offers a working HTML link when none of the scripts load", async ({ page }) => {
  await page.route("**/*.js", route => route.abort());
  const url = "/?lang=ru";
  await page.goto(url);
  const main = page.getByRole("main");
  await expect(main).not.toContainText("Loading experiment planner", { timeout: 1500 });
  await expect(main).toContainText("JavaScript");
  await page.unroute("**/*.js");
  await main.getByRole("link", { name: "Reload page" }).click();
  await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible();
  await expect(page).toHaveURL(url);
});

test("recovers a failed Workbench entry in the saved language without the locale service", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("ab-test:language", "ar"));
  await page.setViewportSize({ width: 320, height: 720 });
  const script = "**/assets/index-*.js";
  await page.route(script, route => route.abort());
  await page.route("**/locales/*.json", route => route.abort());
  await page.goto("/runs");
  const reload = page.getByRole("alert").getByRole("button", { name: "إعادة تحميل الصفحة" });
  await expect(reload).toBeVisible({ timeout: 3000 });
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  expect(await reload.evaluate(button =>
    button.getBoundingClientRect().top >= button.previousElementSibling!.getBoundingClientRect().bottom
  )).toBe(true);
  await page.unroute(script);
  await page.unroute("**/locales/*.json");
  await reload.click();
  await expect(page.getByRole("heading", { name: "Evidence runs" })).toBeVisible();
  await expect(page).toHaveURL("/runs");
});

test("announces loading while the selected language is pending and removes the notice on startup", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/locales/ru.json", async route => {
    await pending;
    await route.continue();
  });
  const status = page.getByRole("status").filter({ hasText: /loading/i });
  try {
    const request = page.waitForRequest("**/locales/ru.json");
    await page.goto("/?lang=ru", { waitUntil: "commit" });
    await request;
    await expect(status).toBeVisible({ timeout: 2500 });
  } finally {
    release();
  }
  await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible();
  await expect(status).toHaveCount(0);
});

test("reloads interrupted results on request and restores the saved draft", async ({ page }) => {
  await page.goto("/");
  const start = page.getByRole("button", { name: /^New experiment/ });
  await expect(start).toBeVisible();
  const scripts = "**/assets/*.js";
  await page.route(scripts, route => route.abort("failed"));
  await start.click();
  const retry = page.getByRole("alert").getByRole("button", { name: "Reload page" });
  await expect(retry).toBeVisible();
  const name = page.locator("#project-project_name");
  await name.fill("While offline");
  await page.unroute(scripts);
  await retry.click();
  await expect(page.getByText(/^No analysis yet\./)).toBeVisible({ timeout: 3500 });
  await expect(retry).toHaveCount(0);
  await expect(name).toHaveValue("While offline");
});

test("recovers the project tools in the selected language without creating a draft", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: /^New experiment/ })).toBeVisible();
  const initial = new Set(await page.evaluate(() => performance.getEntriesByType("resource").map(entry => entry.name)));
  const scripts = "**/assets/*.js";
  await page.route(scripts, route => initial.has(route.request().url()) ? route.continue() : route.abort("failed"));
  await page.goto("/?admin=1");
  const alert = page.getByRole("main").getByRole("alert");
  await expect(alert.getByRole("button", { name: "Reload page" })).toBeVisible();
  await page.getByRole("banner").getByRole("combobox").selectOption("ru");
  const reload = alert.getByRole("button", { name: "Перезагрузить страницу" });
  await expect(reload).toBeVisible();
  await page.unroute(scripts);
  await reload.click();
  await expect(page.getByRole("complementary")).toBeVisible();
  await expect(page.getByRole("banner").getByRole("combobox")).toHaveValue("ru");
  await expect(reload).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("ab-test-research-designer:draft:v1"))).toBeNull();
});

for (const failure of ["storage blocked", "another tab saved"] as const) {
  test(`protects unsaved edits from a panel reload when ${failure}`, async ({ page }) => {
    await page.goto("/");
    const start = page.getByRole("button", { name: /^New experiment/ });
    await expect(start).toBeVisible();
    await page.route("**/assets/*.js", route => route.abort("failed"));
    await start.click();
    const alert = page.getByRole("alert").filter({ hasText: "Reload page" });
    await expect(alert).toBeVisible();
    const name = page.locator("#project-project_name");
    await name.fill("Edited in this tab");
    const key = "ab-test-research-designer:draft:v1";
    const storedName = await page.evaluate(({ failure, key }) => {
      if (failure === "storage blocked") {
        Object.defineProperty(window, "localStorage", { get() { throw new DOMException("Blocked", "SecurityError"); } });
        return null;
      }
      const other = JSON.parse(localStorage[key]);
      other.payload.project.project_name = "Newer copy";
      localStorage[key] = JSON.stringify(other);
      return other.payload.project.project_name;
    }, { failure, key });
    const initialDocument = await page.evaluateHandle(() => document);
    await alert.getByRole("button", { name: "Reload page" }).click();
    await expect(alert.getByText(/Export the draft before reloading/)).toBeVisible();
    await expect(name).toHaveValue("Edited in this tab");
    expect(await initialDocument.evaluate(original => document === original)).toBe(true);
    const download = page.waitForEvent("download");
    await alert.getByRole("button", { name: "Export draft JSON" }).click();
    const file = await (await download).path();
    expect(JSON.parse(readFileSync(file, "utf8")).payload.project.project_name).toBe("Edited in this tab");
    if (storedName) {
      expect(await page.evaluate(key => JSON.parse(localStorage[key]).payload.project.project_name, key)).toBe(storedName);
    }
  });
}

test("keeps the form editable when the template gallery fails to load", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /^New experiment/ }).click();
  await expect(page.getByText(/^No analysis yet\./)).toBeVisible();
  const opener = page.getByRole("button", { name: "Start from template" });
  const name = page.locator("#project-project_name");
  await name.fill("Before opening the gallery");
  const loading = page.getByRole("status").filter({ hasText: "Loading templates" });
  await interruptModule(page, "TemplateGallery", async () => {
    await opener.click();
    await expect(loading).toBeVisible({ timeout: 4000 });
  });
  const reload = page.getByRole("alert").getByRole("button", { name: "Reload page" });
  await expect(reload).toBeVisible();
  await expect(loading).toHaveCount(0);
  await expect(name).toHaveValue("Before opening the gallery");
  await name.fill("After the interrupted download");
  await reload.click();
  await expect(reload).toHaveCount(0);
  await expect(name).toHaveValue("After the interrupted download");
  await opener.click();
  await expect(page.getByRole("dialog", { name: "Experiment templates" })).toBeVisible();
});

test("recovers the Workbench independently of the wizard's draft storage", async ({ page }) => {
  const key = "ab-test-research-designer:draft:v1";
  const saved = JSON.stringify({ schema_version: 2, note: "Preserve this draft" });
  await page.goto("/");
  await page.evaluate(({ key, saved }) => localStorage.setItem(key, saved), { key, saved });
  const script = "**/assets/WorkbenchPage-*.js";
  await page.route(script, route => route.abort("failed"));
  await page.goto("/runs");
  const reload = page.getByRole("alert").getByRole("button", { name: "Reload page" });
  await expect(reload).toBeVisible();
  await page.unroute(script);
  await reload.click();
  await expect(page.getByRole("heading", { name: "Evidence runs" })).toBeVisible();
  expect(await page.evaluate(key => localStorage.getItem(key), key)).toBe(saved);
});

for (const manager of ["WebhookManager", "ApiKeyManager"]) {
  test(`allows clearing a stored admin session if ${manager} cannot load`, async ({ page }) => {
    const key = "ab-test-research-designer:admin-token:v1";
    await page.addInitScript(key => sessionStorage.setItem(key, "expired-session"), key);
    await page.goto("/?admin=1");
    const sidebar = page.getByRole("complementary");
    const keys = sidebar.getByRole("button", { name: "API keys", exact: true });
    const loading = sidebar.getByRole("status").filter({
      hasText: manager === "WebhookManager" ? "Loading webhook subscriptions" : "Loading API key manager"
    });
    await interruptModule(page, manager, async () => {
      await keys.click();
      const otherManager = manager === "WebhookManager"
        ? sidebar.getByRole("button", { name: "Create new", exact: true })
        : sidebar.getByTestId("webhook-manager");
      await expect(otherManager).toBeVisible({ timeout: 4000 });
      await expect(sidebar.getByTestId("slack-app-tile")).toBeVisible();
      await expect(loading).toBeVisible();
    });
    await expect(sidebar.getByRole("alert").getByRole("button", { name: "Reload page" })).toBeVisible();
    await expect(loading).toHaveCount(0);
    await sidebar.getByRole("button", { name: "System", exact: true }).click();
    await sidebar.getByRole("button", { name: "Clear admin token" }).click();
    await expect(keys).toHaveCount(0);
    expect(await page.evaluate(key => sessionStorage.getItem(key), key)).toBeNull();
  });
}

test("rejects a title-only catalog and retries without displaying translation keys", async ({ page }) => {
  await page.route("**/locales/en.json", route => route.fulfill({
    json: { app: { title: "Incomplete catalog" } }
  }), { times: 1 });
  await page.goto("/?lang=en");
  const retry = page.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible({ timeout: 3000 });
  await expect(page.locator("body")).not.toContainText("empty_state.title");
  await retry.click();
  await expect(page.getByRole("heading", { name: "Plan your A/B experiment" })).toBeVisible();
});

test("opens the selected language while the English fallback is still loading", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/locales/en.json", async route => {
    await pending;
    await route.continue();
  });
  try {
    const request = page.waitForRequest("**/locales/en.json");
    await page.goto("/?lang=ru", { waitUntil: "commit" });
    await request;
    await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible({ timeout: 5000 });
    const response = page.waitForResponse("**/locales/en.json");
    release();
    await (await response).finished();
    await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  } finally {
    release();
  }
});

test("resolves regional browser preferences, saved language and URL overrides in order", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "languages", { value: ["it-IT", "es-MX", "de"] });
  });
  const language = page.getByRole("banner").getByRole("combobox");
  await page.goto("/");
  await expect(language).toHaveValue("es");
  await language.selectOption("de");
  await expect(page.locator("html")).toHaveAttribute("lang", "de");
  await page.reload();
  await expect(language).toHaveValue("de");
  await page.goto("/?lang=zh_TW");
  await expect(language).toHaveValue("zh");
  await page.goto("/");
  await expect(language).toHaveValue("zh");
});

test("opens in English when a regional locale is unavailable and lets the user retry", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/locales/fr.json", route => route.fulfill({ status: 503 }), { times: 1 });
  await page.goto("/?lang=fr-CA");
  const language = page.getByRole("banner").getByRole("combobox");
  await expect(language).toHaveValue("en", { timeout: 5000 });
  await expect(page.getByRole("heading", { name: "Plan your A/B experiment" })).toBeVisible();
  await language.selectOption("fr");
  await expect(page.locator("html")).toHaveAttribute("lang", "fr");
  await expect(page.getByRole("banner").locator('a[href="/help.fr.html"]')).toBeVisible();
  await page.goto("/");
  await expect(language).toHaveValue("fr");
  expect(errors).toEqual([]);
});

test("uses the selected locale when the English catalog is unavailable", async ({ page }) => {
  await page.route("**/locales/en.json", route => route.abort());
  await page.goto("/?lang=ar-SA");
  const language = page.getByRole("banner").getByRole("combobox");
  await expect(language).toHaveValue("ar", { timeout: 5000 });
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { name: "خطط لتجربة A/B الخاصة بك" })).toBeVisible();
  await language.selectOption("ru");
  await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
});

test("offers a retry when all startup catalogs fail and recovers on the same URL", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/locales/*.json", route => route.fulfill({ json: {} }));
  await page.goto("/?lang=ru");
  await expect(page.getByRole("alert")).toContainText(/language/i, { timeout: 5000 });
  await page.unroute("**/locales/*.json");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("keeps the current language and saved choice after a failed switch", async ({ page }) => {
  await page.goto("/?lang=ru");
  const language = page.getByRole("banner").getByRole("combobox");
  await expect(language).toHaveValue("ru");
  await page.route("**/locales/ar.json", route => route.fulfill({ status: 503 }), { times: 1 });
  await language.selectOption("ar");
  await expect(page.getByRole("alert")).toContainText(/язык/i, { timeout: 5000 });
  await expect(language).toHaveValue("ru");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  expect(await page.evaluate(() => localStorage.getItem("ab-test:language"))).toBe("ru");
  await language.selectOption("ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("can change language in memory when saving a preference is blocked", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  const language = page.getByRole("banner").getByRole("combobox");
  await expect(language).toHaveValue("en");
  await page.evaluate(() => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key === "ab-test:language") throw new DOMException("Storage is full", "QuotaExceededError");
      setItem.call(this, key, value);
    };
  });
  await language.selectOption("fr");
  await expect(page.locator("html")).toHaveAttribute("lang", "fr", { timeout: 5000 });
  expect(errors).toEqual([]);
});

for (const storage of ["localStorage", "sessionStorage"] as const) {
  test(`can plan an experiment when the browser blocks ${storage}`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(key => {
      Object.defineProperty(window, key, {
        get() { throw new DOMException("Storage blocked", "SecurityError"); }
      });
    }, storage);
    await page.goto("/?lang=fr-CA");
    const language = page.getByRole("banner").getByRole("combobox");
    await expect(language).toHaveValue("fr", { timeout: 5000 });
    await language.selectOption("en");
    await page.getByRole("button", { name: "Dark theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("button", { name: "Load example", exact: true }).click();
    await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
    const next = page.getByRole("button", { name: "Next", exact: true });
    for (let step = 0; step < 5; step++) await next.click();
    const response = page.waitForResponse("**/api/v1/analyze");
    await page.getByRole("button", { name: "Run analysis", exact: true }).click();
    const analysis = await response;
    expect(analysis.status()).toBe(200);
    expect(analysis.request().headers().authorization).toBeUndefined();
    await expect(page.getByRole("button", { name: /Multiple testing/ })).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("keeps localized header and draft recovery controls inside the viewport", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("ab-test-research-designer:draft:v1", JSON.stringify({ schema_version: 2 }));
  });
  await page.goto("/");
  const language = page.getByRole("banner").getByRole("combobox");
  const recovery = page.getByRole("main").getByRole("alert");
  await expect(recovery.getByRole("button")).toHaveCount(2);
  for (const locale of ["en", "ru", "de", "es", "fr", "zh", "ar"]) {
    await language.selectOption(locale);
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    for (const width of [320, 560, 561, 768, 1280]) {
      await page.setViewportSize({ width, height: 812 });
      const clippedOrHidden = await page.evaluate(async () => {
        await document.fonts.ready;
        const controls = document.querySelectorAll("header :is(a, button, select), main [role=alert] button");
        return Array.from(controls).filter(control => {
          const rect = control.getBoundingClientRect();
          return !rect.width || !rect.height || rect.left < -1 || rect.right > document.documentElement.clientWidth + 1;
        }).map(control => control.getAttribute("aria-label") || control.textContent?.trim());
      });
      expect.soft(clippedOrHidden, `${locale} at ${width}px`).toEqual([]);
    }
  }
});

test("preserves a newer draft across edits and exports the current tab separately", async ({ page }) => {
  const payload = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const key = "ab-test-research-designer:draft:v1";
  const saved = JSON.stringify({ schema_version: 2, payload, extra: { versionNotes: "Future draft" } });
  await page.addInitScript(({ key, saved }) => localStorage.setItem(key, saved), { key, saved });
  await page.goto("/");
  const warning = page.getByRole("alert").filter({ hasText: "Autosave is off" });
  await expect(warning).toBeVisible();
  await page.getByRole("button", { name: /^New experiment/ }).click();
  await page.locator("#project-project_name").fill("New work in this tab");
  const download = page.waitForEvent("download");
  await warning.getByRole("button", { name: "Export draft JSON" }).click();
  const file = await (await download).path();
  const copy = JSON.parse(readFileSync(file, "utf8"));
  expect(copy.schema_version).toBe(1);
  expect(copy.payload.project.project_name).toBe("New work in this tab");
  expect(await page.evaluate(id => localStorage.getItem(id), key)).toBe(saved);
});

test("keeps a saved draft intact when reading it is temporarily blocked", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  const name = page.locator("#project-project_name");
  await name.fill("Saved before read failure");
  const key = "ab-test-research-designer:draft:v1";
  const saved = await page.evaluate(id => localStorage.getItem(id), key);
  expect(saved).toContain("Saved before read failure");
  await page.addInitScript(id => {
    if (location.search !== "?blocked") return;
    const getItem = Storage.prototype.getItem;
    Storage.prototype.getItem = function (key) {
      if (key === id) throw new DOMException("Read blocked", "SecurityError");
      return getItem.call(this, key);
    };
  }, key);
  await page.goto("/?blocked");
  await expect(page.getByRole("banner")).toBeVisible();
  await name.fill("Temporary changes in this tab");
  await expect(name).toHaveValue("Temporary changes in this tab");
  const warning = page.getByRole("alert").filter({ hasText: "Autosave is off" });
  await expect(warning).toBeVisible({ timeout: 3000 });
  const language = page.getByRole("banner").getByRole("combobox");
  await language.selectOption("ru");
  const localized = page.getByRole("alert").filter({ hasText: "Автосохранение отключено" });
  const download = page.waitForEvent("download");
  await localized.getByRole("button", { name: "Экспортировать JSON черновика" }).click();
  const file = await (await download).path();
  expect(JSON.parse(readFileSync(file, "utf8")).payload.project.project_name).toBe("Temporary changes in this tab");
  await localized.getByRole("button", { name: "Скрыть" }).click();
  await expect(localized).toHaveCount(0);
  await name.fill("Still temporary after dismissal");
  expect(await page.evaluate(id => localStorage[id], key)).toBe(saved);
  await page.goto("/");
  await expect(name).toHaveValue("Saved before read failure");
  await name.fill("Saved after recovery");
  await page.reload();
  await expect(name).toHaveValue("Saved after recovery");
});

for (const failure of ["QuotaExceededError", "SecurityError", "discard"] as const) {
  test(`exports a draft after a browser write failure (${failure}) and resumes autosave`, async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Load example", exact: true }).click();
    const name = page.locator("#project-project_name");
    await name.fill("Previous draft");
    await page.evaluate(reason => {
      const setItem = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (key === "ab-test-research-designer:draft:v1" && value.includes("Unsaved edit")) {
          if (reason === "discard") return;
          throw new DOMException("Private storage details", reason);
        }
        setItem.call(this, key, value);
      };
    }, failure);
    await name.fill("Unsaved edit");
    const language = page.getByRole("banner").getByRole("combobox");
    await language.selectOption("ru");
    const alert = page.getByRole("alert").filter({ hasText: /Черновик не сохранён|Не удалось сохранить черновик/ });
    await expect(alert).toBeVisible({ timeout: 3000 });
    await expect(page.getByText(/Private storage details|Storage full - draft not saved/)).toHaveCount(0);
    const download = page.waitForEvent("download");
    await alert.getByRole("button", { name: "Экспортировать JSON черновика" }).click();
    const file = await (await download).path();
    expect(JSON.parse(readFileSync(file, "utf8")).payload.project.project_name).toBe("Unsaved edit");
    expect(await page.evaluate(() => localStorage.getItem("ab-test-research-designer:draft:v1"))).toContain("Previous draft");
    await name.fill("Successfully saved");
    await expect(alert).toHaveCount(0);
    await page.reload();
    await expect(name).toHaveValue("Successfully saved");
  });
}

test("restores an unfinished traffic split without losing the invalid weight", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await next.click();
  const split = page.locator("#setup-traffic_split");
  await split.fill("50,0,50");
  await page.reload();
  await next.click();
  await next.click();
  await expect(split).toHaveValue("50,0,50", { timeout: 3000 });
});

test("retries the guest demo list from page one after the gateway throttles page two", async ({ page, request }) => {
  const payload = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  for (const suffix of ["First", "Second"]) {
    payload.project.project_name = `Demo - List recovery ${suffix}`;
    await expect(await request.post("/api/v1/projects", { data: payload })).toBeOK();
  }
  await page.clock.install();
  const offsets: (string | null)[] = [];
  await page.route(url => url.pathname === "/api/v1/projects", async route => {
    const url = new URL(route.request().url());
    expect(url.searchParams.get("q")).toBe("Demo -");
    expect(url.searchParams.has("include_archived")).toBe(false);
    offsets.push(url.searchParams.get("offset"));
    if (offsets.length === 2) {
      await route.fulfill({ status: 429, headers: { "Retry-After": "30" }, body: "Private gateway detail" });
      return;
    }
    // Use real pagination with a small first page, independent of earlier workspace imports.
    url.searchParams.set("q", "Demo - List recovery");
    if (!url.searchParams.has("offset")) url.searchParams.set("limit", "1");
    await route.continue({ url: url.href });
  });
  await page.goto("/");
  const retry = page.getByRole("button", { name: "Retry", exact: true });
  const cards = page.getByRole("button", { name: /List recovery/ });
  await expect(retry).toBeDisabled({ timeout: 3000 });
  await expect(page.getByRole("status").filter({ hasText: "Too many requests" })).toContainText("demo projects");
  await expect(page.getByText("Private gateway detail")).toHaveCount(0);
  await expect(cards).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^New experiment/ })).toBeEnabled();
  await page.clock.fastForward(31_000);
  await expect(retry).toBeEnabled();
  expect(offsets).toEqual([null, "1"]);
  await retry.press("Enter");
  await expect(cards).toHaveCount(2);
  await expect(retry).toHaveCount(0);
  expect(offsets).toEqual([null, "1", null, "1"]);
  await page.getByRole("button", { name: /List recovery First/ }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Demo - List recovery First");
});

test("does not show partial guest demos when a later page is malformed", async ({ page }) => {
  const offsets: (string | null)[] = [];
  await page.route(url => url.pathname === "/api/v1/projects", async route => {
    const url = new URL(route.request().url());
    offsets.push(url.searchParams.get("offset"));
    if (offsets.length === 1) {
      url.searchParams.set("limit", "1");
      await route.continue({ url: url.href });
    } else if (offsets.length === 2) {
      await route.fulfill({ json: { detail: "Private gateway detail" } });
    } else {
      await route.continue();
    }
  });
  await page.goto("/");
  const demos = page.getByRole("region", { name: "Explore live demo projects" });
  const retry = page.getByRole("button", { name: "Retry", exact: true });
  await expect(retry).toBeEnabled({ timeout: 3000 });
  await expect(demos).toHaveCount(0);
  await expect(page.getByText("Private gateway detail")).toHaveCount(0);
  expect(offsets).toEqual([null, "1"]);
  await retry.click();
  await expect(demos).toBeVisible();
  await expect(retry).toHaveCount(0);
  expect(offsets[2]).toBeNull();
});

test("keeps storage paths inside the diagnostics card on narrow RTL screens", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 820 });
  const diagnostics = page.waitForResponse("**/api/v1/diagnostics");
  await page.goto("/?admin=1&lang=ar");
  await page.getByRole("button", { name: "نظام", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  const { storage } = await (await diagnostics).json();
  const location = page.getByText(storage.db_path, { exact: true });
  await expect(location).toBeVisible();
  await expect(location).toHaveAttribute("dir", "ltr");
  const list = page.getByRole("list").filter({ has: location });
  await expect(list).toContainText("قاعدة البيانات");
  await expect(list).not.toContainText("ديسيبل");
  expect(await list.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

for (const field of ["enabled", "session_can_write", "storage", "accepted_headers"]) {
  test(`recovers from malformed diagnostics without granting workspace access (${field})`, async ({ page }) => {
    const admin = field === "storage" || field === "accepted_headers";
    let requests = 0;
    await page.route("**/api/v1/diagnostics", async route => {
      if (++requests > 1) return route.continue();
      const response = await route.fetch();
      const data = await response.json();
      if (field === "storage") data.storage = null;
      else if (field === "accepted_headers") data.auth.accepted_headers = null;
      else if (field === "session_can_write") data.auth = { ...data.auth, enabled: true, session_can_write: "false" };
      else delete data.auth.enabled;
      await route.fulfill({ response, json: data });
    });
    await page.goto(admin ? "/?admin=1" : "/");
    if (admin) await page.getByRole("button", { name: "System", exact: true }).click({ timeout: 5000 });
    const picker = page.getByRole("button", { name: "Import project", exact: true });
    const retry = page.getByRole("button", { name: "Refresh diagnostics", exact: true });
    await expect(retry).toBeEnabled({ timeout: 3000 });
    await expect(picker).toBeDisabled();
    await expect(page.getByRole("button", { name: /^New experiment/ })).toBeEnabled();
    await retry.click();
    await expect(picker).toBeEnabled();
    expect(requests).toBe(2);
  });
}

test("opens the workspace picker only after guest diagnostics recover on the landing page", async ({ page }) => {
  await page.clock.install();
  let checks = 0;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/diagnostics", async route => {
    if (++checks === 1) {
      await route.fulfill({ status: 503, headers: { "Retry-After": "30" }, body: "Private service details" });
      return;
    }
    await pending;
    await route.continue();
  });
  const picker = page.getByRole("button", { name: "Import project", exact: true });
  const retry = page.getByRole("button", { name: "Refresh diagnostics", exact: true });
  try {
    await page.goto("/");
    await expect(picker).toBeDisabled({ timeout: 3000 });
    await expect(retry).toBeDisabled();
    await expect(page.getByText(/Service temporarily unavailable/)).toBeVisible();
    await expect(page.getByText("Private service details")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Load example", exact: true })).toBeEnabled();
    await page.clock.fastForward(31_000);
    await expect(retry).toBeEnabled();
    expect(checks).toBe(1);
    const requested = page.waitForRequest("**/api/v1/diagnostics");
    await retry.press("Enter");
    await requested;
    await expect(retry).toBeDisabled();
    await expect(picker).toBeDisabled();
  } finally {
    release();
  }
  await expect(retry).toHaveCount(0);
  await expect(picker).toBeEnabled();
  const choosing = page.waitForEvent("filechooser");
  await picker.click();
  expect(await (await choosing).element().getAttribute("aria-label")).toBe("Import workspace file");
  expect(checks).toBe(2);
});

test("retries guest diagnostics after Retry-After without reloading the edited wizard", async ({ page }) => {
  await page.clock.install();
  let checks = 0;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/diagnostics", async route => {
    checks++;
    if (checks === 1) {
      await route.fulfill({
        status: 429,
        headers: { "Retry-After": "60" },
        json: { error_code: "rate_limited", detail: "Private server details" }
      });
    } else {
      await pending;
      await route.continue();
    }
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await page.locator("#project-project_name").fill("Edited during throttling");
  const retry = page.getByRole("button", { name: "Refresh diagnostics", exact: true });
  const run = page.getByRole("button", { name: "Run analysis", exact: true });
  try {
    await expect(retry).toBeDisabled({ timeout: 3000 });
    await expect(page.getByText(/Too many requests/)).toBeVisible();
    await expect(page.getByText("Private server details")).toHaveCount(0);
    const next = page.getByRole("button", { name: "Next", exact: true });
    for (let step = 0; step < 5; step++) await next.click();
    await expect(run).toBeDisabled();
    await expect(retry).toBeDisabled();
    await page.clock.fastForward(61_000);
    await expect(retry).toBeEnabled();
    expect(checks).toBe(1);
    const request = page.waitForRequest("**/api/v1/diagnostics");
    await retry.click();
    await request;
    await expect(retry).toBeDisabled();
    await expect(run).toBeDisabled();
  } finally {
    release();
  }
  await expect(run).toBeEnabled();
  await expect(retry).toHaveCount(0);
  await expect(page.getByText("Edited during throttling", { exact: false }).first()).toBeVisible();
  expect(checks).toBe(2);
  const analysis = page.waitForResponse("**/api/v1/analyze");
  await run.click();
  expect((await analysis).ok()).toBe(true);
});

test("keeps audit rows and CSV downloads in the API session that requested them", async ({ page }) => {
  const downloads: string[] = [];
  const requests: Array<[string | undefined, string | null]> = [];
  page.on("download", file => downloads.push(file.suggestedFilename()));
  await page.route(/\/api\/v1\/audit(?:\?|$)/, async route => {
    const request = route.request();
    const auth = request.headers().authorization;
    const projectId = new URL(request.url()).searchParams.get("project_id");
    requests.push([auth, projectId]);
    const actor = auth ? "new-session-actor" : projectId ? "filtered-actor" : "initial-actor";
    await route.fulfill({ json: {
      entries: [{ id: 1, action: "project.update", ts: "2026-03-07T12:00:00Z", project_id: projectId, actor }],
      total: 1
    } });
  });
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/audit/export?*", async route => {
    await pending;
    await route.fulfill({
      contentType: "text/csv",
      headers: { "Content-Disposition": 'attachment; filename="previous.csv"' },
      body: "ts,action,project_id,project_name,actor,key_id,request_id,payload_diff,ip_address\n" +
        "2026-03-07T12:00:00Z,project.update,p-1,Checkout,initial-actor,,,,\n"
    });
  }, { times: 1 });

  await page.goto("/?admin=1");
  const sidebar = page.getByRole("complementary");
  await sidebar.getByRole("button", { name: "System", exact: true }).click();
  await expect(sidebar.getByText("initial-actor")).toBeVisible();
  const filter = sidebar.locator("#audit-project-filter");
  const [projectId] = await filter.selectOption({ index: 1 });
  await expect(sidebar.getByText("filtered-actor")).toBeVisible();
  const download = sidebar.getByRole("button", { name: "Export audit CSV" });
  const started = page.waitForRequest("**/api/v1/audit/export?*");
  const previous = page.waitForResponse("**/api/v1/audit/export?*");
  await download.click();
  expect(new URL((await started).url()).searchParams.get("project_id")).toBe(projectId);
  try {
    await sidebar.locator("#api-session-token").fill("synthetic-replacement");
    await sidebar.getByRole("button", { name: "Save token", exact: true }).click();
    await expect(sidebar.getByText("new-session-actor")).toBeVisible();
    await expect(sidebar.getByText("filtered-actor")).toHaveCount(0);
    await expect(filter).toHaveValue("");
    expect(requests.at(-1)).toEqual(["Bearer synthetic-replacement", null]);
  } finally {
    release();
    await (await previous).finished();
  }

  const current = page.waitForEvent("download");
  await download.click();
  const file = await current;
  expect(file.suggestedFilename()).toBe("audit-log.csv");
  expect(readFileSync(await file.path(), "utf8")).toMatch(/^ts,action,project_id,/);
  await sidebar.getByRole("button", { name: "Clear token", exact: true }).click();
  await expect(sidebar.getByText("initial-actor")).toBeVisible();
  expect(requests.at(-1)).toEqual([undefined, null]);
  expect(downloads).toEqual(["audit-log.csv"]);
});

test("keeps audit retries manual and long audit entries readable across languages", async ({ page }, testInfo) => {
  await page.clock.install();
  await page.setViewportSize({ width: 360, height: 800 });
  let reads = 0;
  const actor = "integration-" + "a".repeat(48);
  const project = "Project-" + "p".repeat(48);
  await page.route("**/api/v1/audit", async route => {
    if (++reads === 1) {
      return route.fulfill({ status: 429, headers: { "Retry-After": "60" }, json: { error_code: "rate_limited" } });
    }
    if (reads === 2) return route.fulfill({ json: { entries: [], total: 3 } });
    return route.fulfill({ json: {
      entries: [{ id: 1, ts: "2026-03-07T12:00:00Z", action: "project.update", project_name: project, actor }],
      total: 20345
    } });
  });
  await page.goto("/?admin=1");
  const sidebar = page.getByRole("complementary");
  const system = sidebar.getByRole("button", { name: "System", exact: true });
  const card = sidebar.locator(".card").filter({ has: page.locator("#audit-project-filter") });
  const language = page.getByRole("banner").getByRole("combobox");
  await system.click();
  await expect(card).toContainText("Too many requests. Try again at");
  await sidebar.getByRole("button", { name: "Projects", exact: true }).click();
  await system.click();
  await language.selectOption("ru");
  const refresh = card.getByRole("button", { name: "Обновить журнал" });
  await expect(refresh).toBeDisabled();
  await expect(card).toContainText("Повторите попытку в");
  await page.clock.fastForward(61_000);
  await expect(refresh).toBeEnabled();
  expect(reads).toBe(1);
  await refresh.click();
  await expect(card).toContainText("Журнал аудита недоступен.");
  await expect(card).not.toContainText("Повторите попытку в");
  await expect(card.getByRole("table")).toHaveCount(0);
  await refresh.click();
  await expect(card).toContainText("20\u00a0345");
  for (const lang of ["ru", "de", "fr", "es", "zh", "ar", "en"]) {
    const { sidebarPanel: { auditLog } } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await language.selectOption(lang);
    await expect(card.getByRole("columnheader", { name: auditLog.columns.actor })).toBeVisible();
    await expect(card.getByRole("button", { name: auditLog.export })).toBeEnabled();
    await expect(card.getByText(actor, { exact: true })).toBeVisible();
    await expect(card.getByText(project, { exact: true })).toBeVisible();
    const actorCell = card.getByRole("cell", { name: actor, exact: true });
    await expect(actorCell).toHaveCount(1);
    for (const width of [360, 320, 820, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      const outside = await card.evaluate(async node => {
        await document.fonts.ready;
        return [...node.querySelectorAll("th, td, button, select")].filter(element => {
          const rect = element.getBoundingClientRect();
          return rect.left < -1 || rect.right > document.documentElement.clientWidth + 1 ||
            element.scrollWidth > element.clientWidth + 1;
        }).map(element => element.tagName);
      });
      expect.soft(outside, `${lang} at ${width}px`).toEqual([]);
      await actorCell.evaluate(cell => cell.scrollIntoView({ block: "center", behavior: "instant" }));
      await expect(actorCell).toBeInViewport({ ratio: 1 });
      if ((lang === "ru" || lang === "ar") && width !== 320) {
        await page.setViewportSize({ width, height: 1050 });
        await card.evaluate(node => node.scrollIntoView({ block: "center", behavior: "instant" }));
        await card.screenshot({ path: testInfo.outputPath(`audit-${lang}-${width}.png`) });
      }
    }
  }
  expect(reads).toBe(3);
});

test("updates saved token access through a downgrade, throttling and manual recovery", async ({ page }) => {
  await page.clock.install();
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  const sidebar = page.locator("aside");
  const refresh = sidebar.getByRole("button", { name: "Refresh diagnostics", exact: true });
  const picker = sidebar.getByRole("button", { name: "Import workspace JSON", exact: true });
  await expect(picker).toBeEnabled();
  let checks = 0;
  await page.route("**/api/v1/diagnostics", async route => {
    const check = ++checks;
    if (check === 3) {
      await route.fulfill({ status: 429, headers: { "Retry-After": "30" }, body: "Throttled" });
      return;
    }
    const response = await route.fetch();
    const data = await response.json();
    data.auth = { ...data.auth, enabled: true, mode: "token", session_can_write: check !== 2 };
    await route.fulfill({ response, json: data });
  });
  await page.locator("#api-session-token").fill("synthetic-session");
  await sidebar.getByRole("button", { name: "Save token", exact: true }).click();
  const writer = /Write-capable backend access/;
  await expect(sidebar.getByText(writer)).toBeVisible();
  await expect(page.locator('[data-type="info"]').filter({ hasText: writer })).toBeVisible();
  await refresh.click();
  await expect(sidebar.getByText(/remains read-only/)).toBeVisible();
  await expect(page.getByText(writer)).toHaveCount(0);
  await expect(picker).toBeDisabled();
  await refresh.click();
  await expect(sidebar.getByText(/access is still not confirmed/)).toBeVisible();
  await expect(page.getByText(/Token accepted/)).toHaveCount(0);
  await expect(picker).toBeDisabled();
  await expect(refresh).toBeDisabled();
  const language = page.getByRole("banner").getByRole("combobox");
  for (const lang of ["ru", "de", "es", "fr", "zh", "ar", "en"]) {
    const { sidebarPanel } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await language.selectOption(lang);
    await expect(sidebar.getByText(sidebarPanel.apiSessionToken.unconfirmed, { exact: true })).toBeVisible();
    await expect(sidebar.getByRole("button", { name: sidebarPanel.diagnostics.refresh, exact: true })).toBeDisabled();
  }
  await page.clock.fastForward(31_000);
  await expect(refresh).toBeEnabled();
  expect(checks).toBe(3);
  await refresh.click();
  await expect(sidebar.getByText(writer)).toBeVisible();
  await expect(picker).toBeEnabled();
  expect(checks).toBe(4);
});

test("respects independent retry deadlines for health and diagnostics in System", async ({ page }) => {
  await page.clock.install();
  const calls = { health: 0, diagnostics: 0 };
  await page.route("**/health", async route => {
    if (++calls.health > 1) return route.continue();
    await route.fulfill({ status: 503, headers: { "Retry-After": "60" }, body: "Maintenance" });
  });
  await page.route("**/api/v1/diagnostics", async route => {
    if (++calls.diagnostics > 1) return route.continue();
    await route.fulfill({ status: 429, headers: { "Retry-After": "30" }, body: "Throttled" });
  });
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  const health = page.getByRole("button", { name: "Refresh backend status", exact: true });
  const diagnostics = page.getByRole("button", { name: "Refresh diagnostics", exact: true });
  await expect(health).toBeDisabled({ timeout: 3000 });
  await expect(diagnostics).toBeDisabled();
  await expect(page.getByText(/Service temporarily unavailable/)).toBeVisible();
  await expect(page.getByText(/Too many requests/)).toBeVisible();
  await page.clock.fastForward(31_000);
  await expect(health).toBeDisabled();
  await expect(diagnostics).toBeEnabled();
  expect(calls).toEqual({ health: 1, diagnostics: 1 });
  await diagnostics.click();
  await expect(page.getByText(/Too many requests/)).toHaveCount(0);
  await expect(health).toBeDisabled();
  await page.clock.fastForward(30_000);
  await expect(health).toBeEnabled();
  expect(calls).toEqual({ health: 1, diagnostics: 2 });
  await health.click();
  await expect(page.getByText(/Service temporarily unavailable/)).toHaveCount(0);
  expect(calls).toEqual({ health: 2, diagnostics: 2 });
});

test("keeps a failed switch to local from reactivating the previous remote key", async ({ page }) => {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  const provider = page.locator("#llm-provider-select");
  await provider.selectOption("openai");
  await page.locator("#llm-provider-token").fill("synthetic-provider-key");
  await page.evaluate(() => {
    const removeItem = Storage.prototype.removeItem;
    Storage.prototype.removeItem = function (key) {
      if (key === "ab_llm_token") {
        Storage.prototype.removeItem = removeItem;
        throw new DOMException("Storage denied", "SecurityError");
      }
      removeItem.call(this, key);
    };
  });
  await provider.selectOption("local");
  await expect(page.getByRole("alert").filter({ hasText: "Could not update the provider" })).toBeVisible();
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  const next = page.getByRole("button", { name: "Next", exact: true });
  for (let step = 0; step < 5; step++) await next.click();
  // Never forward the synthetic credential, even if the regression returns.
  await page.route("**/api/v1/analyze", route => route.request().headers()["x-ab-llm-token"]
    ? route.abort() : route.continue());
  const request = page.waitForRequest("**/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const headers = (await request).headers();
  expect(headers["x-ab-llm-token"]).toBeUndefined();
  expect(headers["x-ab-llm-provider"]).toBeUndefined();
  await expect(page.getByRole("button", { name: /Multiple testing/ })).toBeVisible();
  await page.getByRole("button", { name: "Use local instead" }).click();
  expect(await page.evaluate(() => sessionStorage.getItem("ab_llm_token"))).toBeNull();
});

test("does not carry a key from one remote provider to another", async ({ page }) => {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  const provider = page.locator("#llm-provider-select");
  const key = page.locator("#llm-provider-token");
  await provider.selectOption("openai");
  await key.fill("synthetic-provider-key");
  expect(await page.evaluate(() => sessionStorage.getItem("ab_llm_token"))).toBe("synthetic-provider-key");
  await provider.selectOption("anthropic");
  await expect(key).toHaveValue("", { timeout: 3000 });
  expect(await page.evaluate(() => sessionStorage.getItem("ab_llm_token"))).toBeNull();
  await expect(page.getByText(/Token required/)).toBeVisible();
  await page.getByRole("button", { name: "Use local instead" }).click();
  await expect(key).toBeDisabled();
});

test("keeps System usable when session settings become read-only", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  await page.evaluate(() => {
    const write = Storage.prototype.setItem;
    Storage.prototype.setItem = function (name, value) {
      if (this === sessionStorage && name !== "ab-test:admin") {
        throw new DOMException("Blocked private value", "SecurityError");
      }
      write.call(this, name, value);
    };
  });
  const provider = page.locator("#llm-provider-select");
  await provider.selectOption("openai");
  await expect(page.getByRole("alert").filter({ hasText: "Could not update the provider" })).toBeVisible({ timeout: 3000 });
  await expect(provider).toHaveValue("local");
  const api = page.locator("#api-session-token");
  await api.fill("synthetic-token");
  await page.getByRole("button", { name: "Save token", exact: true }).click();
  await expect(page.getByText(/Could not update the API token/)).toBeVisible();
  await expect(api).toHaveValue("synthetic-token");
  await expect(page.getByText("No token stored", { exact: true })).toBeVisible();
  await expect(page.getByText(/Blocked private value/)).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("leaves operator mode when local storage is temporarily blocked", async ({ page }) => {
  await page.goto("/?admin=1");
  await expect(page.getByRole("complementary")).toBeVisible();
  await page.addInitScript(() => {
    if (location.search === "?admin=0") {
      Object.defineProperty(window, "localStorage", {
        get() { throw new DOMException("Storage blocked", "SecurityError"); }
      });
    }
  });
  await page.goto("/?admin=0");
  await expect(page.getByRole("banner")).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("ab-test:admin"))).toBeNull();
  await page.goto("/");
  await expect(page.getByRole("banner")).toBeVisible();
  await expect(page.getByRole("complementary")).toHaveCount(0);
});

test("can cancel a pending locale by reselecting the active language", async ({ page }) => {
  await page.goto("/");
  const language = page.getByRole("banner").getByRole("combobox");
  const request = page.waitForRequest("**/locales/ar.json");
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/locales/ar.json", async route => {
    await pending;
    await route.continue();
  });
  try {
    await language.selectOption("ar");
    await request;
    await expect(language).toHaveValue("ar", { timeout: 3000 });
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    expect(await page.evaluate(() => localStorage.getItem("ab-test:language"))).toBe("en");
    await language.selectOption("en");
    const loaded = page.waitForResponse("**/locales/ar.json");
    release();
    await (await loaded).finished();
    await expect(language).toHaveValue("en");
    await page.reload();
    await expect(language).toHaveValue("en");
  } finally {
    release();
  }
});
