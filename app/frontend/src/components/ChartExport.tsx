import { useState, type RefObject } from "react";
import { useTranslation } from "react-i18next";

import { t as translate } from "../i18n";

type ChartExportMenuProps = {
  chartRef: RefObject<HTMLDivElement | null>;
  filenameBase: string;
};

function resolveChartDimensions(svg: SVGSVGElement): { width: number; height: number } {
  const viewBox = svg.viewBox.baseVal;
  const width = Number(svg.getAttribute("width")) || viewBox?.width || svg.clientWidth || 640;
  const height = Number(svg.getAttribute("height")) || viewBox?.height || svg.clientHeight || 360;
  return {
    width,
    height
  };
}

function serializeChartSvg(svg: SVGSVGElement): string {
  const exported = svg.cloneNode(true) as SVGSVGElement;
  const style = getComputedStyle(svg);
  for (const property of Array.from(style)) {
    if (property.startsWith("--color-")) {
      exported.style.setProperty(property, style.getPropertyValue(property));
    }
  }
  exported.style.fontFamily = style.fontFamily;
  return new XMLSerializer().serializeToString(exported);
}

function triggerDownload(href: string, filename: string) {
  const anchor = document.createElement("a");
  anchor.href = href;
  anchor.download = filename;
  anchor.click();
}

export function slugifyChartFilename(value: string): string {
  const words = value.toLowerCase().normalize("NFC").match(/[\p{L}\p{N}\p{M}]+/gu);
  return words?.join("-") || "chart";
}

export function downloadChartSvg(svg: SVGSVGElement, filenameBase: string) {
  const blob = new Blob([serializeChartSvg(svg)], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    triggerDownload(url, `${filenameBase}.svg`);
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function downloadChartPng(svg: SVGSVGElement, filenameBase: string) {
  const { width, height } = resolveChartDimensions(svg);
  const image = new Image();

  await new Promise<void>((resolve, reject) => {
    image.onload = () => resolve();
    image.onerror = () => reject(new Error(translate("chartExport.errors.imageRenderFailed")));
    image.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(serializeChartSvg(svg));
  });

  const canvas = document.createElement("canvas");
  canvas.width = width * 2;
  canvas.height = height * 2;
  const context = canvas.getContext("2d");
  if (!context) {
    throw new Error(translate("chartExport.errors.canvasUnavailable"));
  }
  context.scale(2, 2);
  context.drawImage(image, 0, 0, width, height);
  const png = canvas.toDataURL("image/png");
  if (png === "data:,") {
    throw new Error(translate("chartExport.errors.downloadFailed"));
  }
  triggerDownload(png, `${filenameBase}.png`);
}

export default function ChartExportMenu({ chartRef, filenameBase }: ChartExportMenuProps) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<"exporting" | "chartUnavailable" | "downloadFailed" | null>(null);

  async function exportChart(format: "svg" | "png") {
    const svg = chartRef.current?.querySelector("svg.recharts-surface");
    if (!(svg instanceof SVGSVGElement)) {
      setStatus("chartUnavailable");
      return;
    }

    setStatus("exporting");
    try {
      if (format === "svg") {
        downloadChartSvg(svg, filenameBase);
      } else {
        await downloadChartPng(svg, filenameBase);
      }
      setStatus(null);
    } catch {
      setStatus("downloadFailed");
    }
  }

  return (
    <>
      <div
        className="actions"
        role="group"
        aria-label={t("chartExport.groupAriaLabel")}
        style={{ justifyContent: "flex-end", marginBottom: "12px" }}
      >
        <button
          type="button"
          className="btn ghost"
          aria-label={t("chartExport.downloadSvgAriaLabel")}
          disabled={status === "exporting"}
          onClick={() => void exportChart("svg")}
        >
          {t("chartExport.svg")}
        </button>
        <button
          type="button"
          className="btn ghost"
          aria-label={t("chartExport.downloadPngAriaLabel")}
          disabled={status === "exporting"}
          onClick={() => void exportChart("png")}
        >
          {t("chartExport.png")}
        </button>
      </div>
      {status && status !== "exporting" ? (
        <div className="error" role="alert">{t(`chartExport.errors.${status}`)}</div>
      ) : null}
    </>
  );
}
