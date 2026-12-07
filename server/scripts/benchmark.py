#!/usr/bin/env python3
"""benchmark.py — measure a running Kokoro server the way the extension uses it.

For each test text it streams raw PCM (like the extension) and records:
  - time to first audio: request sent → first audio bytes received
  - total time:          request sent → last byte
  - audio length:        bytes / 2 / 24000
  - RTF (real-time factor) = total time / audio length (lower is better;
    0.05 means 20x faster than real time)

Standard library only. Nothing is saved to disk; prints a Markdown table.

Usage: python3 server/scripts/benchmark.py [--url http://127.0.0.1:8880] [--runs 5] [--label "GTX 1060"]
"""
import argparse
import http.client
import json
import os
import statistics
import time
from urllib.parse import urlparse

TEXTS = {
    "sentence (82 chars)": "Reading long answers on a screen is tiring, especially for people with tired eyes.",
    "paragraph (510 chars)": (
        "Large language models have changed how people write, code and learn. But reading long "
        "answers on a screen is tiring, especially for people with dyslexia, low vision or simply "
        "tired eyes. A text to speech reader solves this by turning any answer into natural sounding "
        "audio. Kokoro is a small model with only eighty two million parameters, yet its voices sound "
        "remarkably human. Because it is so small, it can run on an older graphics card, or even on a "
        "regular processor, without sending any text to the cloud."
    ),
}


def measure(url, text, voice):
    u = urlparse(url)
    body = json.dumps({"model": "kokoro", "input": text, "voice": voice,
                       "response_format": "pcm", "stream": True})
    t0 = time.perf_counter()
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=120)
    headers = {"Content-Type": "application/json"}
    if os.environ.get("KOKORO_API_KEY"):  # protected server (VPS)
        headers["Authorization"] = "Bearer " + os.environ["KOKORO_API_KEY"]
    conn.request("POST", "/v1/audio/speech", body, headers)
    resp = conn.getresponse()
    if resp.status != 200:
        raise SystemExit(f"server answered {resp.status}: {resp.read()[:200]!r}")
    first, size = None, 0
    while chunk := resp.read1(65536):  # returns as soon as some bytes arrive
        if first is None:
            first = time.perf_counter() - t0
        size += len(chunk)
    total = time.perf_counter() - t0
    conn.close()
    return first, total, size / 2 / 24000


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://127.0.0.1:8880")
    ap.add_argument("--voice", default="af_heart")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--label", default="this machine")
    args = ap.parse_args()

    measure(args.url, "Warm up.", args.voice)  # first request after idle can be slower
    print(f"\n### {args.label}\n")
    print("| Text | Time to first audio | Total time | Audio length | RTF | Speed vs real time |")
    print("|---|---|---|---|---|---|")
    for name, text in TEXTS.items():
        runs = [measure(args.url, text, args.voice) for _ in range(args.runs)]
        first = statistics.median(r[0] for r in runs)
        total = statistics.median(r[1] for r in runs)
        audio = runs[0][2]
        rtf = total / audio
        print(f"| {name} | {first * 1000:.0f} ms | {total:.2f} s | {audio:.1f} s | {rtf:.3f} | {1 / rtf:.0f}x |")
    print(f"\nMedian of {args.runs} runs, streaming raw PCM, voice `{args.voice}`.")


if __name__ == "__main__":
    main()
