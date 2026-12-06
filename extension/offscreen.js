// offscreen.js — gets audio from an engine and plays it gaplessly.
//
// Two interchangeable engines produce Float32 audio (24 kHz mono):
//   server  → our local API (GPU or Lite), streamed PCM pieces
//   browser → Kokoro inside Chrome (WebGPU or WASM), one piece per sentence
// The playback queue below doesn't care which one is used: every piece is
// scheduled to start exactly when the previous one ends.
//
// Audio only ever lives in memory. Nothing is written to disk.

import * as serverEngine from './engines/serverEngine.js';
import { BrowserEngine } from './engines/browserEngine.js';

const { SAMPLE_RATE, chooseEngine, checkAudio, resolveBrowserVoice, engineLabel } = globalThis.KokoroEngines;
const LOOKAHEAD_SECONDS = 20; // prepare ≈ 1–2 sentences ahead, no more
const START_DELAY = 0.05;     // small cushion so the first piece isn't late

let session = null; // the one reading in progress (or null)

const browser = new BrowserEngine({
  onProgress: (fraction) => session && emit(session.tabId, 'model-progress', { percent: Math.round(fraction * 100) }),
  // The model was unloaded after idle time: nothing keeps this page busy now.
  onUnload: () => !session && notifyIdle(),
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.target !== 'offscreen') return;
  switch (msg.cmd) {
    case 'play':   play(msg); break;
    case 'pause':  pause(); break;
    case 'resume': session ? resume() : msg.fallback && play(msg.fallback); break;
    case 'stop':   stop(); break;
  }
});

// idle = the player has nothing left to do. background.js then closes this
// page to free memory, unless the browser model is still loaded (it is
// kept for `idleMinutes` so the next read starts fast).
function emit(tabId, event, extra = {}, idle = false) {
  chrome.runtime
    .sendMessage({ target: 'bg-event', tabId, idle: idle && !browser.loaded, payload: { event, ...extra } })
    .catch(() => {});
}
function notifyIdle() {
  chrome.runtime.sendMessage({ target: 'bg-event', idle: true }).catch(() => {});
}

const isCurrent = (s) => session === s;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function play(opts) {
  const { tabId, chunks, start = 0, voice, speed, serverUrl } = opts;
  // A new read replaces the old one, even from another tab.
  if (session && session.tabId !== tabId) emit(session.tabId, 'stopped');
  finish(session);

  const ctx = new AudioContext({ sampleRate: SAMPLE_RATE });
  const s = {
    tabId, chunks, voice, speed, serverUrl, ctx,
    abort: new AbortController(),
    marks: [],        // [{ index, time }] when each chunk starts on the audio clock
    nextTime: 0,      // where the next piece will be scheduled
    allFetched: false,
    shownIndex: -1,
    timer: null,
  };
  session = s;
  await ctx.resume().catch(() => {});
  s.timer = setInterval(() => tick(s), 100);
  emit(tabId, 'loading', { index: start });

  try {
    await pickEngine(s, opts);
    if (!isCurrent(s)) return;
    for (let i = start; i < chunks.length; i++) {
      // Backpressure: wait while plenty of audio is already queued.
      // A paused AudioContext freezes currentTime, so this also waits on pause.
      while (isCurrent(s) && s.nextTime - ctx.currentTime > LOOKAHEAD_SECONDS) await sleep(250);
      if (!isCurrent(s)) return;
      await speakChunk(s, i, opts);
      if (!isCurrent(s)) return;
    }
    s.allFetched = true;
  } catch (err) {
    if (!isCurrent(s) || err.name === 'AbortError') return;
    finish(s);
    emit(tabId, 'error', { message: describeError(err, s) }, true);
  }
}

// Decide server vs browser for this reading and tell the page.
async function pickEngine(s, { engine: setting, forceWasm, webgpuBroken, idleMinutes }) {
  const health = setting === 'browser' ? null : await serverEngine.serverHealth(s.serverUrl);
  s.engine = chooseEngine(setting, !!health);
  if (s.engine === 'server') {
    emit(s.tabId, 'engine', { engine: 'server', label: engineLabel('server', { health }) });
    return;
  }
  // Auto fell back because the server didn't answer: say so in the label.
  s.labelSuffix = setting === 'browser' ? '' : ' · server offline';
  emit(s.tabId, 'engine', { engine: 'browser', label: `Browser · loading model…${s.labelSuffix}` });
  s.backend = await browser.ensure({ forceWasm, webgpuBroken, idleMinutes });
  emitBrowserLabel(s);

  const { voice, fellBack } = resolveBrowserVoice(s.voice);
  if (fellBack) {
    emit(s.tabId, 'notice', { message: `Voice "${s.voice}" isn't available in the in-browser engine, using "${voice}".` });
  }
}

function emitBrowserLabel(s) {
  emit(s.tabId, 'engine', { engine: 'browser', device: s.backend.device, label: engineLabel('browser', s.backend) + s.labelSuffix });
}

async function speakChunk(s, index, opts) {
  if (s.engine === 'server') {
    let first = true;
    for await (const piece of serverEngine.synthesize({
      serverUrl: s.serverUrl, text: s.chunks[index], voice: s.voice, speed: s.speed, signal: s.abort.signal,
    })) {
      if (!isCurrent(s)) return;
      schedule(s, piece, first ? index : null);
      first = false;
    }
    return;
  }

  let audio = await browser.synthesize(s.chunks[index], s.voice, s.speed);
  if (!isCurrent(s)) return;
  const check = checkAudio(audio);
  if (!check.ok && s.backend.device === 'webgpu') {
    // Broken WebGPU output on this GPU/driver: switch to WASM for good
    // (the page remembers it for this device) and redo the sentence.
    emit(s.tabId, 'webgpu-broken', { reason: check.reason });
    s.backend = await browser.ensure({ ...opts, webgpuBroken: true });
    emitBrowserLabel(s);
    audio = await browser.synthesize(s.chunks[index], s.voice, s.speed);
    if (!isCurrent(s)) return;
  }
  schedule(s, audio, index);
}

function schedule(s, samples, chunkIndex) {
  if (!samples.length) return;
  const buffer = s.ctx.createBuffer(1, samples.length, SAMPLE_RATE);
  buffer.copyToChannel(samples, 0);
  const source = s.ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(s.ctx.destination);
  const startAt = Math.max(s.nextTime, s.ctx.currentTime + START_DELAY);
  source.start(startAt);
  s.nextTime = startAt + buffer.duration;
  if (chunkIndex !== null) s.marks.push({ index: chunkIndex, time: startAt });
}

// Every 100 ms: report which chunk is audible now, and detect the end.
function tick(s) {
  if (!isCurrent(s) || s.ctx.state !== 'running') return;
  const now = s.ctx.currentTime;
  let current = -1;
  for (const m of s.marks) if (m.time <= now) current = m.index;
  if (current !== -1 && current !== s.shownIndex) {
    s.shownIndex = current;
    emit(s.tabId, 'progress', { index: current });
  }
  if (s.allFetched && s.marks.length && now >= s.nextTime) {
    finish(s);
    emit(s.tabId, 'ended', {}, true);
  }
}

function pause() {
  if (!session) return;
  session.ctx.suspend();
  emit(session.tabId, 'paused');
}

function resume() {
  if (!session) return;
  session.ctx.resume();
  emit(session.tabId, 'playing', { index: session.shownIndex });
}

function stop() {
  if (!session) return;
  const { tabId } = session;
  finish(session);
  emit(tabId, 'stopped', {}, true);
}

// Release the reading: network requests, timers, and the audio device.
// (The browser model stays loaded until its own idle timer unloads it.)
function finish(s) {
  if (!s) return;
  clearInterval(s.timer);
  s.abort.abort();
  s.ctx.close().catch(() => {});
  if (session === s) session = null;
}

function describeError(err, s) {
  if (s.engine === 'server' && err instanceof TypeError) {
    return `Can't reach the Kokoro server at ${s.serverUrl}. Start it with: ./server/kokoro.sh start (or set Engine to Auto to use the in-browser engine)`;
  }
  if (s.engine === 'browser' && /fetch|network/i.test(err.message)) {
    return 'Could not download the voice model (first use needs internet, ~325 MB).';
  }
  return err.message || String(err);
}
