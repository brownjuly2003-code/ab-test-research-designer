// @vitest-environment jsdom

import { afterEach, describe, expect, it } from "vitest";

import { waitForSelector } from "./dom";

describe("waitForSelector", () => {
  let pendingTimer: ReturnType<typeof setTimeout> | undefined;

  afterEach(() => {
    clearTimeout(pendingTimer);
    pendingTimer = undefined;
    document.querySelectorAll("[data-wait-for-selector]").forEach((element) => element.remove());
  });

  it("returns an element that appears after 1500 ms", async () => {
    pendingTimer = setTimeout(() => {
      const element = document.createElement("div");
      element.setAttribute("data-wait-for-selector", "late");
      document.body.appendChild(element);
    }, 1500);

    const found = await waitForSelector('[data-wait-for-selector="late"]');

    expect(found).not.toBeNull();
    expect(found?.getAttribute("data-wait-for-selector")).toBe("late");
  });

  it("returns an element that is already present", async () => {
    const element = document.createElement("div");
    element.setAttribute("data-wait-for-selector", "present");
    document.body.appendChild(element);

    await expect(waitForSelector('[data-wait-for-selector="present"]')).resolves.toBe(element);
  });

  it("returns null once the deadline passes for a selector that never matches", async () => {
    const timeoutMs = 200;
    const startedAt = Date.now();

    const found = await waitForSelector('[data-wait-for-selector="never"]', timeoutMs);

    expect(found).toBeNull();
    expect(Date.now() - startedAt).toBeGreaterThanOrEqual(timeoutMs - 20);
  });
});
