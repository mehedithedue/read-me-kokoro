# AGENTS.md

Instructions for AI coding agents (Claude Code, Cursor, Codex, Copilot…) and
for humans working on this repo. `CLAUDE.md` and `.cursor/rules/` only point
here, so this is the single source of truth.

## What this project is

Read Me, Kokoro: a free, private, open-source Speechify alternative. A Chrome
extension reads web pages and AI chat replies aloud with the Kokoro-82M
text-to-speech model, running on the user's own machine. Public portfolio
project: code quality, docs and commit history matter.

**One extension, one HTTP API, three engines:**

| Engine | Where it runs | Code |
|---|---|---|
| GPU | Local server, ONNX Runtime CUDA, fp32 model, misaki English | `server/kokoro_reader/engines/onnx.py` (device cuda) |
| Lite | Local server, ONNX Runtime CPU, fp16 (or int8/fp32) model, espeak-ng | `server/kokoro_reader/engines/onnx.py` (device cpu) |
| Browser | Inside Chrome (kokoro-js), WebGPU then WASM | `extension/engines/`, `extension/vendor/` |

Every run mode must keep working: lite, gpu, Docker, legacy Kokoro-FastAPI venv, browser.
**No PyTorch anywhere**: running a model only needs a runtime (ONNX Runtime).

## Commands

```bash
npm test                          # JS unit tests (node:test, no dependencies)
npm run lint                      # syntax, manifest refs, no secrets/audio/weights tracked
./kokoro-reader setup [--engine auto|gpu|lite]   # one-time install, no sudo
./kokoro-reader start [--engine auto|gpu|lite] [--docker]
./kokoro-reader stop              # must free RAM, VRAM and the port
./kokoro-reader status | doctor | logs -f | voices | benchmark
./server/kokoro.sh ...            # thin wrapper (+ legacy Kokoro-FastAPI venv mode)
./server/scripts/test-tts.sh      # smoke-test whichever server is running
(cd server && uv run pytest)      # server unit tests (fake engine, no model)
(cd server && KOKORO_TEST_URL=http://127.0.0.1:8880 uv run pytest tests/test_contract.py)  # API contract, any server
python3 server/scripts/benchmark.py --label "<name>"
```

Run `npm test && npm run lint` before every commit.

## Layout

```
extension/          MV3 Chrome extension, plain JS, NO build step
  background.js     stateless service-worker router (Chrome kills it when idle)
  offscreen.js      fetches + plays audio (Web Audio, gapless, 20 s lookahead)
  content.js        page text, floating player, sentence highlight; owns reading state
  engines/          serverEngine (our API) + browserEngine/browserWorker (kokoro-js)
  vendor/           bundled third-party JS/WASM; checksums + licenses in vendor/README.md
  lib/              pure logic (textCleaner, chunker, textLocator, settings, engines), unit-tested
  config/siteSelectors.js   where AI chat sites put their replies
kokoro-reader(.cmd) CLI launchers (stdlib Python, any OS)
server/             kokoro_reader/ (app, engines, cli), tests/, kokoro.sh, docker-compose.yml (lite/gpu profiles), scripts/
docker/             Dockerfile.lite, Dockerfile.gpu (non-root, healthcheck, models on /data)
tests/              node:test files for extension/lib
tools/              lint.mjs, make-icons.py
docs/               architecture, server guide, benchmarks, learning notes
```

## Working rules

1. **One step at a time.** Finish, test, commit, then stop and wait for the
   user to say "next". Never jump ahead.
2. **Explain before installing.** Before any command that installs software,
   uses sudo or changes system settings, say in one line what it does and why.
3. **Test every change** and show the result (unit tests, `test-tts.sh`,
   headless Chrome for extension behaviour).
4. **Conventional Commits** (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`,
   `ci:`, `chore:`), one logical change per commit, clear message.
5. **Never commit** secrets, `.env`, model weights, audio files, venvs or build
   outputs. Keep `.gitignore` (and `.dockerignore`) up to date; lint checks this.
6. **Debug failures yourself first**, then report in 1–2 sentences what broke
   and how it was fixed.
7. **Ask before** pushing, publishing images, creating releases, or deleting
   anything substantial.
8. **Backward compatibility:** keep existing commands working (e.g. `kokoro.sh`
   stays as a thin wrapper if a new CLI replaces it).
9. **Update `CHANGELOG.md`** (Keep a Changelog, "Unreleased") with each change.

**Checkpoint format** at the end of each step:
✅ Done · 🧪 How to verify it yourself · 🧠 Concept learned (one sentence, also
add it to `docs/learning-notes.md`) · ➡️ Next step.

## Writing style (messages and docs)

The user finds long text hard to follow. Keep messages short, use numbered
steps and tables, give exact commands and click paths, and explain each new
concept in 1–3 plain-English sentences. Docs are written for non-developers
first.

## Code conventions

- **Extension:** plain JavaScript, no frameworks, no bundler. Content scripts
  can't `import`, so shared files attach to `globalThis` (e.g. `KokoroText`)
  and also `module.exports` for node:test.
- **MV3 forbids remote code:** any library (JS or WASM) is vendored inside
  `extension/`, pinned, with its license noted next to it.
- **Pure logic in `extension/lib/`** with unit tests; DOM/Chrome glue stays thin.
- **Server:** both engines speak the same API — `POST /v1/audio/speech`
  (streamed raw PCM, 24 kHz, 16-bit mono), `GET /v1/audio/voices`,
  `GET /health`. The extension must not care which engine answers.
- **Security:** servers bind to `127.0.0.1` by default. Anything wider needs an
  explicit setting AND an API key.
- **Resources:** load models lazily, unload when idle, and make `stop` free
  everything (process groups, verify port + GPU memory afterwards).
- **Never write audio to disk.** Audio streams through memory only.
- Python: standard library first; pin exact versions (`server/pyproject.toml` + `uv.lock`).
- Model files are never in the repo: they live in the per-user data folder
  (`kokoro_reader/models.py`, list + checksums in `models.json`).
- `server/kokoro_reader/cli.py` (and `models.py`) must stay **standard library only and Python 3.9+**:
  it runs before anything is installed, on Linux, macOS and Windows.

## Testing notes and gotchas

- Headless Chrome e2e: `--remote-debugging-pipe --enable-unsafe-extension-debugging`
  + CDP `Extensions.loadUnpacked`. Headless Chrome has no WebGPU adapter;
  test WebGPU in a visible window with a temporary profile.
- `pkill -f pattern` can match the shell running it. Use `pkill -f "[p]attern"`
  and don't put the pattern text in the same command line.
- The gpu extra pins the NVIDIA libraries (CUDA 12.6, cuDNN 9.10) tested on Pascal;
  ONNX Runtime must use `cudnn_conv_algo_search=DEFAULT` (HEURISTIC was 1.7× slower).
- Legacy: Kokoro-FastAPI is pinned to v0.10.0 with torch 2.8.0+cu126: newer CUDA
  builds dropped Pascal (GTX 10xx) kernels.
- Chrome closes an `AUDIO_PLAYBACK` offscreen document after 30 s of silence.
