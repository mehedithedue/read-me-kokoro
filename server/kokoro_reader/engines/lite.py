"""Lite engine: Kokoro-82M as an int8 ONNX model on ONNX Runtime (CPU).

~270 MB on disk in total, no GPU, no PyTorch. espeak-ng comes bundled in
the espeakng-loader package, so nothing needs installing system-wide.
"""

import asyncio
import threading
import logging
import os
from pathlib import Path

from .. import models
from ..voices import LANGUAGES, language_of
from .base import Engine

log = logging.getLogger("kokoro_reader")

# Same model at three precisions (kokoro-onnx v1.0 release; see models.json):
# fp16 178 MB (default), int8 92 MB, fp32 326 MB.
MODEL_FILES = models.MANIFEST["lite"]["precisions"]
VOICES_FILE = models.MANIFEST["lite"]["voices"]

# phonemizer warns "words count mismatch" on every line; it's harmless here.
logging.getLogger("phonemizer").setLevel(logging.ERROR)


class LiteEngine(Engine):
    name = "lite"

    def __init__(self, models_dir: Path | None = None, threads: int = 0, precision: str = "fp16"):
        super().__init__()
        if precision not in MODEL_FILES:
            raise ValueError(f"precision must be one of {sorted(MODEL_FILES)}")
        self.precision = precision
        # None = the shared per-user folder (downloads on first load if needed)
        self.models_dir = Path(models_dir) if models_dir else None
        # Half the cores measured fastest (all cores was slower: memory-bound).
        self.threads = threads or max(1, (os.cpu_count() or 2) // 2)
        self._kokoro = None
        self._voices: list[str] = []

    @property
    def loaded(self) -> bool:
        return self._kokoro is not None

    def files(self) -> list[Path]:
        d = self.models_dir or models.engine_dir("lite")
        return [d / MODEL_FILES[self.precision], d / VOICES_FILE]

    def load(self) -> None:
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        if self.models_dir is None:
            models.ensure("lite", self.precision, report=log.info)
        for f in self.files():
            if not f.exists():
                raise FileNotFoundError(f"Missing {f}. Run: kokoro-reader setup --engine lite --precision {self.precision}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(self.files()[0]), options, providers=["CPUExecutionProvider"]
        )
        self._kokoro = Kokoro.from_session(session, str(self.files()[1]))
        self._voices = sorted(self._kokoro.get_voices())
        self.device = "cpu"
        # Speak once now: proves pronunciation (espeak-ng) works before we report
        # healthy, and makes the first real sentence faster.
        # In its own thread: load() may be called from inside a running event
        # loop (server startup), and synthesize() drives a private loop.
        failure = []

        def warm_up():
            try:
                for _ in self.synthesize("Ready.", "af_heart", 1.0):
                    pass
            except Exception as err:  # re-raised below, in the caller's thread
                failure.append(err)

        t = threading.Thread(target=warm_up, name="lite-warm-up")
        t.start()
        t.join()
        if failure:
            raise failure[0]

    def unload(self) -> None:
        self._kokoro = None

    def voices(self) -> list[str]:
        if not self._voices:
            self.load()
        return self._voices

    def synthesize(self, text, voice, speed):
        lang = LANGUAGES[language_of(voice)][1]
        stream = self._kokoro.create_stream(text, voice=voice, speed=speed, lang=lang)
        # kokoro-onnx streams with an async generator; drive it from this thread.
        loop = asyncio.new_event_loop()
        try:
            while True:
                try:
                    samples, _ = loop.run_until_complete(stream.__anext__())
                except StopAsyncIteration:
                    return
                yield samples
        finally:
            loop.run_until_complete(stream.aclose())
            loop.close()
