import { useEffect, useState } from "react";

import { useRetryMessage } from "../../hooks/useRetryMessage";
import { requestSlackStatus, type SlackStatusResponse } from "../../lib/api";
import { ApiHttpError, retryAfterDeadline, type RetryDeadline } from "../../lib/api/client";

type SlackCheck =
  | { state: "loading" }
  | { state: "ready"; status: SlackStatusResponse }
  | { state: "failed"; sessionRequired: boolean; retry: RetryDeadline | null };

// Fetch on tab entry or explicit retry. Changing language only translates the current state.
export function useSlackStatus() {
  const [check, setCheck] = useState<SlackCheck>({ state: "loading" });
  const loading = check.state === "loading";
  const wait = useRetryMessage(check.state === "failed" ? check.retry : null);

  useEffect(() => {
    if (!loading) return;
    let current = true;
    void requestSlackStatus()
      .then(status => {
        if (current) setCheck({ state: "ready", status });
      })
      .catch((error: unknown) => {
        if (!current) return;
        const sessionRequired = error instanceof ApiHttpError && (error.status === 401 || error.status === 403);
        setCheck({ state: "failed", sessionRequired, retry: retryAfterDeadline(error) });
      });
    return () => { current = false; };
  }, [loading]);

  return {
    status: check.state === "ready" ? check.status : null,
    loading,
    sessionRequired: check.state === "failed" && check.sessionRequired,
    wait,
    retry() {
      if (check.state === "failed" && !wait) setCheck({ state: "loading" });
    }
  };
}
