# Roadmap

What v2.0.0 includes, and what is planned next. Each item is small enough to
be one pull request.

## Done in v2.0.0

| | |
|---|---|
| Three engines, one API | GPU (ONNX Runtime, CUDA), Lite (ONNX Runtime, CPU), In-browser (kokoro-js, WebGPU → WASM); **no PyTorch** |
| Own server | `server/kokoro_reader/`: streaming, cancel on Stop, API key, CORS, idle unload |
| `kokoro-reader` command | setup, start, stop, status, logs, doctor, voices, cache, benchmark; Linux/macOS/Windows |
| Verified model downloads | per-user data folder, SHA-256 checked, pinned versions |
| Docker | `docker/Dockerfile.lite` (538 MB), `docker/Dockerfile.gpu` (5.2 GB), one compose file with profiles |
| Free the space | `./kokoro-reader uninstall`: models, engines, Docker images and volume |
| Tests | 28 JS + 29 server unit tests, 13 API contract tests run against every mode |
| CI | GitHub Actions: tests, lint, CLI on Linux/macOS/Windows, lite image for amd64 + arm64 |
| Docs | README, [engines](engines.md), [architecture](architecture.md), [server guide](server-guide.md), [benchmarks](benchmarks.md), [learning notes](learning-notes.md) |

## Next

| # | Feature | Why |
|---|---|---|
| 1 | Better text handling: headings, lists, tables, code, links, math, emojis, numbers | Reads AI answers more naturally ("Step 1", skip code blocks, say "20 percent") |
| 2 | Side panel reader (`chrome.sidePanel`) with click-to-jump | Read along in a clean view, jump to any sentence |
| 3 | Options page: engine, idle time, cache, server URL + API key | Use one VPS server from every device |
| 4 | On-page highlight on/off, more player controls | Some people prefer no highlight |
| 5 | Desktop / tray app | Start and stop the server without a terminal |
| 6 | Release workflow (zip for the Chrome Web Store, images on GHCR) | One-click install for non-developers |
| 7 | Bangla (and other languages Kokoro lacks) as an extra engine | Kokoro was trained on 8 languages; Bangla needs another model, e.g. Meta MMS-TTS (non-commercial licence) |
| 8 | Blind listening test across engines | Check pronunciation differences by ear |
