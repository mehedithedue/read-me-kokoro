"""GPU engine: the official kokoro package on PyTorch.

Best pronunciation (misaki G2P with a spaCy model for English) and the
fastest on an NVIDIA GPU. Falls back to Apple MPS or the CPU if there is
no CUDA GPU (slower, but it works). Needs ~5 GB of PyTorch + CUDA.
"""

from ..voices import VOICES, language_of
from .base import Engine

REPO_ID = "hexgrad/Kokoro-82M"


def detect_device(preferred: str = "auto") -> str:
    import torch

    if preferred != "auto":
        return preferred
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class GpuEngine(Engine):
    name = "gpu"
    precision = "fp32"

    def __init__(self, device: str = "auto"):
        super().__init__()
        self.preferred_device = device
        self._model = None
        self._pipelines = {}  # language letter -> KPipeline (they share the model)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        from kokoro import KModel

        self.device = detect_device(self.preferred_device)
        self._model = KModel(repo_id=REPO_ID).to(self.device).eval()
        # Warm up: builds the English pipeline (spaCy, lexicons) and the GPU
        # kernels now, so the first real sentence isn't 2 s late.
        for _ in self.synthesize("Ready.", "af_heart", 1.0):
            pass

    def unload(self) -> None:
        self._model = None
        self._pipelines.clear()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()  # hand the VRAM back to the driver
        except ImportError:
            pass

    def voices(self) -> list[str]:
        return list(VOICES)

    def _pipeline(self, lang: str):
        if lang not in self._pipelines:
            from kokoro import KPipeline

            self._pipelines[lang] = KPipeline(lang_code=lang, repo_id=REPO_ID, model=self._model)
        return self._pipelines[lang]

    def synthesize(self, text, voice, speed):
        import torch

        pipeline = self._pipeline(language_of(voice))
        with torch.inference_mode():
            for result in pipeline(text, voice=voice, speed=speed, split_pattern=r"\n+"):
                if result.audio is not None:
                    yield result.audio.detach().cpu().numpy()
