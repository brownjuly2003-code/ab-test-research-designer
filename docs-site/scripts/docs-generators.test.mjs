import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

test('generated API curl examples use bash line continuation', async () => {
  const markdown = await readFile(new URL('../../docs/API.md', import.meta.url), 'utf8');
  const examples = [...markdown.matchAll(/^```bash\r?\n(curl [\s\S]*?)\r?\n```$/gm)]
    .map(([, example]) => example.split(/\r?\n/))
    .filter((lines) => lines.length > 1);

  assert.ok(examples.length > 0, 'expected multiline bash examples');
  for (const lines of examples) {
    for (const line of lines.slice(0, -1)) {
      assert.match(line, /\\$/, `missing bash line continuation in ${line}`);
    }
  }
});

test('workspace examples save the backup and send it unchanged to validation before import', async () => {
  const markdown = await readFile(new URL('../../docs/API.md', import.meta.url), 'utf8');
  const examples = [...markdown.matchAll(/^```bash\r?\n(curl [\s\S]*?)\r?\n```$/gm)]
    .map(([, example]) => example)
    .filter((example) => example.includes('/api/v1/workspace/'));

  assert.deepEqual(examples.map((example) => example.match(/workspace\/(\w+)/)[1]), [
    'export', 'validate', 'import',
  ]);
  for (const example of examples) {
    assert.match(example, /--fail\b/);
  }
  assert.match(examples[0], /--output workspace-backup\.json\b/);
  for (const example of examples.slice(1)) {
    assert.match(example, /--data-binary @workspace-backup\.json\b/);
  }
});

test('the experiment catalog lists only public statistical functions', async (t) => {
  const generator = fileURLToPath(new URL('./gen-experiments.mjs', import.meta.url));
  const docsSite = dirname(dirname(generator));
  const project = await mkdtemp(join(docsSite, '.experiment-catalog-test-'));
  assert.equal(dirname(project), docsSite);
  t.after(() => rm(project, { recursive: true, force: true }));

  const scripts = join(project, 'docs-site', 'scripts');
  const stats = join(project, 'app', 'backend', 'app', 'stats');
  await mkdir(scripts, { recursive: true });
  await mkdir(stats, { recursive: true });
  await copyFile(generator, join(scripts, 'gen-experiments.mjs'));
  await writeFile(join(stats, 'example.py'), 'def public_test():\n    pass\n\ndef _private_helper():\n    pass\n');

  execFileSync(process.execPath, [join(scripts, 'gen-experiments.mjs')]);

  const catalogPath = join(project, 'docs-site', 'src', 'content', 'docs', 'architecture', 'experiments.mdx');
  const catalog = await readFile(catalogPath, 'utf8');
  const [, publicFunctions] = catalog.match(/^\| `example` \| ([^|]+) \|/m) ?? [];
  assert.equal(publicFunctions, '`public_test`');
});
