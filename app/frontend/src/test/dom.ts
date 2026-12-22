import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { vi } from "vitest";

Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);

export function mockBlobDownloadGlobals(objectUrl = "blob:test"): void {
  // Keep the real URL constructor intact: vite's module runner calls `new URL()`
  // while lazily importing chunks mid-test, so only the blob statics are stubbed.
  const BaseURL = globalThis.URL;
  class StubbedURL extends BaseURL {
    static createObjectURL = vi.fn(() => objectUrl);
    static revokeObjectURL = vi.fn();
  }
  vi.stubGlobal("URL", StubbedURL);
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
}

type RenderResult = {
  container: HTMLDivElement;
  rerender: (ui: ReactElement) => Promise<void>;
  unmount: () => Promise<void>;
};

export async function renderIntoDocument(ui: ReactElement): Promise<RenderResult> {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);

  async function render(uiToRender: ReactElement) {
    await act(async () => {
      root.render(uiToRender);
    });
  }

  await render(ui);

  return {
    container,
    rerender: render,
    async unmount() {
      await act(async () => {
        root.unmount();
      });
      container.remove();
    }
  };
}

export async function flushEffects(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
  });
}

// Resolve a lazy() / Suspense boundary: a dynamic import needs a few macrotask+microtask cycles to
// settle before the loaded component renders (a single flushEffects tick is not enough).
export async function flushLazy(): Promise<void> {
  for (let index = 0; index < 5; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
}

// Wait for an element that mounts asynchronously (e.g. a lazy() chunk behind Suspense) until a
// wall-clock deadline. A fixed iteration budget runs out on a loaded machine before the chunk is
// transformed and imported. Returns null at the deadline so callers keep their own error message.
export async function waitForSelector(selector: string, timeoutMs = 10_000): Promise<Element | null> {
  const deadline = Date.now() + timeoutMs;
  let element = document.querySelector(selector);

  while (element === null && Date.now() < deadline) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
    });
    element = document.querySelector(selector);
  }

  return element;
}

export function findButton(container: HTMLElement, label: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll("button")).find(
    (candidate) => candidate.textContent?.trim() === label
  );

  if (!(button instanceof HTMLButtonElement)) {
    throw new Error(`Button not found: ${label}`);
  }

  return button;
}

export function findButtonByAriaLabel(container: HTMLElement, label: string): HTMLButtonElement {
  const button = container.querySelector(`button[aria-label="${label}"]`);

  if (!(button instanceof HTMLButtonElement)) {
    throw new Error(`Button with aria-label not found: ${label}`);
  }

  return button;
}

export async function click(element: HTMLElement): Promise<void> {
  await act(async () => {
    element.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

export async function openAccordion(container: HTMLElement, title: string): Promise<HTMLButtonElement> {
  const toggle = Array.from(container.querySelectorAll<HTMLButtonElement>("button[aria-controls][aria-expanded]"))
    .find(button => button.textContent?.trim().startsWith(title));
  if (!toggle) throw new Error(`Accordion not found: ${title}`);
  if (toggle.getAttribute("aria-expanded") === "false") await click(toggle);
  await act(async () => { await vi.dynamicImportSettled(); });
  return toggle;
}

export async function changeValue(element: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, value: string): Promise<void> {
  const prototype =
    element instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : element instanceof HTMLSelectElement
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
  const valueSetter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;

  await act(async () => {
    valueSetter?.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

export async function changeFiles(element: HTMLInputElement, files: File[]): Promise<void> {
  Object.defineProperty(element, "files", {
    configurable: true,
    value: files
  });

  await act(async () => {
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
