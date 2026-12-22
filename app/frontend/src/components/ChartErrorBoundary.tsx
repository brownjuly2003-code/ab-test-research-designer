import { useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import styles from "./ChartErrorBoundary.module.css";
import ErrorBoundary from "./ErrorBoundary";

type ChartErrorBoundaryProps = {
  children: ReactNode;
  rawData?: unknown;
  data?: unknown;
  recovery?: ReactNode;
  onError?: (error: Error) => void;
};

function formatChartData(data: unknown): string {
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

export default function ChartErrorBoundary({
  children,
  rawData,
  data,
  recovery,
  onError
}: ChartErrorBoundaryProps) {
  const { t } = useTranslation();
  const fallbackData = rawData ?? data;
  const fallbackRef = useRef<HTMLDivElement | null>(null);

  return (
    <ErrorBoundary
      onError={(error) => {
        onError?.(error);
        queueMicrotask(() => {
          const fallback = fallbackRef.current;
          if (fallback && document.activeElement === document.body && !fallback.closest('[aria-hidden="true"]')) {
            fallback.focus();
          }
        });
      }}
      fallback={(
        <div ref={fallbackRef} className="card" role="alert" tabIndex={-1}>
          <strong>{t("chartErrorBoundary.title")}</strong>
          <div className="muted">{t("chartErrorBoundary.description")}</div>
          {recovery}
          {fallbackData !== undefined ? (
            <pre className={styles.rawData} dir="ltr">{formatChartData(fallbackData)}</pre>
          ) : null}
        </div>
      )}
    >
      {children}
    </ErrorBoundary>
  );
}
