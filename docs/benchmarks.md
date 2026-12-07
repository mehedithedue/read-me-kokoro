# Benchmarks

Measured with [`server/scripts/benchmark.py`](../server/scripts/benchmark.py),
which streams raw PCM exactly like the extension does.

- **Time to first audio:** request sent → first audio bytes received. This is
  what you feel as "delay before it starts talking".
- **RTF (real-time factor)** = generation time ÷ audio length. Lower is
  better: 0.06 means a 10-second clip takes 0.6 s to make.

Server: Kokoro-FastAPI v0.10.0 (venv mode), voice `af_heart`. Dev machine:
Ryzen 5 3600, 32 GB RAM, GTX 1060 6 GB, Ubuntu 24.04. Measured 2026-12-06.

## GPU: NVIDIA GTX 1060 6 GB

| Text | Time to first audio | Total time | Audio length | RTF | Speed vs real time |
|---|---|---|---|---|---|
| sentence (82 chars) | 311 ms | 0.31 s | 5.2 s | 0.060 | 17x |
| paragraph (510 chars) | 675 ms | 1.84 s | 32.9 s | 0.056 | 18x |

Median of 5 runs.

## CPU only: Ryzen 5 3600 (6 cores / 12 threads)

| Text | Time to first audio | Total time | Audio length | RTF | Speed vs real time |
|---|---|---|---|---|---|
| sentence (82 chars) | 1492 ms | 1.49 s | 5.2 s | 0.286 | 3x |
| paragraph (510 chars) | 3818 ms | 10.72 s | 32.9 s | 0.326 | 3x |

Median of 3 runs. Started with `./server/kokoro.sh start venv --cpu`.

## GPU without PyTorch: ONNX Runtime CUDA

Same GTX 1060, same texts and voice (`af_heart`). Measured in-process
(`bench_engines.py`, outside the repo) and over HTTP (`server/scripts/benchmark.py`).

| | PyTorch 2.8 (old gpu engine) | ONNX Runtime 1.23 CUDA, HEURISTIC | **ONNX Runtime CUDA, DEFAULT (new gpu engine)** |
|---|---|---|---|
| Runs on | CUDA | CUDAExecutionProvider | CUDAExecutionProvider (checked, never falls back silently) |
| First audio, sentence | 294 ms | 723 ms | **423 ms** (HTTP: 408 ms) |
| Speed, sentence / paragraph | 19× / 21× | 7× / 11× | **12× / 14×** (HTTP: 14× / 14×) |
| GPU memory (process) | 1,952 MB | 3,170 MB | **1,506 MB** |
| RAM | 1,651 MB | 1,322 MB | **1,215 MB** |
| Install | 6.1 GB | | **2.9 GB** |
| Load time | 9.7 s | 1.8 s | 2.4 s |

What made the difference: `cudnn_conv_algo_search=DEFAULT` (cuDNN picks a
kernel per input shape instead of a quick guess) and
`arena_extend_strategy=kSameAsRequested` (the memory pool grows only as much
as needed instead of doubling). fp32 model: Pascal cards are very slow at fp16.

## Lite model precision: int8 vs fp16 vs fp32 (Ryzen 5 3600, 6 threads)

`server/scripts/compare_precision.py`: each model in a fresh process; 297 characters × 2 voices.

| Precision | Download | First audio (1 sentence) | Speed | Peak RAM | Difference from fp32 |
|---|---|---|---|---|---|
| **fp16** (default) | 177 MB | 1.13 s | **3.8×** | 785 MB | 2.10 dB |
| int8 | 92 MB | 1.30 s | 3.0× | 686 MB | 2.15 dB |
| fp32 | 326 MB | 1.08 s | 3.8× | 963 MB | 0 (reference) |
| *yardstick: fp32, another voice* | | | | | 5.52 dB |

- **Difference from fp32**: average gap between log-mel spectrograms after
  aligning them in time (DTW). fp32 vs itself is exactly 0 (the model is
  deterministic); a *different voice* is 5.5 dB, so both smaller models are
  much closer to fp32 than another voice is.
- **int8 is slower on this CPU.** The Ryzen 3600 has no fast 8-bit
  instructions (AVX-512 VNNI), so int8 weights only save disk and RAM. On CPUs
  that have them (recent Intel, AMD Zen 4+) int8 may win; run the script to check.
- **Default fp16:** as fast as fp32, half the download, quality on par with int8.
  Pick int8 for the smallest disk/RAM: `./server/kokoro.sh setup-lite int8`.
- Hear it yourself (blind, random order): `cd server && .lite/venv/bin/python scripts/compare_precision.py --listen`

## Lite server (int8 ONNX, CPU): same Ryzen 5 3600

| Text | Time to first audio | Total time | Audio length | RTF | Speed vs real time |
|---|---|---|---|---|---|
| sentence (82 chars) | 1565 ms | 1.57 s | 5.0 s | 0.313 | 3x |
| paragraph (510 chars) | 5943 ms | 10.79 s | 33.3 s | 0.324 | 3x |

Median of 3 runs. Started with `./server/kokoro.sh start lite` (6 threads).
Same speed as the full CPU server at **~270 MB on disk instead of ~6 GB**.
(Measured with int8 before fp16 became the default: fp16 is ~25% faster, see above.)

| Lite memory | RAM |
|---|---|
| Model loaded, idle | ~195 MB |
| While speaking (sentence-sized text) | ~400 MB |
| After idle unload | ~140 MB (reload 0.4 s) |

Threads (one 150-character sentence): 6 threads 3.3×, 12 threads 2.9×.
Turning off ONNX Runtime's memory arena cut idle RAM but was 25% slower and
peaked at 1.4 GB, so it stays on.

## What this means for the extension

The extension sends **one sentence per request**, so the "sentence" row is
the one that matters:

- **GPU:** speech starts ~0.3 s after you press Alt+R. Each next sentence is
  ready long before the current one finishes, so playback is gapless.
- **CPU:** speech starts after ~1.5 s, then plays smoothly, because it's
  still 3× faster than real time. Usable on laptops without an NVIDIA GPU
  and on a small VPS.

## Resource use (GPU mode)

| | Idle (model loaded) | Idle after 5 min (auto-unload) | Generating |
|---|---|---|---|
| GPU memory (Kokoro) | ~850 MB | ~120 MB | up to ~2 GB |
| RAM | ~1.7 GB | ~1.7 GB | ~1.75 GB |
| CPU | ~0% | ~0% | 1 core at ~100% |
| GPU power | ~31 W | ~31 W | ~143 W peak |

CPU mode uses ~1.9 GB of RAM and several cores while generating.

## Audio format

Streaming raw PCM was the fastest and cheapest option (see
[architecture.md §4e](architecture.md#4e-audio-format-choice-raw-pcm-streamed-never-saved)):

| Format (one sentence) | First audio | Server CPU |
|---|---|---|
| **pcm** | **307 ms** | **310 ms** |
| opus | 341 ms | 340 ms |
| mp3 | 367 ms | 380 ms |

## Run it yourself

```bash
./server/kokoro.sh start
python3 server/scripts/benchmark.py --label "My machine"
```
