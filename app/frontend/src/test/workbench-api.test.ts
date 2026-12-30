import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiConnectionError } from "../lib/api/client";
import { downloadRunBundle, downloadRunReview, loadRunPortfolio, recordRunDecision } from "../lib/api/workbench";

const bundleType = "application/vnd.trialmark.bundle+zip";
// A ZIP containing example.txt, generated with Python's zipfile.
const archive = new Blob([Uint8Array.from(atob(
  "UEsDBBQAAAAAAApWnl0Mfn/YBAAAAAQAAAALAAAAZXhhbXBsZS50eHR0ZXN0UEsBAhQAFAAAAAAAClaeXQx+f9gE" +
  "AAAABAAAAAsAAAAAAAAAAAAAAIABAAAAAGV4YW1wbGUudHh0UEsFBgAAAAABAAEAOQAAAC0AAAAAAA=="
), (c) => c.charCodeAt(0))]);

function jsonResponse(payload: unknown, init?: ResponseInit): Response {
  return new Response(JSON.stringify(payload), {
    headers: { "Content-Type": "application/json" },
    ...init
  });
}

describe("Persisted Trialmark Workbench API", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads the persisted run portfolio", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce(jsonResponse({ runs: [] }));

    await loadRunPortfolio();

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v2/runs"),
      expect.objectContaining({ method: "GET" })
    );
  });

  it.each([
    ["plain text", "", ""],
    ["surrounding Unicode whitespace", "\u0085 ", "\u00a0\n"],
    ["a leading byte order mark", "\ufeff", ""]
  ])("confirms the decision against the requested run for %s", async (_, prefix, suffix) => {
    const fetchMock = vi.mocked(fetch);
    const text = "The persisted evidence needs another accountable review.";
    const rationale = prefix + text + suffix;
    const storedRationale = prefix === "\ufeff" ? rationale : text;
    const child = {
      run_id: "child", kind: "analysis", status: "succeeded",
      run: { run_id: "child", parent_run_id: "run parent" },
      protocol: {}, sources: [], findings: [], estimates: [{ point_estimate: 0.05 }],
      bundle: { bundle_id: "bundle-child", verdicts: { integrity: "pass" } },
      decisions: [{ run_id: "child", human_verdict: "hold", state: "rejected", rationale: storedRationale }]
    };
    fetchMock.mockResolvedValueOnce(jsonResponse(child));
    await expect(recordRunDecision("run parent", { verdict: "hold", rationale })).resolves.toEqual(child);

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v2/runs/run%20parent/decisions"),
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          verdict: "hold",
          rationale
        })
      })
    );
  });

  it("downloads the run-specific Trialmark bundle", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce(
      new Response(archive, {
        headers: {
          "Content-Disposition": 'attachment; filename="run-asos.tmk"',
          "Content-Type": bundleType
        }
      })
    );

    const artifact = await downloadRunBundle("run-asos");

    expect(artifact.filename).toBe("run-asos.tmk");
    expect(artifact.blob.size).toBe(archive.size);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v2/runs/run-asos:bundle"),
      expect.objectContaining({ headers: expect.any(Object) })
    );
  });

  it("downloads a review with the run-specific fallback filename", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(archive, { headers: { "Content-Type": "application/zip" } })
    );
    expect((await downloadRunReview("run-asos")).filename).toBe("run-asos-review.zip");
  });

  it.each([
    ["HTML", downloadRunBundle, "text/html", "<html>Sign in</html>"],
    ["wrong media type", downloadRunReview, bundleType, archive],
    ["empty body", downloadRunReview, "application/zip", ""],
    ["non-ZIP body", downloadRunBundle, bundleType, "Service unavailable"],
    ["missing ZIP header", downloadRunReview, "application/zip", archive.slice(4)],
    ["truncated ZIP", downloadRunBundle, bundleType, archive.slice(0, -10)]
  ] as const)("rejects a successful download response with %s", async (_, download, type, body) => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(body, { headers: { "Content-Type": type } }));
    await expect(download("run-asos")).rejects.toBeInstanceOf(SyntaxError);
  });

  it("reports lost connections before and during archive downloads", async () => {
    vi.mocked(fetch)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response(new ReadableStream({
        start(controller) { controller.error(new TypeError("Connection reset")); }
      }), { headers: { "Content-Type": "application/zip" } }));
    await expect(downloadRunBundle("run-asos")).rejects.toBeInstanceOf(ApiConnectionError);
    await expect(downloadRunReview("run-asos")).rejects.toBeInstanceOf(ApiConnectionError);
  });

  it("preserves a server rejection of the review download", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(jsonResponse({ detail: "Review unavailable" }, { status: 409 }));
    await expect(downloadRunReview("run-asos")).rejects.toMatchObject({ status: 409, message: "Review unavailable" });
  });
});
