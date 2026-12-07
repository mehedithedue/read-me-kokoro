# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Model files live in the OS per-user data folder (`~/.local/share/kokoro-reader`, `~/Library/Application Support/kokoro-reader`, `%LOCALAPPDATA%\kokoro-reader`; `KOKORO_DATA_DIR` overrides). Both engines download on first use with progress, from a manifest (`models.json`) of sizes and SHA-256 checksums pinned to one source revision; old copies are reused. `kokoro-reader cache [clear]`; `doctor` verifies every checksum.
- `kokoro-reader` command (repo root; `kokoro-reader.cmd` on Windows), standard-library Python so it works on any OS before anything is installed: `setup`, `start` (`--engine auto|gpu|lite`, `--docker`, `--port`, `--host`, `--api-key`, `--foreground`), `stop`, `status`, `logs`, `doctor`, `voices`, `benchmark`. `auto` picks the GPU engine on machines with an NVIDIA/Apple GPU, else lite. `doctor` checks Python, uv, disk, GPU and driver, both engines (model checksums, PyTorch sees the GPU), Docker + NVIDIA toolkit and the port, with a fix for each problem.
- API contract tests (`server/tests/test_contract.py`) that check any running server: lite, gpu, legacy Kokoro-FastAPI, or a VPS with an API key.
- Shared server app (`server/kokoro_reader/`, FastAPI): one HTTP API in front of two engines, **lite** (ONNX Runtime, CPU) and **gpu** (the official `kokoro` package on PyTorch, CUDA → Apple MPS → CPU). Same routes for both; a fake-engine test suite (`server/tests/`) checks the API contract.
- `/health` now reports `engine`, `device`, `model_precision`, `model_loaded`, `run_mode` and `version`, so the player can show e.g. "Lite · CPU · Source".
- mp3 output (`response_format: "mp3"`, OpenAI's default) next to raw PCM, streamed on both engines.
- API key (`--api-key` / `KOKORO_API_KEY`, sent as `Authorization: Bearer` or `X-API-Key`). The server refuses to listen beyond 127.0.0.1 without one. CORS only allows browser extensions and localhost.
- Dependencies pinned in `server/pyproject.toml` + `uv.lock`; the GPU extra pins torch 2.8.0+cu126 (last build with Pascal / GTX 10xx support) and bundles espeak-ng and the spaCy English model, so nothing is installed system-wide.

### Changed
- `server/kokoro.sh` is now a thin wrapper around `kokoro-reader` (same commands, plus `setup-gpu` and `doctor`). Its Kokoro-FastAPI venv mode is deprecated; the gpu engine replaces it. espeak-ng no longer needs `sudo apt install`.
- Lite mode downloads the **fp16** model by default (`setup-lite [fp16|int8|fp32]`, `KOKORO_LITE_PRECISION`): on a Ryzen 3600 it is 25% faster than int8 at the same quality (both ~2 dB from fp32; another voice is 5.5 dB). `server/scripts/compare_precision.py` measures speed, RAM and quality, and `--listen` plays them blind.
- Lite mode now runs on the shared app (`python -m kokoro_reader --engine lite`); `server/lite/kokoro_lite.py` and its requirements file are replaced by it. Commands are unchanged.

### Fixed
- The gpu engine no longer offers Japanese and Chinese voices when their pronunciation packages (`misaki[ja]`, `misaki[zh]`) aren't installed (they failed with an error).
- Pressing Stop (closing the connection) mid-sentence frees the engine at once; before, a server could stay busy finishing audio nobody would hear.
- In-browser engine: Kokoro runs inside Chrome with kokoro-js, on WebGPU if available, otherwise WebAssembly (multi-threaded). Nothing to install; the model (~325 MB) downloads once and is cached.
- Engine setting (Auto / Local server / In browser). Auto uses the server if it answers, otherwise the in-browser engine; the player shows which one is reading (e.g. "Browser · WebGPU", "Browser · CPU (WASM) · server offline").
- WebGPU output check (NaN, silence, clipping): on failure Kokoro switches to WASM and remembers it for this device.
- In-browser model loads only when used, only in the offscreen document, and unloads after an idle time (default 5 min). Popup: Force CPU (WASM), unload time, "Clear browser model cache".
- Vendored kokoro-js 1.2.1 and ONNX Runtime Web (~23 MB) with licenses and checksums in `extension/vendor/README.md`; lint verifies them.
- `AGENTS.md` with the project's working rules, commands and conventions for AI coding agents and humans; `CLAUDE.md` and `.cursor/rules/project.mdc` point to it.
- Lite server mode: `./server/kokoro.sh setup-lite` and `start lite`. A small CPU server (`server/lite/kokoro_lite.py`, int8 ONNX via kokoro-onnx) with the same API, ~270 MB instead of ~6 GB, no sudo, ~200–400 MB RAM, unloads when idle. The extension works with it unchanged.
- Start reading anywhere: Alt+click any text, or right-click → "Read from here".
- Clickable progress bar in the floating player to jump through the text.
- Voice preview button (▶) in the popup.
- Finds the main article on pages without `<article>`/`<main>`, so menus, sidebars and footers aren't read.
- Citation and footnote markers like `[1]`, `[2, 3]` and `[citation needed]` are skipped.

## [0.2.0] - 2026-12-06

### Added
- Highlight the sentence being read on the page (CSS Custom Highlight API, no DOM changes), in a colour of your choice, with optional follow-along scrolling.
- Options menu (⚙) in the floating player: highlight colour, follow-along, voice.
- Popup: Read / Stop buttons, highlight colour, button corner (left/right), dark mode.
- Reads the newest AI reply on ChatGPT, Claude, Gemini, DeepSeek and Perplexity when nothing is selected (`config/siteSelectors.js`, falls back to the page).
- Alt+Shift+R stops reading.
- `server/scripts/test-tts.sh` (health, voices, PCM, streaming, `--play`) and `server/scripts/benchmark.py`, with results in `docs/benchmarks.md` (GPU and CPU).
- CI workflow running `npm test` and `npm run lint` on Node 20 and 22.
- `docs/learning-notes.md` and screenshots.

### Changed
- One sentence per request (40–250 characters): faster first audio, sentence-by-sentence highlight and prev/next.
- The server unloads the model after 5 idle minutes by default (`MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS=300`), freeing ~730 MB of GPU memory.
- The offscreen audio page closes 3 s after reading ends instead of after Chrome's 30 s.
- README rewritten as a full quick-start guide for new machines.

## [0.1.0] - 2026-12-05

### Added
- Repository scaffold: license, README, changelog, .gitignore.
- `server/scripts/check-gpu.sh` to verify Docker GPU access.
- Docker Compose files for the Kokoro-FastAPI server (GPU and CPU, pinned to v0.10.0, localhost-only) and `server/.env.example`.
- `server/kokoro.sh`: one script to start, stop, check and tail the server, in Docker or venv (no Docker) mode. `stop` frees the port and GPU memory.
- `docs/server-guide.md`: how to set up, run and stop the server.
- `docs/architecture.md`: architecture and internals, with measured resource use and the audio format decision (raw PCM streaming).
- Chrome extension (MV3): floating player on every page, Alt+R, right-click "Read with Kokoro", popup with server status, voice and speed. Streams raw PCM and plays it gaplessly with the Web Audio API.
- `extension/lib/textCleaner.js` and `chunker.js` with `node:test` unit tests (`npm test`).

### Changed
- `kokoro.sh stop` also deletes leftover audio temp files created by the built-in web player.
