"""The one engine: Kokoro-82M as an ONNX model on ONNX Runtime.

    lite  CPU,  fp16 model (177 MB), ~380 MB install
    gpu   CUDA, fp32 model (325 MB), ~2.5 GB install (ONNX Runtime + NVIDIA libraries)

No PyTorch anywhere: for *running* a model you need a runtime, not a
training framework. Pipeline per request:

    text --g2p--> phonemes --split--> pieces of <=510 tokens --model--> audio
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import numpy as np

from .. import g2p, models
from ..voices import language_of
from .base import Engine

log = logging.getLogger("kokoro_reader")

MAX_TOKENS = 510  # the model's context, minus the two boundary tokens
VOCAB = json.loads(Path(__file__).resolve().parent.parent.joinpath("vocab.json").read_text("utf-8"))["vocab"]

# CUDA settings measured on a GTX 1060 (see docs/benchmarks.md): DEFAULT
# picks cuDNN kernels per input shape and was 1.7x faster than HEURISTIC;
# kSameAsRequested stops the memory pool doubling (3.2 GB -> 1.5 GB).
CUDA_OPTIONS = {
    "cudnn_conv_algo_search": "DEFAULT",
    "arena_extend_strategy": "kSameAsRequested",
    "do_copy_in_default_stream": "1",
}


def tokenize(phonemes: str) -> list[int]:
    """Phoneme symbols -> token ids (unknown symbols are dropped)."""
    return [VOCAB[c] for c in phonemes if c in VOCAB]


def split_phonemes(phonemes: str, limit: int = MAX_TOKENS) -> list[str]:
    """Cut a phoneme string into pieces the model can take.

    One sentence per piece (so the first audio comes quickly), and a
    sentence longer than the limit is cut at commas, then at spaces.
    """
    phonemes = " ".join(phonemes.split())
    pieces = []
    for sentence in re.split(r"(?<=[.!?…])\s+", phonemes):
        while len(tokenize(sentence)) > limit:
            head = sentence[:limit]
            cut = max(head.rfind(m) for m in ",;:—")
            if cut <= 0:
                cut = head.rfind(" ")
            if cut <= 0:
                cut = limit - 1
            pieces.append(sentence[:cut + 1].strip())
            sentence = sentence[cut + 1:].strip()
        if tokenize(sentence):
            pieces.append(sentence)
    return pieces


class OnnxEngine(Engine):
    def __init__(self, name: str = "lite", device: str = "cpu", precision: str | None = None,
                 threads: int = 0, models_dir: Path | None = None):
        super().__init__()
        if device not in ("cpu", "cuda"):
            raise ValueError("device must be cpu or cuda")
        self.name = name
        self.want_device = device
        self.precision = precision or models.DEFAULT_PRECISION["gpu" if device == "cuda" else "lite"]
        if self.precision not in models.PRECISIONS:
            raise ValueError(f"precision must be one of {models.PRECISIONS}")
        # None = the shared per-user folder (downloads on first load if needed)
        self.models_dir = Path(models_dir) if models_dir else None
        # CPU: half the cores measured fastest (all cores was slower: memory-bound).
        self.threads = threads or max(1, (os.cpu_count() or 2) // 2)
        self._session = None
        self._voices: dict[str, np.ndarray] = {}
        self._g2p: dict[str, object] = {}

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def files(self) -> list[Path]:
        d = self.models_dir or models.model_dir()
        return [d / name for name in models.files_for(self.precision)]

    def _providers(self, ort):
        if self.want_device == "cpu":
            return ["CPUExecutionProvider"]
        if hasattr(ort, "preload_dlls"):
            ort.preload_dlls()  # load CUDA/cuDNN from the pip "nvidia-*" packages
        return [("CUDAExecutionProvider", CUDA_OPTIONS), "CPUExecutionProvider"]

    def load(self) -> None:
        import onnxruntime as ort

        if self.models_dir is None:
            models.ensure(self.precision, report=log.info)
        model_file, voices_file = self.files()
        for f in (model_file, voices_file):
            if not f.exists():
                raise FileNotFoundError(f"Missing {f}. Run: kokoro-reader setup --engine {self.name}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(model_file), options, providers=self._providers(ort))
        used = session.get_providers()[0]
        if self.want_device == "cuda" and used != "CUDAExecutionProvider":
            # Never fall back to the CPU silently: the user asked for the GPU.
            raise RuntimeError("ONNX Runtime could not use CUDA (see the error above). "
                               "Run `kokoro-reader doctor`, or use --engine lite.")
        self.device = "cuda" if used == "CUDAExecutionProvider" else "cpu"
        types = {i.name: i.type for i in session.get_inputs()}
        self._ids_input = "input_ids" if "input_ids" in types else "tokens"
        self._speed_int = types.get("speed") == "tensor(int32)"
        with np.load(voices_file) as data:
            self._voices = {name: data[name] for name in data.files}
        self._session = session
        log.info("ONNX Runtime %s on %s (%s), %s", ort.__version__, used, self.precision,
                 "misaki English" if g2p.misaki_english_available() else "espeak-ng English")
        for _ in self.synthesize("Ready.", "af_heart", 1.0):  # warm-up: first sentence is fast
            pass

    def unload(self) -> None:
        self._session = None
        self._voices = {}
        self._g2p = {}

    def voices(self) -> list[str]:
        return sorted(self._voices) if self._voices else sorted(_voice_names(self))

    def synthesize(self, text, voice, speed):
        if voice not in self._voices:
            raise ValueError(f"unknown voice {voice!r}")
        letter = language_of(voice)
        if letter not in self._g2p:
            self._g2p[letter] = g2p.for_language(letter)
        phonemes = self._g2p[letter](text)
        speed_value = np.array([round(speed) if self._speed_int else speed],
                               dtype=np.int32 if self._speed_int else np.float32)
        for piece in split_phonemes(phonemes):
            tokens = tokenize(piece)
            style = self._voices[voice][min(len(tokens), len(self._voices[voice])) - 1]
            audio = self._session.run(None, {
                self._ids_input: np.array([[0, *tokens, 0]], dtype=np.int64),
                "style": np.asarray(style, dtype=np.float32).reshape(1, -1),
                "speed": speed_value,
            })[0]
            yield np.asarray(audio, dtype=np.float32).reshape(-1)


def _voice_names(engine: OnnxEngine) -> list[str]:
    from ..voices import VOICES

    return list(VOICES)
