// serverEngine.js — speech from our local API (GPU or Lite server, any run mode).
//
// synthesize() streams raw 16-bit PCM and yields Float32 pieces as they
// arrive, so playback can start before the sentence is finished.

const { pcm16ToFloat32 } = globalThis.KokoroEngines;
const MIN_PIECE_SAMPLES = 6000; // yield ≥0.25 s pieces (fewer audio nodes)

// The server's /health JSON, or null if it doesn't answer quickly.
export async function serverHealth(serverUrl, timeoutMs = 800) {
  try {
    const res = await fetch(`${serverUrl}/health`, { signal: AbortSignal.timeout(timeoutMs) });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

export async function* synthesize({ serverUrl, text, voice, speed, signal }) {
  const res = await fetch(`${serverUrl}/v1/audio/speech`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: 'kokoro', input: text, voice, speed, response_format: 'pcm', stream: true }),
    signal,
  });
  if (!res.ok) {
    const detail = (await res.text().catch(() => '')).slice(0, 200);
    throw new Error(`Server answered ${res.status}. ${detail}`);
  }

  const reader = res.body.getReader();
  let pending = new Uint8Array(0);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (value) pending = concat(pending, value);
      // Whole 16-bit samples only; an odd trailing byte waits for the next read.
      const even = pending.length - (pending.length % 2);
      if (even > 0 && (done || even >= MIN_PIECE_SAMPLES * 2)) {
        yield pcm16ToFloat32(pending.subarray(0, even));
        pending = pending.slice(even);
      }
      if (done) return;
    }
  } finally {
    reader.cancel().catch(() => {}); // stop the download if the reader quits early
  }
}

function concat(a, b) {
  const out = new Uint8Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}
