import { hash } from "node:crypto";
import type { Plugin } from "vite";

// Recharts inlines these Babel helpers in each of its ES modules. Keep each
// helper together with its private dependencies, including self-assignments.
const groups = [
  ["ownKeys", "_objectSpread", "_defineProperty", "_toPropertyKey", "_toPrimitive"],
  ["_slicedToArray", "_nonIterableRest", "_unsupportedIterableToArray", "_arrayLikeToArray", "_iterableToArrayLimit", "_arrayWithHoles"],
  ["_objectWithoutProperties", "_objectWithoutPropertiesLoose"],
  ["_extends"]
];

export function shareRechartsHelpers(): Plugin {
  const modules = new Map<string, string>();
  return {
    name: "share-recharts-helpers",
    apply: "build",
    resolveId(id) {
      if (modules.has(id)) return "\0" + id;
    },
    load(id) {
      if (id.startsWith("\0")) return modules.get(id.slice(1));
    },
    transform(code, id) {
      if (!id.includes("/node_modules/recharts/es6/") || !id.endsWith(".js")) return;
      const functions = new Map<string, { start: number; end: number }>();
      for (const node of this.parse(code).body) {
        if (node.type === "FunctionDeclaration" && node.id) functions.set(node.id.name, node);
      }

      const edits = [];
      for (const names of groups) {
        const first = functions.get(names[0]);
        const last = functions.get(names[names.length - 1]);
        if (!first || !last || !names.every(name => functions.has(name))) continue;
        const source = names.map(name => {
          const { start, end } = functions.get(name)!;
          return code.slice(start, end);
        }).join("\n");
        // Only lift contiguous declarations. Different implementations get
        // different module IDs, even if an upstream update keeps the names.
        if (code.slice(first.start, last.end) !== source) continue;
        const key = "virtual:recharts-" + hash("sha256", source);
        const bindings = "{ " + names.join(", ") + " }";
        modules.set(key, source + "\nexport " + bindings + ";");
        edits.push({ start: first.start, end: last.end, replacement: 'import ' + bindings + ' from "' + key + '";' });
      }
      if (!edits.length) return;
      for (const { start, end, replacement } of edits.sort((a, b) => b.start - a.start)) {
        code = code.slice(0, start) + replacement + code.slice(end);
      }
      return { code, map: null };
    }
  };
}
