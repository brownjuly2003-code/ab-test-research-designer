import { afterEach, expect, it, vi } from "vitest";

import { exportAuditLogRequest, listAuditLogRequest } from "./system";

const entry = {
  id: 1,
  ts: "2026-12-23T11:15:00Z",
  action: "project.update",
  project_id: "p-1",
  project_name: "Checkout",
  actor: null
};

afterEach(() => { vi.restoreAllMocks(); });

it.each([
  { reason: "no response", body: null },
  { reason: "missing rows", body: { total: 0 } },
  { reason: "missing total", body: { entries: [] } },
  { reason: "empty page with a positive total", body: { entries: [], total: 2 } },
  { reason: "undercounted rows", body: { entries: [entry], total: 0 } },
  { reason: "non-integer total", body: { entries: [entry], total: 1.5 } },
  { reason: "duplicate IDs", body: { entries: [entry, entry], total: 2 } },
  { reason: "null row", body: { entries: [null], total: 1 } },
  { reason: "invalid timestamp", body: { entries: [{ ...entry, ts: {} }], total: 1 } },
  { reason: "unparseable timestamp", body: { entries: [{ ...entry, ts: "no date" }], total: 1 } },
  { reason: "invalid actor", body: { entries: [{ ...entry, actor: {} }], total: 1 } },
  { reason: "missing action", body: { entries: [{ ...entry, action: "" }], total: 1 } }
])("rejects an audit page with $reason", async ({ body }) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json(body));
  await expect(listAuditLogRequest()).rejects.toThrow(SyntaxError);
});

it.each([{ projectId: "another-project" }, { action: "project.create" }])(
  "rejects audit rows outside the requested filter %j", async filter => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json({ entries: [entry], total: 1 }));
    await expect(listAuditLogRequest(filter)).rejects.toThrow(SyntaxError);
  }
);

it("accepts empty and limited audit pages and keeps the total across filters", async () => {
  const empty = { entries: [], total: 0 };
  const page = { entries: [entry], total: 712 };
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(Response.json(empty))
    .mockResolvedValueOnce(Response.json(page));
  await expect(listAuditLogRequest()).resolves.toEqual(empty);
  await expect(listAuditLogRequest({ projectId: entry.project_id, action: entry.action })).resolves.toEqual(page);
  expect(fetch.mock.calls[1][0]).toContain("/api/v1/audit?project_id=p-1&action=project.update");
});

it.each([
  ["text/html", "<html>Sign in</html>"],
  ["application/json", "{}"],
  ["text/csv", "<html>Sign in</html>"],
  ["text/csv", "project_id,metric,value\np-1,conversion,25\n"],
  ["text/csv", ""]
])("rejects an invalid audit CSV returned with HTTP 200 (%s, %j)", async (type, body) => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(body, { headers: { "Content-Type": type } }));
  await expect(exportAuditLogRequest()).rejects.toThrow(SyntaxError);
});

it("preserves a CSV with a UTF-8 BOM, CRLF and quoted project names", async () => {
  const csv = "\ufeffts,action,project_id,project_name,actor,key_id,request_id,payload_diff,ip_address\r\n" +
    '2026-12-23T11:15:00Z,project.update,p-1,"Checkout, mobile",operator,,,,\r\n';
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(csv, { headers: { "Content-Type": "text/csv" } }));
  const { blob } = await exportAuditLogRequest({ projectId: "p-1" });
  expect(new Uint8Array(await blob.arrayBuffer())).toEqual(new TextEncoder().encode(csv));
});

it("accepts a header-only CSV when there are no audit events", async () => {
  const csv = "ts,action,project_id,project_name,actor,key_id,request_id,payload_diff,ip_address\n";
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(csv, {
    headers: { "Content-Type": "text/csv; charset=utf-8" }
  }));
  const { filename, blob } = await exportAuditLogRequest();
  expect(filename).toBe("audit-log.csv");
  expect(await blob.text()).toBe(csv);
});
