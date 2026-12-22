import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { clearAdminSessionToken, hasAdminSessionToken, listApiKeysRequest, setAdminSessionToken } from "../../lib/api";
import type { SidebarTab } from "./types";

/**
 * Admin session token. Straddles the shell/tab boundary on purpose: the System tab renders
 * the form, but the shell needs `configured` to decide whether the API keys tab exists at all,
 * and a successful save jumps the operator straight to that tab.
 */
export function useAdminToken(activeTab: SidebarTab, setActiveTab: (tab: SidebarTab) => void) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const [configured, setConfigured] = useState(hasAdminSessionToken);
  const [status, setStatus] = useState("");
  const verification = useRef(0);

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

  async function onSave() {
    const normalizedToken = draft.trim();
    if (!normalizedToken) {
      return;
    }

    const request = ++verification.current;
    setStatus(t("sidebarPanel.status.verifyingAdminToken"));

    try {
      await listApiKeysRequest(normalizedToken);
    } catch (error) {
      if (request !== verification.current) return;
      setStatus(error instanceof Error ? error.message : t("sidebarPanel.status.adminTokenVerificationFailed"));
      return;
    }

    if (request !== verification.current) return;
    try {
      setAdminSessionToken(normalizedToken);
    } catch {
      setStatus(t("sidebarPanel.status.adminTokenStorageFailed"));
      return;
    }

    setConfigured(true);
    setDraft("");
    setStatus(t("sidebarPanel.status.adminTokenAccepted"));
    setActiveTab("apiKeys");
  }

  function onClear() {
    verification.current += 1;
    try {
      clearAdminSessionToken();
    } catch {
      setStatus(t("sidebarPanel.status.adminTokenStorageFailed"));
      return;
    }

    setConfigured(false);
    setDraft("");
    setStatus(t("sidebarPanel.status.adminTokenCleared"));
  }

  return { draft, setDraft: changeDraft, configured, status, onSave, onClear };
}

export type AdminToken = ReturnType<typeof useAdminToken>;
