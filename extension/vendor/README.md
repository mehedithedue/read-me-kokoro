# Vendored libraries (browser engine)

Chrome extensions (Manifest V3) may not load code from the internet, so the
in-browser Kokoro engine ships these files inside the extension. They are
used only by `engines/browserWorker.js`; the server engines don't need them.

| File | From | Version | License | SHA-256 |
|---|---|---|---|---|
| `kokoro-js/kokoro.web.js` | npm `kokoro-js` (`dist/kokoro.web.js`) | 1.2.1 | Apache-2.0 (`kokoro-js/LICENSE`) | `6067712fe4c43cdb36c762f860a5ab8d96ea1d9c8882466438eb9f3d0d20be8f` |
| `onnxruntime-web/ort-wasm-simd-threaded.jsep.mjs` | npm `@huggingface/transformers` 3.5.1 `dist/` (onnxruntime-web 1.22.0-dev.20250409) | 1.22.0-dev | MIT (`onnxruntime-web/LICENSE`, copied from the onnxruntime Python package because the npm package has none) | `08fb86ec433c78bfb032c5d84a68b8e8e5a8d81268fa39e24314179a5767a5b9` |
| `onnxruntime-web/ort-wasm-simd-threaded.jsep.wasm` | same | 1.22.0-dev | MIT | `c46655e8a94afc45338d4cb2b840475f88e5012d524509916e505079c00bfa39` |

`kokoro.web.js` is a single-file build that already contains Transformers.js
(Apache-2.0, Hugging Face) and `phonemizer` (Apache-2.0, Xenova), which embeds
**eSpeak NG compiled to WebAssembly (GPL-3.0-or-later)**, see
`kokoro-js/ESPEAK-NG-COPYING`. eSpeak NG source: https://github.com/espeak-ng/espeak-ng.
The rest of Read Me, Kokoro is MIT; the GPL applies to this bundled eSpeak NG code.

The ONNX Runtime files must match the version bundled in `kokoro.web.js`
(Transformers.js 3.5.1), so take them from that exact Transformers.js release.

The model itself (`onnx-community/Kokoro-82M-v1.0-ONNX`, Apache-2.0) is not
vendored: it is data, downloaded from Hugging Face on first use and cached by
the browser.

To verify: `sha256sum extension/vendor/*/*.js extension/vendor/*/*.mjs extension/vendor/*/*.wasm`
