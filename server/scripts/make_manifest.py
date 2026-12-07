#!/usr/bin/env python3
"""Regenerate server/kokoro_reader/models.json: every model file both engines
download, with its size and SHA-256, pinned to one source revision.

    python3 server/scripts/make_manifest.py

Run it only when moving to new model files; review the diff before committing.
gpu files: Hugging Face hexgrad/Kokoro-82M at a fixed commit (LFS files carry
their SHA-256; small files are downloaded and hashed). lite files: the
kokoro-onnx GitHub release (no published checksums, so they are hashed here
once and pinned).
"""

import hashlib
import json
import urllib.request
from pathlib import Path

HF_REPO = "hexgrad/Kokoro-82M"
HF_REVISION = "f3ff3571791e39611d31c381e3a41a3af07b4987"
LITE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
LITE_SHA = {  # recorded on first download (see git history of this file)
    "kokoro-v1.0.fp16.onnx": "c1610a859f3bdea01107e73e50100685af38fff88f5cd8e5c56df109ec880204",
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
OUT = Path(__file__).resolve().parent.parent / "kokoro_reader" / "models.json"


def get_json(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


def head_size(url):
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def main():
    tree = get_json(f"https://huggingface.co/api/models/{HF_REPO}/tree/{HF_REVISION}?recursive=1")
    gpu = {}
    for f in tree:
        path = f["path"]
        if f["type"] != "file" or not (path in ("config.json", "kokoro-v1_0.pth") or path.startswith("voices/")):
            continue
        sha = (f.get("lfs") or {}).get("oid")
        if not sha:  # small git file: hash it ourselves
            with urllib.request.urlopen(f"https://huggingface.co/{HF_REPO}/resolve/{HF_REVISION}/{path}") as r:
                sha = hashlib.sha256(r.read()).hexdigest()
        gpu[path] = {"size": f["size"], "sha256": sha}

    lite = {name: {"size": head_size(f"{LITE_URL}/{name}"), "sha256": sha} for name, sha in LITE_SHA.items()}

    manifest = {
        "gpu": {
            "url": f"https://huggingface.co/{HF_REPO}/resolve/{HF_REVISION}/",
            "license": "Apache-2.0 (hexgrad/Kokoro-82M)",
            "files": dict(sorted(gpu.items())),
        },
        "lite": {
            "url": f"{LITE_URL}/",
            "license": "Apache-2.0 model, converted by kokoro-onnx (MIT)",
            "precisions": {"fp16": "kokoro-v1.0.fp16.onnx", "int8": "kokoro-v1.0.int8.onnx", "fp32": "kokoro-v1.0.onnx"},
            "voices": "voices-v1.0.bin",
            "files": lite,
        },
    }
    OUT.write_text(json.dumps(manifest, indent=1) + "\n")
    total = sum(f["size"] for e in manifest.values() for f in e["files"].values())
    print(f"wrote {OUT} ({len(gpu)} gpu files, {len(lite)} lite files, {total / 1e6:.0f} MB in total)")


if __name__ == "__main__":
    main()
