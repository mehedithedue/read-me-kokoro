"""Model files: where they live, downloading them, checking them.

Both engines run the same Kokoro-82M ONNX model (lite: fp16 on the CPU,
gpu: fp32 on CUDA), kept in the OS's per-user data folder so it survives
reinstalls and is shared by every way of running the server:

    Linux    ~/.local/share/kokoro-reader/models/onnx   ($XDG_DATA_HOME)
    macOS    ~/Library/Application Support/kokoro-reader/models/onnx
    Windows  %LOCALAPPDATA%\\kokoro-reader\\models\\onnx
    Docker   /data/models/onnx (KOKORO_DATA_DIR=/data, a volume)

Every file is listed in models.json with its size and SHA-256 (pinned to one
release); downloads are checked against it before they are used.
Standard library only (the CLI uses this before anything is installed).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

MANIFEST = json.loads((Path(__file__).with_name("models.json")).read_text())["onnx"]
PRECISIONS = list(MANIFEST["precisions"])  # fp16, int8, fp32
DEFAULT_PRECISION = {"lite": "fp16", "gpu": "fp32"}  # Pascal GPUs are slow at fp16
SERVER_DIR = Path(__file__).resolve().parent.parent

Report = Callable[[str], None]


class ModelError(Exception):
    """A model file can't be downloaded or is corrupted."""


# ----------------------------------------------------------------- places

def data_dir() -> Path:
    """The per-user data folder for Read Me, Kokoro (KOKORO_DATA_DIR overrides it)."""
    if os.environ.get("KOKORO_DATA_DIR"):
        return Path(os.environ["KOKORO_DATA_DIR"]).expanduser()
    home = Path.home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif platform.system() == "Darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "kokoro-reader"


def model_dir() -> Path:
    return data_dir() / "models" / "onnx"


def _legacy_sources() -> list[Path]:
    """Where these same files were kept by earlier versions (moved, not downloaded again)."""
    return [data_dir() / "models" / "lite", SERVER_DIR / ".lite" / "models"]


# ------------------------------------------------------------ which files

def files_for(precision: str = "fp16") -> list[str]:
    """File names one precision needs: its model + the shared voices."""
    if precision not in MANIFEST["precisions"]:
        raise ModelError(f"unknown precision {precision!r} (use {', '.join(PRECISIONS)})")
    return list(dict.fromkeys([MANIFEST["precisions"][precision], MANIFEST["voices"]]))


def _complete(path: Path, name: str) -> bool:
    """Present with the right size (cheap). verify() does the full checksum."""
    try:
        return path.stat().st_size == MANIFEST["files"][name]["size"]
    except OSError:
        return False


def precisions_present() -> list[str]:
    d = model_dir()
    return [p for p in PRECISIONS if all(_complete(d / n, n) for n in files_for(p))]


def missing(precision: str) -> list[str]:
    d = model_dir()
    return [n for n in files_for(precision) if not _complete(d / n, n)]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(precision: str) -> list[str]:
    """Files that are missing or don't match their checksum."""
    d = model_dir()
    return [n for n in files_for(precision)
            if not (d / n).exists() or sha256(d / n) != MANIFEST["files"][n]["sha256"]]


# -------------------------------------------------------------- download

def _progress_printer(report: Report, name: str, total: int):
    """Report every 10% (log-friendly), or a live line on a terminal."""
    import sys

    live = report is print and sys.stdout.isatty()
    state = {"next": 10}

    def show(done: int):
        pct = done * 100 // total if total else 0
        if live:
            print(f"\r  {name}: {done / 1e6:6.0f} / {total / 1e6:.0f} MB ({pct}%)", end="", flush=True)
            if done >= total:
                print()
        elif pct >= state["next"]:
            report(f"  {name}: {pct}% of {total / 1e6:.0f} MB")
            state["next"] = pct // 10 * 10 + 10

    return show


def download(url: str, dest: Path, sha: str, size: int, report: Report = print, attempts: int = 5):
    """Fetch url into dest through a .part file; verify size and SHA-256 first."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{os.getpid()}.part")
    show = _progress_printer(report, dest.name, size)
    for attempt in range(1, attempts + 1):
        try:
            done = 0
            with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as out:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    show(done)
            break
        except (OSError, urllib.error.URLError) as err:
            part.unlink(missing_ok=True)
            if attempt == attempts:
                raise ModelError(f"Could not download {dest.name}: {err}") from err
            report(f"  download interrupted ({err}), retrying ({attempt}/{attempts - 1})")
            time.sleep(2 * attempt)
    if done != size or sha256(part) != sha:
        part.unlink(missing_ok=True)
        raise ModelError(f"{dest.name}: checksum mismatch (corrupted or changed upstream). Try again.")
    part.replace(dest)


def _reuse_legacy(name: str, dest: Path, report: Report) -> bool:
    want = MANIFEST["files"][name]
    for folder in _legacy_sources():
        old = folder / name
        if not old.exists() or old.stat().st_size != want["size"] or sha256(old) != want["sha256"]:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(dest))
        report(f"  moved {name} from {folder}")
        return True
    return False


def ensure(precision: str = "fp16", report: Report = print) -> Path:
    """Make sure one precision's files are present (download what's missing). Returns the folder."""
    d = model_dir()
    todo = missing(precision)
    if todo:
        total = sum(MANIFEST["files"][n]["size"] for n in todo)
        report(f"Getting {len(todo)} model file(s), {precision} ({total / 1e6:.0f} MB), into {d}")
    for name in todo:
        dest = d / name
        if _reuse_legacy(name, dest, report):
            continue
        info = MANIFEST["files"][name]
        download(MANIFEST["url"] + name, dest, info["sha256"], info["size"], report)
    return d


# ---------------------------------------------------------------- cache

def disk_usage() -> int:
    """Bytes used by downloaded model files (this version's folder and older ones)."""
    folders = [model_dir(), *(data_dir() / "models" / old for old in ("lite", "gpu"))]
    return sum(f.stat().st_size for d in folders if d.exists() for f in d.rglob("*") if f.is_file())


def clear() -> int:
    """Delete every downloaded model file. Returns the bytes freed."""
    freed = disk_usage()
    shutil.rmtree(data_dir() / "models", ignore_errors=True)
    return freed
