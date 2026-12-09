# Learning notes

Concepts picked up while building Read Me, Kokoro, in the order they came up,
one or two plain sentences each.

## Running AI models locally

- **Detecting a GPU ≠ wanting a 2.5 GB install.** `nvidia-smi` finding a laptop GPU (even a small T500) used to auto-install CUDA wheels. Large optional downloads should ask, with the default answer installing the small path.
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

- **Load unpacked.** Until an extension is on the Chrome Web Store, users install it by pointing Chrome at a local folder (`chrome://extensions` → Developer mode → Load unpacked). The path must be the folder that contains `manifest.json` (`extension/`), not the repo root.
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

- **Run the car, don't download the factory.** For inference you only need a runtime (ONNX Runtime) and the model; a training framework like PyTorch brings gigabytes you never use.

- **Execution providers.** ONNX Runtime runs the same model file on different hardware by swapping the *provider* (CPU, CUDA, …). Always check which provider a session really got: it falls back to the CPU silently.
- **Tuning beats hardware.** One cuDNN setting (`DEFAULT` instead of `HEURISTIC` algorithm search) made the GPU engine 1.7× faster and halved its memory.
- **Same folder, two packages.** `onnxruntime` and `onnxruntime-gpu` both install a folder called `onnxruntime`; uv `conflicts` keeps them out of the same environment.

## In-browser AI

- **WebGPU vs WebAssembly.** WebGPU lets a web page run math on the graphics card; WebAssembly runs compiled code on the CPU. The in-browser engine tries WebGPU first and falls back to WebAssembly.
- **Quantization isn't always faster.** The 8-bit model is 3× smaller but ran 3× *slower* than full precision in WebAssembly in Chrome, so the browser engine uses fp32.
- **Cross-origin isolation** (COOP + COEP headers) unlocks `SharedArrayBuffer`, which WebAssembly needs for multiple threads: 0.6× → 1.4× real time here.
- **Extensions can't load remote code** (Manifest V3), so the engine's JS and WASM ship inside the extension; the model weights are data, so they can be downloaded.
- **One process for the model.** Chrome runs each tab and the extension in separate processes; keeping the model in the single offscreen document means it's loaded once, not once per tab.

## Engineering practice

- **Accessibility is part of the feature.** A reading tool is used by people with low vision: icon-only buttons need `aria-label`, status changes need a live region, and everything must work from the keyboard.
- **`\p{Extended_Pictographic}`** matches emojis in JavaScript regexes (with the `u` flag); skin tones, zero-width joiners and keycaps have to be removed with them.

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

## Interview talking points

Short answers to questions this project invites. Each one is backed by code,
a test or a measurement in this repo.

| Question | Answer in one breath |
|---|---|
| What did you build? | A free, private Speechify alternative: a Chrome extension that reads web pages and AI answers aloud with an 82M-parameter voice model running on the user's own computer. |
| Hardest bug? | A listener pressing Stop left a streaming generator holding the engine lock forever. I moved synthesis to a worker thread with a cancel flag and a bounded queue, and tested it directly because the test client can't simulate a disconnect. |
| Why three engines? | No single engine is both the fastest and the smallest. GPU (PyTorch) is fastest, Lite (ONNX Runtime) runs on any CPU in ~380 MB, In-browser needs no install. One interface (`load`, `unload`, `voices`, `synthesize`) means the extension doesn't care which answers. |
| How do you know it works? | 13 API contract tests run against every mode (source, Docker, legacy, GPU, Lite, with and without an API key), plus unit tests and CI on three operating systems. |
| A decision backed by data? | Lite defaults to fp16, not int8: int8 was *slower* (3.0× vs 3.8× real time) on a CPU without VNNI, and both sounded the same (measured with a DTW log-mel distance). |
| Security? | Binds to 127.0.0.1; any wider address needs an API key (constant-time compare); CORS only for extensions and localhost; secrets passed by environment, never on the command line; containers run non-root and read-only. |
| What would you change? | The GPU engine pulls in all of PyTorch (~6 GB) just to run the model. ONNX Runtime on CUDA could cut that to ~1.5–2 GB; it's the first item on the roadmap. |
| Supply chain? | Every model file is pinned and SHA-256 verified before use; vendored browser libraries have checksums that lint checks; Python deps are locked with uv. |
