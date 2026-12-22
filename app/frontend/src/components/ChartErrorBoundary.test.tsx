// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushEffects, renderIntoDocument } from "../test/dom";
import ChartErrorBoundary from "./ChartErrorBoundary";

function BrokenComponent(): never {
  throw new Error("boom");
}

describe("ChartErrorBoundary", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows chart fallback and raw data when chart rendering fails", async () => {
    const view = await renderIntoDocument(
      <ChartErrorBoundary rawData={{ points: [1, 2, 3] }}>
        <BrokenComponent />
      </ChartErrorBoundary>
    );
    try {
      await flushEffects();

      expect(view.container.textContent).toContain("Chart unavailable");
      expect(document.activeElement).toBe(view.container.querySelector('[role="alert"]'));
      expect(view.container.querySelector("pre")?.textContent).toContain('"points"');
      expect(view.container.querySelector("pre")?.textContent).toContain("1");
    } finally {
      await view.unmount();
    }
  });

  it("keeps focus on a field being edited when another chart fails", async () => {
    const view = await renderIntoDocument(<><input /><ChartErrorBoundary>Loading</ChartErrorBoundary></>);
    try {
      const field = view.container.querySelector("input")!;
      field.focus();
      await view.rerender(<><input /><ChartErrorBoundary><BrokenComponent /></ChartErrorBoundary></>);
      expect(view.container.querySelector('[role="alert"]')).not.toBeNull();
      expect(document.activeElement).toBe(field);
    } finally {
      await view.unmount();
    }
  });

  it("does not move focus into a collapsed chart", async () => {
    const view = await renderIntoDocument(
      <div aria-hidden="true">
        <ChartErrorBoundary><BrokenComponent /></ChartErrorBoundary>
      </div>
    );
    try {
      expect(view.container.querySelector('[role="alert"]')).not.toBeNull();
      expect(document.activeElement).toBe(document.body);
    } finally {
      await view.unmount();
    }
  });
});
