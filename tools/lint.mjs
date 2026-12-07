// lint.mjs — dependency-free checks, run by `npm run lint` and CI.
//
// 1. Every .js / .mjs file parses (node --check).
// 2. manifest.json is valid JSON and every file it points to exists.
// 3. Every shell script parses (bash -n).
// 4. No secrets or audio files are tracked by git.
// 5. Vendored files match the SHA-256 listed in extension/vendor/README.md
//    (they are third-party builds, so they're verified instead of parsed).

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';

const ROOT = new URL('..', import.meta.url).pathname;
const SKIP = new Set(['node_modules', '.git', '.kokoro-fastapi', '.run', '.lite', '.gpu', '.venv', '.pytest_cache', '__pycache__']);
let failures = 0;
const fail = (msg) => { console.error(`✘ ${msg}`); failures++; };

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    if (SKIP.has(name)) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path, out);
    else out.push(path);
  }
  return out;
}
const files = walk(ROOT);

const VENDOR = join(ROOT, 'extension', 'vendor');
const isVendored = (f) => f.startsWith(VENDOR);

// 1. JavaScript syntax (our own code)
// ES modules (offscreen page, engines) are checked as modules via a temp .mjs copy.
const tmp = mkdtempSync(join(tmpdir(), 'kokoro-lint-'));
const isModule = (src) => /^\s*(import|export)\s/m.test(src);
for (const f of files.filter((f) => /\.(m?js)$/.test(f) && !isVendored(f))) {
  let target = f;
  if (f.endsWith('.js') && isModule(readFileSync(f, 'utf8'))) {
    target = join(tmp, 'check.mjs');
    writeFileSync(target, readFileSync(f));
  }
  try { execFileSync(process.execPath, ['--check', target], { stdio: 'pipe' }); }
  catch (e) { fail(`${relative(ROOT, f)}: ${e.stderr.toString().split('\n').slice(0, 4).join(' ')}`); }
}

rmSync(tmp, { recursive: true, force: true });

// 2. Manifest references
const extDir = join(ROOT, 'extension');
let manifest;
try { manifest = JSON.parse(readFileSync(join(extDir, 'manifest.json'), 'utf8')); }
catch (e) { fail(`manifest.json: ${e.message}`); }
if (manifest) {
  const refs = [
    manifest.background?.service_worker,
    manifest.action?.default_popup,
    ...Object.values(manifest.icons || {}),
    ...Object.values(manifest.action?.default_icon || {}),
    ...(manifest.content_scripts || []).flatMap((c) => [...(c.js || []), ...(c.css || [])]),
    'offscreen.html',
  ].filter(Boolean);
  for (const ref of refs) if (!existsSync(join(extDir, ref))) fail(`manifest.json points to missing file: ${ref}`);
}

// 3. Shell scripts
for (const f of files.filter((f) => f.endsWith('.sh'))) {
  try { execFileSync('bash', ['-n', f], { stdio: 'pipe' }); }
  catch (e) { fail(`${relative(ROOT, f)}: ${e.stderr.toString().trim()}`); }
}

// 4. Nothing that must never be committed
try {
  const tracked = execFileSync('git', ['ls-files'], { cwd: ROOT }).toString().split('\n');
  const bad = tracked.filter((f) =>
    /(^|\/)\.env$|\.(pem|key|mp3|wav|ogg|opus|flac|pcm|pth|onnx|safetensors)$/i.test(f));
  for (const f of bad) fail(`must not be tracked by git: ${f}`);
} catch { /* not a git checkout (e.g. a downloaded zip): skip */ }

// 5. Vendored files: every listed file exists and matches its checksum
const vendorReadme = join(VENDOR, 'README.md');
if (existsSync(vendorReadme)) {
  const rows = [...readFileSync(vendorReadme, 'utf8').matchAll(/^\| `([^`]+)` \|.*`([0-9a-f]{64})` \|$/gm)];
  if (!rows.length) fail('extension/vendor/README.md lists no checksums');
  for (const [, file, sum] of rows) {
    const path = join(VENDOR, file);
    if (!existsSync(path)) { fail(`vendored file missing: ${file}`); continue; }
    const actual = createHash('sha256').update(readFileSync(path)).digest('hex');
    if (actual !== sum) fail(`vendored file changed: ${file} (sha256 ${actual})`);
  }
  for (const f of files.filter((f) => isVendored(f) && /\.(m?js|wasm)$/.test(f))) {
    if (!rows.some(([, file]) => join(VENDOR, file) === f)) fail(`vendored file not listed in vendor/README.md: ${relative(VENDOR, f)}`);
  }
}

if (failures) {
  console.error(`\n${failures} problem(s) found.`);
  process.exit(1);
}
console.log(`✔ lint passed (${files.length} files checked)`);
