import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

import { ApiConnectionError, ApiHttpError, isTemporaryRefreshError } from "../../lib/api/client";
import {
  downloadRunBundle,
  downloadRunReview,
  loadRun,
  loadRunPortfolio,
  overrideRunFinding,
  recordRunDecision,
  remediateRunFinding,
  startModelledRun,
  trimDecisionRationale,
  type PersistedDecisionRequest,
  type PersistedRunPortfolio,
  type PersistedRunSummary,
  type PersistedRunView
} from "../../lib/api/workbench";
import { BundleChecks, InspectArchive } from "./BundleChecks";
import { modelledDesign, ModelledRunForm } from "./ModelledRunForm";
import styles from "./WorkbenchPage.module.css";

type DocumentRecord = Record<string, unknown>;
type DownloadKind = "review" | "bundle";
type PendingAction = "" | "saving" | DownloadKind;
type ReviewForm = "decision" | `override:${string}`;
type SaveFeedback = { message: ReactNode; clearOnEdit?: () => void };

function asRecord(value: unknown): DocumentRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as DocumentRecord)
    : {};
}

function textValue(record: DocumentRecord, key: string, fallback = "n/a"): string {
  const value = record[key];
  return typeof value === "string" && value.length > 0 ? value : fallback;
}

function numberValue(record: DocumentRecord, key: string): number | null {
  const value = record[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function routeRunId(): string | null {
  const match = /^\/runs\/([^/]+)\/?$/.exec(window.location.pathname);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    // The API client encodes the literal segment for the usual missing-run response.
    return match[1];
  }
}

function runHref(runId: string): string {
  return `/runs/${encodeURIComponent(runId)}`;
}

function protocolTitle(view: PersistedRunView): string {
  return textValue(asRecord(view.protocol.protocol), "title", view.run_id);
}

function protocolId(view: PersistedRunView): string {
  return textValue(asRecord(view.protocol.protocol), "protocol_id", view.protocol_revision_id);
}

function findingRank(finding: DocumentRecord): number {
  const state = textValue(finding, "state", "open");
  if (finding.blocking === true && state !== "resolved" && state !== "overridden") return 0;
  if (textValue(finding, "severity") === "warning" && state === "open") return 1;
  return 2;
}

function formatEstimate(value: number | null): string {
  if (value === null) return "n/a";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toLocaleString("en-US", { maximumSignificantDigits: 6 })}`;
}

function percentage(value: number | null, signed = false): string {
  if (value === null) return "n/a";
  const magnitude = Math.abs(value * 100);
  const sign = value < 0 ? "−" : signed && value > 0 ? "+" : "";
  const digits = magnitude > 0 && magnitude < 0.01 ? 1 - Math.floor(Math.log10(magnitude)) : 2;
  // Match review_handoff._percent: round the binary value, with exact ties going to even.
  // Scaling by a power of two tests for a midpoint without manufacturing one (e.g. 2.675).
  const halfway = (magnitude * 2 ** digits) % 1 === 0.5;
  const evenSteps = 10 ** digits / 2;
  const rounded = halfway ? Math.round(magnitude * evenSteps) / evenSteps : magnitude;
  return sign + rounded.toFixed(digits).replace(/\.?0+$/, "");
}

function armRate(aggregate: DocumentRecord, recorded: DocumentRecord): number | null {
  const users = numberValue(aggregate, "users");
  const conversions = numberValue(aggregate, "conversions");
  // Older ABX bundles only carry the pre-rounded rates.
  return users !== null && users > 0 && conversions !== null
    ? conversions / users
    : numberValue(recorded, "rate");
}

function risk(estimate: DocumentRecord): string {
  return textValue(asRecord(asRecord(estimate.extensions)["trialmark.guardrail"]), "status", "");
}

function estimateRank(estimate: DocumentRecord): number {
  switch (risk(estimate)) {
    case "": return 0;
    case "breached": return 1;
    case "warning": return 2;
    default: return 3;
  }
}

function Estimate({ estimate }: { estimate: DocumentRecord }) {
  const uncertainty = asRecord(estimate.uncertainty);
  const metric = asRecord(asRecord(estimate.lineage).metric);
  const extensions = asRecord(estimate.extensions);
  const guard = asRecord(extensions["trialmark.guardrail"]);
  const kernel = asRecord(extensions["trialmark.stats-kernel"]);
  const aggregates = asRecord(kernel.input_aggregates);
  const rates = asRecord(kernel.arm_rates);
  const control = armRate(asRecord(aggregates.control), asRecord(rates.baseline));
  const treatment = armRate(asRecord(aggregates.treatment), asRecord(rates.comparison));
  const difference = estimate.effect_measure === "risk_difference";
  const format = (value: number | null) => difference ? percentage(value, true) : formatEstimate(value);
  const unit = difference ? " pp" : "";
  const users = numberValue(guard, "users");
  const conversions = numberValue(guard, "conversions");
  const guardrail = typeof guard.status === "string";
  const names: Record<string, string> = {
    metric_checkout_conversion: "Checkout conversion", metric_refund_rate: "Refunds",
    metric_support_contact_rate: "Support contacts"
  };
  const id = textValue(metric, "metric_id", textValue(guard, "code", "Effect"));
  return (
    <article className={styles.result} data-risk={textValue(guard, "status", "")}>
      <div className={styles.findingHeader}>
        <h3>{names[id] ?? id}</h3>
        {guardrail && <strong>{textValue(guard, "status")}</strong>}
      </div>
      {guardrail && users && conversions !== null ? (
        <>
          <strong>{percentage(conversions / users)}% of treatment · limit {percentage(numberValue(guard, "threshold"))}%</strong>
          <p>{conversions} of {users.toLocaleString("en-US")} users · absolute treatment rate</p>
        </>
      ) : null}
      {!guardrail && control !== null && treatment !== null && (
        <p>Control {percentage(control)}% · Treatment {percentage(treatment)}%</p>
      )}
      <div className={guardrail ? styles.estimateInterval : styles.estimateValue}>
        {format(numberValue(estimate, "point_estimate"))}{unit}
      </div>
      <p>
        {difference ? "Difference" : textValue(estimate, "effect_measure")} · {Number(uncertainty.level) * 100}% CI{" "}
        {format(numberValue(uncertainty, "lower"))} to {format(numberValue(uncertainty, "upper"))}{unit}
      </p>
    </article>
  );
}

function PortfolioCard({ run }: { run: PersistedRunSummary }) {
  return (
    <article className={styles.finding}>
      <div className={styles.findingHeader}>
        <div>
          <span className={styles.findingCode}>{run.kind}</span>
          <h2>
            <a href={runHref(run.run_id)} aria-label={run.run_id}>
              {run.run_id}
            </a>
          </h2>
        </div>
        <span className={styles.stateBadge} data-state={run.status}>
          {run.status}
        </span>
      </div>
      <dl className={styles.evidenceBlock}>
        <div>
          <dt>Protocol revision</dt>
          <dd><code>{run.protocol_revision_id}</code></dd>
        </div>
        <div>
          <dt>Lineage</dt>
          <dd>{run.verdicts.lineage ?? "not checked"}</dd>
        </div>
        <div>
          <dt>Bundle</dt>
          <dd><code>{run.bundle_id}</code></dd>
        </div>
      </dl>
    </article>
  );
}

function checkRationale(draft: string) {
  const text = trimDecisionRationale(draft);
  // Native maxlength counts UTF-16 units and can cut a paste short before validation.
  const length = Array.from(text).length;
  const error = length < 20
    ? "Enter at least 20 characters, excluding leading and trailing spaces."
    : length > 2000
      ? `Remove ${length - 2000} character${length === 2001 ? "" : "s"} to stay within the limit of 2,000.`
      : "";
  return { text, error };
}

function RationaleField({ value, onChange, disabled, error, override = false }: {
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  error: string;
  override?: boolean;
}) {
  const helpId = useId();
  const showError = !!value && !!error;
  return (
    <>
      <label>
        {override ? "Override rationale" : "Rationale"} (20–2,000 characters)
        <textarea
          required
          disabled={disabled}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={showError}
          aria-describedby={showError ? helpId : undefined}
          placeholder={override ? "Why this persisted finding is acceptable" : "Decision grounded in the persisted evidence"}
          rows={override ? 3 : 4}
        />
      </label>
      {showError && <p id={helpId} className={styles.rowHelp}>{error}</p>}
    </>
  );
}

function FindingCard({
  finding,
  busy,
  feedback,
  onRemediate,
  onOverride
}: {
  finding: DocumentRecord;
  busy: PendingAction;
  feedback?: SaveFeedback;
  onRemediate: () => void;
  onOverride: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const rationale = checkRationale(reason);
  const findingId = textValue(finding, "finding_id");
  const code = textValue(finding, "code", "UNKNOWN_FINDING");
  const state = textValue(finding, "state", "open");
  const evidence = asRecord(finding.evidence);
  const remediation = asRecord(finding.remediation);
  const override = asRecord(finding.override);
  const closed = state === "resolved" || state === "overridden";

  function submitOverride(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rationale.error) onOverride(rationale.text);
  }

  return (
    <article
      className={`${styles.finding} ${
        textValue(finding, "severity") === "error" ? styles.findingError : styles.findingWarning
      } ${closed ? styles.findingClosed : ""}`}
      aria-labelledby={`${findingId}-title`}
    >
      <div className={styles.findingHeader}>
        <div>
          <span className={styles.findingCode}>{code}</span>
          <h3 id={`${findingId}-title`}>{textValue(finding, "summary", code)}</h3>
        </div>
        <span className={styles.stateBadge} data-state={state}>{state.replace("_", " ")}</span>
      </div>

      {Object.keys(evidence).length > 0 ? (
        <dl className={styles.evidenceBlock}>
          <div>
            <dt>{textValue(evidence, "label", "Evidence")}</dt>
            <dd>{textValue(evidence, "value")}</dd>
          </div>
          <div>
            <dt>Reference</dt>
            <dd><code>{textValue(evidence, "json_pointer")}</code></dd>
          </div>
        </dl>
      ) : null}

      {Object.keys(remediation).length > 0 ? (
        <div className={styles.remediation}>
          <span>{textValue(remediation, "code", "Remediation")}</span>
          <p>{textValue(remediation, "guidance")}</p>
        </div>
      ) : null}

      {!closed ? (
        <button
          type="button"
          className={styles.primaryAction}
          disabled={!!busy || findingId === "n/a"}
          onClick={onRemediate}
        >
          Mark {code} remediated
        </button>
      ) : null}

      {finding.override_allowed === true && !closed ? (
        <form className={styles.overrideForm} onSubmit={submitOverride} onChange={feedback?.clearOnEdit}>
          <RationaleField override value={reason} onChange={setReason}
            disabled={busy === "saving"} error={rationale.error} />
          {feedback && <p className={styles.errorNotice} role="alert">{feedback.message}</p>}
          <button
            type="submit"
            className={styles.secondaryAction}
            disabled={!!busy || !!rationale.error}
          >
            Record formal override
          </button>
        </form>
      ) : null}

      {Object.keys(override).length > 0 ? (
        <p className={styles.overrideRecord}>
          Overridden by <strong>{textValue(override, "actor_ref")}</strong>: {textValue(override, "reason")}
        </p>
      ) : null}
    </article>
  );
}

export default function WorkbenchPage() {
  const [activeRunId, setActiveRunId] = useState<string | null>(routeRunId);
  // History can move more than once before React commits the next render.
  const locationRunId = useRef(activeRunId);
  // Back followed by Forward can reopen the same run with a new draft.
  const visit = useRef(0);
  const [portfolio, setPortfolio] = useState<PersistedRunPortfolio | null>(null);
  const [loadRevision, setLoadRevision] = useState(0);
  const [portfolioError, setPortfolioError] = useState("");
  const [view, setView] = useState<PersistedRunView | null>(null);
  const [busy, setBusy] = useState<PendingAction>("");
  const [failure, setFailure] = useState<{ error: Error; form?: ReviewForm } | null>(null);
  const [downloadErrors, setDownloadErrors] = useState<Partial<Record<DownloadKind, string>>>({});
  const [announcement, setAnnouncement] = useState("");
  const [decisionVerdict, setDecisionVerdict] = useState<PersistedDecisionRequest["verdict"] | "">("");
  const [decisionRationale, setDecisionRationale] = useState("");
  // Keep retries local to this visit, even if the reviewer edits and then restores the draft.
  const decisionKeys = useRef(new Map<string, string>());
  const rationale = checkRationale(decisionRationale);

  useEffect(() => {
    function restoreLocation() {
      const nextRunId = routeRunId();
      // Following the skip link also fires popstate, without leaving this run.
      if (nextRunId === locationRunId.current) return;
      locationRunId.current = nextRunId;
      visit.current += 1;
      setActiveRunId(nextRunId);
      setLoadRevision((revision) => revision + 1);
      setBusy("");
      setFailure(null);
      setDownloadErrors({});
      setPortfolioError("");
      decisionKeys.current.clear();
      setDecisionVerdict("");
      setDecisionRationale("");
      setAnnouncement("");
      setView(null);
    }
    window.addEventListener("popstate", restoreLocation);
    return () => {
      visit.current += 1;
      window.removeEventListener("popstate", restoreLocation);
    };
  }, []);

  useEffect(() => {
    if (activeRunId && view?.run_id === activeRunId) return;
    const controller = new AbortController();
    if (activeRunId) {
      loadRun(activeRunId, controller.signal)
        .then((loaded) => {
          if (controller.signal.aborted) return;
          setView(loaded);
          setPortfolio(null);
        })
        .catch((loadError: unknown) => {
          if (!controller.signal.aborted) {
            setFailure({ error: loadError instanceof Error ? loadError : new Error("Unable to load evidence run.") });
          }
        });
    } else {
      loadRunPortfolio(controller.signal)
        .then((loaded) => {
          if (!controller.signal.aborted) setPortfolio(loaded);
        })
        .catch((loadError: unknown) => {
          if (controller.signal.aborted) return;
          setPortfolioError(loadError instanceof ApiConnectionError
            ? "Check your connection to the server."
            : loadError instanceof Error && loadError.message || "Please try again.");
        });
    }
    return () => controller.abort();
  }, [activeRunId, view?.run_id, loadRevision]);

  const findings = useMemo(
    () => (view?.findings ?? []).map(asRecord).sort((left, right) => findingRank(left) - findingRank(right)),
    [view]
  );
  const estimates = useMemo(
    () => (view?.estimates ?? []).map(asRecord).sort((a, b) => estimateRank(a) - estimateRank(b)),
    [view]
  );

  function acceptChild(nextView: PersistedRunView, label: string) {
    window.history.pushState(null, "", runHref(nextView.run_id));
    locationRunId.current = nextView.run_id;
    if (window.scrollY > 0) window.scrollTo(0, 0);
    decisionKeys.current.clear();
    setDecisionVerdict("");
    setDecisionRationale("");
    setDownloadErrors({});
    setView(nextView);
    setActiveRunId(nextView.run_id);
    setAnnouncement(label);
  }

  function refreshPortfolio() {
    setPortfolioError("");
    setLoadRevision((revision) => revision + 1);
  }

  function retryRun() {
    setFailure(null);
    setLoadRevision((revision) => revision + 1);
  }

  function feedbackFor(form: ReviewForm): SaveFeedback | undefined {
    if (failure?.form !== form) return;
    const { error } = failure;
    return {
      message: error instanceof ApiConnectionError || error instanceof SyntaxError ? (
        <>
          Save not confirmed.{" "}
          {error instanceof ApiConnectionError ? "Check your connection." : "The server returned an unexpected response."}{" "}
          {form === "decision" && "Retry the same decision in this tab to avoid a duplicate. "}
          <a href="/runs" target="_blank" rel="noopener noreferrer">Check saved runs in a new tab</a>{" "}
          {form === "decision" ? "before changing the verdict or rationale." : "before submitting again."}
        </>
      ) : error.message,
      clearOnEdit: error instanceof ApiHttpError && error.status === 422 ? () => setFailure(null) : undefined
    };
  }

  async function perform(label: string, action: () => Promise<PersistedRunView>, form?: ReviewForm) {
    if (busy) return;
    const origin = visit.current;
    setBusy("saving");
    setFailure(null);
    try {
      const saved = await action();
      if (origin === visit.current) {
        acceptChild(saved, label);
      } else if (!routeRunId()) {
        // The list may have loaded before this write reached the server.
        refreshPortfolio();
      }
    } catch (actionError) {
      if (origin === visit.current) {
        setFailure({
          form,
          error: actionError instanceof Error ? actionError : new Error(`Unable to ${label.toLowerCase()}.`)
        });
      }
    } finally {
      if (origin === visit.current) setBusy("");
    }
  }

  async function handleDownload(kind: DownloadKind) {
    if (!view || busy) return;
    const origin = visit.current;
    setBusy(kind);
    setAnnouncement("");
    setDownloadErrors((errors) => ({ ...errors, [kind]: undefined }));
    try {
      const artifact = await (kind === "review" ? downloadRunReview : downloadRunBundle)(view.run_id);
      const objectUrl = URL.createObjectURL(artifact.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = artifact.filename;
      anchor.click();
      URL.revokeObjectURL(objectUrl);
      if (origin === visit.current) setAnnouncement(`${artifact.filename} downloaded.`);
    } catch (downloadError) {
      if (origin === visit.current) {
        const file = kind === "review" ? "review ZIP" : ".tmk bundle";
        const detail = downloadError instanceof ApiConnectionError
          ? "Check your connection and try again."
          : downloadError instanceof Error ? downloadError.message : "Try again.";
        setDownloadErrors((errors) => ({ ...errors, [kind]: `Could not download the ${file}. ${detail}` }));
      }
    } finally {
      if (origin === visit.current) setBusy("");
    }
  }

  async function handleDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !view || !decisionVerdict || rationale.error) return;
    const draft = JSON.stringify([view.run_id, decisionVerdict, rationale.text]);
    let key = decisionKeys.current.get(draft);
    if (!key) {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
      decisionKeys.current.set(draft, key);
    }
    await perform(
      "Human decision recorded",
      () => recordRunDecision(view.run_id, {
        verdict: decisionVerdict, rationale: rationale.text, idempotency_key: key
      }),
      "decision"
    );
  }

  if (!activeRunId) {
    return (
      <div className={styles.shell}>
        <section className={styles.masthead} aria-labelledby="run-portfolio-title">
          <div>
            <p className={styles.eyebrow}>Trialmark Workbench · persisted evidence</p>
            <h1 id="run-portfolio-title">Evidence runs</h1>
            <p>Run a fixed example, inspect an archive or reopen a saved analysis.</p>
          </div>
          <dl className={styles.statusGrid}>
            <div>
              <dt>Portfolio</dt>
              <dd>{portfolio
                ? `${portfolio.runs.length} persisted run${portfolio.runs.length === 1 ? "" : "s"}`
                : portfolioError ? "Unavailable" : "Loading…"}</dd>
            </div>
          </dl>
        </section>
        {portfolioError && (
          <div className={`${styles.errorNotice} ${styles.portfolioError}`}>
            <span role="alert">
              {portfolio ? "Could not refresh saved runs. Showing the last loaded list." : "Could not load saved runs."}
              {" "}{portfolioError}
            </span>
            <button className={styles.secondaryAction} type="button" onClick={refreshPortfolio}>
              Retry loading runs
            </button>
          </div>
        )}
        <div className={styles.workbenchGrid}>
          <ModelledRunForm
            busy={!!busy}
            runError={failure?.error}
            onClearError={() => setFailure(null)}
            onRun={(payload) => void perform("Modelled run saved", () => startModelledRun(payload))}
          />
          <InspectArchive />
        </div>
        <section className={styles.findingsColumn} aria-label="Persisted evidence portfolio">
          <div className={styles.findingList}>
            {(portfolio?.runs ?? []).map((run) => <PortfolioCard key={run.run_id} run={run} />)}
          </div>
        </section>
      </div>
    );
  }

  if (!view) {
    return (
      <section className={styles.loadingPanel} aria-busy={!failure}>
        <p className={styles.eyebrow}>Trialmark Workbench</p>
        <h1>{failure ? "Run unavailable" : "Opening persisted evidence…"}</h1>
        {failure ? <>
          <div className={`${styles.errorNotice} ${styles.portfolioError}`}>
            <span role="alert">{failure.error instanceof ApiConnectionError
              ? "Check your connection to the server."
              : failure.error.message || "Unable to load evidence run."}</span>
            {isTemporaryRefreshError(failure.error) && (
              <button className={styles.secondaryAction} type="button" onClick={retryRun}>
                Retry loading run
              </button>
            )}
          </div>
          <p><a href="/runs">← All evidence runs</a></p>
        </> : <div className={styles.loadingBar} aria-hidden="true" />}
      </section>
    );
  }

  const source = asRecord(view.sources[0]);
  const fingerprint = asRecord(source.fingerprint);
  const decision = asRecord(view.decisions[0]);
  const decidedBy = asRecord(decision.decided_by);
  const decisionState = textValue(decision, "state", "");
  const humanDecisionRecorded = decisionState === "approved" || decisionState === "rejected";
  const decisionFeedback = feedbackFor("decision");
  const modelled = view.fixed_modelled_example;
  const breaches = estimates.filter((item) => risk(item) === "breached").length;
  const warnings = estimates.filter((item) => risk(item) === "warning").length;
  const hasAnalysis = view.kind === "analysis" && estimates.length > 0;
  const parentRunId = textValue(asRecord(view.run), "parent_run_id", "none");
  const lineageVerdict = view.bundle.verdicts.lineage ?? "not checked";
  const stages = [
    { name: "Protocol", detail: "Frozen", state: "complete" },
    { name: "Run", detail: view.status, state: "complete" },
    { name: "Bundle", detail: `lineage ${lineageVerdict}`, state: lineageVerdict === "pass" ? "complete" : "current" },
    { name: "Decision", detail: !hasAnalysis ? "No analysis" : humanDecisionRecorded ? "Recorded" : "Awaiting owner", state: !hasAnalysis ? "locked" : humanDecisionRecorded ? "complete" : "current" }
  ];

  return (
    <div className={styles.shell}>
      <section className={styles.masthead} aria-labelledby="workbench-title">
        <div>
          <p className={styles.eyebrow}>Trialmark Workbench · persisted evidence</p>
          <h1 id="workbench-title">{protocolTitle(view)}</h1>
          {modelled && <p className={styles.designFacts}>{modelledDesign} · User-declared counts</p>}
          <p className={styles.protocolId}>{protocolId(view)} / {view.protocol_revision_id}</p>
          <p><a href="/runs">← All evidence runs</a></p>
        </div>
        <dl className={styles.statusGrid}>
          <div><dt>Run</dt><dd>{view.run_id}</dd></div>
          <div><dt>Kind</dt><dd>{view.kind}</dd></div>
          <div><dt>Parent</dt><dd>{parentRunId}</dd></div>
        </dl>
      </section>

      <ol className={styles.progressRail} aria-label="Evidence workflow progress">
        {stages.map((stage, index) => (
          <li key={stage.name} data-state={stage.state}>
            <span className={styles.stageNumber}>{index + 1}</span>
            <span><strong>{stage.name}</strong><small>{stage.detail}</small></span>
          </li>
        ))}
      </ol>

      <div className={styles.noticeRegion}>
        {failure && !failure.form && <p className={styles.errorNotice} role="alert">{failure.error.message}</p>}
        <p className={styles.srOnly} role="status" aria-live="polite">{announcement}</p>
      </div>

      <div className={styles.workbenchGrid}>
        <div className={styles.findingsColumn}>
          {hasAnalysis ? (
            <section className={styles.estimatePanel} aria-label="Effect estimates">
              <div className={styles.panelLabel}>Effect estimates</div>
              <h2>{estimates.length} estimate{estimates.length === 1 ? "" : "s"}</h2>
              {estimates.map((estimate, index) => (
                <Estimate key={textValue(estimate, "estimate_id", String(index))} estimate={estimate} />
              ))}
              <p className={styles.estimateInterval}>
                Reported aggregates cannot establish unique users, overlap between groups or missing events.
              </p>
            </section>
          ) : (
            <section className={styles.estimatePanel} aria-label="Preflight result">
              <h2>No estimates to replay</h2>
              <p>Preflight stopped before analysis. Check the findings and run again with corrected inputs.</p>
            </section>
          )}
          {findings.length > 0 && <>
          <div className={styles.sectionHeading}>
            <div>
              <p className={styles.kicker}>Persisted findings</p>
              <h2 id="preflight-findings-title">Reviewable evidence state</h2>
            </div>
          </div>
          <div className={styles.findingList}>
            {findings.map((finding) => {
              const findingId = textValue(finding, "finding_id");
              const overrideForm = `override:${findingId}` as const;
              return (
                <FindingCard
                  key={findingId}
                  finding={finding}
                  busy={busy}
                  feedback={feedbackFor(overrideForm)}
                  onRemediate={() => void perform("Finding remediation persisted", () =>
                    remediateRunFinding(view.run_id, findingId)
                  )}
                  onOverride={(reason) => void perform(
                    "Formal override persisted",
                    () => overrideRunFinding(view.run_id, findingId, { reason }),
                    overrideForm
                  )}
                />
              );
            })}
          </div>
          </>}
          <BundleChecks bundle={view.bundle} />
        </div>

        <aside className={styles.evidenceColumn} aria-label="Evidence provenance and actions">
          {hasAnalysis && <section className={styles.decisionPanel}>
            <div className={styles.panelLabel}>Human authority</div>
            <h2>{humanDecisionRecorded ? "Decision record" : "Record decision"}</h2>
            {humanDecisionRecorded ? (
              <div className={styles.decisionRecord}>
                <strong>{textValue(decision, "human_verdict", textValue(decision, "state"))}</strong>
                <p className={styles.recordedRationale}>{textValue(decision, "rationale")}</p>
                <small>Declared reviewer · <b>{textValue(decidedBy, "actor_ref")}</b></small>
                <p>{view.bundle.verdicts.signature === "not_present" ? "Unsigned. " : ""}
                  This review does not authenticate the reviewer.</p>
                {modelled && (
                  <div className={styles.reviewDownload}>
                    {downloadErrors.review && <div className={styles.errorNotice} role="alert">{downloadErrors.review}</div>}
                    <button type="button" className={styles.primaryAction} disabled={!!busy}
                      onClick={() => void handleDownload("review")}>
                      {busy === "review" ? "Packing…" : "Download review .zip"}
                    </button>
                    <small>Includes the report, analysis, decision and offline verification instructions.</small>
                  </div>
                )}
              </div>
            ) : (
              <form className={styles.decisionForm} onSubmit={handleDecision} onChange={decisionFeedback?.clearOnEdit}>
                {breaches + warnings > 0 && (
                  <div className={styles.guardrailNotice}>
                    <strong>{breaches} breached · {warnings} warning{warnings === 1 ? "" : "s"}</strong>
                    <span>Review the guardrails before choosing a verdict.</span>
                  </div>
                )}
                <label>
                  Verdict
                  <select
                    required
                    disabled={busy === "saving"}
                    value={decisionVerdict}
                    onChange={(event) => setDecisionVerdict(event.target.value as PersistedDecisionRequest["verdict"])}
                  >
                    <option value="" disabled>Choose a verdict</option>
                    <option value="ship">Ship</option>
                    <option value="hold">Hold</option>
                    <option value="stop">Stop</option>
                  </select>
                </label>
                <RationaleField value={decisionRationale} onChange={setDecisionRationale}
                  disabled={busy === "saving"} error={rationale.error} />
                {decisionFeedback && <p className={styles.errorNotice} role="alert">{decisionFeedback.message}</p>}
                <button
                  type="submit"
                  className={styles.primaryAction}
                  disabled={!!busy || !decisionVerdict || !!rationale.error}
                >
                  Record human decision
                </button>
              </form>
            )}
          </section>}
          <section className={styles.actionPanel}>
            <div className={styles.panelLabel}>Evidence download</div>
            <h2>Trialmark bundle</h2>
            {downloadErrors.bundle && <div className={styles.errorNotice} role="alert">{downloadErrors.bundle}</div>}
            <button type="button" className={styles.secondaryAction} disabled={!!busy}
              onClick={() => void handleDownload("bundle")}>
              {busy === "bundle" ? "Packing…" : "Download .tmk"}
            </button>
          </section>
          <section className={styles.sourcePanel}>
            <div className={styles.panelLabel}>Source evidence</div>
            <h2>{textValue(source, "source_snapshot_id", "Persisted source")}</h2>
            <dl className={styles.sourceFacts}>
              <div><dt>Kind</dt><dd>{textValue(source, "kind")}</dd></div>
              <div><dt>Fingerprint</dt><dd><code>{textValue(fingerprint, "value")}</code></dd></div>
              <div><dt>Captured</dt><dd>{textValue(source, "captured_at")}</dd></div>
            </dl>
          </section>
        </aside>
      </div>
    </div>
  );
}
