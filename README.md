<div align="center">

<img src="extension/icons/icon128.png" alt="" width="80">

# Read Me, Kokoro

**Free, private text-to-speech for Chrome.**
Reads web pages and AI chat answers aloud with natural voices, running entirely on your own computer.

[![CI](https://github.com/mehedithedue/read-me-kokoro/actions/workflows/ci.yml/badge.svg)](https://github.com/mehedithedue/read-me-kokoro/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Chrome MV3](https://img.shields.io/badge/Chrome-Manifest%20V3-4285F4?logo=googlechrome&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/server-Python%203.11%2B-3776AB?logo=python&logoColor=white)
![Runs locally](https://img.shields.io/badge/data-never%20leaves%20your%20PC-7c3aed)

No account · no subscription · no character limits · works offline

<img src="docs/screenshots/demo.gif" alt="Demo: clicking the speaker button starts reading; the highlight moves sentence by sentence while the floating player counts along" width="860">

</div>

## Why

Long AI answers and articles are tiring to read on a screen, especially with
dyslexia, low vision or tired eyes. Paid readers send your text to their
servers. Read Me, Kokoro uses the open [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)
voice model on **your** machine: free, private, and it highlights each sentence as it reads.

### Why offline, in-browser reading matters

- **Your text stays yours.** What you read is often private: medical results, contracts, work email, your own AI chats. Here it is turned into speech on your device and never uploaded.
- **Works without internet.** On a plane, on a weak connection, or on a network that blocks cloud services: once the voice model is downloaded, reading still works.
- **Nothing to install.** The in-browser engine runs inside Chrome, so it also works on school, library and office computers where you can't install programs.
- **No limits and no cost.** There's no account, no quota and no per-character price, so reading every long answer is free.
- **Always there when you need it.** For people who rely on listening (dyslexia, low vision, eye strain), a reader that works everywhere and offline is a daily tool, not a luxury.

## Features

- 🤖 **Reads the latest AI reply** on ChatGPT, Claude, Gemini, DeepSeek and Perplexity, or the main article on any page
- 💬 **Q&A sites** (Stack Overflow, Ask Ubuntu, all Stack Exchange): the question and each answer, without votes, comments or sidebars
- 🖍️ **Sentence highlighting** that follows along
- ⌨️ **Alt+R** read/pause · **Alt+.** / **Alt+,** next/previous sentence · **Alt+click** a sentence to start there · right-click → *Read with Kokoro*
- ♿ **Keyboard and screen-reader friendly player**: Space pause, ←/→ sentence, Esc stop; every control is labelled
- 🎧 **54 voices**, 9 languages, speed 0.75×–2×
- 🧹 **Clean speech**: skips code blocks, citation marks and emojis, reads → as "to", doesn't spell out URLs
- 🔒 **Private**: no cloud, no tracking; audio is streamed in memory, never saved

## Choose how it runs

The extension is always the same. Only **where the voice is generated** changes:

| | 🌐 **In browser** | 💻 **Lite** (recommended) | ⚡ **GPU** |
|---|---|---|---|
| **Who it's for** | Can't install software (work or school PC) | Most laptops and desktops, small servers | People with an NVIDIA graphics card |
| **Install** | Nothing | ~400 MB | ~2.9 GB |
| **First word after Play** | ~4–7 s | ~1 s | **~0.4 s** |
| **Speed** (× real time) | 1.4–5× | 4–5× | **14×** |
| **Runs on** | Chrome (WebGPU or CPU) | Any processor | NVIDIA GPU (CUDA) |

**Why three?** No single option can be fastest, smallest *and* install-free.
The GPU is fastest but needs NVIDIA hardware. Lite runs on any computer with a
small install. In-browser needs no install at all but is slower and uses
Chrome's memory. All three speak the same API, so the extension never cares
which one answers. Leave **Engine: Auto** and it uses your server when it's
running, otherwise the browser. Details: [docs/engines.md](docs/engines.md).

None of them uses PyTorch: the server engines run on ONNX Runtime and the browser engine on ONNX Runtime Web.

## Quick start

It is **not** on the Chrome Web Store yet. You load the folder from this repo
(Chrome calls that “unpacked”).

### 1. Get the code

```bash
git clone https://github.com/mehedithedue/read-me-kokoro.git
cd read-me-kokoro
```

(Or download the ZIP from GitHub → **Code** → **Download ZIP**, then unzip it.)

### 2. Add the extension in Chrome

1. Open Chrome and go to: `chrome://extensions`
2. Turn on **Developer mode** (top-right switch).
3. Click **Load unpacked**.
4. Select the **`extension`** folder inside this project  
   (full path looks like `…/read-me-kokoro/extension` — pick that folder, **not** the repo root).
5. You should see **Read Me, Kokoro** in the list with its icon.

Optional: click the puzzle-piece icon in Chrome’s toolbar → pin **Read Me, Kokoro** so the speaker button stays visible.

### 3. Try it

1. Open any article or ChatGPT / Claude / Gemini page.
2. Press **Alt+R** (or click the extension icon → Play).  
   On Linux, if the shortcut does nothing: `chrome://extensions/shortcuts` → set **Read / pause**.
3. With no server running, it reads **in the browser** (first run downloads the voice model).

### 4. Optional: a local server (faster)

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/), no sudo.

**Lite** (recommended for most people, ~400 MB):

```bash
./kokoro-reader setup --engine lite
./kokoro-reader start --engine lite   # http://127.0.0.1:8880; the extension finds it
```

**GPU** (NVIDIA only, ~2.5 GB of CUDA libraries — opt in):

```bash
./kokoro-reader setup --engine gpu
./kokoro-reader start --engine gpu
```

Plain `./kokoro-reader setup` asks before the GPU download if it finds an NVIDIA card; the default answer installs Lite. Windows: use `kokoro-reader.cmd`.

Leave the extension on **Engine: Auto** (popup). When the server is up it uses it; otherwise it stays in-browser.

## Commands

| Command | Does |
|---|---|
| `./kokoro-reader doctor` | Checks this computer and recommends an engine |
| `./kokoro-reader setup --engine lite\|gpu` | One-time install (models are checksum-verified). Omit `--engine` to be asked |
| `./kokoro-reader start --engine lite\|gpu` · `stop` · `status` · `logs -f` | Run and watch the server; `stop` frees RAM, GPU memory and the port |
| `./kokoro-reader start --docker` | Same server in Docker (Lite 538 MB, GPU 5.2 GB image) |
| `./kokoro-reader uninstall` | Removes models, engines and Docker images to free all the space |

## How it works

```mermaid
flowchart LR
    P["Web page<br/>text · player · highlight"] --> O["Extension<br/>picks the engine, plays audio"]
    O -- "Auto / Local server" --> S["Local server 127.0.0.1:8880<br/>ONNX Runtime · Lite (CPU) or GPU (CUDA)"]
    O -- "No server / In browser" --> W["In-browser engine<br/>WebGPU or WASM"]
    S -- "streamed audio" --> O
    W -- "audio" --> O
```

The extension splits text into sentences, asks the engine for one at a time,
and plays them gaplessly while highlighting the current sentence. The server
listens on your machine only; anything wider requires an API key.

## Performance

Ryzen 5 3600 · GTX 1060 6 GB · voice `af_heart`. Full results: [docs/benchmarks.md](docs/benchmarks.md).

| Engine | First audio | Speed | Memory |
|---|---|---|---|
| GPU (CUDA, fp32) | 0.41 s | 14× | ~1.4 GB GPU + 1.2 GB RAM |
| Lite (CPU, fp16) | ~1 s | 4–5× | ~350–800 MB RAM |
| In browser (WebGPU / WASM) | ~4 s / ~7 s | 4.9× / 1.4× | ~1.5 GB in Chrome |

## Documentation

| | |
|---|---|
| [Engines](docs/engines.md) | Every mode in plain English, and who it's for |
| [Server guide](docs/server-guide.md) | Setup, Docker, remote server with an API key, troubleshooting |
| [Architecture](docs/architecture.md) | How every part works, with diagrams |
| [Benchmarks](docs/benchmarks.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md) | |

## Development

```bash
npm test && npm run lint     # extension tests + checks (Node 20+, no dependencies)
cd server && uv run pytest   # server tests (no model needed)
```

Project rules (for people and AI agents) are in [AGENTS.md](AGENTS.md). Contributions are welcome.

## Credits

[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) and [misaki](https://github.com/hexgrad/misaki) by hexgrad (Apache 2.0) ·
[kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) model files (MIT) ·
[kokoro-js](https://www.npmjs.com/package/kokoro-js) / [Transformers.js](https://github.com/huggingface/transformers.js) (Apache 2.0) ·
[ONNX Runtime](https://onnxruntime.ai/) (MIT) · [espeak-ng](https://github.com/espeak-ng/espeak-ng) (GPL-3.0, bundled) ·
[Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI), where this project started.

## License

[MIT](LICENSE)
