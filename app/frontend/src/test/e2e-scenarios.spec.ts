// Scenario e2e coverage beyond the canonical smoke flow (audit G-09 follow-up):
// locale switching incl. RTL, workspace export→import roundtrip, webhook CRUD.
// Uses the same backend-served build as e2e-smoke.spec.ts; runs serially (workers: 1).

import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

test("switches locale to Russian and Arabic RTL and persists the choice", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Plan your A/B experiment" })).toBeVisible();

  // The select keeps its class across locales while its aria-label is translated,
  // so the class is the stable handle here.
  const languageSelect = page.locator("select.lang-select");

  await languageSelect.selectOption("ru");
  await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");

  await languageSelect.selectOption("ar");
  await expect(page.getByRole("heading", { name: "خطط لتجربة A/B الخاصة بك" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

  // The choice must survive a reload (persisted in localStorage). After the
  // reload the app restores the browser draft and swaps the onboarding panel
  // for the wizard, so assert on surfaces that exist in both views.
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { name: "سياق المشروع" })).toBeVisible();

  await languageSelect.selectOption("en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { name: "Project context" })).toBeVisible();
});

test("keeps unfinished p-values out of a multiple-testing submission", async ({ page }) => {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  for (let step = 0; step < 5; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /Multiple testing/ }).click();
  const form = page.getByRole("region", { name: /Multiple testing/ });
  const name = (row: number) => form.getByRole("textbox", { name: `Metric, row ${row}`, exact: true });
  const pValue = (row: number) => form.getByRole("spinbutton", { name: `p-value, row ${row}`, exact: true });
  const run = form.getByRole("button", { name: "Apply correction" });

  await name(1).fill("Orders");
  await pValue(1).fill("0.03");
  await run.click();
  await expect(form.getByText(/1 of 1 metrics/)).toBeVisible();

  // Chromium exposes unfinished numbers as an empty value, even though the field contains text.
  await pValue(3).press("-");
  await expect(run).toBeDisabled({ timeout: 2000 });
  await expect(form.getByRole("table")).toHaveCount(0);
  await expect(pValue(3)).toHaveAttribute("aria-invalid", "true");
  await pValue(3).press("Backspace");
  await expect(run).toBeEnabled();

  await pValue(3).pressSequentially("1e");
  await form.getByRole("button", { name: "Remove metric, row 2" }).click();
  await expect(run).toBeDisabled();
  const pValueHint = "Enter a p-value from 0 to 1 inclusive in row 2.";
  await expect(pValue(2)).toHaveAccessibleDescription(pValueHint);
  await form.getByRole("link", { name: pValueHint }).press("Enter");
  await expect(pValue(2)).toBeFocused();
  await name(2).fill("Revenue");
  await pValue(2).pressSequentially("-2");
  await expect(pValue(2)).toHaveValue("1e-2");
  await expect(run).toBeEnabled();
  const posted = page.waitForRequest(request => request.url().endsWith("/api/v1/multiple-testing") && request.method() === "POST");
  await run.click();
  expect((await posted).postDataJSON().metrics).toEqual([
    { label: "Orders", p_value: 0.03 }, { label: "Revenue", p_value: 0.01 }
  ]);
  await expect(form.getByText(/2 of 2 metrics/)).toBeVisible();
});

test("simulates tied bandit rates and resets the result after editing a rate", async ({ page }) => {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  for (let step = 0; step < 5; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /Bandit vs fixed/ }).click();
  const panel = page.getByRole("region", { name: /Bandit vs fixed/ });
  const rates = panel.getByRole("spinbutton", { name: /conversion/ });
  const horizon = panel.getByRole("spinbutton", { name: /horizon/ });
  await rates.nth(0).fill("12.345");
  await rates.nth(1).fill("12.345");
  await horizon.fill("17");
  await expect(panel.locator("input:invalid")).toHaveCount(0);

  const run = panel.getByRole("button", { name: "Simulate bandit" });
  const best = panel.getByText(/^Highest assumed conversion rate:/);
  const allocation = panel.getByRole("listitem");
  await run.click();
  await expect(allocation).toHaveCount(2);
  const names = await allocation.locator("span:first-child").allTextContents();
  await expect(best).toHaveText(`Highest assumed conversion rate: ${names.join(" and ")}`);
  await expect(panel.getByText(/Chance of recommending a variant with the highest assumed rate: 100\.0%/)).toBeVisible();

  await rates.nth(0).fill("0");
  await expect(best).toHaveCount(0);
  await expect(allocation).toHaveCount(0);
  await run.click();
  await expect(best).toHaveText(`Highest assumed conversion rate: ${names[1]}`);
  await expect(panel.getByRole("img", { name: /17 steps/ })).toBeVisible();
});

async function openSurvivalPanel(page: Page) {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  for (let step = 0; step < 5; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /Survival \(log-rank\)/ }).click();
  return page.getByRole("region", { name: /Survival \(log-rank\)/ });
}

test("repeats a weighted survival comparison in Russian with the same weights and p-value", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByLabel("Control arm", { exact: true }).fill([...Array(5).fill("1 1"), ...Array(5).fill("3 0")].join("\n"));
  await panel.getByLabel("Treatment arm", { exact: true }).fill(Array(10).fill("2 1").join("\n"));
  await panel.getByRole("combobox").selectOption("fleming_harrington");
  await panel.getByRole("spinbutton", { name: /early weight/ }).fill("2.87719399");

  const endpoint = "**/api/v1/results/survival";
  const first = page.waitForResponse(endpoint);
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const original = await (await first).json();
  const english = panel.getByText(original.interpretation, { exact: true });
  await expect(english).toContainText("G(2.87719399, 0)");
  await expect(english).toContainText("unweighted");

  await page.locator("select.lang-select").selectOption("ru");
  const second = page.waitForResponse(endpoint);
  await page.getByRole("button", { name: "Запустить анализ выживаемости" }).click();
  const repeated = await (await second).json();
  const russian = page.getByText(repeated.interpretation, { exact: true });
  await expect(russian).toContainText("G(2.87719399, 0)");
  await expect(russian).toContainText("без взвешивания");
  expect(repeated.p_value).toBe(original.p_value);
  expect(repeated.is_significant).toBe(original.is_significant);
});

test("submits only valid settings for the selected survival method", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByLabel("Control arm", { exact: true }).fill("0 1\n3 0");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("2 1\n2 0");
  const method = panel.getByRole("combobox");
  await method.selectOption("fleming_harrington");
  const rho = panel.getByRole("spinbutton", { name: /early weight/ });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const endpoint = "**/api/v1/results/survival";
  let submissions = 0;
  page.on("request", request => {
    if (request.url().endsWith("/api/v1/results/survival") && request.method() === "POST") submissions++;
  });

  await rho.fill("");
  await run.click();
  await expect(rho).toBeFocused();
  await rho.pressSequentially("1e");
  await rho.press("Enter");
  expect(await rho.evaluate(input => (input as HTMLInputElement).validity.badInput)).toBe(true);
  await rho.fill("0.25");
  const weightedResponse = page.waitForResponse(endpoint);
  await rho.press("Enter");
  const weighted = await weightedResponse;
  expect(weighted.ok()).toBe(true);
  expect(weighted.request().postDataJSON()).toMatchObject({ test_type: "fleming_harrington", fh_rho: 0.25, fh_gamma: 0 });
  await expect(panel.getByRole("application", { name: /Kaplan/ })).toBeVisible();
  expect(submissions).toBe(1);

  await rho.fill("5");
  await method.selectOption("cox");
  await panel.locator("#survival-alpha").fill("0.0646");
  const coxResponse = page.waitForResponse(endpoint);
  await run.click();
  const cox = await coxResponse;
  expect(cox.ok()).toBe(true);
  const payload = cox.request().postDataJSON();
  expect(payload.test_type).toBe("cox");
  expect(payload).not.toHaveProperty("fh_rho");
  expect(payload).not.toHaveProperty("fh_gamma");
  expect(payload.alpha).toBe(0.0646);
  const fit = await cox.json();
  await expect(panel.getByText(fit.interpretation, { exact: true })).toContainText("(93.54% CI ");
  await expect(panel.getByText("Hazard ratio [93.54% CI]", { exact: true })).toBeVisible();
  await expect(panel.getByRole("columnheader", { name: "93.54% CI", exact: true })).toHaveCount(2);
});

test("selects the first malformed survival row and submits the corrected observations", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("button", { name: "Add arm" }).click();
  const method = panel.getByRole("combobox");
  const control = panel.getByRole("textbox", { name: "Control arm", exact: true });
  const treatment = panel.getByRole("textbox", { name: "Treatment arm", exact: true });
  const third = panel.getByRole("textbox", { name: "Arm 3", exact: true });
  const oversized = Array(1001).fill("2 0").join("\n");
  await control.fill(oversized);
  await treatment.fill("0 0\n\n2 2\n3 0");
  await third.fill("1 0\n\t1");
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const alert = panel.getByRole("alert");
  let submissions = 0;
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) submissions++;
  });

  await method.selectOption("cox");
  await run.click();
  await expect(alert).toContainText("exactly two arms");
  await expect(method).toBeFocused();
  await expect(method).toHaveAttribute("aria-invalid", "true");
  await expect(method).toHaveAccessibleDescription(/exactly two arms/);
  await method.selectOption("log_rank");
  await expect(method).not.toHaveAttribute("aria-invalid", "true");
  await run.click();
  await expect(alert).toContainText("Control arm");
  await expect(alert).toContainText("1,001");
  await expect(control).toBeFocused();
  await expect(control).toHaveValue(oversized);
  await control.press("Tab");
  await treatment.press("Shift+Tab");
  await expect(control).toBeFocused();
  await expect(control).toHaveAccessibleDescription(/Control arm has 1,001 observations.*One subject per line/);
  await control.fill("1 1\n4 0");
  await run.click();
  await expect(alert).toContainText("Treatment arm, line 3");
  await expect(treatment).toBeFocused();
  await expect(treatment).toHaveAccessibleDescription(/Treatment arm, line 3/);
  await page.keyboard.insertText("2,5;1");
  await expect(treatment).toHaveValue("0 0\n\n2,5;1\n3 0");
  await run.click();
  await expect(alert).toContainText("Arm 3, line 2");
  await expect(third).toBeFocused();
  await expect(third).toHaveAccessibleDescription(/Arm 3, line 2/);
  await page.keyboard.insertText("1,75\t1");
  await expect(third).toHaveValue("1 0\n1,75\t1");
  await expect(alert).toHaveCount(0);
  await expect(panel.locator('[aria-invalid="true"]')).toHaveCount(0);
  await expect(third).toHaveAccessibleDescription(/^One subject per line/);
  expect(submissions).toBe(0);

  const response = page.waitForResponse("**/api/v1/results/survival");
  await run.click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(result.request().postDataJSON()).toMatchObject({
    treatment_arm: { durations: [0, 2.5, 3], events_observed: [false, true, false] },
    additional_arms: [{ durations: [1, 1.75], events_observed: [false, true] }]
  });
  await expect(panel.getByRole("table", { name: "Arm 3" }).getByRole("cell", { name: "1.75", exact: true })).toBeVisible();
  expect(submissions).toBe(1);
});

test("submits quoted and space-separated survival data with decimal commas and censor flags", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const submissions: unknown[] = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) {
      submissions.push(request.postDataJSON());
    }
  });
  await panel.getByLabel("Control arm", { exact: true }).fill('",5","1"\n"2,5","0"\n2,75 1');
  await panel.getByLabel("Treatment arm", { exact: true }).fill('"1,25"\n3,0\n,75 0');
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const alert = panel.getByRole("alert");
  await expect(alert).toHaveCount(0, { timeout: 2000 });
  await expect(panel.getByRole("table", { name: "Control arm" }).getByRole("cell", { name: "0.5", exact: true })).toBeVisible();
  await expect(panel.getByRole("table", { name: "Control arm" }).getByRole("cell", { name: "2.75", exact: true })).toBeVisible();
  await expect(panel.getByRole("table", { name: "Treatment arm" }).getByRole("cell", { name: "1.25", exact: true })).toBeVisible();
  expect(submissions).toMatchObject([{
    control_arm: { durations: [0.5, 2.5, 2.75], events_observed: [true, false, true] },
    treatment_arm: { durations: [1.25, 3, 0.75], events_observed: [true, false, false] }
  }]);
});

test("submits spreadsheet boolean survival flags with headers after correcting a misspelled flag", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const control = panel.getByLabel("Control arm", { exact: true });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  await control.fill("duration;event\n1,5;TRUE\n2;FASLE");
  await panel.getByLabel("Treatment arm", { exact: true }).fill('"time"\t"status"\n1\tfalse\n3\tTrue');
  await run.click();
  await expect(panel.getByRole("alert")).toContainText("Control arm, line 3");
  await expect(control).toBeFocused();
  await page.keyboard.insertText("2;FALSE");
  await expect(control).toHaveValue("duration;event\n1,5;TRUE\n2;FALSE");

  const response = page.waitForResponse("**/api/v1/results/survival");
  await run.click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(result.request().postDataJSON()).toMatchObject({
    control_arm: { durations: [1.5, 2], events_observed: [true, false] },
    treatment_arm: { durations: [1, 3], events_observed: [false, true] }
  });
  await expect(panel.getByRole("table", { name: "Control arm" }).locator("tbody tr td:first-child")).toHaveText(["1.5"]);
  await expect(panel.getByRole("table", { name: "Treatment arm" }).locator("tbody tr td:first-child")).toHaveText(["3"]);
});

test("blocks misread survival durations until the selected rows are corrected", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const control = panel.getByLabel("Control arm", { exact: true });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const alert = panel.getByRole("alert");
  const submissions: unknown[] = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) {
      submissions.push(request.postDataJSON());
    }
  });
  await control.fill("duration;event\n0x10;TRUE\n1e-400;FALSE");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("1 1\n3 0");
  await run.click();
  await expect(alert).toContainText("Control arm, line 2. Enter a non-negative duration in decimal notation");
  await page.keyboard.insertText("2.5e-1;TRUE");
  await run.click();
  await expect(alert).toContainText("Control arm, line 3. This duration is outside the numeric range");
  expect(submissions).toHaveLength(0);
  await page.keyboard.insertText("0;FALSE");
  await expect(control).toHaveValue("duration;event\n2.5e-1;TRUE\n0;FALSE");
  const response = page.waitForResponse("**/api/v1/results/survival");
  await run.click();
  expect((await response).status()).toBe(200);
  expect(submissions).toMatchObject([{ control_arm: { durations: [0.25, 0], events_observed: [true, false] } }]);
  await expect(panel.getByRole("table", { name: "Control arm" }).locator("tbody tr td:first-child")).toHaveText(["0.25"]);
});

test("preserves survival observations and selects the invalid row across Unicode line breaks", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const control = panel.getByLabel("Control arm", { exact: true });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  await control.fill("5\u20280\u2029\t1");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("1 1\n4 0");
  await run.click();
  await expect(panel.getByRole("alert")).toContainText("Control arm, line 3");
  await expect(control).toBeFocused();
  await page.keyboard.insertText("3 0");
  await expect(control).toHaveValue("5\u20280\u20293 0");

  const response = page.waitForResponse("**/api/v1/results/survival");
  await run.click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(result.request().postDataJSON().control_arm).toEqual({
    durations: [5, 0, 3], events_observed: [true, true, false]
  });
  const table = panel.getByRole("table", { name: "Control arm" });
  await expect(table.locator("tbody tr td:first-child")).toHaveText(["0", "5"]);
});

test("updates an active survival field error when the interface language changes", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("button", { name: "Add arm" }).click();
  await panel.getByLabel("Control arm", { exact: true }).fill("1 1\n4 0");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("2 1\n3 0");
  const oversized = Array(1001).fill("2 0").join("\n");
  await panel.getByLabel("Arm 3", { exact: true }).fill(oversized);
  const language = page.locator("select.lang-select");
  const alert = page.locator("#survival-error");
  let submissions = 0;
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) submissions++;
  });

  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  await expect(alert).toContainText("Arm 3 has 1,001 observations");
  await language.focus();
  await language.selectOption("ru");
  const thirdRu = page.getByRole("textbox", { name: "Группа 3", exact: true });
  await expect(thirdRu).toHaveValue(oversized);
  await expect(alert).toHaveText("Число наблюдений в группе «Группа 3» — 1 001. Допустимый максимум — 1 000.");
  await expect(thirdRu).toHaveAccessibleDescription(/Группа 3.*1\s001.*1\s000.*По одному наблюдению/);
  await expect(language).toBeFocused();

  await thirdRu.fill("1 0\n2 2");
  await page.getByRole("button", { name: "Запустить анализ выживаемости" }).click();
  await expect(alert).toContainText("«Группа 3», строка 2");
  await language.selectOption("en");
  const third = panel.getByLabel("Arm 3", { exact: true });
  await expect(alert).toContainText("Arm 3, line 2");
  await expect(third).toHaveAccessibleDescription(/Arm 3, line 2/);
  await expect(third).toHaveValue("1 0\n2 2");
  expect(submissions).toBe(0);

  await third.fill("1 0\n2 1");
  await expect(alert).toHaveCount(0);
  const response = page.waitForResponse("**/api/v1/results/survival");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  expect((await response).status()).toBe(200);
  expect(submissions).toBe(1);
});

test("translates a failed survival request and retries after the connection returns", async ({ page, context }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByLabel("Control arm", { exact: true }).fill("0 1\n3 0");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("2 1\n2 0");
  const alert = page.locator("#survival-error");
  const requests: string[] = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) {
      requests.push(request.postData()!);
    }
  });

  await context.setOffline(true);
  try {
    await panel.getByRole("button", { name: "Run survival analysis" }).click();
    await expect(alert).toHaveText("Could not reach the server. Check your connection and try again.");
  } finally {
    await context.setOffline(false);
  }
  await page.locator("select.lang-select").selectOption("ru");
  await expect(alert).toHaveText("Не удалось связаться с сервером. Проверьте соединение и повторите попытку.");
  expect(requests).toHaveLength(1);

  const response = page.waitForResponse("**/api/v1/results/survival");
  await page.getByRole("button", { name: "Запустить анализ выживаемости" }).click();
  expect((await response).status()).toBe(200);
  await expect(alert).toHaveCount(0);
  await expect(page.getByRole("table", { name: "Контрольная группа", exact: true })).toBeVisible();
  expect(requests).toEqual([requests[0], requests[0]]);
});

test("validates the survival observation limit per arm before submission", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("button", { name: "Add arm" }).click();
  await panel.getByLabel("Control arm", { exact: true }).fill("1 1\n2 0");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("1 1\n3 0");
  const third = panel.getByLabel("Arm 3", { exact: true });
  const atLimit = Array(1000).fill("2 0").join("\n");
  const overLimit = atLimit + "\n3 0";
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const endpoint = "**/api/v1/results/survival";
  let submissions = 0;
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/v1/results/survival")) submissions++;
  });

  await third.fill(overLimit);
  await run.click();
  await expect(third).toBeFocused();
  await expect(third).toHaveValue(overLimit);
  await expect(panel.getByRole("alert")).toContainText("Arm 3");
  expect(submissions).toBe(0);

  await third.fill("\n" + atLimit + "\n\n");
  await expect(panel.getByRole("alert")).toHaveCount(0);
  const response = page.waitForResponse(endpoint);
  await run.click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect((await result.json()).arm_summaries[2].n).toBe(1000);
  await expect(panel.getByRole("table", { name: "Arm 3" })).toBeVisible();
  expect(submissions).toBe(1);
});

test("shows each event-free arm through its own last observation", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("button", { name: "Add arm" }).click();
  await panel.getByLabel("Control arm", { exact: true }).fill("0 0");
  await panel.getByLabel("Treatment arm", { exact: true }).fill("0 1\n3 0");
  await panel.getByLabel("Arm 3", { exact: true }).fill("4.25 0\n1 0");
  const response = page.waitForResponse("**/api/v1/results/survival");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(await result.json()).toMatchObject({ control_curve: [], additional_arm_curves: [[]] });
  await expect(panel.getByRole("table", { name: "Control arm" }).getByRole("cell", {
    name: "No events observed. Estimated survival remained 1 through t = 0.", exact: true
  })).toBeVisible();
  await expect(panel.getByRole("table", { name: "Arm 3" }).getByRole("cell", {
    name: "No events observed. Estimated survival remained 1 through t = 4.25.", exact: true
  })).toBeVisible();
  const treatmentTable = panel.getByRole("table", { name: "Treatment arm" });
  const followUpNote = "After the last event, follow-up continued through t = 3.";
  await expect(treatmentTable.getByRole("cell", { name: "0.500", exact: true })).toBeVisible();
  await expect(treatmentTable.locator("tbody tr td:first-child")).toHaveText(["0"]);
  await expect(treatmentTable).toHaveAccessibleDescription(followUpNote);
  await expect(panel.getByText(followUpNote, { exact: true })).toBeVisible();
  const chart = panel.getByRole("figure");
  const plot = chart.getByRole("application");
  const tooltip = chart.locator(".recharts-default-tooltip");
  const pointer = await plot.evaluate(svg => {
    svg.scrollIntoView({ block: "center", behavior: "instant" });
    const grid = svg.querySelector(".recharts-cartesian-grid")!.getBoundingClientRect();
    return { x: grid.left + 5, y: svg.getBoundingClientRect().bottom + 30, gridY: grid.top + grid.height / 2 };
  });
  await page.mouse.move(pointer.x, pointer.y);
  await plot.focus();
  await expect(tooltip.getByRole("listitem")).toHaveCount(3);
  await plot.press("ArrowRight");
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("3");
  await expect(tooltip.getByRole("listitem")).toHaveCount(2);
  await plot.press("ArrowRight");
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("4.25");
  const lastArm = tooltip.getByRole("listitem");
  await expect(lastArm).toHaveCount(1);
  await expect(lastArm.locator(".recharts-tooltip-item-name")).toHaveText("Arm 3");
  await expect(lastArm.locator(".recharts-tooltip-item-value")).toHaveText("1.0000");

  // Scrolling the chart under a parked mouse must preserve the keyboard-selected time.
  await page.evaluate(({ y, gridY }) => window.scrollBy({ top: gridY - y, behavior: "instant" }), pointer);
  await expect.poll(() => plot.evaluate(svg => svg.matches(":hover"))).toBe(true);
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("4.25", { timeout: 2000 });
  await page.mouse.move(pointer.x + 5, pointer.y);
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("0");
  await page.locator("select.lang-select").selectOption("ru");
  await expect(page.getByRole("table", { name: "Экспериментальная группа", exact: true }))
    .toHaveAccessibleDescription("После последнего события наблюдение продолжалось до t = 3.");
});

async function runTenArmSurvivalAnalysis(page: Page) {
  const panel = await openSurvivalPanel(page);
  const labels = ["Control arm", "Treatment arm", ...Array.from({ length: 8 }, (_, i) => `Arm ${i + 3}`)];
  for (const [index, label] of labels.entries()) {
    if (index >= 2) await panel.getByRole("button", { name: "Add arm" }).click();
    const time = index + 1;
    await panel.getByRole("textbox", { name: label, exact: true }).fill(`${time} 1\n${time} 0`);
  }
  await panel.getByRole("combobox").selectOption("fleming_harrington");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const chart = page.getByRole("figure").filter({ has: page.getByRole("application", { name: /Kaplan–Meier|Каплана–Майера/ }) });
  await expect(chart.locator(".recharts-legend-item-text")).toHaveText(labels);
  await expect(chart.locator(".recharts-line-curve")).toHaveCount(labels.length);
  return { chart, labels };
}

test("plots events and follow-up for all ten survival arms", async ({ page }) => {
  const { chart, labels } = await runTenArmSurvivalAnalysis(page);
  const plot = chart.getByRole("application");
  await plot.hover();
  const floatingTooltip = chart.locator(".recharts-wrapper .recharts-default-tooltip");
  await expect(floatingTooltip).toBeVisible();
  await expect(floatingTooltip.getByRole("listitem").first()).toBeVisible();
  await page.mouse.move(0, 0);
  for (const [width, language] of [[390, "en"], [320, "ru"], [320, "en"]] as const) {
    await page.setViewportSize({ width, height: 844 });
    await page.locator("select.lang-select").selectOption(language);
    await expect(chart.getByRole("application")).toHaveAccessibleName(language === "ru" ? /Каплана/ : /Kaplan/);
    await expect(chart.locator(".recharts-legend-item")).toHaveCount(labels.length);
    await chart.scrollIntoViewIfNeeded();
    await expect.poll(() => chart.evaluate(container => {
      const card = container.closest("form")!.getBoundingClientRect();
      return Array.from(container.querySelectorAll("svg[tabindex], .recharts-legend-item")).every(node => {
        const bounds = node.getBoundingClientRect();
        return bounds.width > 0 && bounds.left >= Math.max(card.left, 0) - 1
          && bounds.right <= Math.min(card.right, document.documentElement.clientWidth) + 1;
      });
    }), { message: `Survival plot and legend fit the card at ${width}px` }).toBe(true);
    await expect.poll(() => chart.evaluate(container => {
      const plotTop = container.querySelector("svg[tabindex]")!.getBoundingClientRect().top;
      const legendTop = container.querySelector(".recharts-legend-wrapper")!.getBoundingClientRect().top;
      const titles = Array.from(container.querySelectorAll("text.recharts-label"));
      return titles.length === 2 && titles.every(title => {
        const bounds = title.getBoundingClientRect();
        return bounds.top >= plotTop && bounds.bottom <= legendTop;
      });
    }), { message: `Both axis titles fit above the legend in ${language} at ${width}px`, timeout: 3000 }).toBe(true);
  }
  const tooltip = chart.locator(".recharts-default-tooltip");
  await plot.focus();
  await expect(tooltip.getByRole("listitem").locator(".recharts-tooltip-item-name")).toHaveText(labels);
  for (const [index, label] of labels.entries()) {
    await plot.press("ArrowRight");
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText(String(index + 1));
    const entries = tooltip.getByRole("listitem");
    await expect(entries.locator(".recharts-tooltip-item-name")).toHaveText(labels.slice(index));
    const arm = entries.filter({ has: page.getByText(label, { exact: true }) });
    await expect(arm.locator(".recharts-tooltip-item-value")).toHaveText("0.5000");
  }
});

for (const theme of ["Light", "Dark"]) {
  test(`keeps survival tooltip text readable in the ${theme.toLowerCase()} theme`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const { chart, labels } = await runTenArmSurvivalAnalysis(page);
    const tooltip = chart.locator(".recharts-default-tooltip");
    await page.getByRole("button", { name: `${theme} theme` }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.toLowerCase());
    await chart.getByRole("application").focus();
    await expect(tooltip).toBeVisible();
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("0");
    await expect(tooltip.locator(".recharts-tooltip-item-name")).toHaveText(labels);
    await expect(tooltip.locator(".recharts-tooltip-item-value")).toHaveText(labels.map(() => "1.0000"));

    const ratios = await tooltip.evaluate(box => {
      const pixel = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
      const background = getComputedStyle(box).backgroundColor;
      function luminance(color: string) {
        pixel.clearRect(0, 0, 1, 1);
        for (const paint of [background, color]) {
          pixel.fillStyle = paint;
          pixel.fillRect(0, 0, 1, 1);
        }
        const [r, g, b, alpha] = pixel.getImageData(0, 0, 1, 1).data;
        if (alpha !== 255) throw new Error("Expected an opaque tooltip background");
        const linear = [r, g, b].map(channel => {
          const s = channel / 255;
          return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
      }
      const bg = luminance(background);
      function minContrast(selector: string) {
        return Math.min(...Array.from(box.querySelectorAll(selector), field => {
          const fg = luminance(getComputedStyle(field).color);
          return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
        }));
      }
      return {
        time: minContrast(".recharts-tooltip-label"),
        name: minContrast(".recharts-tooltip-item-name"),
        value: minContrast(".recharts-tooltip-item-value")
      };
    });
    for (const [field, ratio] of Object.entries(ratios)) {
      expect.soft(ratio, `${theme} tooltip ${field} contrast: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
    }
  });
}

test.describe("survival chart on a touchscreen", () => {
  test.use({ hasTouch: true });

  test("keeps the values for the tapped time inside the narrow result card", async ({ page }) => {
    const { chart } = await runTenArmSurvivalAnalysis(page);
    await page.setViewportSize({ width: 320, height: 844 });
    await page.locator("select.lang-select").selectOption("ru");
    await expect(chart.getByRole("application")).toHaveAccessibleName(/Каплана/);
    const plot = chart.getByRole("application");
    const tooltip = chart.locator(".recharts-default-tooltip");
    const lastCurve = chart.locator(".recharts-line-curve").last();
    const points = await lastCurve.evaluate(node => {
      const { x, y, width, height } = (node as SVGGraphicsElement).getBBox();
      return { first: { x: x + 1, y: y + height / 2 }, last: { x: x + width - 1, y: y + height / 2 } };
    });
    await plot.tap({ position: points.last });
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("10");
    await expect(tooltip.getByRole("listitem")).toContainText(["Группа 10"]);

    await plot.tap({ position: points.first });
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("0");
    const legendLabels = await chart.locator(".recharts-legend-item-text").allTextContents();
    await expect(tooltip.getByRole("listitem").locator(".recharts-tooltip-item-name")).toHaveText(legendLabels);
    await expect(tooltip.getByText("Экспериментальная группа", { exact: true })).toBeVisible();
    await expect.poll(() => chart.evaluate(container => {
      const plot = container.querySelector("svg[tabindex]")!.getBoundingClientRect();
      const tooltip = container.querySelector(".recharts-default-tooltip")!;
      const box = tooltip.getBoundingClientRect();
      const fields = tooltip.querySelectorAll(".recharts-tooltip-item-name, .recharts-tooltip-item-value");
      return box.top >= plot.bottom - 1 && Array.from([tooltip, ...fields]).every(field => {
        const bounds = field.getBoundingClientRect();
        return bounds.left >= plot.left - 1 && bounds.right <= plot.right + 1;
      });
    }), { message: "All tooltip labels and values fit below the plot" }).toBe(true);

    await page.getByRole("cell", { name: "Группа 10", exact: true }).tap();
    await expect(tooltip).toBeHidden();
    await plot.tap({ position: points.first });
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("0");
    await expect(tooltip.getByRole("listitem")).toHaveCount(10);

    await plot.tap({ position: points.last });
    await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("10");
    await expect(tooltip.getByRole("listitem")).toHaveCount(1);
    await expect(tooltip.getByRole("listitem")).toContainText("Группа 10");
    await expect(tooltip.locator(".recharts-tooltip-item-value")).toHaveText("0.5000");

    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();
    await expect.poll(() => chart.evaluate(container => {
      const plot = container.querySelector("svg[tabindex]")!.getBoundingClientRect();
      const legend = container.querySelector(".recharts-legend-wrapper")!.getBoundingClientRect();
      return Math.abs(legend.top - plot.bottom);
    }), { message: "The dismissed tooltip leaves no gap above the legend" }).toBeLessThanOrEqual(1);
  });

  test("keeps the tapped time selected while scrolling through its ten arm values", async ({ page }) => {
    const { chart } = await runTenArmSurvivalAnalysis(page);
    await page.setViewportSize({ width: 320, height: 568 });
    await page.locator("select.lang-select").selectOption("ru");
    await expect(chart.getByRole("application")).toHaveAccessibleName(/Каплана/);
    const position = await chart.locator(".recharts-line-curve").last().evaluate(curve => {
      const { x, y, width, height } = (curve as SVGGraphicsElement).getBBox();
      return { x: x + width / 10, y: y + height / 2 }; // Time 1 of 10.
    });
    await chart.getByRole("application").tap({ position });
    const tooltip = chart.locator(".recharts-default-tooltip");
    const time = tooltip.locator(".recharts-tooltip-label");
    const rows = tooltip.getByRole("listitem");
    await expect(time).toHaveText("1");
    await expect(rows).toHaveCount(10);

    const start = await rows.first().evaluate(row => {
      row.scrollIntoView({ block: "center", behavior: "instant" });
      const rect = row.getBoundingClientRect();
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, scrollY: window.scrollY };
    });
    await expect(rows.last()).not.toBeInViewport({ ratio: 1 });
    const session = await page.context().newCDPSession(page);
    try {
      await session.send("Input.dispatchTouchEvent", {
        type: "touchStart", touchPoints: [{ x: start.x, y: start.y }]
      });
      for (const distance of [30, 85, 145, 190]) {
        await session.send("Input.dispatchTouchEvent", {
          type: "touchMove", touchPoints: [{ x: start.x, y: start.y - distance }]
        });
      }
      await expect(time).toHaveText("1", { timeout: 3000 });
      await expect(rows).toHaveCount(10);
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(start.scrollY + 100);
      await expect(rows.last()).toBeInViewport({ ratio: 1 });
    } finally {
      await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await session.detach();
    }
    await expect(time).toHaveText("1");
    await page.getByRole("cell", { name: "Группа 10", exact: true }).tap();
    await expect(tooltip).toBeHidden();
  });
});

test("shows small nonzero survival statistics and an exact zero for identical arms", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const control = panel.getByRole("textbox", { name: "Control arm", exact: true });
  const treatment = panel.getByRole("textbox", { name: "Treatment arm", exact: true });
  const controlRows = ["2 1", ...Array(99).fill("3 0")].join("\n");
  await control.fill(controlRows);
  await treatment.fill(["1 1", "1 0", ...Array(99).fill("3 0")].join("\n"));
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  for (const [method, label, statistic] of [
    ["log_rank", "Log-rank χ²", "1.25e-9"],
    ["fleming_harrington", "Log-rank χ²", "0.0000126"],
    ["cox", "Wald χ²", "1.25e-9"]
  ]) {
    await panel.getByRole("combobox").selectOption(method);
    await run.click();
    const card = panel.getByText(label, { exact: true }).locator("..");
    await expect(card.getByText(statistic, { exact: true })).toBeVisible();
  }
  await treatment.fill(controlRows);
  await run.click();
  const wald = panel.getByText("Wald χ²", { exact: true }).locator("..");
  await expect(wald.getByText("0", { exact: true })).toBeVisible();
  await expect(wald.locator("summary")).toHaveCount(0);
});

test("shows fractional expected events in the cards and each arm's summary", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("button", { name: "Add arm" }).click();
  const control = panel.getByRole("textbox", { name: "Control arm", exact: true });
  const treatment = panel.getByRole("textbox", { name: "Treatment arm", exact: true });
  const third = panel.getByRole("textbox", { name: "Arm 3", exact: true });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const summary = panel.getByRole("table").filter({ has: page.getByRole("columnheader", { name: "Events (obs / exp)" }) });
  const controlCard = panel.getByText("Control events (obs / exp)", { exact: true }).locator("..");
  const treatmentCard = panel.getByText("Treatment events (obs / exp)", { exact: true }).locator("..");

  await control.fill("2 0");
  await treatment.fill(["1 1", ...Array(497).fill("2 0")].join("\n"));
  await third.fill("2 0");
  await run.click();
  await expect(summary.getByRole("cell", { name: "0 / 0.002", exact: true })).toHaveCount(2);
  await expect(summary.getByRole("cell", { name: "1 / 0.996", exact: true })).toBeVisible();
  await expect(controlCard.getByText("0 / 0.002", { exact: true })).toBeVisible();
  await expect(treatmentCard.getByText("1 / 0.996", { exact: true })).toBeVisible();

  for (const arm of [control, treatment, third]) await arm.fill("1 1\n2 0");
  await run.click();
  await expect(summary.getByRole("cell", { name: "1 / 1.00", exact: true })).toHaveCount(3);
  await expect(controlCard.getByText("1 / 1.00", { exact: true })).toBeVisible();
  await expect(treatmentCard.getByText("1 / 1.00", { exact: true })).toBeVisible();
});

test("shows small survival chi-square values to three significant digits", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const observations = (size: number) => ["1 1", ...Array(size - 1).fill("2 0")].join("\n");
  await panel.getByLabel("Control arm", { exact: true }).fill(observations(90));
  await panel.getByLabel("Treatment arm", { exact: true }).fill(observations(91));
  for (const method of ["log_rank", "fleming_harrington", "cox"]) {
    await panel.getByRole("combobox").selectOption(method);
    await panel.getByRole("button", { name: "Run survival analysis" }).click();
    const label = method === "cox" ? "Wald χ²" : "Log-rank χ²";
    const card = panel.getByText(label, { exact: true }).locator("..");
    await expect(card.getByText("0.0000614", { exact: true })).toBeVisible();
  }
});

test("rounds the full-precision log-rank statistic once in the survival card", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const observations = (events: number) => [...Array(events).fill("1 1"), ...Array(10 - events).fill("2 0")].join("\n");
  await panel.getByLabel("Control arm", { exact: true }).fill(observations(2));
  await panel.getByLabel("Treatment arm", { exact: true }).fill(observations(1));
  let submissions = 0;
  page.on("request", request => {
    if (request.url().endsWith("/api/v1/results/survival") && request.method() === "POST") submissions++;
  });
  const posted = page.waitForResponse(response => response.url().endsWith("/api/v1/results/survival") && response.request().method() === "POST");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const response = await posted;
  expect(response.status()).toBe(200);
  const body = await response.json();
  expect(body.chi_square).toBe(0.3725);
  expect(body.chi_square_unrounded).toBeCloseTo(19 / 51, 14);
  const card = panel.getByText("Log-rank χ²", { exact: true }).locator("..");
  await expect(card.getByText("0.373", { exact: true })).toBeVisible();
  const toggle = card.getByText("Unrounded χ²", { exact: true });
  const rawValue = String(body.chi_square_unrounded);
  await expect(toggle).toBeVisible({ timeout: 3000 });
  await expect(card.getByText(rawValue, { exact: true })).toBeHidden();
  await panel.getByRole("button", { name: "Run survival analysis" }).focus();
  await page.keyboard.press("Tab");
  await expect(toggle).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(card.getByText(rawValue, { exact: true })).toBeVisible();

  await page.locator("select.lang-select").selectOption("ru");
  const russianCard = page.getByText("Лог-ранговый χ²", { exact: true }).locator("..");
  const russianToggle = russianCard.getByText("χ² без округления", { exact: true });
  const russianValue = russianCard.getByText(rawValue, { exact: true });
  await expect(russianValue).toBeVisible();
  await russianToggle.click();
  await expect(russianValue).toBeHidden();
  await russianToggle.press("Space");
  await expect(russianValue).toBeVisible();
  expect(submissions).toBe(1);
});

test("rounds Kaplan–Meier estimates once in the table and chart tooltip", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("textbox", { name: "Control arm", exact: true }).fill([
    ...Array(4).fill("0 1"), "0 0", "1 1", "1 1", ...Array(44).fill("2 0")
  ].join("\n"));
  await panel.getByRole("textbox", { name: "Treatment arm", exact: true }).fill([
    "0 1", "0 0", "0 0", "1 1", ...Array(13).fill("2 0")
  ].join("\n"));
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const chart = panel.getByRole("figure");
  const plot = chart.getByRole("application");
  await plot.focus();
  const tooltip = chart.locator(".recharts-default-tooltip");
  await expect(tooltip.getByText("0.9412", { exact: true })).toBeVisible();
  await plot.press("ArrowRight");
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("1");

  // At t=1 the exact estimates are 1034/1173 (control) and 104/119 (treatment).
  const controlRow = panel.getByRole("table", { name: "Control arm" }).getByRole("row").last();
  const treatmentItem = tooltip.getByRole("listitem").filter({ hasText: "Treatment arm" });
  expect([
    await controlRow.getByRole("cell").nth(3).innerText(),
    await treatmentItem.locator(".recharts-tooltip-item-value").innerText()
  ]).toEqual(["0.882", "0.8739"]);
});

test("distinguishes Kaplan–Meier estimates on either side of 50% survival", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const observations = (earlyEvents: number, earlyCensored: number, laterEvents: number, lastCensored: number) =>
    [...Array(earlyEvents).fill("0 1"), ...Array(earlyCensored).fill("0 0"),
      ...Array(laterEvents).fill("1 1"), ...Array(lastCensored).fill("2 0")].join("\n");
  await panel.getByRole("button", { name: "Add arm" }).click();
  await panel.getByLabel("Control arm", { exact: true }).fill(observations(1, 1, 50, 51));
  await panel.getByLabel("Treatment arm", { exact: true }).fill(observations(10, 10, 41, 50));
  await panel.getByLabel("Arm 3", { exact: true }).fill("1 1\n2 0");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();

  const chart = panel.getByRole("figure");
  const plot = chart.getByRole("application");
  await plot.focus();
  const tooltip = chart.locator(".recharts-default-tooltip");
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("0");
  await plot.press("ArrowRight");
  await expect(tooltip.locator(".recharts-tooltip-label")).toHaveText("1");

  // Final estimates are 5202/10403, 5050/10101 and exactly 1/2.
  const values = [];
  for (const name of ["Control arm", "Treatment arm", "Arm 3"]) {
    const row = panel.getByRole("table", { name, exact: true }).getByRole("row").last();
    const item = tooltip.getByRole("listitem").filter({ hasText: name });
    values.push([await row.getByRole("cell").nth(3).innerText(), await item.locator(".recharts-tooltip-item-value").innerText()]);
  }
  expect(values).toEqual([["0.50005", "0.50005"], ["0.49995", "0.49995"], ["0.500", "0.5000"]]);
});

test("plots the smallest positive survival time and a zero-length follow-up", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByLabel("Control arm", { exact: true }).fill("0 1\n0 0");
  const treatment = panel.getByRole("textbox", { name: "Treatment arm", exact: true });
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const chart = panel.getByRole("figure");
  const ticks = chart.locator(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value");
  const tableTimes = panel.getByRole("table", { name: "Treatment arm" }).locator("tbody tr td:first-child");

  await treatment.fill("5e-324 1\n5e-324 0");
  await run.click();
  await expect(tableTimes).toHaveText(["5e-324"]);
  await expect(ticks).toHaveText(["0", "5e-324"]);
  const plot = chart.getByRole("application");
  await plot.focus();
  await expect(chart.locator(".recharts-tooltip-label")).toHaveText("0");
  await plot.press("ArrowRight");
  await expect(chart.locator(".recharts-tooltip-label")).toHaveText("5e-324");

  await treatment.fill("0 1\n0 0");
  await run.click();
  await expect(tableTimes).toHaveText(["0"]);
  await expect(ticks).toHaveText(["0"]);
  await expect(chart.locator(".recharts-line-dot")).toHaveCount(2);
});

test("keeps keyboard navigation on the survival chart while it has focus", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  await panel.getByRole("textbox", { name: "Control arm", exact: true }).fill("1 1\n2 0");
  await panel.getByRole("textbox", { name: "Treatment arm", exact: true }).fill("1 1\n2 1");
  await panel.getByRole("button", { name: "Run survival analysis" }).click();
  const chart = panel.getByRole("figure");
  await expect(chart).toBeVisible();

  // One step before Review, either wizard arrow would move to a different step.
  const steps = page.locator("button[data-step-index]");
  const review = steps.last();
  const previous = steps.nth(-2);
  await page.getByRole("main").focus();
  await page.keyboard.press("ArrowLeft");
  await expect(previous).toHaveAttribute("aria-current", "step");

  const plot = chart.getByRole("application");
  const time = chart.locator(".recharts-tooltip-label");
  await panel.getByRole("button", { name: "Run survival analysis" }).focus();
  await page.keyboard.press("Tab");
  await expect(panel.getByText("Unrounded χ²", { exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(plot).toBeFocused();
  await expect(plot).toHaveAccessibleName("Kaplan–Meier survival curves");
  await expect(time).toHaveText("0");
  await page.keyboard.press("ArrowRight");
  await expect(previous).toHaveAttribute("aria-current", "step", { timeout: 2000 });
  await expect(plot).toBeFocused();
  await expect(time).toHaveText("1");
  await page.keyboard.press("ArrowLeft");
  await expect(previous).toHaveAttribute("aria-current", "step");
  await expect(plot).toBeFocused();
  await expect(time).toHaveText("0");

  await page.getByRole("main").focus();
  await page.keyboard.press("ArrowRight");
  await expect(review).toHaveAttribute("aria-current", "step");
});

test("shows whether the 95% Kaplan–Meier interval includes 50% survival", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const arms = [
    { name: "Control arm", size: 70, events: 27 },
    { name: "Treatment arm", size: 70, events: 43 },
    { name: "Arm 3", size: 35, events: 12 },
    { name: "Arm 4", size: 35, events: 23 }
  ];
  const addArm = panel.getByRole("button", { name: "Add arm" });
  await addArm.click();
  await addArm.click();
  for (const { name, size, events } of arms) {
    const rows = [...Array(events).fill("1 1"), ...Array(size - events).fill("2 0")];
    await panel.getByLabel(name, { exact: true }).fill(rows.join("\n"));
  }
  await panel.getByRole("button", { name: "Run survival analysis" }).click();

  // For one event time, the Greenwood interval is S ± z * sqrt(S * (1 - S) / n).
  const intervals = await Promise.all(arms.map(({ name }) =>
    panel.getByRole("table", { name, exact: true }).getByRole("row").nth(1).getByRole("cell").last().innerText()
  ));
  expect(intervals).toEqual(["0.5003 – 0.728", "0.272 – 0.4997", "0.4999 – 0.814", "0.186 – 0.5001"]);
});

test("distinguishes interior Kaplan–Meier confidence limits from zero and one", async ({ page }) => {
  const panel = await openSurvivalPanel(page);
  const observations = (events: number) => [...Array(events).fill("1 1"), ...Array(10 - events).fill("2 0")].join("\n");
  await panel.getByLabel("Control arm", { exact: true }).fill(observations(7));
  await panel.getByLabel("Treatment arm", { exact: true }).fill(observations(3));
  const alpha = panel.getByLabel("Significance level (alpha)");
  const run = panel.getByRole("button", { name: "Run survival analysis" });
  const control = panel.getByRole("table", { name: "Control arm" });
  const treatment = panel.getByRole("table", { name: "Treatment arm" });
  await alpha.fill("0.03843399");
  await run.click();
  await expect(control.getByRole("cell", { name: "9.25e-8 – 0.600", exact: true })).toBeVisible();
  await expect(treatment.getByRole("cell", { name: "0.400 – 0.9999999", exact: true })).toBeVisible();
  await alpha.fill("0.01");
  await run.click();
  await expect(control.getByRole("cell", { name: "0.000 – 0.673", exact: true })).toBeVisible();
  await expect(treatment.getByRole("cell", { name: "0.327 – 1.000", exact: true })).toBeVisible();
});

test("retries an incomplete assignment and shows the user's recorded holdout", async ({ page }) => {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  const saved = page.waitForResponse(response => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  const { id } = await (await saved).json();
  const experiment = `/api/v1/experiments/${id}`;
  const userId = "held-back-user";
  const recorded = await page.request.post(`${experiment}/holdout`, { data: { holdout: [{ user_id: userId }] } });
  expect(recorded.ok()).toBe(true);

  for (let step = 0; step < 5; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /User assignment/ }).click();
  const panel = page.getByRole("region", { name: /User assignment/ });
  const input = panel.getByLabel("User / unit id");
  await input.fill(userId);
  const run = panel.getByRole("button", { name: "Assign", exact: true });
  await page.route(`**${experiment}/assign`, route => route.fulfill({ status: 200, body: "" }), { times: 1 });
  await run.click();
  await expect(panel.getByRole("alert")).toHaveText("Assignment unavailable.");
  await expect(input).toHaveValue(userId);

  await run.click();
  await expect(panel.getByText("This user has a recorded holdout and remains outside the experiment.")).toBeVisible();
  await expect(panel.getByText(/Assigned to|keep this variation/)).toHaveCount(0);
  await expect(panel.getByRole("alert")).toHaveCount(0);
  await page.locator("select.lang-select").selectOption("ru");
  await expect(page.getByText("Пользователь закреплён за резервной группой и остаётся вне эксперимента.")).toBeVisible();
});

test("requires two separate activations to archive a saved project by keyboard", async ({ page }) => {
  const projectName = "Keyboard archive check";
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  await page.locator("#project-project_name").fill(projectName);
  const saved = page.waitForResponse(response => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  const { id } = await (await saved).json();
  const archivePath = `/api/v1/projects/${id}/archive`;
  let attempts = 0;
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith(archivePath)) attempts++;
  });

  const archive = page.getByRole("button", { name: `Archive ${projectName}`, exact: true });
  const confirm = page.getByRole("button", { name: /Sure\?.*Archive Keyboard archive check/ });
  await archive.focus();
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await expect(confirm).toBeFocused({ timeout: 2000 });
  await page.keyboard.press("Escape");
  await expect(archive).toBeFocused();

  await archive.press("Space");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: `Delete ${projectName}`, exact: true })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(archive).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(confirm).toBeFocused();
  expect(attempts).toBe(0);
  const archived = page.waitForResponse(response => response.url().endsWith(archivePath));
  await confirm.press("Enter");
  expect((await archived).ok()).toBe(true);
  await expect(archive).toHaveCount(0);
  expect(attempts).toBe(1);
});

test("exports the workspace and imports the same bundle back", async ({ page }) => {
  await page.goto("/?admin=1", { waitUntil: "networkidle" });

  // Persist one project so the exported bundle is non-trivial.
  await page.getByRole("button", { name: "Load example" }).click();
  await expect(
    page.getByText("Example loaded - click Run analysis to see results").first()
  ).toBeVisible();
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  await expect(page.getByText("Project saved").first()).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export workspace JSON" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toContain("ab-test-workspace-");
  const bundlePath = await download.path();
  if (!bundlePath) throw new Error("Workspace export did not produce a local file.");
  const workspaceBundle = JSON.parse(readFileSync(bundlePath, "utf8")) as {
    projects?: unknown[];
  };
  const importedProjectCount = workspaceBundle.projects?.length ?? 0;
  expect(importedProjectCount).toBeGreaterThan(0);

  // The Import button clicks a hidden file input; drive the input directly.
  await page
    .locator('input[type="file"][aria-label="Import workspace file"]')
    .setInputFiles(bundlePath);
  await expect(page.getByText(/Validated workspace backup/).first()).toBeVisible({
    timeout: 20000
  });
  await expect(
    page.getByText(
      new RegExp(`Imported workspace backup: ${String(importedProjectCount)} project\\(s\\)`)
    ).first()
  ).toBeVisible();
});
