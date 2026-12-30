import { useState } from "react";

import { ApiHttpError } from "../../lib/api/client";
import type { ModelledRunRequest } from "../../lib/api/workbench";
import styles from "./WorkbenchPage.module.css";

type Example = ModelledRunRequest["example"];
type Unit = ModelledRunRequest["unit"];

export const modelledDesign = "Unique assigned users · 14 days · 50/50 split";

export function ModelledRunForm({ busy, runError, onClearError, onRun }: {
  busy: boolean;
  runError?: Error | null;
  onClearError?: () => void;
  onRun: (request: ModelledRunRequest) => void;
}) {
  const [example, setExample] = useState<Example>("synthetic");
  const [unit, setUnit] = useState<Unit | "">("");
  const [rows, setRows] = useState({
    synthetic: "2000,240,2000,340",
    "synthetic-guardrails": "2000,240,2000,270,10,40,100,110"
  });
  const guarded = example === "synthetic-guardrails";
  const row = rows[example].trim();
  const rejected = runError instanceof ApiHttpError && runError.status === 422;
  const rowError = /[\r\n]/.test(row)
    ? "Enter one CSV row. Remove line breaks between counts."
    : row.length > 256
      ? "Use at most 256 characters, excluding leading and trailing whitespace."
      : "";
  const allowed = !busy && unit === "assigned_users" && row.length > 0 && !rowError;

  return (
    <section className={styles.actionPanel} aria-labelledby="new-run">
      <div>
        <p className={styles.panelLabel}>Modelled data only</p>
        <h2 id="new-run">Analyse checkout conversion</h2>
      </div>
      <form className={styles.decisionForm} onChange={rejected ? onClearError : undefined} onSubmit={(event) => {
        event.preventDefault();
        if (allowed) onRun({ example, unit, csv_row: row });
      }}>
        <p className={styles.designFacts}>{modelledDesign}</p>
        <div className={styles.modelFields}>
          <label>
            Frozen example
            <select value={example} disabled={busy} onChange={(event) => setExample(event.target.value as Example)}>
              <option value="synthetic">Conversion</option>
              <option value="synthetic-guardrails">Conversion with guardrails</option>
            </select>
          </label>
          <label>
            What did you count?
            <select required value={unit} disabled={busy} aria-describedby="unit-help"
              onChange={(event) => setUnit(event.target.value as Unit)}>
              <option value="" disabled>Choose a unit</option>
              <option value="assigned_users">Unique assigned users</option>
              <option value="orders">Orders, including repeats</option>
              <option value="revenue">Revenue</option>
              <option value="unknown">Unknown denominator</option>
            </select>
          </label>
        </div>
        <p id="unit-help" role="status" className={unit && unit !== "assigned_users" ? styles.errorNotice : styles.rowHelp}>
          {unit && unit !== "assigned_users"
            ? "This unit is incompatible. Supply unique assigned users per group and count each converted user once."
            : "You declare the unit. A row of counts cannot confirm assignment or detect repeat users."}
        </p>
        <label>
          CSV row
          <textarea
            className={styles.csvRow}
            required
            rows={2}
            disabled={busy}
            value={rows[example]}
            aria-invalid={!!rowError || rejected}
            aria-describedby={rowError ? "row-error row-order" : rejected ? "run-error row-order" : "row-order"}
            onChange={(event) => setRows({ ...rows, [example]: event.target.value })}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing || event.shiftKey) return;
              event.preventDefault();
              if (allowed) event.currentTarget.form?.requestSubmit();
            }}
          />
        </label>
        {rowError && <p id="row-error" role="alert" className={styles.errorNotice}>{rowError}</p>}
        <p className={styles.rowHelp} id="row-order">
          Control users, control conversions, treatment users, treatment conversions{guarded
            ? ", control refunds, treatment refunds, control support contacts, treatment support contacts."
            : "."}
        </p>
        {runError && <div id="run-error" className={styles.errorNotice} role="alert">{runError.message}</div>}
        <button className={styles.primaryAction} type="submit" disabled={!allowed}>
          {busy ? "Analysing…" : "Run analysis"}
        </button>
      </form>
    </section>
  );
}
