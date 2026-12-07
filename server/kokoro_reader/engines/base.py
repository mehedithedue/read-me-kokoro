"""The Engine interface: the only part that differs between gpu and lite.

Everything else (HTTP routes, audio formats, /health, API key, idle unload)
lives in app.py and is shared, so both engines behave the same for the
extension.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator

import numpy as np


class Engine(ABC):
    name: str = ""        # "gpu" | "lite"
    precision: str = ""   # model weights: "fp32", "int8", ...

    def __init__(self):
        self.device = "cpu"  # "cuda" | "mps" | "cpu", set when loaded

    @property
    @abstractmethod
    def loaded(self) -> bool: ...

    @abstractmethod
    def load(self) -> None:
        """Load the model into memory (called lazily, under the app's lock)."""

    @abstractmethod
    def unload(self) -> None:
        """Free the model's memory (RAM / VRAM). Next request loads it again."""

    @abstractmethod
    def voices(self) -> list[str]: ...

    @abstractmethod
    def synthesize(self, text: str, voice: str, speed: float) -> Iterator[np.ndarray]:
        """Yield float32 audio pieces (24 kHz mono) as soon as each is ready."""
