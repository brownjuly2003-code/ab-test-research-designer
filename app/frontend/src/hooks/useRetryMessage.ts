import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import type { RetryDeadline } from "../lib/api/client";

// Expiry only enables the retry button. Never repeat a request on a timer.
export function useRetryMessage(deadline: RetryDeadline | null) {
  const { t, i18n } = useTranslation();
  const [now, setNow] = useState(Date.now);
  const retryAt = deadline?.at ?? 0;
  useEffect(() => {
    if (retryAt <= now) return;
    const delay = Math.min(retryAt - Date.now(), 2147483647);
    const timer = window.setTimeout(() => setNow(Date.now()), delay);
    return () => window.clearTimeout(timer);
  }, [retryAt, now]);

  if (retryAt <= now) return "";
  const time = new Date(retryAt).toLocaleTimeString(i18n.resolvedLanguage);
  return deadline?.status === 503
    ? t("wizardPanel.status.serviceRetryAt", { time })
    : t("wizardPanel.status.retryAt", { time });
}
