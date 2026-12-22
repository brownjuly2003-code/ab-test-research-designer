// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useRef } from "react";

import { click, findButtonByAriaLabel, mockBlobDownloadGlobals, renderIntoDocument } from "../test/dom";
import ChartExportMenu, { downloadChartPng, downloadChartSvg, slugifyChartFilename } from "./ChartExport";

function buildSvg(width = "320", height = "180") {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const rect = document.createElementNS(namespace, "rect");
  rect.setAttribute("width", width);
  rect.setAttribute("height", height);
  rect.setAttribute("fill", "#0d9488");
  svg.append(rect);
  return svg;
}

function ExportTestView({ chartReady }: { chartReady: boolean }) {
  const chartRef = useRef<HTMLDivElement>(null);

  return (
    <>
      <ChartExportMenu chartRef={chartRef} filenameBase="power-curve" />
      <div ref={chartRef}>
        {chartReady ? <svg className="recharts-surface" width="320" height="180" /> : <svg aria-hidden="true" />}
      </div>
    </>
  );
}

describe("ChartExport", () => {
  beforeEach(() => {
    mockBlobDownloadGlobals("blob:chart");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("preserves Unicode letters and combining marks in chart download names", () => {
    expect(slugifyChartFilename("Тест/हिन्दी Cafe\u0301")).toBe("тест-हिन्दी-café");
  });

  it("creates an SVG blob download from a chart element", () => {
    const svg = buildSvg();

    downloadChartSvg(svg, "power-curve");

    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
    expect(URL.createObjectURL).toHaveBeenCalledWith(expect.any(Blob));
  });

  it("renders a 2x PNG export through canvas", async () => {
    const svg = buildSvg("200", "100");
    const drawImage = vi.fn();
    const scale = vi.fn();
    const getContext = vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      drawImage,
      scale
    } as unknown as CanvasRenderingContext2D);
    const toDataUrl = vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:image/png;base64,abc");

    class MockImage {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_value: string) {
        this.onload?.();
      }
    }

    vi.stubGlobal("Image", MockImage);

    await downloadChartPng(svg, "power-curve");

    expect(getContext).toHaveBeenCalled();
    expect(scale).toHaveBeenCalledWith(2, 2);
    expect(drawImage).toHaveBeenCalled();
    expect(toDataUrl).toHaveBeenCalledWith("image/png");
  });

  it("reports an unavailable chart without exporting a fallback icon, then allows export", async () => {
    const view = await renderIntoDocument(<ExportTestView chartReady={false} />);
    try {
      const button = findButtonByAriaLabel(view.container, "Download chart as SVG");

      await click(button);

      expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
      expect(view.container.querySelector('[role="alert"]')?.textContent).toBe("The chart is unavailable for download.");

      await view.rerender(<ExportTestView chartReady />);
      await click(button);

      expect(view.container.querySelector('[role="alert"]')).toBeNull();
      expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });

  it("reports an SVG download failure, releases its blob URL, and permits retry", async () => {
    const download = vi.mocked(HTMLAnchorElement.prototype.click).mockImplementationOnce(() => {
      throw new Error("Download blocked");
    });
    const view = await renderIntoDocument(<ExportTestView chartReady />);
    try {
      const button = findButtonByAriaLabel(view.container, "Download chart as SVG");

      await click(button);

      expect(view.container.querySelector('[role="alert"]')?.textContent).toBe("Could not download the chart. Try again.");
      expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:chart");

      await click(button);

      expect(view.container.querySelector('[role="alert"]')).toBeNull();
      expect(download).toHaveBeenCalledTimes(2);
    } finally {
      await view.unmount();
    }
  });

  it.each(["image decoding", "canvas encoding"])("reports a PNG export failure during %s and allows retry", async (failure) => {
    let failImageLoad = failure === "image decoding";
    class MockImage {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_value: string) {
        if (failImageLoad) {
          this.onerror?.();
        } else {
          this.onload?.();
        }
      }
    }
    vi.stubGlobal("Image", MockImage);
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      drawImage: vi.fn(),
      scale: vi.fn()
    } as unknown as CanvasRenderingContext2D);
    const encode = vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:image/png;base64,abc");
    if (failure === "canvas encoding") {
      encode.mockReturnValueOnce("data:,");
    }
    const view = await renderIntoDocument(<ExportTestView chartReady />);
    try {
      const button = findButtonByAriaLabel(view.container, "Download chart as PNG");

      await click(button);

      expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
      expect(view.container.querySelector('[role="alert"]')?.textContent).toBe("Could not download the chart. Try again.");

      failImageLoad = false;
      await click(button);

      expect(view.container.querySelector('[role="alert"]')).toBeNull();
      expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledTimes(1);
    } finally {
      await view.unmount();
    }
  });
});
