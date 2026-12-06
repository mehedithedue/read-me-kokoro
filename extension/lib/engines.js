// engines.js — decisions shared by the two speech engines, as pure functions
// so they can be unit-tested without Chrome:
//
//   serverEngine  → our local API (GPU or Lite server, any run mode)
//   browserEngine → Kokoro inside Chrome (kokoro-js), WebGPU or WASM
//
// Both produce the same thing: Float32 audio at 24 kHz, mono.

(function (root) {
  'use strict';

  const SAMPLE_RATE = 24000;

  // Settings value → which engine to use. "auto" prefers the local server
  // (faster, and it keeps Chrome's memory free) and falls back to the browser.
  function chooseEngine(setting, serverOnline) {
    if (setting === 'server') return 'server';
    if (setting === 'browser') return 'browser';
    return serverOnline ? 'server' : 'browser';
  }

  // Which backend the browser engine should run on.
  // fp32 on both: fp16 isn't supported on many GPUs (e.g. GTX 10xx) and can
  // give NaN/garbled audio; the int8 (q8) model is ~3x slower than fp32 in
  // WebAssembly. One model file (325 MB) then serves both backends.
  function chooseBrowserBackend({ hasWebGPU, forceWasm, webgpuBroken }) {
    if (hasWebGPU && !forceWasm && !webgpuBroken) return { device: 'webgpu', dtype: 'fp32' };
    return { device: 'wasm', dtype: 'fp32' };
  }

  // Quick sanity check on generated audio. WebGPU on some GPUs/drivers
  // returns NaN, silence or garbage; if so we switch to WASM.
  //   ok: true | false, reason: 'nan' | 'silent' | 'clipping' | 'empty'
  function checkAudio(samples) {
    if (!samples || !samples.length) return { ok: false, reason: 'empty' };
    let peak = 0;
    let clipped = 0;
    for (let i = 0; i < samples.length; i++) {
      const v = samples[i];
      if (!Number.isFinite(v)) return { ok: false, reason: 'nan' };
      const a = Math.abs(v);
      if (a > peak) peak = a;
      if (a >= 0.999) clipped++;
    }
    if (peak < 1e-3) return { ok: false, reason: 'silent' };
    // Normal speech touches full scale rarely; garbage sits there.
    if (clipped / samples.length > 0.01) return { ok: false, reason: 'clipping' };
    return { ok: true, reason: null };
  }

  // Voices bundled with kokoro-js (English only: its phonemizer is English).
  const BROWSER_VOICES = [
    'af_heart', 'af_alloy', 'af_aoede', 'af_bella', 'af_jessica', 'af_kore', 'af_nicole',
    'af_nova', 'af_river', 'af_sarah', 'af_sky', 'am_adam', 'am_echo', 'am_eric',
    'am_fenrir', 'am_liam', 'am_michael', 'am_onyx', 'am_puck', 'am_santa',
    'bf_alice', 'bf_emma', 'bf_isabella', 'bf_lily', 'bm_daniel', 'bm_fable',
    'bm_george', 'bm_lewis',
  ];
  const DEFAULT_VOICE = 'af_heart';

  // The voice the browser engine will use for `voice`, and whether it had to fall back.
  function resolveBrowserVoice(voice) {
    return BROWSER_VOICES.includes(voice)
      ? { voice, fellBack: false }
      : { voice: DEFAULT_VOICE, fellBack: true };
  }

  // Short status text, e.g. "Browser · WebGPU", "Lite · CPU · Docker".
  // health: the server's /health JSON (older servers only send {status}).
  function engineLabel(engine, { device, health } = {}) {
    if (engine === 'browser') return device === 'webgpu' ? 'Browser · WebGPU' : 'Browser · CPU (WASM)';
    if (!health) return 'Server';
    const name = { gpu: 'GPU', lite: 'Lite' }[health.engine] || 'Server';
    const dev = health.device ? String(health.device).toUpperCase() : '';
    const mode = { app: 'App', docker: 'Docker', source: 'Source' }[health.run_mode] || '';
    return [name, dev, mode].filter(Boolean).join(' · ');
  }

  // 16-bit little-endian PCM bytes → Float32 samples (-1..1).
  function pcm16ToFloat32(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const out = new Float32Array(bytes.byteLength >> 1);
    for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 32768;
    return out;
  }

  const api = {
    SAMPLE_RATE, BROWSER_VOICES, DEFAULT_VOICE,
    chooseEngine, chooseBrowserBackend, checkAudio, resolveBrowserVoice, engineLabel, pcm16ToFloat32,
  };
  root.KokoroEngines = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
