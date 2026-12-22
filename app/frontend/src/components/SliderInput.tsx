import { useState } from "react";

import Tooltip from "./Tooltip";
import styles from "./SliderInput.module.css";

type SliderInputProps = {
  id: string;
  label: string;
  helpText?: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  onBlur?: () => void;
  errorId?: string;
  unit?: string;
  formatValue?: (value: number) => string;
};

export default function SliderInput({
  id,
  label,
  helpText,
  value,
  min,
  max,
  step,
  onChange,
  onBlur,
  errorId,
  unit,
  formatValue
}: SliderInputProps) {
  const [cleared, setCleared] = useState(false);
  const numberValue = cleared && value === 0 ? "" : value;
  const format = formatValue ?? ((number: number) => `${number}${unit ?? ""}`);
  const labelId = `${id}-label`;

  return (
    <div className={styles["slider-input-group"]}>
      <div className={styles["slider-input-label-row"]}>
        <label id={labelId} htmlFor={id} className={styles["field-label"]}>
          <span>{label}</span>
          {helpText ? <Tooltip content={helpText} /> : null}
        </label>
        <span className={styles["slider-input-value"]}>{numberValue === "" ? "" : format(numberValue)}</span>
      </div>
      <div className={styles["slider-input-controls"]}>
        <input
          className={styles["slider-range-input"]}
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          ref={(range) => {
            // The browser snaps the thumb to its range and step when the numeric entry is finer.
            if (range) range.setAttribute("aria-valuetext", format(range.valueAsNumber));
          }}
          aria-invalid={errorId ? "true" : undefined}
          aria-describedby={errorId}
          aria-labelledby={labelId}
          aria-label={`${label} slider`}
          onChange={(event) => onChange(Number(event.target.value))}
          onBlur={onBlur}
        />
        <input
          id={id}
          type="number"
          step="any"
          value={numberValue}
          aria-invalid={errorId ? "true" : undefined}
          aria-describedby={errorId}
          onChange={(event) => {
            const raw = event.currentTarget.value;
            setCleared(raw === "");
            onChange(Number(raw));
          }}
          onBlur={onBlur}
          className={styles["slider-number-input"]}
        />
        {unit ? <span className={styles["slider-unit"]}>{unit}</span> : null}
      </div>
    </div>
  );
}
