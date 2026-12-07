"""Tests for the shared app layer, using a fake engine (no model needed)."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from kokoro_reader.__main__ import is_loopback, main
from kokoro_reader.app import Settings, create_app
from kokoro_reader.engines.base import Engine


class FakeEngine(Engine):
    name = "lite"
    precision = "int8"

    def __init__(self):
        super().__init__()
        self._loaded = False
        self.loads = 0

    @property
    def loaded(self):
        return self._loaded

    def load(self):
        self._loaded = True
        self.loads += 1

    def unload(self):
        self._loaded = False

    def voices(self):
        return ["af_heart", "bf_emma", "jf_alpha"]

    def synthesize(self, text, voice, speed):
        for _ in range(3):  # three pieces of 0.1 s each
            yield np.full(2400, 0.25, dtype=np.float32)


def client(**settings):
    engine = FakeEngine()
    return TestClient(create_app(engine, Settings(**settings), preload=False)), engine


def test_health_reports_engine_and_mode():
    c, _ = client(run_mode="docker")
    body = c.get("/health").json()
    assert body["status"] == "healthy"
    assert body["engine"] == "lite"
    assert body["model_precision"] == "int8"
    assert body["run_mode"] == "docker"
    assert {"device", "version", "model_loaded"} <= body.keys()


def test_voices_have_id_name_language():
    c, _ = client()
    voices = c.get("/v1/audio/voices").json()["voices"]
    assert voices[0] == {"id": "af_heart", "name": "af_heart", "language": "American English"}
    assert voices[2]["language"] == "Japanese"


def test_pcm_speech_is_16bit_and_streamed():
    c, engine = client()
    r = c.post("/v1/audio/speech", json={"input": "Hello.", "voice": "af_heart", "response_format": "pcm"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/pcm"
    samples = np.frombuffer(r.content, dtype="<i2")
    assert len(samples) == 3 * 2400
    assert abs(int(samples[0]) - int(0.25 * 32767)) <= 1
    assert engine.loads == 1  # loaded lazily on first request


def test_mp3_is_default_like_openai():
    c, _ = client()
    r = c.post("/v1/audio/speech", json={"input": "Hello."})
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg"
    assert r.content[:3] == b"ID3" or r.content[0] == 0xFF  # mp3 frame sync


def test_bad_requests():
    c, _ = client()
    assert c.post("/v1/audio/speech", json={"input": "   "}).status_code == 400
    assert c.post("/v1/audio/speech", json={"input": "x", "voice": "nope"}).status_code == 400
    assert c.post("/v1/audio/speech", json={"input": "x", "response_format": "flac"}).status_code == 400
    assert c.post("/v1/audio/speech", json={"input": "x", "speed": 5}).status_code == 422


def test_api_key_required_when_set():
    c, _ = client(api_key="s3cret")
    assert c.get("/health").status_code == 200  # health stays open
    assert c.get("/v1/audio/voices").status_code == 401
    assert c.get("/v1/audio/voices", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/v1/audio/voices", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/v1/audio/voices", headers={"X-API-Key": "s3cret"}).status_code == 200


def test_cors_allows_extensions_and_localhost_only():
    c, _ = client()
    ext = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    ok = c.get("/health", headers={"Origin": ext})
    assert ok.headers.get("access-control-allow-origin") == ext
    local = c.get("/health", headers={"Origin": "http://localhost:3000"})
    assert local.headers.get("access-control-allow-origin") == "http://localhost:3000"
    evil = c.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers


def test_idle_unload_frees_the_model():
    c, engine = client(unload_after=0.5)
    c.post("/v1/audio/speech", json={"input": "Hi.", "response_format": "pcm"})
    rt = c.app.state.runtime
    assert engine.loaded and not rt.unload_if_idle()  # just used: stays
    rt.last_used -= 1  # pretend a second passed
    assert rt.unload_if_idle() and not engine.loaded
    c.post("/v1/audio/speech", json={"input": "Hi.", "response_format": "pcm"})
    assert engine.loaded and engine.loads == 2  # reloaded on demand


def test_unload_disabled_with_zero():
    c, engine = client(unload_after=0)
    c.post("/v1/audio/speech", json={"input": "Hi.", "response_format": "pcm"})
    c.app.state.runtime.last_used -= 10_000
    assert not c.app.state.runtime.unload_if_idle() and engine.loaded


def test_loopback_detection():
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1")
    assert not is_loopback("0.0.0.0") and not is_loopback("192.168.1.5")


def test_refuses_public_host_without_key():
    with pytest.raises(SystemExit, match="without an API key"):
        main(["--host", "0.0.0.0", "--engine", "lite"])


class BrokenEngine(FakeEngine):
    def synthesize(self, text, voice, speed):
        raise RuntimeError("model exploded")
        yield  # pragma: no cover


def test_synthesis_error_is_a_real_http_error():
    engine = BrokenEngine()
    c = TestClient(create_app(engine, Settings(), preload=False))
    r = c.post("/v1/audio/speech", json={"input": "Hi.", "response_format": "pcm"})
    assert r.status_code == 500 and "model exploded" in r.json()["detail"]
    # the lock was released: the next request is answered (not stuck)
    r = c.get("/v1/audio/voices")
    assert r.status_code == 200
    assert c.app.state.runtime.lock.acquire(timeout=1)


class SlowEngine(FakeEngine):
    def synthesize(self, text, voice, speed):
        for _ in range(200):  # far more than the queue holds
            yield np.zeros(2400, dtype=np.float32)


def test_cancelled_job_frees_the_engine():
    """A listener who hangs up sets `cancel`; the worker must let go of the lock."""
    import threading

    from kokoro_reader.app import Runtime, SynthesisJob
    from kokoro_reader.audio import Encoder

    rt = Runtime(SlowEngine(), Settings())
    job = SynthesisJob(rt, "Hi.", "af_heart", 1.0, Encoder("pcm"))
    worker = threading.Thread(target=job.run)
    worker.start()
    job.queue.get(timeout=2)  # it is producing; the small queue is now full
    job.cancel.set()           # what the response does when the client leaves
    worker.join(timeout=3)
    assert not worker.is_alive(), "worker stuck after cancel"
    assert rt.lock.acquire(timeout=1)


def test_docker_may_listen_on_all_interfaces_without_key(monkeypatch):
    """Inside a container 0.0.0.0 is required; the published port is the boundary."""
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: started.update(kw))
    monkeypatch.setattr("kokoro_reader.engines.create_engine", lambda *a, **k: FakeEngine())
    main(["--host", "0.0.0.0", "--engine", "lite", "--run-mode", "docker"])
    assert started["host"] == "0.0.0.0"
