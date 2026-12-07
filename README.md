<div align="center">

<img src="extension/icons/icon128.png" alt="" width="80">

# Kokoro Reader

**Free, private text-to-speech for Chrome. Reads web pages and AI chat replies aloud with natural voices, running entirely on your own computer.**

[![CI](https://github.com/mehedithedue/kokoro-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/mehedithedue/kokoro-reader/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Chrome MV3](https://img.shields.io/badge/Chrome-Manifest%20V3-4285F4?logo=googlechrome&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/server-Python%203.11%2B-3776AB?logo=python&logoColor=white)
![Runs locally](https://img.shields.io/badge/data-never%20leaves%20your%20PC-7c3aed)

No account · no subscription · no character limits · works offline

<img src="docs/screenshots/reading.png" alt="Kokoro Reader reading an article: the current sentence is highlighted and the floating player shows the engine, the sentence and the controls" width="900">

</div>

## Why

Long AI answers and articles are tiring to read on a screen, especially with
dyslexia, low vision, or simply tired eyes. Listening lets you rest your eyes
and still follow every word, because the sentence being read is highlighted.

Commercial readers send your text to their servers and charge a monthly fee
for good voices. Kokoro Reader uses
[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), an open voice model
small enough to run on an old gaming graphics card, a normal laptop
processor, or even **inside Chrome itself**. Nothing you read leaves your computer.

## Features

| | |
|---|---|
| 🔊 **Floating player** on every page: play/pause, previous/next sentence, speed 0.75×–2×, a progress bar you can click | 🖍️ **Sentence highlighting** in your colour, scrolling to follow along |
| 🤖 **Reads the latest AI reply** on ChatGPT, Claude, Gemini, DeepSeek and Perplexity | 📰 **Finds the article** and skips menus, sidebars and ads |
| 👉 **Start anywhere**: Alt+click a sentence, or right-click → *Read from here* | ⌨️ **Alt+R** read/pause, **Alt+Shift+R** stop, right-click → *Read with Kokoro* |
| 🧹 **Clean speech**: skips code blocks and citation marks like [1], says "link" instead of reading URLs | 🎧 **Up to 54 voices** in 9 languages, with a preview button |
| ⚡ **Starts speaking in 0.3 s** on a GPU; audio streams sentence by sentence with no gaps | 🧠 **Three engines**: GPU, Lite (any CPU) or In-browser (nothing to install) |
| 🌙 **Dark mode** and a choice of corner | 🪶 **Frees memory when idle**: the model unloads after a few minutes |

<table>
<tr>
<td align="center" valign="top"><img src="docs/screenshots/popup.png" alt="Toolbar popup: Read and Stop, engine, voice with preview, speed, highlight colour, in-browser engine options" width="250"><br><sub>Toolbar popup</sub></td>
<td align="center" valign="top"><img src="docs/screenshots/settings.png" alt="Player options: highlight colour, follow along, voice" width="340"><br><sub>Player options</sub><br><br><img src="docs/screenshots/dark.png" alt="Reading in dark mode" width="460"><br><sub>Dark mode</sub></td>
</tr>
</table>

## Choose your engine

The extension always works the same way. Only **where the voice model runs** changes:

| | **In browser** | **Lite** | **GPU** |
|---|---|---|---|
| Install | nothing | ~400 MB, no sudo | ~2.9 GB, no sudo, no PyTorch |
| Runs on | Chrome (WebGPU or CPU) | any processor | NVIDIA GPU |
| First word after Play | ~4–7 s | ~1 s | **0.4 s** |
| Best for | locked-down or shared computers | most laptops, small servers | the fastest experience |
| Player shows | <img src="docs/screenshots/player-browser.png" width="220" alt="Browser · CPU (WASM)"> | <img src="docs/screenshots/player-lite.png" width="220" alt="Lite · CPU · Source"> | <img src="docs/screenshots/player-gpu.png" width="220" alt="GPU · CUDA · Source"> |

**Not sure?** Leave the popup's **Engine** on **Auto**: it uses your server
when one is running and the in-browser engine when it isn't. The full
plain-English guide, with every number, is in [docs/engines.md](docs/engines.md).

## Quick start

### 1. Install the extension (everyone)

```bash
git clone https://github.com/mehedithedue/kokoro-reader.git
```

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose the `kokoro-reader/extension` folder.
3. Pin it: 🧩 → 📌 next to **Kokoro Reader**.

**That's enough to start.** Press **Alt+R** on any article. With no server
running, it uses the in-browser engine (the first time, it downloads the
voice model once, ~325 MB).

### 2. Optional: a local server (faster, lighter on Chrome)

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/), a small Python installer (no sudo):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # Windows: see the uv link above
cd kokoro-reader
./kokoro-reader doctor    # checks your computer and recommends an engine
./kokoro-reader setup     # installs that engine (GPU if you have one, else Lite)
./kokoro-reader start     # runs it on http://127.0.0.1:8880
```

On Windows, use `kokoro-reader.cmd` instead of `./kokoro-reader`. The
extension finds the server by itself; the player then shows **GPU** or **Lite**.

| Command | What it does |
|---|---|
| `./kokoro-reader start` | Start the server (`--engine gpu\|lite`, `--docker`, `--port`) |
| `./kokoro-reader stop` | Stop it and free all memory and the port |
| `./kokoro-reader status` | Is it running? Which engine? How much memory? |
| `./kokoro-reader doctor` | Check everything and say how to fix problems |
| `./kokoro-reader logs -f` | Follow the server log |
| `./kokoro-reader voices` | List the voices |
| `./kokoro-reader benchmark` | Measure the speed on your computer |
| `./kokoro-reader cache` | Where the model files are and how big (`cache clear` deletes them) |

<details>
<summary><b>Example: <code>./kokoro-reader doctor</code> on the development PC</b></summary>

```
Machine
▸ Linux 7.0.0-44-generic (x86_64), 12 CPU threads, 31 GB RAM
✔ Python 3.12.3 (for this tool)
✔ uv: uv 0.9.18 (installs the engines)
✔ Free disk: 134 GB

GPU
✔ NVIDIA GeForce GTX 1060 6GB, 6 GB, driver 580.196.07, compute 6.1
▸ Pascal GPU: the gpu engine uses the fp32 model (Pascal is slow at fp16)

Engines
✔ lite: installed, models: fp16, fp32
✔   fp16 model files: checksums OK
✔   fp32 model files: checksums OK
✔ gpu: installed, ONNX Runtime runs on CUDAExecutionProvider ← best for this machine
✔   fp32 model files: checksums OK

Server
▸ Not running (port 8880 is free)

✔ All good
```

</details>

### 3. Use it

- **Select text** and press **Alt+R**, click the purple 🔊 button, or right-click → **Read with Kokoro**.
- **Nothing selected?** It reads the latest AI reply on chat sites, otherwise the article.
- **Alt+click** any sentence to start reading from there.
- **⚙** in the player: highlight colour, follow-along scrolling, voice.

If **Alt+R** does nothing, another extension owns it: change it at `chrome://extensions/shortcuts`.

## How it works

```mermaid
flowchart LR
    subgraph Chrome
        P["Web page<br/>content script: text,<br/>player, highlight"]
        B["Service worker<br/>menus, shortcuts"]
        O["Offscreen page<br/>picks the engine,<br/>plays the audio"]
        W["In-browser engine<br/>kokoro-js · WebGPU / WASM"]
    end
    S["Local server :8880<br/>ONNX Runtime: GPU engine (CUDA)<br/>or Lite engine (CPU)"]
    P -- "sentences" --> B --> O
    O -- "Auto / Local server" --> S
    O -- "Auto, server off / In browser" --> W
    S -- "streamed audio (PCM)" --> O
    W -- "audio" --> O
    O -- "now reading sentence n" --> P
```

1. The page script finds the text (your selection, the AI reply, or the article), cleans it and splits it into sentences.
2. A hidden offscreen page asks an engine for each sentence: the local server (streamed raw audio over `127.0.0.1`) or the in-browser engine.
3. The audio plays without gaps (Web Audio, up to 20 s buffered ahead) while the page highlights the sentence being spoken.

Deep dive: [architecture](docs/architecture.md) · [engines](docs/engines.md) · [server guide](docs/server-guide.md)

## Performance

Development PC: Ryzen 5 3600, GTX 1060 6 GB. Full results: [docs/benchmarks.md](docs/benchmarks.md).

| Engine | First audio (one sentence) | Speed vs real time | Memory while loaded |
|---|---|---|---|
| GPU (ONNX Runtime, CUDA) | **0.4 s** | **14×** | ~1.4 GB GPU + 1.2 GB RAM |
| Lite (ONNX Runtime, CPU, fp16) | ~1 s | 4–5× | ~350–800 MB |
| In browser, WebGPU | ~4 s | 4.9× | ~1.5 GB in Chrome |
| In browser, WASM | ~7 s | 1.4× | ~1.5 GB in Chrome |

## Privacy

- **Text never leaves your computer.** The server listens on `127.0.0.1` only; the in-browser engine runs inside Chrome.
- **No audio is saved.** Audio streams through memory and is played, never written to disk.
- **Only downloads:** the model files, once, from Hugging Face and GitHub, each checked against a pinned SHA-256 checksum.
- **No analytics, no account.** Remote access (for example from a VPS) is opt-in and requires an API key.

## Troubleshooting

| Problem | Fix |
|---|---|
| Popup says **Server offline** | `./kokoro-reader start`, or leave Engine on **Auto** to read in the browser |
| Nothing happens on a page | Reload the tab (it was open before the extension was installed). `chrome://` pages and the Web Store can't be read |
| "Kokoro Reader was updated. Please reload this page." | Reload the tab after updating the extension |
| First sentence is slow after a break | Normal: the model was unloaded while idle and is loading again (1–2 s) |
| In-browser engine is slow | It's on the CPU. Enable WebGPU (Linux: `chrome://flags` → **Unsafe WebGPU Support** + **Vulkan**, then check `chrome://gpu`), or use the Lite server |
| In-browser audio garbled or silent | It switches to the CPU by itself; otherwise tick **Force CPU (WASM)** in the popup |
| Chrome uses a lot of memory | The in-browser model takes ~1.5 GB while loaded: lower **Unload model after**, or use a server |
| Anything with the server | `./kokoro-reader doctor`, then [docs/server-guide.md](docs/server-guide.md) |

## FAQ

**Is it really free?** Yes. MIT license, no paid tier. The voice model is Apache 2.0.

**Does it work offline?** Yes, once the model has been downloaded.

**Windows and macOS?** The extension works in any Chromium browser on any
system. The `kokoro-reader` command is written for Linux, macOS and Windows;
so far it has been tested on Linux.

**Which languages?** English sounds best (American and British voices). The
Lite engine also speaks Spanish, French, Hindi, Italian and Portuguese, plus
Japanese and Mandarin Chinese with simpler (less natural) pronunciation.
Bangla isn't supported by Kokoro; see [engines.md](docs/engines.md#questions-people-ask).

**Does it need PyTorch?** No. Every engine uses ONNX Runtime, which only
*runs* models. The GPU install is ~2.9 GB (mostly NVIDIA's CUDA libraries),
less than half of what PyTorch needed.

**How do I remove everything?** `./kokoro-reader uninstall`: models, engines
and Docker images, after showing what it will delete.

**Docker?** `./kokoro-reader start --docker` builds and runs our own images
(Lite 538 MB, GPU 5.2 GB): non-root, read-only, port on 127.0.0.1 only.

## How it compares

| | Kokoro Reader | Typical Kokoro extension | Cloud readers |
|---|---|---|---|
| Free, runs locally | ✅ | ✅ | ❌ paid, text sent to their servers |
| No-install option (in browser) | ✅ | some | ✅ |
| Fast GPU server **and** small CPU server | ✅ both, same API | usually one | n/a |
| Reads AI chat replies | ✅ 5 chat sites | rarely | some |
| One command to set up, start, stop, diagnose | ✅ `kokoro-reader` | manual steps | n/a |
| Measured benchmarks, tests, CI | ✅ | rarely | n/a |

Ideas borrowed (re-implemented, not copied) from
[armand0e/kokoro-reader](https://github.com/armand0e/kokoro-reader) (in-browser WebGPU, progress bar),
[hareesh-r/kokoro-reader](https://github.com/hareesh-r/kokoro-reader) (Alt+click to start, voice preview) and
[Read Aloud](https://github.com/Read-Aloud/read-aloud).

## Roadmap

Next up: smarter reading of tables, code
and numbers, a side-panel reader, an options page for a remote server, and a
Bangla engine. Full list: [docs/roadmap.md](docs/roadmap.md).

## Project structure

```
kokoro-reader/
├── kokoro-reader, .cmd        the server command (setup, start, stop, doctor…)
├── extension/                 Chrome extension (Manifest V3, plain JS, no build step)
│   ├── content.js/.css        page text, floating player, sentence highlight
│   ├── background.js          service worker: menus, shortcuts, message routing
│   ├── offscreen.html/.js     picks the engine, plays the audio (Web Audio)
│   ├── engines/               server engine + in-browser engine (worker)
│   ├── vendor/                kokoro-js + ONNX Runtime Web (licenses, checksums)
│   ├── popup/                 toolbar popup
│   └── lib/, config/          text cleaning, sentence splitting, AI-site selectors
├── server/
│   ├── kokoro_reader/         HTTP API, gpu + lite engines, CLI, model downloads
│   ├── tests/                 unit, CLI and API contract tests (pytest)
│   ├── scripts/               test-tts.sh, benchmark.py, compare_precision.py
│   ├── docker-compose.yml     Docker, one profile per engine (lite, gpu)
│   └── kokoro.sh              older entry point, now calls kokoro-reader
├── docker/                    Dockerfile.lite, Dockerfile.gpu
├── .github/workflows/         CI: tests, lint, CLI on 3 OSes, lite image (amd64 + arm64)
├── tests/                     extension unit tests (node:test)
├── tools/                     lint, screenshots, demo page
└── docs/                      engines, architecture, server guide, benchmarks, roadmap, learning notes
```

## Development

AI coding agents: the project rules are in [AGENTS.md](AGENTS.md).

```bash
npm test && npm run lint                  # extension tests + checks (Node 20+, no dependencies)
cd server && uv run pytest                # server tests (no model needed)
KOKORO_TEST_URL=http://127.0.0.1:8880 uv run pytest tests/test_contract.py   # check any running server
node tools/screenshots.mjs reading popup  # regenerate the README screenshots
```

After changing extension code, click ↻ on the extension in `chrome://extensions` and reload the page.

## Credits

- [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) by **hexgrad**, the voice model (Apache 2.0), and its reference code [kokoro](https://github.com/hexgrad/kokoro)
- [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) by **thewh1teagle** (MIT): the ONNX model files, and the idea for running Kokoro on ONNX Runtime
- [misaki](https://github.com/hexgrad/misaki) by **hexgrad** (Apache 2.0): pronunciation (text → phonemes), with [spaCy](https://spacy.io/) (MIT)
- [kokoro-js](https://www.npmjs.com/package/kokoro-js) by **Xenova** and [Transformers.js](https://github.com/huggingface/transformers.js) by **Hugging Face** (Apache 2.0), the in-browser engine
- [ONNX Runtime](https://onnxruntime.ai/) by **Microsoft** (MIT)
- [espeak-ng](https://github.com/espeak-ng/espeak-ng) for pronunciation (GPL-3.0; bundled, see `extension/vendor/README.md`)
- [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) by **remsky**, the server this project started on (still available as the legacy mode)

## License

[MIT](LICENSE) © 2026 Mehedi Hasan
