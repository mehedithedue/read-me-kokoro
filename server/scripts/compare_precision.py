#!/usr/bin/env python3
"""Compare the lite engine's model precisions (int8 / fp16 / fp32).

For each precision, in a fresh process (so RAM numbers are honest):
load time, peak RAM, time to the first audio, speed (x real time).
Quality: how far each one's sound is from fp32: log-mel spectrograms are
aligned with DTW (so a slightly faster/slower reading isn't counted as a
difference) and their average gap in dB is reported (0 = identical). For
scale, the script also reports fp32 vs a *different voice* of the same
accent: a difference anyone can hear.
Audio stays in memory; nothing is written to disk.

    cd server && .lite/venv/bin/python scripts/compare_precision.py [--threads N] [--listen]

--listen plays the first sentence in each precision through your speakers
(blind: in random order, revealed at the end), streamed from memory.
"""

import argparse
import multiprocessing as mp
import random
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kokoro_reader import SAMPLE_RATE  # noqa: E402
from kokoro_reader.engines.lite import MODEL_FILES, LiteEngine  # noqa: E402

TEXT = (
    "Kokoro is a small text to speech model with eighty two million parameters. "
    "On March 3rd, 2025, Dr. Smith paid $1,299.99 for 12 copies of the book. "
    "Honestly, I didn't expect it to sound this natural; the pauses, the questions, "
    "and even the numbers come out right. Would you like me to keep reading?"
)
VOICES = ["af_heart", "bm_george"]
OTHER_VOICE = {"af_heart": "af_bella", "bm_george": "bm_lewis"}  # the "clearly different" yardstick
FIRST = "Kokoro is a small text to speech model with eighty two million parameters."


def run(precision, models_dir, threads, out):
    engine = LiteEngine(models_dir, threads=threads, precision=precision)
    t = time.perf_counter()
    engine.load()
    load_s = time.perf_counter() - t
    list(engine.synthesize("Warm up.", "af_heart", 1.0))
    # One sentence, like the extension sends: the delay before reading starts.
    t = time.perf_counter()
    list(engine.synthesize(FIRST, "af_heart", 1.0))
    first = time.perf_counter() - t
    audio, total = {}, 0.0
    for voice in VOICES:
        t = time.perf_counter()
        audio[voice] = np.concatenate(list(engine.synthesize(TEXT, voice, 1.0)))
        total += time.perf_counter() - t
    seconds = sum(len(a) for a in audio.values()) / SAMPLE_RATE
    if precision == "fp32":
        for voice, other in OTHER_VOICE.items():
            audio[other] = np.concatenate(list(engine.synthesize(TEXT, other, 1.0)))
    out.put({
        "precision": precision,
        "size_mb": (Path(models_dir) / MODEL_FILES[precision]).stat().st_size / 1e6,
        "load_s": load_s,
        "first_s": first,
        "x_realtime": seconds / total,
        "peak_ram_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "audio": audio,
    })


def log_mel(samples, n_fft=1024, hop=256, n_mels=80):
    frames = np.lib.stride_tricks.sliding_window_view(samples, n_fft)[::hop] * np.hanning(n_fft)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    hz = np.linspace(0, SAMPLE_RATE / 2, power.shape[1])
    mel = lambda f: 2595 * np.log10(1 + f / 700)  # noqa: E731
    edges = np.interp(np.linspace(mel(0), mel(SAMPLE_RATE / 2), n_mels + 2), mel(hz), hz)
    bank = np.array([np.clip(np.minimum((hz - lo) / (c - lo), (hi - hz) / (hi - c)), 0, None)
                     for lo, c, hi in zip(edges, edges[1:], edges[2:])])
    return 10 * np.log10(power @ bank.T + 1e-10)


def dtw_path(cost):
    """Cheapest monotonic alignment through a frame-to-frame cost matrix."""
    n, m = cost.shape
    acc = np.full((n + 1, m + 1), np.inf)
    acc[0, 0] = 0
    for i in range(1, n + 1):
        diag_up = np.minimum(acc[i - 1, :-1], acc[i - 1, 1:]) + cost[i - 1]
        row = acc[i]
        for j in range(1, m + 1):  # the left neighbour needs a sequential scan
            row[j] = min(diag_up[j - 1], row[j - 1] + cost[i - 1, j - 1])
    i, j, path = n, m, []
    while i > 0 and j > 0:
        path.append((i - 1, j - 1))
        step = np.argmin([acc[i - 1, j - 1], acc[i - 1, j], acc[i, j - 1]])
        i, j = (i - 1, j - 1) if step == 0 else (i - 1, j) if step == 1 else (i, j - 1)
    return np.array(path[::-1])


def mel_distance_db(ref, other):
    """Mean |dB| gap between two recordings after DTW alignment."""
    a, b = log_mel(ref), log_mel(other)
    a, b = np.maximum(a, a.max() - 60), np.maximum(b, b.max() - 60)  # 60 dB floor: ignore hiss
    cost = np.abs(a[:, None, :] - b[None, :, :]).mean(axis=2)
    path = dtw_path(cost)
    return float(cost[path[:, 0], path[:, 1]].mean())


def play(samples):
    """Play float32 audio straight from memory (no file) with PulseAudio/PipeWire or ALSA."""
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    if shutil.which("paplay"):
        cmd = ["paplay", "--raw", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1"]
    elif shutil.which("aplay"):
        cmd = ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1"]
    else:
        sys.exit("No audio player found (paplay or aplay).")
    subprocess.run(cmd, input=pcm, check=True)


def listen(results):
    clips = [(r["precision"], r["audio"]["af_heart"]) for r in results[1:]]
    random.shuffle(clips)
    for n, (_, audio) in enumerate(clips, 1):
        input(f"Press Enter to hear sample {n} of {len(clips)}...")
        play(audio)
    print("\nWhich sounded different? Answer: " + ", ".join(f"{n} = {p}" for n, (p, _) in enumerate(clips, 1)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--listen", action="store_true", help="play the precisions blind, after the table")
    ap.add_argument("--models-dir", default=str(Path(__file__).resolve().parent.parent / ".lite" / "models"))
    args = ap.parse_args()

    ctx = mp.get_context("spawn")
    results = []
    for precision in ["fp32", "fp32", "fp16", "int8"]:  # fp32 twice = run-to-run noise
        q = ctx.Queue()
        p = ctx.Process(target=run, args=(precision, args.models_dir, args.threads, q))
        p.start()
        results.append(q.get())
        p.join()

    ref = results[0]["audio"]
    print(f"Text: {len(TEXT)} chars x {len(VOICES)} voices; threads: {args.threads or 'auto (half the cores)'}\n")
    print("| Precision | File | Load | First audio | Speed | Peak RAM | Difference from fp32 | Length vs fp32 |")
    print("|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(results):
        if i == 0:
            continue
        label = "fp32 (2nd run)" if i == 1 else r["precision"]
        dist = np.mean([mel_distance_db(ref[v], r["audio"][v]) for v in VOICES])
        length = np.mean([len(r["audio"][v]) / len(ref[v]) for v in VOICES])
        print(f"| {label} | {r['size_mb']:.0f} MB | {r['load_s']:.1f} s | {r['first_s']:.2f} s | "
              f"{r['x_realtime']:.1f}x | {r['peak_ram_mb']:.0f} MB | {dist:.2f} dB | {length * 100:.1f}% |")
    yard = np.mean([mel_distance_db(ref[v], ref[o]) for v, o in OTHER_VOICE.items()])
    print(f"| *yardstick: fp32, another voice* | | | | | | {yard:.2f} dB | |")
    r = results[0]
    print(f"\n(1st fp32 run: load {r['load_s']:.1f} s, speed {r['x_realtime']:.1f}x, RAM {r['peak_ram_mb']:.0f} MB)")
    if args.listen:
        listen(results)


if __name__ == "__main__":
    main()
