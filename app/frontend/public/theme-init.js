(() => {
  try {
    const root = document.documentElement;
    const storedTheme =
      localStorage.getItem("ab-test:theme") ||
      localStorage.getItem("ab-test-research-designer:theme:v1");
    const resolvedTheme =
      storedTheme === "light" || storedTheme === "dark"
        ? storedTheme
        : storedTheme === "system"
          ? null
          : window.matchMedia("(prefers-color-scheme: dark)").matches
            ? "dark"
            : "light";
    if (resolvedTheme) {
      root.setAttribute("data-theme", resolvedTheme);
      root.style.colorScheme = resolvedTheme;
    } else {
      root.removeAttribute("data-theme");
      root.style.removeProperty("color-scheme");
    }
  } catch {}

  // Only the planner has a module entry. Attach before deferred modules run,
  // without waiting for React, the locale catalogs or another network request.
  if (!document.currentScript?.hasAttribute("data-planner")) return;
  document.addEventListener("readystatechange", () => {
    const entry = document.querySelector('script[type="module"][src]');
    const startup = document.getElementById("startup");
    if (!entry || !startup) return;
    startup.setAttribute("role", "status");
    startup.textContent = "Loading experiment planner…";
    entry.addEventListener("error", () => {
      const messages = document.getElementById("startup-errors").content.children;
      const query = new URLSearchParams(location.search || location.hash.split("?")[1]).get("lang");
      let stored;
      try { stored = localStorage.getItem("ab-test:language"); } catch {}
      let message;
      for (const code of query ? [query] : [stored, ...navigator.languages, navigator.language]) {
        const language = code?.toLowerCase().split(/[-_]/, 1)[0];
        message = Array.from(messages).find(item => item.lang === language);
        if (message) break;
      }
      message ??= messages[0];
      document.documentElement.lang = message.lang;
      document.documentElement.dir = message.lang === "ar" ? "rtl" : "ltr";
      const reload = document.createElement("button");
      reload.type = "button";
      reload.className = "btn secondary";
      reload.textContent = message.dataset.reload;
      reload.addEventListener("click", () => location.reload());
      startup.className = "workspace callout actions";
      startup.setAttribute("role", "alert");
      startup.replaceChildren(message, reload);
    }, { once: true });
  }, { once: true });
})();
