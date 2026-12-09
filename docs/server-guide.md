# Kokoro server guide

How to set up, run and stop the local Kokoro text-to-speech server that the
Read Me, Kokoro extension talks to.

The server is [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI)
(by remsky), which wraps the [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)
model (by hexgrad) in an OpenAI-compatible HTTP API.

- API: `http://127.0.0.1:8880` (only reachable from this computer)
- Web player: <http://127.0.0.1:8880/web/>
- API docs: <http://127.0.0.1:8880/docs>

---

## The kokoro-reader server

`server/kokoro_reader/` is the server both engines share, and the
`kokoro-reader` command (repo root; `kokoro-reader.cmd` on Windows) installs
and runs it. Both engines are the same ONNX Runtime engine: **lite** on the
CPU, **gpu** on an NVIDIA card (~2.9 GB, no sudo, no PyTorch):

```bash
./kokoro-reader setup --engine gpu    # one time
./kokoro-reader start --engine gpu
```

Run the API tests (no model needed): `cd server && uv run pytest`.

## Quick reference

All commands run from the repository root (`kokoro-reader/`).

| What | Command |
|---|---|
| One-time install | `./kokoro-reader setup` (asks before the ~2.5 GB GPU install; default is lite). Or `--engine lite` / `--engine gpu` to choose. |
| Smallest lite install (~290 MB) | `./kokoro-reader setup --engine lite --precision int8` |
| Start | `./kokoro-reader start` (`--engine gpu|lite`, `--docker`, `--port 8881`) |
| Start for other computers (VPS) | `./kokoro-reader start --host 0.0.0.0 --api-key <long-random-text>` |
| **Stop everything** | `./kokoro-reader stop` |
| Is it running? | `./kokoro-reader status` |
| Watch the logs | `./kokoro-reader logs -f` (Ctrl+C to quit) |
| Check the setup | `./kokoro-reader doctor` |
| Run in this terminal | `./kokoro-reader start --foreground` |
| Legacy Kokoro-FastAPI (deprecated) | `./server/kokoro.sh setup-venv`, then `./server/kokoro.sh start venv` |
| Check Docker can see the GPU | `./server/scripts/check-gpu.sh` |
| Test the running server | `./server/scripts/test-tts.sh` (`--play` to hear it) |
| Measure speed | `./kokoro-reader benchmark` |

### What `stop` guarantees

`stop` shuts down **every** Kokoro server this repo can start, whichever mode
it was started in, and then checks that nothing is left:

1. **Docker:** `docker compose down` *removes* the container (not just pauses
   it), so its GPU memory is freed and it won't come back on reboot.
2. **venv:** sends SIGTERM to the server's whole process group (the server
   and every child it started), waits up to 15 s, then SIGKILL if needed.
3. **Stray process:** if the PID file was lost, it finds a server started
   from this repo's venv (by command *and* working directory) and stops it.
4. **Clean up:** deletes leftover audio in `api/temp_files/` (the built-in web
   player asks the server to keep a copy of each clip).
5. **Verify:** prints whether port 8880 is free and the current GPU memory.

Measured on the GTX 1060: GPU memory drops from ~1.9 GB to ~1.1 GB on stop.
The ~1.1 GB left over belongs to the desktop (Xorg, browser), not Kokoro.

The server does **not** start by itself at boot. Run `start` when you want
to use it, and `stop` when you're done.

### Saving GPU memory while it runs

You don't have to `stop` between reading sessions. With
`MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS=300` in `server/.env` (the default in
`.env.example`), the server unloads the model after 5 idle minutes. Kokoro's
GPU memory drops from ~850 MB to ~120 MB, and the next request reloads it
automatically (that one sentence takes ~2 s instead of ~0.3 s). Set it to
`0` to keep the model loaded all the time.

---

## Lite mode: the small CPU server

For laptops without an NVIDIA GPU, or when you don't want the ~2.9 GB of
CUDA libraries. `server/kokoro_reader/` (engine `lite`) is a small Python server that
answers the same API as Kokoro-FastAPI (`/health`, `/v1/audio/voices`,
`/v1/audio/speech` with streamed PCM), so the extension works unchanged.

| | lite | gpu |
|---|---|---|
| Disk | **~400 MB** (packages + 177 MB fp16 model + 28 MB voices) | ~2.9 GB packages (CUDA libraries) + 353 MB fp32 model |
| Needs | `uv` only (espeak-ng is bundled, no sudo) | NVIDIA driver 535+, `uv` |
| Speed (Ryzen 5 3600 / GTX 1060) | 4–5× real time (fp16), first audio ~1 s | 14× real time, first audio ~0.4 s |
| Memory | ~200 MB ready, ~400 MB speaking, ~140 MB after idle unload | ~1.4 GB GPU + ~1.2 GB RAM |
| English pronunciation | espeak-ng | misaki + spaCy (better) |
| Voices | 54 | 54 |

How it's small: it runs an **ONNX** export of the same Kokoro-82M model
(files from [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx), MIT) with
ONNX Runtime; our own small engine (`engines/onnx.py`) turns phonemes into tokens and runs it. Three precisions; `setup-lite` downloads
**fp16** unless you name another, and checks every file against a fixed
SHA-256 checksum:

| `setup-lite …` | Download | Speed (Ryzen 3600) | Peak RAM | Pick it when |
|---|---|---|---|---|
| `fp16` (default) | 177 MB | 3.8× | ~785 MB | almost always |
| `int8` | 92 MB | 3.0× | ~690 MB | disk or RAM is very tight |
| `fp32` | 326 MB | 3.8× | ~960 MB | you want the exact reference output |

`start lite` uses `KOKORO_LITE_PRECISION` from `server/.env`, else the model
you downloaded. Details and how to listen to them side by side:
[benchmarks](benchmarks.md#lite-model-precision-int8-vs-fp16-vs-fp32-ryzen-5-3600-6-threads).

### Where the model files live

Both engines download their model on first use (or during `setup`) into
your per-user data folder, check every file's SHA-256, and share it with
every way of running the server:

| System | Folder |
|---|---|
| Linux | `~/.local/share/kokoro-reader/models/` |
| macOS | `~/Library/Application Support/kokoro-reader/models/` |
| Windows | `%LOCALAPPDATA%\kokoro-reader\models\` |

`./kokoro-reader cache` shows the sizes, `./kokoro-reader cache clear` frees
the space (it asks first). Move it with `KOKORO_DATA_DIR`. The file list
with checksums is `server/kokoro_reader/models.json` (gpu files pinned to one
Hugging Face commit). Files from before v2 (`server/.lite/models`, the
Hugging Face cache) are reused instead of downloaded again.

### Check any server against the API (contract tests)

```bash
cd server
KOKORO_TEST_URL=http://127.0.0.1:8880 uv run pytest tests/test_contract.py -v
# protected server (VPS): also set KOKORO_TEST_API_KEY=your-key
```

13 checks: health, voices, real speech (not silent, not clipping), streaming,
speed, mp3, errors, CORS, API key. Passed on lite (fp16, int8, fp32), the gpu
engine (with and without a key) and legacy Kokoro-FastAPI (venv).

```bash
./kokoro-reader setup --engine lite    # one time
./kokoro-reader start --engine lite
./kokoro-reader stop
```

## Run modes: source, Docker, legacy

The same server (engine `gpu` or `lite`) can run three ways. The extension
can't tell them apart; the player shows `Source` or `Docker` after the engine.

| | Source (default) | Docker | Legacy venv (deprecated) |
|---|---|---|---|
| Start | `./kokoro-reader start` | `./kokoro-reader start --docker` | `./server/kokoro.sh start venv` |
| Needs | `uv` | Docker (+ NVIDIA Container Toolkit for gpu) | `uv`, `git`, `sudo apt install espeak-ng` |
| Disk (lite / gpu) | ~400 MB / ~3.2 GB | 538 MB image / 5.2 GB image | 6.3 GB |
| Isolation | runs as your user | non-root, read-only container | runs as your user |
| Best for | daily use | servers, people who use Docker anyway | old setups (Kokoro-FastAPI) |

`server/.env` (copy of `.env.example`, git-ignored) holds your settings for
every mode. Never commit it: it may hold an API key.

### Known limits of venv mode

1. **Needs espeak-ng on the host.** espeak-ng is the program that turns text
   into pronunciation sounds (phonemes). Docker ships its own; venv uses the
   system's. Install it with `sudo apt install -y espeak-ng`.
2. **Upgrades are manual.** Change `KOKORO_VERSION` in `server/.env`, then
   run `./server/kokoro.sh setup-venv` again.
3. **Disk space is doubled by the uv cache.** After a successful install you
   can reclaim ~6.8 GB with `uv cache clean`. The only cost is that the next
   `setup-venv` downloads everything again.
4. **The log is overwritten** on each start (`server/.run/kokoro-venv.log`).

---

## Setting up a new machine

Works on Linux (tested: Ubuntu 24.04, Pop!_OS), macOS and Windows.

### 1. Check the GPU driver (GPU engine only)

```bash
nvidia-smi
```

You should see your GPU name and a driver version. If the command is missing,
install the proprietary NVIDIA driver first (Ubuntu: *Software & Updates →
Additional Drivers*; the Pop!_OS NVIDIA ISO already includes it).

Supported GPUs: GTX 900 series through RTX 40 series (Maxwell → Ada), using
ONNX Runtime with CUDA 12.6 and cuDNN 9.10 (pinned, tested on Pascal). Kokoro
uses about 1.4 GB of GPU memory while loaded, so a 4 GB card is enough. No GPU? Use the
lite engine.

### 2. Install uv

```bash
# uv: fast Python package manager; installs to ~/.local/bin, no sudo
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 3. Clone, check, install

```bash
git clone https://github.com/mehedithedue/read-me-kokoro.git
cd read-me-kokoro
./kokoro-reader doctor     # what this machine has, and the engine to use
./kokoro-reader setup      # installs that engine + downloads its model
```

### 4. Start, test, stop

```bash
./kokoro-reader start
./server/scripts/test-tts.sh --play   # checks + you should hear a sentence
./kokoro-reader stop
```

### Pop!_OS laptops (hybrid graphics)

Pop!_OS can switch the NVIDIA GPU off to save battery. Kokoro only uses the
GPU when it's on:

| Graphics mode | Kokoro uses the GPU? |
|---|---|
| Integrated | ❌ falls back to CPU (slow) |
| Hybrid | ✅ recommended for laptops |
| NVIDIA | ✅ uses more battery |

```bash
system76-power graphics                # show the current mode
sudo system76-power graphics hybrid    # switch; reboot afterwards
```

On a laptop, always `stop` when you're done to let the GPU power down.

### Optional: Docker mode

`./kokoro-reader start --docker [--engine lite|gpu]` builds the image the
first time (lite ~1 min, gpu ~10 min) and starts it with
`server/docker-compose.yml`, which has one **profile** per engine:

```bash
docker compose -f server/docker-compose.yml --profile lite up -d   # or --profile gpu
docker compose -f server/docker-compose.yml --profile lite --profile gpu down
```

What the containers do for you: run as a non-root user (uid 10001) with a
read-only filesystem and `no-new-privileges`; publish the port on
`127.0.0.1` only (set `KOKORO_BIND=0.0.0.0` **and** `KOKORO_API_KEY` in
`server/.env` to serve other machines); keep the model in the `kokoro-data`
volume (downloaded once); report health to Docker (`docker ps` shows
`healthy`).

For the **gpu** image, Docker needs the NVIDIA Container Toolkit:

1. Install Docker Engine (native `docker-ce`, **not** Docker Desktop: Docker
   Desktop on Linux runs in a VM that can't reach the GPU).
2. Install the toolkit from the
   [official guide](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html):

   ```bash
   curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg && curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
   sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
   sudo nvidia-ctk runtime configure --runtime=docker
   sudo systemctl restart docker
   ```

3. Check it: `./server/scripts/check-gpu.sh` should end with ✅ (and
   `./kokoro-reader doctor` shows "NVIDIA Container Toolkit").

---

## Free all the space

```bash
./kokoro-reader uninstall      # lists models, engines, Docker images + volume, asks, removes
uv cache clean                 # optional: uv's download cache
```

The repo folder and the Chrome extension stay; remove those by hand.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `connection reset by peer` during a download | Flaky network | Run the same command again. Finished parts are cached; `setup-venv` already retries 5 times |
| `Port 8880 is busy` | Another program (or an old server) holds the port | `./server/kokoro.sh stop`; if still busy, `ss -ltnp 'sport = :8880'` shows who |
| `espeak-ng is missing` | Not installed on this machine | `sudo apt install -y espeak-ng` |
| Log says `on cpu` instead of `on cuda` | GPU off or driver missing | Check `nvidia-smi`; on Pop!_OS switch to hybrid mode |
| `no known GPU vendor found` (Docker) | NVIDIA Container Toolkit missing | See *Optional: Docker mode* above |
| `venv was installed for CPU` | `setup-venv --cpu` was used | `./server/kokoro.sh setup-venv` again (without `--cpu`) |
| `differs from pinned digest` warning during setup | An optional voice-tuner file upstream changed | Harmless: that feature is off by default |
| `unauthenticated requests to the HF Hub` warning | No Hugging Face token | Harmless for this model |

---

## What has been built so far

| Step | Result |
|---|---|
| 0. Preflight | Driver 580 (CUDA 13.0), Docker 29, Compose 2.40, git, Node 21, gh were present. Only the NVIDIA Container Toolkit was missing |
| 1. Repository | git repo on `main`, MIT license, README, changelog, `.gitignore` (secrets, model weights, audio, venv) |
| 2. GPU for Docker | Installed NVIDIA Container Toolkit 1.20.2; `server/scripts/check-gpu.sh` checks driver → toolkit → Docker runtime → GPU in a container |
| 3. Docker server | `server/docker-compose.yml` with lite/gpu profiles building `docker/Dockerfile.lite|gpu` (v2; v1 used the Kokoro-FastAPI images) |
| 3b. No-Docker server | `server/kokoro.sh`: venv install via `uv` from upstream's lockfile, start/stop/status/logs for both modes |

### Design decisions

- **Pinned v0.10.0, not `:latest`.** Upgrades happen on purpose, not by accident.
- **CUDA 12.6 libraries** (legacy mode via PyTorch 2.8; the gpu engine via pinned
  `nvidia-*-cu12` wheels for ONNX Runtime) still support Pascal (GTX 10xx).
- **Localhost only.** The server has no password by default and accepts
  requests from any website (CORS `*`), so it must not be reachable from the
  network. Remote access comes later, behind HTTPS and an API key.
- **The same locked packages in both modes.** `uv sync --frozen` uses
  upstream's `uv.lock`, the same versions the Docker image is built from.
- **Process groups for a clean stop.** The venv server starts under `setsid`,
  so one signal stops the server and all its children.

### Measured on the dev machine (GTX 1060 6 GB, Ryzen 5 3600)

- Startup to healthy: ~14 s (venv), ~25 s (Docker)
- Model warmup on GPU: ~3.4 s
- Short sentence (45 characters) → MP3: **0.30 s**
- GPU memory while running: ~0.8 GB for Kokoro
