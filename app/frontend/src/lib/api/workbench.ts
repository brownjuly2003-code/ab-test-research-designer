import type {
  ModelledRunRequest,
  PersistedBundleView,
  PersistedDecisionRequest,
  PersistedOverrideRequest,
  PersistedRunPortfolio,
  PersistedRunView,
  VerifiedReview
} from "../generated/api-contract";
import { ApiConnectionError, apiBinaryJsonRequest, apiBlobRequest, apiJsonRequest } from "./client";

export type {
  ModelledRunRequest,
  PersistedBundleView,
  PersistedDecisionRequest,
  PersistedOverrideRequest,
  PersistedRunPortfolio,
  PersistedRunSummary,
  PersistedRunView,
  VerifiedReview
} from "../generated/api-contract";

function runPath(runId: string): string {
  return `/api/v2/runs/${encodeURIComponent(runId)}`;
}

export function startModelledRun(body: ModelledRunRequest): Promise<PersistedRunView> {
  return apiJsonRequest("/api/v2/runs", {
    method: "POST",
    body,
    errorFallback: "Unable to analyse the modelled counts."
  });
}

export function verifyRunBundle(file: File): Promise<PersistedBundleView> {
  return apiBinaryJsonRequest("/api/v2/runs:verify", {
    body: file,
    errorFallback: "Unable to verify this Trialmark archive."
  });
}

export function verifyRunReview(file: File): Promise<VerifiedReview> {
  return apiBinaryJsonRequest("/api/v2/runs:verify-review", {
    body: file,
    errorFallback: "Unable to verify this review ZIP."
  });
}

export function loadRunPortfolio(signal?: AbortSignal): Promise<PersistedRunPortfolio> {
  return apiJsonRequest("/api/v2/runs", {
    signal,
    errorFallback: "Unable to load persisted evidence runs."
  });
}

export function loadRun(runId: string, signal?: AbortSignal): Promise<PersistedRunView> {
  return apiJsonRequest(runPath(runId), {
    signal,
    errorFallback: "Unable to load the persisted evidence run."
  });
}

export function remediateRunFinding(
  runId: string,
  findingId: string
): Promise<PersistedRunView> {
  return apiJsonRequest(
    `${runPath(runId)}/findings/${encodeURIComponent(findingId)}:remediate`,
    {
      method: "POST",
      errorFallback: "Unable to persist the finding remediation."
    }
  );
}

export function overrideRunFinding(
  runId: string,
  findingId: string,
  body: PersistedOverrideRequest
): Promise<PersistedRunView> {
  return apiJsonRequest(
    `${runPath(runId)}/findings/${encodeURIComponent(findingId)}:override`,
    {
      method: "POST",
      body,
      errorFallback: "Unable to persist the formal override."
    }
  );
}

async function downloadArchive(runId: string, kind: "bundle" | "review") {
  const review = kind === "review";
  let file;
  try {
    file = await apiBlobRequest(`${runPath(runId)}:${kind}`, {
      errorFallback: review ? "Unable to prepare the linked review." : "Unable to download the persisted evidence bundle.",
      fallbackFilename: review ? `${runId}-review.zip` : `${runId}.tmk`
    });
  } catch (error) {
    if (error instanceof TypeError) throw new ApiConnectionError(error.message);
    throw error;
  }
  // Both writers produce nonempty ZIPs without comments, so the end record is 22 bytes.
  const type = review ? "application/zip" : "application/vnd.trialmark.bundle+zip";
  const { blob } = file;
  if (blob.type.split(";")[0].trim() !== type ||
      await blob.slice(0, 4).text() !== "PK\x03\x04" ||
      await blob.slice(-22, -18).text() !== "PK\x05\x06") {
    throw new SyntaxError("Invalid archive response. Try the download again.");
  }
  return file;
}

export function downloadRunBundle(runId: string): Promise<{ blob: Blob; filename: string }> {
  return downloadArchive(runId, "bundle");
}

export function downloadRunReview(runId: string): Promise<{ blob: Blob; filename: string }> {
  return downloadArchive(runId, "review");
}

export function trimDecisionRationale(draft: string): string {
  // The API trims Unicode White_Space, which differs from JS trim for U+0085 and U+FEFF.
  const space = /\p{White_Space}/u;
  let start = 0;
  let end = draft.length;
  while (start < end && space.test(draft[start])) start++;
  while (end > start && space.test(draft[end - 1])) end--;
  return draft.slice(start, end);
}

export async function recordRunDecision(
  runId: string,
  body: PersistedDecisionRequest
): Promise<PersistedRunView> {
  const saved = await apiJsonRequest<PersistedRunView>(`${runPath(runId)}/decisions`, {
    method: "POST",
    body,
    errorFallback: "Unable to record the persisted human decision."
  });
  // A parseable response can still be incomplete or describe another decision.
  // Check it before the page changes URL and discards the draft and retry key.
  const decision = saved?.decisions?.[0];
  if (typeof saved?.run_id !== "string" || !saved.run_id || saved.run_id === runId ||
      saved.run?.parent_run_id !== runId || saved.run.run_id !== saved.run_id ||
      saved.kind !== "analysis" || saved.status !== "succeeded" ||
      !saved.protocol || !saved.bundle?.bundle_id || !saved.bundle.verdicts ||
      !Array.isArray(saved.sources) || !Array.isArray(saved.findings) ||
      !Array.isArray(saved.estimates) || !saved.estimates.length ||
      !Array.isArray(saved.decisions) || saved.decisions.length !== 1 ||
      decision?.run_id !== saved.run_id || decision.human_verdict !== body.verdict ||
      decision.state !== (body.verdict === "ship" ? "approved" : "rejected") ||
      decision.rationale !== trimDecisionRationale(body.rationale)) {
    throw new SyntaxError("The response does not confirm the submitted decision.");
  }
  return saved;
}
