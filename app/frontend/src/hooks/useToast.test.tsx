// @vitest-environment jsdom

import { act } from "react";
import { describe, expect, it, vi } from "vitest";

import ToastSystem from "../components/ToastSystem";
import i18n from "../i18n";
import { renderIntoDocument, click, flushEffects } from "../test/dom";
import { useToast } from "./useToast";

function ToastHarness() {
  const { toasts, addToast, removeToast } = useToast();

  return (
    <>
      <button
        type="button"
        onClick={() => {
          addToast("success", "Project saved", 5000);
          addToast("error", "Analysis failed");
        }}
      >
        Add toasts
      </button>
      <ToastSystem toasts={toasts} onDismiss={removeToast} />
    </>
  );
}

describe("useToast", () => {
  it.each([
    { locale: "ar", label: "إغلاق", name: "إغلاق الإشعار" },
    { locale: "de", label: "Schließen", name: "Benachrichtigung schließen" },
    { locale: "en", label: "Close", name: "Close notification" },
    { locale: "es", label: "Cerrar", name: "Cerrar notificación" },
    { locale: "fr", label: "Fermer", name: "Fermer la notification" },
    { locale: "ru", label: "Закрыть", name: "Закрыть уведомление" },
    { locale: "zh", label: "关闭", name: "关闭通知" }
  ])("labels the notification close button in $locale", async ({ locale, label, name }) => {
    const previousLanguage = i18n.language;
    await i18n.changeLanguage(locale);
    const view = await renderIntoDocument(<ToastHarness />);
    try {
      expect(i18n.resolvedLanguage).toBe(locale);
      const addToastButton = view.container.querySelector("button");
      if (!(addToastButton instanceof HTMLButtonElement)) {
        throw new Error("Add toasts button was not rendered");
      }
      await click(addToastButton);

      const button = view.container.querySelector('[role="alert"] button');
      expect(button?.textContent).toBe(label);
      expect(button?.getAttribute("aria-label")).toBe(name);
    } finally {
      await view.unmount();
      await i18n.changeLanguage(previousLanguage);
    }
  });

  it("stacks multiple toasts, auto-dismisses non-errors, and keeps errors persistent", async () => {
    vi.useFakeTimers();
    const view = await renderIntoDocument(<ToastHarness />);
    try {
      await flushEffects();

      const addToastButton = Array.from(view.container.querySelectorAll("button")).find(
        (button) => button.textContent?.trim() === "Add toasts"
      );
      if (!(addToastButton instanceof HTMLButtonElement)) {
        throw new Error("Add toasts button was not rendered");
      }

      await click(addToastButton);
      await flushEffects();

      let alerts = Array.from(document.body.querySelectorAll('[role="alert"]'));
      expect(alerts.some((alert) => alert.textContent?.includes("Project saved") ?? false)).toBe(true);
      expect(alerts.some((alert) => alert.textContent?.includes("Analysis failed") ?? false)).toBe(true);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      await flushEffects();

      alerts = Array.from(document.body.querySelectorAll('[role="alert"]'));
      expect(alerts.some((alert) => alert.textContent?.includes("Project saved") ?? false)).toBe(false);
      expect(alerts.some((alert) => alert.textContent?.includes("Analysis failed") ?? false)).toBe(true);

      const closeButton = Array.from(document.body.querySelectorAll("button")).find(
        (button) => button.getAttribute("aria-label") === "Close notification"
      );
      if (!(closeButton instanceof HTMLButtonElement)) {
        throw new Error("Toast close button was not rendered");
      }

      await click(closeButton);
      await flushEffects();

      alerts = Array.from(document.body.querySelectorAll('[role="alert"]'));
      expect(alerts.some((alert) => alert.textContent?.includes("Analysis failed") ?? false)).toBe(false);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });
});
