// @vitest-environment jsdom

import { act } from "react";
import { I18nextProvider } from "react-i18next";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    createWebhookRequest: vi.fn(),
    deleteWebhookRequest: vi.fn(),
    listWebhookDeliveriesRequest: vi.fn(),
    listWebhooksRequest: vi.fn(),
    testWebhookRequest: vi.fn()
  };
});

import WebhookManager from "./WebhookManager";
import i18n, { SUPPORTED_LANGUAGES } from "../i18n";
import {
  createWebhookRequest,
  deleteWebhookRequest,
  listWebhookDeliveriesRequest,
  listWebhooksRequest,
  testWebhookRequest,
  type WebhookDeliveryRecord,
  type WebhookSubscriptionRecord
} from "../lib/api";
import { ApiConnectionError, ApiHttpError } from "../lib/api/client";
import { formatLocalizedTimestamp } from "../lib/formatDate";
import { changeValue, click, findButton, flushEffects, renderIntoDocument } from "../test/dom";

const partnerAlerts: WebhookSubscriptionRecord = {
  id: "hook-1",
  name: "Partner alerts",
  target_url: "https://example.com/webhook",
  secret: null,
  format: "generic",
  event_filter: ["api_key_created"],
  scope: "global",
  api_key_id: null,
  created_at: "2026-04-21T08:00:00Z",
  updated_at: "2026-04-21T08:00:00Z",
  last_delivered_at: null,
  last_error_at: null,
  enabled: true
};

const otherAlerts = { ...partnerAlerts, id: "hook-2", name: "Billing alerts" };
const delivery: WebhookDeliveryRecord = {
  id: "original-attempt", subscription_id: partnerAlerts.id, event_id: 42, status: "delivered", attempt_count: 1
};

describe("WebhookManager", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    vi.mocked(listWebhooksRequest).mockReset();
    vi.mocked(testWebhookRequest).mockReset();
    window.localStorage.clear();
    await i18n.changeLanguage("en");
  });

  afterEach(async () => {
    await i18n.changeLanguage("en");
    vi.restoreAllMocks();
  });

  async function renderWebhookManager() {
    return renderIntoDocument(
      <I18nextProvider i18n={i18n}>
        <WebhookManager />
      </I18nextProvider>
    );
  }

  async function fillCreationForm(container: HTMLElement) {
    await click(findButton(container, "Create webhook"));
    await changeValue(container.querySelector<HTMLInputElement>("#webhook-name")!, partnerAlerts.name);
    await changeValue(container.querySelector<HTMLInputElement>("#webhook-target-url")!, partnerAlerts.target_url);
    await changeValue(container.querySelector<HTMLInputElement>("#webhook-secret")!, "local-test-secret");
    return findButton(container, "Save webhook");
  }

  it.each(SUPPORTED_LANGUAGES)("keeps real audit action names and the Slack format in the %s form", async language => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [] });
    const view = await renderWebhookManager();
    try {
      const save = await fillCreationForm(view.container);
      const filter = view.container.querySelector<HTMLInputElement>("#webhook-event-filter")!;
      const format = view.container.querySelector<HTMLSelectElement>("#webhook-format")!;
      await changeValue(format, "slack");
      await act(async () => { await i18n.changeLanguage(language); });
      expect(filter.placeholder).toBe("api_key_created, project.archive");
      expect(filter.dir).toBe("ltr");
      expect(format.selectedOptions[0].textContent).toBe("Slack");
      expect(save.disabled).toBe(false);
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      expect(createWebhookRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it("splits localized event lists without turning a nonempty filter into all events", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [] });
    vi.mocked(createWebhookRequest).mockResolvedValueOnce(partnerAlerts);
    const view = await renderWebhookManager();
    try {
      const save = await fillCreationForm(view.container);
      const filter = view.container.querySelector<HTMLInputElement>("#webhook-event-filter")!;
      await changeValue(filter, " ، , ， ");
      expect(save.disabled).toBe(true);
      expect(filter.getAttribute("aria-invalid")).toBe("true");
      expect(document.getElementById(filter.getAttribute("aria-describedby")!)?.textContent).toContain("all events");
      await click(save);
      expect(createWebhookRequest).not.toHaveBeenCalled();
      await changeValue(filter, "");
      expect(save.disabled).toBe(false);
      expect(filter.hasAttribute("aria-describedby")).toBe(false);
      await changeValue(filter, " api_key_created، project.archive， api_key_revoked, workspace_imported ");
      expect(filter.getAttribute("aria-invalid")).not.toBe("true");
      await click(save);
      expect(createWebhookRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
        event_filter: ["api_key_created", "project.archive", "api_key_revoked", "workspace_imported"]
      }));
    } finally {
      await view.unmount();
    }
  });

  it("renders existing subscriptions", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({
      subscriptions: [partnerAlerts],
      total: 1
    });

    const view = await renderWebhookManager();
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Partner alerts");
      expect(view.container.textContent).toContain("generic");
      expect(view.container.textContent).toContain("api_key_created");
    } finally {
      await view.unmount();
    }
  });

  it("translates the subscription and all delivery states in place without replaying a request", async () => {
    const attemptedAt = "2026-04-21T10:23:00Z";
    const states = ["pending", "delivered", "failed", "retrying"] as const;
    const error = "Receiver declined event 00042";
    vi.mocked(listWebhooksRequest).mockResolvedValueOnce({ subscriptions: [
      { ...partnerAlerts, scope: "api_key", api_key_id: "key-42", format: "slack" },
      otherAlerts
    ] });
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValueOnce({
      deliveries: states.map(status => ({
        ...delivery, id: `attempt-${status}`, status,
        last_attempt_at: status === "pending" ? null : attemptedAt,
        error_message: status === "failed" ? error : null
      }))
    });
    const view = await renderWebhookManager();
    try {
      const [first, second] = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(first, "Deliveries"));
      const drawer = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      const close = findButton(drawer, "Close");
      for (const language of SUPPORTED_LANGUAGES) {
        await act(async () => { await i18n.changeLanguage(language); });
        const labels = states.map(status => i18n.t(`webhooks.drawer.status.${status}`));
        expect(Array.from(drawer.querySelectorAll(".pill"), badge => badge.textContent)).toEqual(labels);
        expect(first.textContent).toContain(i18n.t("webhooks.scopes.apiKey"));
        expect(first.textContent).toContain("Slack");
        expect(first.textContent).toContain("key-42");
        expect(second.textContent).toContain(i18n.t("webhooks.scopes.global"));
        expect(second.textContent).toContain(i18n.t("webhooks.formats.generic"));
        expect(drawer.textContent).toContain(error);
        expect(drawer.textContent).toContain(formatLocalizedTimestamp(attemptedAt));
        expect(document.activeElement).toBe(close);
      }
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledExactlyOnceWith(partnerAlerts.id);
      expect(testWebhookRequest).not.toHaveBeenCalled();
    } finally {
      await view.unmount();
    }
  });

  it("uses the server's enabled default while preserving an explicit disabled flag", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({
      subscriptions: [{ ...partnerAlerts, enabled: undefined }, { ...otherAlerts, enabled: false }]
    });
    const view = await renderWebhookManager();
    try {
      const [first, second] = view.container.querySelectorAll('[data-testid="webhook-subscription-row"]');
      expect(first.textContent).toContain("Enabled");
      expect(second.textContent).toContain("Disabled");
    } finally {
      await view.unmount();
    }
  });

  it("distinguishes an unavailable list from an empty one and retries only on demand", async () => {
    vi.mocked(listWebhooksRequest)
      .mockRejectedValueOnce(new SyntaxError("invalid internal list"))
      .mockResolvedValue({ subscriptions: [partnerAlerts], total: 1 });
    const view = await renderWebhookManager();
    try {
      const alert = () => view.container.querySelector('[role="alert"]')?.textContent;
      expect.soft(view.container.textContent).not.toContain("No webhook subscriptions yet.");
      expect.soft(view.container.textContent).not.toContain("invalid internal list");
      expect(alert()).toBe("Webhook subscriptions unavailable.");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(alert()).toBe(i18n.t("webhooks.status.loadFailed"));
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      await click(findButton(view.container, i18n.t("webhooks.actions.refreshList")));
      expect(listWebhooksRequest).toHaveBeenCalledTimes(2);
      expect(alert()).toBeUndefined();
      expect(view.container.textContent).toContain(partnerAlerts.name);
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("waits for Retry-After before reloading subscriptions after HTTP %i", async status => {
    vi.useFakeTimers();
    vi.mocked(listWebhooksRequest)
      .mockRejectedValueOnce(new ApiHttpError("internal list error", status, 30))
      .mockResolvedValue({ subscriptions: [], total: 0 });
    const view = await renderWebhookManager();
    try {
      const retry = findButton(view.container, "Refresh webhook list");
      expect(retry.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(retry.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(retry.disabled).toBe(false);
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      await click(retry);
      expect(listWebhooksRequest).toHaveBeenCalledTimes(2);
      expect(view.container.textContent).toContain("No webhook subscriptions yet.");
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("keeps a confirmed creation visible if the following refresh fails", async () => {
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({ subscriptions: [otherAlerts] })
      .mockRejectedValueOnce(new SyntaxError("partial list"))
      .mockResolvedValue({ subscriptions: [partnerAlerts, otherAlerts] });
    vi.mocked(createWebhookRequest).mockResolvedValue({ ...partnerAlerts, secret: "local-test-secret" });
    const view = await renderWebhookManager();
    try {
      await click(await fillCreationForm(view.container));
      expect(view.container.textContent).toContain("Webhook subscription created.");
      expect(view.container.textContent).toContain("Webhook subscriptions unavailable.");
      expect(view.container.textContent).toContain(partnerAlerts.name);
      expect(view.container.textContent).toContain(otherAlerts.name);
      expect(view.container.textContent).not.toContain("local-test-secret");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("webhooks.status.created"));
      expect(listWebhooksRequest).toHaveBeenCalledTimes(2);
      await click(findButton(view.container, i18n.t("webhooks.actions.refreshList")));
      expect(view.container.querySelectorAll('[data-testid="webhook-subscription-row"]')).toHaveLength(2);
      expect(createWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it.each([
    new ApiConnectionError("connection lost"),
    new SyntaxError("missing confirmation"),
    new ApiHttpError("timeout", 408),
    new ApiHttpError("bad gateway", 502)
  ])("requires a fresh list after an unconfirmed creation (%s)", async error => {
    let finish!: () => void;
    const stale = new Promise<void>(resolve => { finish = resolve; });
    vi.mocked(listWebhooksRequest)
      .mockImplementationOnce(async () => { await stale; return { subscriptions: [] }; })
      .mockRejectedValueOnce(new SyntaxError("partial list"))
      .mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(createWebhookRequest).mockRejectedValue(error);
    const view = await renderWebhookManager();
    try {
      await click(await fillCreationForm(view.container));
      await act(async () => { finish(); });
      const create = findButton(view.container, "Create webhook");
      expect.soft(create.disabled).toBe(true);
      expect.soft(view.container.textContent).not.toContain(error.message);
      expect.soft(view.container.textContent).not.toContain("No webhook subscriptions yet.");
      expect(view.container.textContent).toContain("Check the webhook list before trying again.");
      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
      await click(findButton(view.container, "Refresh webhook list"));
      expect(view.container.textContent).toContain("Webhook subscriptions unavailable.");
      expect(create.disabled).toBe(true);
      await click(findButton(view.container, "Refresh webhook list"));
      expect(create.disabled).toBe(false);
      expect(view.container.textContent).toContain(partnerAlerts.name);
      expect(view.container.textContent).not.toContain("Check the webhook list");
      expect(listWebhooksRequest).toHaveBeenCalledTimes(3);
      expect(createWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      finish();
      await view.unmount();
    }
  });

  it("keeps a rejected creation editable and observes the server delay without posting again", async () => {
    vi.useFakeTimers();
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [] });
    vi.mocked(createWebhookRequest).mockRejectedValue(new ApiHttpError("private validation detail", 429, 10));
    const view = await renderWebhookManager();
    try {
      const save = await fillCreationForm(view.container);
      await click(save);
      const dialog = view.container.querySelector('[role="dialog"]')!;
      expect.soft(view.container.textContent).not.toContain("private validation detail");
      expect.soft(dialog.textContent).toContain("Webhook creation failed.");
      expect.soft(save.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(10_000); });
      expect(save.disabled).toBe(false);
      expect(dialog.querySelector<HTMLInputElement>("#webhook-name")?.value).toBe(partnerAlerts.name);
      expect(createWebhookRequest).toHaveBeenCalledTimes(1);
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("masks the signing secret, requires a nonblank scoped key and restores focus after closing", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [] });
    const view = await renderWebhookManager();
    try {
      const open = findButton(view.container, "Create webhook");
      open.focus();
      const save = await fillCreationForm(view.container);
      expect.soft(view.container.querySelector<HTMLInputElement>("#webhook-secret")?.type).toBe("password");
      await changeValue(view.container.querySelector<HTMLSelectElement>("#webhook-scope")!, "api_key");
      const key = view.container.querySelector<HTMLInputElement>("#webhook-api-key-id")!;
      await changeValue(key, "  ");
      expect.soft(save.disabled).toBe(true);
      await changeValue(key, "key-1");
      expect(save.disabled).toBe(false);
      await act(async () => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
      expect(document.activeElement).toBe(open);
      await click(open);
      expect(view.container.querySelector<HTMLInputElement>("#webhook-secret")?.value).toBe("");
    } finally {
      await view.unmount();
    }
  });

  it("removes only the confirmed deletion even if a subsequent list read fails", async () => {
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({ subscriptions: [partnerAlerts, otherAlerts] })
      .mockRejectedValue(new SyntaxError("partial list"));
    vi.mocked(deleteWebhookRequest).mockResolvedValue({ id: partnerAlerts.id, deleted: true });
    const view = await renderWebhookManager();
    try {
      await click(findButton(view.container, "Delete"));
      expect(view.container.textContent).toContain("Webhook subscription deleted.");
      expect(view.container.textContent).not.toContain(partnerAlerts.name);
      expect(view.container.textContent).toContain(otherAlerts.name);
      expect(view.container.textContent).toContain("Webhook subscriptions unavailable.");
      expect(deleteWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("reconciles an unconfirmed deletion after Retry-After without repeating it", async () => {
    vi.useFakeTimers();
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({ subscriptions: [partnerAlerts] })
      .mockResolvedValue({ subscriptions: [] });
    vi.mocked(deleteWebhookRequest).mockRejectedValue(new ApiHttpError("internal deletion error", 503, 30));
    const view = await renderWebhookManager();
    try {
      const remove = findButton(view.container, "Delete");
      await click(remove);
      expect.soft(view.container.textContent).not.toContain("internal deletion error");
      expect.soft(remove.disabled).toBe(true);
      const refresh = findButton(view.container, "Refresh webhook list");
      expect(refresh.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(30_000); });
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      expect(remove.disabled).toBe(true);
      expect(refresh.disabled).toBe(false);
      await click(refresh);
      expect(view.container.textContent).toContain("No webhook subscriptions yet.");
      expect(deleteWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("keeps the created subscription when the initial list arrives late and closes on Escape", async () => {
    let resolveInitialList: () => void;
    const initialList = new Promise<Awaited<ReturnType<typeof listWebhooksRequest>>>((resolve) => {
      resolveInitialList = () => resolve({ subscriptions: [], total: 0 });
    });
    vi.mocked(listWebhooksRequest)
      .mockReturnValueOnce(initialList)
      .mockResolvedValueOnce({
        subscriptions: [
          {
            id: "hook-2",
            name: "Slack alerts",
            target_url: "https://hooks.slack.com/services/test",
            secret: null,
            format: "slack",
            event_filter: ["project.archive"],
            scope: "global",
            api_key_id: null,
            created_at: "2026-04-21T09:00:00Z",
            updated_at: "2026-04-21T09:00:00Z",
            last_delivered_at: null,
            last_error_at: null,
            enabled: true
          }
        ],
        total: 1
      });
    vi.mocked(createWebhookRequest).mockResolvedValue({
      id: "hook-2",
      name: "Slack alerts",
      target_url: "https://hooks.slack.com/services/test",
      secret: "hook-secret",
      format: "slack",
      event_filter: ["project.archive"],
      scope: "global",
      api_key_id: null,
      created_at: "2026-04-21T09:00:00Z",
      updated_at: "2026-04-21T09:00:00Z",
      last_delivered_at: null,
      last_error_at: null,
      enabled: true
    });

    const view = await renderWebhookManager();
    try {
      await flushEffects();

      await click(findButton(view.container, "Create webhook"));
      await flushEffects();

      const dialog = view.container.querySelector('[role="dialog"]');
      expect(dialog).not.toBeNull();

      const nameInput = view.container.querySelector("#webhook-name");
      const targetUrlInput = view.container.querySelector("#webhook-target-url");
      const secretInput = view.container.querySelector("#webhook-secret");
      const formatSelect = view.container.querySelector("#webhook-format");
      const eventFilterInput = view.container.querySelector("#webhook-event-filter");

      if (!(nameInput instanceof HTMLInputElement)) {
        throw new Error("Name input was not rendered");
      }
      if (!(targetUrlInput instanceof HTMLInputElement)) {
        throw new Error("Target URL input was not rendered");
      }
      if (!(secretInput instanceof HTMLInputElement)) {
        throw new Error("Secret input was not rendered");
      }
      if (!(formatSelect instanceof HTMLSelectElement)) {
        throw new Error("Format select was not rendered");
      }
      if (!(eventFilterInput instanceof HTMLInputElement)) {
        throw new Error("Event filter input was not rendered");
      }

      await changeValue(nameInput, "Slack alerts");
      await changeValue(targetUrlInput, "https://hooks.slack.com/services/test");
      await changeValue(secretInput, "hook-secret");
      await changeValue(formatSelect, "slack");
      await changeValue(eventFilterInput, "project.archive");
      await click(findButton(view.container, "Save webhook"));
      await flushEffects();
      await flushEffects();

      expect(createWebhookRequest).toHaveBeenCalledWith({
        name: "Slack alerts",
        target_url: "https://hooks.slack.com/services/test",
        secret: "hook-secret",
        format: "slack",
        event_filter: ["project.archive"],
        scope: "global"
      });
      const subscriptionRow = () => view.container.querySelector('[data-testid="webhook-subscription-row"]');
      expect(subscriptionRow()?.querySelector("h4")?.textContent).toBe("Slack alerts");

      await act(async () => {
        resolveInitialList();
      });
      expect(subscriptionRow()?.querySelector("h4")?.textContent).toBe("Slack alerts");

      await click(findButton(view.container, "Create webhook"));
      await flushEffects();

      await act(async () => {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      });
      await flushEffects();

      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("tests, opens deliveries, and deletes a subscription", async () => {
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({
        subscriptions: [
          {
            id: "hook-3",
            name: "Partner alerts",
            target_url: "https://example.com/webhook",
            secret: null,
            format: "generic",
            event_filter: ["api_key_created"],
            scope: "global",
            api_key_id: null,
            created_at: "2026-04-21T08:00:00Z",
            updated_at: "2026-04-21T08:00:00Z",
            last_delivered_at: null,
            last_error_at: null,
            enabled: true
          }
        ],
        total: 1
      })
      .mockResolvedValueOnce({ subscriptions: [], total: 0 });
    vi.mocked(testWebhookRequest).mockResolvedValue({
      delivery_id: "delivery-1",
      status: "delivered",
      response_code: 200
    });
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValue({
      deliveries: [
        {
          id: "delivery-1",
          subscription_id: "hook-3",
          event_id: 99,
          status: "delivered",
          attempt_count: 1,
          last_attempt_at: "2026-04-21T08:30:00Z",
          delivered_at: "2026-04-21T08:30:00Z",
          response_code: 200,
          response_body: "{\"ok\":true}",
          error_message: null
        }
      ],
      total: 1
    });
    vi.mocked(deleteWebhookRequest).mockResolvedValue({
      id: "hook-3",
      deleted: true
    });

    const view = await renderWebhookManager();
    try {
      await flushEffects();

      await click(findButton(view.container, "Test"));
      await flushEffects();
      expect(testWebhookRequest).toHaveBeenCalledWith("hook-3");
      expect(view.container.textContent).toContain("200");

      await click(findButton(view.container, "Deliveries"));
      await flushEffects();
      await flushEffects();
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledWith("hook-3");
      expect(view.container.textContent).toContain("delivery-1");
      expect(view.container.textContent).toContain("delivered");

      await click(findButton(view.container, "Delete"));
      await flushEffects();
      await flushEffects();

      expect(deleteWebhookRequest).toHaveBeenCalledWith("hook-3");
      expect(view.container.textContent).toContain("No webhook subscriptions yet.");
    } finally {
      await view.unmount();
    }
  });

  it.each([
    { status: "delivered", code: 204, text: "Test event delivered." },
    { status: "failed", code: 500, text: "Webhook test failed." },
    { status: "failed", code: null, text: "Webhook test failed." },
    { status: "pending", code: null, text: "Test delivery pending." },
    { status: "retrying", code: 503, text: "The server will retry the test delivery." }
  ] as const)("reports a $status test with response code $code on its subscription", async ({ status, code, text }) => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(testWebhookRequest).mockResolvedValueOnce({ delivery_id: "test-1", status, response_code: code });
    const view = await renderWebhookManager();
    try {
      const row = view.container.querySelector<HTMLElement>('[data-testid="webhook-subscription-row"]')!;
      await click(findButton(row, "Test"));
      const message = row.querySelector('[role="status"]');
      expect(message?.textContent).toContain(text);
      expect(row.textContent).toContain("Last delivered: Never");
      expect(row.textContent).toContain("Last error: Never");
      if (code === null) expect(message?.textContent).not.toContain("HTTP");
      else expect(message?.textContent).toContain(`HTTP ${code}`);
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(row.textContent).not.toContain(text);
      expect(testWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("keeps concurrent tests and their results attached to the correct subscription", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts, otherAlerts] });
    const failedAt = "2026-04-21T09:11:00.123456+00:00";
    const deliveredAt = "2026-04-21T09:13:00.678901+00:00";
    let finish!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    vi.mocked(testWebhookRequest).mockImplementation(async id => {
      if (id === partnerAlerts.id) {
        await pending;
        return { delivery_id: "test-1", status: "failed", response_code: 504, last_attempt_at: failedAt };
      }
      return { delivery_id: "test-2", status: "delivered", response_code: 204, last_attempt_at: deliveredAt };
    });
    const view = await renderWebhookManager();
    try {
      const [first, second] = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(first, "Test"));
      await click(findButton(second, "Test"));
      expect.soft(findButton(first, "Delete").disabled).toBe(true);
      expect.soft(findButton(first, "Test").disabled).toBe(true);
      expect.soft(second.textContent).toContain("HTTP 204");
      await act(async () => { finish(); });
      expect(first.textContent).toContain("Webhook test failed.");
      expect(first.textContent).toContain("HTTP 504");
      expect(second.textContent).toContain("HTTP 204");
      expect(second.textContent).not.toContain("HTTP 504");
      expect(first.textContent).toContain(`Last error: ${formatLocalizedTimestamp(failedAt)}`);
      expect(first.textContent).toContain("Last delivered: Never");
      expect(second.textContent).toContain(`Last delivered: ${formatLocalizedTimestamp(deliveredAt)}`);
      expect(second.textContent).toContain("Last error: Never");
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      expect(testWebhookRequest).toHaveBeenCalledTimes(2);
    } finally {
      finish();
      await view.unmount();
    }
  });

  it.each([429, 503])("clears earlier success and observes Retry-After on a test request returning HTTP %i", async status => {
    vi.useFakeTimers();
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(testWebhookRequest)
      .mockResolvedValueOnce({ delivery_id: "test-1", status: "delivered", response_code: 201 })
      .mockRejectedValueOnce(new ApiHttpError("internal test error", status, 30));
    const view = await renderWebhookManager();
    try {
      const test = findButton(view.container, "Test");
      await click(test);
      expect(view.container.textContent).toContain("HTTP 201");
      await click(test);
      expect.soft(view.container.textContent).not.toContain("HTTP 201");
      expect.soft(view.container.textContent).not.toContain("internal test error");
      expect.soft(test.disabled).toBe(true);
      expect(findButton(view.container, "Deliveries").disabled).toBe(false);
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(test.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(test.disabled).toBe(false);
      expect(testWebhookRequest).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it.each([
    new SyntaxError("Invalid test result"),
    new ApiConnectionError("connection lost"),
    new ApiHttpError("request timeout", 408),
    new ApiHttpError("gateway error", 502)
  ])("suggests checking deliveries on an unconfirmed test (%s) without sending it again", async error => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(testWebhookRequest).mockRejectedValueOnce(error);
    const view = await renderWebhookManager();
    try {
      await click(findButton(view.container, "Test"));
      expect(view.container.textContent).toContain("Check the delivery history before sending another test.");
      expect(view.container.textContent).not.toContain(error.message);
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect(view.container.textContent).toContain(i18n.t("webhooks.status.testUnconfirmed"));
      expect(testWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("updates the subscription dates from history without guessing which event followed a lost test response", async () => {
    const earlier = "2026-04-21T08:11:00Z";
    const failedAt = "2026-04-21T09:15:00Z";
    const deliveredAt = "2026-04-21T10:23:00Z";
    vi.mocked(listWebhooksRequest).mockResolvedValue({
      subscriptions: [{ ...partnerAlerts, last_error_at: failedAt }, otherAlerts]
    });
    vi.mocked(testWebhookRequest).mockRejectedValueOnce(new ApiConnectionError("lost response"));
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValueOnce({ deliveries: [
      { ...delivery, last_attempt_at: deliveredAt },
      { ...delivery, id: "retry", status: "retrying", last_attempt_at: earlier },
      { ...delivery, id: "previous", last_attempt_at: earlier }
    ] });
    const view = await renderWebhookManager();
    try {
      const [first, second] = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(first, "Test"));
      await click(findButton(first, "Deliveries"));
      await click(findButton(view.container, "Close"));
      expect(first.textContent).toContain(`Last delivered: ${formatLocalizedTimestamp(deliveredAt)}`);
      expect(first.textContent).toContain(`Last error: ${formatLocalizedTimestamp(failedAt)}`);
      expect(first.textContent).toContain("Check the delivery history before sending another test.");
      expect(first.textContent).not.toContain("Test event delivered.");
      expect(second.textContent).toContain("Last delivered: Never");
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledTimes(1);
      expect(testWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("keeps both confirmed timestamps across retries, pending results and lost responses", async () => {
    const failedAt = "2026-04-21T09:11:00Z";
    const deliveredAt = "2026-04-21T10:23:00Z";
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(testWebhookRequest)
      .mockResolvedValueOnce({ delivery_id: "attempt-1", status: "retrying", last_attempt_at: failedAt })
      .mockResolvedValueOnce({ delivery_id: "attempt-2", status: "delivered", last_attempt_at: deliveredAt })
      .mockResolvedValueOnce({ delivery_id: "attempt-3", status: "pending", last_attempt_at: null })
      .mockRejectedValueOnce(new TypeError("lost response"));
    const view = await renderWebhookManager();
    try {
      const test = findButton(view.container, "Test");
      await click(test);
      expect(view.container.textContent).toContain(`Last error: ${formatLocalizedTimestamp(failedAt)}`);
      for (let i = 0; i < 3; i++) {
        await click(test);
        expect(view.container.textContent).toContain(`Last delivered: ${formatLocalizedTimestamp(deliveredAt)}`);
        expect(view.container.textContent).toContain(`Last error: ${formatLocalizedTimestamp(failedAt)}`);
      }
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it.each(["list", "test"])("keeps the newest delivery when the %s response arrives first", async firstResponse => {
    const attemptedAt = "2026-04-21T11:00:00.123456+00:00";
    const listedAt = firstResponse === "list" ? "2026-04-21T10:30:00-04:00" : null;
    let finish!: () => void;
    let refresh!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    const refreshing = new Promise<void>(resolve => { refresh = resolve; });
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({ subscriptions: [partnerAlerts, otherAlerts] })
      .mockImplementation(async () => {
        await refreshing;
        return { subscriptions: [{ ...partnerAlerts, last_delivered_at: listedAt }] };
      });
    vi.mocked(deleteWebhookRequest).mockResolvedValueOnce({ id: otherAlerts.id, deleted: true });
    vi.mocked(testWebhookRequest).mockImplementationOnce(async () => {
      await pending;
      return { delivery_id: "test-1", status: "delivered", response_code: 204, last_attempt_at: attemptedAt };
    });
    const view = await renderWebhookManager();
    try {
      const [first, second] = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(first, "Test"));
      await click(findButton(second, "Delete"));
      expect(listWebhooksRequest).toHaveBeenCalledTimes(2);
      if (firstResponse === "list") {
        await act(async () => { refresh(); });
        expect.soft(findButton(view.container, "Test").disabled).toBe(true);
        await act(async () => { finish(); });
      } else {
        await act(async () => { finish(); });
        expect(view.container.textContent).toContain(`Last delivered: ${formatLocalizedTimestamp(attemptedAt)}`);
        await act(async () => { refresh(); });
      }
      expect(view.container.textContent).toContain(`Last delivered: ${formatLocalizedTimestamp(listedAt ?? attemptedAt)}`);
      expect(view.container.querySelector('[data-testid="webhook-subscription-row"]')?.textContent).toContain("HTTP 204");
      expect(testWebhookRequest).toHaveBeenCalledTimes(1);
    } finally {
      refresh();
      finish();
      await view.unmount();
    }
  });

  it.each([
    { next: otherAlerts, outcome: "success" },
    { next: otherAlerts, outcome: "error" },
    { next: partnerAlerts, outcome: "success" }
  ])("ignores a late $outcome after reopening deliveries for $next.name", async ({ next, outcome }) => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts, otherAlerts] });
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    vi.mocked(listWebhookDeliveriesRequest)
      .mockImplementationOnce(async () => {
        await pending;
        if (outcome === "error") throw new Error("Old request failed");
        return { deliveries: [{ ...delivery, last_attempt_at: "2026-04-21T10:00:00Z" }] };
      })
      .mockResolvedValueOnce({ deliveries: [{ ...delivery, id: "current-attempt", subscription_id: next.id }] });

    const view = await renderWebhookManager();
    try {
      const rows = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(rows[0], "Deliveries"));
      await click(findButton(view.container, "Close"));
      await click(findButton(rows[next === partnerAlerts ? 0 : 1], "Deliveries"));
      const drawer = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      expect(drawer.textContent).toContain("current-attempt");
      await act(async () => { release(); });
      expect(drawer.textContent).toContain(next.name);
      expect(drawer.textContent).toContain("current-attempt");
      expect(drawer.textContent).not.toContain("original-attempt");
      expect(drawer.textContent).not.toContain("Old request failed");
      expect(rows[0].textContent).toContain("Last delivered: Never");
      expect(rows[1].textContent).toContain("Last delivered: Never");
      expect(listWebhookDeliveriesRequest).toHaveBeenLastCalledWith(next.id);
    } finally {
      release();
      await view.unmount();
    }
  });

  it("distinguishes an unavailable history from a confirmed empty one across languages", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(listWebhookDeliveriesRequest)
      .mockRejectedValueOnce(new Error("internal delivery detail"))
      .mockResolvedValueOnce({ deliveries: [] });
    const view = await renderWebhookManager();
    try {
      await click(findButton(view.container, "Deliveries"));
      const drawer = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      expect.soft(drawer.textContent).not.toContain("No deliveries recorded yet.");
      expect.soft(drawer.textContent).not.toContain("internal delivery detail");
      expect.soft(drawer.querySelector('[role="alert"]')?.textContent).toBe("Webhook delivery history unavailable.");
      await act(async () => { await i18n.changeLanguage("ru"); });
      expect.soft(drawer.textContent).toContain(i18n.t("webhooks.status.deliveriesFailed"));
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledTimes(1);
      await click(findButton(drawer, i18n.t("webhooks.actions.close")));
      await click(findButton(view.container, i18n.t("webhooks.actions.deliveries")));
      expect(view.container.textContent).toContain(i18n.t("webhooks.drawer.empty"));
      expect(view.container.textContent).not.toContain(i18n.t("webhooks.status.deliveriesFailed"));
    } finally {
      await view.unmount();
    }
  });

  it.each([429, 503])("retains the HTTP %i delay for the affected history and retries only manually", async status => {
    vi.useFakeTimers();
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts, otherAlerts] });
    let first = true;
    vi.mocked(listWebhookDeliveriesRequest).mockImplementation(async id => {
      if (id === otherAlerts.id) return { deliveries: [] };
      if (first) {
        first = false;
        throw new ApiHttpError("private history error", status, 30);
      }
      return { deliveries: [{ ...delivery, status: "failed", response_code: null }] };
    });
    const view = await renderWebhookManager();
    try {
      const [alerts, billing] = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      const open = findButton(alerts, "Deliveries");
      await click(open);
      expect(findButton(view.container, "Retry").disabled).toBe(true);
      await click(findButton(view.container, "Close"));
      await click(findButton(billing, "Deliveries"));
      expect(view.container.textContent).toContain("No deliveries recorded yet.");
      await click(findButton(view.container, "Close"));
      await click(open);
      const drawer = view.container.querySelector<HTMLElement>('[role="dialog"]')!;
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledTimes(2);
      await act(async () => { await i18n.changeLanguage("ru"); });
      const retry = findButton(drawer, i18n.t("errorBoundary.retry"));
      await act(async () => { vi.advanceTimersByTime(29_999); });
      expect(retry.disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(1); });
      expect(retry.disabled).toBe(false);
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledTimes(2);
      await click(retry);
      expect(listWebhookDeliveriesRequest).toHaveBeenLastCalledWith(partnerAlerts.id);
      expect(listWebhookDeliveriesRequest).toHaveBeenCalledTimes(3);
      expect(drawer.textContent).toContain(delivery.id);
      expect(drawer.textContent).not.toContain("n/a");
      expect(drawer.querySelector('[role="alert"]')).toBeNull();
      expect(document.activeElement).toBe(findButton(drawer, i18n.t("webhooks.actions.close")));
      expect(testWebhookRequest).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
      await view.unmount();
    }
  });

  it("shows no invented response code for an unreachable webhook", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts] });
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValue({
      deliveries: [{ ...delivery, status: "failed", response_code: null }]
    });
    const view = await renderWebhookManager();
    try {
      await click(findButton(view.container, "Deliveries"));
      const drawer = view.container.querySelector('[role="dialog"]')!;
      expect(drawer.textContent).toContain(delivery.id);
      expect(drawer.textContent).not.toContain("Response code");
      expect(drawer.textContent).not.toContain("n/a");
    } finally {
      await view.unmount();
    }
  });

  it("keeps the current history open when a different subscription is deleted", async () => {
    vi.mocked(listWebhooksRequest)
      .mockResolvedValueOnce({ subscriptions: [partnerAlerts, otherAlerts] })
      .mockResolvedValueOnce({ subscriptions: [partnerAlerts] })
      .mockResolvedValue({ subscriptions: [] });
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValueOnce({ deliveries: [delivery] });
    vi.mocked(deleteWebhookRequest)
      .mockResolvedValueOnce({ id: otherAlerts.id, deleted: true })
      .mockResolvedValue({ id: partnerAlerts.id, deleted: true });
    const view = await renderWebhookManager();
    try {
      const rows = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      await click(findButton(rows[0], "Deliveries"));
      await click(findButton(rows[1], "Delete"));
      expect(view.container.querySelector('[role="dialog"]')?.textContent ?? "").toContain(delivery.id);
      await click(findButton(view.container, "Delete"));
      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
    } finally {
      await view.unmount();
    }
  });

  it("focuses the delivery drawer, handles Escape, and returns focus to its own trigger", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts, otherAlerts] });
    vi.mocked(listWebhookDeliveriesRequest).mockResolvedValueOnce({ deliveries: [] });
    const view = await renderWebhookManager();
    try {
      const rows = view.container.querySelectorAll<HTMLElement>('[data-testid="webhook-subscription-row"]');
      const trigger = findButton(rows[1], "Deliveries");
      trigger.focus();
      await click(trigger);
      expect.soft(document.activeElement).toBe(findButton(view.container, "Close"));
      await act(async () => {
        document.activeElement?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      });
      expect(view.container.querySelector('[role="dialog"]')).toBeNull();
      expect(document.activeElement).toBe(trigger);
    } finally {
      await view.unmount();
    }
  });

  it("does not reload subscriptions when deletion completes after unmount", async () => {
    vi.mocked(listWebhooksRequest).mockResolvedValue({ subscriptions: [partnerAlerts], total: 1 });
    let resolveDeletion: () => void;
    const deletion = new Promise<Awaited<ReturnType<typeof deleteWebhookRequest>>>((resolve) => {
      resolveDeletion = () => resolve({ id: partnerAlerts.id, deleted: true });
    });
    vi.mocked(deleteWebhookRequest).mockReturnValueOnce(deletion);

    const view = await renderWebhookManager();
    try {
      await click(findButton(view.container, "Delete"));
      expect(deleteWebhookRequest).toHaveBeenCalledWith(partnerAlerts.id);
      expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }

    await act(async () => {
      resolveDeletion();
    });
    expect(listWebhooksRequest).toHaveBeenCalledTimes(1);
  });
});
