import i18n from "i18next";
import { initReactI18next } from "react-i18next";

export const SUPPORTED_LANGUAGES = ["en", "ru", "de", "es", "fr", "zh", "ar"] as const;
export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

const DEFAULT_LANGUAGE = "en";
const DEFAULT_NAMESPACE = "common";
const languageKey = "ab-test:language";
const pendingLocaleLoads = new Map<SupportedLanguage, Promise<void>>();

function supportedLanguage(code?: string | null): SupportedLanguage | undefined {
  const primary = code?.toLowerCase().split(/[-_]/, 1)[0];
  return SUPPORTED_LANGUAGES.find(language => language === primary);
}

function detectInitialLanguage(): SupportedLanguage {
  if (typeof window === "undefined") return DEFAULT_LANGUAGE;

  const { search, hash } = window.location;
  const query = new URLSearchParams(search || hash.split("?")[1]).get("lang");
  if (query) return supportedLanguage(query) ?? DEFAULT_LANGUAGE;

  try {
    const stored = supportedLanguage(window.localStorage.getItem(languageKey));
    if (stored) return stored;
  } catch {
    // Browser storage can be disabled.
  }
  for (const candidate of navigator.languages) {
    const language = supportedLanguage(candidate);
    if (language) return language;
  }
  return supportedLanguage(navigator.language) ?? DEFAULT_LANGUAGE;
}

function rememberLanguage(language: SupportedLanguage) {
  try {
    window.localStorage.setItem(languageKey, language);
  } catch {
    // A full or disabled store must not prevent an in-memory switch.
  }
}

async function fetchLocale(language: SupportedLanguage) {
  const response = await fetch(`/locales/${language}.json`, { signal: AbortSignal.timeout(10_000) });
  if (!response.ok) throw new Error(`Failed to load locale '${language}' (${response.status})`);

  const messages = await response.json();
  const required = [
    messages?.app?.title,
    messages?.app?.language?.ariaLabel,
    messages?.empty_state?.title,
    messages?.empty_state?.new_experiment,
    messages?.wizardDraft?.buttons?.importDraft
  ];
  if (!required.every(text => typeof text === "string" && text.trim())) {
    throw new Error(`Invalid locale '${language}'`);
  }
  i18n.addResourceBundle(language, DEFAULT_NAMESPACE, messages);
}

async function loadLocale(language: SupportedLanguage) {
  if (i18n.hasResourceBundle(language, DEFAULT_NAMESPACE)) return;
  let pending = pendingLocaleLoads.get(language);
  if (!pending) {
    pending = fetchLocale(language).finally(() => pendingLocaleLoads.delete(language));
    pendingLocaleLoads.set(language, pending);
  }
  return pending;
}

await i18n.use(initReactI18next).init({
  lng: DEFAULT_LANGUAGE,
  resources: {},
  supportedLngs: SUPPORTED_LANGUAGES,
  fallbackLng: DEFAULT_LANGUAGE,
  defaultNS: DEFAULT_NAMESPACE,
  ns: [DEFAULT_NAMESPACE],
  load: "languageOnly",
  interpolation: { escapeValue: false },
  react: { useSuspense: false }
});

// Number and date formatters read the document locale during the first translated render.
i18n.on("languageChanged", language => {
  if (typeof document === "undefined") return;
  document.documentElement.lang = language;
  document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
});

// Fetch both in parallel. Wait for English only if the preferred catalog fails.
const initialLanguage = detectInitialLanguage();
const fallback = loadLocale(DEFAULT_LANGUAGE).catch(() => undefined);
await loadLocale(initialLanguage).catch(() => fallback);
if (i18n.hasResourceBundle(initialLanguage, DEFAULT_NAMESPACE)) {
  await i18n.changeLanguage(initialLanguage);
  rememberLanguage(initialLanguage);
} else if (i18n.hasResourceBundle(DEFAULT_LANGUAGE, DEFAULT_NAMESPACE)) {
  await i18n.changeLanguage(DEFAULT_LANGUAGE);
}

const baseChangeLanguage = i18n.changeLanguage.bind(i18n);
let latestRequest = 0;
i18n.changeLanguage = async (language, callback) => {
  const request = ++latestRequest;
  const next = language ? supportedLanguage(language) ?? DEFAULT_LANGUAGE : detectInitialLanguage();
  try {
    await loadLocale(next);
  } catch (error) {
    callback?.(request === latestRequest ? error : null, i18n.t);
    return i18n.t;
  }

  // An older request may populate the cache, but only the last choice applies.
  if (request !== latestRequest) {
    callback?.(null, i18n.t);
    return i18n.t;
  }
  rememberLanguage(next);
  return baseChangeLanguage(next, callback);
};

export function t(key: string, vars?: Record<string, unknown>): string {
  return i18n.t(key, vars);
}

export default i18n;
