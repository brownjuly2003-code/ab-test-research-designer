// @vitest-environment jsdom

import "vitest-axe/extend-expect";

import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import * as matchers from "vitest-axe/matchers";

vi.mock("../../lib/api/workbench", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api/workbench")>();
  return {
    ...actual,
    loadRunPortfolio: vi.fn(),
    loadRun: vi.fn(),
    remediateRunFinding: vi.fn(),
    overrideRunFinding: vi.fn(),
    downloadRunBundle: vi.fn(),
    recordRunDecision: vi.fn()
  };
});

import { ApiConnectionError, ApiHttpError } from "../../lib/api/client";
import {
  downloadRunBundle,
  loadRun,
  loadRunPortfolio,
  overrideRunFinding,
  recordRunDecision,
  type PersistedRunPortfolio,
  type PersistedRunView
} from "../../lib/api/workbench";
import {
  changeValue,
  click,
  findButton,
  flushEffects,
  mockBlobDownloadGlobals,
  renderIntoDocument
} from "../../test/dom";
import { ModelledRunForm } from "./ModelledRunForm";
import WorkbenchPage from "./WorkbenchPage";

expect.extend(matchers);

type AxeMatcher = { toHaveNoViolations: () => void };

const parentView: PersistedRunView = {
  run_id: "run_asos_d53f0e_terminal",
  protocol_revision_id: "sha256:protocol",
  kind: "analysis",
  status: "succeeded",
  started_at: "2026-08-22T00:00:00Z",
  completed_at: "2026-08-22T00:00:01Z",
  sealed_at: "2026-08-22T00:00:01Z",
  protocol: {
    protocol: {
      protocol_id: "asos-public-benchmark-d53f0e",
      title: "ASOS public benchmark d53f0e"
    }
  },
  run: { run_id: "run_asos_d53f0e_terminal" },
  sources: [
    {
      source_snapshot_id: "source_asos_d53f0e_terminal",
      kind: "duckdb_file",
      captured_at: "2026-08-22T00:00:00Z",
      fingerprint: { value: "sha256:source" }
    }
  ],
  metrics: [],
  findings: [],
  estimates: [
    {
      estimate_id: "estimate_asos_d53f0e_1",
      effect_measure: "mean_difference",
      point_estimate: 0.000802132,
      uncertainty: { level: "0.95", lower: -0.000024, upper: 0.001629 },
      lineage: { metric: { metric_id: "metric_asos_1" } }
    }
  ],
  decisions: [
    {
      decision_id: "decision_asos_d53f0e_proposed",
      human_verdict: "inconclusive",
      rationale: "Proposed for human review after independent ABX verification.",
      state: "proposed",
      decided_by: { actor_ref: "local-operator", role: "evidence_system" }
    }
  ],
  report_available: true,
  bundle: {
    bundle_id: "sha256:bundle-parent",
    verdicts: { integrity: "pass", lineage: "pass" }
  }
};

const childView: PersistedRunView = {
  ...parentView,
  run_id: "run_asos_d53f0e_decision",
  run: {
    run_id: "run_asos_d53f0e_decision",
    parent_run_id: parentView.run_id
  },
  decisions: [
    {
      decision_id: "decision-001",
      human_verdict: "ship",
      rationale: "The persisted evidence supports this benchmark decision.",
      state: "approved",
      decided_by: { actor_ref: "local-operator", role: "benchmark_reviewer" }
    }
  ],
  bundle: {
    bundle_id: "sha256:bundle-child",
    verdicts: { integrity: "pass", lineage: "pass" }
  }
};

const portfolio: PersistedRunPortfolio = {
  runs: [
    {
      run_id: parentView.run_id,
      protocol_revision_id: parentView.protocol_revision_id,
      kind: parentView.kind,
      status: parentView.status,
      started_at: parentView.started_at,
      completed_at: parentView.completed_at,
      sealed_at: parentView.sealed_at,
      bundle_id: parentView.bundle.bundle_id,
      verdicts: parentView.bundle.verdicts
    }
  ]
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((complete, fail) => { resolve = complete; reject = fail; });
  return { promise, resolve, reject };
}

async function restorePath(path: string) {
  await act(async () => {
    window.history.replaceState(null, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
}

describe("Persisted Trialmark Workbench", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockBlobDownloadGlobals("blob:persisted-bundle");
    vi.mocked(loadRunPortfolio).mockResolvedValue(portfolio);
    vi.mocked(loadRun).mockImplementation(async (runId) =>
      runId === childView.run_id ? childView : parentView
    );
    vi.mocked(downloadRunBundle).mockResolvedValue({
      blob: new Blob(["PK"], { type: "application/vnd.trialmark.bundle+zip" }),
      filename: `${parentView.run_id}.tmk`
    });
    vi.mocked(recordRunDecision).mockResolvedValue(childView);
  });

  afterEach(() => {
    window.history.replaceState(null, "", "/");
    vi.restoreAllMocks();
  });

  it("lists persisted runs at /runs", async () => {
    window.history.replaceState(null, "", "/runs");
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      expect(loadRunPortfolio).toHaveBeenCalledOnce();
      expect(rendered.container.textContent).toContain("Evidence runs");
      const picker = rendered.container.querySelector<HTMLInputElement>('input[type="file"]');
      expect(picker?.accept).toBe(".tmk,.zip");
      expect(rendered.container.textContent).toContain("review .zip");
      expect(rendered.container.textContent).toContain("1 persisted run");
      expect(rendered.container.textContent).not.toContain("1 persisted runs");
      expect(rendered.container.textContent).toContain(parentView.run_id);
    } finally {
      await rendered.unmount();
    }
  });

  it("retries only the failed run read without changing the history entry", async () => {
    const path = `/runs/${parentView.run_id}`;
    window.history.replaceState(null, "", path);
    const historyLength = window.history.length;
    const retry = deferred<PersistedRunView>();
    vi.mocked(loadRun)
      .mockRejectedValueOnce(new ApiConnectionError("Failed to fetch"))
      .mockReturnValueOnce(retry.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      expect(container.querySelector('[role="alert"]')?.textContent).toContain("Check your connection");
      await click(findButton(container, "Retry loading run"));
      expect(container.querySelector('[role="alert"]')).toBeNull();
      expect(container.querySelector('[aria-busy="true"]')).not.toBeNull();
      expect(vi.mocked(loadRun).mock.calls.map(([id]) => id)).toEqual([parentView.run_id, parentView.run_id]);
      await act(async () => retry.resolve(parentView));
      expect(container.textContent).toContain("ASOS public benchmark d53f0e");
      expect(window.location.pathname).toBe(path);
      expect(window.history.length).toBe(historyLength);
      expect(loadRunPortfolio).not.toHaveBeenCalled();
    } finally {
      await rendered.unmount();
    }
  });

  it("ignores a late retry after leaving the run and offers a way back for a missing run", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const retry = deferred<PersistedRunView>();
    vi.mocked(loadRun)
      .mockRejectedValueOnce(new ApiHttpError("Service unavailable", 503))
      .mockReturnValueOnce(retry.promise)
      .mockRejectedValueOnce(new ApiHttpError("Run not found", 404));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      await click(findButton(container, "Retry loading run"));
      await restorePath("/runs/missing");
      expect(vi.mocked(loadRun).mock.calls[1][1]?.aborted).toBe(true);
      await act(async () => retry.resolve(parentView));
      expect(container.querySelector('[role="alert"]')?.textContent).toBe("Run not found");
      expect(container.querySelector('a[href="/runs"]')?.textContent).toContain("All evidence runs");
      expect(container.textContent).not.toContain("Retry loading run");
      expect(container.textContent).not.toContain("ASOS public benchmark");
    } finally {
      await rendered.unmount();
    }
  });

  it("requires a declared user denominator before running a modelled CSV row", async () => {
    window.history.replaceState(null, "", "/runs");
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      const form = rendered.container.querySelector("form");
      expect(form?.textContent).toContain("14 days");
      expect(form?.textContent).toContain("50/50");
      const [example, unit] = Array.from(form!.querySelectorAll("select"));
      const submit = form!.querySelector("button")!;
      expect(unit.value).toBe("");
      expect(submit.disabled).toBe(true);
      for (const choice of ["orders", "revenue", "unknown"]) {
        await changeValue(unit, choice);
        expect(form?.textContent).toContain("unique assigned users");
        expect(submit.disabled).toBe(true);
      }
      await changeValue(unit, "assigned_users");
      expect(submit.disabled).toBe(false);
      expect(form?.querySelector("textarea")?.value).toBe("2000,240,2000,340");
      await changeValue(example, "synthetic-guardrails");
      expect(form?.querySelector("textarea")?.value).toBe("2000,240,2000,270,10,40,100,110");
    } finally {
      await rendered.unmount();
    }
  });

  it("checks the full CSV row length after trimming and keeps each example's draft", async () => {
    const submitted: string[] = [];
    const rendered = await renderIntoDocument(
      <ModelledRunForm busy={false} onRun={({ csv_row }) => submitted.push(csv_row)} />
    );
    try {
      const form = rendered.container.querySelector("form")!;
      const [example, unit] = Array.from(form.querySelectorAll("select"));
      const csv = form.querySelector("textarea")!;
      const run = findButton(form, "Run analysis");
      await changeValue(unit, "assigned_users");
      const prefix = "2000,240,2000,";
      const atLimit = prefix.padEnd(253) + "340";
      const overLimit = prefix.padEnd(254) + "340";
      await changeValue(csv, overLimit);
      expect(run.disabled).toBe(true);
      expect(csv.getAttribute("aria-invalid")).toBe("true");
      expect(form.querySelector('[role="alert"]')?.textContent).toContain("256");
      await act(async () => { form.requestSubmit(); });
      expect(submitted).toEqual([]);

      await changeValue(example, "synthetic-guardrails");
      expect(run.disabled).toBe(false);
      expect(form.querySelector('[role="alert"]')).toBeNull();
      await changeValue(example, "synthetic");
      expect(csv.value).toBe(overLimit);
      expect(run.disabled).toBe(true);
      await changeValue(csv, `  ${atLimit}\r\n`);
      expect(run.disabled).toBe(false);
      await click(run);
      expect(submitted).toEqual([atLimit]);
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps a missing protocol error separate from the CSV even when the user edits it", async () => {
    const failure = new ApiHttpError("Restore the original protocol.", 503);
    const clear = vi.fn();
    const submit = vi.fn();
    const rendered = await renderIntoDocument(
      <ModelledRunForm busy={false} runError={failure} onClearError={clear} onRun={submit} />
    );
    try {
      const csv = rendered.container.querySelector("textarea")!;
      await changeValue(csv, "2000,240,2000,341");
      expect(clear).not.toHaveBeenCalled();
      expect(submit).not.toHaveBeenCalled();
      expect(csv.getAttribute("aria-invalid")).toBe("false");
      expect(csv.getAttribute("aria-describedby")).toBe("row-order");
      expect(rendered.container.querySelector('[role="alert"]')?.textContent).toBe(failure.message);
    } finally {
      await rendered.unmount();
    }
  });

  it("offers a paired review after a modelled decision and labels the declared reviewer", async () => {
    window.history.replaceState(null, "", `/runs/${childView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...childView,
      fixed_modelled_example: true,
      protocol: { protocol: { protocol_id: "synthetic-guardrails" } },
      bundle: { ...childView.bundle, verdicts: { signature: "not_present" } }
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      expect(rendered.container.textContent).toContain("Download review .zip");
      expect(rendered.container.textContent).toContain("Unique assigned users · 14 days · 50/50 split");
      expect(rendered.container.textContent).toContain("Declared reviewer");
      expect(rendered.container.textContent).toContain("Unsigned");
    } finally {
      await rendered.unmount();
    }
  });

  it("presents treatment risks separately from formal findings before a decision", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const guardrail = (code: string, status: string, conversions: number, threshold: number) => ({
      extensions: { "trialmark.guardrail": { code, status, conversions, users: 2000, threshold } }
    });
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView,
      estimates: [
        guardrail("SUPPORT_CONTACT_HARM", "warning", 110, 0.05),
        { effect_measure: "risk_difference", point_estimate: 0.015,
          uncertainty: { level: "0.95", lower: -0.005692, upper: 0.035701 } },
        guardrail("REFUND_HARM", "breached", 40, 0.005)
      ]
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      const text = rendered.container.textContent;
      for (const value of ["+1.5 pp", "−0.57 to +3.57 pp", "2% of treatment", "limit 0.5%",
        "5.5% of treatment", "limit 5%", "breached", "warning"]) {
        expect(text).toContain(value);
      }
      expect(text).not.toContain("No persisted findings");
      expect(Array.from(rendered.container.querySelectorAll("[data-risk]"), (item) =>
        item.getAttribute("data-risk"))).toEqual(["", "breached", "warning"]);
      expect(rendered.container.querySelector("aside")?.textContent).toContain("1 breached · 1 warning");
    } finally {
      await rendered.unmount();
    }
  });

  it("uses the original group counts when the stored rates have already been rounded", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView,
      fixed_modelled_example: true,
      estimates: [{
        effect_measure: "risk_difference",
        point_estimate: 0.0249,
        extensions: {
          "trialmark.stats-kernel": {
            input_aggregates: {
              control: { conversions: 113, users: 1004 },
              treatment: { conversions: 138, users: 1004 }
            },
            arm_rates: { baseline: { rate: 11.255 / 100 }, comparison: { rate: 13.745 / 100 } }
          }
        }
      }]
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      expect(rendered.container.textContent).toContain("Control 11.25% · Treatment 13.75%");
    } finally {
      await rendered.unmount();
    }
  });

  it("matches review rounding on signed differences and retains legacy rates without counts", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView,
      estimates: [{
        effect_measure: "risk_difference",
        point_estimate: -0.03125,
        uncertainty: { level: "0.95", lower: -0.03375, upper: 0.00004 },
        extensions: {
          "trialmark.stats-kernel": {
            arm_rates: { baseline: { rate: 0.058 }, comparison: { rate: 0.02675 } }
          }
        }
      }]
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      const text = rendered.container.textContent;
      expect(text).toContain("−3.12 pp");
      expect(text).toContain("95% CI −3.38 to +0.004 pp");
      expect(text).toContain("Control 5.8% · Treatment 2.67%");
    } finally {
      await rendered.unmount();
    }
  });

  it("distinguishes a failed replay from intact files and unavailable checks", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView,
      bundle: {
        ...parentView.bundle,
        additional_checks: {
          statistical_replay: { status: "fail", findings: [{ code: "REPLAY_NUMERIC_MISMATCH" }] },
          method_applicability: { status: "not_applicable", reason: "unsupported_method" }
        },
        coverage: { statistical_replay: { checked: 1, in_scope: 1 } }
      }
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      const panel = rendered.container.querySelector('[aria-label="Verification details"]');
      expect(panel?.textContent).toContain("Statistical replay");
      expect(panel?.textContent).toContain("Failed");
      expect(panel?.textContent).toContain("1/1 checked");
      expect(panel?.textContent).toContain("REPLAY_NUMERIC_MISMATCH");
      expect(panel?.textContent).toContain("Not applicable");
      expect(panel?.textContent).toContain("Not checked");
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps a preflight without estimates out of the decision form", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView, kind: "preflight", estimates: [], decisions: [],
      findings: [{code: "ASSIGNMENT_SAMPLE_RATIO_MISMATCH", severity: "error", blocking: true}]
    });
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      expect(rendered.container.querySelector("select")).toBeNull();
      expect(rendered.container.textContent).toContain("No estimates to replay");
    } finally {
      await rendered.unmount();
    }
  });

  it.each(["decision", "override"])("checks the full trimmed %s rationale before submitting", async (action) => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    if (action === "override") {
      vi.mocked(loadRun).mockResolvedValueOnce({
        ...parentView, kind: "preflight", estimates: [], decisions: [],
        findings: [{ finding_id: "warning", code: "WARNING", override_allowed: true }]
      });
      vi.mocked(overrideRunFinding).mockResolvedValueOnce(childView);
    }
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      if (action === "decision") await changeValue(container.querySelector("select")!, "hold");
      const reason = container.querySelector("textarea")!;
      const submit = findButton(container, action === "decision" ? "Record human decision" : "Record formal override");
      const minimum = "📊".repeat(19) + "Я";
      const maximum = "📊".repeat(1999) + "Я";
      for (const invalid of ["📊".repeat(19), maximum + "!"]) {
        const draft = `  ${invalid}  `;
        await changeValue(reason, draft);
        expect(reason.value).toBe(draft);
        expect(submit.disabled).toBe(true);
        expect(reason.getAttribute("aria-invalid")).toBe("true");
        const description = document.getElementById(reason.getAttribute("aria-describedby")!);
        expect(description?.textContent).toMatch(invalid.endsWith("!") ? /2,000/ : /20/);
        await act(async () => reason.form!.requestSubmit());
        expect(recordRunDecision).not.toHaveBeenCalled();
        expect(overrideRunFinding).not.toHaveBeenCalled();
      }
      // The server trims U+0085 (next line) and counts U+FEFF as text.
      for (const valid of [minimum, "\uFEFF" + "📊".repeat(19), ` \u0085${maximum}\u0085\n`]) {
        await changeValue(reason, valid);
        expect(reason.getAttribute("aria-invalid")).not.toBe("true");
        expect(submit.disabled).toBe(false);
      }
      await click(submit);
      if (action === "decision") {
        expect(recordRunDecision).toHaveBeenCalledWith(parentView.run_id, {
          verdict: "hold", rationale: maximum, idempotency_key: expect.stringMatching(/^[a-f0-9]{32}$/)
        });
      } else {
        expect(overrideRunFinding).toHaveBeenCalledWith(parentView.run_id, "warning", { reason: maximum });
      }
    } finally {
      await rendered.unmount();
    }
  });

  it("locks the submitted decision until the save fails, then lets the reviewer correct it", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const saving = deferred<PersistedRunView>();
    vi.mocked(recordRunDecision).mockReturnValueOnce(saving.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      const verdict = container.querySelector("select")!;
      const reason = container.querySelector("textarea")!;
      const submit = findButton(container, "Record human decision");
      const draft = "Check the denominator before rollout.";
      await changeValue(verdict, "hold");
      await changeValue(reason, draft);
      await click(submit);
      expect(verdict.disabled).toBe(true);
      expect(reason.disabled).toBe(true);
      await act(async () => submit.form!.requestSubmit());
      expect(recordRunDecision).toHaveBeenCalledOnce();

      await act(async () => saving.reject(new ApiHttpError("Check the rationale", 422)));
      expect(container.querySelector('[role="alert"]')?.textContent).toBe("Check the rationale");
      expect(submit.form!.querySelector('[role="alert"]')?.textContent).toBe("Check the rationale");
      expect(container.querySelectorAll('[role="alert"]')).toHaveLength(1);
      expect(verdict.disabled).toBe(false);
      expect(reason.disabled).toBe(false);
      expect(verdict.value).toBe("hold");
      expect(reason.value).toBe(draft);
      const revised = "The persisted evidence supports this benchmark decision.";
      await changeValue(verdict, "ship");
      expect(container.querySelector('[role="alert"]')).toBeNull();
      await changeValue(reason, revised);
      await click(submit);
      expect(recordRunDecision).toHaveBeenLastCalledWith(parentView.run_id, {
        verdict: "ship", rationale: revised, idempotency_key: expect.stringMatching(/^[a-f0-9]{32}$/)
      });
      const calls = vi.mocked(recordRunDecision).mock.calls;
      expect(calls[1][1].idempotency_key).not.toBe(calls[0][1].idempotency_key);
      expect(container.textContent).toContain("Decision record");
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps a connection warning beside the decision when the reviewer edits the draft", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(recordRunDecision).mockRejectedValueOnce(new ApiConnectionError("Failed to fetch"));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      const submit = findButton(container, "Record human decision");
      const reason = container.querySelector("textarea")!;
      await changeValue(container.querySelector("select")!, "hold");
      await changeValue(reason, "Check the control group before rollout.");
      await click(submit);
      const warning = submit.form!.querySelector('[role="alert"]');
      expect(warning?.textContent).toContain("Check your connection");
      expect(warning?.textContent).toContain("Retry the same decision in this tab");
      await changeValue(reason, "Check both groups before rollout.");
      expect(submit.form!.querySelector('[role="alert"]')).toBe(warning);
      expect(recordRunDecision).toHaveBeenCalledOnce();
      expect(submit.disabled).toBe(false);
    } finally {
      await rendered.unmount();
    }
  });

  it("reuses the same submission key for an unchanged decision only during that visit", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const record = vi.mocked(recordRunDecision);
    record.mockRejectedValueOnce(new ApiConnectionError("Failed to fetch"))
      .mockRejectedValueOnce(new SyntaxError("Partial response"))
      .mockRejectedValueOnce(new ApiConnectionError("Failed to fetch"));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    const draft = "Check the assignment counts before rollout.";
    async function submit(verdict: string, text: string) {
      await changeValue(container.querySelector("select")!, verdict);
      await changeValue(container.querySelector("textarea")!, text);
      await click(findButton(container, "Record human decision"));
      const calls = record.mock.calls;
      return calls[calls.length - 1][1].idempotency_key;
    }
    try {
      const key = await submit("hold", draft);
      expect(key).toMatch(/^[a-f0-9]{32}$/);
      expect(await submit("hold", ` ${draft}  `)).toBe(key);
      expect(await submit("stop", draft)).not.toBe(key);
      expect(await submit("hold", draft)).toBe(key);
      expect(window.location.pathname).toBe(`/runs/${childView.run_id}`);
      await act(async () => {
        window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
        window.dispatchEvent(new PopStateEvent("popstate"));
      });
      expect(await submit("hold", draft)).not.toBe(key);
      expect(record).toHaveBeenCalledTimes(5);
    } finally {
      await rendered.unmount();
    }
  });

  it("clears a rejected override only when the matching form changes", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView,
      findings: ["first", "second"].map((finding_id) => ({ finding_id, code: "WARNING", override_allowed: true }))
    });
    vi.mocked(overrideRunFinding).mockRejectedValueOnce(new ApiHttpError("Review this exception", 422));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      const { container } = rendered;
      const [other, target, decision] = container.querySelectorAll("textarea");
      await changeValue(target, "This exception was reviewed before launch.");
      await click(findButton(target.form!, "Record formal override"));
      const alert = target.form!.querySelector('[role="alert"]');
      expect(alert?.textContent).toBe("Review this exception");
      expect(container.querySelectorAll('[role="alert"]')).toHaveLength(1);
      await changeValue(other, "A different exception needs review.");
      await changeValue(decision, "Wait for a review of both findings.");
      expect(target.form!.querySelector('[role="alert"]')).toBe(alert);
      await changeValue(target, "The corrected exception was reviewed before launch.");
      expect(container.querySelector('[role="alert"]')).toBeNull();
      expect(overrideRunFinding).toHaveBeenCalledOnce();
    } finally {
      await rendered.unmount();
    }
  });

  it("offers to check saved runs when the override response cannot be read", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView, kind: "preflight", estimates: [], decisions: [],
      findings: [{ finding_id: "warning", code: "WARNING", override_allowed: true }]
    });
    vi.mocked(overrideRunFinding).mockRejectedValueOnce(new SyntaxError("Unexpected end of JSON input"));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      const field = rendered.container.querySelector("textarea")!;
      const draft = "The reviewer confirmed the reason for this exception.";
      await changeValue(field, draft);
      await click(findButton(field.form!, "Record formal override"));
      const alert = field.form!.querySelector('[role="alert"]');
      expect(alert?.textContent).toContain("Save not confirmed");
      expect(alert?.textContent).not.toContain("JSON");
      expect(alert?.querySelector('a[href="/runs"]')?.getAttribute("target")).toBe("_blank");
      expect(field.value).toBe(draft);
      expect(overrideRunFinding).toHaveBeenCalledOnce();
    } finally {
      await rendered.unmount();
    }
  });

  it("locks an override rationale only during a save and keeps it after rejection", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(loadRun).mockResolvedValueOnce({
      ...parentView, kind: "preflight", estimates: [], decisions: [],
      findings: [{ finding_id: "warning", code: "WARNING", override_allowed: true }]
    });
    const saving = deferred<PersistedRunView>();
    vi.mocked(overrideRunFinding).mockReturnValueOnce(saving.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      const reason = container.querySelector("textarea")!;
      const submit = findButton(container, "Record formal override");
      const draft = "The reviewer has checked the original counts.";
      await changeValue(reason, draft);
      await click(submit);
      expect(reason.disabled).toBe(true);
      await act(async () => submit.form!.requestSubmit());
      expect(overrideRunFinding).toHaveBeenCalledOnce();
      await act(async () => saving.reject(new ApiHttpError("Override rejected", 422)));
      expect(reason.disabled).toBe(false);
      expect(reason.value).toBe(draft);
      expect(submit.disabled).toBe(false);
    } finally {
      await rendered.unmount();
    }
  });

  it("records a decision as an append-only child run", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      expect(rendered.container.textContent).toContain("ASOS public benchmark d53f0e");
      expect(rendered.container.textContent).toContain("1 estimate");
      expect(rendered.container.textContent).not.toContain("1 estimates");
      expect(rendered.container.textContent).toContain("lineage pass");

      const decisionStage = Array.from(
        rendered.container.querySelectorAll('[aria-label="Evidence workflow progress"] li')
      ).find((item) => item.querySelector("strong")?.textContent === "Decision");
      expect(decisionStage?.getAttribute("data-state")).toBe("current");
      expect(decisionStage?.textContent).toContain("Awaiting owner");

      const decisionPanel = Array.from(rendered.container.querySelectorAll("section")).find((section) =>
        section.textContent?.includes("Human authority")
      );
      expect(decisionPanel?.querySelector("h2")?.textContent).toBe("Record decision");
      const verdict = Array.from(rendered.container.querySelectorAll("label")).find((label) =>
        label.textContent?.includes("Verdict")
      )?.querySelector("select");
      expect(verdict).toBeInstanceOf(HTMLSelectElement);
      expect(verdict?.value).toBe("");
      expect(findButton(rendered.container, "Record human decision")).toBeInstanceOf(HTMLButtonElement);

      await click(findButton(rendered.container, "Download .tmk"));
      await flushEffects();
      expect(downloadRunBundle).toHaveBeenCalledWith(parentView.run_id);

      const rationale = rendered.container.querySelector(
        'textarea[placeholder="Decision grounded in the persisted evidence"]'
      );
      expect(rationale).toBeInstanceOf(HTMLTextAreaElement);
      await changeValue(
        rationale as HTMLTextAreaElement,
        "The persisted evidence supports this benchmark decision."
      );
      expect(findButton(rendered.container, "Record human decision").disabled).toBe(true);
      await changeValue(verdict as HTMLSelectElement, "ship");
      await click(findButton(rendered.container, "Record human decision"));
      await flushEffects();

      expect(recordRunDecision).toHaveBeenCalledWith(parentView.run_id, {
        verdict: "ship",
        rationale: "The persisted evidence supports this benchmark decision.",
        idempotency_key: expect.stringMatching(/^[a-f0-9]{32}$/)
      });
      expect(window.location.pathname).toBe(`/runs/${childView.run_id}`);
      expect(rendered.container.textContent).toContain("Decision record");
      expect(rendered.container.textContent).toContain("local-operator");
      await act(async () => {
        window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
        window.dispatchEvent(new PopStateEvent("popstate"));
      });
      await flushEffects();
      expect(rendered.container.textContent).toContain("Record human decision");
      expect(rendered.container.querySelector("select")?.value).toBe("");
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps a pending decision on the same visit when navigating to the main content", async () => {
    const path = `/runs/${parentView.run_id}`;
    window.history.replaceState(null, "", path);
    const saving = deferred<PersistedRunView>();
    vi.mocked(recordRunDecision).mockReturnValueOnce(saving.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      await changeValue(container.querySelector("select")!, "ship");
      await changeValue(container.querySelector("textarea")!, "The persisted evidence supports this benchmark decision.");
      await click(findButton(container, "Record human decision"));
      await restorePath(path + "#main-content");
      expect(loadRun).toHaveBeenCalledOnce();
      expect(container.querySelector("textarea")?.disabled).toBe(true);
      await act(async () => saving.resolve(childView));
      expect(window.location.pathname).toBe(`/runs/${childView.run_id}`);
      expect(container.textContent).toContain("Decision record");
      expect(recordRunDecision).toHaveBeenCalledOnce();
      await restorePath(path + "#main-content");
      expect(container.querySelector("select")?.value).toBe("");
      expect(loadRun).toHaveBeenCalledTimes(2);
    } finally {
      await rendered.unmount();
    }
  });

  it("starts a fresh read after leaving and returning before the first read completes", async () => {
    const path = `/runs/${parentView.run_id}`;
    window.history.replaceState(null, "", path);
    const initial = deferred<PersistedRunView>();
    vi.mocked(loadRun).mockReturnValueOnce(initial.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await act(async () => {
        for (const target of ["/runs", path]) {
          window.history.replaceState(null, "", target);
          window.dispatchEvent(new PopStateEvent("popstate"));
        }
      });
      expect(vi.mocked(loadRun).mock.calls[0][1]?.aborted).toBe(true);
      expect(loadRun).toHaveBeenCalledTimes(2);
      await act(async () => initial.reject(new Error("Previous read failed")));
      expect(rendered.container.textContent).toContain("ASOS public benchmark d53f0e");
      expect(rendered.container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await rendered.unmount();
    }
  });

  it("ignores a read failure that arrives as history switches to a different run", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const initial = deferred<PersistedRunView>();
    vi.mocked(loadRun).mockReturnValueOnce(initial.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await act(async () => {
        window.history.replaceState(null, "", `/runs/${childView.run_id}`);
        window.dispatchEvent(new PopStateEvent("popstate"));
        initial.reject(new ApiConnectionError("Previous read failed"));
      });
      expect(rendered.container.textContent).toContain("Decision record");
      expect(rendered.container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await rendered.unmount();
    }
  });

  it.each(["success", "failure"])("keeps a new draft and download after a late decision %s", async (outcome) => {
    const path = `/runs/${parentView.run_id}`;
    window.history.replaceState(null, "", path);
    const saving = deferred<PersistedRunView>();
    vi.mocked(recordRunDecision).mockReturnValueOnce(saving.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      await changeValue(container.querySelector("select")!, "hold");
      await changeValue(container.querySelector("textarea")!, "Check the denominator before rollout.");
      await click(findButton(container, "Record human decision"));
      expect(recordRunDecision).toHaveBeenCalledOnce();

      await restorePath("/runs");
      await restorePath(path);
      const draft = "Review the new conversion counts.";
      await changeValue(container.querySelector("textarea")!, draft);
      const downloading = deferred<Awaited<ReturnType<typeof downloadRunBundle>>>();
      vi.mocked(downloadRunBundle).mockReturnValue(downloading.promise);
      await click(findButton(container, "Download .tmk"));
      await act(async () => {
        if (outcome === "success") saving.resolve(childView);
        else saving.reject(new Error("Previous decision failed"));
      });
      expect(window.location.pathname).toBe(path);
      expect(container.querySelector("textarea")?.value).toBe(draft);
      expect(container.querySelector('[role="alert"]')).toBeNull();
      expect(findButton(container, "Packing…").disabled).toBe(true);
      expect(container.querySelector("select")?.disabled).toBe(false);
      expect(container.querySelector("textarea")?.disabled).toBe(false);
      await act(async () => downloading.resolve({ blob: new Blob(), filename: "current.tmk" }));
      expect(container.textContent).toContain("current.tmk downloaded.");
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps the last portfolio and draft when a refresh after a late save fails", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const saving = deferred<PersistedRunView>();
    vi.mocked(recordRunDecision).mockReturnValueOnce(saving.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      await changeValue(container.querySelector("select")!, "hold");
      await changeValue(container.querySelector("textarea")!, "Check the denominator before rollout.");
      await click(findButton(container, "Record human decision"));
      await restorePath("/runs");
      const csv = container.querySelector("textarea")!;
      await changeValue(csv, "1004,113,1004,138");
      vi.mocked(loadRunPortfolio).mockRejectedValueOnce(new Error("Store unavailable."));
      await act(async () => saving.resolve(childView));
      const alert = container.querySelector('[role="alert"]');
      expect(alert?.textContent).toContain("Showing the last loaded list");
      expect(alert?.textContent).toContain("Store unavailable.");
      expect(container.textContent).toContain(parentView.run_id);

      const refreshed = deferred<PersistedRunPortfolio>();
      vi.mocked(loadRunPortfolio).mockReturnValueOnce(refreshed.promise);
      await click(findButton(container, "Retry loading runs"));
      expect(container.textContent).not.toContain("Retry loading runs");
      expect(container.textContent).toContain(parentView.run_id);
      await act(async () => refreshed.resolve({
        runs: [...portfolio.runs, { ...portfolio.runs[0], run_id: childView.run_id }]
      }));
      expect(loadRunPortfolio).toHaveBeenCalledTimes(3);
      expect(recordRunDecision).toHaveBeenCalledOnce();
      expect(container.querySelector('[role="alert"]')).toBeNull();
      expect(container.textContent).toContain(childView.run_id);
      expect(container.querySelector("textarea")?.value).toBe("1004,113,1004,138");
    } finally {
      await rendered.unmount();
    }
  });

  it("keeps a save warning through a failed download and clears the file error on a new run", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    vi.mocked(recordRunDecision).mockRejectedValueOnce(new ApiConnectionError("Failed to fetch"));
    vi.mocked(downloadRunBundle).mockRejectedValueOnce(new ApiHttpError("Bundle unavailable", 409));
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      const submit = findButton(container, "Record human decision");
      await changeValue(container.querySelector("select")!, "hold");
      await changeValue(container.querySelector("textarea")!, "Verify the assignment counts with the analyst.");
      await click(submit);
      await click(findButton(container, "Download .tmk"));
      expect(submit.form!.querySelector('[role="alert"]')?.textContent).toContain("Save not confirmed");
      expect(container.textContent).toContain("Bundle unavailable");
      expect(recordRunDecision).toHaveBeenCalledOnce();
      expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
      await restorePath(`/runs/${childView.run_id}`);
      expect(container.textContent).toContain("Decision record");
      expect(container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await rendered.unmount();
    }
  });

  it("removes a stale download announcement and clears the error when saving a child", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    const { container } = rendered;
    try {
      const download = findButton(container, "Download .tmk");
      await click(download);
      expect(container.textContent).toContain(".tmk downloaded.");
      vi.mocked(downloadRunBundle).mockRejectedValueOnce(new SyntaxError("Invalid archive response"));
      await click(download);
      expect(container.textContent).not.toContain(".tmk downloaded.");
      expect(container.querySelector('[role="alert"]')?.textContent).toContain("Invalid archive response");
      expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledOnce();
      await changeValue(container.querySelector("select")!, "hold");
      await changeValue(container.querySelector("textarea")!, "Wait for the scheduled follow-up analysis.");
      await click(findButton(container, "Record human decision"));
      expect(container.textContent).toContain("Decision record");
      expect(container.querySelector('[role="alert"]')).toBeNull();
    } finally {
      await rendered.unmount();
    }
  });

  it("finishes a requested download without announcing it on a different run", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const pending = deferred<Awaited<ReturnType<typeof downloadRunBundle>>>();
    vi.mocked(downloadRunBundle).mockReturnValue(pending.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await click(findButton(rendered.container, "Download .tmk"));
      await restorePath(`/runs/${childView.run_id}`);
      await act(async () => pending.resolve({ blob: new Blob(), filename: "parent.tmk" }));
      expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledOnce();
      expect(rendered.container.textContent).toContain("Decision record");
      expect(rendered.container.textContent).not.toContain("parent.tmk downloaded.");
    } finally {
      await rendered.unmount();
    }
  });

  it("ignores an obsolete portfolio response instead of clearing the opened run", async () => {
    window.history.replaceState(null, "", "/runs");
    const pending = deferred<PersistedRunPortfolio>();
    vi.mocked(loadRunPortfolio).mockReturnValueOnce(pending.promise);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await restorePath(`/runs/${childView.run_id}`);
      expect(rendered.container.textContent).toContain("Decision record");
      await act(async () => pending.resolve(portfolio));
      expect(loadRun).toHaveBeenCalledOnce();
      expect(rendered.container.textContent).toContain("Decision record");
    } finally {
      await rendered.unmount();
    }
  });

  it("has no serious or critical accessibility violations", async () => {
    window.history.replaceState(null, "", `/runs/${parentView.run_id}`);
    const rendered = await renderIntoDocument(<WorkbenchPage />);
    try {
      await flushEffects();
      const results = await axe(rendered.container);
      (expect({
        ...results,
        violations: results.violations.filter(
          (violation) => violation.impact === "serious" || violation.impact === "critical"
        )
      }) as unknown as AxeMatcher).toHaveNoViolations();
    } finally {
      await rendered.unmount();
    }
  });
});
