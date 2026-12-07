#!/usr/bin/env node
// screenshots.mjs — regenerate the README screenshots with real Chrome.
//
//   node tools/screenshots.mjs <shot> [<shot>...]
//     reading    article being read, sentence highlighted, player open
//     settings   the player's options (highlight colour, voice)
//     dark       reading in dark mode
//     popup      the toolbar popup (engine, voice, speed, in-browser options)
//     player     just the player, cropped (name it with OUT_NAME)
//     demo       animated GIF: click the 🔊 button, the highlight moves sentence by sentence (needs ffmpeg)
//
// Env: ENGINE=auto|server|browser  FORCE_WASM=1  PROFILE=<chrome profile dir>
//      (a profile that already has the in-browser model cached saves a 325 MB
//      download)  HEADED=1  OUT_DIR (default docs/screenshots)  OUT_NAME
//
// Needs Google Chrome and, for server shots, a running server
// (./kokoro-reader start). Serves tools/demo/article.html itself.
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { spawnSync } from 'node:child_process';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const shots = process.argv.slice(2);
if (!shots.length) { console.log(readFileSync(fileURLToPath(import.meta.url), 'utf8').split('\n').slice(1, 17).join('\n')); process.exit(1); }
const OUT_DIR = process.env.OUT_DIR || join(ROOT, 'docs', 'screenshots');
const ENGINE = process.env.ENGINE || 'auto';

// --- demo page server -------------------------------------------------------
const page = readFileSync(join(ROOT, 'tools', 'demo', 'article.html'));
const http = createServer((req, res) => { res.writeHead(200, { 'Content-Type': 'text/html' }); res.end(page); });
await new Promise((r) => http.listen(0, '127.0.0.1', r));
const PAGE_URL = `http://127.0.0.1:${http.address().port}/article.html`;

// --- Chrome over the DevTools protocol (pipe) -------------------------------
const tempProfile = !process.env.PROFILE;
const profile = process.env.PROFILE || mkdtempSync(join(tmpdir(), 'kokoro-shots-'));
const chrome = spawn('google-chrome', [
  ...(process.env.HEADED ? [] : ['--headless=new']), `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--remote-debugging-pipe',
  '--enable-unsafe-extension-debugging', '--autoplay-policy=no-user-gesture-required',
  '--hide-scrollbars', '--force-device-scale-factor=1', 'about:blank',
], { stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe'] });
let nextId = 0; const pending = new Map(); let buf = '';
chrome.stdio[4].on('data', (d) => {
  buf += d.toString(); let i;
  while ((i = buf.indexOf('\0')) >= 0) {
    const m = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(JSON.stringify(m.error))) : p.res(m.result); }
  }
});
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const m = { id: ++nextId, method, params }; if (sessionId) m.sessionId = sessionId;
  pending.set(m.id, { res, rej }); chrome.stdio[3].write(JSON.stringify(m) + '\0');
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const evalIn = async (sid, expr) => (await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, sid)).result.value;
async function open(url, width, height, dark = false) {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const sid = (await send('Target.attachToTarget', { targetId, flatten: true })).sessionId;
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }, sid);
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: dark ? 'dark' : 'light' }] }, sid);
  await send('Page.enable', {}, sid);
  await send('Page.navigate', { url }, sid);
  await sleep(1500);
  return { sid, targetId };
}
async function save(sid, name, clip) {
  const { data } = await send('Page.captureScreenshot', { format: 'png', ...(clip ? { clip: { ...clip, scale: 1 } } : {}) }, sid);
  writeFileSync(join(OUT_DIR, `${name}.png`), Buffer.from(data, 'base64'));
  console.log('saved', join(OUT_DIR, `${name}.png`));
}

const ui = `document.getElementById('kokoro-reader-host').shadowRoot`;
async function startReading(sid) {
  await evalIn(sid, `${ui}.querySelector('.launcher').click()`);
  const t = Date.now();
  // Wait until it is reading sentence 3 (highlight in the middle of the article).
  while (Date.now() - t < 240000) {
    const st = await evalIn(sid, `${ui}.querySelector('.status').textContent + '|' + ${ui}.querySelector('.count').textContent`);
    if (st.startsWith('Problem')) throw new Error(st);
    if (/^Reading\|.*3\//.test(st)) return;
    await sleep(200);
  }
  throw new Error('never reached sentence 3');
}

// Frames as PNGs in a temp folder → one GIF with its own colour palette.
// Images only: audio plays in the offscreen document and is never recorded.
async function recordDemo() {
  const frames = mkdtempSync(join(tmpdir(), 'kokoro-demo-'));
  const FPS = 6;
  const t = await open(PAGE_URL, 1280, 800);
  let n = 0;
  const frame = async () => {
    const { data } = await send('Page.captureScreenshot', { format: 'png' }, t.sid);
    writeFileSync(join(frames, `f${String(n++).padStart(4, '0')}.png`), Buffer.from(data, 'base64'));
  };
  const hold = async (seconds) => { for (let i = 0; i < seconds * FPS; i++) { await frame(); await sleep(1000 / FPS); } };
  await hold(1.5);                                                  // the page, with the 🔊 button
  await evalIn(t.sid, `${ui}.querySelector('.launcher').click()`);
  const start = Date.now();                                         // wait for sentence 1 (keep recording)
  while (!/^Reading/.test(await evalIn(t.sid, `${ui}.querySelector('.status').textContent`))) {
    if (Date.now() - start > 120000) throw new Error('reading never started');
    await frame(); await sleep(1000 / FPS);
  }
  const reach = async (k) => {                                      // record until sentence k is read
    while (!new RegExp(`· ${k}/`).test(await evalIn(t.sid, `${ui}.querySelector('.count').textContent`))) {
      await frame(); await sleep(1000 / FPS);
      if (Date.now() - start > 180000) throw new Error(`never reached sentence ${k}`);
    }
  };
  await reach(4);
  await hold(1.5);
  await evalIn(t.sid, `${ui}.querySelector('[data-act="stop"]').click()`);
  await send('Target.closeTarget', { targetId: t.targetId });
  const out = join(OUT_DIR, `${process.env.OUT_NAME || 'demo'}.gif`);
  const r = spawnSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(FPS), '-i', join(frames, 'f%04d.png'),
    '-vf', 'scale=860:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle',
    '-loop', '0', out], { stdio: 'inherit' });
  rmSync(frames, { recursive: true, force: true });
  if (r.status !== 0) throw new Error('ffmpeg failed (is it installed?)');
  console.log('saved', out, `(${n} frames)`);
}

try {
  const { id: extId } = await send('Extensions.loadUnpacked', { path: join(ROOT, 'extension') });
  // Settings for the shots (popup page has chrome.storage).
  const setup = await open(`chrome-extension://${extId}/popup/popup.html`, 320, 600);
  await evalIn(setup.sid, `chrome.storage.sync.set({ engine: '${ENGINE}', forceWasm: ${!!process.env.FORCE_WASM}, highlight: 'yellow', voice: 'af_heart', speed: 1 })`);
  await send('Target.closeTarget', { targetId: setup.targetId });

  for (const shot of shots) {
    if (shot === 'demo') {
      await recordDemo();
      continue;
    }
    if (shot === 'popup') {
      const p = await open(`chrome-extension://${extId}/popup/popup.html`, 320, 900);
      await sleep(1500);
      await evalIn(p.sid, `document.querySelectorAll('details').forEach((d) => d.open = true)`);
      await sleep(300);
      const h = await evalIn(p.sid, 'Math.ceil(document.body.getBoundingClientRect().bottom) + 8');
      await save(p.sid, process.env.OUT_NAME || 'popup', { x: 0, y: 0, width: 320, height: h });
      await send('Target.closeTarget', { targetId: p.targetId });
      continue;
    }
    const dark = shot === 'dark';
    const t = await open(PAGE_URL, 1280, 800, dark);
    await startReading(t.sid);
    await sleep(400);
    if (shot === 'settings') {
      await evalIn(t.sid, `${ui}.querySelector('.gear').click()`);
      await sleep(400);
    }
    if (shot === 'player' || shot === 'settings') {
      const r = await evalIn(t.sid, `(() => { const b = ${ui}.querySelector('.panel').getBoundingClientRect(); return { x: b.x, y: b.y, width: b.width, height: b.height }; })()`);
      const pad = 16;
      await save(t.sid, process.env.OUT_NAME || shot, { x: r.x - pad, y: r.y - pad, width: r.width + 2 * pad, height: r.height + 2 * pad });
    } else {
      await save(t.sid, process.env.OUT_NAME || (dark ? 'dark' : 'reading'));
    }
    await evalIn(t.sid, `${ui}.querySelector('[data-act="stop"]').click()`);
    await send('Target.closeTarget', { targetId: t.targetId });
  }
} catch (err) {
  console.error('ERROR', err.message);
  process.exitCode = 1;
} finally {
  chrome.kill();
  http.close();
  if (tempProfile) setTimeout(() => rmSync(profile, { recursive: true, force: true }), 500);
}
