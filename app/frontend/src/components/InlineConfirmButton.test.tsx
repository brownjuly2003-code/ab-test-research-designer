// @vitest-environment jsdom

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { click, renderIntoDocument } from "../test/dom";
import InlineConfirmButton from "./InlineConfirmButton";

describe("InlineConfirmButton", () => {
  afterEach(() => vi.useRealTimers());

  it.each(["Escape", "blur", "outside pointerdown"])("cancels a pending action on %s", async reason => {
    const onConfirm = vi.fn();
    const view = await renderIntoDocument(<>
      <InlineConfirmButton label="Archive" ariaLabel="Archive checkout" onConfirm={onConfirm} />
      <button type="button">Other action</button>
    </>);
    try {
      const [button, other] = view.container.querySelectorAll("button");
      button.focus();
      await click(button);
      await act(() => {
        if (reason === "Escape") button.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        if (reason === "blur") other.focus();
        if (reason === "outside pointerdown") other.dispatchEvent(new PointerEvent("pointerdown", { pointerType: "touch", bubbles: true }));
      });
      expect(button.textContent).toBe("Archive");
      expect(button.getAttribute("aria-label")).toBe("Archive checkout");
      expect(document.activeElement).toBe(reason === "blur" ? other : button);
      await click(button);
      expect(onConfirm).not.toHaveBeenCalled();
      expect(button.getAttribute("aria-label")).toContain("Sure?");
      expect(button.getAttribute("aria-label")).toContain("Archive checkout");
      await click(button);
      expect(onConfirm).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("requires a new confirmation after the deadline even when the timer has not run", async () => {
    vi.useFakeTimers();
    const onConfirm = vi.fn();
    const view = await renderIntoDocument(<InlineConfirmButton label="Delete" onConfirm={onConfirm} countdownSeconds={2} />);
    try {
      const button = view.container.querySelector("button")!;
      await click(button);
      vi.setSystemTime(Date.now() + 2000);
      await click(button);
      expect(onConfirm).not.toHaveBeenCalled();
      expect(button.textContent).toBe("Sure? (2)");
      await act(() => vi.advanceTimersByTimeAsync(1000));
      expect(button.textContent).toBe("Sure? (1)");
      await click(button);
      expect(onConfirm).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("discards the pending confirmation when the action becomes disabled", async () => {
    vi.useFakeTimers();
    const onConfirm = vi.fn();
    const action = <InlineConfirmButton label="Delete" onConfirm={onConfirm} />;
    const view = await renderIntoDocument(action);
    try {
      const button = view.container.querySelector("button")!;
      await click(button);
      await view.rerender(<InlineConfirmButton label="Delete" onConfirm={onConfirm} disabled />);
      expect(button.disabled).toBe(true);
      expect(button.textContent).toBe("Delete");
      await view.rerender(action);
      await click(button);
      expect(onConfirm).not.toHaveBeenCalled();
      expect(button.getAttribute("aria-label")).toBe("Sure? (3) — Delete");
    } finally {
      await view.unmount();
    }
    expect(vi.getTimerCount()).toBe(0);
  });
});
