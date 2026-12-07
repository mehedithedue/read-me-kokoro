# Learning notes

Concepts picked up while building Kokoro Reader, in the order they came up,
one or two plain sentences each.

## Running AI models locally

- **NVIDIA Container Toolkit.** Docker containers can't see the GPU by default. The toolkit adds an `nvidia` runtime that mounts the GPU device and the host's driver into the container (`--gpus all`).
- **Docker Desktop vs Docker Engine on Linux.** Docker Desktop runs containers inside a VM, which can't reach the GPU. For GPU work, use the native engine (`docker-ce`).
- **Pinning versions.** An image tag like `v0.10.0`, or a lockfile like `uv.lock`, freezes exact versions, so the setup can't change under you. `:latest` can change on every pull.
- **Why a GPU image is 12.8 GB.** Almost all of it is CUDA libraries and PyTorch (≈5 GB) that support many GPU generations. The Kokoro model itself is only 327 MB.
- **CUDA compute capability.** Each GPU generation has a feature level (GTX 1060 = 6.1). PyTorch ships pre-compiled kernels per level. CUDA 12.8+ builds dropped Pascal, so we pin the CUDA 12.6 build, whose `sm_60` kernels run on any 6.x card.
- **A model is just weights plus code.** Kokoro-82M is 81.8 M numbers (327 MB as float32). A "voice" is a small 510×256 table of style numbers that colours the same model, which is why 72 voices cost almost nothing.
- **Text → speech pipeline.** Text → phonemes (sound symbols, via misaki/espeak-ng) → tokens → the model predicts duration, pitch and energy → a vocoder builds the waveform (24,000 samples per second).
- **Warmup.** The first GPU run is slow because CUDA has to pick and load kernels. Running a throw-away sentence at startup makes the first real request fast.
- **Real-time factor (RTF).** Generation time ÷ audio length. 0.06 means 17× faster than real time. Below 1.0 is fast enough to stream.
- **Idle unload.** Freeing the model after a few idle minutes gives back GPU memory (850 → 116 MB). The CUDA context stays, so reloading takes ~2 s, not a full restart.

## Processes and resources

- **Process groups.** `setsid` starts the server as the leader of its own group. `kill -- -PGID` then stops it *and* every child process, so nothing hidden keeps holding the GPU or the port.
- **SIGTERM vs SIGKILL.** SIGTERM is a polite "please exit" that the program can clean up after. SIGKILL can't be caught. Try polite first, force after a timeout.
- **The driver frees VRAM when a process dies,** even after SIGKILL, because the GPU memory belongs to the process's CUDA context.
- **RSS is not "memory the app allocated".** It includes every shared library mapped into the process, which is why a 327 MB model shows ~1.7 GB of RSS.
- **PyTorch's caching allocator** keeps freed GPU memory reserved for reuse. It's not a leak; it's released when the process ends.
- **Binding to 127.0.0.1.** A server with no auth must listen only on loopback, so nothing on the network can reach it.

## Web and Chrome extensions

- **Manifest V3 service workers** are event-driven and get shut down after ~30 s idle. Never keep state in them; treat them as message routers.
- **Offscreen documents** are hidden extension pages with a DOM. In MV3 they're the only way to play audio from the background. An `AUDIO_PLAYBACK` one closes after 30 s of silence.
- **Content scripts** run inside web pages but in an isolated JavaScript world. They can't use `import`, so shared code is loaded as plain scripts listed in the manifest.
- **Shadow DOM** gives the floating player its own private CSS: the page can't restyle it, and it can't leak styles into the page.
- **Host permissions** let the extension's own pages call `http://127.0.0.1:8880`. Websites can't, which keeps the local server private.
- **Streaming with `fetch`.** `response.body.getReader()` hands over bytes as they arrive, so playback can start before the whole answer exists.
- **Web Audio scheduling.** `AudioBufferSourceNode.start(time)` on the audio clock is sample-accurate, so pieces scheduled back-to-back play with no gaps. Suspending the `AudioContext` pauses everything at once.
- **Raw PCM vs MP3.** Compression trades CPU for size. Between two programs on the same computer, uncompressed PCM is faster and cheaper (307 ms vs 367 ms per sentence).
- **Backpressure.** Don't produce faster than the consumer needs: the player only fetches ahead while less than ~20 s of audio is queued.
- **CSS Custom Highlight API.** `CSS.highlights.set(name, new Highlight(range))` paints text without touching the page's HTML, so it can't break a site.
- **`Intl.Segmenter`** is the browser's built-in sentence splitter. It still needs help with abbreviations like "Dr." and initials.
- **Chunking for TTS.** About one sentence per request gives the fastest first audio and natural points for highlight, skip and pause.

## Server design

- **One interface, many engines.** The HTTP routes, audio formats, security and idle unload are written once (`app.py`); an engine only has to `load`, `unload`, list `voices` and `synthesize`. Adding an engine can't break the API.
- **Streaming + disconnects.** With a streamed response, the server must notice when the listener hangs up, or it keeps working (and holding the engine) for nobody. A worker thread that checks a "cancelled" flag between pieces fixes that.
- **Fail before you send 200.** Once a streaming response starts, the status code is already sent. Making the first audio piece *before* answering means errors become a real HTTP 500.
- **"Unload" on a GPU** frees the model's VRAM (1.9 GB → 0.1 GB here); the leftover is the CUDA context, which lives as long as the process.

- **Quantization depends on the CPU.** int8 only runs faster when the CPU has fast 8-bit math (VNNI); without it, int8 just saves space. Here fp16 (stored at half size, computed in fp32) was the sweet spot. Measure on real hardware instead of assuming.
- **Contract tests** check the promises an API makes (fields, formats, errors) against whatever server is running, so a new engine or run mode proves itself with one command.
- **Measuring "sounds the same".** Compare spectrograms after aligning them in time (DTW), and include a yardstick (a different voice) so the number means something.

- **Zombie processes.** A child process that has exited stays in the process table until its parent "reaps" it (`poll()`/`wait()`), and `kill(pid, 0)` still says it's alive. Always check your own children with `poll()`.
- **Secrets stay out of command lines.** Any user on the machine can read every process's arguments (`ps`), so the API key is passed to the server through an environment variable instead.

- **Pin and verify downloads.** A manifest with each file's size and SHA-256, tied to one exact source commit, means a model can't silently change or arrive corrupted, and the same files come down on every machine.
- **OS data folders.** Each OS has a standard per-user place for app data (XDG on Linux, Application Support on macOS, LocalAppData on Windows); using it keeps big files out of the code folder and lets every run mode share them.

- **Multi-stage Docker builds.** Build tools (uv, caches) stay in a first stage; the final image copies only the finished venv, so it's smaller and has less to attack.
- **Non-root containers.** If something breaks out of the server, it's an ordinary user (uid 10001), not root. The data folder is the only place it can write.
- **Inside a container, 0.0.0.0 is normal.** The container's network is private; *publishing* the port (`-p 127.0.0.1:8880:8880`) decides who can reach it.

- **Compose profiles.** One compose file can describe several services and start only the ones whose profile you name (`--profile lite`), instead of keeping near-duplicate files.
- **A quiet build isn't a stuck build.** Exporting a 10 GB image layer takes minutes of pure disk work with no network traffic; `--progress=plain` shows which step is really running.

## In-browser AI

- **WebGPU vs WebAssembly.** WebGPU lets a web page run math on the graphics card; WebAssembly runs compiled code on the CPU. The in-browser engine tries WebGPU first and falls back to WebAssembly.
- **Quantization isn't always faster.** The 8-bit model is 3× smaller but ran 3× *slower* than full precision in WebAssembly in Chrome, so the browser engine uses fp32.
- **Cross-origin isolation** (COOP + COEP headers) unlocks `SharedArrayBuffer`, which WebAssembly needs for multiple threads: 0.6× → 1.4× real time here.
- **Extensions can't load remote code** (Manifest V3), so the engine's JS and WASM ship inside the extension; the model weights are data, so they can be downloaded.
- **One process for the model.** Chrome runs each tab and the extension in separate processes; keeping the model in the single offscreen document means it's loaded once, not once per tab.

## Engineering practice

- **AGENTS.md** is a plain Markdown file that AI coding tools read before working on a repo. One shared file (with small pointers for Claude Code and Cursor) keeps every tool following the same rules.

- **Conventional Commits** (`feat:`, `fix:`, `docs:`, `chore:`, `ci:`) make history readable and changelogs easy.
- **Test the logic without the browser.** Text cleaning, chunking and locating are pure functions, so `node:test` covers them in milliseconds. A headless Chrome test then covers the real wiring.
- **Measure before deciding.** The audio format, the chunk size and the idle timeout were all chosen from measured numbers, not guesses.

---

## Interview talking points

1. **Architecture.** A Manifest V3 extension talks to a local OpenAI-compatible TTS server over loopback. The service worker is a stateless router, the page owns the reading position, and a hidden offscreen document owns playback. Each part lives exactly as long as it needs to, which is what MV3's lifecycle forces you to design for.
2. **Latency.** I split text into sentence-sized chunks and stream each as raw PCM, scheduled gaplessly on the Web Audio clock. Time to first audio is ~0.3 s on a 2016 GTX 1060, and generation runs 17× faster than real time, so the player stays ahead with a small lookahead (backpressure) instead of generating everything up front.
3. **Trade-offs.** PCM over MP3: 3× more bytes but ~17% less server CPU and 60 ms faster per sentence, and bytes are free on loopback. For a remote VPS I'd switch to Opus. Local over cloud: privacy, zero cost and no limits, at the price of a one-time ~5 GB install. CPU-only still works at 3× real time.
4. **Resource discipline.** One command frees everything (process-group kill plus a verification step), the model unloads after 5 idle minutes (850 → 116 MB VRAM), the audio page closes when idle, and highlighting uses the CSS Highlight API instead of mutating the DOM. Every claim is backed by a measurement in the docs.
5. **What I'd improve next.** Word-level highlighting from the model's timestamps; running Kokoro in the browser with kokoro-js on WebGPU to remove the server; an agentic "summarise then read" mode for very long answers; Firefox support; and Playwright-based extension tests in CI.
