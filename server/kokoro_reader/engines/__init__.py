"""Engine factory. Both engines are the same ONNX engine on a different device."""

from .base import Engine


def create_engine(name: str, **options) -> Engine:
    if name not in ("lite", "gpu"):
        raise ValueError(f"unknown engine {name!r} (use gpu or lite)")
    from .onnx import OnnxEngine

    return OnnxEngine(name, device="cuda" if name == "gpu" else "cpu", precision=options.get("precision"),
                      threads=options.get("threads", 0), models_dir=options.get("models_dir"))
