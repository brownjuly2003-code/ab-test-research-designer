import { useTranslation } from "react-i18next";

import { useDialogFocus } from "../hooks/useDialogFocus";

type ShortcutHelpProps = {
  onClose: () => void;
};

export default function ShortcutHelp({ onClose }: ShortcutHelpProps) {
  const { t } = useTranslation();
  const { dialogRef, closeButtonRef } = useDialogFocus(onClose);
  const shortcuts = [
    ["?", t("shortcutHelp.shortcuts.openHelp")],
    ["/", t("shortcutHelp.shortcuts.focusSearch")],
    ["Ctrl+Enter", t("shortcutHelp.shortcuts.runAnalysis")],
    ["ArrowLeft / ArrowRight", t("shortcutHelp.shortcuts.moveSteps")],
    ["Ctrl+E", t("shortcutHelp.shortcuts.exportMarkdown")],
    ["Ctrl+S", t("shortcutHelp.shortcuts.saveProject")],
    ["Ctrl+Shift+D", t("shortcutHelp.shortcuts.toggleTheme")],
    ["Esc", t("shortcutHelp.shortcuts.closeDialog")],
  ] as const;

  return (
    <div
      aria-hidden="false"
      style={{
        position: "fixed",
        inset: 0,
        background: "color-mix(in srgb, var(--color-text) 20%, transparent)",
        display: "grid",
        placeItems: "center",
        padding: "24px",
        zIndex: 1000
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="shortcut-help-title"
        tabIndex={-1}
        style={{
          width: "min(640px, 100%)",
          maxHeight: "min(80vh, 720px)",
          overflow: "auto",
          borderRadius: "var(--radius-lg)",
          border: "1px solid var(--color-border)",
          background: "var(--color-bg-card)",
          boxShadow: "var(--shadow-lg)",
          padding: "24px"
        }}
      >
        <div className="actions" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: "16px" }}>
          <div>
            <h2 id="shortcut-help-title" style={{ margin: 0 }}>{t("shortcutHelp.title")}</h2>
            <p className="muted" style={{ margin: "8px 0 0" }}>
              {t("shortcutHelp.description")}
            </p>
          </div>
          <button ref={closeButtonRef} type="button" className="btn secondary" onClick={onClose}>
            {t("shortcutHelp.close")}
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>{t("shortcutHelp.columns.shortcut")}</th>
              <th>{t("shortcutHelp.columns.action")}</th>
            </tr>
          </thead>
          <tbody>
            {shortcuts.map(([shortcut, action]) => (
              <tr key={shortcut}>
                <td><strong>{shortcut}</strong></td>
                <td>{action}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
