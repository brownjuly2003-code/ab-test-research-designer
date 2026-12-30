// Webhook manager CRUD (audit G-09 follow-up). Keys/webhooks are admin-only at
// the middleware level — with no AB_ADMIN_TOKEN configured the backend rejects
// every credential, and configuring one flips auth on for the whole instance,
// which would break the anonymous smoke flows. run_frontend_e2e.py therefore
// starts a second, admin-token-enabled backend and points this spec at it via
// AB_E2E_ADMIN_BASE_URL / AB_E2E_ADMIN_TOKEN.

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { expect, test, type Page } from "@playwright/test";

const adminBaseUrl = process.env.AB_E2E_ADMIN_BASE_URL;
const adminToken = process.env.AB_E2E_ADMIN_TOKEN ?? "";

test.use({ baseURL: adminBaseUrl });
test.skip(!adminBaseUrl, "admin backend not provisioned (run via scripts/run_frontend_e2e.py)");

async function openApiKeys(page: Page) {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  await page.locator("#api-admin-token").fill(adminToken);
  await page.getByRole("button", { name: "Save admin token" }).click();
  await expect(page.getByRole("button", { name: "Create new", exact: true })).toBeVisible();
}

test("keeps an unconfirmed admin token editable across languages until a successful retry", async ({ page }) => {
  let requests = 0;
  await page.route("**/api/v1/keys", async route => {
    if (++requests === 1) return route.fulfill({ json: { keys: [], total: 1 } });
    await route.continue();
  });
  await page.goto("/?admin=1");
  const sidebar = page.getByRole("complementary");
  await sidebar.getByRole("button", { name: "System", exact: true }).click();
  const input = sidebar.locator("#api-admin-token");
  const save = sidebar.getByRole("button", { name: "Save admin token", exact: true });
  await input.fill(adminToken);
  await save.click();
  await expect(sidebar.getByText("Admin token verification failed.", { exact: true })).toBeVisible();

  const language = page.getByRole("banner").getByRole("combobox");
  for (const lang of ["ru", "de", "es", "fr", "zh", "ar", "en"]) {
    const { sidebarPanel } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await language.selectOption(lang);
    await expect(sidebar.getByText(sidebarPanel.status.adminTokenVerificationFailed, { exact: true })).toBeVisible();
  }
  expect(requests).toBe(1);
  expect(await page.evaluate(() => sessionStorage.getItem("ab-test-research-designer:admin-token:v1") === null)).toBe(true);
  await expect(input).toBeEditable();
  await save.click();
  await expect(sidebar.getByRole("button", { name: "Create new", exact: true })).toBeVisible();
  await sidebar.getByRole("button", { name: "System", exact: true }).click();
  await expect(sidebar.getByText(/Admin token accepted for API key management/)).toBeVisible();
  await expect(input).toHaveValue("");
});

test("waits for a manual admin token retry across languages after HTTP 429", async ({ page }) => {
  await page.clock.install();
  let requests = 0;
  await page.route("**/api/v1/keys", async route => {
    if (++requests === 1) {
      return route.fulfill({
        status: 429, headers: { "Retry-After": "60" },
        json: { error_code: "auth_rate_limited", detail: "Too many unauthorized requests" }
      });
    }
    await route.continue();
  });
  await page.goto("/?admin=1");
  const sidebar = page.getByRole("complementary");
  await sidebar.getByRole("button", { name: "System", exact: true }).click();
  const input = sidebar.locator("#api-admin-token");
  const save = sidebar.getByRole("button", { name: "Save admin token", exact: true });
  await input.fill("pending-test-token");
  await save.click();
  await expect(sidebar.getByRole("status").filter({ hasText: "Too many requests. Try again at" })).toBeVisible();
  await expect(save).toBeDisabled();
  await input.fill(adminToken);
  const language = page.getByRole("banner").getByRole("combobox");
  await language.selectOption("ru");
  await expect(sidebar.getByRole("status").filter({ hasText: "Слишком много запросов. Повторите попытку в" })).toBeVisible();
  await language.selectOption("en");
  await expect(save).toBeDisabled();
  await page.clock.fastForward(61_000);
  await expect(save).toBeEnabled();
  await expect(sidebar.getByText(/Try again at/)).toHaveCount(0);
  expect(requests).toBe(1);
  await save.click();
  await expect(page.getByTestId("webhook-manager")).toBeVisible();
});

test("hides the previous session's one-time key when admin verification finishes on the open tab", async ({ page }) => {
  await page.addInitScript(() => {
    sessionStorage.setItem("ab-test-research-designer:admin-token:v1", "previous-test-token");
  });
  const key = { id: "previous-key", name: "Previous session", scope: "read", created_at: "2026-12-01T00:00:00Z" };
  let created = false;
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  let currentReads = 0;
  await page.route("**/api/v1/keys", async route => {
    const request = route.request();
    if (request.headers().authorization !== "Bearer previous-test-token") {
      if (++currentReads === 1) await hold;
      return route.continue();
    }
    if (request.method() === "POST") {
      created = true;
      return route.fulfill({ json: { ...key, plaintext_key: "temporary-test-value" } });
    }
    return route.fulfill({ json: { keys: created ? [key] : [] } });
  });

  try {
    await page.goto("/?admin=1");
    const sidebar = page.getByRole("complementary");
    await sidebar.getByRole("button", { name: "System", exact: true }).click();
    await sidebar.locator("#api-admin-token").fill(adminToken);
    const checking = page.waitForRequest("**/api/v1/keys");
    await sidebar.getByRole("button", { name: "Save admin token", exact: true }).click();
    await checking;
    await sidebar.getByRole("button", { name: "API keys", exact: true }).click();
    await sidebar.getByRole("button", { name: "Create new", exact: true }).click();
    await page.locator("#api-key-name").fill(key.name);
    await page.getByRole("button", { name: "Create key", exact: true }).click();
    const copy = sidebar.getByRole("button", { name: "Copy key", exact: true });
    await expect(copy).toBeVisible();
    await expect(sidebar.getByText("temporary-test-value", { exact: true })).toBeVisible();
    release();
    await expect(copy).toHaveCount(0);
    await expect(sidebar.getByText("temporary-test-value", { exact: true })).toHaveCount(0);
    await expect(sidebar.getByRole("heading", { name: key.name })).toHaveCount(0);
    await expect.poll(() => currentReads).toBe(2);
    await expect(sidebar.getByRole("button", { name: "Create new", exact: true })).toBeVisible();
  } finally {
    release();
  }
});

test("creates and deletes a webhook subscription through the manager", async ({ page }) => {
  await page.goto("/?admin=1", { waitUntil: "networkidle" });

  // The API keys tab (webhook manager host) appears once the admin session
  // token is stored and verified against /api/v1/keys.
  await page.getByRole("button", { name: "System", exact: true }).click();
  await page.locator("#api-admin-token").fill(adminToken);
  await page.getByRole("button", { name: "Save admin token" }).click();

  const manager = page.getByTestId("webhook-manager");
  await expect(manager).toBeVisible();

  await page.getByRole("button", { name: "Create webhook" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.locator("#webhook-name").fill("E2E scenario hook");
  await page.locator("#webhook-target-url").fill("https://example.com/e2e-hook");
  await page.locator("#webhook-secret").fill("e2e-webhook-secret");
  const filter = page.locator("#webhook-event-filter");
  const save = page.getByRole("button", { name: "Save webhook" });
  await filter.fill("، ，");
  await expect(save).toBeDisabled();
  await expect(filter).toHaveAccessibleDescription(/leave the filter blank/);
  await filter.fill("api_key_created، project.archive， api_key_revoked");
  await save.click();

  await expect(page.getByText("Webhook subscription created.").first()).toBeVisible();
  const row = page.getByTestId("webhook-subscription-row").filter({ hasText: "E2E scenario hook" });
  await expect(row).toBeVisible();
  await expect(row.getByText("https://example.com/e2e-hook")).toBeVisible();
  await expect(row).toContainText("api_key_created, project.archive, api_key_revoked");

  await row.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("Webhook subscription deleted.").first()).toBeVisible();
  await expect(
    manager.getByTestId("webhook-subscription-row").filter({ hasText: "E2E scenario hook" })
  ).toHaveCount(0);
});

test("webhook creation on mobile keeps the close button and signing secret usable", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 640 });
  await openApiKeys(page);
  const create = page.getByRole("button", { name: "Create webhook", exact: true });
  await create.click();
  const dialog = page.getByRole("dialog", { name: "Create webhook" });
  const close = dialog.getByRole("button", { name: "Close", exact: true });
  await expect(close).toBeFocused();
  await close.click({ timeout: 5_000 });
  await expect(create).toBeFocused();
  await create.click();
  const secret = dialog.locator("#webhook-secret");
  await expect(secret).toHaveAttribute("type", "password");
  await secret.fill("synthetic-only");
  await page.keyboard.press("Escape");
  await expect(create).toBeFocused();
  await create.click();
  await expect(secret).toHaveValue("");
});

test("reconciles webhook changes after lost confirmations without duplicating writes", async ({ page }) => {
  const name = `E2E delivery ${crypto.randomUUID()}`;
  const headers = { Authorization: `Bearer ${adminToken}` };
  const writes: string[] = [];
  let savedId: string | undefined;
  let rejectRefresh = false;
  await page.route("**/api/v1/webhooks", async route => {
    if (route.request().method() === "POST") {
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      savedId = (await response.json()).id;
      writes.push("POST");
      rejectRefresh = true;
      return route.fulfill({ status: 502, json: { detail: "upstream error" } });
    }
    if (rejectRefresh) {
      rejectRefresh = false;
      return route.fulfill({ json: { subscriptions: [], total: 1 } });
    }
    await route.continue();
  });
  await page.route("**/api/v1/webhooks/*", async route => {
    if (route.request().method() !== "DELETE") return route.continue();
    expect(new URL(route.request().url()).pathname).toBe(`/api/v1/webhooks/${savedId}`);
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    writes.push("DELETE");
    savedId = undefined;
    await route.fulfill({ json: { id: "unrelated-id", deleted: true } });
  });
  try {
    await openApiKeys(page);
    const manager = page.getByTestId("webhook-manager");
    const create = manager.getByRole("button", { name: "Create webhook", exact: true });
    const refresh = manager.getByRole("button", { name: "Refresh webhook list", exact: true });
    const row = manager.getByTestId("webhook-subscription-row").filter({ hasText: name });
    await create.click();
    await page.locator("#webhook-name").fill(name);
    await page.locator("#webhook-target-url").fill("https://example.invalid/unused");
    await page.locator("#webhook-secret").fill("synthetic-only");
    await page.locator("#webhook-event-filter").fill("synthetic.lifecycle.only");
    await page.getByRole("button", { name: "Save webhook" }).click();
    await expect(manager.getByRole("alert")).toContainText("Check the webhook list before trying again.", { timeout: 5_000 });
    await expect(create).toBeDisabled();
    await refresh.click();
    await expect(manager).toContainText("Webhook subscriptions unavailable.");
    await expect(manager).not.toContainText("No webhook subscriptions yet.");
    await expect(create).toBeDisabled();
    await refresh.click();
    await expect(create).toBeEnabled();
    await expect(row).toHaveCount(1);
    const remove = row.getByRole("button", { name: "Delete", exact: true });
    await remove.click();
    await expect(manager.getByRole("alert")).toContainText("Check the webhook list before trying again.");
    await expect(remove).toBeDisabled();
    await refresh.click();
    await expect(row).toHaveCount(0);
    await expect(manager.getByRole("alert")).toHaveCount(0);
    expect(writes).toEqual(["POST", "DELETE"]);
  } finally {
    if (savedId) await page.request.delete(`/api/v1/webhooks/${savedId}`, { headers });
  }
});

test("delivery history follows the selected webhook on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  const headers = { Authorization: `Bearer ${adminToken}` };
  const create = async (name: string) => {
    const response = await page.request.post("/api/v1/webhooks", {
      headers,
      data: {
        name, target_url: "https://example.invalid/unused", secret: "e2e-history-test-value",
        format: "generic", scope: "global", event_filter: ["synthetic.history.only"]
      }
    });
    expect(response.ok()).toBe(true);
    return (await response.json()).id as string;
  };
  const first = await create("Partner alerts");
  const second = await create("Billing alerts");
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const path = `/api/v1/webhooks/${first}/deliveries`;
  await page.route(`**${path}`, async route => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    await pending;
    await route.fulfill({ response, json: {
      deliveries: [{ id: "earlier-delivery", subscription_id: first, event_id: 1, status: "delivered", attempt_count: 1 }],
      total: 1
    } });
  });
  try {
    await openApiKeys(page);
    const history = (name: string) => page.getByTestId("webhook-subscription-row")
      .filter({ hasText: name }).getByRole("button", { name: "Deliveries", exact: true });
    await history("Partner alerts").click();
    const drawer = page.getByRole("dialog");
    const close = drawer.getByRole("button", { name: "Close", exact: true });
    await expect(drawer).toContainText("Loading deliveries...");
    await close.click({ timeout: 5_000 });
    await expect(history("Partner alerts")).toBeFocused();
    await history("Billing alerts").click();
    await expect(drawer).toContainText("No deliveries recorded yet.");
    await expect(close).toBeFocused();
    const delivered = page.waitForResponse(response => response.url().endsWith(path));
    release();
    await (await delivered).finished();
    await page.evaluate(() => new Promise<void>(resolve => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    }));
    await expect(drawer).toContainText("Deliveries: Billing alerts");
    await expect(drawer).toContainText("No deliveries recorded yet.");
    await expect(drawer).not.toContainText("earlier-delivery");
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(history("Billing alerts")).toBeFocused();
  } finally {
    release();
    for (const id of [first, second]) {
      await page.request.delete(`/api/v1/webhooks/${id}`, { headers });
    }
  }
});

for (const theme of ["Light", "Dark"]) {
  test(`keeps delivery statuses readable in the ${theme.toLowerCase()} theme`, async ({ page }) => {
    const subscription = {
      id: "drawer", name: "Destination-" + "s".repeat(72), target_url: "https://example.invalid/",
      scope: "global", format: "generic", created_at: "2026-04-21T08:00:00Z", updated_at: "2026-04-21T08:00:00Z"
    };
    const statuses = ["delivered", "failed", "retrying", "pending"];
    const deliveries = statuses.map((status, index) => ({
      id: crypto.randomUUID(), subscription_id: subscription.id, event_id: index + 1,
      status, attempt_count: status === "pending" ? 0 : 1,
      error_message: status === "failed" ? "x".repeat(120) : null
    }));
    await page.route("**/api/v1/webhooks", route => route.fulfill({ json: { subscriptions: [subscription], total: 1 } }));
    await page.route("**/api/v1/webhooks/drawer/deliveries", route =>
      route.fulfill({ json: { deliveries, total: deliveries.length } }));
    await page.emulateMedia({ reducedMotion: "reduce" });
    await openApiKeys(page);
    await page.getByRole("button", { name: `${theme} theme` }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.toLowerCase());
    await page.getByRole("button", { name: "Deliveries", exact: true }).click();
    const drawer = page.getByRole("dialog");
    const badges = drawer.locator(".pill");
    await expect(badges).toHaveCount(statuses.length);
    await expect(drawer).toContainText(subscription.name);
    await expect(drawer).toContainText(deliveries[0].id);
    await expect(drawer).toContainText("x".repeat(120));
    await page.evaluate(() => document.fonts.ready);
    const backgrounds = await badges.evaluateAll(items => items.map(item => getComputedStyle(item).backgroundColor));
    expect.soft(new Set(backgrounds).size, "each status has a distinct background").toBe(statuses.length);
    const require = createRequire(import.meta.url);
    await page.evaluate(readFileSync(require.resolve("axe-core/axe.min.js"), "utf8"));
    const contrast = await drawer.evaluate(async element => {
      const { axe } = window as Window & { axe?: typeof import("axe-core") };
      if (!axe) throw new Error("axe-core failed to initialize in the delivery panel");
      const result = await axe.run(element, { runOnly: ["color-contrast"] });
      return result.violations.flatMap(rule => rule.nodes.map(node => node.failureSummary));
    });
    expect.soft(contrast).toEqual([]);

    for (const lang of ["en", "ru", "de", "es", "fr", "zh", "ar"]) {
      const { webhooks } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
      await page.getByRole("banner").getByRole("combobox").selectOption(lang);
      await expect(drawer.getByRole("button", { name: webhooks.actions.close })).toBeVisible();
      await expect(badges).toHaveText(statuses.map(status => webhooks.drawer.status[status]));
      for (const width of [1440, 320]) {
        await page.setViewportSize({ width, height: 800 });
        const wrapped = await drawer.locator("button, .pill").evaluateAll(items => items.filter(item => {
          const text = document.createRange();
          text.selectNodeContents(item);
          return new Set(Array.from(text.getClientRects(), rect => rect.top)).size > 1;
        }).map(item => item.textContent));
        expect.soft(wrapped, `${lang} at ${width}px`).toEqual([]);
        const layout = await drawer.evaluate(el => {
          const { left, right } = el.getBoundingClientRect();
          return { fits: el.scrollWidth <= el.clientWidth, left, right };
        });
        expect.soft(layout.fits, `${lang} at ${width}px`).toBe(true);
        expect.soft(lang === "ar" ? layout.left : width - layout.right, lang).toBe(0);
      }
    }
  });
}

test("reports the webhook test outcome without resending when the language changes", async ({ page }) => {
  // The subscription exists only in the browser. Never contact an external receiver.
  const failedAt = "2026-04-21T09:15:00.123456+00:00";
  const deliveredAt = "2026-04-21T10:25:00.456789+00:00";
  const lastErrorAt = "2026-04-21T11:35:00.789123+00:00";
  const receiverError = `Rejected delivery: ${"a".repeat(96)}`;
  const subscription = {
    id: "synthetic-test", name: "Test destination", target_url: `https://example.invalid/${"x".repeat(80)}`,
    format: "generic", scope: "global", enabled: true, event_filter: [],
    created_at: "2026-04-21T08:00:00Z", updated_at: "2026-04-21T08:00:00Z"
  };
  await page.route("**/api/v1/webhooks", route => route.fulfill({ json: { subscriptions: [subscription], total: 1 } }));
  const requests: string[] = [];
  await page.route("**/api/v1/webhooks/*/test", async route => {
    const request = route.request();
    requests.push(`${request.method()} ${new URL(request.url()).pathname}`);
    if (requests.length === 1) {
      return route.fulfill({
        status: 200, json: { delivery_id: "failed-test", status: "failed", response_code: 502, last_attempt_at: failedAt }
      });
    }
    if (requests.length === 2) {
      return route.fulfill({
        json: { delivery_id: "success-test", status: "delivered", response_code: 204, last_attempt_at: deliveredAt }
      });
    }
    await route.fulfill({ status: 503, headers: { "Retry-After": "60" }, json: { detail: "internal error" } });
  });
  let historyReads = 0;
  await page.route("**/api/v1/webhooks/synthetic-test/deliveries", async route => {
    expect(route.request().method()).toBe("GET");
    if (++historyReads === 1) return route.fulfill({ json: { deliveries: [], total: 1 } });
    const delivery = {
      id: "latest-attempt", subscription_id: subscription.id, event_id: 7, status: "failed",
      attempt_count: 1, response_code: null, last_attempt_at: lastErrorAt, error_message: receiverError
    };
    if (historyReads === 2) {
      return route.fulfill({ json: { deliveries: [{ ...delivery, response_code: 204 }], total: 1 } });
    }
    await route.fulfill({ json: { deliveries: [delivery], total: 1 } });
  });
  await openApiKeys(page);
  const row = page.getByTestId("webhook-subscription-row").filter({ hasText: subscription.name });
  const send = row.getByRole("button", { name: "Test", exact: true });
  const result = row.getByRole("status");
  const language = page.getByRole("banner").getByRole("combobox");
  const [failureTime, successTime, lastErrorTime] = await page.evaluate(
    times => times.map(value => new Date(value).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" })),
    [failedAt, deliveredAt, lastErrorAt]
  );
  await send.click();
  await expect(result).toHaveText("Webhook test failed. HTTP 502");
  await expect(row).toContainText(`Last error: ${failureTime}`);
  await expect(row).toContainText("Last delivered: Never");
  await language.selectOption("ru");
  await expect(result).toHaveText("Тест вебхука завершился ошибкой. HTTP 502");
  await language.selectOption("en");
  await expect(result).toHaveText("Webhook test failed. HTTP 502");
  expect(requests).toEqual(["POST /api/v1/webhooks/synthetic-test/test"]);
  await send.click();
  await expect(result).toHaveText("Test event delivered. HTTP 204");
  await expect(row).toContainText(`Last delivered: ${successTime}`);
  await expect(row).toContainText(`Last error: ${failureTime}`);
  await send.click();
  await expect(result).toContainText("Check the delivery history before sending another test.");
  await expect(row).toContainText(`Last delivered: ${successTime}`);
  await expect(row).toContainText(`Last error: ${failureTime}`);
  await expect(result).not.toContainText("HTTP 204");
  await expect(result).not.toContainText("internal error");
  await expect(send).toBeDisabled();
  await page.setViewportSize({ width: 360, height: 640 });
  const fits = (element: HTMLElement) => element.scrollWidth <= element.clientWidth &&
    element.getBoundingClientRect().width <= window.innerWidth;
  expect.soft(await row.evaluate(fits), "long target URL fits the subscription").toBe(true);
  const history = row.getByRole("button", { name: "Deliveries", exact: true });
  await expect(history).toBeEnabled();
  await history.click();
  const drawer = page.getByRole("dialog", { name: "Deliveries: Test destination" });
  await expect(drawer.getByRole("alert")).toHaveText("Webhook delivery history unavailable.");
  await expect(drawer).not.toContainText("No deliveries recorded yet.");
  const retry = drawer.getByRole("button", { name: "Retry", exact: true });
  const inconsistent = page.waitForResponse(response => response.url().endsWith("/synthetic-test/deliveries"));
  await retry.click();
  await (await inconsistent).finished();
  await expect(retry).toBeEnabled({ timeout: 3_000 });
  await expect(row).toContainText(`Last error: ${failureTime}`);
  await expect(row).toContainText(`Last delivered: ${successTime}`);
  await retry.click();
  await expect(drawer).toContainText("latest-attempt");
  await expect(drawer).not.toContainText("Response code");
  await expect(drawer.getByRole("button", { name: "Close" })).toBeFocused();
  const panel = page.getByRole("dialog");
  await expect(panel).toContainText(receiverError);
  expect.soft(await panel.evaluate(fits), "the server error wraps inside the drawer").toBe(true);
  for (const [lang, failed] of Object.entries({
    ru: "Ошибка доставки", de: "Fehlgeschlagen", es: "Entrega fallida", fr: "Échec de l’envoi",
    zh: "投递失败", ar: "فشل التسليم", en: "Failed"
  })) {
    const { webhooks } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await language.selectOption(lang);
    await expect(panel.getByRole("button", { name: webhooks.actions.close, exact: true })).toBeVisible();
    expect.soft(await panel.locator(".pill").textContent(), lang).toBe(failed);
    await expect(panel).toContainText(receiverError);
    expect.soft(await panel.evaluate(fits), lang).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(history).toBeFocused();
  await expect(row).toContainText(`Last error: ${lastErrorTime}`);
  await expect(row).toContainText(`Last delivered: ${successTime}`);
  await expect(result).toContainText("Check the delivery history before sending another test.");
  await expect(send).toBeDisabled();
  expect(historyReads).toBe(3);
  expect(requests).toHaveLength(3);
});

test("keeps a created API key when the initial list arrives late", async ({ page }) => {
  const keyName = `E2E key ${crypto.randomUUID()}`;
  let releaseInitial!: () => void;
  let markInitialCaptured!: () => void;
  const holdInitial = new Promise<void>(resolve => { releaseInitial = resolve; });
  const initialCaptured = new Promise<void>(resolve => { markInitialCaptured = resolve; });
  let listCount = 0;
  await page.route("**/api/v1/keys", async route => {
    // The first GET validates the admin token. The second loads the manager.
    if (route.request().method() !== "GET" || ++listCount !== 2) {
      await route.continue();
      return;
    }
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    markInitialCaptured();
    await holdInitial;
    await route.fulfill({ response });
  });

  try {
    await openApiKeys(page);
    await initialCaptured;

    const keyRow = page.getByRole("heading", { name: keyName, exact: true });
    await page.getByRole("button", { name: "Create new", exact: true }).click();
    await page.locator("#api-key-name").fill(keyName);
    await page.getByRole("button", { name: "Create key", exact: true }).click();
    await expect(keyRow).toBeVisible();

    const delivered = page.waitForResponse(response =>
      response.request().method() === "GET" && response.url().endsWith("/api/v1/keys"));
    releaseInitial();
    await (await delivered).finished();
    await page.evaluate(() => new Promise<void>(resolve => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    }));
    await expect(keyRow).toBeVisible({ timeout: 5_000 });
  } finally {
    releaseInitial();
  }
});

async function checkUnconfirmedCreation(page: Page, status: 200 | 502) {
  await page.setViewportSize({ width: 360, height: 780 });
  const keyName = `Unconfirmed ${crypto.randomUUID()}`;
  let creates = 0;
  let slackChecks = 0;
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/api/v1/slack/status") slackChecks++;
  });
  await page.route("**/api/v1/keys", async route => {
    if (route.request().method() !== "POST") return route.continue();
    if (++creates > 1) return route.abort();
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    // The backend committed the change, but the browser never received the secret.
    await route.fulfill({ status, json: {} });
  });
  await openApiKeys(page);
  await page.getByRole("button", { name: "Create new", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("#api-key-name").fill(keyName);
  await dialog.getByRole("button", { name: "Create key", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("Could not confirm the change");
  await expect(dialog.getByRole("alert")).toBeInViewport({ ratio: 1 });
  await expect(dialog.locator("#api-key-name")).toHaveValue(keyName);
  await expect(dialog.getByRole("button", { name: "Create key", exact: true })).toBeDisabled();
  await dialog.locator("#api-key-name").press("Enter");
  await expect(page.getByRole("button", { name: "Copy key", exact: true })).toHaveCount(0);
  if (status === 502) {
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    const language = page.getByRole("banner").getByRole("combobox");
    const slackTile = page.getByTestId("slack-app-tile");
    for (const lang of ["ru", "de", "es", "fr", "zh", "ar", "en"]) {
      const { apiKeys, sidebarPanel } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
      await language.selectOption(lang);
      await expect(page.getByRole("alert").filter({ hasText: apiKeys.status.lostSecret })).toBeVisible();
      await expect(page.getByRole("button", { name: apiKeys.actions.refreshList, exact: true })).toBeEnabled();
      await expect(slackTile.getByRole("status")).toContainText(sidebarPanel.slackApp.statusUnavailable);
      await expect(slackTile).not.toContainText(sidebarPanel.slackApp.readyToInstall);
    }
    await page.getByRole("button", { name: "Create new", exact: true }).click();
    await expect(dialog.getByRole("button", { name: "Create key", exact: true })).toBeDisabled();
  }
  const refresh = dialog.getByRole("button", { name: "Refresh key list" });
  await expect(refresh).toBeInViewport({ ratio: 1 });
  await refresh.click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("heading", { name: keyName, exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy key", exact: true })).toHaveCount(0);
  expect(creates).toBe(1);
  expect(slackChecks).toBe(1);
}

test("recovers an unconfirmed creation from the server without submitting twice", async ({ page }) => {
  await checkUnconfirmedCreation(page, 200);
});

test("checks for an issued key after a gateway failure without resubmitting", async ({ page }) => {
  await checkUnconfirmedCreation(page, 502);
});

test("keeps a real revocation through a delayed list retry and deletes only the selected key", async ({ page }) => {
  const keyName = `Revocation ${crypto.randomUUID()}`;
  await page.clock.install();
  await openApiKeys(page);
  const create = page.getByRole("button", { name: "Create new", exact: true });
  await create.click();
  await page.locator("#api-key-name").fill(keyName);
  await page.getByRole("button", { name: "Create key", exact: true }).click();
  const heading = page.getByRole("heading", { name: keyName, exact: true });
  const row = page.locator("div:has(> ul.list)").filter({ has: heading });
  const copy = page.getByRole("button", { name: "Copy key", exact: true });
  await expect(row).toBeVisible();
  await expect(copy).toBeVisible();
  const keyId = await row.locator("ul.list code").first().innerText();
  await expect(page.locator("bdi").filter({ hasText: keyId })).toBeVisible();
  await expect(create).toBeFocused();

  const calls = { lists: 0, revokes: 0, deletes: 0 };
  await page.route("**/api/v1/keys**", async route => {
    const method = route.request().method();
    if (method === "POST") calls.revokes++;
    if (method === "DELETE") calls.deletes++;
    if (method === "GET" && ++calls.lists === 1) {
      return route.fulfill({ status: 503, headers: { "Retry-After": "60" }, json: { error_code: "busy" } });
    }
    await route.continue();
  });
  await row.getByRole("button", { name: "Revoke", exact: true }).click();
  await expect(row.getByText("Revoked", { exact: true })).toBeVisible();
  await expect(copy).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Plaintext key" })).toHaveCount(0);
  const language = page.getByRole("banner").getByRole("combobox");
  for (const lang of ["ru", "de", "es", "fr", "zh", "ar", "en"]) {
    const { apiKeys } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await language.selectOption(lang);
    await expect(page.getByText(apiKeys.status.loadFailed + " (busy)", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: apiKeys.actions.refreshList, exact: true })).toBeDisabled();
  }
  await page.clock.fastForward(61_000);
  const refresh = page.getByRole("button", { name: "Refresh key list" });
  await expect(refresh).toBeEnabled();
  expect(calls).toEqual({ lists: 1, revokes: 1, deletes: 0 });
  await refresh.click();
  await expect(row.getByText("Revoked", { exact: true })).toBeVisible();
  await expect(refresh).toHaveCount(0);
  await row.getByRole("button", { name: "Delete", exact: true }).click();
  await row.getByRole("button", { name: /^Sure\?/ }).click();
  await expect(heading).toHaveCount(0);
  await expect(page.getByText("Loading API keys...", { exact: true })).toHaveCount(0);
  expect(calls).toEqual({ lists: 3, revokes: 1, deletes: 1 });
});
