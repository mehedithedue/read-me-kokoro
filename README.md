# Kokoro Reader

[![CI](https://github.com/mehedithedue/kokoro-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/mehedithedue/kokoro-reader/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**A free, private, open-source alternative to Speechify: a Chrome extension that reads web pages and AI chat replies aloud with natural voices, using the [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) text-to-speech model on your own computer.**

No account, no subscription, no character limits, and nothing you read is sent to the cloud.

![Kokoro Reader reading a page, with the current sentence highlighted and the options menu open](docs/screenshots/reading.png)

## Why

Long AI answers and articles are tiring to read on a screen, especially with dyslexia, low vision or tired eyes. Commercial readers like Speechify send your text to their servers and charge a monthly fee for good voices. Kokoro is small enough (82 million parameters) to run on an old gaming GPU, or even on the CPU, with voices that sound human.

## Features

- 🔊 **Floating player on every page**: play/pause, previous/next sentence, stop, speed 0.75×–2×
- 🖍️ **Highlights the sentence being read** in the colour you choose, and scrolls to follow it
- 🤖 **Reads the latest AI reply** on ChatGPT, Claude, Gemini, DeepSeek and Perplexity when nothing is selected
- ⌨️ **Alt+R** to read/pause, **Alt+Shift+R** to stop, or right-click → **Read with Kokoro**
- 👉 **Start anywhere**: Alt+click any text, or right-click → **Read from here**
- 📊 **Progress bar**: click it to jump to any part of the text
- 🎧 **Voice preview**: hear a voice in the popup before you pick it
- 📰 **Finds the article** on pages without proper tags, skipping menus, sidebars and footers
- 🧹 **Clean speech**: skips code blocks and citation marks like [1], says "link" instead of spelling out URLs, ignores markdown symbols
- 🎙️ **72 voices** in 9 languages, chosen from the popup or the player
- ⚡ **Starts speaking in ~0.3 s** on a GTX 1060: audio streams sentence by sentence as raw PCM, with no gaps
- 🌙 Dark mode, choice of corner, and an option to hide the floating button
- 🪶 **Light on resources**: the server frees GPU memory when idle, the audio page closes when reading ends, and the highlight never changes the page's HTML

<img src="docs/screenshots/popup.png" alt="Popup with Read/Stop, voice, speed and highlight colour" width="260">

## How it works

```
Chrome extension ──(HTTP, 127.0.0.1 only)──▶ Kokoro server (your PC) ──▶ GPU or CPU
   page text → clean → split into sentences → stream raw audio back → play + highlight
```

The extension cleans the text and splits it into sentences. It asks the local [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) server for each one, plays the streamed audio gaplessly with the Web Audio API, and highlights the sentence on the page. Details: [docs/architecture.md](docs/architecture.md).

## Performance

Measured with `server/scripts/benchmark.py` ([full results](docs/benchmarks.md)):

| Hardware | First audio (one sentence) | Speed vs real time |
|---|---|---|
| NVIDIA GTX 1060 6 GB | **0.31 s** | **17–18×** |
| Ryzen 5 3600, CPU only | 1.5 s | 3× |

---

## Quick start

Tested on **Ubuntu 24.04** and **Pop!_OS** with Chrome. Other Linux distributions should work too. Windows/macOS: see [Roadmap](#roadmap).

### What you need

| | Needed for |
|---|---|
| Linux, ~15 GB free disk | everything |
| Google Chrome 116+ (or Chromium, Brave, Edge) | the extension |
| `git`, `curl` | download |
| NVIDIA GPU + driver (`nvidia-smi` works), *optional* | fast speech; without it Kokoro runs on the CPU |

### 1. Download

```bash
git clone https://github.com/mehedithedue/kokoro-reader.git
cd kokoro-reader
```

### 2. Install the speech server (one time, no sudo)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh    # fast Python package manager (Windows: see uv docs)
# open a new terminal so `uv` is on your PATH, then:
./kokoro-reader doctor    # checks this computer and recommends an engine
./kokoro-reader setup     # installs the best engine for it
```

`setup` picks **gpu** if you have an NVIDIA or Apple GPU (~6 GB: PyTorch + CUDA), otherwise **lite** (~380 MB, CPU). Force one with `--engine gpu` or `--engine lite`. On Windows use `kokoro-reader.cmd`. No GPU and can't install anything? Skip to step 4 and use the in-browser engine.

### 3. Start the server

```bash
./kokoro-reader start                 # picks your installed engine
./server/scripts/test-tts.sh --play   # optional: you should hear a sentence
```

| Command | What it does |
|---|---|
| `./kokoro-reader start` | Start the server on http://127.0.0.1:8880 (`--engine gpu|lite`, `--docker`, `--port`) |
| `./kokoro-reader stop` | Stop it and free all memory (RAM, GPU) and the port |
| `./kokoro-reader status` | Is it running? Which engine? Memory |
| `./kokoro-reader logs -f` | Follow the server log |
| `./kokoro-reader doctor` | Check the setup and say how to fix problems |
| `./kokoro-reader voices` / `benchmark` | List voices / measure speed |

`./server/kokoro.sh` still works (it now calls `kokoro-reader`).

### 4. Install the extension

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose the `extension/` folder of this repo.
3. Pin it: 🧩 puzzle icon → 📌 next to **Kokoro Reader**.
4. Reload tabs that were already open.

### 5. Use it

- Select text and press **Alt+R**, or click the purple 🔊 button, or right-click → **Read with Kokoro**.
- Nothing selected? It reads the latest AI reply on chat sites, otherwise the main text of the page.
- **⚙** in the player: highlight colour, follow-along scrolling, voice.
- The toolbar popup shows whether the server is online and holds all settings.

If **Alt+R** does nothing, another extension may own it: change it at `chrome://extensions/shortcuts`.

### No server? Use the in-browser engine

The extension can also run Kokoro **inside Chrome**, with nothing to install.
In the popup, **Engine** has three choices:

| Engine | What it does |
|---|---|
| **Auto** (default) | Uses the local server if it's running, otherwise the in-browser engine |
| **Local server** | Always the server (GPU or Lite) |
| **In browser** | Always Kokoro inside Chrome |

- **First use** downloads the voice model once (~325 MB) from Hugging Face; Chrome caches it.
- It runs on the **GPU with WebGPU** if Chrome has it, otherwise on the **CPU (WebAssembly)**. The player shows which, e.g. `Browser · WebGPU`.
- The model lives only in the extension's hidden audio page (never in your tabs) and is unloaded after 5 idle minutes (change it under **In-browser engine** in the popup).

**Speed measured on the dev PC** (GTX 1060, Ryzen 5 3600): WebGPU 4.9× real time; CPU 1.4× real time (just enough, needs a 4+ core CPU). While reading it uses about 1.4–1.9 GB of Chrome's memory, freed when it unloads. On weak laptops a local Lite server is faster and lighter.

**Linux: turn on WebGPU** (Windows and macOS usually have it on):
1. Open `chrome://flags`, enable **Unsafe WebGPU Support** and **Vulkan**, then click **Relaunch**.
2. Check `chrome://gpu`: "WebGPU: Hardware accelerated".

**Force a mode for testing:** popup → **In-browser engine** → tick **Force CPU (WASM)** for WebAssembly; untick it (with the flags above) for WebGPU.

---

## Project structure

```
kokoro-reader/
├── extension/                 Chrome extension (Manifest V3, plain JS, no build step)
│   ├── manifest.json
│   ├── background.js          service worker: menu, shortcuts, message routing
│   ├── offscreen.html/.js     streams PCM from the server and plays it (Web Audio)
│   ├── content.js/.css        floating player, page text, sentence highlight
│   ├── popup/                 toolbar popup: Read/Stop and settings
│   ├── lib/                   textCleaner, chunker, textLocator, settings
│   ├── config/siteSelectors.js  where AI chat sites put their replies
│   └── icons/
├── server/
│   ├── kokoro_reader/         the server (gpu + lite engines) and the kokoro-reader CLI
│   ├── kokoro.sh              old entry point, now calls kokoro-reader
│   ├── docker-compose.gpu.yml / .cpu.yml
│   ├── .env.example           settings template (copy to .env)
│   └── scripts/               check-gpu.sh, test-tts.sh, benchmark.py
├── tests/                     node:test unit tests
├── tools/                     lint.mjs, make-icons.py
└── docs/                      architecture, server guide, benchmarks, learning notes
```

## Development

Working with an AI coding agent? Project rules and commands are in [AGENTS.md](AGENTS.md) (also read via `CLAUDE.md` and `.cursor/rules/`).

```bash
npm test         # unit tests (Node 20+, no dependencies)
npm run lint     # syntax, manifest and "no secrets/audio committed" checks
```

After changing extension code, click ↻ on the extension in `chrome://extensions` and reload the page. CI runs both commands on every push.

## Troubleshooting

| Problem | Fix |
|---|---|
| Popup says **Server offline** | `./kokoro-reader start` (or set Engine to Auto to read in the browser) |
| Nothing happens on a page | Reload the tab (it was open before the extension was installed). Chrome pages (`chrome://…`, Web Store) can't be read |
| "Kokoro Reader was updated. Please reload this page." | Reload the tab after reloading the extension |
| First sentence takes ~2 s after a break | Normal: the server freed GPU memory while idle and is reloading the model. Change `MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS` in `server/.env` |
| No highlight on a site | Some sites re-render their text; reading still works. Check a colour other than ⊘ is picked in ⚙ |
| Audio sounds garbled or silent (in-browser engine) | Kokoro checks for this and switches to the CPU by itself. Otherwise tick **Force CPU (WASM)**, update your GPU driver, or use a local server |
| In-browser engine is slow | No WebGPU, so it runs on the CPU: enable WebGPU (see above) or start the Lite server (`./kokoro-reader setup --engine lite && ./kokoro-reader start --engine lite`) |
| Chrome uses a lot of memory | The in-browser model takes ~1.5 GB while loaded: lower **Unload model after** in the popup, or use a local server |
| More server help | [docs/server-guide.md](docs/server-guide.md) |

## Similar projects

Other people have built Kokoro readers too. Kokoro Reader's focus is **AI chat replies**, a **one-command start/stop that frees all GPU memory**, and **measured performance**. Ideas borrowed (re-implemented, not copied):

- [armand0e/kokoro-reader](https://github.com/armand0e/kokoro-reader): runs Kokoro in the browser with WebGPU. Inspired the progress bar and the roadmap item below.
- [hareesh-r/kokoro-reader](https://github.com/hareesh-r/kokoro-reader): word-level highlight, Alt+click to start from a word, voice preview.
- [Read Aloud](https://github.com/Read-Aloud/read-aloud): the well-known reader extension (browser and cloud voices).

## Roadmap

- Agentic mode: an LLM summarises a long answer first, then reads the summary
- Word-level highlighting
- Firefox support
- Windows (PowerShell) and macOS start scripts
- Optional remote server (VPS) with HTTPS and an API key

## Credits

- [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) by **hexgrad**, the text-to-speech model (Apache 2.0)
- [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) by **remsky**, the OpenAI-compatible server this project runs
- [espeak-ng](https://github.com/espeak-ng/espeak-ng) for phonemes (GPL-3.0; bundled in the in-browser engine, see `extension/vendor/README.md`)
- [kokoro-js](https://www.npmjs.com/package/kokoro-js) by **Xenova** and [Transformers.js](https://github.com/huggingface/transformers.js) by **Hugging Face**, the in-browser engine (Apache 2.0)
- [ONNX Runtime](https://onnxruntime.ai/) by **Microsoft** (MIT), used by the Lite server and the in-browser engine
- [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) by **thewh1teagle** (MIT), the Lite server's model runner

## License

[MIT](LICENSE) © 2026 Mehedi Hasan
