import { useState } from "react";
import { ApiConnectionError, isTemporaryRefreshError } from "../../lib/api/client";
import {
  verifyRunBundle, verifyRunReview, type PersistedBundleView, type VerifiedReview
} from "../../lib/api/workbench";
import styles from "./WorkbenchPage.module.css";

const checks = [
  ["integrity", "File integrity"],
  ["design_conformance", "Declared design"],
  ["statistical_replay", "Statistical replay"],
  ["method_applicability", "Method applicability"]
] as const;

const labels: Record<string, string> = {
  pass: "Passed", fail: "Failed", not_applicable: "Not applicable", not_checked: "Not checked"
};

export function BundleChecks({ bundle }: { bundle: PersistedBundleView }) {
  return (
    <section className={styles.actionPanel} aria-label="Verification details">
      <p className={styles.panelLabel}>Verification details</p>
      <h2>What was checked</h2>
      <dl className={styles.checks}>
        {checks.map(([key, title]) => {
          const check = bundle.additional_checks?.[key];
          const coverage = bundle.coverage?.[key];
          const status = String(check?.status ?? bundle.verdicts[key] ?? "not_checked");
          const findings = Array.isArray(check?.findings) ? check.findings : [];
          const reason = check?.reason ?? coverage?.empty_reason;
          return (
            <div key={key} data-status={status}>
              <dt>{title}</dt>
              <dd>
                <strong>{labels[status] ?? status.replaceAll("_", " ")}</strong>
                {coverage && <small>{String(coverage.checked)}/{String(coverage.in_scope)} checked</small>}
              </dd>
              {typeof reason === "string" && <dd>{reason.replaceAll("_", " ")}</dd>}
              {findings.map((finding, index) => (
                <dd key={index}>{finding.code} {finding.message}</dd>
              ))}
            </div>
          );
        })}
      </dl>
      <p>Replay checks the supplied numbers. It cannot verify source quality or approve a rollout.</p>
      <details className={styles.assumptions}>
        <summary>Bundle ID and base checks</summary>
        <dl className={styles.sourceFacts}>
          <div><dt>Bundle ID</dt><dd><code>{bundle.bundle_id}</code></dd></div>
          {Object.entries(bundle.verdicts).map(([name, verdict]) => (
            <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{verdict}</dd></div>
          ))}
        </dl>
      </details>
    </section>
  );
}

function ReviewSummary({ review }: { review: VerifiedReview }) {
  return (
    <section className={styles.result} aria-label="Verified review">
      <p className={styles.panelLabel} role="status">Review verified · MODELLED</p>
      <h3>Recorded decision · {review.human_verdict}</h3>
      <p className={styles.recordedRationale}>{review.rationale}</p>
      <p>Conversion change<br /><strong>{review.effect}</strong></p>
      {review.guardrails.length ? <dl className={styles.checks}>
        {review.guardrails.map(({ name, status, rate, limit }) => (
          <div key={name} data-status={status === "breached" ? "fail" : status}>
            <dt>{name}</dt><dd><strong>{status}</strong></dd>
            <dd>{rate} of treatment · limit {limit}</dd>
          </div>
        ))}
      </dl> : <p>No guardrails were declared.</p>}
      <p>Declared reviewer · <strong>{review.declared_reviewer}</strong><br />
        {review.signature_present ? "Signature present, unchecked" : "Unsigned"} · Reviewer identity is unverified.</p>
      <p>Both bundles match the design. Replay passed for {review.estimate_count}/{review.estimate_count} estimates
        in each bundle. The decision cites the analysis and the report matches both.</p>
      <details className={styles.assumptions}>
        <summary>Compare bundle IDs</summary>
        <p>Check both IDs against the sender’s own record.</p>
        <dl className={styles.sourceFacts}>
          <div><dt>Analysis</dt><dd><code>{review.analysis_bundle_id}</code></dd></div>
          <div><dt>Decision</dt><dd><code>{review.decision_bundle_id}</code></dd></div>
        </dl>
      </details>
    </section>
  );
}

type Inspection =
  | { state: "checking"; filename: string }
  | { state: "failed"; filename: string; message: string; retryFile?: File }
  | { state: "complete"; filename: string; report: PersistedBundleView | VerifiedReview };

export function InspectArchive() {
  const [result, setResult] = useState<Inspection>();
  const busy = result?.state === "checking";

  async function inspect(file: File) {
    const filename = file.name;
    const review = /\.zip$/i.test(filename);
    if (!review && !/\.tmk$/i.test(filename)) {
      setResult({ state: "failed", filename, message: "Select a .tmk bundle or a review .zip." });
      return;
    }
    if (!file.size) {
      setResult({ state: "failed", filename, message: "Empty file. Choose an archive with content." });
      return;
    }
    // Only reviews have a fixed archive limit. The server sets the upload limit for bundles.
    if (review && file.size > 1024 * 1024) {
      setResult({ state: "failed", filename, message: "The review ZIP exceeds 1 MiB." });
      return;
    }
    setResult({ state: "checking", filename });
    try {
      const report = await (review ? verifyRunReview(file) : verifyRunBundle(file));
      setResult({ state: "complete", filename, report });
    } catch (cause) {
      const message = cause instanceof ApiConnectionError
        ? "Check your connection to the server."
        : cause instanceof Error ? cause.message : "Archive verification failed.";
      setResult({ state: "failed", filename, message, retryFile: isTemporaryRefreshError(cause) ? file : undefined });
    }
  }

  const retryFile = result?.state === "failed" ? result.retryFile : undefined;
  return (
    <section className={styles.actionPanel} aria-label="Check an archive">
      <h2>Check an archive</h2>
      <p id="archive-help">Send a .tmk bundle or a review .zip (up to 1 MiB) to this Workbench for verification without adding a run.</p>
      <label className={styles.filePicker}>
        Trialmark archive
        <input type="file" accept=".tmk,.zip" disabled={busy} aria-describedby="archive-help"
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            // A replacement at the same path must trigger another change event.
            event.currentTarget.value = "";
            if (file) void inspect(file);
          }} />
      </label>
      {busy && <p className={styles.artifactName} role="status">Checking <bdi>{result.filename}</bdi>…</p>}
      {result?.state === "failed" && (
        <p className={`${styles.errorNotice} ${styles.artifactName}`} role="alert">
          <bdi>{result.filename}</bdi> — {result.message}
        </p>
      )}
      {retryFile && <button type="button" className={styles.secondaryAction}
        onClick={() => void inspect(retryFile)}>Retry verification</button>}
      {result?.state === "complete" && <>
        <p className={styles.artifactName} role="status">Results for <bdi>{result.filename}</bdi></p>
        {"analysis_bundle_id" in result.report
          ? <ReviewSummary review={result.report} />
          : <BundleChecks bundle={result.report} />}
      </>}
    </section>
  );
}
