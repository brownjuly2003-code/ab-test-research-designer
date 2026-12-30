import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

const require = createRequire(import.meta.url);
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

type AxeViolation = {
  id: string;
  impact?: string | null;
  help: string;
  nodes: Array<{ target: string[] }>;
};

type RunSummary = {
  run_id: string;
  bundle_id: string;
  kind: string;
  verdicts: Record<string, string>;
};

async function seriousAxeViolations(page: Page): Promise<AxeViolation[]> {
  await page.evaluate(axeSource);
  const violations = await page.evaluate(async () => {
    const axeRunner = (
      window as Window & {
        axe?: {
          run: (
            context: Document,
            options: { runOnly: { type: string; values: string[] } }
          ) => Promise<{ violations: AxeViolation[] }>;
        };
      }
    ).axe;
    if (!axeRunner) throw new Error("axe-core failed to initialize");
    return (
      await axeRunner.run(document, {
        runOnly: {
          type: "tag",
          values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
        }
      })
    ).violations;
  });
  return violations.filter(
    (violation) => violation.impact === "serious" || violation.impact === "critical"
  );
}

async function waitForSettledThemeControlStyles(
  page: Page,
  theme: "light" | "dark"
): Promise<void> {
  const expected = theme === "dark"
    ? "rgb(154, 165, 184)|rgb(27, 35, 52)"
    : "rgb(90, 100, 115)|rgb(243, 245, 249)";
  await expect
    .poll(
      () => page.locator('.theme-seg-button[aria-pressed="false"]').first().evaluate((button) => {
        const group = button.closest(".theme-seg");
        if (!group) return null;
        return `${getComputedStyle(button).color}|${getComputedStyle(group).backgroundColor}`;
      }),
      { timeout: 5_000, intervals: [50, 100, 150, 200] }
    )
    .toBe(expected);
}

test("persists a real decision without mutating the selected ASOS run", async (
  { browser, page, request },
  testInfo
) => {
  const consoleErrors: string[] = [];
  const failedApiResponses: string[] = [];
  let axeAuditActive = false;
  page.on("console", (message) => {
    const text = message.text();
    const axeStylesheetProbeBlocked =
      axeAuditActive &&
      text.includes("fonts.googleapis.com/css2") &&
      text.includes("violates the following Content Security Policy directive") &&
      text.includes("connect-src 'self'");
    if (message.type() === "error" && !axeStylesheetProbeBlocked) {
      consoleErrors.push(text);
    }
  });
  page.on("response", (response) => {
    if (response.url().includes("/api/") && response.status() >= 400) {
      failedApiResponses.push(`${response.status()} ${response.request().method()} ${response.url()}`);
    }
  });

  await page.route("https://fonts.googleapis.com/**", (route) =>
    route.fulfill({ contentType: "text/css", body: "" })
  );
  await page.route("https://fonts.gstatic.com/**", (route) => route.fulfill({ status: 204 }));

  const portfolioResponse = await request.get("/api/v2/runs");
  expect(portfolioResponse.ok(), `portfolio failed: ${portfolioResponse.status()}`).toBeTruthy();
  const portfolio = (await portfolioResponse.json()) as { runs: RunSummary[] };
  expect(portfolio.runs).toHaveLength(3);
  expect(portfolio.runs.every((run) => run.verdicts.lineage === "pass")).toBeTruthy();
  const analysisRuns = portfolio.runs.filter((run) => run.kind === "analysis");
  expect(analysisRuns, "seeded analysis run is missing").toHaveLength(1);
  const selected = analysisRuns[0];

  await page.goto("/runs", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Evidence runs" })).toBeVisible();
  await expect(page.getByText("3 persisted runs", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: selected.run_id, exact: true }).click();

  await expect(page).toHaveURL(new RegExp(`/runs/${selected.run_id}$`));
  const parentResponse = await request.get(`/api/v2/runs/${selected.run_id}`);
  expect(parentResponse.ok()).toBeTruthy();
  const parent = await parentResponse.json();
  expect(parent.estimates).toHaveLength(1);
  await expect(
    page.getByRole("heading", { name: parent.protocol.protocol.title })
  ).toBeVisible();
  await expect(page.getByText(selected.run_id, { exact: true }).first()).toBeVisible();
  await expect(page.getByText("lineage pass", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Effect estimates" })).toBeVisible();
  await expect(page.getByText("1 estimate", { exact: true })).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download .tmk" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe(`${selected.run_id}.tmk`);
  expect(await download.path()).not.toBeNull();

  const rationale = "The content-bound ASOS evidence supports this recorded benchmark decision.";
  await page.getByLabel("Verdict").selectOption("ship");
  await page.getByLabel("Rationale").fill(rationale);
  await page.getByRole("button", { name: "Record human decision" }).click();

  await expect(page).not.toHaveURL(new RegExp(`/runs/${selected.run_id}$`));
  await expect(page.getByRole("heading", { name: "Decision record" })).toBeVisible();
  await expect(page.getByText(rationale, { exact: true })).toBeVisible();
  await expect(page.getByText("local-operator", { exact: true })).toBeVisible();

  const unchangedParent = await (await request.get(`/api/v2/runs/${selected.run_id}`)).json();
  expect(unchangedParent).toEqual(parent);

  const secondContext = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
  try {
    const secondPage = await secondContext.newPage();
    await secondPage.goto(`/runs/${selected.run_id}`, { waitUntil: "networkidle" });
    await expect(secondPage.getByRole("heading", { name: "Decision record" })).toHaveCount(0);
    await expect(secondPage.getByRole("button", { name: "Record human decision" })).toBeVisible();
  } finally {
    await secondContext.close();
  }

  for (const width of [375, 768, 1440] as const) {
    await page.setViewportSize({ width, height: 1000 });
    const overflow = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth
    }));
    expect(
      overflow.scrollWidth,
      `Workbench overflows at ${width}px: ${overflow.scrollWidth} > ${overflow.clientWidth}`
    ).toBeLessThanOrEqual(overflow.clientWidth);
    await page.screenshot({
      path: testInfo.outputPath(`workbench-${width}.png`),
      fullPage: true
    });
  }

  for (const theme of ["light", "dark"] as const) {
    await page.getByRole("button", { name: `${theme === "light" ? "Light" : "Dark"} theme` }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await waitForSettledThemeControlStyles(page, theme);
    axeAuditActive = true;
    let violations: AxeViolation[];
    try {
      violations = await seriousAxeViolations(page);
    } finally {
      axeAuditActive = false;
    }
    expect(violations, `serious/critical axe violations in ${theme} theme`).toEqual([]);
  }

  expect(failedApiResponses, `failed API responses:\n${failedApiResponses.join("\n")}`).toEqual([]);
  expect(consoleErrors, `browser console errors:\n${consoleErrors.join("\n")}`).toEqual([]);
});

test("reviews modelled binary counts and hands off the linked decision", async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  const records: Record<string, unknown> = {};
  const run = page.getByRole("button", { name: "Run analysis" });
  const unit = page.getByLabel("What did you count?");
  const csv = page.getByLabel("CSV row");
  const verdict = page.getByLabel("Verdict");
  const decide = page.getByRole("button", { name: "Record human decision" });
  const effect = page.getByRole("region", { name: "Effect estimates" });
  const check = (label: string) =>
    page.getByRole("region", { name: "Verification details" }).getByText(label, { exact: true }).locator("..");

  async function capture(name: string) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
    await expect(page.locator("html")).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`${name}.png`), fullPage: true });
    const overflow = await page.evaluate(() => {
      const width = document.documentElement.clientWidth;
      return Array.from(document.querySelectorAll("main *"))
        .filter((element) => element.getBoundingClientRect().right > width + 1)
        .map((element) => element.className).slice(0, 6);
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth),
      `${name} overflows: ${overflow.join(", ")}`).toBe(true);
  }

  async function start(name: string, counts: string) {
    await unit.selectOption("assigned_users");
    await csv.fill(counts);
    const response = page.waitForResponse((r) => r.url().endsWith("/api/v2/runs") && r.request().method() === "POST");
    await run.click();
    const result = await response;
    expect(result.status(), await result.text()).toBe(201);
    const model = await result.json();
    await expect(page).toHaveURL(new RegExp(`/runs/${model.run_id}$`));
    records[name] = { counts, run: model.run_id, bundle: model.bundle };
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download .tmk" }).click();
    await (await download).saveAs(testInfo.outputPath(`${name}.tmk`));
    return model;
  }

  await page.goto("/runs");
  await expect(page.getByText(/Unique assigned users · 14 days · 50\/50 split/)).toBeVisible();
  await expect(unit).toHaveValue("");
  await expect(run).toBeDisabled();
  for (const invalid of ["orders", "revenue", "unknown"]) {
    await unit.selectOption(invalid);
    await expect(page.getByText(/Supply unique assigned users/)).toBeVisible();
    await expect(run).toBeDisabled();
  }
  await capture("c4-unit");
  await unit.selectOption("assigned_users");
  await page.setViewportSize({ width: 375, height: 900 });
  await capture("input-mobile");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture("input");
  await start("c1", "2000,240,2000,340");
  await expect(effect).toContainText("+5 pp");
  await page.reload();
  await expect(page.getByText(/Unique assigned users · 14 days · 50\/50 split/)).toBeVisible();
  await expect(effect).toContainText("Control 12% · Treatment 17%");
  await expect(effect).toContainText("95% CI +2.82 to +7.18 pp");
  await expect(page.getByText("Awaiting owner")).toBeVisible();
  await expect(verdict).toHaveValue("");
  await expect(decide).toBeDisabled();
  await expect(check("Statistical replay")).toContainText("Passed");
  await capture("c1-reopened");

  for (const users of [1000, 1100]) {
    await page.goto("/runs");
    await start(`c2-${users}`, `2000,240,${users},170`);
    await expect(page.getByText("ASSIGNMENT_SAMPLE_RATIO_MISMATCH", { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/Preserve the planned split. Check assignment, filtering and data loss/)).toBeVisible();
    await expect(page.getByText("No estimates to replay")).toBeVisible();
    await expect(check("Statistical replay")).toContainText("Not applicable");
    await expect(effect).toHaveCount(0);
    await expect(verdict).toHaveCount(0);
    await capture(`c2-${users}`);
  }

  await page.goto("/runs");
  const edited = fileURLToPath(new URL("../../../../conformance/abx/0.1/additional/replay-edited.tmk", import.meta.url));
  const inspection = page.waitForResponse((r) => r.url().endsWith("/api/v2/runs:verify"));
  await page.getByLabel("Trialmark archive").setInputFiles(edited);
  expect((await inspection).status()).toBe(200);
  await expect(check("File integrity")).toContainText("Passed");
  await expect(check("Declared design")).toContainText("Passed");
  await expect(check("Statistical replay")).toContainText("Failed");
  await expect(check("Statistical replay")).toContainText("1/1 checked");
  await expect(check("Statistical replay")).toContainText("REPLAY_NUMERIC_MISMATCH");
  await expect(check("Method applicability")).toContainText("Passed");
  await page.getByText("Bundle ID and base checks").click();
  const inspectedId = page.getByRole("region", { name: "Verification details" }).locator("code");
  await expect(inspectedId).toHaveText(/^sha256:[0-9a-f]{64}$/);
  records.c5 = { bundle_id: await inspectedId.textContent() };
  await capture("c5-edited");

  await page.getByLabel("Frozen example").selectOption("synthetic-guardrails");
  const parent = await start("c3", "2000,240,2000,270,10,40,100,110");
  await expect(effect).toContainText("+1.5 pp");
  await expect(effect).toContainText("95% CI −0.57 to +3.57 pp");
  const refunds = effect.getByRole("article").filter({ hasText: "Refunds" });
  const support = effect.getByRole("article").filter({ hasText: "Support contacts" });
  await expect(refunds).toContainText("2% of treatment · limit 0.5%");
  await expect(refunds).toContainText("breached");
  await expect(support).toContainText("5.5% of treatment · limit 5%");
  await expect(support).toContainText("warning");
  await expect(page.getByText("1 breached · 1 warning", { exact: true })).toBeVisible();
  await expect(verdict).toHaveValue("");
  await capture("c3-pending");
  await verdict.selectOption("hold");
  await expect(decide).toBeDisabled();
  const rationale = "Defer rollout pending review of excess refunds and support contacts.";
  await page.getByLabel("Rationale").fill(rationale);
  const decision = page.waitForResponse((r) => r.url().endsWith("/decisions") && r.request().method() === "POST");
  await decide.click();
  const child = await (await decision).json();
  records.c6 = { run: child.run_id, bundle: child.bundle, parent: child.run.parent_run_id };
  expect(child.run.parent_run_id).toBe(parent.run_id);
  await expect(page.getByText(rationale, { exact: true })).toBeVisible();
  await expect(page.getByText("hold", { exact: true })).toBeVisible();
  await expect(page.getByText(/Unsigned/)).toBeVisible();
  await expect(refunds).toContainText("breached");
  await expect(support).toContainText("warning");
  await expect(check("Statistical replay")).toContainText("3/3 checked");
  const exported = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review .zip" }).click();
  await (await exported).saveAs(testInfo.outputPath("c6-review.zip"));
  await capture("c6-decision");
  await page.setViewportSize({ width: 375, height: 900 });
  await capture("c6-mobile");
  await page.goBack();
  await expect(verdict).toHaveValue("");
  await expect(page).toHaveURL(new RegExp(`/runs/${parent.run_id}$`));
  await page.goto("/runs");
  const picker = page.getByLabel("Trialmark archive");
  await picker.setInputFiles(testInfo.outputPath("c6-review.zip"));
  const review = page.getByRole("region", { name: "Verified review" });
  await expect(review).toContainText("hold");
  await expect(review).toContainText(rationale);
  await expect(review).toContainText("3/3");
  await expect(review).toContainText("Refund rate");
  await expect(review).toContainText("breached");
  await expect(review).toContainText("2% of treatment · limit 0.5%");
  await expect(review).toContainText("5.5% of treatment · limit 5%");
  await expect(review).toContainText("Declared reviewer");
  await expect(review).toContainText("Unsigned");
  await review.getByText("Compare bundle IDs").click();
  await expect(review).toContainText(parent.bundle.bundle_id);
  await expect(review).toContainText(child.bundle.bundle_id);
  await expect(page.getByText(/\d+ persisted runs/)).toBeVisible();
  await capture("c6-verified-mobile");
  await review.screenshot({ path: testInfo.outputPath("c6-summary-mobile.png") });
  await page.setViewportSize({ width: 1280, height: 900 });
  await capture("c6-verified");
  await review.screenshot({ path: testInfo.outputPath("c6-summary.png") });
  await picker.setInputFiles({ name: "damaged.ZIP", mimeType: "application/zip", buffer: Buffer.from("bad") });
  await expect(page.getByRole("alert")).toContainText("Invalid review ZIP");
  await expect(review).toHaveCount(0);
  writeFileSync(testInfo.outputPath("modelled.json"), JSON.stringify(records, null, 2));
});

test("keeps unsupported files, empty archives and oversized review ZIPs off the server", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto("/runs");
  const archive = page.getByRole("region", { name: "Check an archive" });
  const picker = archive.getByLabel("Trialmark archive");
  const alert = archive.getByRole("alert");
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") requests.push(new URL(request.url()).pathname);
  });
  const limit = 1024 * 1024;
  for (const [name, buffer, message] of [
    ["counts.zip.csv", Buffer.from("2000,240,2000,340"), /\.tmk.*\.zip/],
    ["empty.TMK", Buffer.alloc(0), /empty file/i],
    [`${"large".repeat(30)}.ZIP`, Buffer.alloc(limit + 1), /1 MiB/]
  ] as const) {
    await picker.setInputFiles({ name, mimeType: "application/octet-stream", buffer });
    await expect(alert).toBeVisible();
    expect(requests).toEqual([]);
    await expect(alert).toContainText(name);
    await expect(alert).toContainText(message);
    await expect(picker).toHaveValue("");
    await expect(picker).toBeEnabled();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  }
  const response = page.waitForResponse("**/runs:verify-review");
  await picker.setInputFiles({ name: "at-limit.ZIP", mimeType: "application/zip", buffer: Buffer.alloc(limit) });
  expect((await response).status()).toBe(422);
  await expect(alert).toContainText("Invalid review ZIP");
  await expect(archive.getByRole("button", { name: "Retry verification" })).toHaveCount(0);
  expect(requests).toEqual(["/api/v2/runs:verify-review"]);

  const bundleResponse = page.waitForResponse("**/runs:verify");
  await picker.setInputFiles({ name: "large.tmk", mimeType: "application/octet-stream", buffer: Buffer.alloc(limit + 1) });
  // The server may allow this size, but the all-zero bundle still fails verification.
  expect([413, 422]).toContain((await bundleResponse).status());
  await expect(alert).toContainText("large.tmk");
  await expect(archive.getByRole("button", { name: "Retry verification" })).toHaveCount(0);
});

test("retries verification of the chosen bundle after a connection failure", async ({ page, request }) => {
  const { runs } = await (await request.get("/api/v2/runs")).json() as { runs: RunSummary[] };
  const run = runs.find((item) => item.kind === "analysis")!;
  const bundle = await request.get(`/api/v2/runs/${run.run_id}:bundle`);
  expect(bundle.ok()).toBe(true);
  const buffer = await bundle.body();
  await page.goto("/runs");
  const archive = page.getByRole("region", { name: "Check an archive" });
  const picker = archive.getByLabel("Trialmark archive");
  const retry = archive.getByRole("button", { name: "Retry verification" });
  const csv = page.getByLabel("CSV row");
  await csv.fill("2000,240,2000,370");
  await page.context().setOffline(true);
  try {
    await picker.setInputFiles({ name: "download.TMK", mimeType: "application/octet-stream", buffer });
    const failure = archive.getByRole("alert");
    await expect(failure).toBeVisible();
    expect(await failure.textContent()).toContain("download.TMK");
    await expect(failure).toContainText("Check your connection");
    await expect(retry).toBeEnabled();
  } finally {
    await page.context().setOffline(false);
  }
  const verified = page.waitForResponse("**/runs:verify");
  await retry.click();
  const response = await verified;
  expect(response.status()).toBe(200);
  expect((await response.json()).bundle_id).toBe(run.bundle_id);
  await expect(archive.getByRole("region", { name: "Verification details" })).toContainText(run.bundle_id);
  await expect(archive).toContainText("download.TMK");
  await expect(archive.getByRole("alert")).toHaveCount(0);
  await expect(retry).toHaveCount(0);
  await expect(csv).toHaveValue("2000,240,2000,370");

  await page.context().setOffline(true);
  try {
    await picker.setInputFiles({ name: "another.TMK", mimeType: "application/octet-stream", buffer });
    await expect(retry).toBeEnabled();
    await expect(archive.getByRole("region", { name: "Verification details" })).toHaveCount(0);
    await picker.setInputFiles({ name: "empty.zip", mimeType: "application/zip", buffer: Buffer.alloc(0) });
    await expect(archive.getByRole("alert")).toContainText("empty.zip");
    await expect(retry).toHaveCount(0);
    await expect(archive).not.toContainText("another.TMK");
  } finally {
    await page.context().setOffline(false);
  }
});

test("checks a replaced review ZIP again at the same path", async ({ page }, testInfo) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  const rationale = "Check the conversion counts with the owner.";
  await page.getByLabel("Rationale").fill(rationale);
  await page.getByRole("button", { name: "Record human decision" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review .zip" }).click();
  const zip = testInfo.outputPath("updated-review.zip");
  await (await download).saveAs(zip);
  const original = readFileSync(zip);

  await page.goto("/runs");
  const archive = page.getByRole("region", { name: "Check an archive" });
  const picker = archive.getByLabel("Trialmark archive");
  const review = archive.getByRole("region", { name: "Verified review" });
  await picker.setInputFiles(zip);
  await expect(review).toContainText(rationale);

  writeFileSync(zip, "damaged");
  await picker.setInputFiles(zip);
  await expect(archive.getByRole("alert")).toContainText("Invalid review ZIP", { timeout: 5000 });
  await expect(review).toHaveCount(0);

  writeFileSync(zip, original);
  await picker.setInputFiles(zip);
  await expect(review).toContainText(rationale);
  await expect(archive).toContainText("updated-review.zip");
  await expect(archive.getByRole("alert")).toHaveCount(0);
});

test("rounds modelled percentages consistently before and after the review download", async ({ page }, testInfo) => {
  await page.goto("/runs");
  await page.getByLabel("Frozen example").selectOption("synthetic-guardrails");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByLabel("CSV row").fill("3200,400,3200,500,10,100,100,140");
  await page.getByRole("button", { name: "Run analysis" }).click();
  const estimates = page.getByRole("region", { name: "Effect estimates" });
  const conversion = await estimates.getByRole("article").filter({ hasText: "Checkout conversion" }).innerText();
  const refunds = await estimates.getByRole("article").filter({ hasText: "Refunds" }).innerText();

  await page.getByLabel("Verdict").selectOption("hold");
  await page.getByLabel("Rationale").fill("Check the excess refunds before rollout.");
  await page.getByRole("button", { name: "Record human decision" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review .zip" }).click();
  const zip = testInfo.outputPath("rounding-review.zip");
  await (await download).saveAs(zip);
  await page.goto("/runs");
  await page.getByLabel("Trialmark archive").setInputFiles(zip);
  const review = page.getByRole("region", { name: "Verified review" });
  await expect(review).toContainText("+3.12 pp (95% CI +1.42 to +4.83 pp)");
  await expect(review).toContainText("3.12% of treatment · limit 0.5%");
  expect.soft(conversion).toContain("Control 12.5% · Treatment 15.62%");
  expect.soft(conversion).toContain("+3.12 pp");
  expect.soft(conversion).toContain("95% CI +1.42 to +4.83 pp");
  expect(refunds).toContain("3.12% of treatment · limit 0.5%");
});

test("keeps the decision draft when using the skip link and browser history", async ({ page }) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  const verdict = page.getByLabel("Verdict");
  const reason = page.getByLabel("Rationale");
  const draft = "Review the conversion counts before rollout.";
  await verdict.selectOption("hold");
  await reason.fill(draft);
  const url = page.url();
  const reads: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/api/v2/runs/")) reads.push(request.url());
  });

  await page.getByRole("link", { name: "Skip to main content" }).press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page).toHaveURL(url + "#main-content");
  await expect(reason).toHaveValue(draft, { timeout: 3000 });
  await page.goBack();
  await expect(page).toHaveURL(url);
  await expect(verdict).toHaveValue("hold");
  await page.goForward();
  await expect(page).toHaveURL(url + "#main-content");
  await expect(reason).toHaveValue(draft);
  await expect(page.getByRole("button", { name: "Record human decision" })).toBeEnabled();
  expect(reads).toEqual([]);
});

test("reopens the same saved analysis after a connection failure", async ({ page, request }) => {
  await page.setViewportSize({ width: 375, height: 900 });
  const { runs } = await (await request.get("/api/v2/runs")).json() as { runs: RunSummary[] };
  const { run_id } = runs.find((item) => item.kind === "analysis")!;
  const path = `/runs/${run_id}`;
  const endpoint = `**/api/v2${path}`;
  await page.route(endpoint, (route) => route.abort("failed"), { times: 1 });
  await page.goto("/runs");
  await page.getByRole("link", { name: run_id, exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Check your connection");
  await expect(page.getByRole("link", { name: "All evidence runs" })).toHaveAttribute("href", "/runs");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);

  await page.getByRole("link", { name: "Skip to main content" }).press("Enter");
  await expect(page).toHaveURL(path + "#main-content");
  await expect(page.getByRole("button", { name: "Retry loading run", exact: true })).toBeVisible({ timeout: 3000 });
  await page.goBack();
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("alert")).toContainText("Check your connection");

  const reopened = page.waitForResponse(endpoint);
  await page.getByRole("button", { name: "Retry loading run", exact: true }).click();
  const response = await reopened;
  expect(response.request().method()).toBe("GET");
  expect(response.status()).toBe(200);
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("region", { name: "Effect estimates" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.goBack();
  await expect(page).toHaveURL(/\/runs$/);
});

test("offers a way back when a run link ends in an incomplete encoded character", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/runs/run_incomplete%E2%82");
  await expect(page.getByRole("heading", { name: "Run unavailable" })).toBeVisible({ timeout: 5000 });
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByRole("link", { name: "All evidence runs" }).click();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(page.getByRole("heading", { name: "Evidence runs" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("keeps the portfolio open when a decision is saved after Back", async ({ page }) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  await page.getByLabel("Rationale").fill("Check the conversion counts with the owner.");
  const analysisUrl = page.url();
  const parentId = analysisUrl.split("/").pop()!;

  // Let the portfolio load before the server sees the write.
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  const endpoint = `**/api/v2/runs/${parentId}/decisions`;
  await page.route(endpoint, async (route) => {
    await pending;
    await route.continue();
  }, { times: 1 });
  const requested = page.waitForRequest(endpoint);
  await page.getByRole("button", { name: "Record human decision" }).click();
  const request = await requested;
  const csv = page.getByLabel("CSV row");
  const nextRow = "1004,113,1004,138";
  try {
    await expect(page.getByLabel("Verdict")).toBeDisabled();
    await expect(page.getByLabel("Rationale")).toBeDisabled();
    await page.goBack();
    await expect(page.getByRole("link", { name: parentId, exact: true })).toBeVisible();
    await expect(csv).toBeEnabled();
    await csv.fill(nextRow);
  } finally {
    release();
  }

  const response = await request.response();
  expect(response?.status()).toBe(201);
  const child = await response!.json();
  expect(child.run.parent_run_id).toBe(parentId);
  await expect(page.getByRole("link", { name: child.run_id, exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(csv).toHaveValue(nextRow);
  await page.goForward();
  await expect(page).toHaveURL(analysisUrl);
  await expect(page.getByLabel("Verdict")).toHaveValue("");
});

test("preserves the full pasted rationale in a saved decision and its review ZIP", async ({ page }, testInfo) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  const field = page.getByLabel("Rationale");
  const submit = page.getByRole("button", { name: "Record human decision" });
  const suffix = "Review all guardrails.";
  const rationale = `📊 ${"Check both groups. ".repeat(104)}${suffix}`;
  expect(Array.from(rationale)).toHaveLength(2000);

  await field.focus();
  await page.keyboard.insertText(rationale + "!");
  expect(await field.inputValue()).toBe(rationale + "!");
  await expect(submit).toBeDisabled();
  await expect(field).toHaveAccessibleDescription(/2,000/);

  await field.selectText();
  await page.keyboard.insertText(" ".repeat(suffix.length) + rationale + "  ");
  expect((await field.inputValue()).trim()).toBe(rationale);
  await expect(field).toHaveAttribute("aria-invalid", "false");
  await expect(submit).toBeEnabled();
  const saved = page.waitForResponse("**/decisions");
  await submit.click();
  const response = await saved;
  expect(response.status()).toBe(201);
  const decision = await response.json();
  expect(decision.decisions[0].rationale).toBe(rationale);
  await expect(page).toHaveURL(`/runs/${decision.run_id}`);
  await page.reload();
  await expect(page.getByText(rationale, { exact: true })).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review .zip" }).click();
  const zip = testInfo.outputPath("full-rationale.zip");
  await (await download).saveAs(zip);
  await page.goto("/runs");
  await page.getByLabel("Trialmark archive").setInputFiles(zip);
  await expect(page.getByRole("region", { name: "Verified review" })).toContainText(rationale);
});

test("shows a save failure next to the decision and keeps the draft on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 810 });
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  const submit = page.getByRole("button", { name: "Record human decision" });
  const field = page.getByLabel("Rationale");
  await page.getByLabel("Verdict").selectOption("hold");
  const draft = "Check both groups before approving the change.";
  await field.fill(draft);
  await page.context().setOffline(true);
  try {
    await submit.click();
    const error = page.getByRole("alert");
    await expect(error).toBeVisible();
    await expect(error).toBeInViewport({ timeout: 3000 });
    await expect(error).toContainText("Check your connection");
    await expect(field).toHaveValue(draft);
    await expect(submit).toBeEnabled();
  } finally {
    await page.context().setOffline(false);
  }
  const saved = page.waitForResponse("**/decisions");
  await submit.click();
  expect((await saved).status()).toBe(201);
  await expect(page.getByText(draft, { exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

async function checkUnconfirmedDecision(
  page: Page, loss: "connection" | "partial response" | "incomplete record" | "different decision"
) {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  const parentUrl = page.url();
  const draft = "Confirm the assignment counts before rollout.";
  const field = page.getByLabel("Rationale");
  await field.fill(draft);
  const submissions: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/decisions")) submissions.push(request.url());
  });
  let savedId = "";
  await page.route("**/api/v2/runs/*/decisions", async (route) => {
    // Commit the decision on the server before interrupting its response.
    const response = await route.fetch();
    expect(response.status()).toBe(201);
    const saved = await response.json();
    savedId = saved.run_id;
    if (loss === "connection") {
      await route.abort("failed");
    } else if (loss === "incomplete record") {
      await route.fulfill({ response, json: { run_id: savedId } });
    } else if (loss === "different decision") {
      saved.decisions[0].rationale = "A different rationale from the one submitted.";
      await route.fulfill({ response, json: saved });
    } else {
      await route.fulfill({
        status: response.status(),
        contentType: "application/json",
        body: (await response.text()).slice(0, 24)
      });
    }
  }, { times: 1 });
  await page.getByRole("button", { name: "Record human decision" }).click();
  const warning = page.getByRole("alert").filter({ hasText: "Save not confirmed" });
  await expect(warning).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download .tmk" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.tmk$/);
  await expect(warning).toBeVisible({ timeout: 3000 });
  const nextTab = page.waitForEvent("popup");
  await warning.getByRole("link", { name: "Check saved runs in a new tab" }).click();
  const list = await nextTab;
  try {
    await list.getByRole("link", { name: savedId, exact: true }).click();
    await expect(list.getByRole("heading", { name: "Decision record" })).toBeVisible();
    await expect(list.getByText(draft, { exact: true })).toBeVisible();
  } finally {
    await list.close();
  }
  await expect(page).toHaveURL(parentUrl);
  await expect(field).toHaveValue(draft);
  await expect(warning).toBeVisible();
  expect(submissions).toHaveLength(1);
  return { savedId, submissions, draft };
}

test("checks a saved decision after losing the response without resubmitting the draft", async ({ page }) => {
  await checkUnconfirmedDecision(page, "connection");
});

for (const loss of ["partial response", "incomplete record", "different decision"] as const) {
  test(`recovers the original decision on manual retry after HTTP 201 (${loss})`, async ({ page }) => {
    const { savedId, submissions, draft } = await checkUnconfirmedDecision(page, loss);
    const before = await (await page.request.get("/api/v2/runs")).json();
    const response = page.waitForResponse("**/decisions");
    await page.getByRole("button", { name: "Record human decision" }).click();
    const result = await response;
    expect(result.status()).toBe(201);
    expect((await result.json()).run_id).toBe(savedId);
    await expect(page).toHaveURL(`/runs/${savedId}`);
    await expect(page.getByText(draft, { exact: true })).toBeVisible();
    expect(submissions).toHaveLength(2);
    expect(await (await page.request.get("/api/v2/runs")).json()).toEqual(before);
  });
}

test("keeps download failures beside the corresponding archive on a narrow screen", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 375, height: 810 });
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  const draft = "Confirm these counts with the analyst before shipping.";
  await page.getByLabel("Rationale").fill(draft);
  const saved = page.waitForResponse("**/decisions");
  await page.getByRole("button", { name: "Record human decision" }).click();
  const decision = await (await saved).json();
  const review = page.getByRole("button", { name: "Download review .zip" });
  const bundle = page.getByRole("button", { name: "Download .tmk" });
  const reviewError = page.getByRole("alert").filter({ hasText: "review ZIP" });
  const bundleError = page.getByRole("alert").filter({ hasText: ".tmk" });
  await page.context().setOffline(true);
  try {
    await review.click();
    await expect(page.getByRole("alert").first()).toBeInViewport({ timeout: 3000 });
    await expect(reviewError).toContainText("Check your connection");
    await expect(review).toBeEnabled();
    await bundle.click();
    await expect(bundleError).toBeInViewport();
    await expect(reviewError).toBeVisible();
    await expect(bundle).toBeEnabled();
  } finally {
    await page.context().setOffline(false);
  }
  const tmkDownload = page.waitForEvent("download");
  await bundle.click();
  const tmk = testInfo.outputPath("recovered.tmk");
  await (await tmkDownload).saveAs(tmk);
  await expect(bundleError).toHaveCount(0);
  await expect(reviewError).toBeVisible();
  const zipDownload = page.waitForEvent("download");
  await review.click();
  const zip = testInfo.outputPath("recovered.zip");
  await (await zipDownload).saveAs(zip);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.goto("/runs");
  const picker = page.getByLabel("Trialmark archive");
  await picker.setInputFiles(tmk);
  await expect(page.getByRole("region", { name: "Verification details" })).toContainText(decision.bundle.bundle_id);
  await picker.setInputFiles(zip);
  await expect(page.getByRole("region", { name: "Verified review" })).toContainText(draft);
});

test("shows the entered paragraphs in the decision and the verified review", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await page.getByLabel("Verdict").selectOption("hold");
  const rationale = "Check assignment before rollout.\n\nNext steps\n  1. Confirm counts.\n  2. Review refunds.";
  await page.getByLabel("Rationale").fill(rationale);
  await page.getByRole("button", { name: "Record human decision" }).click();
  await expect(page.getByRole("heading", { name: "Decision record" })).toBeVisible();
  await page.reload();
  const recorded = page.getByText(/^Check assignment before rollout/);
  expect.soft(await recorded.innerText()).toBe(rationale);
  await recorded.screenshot({ path: testInfo.outputPath("decision-paragraphs.png") });
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review .zip" }).click();
  const zip = testInfo.outputPath("paragraphs.zip");
  await (await download).saveAs(zip);
  await page.goto("/runs");
  await page.getByLabel("Trialmark archive").setInputFiles(zip);
  const checked = page.getByRole("region", { name: "Verified review" }).getByText(/^Check assignment before rollout/);
  expect.soft(await checked.innerText()).toBe(rationale);
  await checked.screenshot({ path: testInfo.outputPath("review-paragraphs.png") });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
});

test("keeps every count in pasted CSV when trimming surrounding whitespace", async ({ page }) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  const csv = page.getByLabel("CSV row");
  const row = "2000,240,2000,340";
  await csv.selectText();
  await page.keyboard.insertText(row.padStart(257, " "));
  expect.soft((await csv.inputValue()).trim()).toBe(row);

  const created = page.waitForResponse((r) => r.url().endsWith("/api/v2/runs") && r.request().method() === "POST");
  await csv.press("Enter");
  const response = await created;
  expect(response.status()).toBe(201);
  expect.soft(response.request().postDataJSON().csv_row).toBe(row);
  const model = await response.json();
  await expect(page).toHaveURL(new RegExp(`/runs/${model.run_id}$`));
  const estimates = page.getByRole("region", { name: "Effect estimates" });
  await expect(estimates).toContainText("Control 12% · Treatment 17%");
});

test("rejects pasted CSV with an embedded line break before running an analysis", async ({ page }) => {
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  const csv = page.getByLabel("CSV row");
  const run = page.getByRole("button", { name: "Run analysis" });
  const split = "2000,240,\n2000,340";
  await csv.selectText();
  await page.keyboard.insertText(split);
  expect.soft(await csv.inputValue()).toBe(split);
  await expect(run).toBeDisabled();
  await expect(csv).toHaveAccessibleDescription(/one CSV row/);
  await csv.fill("2000,240,2000,340\r\n");
  await expect(run).toBeEnabled();
});

test("retries a failed portfolio load without losing a rejected CSV row", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 375, height: 900 });
  const endpoint = "**/api/v2/runs";
  await page.route(endpoint, (route) => route.abort("failed"), { times: 1 });
  await page.goto("/runs");
  await expect(page.getByRole("alert")).toBeVisible();
  const header = page.getByRole("region", { name: "Evidence runs", exact: true });
  await expect(header).toContainText("Unavailable");

  const csv = page.getByLabel("CSV row");
  const row = "2000,240,2000";
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await csv.fill(row);
  const rejected = page.waitForResponse(endpoint);
  await page.getByRole("button", { name: "Run analysis" }).click();
  expect((await rejected).status()).toBe(422);
  const feedback = page.getByText(/Enter one row of 4 non-negative counts/);
  await expect(feedback).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("csv-feedback-mobile.png") });
  const readable = await feedback.evaluate((element) => {
    const { left, top, width, height } = element.getBoundingClientRect();
    return element.contains(document.elementFromPoint(left + width / 2, top + height / 2));
  });
  expect.soft(readable, "The CSV error should be visible below the sticky header").toBe(true);

  const retry = page.getByRole("button", { name: "Retry loading runs" });
  await expect(retry).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(retry).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: testInfo.outputPath("portfolio-retry-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.getByRole("link", { name: "Skip to main content" }).press("Enter");
  await expect(page).toHaveURL("/runs#main-content");
  await expect(retry).toBeVisible();
  await expect(feedback).toBeVisible();
  const refreshed = page.waitForResponse(endpoint);
  await retry.click();
  const response = await refreshed;
  expect(response.request().method()).toBe("GET");
  expect(response.status()).toBe(200);
  await expect(header).toContainText(/\d+ persisted run/);
  await expect(retry).toHaveCount(0);
  await expect(feedback).toBeVisible();
  await expect(csv).toHaveValue(row);
  await expect(page.getByLabel("What did you count?")).toHaveValue("assigned_users");
});

test("keeps a failed portfolio load off the saved analysis", async ({ page }) => {
  const endpoint = "**/api/v2/runs";
  // Interrupt the initial read only once the analysis has started saving.
  const saving = page.waitForRequest((r) => r.url().endsWith("/api/v2/runs") && r.method() === "POST");
  await page.route(endpoint, async (route) => {
    if (route.request().method() === "GET") {
      await saving;
      await route.abort("failed");
    } else {
      await page.getByRole("alert").waitFor();
      await route.continue();
    }
  });
  await page.goto("/runs");
  await page.getByLabel("What did you count?").selectOption("assigned_users");
  await page.getByRole("button", { name: "Run analysis" }).click();
  const response = await (await saving).response();
  expect(response?.status()).toBe(201);
  await expect(page.getByRole("region", { name: "Effect estimates" })).toContainText("Treatment 17%");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("keeps rejected CSV feedback specific to the submitted example and counts", async ({ page }) => {
  await page.goto("/runs");
  const form = page.getByRole("region", { name: "Analyse checkout conversion" });
  const csv = form.getByLabel("CSV row");
  const unit = form.getByLabel("What did you count?");
  const feedback = form.getByRole("alert");
  const run = form.getByRole("button", { name: "Run analysis" });
  async function submitInvalid(row: string) {
    await csv.fill(row);
    const result = page.waitForResponse((r) => r.url().endsWith("/api/v2/runs") && r.request().method() === "POST");
    await run.click();
    expect((await result).status()).toBe(422);
  }

  await unit.selectOption("assigned_users");
  await submitInvalid("2000,240,2000");
  await expect(feedback).toContainText("4 non-negative counts");
  expect.soft(await csv.getAttribute("aria-invalid")).toBe("true");
  await expect.soft(csv).toHaveAccessibleDescription(/4 non-negative counts/, { timeout: 2000 });
  await form.getByLabel("Frozen example").selectOption("synthetic-guardrails");
  await expect(csv).toHaveValue("2000,240,2000,270,10,40,100,110");
  expect.soft(await feedback.allTextContents()).toEqual([]);

  await submitInvalid("2000,240,2000,270");
  await expect(feedback).toContainText("8 non-negative counts");
  await unit.selectOption("orders");
  expect.soft(await feedback.allTextContents()).toEqual([]);
  await expect(run).toBeDisabled();
  await unit.selectOption("assigned_users");
  await submitInvalid("2000,240,2000,270,10,40,100");
  await expect(feedback).toContainText("8 non-negative counts");
  await csv.fill("2000,240,2000,270,10,40,100,110");
  expect.soft(await feedback.allTextContents()).toEqual([]);
  await expect(csv).toHaveAttribute("aria-invalid", "false");
  await run.click();
  await expect(page.getByRole("region", { name: "Effect estimates" })).toContainText("Refunds");
});

test("keeps a connection failure separate from rejected CSV feedback", async ({ page }) => {
  await page.route("**/api/v2/runs", (route) =>
    route.request().method() === "POST" ? route.abort("failed") : route.continue());
  await page.goto("/runs");
  const form = page.getByRole("region", { name: "Analyse checkout conversion" });
  const csv = form.getByLabel("CSV row");
  await form.getByLabel("What did you count?").selectOption("assigned_users");
  await form.getByRole("button", { name: "Run analysis" }).click();
  const failure = form.getByRole("alert");
  await expect(failure).toBeVisible();
  await csv.fill("1004,113,1004,138");
  await expect(failure).toBeVisible();
  await expect(csv).toHaveAttribute("aria-invalid", "false");
});
