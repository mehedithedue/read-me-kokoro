"""Model files: OS folders, manifest, download checks, reuse of old copies."""

from kokoro_reader import models


def test_data_dir_per_os(monkeypatch, tmp_path):
    monkeypatch.setenv("KOKORO_DATA_DIR", str(tmp_path / "x"))
    assert models.data_dir() == tmp_path / "x"
    monkeypatch.delenv("KOKORO_DATA_DIR")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(models.platform, "system", lambda: "Linux")
    assert models.data_dir() == tmp_path / "xdg" / "kokoro-reader"
    assert models.engine_dir("lite") == tmp_path / "xdg" / "kokoro-reader" / "models" / "lite"


def test_manifest_is_complete():
    gpu, lite = models.MANIFEST["gpu"], models.MANIFEST["lite"]
    assert "kokoro-v1_0.pth" in gpu["files"] and "config.json" in gpu["files"]
    assert len([f for f in gpu["files"] if f.startswith("voices/")]) == 54
    assert "/resolve/" in gpu["url"] and len(gpu["url"].split("/resolve/")[1].strip("/")) == 40  # pinned commit
    for f in list(gpu["files"].values()) + list(lite["files"].values()):
        assert len(f["sha256"]) == 64 and f["size"] > 0
    assert models.files_for("lite") == ["kokoro-v1.0.fp16.onnx", "voices-v1.0.bin"]


def fake_manifest(monkeypatch, tmp_path, content):
    src = tmp_path / "src"
    src.mkdir()
    (src / "m.onnx").write_bytes(content)
    monkeypatch.setitem(models.MANIFEST, "lite", {
        "url": src.as_uri() + "/", "precisions": {"fp16": "m.onnx"}, "voices": "m.onnx",
        "files": {"m.onnx": {"size": len(b"model"), "sha256": models.hashlib.sha256(b"model").hexdigest()}},
    })
    monkeypatch.setenv("KOKORO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(models, "_legacy_sources", lambda engine: [])


def test_ensure_downloads_and_verifies(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"model")
    assert models.missing("lite") == ["m.onnx"]
    log = []
    folder = models.ensure("lite", report=log.append)
    assert (folder / "m.onnx").read_bytes() == b"model"
    assert models.missing("lite") == [] and models.verify("lite") == []
    assert models.lite_precisions_present() == ["fp16"]


def test_corrupted_download_is_rejected(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"MODEL")  # same size, different bytes
    try:
        models.ensure("lite", report=lambda m: None)
        raise AssertionError("should have failed")
    except models.ModelError as err:
        assert "checksum" in str(err)
    assert not list((tmp_path / "data").rglob("*.onnx*")), "no partial or bad file left behind"


def test_old_copies_are_reused_not_downloaded(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"not reachable")
    old = tmp_path / "old"
    old.mkdir()
    (old / "m.onnx").write_bytes(b"model")
    monkeypatch.setattr(models, "_legacy_sources", lambda engine: [(old, True)])
    models.ensure("lite", report=lambda m: None)
    assert models.verify("lite") == []
    assert not (old / "m.onnx").exists()  # our own old folder: moved, not copied


def test_clear(monkeypatch, tmp_path):
    fake_manifest(monkeypatch, tmp_path, b"model")
    models.ensure("lite", report=lambda m: None)
    assert models.disk_usage("lite") == 5
    assert models.clear("lite") == 5 and models.disk_usage("lite") == 0
