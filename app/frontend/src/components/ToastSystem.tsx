import { useTranslation } from "react-i18next";
import { messageText, type Toast } from "../hooks/useToast";
import { measureBar } from "../lib/measureBar";
import Icon from "./Icon";
import styles from "./ToastSystem.module.css";

const reserveToastSpace = measureBar("--toast-height");

// Reveal a new message without moving focus or scrolling the page behind it.
function revealToast(toast: HTMLDivElement | null) {
  if (toast) toast.parentElement!.scrollTop = toast.offsetTop;
}

type ToastSystemProps = {
  toasts: Toast[];
  onDismiss: (id: string) => void;
};

function iconName(type: Toast["type"]): "check" | "warning" | "info" {
  if (type === "success") {
    return "check";
  }

  return type === "info" ? "info" : "warning";
}

export default function ToastSystem({ toasts, onDismiss }: ToastSystemProps) {
  const { t } = useTranslation();
  if (toasts.length === 0) {
    return null;
  }

  return (
    <div className={styles["toast-stack"]} ref={reserveToastSpace} role="alert" aria-live="polite" aria-atomic="false">
      {toasts.map(({ id, type, message }) => (
        <div
          key={id}
          ref={revealToast}
          className={styles["toast-item"]}
          data-type={type}
          role={type === "error" ? "alert" : "status"}
          aria-live={type === "error" ? "assertive" : "polite"}
          aria-atomic="true"
        >
          <div className={styles["toast-item-copy"]}>
            <Icon name={iconName(type)} className={styles.icon} />
            <span>{messageText(message)}</span>
          </div>
          <button
            type="button"
            className={styles["toast-close"]}
            aria-label={t("toastSystem.dismissAriaLabel")}
            onClick={() => onDismiss(id)}
          >
            {t("toastSystem.close")}
          </button>
        </div>
      ))}
    </div>
  );
}
