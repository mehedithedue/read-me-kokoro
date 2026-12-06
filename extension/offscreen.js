// offscreen.js — streams raw PCM from Kokoro and plays it gaplessly.
//
// Pipeline for each text chunk:
//   fetch(response_format: "pcm") → ReadableStream of bytes
//   → Int16 little-endian samples → Float32 (-1..1) → AudioBuffer
//   → scheduled to start exactly when the previous piece ends.
//
// Audio only ever lives in memory. Nothing is written to disk.

const SAMPLE_RATE = 24000;           // Kokoro outputs 24 kHz mono
const MIN_PIECE_SAMPLES = 6000;      // schedule in ≥0.25 s pieces (fewer nodes)
const LOOKAHEAD_SECONDS = 20;        // fetch ahead ≈ 1–2 chunks, no more
const START_DELAY = 0.05;            // small cushion so the first piece isn't late

let session = null; // the one reading in progress (or null)

chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.target !== 'offscreen') return;
  switch (msg.cmd) {
    case 'play':   play(msg); break;
    case 'pause':  pause(); break;
    case 'resume': session ? resume() : msg.fallback && play(msg.fallback); break;
    case 'stop':   stop(); break;
  }
});

// idle = true when the player has nothing left to do, so background.js may
// close this document to free memory.
function emit(tabId, event, extra = {}, idle = false) {
  chrome.runtime
    .sendMessage({ target: 'bg-event', tabId, idle, payload: { event, ...extra } })
    .catch(() => {});
}

const isCurrent = (s) => session === s;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function play({ tabId, chunks, start = 0, voice, speed, serverUrl }) {
  // A new read replaces the old one, even from another tab.
  if (session && session.tabId !== tabId) emit(session.tabId, 'stopped');
  finish(session);

  const ctx = new AudioContext();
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
    for (let i = start; i < chunks.length; i++) {
      // Backpressure: wait while plenty of audio is already queued.
      // A paused AudioContext freezes currentTime, so this also waits on pause.
      while (isCurrent(s) && s.nextTime - ctx.currentTime > LOOKAHEAD_SECONDS) await sleep(250);
      if (!isCurrent(s)) return;
      await streamChunk(s, i);
      if (!isCurrent(s)) return;
    }
    s.allFetched = true;
  } catch (err) {
    if (!isCurrent(s) || err.name === 'AbortError') return;
    finish(s);
    emit(tabId, 'error', { message: describeError(err, serverUrl) }, true);
  }
}

async function streamChunk(s, index) {
  const res = await fetch(`${s.serverUrl}/v1/audio/speech`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: 'kokoro',
      input: s.chunks[index],
      voice: s.voice,
      speed: s.speed,
      response_format: 'pcm',
      stream: true,
    }),
    signal: s.abort.signal,
  });
  if (!res.ok) {
    const detail = (await res.text().catch(() => '')).slice(0, 200);
    throw new Error(`Server answered ${res.status}. ${detail}`);
  }

  const reader = res.body.getReader();
  let pending = new Uint8Array(0);
  let firstPiece = true;
  for (;;) {
    const { done, value } = await reader.read();
    if (value) pending = concat(pending, value);
    // Use whole 16-bit samples only; an odd trailing byte waits for the next read.
    const even = pending.length - (pending.length % 2);
    const enough = done || even >= MIN_PIECE_SAMPLES * 2;
    if (enough && even > 0) {
      schedule(s, pending.subarray(0, even), firstPiece ? index : null);
      firstPiece = false;
      pending = pending.slice(even);
    }
    if (done) return;
    if (!isCurrent(s)) { reader.cancel().catch(() => {}); return; }
  }
}

function schedule(s, bytes, chunkIndex) {
  const count = bytes.length / 2;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const buffer = s.ctx.createBuffer(1, count, SAMPLE_RATE); // browser resamples
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < count; i++) channel[i] = view.getInt16(i * 2, true) / 32768;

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

// Release everything: network requests, timers, and the audio device.
function finish(s) {
  if (!s) return;
  clearInterval(s.timer);
  s.abort.abort();
  s.ctx.close().catch(() => {});
  if (session === s) session = null;
}

function concat(a, b) {
  const out = new Uint8Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}

function describeError(err, serverUrl) {
  if (err instanceof TypeError) {
    return `Can't reach the Kokoro server at ${serverUrl}. Start it with: ./server/kokoro.sh start`;
  }
  return err.message || String(err);
}
