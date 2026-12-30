import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useRetryMessage } from "../../hooks/useRetryMessage";
import { clearAdminSessionToken, hasAdminSessionToken, listApiKeysRequest, setAdminSessionToken } from "../../lib/api";
import { ApiFallbackError, ApiHttpError, retryAfterDeadline, type RetryDeadline } from "../../lib/api/client";
import type { SidebarTab } from "./types";

const verifying = "sidebarPanel.status.verifyingAdminToken";

/**
 * Admin session token. Straddles the shell/tab boundary on purpose: the System tab renders
 * the form, but the shell needs `configured` to decide whether the API keys tab exists at all,
 * and a successful save jumps the operator straight to that tab.
 */
export function useAdminToken(activeTab: SidebarTab, setActiveTab: (tab: SidebarTab) => void) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const [configured, setConfigured] = useState(hasAdminSessionToken);
  const [sessionVersion, setSessionVersion] = useState(0);
  const [status, setStatus] = useState<string | ApiHttpError>("");
  const [retry, setRetry] = useState<RetryDeadline | null>(null);
  const wait = useRetryMessage(retry);
  const canSave = !!draft.trim() && status !== verifying && !wait;
  const verification = useRef(0);
  const pending = useRef(new Map<string, ReturnType<typeof listApiKeysRequest>>());

  useEffect(() => () => { verification.current += 1; }, []);

  useEffect(() => {
    if (configured || activeTab !== "apiKeys") {
      return;
    }
    setActiveTab("system");
  }, [activeTab, configured, setActiveTab]);

  function changeDraft(value: string) {
    verification.current += 1;
    setDraft(value);
    setStatus("");
  }

  function resetSession() {
    // Old checks must finish against their own map, even for a re-entered token.
    pending.current = new Map();
    setSessionVersion(version => version + 1);
  }

  async function onSave() {
    if (!canSave) return;
    const normalizedToken = draft.trim();
    const request = ++verification.current;
    setStatus(verifying);

    // An edit invalidates the save, but the same token may still be in flight.
    const checks = pending.current;
    let check = checks.get(normalizedToken);
    if (!check) {
      check = listApiKeysRequest(normalizedToken).finally(() => checks.delete(normalizedToken));
      checks.set(normalizedToken, check);
    }
    try {
      await check;
    } catch (error) {
      // Retry-After limits the client even if the operator has since edited the draft.
      const deadline = retryAfterDeadline(error);
      if (deadline) setRetry(current => current && current.at >= deadline.at ? current : deadline);
      if (request !== verification.current) return;
      setStatus(error instanceof ApiHttpError && deadline?.status !== 429
        ? error : "sidebarPanel.status.adminTokenVerificationFailed");
      return;
    }

    if (request !== verification.current) return;
    const sameSession = hasAdminSessionToken(normalizedToken);
    try {
      setAdminSessionToken(normalizedToken);
    } catch {
      setStatus("sidebarPanel.status.adminTokenStorageFailed");
      return;
    }

    if (!sameSession) resetSession();
    setConfigured(true);
    setDraft("");
    setStatus("sidebarPanel.status.adminTokenAccepted");
    setActiveTab("apiKeys");
  }

  function onClear() {
    verification.current += 1;
    try {
      clearAdminSessionToken();
    } catch {
      setStatus("sidebarPanel.status.adminTokenStorageFailed");
      return;
    }

    resetSession();
    setConfigured(false);
    setDraft("");
    setStatus("sidebarPanel.status.adminTokenCleared");
  }

  const message = status instanceof ApiFallbackError
    ? status.formatMessage(t("sidebarPanel.status.adminTokenVerificationFailed"))
    : status instanceof ApiHttpError ? status.message : status ? t(status) : "";
  return { draft, setDraft: changeDraft, configured, sessionVersion, status: message, wait, canSave, onSave, onClear };
}

export type AdminToken = ReturnType<typeof useAdminToken>;
