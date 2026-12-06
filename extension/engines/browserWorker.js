// browserWorker.js — runs Kokoro inside Chrome (kokoro-js + ONNX Runtime Web).
//
// A Web Worker, so the heavy model work never blocks audio scheduling in
// the offscreen page. Everything it loads is bundled in extension/vendor/;
// only the model weights (data, not code) come from Hugging Face, once,
// and are then cached by the browser ("transformers-cache").

import { KokoroTTS, env } from '../vendor/kokoro-js/kokoro.web.js';

env.wasmPaths = new URL('../vendor/onnxruntime-web/', import.meta.url).href;
const MODEL_ID = 'onnx-community/Kokoro-82M-v1.0-ONNX';

let tts = null;
let backend = null; // { device, dtype } of the loaded model

const post = (msg, transfer) => self.postMessage(msg, transfer || []);

async function hasWebGPU() {
  try {
    return !!(await navigator.gpu?.requestAdapter());
  } catch {
    return false;
  }
}

async function load({ device, dtype }) {
  if (tts && backend.device === device && backend.dtype === dtype) return;
  tts = null; // let the old model be garbage-collected first
  tts = await KokoroTTS.from_pretrained(MODEL_ID, {
    device,
    dtype,
    progress_callback: (p) => {
      if (p.status === 'progress' && p.total) {
        post({ type: 'progress', file: p.file, loaded: p.loaded, total: p.total });
      }
    },
  });
  backend = { device, dtype };
}

self.onmessage = async ({ data: m }) => {
  try {
    switch (m.type) {
      case 'probe':
        post({ type: 'result', id: m.id, value: { webgpu: await hasWebGPU(), threads: self.crossOriginIsolated } });
        break;
      case 'load':
        await load(m);
        post({ type: 'result', id: m.id, value: backend });
        break;
      case 'generate': {
        const { audio } = await tts.generate(m.text, { voice: m.voice, speed: m.speed });
        const samples = audio.slice(); // own buffer, so it can be transferred
        post({ type: 'result', id: m.id, value: samples }, [samples.buffer]);
        break;
      }
    }
  } catch (err) {
    post({ type: 'error', id: m.id, error: String(err?.message || err) });
  }
};
