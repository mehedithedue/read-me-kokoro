"""API contract tests: run against ANY running server to prove the extension
can use it (lite, gpu, Docker, the legacy Kokoro-FastAPI modes, a VPS).

    KOKORO_TEST_URL=http://127.0.0.1:8880 uv run pytest tests/test_contract.py -v
    # protected server: also set KOKORO_TEST_API_KEY=...

Skipped when KOKORO_TEST_URL is not set (so the normal test run needs no server).
"""

import os

import httpx
import numpy as np
import pytest

URL = os.environ.get("KOKORO_TEST_URL", "").rstrip("/")
KEY = os.environ.get("KOKORO_TEST_API_KEY", "")
RATE = 24000
EXTENSION = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"

pytestmark = pytest.mark.skipif(not URL, reason="set KOKORO_TEST_URL to test a running server")


@pytest.fixture(scope="module")
def http():
    headers = {"Authorization": f"Bearer {KEY}"} if KEY else {}
    with httpx.Client(base_url=URL, headers=headers, timeout=120) as client:
        yield client


@pytest.fixture(scope="module")
def health(http):
    return http.get("/health").json()


@pytest.fixture(scope="module")
def ours(health):
    """True for our server (rich /health); False for legacy Kokoro-FastAPI."""
    return "engine" in health


def speak(http, text, fmt="pcm", **extra):
    body = {"model": "kokoro", "input": text, "voice": "af_heart", "response_format": fmt, "stream": True, **extra}
    return http.post("/v1/audio/speech", json=body)


def pcm(response):
    assert len(response.content) % 2 == 0, "PCM must be whole 16-bit samples"
    return np.frombuffer(response.content, dtype="<i2").astype(np.float32) / 32768


# --- /health ----------------------------------------------------------------

def test_health_is_healthy(health):
    assert health["status"] == "healthy"


def test_health_describes_engine(health, ours):
    if not ours:
        pytest.skip("legacy server: /health has only status")
    assert health["engine"] in {"gpu", "lite"}
    assert health["run_mode"] in {"app", "docker", "source"}
    assert isinstance(health["device"], str) and health["device"]
    assert isinstance(health["model_precision"], str) and health["model_precision"]
    assert isinstance(health["version"], str)


# --- /v1/audio/voices ---------------------------------------------------------

def test_voices_include_the_default(http):
    voices = http.get("/v1/audio/voices").json()["voices"]
    ids = [v["id"] if isinstance(v, dict) else v for v in voices]  # legacy: plain strings
    assert len(ids) >= 20
    assert "af_heart" in ids
    assert all(len(v) > 3 and v[2] == "_" for v in ids), "ids look like af_heart"


# --- /v1/audio/speech: PCM (what the extension uses) ---------------------------

def test_pcm_is_real_speech(http):
    r = speak(http, "The quick brown fox jumps over the lazy dog.")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/pcm")
    audio = pcm(r)
    seconds = len(audio) / RATE
    assert 1.0 < seconds < 8.0, f"{seconds:.1f} s for one sentence"
    assert np.isfinite(audio).all()
    assert np.abs(audio).max() > 0.05, "silent"
    assert (np.abs(audio) > 0.999).mean() < 0.01, "clipping"


def test_pcm_streams_in_pieces(http):
    text = " ".join(["This sentence is here to make a longer answer."] * 6)
    sizes = []
    with http.stream("POST", "/v1/audio/speech", json={
        "model": "kokoro", "input": text, "voice": "af_heart", "response_format": "pcm", "stream": True,
    }) as r:
        assert r.status_code == 200
        sizes = [len(chunk) for chunk in r.iter_raw() if chunk]
    assert len(sizes) > 1, "the whole answer arrived at once: not streamed"


def test_speed_changes_length(http):
    text = "Reading faster should make this sentence shorter."
    normal = len(pcm(speak(http, text, speed=1.0)))
    fast = len(pcm(speak(http, text, speed=1.5)))
    assert fast < normal * 0.85


def test_british_voice(http):
    r = http.post("/v1/audio/speech", json={
        "model": "kokoro", "input": "Good morning.", "voice": "bm_george", "response_format": "pcm",
    })
    assert r.status_code == 200 and len(r.content) > RATE  # > 0.5 s


# --- mp3 -----------------------------------------------------------------------

def test_mp3(http):
    r = speak(http, "Testing mp3.", fmt="mp3")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/mpeg")
    head = r.content[:3]
    assert head == b"ID3" or (head[0] == 0xFF and head[1] & 0xE0 == 0xE0), "not an mp3 stream"


# --- errors ----------------------------------------------------------------------

def test_unknown_voice_is_a_client_error(http):
    r = http.post("/v1/audio/speech", json={"model": "kokoro", "input": "Hi.", "voice": "zz_nobody", "response_format": "pcm"})
    assert 400 <= r.status_code < 500


def test_empty_input_is_a_client_error(http):
    r = http.post("/v1/audio/speech", json={"model": "kokoro", "input": "", "voice": "af_heart", "response_format": "pcm"})
    assert 400 <= r.status_code < 500


# --- browser access ----------------------------------------------------------------

def test_cors_allows_the_extension(http):
    r = http.options("/v1/audio/speech", headers={
        "Origin": EXTENSION, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert r.headers.get("access-control-allow-origin") in {EXTENSION, "*"}


def test_cors_blocks_websites(health, ours, http):
    if not ours:
        pytest.skip("legacy server allows every origin")
    r = http.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_api_key_enforced():
    if not KEY:
        pytest.skip("set KOKORO_TEST_API_KEY to test a protected server")
    r = httpx.get(f"{URL}/v1/audio/voices", timeout=30)
    assert r.status_code == 401
