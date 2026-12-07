"""Lite engine: Kokoro-82M as an int8 ONNX model on ONNX Runtime (CPU).

~270 MB on disk in total, no GPU, no PyTorch. espeak-ng comes bundled in
the espeakng-loader package, so nothing needs installing system-wide.
"""

import asyncio
import logging
import os
from pathlib import Path

from ..voices import LANGUAGES, language_of
from .base import Engine

# Same model at three precisions (files from the kokoro-onnx v1.0 release).
MODEL_FILES = {
    "int8": "kokoro-v1.0.int8.onnx",   #  92 MB
    "fp16": "kokoro-v1.0.fp16.onnx",   # 178 MB
    "fp32": "kokoro-v1.0.onnx",        # 326 MB
}
VOICES_FILE = "voices-v1.0.bin"

# phonemizer warns "words count mismatch" on every line; it's harmless here.
logging.getLogger("phonemizer").setLevel(logging.ERROR)


class LiteEngine(Engine):
    name = "lite"

    def __init__(self, models_dir: Path, threads: int = 0, precision: str = "int8"):
        super().__init__()
        if precision not in MODEL_FILES:
            raise ValueError(f"precision must be one of {sorted(MODEL_FILES)}")
        self.precision = precision
        self.models_dir = Path(models_dir)
        # Half the cores measured fastest (all cores was slower: memory-bound).
        self.threads = threads or max(1, (os.cpu_count() or 2) // 2)
        self._kokoro = None
        self._voices: list[str] = []

    @property
    def loaded(self) -> bool:
        return self._kokoro is not None

    def files(self) -> list[Path]:
        return [self.models_dir / MODEL_FILES[self.precision], self.models_dir / VOICES_FILE]

    def load(self) -> None:
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        for f in self.files():
            if not f.exists():
                raise FileNotFoundError(f"Missing {f}. Run: kokoro-reader setup --engine lite --precision {self.precision}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(self.files()[0]), options, providers=["CPUExecutionProvider"]
        )
        self._kokoro = Kokoro.from_session(session, str(self.models_dir / VOICES_FILE))
        self._voices = sorted(self._kokoro.get_voices())
        self.device = "cpu"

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
