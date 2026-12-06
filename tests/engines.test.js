const { test } = require('node:test');
const assert = require('node:assert/strict');
const E = require('../extension/lib/engines.js');

test('auto uses the server when it is online, the browser otherwise', () => {
  assert.equal(E.chooseEngine('auto', true), 'server');
  assert.equal(E.chooseEngine('auto', false), 'browser');
  assert.equal(E.chooseEngine('server', false), 'server'); // explicit choice wins
  assert.equal(E.chooseEngine('browser', true), 'browser');
  assert.equal(E.chooseEngine(undefined, true), 'server'); // missing setting = auto
});

test('browser backend: WebGPU unless missing, forced off or known broken', () => {
  assert.deepEqual(E.chooseBrowserBackend({ hasWebGPU: true }), { device: 'webgpu', dtype: 'fp32' });
  assert.equal(E.chooseBrowserBackend({ hasWebGPU: false }).device, 'wasm');
  assert.equal(E.chooseBrowserBackend({ hasWebGPU: true, forceWasm: true }).device, 'wasm');
  assert.equal(E.chooseBrowserBackend({ hasWebGPU: true, webgpuBroken: true }).device, 'wasm');
});

// Mocked audio: a 440 Hz tone at moderate volume, like normal speech.
const tone = (n = 24000, amp = 0.3) => Float32Array.from({ length: n }, (_, i) => amp * Math.sin(i / 8.7));

test('checkAudio accepts normal audio', () => {
  assert.deepEqual(E.checkAudio(tone()), { ok: true, reason: null });
});

test('checkAudio rejects NaN, silence, clipping and empty output', () => {
  const nan = tone(); nan[500] = NaN;
  assert.equal(E.checkAudio(nan).reason, 'nan');
  const inf = tone(); inf[9] = Infinity;
  assert.equal(E.checkAudio(inf).reason, 'nan');
  assert.equal(E.checkAudio(new Float32Array(24000)).reason, 'silent');
  assert.equal(E.checkAudio(tone(24000, 5)).reason, 'clipping'); // absurd amplitude
  assert.equal(E.checkAudio(new Float32Array(0)).reason, 'empty');
  assert.equal(E.checkAudio(null).reason, 'empty');
});

test('a few loud peaks are still fine', () => {
  const a = tone(); a[10] = 1; a[20] = -1;
  assert.equal(E.checkAudio(a).ok, true);
});

test('browser voices fall back clearly when a voice is not available', () => {
  assert.deepEqual(E.resolveBrowserVoice('bm_george'), { voice: 'bm_george', fellBack: false });
  assert.deepEqual(E.resolveBrowserVoice('jf_alpha'), { voice: 'af_heart', fellBack: true });
});

test('engine labels', () => {
  assert.equal(E.engineLabel('browser', { device: 'webgpu' }), 'Browser · WebGPU');
  assert.equal(E.engineLabel('browser', { device: 'wasm' }), 'Browser · CPU (WASM)');
  assert.equal(E.engineLabel('server', { health: { engine: 'lite', device: 'cpu', run_mode: 'docker' } }), 'Lite · CPU · Docker');
  assert.equal(E.engineLabel('server', { health: { engine: 'gpu', device: 'cuda', run_mode: 'source' } }), 'GPU · CUDA · Source');
  assert.equal(E.engineLabel('server', { health: { status: 'healthy' } }), 'Server');
  assert.equal(E.engineLabel('server'), 'Server');
});

test('pcm16ToFloat32 decodes little-endian samples', () => {
  const bytes = new Uint8Array([0x00, 0x40, 0x00, 0xc0, 0xff, 0x7f]); // 16384, -16384, 32767
  const f = E.pcm16ToFloat32(bytes);
  assert.deepEqual(Array.from(f), [0.5, -0.5, 32767 / 32768]);
});
