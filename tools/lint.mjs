// lint.mjs — dependency-free checks, run by `npm run lint` and CI.
//
// 1. Every .js / .mjs file parses (node --check).
// 2. manifest.json is valid JSON and every file it points to exists.
// 3. Every shell script parses (bash -n).
// 4. No secrets or audio files are tracked by git.

import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = new URL('..', import.meta.url).pathname;
const SKIP = new Set(['node_modules', '.git', '.kokoro-fastapi', '.run', '.lite']);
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

// 1. JavaScript syntax
for (const f of files.filter((f) => /\.(m?js)$/.test(f))) {
  try { execFileSync(process.execPath, ['--check', f], { stdio: 'pipe' }); }
  catch (e) { fail(`${relative(ROOT, f)}: ${e.stderr.toString().split('\n').slice(0, 4).join(' ')}`); }
}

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

if (failures) {
  console.error(`\n${failures} problem(s) found.`);
  process.exit(1);
}
console.log(`✔ lint passed (${files.length} files checked)`);
