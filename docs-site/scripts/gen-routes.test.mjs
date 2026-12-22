import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

test('the route catalog lists distinct methods from FastAPI decorators in path order', async (t) => {
  const generator = fileURLToPath(new URL('./gen-routes.mjs', import.meta.url));
  const docsSite = dirname(dirname(generator));
  const project = await mkdtemp(join(docsSite, '.route-catalog-test-'));
  assert.equal(dirname(project), docsSite);
  t.after(() => rm(project, { recursive: true, force: true }));

  const scripts = join(project, 'docs-site', 'scripts');
  const backend = join(project, 'app', 'backend', 'app');
  const routes = join(backend, 'routes');
  await mkdir(scripts, { recursive: true });
  await mkdir(routes, { recursive: true });
  await copyFile(generator, join(scripts, 'gen-routes.mjs'));
  await writeFile(join(backend, 'frontend_routes.py'), `
@app.api_route('/{full_path:path}', methods=['GET', 'HEAD'], include_in_schema=False)
async def frontend_asset():
    pass

@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def frontend_index():
    pass
`);
  await writeFile(join(routes, 'example.py'), `
@router.put("/api/example")
@router.api_route(
    '/api/example',
    tags=['examples'],
    dependencies=[Dependency(methods=['HEAD'])],
    methods=[
        "PUT",  # Skip closing bracket ] in the comment.
        'POST',
        'POST',
    ],
)
async def example():
    pass

@router.api_route('/api/dynamic', methods=METHODS)
@router.api_route('/api/description', description="methods=['HEAD']")
@router.post('/api/simple', description="methods=['HEAD']")
async def simple():
    pass

@router.api_route('/api/unfinished', methods=['DELETE',  # ] belongs to the comment
`);

  execFileSync(process.execPath, [join(scripts, 'gen-routes.mjs')], { timeout: 10_000 });

  const catalogPath = join(project, 'docs-site', 'src', 'content', 'docs', 'architecture', 'routes.mdx');
  const catalog = await readFile(catalogPath, 'utf8');
  const rows = [...catalog.matchAll(/^\| <span class="route-method route-method-\w+">(\w+)<\/span> \| `([^`]+)` \| `([^`]+)` \|$/gm)]
    .map(([, method, path, file]) => [method, path, file]);
  assert.deepEqual(rows, [
    ['GET', '/', 'app/backend/app/frontend_routes.py'],
    ['HEAD', '/', 'app/backend/app/frontend_routes.py'],
    ['GET', '/{full_path:path}', 'app/backend/app/frontend_routes.py'],
    ['HEAD', '/{full_path:path}', 'app/backend/app/frontend_routes.py'],
    ['POST', '/api/example', 'app/backend/app/routes/example.py'],
    ['PUT', '/api/example', 'app/backend/app/routes/example.py'],
    ['POST', '/api/simple', 'app/backend/app/routes/example.py'],
  ]);
});
