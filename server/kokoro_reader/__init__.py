"""Kokoro Reader server: one HTTP API, two engines (gpu: PyTorch, lite: ONNX Runtime)."""

__version__ = "2.0.0.dev0"
SAMPLE_RATE = 24000  # Kokoro outputs 24 kHz mono
