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

## Lite server (int8 ONNX, CPU): same Ryzen 5 3600

| Text | Time to first audio | Total time | Audio length | RTF | Speed vs real time |
|---|---|---|---|---|---|
| sentence (82 chars) | 1565 ms | 1.57 s | 5.0 s | 0.313 | 3x |
| paragraph (510 chars) | 5943 ms | 10.79 s | 33.3 s | 0.324 | 3x |

Median of 3 runs. Started with `./server/kokoro.sh start lite` (6 threads).
Same speed as the full CPU server at **~270 MB on disk instead of ~6 GB**.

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
