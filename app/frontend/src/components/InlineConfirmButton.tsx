import { useEffect, useRef, useState } from "react";

import { t } from "../i18n";
import styles from "./InlineConfirmButton.module.css";

type InlineConfirmButtonProps = {
  onConfirm: () => void;
  label: string;
  confirmLabel?: string;
  countdownSeconds?: number;
  variant?: "danger" | "warning";
  ariaLabel?: string;
  disabled?: boolean;
};

export default function InlineConfirmButton({
  onConfirm,
  label,
  confirmLabel = t("inlineConfirmButton.confirmLabel"),
  countdownSeconds = 3,
  variant = "danger",
  ariaLabel,
  disabled = false
}: InlineConfirmButtonProps) {
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [count, setCount] = useState(countdownSeconds);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const confirming = expiresAt !== null && !disabled;
  const buttonText = confirming ? `${confirmLabel} (${count})` : label;

  useEffect(() => {
    if (expiresAt === null) return;
    if (disabled) {
      setExpiresAt(null);
      return;
    }

    const timer = window.setInterval(() => {
      const remaining = Math.ceil((expiresAt - Date.now()) / 1000);
      if (remaining <= 0) setExpiresAt(null);
      else setCount(remaining);
    }, 1000);
    function handlePointerDown(event: PointerEvent) {
      if (event.target instanceof Node && !buttonRef.current?.contains(event.target)) setExpiresAt(null);
    }
    document.addEventListener("pointerdown", handlePointerDown, true);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("pointerdown", handlePointerDown, true);
    };
  }, [expiresAt, disabled]);

  return (
    <button
      ref={buttonRef}
      type="button"
      className={[styles.button, confirming ? styles[variant] : styles.secondary].join(" ")}
      aria-label={confirming ? `${buttonText} — ${ariaLabel ?? label}` : ariaLabel}
      disabled={disabled}
      onBlur={() => setExpiresAt(null)}
      onKeyDown={event => {
        if (event.key === "Enter" && event.repeat) event.preventDefault();
        if (event.key === "Escape" && confirming) {
          event.stopPropagation();
          event.preventDefault();
          setExpiresAt(null);
        }
      }}
      onClick={() => {
        const now = Date.now();
        if (expiresAt !== null && now < expiresAt) {
          setExpiresAt(null);
          onConfirm();
          return;
        }
        const seconds = Number.isFinite(countdownSeconds) ? Math.max(1, Math.ceil(countdownSeconds)) : 3;
        setCount(seconds);
        setExpiresAt(now + seconds * 1000);
      }}
    >
      {buttonText}
    </button>
  );
}
