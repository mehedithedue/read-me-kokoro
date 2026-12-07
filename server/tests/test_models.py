"""Model files: OS folders, manifest, download checks, reuse of old copies."""

from kokoro_reader import models


def test_data_dir_per_os(monkeypatch, tmp_path):
    monkeypatch.setenv("KOKORO_DATA_DIR", str(tmp_path / "x"))
    assert models.data_dir() == tmp_path / "x"
    monkeypatch.delenv("KOKORO_DATA_DIR")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(models.platform, "system", lambda: "Linux")
    assert models.data_dir() == tmp_path / "xdg" / "kokoro-reader"
    assert models.model_dir() == tmp_path / "xdg" / "kokoro-reader" / "models" / "onnx"


def test_manifest_is_complete():
    m = models.MANIFEST
    assert set(m["precisions"]) == {"fp16", "int8", "fp32"}
    for f in m["files"].values():
        assert len(f["sha256"]) == 64 and f["size"] > 0
    assert models.files_for("fp16") == ["kokoro-v1.0.fp16.onnx", "voices-v1.0.bin"]
    assert models.files_for(models.DEFAULT_PRECISION["gpu"]) == ["kokoro-v1.0.onnx", "voices-v1.0.bin"]


def fake_manifest(monkeypatch, tmp_path, content):
    src = tmp_path / "src"
    src.mkdir()
    (src / "m.onnx").write_bytes(content)
    monkeypatch.setattr(models, "MANIFEST", {
        "url": src.as_uri() + "/", "precisions": {"fp16": "m.onnx"}, "voices": "m.onnx",
        "files": {"m.onnx": {"size": len(b"model"), "sha256": models.hashlib.sha256(b"model").hexdigest()}},
    })
    monkeypatch.setattr(models, "PRECISIONS", ["fp16"])
    monkeypatch.setenv("KOKORO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(models, "_legacy_sources", lambda: [])


def test_ensure_downloads_and_verifies(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"model")
    assert models.missing("fp16") == ["m.onnx"]
    folder = models.ensure("fp16", report=lambda m: None)
    assert (folder / "m.onnx").read_bytes() == b"model"
    assert models.missing("fp16") == [] and models.verify("fp16") == []
    assert models.precisions_present() == ["fp16"]


def test_corrupted_download_is_rejected(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"MODEL")  # same size, different bytes
    try:
        models.ensure("fp16", report=lambda m: None)
        raise AssertionError("should have failed")
    except models.ModelError as err:
        assert "checksum" in str(err)
    assert not list((tmp_path / "data").rglob("*.onnx*")), "no partial or bad file left behind"


def test_old_copies_are_moved_not_downloaded(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"not reachable")
    old = tmp_path / "old"
    old.mkdir()
    (old / "m.onnx").write_bytes(b"model")
    monkeypatch.setattr(models, "_legacy_sources", lambda: [old])
    models.ensure("fp16", report=lambda m: None)
    assert models.verify("fp16") == []
    assert not (old / "m.onnx").exists()


def test_clear(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"model")
    models.ensure("fp16", report=lambda m: None)
    assert models.disk_usage() == 5
    assert models.clear() == 5 and models.disk_usage() == 0
