import { create } from "zustand";

import {
  browserDraftStorageKey,
  buildDraftTransferFile,
  cloneInitialState,
  invalidDraftJson,
  parseImportedDraft,
  setSectionFieldValue,
  type DraftFieldValue,
  type FullPayload,
  type FullPayloadSectionKey
} from "../lib/experiment";

export type StorageWarningLevel = "full" | "nearFull" | "cleared" | "unavailable" | null;

export type DraftBootstrap = {
  form: FullPayload;
  restored: boolean;
  warningLevel: StorageWarningLevel;
  warningMessage: string | null;
};

type ReplaceDraftOptions = {
  markDirty?: boolean;
};

type DraftStoreState = {
  draft: FullPayload;
  isDirty: boolean;
  draftStorageWarning: StorageWarningLevel;
  draftStorageMessage: string | null;
  restoredFromBootstrap: boolean;
  readDraftBootstrap: () => DraftBootstrap;
  updateDraft: (partial: Partial<FullPayload>) => void;
  updateDraftField: (path: string, value: DraftFieldValue) => void;
  replaceDraft: (nextDraft: FullPayload, options?: ReplaceDraftOptions) => void;
  resetDraft: () => void;
  parseImportedDraftText: (raw: string) => FullPayload;
  clearDraftStorageWarning: () => void;
  clearStorageWarning: () => void;
};

type InternalDraftState = {
  baselineDraft: string;
  // Identifies the loaded draft across field edits and changes when a different draft is opened.
  draftGeneration: number;
  restoreWarningLevel: StorageWarningLevel;
};

type StorageWarningState = Pick<
  DraftStoreState,
  "draftStorageMessage" | "draftStorageWarning"
>;

function describeStorageError(error: unknown): string {
  if (error instanceof Error) {
    const detail = error.message.trim();
    if (detail.length > 0) {
      return detail;
    }
    if (error.name && error.name !== "Error") {
      return error.name;
    }
  }

  return "Unknown storage error";
}

function isQuotaExceededError(error: unknown): boolean {
  if (error instanceof DOMException) {
    return error.name === "QuotaExceededError";
  }

  return error instanceof Error && error.name === "QuotaExceededError";
}

function buildDraftSaveWarning(error: unknown): StorageWarningState {
  if (isQuotaExceededError(error)) {
    return {
      draftStorageWarning: "full",
      draftStorageMessage: "Storage full - draft not saved. Clear old data or use Export."
    };
  }

  return {
    draftStorageWarning: "nearFull",
    draftStorageMessage: `Browser draft could not be saved locally: ${describeStorageError(error)}`
  };
}

function clearStorageWarningState(): StorageWarningState {
  return {
    draftStorageWarning: null,
    draftStorageMessage: null
  };
}

function unavailableDraft(fallback: DraftBootstrap, error: unknown): DraftBootstrap {
  return {
    ...fallback,
    warningLevel: "unavailable",
    warningMessage: `Browser draft could not be read: ${describeStorageError(error)}. Changes are only kept in this tab. Use Export to keep a copy.`
  };
}

function serializeDraft(form: FullPayload): string {
  return JSON.stringify(buildDraftTransferFile(form));
}

function isSectionKey(value: string): value is Extract<FullPayloadSectionKey, string> {
  return value === "project" ||
    value === "hypothesis" ||
    value === "setup" ||
    value === "metrics" ||
    value === "constraints" ||
    value === "additional_context";
}

export function readDraftBootstrap(): DraftBootstrap {
  const fallback: DraftBootstrap = {
    form: cloneInitialState(),
    restored: false,
    warningLevel: null,
    warningMessage: null
  };

  if (typeof window === "undefined") {
    return fallback;
  }

  let storage: Storage;
  let storedDraft: string | null;
  try {
    storage = window.localStorage;
    storedDraft = storage.getItem(browserDraftStorageKey);
  } catch (error) {
    return unavailableDraft(fallback, error);
  }

  if (!storedDraft) {
    return fallback;
  }

  try {
    return {
      form: parseImportedDraft(storedDraft),
      restored: true,
      warningLevel: null,
      warningMessage: null
    };
  } catch (error) {
    // A valid JSON document may belong to a different version of the app.
    if (!(error instanceof Error) || error.message !== invalidDraftJson) {
      return unavailableDraft(fallback, error);
    }
    try {
      storage.removeItem(browserDraftStorageKey);
    } catch (cleanupError) {
      return unavailableDraft(fallback, cleanupError);
    }
    return {
      ...fallback,
      warningLevel: "cleared",
      warningMessage: `Stored browser draft could not be restored: ${describeStorageError(error)}`
    };
  }
}

const initialBootstrap = readDraftBootstrap();

function persistSerializedDraft(serializedDraft: string) {
  // Dismissing the warning must never authorize overwriting an unread draft.
  if (typeof window === "undefined" || useDraftStore.getState().restoreWarningLevel === "unavailable") {
    return;
  }

  try {
    const storage = window.localStorage;
    storage.setItem(browserDraftStorageKey, serializedDraft);
    if (storage.getItem(browserDraftStorageKey) !== serializedDraft) {
      throw new Error("Browser did not retain the draft");
    }
    if (useDraftStore.getState().draftStorageWarning) {
      useDraftStore.setState(clearStorageWarningState());
    }
  } catch (error) {
    useDraftStore.setState(buildDraftSaveWarning(error));
  }
}

function setDraftState(nextDraft: FullPayload, options: ReplaceDraftOptions & { replacesDraft?: boolean } = {}) {
  const currentSerializedDraft = serializeDraft(useDraftStore.getState().draft);
  const nextSerializedDraft = serializeDraft(nextDraft);

  useDraftStore.setState((state) => {
    const nextBaselineDraft = options.markDirty ? state.baselineDraft : nextSerializedDraft;
    return {
      draft: nextDraft,
      draftGeneration: options.replacesDraft ? state.draftGeneration + 1 : state.draftGeneration,
      baselineDraft: nextBaselineDraft,
      isDirty: nextSerializedDraft !== nextBaselineDraft
    };
  });

  if (nextSerializedDraft === currentSerializedDraft) {
    return;
  }

  persistSerializedDraft(nextSerializedDraft);
}

export const useDraftStore = create<DraftStoreState & InternalDraftState>((set, get) => ({
  draft: initialBootstrap.form,
  baselineDraft: serializeDraft(initialBootstrap.form),
  draftGeneration: 0,
  isDirty: false,
  restoredFromBootstrap: initialBootstrap.restored,
  restoreWarningLevel: initialBootstrap.warningLevel,
  draftStorageWarning: initialBootstrap.warningLevel,
  draftStorageMessage: initialBootstrap.warningMessage,
  readDraftBootstrap: () => {
    const bootstrap = readDraftBootstrap();
    // The initial read may have removed broken JSON before React mounts.
    if (!bootstrap.restored && !bootstrap.warningLevel && get().draftStorageWarning === "cleared") {
      bootstrap.warningLevel = "cleared";
      bootstrap.warningMessage = get().draftStorageMessage;
    }
    const serializedDraft = serializeDraft(bootstrap.form);

    set({
      draft: bootstrap.form,
      draftGeneration: get().draftGeneration + 1,
      baselineDraft: serializedDraft,
      isDirty: false,
      restoredFromBootstrap: bootstrap.restored,
      restoreWarningLevel: bootstrap.warningLevel,
      draftStorageWarning: bootstrap.warningLevel,
      draftStorageMessage: bootstrap.warningMessage
    });
    return bootstrap;
  },
  updateDraft: (partial) => {
    setDraftState({ ...get().draft, ...partial }, { markDirty: true });
  },
  updateDraftField: (path, value) => {
    const [section, key] = path.split(".");

    if (!section || !key || !isSectionKey(section)) {
      return;
    }

    setDraftState(
      setSectionFieldValue(get().draft, section, key, value),
      { markDirty: true }
    );
  },
  replaceDraft: (nextDraft, options = {}) => {
    setDraftState(nextDraft, { ...options, replacesDraft: true });
  },
  resetDraft: () => {
    setDraftState(cloneInitialState(), { replacesDraft: true });
  },
  parseImportedDraftText: (raw) => parseImportedDraft(raw),
  clearDraftStorageWarning: () => {
    set(clearStorageWarningState());
  },
  clearStorageWarning: () => {
    set(clearStorageWarningState());
  }
}));
