// Scenario e2e coverage beyond the canonical smoke flow (audit G-09 follow-up):
// locale switching incl. RTL, workspace export→import roundtrip, webhook CRUD.
// Uses the same backend-served build as e2e-smoke.spec.ts; runs serially (workers: 1).

import { readFileSync } from "node:fs";
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { interruptModule } from "./interruptedModule";
import type { AnalysisResponse, DecisionReadoutResponse, ExperimentInput, MultiProjectComparisonResponse, ProjectRecord, ResultsRequest } from "../lib/generated/api-contract";

// The backend outlives Playwright workers, including retries and --repeat-each runs.
function projectNameForAttempt(name: string) {
  const { repeatEachIndex, retry } = test.info();
  return `${name} ${repeatEachIndex}-${retry}`;
}

test("keeps keyboard navigation inside the template gallery and restores focus on Escape", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("region", { name: "Onboarding" }).getByRole("button", { name: /^New experiment/ }).click();
  const opener = page.getByRole("button", { name: "Start from template" });
  await opener.click();
  const gallery = page.getByRole("dialog", { name: "Experiment templates" });
  const close = gallery.getByRole("button", { name: "Close" });
  const lastChoice = gallery.getByRole("button", { name: /^Use template / }).last();
  await expect(lastChoice).toBeVisible();
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(lastChoice).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  await page.keyboard.press("/");
  await expect(close).toBeFocused();
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(gallery).toHaveCount(0);
  await expect(opener).toBeFocused();
});

test("switches locale to Russian and Arabic RTL and persists the choice", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Plan your A/B experiment" })).toBeVisible();

  // The select keeps its class across locales while its aria-label is translated,
  // so the class is the stable handle here.
  const languageSelect = page.locator("select.lang-select");
  const expectBrandOrder = async () => {
    const letters = page.locator(".brand-mark > span");
    await expect(letters).toHaveText(["A", "B"]);
    const [a, b] = await letters.evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().left));
    expect(a).toBeLessThan(b);
  };

  await languageSelect.selectOption("ru");
  await expect(page.getByRole("heading", { name: "Спланируйте A/B-эксперимент" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expectBrandOrder();

  await languageSelect.selectOption("ar");
  await expect(page.getByRole("heading", { name: "خطط لتجربة A/B الخاصة بك" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expectBrandOrder();

  // Only an actual edit creates a browser draft.
  await page.getByRole("button", { name: /^تجربة جديدة/ }).click();
  const projectName = page.locator("#project-project_name");
  await projectName.fill("تجربة المتجر");
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { name: "سياق المشروع" })).toBeVisible();
  await expect(projectName).toHaveValue("تجربة المتجر");
  await expectBrandOrder();

  await languageSelect.selectOption("en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { name: "Project context" })).toBeVisible();
  await expectBrandOrder();
});

async function openExampleSetup(page: Page) {
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await next.click();
}

test("keeps a single planned method when switching between Fisher and TOST", async ({ page }) => {
  await openExampleSetup(page);
  await page.getByRole("button", { name: "Next", exact: true }).click();
  const metric = page.locator("#metrics-metric_type");
  const method = page.locator("#metrics-planned_test");
  await method.selectOption("fisher_exact");
  await expect(method).toHaveCount(1);
  await expect(method).toHaveValue("fisher_exact");
  await metric.selectOption("continuous");
  await expect(method).toHaveValue("z_test");
  await method.selectOption("tost");
  await expect(method).toHaveCount(1);
  await expect(method).toHaveValue("tost");
  await expect(page.locator("#metrics-equivalence_margin_pct")).toBeVisible();
  await metric.selectOption("ratio");
  await expect(method).toHaveCount(0);
  await expect(page.locator("#metrics-equivalence_margin_pct")).toHaveCount(0);
});

test("keeps guardrail focus while typing and submits the corrected metrics", async ({ page }) => {
  await openExampleSetup(page);
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await page.getByRole("button", { name: "Add guardrail metric" }).click();
  const name = page.getByLabel("Guardrail metric name 3");
  await name.focus();
  await page.keyboard.type("Payment retries");
  await expect(name).toBeFocused();
  await expect(name).toHaveValue("Payment retries");

  const firstRate = page.getByLabel("Guardrail baseline rate 1");
  const newRate = page.getByLabel("Guardrail baseline rate 3");
  const issue = "Binary guardrails require a baseline % between 0 and 100.";
  const error = page.locator(".field").filter({ has: newRate }).getByText(issue, { exact: true });
  await firstRate.fill("100");
  await expect(firstRate).toHaveAttribute("aria-invalid", "true");
  await expect(newRate).toHaveAttribute("aria-invalid", "true");
  await expect(firstRate).toHaveAccessibleDescription(issue);
  await expect(newRate).toHaveAccessibleDescription(issue);
  await expect(page.getByRole("alert").getByText(issue, { exact: true })).toHaveCount(1);
  await expect(error).toHaveCount(1);
  await firstRate.fill("2.4");
  await expect(firstRate).not.toHaveAttribute("aria-invalid", "true");
  await expect(firstRate).toHaveAccessibleDescription("");
  await expect(newRate).toHaveAccessibleDescription(issue);
  await expect(error).toBeVisible();
  await newRate.fill("3.5");
  await expect(page.getByText(issue, { exact: true })).toHaveCount(0);
  await page.getByLabel("Guardrail tolerance margin percent 3").fill("0");
  await page.getByLabel("Guardrail harm direction 3").selectOption("decrease_is_bad");
  await next.click();
  await next.click();
  await expect(page.getByText(/Payment retries \(binary, baseline 3\.5%, decrease is harmful, tolerance 0%\)/)).toBeVisible();
  const analyze = page.waitForResponse("**/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyze;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON().metrics.guardrail_metrics).toMatchObject([
    { name: "Payment error rate", baseline_rate: 2.4 },
    { name: "Refund value", baseline_mean: 18, std_dev: 6.5 },
    { name: "Payment retries", metric_type: "binary", baseline_rate: 3.5, direction: "decrease_is_bad", non_inferiority_margin_pct: 0 }
  ]);
});

test("keeps a long imported draft name and its close button on screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/");
  const name = "demo-" + "LongFileName".repeat(15) + ".json";
  await page.getByLabel("Import draft file").setInputFiles({
    name, mimeType: "application/json",
    buffer: readFileSync(new URL("../fixtures/sample-project.json", import.meta.url))
  });
  const notice = page.getByRole("status").filter({ hasText: name });
  for (const lang of ["en", "ar"]) {
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(notice).toBeInViewport({ ratio: 1, timeout: 1500 });
    expect(await notice.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    await expect(notice.getByRole("button")).toBeInViewport({ ratio: 1 });
  }
  await notice.getByRole("button").click({ timeout: 1500 });
  await expect(notice).toHaveCount(0, { timeout: 1000 });
});

test("keeps the current draft when a file has invalid UTF-8 and accepts a valid retry", async ({ page }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const key = "ab-test-research-designer:draft:v1";
  const savedDraft = () => page.evaluate(key => localStorage.getItem(key), key);
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example" }).click();
  const title = page.locator("#project-project_name");
  await title.fill("Current draft");
  await expect.poll(savedDraft).toContain("Current draft");
  const before = await savedDraft();

  const input = page.getByLabel("Import draft file");
  draft.project.project_name = "Draft \uFFFD";
  const valid = Buffer.from("\uFEFF" + JSON.stringify(draft));
  const damaged = Buffer.from(valid);
  const marker = damaged.indexOf("\uFFFD");
  expect(marker).toBeGreaterThan(0);
  damaged[marker] = 0xff;
  const file = { name: "draft.json", mimeType: "application/json" };
  await input.setInputFiles({ ...file, buffer: damaged });
  await expect(page.getByRole("alert").filter({ hasText: "Choose a draft file saved in UTF-8. Your current draft is unchanged." }).first()).toBeVisible();
  await expect(title).toHaveValue("Current draft");
  expect(await savedDraft()).toBe(before);
  await input.setInputFiles({ ...file, buffer: valid });
  await expect(title).toHaveValue(draft.project.project_name);
  await expect.poll(savedDraft).toContain(draft.project.project_name);
});

test("keeps the newest draft error visible and earlier errors reachable by keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 360 });
  await page.goto("/");
  const input = page.getByLabel("Import draft file");
  const errors = page.locator('[role="alert"][aria-live="assertive"]');
  for (let i = 0; i < 6; i++) {
    await input.setInputFiles({ name: "bad.json", mimeType: "application/json", buffer: Buffer.from("{") });
    await expect(errors).toHaveCount(i + 1);
  }
  await expect(errors.last().getByRole("button")).toBeInViewport({ ratio: 1 });
  const first = errors.first().getByRole("button");
  await first.focus();
  await expect(first).toBeInViewport({ ratio: 1, timeout: 1500 });
  await page.keyboard.press("Enter");
  await expect(errors).toHaveCount(5);
});

test("shows errors on review before an imported draft has been edited", async ({ page }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Imported event counts";
  draft.metrics.metric_type = "count";
  draft.metrics.exposure_per_user = 0;
  await page.goto("/?admin=1");
  await page.getByLabel("Import draft file").setInputFiles({
    name: "event-counts.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(draft))
  });
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  const next = page.getByRole("button", { name: "Next", exact: true });
  for (let step = 0; step < 5; step++) await next.click();
  await expect(page.getByRole("heading", { name: "Review inputs" })).toBeVisible();
  const error = page.getByRole("alert").getByText("Exposure per user must be greater than 0.", { exact: true });
  await expect(error).toBeVisible();
  const back = page.getByRole("button", { name: "Back", exact: true });
  await back.click();
  await back.click();
  const preview = page.waitForResponse("**/api/v1/calculate");
  await page.locator("#metrics-exposure_per_user").fill("1.5");
  const calculation = await preview;
  expect(calculation.status()).toBe(200);
  expect((await calculation.json()).calculation_summary.planned_test).toBe("poisson_rate");
  await next.click();
  await next.click();
  await expect(page.getByRole("heading", { name: "Review inputs" })).toBeVisible();
  await expect(error).toHaveCount(0);
  const analyze = page.waitForResponse("**/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyze;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON().metrics).toMatchObject({
    metric_type: "count", planned_test: null, exposure_per_user: 1.5
  });
  expect((await response.json()).calculations.calculation_summary.planned_test).toBe("poisson_rate");
});

test("repairs an imported monitoring plan without adding example metrics", async ({ page }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Imported monitoring plan";
  draft.constraints.n_looks = 21;
  delete draft.metrics.guardrail_metrics;
  delete draft.metrics.secondary_metrics;
  delete draft.metrics.expected_uplift_pct;
  delete draft.additional_context;
  await page.goto("/?admin=1");
  await page.getByLabel("Import draft file").setInputFiles({
    name: "monitoring.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ schema_version: 1, payload: draft }))
  });
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  const next = page.getByRole("button", { name: "Next", exact: true });
  for (let step = 0; step < 3; step++) await next.click();
  await expect(page.getByRole("button", { name: "Add guardrail metric" })).toBeVisible();
  await expect(page.locator("#guardrail-metric-name-1")).toHaveCount(0);
  await next.click();
  const looks = page.locator("#constraints-n_looks");
  await expect(looks).toHaveAttribute("aria-invalid", "true");
  await expect(looks).toHaveValue("");
  await looks.selectOption("6");
  await expect(looks).not.toHaveAttribute("aria-invalid", "true");
  await next.click();
  await expect(page.getByRole("listitem").filter({ hasText: "Planned analyses including the final analysis: 6" })).toBeVisible();
  const analyzed = page.waitForResponse("**/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyzed;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({
    constraints: { n_looks: 6 },
    metrics: { guardrail_metrics: [], secondary_metrics: [], expected_uplift_pct: null },
    additional_context: { llm_context: "" }
  });
  expect((await response.json()).calculations.sequential_boundaries).toHaveLength(6);
});

test("preserves the cluster plan after malformed draft imports and explains both errors in Russian", async ({ page }) => {
  const draft = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  Object.assign(draft.setup, { randomization_unit: " cluster ", avg_cluster_size: "12", icc: "0.08" });
  draft.constraints.credibility = "0.95";
  await page.goto("/?admin=1&lang=ru");
  const input = page.getByLabel("Импортировать файл черновика");
  const upload = (content: string) => input.setInputFiles({
    name: "cluster.json", mimeType: "application/json", buffer: Buffer.from(content)
  });
  await upload(JSON.stringify(draft));
  const name = page.locator("#project-project_name");
  await name.fill("Кластерный эксперимент");
  const errors = page.locator('[role="alert"][aria-live="assertive"]');
  await upload("{");
  await expect(errors).toHaveCount(1);
  expect(await errors.first().textContent()).toContain("В файле черновика ошибка синтаксиса JSON.");
  draft.constraints.credibility = [0.95];
  await upload(JSON.stringify({ payload: draft }));
  await expect(errors).toHaveCount(2);
  expect(await errors.last().textContent()).toContain("Структура или типы данных в JSON не соответствуют формату эксперимента.");
  draft.constraints.credibility = 0.95;
  draft.metrics.secondary_metrics = ["refunds", { name: "orders" }];
  await upload(JSON.stringify(draft));
  await expect(errors).toHaveCount(3);
  expect(await errors.last().textContent()).toContain("Структура или типы данных в JSON не соответствуют формату эксперимента.");
  await expect(name).toHaveValue("Кластерный эксперимент");
  const next = page.getByRole("button", { name: "Далее", exact: true });
  await next.click();
  const preview = page.waitForResponse("**/api/v1/calculate");
  await next.click();
  await expect(page.locator("#setup-randomization_unit")).toHaveValue("cluster");
  await expect(page.locator("#setup-avg_cluster_size")).toHaveValue("12");
  await expect(page.locator("#setup-icc")).toHaveValue("0.08");
  const response = await preview;
  expect(response.status()).toBe(200);
  const cluster = { randomization_unit: "cluster", avg_cluster_size: 12, icc: 0.08 };
  expect(response.request().postDataJSON()).toMatchObject({ ...cluster, credibility: 0.95 });
  for (let step = 0; step < 3; step++) await next.click();
  const analyzed = page.waitForResponse("**/api/v1/analyze");
  await page.getByRole("button", { name: "Запустить анализ", exact: true }).click();
  const result = await analyzed;
  expect(result.status()).toBe(200);
  expect(result.request().postDataJSON()).toMatchObject({
    project: { project_name: "Кластерный эксперимент" }, setup: cluster, constraints: { credibility: 0.95 },
    metrics: { secondary_metrics: ["add_to_cart_rate"] }
  });
  expect((await result.json()).calculations.clusters_per_variant).toBeGreaterThan(0);
});

test("keeps localized metric errors after review and clears them when corrected", async ({ page }) => {
  await openExampleSetup(page);
  await page.getByRole("button", { name: "Next", exact: true }).click();
  const metric = page.locator("#metrics-metric_type");
  const std = page.locator("#metrics-std_dev");
  const stdField = page.locator(".field").filter({ has: std });
  await metric.selectOption("ratio");
  await std.fill("0");
  await std.blur();
  await expect(stdField).toContainText("Ratio metrics require a positive std dev.");
  await expect(std).toHaveAccessibleDescription("Ratio metrics require a positive std dev.");
  await page.locator("select.lang-select").selectOption("ru");
  const issue = "Для метрики-отношения стандартное отклонение должно быть больше 0.";
  await expect(stdField).toContainText(issue);
  const next = page.getByRole("button", { name: "Далее", exact: true });
  await next.click();
  await next.click();
  await expect(page.getByRole("heading", { name: "Проверка данных" })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: issue })).toBeVisible();
  const back = page.getByRole("button", { name: "Назад", exact: true });
  await back.click();
  await back.click();
  await expect(stdField).toContainText(issue);
  await expect(std).toHaveAttribute("aria-invalid", "true");
  await expect(std).toHaveAccessibleDescription(issue);
  await metric.selectOption("count");
  await expect(page.getByText(issue, { exact: true })).toHaveCount(0);
  const exposure = page.locator("#metrics-exposure_per_user");
  const exposureField = page.locator(".field").filter({ has: exposure });
  await exposure.fill("0");
  await exposure.blur();
  await expect(exposureField).toContainText("Экспозиция на пользователя должна быть больше 0.");
  await expect(exposure).toHaveAccessibleDescription("Экспозиция на пользователя должна быть больше 0.");
  await exposure.fill("1.5");
  await expect(exposure).not.toHaveAttribute("aria-invalid", "true");
  await expect(exposure).toHaveAccessibleDescription("");
  await expect(exposureField).not.toContainText("Экспозиция на пользователя должна быть больше 0.");
});

test("repairs a Bayesian precision entry after switching to frequentist planning", async ({ page }) => {
  await openExampleSetup(page);
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await next.click();
  await page.getByRole("radio", { name: /Bayesian/ }).check();
  const precision = page.locator("#constraints-desired_precision");
  await precision.fill("-1");
  await page.getByRole("radio", { name: /Frequentist/ }).check();
  await expect(precision).toHaveAttribute("aria-invalid", "true");
  await expect(page.locator(".field").filter({ has: precision })).toContainText("Desired precision must be greater than 0.");
  await expect(precision).toHaveAccessibleDescription("Desired precision must be greater than 0.");
  await expect(page.locator("#constraints-credibility")).toHaveCount(0);
  await precision.fill("");
  await precision.pressSequentially("0.125");
  await expect(precision).toHaveValue("0.125");
  await next.click();
  const analyzed = page.waitForResponse(response =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyzed;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON().constraints).toMatchObject({ analysis_mode: "frequentist", desired_precision: 0.125 });
});

test("runs a fixed-horizon design with a small alpha and shows the adjusted level", async ({ page }) => {
  await openExampleSetup(page);
  await page.locator("#setup-variants_count").fill("3");
  await page.locator("#setup-traffic_split").fill("1,1,1");
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await next.click();
  await page.locator("#metrics-alpha").fill("1e-17");
  await next.click();
  const analyzed = page.waitForResponse(response =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyzed;
  expect(response.status()).toBe(200);
  const analysis = await response.json() as AnalysisResponse;
  expect(analysis.calculations.calculation_summary).toMatchObject({ alpha: 1e-17, adjusted_alpha: 5e-18 });
  const summary = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Calculation summary" }) });
  await expect(summary.getByText(/Alpha: 1e-17/i)).toBeVisible();
  await expect(summary.getByText(/Adjusted alpha: 5e-18/i)).toBeVisible();
});

test("separates CUPED savings from variance in a sequential cluster design", async ({ page }) => {
  await openExampleSetup(page);
  await page.locator("#setup-randomization_unit").selectOption("cluster");
  await page.locator("#setup-avg_cluster_size").fill("1.4");
  await page.locator("#setup-icc").fill("0");
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await page.locator("#metrics-metric_type").selectOption("continuous");
  await page.locator("#metrics-baseline_value").fill("100");
  await page.locator("#metrics-mde_pct").fill("5");
  await page.locator("#metrics-std_dev").fill("5.6");
  await page.locator("#metrics-cuped_enabled").check();
  await page.locator("#metrics-cuped_pre_experiment_std").fill("5.6");
  await page.locator("#metrics-cuped_correlation").fill("-0.8");
  await next.click();
  await page.locator("#constraints-n_looks").selectOption("5");
  await page.getByRole("button", { name: "Back", exact: true }).click();
  const preview = page.locator(".live-preview-panel");
  await expect(preview).toContainText("64% variance reduction");
  await expect(preview).toContainText("15 clusters of ~1.4 per arm");
  await next.click();
  await next.click();
  const analyzed = page.waitForResponse(response =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyzed;
  expect(response.status()).toBe(200);
  const { calculations, report }: AnalysisResponse = await response.json();
  expect(calculations.results.sample_size_per_variant).toBe(20);
  expect(calculations.sequential_adjusted_sample_size).toBe(21);
  expect(report.calculations.clusters_per_variant).toBe(15);
  expect(calculations.cuped_sample_size_per_variant).toBe(8);
  await expect(page.getByText("-60% sample size", { exact: true })).toBeVisible();
  await expect(page.getByText(/CUPED coefficient theta = -0.8 /)).toBeVisible();
});

test("runs a Bayesian design with exact numeric targets entered beyond the sliders", async ({ page }) => {
  await openExampleSetup(page);
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await page.locator("#metrics-mde_pct").fill("22.125");
  await next.click();
  await page.locator("#metrics-power").fill("0.99525");
  await page.getByRole("radio", { name: /Bayesian/ }).check();
  await page.locator("#constraints-desired_precision").fill("0.125");
  const credibility = page.locator("#constraints-credibility");
  await credibility.fill("");
  await credibility.pressSequentially("0.9999999999999999");
  await expect(credibility).toHaveValue("0.9999999999999999");
  await expect(page.getByText("99.99999999999999%", { exact: true })).toBeVisible();
  await expect(page.getByRole("slider", { name: /Credibility/ })).toHaveAttribute("aria-valuetext", "99%");
  await next.click();
  const analyzed = page.waitForResponse(response =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/analyze");
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const response = await analyzed;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({
    metrics: { mde_pct: 22.125, power: 0.99525 },
    constraints: { desired_precision: 0.125, credibility: 0.9999999999999999 }
  });
  const posterior = page.getByRole("region", { name: /^Bayesian posterior/ });
  await interruptModule(page, "PosteriorPlot", async () => {
    await page.getByRole("button", { name: /^Bayesian posterior/ }).click();
    await expect(posterior.getByRole("status")).toContainText("Loading chart", { timeout: 4000 });
  }, "resume");
  await expect(posterior.getByText(/Target sample size:/)).toContainText("99.99999999999999% credibility and 0.125 pp");
  const area = posterior.locator("path.recharts-area-area").first();
  await expect.poll(() => area.evaluate(path => (path as SVGPathElement).getBBox().height)).toBeGreaterThan(1);
  await expect(posterior.getByRole("status")).toHaveCount(0);
});

test("marks the live estimate as updating as soon as daily traffic changes", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-01-01T12:00:00Z") });
  await openExampleSetup(page);
  const preview = page.locator(".live-preview-panel");
  const duration = preview.locator(".live-preview-card").filter({ hasText: "Estimated duration" }).locator(".preview-value");
  await expect(duration).toContainText("days");
  const initialDuration = await duration.innerText();

  // Freeze the debounce so the previous estimate and its status can be inspected together.
  await page.clock.pauseAt(new Date("2026-01-01T13:00:00Z"));
  await page.locator("#setup-expected_daily_traffic").fill("24000");
  await expect(preview.getByText("Updating", { exact: true })).toBeVisible({ timeout: 2000 });
  await expect(duration).toHaveText(initialDuration);
  const recalculation = page.waitForResponse("**/api/v1/calculate");
  await page.clock.runFor(500);
  const response = await recalculation;
  expect(response.ok()).toBe(true);
  const { results } = await response.json();
  expect(results.estimated_duration_days).toBeLessThan(parseInt(initialDuration, 10));
  await expect(duration).toHaveText(`${results.estimated_duration_days} days`);
  await expect(preview.getByText("Updating", { exact: true })).toHaveCount(0);
});

test("labels the live sample estimate for balanced and unequal traffic", async ({ page }) => {
  await openExampleSetup(page);
  const preview = page.locator(".live-preview-panel");
  const split = page.locator("#setup-traffic_split");
  await expect(preview.getByText("users / variant", { exact: true })).toBeVisible();

  const calculation = page.waitForResponse(response =>
    response.url().endsWith("/api/v1/calculate") && response.request().postDataJSON().traffic_split[0] === 4);
  await split.fill("4,1");
  expect((await calculation).status()).toBe(200);
  await expect(preview.getByText("Average per variant", { exact: true })).toBeVisible();
  await expect(preview.getByText("users / variant on average", { exact: true })).toBeVisible();
});

test("validates whole-number traffic and allocation weights before calculating", async ({ page }) => {
  await openExampleSetup(page);
  const traffic = page.locator("#setup-expected_daily_traffic");
  const split = page.locator("#setup-traffic_split");
  const preview = page.locator(".live-preview-panel");
  await expect(preview.getByText("Estimated duration")).toBeVisible();
  const sent: { expected_daily_traffic: number; traffic_split: number[] }[] = [];
  page.on("request", req => {
    if (req.method() === "POST" && req.url().endsWith("/api/v1/calculate")) {
      sent.push(req.postDataJSON());
    }
  });
  await traffic.fill("12000.5");
  await split.fill("50.5,49.5");
  await split.blur();
  await expect(traffic).toHaveAttribute("aria-invalid", "true", { timeout: 2000 });
  await expect(split).toHaveAttribute("aria-invalid", "true");
  await expect(preview.getByText("Estimated duration")).toHaveCount(0);

  await traffic.fill("12001");
  const recalculation = page.waitForResponse("**/api/v1/calculate");
  await split.fill("51,49");
  expect((await recalculation).ok()).toBe(true);
  await expect(preview.getByText("Estimated duration")).toBeVisible();
  await expect(traffic).not.toHaveAttribute("aria-invalid", "true");
  await expect(split).not.toHaveAttribute("aria-invalid", "true");
  expect(sent).toEqual([expect.objectContaining({ expected_daily_traffic: 12001, traffic_split: [51, 49] })]);
});

test("resumes the live preview at ten variants after an unsupported eleven-way split", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-01-01T12:00:00Z") });
  await openExampleSetup(page);
  const preview = page.locator(".live-preview-panel");
  await expect(preview.getByText("Estimated duration")).toBeVisible();
  await page.clock.pauseAt(new Date("2026-01-01T13:00:00Z"));
  const counts: number[] = [];
  page.on("request", req => {
    if (req.method() === "POST" && req.url().endsWith("/api/v1/calculate")) {
      counts.push(req.postDataJSON().variants_count);
    }
  });
  const variants = page.locator("#setup-variants_count");
  const split = page.locator("#setup-traffic_split");
  await variants.fill("11");
  await split.fill(Array(11).fill("1").join(","));
  await expect(variants).toHaveAttribute("aria-invalid", "true");
  await page.clock.runFor(500);
  const calculated = page.waitForResponse(response =>
    response.url().endsWith("/api/v1/calculate") && response.request().postDataJSON().variants_count === 10);
  await variants.fill("10");
  await split.fill(Array(10).fill("1").join(","));
  await page.clock.runFor(500);
  expect((await calculated).ok()).toBe(true);
  await expect(preview.getByText("Estimated duration")).toBeVisible();
  expect(counts).toEqual([10]);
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
  await interruptModule(page, "BanditRegretChart", async () => {
    await run.click();
    await expect(panel.getByRole("status")).toContainText("Loading chart", { timeout: 4000 });
  }, "resume");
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
  await expect(panel.getByRole("status")).toHaveCount(0);
});

async function openExampleReport(page: Page) {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
}

test("loads manual analyzers and charts on first use and retains collapsed inputs", async ({ page }) => {
  const downloads: string[] = [];
  page.on("request", request => {
    const name = new URL(request.url()).pathname.split("/").pop() ?? "";
    if (/^(?:\w+ResultsSection|CartesianChart|PowerCurveChart|SequentialBoundaryChart|PosteriorPlot)-.*\.js$/.test(name)) {
      downloads.push(name);
    }
  });
  await openExampleReport(page);
  await expect(page.getByRole("button", { name: /^Power curve/ })).toContainText(/\d+ cells?/);
  await expect(page.locator("#results-control-users")).toBeEditable();
  expect(downloads).toEqual([]);

  const toggle = page.getByRole("button", { name: /^Ratio metric/ });
  await toggle.click();
  const numerators = page.getByLabel("Control — numerators");
  await numerators.fill("1\n3");
  await toggle.click();
  await expect(numerators).toBeHidden();
  await toggle.click();
  await expect(numerators).toHaveValue("1\n3");
  expect(downloads).toEqual([expect.stringMatching(/^RatioResultsSection-/)]);
});

test("keeps manual results editable when a second analyzer cannot load", async ({ page }) => {
  const users = page.locator("#results-control-users");
  const ratio = page.getByRole("region", { name: /^Ratio metric/ });
  await interruptModule(page, "RatioResultsSection", async () => {
    await openExampleReport(page);
    await users.fill("137");
    await page.getByRole("button", { name: /^Ratio metric/ }).click();
    await expect(ratio.getByRole("status")).toContainText("Loading results", { timeout: 4000 });
  });

  const alert = ratio.getByRole("alert");
  await expect(alert).toContainText("Copy any unsaved results");
  await expect(ratio.getByRole("status")).toHaveCount(0);
  await expect(users).toHaveValue("137");
  await users.fill("138");
  await alert.getByRole("button", { name: "Reload page" }).click();
  const confirm = alert.getByRole("button", { name: /Sure\?/ });
  await expect(confirm).toBeVisible();
  await confirm.press("Escape");
  await expect(confirm).toHaveCount(0);
  await expect(users).toHaveValue("138");

  await alert.getByRole("button", { name: "Reload page" }).click();
  await page.evaluate(() => localStorage.setItem("ab-test-research-designer:draft:v1", '{"schema_version":2}'));
  await confirm.click();
  await expect(alert.getByRole("button", { name: "Export draft JSON" })).toBeVisible();
  await expect(users).toHaveValue("138");
});

test("keeps the observed data form usable when the test chooser cannot load", async ({ page }) => {
  const observed = page.getByRole("region", { name: /^Observed results/ });
  await interruptModule(page, "TestChooser", async () => {
    await openExampleReport(page);
    await expect(observed.getByRole("status")).toContainText("Loading results", { timeout: 4000 });
    await observed.locator("#results-control-users").fill("249");
  });
  await expect(observed.getByRole("alert").getByRole("button", { name: "Reload page" })).toBeVisible();
  await expect(observed.getByRole("status")).toHaveCount(0);
  await expect(observed.locator("#results-control-users")).toHaveValue("249");
  await observed.locator("#results-control-users").fill("250");
  await expect(observed.locator("#results-control-users")).toHaveValue("250");
  await expect(observed.getByRole("button", { name: "Analyze results" })).toBeEnabled();
});

async function expectUncovered(target: Locator) {
  const overlap = () => target.evaluate(el => {
    const box = el.getBoundingClientRect();
    const top = document.querySelector(".topbar")!.getBoundingClientRect().bottom;
    const notices = Array.from(document.querySelectorAll('[role="alert"][aria-live="polite"]:has(> [data-type])'));
    const bottom = Math.min(innerHeight, ...notices.map(notice => notice.getBoundingClientRect())
      .filter(rect => rect.left < box.right && rect.right > box.left).map(rect => rect.top));
    return Math.max(0, top - box.top, -box.top, box.bottom - bottom);
  });
  // Tab can start a smooth scroll. Keep this shorter than the open-project notice.
  await expect.poll(overlap, { message: `Obscured pixels in ${target}`, timeout: 1800 }).toBeLessThanOrEqual(1);
}

async function verifyTableArrows(page: Page, table: Locator, previous: Locator, rtl: boolean) {
  const scroller = table.locator("..");
  const step = page.locator('button[data-step-index][aria-current="step"]');
  const before = await step.getAttribute("data-step-index");
  const column = await table.locator("tbody td").first().evaluate(cell => cell.getBoundingClientRect().width);
  await scroller.evaluate(el => { el.scrollLeft = 0; });
  await previous.press("Tab");
  await expect(scroller).toBeFocused();
  await expect(scroller).toHaveAccessibleName(/\S/);
  await expectUncovered(scroller);
  const offset = () => scroller.evaluate(el => Math.abs(el.scrollLeft));
  await page.keyboard.press(rtl ? "ArrowLeft" : "ArrowRight");
  await expect.poll(offset, { timeout: 2500 }).toBeGreaterThanOrEqual(column - 1);
  await expect(scroller).toBeFocused();
  await expect(step).toHaveAttribute("data-step-index", before!);
  await page.keyboard.press(rtl ? "ArrowRight" : "ArrowLeft");
  await expect.poll(offset, { timeout: 2500 }).toBeLessThanOrEqual(1);
  await expect(scroller).toBeFocused();
  await expect(step).toHaveAttribute("data-step-index", before!);
  await page.keyboard.press("Shift+Tab");
  await expect(previous).toBeFocused();
}

test("keeps MDE labels visible at the last power on narrow screens in both directions", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", request => {
    if (request.url().endsWith("/sensitivity")) requests.push(request.url());
  });
  await openExampleReport(page);
  const grid = page.locator("#stage-planning table").filter({ has: page.getByRole("columnheader", { name: "MDE", exact: true }) });
  await expect(grid).toBeVisible();
  await page.setViewportSize({ width: 360, height: 780 });
  const firstRow = grid.locator("tbody tr").first().locator("th, td");
  const english = await firstRow.allTextContents();
  for (const lang of ["ru", "ar", "es", "en"]) {
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    const actual = await grid.evaluate(element => {
      const scroller = element.parentElement!;
      const rtl = getComputedStyle(element).direction === "rtl";
      const end = (rtl ? -1 : 1) * (scroller.scrollWidth - scroller.clientWidth);
      const frame = scroller.getBoundingClientRect();
      // A clipped suffix (e.g. "4d" from "133,214d") can look like a complete duration.
      const wholeColumns = [0, end / 2, end].map(offset => {
        scroller.scrollLeft = offset;
        const pinned = element.querySelector("tbody th")!.getBoundingClientRect();
        const left = rtl ? frame.left : pinned.right;
        const right = rtl ? pinned.left : frame.right;
        return Array.from(element.querySelectorAll("tbody tr:first-child td")).every(cell => {
          const box = cell.getBoundingClientRect();
          const exposed = Math.min(box.right, right) - Math.max(box.left, left);
          return exposed <= 1 || exposed >= box.width - 1;
        });
      });
      const visible = (selector: string) => {
        const bounds = element.querySelector(selector)!.getBoundingClientRect();
        return bounds.left >= frame.left - 1 && bounds.right <= frame.right + 1;
      };
      const label = element.querySelector("tbody th")!.getBoundingClientRect();
      const last = element.querySelector("tbody td:last-child")!.getBoundingClientRect();
      return {
        wholeColumns,
        scrolled: Math.abs(scroller.scrollLeft) > 0,
        pageFits: document.documentElement.scrollWidth <= innerWidth,
        mde: visible("thead th:first-child"),
        label: visible("tbody th"),
        separate: label.right <= last.left + 1 || last.right <= label.left + 1,
        lastPower: visible("thead th:last-child"),
        lastValue: visible("tbody td:last-child")
      };
    });
    expect.soft(actual, lang).toEqual({
      wholeColumns: [true, true, true],
      scrolled: true, pageFits: true, mde: true, label: true, separate: true, lastPower: true, lastValue: true
    });
    if (lang === "ru" || lang === "ar") {
      await verifyTableArrows(page, grid, page.locator('button[aria-controls="report-export-menu"]'), lang === "ar");
    }
    if (lang === "en") expect(await firstRow.allTextContents()).toEqual(english);
  }
  expect(requests).toHaveLength(1);
});

test("keeps power curve data and manual inputs available when its chart fails to load", async ({ page }) => {
  await openExampleReport(page);
  const field = page.locator("#results-control-users");
  const toggle = page.getByRole("button", { name: /^Power curve.*\d+ cells?/ });
  const curve = page.getByRole("region", { name: /^Power curve/ });
  const chartExport = curve.getByRole("group", { name: "Chart export options" });
  const reportExport = page.getByRole("button", { name: "Export", exact: true });
  await interruptModule(page, "PowerCurveChart", async () => {
    await toggle.click();
    await expect.soft(curve.getByRole("status")).toContainText("Loading chart", { timeout: 4000 });
    expect.soft(await curve.getByRole("img").count()).toBe(0);
    expect.soft(await chartExport.count()).toBe(0);
    await expect(reportExport).toBeEnabled();
    await field.fill("137");
  });

  const alert = curve.getByRole("alert");
  await expect(alert).toContainText("Chart unavailable");
  await expect.soft(field).toBeFocused({ timeout: 1500 });
  await expect(curve.getByRole("status")).toHaveCount(0);
  await expect(curve.getByRole("img")).toHaveCount(0);
  await expect(chartExport).toHaveCount(0);
  await expect(reportExport).toBeEnabled();
  const raw = alert.locator("pre");
  const cells = JSON.parse(await raw.innerText());
  expect(cells[0]).toMatchObject({ mde: expect.any(Number), power: expect.any(Number), sample_size_per_variant: expect.any(Number) });
  await expect(toggle).toContainText(String(cells.length));
  await page.setViewportSize({ width: 320, height: 720 });
  expect.soft(await raw.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  expect.soft(await raw.evaluate(node => node.clientHeight)).toBeLessThanOrEqual(360);
  const reload = alert.getByRole("button", { name: "Reload page" });
  await reload.press("Tab");
  await expect(raw).toBeFocused();
  await page.keyboard.press("End");
  await expect.poll(() => raw.evaluate(node =>
    node.scrollHeight - node.scrollTop - node.clientHeight
  )).toBeLessThanOrEqual(1);
  expect(JSON.parse(await raw.innerText())).toEqual(cells);
  await expect(field).toHaveValue("137");
  await expect(alert).toContainText("Copy any unsaved results");
  const confirm = alert.getByRole("button", { name: /Sure\?/ });
  await reload.click();
  await confirm.press("Escape");
  await expect(field).toHaveValue("137");
  await field.fill("138");
  await reload.click();
  await Promise.all([page.waitForEvent("load"), confirm.click()]);
  await expect(page.locator("#project-project_name")).toHaveValue("Checkout redesign");
  // The draft restores before diagnostics enable the analysis shortcut on this open backend.
  await expect(page.getByRole("button", { name: "Save project", exact: true })).toBeEnabled();
  await page.keyboard.press("Control+Enter");
  await toggle.click();
  await expect(curve.locator("svg.recharts-surface").first()).toBeVisible();
  await expect(chartExport).toBeVisible();
  await expect(curve.getByRole("alert")).toHaveCount(0);
});

test("analyzes observed conversions at a fractional significance threshold", async ({ page }) => {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const toggle = page.getByRole("button", { name: /Observed results/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const panel = page.getByRole("region", { name: /Observed results/ });
  await panel.locator("#results-control-users").fill("1000");
  await panel.locator("#results-treatment-users").fill("1000");
  await panel.locator("#results-control-conversions").fill("100");
  await panel.locator("#results-treatment-conversions").fill("130");
  const alpha = panel.locator("#results-alpha-binary");
  await alpha.fill("0.03548846");
  expect(await alpha.evaluate((field: HTMLInputElement) => field.validity.valid)).toBe(true);

  const response = page.waitForResponse("**/api/v1/results");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  const result = await (await response).json();
  expect(result.is_significant).toBe(true);
  expect(result.p_value).toBeCloseTo(0.03548845046647474, 13);
  const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
  await expect(pCard).toHaveText(String(result.p_value));
  await expect(panel.getByText("96.451154% CI", { exact: true })).toBeVisible();
  await alpha.fill("0.01");
  await expect(pCard).toHaveText(String(result.p_value));

  await panel.locator("#results-treatment-conversions").fill("210");
  const strong = page.waitForResponse("**/api/v1/results");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  const { power_achieved: power } = await (await strong).json();
  expect(power).toBeGreaterThan(0.9995);
  expect(power).toBeLessThan(1);
  await expect(panel.getByText(/^Power achieved/).locator("..").locator("div")).toHaveText(/^0\.999/);
});

async function openLiveConversionProject(
  page: Page, request: APIRequestContext, draft: ExperimentInput,
  usersPerArm: number | [number, number], [control, treatment]: [number, number]
) {
  const created = await request.post("/api/v1/projects", { data: draft });
  await expect(created).toBeOK();
  const { id }: ProjectRecord = await created.json();
  const path = `/api/v1/experiments/${id}`;
  const [controlUsers, treatmentUsers] = typeof usersPerArm === "number" ? [usersPerArm, usersPerArm] : usersPerArm;
  const exposures = Array.from({ length: controlUsers + treatmentUsers }, (_, i) => ({
    user_id: `user-${i}`, variation_index: i < controlUsers ? 0 : 1
  }));
  const conversions = exposures.filter((_, i) => i < control || (i >= controlUsers && i < controlUsers + treatment))
    .map(({ user_id }) => ({ user_id, metric: draft.metrics.primary_metric_name }));
  await expect(await request.post(`${path}/exposures`, { data: { exposures } })).toBeOK();
  await expect(await request.post(`${path}/conversions`, { data: { conversions } })).toBeOK();

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  await page.keyboard.press("Control+Enter");
  return path;
}

async function checkLiveWinProbability(page: Page, path: string, sign: "<" | "=" | ">", cutoff: number) {
  const toggle = page.getByRole("button", { name: /Live experiment/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const live = page.getByRole("region", { name: /Live experiment/ });
  const refresh = live.getByRole("button", { name: "Refresh live stats" });
  await expect(refresh).toBeEnabled();
  // The button can have a stable bounding box while the opening accordion still clips it.
  await expect.poll(() => live.evaluate(region => region.getAnimations().length)).toBe(0);
  const response = page.waitForResponse(`**${path}/live-stats`);
  await refresh.click();
  const probability = (await (await response).json()).comparisons[0].probability_treatment_beats_control;
  const label = (cutoff * 100).toFixed(2);
  expect((probability * 100).toFixed(2)).toBe(label);
  expect(Math.sign(probability - cutoff)).toBe({ "<": -1, "=": 0, ">": 1 }[sign]);
  await expect(live).toContainText(`P(treatment beats control) ${sign} ${label}%`);
  return probability;
}

test("keeps the first few exposures visible in live sample progress and the decision export", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = `First four exposures ${test.info().retry}`;
  draft.metrics.guardrail_metrics = [];
  const path = await openLiveConversionProject(page, request, draft, 2, [1, 1]);
  await checkLiveWinProbability(page, path, "=", 0.5);
  await expect(page.getByRole("region", { name: /Live experiment/ })).toContainText("Fixed-horizon plan: <0.01%");

  const panel = page.getByRole("region", { name: /Decision readout/ });
  const response = page.waitForResponse(`**${path}/decision`);
  await panel.getByRole("button", { name: "Synthesize decision" }).click();
  const decision: DecisionReadoutResponse = await (await response).json();
  expect(decision.verdict).toBe("keep_running");
  const fraction = decision.reasons?.find(reason => reason.code === "info_fraction_incomplete")?.params?.information_fraction;
  expect(fraction).toBeGreaterThan(0);
  expect(fraction).toBeLessThan(0.00005);
  await expect(panel).toContainText("Only <0.01% of the planned sample");

  await page.locator("select.lang-select").selectOption("ru");
  await expect(page.getByText(/собрано <0,01\u00a0% плановой выборки/)).toBeVisible();
  const localized = page.getByRole("region", { name: /Итоговое решение/ });
  const reason = "Собрано лишь <0,01\u00a0% запланированной выборки";
  await expect(localized).toContainText(reason);
  const download = page.waitForEvent("download");
  await localized.getByRole("button", { name: "Скачать .md" }).click();
  const file = await (await download).path();
  if (!file) throw new Error("Missing localized decision download.");
  expect(readFileSync(file, "utf8")).toContain(reason);
});

test("keeps translated stage labels and live results inside narrow report cards", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = projectNameForAttempt("Narrow live results");
  draft.metrics.guardrail_metrics = [];
  await page.setViewportSize({ width: 320, height: 780 });
  const path = await openLiveConversionProject(page, request, draft, 2, [1, 1]);
  await checkLiveWinProbability(page, path, "=", 0.5);
  const live = page.locator("#stage-execution").getByRole("region").filter({ hasText: draft.metrics.primary_metric_name });
  const extraReads: string[] = [];
  page.on("request", req => {
    if (req.url().endsWith("/live-stats")) extraReads.push(req.url());
  });
  for (const lang of ["de", "ru", "fr", "es", "zh", "ar", "en"]) {
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(live).toBeVisible();
    const { results } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    const rate = new Intl.NumberFormat(lang, { style: "percent", numberingSystem: "latn", minimumFractionDigits: 2 }).format(0.5);
    await expect(page.locator("#stage-execution-heading")).toHaveText(results.panel.stages.execution.title);
    await expect(live).toContainText(results.liveStats.srmExplanation.ok);
    // Read raw text after the translated render so locale-specific spaces are checked too.
    await expect.configure({ soft: true }).poll(() => live.textContent(), { message: lang }).toContain(rate);
    const clipped = await live.evaluate(region => {
      const card = region.querySelector(".card")!;
      const bounds = card.getBoundingClientRect();
      const text = document.createRange();
      return Array.from(card.querySelectorAll("h3, span, strong, p, button")).filter(element => {
        text.selectNodeContents(element);
        const box = text.getBoundingClientRect();
        return box.left < bounds.left - 1 || box.right > bounds.right + 1 || element.scrollWidth > element.clientWidth + 1;
      }).map(element => element.textContent);
    });
    expect.soft(clipped, lang).toEqual([]);
    const headings = page.locator("[data-stage] button[aria-expanded][aria-controls]");
    await expect(headings.first()).toBeVisible();
    if (lang === "ar") {
      const planning = page.locator("#stage-planning button[aria-controls][aria-expanded]");
      await expect(planning.filter({ hasText: results.panel.accordion.experimentDesign })).toContainText("البدائل (2)");
      await expect(planning.filter({ hasText: results.panel.accordion.metricsPlan })).toContainText(/المقاييس \(\d+\)/);
      expect.soft(await planning.allTextContents()).not.toContainEqual(
        expect.stringMatching(/\b(?:variants?|metrics?|cells?|looks?|warnings?|items?)\b/i)
      );
    }
    const cutOff = await headings.evaluateAll(buttons => buttons
      .filter(button => button.scrollWidth > button.clientWidth + 1)
      .map(button => button.textContent));
    expect.soft(cutOff, lang).toEqual([]);
    expect.soft(await page.evaluate(() => document.documentElement.scrollWidth), lang).toBeLessThanOrEqual(320);
  }
  expect(extraReads).toEqual([]);
});

test("uses the saved practical threshold in the live decision and its Markdown download", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = `Close practical decision ${test.info().retry}`;
  // The 10% vs 40% interval begins at 23.34252414… pp, just below the design threshold.
  draft.metrics = { ...draft.metrics, baseline_value: 0.25, mde_pct: 93.3700972, power: 0.99525 };
  const path = await openLiveConversionProject(page, request, draft, 300, [30, 120]);
  const panel = page.getByRole("region", { name: /Decision readout/ });
  const response = page.waitForResponse(`**${path}/decision`);
  await panel.getByRole("button", { name: "Synthesize decision" }).click();
  expect(await (await response).json()).toMatchObject({
    verdict: "no_ship", policy: { minimum_worthwhile_effect: 23.3425243, planned_power: 0.99525 }
  });
  await expect(panel).toContainText("Planned power: 0.99525");
  const reason = "still crosses the minimum worthwhile effect (23.3425243 pp)";
  await expect(panel).toContainText(reason);
  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Download .md" }).click();
  const file = await (await download).path();
  if (!file) throw new Error("Missing decision download.");
  const markdown = readFileSync(file, "utf8");
  expect(markdown).toContain("**Verdict:** Don't ship");
  expect(markdown).toContain(reason);

  const extraReads: string[] = [];
  page.on("request", req => {
    if (req.url().endsWith(`${path}/decision`)) extraReads.push(req.url());
  });
  await page.setViewportSize({ width: 320, height: 780 });
  const card = page.locator("#stage-decision .card").filter({ has: page.locator(".callout") }).first();
  for (const lang of ["ru", "de", "fr", "es", "zh", "ar", "en"]) {
    const { results } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(card).toContainText(results.decision.policyTitle);
    const power = new Intl.NumberFormat(lang, { numberingSystem: "latn", maximumSignificantDigits: 17 }).format(0.99525);
    expect.soft(await card.textContent(), lang).toContain(results.decision.policyPlannedPower.replace("{{power}}", power));
    const clipped = await card.evaluate(root => Array.from(root.querySelectorAll("button, .pill, p, li"))
      .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1).map(el => el.textContent));
    expect.soft(clipped, lang).toEqual([]);
    expect.soft(await card.evaluate(root => root.scrollWidth - root.clientWidth), lang).toBeLessThanOrEqual(1);
  }
  expect(extraReads).toEqual([]);
});

for (const [users, control, treatment, sign, confidence] of [
  [37, 11, 21, "<", "Medium"], [38, 10, 20, ">", "High"]
] as const) {
  test(`reports ${confidence} confidence for a win ${sign} 99% in the decision and Markdown`, async ({ page, request }) => {
    const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    draft.project.project_name = `Close confidence ${users} ${test.info().retry}`;
    // Both samples clear the planned 31 users per arm and the practical minimum of 9 pp.
    draft.metrics = { ...draft.metrics, baseline_value: 0.9, mde_pct: 10, alpha: 0.2, power: 0.6, guardrail_metrics: [] };
    const path = await openLiveConversionProject(page, request, draft, users, [control, treatment]);
    const probability = await checkLiveWinProbability(page, path, sign, 0.99);
    const panel = page.getByRole("region", { name: /Decision readout/ });
    const response = page.waitForResponse(`**${path}/decision`);
    await panel.getByRole("button", { name: "Synthesize decision" }).click();
    const decision = await (await response).json();
    expect(decision).toMatchObject({ verdict: "ship", confidence: confidence.toLowerCase() });
    expect(decision.reasons).toContainEqual({ code: "bayesian_win", params: { arm: 1, probability } });
    const reason = `beats control with probability ${sign}99.00%`;
    await expect(panel).toContainText(reason);
    await expect(panel).toContainText(`Confidence: ${confidence}`);
    const download = page.waitForEvent("download");
    await panel.getByRole("button", { name: "Download .md" }).click();
    const file = await (await download).path();
    if (!file) throw new Error("Missing decision download.");
    const markdown = readFileSync(file, "utf8");
    expect(markdown).toContain(`**Verdict:** Ship it · Confidence: ${confidence}`);
    expect(markdown).toContain(reason);

    // A language switch must reformat the loaded result and its export without a new analysis.
    await page.locator("select.lang-select").selectOption("ru");
    const localized = page.getByRole("region", { name: /Итоговое решение/ });
    const label = "99,00\u00a0%";
    const russianReason = `превосходит контроль с вероятностью ${sign}${label}`;
    await expect(page.getByText(`P(тест лучше контроля) ${sign} ${label}`, { exact: true })).toBeVisible();
    await expect(localized).toContainText(russianReason);
    const russianDownload = page.waitForEvent("download");
    await localized.getByRole("button", { name: "Скачать .md" }).click();
    const russianFile = await (await russianDownload).path();
    if (!russianFile) throw new Error("Missing localized decision download.");
    expect(readFileSync(russianFile, "utf8")).toContain(russianReason);
  });
}

test("shows an exact 1% live probability and high confidence for a confirmed loss", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = `Exact loss probability ${test.info().retry}`;
  draft.setup.traffic_split = [2, 21];
  draft.metrics = { ...draft.metrics, baseline_value: 0.1, mde_pct: 800, guardrail_metrics: [] };
  // With 1/2 vs 0/21 conversions the exact posterior probability is 6 / (24 * 25).
  const path = await openLiveConversionProject(page, request, draft, [2, 21], [1, 0]);
  await checkLiveWinProbability(page, path, "=", 0.01);
  const panel = page.getByRole("region", { name: /Decision readout/ });
  const response = page.waitForResponse(`**${path}/decision`);
  await panel.getByRole("button", { name: "Synthesize decision" }).click();
  expect(await (await response).json()).toMatchObject({ verdict: "no_ship", confidence: "high" });
  await expect(panel).toContainText("is significantly worse than control");
  await expect(panel).toContainText("Confidence: High");

  await page.locator("select.lang-select").selectOption("ru");
  await expect(page.getByText(/^P\(тест лучше контроля\) = 1,00\u00a0%$/)).toBeVisible();
  const localized = page.getByRole("region", { name: /Итоговое решение/ });
  await expect(localized).toContainText("значимо хуже контроля");
  await expect(localized).toContainText("Уверенность: Высокая");
});

for (const [users, control, treatment, sign] of [[94, 2, 7, "<"], [80, 10, 18, ">"]] as const) {
  test(`keeps the live win probability ${sign} 95% consistent with the decision`, async ({ page, request }) => {
    const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    draft.project.project_name = `Close win probability ${users} ${test.info().retry}`;
    draft.metrics = { ...draft.metrics, baseline_value: 0.25, mde_pct: 95, alpha: 0.1, guardrail_metrics: [] };
    const path = await openLiveConversionProject(page, request, draft, users, [control, treatment]);
    const probability = await checkLiveWinProbability(page, path, sign, 0.95);

    const decision = page.getByRole("region", { name: /Decision readout/ });
    const readout = page.waitForResponse(`**${path}/decision`);
    await decision.getByRole("button", { name: "Synthesize decision" }).click();
    const { reasons } = await (await readout).json();
    if (sign === "<") {
      expect(reasons).toContainEqual(expect.objectContaining({
        code: "bayesian_probability_below_threshold", params: { arm: 1, probability, probability_threshold: 0.95 }
      }));
      await expect(decision).toContainText("is below the required 95.00%");
    } else {
      expect(reasons).toContainEqual(expect.objectContaining({ code: "below_practical_threshold_proven" }));
      await expect(decision).toContainText("the entire effect CI is below the minimum worthwhile effect");
    }

    await page.locator("select.lang-select").selectOption("ru");
    const liveLine = new RegExp(`^P\\(тест лучше контроля\\) ${sign} 95,00\u00a0%$`);
    await expect(page.getByText(liveLine)).toBeVisible();
    const localized = page.getByRole("region", { name: /Итоговое решение/ });
    if (sign === "<") {
      const reason = "ниже требуемого порога 95,00\u00a0%";
      await expect(localized).toContainText(reason);
      const download = page.waitForEvent("download");
      await localized.getByRole("button", { name: "Скачать .md" }).click();
      const file = await (await download).path();
      if (!file) throw new Error("Missing localized decision download.");
      expect(readFileSync(file, "utf8")).toContain(reason);
    } else {
      await expect(localized).toContainText("лежит ниже порога практической значимости");
    }
  });
}

test("shows exact binary odds ratios and p-values for the submitted table", async ({ page }) => {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const toggle = page.getByRole("button", { name: /Observed results/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const panel = page.getByRole("region", { name: /Observed results/ });
  await panel.getByRole("button", { name: "Fisher's exact (small samples)", exact: true }).click();
  await panel.locator("#results-control-users").fill("10");
  await panel.locator("#results-treatment-users").fill("6");
  await panel.locator("#results-control-conversions").fill("8");
  const treatment = panel.locator("#results-treatment-conversions");
  await treatment.fill("1");
  await panel.locator("#results-alpha-binary").fill("0.03497");
  const analyze = panel.getByRole("button", { name: "Analyze results" });
  const first = page.waitForResponse("**/api/v1/results");
  await analyze.click();
  const result = await (await first).json();
  expect(result.p_value).toBeCloseTo(5 / 143, 13);
  expect(result.is_significant).toBe(true);
  const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
  await expect(pCard).toHaveText(String(result.p_value));

  await treatment.fill("0");
  await analyze.click();
  const oddsCard = panel.getByText("odds ratio", { exact: true }).locator("..");
  await expect(oddsCard.locator("div").first()).toHaveText("∞");
  await expect(oddsCard).toContainText(", ∞]");
  await treatment.fill("2");
  await expect(oddsCard.locator("div").first()).toHaveText("∞");

  await panel.locator("#results-control-users").fill("200000");
  await panel.locator("#results-treatment-users").fill("200001");
  await panel.locator("#results-control-conversions").fill("1");
  await treatment.fill("1");
  await analyze.click();
  await expect(oddsCard.locator("div").first()).toHaveText("1.00001");
  const relative = panel.getByText("Relative change", { exact: true }).locator("..").locator("div");
  expect(Number((await relative.innerText()).replace("%", ""))).toBeLessThan(0);
  await expect(panel.getByText(/^Control rate:/)).toHaveText("Control rate: 0.0005%");
  const shownRate = (await panel.getByText(/^Treatment rate:/).innerText()).replace(/^Treatment rate: |%$/g, "");
  expect(Number(shownRate)).toBeGreaterThan(0);
  expect(Number(shownRate)).toBeLessThan(0.0005);
});

test("analyzes observed Poisson rates at a fractional significance threshold", async ({ page }) => {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const toggle = page.getByRole("button", { name: /Observed results/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const panel = page.getByRole("region", { name: /Observed results/ });
  await panel.getByRole("button", { name: "Rate (Poisson)", exact: true }).click();
  await panel.locator("#results-control-events").fill("10");
  await panel.locator("#results-treatment-events").fill("25");
  await panel.locator("#results-control-exposure").fill("0.00005");
  await panel.locator("#results-treatment-exposure").fill("0.00005");
  const alpha = panel.locator("#results-alpha-count");
  await alpha.fill("0.01667385");
  await expect(panel.locator("input:invalid")).toHaveCount(0);

  const response = page.waitForResponse("**/api/v1/results");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  const received = await response;
  expect(received.ok()).toBe(true);
  expect(received.request().postDataJSON()).toMatchObject({
    metric_type: "count",
    count: { control_events: 10, treatment_events: 25, control_exposure: 0.00005, treatment_exposure: 0.00005, alpha: 0.01667385 }
  });
  const result = await received.json();
  expect(result.is_significant).toBe(true);
  expect(result.p_value).toBeCloseTo(0.01667384780012071, 13);
  const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
  await expect(pCard).toHaveText(String(result.p_value));
  await expect(panel.getByText("98.332615% CI", { exact: true })).toBeVisible();
  await alpha.fill("0.01");
  await expect(pCard).toHaveText(String(result.p_value));

  await panel.locator("#results-treatment-exposure").fill("0.00012500125");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  for (const label of ["Test statistic", "rate ratio"]) {
    await expect(panel.getByText(label, { exact: true }).locator("..").locator("div").first()).toHaveText("0.99999");
  }
  const relative = panel.getByText("Relative change", { exact: true }).locator("..").locator("div");
  expect(Number.parseFloat(await relative.innerText())).toBeCloseTo(-100 / 100001, 12);

  for (const [control, treatment, value, change] of [["0", "25", "—", "n/a"], ["10", "0", "0", "-100.00%"]]) {
    await panel.locator("#results-control-events").fill(control);
    await panel.locator("#results-treatment-events").fill(treatment);
    await panel.getByRole("button", { name: "Analyze results" }).click();
    await expect(relative).toHaveText(change);
    for (const label of ["Test statistic", "rate ratio"]) {
      await expect(panel.getByText(label, { exact: true }).locator("..").locator("div").first()).toHaveText(value);
    }
  }
});

test("reports Welch and Kruskal-Wallis results in the entered measurement units", async ({ page }) => {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /Multiple groups \(omnibus\)/ }).click();
  const panel = page.getByRole("region", { name: /Multiple groups \(omnibus\)/ });
  const groups = panel.locator("#omnibus-groups");
  const run = panel.getByRole("button", { name: "Run omnibus test" });
  await groups.fill("1e-200 2e-200 3e-200\n2e-200 3e-200 4e-200\n3e-200 4e-200 5e-200");
  await run.click();
  const firstRow = panel.locator("tbody tr").first();
  await expect(firstRow.locator("td")).toHaveText(["1", "3", "2e-200", "1e-200"]);
  await expect(panel.getByText("F statistic", { exact: true }).locator("..").locator("div")).toHaveText("2.57");

  await panel.locator("#omnibus-test-type").selectOption("kruskal_wallis");
  await groups.fill("1e308 1.2e308\n8e307 1.4e308\n7.5e307 1.15e308");
  await run.click();
  await expect(firstRow.locator("td")).toHaveText(["1", "2", "1.1e+308", "4"]);
});

test("analyzes small raw observations at the submitted permutation threshold", async ({ page }) => {
  await openExampleSetup(page);
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await page.locator("#metrics-metric_type").selectOption("continuous");
  await page.locator("#metrics-baseline_value").fill("50");
  await page.locator("#metrics-std_dev").fill("10");
  await next.click();
  await next.click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const toggle = page.getByRole("button", { name: /Observed results/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const panel = page.getByRole("region", { name: /Observed results/ });
  await panel.getByRole("button", { name: "Bootstrap / permutation", exact: true }).click();
  const unit = 2 ** -32;
  await panel.locator("#results-mw-control").fill([1, 2, 3, 4].map(k => k * unit).join("\n"));
  await panel.locator("#results-mw-treatment").fill([5, 6, 7, 8].map(k => k * unit).join("\n"));
  const alpha = panel.locator("#results-alpha-ranked");
  await alpha.fill("0.02857144");
  await expect(panel.locator("input:invalid")).toHaveCount(0);
  const response = page.waitForResponse("**/api/v1/results");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  const result = await (await response).json();
  expect(result.p_value).toBe(2 / 70);
  expect(result.is_significant).toBe(true);
  expect(result.observed_effect).toBe(4 * unit);
  const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
  await expect(pCard).toHaveText(String(result.p_value));
  await expect(panel.getByText("97.142856% CI", { exact: true })).toBeVisible();
  const lower = await panel.getByText(/^Lower CI:/).innerText();
  expect(Number(lower.replace("Lower CI:", ""))).toBeGreaterThan(0);
  await alpha.fill("0.01");
  await expect(pCard).toHaveText(String(result.p_value));

  await panel.getByRole("button", { name: "Mann–Whitney (non-parametric)", exact: true }).click();
  await panel.locator("#results-mw-control").fill("1\n2");
  await panel.locator("#results-mw-treatment").fill("1\n3");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  await expect(panel.getByText(/P\(treatment > control\) \+ ½ P\(treatment = control\) = 62\.5%/)).toBeVisible();
});

test("shows the observed TOST result at a fractional threshold and small margin", async ({ page }) => {
  await openExampleSetup(page);
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await page.locator("#metrics-metric_type").selectOption("continuous");
  await page.locator("#metrics-baseline_value").fill("50");
  await page.locator("#metrics-std_dev").fill("10");
  await next.click();
  await next.click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  const toggle = page.getByRole("button", { name: /Observed results/ });
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
  const panel = page.getByRole("region", { name: /Observed results/ });
  await panel.getByRole("button", { name: "Equivalence (TOST)", exact: true }).click();
  await panel.locator("#results-control-mean").fill("0");
  await panel.locator("#results-treatment-mean").fill("0.00002");
  await panel.locator("#results-control-std").fill("0.00002");
  await panel.locator("#results-treatment-std").fill("0.00002");
  await panel.locator("#results-control-n").fill("2");
  await panel.locator("#results-treatment-n").fill("2");
  const alpha = panel.locator("#results-alpha-continuous");
  const margin = panel.locator("#results-equivalence-margin");
  await alpha.fill("0.0505901");
  await margin.fill("0.000078");
  await expect(panel.locator("input:invalid")).toHaveCount(0);

  const response = page.waitForResponse("**/api/v1/results");
  await panel.getByRole("button", { name: "Analyze results" }).click();
  const received = await response;
  expect(received.ok()).toBe(true);
  expect(received.request().postDataJSON()).toMatchObject({
    metric_type: "equivalence",
    continuous: { alpha: 0.0505901, equivalence_margin: 0.000078 }
  });
  const result = await received.json();
  expect(result.is_significant).toBe(true);
  expect(result.p_value).toBeCloseTo((1 - 2.9 / Math.sqrt(2 + 2.9 ** 2)) / 2, 10);
  expect(result.ci_upper).toBeLessThan(0.000078);
  const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
  const ciCard = panel.getByText("89.88198% CI", { exact: true }).locator("..").locator("div");
  await expect(pCard).toHaveText(String(result.p_value));
  await expect(ciCard).toContainText(`${result.ci_upper}]`);
  const upperLabel = await panel.getByText(/^Upper CI:/).innerText();
  expect(Number(upperLabel.replace("Upper CI:", ""))).toBeLessThan(0.000078);
  await alpha.fill("0.01");
  await margin.fill("0.5");
  await expect(pCard).toHaveText(String(result.p_value));
  await expect(ciCard).toContainText(`${result.ci_upper}]`);
});

test("shows the ratio p-value and confidence interval across a custom significance threshold", async ({ page }) => {
  await openExampleSetup(page);
  for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Run analysis", exact: true }).click();
  await page.getByRole("button", { name: /Ratio metric \(delta method\)/ }).click();
  const panel = page.getByRole("region", { name: /Ratio metric \(delta method\)/ });
  await panel.getByLabel("Control — numerators").fill("1\n3");
  await panel.getByLabel("Treatment — numerators").fill("4\n6");
  await panel.getByLabel("Control — denominators").fill("1\n1");
  await panel.getByLabel("Treatment — denominators").fill("1\n1");
  // The API returns 3 ± z * sqrt(2). The card shows six significant digits.
  for (const [alpha, significant, lower, interval] of [
    [0.03389487, true, 2.77058222e-7, "96.610513% CI: [2.77058e-7, 6]"],
    [0.03389484, false, -2.27438974e-7, "96.610516% CI: [-2.27439e-7, 6]"]
  ] as const) {
    await panel.getByLabel("Significance level (alpha)").fill(String(alpha));
    const response = page.waitForResponse("**/api/v1/results/ratio");
    await panel.getByRole("button", { name: "Run ratio test" }).click();
    const result = await (await response).json();
    expect(result.p_value).toBeCloseTo(0.0338948535246893, 13);
    expect(result.is_significant).toBe(significant);
    expect(result.ci_lower).toBeCloseTo(lower, 13);
    expect(result.ci_upper).toBeCloseTo(6 - lower, 13);
    expect(Math.sign(result.ci_lower)).toBe(significant ? 1 : -1);
    await expect(panel.getByText(result.verdict, { exact: true })).toContainText(`alpha=${alpha}`);
    await expect(panel.getByText(interval, { exact: true })).toBeVisible();
    const pCard = panel.getByText("p-value", { exact: true }).locator("..").locator("div");
    await expect(pCard).toBeVisible();
    const displayedP = Number(await pCard.innerText());
    expect(displayedP).toBeGreaterThan(0);
    expect(displayedP < alpha).toBe(significant);
  }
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

  async function lastCurveBounds(chart: Locator) {
    const curve = chart.locator(".recharts-line-curve").last();
    let bounds = { x: 0, y: 0, width: 0, height: 0 };
    // A language change replaces the paths. A detached path reports an empty box.
    await expect.poll(async () => {
      bounds = await curve.evaluate(node => {
        const { x, y, width, height } = (node as SVGGraphicsElement).getBBox();
        return { x, y, width, height };
      });
      return Math.min(bounds.width, bounds.height);
    }).toBeGreaterThan(0);
    return bounds;
  }

  test("keeps the values for the tapped time inside the narrow result card", async ({ page }) => {
    const { chart } = await runTenArmSurvivalAnalysis(page);
    await page.setViewportSize({ width: 320, height: 844 });
    await page.locator("select.lang-select").selectOption("ru");
    await expect(chart.getByRole("application")).toHaveAccessibleName(/Каплана/);
    const plot = chart.getByRole("application");
    const tooltip = chart.locator(".recharts-default-tooltip");
    const { x, y, width, height } = await lastCurveBounds(chart);
    const points = { first: { x: x + 1, y: y + height / 2 }, last: { x: x + width - 1, y: y + height / 2 } };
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
    const { x, y, width, height } = await lastCurveBounds(chart);
    const position = { x: x + width / 10, y: y + height / 2 }; // Time 1 of 10.
    await chart.getByRole("application").tap({ position });
    const tooltip = chart.locator(".recharts-default-tooltip");
    const time = tooltip.locator(".recharts-tooltip-label");
    const rows = tooltip.getByRole("listitem");
    await expect(time).toHaveText("1");
    await expect(rows).toHaveCount(10);

    // Line wrapping varies with the platform fonts. Keep the final row one swipe below the fold.
    const start = await rows.evaluateAll(items => {
      const bottom = items[items.length - 1].getBoundingClientRect().bottom;
      window.scrollBy({ top: bottom - window.innerHeight - 100, behavior: "instant" });
      const rect = items[0].getBoundingClientRect();
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, scrollY: window.scrollY };
    });
    await expect(rows.first()).toBeInViewport({ ratio: 1 });
    await expect(rows.last()).not.toBeInViewport({ ratio: 1 });
    const session = await page.context().newCDPSession(page);
    // Model a drag at 1 px/ms followed by a hold before release. Otherwise the next tap
    // can stop a fling instead of activating the cell. CDP timestamps are in seconds.
    const dragStartMs = Date.now() - 500;
    try {
      await session.send("Input.dispatchTouchEvent", {
        type: "touchStart", touchPoints: [{ x: start.x, y: start.y }], timestamp: dragStartMs / 1000
      });
      for (const distance of [30, 85, 145, 190]) {
        await session.send("Input.dispatchTouchEvent", {
          type: "touchMove", touchPoints: [{ x: start.x, y: start.y - distance }],
          timestamp: (dragStartMs + distance) / 1000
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

for (const operation of ["open", "save"] as const) {
  test(`archives the active project during a delayed ${operation} response`, async ({ page, request }) => {
    const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    const originalName = `Archive during ${operation}`;
    const nextName = `Project from pending ${operation}`;
    async function createProject(name: string) {
      payload.project.project_name = name;
      const response = await request.post("/api/v1/projects", { data: payload });
      expect(response.ok()).toBe(true);
      return (await response.json() as ProjectRecord).id;
    }
    const activeId = await createProject(originalName);
    const delayedId = operation === "save" ? activeId : await createProject(nextName);
    await page.goto("/?admin=1");
    const sidebar = page.locator("aside");
    const nameField = page.locator("#project-project_name");
    await sidebar.getByRole("button", { name: originalName, exact: true }).click();
    await expect(nameField).toHaveValue(originalName);

    let captured!: () => void;
    const waiting = new Promise<void>(resolve => { captured = resolve; });
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    await page.route(`**/api/v1/projects/${delayedId}`, async route => {
      const response = await route.fetch();
      captured();
      await hold;
      await route.fulfill({ response });
    }, { times: 1 });
    try {
      if (operation === "save") {
        await nameField.fill(nextName);
        await page.getByRole("button", { name: "Update project", exact: true }).click();
      } else {
        await sidebar.getByRole("button", { name: nextName, exact: true }).click();
      }
      await waiting;
      await sidebar.getByRole("button", { name: `Archive ${originalName}`, exact: true }).click();
      await sidebar.getByRole("button", { name: /Sure\?.*Archive Archive during/ }).click();
      await expect(sidebar.getByRole("button", { name: originalName, exact: true })).toHaveCount(0);
    } finally {
      release();
    }
    const archived = sidebar.locator(".card").filter({ has: page.getByRole("heading", { name: "Archived projects" }) });
    await expect(archived.getByText(operation === "save" ? nextName : originalName, { exact: true })).toBeVisible({ timeout: 4000 });
    await expect(nameField).toHaveValue(nextName, { timeout: 4000 });
    if (operation === "save") {
      await expect(sidebar.getByRole("button", { name: nextName, exact: true })).toHaveCount(0);
    }
  });
}

test("keeps a project's latest name when archiving it during a list refresh", async ({ page, request }) => {
  const draft = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const oldName = "Project before remote rename";
  const newName = "Renamed project in the archive";
  draft.project.project_name = oldName;
  const created = await request.post("/api/v1/projects", { data: draft });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  await page.goto("/?admin=1");
  const archive = page.getByRole("button", { name: `Archive ${oldName}`, exact: true });
  await expect(archive).toBeVisible();
  draft.project.project_name = newName;
  expect((await request.put(`/api/v1/projects/${id}`, { data: draft })).ok()).toBe(true);

  let listFetched!: () => void;
  const snapshot = new Promise<void>(resolve => { listFetched = resolve; });
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/api/v1/projects/${id}/archive`, async route => {
    await snapshot;
    await route.continue();
  });
  await page.route("**/api/v1/projects?include_archived=true", async route => {
    const response = await route.fetch();
    listFetched();
    await hold;
    await route.fulfill({ response });
  });
  try {
    await archive.click();
    await page.getByRole("button", { name: /Sure\?.*Archive Project before remote rename/ }).click();
    await page.getByRole("button", { name: "Load saved projects" }).click();
    await expect(page.getByText(`Project ${oldName} archived.`).first()).toBeVisible();
  } finally {
    listFetched();
    release();
  }
  const archivedProjects = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Archived projects" }) });
  await expect(archivedProjects.getByText(newName, { exact: true })).toBeVisible({ timeout: 2500 });
});

test("shows a newly saved project alongside projects from a delayed list", async ({ page, request }) => {
  const fixture = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const earlierName = "Project already present before the list loads";
  const newName = "Project created while the list loads";
  fixture.project.project_name = earlierName;
  expect((await request.post("/api/v1/projects", { data: fixture })).ok()).toBe(true);

  let captured!: () => void;
  let release!: () => void;
  const snapshotReady = new Promise<void>(resolve => { captured = resolve; });
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/projects?include_archived=true", async route => {
    const response = await route.fetch();
    captured();
    await hold;
    await route.fulfill({ response });
  });
  try {
    await page.goto("/?admin=1");
    await snapshotReady;
    await page.getByRole("button", { name: "Load example", exact: true }).click();
    await page.locator("#project-project_name").fill(newName);
    await page.getByRole("button", { name: "Save project", exact: true }).click();
    await expect(page.getByRole("button", { name: "Update project", exact: true })).toBeVisible();
  } finally {
    release();
  }
  const projects = page.getByTestId("project-compare-panel");
  await expect(projects.getByRole("button", { name: earlierName, exact: true })).toBeVisible();
  await expect(projects.getByRole("button", { name: newName, exact: true })).toBeVisible();
});

test("saves edits to the selected project after an earlier save completes", async ({ page, request }) => {
  const fixture = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const secondName = `Second project for the pending save ${test.info().retry}`;
  fixture.project.project_name = secondName;
  const created = await request.post("/api/v1/projects", { data: fixture });
  expect(created.ok()).toBeTruthy();
  const second = await created.json();

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "Load example", exact: true }).click();
  const name = page.locator("#project-project_name");
  await expect(name).toHaveValue("Checkout redesign");
  const firstName = "Project saved before switching";
  await name.fill(firstName);

  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/projects", async route => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    await hold;
    await route.fulfill({ response });
  });
  const initialSave = page.waitForResponse(response =>
    response.request().method() === "POST" && response.url().endsWith("/api/v1/projects"));
  try {
    await page.getByRole("button", { name: "Save project", exact: true }).click();
    await page.getByRole("button", { name: secondName, exact: true }).click();
    await expect(name).toHaveValue(secondName);
    await name.fill(secondName + " edited");
  } finally {
    release();
  }
  const first = await (await initialSave).json();

  const nextSave = page.waitForResponse(response =>
    response.request().method() === "PUT" && response.url().includes("/api/v1/projects/"));
  await page.getByRole("button", { name: "Update project", exact: true }).click();
  const updated = await nextSave;
  expect(updated.ok()).toBeTruthy();
  expect((await updated.json()).id).toBe(second.id);
  for (const [id, expectedName] of [[first.id, firstName], [second.id, secondName + " edited"]]) {
    const saved = await request.get(`/api/v1/projects/${id}`);
    expect((await saved.json()).project_name).toBe(expectedName);
  }
});

test("tracks unfinished traffic weights and clears the unsaved flag after restoring the saved split", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const name = "Restored traffic split";
  payload.project.project_name = name;
  const created = await request.post("/api/v1/projects", { data: payload });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  await page.goto("/?admin=1");
  await page.locator("aside").getByRole("button", { name, exact: true }).click();
  const saved = page.getByText(`Project id: ${id}. All changes saved locally.`, { exact: true });
  const modified = page.getByText(`Project id: ${id}. Unsaved changes pending local update.`, { exact: true });
  await expect(saved).toBeVisible();
  const next = page.getByRole("button", { name: "Next", exact: true });
  await next.click();
  await next.click();
  const split = page.locator("#setup-traffic_split");
  await expect(split).toHaveValue("50,50");
  await split.fill("50,0,50");
  await expect(modified).toBeVisible({ timeout: 3000 });
  await split.fill("50,50");
  await expect(saved).toBeVisible({ timeout: 3000 });
});

for (const commitBeforeOpen of [true, false]) {
  test(`keeps the newer project revision when a pending save commits ${commitBeforeOpen ? "before" : "after"} reopening`, async ({ page, request }) => {
    const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    const originalName = `Project reopened ${commitBeforeOpen ? "after" : "before"} the write`;
    const submitted = "Name from the delayed save";
    const latestName = commitBeforeOpen ? "Name from the newer revision" : submitted;
    payload.project.project_name = originalName;
    const created = await request.post("/api/v1/projects", { data: payload });
    expect(created.ok()).toBe(true);
    const { id } = await created.json();
    const path = `/api/v1/projects/${id}`;

    await page.goto("/?admin=1");
    const sidebar = page.locator("aside");
    const open = sidebar.getByRole("button", { name: originalName, exact: true });
    const name = page.locator("#project-project_name");
    await open.click();
    await expect(name).toHaveValue(originalName);
    await name.fill(submitted);

    let arrived!: () => void;
    const waiting = new Promise<void>(resolve => { arrived = resolve; });
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    await page.route(`**${path}`, async route => {
      if (route.request().method() !== "PUT") return route.continue();
      const response = commitBeforeOpen ? await route.fetch() : undefined;
      arrived();
      await hold;
      await route.fulfill({ response: response ?? await route.fetch() });
    }, { times: 1 });
    const update = page.getByRole("button", { name: "Update project", exact: true });
    try {
      await update.click();
      await waiting;
      if (commitBeforeOpen) {
        payload.project.project_name = latestName;
        expect((await request.put(path, { data: payload })).ok()).toBe(true);
      }
      await open.click();
      await expect(name).toHaveValue(commitBeforeOpen ? latestName : originalName);
      if (commitBeforeOpen) await name.fill("Unsaved edit after reopening");
    } finally {
      release();
    }
    await expect(update).toBeEnabled();
    await expect(name).toHaveValue(commitBeforeOpen ? "Unsaved edit after reopening" : originalName);
    await expect(sidebar.getByRole("button", { name: latestName, exact: true })).toBeVisible({ timeout: 2500 });
    await expect(page.getByText(`Project id: ${id}. Unsaved changes pending local update.`, { exact: true })).toBeVisible();
  });
}

test("keeps the selected project draft when an earlier report export finishes", async ({ page, request }) => {
  const fixture = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const sourceName = `Report export source ${test.info().retry}`;
  const targetName = `Project opened during report export ${test.info().retry}`;
  const projectIds: string[] = [];
  for (const projectName of [sourceName, targetName]) {
    fixture.project.project_name = projectName;
    const created = await request.post("/api/v1/projects", { data: fixture });
    expect(created.ok()).toBe(true);
    projectIds.push((await created.json()).id);
  }
  const [sourceId, targetId] = projectIds;

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: sourceName, exact: true }).click();
  const name = page.locator("#project-project_name");
  await expect(name).toHaveValue(sourceName);
  const analysisSnapshot = page.waitForResponse(response =>
    response.request().method() === "POST" && response.url().endsWith(`/api/v1/projects/${sourceId}/analysis`));
  await page.keyboard.press("Control+Enter");
  const snapshot = await analysisSnapshot;
  expect(snapshot.ok()).toBe(true);
  const { last_analysis_run_id: runId } = await snapshot.json();
  expect(runId).toBeTruthy();
  await expect(page.getByText("Analysis completed and the latest snapshot was recorded for this saved project.").first()).toBeVisible();

  const exportPath = `/api/v1/projects/${sourceId}/exports`;
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**${exportPath}`, async route => {
    const response = await route.fetch();
    await hold;
    await route.fulfill({ response });
  });
  const exportRequest = page.waitForRequest(request => request.method() === "POST" && request.url().endsWith(exportPath));
  const downloadPromise = page.waitForEvent("download");
  const editedName = `${targetName} edited`;
  try {
    await page.getByRole("button", { name: "Export", exact: true }).click();
    await page.getByRole("button", { name: "Export Markdown", exact: true }).click();
    expect((await exportRequest).postDataJSON()).toEqual({ format: "markdown", analysis_run_id: runId });
    await page.getByRole("button", { name: targetName, exact: true }).click();
    await expect(name).toHaveValue(targetName);
    await name.fill(editedName);
  } finally {
    release();
  }

  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("experiment-report.md");
  const reportPath = await download.path();
  if (!reportPath) throw new Error("Report export did not produce a local file.");
  expect(readFileSync(reportPath, "utf8")).toContain(sourceName);
  await expect(page.getByText("Exported report as MD and updated project export metadata.").first()).toBeVisible();

  const sourceHistory = await request.get(`/api/v1/projects/${sourceId}/history`);
  expect(sourceHistory.ok()).toBe(true);
  expect((await sourceHistory.json()).export_events).toEqual([
    expect.objectContaining({ project_id: sourceId, analysis_run_id: runId, format: "markdown" })
  ]);
  const targetHistory = await request.get(`/api/v1/projects/${targetId}/history`);
  expect(targetHistory.ok()).toBe(true);
  expect((await targetHistory.json()).export_events).toEqual([]);
  const savedTarget = await request.get(`/api/v1/projects/${targetId}`);
  expect(savedTarget.ok()).toBe(true);
  expect((await savedTarget.json()).project_name).toBe(targetName);

  await expect(page.getByText(`Project id: ${targetId}. Unsaved changes pending local update.`, { exact: true })).toBeVisible();
  await expect(name).toHaveValue(editedName);
});

test("downloads the selected historical plan with its Unicode HTML filename", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Тест оплаты 50%";
  const created = await request.post("/api/v1/projects", { data: draft });
  await expect(created).toBeOK();
  const { id }: ProjectRecord = await created.json();
  const path = `/api/v1/projects/${id}`;
  const days: number[] = [];
  for (const traffic of [12000, 1200]) {
    draft.setup.expected_daily_traffic = traffic;
    await expect(await request.put(path, { data: draft })).toBeOK();
    const response = await request.post("/api/v1/analyze", { data: draft });
    await expect(response).toBeOK();
    const analysis: AnalysisResponse = await response.json();
    days.push(analysis.report.calculations.estimated_duration_days);
    await expect(await request.post(`${path}/analysis`, { data: analysis })).toBeOK();
  }
  expect(days[1]).toBeGreaterThan(days[0]);
  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  await sidebar.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  const snapshots = sidebar.getByRole("button", { name: "Open snapshot", exact: true });
  await expect(snapshots).toHaveCount(2);
  await snapshots.last().click();
  await page.getByRole("button", { name: "Export", exact: true }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export Full Report", exact: true }).click()
  ]);
  expect(download.suggestedFilename()).toBe(draft.project.project_name + "-report.html");
  const file = await download.path();
  if (!file) throw new Error("Missing standalone report download.");
  await page.setContent(readFileSync(file, "utf8"));
  await expect(page).toHaveTitle(new RegExp(draft.project.project_name));
  await expect(page.locator(".metric-value").nth(1)).toHaveText(String(days[0]));
});

test("downloads the power curve as a standalone SVG and a 2x PNG", async ({ page, request, context }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Кривая оплаты";
  draft.metrics.power = 0.99525;
  await expect(await request.post("/api/v1/projects", { data: draft })).toBeOK();
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  await page.keyboard.press("Control+Enter");
  await page.getByRole("button", { name: /^Power curve/ }).click();

  const plot = page.getByRole("img", { name: /Power curve chart/ }).locator("svg.recharts-surface");
  const line = plot.locator(".recharts-line-curve").first();
  await expect(plot).toBeVisible();
  await expect(line).toBeAttached();
  const powerLabel = plot.locator("text").filter({ hasText: "Planned power: 99.525%" });
  await expect(powerLabel).toBeVisible();
  expect(await powerLabel.evaluate(label =>
    label.getBoundingClientRect().top >= label.closest("svg")!.getBoundingClientRect().top
  )).toBe(true);
  const color = await line.evaluate(el => getComputedStyle(el).stroke);
  const size = await plot.evaluate(svg => {
    const { width, height } = (svg as SVGSVGElement).viewBox.baseVal;
    return { width, height };
  });

  const [vector] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("button", { name: "Download chart as SVG" }).click()
  ]);
  expect.soft(vector.suggestedFilename()).toBe("кривая-оплаты-power-curve.svg");
  const svgPath = await vector.path();
  if (!svgPath) throw new Error("Missing SVG download");
  const standalone = await context.newPage();
  await standalone.goto("data:image/svg+xml;base64," + readFileSync(svgPath).toString("base64"));
  await expect(standalone.locator("parsererror")).toHaveCount(0);
  await expect(standalone.locator(".recharts-line-curve").first()).toHaveCSS("stroke", color);
  await expect(standalone.getByText("Planned power: 99.525%", { exact: true })).toBeVisible();
  // The exported SVG must preserve the numeric scale of the live chart.
  const xTicks = await standalone.locator(".recharts-xAxis .recharts-cartesian-axis-tick-line")
    .evaluateAll(lines => lines.map(tick => Number(tick.getAttribute("x1"))));
  const labels = await standalone.locator(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value")
    .allTextContents();
  const positions = new Map(labels.map((label, index) => [label, xTicks[index]]));
  const half = positions.get("0.5%"), one = positions.get("1%"), two = positions.get("2%");
  if (half == null || one == null || two == null) throw new Error("Expected 0.5%, 1% and 2% on the MDE axis.");
  expect(one).toBeGreaterThan(half);
  expect(two - one).toBeCloseTo(2 * (one - half), 2);

  // A browser can return an empty data URL if it cannot encode the canvas.
  await page.evaluate(() => {
    const encode = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function () {
      HTMLCanvasElement.prototype.toDataURL = encode;
      return "data:,";
    };
  });
  const pngButton = page.getByRole("button", { name: "Download chart as PNG" });
  await pngButton.click();
  const exportError = page.getByRole("alert").filter({ hasText: "Could not download the chart. Try again." });
  await expect(exportError).toBeVisible();

  const [raster] = await Promise.all([
    page.waitForEvent("download"), pngButton.click()
  ]);
  await expect(exportError).toHaveCount(0);
  expect(raster.suggestedFilename()).toBe("кривая-оплаты-power-curve.png");
  const pngPath = await raster.path();
  if (!pngPath) throw new Error("Missing PNG download");
  const png = readFileSync(pngPath);
  expect(png.subarray(0, 8).toString("hex")).toBe("89504e470d0a1a0a");
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([size.width * 2, size.height * 2]);
});

test("opens an allocated sequential plan and explains the sizing shown in its report", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Checkout with reserved traffic";
  draft.setup.traffic_split = [4, 1];
  draft.constraints.holdout_fraction = 0.2;
  draft.constraints.mutually_exclusive_experiments = 3;
  draft.constraints.n_looks = 3;
  await expect(await request.post("/api/v1/projects", { data: draft })).toBeOK();
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  const pending = page.waitForResponse(response => response.url().endsWith("/api/v1/analyze") && response.request().method() === "POST");
  await page.keyboard.press("Control+Enter");
  const response = await pending;
  expect(response.ok()).toBe(true);
  const { calculations, report }: AnalysisResponse = await response.json();
  expect(calculations.results.allocated_daily_traffic).toBe(1920);
  const total = calculations.sequential_total_sample_size!;
  expect(total).toBeGreaterThan(calculations.results.total_sample_size);
  const control = Math.round(total * 0.8);
  const [first, second] = report.experiment_design.variants;
  await expect(page.getByText("1,920/day", { exact: true })).toBeVisible();
  await expect(page.getByText(`${first.name}: ≈${control.toLocaleString("en-US")} users (80% traffic)`, { exact: true })).toBeVisible();
  await expect(page.getByText(`${second.name}: ≈${(total - control).toLocaleString("en-US")} users (20% traffic)`, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: /^Experiment design/ }).click();
  const design = page.getByRole("region", { name: /^Experiment design/ });
  await expect(design.getByText("Traffic split: 80% / 20%", { exact: true })).toBeVisible();

  const sequential = page.getByRole("region", { name: /^Sequential design/ });
  await interruptModule(page, "SequentialBoundaryChart", async () => {
    await page.getByRole("button", { name: /^Sequential design/ }).click();
    await expect(sequential.getByRole("status")).toContainText("Loading chart", { timeout: 4000 });
    await expect(sequential.getByRole("table")).toBeVisible();
  }, "resume");
  await expect(sequential.getByRole("img", { name: /boundaries across 3 looks/ })).toBeVisible();
  await expect(sequential.getByRole("status")).toHaveCount(0);

  await page.getByRole("button", { name: /^Power curve/ }).click();
  const curve = page.getByRole("region", { name: /^Power curve/ });
  await expect(curve.getByRole("img", { name: /Power curve chart/ })).toBeVisible();
  await expect(curve.getByText(/Computed without interim looks/)).toBeVisible();
  await curve.getByRole("application").focus();
  await expect(curve.locator(".recharts-tooltip-wrapper")).toContainText("users / variant on average");
});

test("exports the current analysis after its snapshot write fails", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = "Оплата с несохранённым анализом";
  const created = await request.post("/api/v1/projects", { data: draft });
  await expect(created).toBeOK();
  const { id }: ProjectRecord = await created.json();
  const path = `/api/v1/projects/${id}`;
  const analysis = await request.post("/api/v1/analyze", { data: draft });
  await expect(analysis).toBeOK();
  const recorded = await request.post(`${path}/analysis`, { data: await analysis.json() });
  await expect(recorded).toBeOK();
  const { last_analysis_run_id: oldRunId }: ProjectRecord = await recorded.json();
  expect(oldRunId).toBeTruthy();

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  await page.route(`**${path}/analysis`, route => route.fulfill({ status: 503, json: { detail: "Snapshot unavailable" } }));
  await page.keyboard.press("Control+Enter");
  await expect(page.getByText("Analysis completed, but project snapshot metadata could not be persisted.").first()).toBeVisible();

  const [download, mark] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse(response => response.url().endsWith(`${path}/exports`) && response.request().method() === "POST"),
    page.keyboard.press("Control+e")
  ]);
  expect(download.suggestedFilename()).toBe("experiment-report.md");
  expect(mark.ok()).toBe(true);
  const history = await request.get(`${path}/history`);
  await expect(history).toBeOK();
  expect((await history.json()).export_events).toEqual([
    expect.objectContaining({ analysis_run_id: null, format: "markdown" })
  ]);
  await page.getByRole("button", { name: "Export", exact: true }).click();
  for (const label of ["Export PDF", "CSV Data", "Excel Workbook"]) {
    await expect(page.getByRole("button", { name: label, exact: true })).toBeDisabled();
  }

  await page.unroute(`**${path}/analysis`);
  const [saved] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith(`${path}/analysis`) && response.request().method() === "POST"),
    page.keyboard.press("Control+s")
  ]);
  expect(saved.ok()).toBe(true);
  const { last_analysis_run_id: newRunId }: ProjectRecord = await saved.json();
  expect(newRunId).toBeTruthy();
  expect(newRunId).not.toBe(oldRunId);
  const csv = page.getByRole("button", { name: "CSV Data", exact: true });
  await expect(csv).toBeEnabled();
  const [report, csvDownload] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === `${path}/report/csv`),
    page.waitForEvent("download"),
    csv.click()
  ]);
  expect(new URL(report.url()).searchParams.get("analysis_run_id")).toBe(newRunId);
  expect(csvDownload.suggestedFilename()).toBe("оплата-с-несохранённым-анализом-report.csv");
});

test("keeps the opened project in the metric filter with its saved duration", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const name = "Filtered checkout project";
  const statement = "A shorter checkout increases mobile purchases.";
  payload.project.project_name = name;
  payload.hypothesis.hypothesis_statement = statement;
  const created = await request.post("/api/v1/projects", { data: payload });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  const response = await request.post("/api/v1/analyze", { data: payload });
  expect(response.ok()).toBe(true);
  const analysis = await response.json();
  const recorded = await request.post(`/api/v1/projects/${id}/analysis`, { data: analysis });
  expect(recorded.ok()).toBe(true);

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  await sidebar.locator("#saved-projects-metric-type").selectOption("binary");
  const open = sidebar.getByRole("button", { name, exact: true });
  const metadata = sidebar.getByText(statement, { exact: false });
  const duration = `${analysis.report.calculations.estimated_duration_days}d |`;
  await expect(metadata).toContainText(duration);
  await open.click();
  await expect(page.locator("#project-project_name")).toHaveValue(name);
  await expect(open).toBeVisible({ timeout: 2500 });
  await expect(metadata).toContainText(duration);
});

test("opens a saved sequential plan with an older report and a missing stopping boundary", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  payload.project.project_name = "Checkout with incomplete look details";
  payload.hypothesis.hypothesis_statement = "Fewer checkout steps increase purchases during the planned looks.";
  payload.constraints.n_looks = 3;
  const created = await request.post("/api/v1/projects", { data: payload });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  const response = await request.post("/api/v1/analyze", { data: payload });
  expect(response.ok()).toBe(true);
  const analysis = await response.json();
  const days = analysis.calculations.sequential_duration_days;
  expect(days).toBeGreaterThan(0);
  analysis.report.calculations.estimated_duration_days = days + 1;
  delete analysis.calculations.sequential_boundaries[0].z_boundary;
  const saved = await request.post(`/api/v1/projects/${id}/analysis`, { data: analysis });
  expect(saved.ok()).toBe(true);

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  const metadata = sidebar.getByText(payload.hypothesis.hypothesis_statement, { exact: false });
  await expect(metadata).toContainText(`${days}d |`);
  await sidebar.getByRole("button", { name: payload.project.project_name, exact: true }).click();
  await sidebar.getByRole("button", { name: "Open snapshot", exact: true }).click();
  await page.getByRole("button", { name: /^Sequential design/ }).click();
  const sequential = page.getByRole("region", { name: /^Sequential design/ });
  await expect(sequential.getByText("The stopping boundaries for this analysis are incomplete.")).toBeVisible();
  await expect(sequential.getByRole("table")).toHaveCount(0);
});

test("keeps a saved snapshot and revisions visible through a temporary refresh failure", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  payload.project.project_name = "Checkout history during refresh";
  const created = await request.post("/api/v1/projects", { data: payload });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  const path = `/api/v1/projects/${id}`;
  const analysis = await request.post("/api/v1/analyze", { data: payload });
  expect(analysis.ok()).toBe(true);
  expect((await request.post(`${path}/analysis`, { data: await analysis.json() })).ok()).toBe(true);

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  await sidebar.getByRole("button", { name: payload.project.project_name, exact: true }).click();
  await sidebar.getByRole("button", { name: "Open snapshot", exact: true }).click();
  const snapshot = page.getByRole("heading", { name: "Viewing historical analysis" });
  await expect(snapshot).toBeVisible();
  const refreshHistory = sidebar.getByRole("button", { name: "Refresh project history" });
  const refreshRevisions = sidebar.getByRole("button", { name: "Refresh revisions" });
  await page.route(`**${path}/history?*`, route => route.fulfill({ status: 503, json: { detail: "History temporarily offline" } }), { times: 1 });
  await page.route(`**${path}/revisions?*`, route => route.fulfill({ status: 503, json: { detail: "Revisions temporarily offline" } }), { times: 1 });
  await refreshHistory.click();
  await refreshRevisions.click();
  await expect(sidebar.getByText(/History temporarily offline/)).toBeVisible();
  await expect(sidebar.getByText(/Revisions temporarily offline/)).toBeVisible();
  await expect(snapshot).toBeVisible();
  await expect(sidebar.getByRole("button", { name: "Opened", exact: true })).toBeVisible();
  await expect(sidebar.getByRole("button", { name: "Load into wizard", exact: true }).first()).toBeVisible();

  await refreshHistory.click();
  await refreshRevisions.click();
  await expect(sidebar.getByText(/temporarily offline/)).toHaveCount(0);
  await expect(snapshot).toBeVisible();
});

test("opens the oldest project revision after more than 100 saves", async ({ page, request }) => {
  test.slow(); // 103 real saves followed by 20 sequential page loads.
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const revisionCount = 103;
  const projectName = projectNameForAttempt("Deep history");
  const oldestName = `${projectName} revision 1`;
  payload.project.project_name = oldestName;
  const created = await request.post("/api/v1/projects", { data: payload });
  await expect(created).toBeOK();
  const { id }: ProjectRecord = await created.json();
  const path = `/api/v1/projects/${id}`;
  for (let revision = 2; revision <= revisionCount; revision++) {
    payload.project.project_name = `${projectName} revision ${revision}`;
    const saved = await request.put(path, { data: payload });
    await expect(saved, `Save revision ${revision}`).toBeOK();
  }

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  const wizardName = page.locator("#project-project_name");
  await sidebar.getByRole("button", { name: payload.project.project_name, exact: true }).click();
  await expect(wizardName).toHaveValue(payload.project.project_name);

  const loadOlder = sidebar.getByRole("button", { name: "Load older revisions", exact: true });
  const loadRevision = sidebar.getByRole("button", { name: "Load into wizard", exact: true });
  await expect(loadRevision).toHaveCount(3);
  for (let visible = 8; visible <= revisionCount; visible += 5) {
    const [response] = await Promise.all([
      page.waitForResponse(response => new URL(response.url()).pathname === `${path}/revisions`),
      loadOlder.click()
    ]);
    expect(response.status(), `Load revisions through ${visible} from ${response.url()}`).toBe(200);
    await expect(loadRevision).toHaveCount(visible);
  }

  await expect(loadOlder).toHaveCount(0);
  await expect(sidebar.getByText(`Initial save | ${oldestName}`, { exact: true })).toBeVisible();
  await loadRevision.last().click();
  await expect(wizardName).toHaveValue(oldestName);
});

test("uses the saved Bayesian precision when switching between historical snapshots", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = projectNameForAttempt("Checkout Bayesian precision history");
  draft.metrics.baseline_value = 0.25;
  draft.constraints.analysis_mode = "bayesian";
  draft.constraints.desired_precision = 2;
  const project = await request.post("/api/v1/projects", { data: draft });
  expect(project.ok()).toBe(true);
  const { id } = await project.json();
  const response = await request.post("/api/v1/analyze", {
    data: { ...draft, constraints: { ...draft.constraints, desired_precision: 0.123456789, credibility: 0.999975 } }
  });
  expect(response.ok()).toBe(true);
  const analysis = await response.json();
  expect(analysis.calculations.bayesian_desired_precision).toBe(0.123456789);
  expect(analysis.calculations.bayesian_note).toContain("99.9975% credible interval half-width <= 0.123456789 pp");
  const path = `/api/v1/projects/${id}/analysis`;
  expect((await request.post(path, { data: analysis })).ok()).toBe(true);
  delete analysis.calculations.bayesian_desired_precision;
  analysis.calculations.bayesian_credibility = 0.95;
  analysis.calculations.bayesian_note = "Bayesian estimate: 95% credible interval half-width <= 1.25e-05 pp.";
  expect((await request.post(path, { data: analysis })).ok()).toBe(true);
  const legacyNote = "Bayesian estimate saved without a precision target.";
  analysis.calculations.bayesian_note = legacyNote;
  expect((await request.post(path, { data: analysis })).ok()).toBe(true);

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  await sidebar.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await sidebar.getByRole("button", { name: "Open snapshot", exact: true }).first().click();
  await page.getByRole("button", { name: /^Bayesian posterior/ }).click();
  const posterior = page.getByRole("region", { name: /^Bayesian posterior/ });
  await expect(posterior.getByText(legacyNote, { exact: true })).toBeVisible();
  await expect(posterior.getByText(/Target sample size:/)).toHaveCount(0);

  await sidebar.getByRole("button", { name: "Open snapshot", exact: true }).first().click();
  await expect(posterior.getByText(/Target sample size:/)).toContainText("95% credibility and 0.0000125 pp");
  const ticks = posterior.locator(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value");
  await expect.poll(async () => new Set(await ticks.allTextContents()).size).toBeGreaterThan(1);
  await sidebar.getByRole("button", { name: "Open snapshot", exact: true }).last().click();
  await expect(posterior.getByText(/Target sample size:/)).toContainText("99.9975% credibility and 0.123456789 pp");
  await expect(posterior.getByRole("img", { name: /99\.9975% credibility interval from 0\.24876543211 to 0\.25123456789/ })).toBeVisible();
});

test("keeps an open snapshot when it leaves the recent history window", async ({ page, request }) => {
  const draft: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  draft.project.project_name = projectNameForAttempt("Checkout with an open historical snapshot");
  draft.constraints.analysis_mode = "bayesian";
  draft.constraints.desired_precision = 2;
  const project = await request.post("/api/v1/projects", { data: draft });
  await expect(project).toBeOK();
  const { id }: ProjectRecord = await project.json();
  const path = `/api/v1/projects/${id}`;
  const baseline = await request.post("/api/v1/analyze", { data: draft });
  await expect(baseline).toBeOK();
  const analysis = await baseline.json();
  const historicalNote = "Bayesian precision from the first project snapshot.";
  const saved = await request.post(`${path}/analysis`, {
    data: { ...analysis, calculations: { ...analysis.calculations, bayesian_note: historicalNote } }
  });
  await expect(saved).toBeOK();
  const { last_analysis_run_id: historicalRunId }: ProjectRecord = await saved.json();
  expect(historicalRunId).toBeTruthy();

  await page.goto("/?admin=1");
  const sidebar = page.locator("aside");
  await sidebar.getByRole("button", { name: draft.project.project_name, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(draft.project.project_name);
  await page.keyboard.press("Control+Enter");
  await expect(page.getByText("Analysis completed and the latest snapshot was recorded for this saved project.").first()).toBeVisible();

  const openSnapshot = sidebar.getByRole("button", { name: "Open snapshot", exact: true });
  await expect(openSnapshot).toHaveCount(2);
  await openSnapshot.last().click();
  const snapshotHeading = page.getByRole("heading", { name: "Viewing historical analysis" });
  await expect(snapshotHeading).toBeVisible();
  await page.getByRole("button", { name: /^Bayesian posterior/ }).click();
  const posterior = page.getByRole("region", { name: /^Bayesian posterior/ });
  const firstSnapshotNote = posterior.getByText(historicalNote, { exact: true });
  await expect(firstSnapshotNote).toBeVisible();

  for (let i = 0; i < 3; i++) {
    await expect(await request.post(`${path}/analysis`, { data: analysis })).toBeOK();
  }
  const [history] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === `${path}/history`),
    sidebar.getByRole("button", { name: "Refresh project history" }).click()
  ]);
  expect(history.ok()).toBe(true);
  const { analysis_runs: refreshedRuns } = await history.json();
  expect(refreshedRuns).toHaveLength(3);
  expect(refreshedRuns).not.toContainEqual(expect.objectContaining({ id: historicalRunId }));
  await expect(sidebar.getByText("Showing 3 of 5 analysis run(s) and 0 of 0 export event(s).")).toBeVisible();
  await expect(snapshotHeading).toBeVisible();
  await expect(firstSnapshotNote).toBeVisible();

  await sidebar.getByRole("button", { name: "Close opened snapshot", exact: true }).click();
  await expect(snapshotHeading).toHaveCount(0);
  await expect(posterior.getByText(/Target sample size:/)).toContainText("2 pp");
});

test("keeps a refreshed project name when its analysis snapshot response arrives late", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const originalName = projectNameForAttempt("Snapshot awaiting delivery");
  const renamed = projectNameForAttempt("Renamed after snapshot");
  payload.project.project_name = originalName;
  const created = await request.post("/api/v1/projects", { data: payload });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: originalName, exact: true }).click();
  await expect(page.locator("#project-project_name")).toHaveValue(originalName);

  let recorded!: () => void;
  const snapshot = new Promise<void>(resolve => { recorded = resolve; });
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/api/v1/projects/${id}/analysis`, async route => {
    const response = await route.fetch();
    recorded();
    await hold;
    await route.fulfill({ response });
  }, { times: 1 });
  try {
    await page.keyboard.press("Control+Enter");
    await snapshot;
    payload.project.project_name = renamed;
    expect((await request.put(`/api/v1/projects/${id}`, { data: payload })).ok()).toBe(true);
    await page.getByRole("button", { name: "Load saved projects" }).click();
    await expect(page.getByRole("button", { name: renamed, exact: true })).toBeVisible();
  } finally {
    release();
  }
  await expect(page.getByText("Analysis completed and the latest snapshot was recorded for this saved project.").first()).toBeVisible();
  await expect(page.getByRole("button", { name: renamed, exact: true })).toBeVisible({ timeout: 2500 });
});

test("keeps Monte Carlo and Markdown on the runs shown in an open comparison", async ({ page, request }) => {
  const sample: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const originalMetric = "checkout_completion";
  const latestMetric = "updated_checkout_completion";
  const projectName = "Checkout comparison snapshot";
  const projectsPath = "/api/v1/projects";
  const comparisonPath = `${projectsPath}/compare`;

  async function designWithObservations(primaryMetric: string, treatmentConversions: number, mde: number): Promise<ExperimentInput> {
    const observations: ResultsRequest = {
      metric_type: "binary",
      binary: {
        control_users: 10000,
        control_conversions: 400,
        treatment_users: 10000,
        treatment_conversions: treatmentConversions,
      },
    };
    const analysis = await request.post("/api/v1/results", { data: observations });
    expect(analysis.ok()).toBe(true);
    return {
      ...sample,
      project: { ...sample.project, project_name: projectName },
      metrics: { ...sample.metrics, primary_metric_name: primaryMetric, mde_pct: mde },
      additional_context: {
        ...sample.additional_context,
        observed_results: { request: observations, analysis: await analysis.json() },
      },
    };
  }

  async function saveAnalysis(projectId: string, design: ExperimentInput): Promise<ProjectRecord> {
    const analysis = await request.post("/api/v1/analyze", { data: design });
    expect(analysis.ok()).toBe(true);
    const saved = await request.post(`${projectsPath}/${projectId}/analysis`, { data: await analysis.json() });
    expect(saved.ok()).toBe(true);
    return saved.json();
  }

  const originalDesign = await designWithObservations(originalMetric, 800, 5);
  const created = await request.post(projectsPath, { data: originalDesign });
  expect(created.ok()).toBe(true);
  const { id: projectId } = await created.json();
  const original = await saveAnalysis(projectId, originalDesign);
  expect(original.last_analysis_run_id).toBeTruthy();

  const referenceName = `Checkout comparison reference ${projectId}`;
  const referenceDesign = {
    ...sample,
    project: { ...sample.project, project_name: referenceName },
    metrics: { ...sample.metrics, mde_pct: 3.75, power: 0.87 },
    setup: { ...sample.setup, traffic_split: [4, 1] },
  };
  const reference = await request.post(projectsPath, { data: referenceDesign });
  expect(reference.ok()).toBe(true);
  const { id: referenceId } = await reference.json();
  await saveAnalysis(referenceId, referenceDesign);

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: referenceName, exact: true }).click();
  await page.getByRole("button", { name: "Open snapshot", exact: true }).click();
  await page.getByRole("button", { name: "Comparison Sidebar", exact: true }).click();
  for (const id of [projectId, referenceId]) {
    await page.getByTestId("project-compare-checkbox").and(page.locator(`[data-project-id="${id}"]`)).check();
  }
  const initialComparison = page.waitForResponse(response =>
    response.request().method() === "POST" && response.url().endsWith(comparisonPath));
  const loading = page.getByRole("status").filter({ hasText: "Loading comparison dashboard" });
  await interruptModule(page, "ComparisonDashboard", async () => {
    await page.getByTestId("project-compare-submit").click();
    await expect(loading).toBeVisible({ timeout: 4000 });
  }, "resume");
  const initialResponse = await initialComparison;
  expect(initialResponse.ok()).toBe(true);
  const initialData: MultiProjectComparisonResponse = await initialResponse.json();
  const originalRow = initialData.projects.find(project => project.id === projectId);
  if (!originalRow) throw new Error("The comparison is missing the checkout project.");
  expect(originalRow).toMatchObject({ analysis_run_id: original.last_analysis_run_id, primary_metric: originalMetric });
  const dashboard = page.getByTestId("comparison-dashboard");
  await expect(dashboard).toBeVisible();
  await expect(loading).toHaveCount(0);

  await test.step("plots each project's selected power on a shared numeric MDE scale", async () => {
    const points = initialData.projects.flatMap(({ project_name, sensitivity }) => {
      if (!sensitivity) throw new Error(`Missing sensitivity grid for ${project_name}.`);
      return sensitivity.cells
        .filter(cell => cell.power === sensitivity.current_power)
        .map(cell => ({ ...cell, projectName: project_name }));
    }).sort((left, right) => left.mde - right.mde);
    const mdes = Array.from(new Set(points.map(point => point.mde)));
    const uniqueMde = referenceDesign.metrics.mde_pct;
    const uniquePoints = points.filter(point => point.mde === uniqueMde);
    expect(uniquePoints).toHaveLength(1);
    expect(uniquePoints[0].projectName).toBe(referenceName);

    const chart = dashboard.locator('section[aria-labelledby="comparison-power-curves-heading"]');
    const plot = chart.getByRole("application");
    const curves = plot.locator(".recharts-line-curve");
    await expect(curves).toHaveCount(initialData.projects.length);
    for (const curve of await curves.all()) {
      await expect(curve).toHaveAttribute("d", /^M[^M]*[LC][^M]*$/);
    }
    const dots = plot.locator(".recharts-line-dot");
    await expect(dots).toHaveCount(points.length);
    const x = await dots.evaluateAll(elements => elements.map(dot => Number(dot.getAttribute("cx"))).sort((a, b) => a - b));
    const width = x[x.length - 1] - x[0];
    const mdeSpan = mdes[mdes.length - 1] - mdes[0];
    expect(width).toBeGreaterThan(0);
    for (const [index, point] of points.entries()) {
      expect(x[index]).toBeCloseTo(x[0] + (point.mde - mdes[0]) / mdeSpan * width, 2);
    }

    const tooltip = chart.locator(".recharts-tooltip-wrapper");
    const tooltipLabel = tooltip.locator(".recharts-tooltip-label");
    await plot.focus();
    await expect(tooltipLabel).toHaveText(`MDE: ${mdes[0]}%`);
    for (const mde of mdes.slice(1, mdes.indexOf(uniqueMde) + 1)) {
      await page.keyboard.press("ArrowRight");
      await expect(tooltipLabel).toHaveText(`MDE: ${mde}%`);
    }
    const entries = tooltip.locator(".recharts-tooltip-item");
    await expect(entries).toHaveCount(1);
    await expect(entries).toContainText(referenceName);
    await expect(entries).toContainText(`${uniquePoints[0].sample_size_per_variant.toLocaleString("en-US")} users / variant on average`);
  });

  const latestDesign = await designWithObservations(latestMetric, 200, 15);
  const saved = await request.put(`${projectsPath}/${projectId}`, { data: latestDesign });
  expect(saved.ok()).toBe(true);
  const latest = await saveAnalysis(projectId, latestDesign);
  expect(latest.last_analysis_run_id).toBeTruthy();
  expect(latest.last_analysis_run_id).not.toBe(original.last_analysis_run_id);
  const current = await request.get(`${projectsPath}/${projectId}`);
  expect(current.ok()).toBe(true);
  expect(await current.json()).toMatchObject({
    last_analysis_run_id: latest.last_analysis_run_id,
    payload: { metrics: { primary_metric_name: latestMetric } },
  });

  const simulation = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === "POST" && url.pathname === comparisonPath &&
      url.searchParams.get("include_monte_carlo") === "true";
  });
  await dashboard.getByTestId("comparison-distribution-toggle").click();
  const simulationResponse = await simulation;
  expect(simulationResponse.ok()).toBe(true);
  const simulationData: MultiProjectComparisonResponse = await simulationResponse.json();

  const downloadPromise = page.waitForEvent("download");
  await dashboard.getByRole("button", { name: "Export comparison Markdown", exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("comparison-dashboard.md");
  const reportPath = await download.path();
  const markdown = readFileSync(reportPath, "utf8");

  expect.soft(simulationData.projects.find(project => project.id === projectId)).toMatchObject({
    analysis_run_id: original.last_analysis_run_id,
    primary_metric: originalMetric,
  });
  expect.soft(simulationData.monte_carlo_distribution?.[projectId]?.probability_uplift_positive ?? 0).toBeGreaterThan(0.99);
  await expect.soft(dashboard.getByTestId(`comparison-distribution-probability-${projectId}`))
    .toContainText("100% chance uplift stays positive");
  expect.soft(markdown).toContain(`## ${projectName}\n\n- Metric type: binary\n- Primary metric: ${originalMetric}\n- Total sample size: ${originalRow.total_sample_size}\n`);
  expect.soft(markdown).not.toContain(latestMetric);
});

test("exports a replacement comparison while its previous download is pending", async ({ page, request }) => {
  const sample: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const projectNames = ["Replacement comparison base", "Replacement comparison before", "Replacement comparison after"];
  const projectIds: string[] = [];
  for (const projectName of projectNames) {
    const design = { ...sample, project: { ...sample.project, project_name: projectName } };
    if (projectName === projectNames[2]) {
      design.metrics = {
        ...sample.metrics, metric_type: "continuous", primary_metric_name: "order_value", baseline_value: 50, std_dev: 10,
        power: 0.87525
      };
    }
    const created = await request.post("/api/v1/projects", { data: design });
    expect(created.ok()).toBe(true);
    const { id }: ProjectRecord = await created.json();
    const analysis = await request.post("/api/v1/analyze", { data: design });
    expect(analysis.ok()).toBe(true);
    const saved = await request.post(`/api/v1/projects/${id}/analysis`, { data: await analysis.json() });
    expect(saved.ok()).toBe(true);
    projectIds.push(id);
  }

  await page.goto("/?admin=1");
  await page.getByRole("button", { name: projectNames[0], exact: true }).click();
  await page.getByRole("button", { name: "Open snapshot", exact: true }).click();
  await page.getByRole("button", { name: "Comparison Sidebar", exact: true }).click();
  const checkboxes = projectIds.map(id => page.getByTestId("project-compare-checkbox").and(page.locator(`[data-project-id="${id}"]`)));
  const compare = page.getByTestId("project-compare-submit");
  await checkboxes[0].check();
  await checkboxes[1].check();
  await compare.click();

  const dashboard = page.getByTestId("comparison-dashboard");
  const displayedProjects = dashboard.getByRole("region", { name: "Projects", exact: true });
  await expect(displayedProjects.getByText(projectNames[1], { exact: true })).toBeVisible();
  const markdown = dashboard.getByRole("button", { name: "Export comparison Markdown", exact: true });
  const pdf = dashboard.getByRole("button", { name: "Export comparison PDF", exact: true });
  let releasePrevious!: () => void;
  const holdPrevious = new Promise<void>(resolve => { releasePrevious = resolve; });
  await page.route("**/api/v1/export/comparison", async route => {
    const response = await route.fetch();
    await holdPrevious;
    await route.fulfill({ response });
  }, { times: 1 });

  try {
    await markdown.click();
    await expect(pdf).toBeDisabled();
    await checkboxes[1].uncheck();
    await checkboxes[2].check();
    await compare.click();
    await expect(displayedProjects.getByText(projectNames[2], { exact: true })).toBeVisible();
    await expect(pdf).toBeEnabled({ timeout: 5_000 });
    const curves = dashboard.getByRole("region", { name: "Power curves" });
    const relative = curves.getByRole("figure", { name: "MDE %", exact: true });
    const absolute = curves.getByRole("figure", { name: /order_value/ });
    await expect(relative.getByTestId("power-curve-series")).toHaveText([`${projectNames[0]} · 80% power`]);
    await expect(absolute.getByTestId("power-curve-series")).toHaveText([`${projectNames[2]} · 87.525% power`]);
    for (const [figure, value] of [[relative, /[\d.,]+%$/], [absolute, /[\d.,]+$/]] as const) {
      await expect(figure.locator(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value").first()).toHaveText(value);
      await figure.getByRole("application").focus();
      await expect(figure.locator(".recharts-tooltip-label")).toHaveText(value);
    }

    const replacementDownload = page.waitForEvent("download");
    await markdown.click();
    const replacementReport = readFileSync(await (await replacementDownload).path(), "utf8");
    expect(replacementReport).toContain(`## ${projectNames[2]}`);
    expect(replacementReport).not.toContain(`## ${projectNames[1]}`);

    const previousDownload = page.waitForEvent("download");
    releasePrevious();
    const previousReport = readFileSync(await (await previousDownload).path(), "utf8");
    expect(previousReport).toContain(`## ${projectNames[1]}`);
    expect(previousReport).not.toContain(`## ${projectNames[2]}`);
  } finally {
    releasePrevious();
  }
});

test("restores one copy when a workspace backup is selected twice during validation", async ({ page, request }) => {
  const payload = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const name = `Restore once ${test.info().retry}`;
  payload.project.project_name = name;
  const timestamp = "2026-01-01T12:00:00Z";
  const backup = {
    name: "workspace.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      schema_version: 1, generated_at: timestamp, analysis_runs: [], export_events: [],
      projects: [{ id: "original", project_name: name, payload_schema_version: 1, payload,
        created_at: timestamp, updated_at: timestamp }]
    }))
  };
  await page.goto("/?admin=1");
  await expect(page.getByRole("button", { name: "Import workspace JSON" })).toBeEnabled();
  const onboarding = page.getByRole("button", { name: "Import project", exact: true });
  const choosing = page.waitForEvent("filechooser");
  await onboarding.click();
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const validation = page.waitForRequest("**/api/v1/workspace/validate");
  let availableDuringRestore: boolean;
  await page.route("**/api/v1/workspace/validate", async route => {
    await pending;
    await route.continue();
  }, { times: 1 });
  try {
    await (await choosing).setFiles(backup);
    await validation;
    await expect(page.locator("aside").getByRole("button", { name: "Importing..." })).toBeDisabled();
    availableDuringRestore = await onboarding.isEnabled();
    // This selection can have been made from the other picker before the first file was read.
    await page.locator('aside input[aria-label="Import workspace file"]').setInputFiles(backup);
  } finally {
    release();
  }
  await expect(page.getByText(/Imported workspace backup: 1 project,/).first()).toBeVisible();
  await expect(onboarding).toBeEnabled();
  const response = await request.get("/api/v1/projects", { params: { q: name, include_archived: true } });
  expect(response.ok()).toBe(true);
  expect((await response.json()).total).toBe(1);
  expect(availableDuringRestore).toBe(false);
});

test("does not import a workspace validated under a previous session token", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const name = `Changed session restore ${Date.now()}`;
  payload.project.project_name = name;
  const timestamp = new Date().toISOString();
  const file = {
    name: "session.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      schema_version: 1, generated_at: timestamp, analysis_runs: [], export_events: [],
      projects: [{ id: "session", project_name: name, payload_schema_version: 1, payload,
        created_at: timestamp, updated_at: timestamp }]
    }))
  };
  await page.goto("/?admin=1");
  await page.getByRole("button", { name: "System", exact: true }).click();
  const input = page.locator('aside input[aria-label="Import workspace file"]');
  const picker = page.getByRole("button", { name: "Import workspace JSON" });
  await expect(picker).toBeEnabled();
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  let writes = 0;
  page.on("request", request => {
    if (request.url().endsWith("/api/v1/workspace/import")) writes++;
  });
  await page.route("**/api/v1/workspace/validate", async route => {
    const response = await route.fetch();
    await pending;
    await route.fulfill({ response });
  }, { times: 1 });
  try {
    const started = page.waitForRequest("**/api/v1/workspace/validate");
    await input.setInputFiles(file);
    await started;
    await page.locator("#api-session-token").fill("replacement-session");
    await page.getByRole("button", { name: "Save token", exact: true }).click();
    await expect(page.locator("aside").getByText(/Backend is open\. A session token/)).toBeVisible();
  } finally {
    release();
  }
  await expect(picker).toBeEnabled();
  expect(writes).toBe(0);
  await expect(page.getByText(/Workspace import stopped/).first()).toBeVisible();
  await input.setInputFiles(file);
  await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
  expect(writes).toBe(1);
  const result = await request.get("/api/v1/projects", { params: { q: name } });
  expect((await result.json()).total).toBe(1);
});

function workspaceFile(title: string, schemaVersion: number | string = 1) {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const name = `Demo - ${title}`;
  payload.project.project_name = name;
  const timestamp = new Date().toISOString();
  return {
    name: "restore.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      schema_version: schemaVersion, generated_at: timestamp, analysis_runs: [], export_events: [],
      projects: [{ id: "original", project_name: name, payload_schema_version: 1, payload,
        created_at: timestamp, updated_at: timestamp }]
    }))
  };
}

for (const schemaVersion of ["1", "1.0", " +0_1.00 "]) {
  test(`restores a legacy workspace with string schema version "${schemaVersion}" unchanged`, async ({ page, request }) => {
    const title = `Legacy schema ${Date.now()}`;
    const file = workspaceFile(title, schemaVersion);
    const submissions: (Buffer | null)[] = [];
    page.on("request", req => {
      if (req.url().endsWith("/api/v1/workspace/import")) submissions.push(req.postDataBuffer());
    });
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Import project", exact: true })).toBeEnabled();
    const check = page.waitForResponse("**/api/v1/workspace/validate");
    await page.getByLabel("Import workspace file").setInputFiles(file);
    const validated = await check;
    expect(await validated.json()).toMatchObject({ status: "valid", schema_version: 1 });
    await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
    expect(submissions).toEqual([file.buffer]);
    const result = await request.get("/api/v1/projects", { params: { q: title } });
    const { projects, total } = await result.json();
    expect(total).toBe(1);
    await expect(await request.delete(`/api/v1/projects/${projects[0].id}`)).toBeOK();
  });
}

test("rejects an out-of-range workspace project version and restores the exact SQLite limit", async ({ page, request }) => {
  const title = `Version boundary ${Date.now()}`;
  const file = workspaceFile(title);
  // JavaScript numbers round both of these SQLite boundary values to the same number.
  const withVersion = (version: string) => ({
    ...file,
    buffer: Buffer.from(file.buffer.toString("utf8").replace('"payload_schema_version":1', `"payload_schema_version":${version}`))
  });
  let writes = 0;
  page.on("request", request => {
    if (request.url().endsWith("/api/v1/workspace/import")) writes++;
  });
  await page.goto("/");
  const picker = page.getByRole("button", { name: "Import project", exact: true });
  const input = page.getByLabel("Import workspace file");
  await expect(picker).toBeEnabled();
  await input.setInputFiles(withVersion("9223372036854775808"));
  const error = page.getByText(/A project version number is outside the range/);
  await expect(error.first()).toBeVisible();
  await expect(picker).toBeEnabled();
  expect(writes).toBe(0);

  await input.setInputFiles(withVersion("9223372036854775807"));
  await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
  await expect(error).toHaveCount(0);
  expect(writes).toBe(1);
  const result = await request.get("/api/v1/projects", { params: { q: title } });
  const { projects, total } = await result.json();
  expect(total).toBe(1);
  expect(await result.text()).toMatch(/"payload_schema_version":\s*9223372036854775807\b/);
  await expect(await request.delete(`/api/v1/projects/${projects[0].id}`)).toBeOK();
});

for (const viewport of [{ width: 1280, height: 850 }, { width: 360, height: 740 }]) {
  test(`keeps workspace buttons reachable under persistent alerts at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto("/?admin=1");
    const picker = page.getByRole("button", { name: "Import workspace JSON", exact: true });
    await expect(picker).toBeEnabled();
    const broken = { name: "broken.json", mimeType: "application/json", buffer: Buffer.from("{") };
    const alerts = page.locator('[role="alert"][data-type="error"]');
    await page.getByLabel("Import draft file").setInputFiles(broken);
    await expect(alerts).toHaveCount(1);
    await page.locator("aside").getByLabel("Import workspace file").setInputFiles(broken);
    await expect(alerts).toHaveCount(2);
    await picker.evaluate(el => el.scrollIntoView({ block: "end", behavior: "instant" }));
    await expectUncovered(picker);
    await expectUncovered(page.getByRole("button", { name: "Export workspace JSON" }));
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), picker.click()]);
    await chooser.setFiles([]);
    await expect(alerts).toHaveCount(2);
  });
}

test("keeps the Chinese backup alert dismissible on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/?lang=zh");
  await expect(page.getByRole("button", { name: "导入项目", exact: true })).toBeEnabled();
  await page.getByLabel("导入工作区文件").setInputFiles({
    name: "broken.json", mimeType: "application/json", buffer: Buffer.from("{")
  });

  const alert = page.locator('[role="alert"][aria-live="assertive"]');
  await expect(alert).toContainText("备份文件的 JSON 格式有误");
  const close = alert.getByRole("button", { name: "关闭通知" });
  const size = await close.evaluate(button => {
    const text = document.createRange();
    text.selectNodeContents(button);
    return { lines: text.getClientRects().length, width: button.clientWidth, height: button.clientHeight };
  });
  expect(size.lines).toBe(1);
  expect(Math.min(size.width, size.height)).toBeGreaterThanOrEqual(24);
  await close.click();
  await expect(alert).toHaveCount(0);
});

test("requires a matching workspace validation before writing and reports an unconfirmed import", async ({ page, request }) => {
  const title = `Unconfirmed restore ${Date.now()}`;
  const file = workspaceFile(title);
  let writes = 0;
  await page.route("**/api/v1/workspace/validate", async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.counts.projects = 0;
    await route.fulfill({ response, json: data });
  }, { times: 1 });
  await page.route("**/api/v1/workspace/import", async route => {
    writes++;
    const response = await route.fetch();
    await route.fulfill({ response, json: { status: "imported" } });
  });
  await page.goto("/");
  const picker = page.getByRole("button", { name: "Import project", exact: true });
  const input = page.getByLabel("Import workspace file");
  await expect(picker).toBeEnabled();
  const validated = page.waitForResponse("**/api/v1/workspace/validate");
  await input.setInputFiles(file);
  await validated;
  await expect(picker).toBeEnabled();
  expect(writes).toBe(0);
  await expect(page.getByText(/Backup validation could not be confirmed/).first()).toBeVisible();
  await input.setInputFiles(file);
  await expect(page.getByText(/Import could not be confirmed/).first()).toBeVisible();
  await expect(page.getByText(/Backup validation could not be confirmed/)).toHaveCount(0);
  await expect(page.getByText(/Imported workspace backup:/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: new RegExp(title) })).toBeVisible();
  // A later preflight failure cannot rule out the earlier committed write.
  const broken = { name: "broken.json", mimeType: "application/json", buffer: Buffer.from("{") };
  const alerts = page.locator('[role="alert"][data-type="error"]');
  for (let attempt = 0; attempt < 2; attempt++) {
    await input.setInputFiles(broken);
    await expect(picker).toBeEnabled();
    await expect(alerts.filter({ hasText: "invalid JSON" })).toHaveCount(1);
    await expect(alerts.filter({ hasText: "Import could not be confirmed" })).toHaveCount(1);
  }
  expect(writes).toBe(1);
  const result = await request.get("/api/v1/projects", { params: { q: title } });
  const { projects, total } = await result.json();
  expect(total).toBe(1);
  await expect(await request.delete(`/api/v1/projects/${projects[0].id}`)).toBeOK();
});

test("resumes rate-limited workspace validation and import only on request", async ({ page, request }) => {
  const title = `Limited restore ${Date.now()}`;
  const file = workspaceFile(title);
  file.buffer = Buffer.concat([Buffer.from("\uFEFF"), file.buffer]);
  file.name = "workspace-" + "LongFileName".repeat(15) + ".json";
  await page.setViewportSize({ width: 360, height: 780 });
  const attempts: string[] = [];
  let catalogRequests = 0;
  const sidebarReads: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/v1/diagnostics" ||
        (url.pathname === "/api/v1/projects" && !url.searchParams.has("q"))) sidebarReads.push(url.pathname);
  });
  await page.clock.install();
  await page.route("**/api/v1/workspace/*", async route => {
    const phase = new URL(route.request().url()).pathname.split("/").pop()!;
    const first = !attempts.includes(phase);
    attempts.push(phase);
    expect(route.request().postDataBuffer()).toEqual(file.buffer);
    if (first) {
      await route.fulfill({ status: 429, headers: { "Retry-After": "30" }, body: "Private gateway detail" });
      return;
    }
    await route.continue();
  });
  await page.route(url => url.pathname === "/api/v1/projects" && url.searchParams.has("q"), async route => {
    catalogRequests++;
    await route.continue();
  });
  await page.goto("/");
  const picker = page.getByRole("button", { name: "Import project", exact: true });
  const resume = page.getByRole("button", { name: "Continue import", exact: true });
  await expect(picker).toBeEnabled();
  await expect(page.getByRole("region", { name: "Explore live demo projects" })).toBeVisible();
  await page.getByLabel("Import workspace file").setInputFiles(file);
  for (const expected of [["validate"], ["validate", "validate", "import"]]) {
    await expect(resume).toBeDisabled({ timeout: 3500 });
    await expect(picker).toBeDisabled();
    await expect(page.getByRole("status").filter({ hasText: "Too many requests" })).toContainText(file.name);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
    await expect(page.getByText("Private gateway detail")).toHaveCount(0);
    await page.clock.fastForward(31_000);
    await expect(resume).toBeEnabled();
    expect(attempts).toEqual(expected);
    expect(catalogRequests).toBe(1);
    await resume.press("Enter");
  }
  await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
  await expect(resume).toHaveCount(0);
  await expect(picker).toBeEnabled();
  await expect(page.getByRole("button", { name: new RegExp(title) })).toBeVisible();
  expect(attempts).toEqual(["validate", "validate", "import", "import"]);
  expect(catalogRequests).toBe(2);
  expect(sidebarReads).toEqual(["/api/v1/diagnostics"]);
  const result = await request.get("/api/v1/projects", { params: { q: title } });
  const { projects, total } = await result.json();
  expect(total).toBe(1);
  await expect(await request.delete(`/api/v1/projects/${projects[0].id}`)).toBeOK();
});

test("cancels a rate-limited workspace import on dismissal or a session change", async ({ page }) => {
  const file = workspaceFile("Cancelled restore");
  let validations = 0;
  let writes = 0;
  await page.clock.install();
  await page.route("**/api/v1/workspace/validate", async route => {
    validations++;
    await route.continue();
  });
  await page.route("**/api/v1/workspace/import", async route => {
    writes++;
    await route.fulfill({ status: 429, headers: { "Retry-After": "30" }, json: { error_code: "rate_limited" } });
  });
  await page.goto("/?admin=1");
  const picker = page.getByRole("button", { name: "Import workspace JSON", exact: true });
  const cancel = page.getByRole("button", { name: "Cancel import", exact: true });
  const input = page.locator('aside input[aria-label="Import workspace file"]');
  await expect(picker).toBeEnabled();
  await input.setInputFiles(file);
  await expect(cancel).toBeEnabled({ timeout: 3500 });
  await expect(picker).toBeDisabled();
  await page.getByRole("button", { name: "System", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: file.name })).toBeVisible();
  await expect(picker).toBeDisabled();
  await expect(page.getByRole("button", { name: "Continue import", exact: true })).toBeDisabled();
  await expect(cancel).toBeEnabled();
  await cancel.click();
  await expect(picker).toBeEnabled();
  expect(validations).toBe(1);
  expect(writes).toBe(1);
  await input.setInputFiles(file);
  await expect(cancel).toBeEnabled();
  await expect(picker).toBeDisabled();
  await page.locator("#api-session-token").fill("replacement-session");
  await page.getByRole("button", { name: "Save token", exact: true }).click();
  await expect(picker).toBeEnabled();
  await page.clock.fastForward(31_000);
  await expect(cancel).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Continue import", exact: true })).toHaveCount(0);
  expect(validations).toBe(2);
  expect(writes).toBe(2);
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

  // Playwright can refetch a response consumed as a Blob. A second export has a new timestamp and checksum.
  let exportedBody: Buffer | undefined;
  await page.route("**/api/v1/workspace/export", async route => {
    const response = await route.fetch();
    exportedBody = await response.body();
    await route.fulfill({ response });
  }, { times: 1 });
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export workspace JSON" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toContain("ab-test-workspace-");
  const bundlePath = await download.path();
  if (!bundlePath) throw new Error("Workspace export did not produce a local file.");
  const archive = readFileSync(bundlePath);
  expect(archive).toEqual(exportedBody);
  const workspaceBundle = JSON.parse(archive.toString("utf8")) as {
    projects?: unknown[];
  };
  const importedProjectCount = workspaceBundle.projects?.length ?? 0;
  expect(importedProjectCount).toBeGreaterThan(0);

  // The Import button clicks a hidden file input; drive the input directly.
  const validated = page.waitForRequest(request => request.url().endsWith("/api/v1/workspace/validate"));
  const imported = page.waitForRequest(request => request.url().endsWith("/api/v1/workspace/import"));
  await page
    .locator('input[type="file"][aria-label="Import workspace file"]')
    .setInputFiles(bundlePath);
  expect((await validated).postDataBuffer()).toEqual(archive);
  expect((await imported).postDataBuffer()).toEqual(archive);
  await expect(page.getByText(/Validated workspace backup/).first()).toBeVisible({
    timeout: 20000
  });
  await expect(
    page.getByText(
      `Imported workspace backup: ${importedProjectCount.toLocaleString("en")} ${importedProjectCount === 1 ? "project" : "projects"},`
    ).first()
  ).toBeVisible();
});

test("opens a newly restored demo from the same landing page", async ({ page }) => {
  const title = "Restored checkout demo";
  const name = `Demo - ${title}`;
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  payload.project.project_name = name;
  const timestamp = new Date().toISOString();
  await page.goto("/", { waitUntil: "networkidle" });
  const card = page.getByRole("button", { name: new RegExp(title) });
  await expect(card).toHaveCount(0);
  await page.locator('input[aria-label="Import workspace file"]').setInputFiles({
    name: "restored-demo.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      schema_version: 1, generated_at: timestamp,
      projects: [{ id: "old-demo", project_name: name, payload_schema_version: 1, payload, created_at: timestamp, updated_at: timestamp }],
      analysis_runs: [], export_events: []
    }))
  });
  await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
  await expect(card).toBeVisible({ timeout: 2500 });
  await card.click();
  await expect(page.locator("#project-project_name")).toHaveValue(name);
  const opened = page.getByRole("status").filter({ hasText: name });
  await expect(opened).toContainText(`Loaded project ${name} into the wizard.`);
  await page.locator("select.lang-select").selectOption("ru");
  await expect(opened).toContainText(`Проект ${name} загружен в форму.`);
  await expect(page.getByText(`Loaded project ${name} into the wizard.`, { exact: true })).toHaveCount(0);
});

test("opens an older restored demo through Show more demos on the guest landing page", async ({ page, request }) => {
  const fixture: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const prefix = `Demo - Landing restore ${Date.now()}`;
  const restoredName = `${prefix} older project`;
  const olderTimestamp = "2024-01-01T00:00:00.000Z";
  // Keep the guest catalogue independent of projects left by other scenarios.
  await page.route(url => url.pathname === "/api/v1/projects" && url.searchParams.get("q") === "Demo -", async route => {
    const url = new URL(route.request().url());
    url.searchParams.set("q", prefix);
    await route.continue({ url: url.href });
  });

  try {
    for (const index of [1, 2, 3, 4]) {
      const payload = { ...fixture, project: { ...fixture.project, project_name: `${prefix} recent project ${index}` } };
      await expect(await request.post("/api/v1/projects", { data: payload })).toBeOK();
    }

    await page.goto("/");
    const gallery = page.getByRole("region", { name: "Explore live demo projects" });
    const recentCards = gallery.getByRole("button", { name: /recent project \d/ });
    const restoredCard = gallery.getByRole("button", { name: /older project/ });
    const showMore = gallery.getByRole("button", { name: "Show more demos", exact: true });
    await expect(recentCards).toHaveCount(4);
    await expect(showMore).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Import project", exact: true })).toBeEnabled();

    await page.locator('input[aria-label="Import workspace file"]').setInputFiles({
      name: "older-demo.json", mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify({
        schema_version: 1, generated_at: new Date().toISOString(), analysis_runs: [], export_events: [],
        projects: [{
          id: "older-demo", project_name: restoredName, payload_schema_version: 1,
          payload: { ...fixture, project: { ...fixture.project, project_name: restoredName } },
          created_at: olderTimestamp, updated_at: olderTimestamp
        }]
      }))
    });
    await expect(page.getByText(/Imported workspace backup: 1 project/).first()).toBeVisible();
    await expect(showMore).toBeVisible({ timeout: 3000 });
    await expect(recentCards).toHaveCount(4);
    await expect(restoredCard).toBeHidden();
    await showMore.press("Enter");
    await expect(restoredCard).toBeVisible();
    await expect(restoredCard).toBeFocused();
    await expect(showMore).toHaveCount(0);
    await restoredCard.click();
    await expect(page.locator("#project-project_name")).toHaveValue(restoredName);
  } finally {
    const response = await request.get("/api/v1/projects", { params: { q: prefix } });
    await expect(response).toBeOK();
    const { projects } = await response.json() as { projects: Array<{ id: string; project_name: string }> };
    for (const project of projects.filter(project => project.project_name.startsWith(`${prefix} `))) {
      await expect(await request.delete(`/api/v1/projects/${project.id}`)).toBeOK();
    }
  }
});

async function restoreDemoWithOlderLink(request: APIRequestContext, title: string, linked = true) {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  payload.project.project_name = `Demo - ${title}`;
  const timestamp = new Date().toISOString();
  const runs = [];
  for (let index = 0; index < 4; index++) {
    const response = await request.post("/api/v1/analyze", { data: {
      ...payload, setup: { ...payload.setup, expected_daily_traffic: 1000 * (index + 1) }
    } });
    await expect(response).toBeOK();
    const analysis: AnalysisResponse = await response.json();
    runs.push({ id: `run-${index}`, project_id: "original", created_at: `2026-01-0${index + 1}T12:00:00Z`, analysis });
  }
  const linkedDays = runs[0].analysis.calculations.results.estimated_duration_days;
  expect(runs[3].analysis.calculations.results.estimated_duration_days).not.toBe(linkedDays);
  const imported = await request.post("/api/v1/workspace/import", { data: {
    schema_version: 1, generated_at: timestamp, analysis_runs: runs, export_events: [],
    projects: [{ id: "original", project_name: payload.project.project_name, payload_schema_version: 1, payload,
      created_at: runs[0].created_at, updated_at: timestamp, last_analysis_run_id: linked ? runs[0].id : null }]
  } });
  await expect(imported).toBeOK();
  return linked ? linkedDays : runs[3].analysis.calculations.results.estimated_duration_days;
}

test("keeps translated sequential limits readable in a narrow restored demo", async ({ page, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  payload.project.project_name = "Demo - Saved stopping limits";
  payload.setup.traffic_split = [80, 20];
  payload.metrics.planned_test = "z_test";
  payload.constraints.n_looks = 2;
  const response = await request.post("/api/v1/analyze", { data: payload });
  await expect(response).toBeOK();
  const analysis: AnalysisResponse = await response.json();
  analysis.calculations.sequential_boundaries![0] = {
    look: 1, info_fraction: 0.5, alpha_spent: 0.000001, upper_boundary_z: 4.5678, lower_boundary_z: -4.1234,
    sample_size_cumulative: 12500
  };
  const timestamp = new Date().toISOString();
  const imported = await request.post("/api/v1/workspace/import", { data: {
    schema_version: 1, generated_at: timestamp, export_events: [],
    projects: [{ id: "p1", project_name: payload.project.project_name, payload_schema_version: 1, payload,
      created_at: timestamp, updated_at: timestamp, last_analysis_run_id: "s1" }],
    analysis_runs: [{ id: "s1", project_id: "p1", created_at: timestamp, analysis }]
  } });
  await expect(imported).toBeOK();
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto("/");
  await page.getByRole("button", { name: /Saved stopping limits/ }).click();
  const toggle = page.getByRole("button", { name: /^Sequential design/ });
  await toggle.click();
  const region = page.locator(`[id="${await toggle.getAttribute("aria-controls")}"]`);
  const chart = region.getByRole("img");
  await expect(chart).toBeVisible();
  for (const lang of ["ru", "ar", "de", "es", "fr", "zh", "en"]) {
    if (lang === "ru" || lang === "ar") {
      await page.setViewportSize({ width: 320, height: lang === "ru" ? 640 : 780 });
    }
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    const { results, livePreview } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    const labels = results.sequentialDesign.columns;
    await expect.soft(region, lang).toContainText(livePreview.averageUsersPerVariant);
    const number = new Intl.NumberFormat(lang, { numberingSystem: "latn", maximumFractionDigits: 6 });
    const row = region.locator("tbody tr").first();
    const values = [0.000001, -4.1234, 4.5678].map(n => number.format(n));
    expect.soft((await row.locator("td").allTextContents()).slice(-3), lang).toEqual(values);
    expect.soft((await region.locator("thead th").allTextContents()).slice(-2), lang)
      .toEqual([labels.lowerBoundary, labels.upperBoundary]);
    const plot = chart.getByRole("application");
    const tooltip = region.locator(".recharts-tooltip-wrapper");
    // A mouse left over the first look must not mask the keyboard selection.
    await plot.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await plot.hover({ position: { x: 56, y: 100 } });
    await expect(tooltip).toContainText(`${labels.look} 1`, { timeout: 3000 });
    if (lang === "ru") {
      await expect(page.getByRole("status").filter({ hasText: /Saved stopping limits/ })).toBeInViewport();
    }
    await expectUncovered(plot);
    await expectUncovered(tooltip);
    await plot.focus();
    await plot.press("ArrowRight");
    await expect(tooltip).toContainText(`${labels.look} 2`, { timeout: 3000 });
    await expect(tooltip).not.toContainText(results.sequentialDesign.cumulativeSample);
    if (lang === "ru") {
      // A late font load can move the focused plot down while the readout is open.
      await plot.evaluate(el => scrollBy({ top: el.getBoundingClientRect().bottom - innerHeight + 24, behavior: "instant" }));
    }
    await page.keyboard.press("ArrowLeft");
    await expect(tooltip).toContainText(`${labels.look} 1`);
    await expect(tooltip).toBeVisible();
    await expectUncovered(tooltip);
    const text = await tooltip.textContent();
    for (const value of [labels.lowerBoundary, labels.upperBoundary, labels.cumulativeAlphaSpent,
      results.sequentialDesign.cumulativeSample, ...values, number.format(12500)]) {
      expect.soft(text, lang).toContain(value);
    }
    if (lang !== "en") expect.soft(await chart.getAttribute("aria-label"), lang).not.toContain("boundaries across");
    const overflow = await chart.evaluate(el => {
      const card = el.closest(".card")!.getBoundingClientRect();
      const box = el.querySelector("svg")!.getBoundingClientRect();
      const tip = el.querySelector(".recharts-tooltip-wrapper")!.getBoundingClientRect();
      const axis = el.querySelector(".recharts-yAxis line")!.getBoundingClientRect().left;
      const ticks = Array.from(el.querySelectorAll(".recharts-yAxis-tick-labels text"));
      return Math.max(document.documentElement.scrollWidth - innerWidth, card.left - box.left, box.right - card.right,
        card.left - tip.left, tip.right - card.right, box.bottom - tip.top,
        ...ticks.map(tick => tick.getBoundingClientRect().right - axis));
    });
    expect.soft(overflow, lang).toBeLessThanOrEqual(1);
    const whole = await row.evaluate(el => {
      const grid = el.closest("table")!.parentElement!;
      const rtl = getComputedStyle(el).direction === "rtl";
      const frame = grid.getBoundingClientRect();
      const end = (grid.scrollWidth - grid.clientWidth) * (rtl ? -1 : 1);
      return [0, end / 2, end].every(offset => {
        grid.scrollLeft = offset;
        const look = el.querySelector("th")!.getBoundingClientRect();
        const left = rtl ? frame.left : look.right;
        const right = rtl ? look.left : frame.right;
        return Array.from(el.querySelectorAll("td")).every(cell => {
          const r = cell.getBoundingClientRect();
          const visible = Math.min(r.right, right) - Math.max(r.left, left);
          return visible <= 1 || visible >= r.width - 1;
        });
      });
    });
    expect.soft(whole, lang).toBe(true);
    // Arrow-key navigation can scroll the plot to make room for the readout.
    const width = await plot.evaluate(el => el.getBoundingClientRect().width);
    await plot.hover({ position: { x: width - 24, y: 100 } });
    await expect(tooltip).toContainText(`${labels.look} 2`, { timeout: 3000 });
    if (lang === "ru" || lang === "ar") {
      await verifyTableArrows(page, region.getByRole("table"), plot, lang === "ar");
    }
  }

  // A pending pointer update must not undo the key pressed in that same frame.
  await page.mouse.move(1, 1);
  await chart.getByRole("application").evaluate(async el => {
    const box = el.getBoundingClientRect();
    el.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: box.x + 56, clientY: box.y + 100 }));
    el.focus();
    el.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, key: "ArrowRight" }));
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  await expect(region.locator(".recharts-tooltip-wrapper")).toContainText("Look 2", { timeout: 3000 });
});

test("retries only the restored demo card after the project read is throttled", async ({ page, request }) => {
  const title = "Immediate opening";
  const days = await restoreDemoWithOlderLink(request, title, false);
  const requests: string[] = [];
  await page.clock.install();
  await page.route("**/api/v1/projects/*", route => route.fulfill({
    status: 503, headers: { "Retry-After": "30" }, json: { detail: "Private project gateway detail" }
  }), { times: 1 });
  page.on("request", req => {
    const path = new URL(req.url()).pathname;
    if (path.startsWith("/api/v1/projects") || req.method() !== "GET") requests.push(path);
  });
  await page.goto("/");
  const card = page.getByRole("button", { name: new RegExp(title) });
  await card.press("Enter");
  await expect(card).toBeDisabled({ timeout: 3000 });
  await expect(page.getByRole("status").filter({ hasText: "Service temporarily unavailable" })).toBeVisible();
  await expect(page.getByText("Private project gateway detail")).toHaveCount(0);
  await expect(page.locator("#project-project_name")).toHaveCount(0);
  const before = [...requests];
  await page.clock.fastForward(31_000);
  await expect(card).toBeEnabled();
  await expect(card).toContainText("Retry");
  expect(requests).toEqual(before);
  await card.press("Enter");
  await expect(page.getByText("Saved snapshot", { exact: true })).toBeVisible();
  await expect(page.locator("#stage-planning").getByText(`${days} days`, { exact: true })).toBeVisible();
  const project = before.at(-1);
  expect(project).toMatch(/^\/api\/v1\/projects\/[^/]+$/);
  expect(requests.filter(path => path !== "/api/v1/sensitivity")).toEqual([...before, project, `${project}/history`]);
});

test("restores the sensitivity table and power curve on demand without rerunning a saved demo", async ({ page, request }) => {
  const title = "Throttled sensitivity";
  const days = await restoreDemoWithOlderLink(request, title);
  const calls: string[] = [];
  const bodies: (string | null)[] = [];
  await page.clock.install();
  page.on("request", req => {
    const path = new URL(req.url()).pathname;
    if (path === "/api/v1/sensitivity") bodies.push(req.postData());
    else if (path.startsWith("/api/")) calls.push(path);
  });
  await page.route("**/api/v1/sensitivity", route => route.fulfill({
    status: 429, headers: { "Retry-After": "30" }, json: { detail: "Private sensitivity detail" }
  }), { times: 1 });
  await page.goto("/");
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await expect(page.getByText("Saved snapshot", { exact: true })).toBeVisible();
  const planning = page.locator("#stage-planning");
  await expect(planning.getByText(`${days} days`, { exact: true })).toBeVisible();
  const table = planning.getByRole("region", { name: /^Sensitivity/ });
  const retry = table.getByRole("button", { name: "Retry", exact: true });
  await expect(retry).toBeDisabled({ timeout: 3500 });
  await expect(table).toContainText("Too many requests");
  await expect(page.getByText("Private sensitivity detail")).toHaveCount(0);
  await planning.getByRole("button", { name: /^Power curve/ }).click();
  const curve = planning.getByRole("region", { name: /^Power curve/ });
  const curveRetry = curve.getByRole("button", { name: "Retry", exact: true });
  await expect(curveRetry).toBeDisabled();
  const before = [...calls];
  await page.clock.fastForward(31_000);
  await expect(retry).toBeEnabled();
  await expect(curveRetry).toBeEnabled();
  expect(bodies).toHaveLength(1);
  await curveRetry.press("Enter");
  await expect(table.getByRole("columnheader", { name: "MDE", exact: true })).toBeVisible();
  await expect(curve.getByRole("img", { name: /Power curve chart/ })).toBeVisible();
  await expect(retry).toHaveCount(0);
  await expect(curveRetry).toHaveCount(0);
  expect(bodies).toEqual([bodies[0], bodies[0]]);
  expect(calls).toEqual(before);
  expect(calls).not.toContain("/api/v1/analyze");
  const duration = table.getByRole("cell").first();
  await expect(duration).toHaveCSS("font-variant-numeric", "tabular-nums");
  await expect(duration).toHaveCSS("text-align", "right", { timeout: 2000 });
  await expect(table.getByRole("rowheader").first()).toHaveCSS("text-align", "right");
});

test("retries live stats only on request after a throttled probe for a restored demo", async ({ page, request }) => {
  const title = "Throttled live stats";
  const days = await restoreDemoWithOlderLink(request, title);
  const liveStatsPath = "**/api/v1/experiments/*/live-stats";
  const reads: string[] = [];
  await page.setViewportSize({ width: 360, height: 780 });
  await page.clock.install();
  page.on("request", req => {
    const path = new URL(req.url()).pathname;
    if (req.method() === "GET" && path.endsWith("/live-stats")) reads.push(path);
  });
  await page.route(liveStatsPath, route => route.fulfill({
    status: 429, headers: { "Retry-After": "30" }, json: { detail: "Private live stats detail" }
  }), { times: 1 });
  await page.goto("/");
  const probe = page.waitForResponse(liveStatsPath);
  await page.getByRole("button", { name: new RegExp(title) }).click();
  expect((await probe).status()).toBe(429);
  const snapshot = page.getByText("Saved snapshot", { exact: true });
  await expect(snapshot).toBeVisible();
  await page.getByRole("button", { name: /Live experiment/ }).click();
  const live = page.getByRole("region", { name: /Live experiment/ });
  const refresh = live.getByRole("button", { name: "Refresh live stats", exact: true });
  const status = live.getByRole("status");
  await expect(status).toContainText("Too many requests", { timeout: 3500 });
  await expect(refresh).toBeDisabled();
  await expect(live.getByText("Private live stats detail")).toHaveCount(0);
  const path = reads[0];
  expect(reads).toEqual([path]);

  await page.route(liveStatsPath, route => route.fulfill({
    status: 503, headers: { "Retry-After": "60" }, json: { detail: "Private live stats detail" }
  }), { times: 1 });
  await page.clock.fastForward(31_000);
  await expect(refresh).toBeEnabled();
  expect(reads).toEqual([path]);

  const unavailable = page.waitForResponse(liveStatsPath);
  await refresh.click();
  expect((await unavailable).status()).toBe(503);
  await expect(status).toContainText("Service temporarily unavailable");
  await expect(refresh).toBeDisabled();
  await expect(live.getByText("Private live stats detail")).toHaveCount(0);
  expect(reads).toEqual([path, path]);
  await page.clock.fastForward(31_000);
  await expect(refresh).toBeDisabled();
  await page.clock.fastForward(30_000);
  await expect(refresh).toBeEnabled();
  expect(reads).toEqual([path, path]);

  await page.route(liveStatsPath, async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), disclaimer: { detail: "Private live stats detail" } } });
  }, { times: 1 });
  const malformed = page.waitForResponse(liveStatsPath);
  await refresh.click();
  expect((await malformed).status()).toBe(200);
  await expect(live.getByText("Live stats unavailable.", { exact: true })).toBeVisible();
  await expect(live.getByText("Private live stats detail")).toHaveCount(0);
  await expect(refresh).toBeEnabled();
  await expect(snapshot).toBeVisible();
  expect(reads).toEqual([path, path, path]);

  const success = page.waitForResponse(liveStatsPath);
  await refresh.click();
  expect((await success).status()).toBe(200);
  await expect(live.getByText(/No exposures recorded yet/)).toBeVisible();
  await expect(live.getByText("Live stats unavailable.", { exact: true })).toHaveCount(0);
  await expect(status).toHaveCount(0);
  expect(reads).toEqual([path, path, path, path]);
  await expect(snapshot).toBeVisible();
  await expect(page.locator("#stage-planning").getByText(`${days} days`, { exact: true })).toBeVisible();
});

test("retries the decision readout only on request after throttling a restored demo", async ({ page, request }) => {
  const title = "Throttled decision readout";
  const days = await restoreDemoWithOlderLink(request, title);
  const liveStatsPath = "**/api/v1/experiments/*/live-stats";
  const decisionPath = "**/api/v1/experiments/*/decision";
  const decisions: string[] = [];
  await page.clock.install();
  page.on("request", req => {
    const path = new URL(req.url()).pathname;
    if (path.endsWith("/decision")) decisions.push(path);
  });
  await page.route(liveStatsPath, route => route.fulfill({
    status: 429, headers: { "Retry-After": "30" }, json: { detail: "Private live stats detail" }
  }), { times: 1 });
  await page.route(decisionPath, route => route.fulfill({
    status: 503, headers: { "Retry-After": "60" }, json: { detail: "Private decision gateway detail" }
  }), { times: 1 });
  await page.goto("/");
  const probe = page.waitForResponse(liveStatsPath);
  const card = page.getByRole("button", { name: new RegExp(title) });
  await expect(card).toContainText(`${days} days`);
  await card.click();
  expect((await probe).status()).toBe(429);
  const snapshot = page.getByText("Saved snapshot", { exact: true });
  await expect(snapshot).toBeVisible();
  await page.getByRole("button", { name: /Live experiment/ }).click();
  const live = page.getByRole("region", { name: /Live experiment/ });
  const refresh = live.getByRole("button", { name: "Refresh live stats", exact: true });
  await expect(live.getByRole("status")).toContainText("Too many requests");
  await page.getByRole("button", { name: /Decision readout/ }).click();
  const panel = page.getByRole("region", { name: /Decision readout/ });
  const synthesize = panel.getByRole("button", { name: "Synthesize decision", exact: true });
  await expect(synthesize).toBeDisabled();
  await page.clock.fastForward(31_000);
  await expect(synthesize).toBeEnabled();
  expect(decisions).toEqual([]);

  const unavailable = page.waitForResponse(decisionPath);
  await synthesize.click();
  expect((await unavailable).status()).toBe(503);
  await expect(panel).toContainText("Service temporarily unavailable");
  await expect(synthesize).toBeDisabled();
  await expect(refresh).toBeEnabled();
  await expect(page.getByText("Private decision gateway detail")).toHaveCount(0);
  await expect(snapshot).toBeVisible();
  expect(decisions).toHaveLength(1);
  await page.clock.fastForward(31_000);
  await expect(synthesize).toBeDisabled();
  await page.clock.fastForward(30_000);
  await expect(synthesize).toBeEnabled();
  expect(decisions).toHaveLength(1);

  await page.route(decisionPath, async route => {
    const response = await route.fetch();
    const readout = await response.json();
    await route.fulfill({ response, json: { ...readout, verdict: "ship", decision_status: "not_evaluable" } });
  }, { times: 1 });
  const malformed = page.waitForResponse(decisionPath);
  await synthesize.click();
  expect((await malformed).status()).toBe(200);
  await expect(panel.getByText("Decision readout unavailable.", { exact: true })).toBeVisible();
  await expect(panel.getByText("Ship it", { exact: true })).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "Download .md" })).toHaveCount(0);
  await expect(snapshot).toBeVisible();
  await expect(synthesize).toBeEnabled();

  const success = page.waitForResponse(decisionPath);
  await synthesize.click();
  expect((await success).status()).toBe(200);
  await expect(panel.getByText("Keep running", { exact: true })).toBeVisible();
  await expect(panel).not.toContainText("Service temporarily unavailable");
  expect(decisions).toEqual([decisions[0], decisions[0], decisions[0]]);
  await expect(snapshot).toBeVisible();
  await expect(page.locator("#stage-planning").getByText(`${days} days`, { exact: true })).toBeVisible();
});

test("translates offline statistics and decisions without rereading a restored demo", async ({ page, context, request }) => {
  const title = "Offline report";
  const days = await restoreDemoWithOlderLink(request, title);
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("/");
  const probe = page.waitForResponse("**/api/v1/experiments/*/live-stats");
  await page.getByRole("button", { name: new RegExp(title) }).click();
  expect((await probe).status()).toBe(200);
  const snapshot = page.getByText("Saved snapshot", { exact: true });
  await expect(snapshot).toBeVisible();
  await page.getByRole("button", { name: /Live experiment/ }).click();
  await page.getByRole("button", { name: /Decision readout/ }).click();
  const refresh = page.getByRole("button", { name: "Refresh live stats", exact: true });
  const decide = page.getByRole("button", { name: "Synthesize decision", exact: true });
  const errors = page.locator("#stage-execution .error, #stage-decision .error");
  const reads: string[] = [];
  page.on("request", req => {
    const path = new URL(req.url()).pathname;
    if (/\/(live-stats|decision)$/.test(path)) reads.push(path);
  });
  await context.setOffline(true);
  try {
    await refresh.click();
    await decide.click();
    await expect(errors).toHaveCount(2);
    await expect(snapshot).toBeVisible();
  } finally {
    await context.setOffline(false);
  }
  for (const lang of ["ru", "de", "fr", "es", "zh", "ar", "en"]) {
    const { results } = JSON.parse(readFileSync(new URL(`../../public/locales/${lang}.json`, import.meta.url), "utf8"));
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    expect.soft(await errors.allTextContents(), lang).toEqual([results.connectionError, results.connectionError]);
  }
  expect(reads).toHaveLength(2);
  await refresh.click();
  await expect(page.getByText(/No exposures recorded yet/)).toBeVisible();
  await decide.click();
  await expect(page.getByText("Keep running", { exact: true })).toBeVisible();
  await expect(errors).toHaveCount(0);
  expect(reads).toEqual([reads[0], reads[1], reads[0], reads[1]]);
  await expect(snapshot).toBeVisible();
  await expect(page.locator("#stage-planning").getByText(`${days} days`, { exact: true })).toBeVisible();
});

test("keeps restored report headings below the sticky toolbar when using the keyboard", async ({ page, request }) => {
  const title = "Report navigation";
  await restoreDemoWithOlderLink(request, title);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await expect(page.getByText("Saved snapshot", { exact: true })).toBeVisible();
  await expect.soft(page.locator("html")).toHaveCSS("scroll-behavior", "auto", { timeout: 1000 });
  for (const [width, lang, stage] of [
    [1280, "en", "planning"], [320, "ru", "posthoc"], [360, "ar", "execution"], [412, "de", "decision"]
  ] as const) {
    await page.setViewportSize({ width, height: 720 });
    await page.locator("select.lang-select").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    const target = `#stage-${stage}`;
    const link = page.locator(`nav a[href="${target}"]`);
    await link.press("Enter");
    await expect(page).toHaveURL(url => url.hash === target);
    const heading = page.locator(`${target}-heading`);
    await expect(heading).toBeInViewport({ ratio: 1 });
    const bounds = await heading.evaluate(el => ({
      heading: el.getBoundingClientRect().top,
      toolbar: document.querySelector(".topbar")!.getBoundingClientRect().bottom
    }));
    expect.soft(bounds.heading, `${lang} ${stage}`).toBeGreaterThanOrEqual(bounds.toolbar);
  }
});

test("opens the analysis advertised by a restored demo card beyond the first history page", async ({ page, request }) => {
  const title = "Checkout with a linked snapshot";
  const linkedDays = await restoreDemoWithOlderLink(request, title);
  await page.goto("/");
  const card = page.getByRole("button", { name: new RegExp(title) });
  await expect(card).toContainText(`${linkedDays} days`);
  await card.click();
  await expect(page.getByText("Saved snapshot", { exact: true })).toBeVisible();
  await expect(page.locator("#stage-planning").getByText(`${linkedDays} days`, { exact: true })).toBeVisible();
});

for (const linked of [true, false]) {
  test(`retries the saved demo snapshot on request after a throttled ${linked ? "linked analysis" : "legacy history"}`, async ({ page, request }) => {
    const title = linked ? "Limited linked snapshot" : "Limited legacy snapshot";
    const days = await restoreDemoWithOlderLink(request, title, linked);
    const reads: string[] = [];
    await page.clock.install();
    page.on("request", req => {
      const path = new URL(req.url()).pathname;
      if (path.startsWith("/api/v1/projects/") || path === "/api/v1/analyze") reads.push(path);
    });
    await page.route(linked ? "**/api/v1/projects/*/analysis/*" : "**/api/v1/projects/*/history?*", route =>
      route.fulfill({ status: linked ? 503 : 429, headers: { "Retry-After": "30" }, body: "Private gateway detail" }),
    { times: 1 });
    await page.goto("/");
    const card = page.getByRole("button", { name: new RegExp(title) });
    await expect(card).toContainText(`${days} days`);
    await card.click();
    const retry = page.getByRole("button", { name: "Open snapshot", exact: true });
    await expect(page.locator("#project-project_name")).toHaveValue(`Demo - ${title}`);
    await expect(retry).toBeDisabled({ timeout: 3500 });
    await expect(page.getByRole("status").filter({ hasText: linked ? "Service temporarily unavailable" : "Too many requests" })).toBeVisible();
    await expect(page.getByText("Private gateway detail")).toHaveCount(0);
    await page.getByRole("button", { name: "Next", exact: true }).click();
    const before = [...reads];
    await page.clock.fastForward(31_000);
    await expect(retry).toBeEnabled();
    expect(reads).toEqual(before);
    await retry.press("Enter");
    await expect(page.getByText("Saved snapshot", { exact: true })).toBeVisible();
    await expect(page.locator("#stage-planning").getByText(`${days} days`, { exact: true })).toBeVisible();
    await expect(page.locator("#hypothesis-hypothesis_statement")).toBeVisible();
    await expect(retry).toHaveCount(0);
    expect(reads).toEqual([...before, before.at(-1)]);
    expect(reads.filter(path => path.endsWith("/history"))).toHaveLength(linked ? 1 : 2);
    expect(reads.filter(path => path.includes("/analysis/"))).toHaveLength(linked ? 2 : 0);
    expect(reads.some(path => path.endsWith("/revisions") || path === "/api/v1/analyze")).toBe(false);
  });
}

for (const action of ["editing the draft", "running a new analysis"]) {
  test(`keeps the guest's work after ${action} while the linked snapshot loads`, async ({ page, request }) => {
    const title = projectNameForAttempt(`Linked demo for ${action}`);
    await restoreDemoWithOlderLink(request, title);
    const lookup = "**/api/v1/projects/*/analysis/*";
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    await page.route(lookup, async route => {
      const response = await route.fetch();
      await pending;
      await route.fulfill({ response });
    }, { times: 1 });
    try {
      await page.goto("/");
      const requested = page.waitForRequest(lookup);
      await page.getByRole("button", { name: new RegExp(title) }).click();
      await requested;
      const name = page.locator("#project-project_name");
      const planning = page.locator("#stage-planning");
      if (action === "editing the draft") {
        await name.fill("Edited while loading");
      } else {
        await page.keyboard.press("Control+Enter");
        await expect(planning).toBeVisible();
      }
      const received = page.waitForResponse(lookup);
      release();
      expect((await received).ok()).toBe(true);
      await page.waitForLoadState("networkidle");
      await expect(page.getByText("Saved snapshot", { exact: true })).toHaveCount(0);
      if (action === "editing the draft") {
        await expect(name).toHaveValue("Edited while loading");
      } else {
        await expect(planning).toBeVisible();
      }
    } finally {
      release();
    }
  });
}

for (const editDraft of [false, true]) {
  test(`keeps the guest wizard step when demo history arrives after ${editDraft ? "an edit" : "navigation"}`, async ({ page, request }) => {
    const title = projectNameForAttempt(editDraft ? "Editable checkout demo" : "Navigable checkout demo");
    const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
    payload.project.project_name = `Demo - ${title}`;
    const created = await request.post("/api/v1/projects", { data: payload });
    await expect(created).toBeOK();
    const { id } = await created.json();
    const calculated = await request.post("/api/v1/analyze", { data: payload });
    await expect(calculated).toBeOK();
    await expect(await request.post(`/api/v1/projects/${id}/analysis`, { data: await calculated.json() })).toBeOK();

    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    const historyPath = `**/api/v1/projects/${id}/history?*`;
    await page.route(historyPath, async route => {
      await pending;
      await route.continue();
    });
    try {
      await page.goto("/");
      await page.getByRole("button", { name: new RegExp(title) }).click();
      const name = page.locator("#project-project_name");
      await expect(name).toHaveValue(payload.project.project_name);
      if (editDraft) await name.fill("My revised checkout design");
      await page.getByRole("button", { name: "Next", exact: true }).click();
      const hypothesis = page.locator("#hypothesis-hypothesis_statement");
      await expect(hypothesis).toBeVisible();
      const history = page.waitForResponse(historyPath);
      release();
      expect((await history).ok()).toBe(true);
      await page.waitForLoadState("networkidle");
      await expect.soft(hypothesis).toBeVisible({ timeout: 2500 });
      const snapshot = page.getByText("Saved snapshot", { exact: true });
      if (editDraft) {
        await expect(snapshot).toHaveCount(0);
      } else {
        await expect(snapshot).toBeVisible();
      }
    } finally {
      release();
    }
  });
}

test("finds and opens the oldest project after restoring more than one list page", async ({ page, browser, request }) => {
  const payload: ExperimentInput = JSON.parse(readFileSync(new URL("../fixtures/sample-project.json", import.meta.url), "utf8"));
  const start = Date.now();
  const demoTitle = "Paginated checkout demo";
  const projects = Array.from({ length: 51 }, (_, index) => {
    const name = index === 0 ? `Demo - ${demoTitle}` : `Paginated restore ${index}`;
    const timestamp = new Date(start + index).toISOString();
    return {
      id: String(index), project_name: name, created_at: timestamp, updated_at: timestamp,
      payload_schema_version: 1, payload: {
        ...payload, project: { ...payload.project, project_name: name },
        hypothesis: { ...payload.hypothesis, hypothesis_statement: "Demo - catalogue search match" }
      }
    };
  });
  const response = await request.post("/api/v1/analyze", { data: projects[0].payload });
  await expect(response).toBeOK();
  const analysis = await response.json();
  const legacyRun = { id: "demo-run", project_id: projects[0].id, created_at: projects[0].created_at, analysis };
  await page.goto("/?admin=1");
  await expect(page.getByRole("button", { name: "Import workspace JSON" })).toBeEnabled();
  await page.locator('aside input[aria-label="Import workspace file"]').setInputFiles({
    name: "multi-page-workspace.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      schema_version: 1, generated_at: projects[50].updated_at, projects, analysis_runs: [legacyRun], export_events: []
    }))
  });
  await expect(page.getByText(/Imported workspace backup: 51 projects,/).first()).toBeVisible();
  const oldest = projects[0].project_name;
  await page.locator("#saved-projects-search").fill(oldest);
  const open = page.getByRole("button", { name: oldest, exact: true });
  await expect(open).toBeVisible({ timeout: 2500 });
  await open.click();
  await expect(page.locator("#project-project_name")).toHaveValue(oldest);
  const metadata = page.locator("aside").getByText("Demo - catalogue search match", { exact: false });
  await expect(metadata).toContainText(`${analysis.report.calculations.estimated_duration_days}d |`);

  const guest = await browser.newPage({ baseURL: new URL(page.url()).origin });
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  try {
    await guest.goto("/");
    const card = guest.getByRole("button", { name: new RegExp(demoTitle) });
    await expect(card).toBeVisible();
    await expect(card).toContainText("Saved analysis");
    await guest.route("**/api/v1/projects/*", async route => {
      await pending;
      await route.fulfill({ status: 503, json: { detail: "Demo unavailable" } });
    }, { times: 1 });
    await card.click();
    await expect(card).toBeDisabled();
    await expect(card).toContainText("Opening…");
    release();
    await expect(card).toBeEnabled();
    await card.click();
    await expect(guest.locator("#project-project_name")).toHaveValue(oldest);
    await expect(guest.getByText("Saved snapshot", { exact: true })).toBeVisible();
  } finally {
    release();
    await guest.close();
  }
});
