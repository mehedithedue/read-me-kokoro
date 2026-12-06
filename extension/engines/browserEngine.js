// browserEngine.js — Kokoro inside Chrome, managed from the offscreen page.
//
// - Loads the model only when this engine is actually used (lazy).
// - Picks WebGPU if Chrome has it, otherwise WebAssembly on the CPU.
// - Unloads the model after `idleMinutes` without use (frees Chrome's memory).
// - Runs one generation at a time (ONNX sessions aren't re-entrant).

const { chooseBrowserBackend, resolveBrowserVoice } = globalThis.KokoroEngines;

export class BrowserEngine {
  constructor({ onProgress, onUnload }) {
    this.onProgress = onProgress;   // (fraction 0..1) while the model downloads
    this.onUnload = onUnload;       // called after an idle unload
    this.worker = null;
    this.backend = null;            // { device, dtype } once loaded
    this.calls = new Map();
    this.nextId = 0;
    this.queue = Promise.resolve();
    this.idleTimer = null;
    this.idleMs = 5 * 60_000;
  }

  get loaded() { return !!this.backend; }

  call(type, data = {}, transfer) {
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      this.calls.set(id, { resolve, reject });
      this.worker.postMessage({ type, id, ...data }, transfer || []);
    });
  }

  startWorker() {
    if (this.worker) return;
    this.worker = new Worker(new URL('./browserWorker.js', import.meta.url), { type: 'module' });
    const files = new Map(); // file → { loaded, total }, for one overall percentage
    this.worker.onmessage = ({ data: m }) => {
      if (m.type === 'progress') {
        files.set(m.file, m);
        let loaded = 0, total = 0;
        for (const f of files.values()) { loaded += f.loaded; total += f.total; }
        this.onProgress?.(total ? loaded / total : 0);
        return;
      }
      const call = this.calls.get(m.id);
      if (!call) return;
      this.calls.delete(m.id);
      m.type === 'error' ? call.reject(new Error(m.error)) : call.resolve(m.value);
    };
  }

  // Load (or switch) the model. Returns { device, dtype }.
  async ensure({ forceWasm = false, webgpuBroken = false, idleMinutes = 5 } = {}) {
    this.idleMs = Math.max(1, idleMinutes) * 60_000;
    this.startWorker();
    const { webgpu } = await this.call('probe');
    const wanted = chooseBrowserBackend({ hasWebGPU: webgpu, forceWasm, webgpuBroken });
    if (this.backend?.device !== wanted.device) {
      try {
        this.backend = await this.call('load', wanted);
      } catch (err) {
        if (wanted.device !== 'webgpu') throw err;
        // WebGPU advertised but unusable (driver, limits…): use the CPU instead.
        this.backend = await this.call('load', { device: 'wasm', dtype: 'fp32' });
      }
    }
    this.touch();
    return this.backend;
  }

  // Text → Float32 audio at 24 kHz. Serialised: one sentence at a time.
  synthesize(text, voice, speed) {
    const job = this.queue.then(() => {
      this.touch();
      return this.call('generate', { text, voice: resolveBrowserVoice(voice).voice, speed });
    });
    this.queue = job.catch(() => {});
    return job.finally(() => this.touch());
  }

  touch() {
    clearTimeout(this.idleTimer);
    this.idleTimer = setTimeout(() => this.unload(), this.idleMs);
  }

  // Terminating the worker frees everything it held (model, WASM heap, GPU buffers).
  unload() {
    clearTimeout(this.idleTimer);
    if (!this.worker) return;
    this.worker.terminate();
    for (const call of this.calls.values()) call.reject(new Error('Browser engine unloaded'));
    this.calls.clear();
    this.worker = null;
    this.backend = null;
    this.onUnload?.();
  }
}
