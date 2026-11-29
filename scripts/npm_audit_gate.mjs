// Dependency-free so the Node-only docs workflow can run the same audit policy.
// Usage, from the repository root: node scripts/npm_audit_gate.mjs docs-site
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const SCRIPT = fileURLToPath(import.meta.url);
const REPO = path.resolve(path.dirname(SCRIPT), '..');
const SEVERITIES = ['info', 'low', 'moderate', 'high', 'critical'];
const PACKAGE = /^(?:@[a-z0-9._-]+\/)?[a-z0-9][a-z0-9._-]*$/;
const GHSA = /^GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}$/;

function requireThat(condition, message) {
  if (!condition) throw new Error(message);
}

function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function json(text, label) {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`Unparseable ${label} JSON`);
  }
}

function date(value) {
  requireThat(typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value), 'Invalid policy date');
  const parsed = new Date(`${value}T00:00:00.000Z`);
  requireThat(Number.isFinite(parsed.valueOf()) && parsed.toISOString().slice(0, 10) === value, 'Invalid policy date');
  return value;
}

function version(value) {
  requireThat(typeof value === 'string', 'Invalid published version');
  const match = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$/.exec(value);
  requireThat(match, `Unparseable version: ${value}`);
  const core = match.slice(1, 4).map(BigInt);
  const pre = match[4]?.split('.') ?? [];
  requireThat(pre.every(part => !/^\d+$/.test(part) || /^(0|[1-9]\d*)$/.test(part)), `Unparseable version: ${value}`);
  return { core, pre };
}

function compare(a, b) {
  for (let i = 0; i < 3; i++) {
    if (a.core[i] !== b.core[i]) return a.core[i] < b.core[i] ? -1 : 1;
  }
  if (!a.pre.length || !b.pre.length) return Math.sign(b.pre.length) - Math.sign(a.pre.length);
  for (let i = 0; i < Math.max(a.pre.length, b.pre.length); i++) {
    if (a.pre[i] === b.pre[i]) continue;
    if (a.pre[i] === undefined) return -1;
    if (b.pre[i] === undefined) return 1;
    const an = /^\d+$/.test(a.pre[i]);
    const bn = /^\d+$/.test(b.pre[i]);
    if (an && bn) return BigInt(a.pre[i]) < BigInt(b.pre[i]) ? -1 : 1;
    if (an !== bn) return an ? -1 : 1;
    return a.pre[i] < b.pre[i] ? -1 : 1;
  }
  return 0;
}

function range(text) {
  // Audit comparator sets: full SemVer, < <= > >= =, AND, ||, *, and inclusive
  // hyphen ranges between two full versions (npm prints dependents that way).
  // Unsupported shorthand (including ^, ~ and partials) fails closed.
  // Compare ALL published versions, including prereleases, by SemVer precedence:
  // a prerelease inside the vulnerable interval is not evidence of a patch.
  requireThat(typeof text === 'string' && text.trim(), 'Unparseable advisory range');
  const sets = text.split('||').map(part => {
    const source = part.trim();
    if (source === '*') return [];
    requireThat(source, `Unparseable advisory range: ${text}`);
    const hyphen = /^(\S+)\s+-\s+(\S+)$/.exec(source);
    if (hyphen) {
      try {
        return [{ op: '>=', bound: version(hyphen[1]) }, { op: '<=', bound: version(hyphen[2]) }];
      } catch {
        throw new Error(`Unparseable or unsupported advisory range: ${text}`);
      }
    }
    return source.replace(/(<=|>=|<|>|=)\s+/g, '$1').split(/\s+/).map(token => {
      const match = /^(<=|>=|<|>|=)?(.+)$/.exec(token);
      try {
        return { op: match[1] ?? '=', bound: version(match[2]) };
      } catch {
        throw new Error(`Unparseable or unsupported advisory range: ${text}`);
      }
    });
  });
  return {
    universal: sets.some(set => set.length === 0),
    contains: candidate => sets.some(set => set.every(({ op, bound }) => {
      const order = compare(candidate, bound);
      return { '<': order < 0, '<=': order <= 0, '>': order > 0, '>=': order >= 0, '=': order === 0 }[op];
    })),
  };
}

function advisories(text) {
  const audit = json(text, 'audit');
  requireThat(object(audit) && !audit.error && audit.auditReportVersion === 2 && object(audit.vulnerabilities), 'Malformed audit report');
  const counts = audit.metadata?.vulnerabilities;
  requireThat(object(counts), 'Missing audit vulnerability counts');
  const nodes = audit.vulnerabilities;
  for (const level of [...SEVERITIES, 'total']) {
    const expected = level === 'total' ? Object.keys(nodes).length : Object.values(nodes).filter(node => node?.severity === level).length;
    requireThat(Number.isSafeInteger(counts[level]) && counts[level] === expected, `Inconsistent audit count: ${level}`);
  }
  const found = new Map();
  function visit(name, visiting = new Set()) {
    const node = nodes[name];
    requireThat(object(node) && node.name === name && PACKAGE.test(name) && SEVERITIES.includes(node.severity), `Malformed audit package: ${name}`);
    // Peer dependencies can form cycles. Each root must still reach a concrete
    // advisory; a back-edge by itself supplies no evidence of a vulnerability.
    if (visiting.has(name)) return -1;
    requireThat(Array.isArray(node.via) && node.via.length > 0, `Missing advisory sources: ${name}`);
    range(node.range);
    const next = new Set([...visiting, name]);
    let highest = -1;
    for (const via of node.via) {
      if (typeof via === 'string') {
        highest = Math.max(highest, visit(via, next));
        continue;
      }
      requireThat(object(via) && typeof via.name === 'string' && PACKAGE.test(via.name) && SEVERITIES.includes(via.severity), `Malformed advisory: ${name}`);
      const match = typeof via.url === 'string' && /^https:\/\/github\.com\/advisories\/(GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})$/.exec(via.url);
      requireThat(match, `Unparseable advisory ID: ${name}`);
      const item = { id: match[1], package: via.name, severity: via.severity, range: range(via.range), rangeText: via.range };
      found.set(`${item.id}:${item.package}:${item.rangeText}:${item.severity}`, item);
      highest = Math.max(highest, SEVERITIES.indexOf(item.severity));
    }
    return highest;
  }
  for (const name of Object.keys(nodes)) {
    const highest = visit(name);
    requireThat(highest >= SEVERITIES.indexOf(nodes[name].severity), `Unexplained audit severity: ${name}`);
  }
  return [...found.values()];
}

function exceptionsForRoot(exceptions, root) {
  requireThat(Array.isArray(exceptions), 'Malformed exceptions file');
  const seen = new Set();
  for (const entry of exceptions) {
    requireThat(object(entry) && typeof entry.advisory === 'string' && GHSA.test(entry.advisory) && typeof entry.package === 'string' && PACKAGE.test(entry.package), 'Malformed exception identity');
    requireThat(typeof entry.justification === 'string' && entry.justification.trim(), 'Missing exception justification');
    requireThat(Array.isArray(entry.roots) && entry.roots.length > 0 && entry.roots.every(root => typeof root === 'string' && /^[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+)*$/.test(root)), 'Invalid exception roots');
    requireThat(date(entry.decisionDate) <= date(entry.expires), 'Invalid exception date interval');
    for (const root of entry.roots) {
      const key = `${entry.advisory}:${entry.package}:${root}`;
      requireThat(!seen.has(key), `Duplicate exception: ${key}`);
      seen.add(key);
    }
  }
  return exceptions.filter(entry => entry.roots.includes(root));
}

export function evaluateAudit({ audit, exceptions, root, getVersions, today = new Date().toISOString().slice(0, 10) }) {
  date(today);
  const findings = advisories(audit);
  const applicable = exceptionsForRoot(exceptions, root);
  const messages = [];
  const failures = [];
  const versions = new Map();
  for (const entry of applicable) {
    const matches = findings.filter(item => item.id === entry.advisory && item.package === entry.package);
    if (today > entry.expires) failures.push(`Expired exception: ${entry.advisory} (${root}), expired ${entry.expires}; renewal requires an owner decision`);
    if (today < entry.decisionDate) failures.push(`Exception decision is in the future: ${entry.advisory}`);
    if (!matches.length) failures.push(`Stale exception: ${entry.advisory} no longer occurs in ${root}`);
    if (!matches.length || today > entry.expires || today < entry.decisionDate) continue;
    if (!versions.has(entry.package)) {
      const published = json(getVersions(entry.package), `npm view ${entry.package}`);
      requireThat(Array.isArray(published) && published.length > 0, `Malformed published versions: ${entry.package}`);
      versions.set(entry.package, published.map(text => ({ text, parsed: version(text) })));
    }
    // Multiple records for one GHSA can describe disjoint vulnerable intervals.
    const fixed = versions.get(entry.package).find(candidate => !matches.some(item => item.range.contains(candidate.parsed)));
    if (fixed) {
      failures.push(`Published ${entry.package}@${fixed.text} is outside ${entry.advisory}'s vulnerable range; remove the exception and update dependencies`);
    } else {
      messages.push(`Exception ${entry.advisory} (${entry.package}, ${root}) valid through ${entry.expires} UTC: ${entry.justification}`);
      if (matches.some(item => item.range.universal)) messages.push(`${entry.advisory}: vulnerable range covers every version; expiry governs until the advisory range changes`);
      else messages.push(`${entry.advisory}: npm view checked ${versions.get(entry.package).length} published versions; none outside the vulnerable range`);
    }
  }
  for (const item of findings) {
    const listed = applicable.some(entry => entry.advisory === item.id && entry.package === item.package);
    if (['high', 'critical'].includes(item.severity)) {
      if (!listed) failures.push(`Unlisted ${item.severity} advisory: ${item.id} (${item.package}, ${item.rangeText})`);
    } else {
      messages.push(`Reported ${item.severity}: ${item.id} (${item.package}); below high threshold`);
    }
  }
  return { ok: failures.length === 0, messages: [...messages, ...failures, `${root}: audit gate ${failures.length ? 'FAIL' : 'PASS'} (${findings.length} advisory records)`] };
}

function npm(args, cwd, audit = false) {
  // No root path enters the command string. Only fixed flags and a validated
  // package name reach cmd.exe, which Windows requires to launch npm.cmd.
  const flags = ['--offline=false', '--prefer-online', '--fetch-retries=0', '--fetch-timeout=30000'];
  const command = process.platform === 'win32' ? 'cmd.exe' : 'npm';
  const commandArgs = process.platform === 'win32' ? ['/d', '/s', '/c', ['npm', ...args, ...flags].join(' ')] : [...args, ...flags];
  const result = spawnSync(command, commandArgs, { cwd, encoding: 'utf8', windowsHide: true, timeout: 60000, maxBuffer: 16 * 1024 * 1024 });
  requireThat(!result.error && !result.signal && (result.status === 0 || (audit && result.status === 1)), `npm ${args[0]} failed: ${result.error?.message ?? result.stderr?.trim() ?? result.status}`);
  const parsed = json(result.stdout, `npm ${args[0]}`);
  requireThat(!parsed?.error, `npm ${args[0]} returned an error: ${parsed?.message ?? parsed?.error?.code ?? parsed?.error?.summary ?? 'unknown'}`);
  // npm exits 1 for vulnerability findings, but an empty exit-1 report is not success.
  if (audit && result.status === 1) requireThat(parsed?.metadata?.vulnerabilities?.total > 0, 'npm audit failed without vulnerability findings');
  return result.stdout;
}

export function main(args = process.argv.slice(2)) {
  try {
    requireThat(args.length === 1, 'Usage: node scripts/npm_audit_gate.mjs <npm-root>');
    const cwd = path.resolve(args[0]);
    const root = path.relative(REPO, cwd).split(path.sep).join('/');
    requireThat(root && root !== '..' && !root.startsWith('../') && !path.isAbsolute(root), 'npm root must be inside this repository');
    readFileSync(path.join(cwd, 'package-lock.json'), 'utf8');
    const exceptions = json(readFileSync(path.join(path.dirname(SCRIPT), 'npm_audit_exceptions.json'), 'utf8'), 'exceptions');
    const result = evaluateAudit({ audit: npm(['audit', '--json'], cwd, true), exceptions, root, getVersions: name => npm(['view', name, 'versions', '--json'], cwd) });
    for (const message of result.messages) console.log(message);
    return result.ok ? 0 : 1;
  } catch (error) {
    console.error(`Audit gate FAIL (closed): ${error.message}`);
    return 1;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === SCRIPT) process.exitCode = main();
