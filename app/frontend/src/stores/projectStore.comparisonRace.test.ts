// @vitest-environment jsdom

import { beforeEach, expect, it, vi } from "vitest";

import {
  buildAnalysisResult,
  buildMultiProjectComparison,
  buildProjectComparison,
  buildProjectHistory
} from "../components/results/__tests__/resultsTestUtils";
import {
  compareMultipleProjectsRequest,
  compareProjectsRequest,
  requestDiagnostics,
  requestHealth,
  setApiSessionToken
} from "../lib/api";
import { useProjectStore } from "./projectStore";

vi.mock("../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/api")>(),
  compareProjectsRequest: vi.fn(),
  compareMultipleProjectsRequest: vi.fn(),
  requestDiagnostics: vi.fn(),
  requestHealth: vi.fn()
}));

const project = useProjectStore.getState;

function deferred<T>() {
  let resolve!: (result: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((complete, fail) => { resolve = complete; reject = fail; });
  return { promise, resolve, reject };
}

function startPairComparison() {
  const result = buildProjectComparison();
  const pending = deferred<typeof result>();
  vi.mocked(compareProjectsRequest).mockReturnValueOnce(pending.promise);
  const request = project().compareProject(result.candidate_project.id);
  return { request, result, ...pending, resolveResult: () => pending.resolve(result) };
}

function startMultiComparison() {
  const result = buildMultiProjectComparison();
  const pending = deferred<typeof result>();
  vi.mocked(compareMultipleProjectsRequest).mockReturnValueOnce(pending.promise);
  const request = project().compareProjects(result.projects.map((entry) => entry.id));
  return { request, result, ...pending, resolveResult: () => pending.resolve(result) };
}

beforeEach(() => {
  window.sessionStorage.clear();
  vi.resetAllMocks();
  useProjectStore.setState(useProjectStore.getInitialState(), true);
  useProjectStore.setState({ activeProjectId: "p-1", projectHistory: buildProjectHistory(buildAnalysisResult()) });
});

it("leaves a closed dashboard closed when a new dashboard response arrives", async () => {
  const displayed = startMultiComparison();
  displayed.resolve(displayed.result);
  expect(await displayed.request).toContain("Loaded comparison dashboard");

  const next = startMultiComparison();
  project().clearComparison();
  next.resolve(next.result);

  expect(await next.request).toBeNull();
  expect(project()).toMatchObject({ projectMultiComparison: null, loadingProjectComparison: false });
});

it("keeps a pending pair comparison when a cancelled multi comparison fails", async () => {
  const previous = startMultiComparison();
  expect(project().openHistoryRun("run-1")).toBe(true);
  const next = startPairComparison();
  expect(compareProjectsRequest).toHaveBeenCalledWith("p-1", "p-2", "run-1");

  previous.reject(new Error("Old comparison failed"));
  expect(await previous.request).toBeNull();
  expect(project()).toMatchObject({
    loadingProjectComparison: true,
    comparingProjectId: "p-2",
    projectComparisonError: ""
  });

  next.resolve(next.result);
  expect(await next.request).toContain("Loaded saved-project comparison");
  expect(project()).toMatchObject({ projectComparison: next.result, loadingProjectComparison: false });
});

it("preserves the selected dashboard when a previous pair comparison resolves last", async () => {
  const previous = startPairComparison();
  expect(project().openHistoryRun("run-1")).toBe(true);
  const next = startMultiComparison();
  next.resolve(next.result);
  expect(await next.request).toContain("Loaded comparison dashboard");

  previous.resolve(previous.result);
  expect(await previous.request).toBeNull();
  expect(project()).toMatchObject({ projectComparison: null, projectMultiComparison: next.result });
});

it("clears the pending comparison when returning from a historical run", async () => {
  expect(project().openHistoryRun("run-1")).toBe(true);
  const pending = startPairComparison();
  expect(project().clearHistoryRunSelection()).toBe(true);
  expect(project()).toMatchObject({ loadingProjectComparison: false, comparingProjectId: null });
  pending.resolve(pending.result);

  expect(await pending.request).toBeNull();
  expect(project()).toMatchObject({ projectComparison: null, loadingProjectComparison: false });
});

it("keeps the displayed snapshot comparison and a pending dashboard when leaving history", async () => {
  expect(project().openHistoryRun("run-1")).toBe(true);
  const displayed = startPairComparison();
  displayed.resolve(displayed.result);
  expect(await displayed.request).toContain("Loaded saved-project comparison");

  const pending = startMultiComparison();
  expect(project().clearHistoryRunSelection()).toBe(true);
  expect(project()).toMatchObject({ projectComparison: displayed.result, loadingProjectComparison: true });

  pending.resolve(pending.result);
  expect(await pending.request).toContain("Loaded comparison dashboard");
  expect(project()).toMatchObject({ projectMultiComparison: pending.result, loadingProjectComparison: false });
});

it.each([
  { kind: "pair", outcome: "success", start: startPairComparison, candidate: "p-2" },
  { kind: "pair", outcome: "failure", start: startPairComparison, candidate: "p-2" },
  { kind: "multi", outcome: "success", start: startMultiComparison, candidate: null },
  { kind: "multi", outcome: "failure", start: startMultiComparison, candidate: null }
])("ignores late $kind comparison $outcome after token replacement", async ({ start, outcome, candidate }) => {
  setApiSessionToken("previous-session");
  const displayed = start();
  displayed.resolveResult();
  expect(await displayed.request).toContain("Loaded");
  const { projectComparison, projectMultiComparison } = project();

  const pending = start();
  expect(project()).toMatchObject({ loadingProjectComparison: true, comparingProjectId: candidate });
  vi.mocked(requestHealth).mockRejectedValueOnce(new Error("Health unavailable"));
  vi.mocked(requestDiagnostics).mockRejectedValueOnce(new Error("Diagnostics unavailable"));
  project().updateApiTokenDraft("replacement-session");
  const changingToken = project().saveRuntimeApiToken();

  expect.soft(project()).toMatchObject({ loadingProjectComparison: false, comparingProjectId: null });
  expect.soft(project().projectComparison).toBe(projectComparison);
  expect.soft(project().projectMultiComparison).toBe(projectMultiComparison);
  await changingToken;

  if (outcome === "success") pending.resolveResult();
  else pending.reject(new Error("Previous session's comparison failed"));

  expect.soft(await pending.request).toBeNull();
  expect.soft(project().projectComparison).toBe(projectComparison);
  expect.soft(project().projectMultiComparison).toBe(projectMultiComparison);
  expect(project()).toMatchObject({
    projectComparisonError: "",
    loadingProjectComparison: false,
    comparingProjectId: null
  });
});
