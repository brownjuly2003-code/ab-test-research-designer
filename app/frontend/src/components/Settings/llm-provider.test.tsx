// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import "../../i18n";
import { buildLlmHeaders } from "../../lib/api/client";
import { changeValue, click, findButton, renderIntoDocument } from "../../test/dom";
import LlmProviderSettings from "./llm-provider";

describe("LLM provider settings", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("opens in local mode when the browser denies access to session storage", async () => {
    vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      expect(view.container.querySelector<HTMLSelectElement>("#llm-provider-select")?.value).toBe("local");
      expect(view.container.querySelector<HTMLInputElement>("#llm-provider-token")?.disabled).toBe(true);
      window.dispatchEvent(new Event("beforeunload"));
    } finally {
      await view.unmount();
    }
  });

  it("requires a new key after changing remote providers", async () => {
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const provider = view.container.querySelector<HTMLSelectElement>("#llm-provider-select")!;
      const token = view.container.querySelector<HTMLInputElement>("#llm-provider-token")!;
      await changeValue(provider, "openai");
      await changeValue(token, "openai-only");
      await changeValue(provider, "anthropic");
      expect(provider.value).toBe("anthropic");
      expect(token.value).toBe("");
      expect(sessionStorage.getItem("ab_llm_token")).toBeNull();
      expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
      await changeValue(token, "anthropic-only");
      expect(buildLlmHeaders("/api/v1/analyze")).toEqual({
        "X-AB-LLM-Provider": "anthropic",
        "X-AB-LLM-Token": "anthropic-only"
      });
    } finally {
      await view.unmount();
    }
  });

  it("keeps remote requests off after a blocked switch to local and allows retry", async () => {
    sessionStorage.setItem("ab_llm_provider", "openai");
    sessionStorage.setItem("ab_llm_token", "previous-key");
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const blocked = vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
        throw new DOMException("Denied", "SecurityError");
      });
      await changeValue(view.container.querySelector<HTMLSelectElement>("#llm-provider-select")!, "local");
      blocked.mockRestore();
      expect(view.container.querySelector('[role="alert"]')?.textContent).toContain("Could not update");
      expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
      expect(buildLlmHeaders("/api/v1/hypotheses/generate")).toEqual({});
      const retry = findButton(view.container, "Use local instead");
      expect(retry.disabled).toBe(false);
      await click(retry);
      expect(sessionStorage.getItem("ab_llm_token")).toBeNull();
      expect(view.container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it.each(["setItem", "removeItem"] as const)("reports a failed %s and keeps the saved settings visible", async method => {
    sessionStorage.setItem("ab_llm_provider", "openai");
    sessionStorage.setItem("ab_llm_token", "previous-key");
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const provider = view.container.querySelector<HTMLSelectElement>("#llm-provider-select")!;
      const token = view.container.querySelector<HTMLInputElement>("#llm-provider-token")!;
      const blocked = vi.spyOn(Storage.prototype, method).mockImplementation(() => {
        throw new DOMException("Storage rejected private-key", "SecurityError");
      });
      if (method === "setItem") await changeValue(token, "private-key");
      else await changeValue(provider, "local");
      expect(view.container.querySelector('[role="alert"]')?.textContent).toContain("Could not update");
      expect(view.container.textContent).not.toContain("private-key");
      expect(provider.value).toBe("openai");
      expect(token.value).toBe("previous-key");
      expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
      blocked.mockRestore();
      await click(findButton(view.container, "Use local instead"));
      expect(view.container.querySelector('[role="alert"]')).toBeNull();
      expect(buildLlmHeaders("/api/v1/analyze")).toEqual({});
    } finally {
      await view.unmount();
    }
  });

  it("renders provider dropdown and password input", async () => {
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      expect(view.container.querySelector("#llm-provider-select")).toBeInstanceOf(HTMLSelectElement);
      expect(view.container.querySelector("#llm-provider-token")).toBeInstanceOf(HTMLInputElement);
      expect(view.container.textContent).toContain("Your key stays in browser session storage");
    } finally {
      await view.unmount();
    }
  });

  it("stores provider and token in sessionStorage on change", async () => {
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const providerSelect = view.container.querySelector("#llm-provider-select");
      const tokenInput = view.container.querySelector("#llm-provider-token");
      if (!(providerSelect instanceof HTMLSelectElement) || !(tokenInput instanceof HTMLInputElement)) {
        throw new Error("LLM provider controls were not rendered");
      }

      await changeValue(providerSelect, "openai");
      await changeValue(tokenInput, "sk-session-token");

      expect(window.sessionStorage.getItem("ab_llm_provider")).toBe("openai");
      expect(window.sessionStorage.getItem("ab_llm_token")).toBe("sk-session-token");
    } finally {
      await view.unmount();
    }
  });

  it("clears sessionStorage when switching back to local mode", async () => {
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const providerSelect = view.container.querySelector("#llm-provider-select");
      const tokenInput = view.container.querySelector("#llm-provider-token");
      if (!(providerSelect instanceof HTMLSelectElement) || !(tokenInput instanceof HTMLInputElement)) {
        throw new Error("LLM provider controls were not rendered");
      }

      await changeValue(providerSelect, "anthropic");
      await changeValue(tokenInput, "claude-session-token");
      await click(findButton(view.container, "Use local instead"));

      expect(window.sessionStorage.getItem("ab_llm_provider")).toBeNull();
      expect(window.sessionStorage.getItem("ab_llm_token")).toBeNull();
      expect(providerSelect.value).toBe("local");
      expect(tokenInput.value).toBe("");
    } finally {
      await view.unmount();
    }
  });

  it("shows a warning when a remote provider is selected without a token", async () => {
    const view = await renderIntoDocument(<LlmProviderSettings />);
    try {
      const providerSelect = view.container.querySelector("#llm-provider-select");
      if (!(providerSelect instanceof HTMLSelectElement)) {
        throw new Error("LLM provider select was not rendered");
      }

      await changeValue(providerSelect, "openai");

      expect(view.container.textContent).toContain("Token required - falling back to local suggestions");
    } finally {
      await view.unmount();
    }
  });
});
