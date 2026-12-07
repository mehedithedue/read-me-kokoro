"""Audio encoding shared by both engines: float32 samples -> PCM or mp3 bytes."""

import numpy as np

from . import SAMPLE_RATE

FORMATS = {"pcm": "audio/pcm", "mp3": "audio/mpeg"}


def to_pcm16(samples: np.ndarray) -> bytes:
    """float32 in -1..1 -> 16-bit little-endian PCM."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class Encoder:
    """Turns a stream of float32 pieces into bytes of the requested format.

    pcm: raw 16-bit, 24 kHz mono (cheapest; what the extension uses).
    mp3: 64 kbit/s mono via LAME, encoded piece by piece so it streams too.
    """

    def __init__(self, fmt: str):
        if fmt not in FORMATS:
            raise ValueError(f"response_format must be one of {sorted(FORMATS)}")
        self.fmt = fmt
        self.mp3 = None
        if fmt == "mp3":
            import lameenc  # only needed for mp3

            self.mp3 = lameenc.Encoder()
            self.mp3.set_bit_rate(64)
            self.mp3.set_in_sample_rate(SAMPLE_RATE)
            self.mp3.set_channels(1)
            self.mp3.set_quality(5)

    @property
    def media_type(self) -> str:
        return FORMATS[self.fmt]

    def encode(self, samples: np.ndarray) -> bytes:
        pcm = to_pcm16(samples)
        return bytes(self.mp3.encode(pcm)) if self.mp3 else pcm

    def flush(self) -> bytes:
        return bytes(self.mp3.flush()) if self.mp3 else b""
