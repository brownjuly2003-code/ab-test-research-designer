import { readdir, readFile, writeFile, mkdir } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { dirname, extname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = join(__dirname, '..', '..');
const ROUTES_DIR = join(PROJECT_ROOT, 'app', 'backend', 'app', 'routes');
const MAIN_FILE = join(PROJECT_ROOT, 'app', 'backend', 'app', 'main.py');
const FRONTEND_ROUTES_FILE = join(PROJECT_ROOT, 'app', 'backend', 'app', 'frontend_routes.py');
const OUT_FILE = join(__dirname, '..', 'src', 'content', 'docs', 'architecture', 'routes.mdx');

const METHOD_RE = /@(?:app|router)\.(get|post|put|patch|delete|head|options|api_route)\(\s*["']([^"']+)["']/gi;
const ARGUMENT_TOKEN_RE = /"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\r\n]*|[()[\]{}]|\bmethods\s*=\s*/g;

function apiRouteMethods(argumentsText) {
  let depth = 0;
  for (const match of argumentsText.matchAll(ARGUMENT_TOKEN_RE)) {
    const [token] = match;
    if (depth === 0 && token.startsWith('methods')) {
      const value = argumentsText.slice(match.index + token.length);
      if (!value.startsWith('[')) return [];

      // Consume each comment as a whole, including any closing brackets in it.
      for (const part of value.matchAll(/#[^\r\n]*|\]/g)) {
        if (part[0] !== ']') continue;
        const list = value.slice(1, part.index).replace(/#[^\r\n]*/g, '');
        const methods = list.trim().replace(/,$/, '').split(',')
          .map((item) => item.trim().match(/^(["'])([a-z][\w-]*)\1$/i)?.[2]);
        return methods.every(Boolean) ? methods : [];
      }
      return [];
    }
    if ('([{'.includes(token)) depth += 1;
    if (')]}'.includes(token)) depth -= 1;
    if (depth < 0) break;
  }
  return [];
}

async function listRoutesInFile(file) {
  const content = await readFile(file, 'utf8');
  const filePath = relative(PROJECT_ROOT, file).replace(/\\/g, '/');
  const found = new Map();
  for (const match of content.matchAll(METHOD_RE)) {
    const [decorator, name, path] = match;
    const methods = name.toLowerCase() === 'api_route'
      ? apiRouteMethods(content.slice(match.index + decorator.length))
      : [name];
    for (const value of methods) {
      const method = value.toUpperCase();
      found.set(`${method} ${path}`, { method, path, file: filePath });
    }
  }
  return [...found.values()];
}

function methodCell(method) {
  return `<span class="route-method route-method-${method.toLowerCase()}">${method}</span>`;
}

async function collectRouteFiles() {
  const files = [];
  for (const file of [MAIN_FILE, FRONTEND_ROUTES_FILE]) {
    if (existsSync(file)) files.push(file);
  }
  if (existsSync(ROUTES_DIR)) {
    const entries = await readdir(ROUTES_DIR, { withFileTypes: true });
    for (const entry of entries) {
      if (entry.isFile() && extname(entry.name).toLowerCase() === '.py') {
        files.push(join(ROUTES_DIR, entry.name));
      }
    }
  }
  return files;
}

async function main() {
  const all = [];
  for (const file of await collectRouteFiles()) {
    all.push(...(await listRoutesInFile(file)));
  }
  all.sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method));

  const byFile = new Map();
  for (const route of all) {
    if (!byFile.has(route.file)) byFile.set(route.file, []);
    byFile.get(route.file).push(route);
  }

  const fileRows = [...byFile.entries()]
    .map(([file, items]) => `| \`${file}\` | ${items.length} |`)
    .join('\n');
  const routeRows = all
    .map((route) => `| ${methodCell(route.method)} | \`${route.path}\` | \`${route.file}\` |`)
    .join('\n');

  const mdx = `---
title: API Routes Catalog
description: Auto-generated FastAPI route catalog for AB_TEST.
---

import { Aside, Card, CardGrid } from '@astrojs/starlight/components';

<CardGrid>
  <Card title="Total endpoints" icon="rocket">
    ${all.length}
  </Card>
  <Card title="Source files" icon="document">
    ${byFile.size}
  </Card>
</CardGrid>

## By File

| File | Endpoints |
| --- | ---: |
${fileRows || '| _no routes detected_ | 0 |'}

## All Routes

<div class="route-table">

| Method | Path | Source |
| --- | --- | --- |
${routeRows || '| _no routes detected_ | | |'}

</div>

<Aside type="tip" title="Source">
  Generated from <code>app/backend/app/main.py</code>, <code>app/backend/app/frontend_routes.py</code>, and <code>{"app/backend/app/routes/*.py"}</code> using regex on route decorators. The build does not import the FastAPI app.
</Aside>
`;

  await mkdir(dirname(OUT_FILE), { recursive: true });
  await writeFile(OUT_FILE, mdx, 'utf8');
  console.log(`[gen-routes] wrote ${all.length} routes from ${byFile.size} files`);
}

main().catch((err) => {
  console.error('[gen-routes] failed:', err);
  process.exit(1);
});
