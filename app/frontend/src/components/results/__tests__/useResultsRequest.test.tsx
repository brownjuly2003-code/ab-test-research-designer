// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { click, renderIntoDocument } from "../../../test/dom";
import { useResultsRequest } from "../useResultsRequest";
import { pendingResponse } from "./resultsTestUtils";

function AnalysisForm({ unavailable }: { unavailable: string }) {
  const { error, submitAnalysis } = useResultsRequest<boolean>("/analysis", unavailable, {
    isAnalysis: (value): value is boolean => typeof value === "boolean"
  });
  return <><button onClick={() => void submitAnalysis({})}>Run</button><p role="alert">{error}</p></>;
}

afterEach(() => { vi.unstubAllGlobals(); });

it.each([
  { label: "invalid analysis", body: {}, status: 200, suffix: "" },
  { label: "error code", body: { error_code: "service_unavailable" }, status: 503, suffix: " (service_unavailable)" },
  { label: "server detail", body: { detail: "Unavailable" }, status: 422, suffix: "" }
])("displays $label in the current form without repeating the request", async ({ body, status, suffix }) => {
  const pending = pendingResponse();
  const fetchMock = vi.fn<typeof fetch>().mockReturnValue(pending.promise);
  vi.stubGlobal("fetch", fetchMock);
  const view = await renderIntoDocument(<AnalysisForm unavailable="Unavailable" />);
  try {
    await click(view.container.querySelector("button")!);
    await view.rerender(<AnalysisForm unavailable="Indisponible" />);
    await act(() => pending.resolve(Response.json(body, { status })));
    const alert = view.container.querySelector('[role="alert"]')!;
    expect(alert.textContent).toBe(body.detail ?? "Indisponible" + suffix);
    await view.rerender(<AnalysisForm unavailable="Недоступно" />);
    expect(alert.textContent).toBe(body.detail ?? "Недоступно" + suffix);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  } finally {
    await view.unmount();
  }
});
