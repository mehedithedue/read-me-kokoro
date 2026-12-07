# Which mode should I use?

Read Me, Kokoro always does the same job: it **reads text aloud with the Kokoro
voice model**. The only question is **where the model runs**. There are three
places, called *engines*, and a few ways to start them. This page explains
each one in plain English: what it is, why it exists, and who it's for.

## The short answer

| Your situation | Use this | Why |
|---|---|---|
| I can't (or don't want to) install anything | **In browser** | Works inside Chrome. Nothing to install. |
| Normal laptop, no gaming graphics card | **Lite** | Small download, runs on any processor, faster than in-browser. |
| I have an NVIDIA graphics card | **GPU** | Fastest: starts speaking in under half a second. |
| I use Docker for everything | **Docker** (Lite or GPU) | Same engines in a container, nothing installed on the computer itself. |
| One server for my laptop, phone browser and work PC | **VPS / home server** | Run Lite on one machine, protect it with an API key, point every browser to it. |

Not sure? Leave the extension's **Engine** setting on **Auto**. It uses your
server when one is running and falls back to the in-browser engine when not.

![The player shows which engine is reading](screenshots/player-gpu.png)

The player always says which engine is reading: **GPU · CUDA**, **Lite · CPU**
or **Browser · WebGPU / CPU (WASM)**.

---

## The three engines

### 1. GPU engine: the fast one

**What it is.** A small program (a "server") on your computer runs the Kokoro
model with **ONNX Runtime** on your NVIDIA graphics card (CUDA). It's the
same engine as Lite, just pointed at the graphics card instead of the processor.

**Why we need it.** Graphics cards do the model's math many times faster than
a normal processor. Reading starts almost at once and never has to wait.

**Good:** fast (about 14× faster than real time, first word in ~0.4 s, even on
an old GTX 1060), the best English pronunciation (it uses a smart English
dictionary called *misaki*), all 54 voices, ~1.4 GB of graphics memory.

**Not so good:** bigger install (~2.9 GB, mostly NVIDIA's CUDA libraries),
NVIDIA cards only.

**No PyTorch.** Earlier versions used PyTorch, which is like downloading a
whole *car factory* when you only want to *drive the car*: 6.1 GB. Running a
model only needs a *runtime*, so the GPU engine now uses ONNX Runtime and the
install shrank by more than half.

```bash
./kokoro-reader setup --engine gpu
./kokoro-reader start --engine gpu
```

### 2. Lite engine: the small one

**What it is.** The same server, running the model with **ONNX Runtime**, a
small and fast library for running AI models, on a normal processor (CPU).
No graphics card needed.

**Why we need it.** Most people don't have a gaming graphics card. A 6 GB
install just to hear text read aloud is too much. Lite is the "works
everywhere" option: old laptops, office PCs, a small cloud server.

**Good:** small (~400 MB in total), works on any computer, 4–5× faster than
real time on a 6-core processor, all 54 voices, uses ~350–800 MB of memory.

**Not so good:** slower than the GPU engine (about 1 second before the first
word), and it keeps your processor busy while it reads.

It comes in three sizes of the same model ("precisions"):
**fp16** (default, best balance), **int8** (smallest), **fp32** (full size).
They sound almost the same; see [benchmarks](benchmarks.md#lite-model-precision-int8-vs-fp16-vs-fp32-ryzen-5-3600-6-threads).

```bash
./kokoro-reader setup --engine lite
./kokoro-reader start --engine lite
```

### 3. In-browser engine: the no-install one

**What it is.** The model runs **inside Chrome itself**, using the extension's
own copy of *kokoro-js*. It uses your graphics card through **WebGPU** if
Chrome allows it, and otherwise your processor through **WebAssembly** (WASM).

**Why we need it.** Some people can't install programs: a work computer, a
school computer, or they just don't want to open a terminal. With this
engine, installing the extension is all you do.

**Good:** nothing to install, works offline after the first use, your text
never leaves Chrome.

**Not so good:**
- The first use downloads the model once (~325 MB).
- Chrome uses ~1.5 GB of memory while the model is loaded (freed after 5 idle minutes).
- Slower: about 4 seconds before the first word with WebGPU, about 7 with WASM.
- English voices only (28).
- On Linux, WebGPU must be switched on in `chrome://flags`.

![In-browser engine in the player](screenshots/player-browser.png)

---

## Ways to run the server (GPU or Lite)

The engine is *what* runs. These are *how* you start it.

| How | What it means | Why it exists |
|---|---|---|
| **Source** (`./kokoro-reader start`) | Runs from this folder, in its own Python environment made by `uv` | Simplest on your own computer; nothing installed system-wide, no sudo |
| **Docker** (`./kokoro-reader start --docker`) | Runs inside a container | No Python setup at all; easy on servers; same everywhere |
| **VPS / home server** (`--host 0.0.0.0 --api-key …`) | One server that other devices use over the network | One install for all your devices; the API key keeps strangers out |
| *Legacy venv* (`./server/kokoro.sh start venv`) | The old Kokoro-FastAPI server this project started with | Kept so old setups keep working; the GPU engine replaces it |

---

## The extension's Engine setting

In the toolbar popup:

| Setting | What happens |
|---|---|
| **Auto** (default) | Server if it answers, otherwise in-browser. The player adds "server offline" when it falls back. |
| **Local server** | Always the server. If it's off, you get a message telling you how to start it. |
| **In browser** | Always in Chrome, even if a server is running. |

---

## Side by side

Measured on the development PC (Ryzen 5 3600, GTX 1060 6 GB, 32 GB RAM).

| | GPU | Lite (fp16) | In browser: WebGPU | In browser: WASM |
|---|---|---|---|---|
| Install | ~2.9 GB | ~400 MB | nothing | nothing |
| First-use download | 353 MB | 206 MB | 325 MB | 325 MB |
| First word after you press play | **0.4 s** | ~1 s | ~4 s | ~7 s |
| Speed vs real time | **14×** | 4–5× | 4.9× | 1.4× |
| Memory while loaded | ~1.2 GB RAM + ~1.4 GB GPU | ~350–800 MB | ~1.5 GB (Chrome) | ~1.5 GB (Chrome) |
| Voices | 54 | 54 | 28 (English) | 28 (English) |
| English pronunciation | misaki (best) | espeak-ng | espeak-ng | espeak-ng |
| Needs | NVIDIA GPU | any computer | WebGPU-capable Chrome | any Chrome |

All engines free their memory after a few idle minutes and load again
(1–2 seconds) when you press play.

## Why have three at all?

Because "free and private" only matters if it runs on **your** computer.
One engine can't be both the fastest and the smallest: the fastest needs a
graphics card and gigabytes of libraries, and the smallest needs no install
but uses Chrome's memory and is slower. Three engines with one shared
interface mean everyone gets the best option their computer allows, and
the extension doesn't care which one is answering.

## Questions people ask

**Does any engine need PyTorch?**
No. PyTorch is a framework for *training* models: a whole car factory when we
only want to drive the car. Lite and GPU both use ONNX Runtime (a runtime is
all you need to *run* a model); the in-browser engine uses ONNX Runtime Web.
Dropping PyTorch cut the GPU install from 6.1 GB to 2.9 GB.

**How big are the Docker images?**
Lite: **538 MB**. GPU: **5.2 GB** (the CUDA libraries). Both download the
model once into a Docker volume.

**How do I free all the space?**
`./kokoro-reader uninstall` removes the models, both engines and the Docker
images (it lists everything and asks first).

**Can it read Bangla (Bengali)?**
Not well. Kokoro was trained on 8 languages (English, Spanish, French, Hindi,
Italian, Portuguese, Japanese, Chinese), and Bangla isn't one of them.

| Option for Bangla | Quality | Private? |
|---|---|---|
| Kokoro | poor (foreign accent) | yes |
| Meta MMS-TTS `mms-tts-ben` | understandable, a bit robotic | yes, runs locally (non-commercial licence) |
| Microsoft Edge online voices | very natural | no, text goes to Microsoft |

Adding a Bangla engine behind the same API is on the [roadmap](roadmap.md).

