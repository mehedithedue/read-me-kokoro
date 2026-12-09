# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- `kokoro-reader setup` (default `auto`): if an NVIDIA GPU is found, it asks before downloading ~2.5 GB of CUDA libraries; answering no (the default) installs lite. Pass `--engine gpu` to skip the question. Non-interactive runs install lite and print how to get the GPU engine.
- README Quick start: shows `setup`/`start --engine lite` as the recommended path, and GPU as a separate opt-in.
- README: step-by-step Chrome “Load unpacked” instructions (Developer mode, select the `extension/` folder, pin, shortcuts).

### Added
- Q&A sites (Stack Overflow, Ask Ubuntu, Super User, Server Fault, MathOverflow and every *.stackexchange.com site): reads the title, the question and each answer in order ("Answer 2, accepted."), and skips votes, comments, menus and sidebars. On a typical page: 30 sentences instead of 111. Alt+click inside an answer starts there.
- Section breaks in the chunker: a short last sentence is never glued to the next part, so a sentence (and its highlight) never spans two answers.
- Animated demo at the top of the README (`docs/screenshots/demo.gif`, 120 KB), recorded by `node tools/screenshots.mjs demo` (frames only, never audio).

## [2.0.0] - 2026-12-07

First public release, as **Read Me, Kokoro**: three engines behind one API (GPU and Lite on ONNX Runtime with no PyTorch, plus in-browser), Docker images, one command for everything, and a keyboard- and screen-reader-friendly player.

### Changed
- **New name: Read Me, Kokoro** (repository `read-me-kokoro`). 61 other GitHub projects are called "kokoro-reader". The `kokoro-reader` command, data folders and Docker images keep their names, so existing installs keep working.
- **No more PyTorch.** The gpu engine now runs the same ONNX model as lite, on ONNX Runtime's CUDA provider (`engines/onnx.py`, one engine for both). GTX 1060: first audio 0.41 s, 14× real time, 1.4 GB GPU memory (was 1.95 GB), install 2.9 GB (was 6.1 GB), Docker image 5.2 GB (was 10.4 GB). It refuses to start rather than silently falling back to the CPU.
- English pronunciation on the gpu engine still comes from misaki (with spaCy, no PyTorch); lite uses espeak-ng through misaki's mapping, and is a little faster (4–5× real time).
- One model folder for both engines (`models/onnx`); files from `models/lite` are moved, not downloaded again. The old PyTorch files in `models/gpu` are no longer used (`kokoro-reader cache clear` removes them).
- macOS/Apple Silicon: the gpu engine is NVIDIA-only now; Macs use lite.

### Added
- Next / previous sentence shortcuts: **Alt+.** and **Alt+,** (change them at `chrome://extensions/shortcuts`).
- Keyboard control in the player: Space or K pause/resume, ←/→ previous/next sentence, Esc stop and close; the progress bar is a focusable slider.
- Screen-reader support: every player button and colour swatch has a label, the status line is announced, the pause button says Pause/Resume, visible focus rings.
- Cleaner speech for AI answers: emojis (with skin tones, families, keycaps) are dropped, → / -> / ⇒ are read as "to", a lone & as "and", bullet and check-mark symbols are skipped.
- `kokoro-reader uninstall`: lists and removes the model files, both engines, logs and the Docker images and volume (asks first, `-y` to skip).

### Fixed
- CI: the CLI's Python 3.9 check runs on Ubuntu 24.04 (Ubuntu 26.04 runners don't offer Python 3.9).
- The player's voice list showed only "server offline" when no server was running; it now lists the in-browser engine's voices (Engine: Auto or In browser).
- Lite server failed to start from source: the load-time warm-up ran an event loop inside the server's own. It now runs in its own thread.

### Earlier work in this release

The first version of the shared server, Docker images and CLI. (Its PyTorch gpu engine was replaced by the ONNX one above before release.)

#### Added
- GitHub Actions CI: JS tests + lint, server unit tests, the `kokoro-reader` command on Linux/macOS/Windows (Python 3.9), and the lite image built for amd64 + arm64 and contract-tested.
- `docs/roadmap.md`: what's next (smaller GPU engine without PyTorch, content rules, side panel, options page, Bangla engine…); FAQ on PyTorch, Docker sizes and Bangla in `docs/engines.md` and the README.
- `docker/Dockerfile.gpu`: the gpu engine image (PyTorch 2.8 + CUDA 12.6, works on Pascal GTX 10xx and newer), non-root, healthcheck; PyTorch's compiled CUDA kernels are cached on the data volume.
- `server/docker-compose.yml` with `lite` and `gpu` profiles replaces the two Kokoro-FastAPI compose files; `kokoro-reader start --docker` builds and runs our own images (read-only filesystem, `no-new-privileges`, port on 127.0.0.1 unless `KOKORO_BIND` + an API key are set).
- `docker/Dockerfile.lite`: the lite engine as a 446 MB image (python:3.12-slim + the locked venv), multi-stage, non-root user (uid 10001), `HEALTHCHECK`, model on a `/data` volume (downloads once, checksum-verified). amd64 tested; every dependency has an arm64 wheel. `.dockerignore` lets only the server package into the build.
- `docs/engines.md`: a plain-English guide to every engine and run mode, and why each exists. README rewritten with fresh screenshots (generated by `tools/screenshots.mjs` on an original demo page). Architecture doc: v2 overview and sections on engines, the shared server, the CLI, model storage, the in-browser engine and engine selection.
- Model files live in the OS per-user data folder (`~/.local/share/kokoro-reader`, `~/Library/Application Support/kokoro-reader`, `%LOCALAPPDATA%\kokoro-reader`; `KOKORO_DATA_DIR` overrides). Both engines download on first use with progress, from a manifest (`models.json`) of sizes and SHA-256 checksums pinned to one source revision; old copies are reused. `kokoro-reader cache [clear]`; `doctor` verifies every checksum.
- `kokoro-reader` command (repo root; `kokoro-reader.cmd` on Windows), standard-library Python so it works on any OS before anything is installed: `setup`, `start` (`--engine auto|gpu|lite`, `--docker`, `--port`, `--host`, `--api-key`, `--foreground`), `stop`, `status`, `logs`, `doctor`, `voices`, `benchmark`. `auto` picks the GPU engine on machines with an NVIDIA/Apple GPU, else lite. `doctor` checks Python, uv, disk, GPU and driver, both engines (model checksums, PyTorch sees the GPU), Docker + NVIDIA toolkit and the port, with a fix for each problem.
- API contract tests (`server/tests/test_contract.py`) that check any running server: lite, gpu, legacy Kokoro-FastAPI, or a VPS with an API key.
- Shared server app (`server/kokoro_reader/`, FastAPI): one HTTP API in front of two engines, **lite** (ONNX Runtime, CPU) and **gpu** (the official `kokoro` package on PyTorch, CUDA → Apple MPS → CPU). Same routes for both; a fake-engine test suite (`server/tests/`) checks the API contract.
- `/health` now reports `engine`, `device`, `model_precision`, `model_loaded`, `run_mode` and `version`, so the player can show e.g. "Lite · CPU · Source".
- mp3 output (`response_format: "mp3"`, OpenAI's default) next to raw PCM, streamed on both engines.
- API key (`--api-key` / `KOKORO_API_KEY`, sent as `Authorization: Bearer` or `X-API-Key`). The server refuses to listen beyond 127.0.0.1 without one. CORS only allows browser extensions and localhost.
- Dependencies pinned in `server/pyproject.toml` + `uv.lock`; the GPU extra pins torch 2.8.0+cu126 (last build with Pascal / GTX 10xx support) and bundles espeak-ng and the spaCy English model, so nothing is installed system-wide.

#### Changed
- `server/kokoro.sh` is now a thin wrapper around `kokoro-reader` (same commands, plus `setup-gpu` and `doctor`). Its Kokoro-FastAPI venv mode is deprecated; the gpu engine replaces it. espeak-ng no longer needs `sudo apt install`.
- Lite mode downloads the **fp16** model by default (`setup-lite [fp16|int8|fp32]`, `KOKORO_LITE_PRECISION`): on a Ryzen 3600 it is 25% faster than int8 at the same quality (both ~2 dB from fp32; another voice is 5.5 dB). `server/scripts/compare_precision.py` measures speed, RAM and quality, and `--listen` plays them blind.
- Lite mode now runs on the shared app (`python -m kokoro_reader --engine lite`); `server/lite/kokoro_lite.py` and its requirements file are replaced by it. Commands are unchanged.

#### Fixed
- `kokoro-reader start` crashed when `server/.env` also set `KOKORO_PORT` or `KOKORO_API_KEY`.
- The lite engine now speaks once while loading, so a broken pronunciation library fails at start, not on the first sentence.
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
