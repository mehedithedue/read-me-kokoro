"""The HTTP API, shared by both engines.

    GET  /health            {"status", "engine", "device", "model_precision",
                             "run_mode", "version", "model_loaded"}
    GET  /v1/audio/voices   {"voices": [{"id", "name", "language"}]}
    POST /v1/audio/speech   OpenAI-compatible: {"input", "voice", "speed",
                            "response_format": "pcm"|"mp3", "stream"}

Security: no API key is needed on 127.0.0.1. When a key is set, every
request except /health must send it ("Authorization: Bearer <key>" or
"X-API-Key: <key>"). CORS allows only browser extensions and localhost.
"""

import asyncio
import hmac
import logging
import queue
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import __version__
from .audio import Encoder
from .engines.base import Engine
from .voices import LANGUAGES, language_of

log = logging.getLogger("kokoro_reader")

# Chrome extensions (any id) and tools on this machine.
CORS_ORIGIN_REGEX = r"^(chrome-extension://[a-p]{32}|https?://(localhost|127\.0\.0\.1)(:\d+)?)$"


@dataclass
class Settings:
    api_key: str = ""
    run_mode: str = "source"       # "source" | "docker" | "app"
    default_voice: str = "af_heart"
    unload_after: float = 300      # seconds idle before the model is freed; 0 = never
    max_chars: int = 20000         # longest input accepted in one request
    extra: dict = field(default_factory=dict)


class SpeechRequest(BaseModel):
    input: str = Field(min_length=1)
    voice: str | None = None
    speed: float = Field(1.0, ge=0.5, le=2.0)
    response_format: str = "mp3"   # OpenAI's default; the extension asks for "pcm"
    stream: bool = True
    model: str | None = None       # accepted for OpenAI compatibility, ignored


class Runtime:
    """Owns the engine: one synthesis at a time, lazy load, idle unload."""

    def __init__(self, engine: Engine, settings: Settings):
        self.engine = engine
        self.settings = settings
        self.lock = threading.Lock()
        self.last_used = time.monotonic()
        self._stop = threading.Event()

    def ensure_loaded(self):
        if not self.engine.loaded:
            t = time.monotonic()
            self.engine.load()
            log.info("%s model loaded on %s in %.1fs", self.engine.name, self.engine.device, time.monotonic() - t)
        self.last_used = time.monotonic()

    def unload_if_idle(self) -> bool:
        """Free the model if it has been idle long enough. True if it was unloaded."""
        if not self.settings.unload_after:
            return False
        with self.lock:
            idle = time.monotonic() - self.last_used
            if self.engine.loaded and idle > self.settings.unload_after:
                self.engine.unload()
                log.info("model unloaded after %.0fs idle", idle)
                return True
        return False

    def watch_idle(self):
        while not self._stop.wait(min(30, self.settings.unload_after or 30)):
            self.unload_if_idle()

    def stop(self):
        self._stop.set()


DONE = object()  # end-of-stream marker


class SynthesisJob:
    """Runs one synthesis in a worker thread and hands pieces to the response.

    The thread holds the engine lock and checks `cancel` between pieces, so a
    listener who disconnects (presses Stop) frees the engine within one piece.
    """

    def __init__(self, rt: "Runtime", text: str, voice: str, speed: float, encoder: Encoder):
        self.rt, self.text, self.voice, self.speed, self.encoder = rt, text, voice, speed, encoder
        self.queue: queue.Queue = queue.Queue(maxsize=4)  # small: backpressure on the engine
        self.cancel = threading.Event()

    def _put(self, item) -> bool:
        while not self.cancel.is_set():
            try:
                self.queue.put(item, timeout=0.2)
                return True
            except queue.Full:
                pass
        return False

    def run(self):
        t = time.monotonic()
        try:
            with self.rt.lock:
                self.rt.ensure_loaded()
                for samples in self.rt.engine.synthesize(self.text, self.voice, self.speed):
                    if not self._put(self.encoder.encode(samples)):
                        break  # cancelled
                else:
                    self._put(self.encoder.flush())
        except Exception as err:  # reported to the client by the response
            log.exception("synthesis failed")
            self._put(err)
        finally:
            self.rt.last_used = time.monotonic()
            self._put(DONE)
            log.info("%d chars, %s, %.2fs%s", len(self.text), self.voice, time.monotonic() - t,
                     " (cancelled)" if self.cancel.is_set() else "")

    async def next(self):
        while True:
            try:
                return await asyncio.to_thread(self.queue.get, True, 0.5)
            except queue.Empty:
                continue


def create_app(engine: Engine, settings: Settings | None = None, preload: bool = True) -> FastAPI:
    settings = settings or Settings()
    rt = Runtime(engine, settings)

    @asynccontextmanager
    async def lifespan(_app):
        if preload:
            with rt.lock:
                rt.ensure_loaded()  # load now, so the first sentence is fast
        threading.Thread(target=rt.watch_idle, daemon=True).start()
        yield
        rt.stop()

    app = FastAPI(title="Read Me, Kokoro server", version=__version__, docs_url="/docs", redoc_url=None, lifespan=lifespan)
    app.state.runtime = rt

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=CORS_ORIGIN_REGEX,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization", "X-API-Key"],
    )

    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if settings.api_key and request.url.path != "/health" and request.method != "OPTIONS":
            auth = request.headers.get("authorization", "")
            given = auth[7:] if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
            if not hmac.compare_digest(given.encode(), settings.api_key.encode()):
                return JSONResponse({"detail": "Missing or wrong API key"}, status_code=401)
        return await call_next(request)

    @app.get("/health")
    def health():
        return {
            "status": "healthy",
            "engine": engine.name,
            "device": engine.device,
            "model_precision": engine.precision,
            "model_loaded": engine.loaded,
            "run_mode": settings.run_mode,
            "version": __version__,
        }

    @app.get("/v1/audio/voices")
    def voices():
        with rt.lock:
            ids = engine.voices()
        return {"voices": [{"id": v, "name": v, "language": LANGUAGES[language_of(v)][0]} for v in ids]}

    @app.post("/v1/audio/speech")
    async def speech(req: SpeechRequest):
        text = req.input.strip()
        if not text:
            raise HTTPException(400, "input is empty")
        if len(text) > settings.max_chars:
            raise HTTPException(413, f"input is longer than {settings.max_chars} characters")
        voice = req.voice or settings.default_voice
        try:
            encoder = Encoder(req.response_format)
        except ValueError as err:
            raise HTTPException(400, str(err)) from err

        def check_voice():
            with rt.lock:
                rt.ensure_loaded()
                if voice not in engine.voices():
                    raise HTTPException(400, f"unknown voice {voice!r}, see /v1/audio/voices")

        await asyncio.to_thread(check_voice)

        job = SynthesisJob(rt, text, voice, req.speed, encoder)
        threading.Thread(target=job.run, daemon=True).start()
        # Wait for the first piece before answering: if synthesis fails, the
        # client gets a real HTTP error instead of a 200 with no audio.
        first = await job.next()
        if isinstance(first, Exception):
            raise HTTPException(500, f"synthesis failed: {first}")

        async def pieces():
            try:
                item = first
                while item is not DONE:
                    if isinstance(item, Exception):
                        return  # already logged; the stream just ends
                    yield item
                    item = await job.next()
            finally:
                job.cancel.set()  # client gone or finished: free the engine

        if req.stream:
            return StreamingResponse(pieces(), media_type=encoder.media_type)
        return Response(b"".join([b async for b in pieces()]), media_type=encoder.media_type)

    return app
