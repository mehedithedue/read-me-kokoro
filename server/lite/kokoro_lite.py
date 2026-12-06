#!/usr/bin/env python3
"""kokoro_lite.py: a small Kokoro TTS server for computers without a big GPU.

It speaks the same HTTP API the extension already uses with Kokoro-FastAPI,
so nothing in the extension changes:

    GET  /health            {"status": "healthy"}
    GET  /v1/audio/voices   {"voices": [{"id": "af_heart", "name": "af_heart"}, ...]}
    POST /v1/audio/speech   {"input", "voice", "speed", "response_format": "pcm", "stream"}
                            -> raw 16-bit PCM, 24 kHz mono (streamed when stream=true)

Why it's light: it runs the int8 ONNX export of Kokoro-82M (92 MB) with
ONNX Runtime on the CPU (~150 MB of packages) instead of PyTorch + CUDA
(~5.9 GB). espeak-ng comes bundled inside a Python package, so no sudo.

Started and stopped by ./server/kokoro.sh (start --lite / stop). Settings come
from the environment (server/.env):
    KOKORO_PORT                        default 8880
    KOKORO_THREADS                     CPU threads for the model (default: half the cores)
    MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS  free the model's memory after this idle time (default 300, 0 = never)
    DEFAULT_VOICE                      default af_heart
"""

import asyncio
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import onnxruntime as ort
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent
MODELS = Path(os.environ.get("KOKORO_LITE_MODELS", HERE.parent / ".lite" / "models"))
MODEL_FILE = MODELS / "kokoro-v1.0.int8.onnx"
VOICES_FILE = MODELS / "voices-v1.0.bin"

PORT = int(os.environ.get("KOKORO_PORT", "8880"))
THREADS = int(os.environ.get("KOKORO_THREADS", "0")) or max(1, (os.cpu_count() or 2) // 2)
UNLOAD_AFTER = float(os.environ.get("MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS", "300"))
DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "af_heart")

# Kokoro voice ids start with a language letter ("af_heart" = American English).
LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi",
         "i": "it", "p": "pt-br", "j": "ja", "z": "cmn"}


def log(*parts):
    print(time.strftime("%H:%M:%S"), *parts, flush=True)


class Engine:
    """Holds the model; loads it on demand and frees it when idle."""

    def __init__(self):
        self.lock = threading.Lock()  # one synthesis at a time (CPU-bound anyway)
        self.kokoro = None
        self.last_used = time.monotonic()
        self.voices = []

    def get(self):
        if self.kokoro is None:
            t = time.monotonic()
            options = ort.SessionOptions()
            options.intra_op_num_threads = THREADS
            options.inter_op_num_threads = 1
            session = ort.InferenceSession(str(MODEL_FILE), options, providers=["CPUExecutionProvider"])
            self.kokoro = Kokoro.from_session(session, str(VOICES_FILE))
            self.voices = sorted(self.kokoro.get_voices())
            log(f"model loaded in {time.monotonic() - t:.1f}s ({THREADS} threads)")
        self.last_used = time.monotonic()
        return self.kokoro

    def unload_if_idle(self):
        with self.lock:
            if self.kokoro is not None and time.monotonic() - self.last_used > UNLOAD_AFTER:
                self.kokoro = None
                log(f"model unloaded after {UNLOAD_AFTER:.0f}s idle")


engine = Engine()


def to_pcm(samples):
    """float32 -1..1 -> 16-bit little-endian PCM bytes."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "kokoro-lite"

    def log_message(self, fmt, *args):  # quieter than the default access log
        pass

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.send_json(200, {"status": "healthy"})
        if self.path == "/v1/audio/voices":
            with engine.lock:
                engine.get()
                voices = engine.voices
            return self.send_json(200, {"voices": [{"id": v, "name": v} for v in voices]})
        self.send_json(404, {"detail": "Not found"})

    def do_POST(self):
        if self.path != "/v1/audio/speech":
            return self.send_json(404, {"detail": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length) or b"{}")
            text = str(req.get("input", "")).strip()
            voice = str(req.get("voice") or DEFAULT_VOICE)
            speed = min(2.0, max(0.5, float(req.get("speed", 1.0))))
            fmt = req.get("response_format", "pcm")
            if not text:
                return self.send_json(400, {"detail": "input is empty"})
            if fmt != "pcm":
                return self.send_json(400, {"detail": "kokoro-lite only returns response_format 'pcm'"})
        except (ValueError, TypeError) as err:
            return self.send_json(400, {"detail": f"bad request: {err}"})

        lang = LANGS.get(voice[:1], "en-us")
        with engine.lock:
            try:
                kokoro = engine.get()
                if voice not in engine.voices:
                    return self.send_json(400, {"detail": f"unknown voice {voice}"})
                t = time.monotonic()
                if req.get("stream"):
                    self.stream(kokoro, text, voice, speed, lang)
                else:
                    samples, _ = kokoro.create(text, voice=voice, speed=speed, lang=lang)
                    data = to_pcm(samples)
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/pcm")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                log(f"{len(text)} chars, {voice}, {time.monotonic() - t:.2f}s")
            except (BrokenPipeError, ConnectionResetError):
                pass  # the reader stopped or skipped; nothing to do
            except Exception as err:  # noqa: BLE001 - report any synthesis error to the client
                log("error:", err)
                try:
                    self.send_json(500, {"detail": str(err)})
                except OSError:
                    pass
            finally:
                engine.last_used = time.monotonic()

    def stream(self, kokoro, text, voice, speed, lang):
        """Send each piece of audio as soon as it's made (HTTP chunked encoding)."""
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        async def pieces():
            async for samples, _ in kokoro.create_stream(text, voice=voice, speed=speed, lang=lang):
                data = to_pcm(samples)
                self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

        asyncio.run(pieces())
        self.wfile.write(b"0\r\n\r\n")


def idle_watcher():
    while UNLOAD_AFTER > 0:
        time.sleep(min(30, UNLOAD_AFTER))
        engine.unload_if_idle()


def main():
    for f in (MODEL_FILE, VOICES_FILE):
        if not f.exists():
            sys.exit(f"Missing {f}. Run: ./server/kokoro.sh setup-lite")

    # 127.0.0.1 only: there's no authentication, so nothing on the network may reach it.
    # Bind first, so a busy port fails fast before loading the model.
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    with engine.lock:
        engine.get()  # load now, so the first sentence is fast
    threading.Thread(target=idle_watcher, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    log(f"kokoro-lite listening on http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    log("stopped")


if __name__ == "__main__":
    main()
