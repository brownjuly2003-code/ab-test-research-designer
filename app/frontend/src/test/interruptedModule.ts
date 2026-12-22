import type { Page } from "@playwright/test";

// Hold a single production chunk long enough to interact with the rest of the page.
export async function interruptModule(
  page: Page,
  name: string,
  whileLoading: () => Promise<void>,
  outcome: "abort" | "resume" = "abort"
) {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/assets/${name}-*.js`, async route => {
    await pending;
    if (outcome === "abort") await route.abort("failed");
    else await route.continue();
  }, { times: 1 });
  try {
    await whileLoading();
  } finally {
    release();
  }
}
