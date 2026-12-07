# Read Me, Kokoro — Architecture and Internals

This document explains how Read Me, Kokoro works on the inside: every part,
every process, and what it costs your computer to run. It's written in plain
English. When a technical word shows up, it gets explained right there.

> **Status (v2.0.0).** v2 added **three engines** behind one API
> (GPU, Lite, In-browser), our own server (`server/kokoro_reader/`), the
> `kokoro-reader` command, and verified model downloads. Those parts are
> described in **sections 0 and 9–14**. Sections 2–7 describe the original
> Kokoro-FastAPI server in detail; it still works as the *legacy* mode, and
> most of what they explain (streaming, PCM, the model, resources) applies to
> the new engines too.

All numbers in this document were measured on the development machine unless
they say *estimate*:

| Part | Dev machine |
|---|---|
| CPU | AMD Ryzen 5 3600: 6 cores, 12 threads |
| RAM | 32 GB |
| GPU | NVIDIA GTX 1060 6 GB (Pascal, compute capability 6.1) |
| OS | Ubuntu 24.04, kernel 7.0, NVIDIA driver 580 |
| Server | v2: `kokoro_reader` gpu + lite engines; sections 2–7: Kokoro-FastAPI v0.10.0 (venv mode) |

---

## Contents

0. [v2 at a glance: three engines, one API](#0-v2-at-a-glance-three-engines-one-api)
1. [System topology and high-level architecture](#1-system-topology-and-high-level-architecture)
2. [Build, install and packaging pipeline](#2-build-install-and-packaging-pipeline)
3. [Runtime: boot sequence and shutdown](#3-runtime-boot-sequence-and-shutdown)
4. [Internal mechanics and data flow](#4-internal-mechanics-and-data-flow)
5. [Storage, files and disk I/O](#5-storage-files-and-disk-io)
6. [Hardware and PC resource use](#6-hardware-and-pc-resource-use)
7. [Failure modes, bottlenecks and observability](#7-failure-modes-bottlenecks-and-observability)
8. [Glossary](#8-glossary)
9. [Engines: the one interface they share](#9-engines-the-one-interface-they-share)
10. [The shared server app](#10-the-shared-server-app)
11. [The kokoro-reader command](#11-the-kokoro-reader-command)
12. [Model files: where, how, verified](#12-model-files-where-how-verified)
13. [The in-browser engine](#13-the-in-browser-engine)
14. [How the extension picks an engine](#14-how-the-extension-picks-an-engine)

---

## 0. v2 at a glance: three engines, one API

```mermaid
flowchart LR
  subgraph Chrome["Chrome"]
    direction TB
    CS["content.js<br/>text, player, highlight"]
    SW["background.js<br/>service worker: routing"]
    POP["popup<br/>engine, voice, settings"]
    subgraph OFFD["offscreen document (one per browser)"]
      OFF["offscreen.js<br/>pickEngine() · gapless playback"]
      SE["engines/serverEngine.js<br/>HTTP + PCM stream"]
      BE["engines/browserEngine.js"]
      WK["browserWorker.js (module worker)<br/>kokoro-js + ONNX Runtime Web<br/>WebGPU → WASM"]
      OFF --> SE
      OFF --> BE --> WK
    end
    CS <--> SW <--> OFF
    POP <--> SW
  end

  subgraph PC["Your PC (127.0.0.1:8880 by default)"]
    direction TB
    CLI["kokoro-reader CLI<br/>setup · start · stop · status · doctor"]
    subgraph SRV["python -m kokoro_reader (one process)"]
      APP["app.py (FastAPI)<br/>/health · /v1/audio/voices · /v1/audio/speech<br/>API key · CORS · idle unload"]
      ENG{{"Engine interface<br/>load · unload · voices · synthesize"}}
      GPU["gpu = engines/onnx.py on CUDA<br/>ONNX Runtime + NVIDIA libs<br/>fp32 · misaki English"]
      LITE["lite = engines/onnx.py on CPU<br/>ONNX Runtime<br/>fp16/int8/fp32 · espeak-ng"]
      APP --> ENG
      ENG --> GPU
      ENG --> LITE
    end
    DATA[("~/.local/share/kokoro-reader/models<br/>(per-user data folder)")]
    CLI -. starts / stops .-> SRV
    GPU -. reads .-> DATA
    LITE -. reads .-> DATA
  end

  SE -->|"POST /v1/audio/speech → raw PCM stream"| APP
  NET["GitHub release (server model) · Hugging Face (browser model)<br/>first use only, SHA-256 checked"]
  NET -. download .-> DATA
  NET -. download, cached by Chrome .-> WK
```

**The one rule that holds it together:** every engine produces the same thing,
**24 kHz mono float audio, one sentence at a time**. The server engines send
it as streamed 16-bit PCM; the in-browser engine hands it straight to the
player. So the player (`offscreen.js`) has one code path for scheduling,
highlighting and backpressure, whatever engine answered.

| Engine | Where | Library | Model file | Why it exists |
|---|---|---|---|---|
| GPU | local server | ONNX Runtime CUDA + misaki | `kokoro-v1.0.onnx` (fp32) 325 MB | fastest; best English pronunciation; ~2.9 GB install, no PyTorch |
| Lite | local server | ONNX Runtime CPU + espeak-ng | `kokoro-v1.0.fp16.onnx` 177 MB | any CPU, ~400 MB install |
| In-browser | Chrome | ONNX Runtime Web (`kokoro-js`) | `model.onnx` (fp32) 325 MB | nothing to install |

The plain-English comparison is in [engines.md](engines.md).

## 1. System topology and high-level architecture

> This section and sections 2–7 describe the **original** server
> (Kokoro-FastAPI, now the legacy mode). For v2, see sections 0 and 9–14.

### The big picture in one sentence

A Chrome extension grabs text from a web page, cleans it, cuts it into
sentences, and sends them one by one to a small speech server running on your
own PC. The server turns each sentence into audio on your graphics card and
streams it back, and the extension plays it.

### Diagram

```mermaid
flowchart LR
  subgraph Browser["Chrome (your browser)"]
    direction TB
    Page["Web page<br/>claude.ai, chatgpt.com, any site"]
    CS["content.js<br/>reads selection / last AI reply,<br/>floating player, highlight"]
    SW["background.js<br/>service worker:<br/>menu, shortcuts, message routing"]
    OFF["offscreen.html + offscreen.js<br/>PCM streaming + playback"]
    POP["popup<br/>Read/Stop + settings"]
    LIB["lib/: textCleaner, chunker,<br/>textLocator, settings"]
    Page --- CS
    CS <-->|chrome.runtime messages| SW
    POP <-->|messages| SW
    SW <-->|messages| OFF
    OFF --- LIB
  end

  subgraph PC["Your PC — loopback only (127.0.0.1)"]
    direction TB
    SH["server/kokoro.sh<br/>start / stop / status"]
    subgraph Proc["Python process (venv) or Docker container"]
      UV["uvicorn<br/>HTTP server, asyncio loop"]
      API["FastAPI app<br/>Kokoro-FastAPI v0.10.0"]
      TXT["Text pipeline<br/>normalize → split → phonemes"]
      MOD["Kokoro-82M model<br/>PyTorch"]
      ENC["Audio encoder<br/>PyAV / FFmpeg"]
      UV --> API --> TXT --> MOD --> ENC
    end
    SH -. starts / signals .-> Proc
    GPU[("NVIDIA GPU<br/>CUDA 12.6")]
    DISK[("Disk<br/>model .pth, 72 voice .pt files")]
    MOD <--> GPU
    DISK -. read once at boot .-> MOD
  end

  OFF -->|"HTTP POST /v1/audio/speech<br/>JSON in, audio stream out"| UV

  subgraph Net["Internet — only during install"]
    GH["GitHub<br/>Kokoro-FastAPI source"]
    PYPI["PyPI + download.pytorch.org<br/>Python packages"]
    HF["Hugging Face<br/>model weights"]
    GHCR["ghcr.io<br/>Docker image"]
  end
  Net -. setup only .-> PC
```

### Network boundaries

There are three boundaries, and text only ever crosses the first one:

1. **Browser ↔ local server.** Plain HTTP over `127.0.0.1` (loopback). Loopback
   traffic never leaves your computer and never touches the network card.
   The server is bound to `127.0.0.1` on purpose, because it has no password
   by default.
2. **Your PC ↔ your LAN.** Closed. Nothing on your Wi-Fi can reach port 8880.
3. **Your PC ↔ the internet.** Only used while *installing* (downloading
   code, packages and model weights). At runtime, no text and no audio go to
   the internet. That's the privacy promise of the project.

(Phase 4, the optional VPS, will add a fourth boundary: HTTPS with an API key.)

### Architectural pattern

It's a **client–server** design with **two small monoliths**:

- **The server is a monolith.** One Python process does everything: HTTP,
  text processing, AI model and audio encoding. That's the right size for a
  single user: there's no queue, no database and no message broker to babysit.
- **The extension is event-driven.** Chrome wakes its pieces up when
  something happens (a right-click, a key press, a message). Each piece does
  its job and goes quiet again.

They are decoupled by **one HTTP API that follows OpenAI's format**
(`POST /v1/audio/speech`). Because of that:

- The extension doesn't care whether the server runs in Docker, in a venv,
  on a laptop, or on a VPS. It only needs a URL.
- The server could be swapped for any other OpenAI-compatible TTS server.
- Each side can be tested on its own (`curl` for the server, `node:test`
  for the extension's text logic).

---

## 2. Build, install and packaging pipeline

Short version: **nothing in this project gets compiled.** Python and plain
JavaScript are run directly. The heavy, pre-compiled parts (PyTorch, CUDA
libraries, FFmpeg) come as ready-made binaries that we download. So "build"
here really means *install and assemble*.

### 2a. The extension: no build step at all

- The extension is plain JavaScript using ES modules (`import` / `export`).
- Chrome reads the files straight from the `extension/` folder when you click
  **Load unpacked** in `chrome://extensions`.
- So there is **no transpiling** (converting new JS to old JS), **no
  bundling** (merging files into one), **no tree-shaking** (removing unused
  code), and **no minifying**. Chrome supports modern JavaScript natively,
  so none of that is needed.
- **Why:** less tooling to break, and anyone can read the shipped code as-is.
  The cost is a few more files for Chrome to load, which doesn't matter for
  an extension this size.
- **Packaging** (later, optional): zip the `extension/` folder for the Chrome
  Web Store. Chrome signs it on their side.
- **CI** (Step 8): GitHub Actions runs `npm test` (Node's built-in `node:test`
  runner) and lint on every push. Node is only a test runner here and never
  ships with the extension.

### 2b. Server, venv mode: `./server/kokoro.sh setup-venv`

What happens, step by step:

```
setup-venv
 │
 ├─1. Check tools: git, uv
 │
 ├─2. git clone --depth 1 --branch v0.10.0  →  server/.kokoro-fastapi/
 │      "--depth 1" = only the latest snapshot, no history (smaller, faster)
 │      Pinned to a tag, so everyone gets the exact same code.
 │
 ├─3. uv sync --frozen --extra gpu --no-install-project --python 3.12
 │      │
 │      ├─ Reads upstream's uv.lock: a list of every package, its exact
 │      │  version and its SHA-256 hash. "--frozen" = use the lock as-is,
 │      │  never re-resolve. Same versions as the Docker image.
 │      ├─ Picks the "gpu" extra → torch 2.8.0+cu126 from
 │      │  download.pytorch.org (the CUDA 12.6 build).
 │      ├─ Downloads wheels (pre-built package files) into ~/.cache/uv,
 │      │  checking each hash. Retries up to 5× on network errors.
 │      └─ Creates .venv/ and copies or links the packages into it.
 │
 ├─4. download_model.py  →  api/src/models/v1_0/
 │      kokoro-v1_0.pth (327 MB) + config.json from Hugging Face,
 │      checked against a hard-coded SHA-256 hash.
 │
 └─5. Write .installed-extra ("gpu" or "cpu"), warn if espeak-ng is missing.
```

**Where the "compilation" actually is.** Python code is turned into bytecode
(`.pyc` files) automatically the first time each module is imported, and
cached in `__pycache__/`. That's why the first start is a little slower than
later ones.

The real machine code is already inside the PyTorch wheel. It contains
pre-compiled GPU programs ("kernels") for these GPU generations:

```
torch 2.8.0+cu126 kernel targets: sm_50, sm_60, sm_70, sm_75, sm_80, sm_86, sm_90
```

Your GTX 1060 is `sm_61`. NVIDIA guarantees that code built for `sm_60` runs
on any `6.x` card, so it uses the `sm_60` kernels. CUDA 12.8 builds dropped
`sm_50`/`sm_60`, and that's the whole reason we pin to `cu126`.

**Linking.** No linker runs on your machine. When Python imports `torch`,
the OS dynamic loader maps the pre-built shared libraries (`libtorch_cuda.so`,
cuBLAS, cuDNN and the other `nvidia-*` packages) into the process's memory.
They talk to the NVIDIA kernel driver through `libcuda.so`, which comes from
the driver you installed, not from the venv.

### 2c. Server, Docker mode: the pre-built image

We don't build the image. We download `ghcr.io/remsky/kokoro-fastapi-gpu:v0.10.0`.
Upstream builds it with a **multi-stage Dockerfile**:

```
Stage 1 "builder"                          Stage 2 "runtime"
─────────────────                          ─────────────────
CUDA 12.6 base image                       CUDA 12.6 runtime base (smaller)
install uv                                 apt: espeak-ng, libsndfile1, curl
uv venv --python 3.12                      COPY uv-managed Python   (113 MB)
uv sync --frozen --extra gpu   ────────▶   COPY .venv               (6.5 GB)
                                           COPY api/ code            (39 MB)
                                           download model           (353 MB)
                                           download Japanese dict   (812 MB)
```

- **Layers.** Each line that changes files becomes a read-only layer, stored
  once and shared between images. Docker stacks them using OverlayFS (a
  filesystem that shows several folders as one).
- **Why multi-stage:** compilers and build tools stay in stage 1 and never
  reach the final image.
- **Why it's 12.8 GB:** 3.4 GB of NVIDIA CUDA libraries, 1.6 GB of PyTorch,
  0.8 GB Japanese dictionary, ~1.9 GB of other packages. The model itself is
  only 0.35 GB. The CPU image is much smaller because it has no CUDA libraries.

### 2d. How dependencies are locked

| Layer | Locked by | Effect |
|---|---|---|
| Kokoro-FastAPI code | git tag `v0.10.0` | Same source everywhere |
| Python packages | upstream `uv.lock` + `--frozen` | Same versions and hashes everywhere |
| Model weights | SHA-256 in `download_model.py` | A tampered or changed file is rejected |
| Docker image | tag `v0.10.0` | Same image everywhere |
| NVIDIA driver | your OS (not locked) | Must be new enough for CUDA 12.6 (≥ 525) |
| espeak-ng | your OS package (not locked) | venv mode only |

---

## 3. Runtime: boot sequence and shutdown

### 3a. Boot: from `start` to ready

Measured: **about 14 s** from `kokoro.sh start` to `/health` answering
(venv mode, warm disk cache). Docker mode takes about 25 s.

```mermaid
sequenceDiagram
  autonumber
  participant You
  participant SH as kokoro.sh
  participant PY as python (uvicorn)
  participant APP as FastAPI lifespan
  participant GPU

  You->>SH: ./server/kokoro.sh start
  SH->>SH: load server/.env (set -a → exported)
  SH->>SH: already healthy? port 8880 busy? espeak-ng present?
  SH->>PY: setsid .venv/bin/python -m uvicorn api.src.main:app<br/>--host 127.0.0.1 --port 8880 &
  SH->>SH: write PID to server/.run/kokoro-venv.pid
  PY->>PY: import api.src.main → import torch, kokoro, misaki (seconds)
  PY->>PY: pydantic Settings reads env vars (USE_GPU, MODEL_DIR, API_KEYS, …)
  PY->>PY: build FastAPI app: BodySizeLimit + CORS middleware, routers
  PY->>APP: run lifespan startup
  APP->>APP: clean old temp files
  APP->>GPU: create CUDA context (~300 MB VRAM)
  APP->>APP: torch.load kokoro-v1_0.pth (327 MB, CPU)
  APP->>GPU: model.cuda() — copy weights to VRAM
  APP->>APP: scan 72 voice packs
  APP->>GPU: warmup: speak "Warmup text for initialization." (~3.3 s)
  APP-->>PY: startup done
  PY->>PY: bind socket 127.0.0.1:8880, start accepting
  loop every 1 s, up to 180 s
    SH->>PY: GET /health
  end
  PY-->>SH: {"status":"healthy"}
  SH-->>You: ✔ Kokoro is up
```

Details worth knowing:

- **Config loading** happens in two places. `kokoro.sh` reads `server/.env`
  and exports its values, then sets the process variables the server needs
  (`USE_GPU`, `PYTHONPATH`, `MODEL_DIR`, `VOICES_DIR`, `ESPEAK_DATA_PATH`,
  `API_LOG_LEVEL`). Inside Python, a **pydantic `Settings`** class reads all
  environment variables once and turns them into typed values (for example
  `API_KEYS='["abc"]'` becomes a Python list).
- **"Dependency injection"** here is simple: the model manager and voice
  manager are **singletons** (one shared object each), created during
  startup and fetched by the code that needs them. The API-key check is a
  FastAPI dependency that is only added to the routers when `API_KEYS` is set.
- **Connection pools:** none. There's no database and no outgoing
  connections at runtime.
- **Why warmup?** The first time a GPU runs a model, CUDA has to pick
  kernels and allocate memory. Doing that at startup with a throw-away
  sentence means your first real request is fast instead of slow.
- **Why the port opens last:** uvicorn runs the startup steps *before* it
  starts listening. So `/health` only answers once the model is truly ready,
  and `kokoro.sh` can simply poll it.

### 3b. Shutdown: what `kokoro.sh stop` really does

```
kokoro.sh stop
 │
 ├─ Docker container running?
 │    docker compose down
 │      → Docker sends SIGTERM to the container's main process
 │      → waits up to 10 s, then SIGKILL
 │      → removes the container and its network
 │        (removed, so "restart: unless-stopped" can't revive it at boot)
 │
 ├─ venv server running? (PID file)
 │    kill -TERM -- -<PGID>        ← minus sign = the whole process group
 │      → uvicorn's signal handler: stop accepting new connections,
 │        let in-flight requests finish, run lifespan shutdown, exit
 │    wait up to 15 s; if still alive → kill -KILL -- -<PGID>
 │
 ├─ Safety net: any ".venv/bin/python -m uvicorn api.src.main:app"
 │  whose working folder is server/.kokoro-fastapi → SIGTERM
 │
 ├─ Delete leftover audio in api/temp_files/ (from the web player)
 │
 └─ Verify: is port 8880 free? print GPU memory
```

- **Why a process group?** The server is started with `setsid`, which puts
  it in its own *process group*: a bundle of a process and every child it
  creates. One signal to the group stops all of them, so no hidden helper
  process is left holding the GPU or the port.
- **SIGTERM vs SIGKILL.** SIGTERM is a polite "please exit" that the program
  can handle and clean up after. SIGKILL can't be caught: the kernel just
  removes the process. We try polite first.
- **How the GPU memory gets freed.** When the process exits for any reason,
  even SIGKILL, the NVIDIA driver destroys its CUDA context and gets all its
  VRAM back. Measured: total GPU memory drops from ~2.2 GB to ~1.3 GB
  (the rest belongs to your desktop and other apps).
- **Ctrl+C (SIGINT)** does the same graceful shutdown as SIGTERM if you ever
  run uvicorn in the foreground.
- **Lifespan shutdown:** upstream has no custom cleanup after startup.
  Nothing needs flushing, because nothing is buffered to disk (see §5).

---

## 4. Internal mechanics and data flow

### 4a. One request, start to finish

Here is what happens when the extension asks for one chunk of speech:

```mermaid
sequenceDiagram
  autonumber
  participant EXT as Extension (offscreen.js)
  participant UV as uvicorn (event loop thread)
  participant MW as Middleware
  participant RT as /v1/audio/speech route
  participant TP as Text pipeline
  participant TH as Worker thread
  participant GPU
  participant AV as PyAV encoder

  EXT->>UV: TCP connect 127.0.0.1:8880, POST JSON
  UV->>UV: parse HTTP/1.1 with h11
  UV->>MW: ASGI call
  MW->>MW: BodySizeLimit (≤ 32 MB), CORS headers
  MW->>RT: route match
  RT->>RT: API-key check (only if API_KEYS set)
  RT->>RT: pydantic validates JSON → OpenAISpeechRequest
  RT->>TP: input text, voice, speed
  TP->>TP: normalize: numbers, URLs, emails, units → words
  TP->>TP: smart_split: paragraphs → sentences → clauses → words,<br/>packed into chunks of 175–250 tokens (hard max 450)
  RT-->>EXT: HTTP 200 headers (Transfer-Encoding: chunked)
  loop for each text chunk
    TP->>TP: phonemize (misaki G2P, espeak-ng fallback)
    TP->>TH: asyncio.to_thread(generate)
    TH->>GPU: forward pass under torch.no_grad()
    GPU-->>TH: float32 waveform, 24 kHz
    TH-->>RT: numpy array (copied to CPU RAM)
    RT->>AV: float32 → int16 → mp3 / opus / wav / pcm
    AV-->>EXT: audio bytes (one HTTP chunk)
    RT->>RT: client disconnected? → stop generating
  end
  RT-->>EXT: final empty chunk (end of stream)
```

**The request (JSON):**

```json
{
  "model": "kokoro",
  "input": "Hello! This is Kokoro running locally.",
  "voice": "af_heart",
  "response_format": "pcm",
  "speed": 1.0,
  "stream": true
}
```

**The response:** raw audio bytes sent with HTTP *chunked transfer encoding*.
That means the server sends pieces as soon as they're ready, without knowing
the total size up front. That's why playback can start before the whole text
has been spoken. (It's also why a streamed WAV file has a placeholder length
in its header.)

### 4b. Inside the model: text → sound

Kokoro-82M is based on **StyleTTS 2** with an **iSTFTNet** decoder. We
counted the parameters in the actual weights file:

| Part | Params | What it does, in plain words |
|---|---|---|
| `bert` | 6.3 M | Reads the phonemes in context ("how is this word used here?") |
| `bert_encoder` | 0.4 M | Shrinks BERT's output to the size the next parts expect |
| `text_encoder` | 5.6 M | Turns phonemes into vectors (lists of numbers) |
| `predictor` | 16.2 M | Predicts each sound's **duration**, **pitch** (F0) and **energy** |
| `decoder` | 53.3 M | Builds the actual sound wave (iSTFTNet vocoder) |
| **Total** | **81.8 M** | |

The flow for one chunk:

```
"Hello there"                                  (text)
   │  misaki G2P (English) / espeak-ng (other languages, unknown words)
   ▼
"həlˈO ðˈɛɹ"                                   (phonemes = sound symbols)
   │  map each symbol to a token ID
   ▼
[50, 83, 54, 156, 57, …]                       (token IDs, max 510)
   │  pick the voice's style vector:  voice_pack[len(phonemes) - 1]
   │  (each voice .pt is a 510 × 1 × 256 tensor = one 256-number "style"
   │   per possible input length)
   ▼
bert → text_encoder → predictor ──► durations × (1 / speed)
                          │              pitch, energy
                          ▼
                     decoder (iSTFTNet)
   ▼
float32 samples at 24,000 per second, mono    (waveform)
```

- **Voices are just numbers.** A voice isn't a separate model. It's a 522 KB
  file of style vectors that "color" the same model. That's why 72 voices
  cost almost nothing.
- **Speed** is applied by shrinking or stretching the predicted durations,
  so a faster voice keeps its natural pitch.
- **`torch.no_grad()`** tells PyTorch not to record the math for training.
  That saves memory and time, because we only ever run the model forward.

### 4c. Concurrency: who runs what, and when

```
Python process (1 per server, WEB_CONCURRENCY=1)
│
├── Main thread: asyncio event loop
│     • uvicorn accepts sockets, parses HTTP, runs routes
│     • all "async" code takes turns here, one at a time
│     • must never block, or every request freezes
│
├── Default thread pool (asyncio.to_thread)
│     • runs the blocking model call: generate()
│     • keeps the event loop free, so /health still answers mid-generation
│
├── asyncio.Semaphore(4) in TTSService
│     • at most 4 chunks are processed at the same time across all requests
│
├── asyncio.Lock in ModelManager
│     • guards load / unload / reload of the model (not every generation)
│
├── PyTorch CPU thread pool (OpenMP) + CUDA driver threads
│     • mostly idle, because the heavy math is on the GPU
│
└── GPU: one CUDA stream
      • kernels run in the order they're queued; requests take turns
```

- **The GIL** (Python's Global Interpreter Lock) lets only one thread run
  Python code at a time. That's fine here: while one thread waits for the
  GPU, the GIL is released and the event loop keeps going.
- **No uvloop / httptools installed:** uvicorn uses Python's standard asyncio
  loop and the pure-Python `h11` HTTP parser. Slower in theory, but for one
  user on loopback the difference is microseconds.
- **Two requests at once** (for example, the extension's prefetch) both
  work, but they share one GPU, so each one gets slower. The extension
  player only fetches ahead while less than ~20 s of audio is queued
  (about 1–3 sentences), so it rarely has more than one request open.

### 4d. Caches and state

All the server's state lives in memory. Nothing is saved between runs except
the files listed in §5.

| Cache | Where | Size / policy | Invalidated when |
|---|---|---|---|
| Model weights | VRAM | 1 model | `stop`, or after 5 idle minutes (`MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS=300` in `.env`); the next request reloads it (~2 s) |
| Voice tensors | RAM / VRAM | LRU (least recently used), 64 entries | Oldest dropped when a 65th voice is used |
| `KPipeline` per language | RAM | One per language code (`a` = US English, `b` = UK English, …) | Process exit |
| misaki dictionaries | RAM | Loaded once per language | Process exit |
| PyTorch CUDA caching allocator | VRAM | Keeps freed GPU memory reserved for reuse | Process exit or `torch.cuda.empty_cache()` |
| Python bytecode | `__pycache__/` on disk | One `.pyc` per module | Source file changes |
| OS page cache | RAM (kernel) | Recently read files (model, libraries) | When the OS needs the RAM |
| uv download cache | `~/.cache/uv` (6.8 GB) | Every downloaded wheel | `uv cache clean` |

**Why GPU memory doesn't drop right after a long request:** PyTorch's caching
allocator keeps memory it has used, so the next request doesn't have to ask
the driver again (asking is slow). It isn't a leak. It's released on `stop`.

### 4e. Audio format choice: raw PCM, streamed, never saved

The server can send `mp3`, `opus`, `aac`, `flac`, `wav` or raw `pcm`. We
measured each one, streaming, on the GTX 1060:

**One sentence (82 characters), which is what the extension will send:**

| Format | First audio | Total | Server CPU | Size |
|---|---|---|---|---|
| **pcm** | **307 ms** | **307 ms** | **310 ms** | 244 KB |
| opus | 341 ms | 341 ms | 340 ms | 90 KB |
| mp3 | 367 ms | 368 ms | 380 ms | 83 KB |

**A paragraph (510 characters):**

| Format | First audio | Total | Server CPU | Size |
|---|---|---|---|---|
| **pcm** | **708 ms** | **1.91 s** | **1.91 s** | 1543 KB |
| wav | 702 ms | 1.90 s | 1.93 s | 1543 KB |
| flac | 710 ms | 1.91 s | 1.94 s | 807 KB |
| opus | 743 ms | 2.04 s | 2.06 s | 573 KB |
| mp3 | 828 ms | 2.23 s | 2.26 s | 515 KB |
| aac | 854 ms | 2.35 s | 2.37 s | 420 KB |

**Decision: use raw PCM** (16-bit signed integers, little-endian, 24,000
samples per second, mono).

- **Least work for the server.** PCM is the model's output with no
  compression step. MP3 adds ~17% more CPU time and ~60 ms more delay per
  sentence, all spent compressing audio that only travels across your own
  computer.
- **Least work for the browser.** MP3 has to be *decoded* (uncompressed)
  again before it can play. PCM goes straight into the Web Audio API: turn
  each 16-bit number into a float between −1 and 1, and play.
- **True streaming.** The extension reads the response with `fetch()` and a
  `ReadableStream`, and plays each piece as it arrives. Each piece is
  scheduled to start exactly when the previous one ends
  (`AudioBufferSourceNode.start(nextTime)`), so there are no gaps.
- **Nothing is saved.** Audio lives only in memory: GPU → server RAM →
  socket → browser RAM → speakers. No MP3 files are created anywhere.
- **The size doesn't matter locally.** 244 KB per sentence over loopback
  takes microseconds. PCM is 48 KB per second of audio.
- **For the VPS (Phase 4), bandwidth matters.** There, `opus` sends ~3×
  less data than PCM for only ~10% more CPU. We'll decide when we get there.
- **About the web player:** the built-in page at `/web/` always asks the
  server to keep a downloadable copy of the audio (`return_download_link`),
  which lands in `api/temp_files/`. The extension never asks for that, and
  `kokoro.sh stop` deletes any such leftovers.

### 4f. Extension internals

```mermaid
flowchart TB
  U(["You: Alt+R / 🔊 button / right-click / popup Read"])
  U --> CS["content.js (in the page)"]
  CS --> SRC{"What to read?"}
  SRC -->|"text selected"| SEL["selection"]
  SRC -->|"AI chat site"| AI["newest reply<br/>config/siteSelectors.js"]
  SRC -->|"otherwise"| PG["article / main / body"]
  SEL & AI & PG --> CL["textCleaner: markdown, code, URLs"]
  CL --> CH["chunker: ~1 sentence, 40–250 chars"]
  CH --> LOC["textLocator: chunk → page words"]
  CH -->|"play {chunks, start, voice, speed}"| SW["background.js (router)"]
  SW -->|"create if needed"| OFF["offscreen.js (player)"]
  OFF -->|"fetch, response_format: pcm"| SRV[("Kokoro server")]
  SRV -->|"ReadableStream of raw PCM"| OFF
  OFF --> A["Web Audio API:<br/>Int16 → Float32, back-to-back"]
  OFF -->|"progress: sentence i"| SW --> CS
  CS --> HL["CSS Custom Highlight<br/>+ follow-along scroll"]
```

**Who owns what.**

| Part | Lives | Owns | Why there |
|---|---|---|---|
| `content.js` | In each page, as long as the tab | The chunks, the current sentence, the floating player, the highlight | The page outlives the other two parts |
| `background.js` | Service worker; Chrome stops it after ~30 s idle | Nothing (stateless router), menu, shortcuts, voice list fetch | State kept here would be lost |
| `offscreen.js` | Hidden page; closed 3 s after reading ends | One playback session: open requests, the audio clock | Only a page with a DOM can play audio in MV3 |
| `popup.js` | While the popup is open | Settings UI, Read/Stop | — |

Settings (voice, speed, highlight colour, follow-along, corner, button on/off)
live in `chrome.storage.sync` and are defined once in `lib/settings.js`.
Every open tab listens for changes, so a new colour applies immediately.

**Messages.** All parts talk through `chrome.runtime` messages with a
`target` field (`bg`, `offscreen`, `content`). The player tags each event
with the tab it belongs to, so the background never has to remember anything.

**Playback, step by step** (`offscreen.js`):

1. `play` arrives with all chunks and a start index. Any older session is
   finished first: its requests aborted, its `AudioContext` closed.
2. For each chunk: wait while more than 20 s of audio is already queued,
   then `fetch()` it as PCM and read the body as a stream.
3. Every ≥0.25 s of samples becomes an `AudioBuffer`, scheduled at
   `nextTime` (where the previous piece ends). Back-to-back scheduling on the
   audio clock is sample-accurate, so there are no gaps or clicks.
4. A 100 ms timer compares the audio clock with each chunk's start time and
   reports `progress` when the audible sentence changes, and `ended` after
   the last sample.
5. Pause = `AudioContext.suspend()`: the clock and everything scheduled
   freeze. Resume = `resume()`. If Chrome closed the player during a long
   pause, resume restarts from the page's current sentence instead.
6. Speed, voice, previous and next all simply start a new session from the
   right sentence, so there's only one code path to get right.

**Sentence highlighting** (`content.js` + `lib/textLocator.js`):

1. When reading starts, every *visible* word under the source element (or
   inside the selection) is indexed with its text node and offsets.
2. `locateChunks()` finds each spoken chunk in that word list by matching
   3-word runs from anywhere in the chunk, searching forward from the last
   match. This survives the cleaner's changes ("link", "Code block
   skipped", added full stops) and repeated phrases.
3. When a sentence becomes audible, its words become a DOM `Range`, painted
   with the **CSS Custom Highlight API** (`CSS.highlights` and
   `::highlight(kokoro-yellow)` in `content.css`). The page's HTML is never
   modified: no wrapper `<span>`s, so it can't break a site's layout or
   scripts, and clearing it is instant.
4. With *follow along* on, the sentence is scrolled to the centre only when
   it's off screen. `scrollIntoView` also works inside chat apps' scrolling
   panels.
5. If a site re-renders and the text nodes disappear, the highlight quietly
   stops; reading continues.

**Why one sentence per request?** The first audio arrives sooner (0.3 s vs
0.7 s for a paragraph), and the highlight, progress and previous/next all
move sentence by sentence.

- **Why an offscreen document?** In Manifest V3, the background script is a
  *service worker*. It has no DOM, can't play audio, and Chrome shuts it
  down after about 30 s of inactivity. An *offscreen document* is a hidden
  page the extension owns, which can play audio.
- **Why the extension splits text itself** when the server can also split:
  sentence-sized requests let us pause, skip back or forward, highlight the
  current sentence, and stop quickly.
- **CORS and local network access:** websites can't freely call
  `127.0.0.1`. The extension's own pages (popup, offscreen, background) get
  permission through `host_permissions: ["http://127.0.0.1:8880/*"]` in the
  manifest. That's why content scripts never call the server directly: they
  ask the background script (for the voice list) or the offscreen player.

---

## 5. Storage, files and disk I/O

**There is no database.** So there are no tables, indexes, B-trees, LSM-trees,
write-ahead logs or transactions. The server is **stateless between
requests**: every request carries everything it needs (text, voice, speed).
Here's everything that *does* touch the disk.

### 5a. On disk

```
server/
├── .env                          your settings (git-ignored)          ~1 KB
├── .run/
│   ├── kokoro-venv.pid           server's process ID                   ~7 B
│   └── kokoro-venv.log           server log, overwritten each start    grows
└── .kokoro-fastapi/              upstream source (git-ignored)       6.3 GB
    ├── .venv/                    Python + packages                    5.8 GB
    └── api/src/
        ├── models/v1_0/
        │   ├── kokoro-v1_0.pth   model weights (PyTorch zip)          327 MB
        │   └── config.json       model shape + phoneme→token map      2.3 KB
        ├── voices/v1_0/*.pt      72 voices, 510×1×256 float32       ~522 KB each
        └── temp_files/           only for "return_download_link";   emptied
                                  web player uses it                   on stop
~/.cache/uv/                      download cache                       6.8 GB
Docker image (optional)           kokoro-fastapi-gpu:v0.10.0          12.8 GB
```

### 5b. In memory

| Thing | Format | Size |
|---|---|---|
| Model weights | float32 tensors on the GPU | 81.8 M × 4 bytes ≈ 327 MB |
| One voice | float32 tensor `[510, 1, 256]` | 522 KB |
| Audio in flight | float32 numpy → int16 | 24,000 samples/s × 2 bytes = **48 KB per second** of audio |
| One HTTP chunk | encoded audio bytes | One text chunk's worth (seconds of audio) |

### 5c. I/O patterns

- **At startup:** big *sequential* reads (the 327 MB model, then the shared
  libraries). After the first run, Linux keeps them in the page cache, so
  the next start barely touches the disk.
- **Per request:** almost no disk I/O. Audio goes GPU → RAM → socket and is
  **never written to disk** on the streaming path. A voice file is read only
  the first time that voice is used (then cached).
- **Writes:** only log lines (buffered, appended), the PID file, and temp
  audio files when a client asks for a download link. The built-in web
  player does that; the extension won't. `kokoro.sh stop` deletes them.
- **Isolation / durability:** not needed. If the power goes out, nothing is
  lost except the audio that was playing.

---

## 6. Hardware and PC resource use

### 6a. Measured footprint (GTX 1060, venv mode)

| Resource | Server stopped | Idle (model loaded) | Generating long text | Notes |
|---|---|---|---|---|
| GPU memory (Kokoro process) | 0 | **784 MiB** | up to **~2 GB** | CUDA context + weights + working buffers |
| GPU utilization | ~3% (desktop) | ~3% | **100%** | Busy only while generating |
| GPU power | ~31 W | ~31 W | **~143 W** peak | Back to idle right after |
| RAM (server RSS) | 0 | **~1.7 GB** | ~1.75 GB peak | Mostly mapped CUDA/PyTorch libraries |
| CPU | 0 | ~0% | **~100% of 1 core** (of 12 threads) | Python driving the GPU |
| Threads | — | 32 | 32 | Most are idle pool threads |
| Open files | — | 43 | ~44 | Libraries, logs, sockets |

**Speed:**

| Test | Result |
|---|---|
| Startup to ready | ~14 s (venv), ~25 s (Docker) |
| Short sentence (42 characters) → MP3, full response | **~0.24 s** |
| One sentence (82 characters) → PCM, first audio | **~0.31 s** |
| Long paragraph (810 characters → 51.6 s of audio) | generated in **2.96 s** |
| Real-time factor (RTF) | **0.057**, i.e. **~17× faster than real time** |

> RTF = time to generate ÷ length of the audio. Below 1.0 means faster than
> it takes to listen. Step 5 adds a proper benchmark, including the true
> *time to first audio*. (curl's "first byte" is just the HTTP headers.)

**Idle auto-unload.** With `MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS=300` (the
default in `.env.example`), the server unloads the model after 5 minutes
without requests. Measured: Kokoro's GPU memory drops from **850 MiB to
116 MiB** (only the CUDA context stays). The next request reloads it in
**~1.9 s** instead of ~0.2 s, then everything is back to normal.

**CPU-only mode** (`start --cpu`): ~1.9 GB RAM, first audio ~1.5 s per
sentence, 3× faster than real time. See [benchmarks.md](benchmarks.md).

### 6b. CPU: how the work maps to cores

- During generation, **one core runs at ~100%**. That's the Python thread
  that tokenizes text, launches GPU kernels one after another and encodes
  audio. The other 11 hardware threads are basically free, so your PC stays
  responsive.
- **Context switches** are low: there's 1 busy thread plus short bursts from
  the event loop. The GIL stops Python threads from running at the same time,
  so adding threads wouldn't speed this up.
- **The real bottleneck is the GPU** (100% while busy). On CPU-only machines
  the bottleneck moves to the CPU's matrix math, and PyTorch then spreads it
  over all cores using its OpenMP thread pool. *Estimate:* several times
  slower than the GTX 1060. Step 5 will measure it.

### 6c. Memory (RAM and VRAM)

- **Python memory model:** objects live on the heap and are freed by
  *reference counting* (freed the moment nothing points to them). A
  *garbage collector* also runs now and then to catch reference cycles.
  Tensors and numpy arrays hold their data in separate buffers that are
  freed the same way.
- **Why ~1.7 GB RSS** when the model is only 327 MB: RSS (resident set size)
  counts every library mapped into memory. PyTorch plus the CUDA libraries
  (cuBLAS, cuDNN and others) are several GB on disk, and the parts that get
  used count toward RSS. Much of this is shared, read-only and reclaimable
  by the OS.
- **VRAM breakdown** (approximate): ~300 MB CUDA context, ~330 MB weights,
  the rest is working memory. Long inputs need bigger temporary buffers,
  which is why it peaks around 2 GB. PyTorch keeps those buffers reserved
  (see §4d).
- **Leak risks:** low. One process, a bounded voice cache (64), no growing
  queues. The only things that grow are the log file (reset on each start)
  and `temp_files/` (pruned by count, size and age).
- **Big inputs:** the server accepts up to 1,000,000 characters
  (`MAX_INPUT_LENGTH`). With streaming, memory stays flat because each chunk
  is sent and forgotten. Without streaming, the whole audio sits in RAM:
  1 hour of 24 kHz mono 16-bit audio ≈ 173 MB.

### 6d. Network and disk throughput

- **Sockets:** one TCP connection per request over loopback. There's no
  connection pool and no keep-alive tuning needed. The extension will use
  at most ~3 at once (1 playing + 2 prefetching).
- **Bandwidth:** tiny. PCM is 48 KB/s of audio, MP3 is 16 KB/s (128 kbit/s).
  The server makes audio ~17× faster than real time, so a PCM stream peaks
  around 0.8 MB/s. Loopback handles gigabytes per second.
- **File descriptors:** ~43 open. Linux's default limit is 1024 per process,
  so there's plenty of headroom.
- **Disk:** see §5c. After startup it's essentially idle.

### 6e. Other machines (estimates)

| Machine | Fits? | Expected |
|---|---|---|
| ThinkPad P15, Quadro T1000/T2000 4 GB (Turing, `sm_75`) | ✅ ~2 GB peak of 4 GB | Similar to the GTX 1060, roughly |
| Any machine, CPU only | ✅ ~2 GB RAM | Slower; still usable for sentence-by-sentence reading |
| 4 GB VPS, CPU only (Phase 4) | ⚠️ tight | Fits, but leave room for the OS. Step 18 will check |

On a laptop, run `stop` when you're done. An idle CUDA context keeps the
NVIDIA GPU awake and drains the battery.

---

## 7. Failure modes, bottlenecks and observability

### 7a. What can break, and what happens

| Failure | What you see | Why | Handling |
|---|---|---|---|
| Server not running | Player shows "Can't reach the Kokoro server…", popup shows *Server offline* | Single local server = single point of failure | Run `kokoro.sh start` |
| Port 8880 taken | `Port 8880 is busy` | Another program on the port | `kokoro.sh stop`, or set `KOKORO_PORT` |
| GPU out of memory | Request returns an error | Other apps (games, browsers) using VRAM, mostly on 4 GB cards | Close GPU-heavy apps, or start with `--cpu` |
| NVIDIA driver updated without reboot | CUDA errors at startup | Kernel module and libraries don't match | Reboot |
| GPU switched off (Pop!_OS "integrated") | Log says `cpu`, slow | No CUDA device | Switch to hybrid mode and reboot |
| espeak-ng missing | `start` refuses | Needed for phonemes | `sudo apt install espeak-ng` |
| Flaky network during setup | `connection reset` | Large downloads | Automatic retries; cache resumes |
| Hung server | `stop` waits 15 s, then forces | — | SIGKILL; the driver still frees VRAM |
| Two reads at once (clicking Read twice, or in two tabs) | No overlap | One player, one session | A new read replaces the old one; the old tab is told it stopped |
| Client disconnects mid-stream | — | — | Server checks between chunks and stops generating |

### 7b. Bottlenecks and backpressure

- **The GPU is the only real bottleneck,** and only while generating.
  Requests share it, so the 10th simultaneous request waits for the 9 before
  it. There's **no queue limit** and no "429 Too Many Requests". Fine for one
  user, not for a public server. Phase 4 puts it behind an API key for this
  reason.
- **Backpressure** (slowing the producer when the consumer can't keep up):
  the server waits for each audio chunk to be written to the socket before it
  makes the next, so a slow reader slows generation. On the extension side,
  the ~20 s lookahead limit is the backpressure (it also stops fetching
  while paused, because a paused audio clock doesn't move).
- **Token limit:** the model handles at most 510 tokens per pass. The
  server's splitter keeps chunks at 175–250 (max 450), and the extension's
  40–250 *character* chunks are well under that.

### 7c. Observability: how to see what's going on

| Tool | What it tells you |
|---|---|
| `./server/kokoro.sh status` | Which mode is running, health, GPU memory |
| `./server/kokoro.sh logs` | Live server log (loguru): startup, device, each request, errors |
| `API_LOG_LEVEL` in `.env` | `DEBUG` for everything, `INFO` (default), `WARNING`, `ERROR` |
| `GET /health` | `{"status":"healthy"}` once the model is ready |
| `GET /docs` | Interactive API docs (Swagger UI) |
| `GET /v1/audio/voices` | Proves the model and voices are loaded |
| Docker `healthcheck` | Docker marks the container `(healthy)` / `(unhealthy)` |
| `nvidia-smi` / `nvidia-smi -l 1` | GPU memory, usage, power, temperature |
| `ENABLE_DEBUG_ENDPOINTS=true` | Extra `/debug/*` routes with process and host info (off by default) |
| Chrome DevTools | `chrome://extensions` → *service worker* / *offscreen.html* links open their consoles; the Network tab shows each speech request |

**Not included (on purpose, for now):** metrics (Prometheus), tracing
(OpenTelemetry) and alerting. They're overkill for a single-user local app.
Good candidates for the VPS phase.

---

## 8. Glossary

| Word | Meaning |
|---|---|
| **TTS** | Text-to-speech |
| **Phoneme** | A sound symbol, for example "th" in "the" → `ð` |
| **G2P** | Grapheme-to-phoneme: turning spelling into phonemes (misaki, espeak-ng) |
| **Token** | A number that stands for one phoneme symbol; the model reads tokens |
| **Tensor** | A multi-dimensional array of numbers; what ONNX Runtime and PyTorch compute with |
| **CUDA** | NVIDIA's platform for running general code on the GPU |
| **Kernel (GPU)** | A small program that runs on the GPU, like a matrix multiply |
| **Compute capability / `sm_XY`** | A GPU generation's feature level; GTX 1060 = 6.1 |
| **VRAM** | The GPU's own memory |
| **RSS** | Resident set size: RAM a process is actually using |
| **RTF** | Real-time factor: generation time ÷ audio length (lower is faster) |
| **ASGI** | The standard interface between Python async web servers (uvicorn) and apps (FastAPI) |
| **Event loop** | The scheduler that runs async code one piece at a time on one thread |
| **GIL** | Python's lock that lets one thread run Python code at a time |
| **Process group** | A process plus its children, which can be signalled together |
| **Loopback** | `127.0.0.1`, the network address that means "this computer" |
| **CORS** | The browser rule that controls which sites may call which servers |
| **MV3** | Chrome's Manifest V3 extension platform |
| **Service worker** | An MV3 extension's background script: event-driven, no DOM, gets put to sleep |
| **Offscreen document** | A hidden extension page that can use DOM APIs like audio playback |
| **Wheel** | A pre-built Python package file (`.whl`) |
| **Lockfile** | A file listing exact dependency versions and hashes (`uv.lock`) |

---

## 9. Engines: the one interface they share

`server/kokoro_reader/engines/base.py` defines what an engine must do, and
nothing more:

| Method | Does |
|---|---|
| `load()` | Put the model in memory (RAM or VRAM). Downloads missing files first (section 12). |
| `unload()` | Free that memory. The next request loads it again. |
| `voices()` | The voice ids it can speak *on this install*. |
| `synthesize(text, voice, speed)` | A generator: yields float32 audio pieces as soon as each is ready. |

Everything else (HTTP, formats, security, idle timers) lives in the app, so a
new engine can't get any of it wrong.

**One engine, two devices** (`engines/onnx.py`). `lite` and `gpu` are the
same `OnnxEngine`; only the ONNX Runtime *execution provider* and the model
precision differ. No PyTorch: running a model only needs a runtime.

```mermaid
flowchart LR
  T["text"] --> G{"g2p.py"}
  G -- "English + spaCy installed (gpu)" --> M["misaki: dictionary + part of speech<br/>(espeak-ng for unknown words)"]
  G -- "otherwise" --> E["espeak-ng (bundled)<br/>mapped to Kokoro's symbols"]
  M --> P["phonemes"]
  E --> P
  P --> S["split: one sentence per piece,<br/>long ones cut at commas (≤510 tokens)"]
  S --> K["tokenize (vocab.json, 114 symbols)"]
  K --> R["session.run(input_ids, style = voice[len], speed)"]
  R --> A["float32 audio, 24 kHz"]
```

| | lite | gpu |
|---|---|---|
| Provider | `CPUExecutionProvider`, threads = half the cores (all cores was slower: memory-bound) | `CUDAExecutionProvider`; startup **fails** if CUDA isn't really used (no silent CPU fallback) |
| Model | fp16 (default), int8, fp32 | fp32 (Pascal is very slow at fp16) |
| Tuning | memory arena on (off was 25% slower) | `cudnn_conv_algo_search=DEFAULT` (1.7× faster than HEURISTIC), `arena_extend_strategy=kSameAsRequested` (GPU memory 3.2 → 1.5 GB) |
| CUDA libraries | | pip `nvidia-*-cu12` wheels (CUDA 12.6, cuDNN 9.10), loaded by `onnxruntime.preload_dlls()` |
| English pronunciation | espeak-ng | misaki + spaCy `en_core_web_sm` |

Splitting at sentence ends makes the first audio of a paragraph arrive after
one sentence (0.33 s on the GPU), not after the whole paragraph. On load the
engine speaks "Ready." once, so the first real sentence is fast and a broken
pronunciation library fails at start, not mid-article. `lite` and `gpu`
declare a uv *conflict*: `onnxruntime` and `onnxruntime-gpu` install into the
same folder, so they are never installed together.

## 10. The shared server app

`server/kokoro_reader/app.py`, FastAPI on uvicorn.

**Routes.** `GET /health` (engine, device, precision, model_loaded, run_mode,
version), `GET /v1/audio/voices` (`id`, `name`, `language`),
`POST /v1/audio/speech` (OpenAI-shaped: `input`, `voice`, `speed` 0.5–2,
`response_format` `pcm`|`mp3`, `stream`).

**One request, inside the server:**

```mermaid
sequenceDiagram
  participant X as Extension
  participant A as app.py (event loop)
  participant J as SynthesisJob (worker thread)
  participant E as Engine
  X->>A: POST /v1/audio/speech
  A->>A: validate (empty? too long? format? voice?)
  A->>J: start thread
  J->>J: take the engine lock
  J->>E: synthesize(text)
  E-->>J: piece 1 (float32)
  J-->>A: queue ← encoded piece 1
  A->>A: first piece OK? then send 200 + headers
  A-->>X: piece 1
  loop until done
    E-->>J: piece n
    J-->>A: queue (max 4: backpressure)
    A-->>X: piece n
  end
  Note over X,A: listener presses Stop → connection closes
  A->>J: cancel flag
  J->>J: stops after the current piece, releases the lock
```

Why it's built like that:

- **One synthesis at a time** (a lock): one sentence already uses the whole
  GPU or all the CPU threads; running two would make both slower.
- **A worker thread + a cancel flag**: a streaming generator that holds a lock
  is never closed when the client disconnects. That bug hung the server; the
  thread now checks `cancel` between pieces.
- **First piece before the 200**: once streaming starts the status code is
  sent; producing the first piece first turns failures into real HTTP 500s.
- **Small queue (4 pieces)**: if the listener is slow, the engine waits
  instead of filling memory.
- **Idle unload**: a watcher thread unloads the model after
  `MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS` (300). GPU: 1.9 GB → 0.1 GB VRAM.
- **Shutdown**: uvicorn gets 3 s to close open streams, then exits, so a
  paused listener can't keep the process (and its VRAM) alive.

**Security.** Binds `127.0.0.1`. Any other host is refused unless an API key
is set (`Authorization: Bearer` or `X-API-Key`, compared in constant time;
`/health` stays open for monitoring). CORS allows only `chrome-extension://`
origins and localhost, so a random website can't use your server.

**Encoding.** `audio.py`: float32 → 16-bit PCM (what the extension uses), or
mp3 via LAME (`lameenc`) at 64 kbit/s, encoded piece by piece so it streams.

## 11. The kokoro-reader command

`server/kokoro_reader/cli.py`, launched by `./kokoro-reader` /
`kokoro-reader.cmd`. Standard library only and Python 3.9+, because it runs
**before** anything is installed.

```mermaid
flowchart TD
  S["kokoro-reader setup"] --> UV["uv sync --extra gpu|lite<br/>into server/.gpu|.lite/venv<br/>(retries, one download at a time on failure)"]
  UV --> M["models.ensure(): download + verify"]
  ST["kokoro-reader start"] --> H{"/health answers?"}
  H -- yes --> R["already running"]
  H -- no --> P{"port free?"}
  P -- no --> E1["error: port used"]
  P -- yes --> A["--engine auto: GPU if NVIDIA/Apple GPU<br/>and installed, else lite"]
  A --> L["spawn python -m kokoro_reader<br/>own process group / session<br/>API key via env, log to .run/server.log"]
  L --> W{"healthy before it exits?"}
  W -- yes --> OK["✔ up (engine, device, precision)"]
  W -- no --> T["show last log lines, exit 1"]
```

- **State** in `server/.run/server.json` (pid, engine, port). `stop` checks the
  pid still runs `kokoro_reader` (pids get reused), sends SIGTERM to the whole
  process group, waits 15 s, then SIGKILL; on Windows `taskkill /T /F`.
- **Zombies**: while waiting for `/health`, it checks the child with
  `poll()`. A crashed child stays a zombie until reaped, and `kill(pid, 0)`
  would wrongly say it's alive.
- `doctor` checks Python, uv, disk, GPU/driver/compute capability, both
  engines (ONNX Runtime really runs on CUDA, model checksums), Docker + NVIDIA toolkit and
  the port, with one fix per problem.
- `server/kokoro.sh` is now a thin wrapper around it (plus the legacy venv mode).

## 12. Model files: where, how, verified

`server/kokoro_reader/models.py` + `models.json`.

| OS | Folder |
|---|---|
| Linux | `$XDG_DATA_HOME/kokoro-reader` (default `~/.local/share/kokoro-reader`) |
| macOS | `~/Library/Application Support/kokoro-reader` |
| Windows | `%LOCALAPPDATA%\kokoro-reader` |
| Docker / custom | `KOKORO_DATA_DIR` |

- **Manifest**: the ONNX model in three precisions + the voices file, with
  size and SHA-256, pinned to one GitHub release; both engines use it
  (`models/onnx/`). Regenerate with `server/scripts/make_manifest.py`.
- **Download**: into `name.<pid>.part`, retried 5×, then size + SHA-256 are
  checked before the rename, so a broken download is never used.
- **Reuse**: files from earlier versions (`models/lite/`, `server/.lite/models`)
  are moved instead of downloaded again.
- **Cheap vs full check**: starting checks sizes only (instant);
  `doctor` re-hashes everything.
- `kokoro-reader cache` shows sizes; `cache clear` deletes (asks first);
  `kokoro-reader uninstall` removes models, both engines and the Docker
  images and volume.

## 13. The in-browser engine

```mermaid
flowchart LR
  OFF["offscreen.js"] -- "ensure(), synthesize()" --> BE["browserEngine.js<br/>serial queue, idle timer"]
  BE -- "postMessage: probe / load / generate" --> WK["browserWorker.js<br/>(module worker)"]
  WK --> KJ["kokoro.web.js<br/>kokoro-js 1.2.1 + Transformers.js + eSpeak NG (wasm)"]
  KJ --> ORT["ONNX Runtime Web 1.22<br/>WebGPU (JSEP) or WASM SIMD threads"]
  WK -- "Float32 audio (transferred, no copy)" --> BE
  KJ -. "model.onnx + voices,<br/>first use only" .-> HF[("Hugging Face<br/>→ Chrome Cache Storage")]
```

- **Only one copy, never in tabs.** It lives in the offscreen document's
  worker. Measured per process: the extension renderer goes 114 MB →
  1.4–1.9 GB while loaded → 100 MB after the idle unload; the tab's memory
  doesn't change and the tab never loads kokoro-js or the model.
- **Vendored, not fetched.** Manifest V3 forbids remote code, so the JS and
  WASM (~23 MB) ship in `extension/vendor/` with licenses and SHA-256 (lint
  verifies them). Only the model *data* is downloaded.
- **Cross-origin isolated** (manifest COOP `same-origin` + COEP
  `require-corp`) → `SharedArrayBuffer` → multi-threaded WASM:
  0.6× → 1.4× real time.
- **Backend choice** (`lib/engines.js` `chooseBrowserBackend`): WebGPU if an
  adapter exists and the user didn't tick *Force CPU*, else WASM. fp32 weights
  (q8 was 3× slower in WASM; Pascal can't do fp16 on WebGPU).
- **Bad-audio check** (`checkAudio`): NaN, silence or >1% clipped samples from
  WebGPU → switch to WASM, regenerate the sentence, and remember
  `webgpuBroken` for this device.
- **Lifecycle**: loaded on first use, `unload()` after the idle time (default
  5 min; popup setting) terminates the worker. Chrome also closes the
  offscreen document after ~30 s of silence.

## 14. How the extension picks an engine

`offscreen.js` `pickEngine()` for every Read:

```mermaid
flowchart TD
  R["Read pressed"] --> S{"Engine setting"}
  S -- "In browser" --> B["browser engine"]
  S -- "Local server" --> H1{"GET /health (0.8 s)"}
  H1 -- ok --> SV["server engine"]
  H1 -- no --> ERR["error: how to start the server"]
  S -- "Auto" --> H2{"GET /health (0.8 s)"}
  H2 -- ok --> SV
  H2 -- no --> BO["browser engine<br/>label + ' · server offline'"]
```

The player then shows a label built from `/health`: `GPU · CUDA · Source`,
`Lite · CPU · Docker`, `Browser · WebGPU`, `Browser · CPU (WASM)`.

