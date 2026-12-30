import { build } from "vite";
import { expect, it } from "vitest";

it("shares the Recharts array helper across the production chart chunks", async ({ task }) => {
  // Vitest names files relative to its root. A nested Vite build otherwise uses the caller's working directory.
  const root = task.file.filepath.slice(0, -task.file.name.length);
  const result = await build({ root, logLevel: "error", build: { write: false } });
  if (Array.isArray(result) || !("output" in result)) throw new Error("Expected a single browser build");

  const charts = result.output.filter(
    chunk => chunk.type === "chunk" && chunk.moduleIds.some(id => id.includes("/recharts/es6/"))
  );
  expect(charts.length).toBeGreaterThan(0);
  const js = result.output.map(chunk => chunk.type === "chunk" ? chunk.code : "").join("\n");
  // The same Babel helper is inlined into dozens of Recharts modules before bundling.
  expect(js.match(/Invalid attempt to destructure non-iterable instance/g) ?? []).toHaveLength(1);
});
