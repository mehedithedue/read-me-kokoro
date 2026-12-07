#!/usr/bin/env python3
"""Regenerate server/kokoro_reader/models.json: the ONNX model files both
engines download (lite: fp16, gpu: fp32), with size and SHA-256, pinned to
one release.

    python3 server/scripts/make_manifest.py

Run it only when moving to new model files; review the diff before committing.
The kokoro-onnx GitHub release publishes no checksums, so they were hashed
once on first download and are pinned below.
"""

import json
import urllib.request
from pathlib import Path

LITE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
LITE_SHA = {  # recorded on first download (see git history of this file)
    "kokoro-v1.0.fp16.onnx": "c1610a859f3bdea01107e73e50100685af38fff88f5cd8e5c56df109ec880204",
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
OUT = Path(__file__).resolve().parent.parent / "kokoro_reader" / "models.json"


def head_size(url):
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def main():
    files = {name: {"size": head_size(f"{LITE_URL}/{name}"), "sha256": sha} for name, sha in LITE_SHA.items()}
    manifest = {
        "onnx": {
            "url": f"{LITE_URL}/",
            "license": "Apache-2.0 model, converted by kokoro-onnx (MIT)",
            "precisions": {"fp16": "kokoro-v1.0.fp16.onnx", "int8": "kokoro-v1.0.int8.onnx", "fp32": "kokoro-v1.0.onnx"},
            "voices": "voices-v1.0.bin",
            "files": files,
        },
    }
    OUT.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {OUT} ({len(files)} files, {sum(f['size'] for f in files.values()) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
