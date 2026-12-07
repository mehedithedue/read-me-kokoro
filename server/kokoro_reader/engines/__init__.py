"""Engine factory. Imports are lazy so the lite install never needs PyTorch."""

from .base import Engine


def create_engine(name: str, **options) -> Engine:
    if name == "lite":
        from .lite import LiteEngine

        return LiteEngine(options.get("models_dir"), threads=options.get("threads", 0),
                          precision=options.get("precision", "fp16"))
    if name == "gpu":
        from .gpu import GpuEngine

        return GpuEngine(device=options.get("device", "auto"))
    raise ValueError(f"unknown engine {name!r} (use gpu or lite)")
