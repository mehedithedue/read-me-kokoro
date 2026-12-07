"""Model files: where they live, downloading them, checking them.

Both engines keep their files in the OS's per-user data folder, so they
survive reinstalls and are shared by every way of running the server:

    Linux    ~/.local/share/kokoro-reader/models/{gpu,lite}   ($XDG_DATA_HOME)
    macOS    ~/Library/Application Support/kokoro-reader/models/...
    Windows  %LOCALAPPDATA%\\kokoro-reader\\models\\...
    Docker   /data/models/... (KOKORO_DATA_DIR=/data, a volume)

Every file is listed in models.json with its size and SHA-256 (pinned to one
source revision); downloads are checked against it before they are used.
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

MANIFEST = json.loads((Path(__file__).with_name("models.json")).read_text())
ENGINES = ("gpu", "lite")
SERVER_DIR = Path(__file__).resolve().parent.parent

Report = Callable[[str], None]


class ModelError(Exception):
    """A model file can't be downloaded or is corrupted."""


# ----------------------------------------------------------------- places

def data_dir() -> Path:
    """The per-user data folder for Kokoro Reader (KOKORO_DATA_DIR overrides it)."""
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


def engine_dir(engine: str) -> Path:
    return data_dir() / "models" / engine


# Where files were kept before v2 (or by other tools): reused if they match.
def _legacy_sources(engine: str) -> list[tuple[Path, bool]]:
    """(folder, move?) pairs. Our own old folder is moved; shared caches are copied."""
    if engine == "lite":
        return [(SERVER_DIR / ".lite" / "models", True)]
    snapshots = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub" / \
        "models--hexgrad--Kokoro-82M" / "snapshots"
    return [(d, False) for d in sorted(snapshots.glob("*"))] if snapshots.exists() else []


# ------------------------------------------------------------ which files

def files_for(engine: str, precision: str | None = None) -> list[str]:
    """Relative paths the engine needs (lite: one precision + the voices)."""
    m = MANIFEST[engine]
    if engine == "lite":
        precision = precision or "fp16"
        if precision not in m["precisions"]:
            raise ModelError(f"unknown precision {precision!r} (use {', '.join(m['precisions'])})")
        return list(dict.fromkeys([m["precisions"][precision], m["voices"]]))
    return list(m["files"])


def lite_precisions_present() -> list[str]:
    d = engine_dir("lite")
    return [p for p, name in MANIFEST["lite"]["precisions"].items() if _complete(d / name, "lite", name)]


def _complete(path: Path, engine: str, rel: str) -> bool:
    """Present with the right size (cheap). verify() does the full checksum."""
    try:
        return path.stat().st_size == MANIFEST[engine]["files"][rel]["size"]
    except OSError:
        return False


def missing(engine: str, precision: str | None = None) -> list[str]:
    d = engine_dir(engine)
    return [rel for rel in files_for(engine, precision) if not _complete(d / rel, engine, rel)]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(engine: str, precision: str | None = None) -> list[str]:
    """Files that are missing or don't match their checksum."""
    d = engine_dir(engine)
    bad = []
    for rel in files_for(engine, precision):
        path = d / rel
        if not path.exists() or sha256(path) != MANIFEST[engine]["files"][rel]["sha256"]:
            bad.append(rel)
    return bad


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


def _reuse_legacy(engine: str, rel: str, dest: Path, report: Report) -> bool:
    want = MANIFEST[engine]["files"][rel]
    for folder, move in _legacy_sources(engine):
        old = folder / rel
        if not old.exists() or old.stat().st_size != want["size"] or sha256(old) != want["sha256"]:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(old), str(dest))
            report(f"  moved {rel} from {folder}")
        else:
            shutil.copyfile(old, dest)  # resolves the HF cache's symlinks
            report(f"  copied {rel} from {folder}")
        return True
    return False


def ensure(engine: str, precision: str | None = None, report: Report = print) -> Path:
    """Make sure the engine's files are present (download what's missing). Returns its folder."""
    d = engine_dir(engine)
    todo = missing(engine, precision)
    if todo:
        total = sum(MANIFEST[engine]["files"][rel]["size"] for rel in todo)
        report(f"Getting {len(todo)} model file(s) for the {engine} engine ({total / 1e6:.0f} MB) into {d}")
    for rel in todo:
        dest = d / rel
        if _reuse_legacy(engine, rel, dest, report):
            continue
        info = MANIFEST[engine]["files"][rel]
        download(MANIFEST[engine]["url"] + rel, dest, info["sha256"], info["size"], report)
    return d


# ---------------------------------------------------------------- cache

def disk_usage(engine: str) -> int:
    d = engine_dir(engine)
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.exists() else 0


def clear(engine: str) -> int:
    """Delete an engine's downloaded files. Returns the bytes freed."""
    freed = disk_usage(engine)
    shutil.rmtree(engine_dir(engine), ignore_errors=True)
    return freed
