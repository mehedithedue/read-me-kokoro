"""kokoro-reader: install, start, stop and check the local Kokoro server.

    kokoro-reader setup   [--engine auto|gpu|lite] [--precision fp16|int8|fp32]
    kokoro-reader start   [--engine auto|gpu|lite] [--docker] [--port N] [--host H] [--api-key K] [--foreground]
    kokoro-reader stop
    kokoro-reader status
    kokoro-reader logs    [-f]
    kokoro-reader doctor
    kokoro-reader voices
    kokoro-reader cache   [show|clear] [--engine gpu|lite]
    kokoro-reader benchmark [--runs N] [--label TEXT]

Standard library only, so it runs on Linux, macOS and Windows with any
Python 3.9+ BEFORE anything is installed. It installs each engine into its
own environment with uv and runs the server (`python -m kokoro_reader`)
from there. Settings: flags, then server/.env, then defaults.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, models

SERVER_DIR = Path(__file__).resolve().parent.parent
RUN_DIR = SERVER_DIR / ".run"
STATE_FILE = RUN_DIR / "server.json"
LOG_FILE = RUN_DIR / "server.log"
ENV_DIRS = {"lite": SERVER_DIR / ".lite" / "venv", "gpu": SERVER_DIR / ".gpu" / "venv"}
WINDOWS = os.name == "nt"

PRECISIONS = models.PRECISIONS  # fp16 (lite default), int8, fp32 (gpu default)

# Docker: one compose file, one profile per engine (docker/Dockerfile.lite|gpu).
COMPOSE_FILE = SERVER_DIR / "docker-compose.yml"
CONTAINERS = {"kokoro-reader-lite": "lite", "kokoro-reader-gpu": "gpu"}
LEGACY_CONTAINERS = ("kokoro-gpu", "kokoro-cpu")  # Kokoro-FastAPI images from before v2


# ----------------------------------------------------------------- output

def _color(code):
    use = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    if use and WINDOWS:
        os.system("")  # turns on ANSI colours in Windows terminals
    return (lambda s: f"\033[{code}m{s}\033[0m") if use else (lambda s: s)


GREEN, RED, YELLOW, CYAN, DIM = (_color(c) for c in ("32", "31", "33", "36", "2"))


def ok(msg):
    print(f"{GREEN('✔')} {msg}")


def info(msg):
    print(f"{CYAN('▸')} {msg}")


def warn(msg):
    print(f"{YELLOW('!')} {msg}")


def fail(msg):
    print(f"{RED('✘')} {msg}")


class CliError(Exception):
    """Stops the command with a message and exit code 1."""


# --------------------------------------------------------------- settings

def read_env_file(path: Path = SERVER_DIR / ".env") -> dict:
    """server/.env as a dict (KEY=VALUE lines; # comments; optional quotes)."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def setting(args, attr, env_key, default=None):
    value = getattr(args, attr, None)
    if value not in (None, ""):
        return value
    return os.environ.get(env_key) or args.env.get(env_key) or default


def is_loopback(host: str) -> bool:
    import ipaddress

    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# ---------------------------------------------------------------- machine

def env_python(engine: str) -> Path:
    d = ENV_DIRS[engine]
    return d / "Scripts" / "python.exe" if WINDOWS else d / "bin" / "python"


def installed(engine: str) -> bool:
    if not env_python(engine).exists():
        return False
    if engine == "lite":
        return bool(models.precisions_present())
    return True  # the gpu engine downloads its model on first start if needed


def nvidia_gpus() -> list[dict]:
    """NVIDIA GPUs from nvidia-smi (empty if none, or no driver)."""
    if not shutil.which("nvidia-smi"):
        return []
    fields = "name,memory.total,memory.used,driver_version,compute_cap"
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 5:
            gpus.append(dict(zip(["name", "mem_total", "mem_used", "driver", "compute_cap"], parts)))
    return gpus


GPU_PROBE = """
import sys, onnxruntime as ort
ort.preload_dlls()
if len(sys.argv) < 2:
    print("no-model"); raise SystemExit
opts = ort.SessionOptions(); opts.log_severity_level = 4
s = ort.InferenceSession(sys.argv[1], opts, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
print(s.get_providers()[0])
"""


def gpu_probe() -> str | None:
    """Which provider ONNX Runtime really uses in the gpu env (loads the model once, ~3 s)."""
    model = models.model_dir() / models.MANIFEST["precisions"]["fp32"]
    cmd = [str(env_python("gpu")), "-c", GPU_PROBE] + ([str(model)] if "fp32" in models.precisions_present() else [])
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.stdout.split()
    return lines[-1] if out.returncode == 0 and lines else None


def best_engine() -> str:
    """The engine this machine runs best: gpu with an NVIDIA GPU, else lite."""
    return "gpu" if nvidia_gpus() else "lite"


def setup_engine(requested: str) -> str:
    """Which engine setup installs. auto may detect a GPU, but the ~2.5 GB
    CUDA download is opt-in (prompt defaults to N → lite). Explicit --engine
    skips the question. Non-interactive (no TTY) also installs lite."""
    if requested != "auto":
        return requested
    if best_engine() != "gpu":
        return "lite"
    gpus = nvidia_gpus()
    name = gpus[0]["name"] if gpus else "an NVIDIA GPU"
    if not sys.stdin.isatty():
        info(f"Found {name}, but no terminal to ask — installing lite. "
             "Pass --engine gpu for the ~2.5 GB CUDA install.")
        return "lite"
    if confirm(f"Found {name}. Install the gpu engine (~2.5 GB of CUDA libraries)?"):
        return "gpu"
    info("Installing lite instead. Pass --engine gpu later if you want CUDA.")
    return "lite"


def total_ram_gb() -> float | None:
    try:
        if Path("/proc/meminfo").exists():
            kb = int(Path("/proc/meminfo").read_text().split("MemTotal:")[1].split()[0])
            return kb / 1024 / 1024
        if platform.system() == "Darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 1024**3
        if WINDOWS:
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MemoryStatus()
            m.dwLength = ctypes.sizeof(m)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 1024**3
    except Exception:  # best effort: only used for advice
        return None
    return None


# ---------------------------------------------------------------- network

def health(port: int, host: str = "127.0.0.1", timeout: float = 2) -> dict | None:
    host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=timeout) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


# -------------------------------------------------------------- processes

def process_alive(pid: int) -> bool:
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def process_cmdline(pid: int) -> str:
    proc = Path(f"/proc/{pid}/cmdline")
    if proc.exists():
        return proc.read_bytes().replace(b"\0", b" ").decode(errors="replace")
    if not WINDOWS:
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "kokoro_reader"  # Windows: trust the state file


def process_rss_mb(pid: int) -> int | None:
    status = Path(f"/proc/{pid}/status")
    try:
        if status.exists():
            return int(status.read_text().split("VmRSS:")[1].split()[0]) // 1024
        if not WINDOWS:
            return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout) // 1024
    except (ValueError, IndexError):
        pass
    return None


def read_state() -> dict | None:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return None


def our_process(state: dict | None) -> bool:
    """The state file's process is alive AND is still our server (PIDs get reused)."""
    if not state or "pid" not in state:
        return False
    return process_alive(state["pid"]) and "kokoro_reader" in process_cmdline(state["pid"])


def terminate(pid: int, name: str, grace: float = 15):
    """Polite stop for the server and everything it started, forced after `grace` s."""
    info(f"Stopping {name} (pid {pid})")
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(pid, signal.SIGTERM)  # the server leads its own process group
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if not process_alive(pid):
            return
        time.sleep(0.3)
    warn("Still running, forcing it")
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def running_containers() -> list[str]:
    if not shutil.which("docker"):
        return []
    out = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout
    return [n for n in out.split() if n in CONTAINERS or n in LEGACY_CONTAINERS]


def compose(*args: str, env: dict | None = None) -> int:
    cmd = ["docker", "compose", "-f", str(COMPOSE_FILE), "--profile", "lite", "--profile", "gpu", *args]
    return subprocess.run(cmd, env=env).returncode


# ------------------------------------------------------------------ setup

def run_uv_sync(engine: str, attempts: int = 3):
    uv = shutil.which("uv")
    if not uv:
        raise CliError("uv is needed to install the server. Install it (no sudo): "
                       "https://docs.astral.sh/uv/getting-started/installation/")
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(ENV_DIRS[engine]), UV_HTTP_TIMEOUT="180")
    cmd = [uv, "sync", "--frozen", "--no-dev", "--extra", engine, "--python", "3.12"]
    for attempt in range(1, attempts + 1):
        if subprocess.run(cmd, cwd=SERVER_DIR, env=env).returncode == 0:
            return
        if attempt < attempts:
            # Big downloads (CUDA) break on flaky networks; finished files are cached.
            warn(f"Install failed (attempt {attempt} of {attempts}), retrying with one download at a time")
            env["UV_CONCURRENT_DOWNLOADS"] = "1"
    raise CliError(f"Could not install the {engine} engine. Check your internet connection and run setup again.")


def cmd_setup(args):
    engine = setup_engine(args.engine)
    picked = args.engine == "auto"
    info(f"Installing the {engine} engine" + (" (picked for this machine)" if picked else ""))
    if engine == "gpu":
        info("Downloads ONNX Runtime + NVIDIA CUDA libraries (~2.5 GB, no PyTorch). Nothing is installed system-wide.")
    else:
        info("Small CPU install (~400 MB with the fp16 model). Nothing is installed system-wide.")
    run_uv_sync(engine)
    precision = engine_precision(args, engine)
    try:
        folder = models.ensure(precision, report=print)
    except models.ModelError as err:
        raise CliError(str(err)) from err
    ok(f"Model files ready in {folder}")
    ok(f"{engine} engine ready. Start it: kokoro-reader start --engine {engine}")


# ------------------------------------------------------------------ start

def pick_engine(requested: str) -> str:
    if requested != "auto":
        return requested
    preferred = best_engine()
    for engine in (preferred, "lite", "gpu"):
        if installed(engine):
            if engine != preferred:
                info(f"Using {engine}: the {preferred} engine isn't installed (kokoro-reader setup --engine {preferred})")
            return engine
    raise CliError("No engine installed yet. Run: kokoro-reader setup   (picks the best engine for this machine)")


def engine_precision(args, engine: str) -> str:
    """lite: --precision, KOKORO_LITE_PRECISION, else one already downloaded (fp16 first). gpu: fp32."""
    if getattr(args, "precision", None):
        return args.precision
    if engine == "gpu":
        return models.DEFAULT_PRECISION["gpu"]
    wanted = setting(args, "precision", "KOKORO_LITE_PRECISION")
    if wanted:
        return wanted
    present = models.precisions_present()  # fp16 first
    return present[0] if present else "fp16"


def wait_until_healthy(port: int, proc: subprocess.Popen | None, seconds: float) -> dict | None:
    """Wait for /health. Returns None early if the server process exits."""
    deadline = time.monotonic() + seconds
    shown = time.monotonic()
    while time.monotonic() < deadline:
        h = health(port)
        if h:
            return h
        if proc and proc.poll() is not None:  # poll() also reaps it (no zombie)
            return None
        if time.monotonic() - shown > 15:
            info("still starting… (the first start downloads the model)")
            shown = time.monotonic()
        time.sleep(0.5)
    return None


def tail(path: Path, lines: int = 20) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def cmd_start(args):
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    host = setting(args, "host", "KOKORO_HOST", "127.0.0.1")
    api_key = setting(args, "api_key", "KOKORO_API_KEY", "")
    if not is_loopback(host) and not api_key:
        raise CliError(f"Listening on {host} lets other computers in: it needs an API key. "
                       "Add --api-key <long-random-text> (or KOKORO_API_KEY in server/.env).")

    h = health(port)
    if h:
        warn(f"A Kokoro server is already running on port {port}")
        return cmd_status(args)
    if port_in_use(port):
        raise CliError(f"Port {port} is used by another program. Pick another with --port, or stop it.")

    requested = setting(args, "engine", "KOKORO_ENGINE", "auto")
    if args.docker:  # images bring their own environment: choose by hardware only
        return start_docker(best_engine() if requested == "auto" else requested, port, host, api_key)
    engine = pick_engine(requested)
    if not installed(engine):
        raise CliError(f"The {engine} engine isn't installed. Run: kokoro-reader setup --engine {engine}")

    cmd = [str(env_python(engine)), "-m", "kokoro_reader", "--engine", engine, "--host", host, "--port", str(port)]
    cmd += ["--precision", engine_precision(args, engine)]
    # The key goes through the environment, not the command line (other users can see command lines).
    # Later wins: process env < server/.env < what we decided above.
    env = {**os.environ, **args.env, "KOKORO_API_KEY": api_key, "KOKORO_RUN_MODE": "source", "PYTHONUNBUFFERED": "1"}

    if args.foreground:
        info(f"Running the {engine} engine on http://{host}:{port} (Ctrl+C to stop)")
        return subprocess.run(cmd, env=env).returncode

    RUN_DIR.mkdir(exist_ok=True)
    log = LOG_FILE.open("w", encoding="utf-8")
    if WINDOWS:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=flags)
    else:
        # Own process group (session): `stop` can end the server and anything it started at once.
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    STATE_FILE.write_text(json.dumps({"pid": proc.pid, "engine": engine, "port": port, "host": host,
                                      "started": time.time()}))
    info(f"Starting the {engine} engine (log: {LOG_FILE})")
    h = wait_until_healthy(port, proc, 900)
    if not h:
        print(DIM(tail(LOG_FILE)))
        if proc.poll() is None:
            terminate(proc.pid, "the server")
        STATE_FILE.unlink(missing_ok=True)
        raise CliError("The server did not start. The log above says why; `kokoro-reader doctor` checks your setup.")
    ok(f"Kokoro is up: http://{host}:{port}  ({describe(h)})")
    return 0


def start_docker(engine: str, port: int, host: str, api_key: str):
    if not shutil.which("docker"):
        raise CliError("Docker isn't installed. Use `kokoro-reader start` without --docker, or install Docker.")
    if engine == "gpu" and not nvidia_gpus():
        raise CliError("The gpu image needs an NVIDIA GPU. Use --engine lite.")
    info(f"Starting the {engine} engine in Docker (first time: builds the image"
         + (", ~5 GB" if engine == "gpu" else ", ~540 MB") + ")")
    env = {**os.environ, **read_env_file(), "KOKORO_PORT": str(port), "KOKORO_API_KEY": api_key,
           "KOKORO_BIND": "127.0.0.1" if is_loopback(host) else host}
    if compose("up", "-d", "--build", engine, env=env) != 0:
        raise CliError("docker compose failed (see above). `kokoro-reader doctor` checks Docker and the GPU.")
    RUN_DIR.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps({"docker": engine, "engine": engine, "port": port, "host": host,
                                      "started": time.time()}))
    h = wait_until_healthy(port, None, 900)
    if not h:
        raise CliError("The Docker server did not become healthy. See: kokoro-reader logs")
    ok(f"Kokoro is up: http://{'127.0.0.1' if is_loopback(host) else host}:{port}  ({describe(h, docker=True)})")
    return 0


def describe(h: dict, docker: bool = False) -> str:
    if "engine" not in h:
        return "Kokoro-FastAPI" + (" in Docker" if docker else "")
    return f"{h['engine']} engine on {h['device']}, {h['model_precision']}"


# ------------------------------------------------------------- stop/status

def cmd_stop(args):
    stopped = False
    state = read_state()
    if state and "docker" in state:
        info("Removing the Docker container")
        compose("down")  # removes it, so restart: unless-stopped can't revive it at boot
        stopped = True
    elif our_process(state):
        terminate(state["pid"], f"{state.get('engine', '')} server")
        stopped = True
    STATE_FILE.unlink(missing_ok=True)

    # Containers started another way (e.g. older kokoro.sh): `down` removes them,
    # so restart: unless-stopped can't bring them back at boot.
    for name in running_containers():
        info(f"Removing Docker container {name}")
        if name in CONTAINERS:
            compose("down")
        else:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        stopped = True

    if not stopped:
        info("Nothing was running")
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    time.sleep(0.5)
    if port_in_use(port):
        warn(f"Port {port} is still in use by another program (an old `./server/kokoro.sh start venv`? stop it with kokoro.sh stop)")
    else:
        ok(f"Port {port} is free")
    gpus = nvidia_gpus()
    if gpus:
        ok(f"GPU memory now: {gpus[0]['mem_used']} / {gpus[0]['mem_total']} MiB")
    return 0


def cmd_status(args):
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    state = read_state()
    h = health(port)
    if state and "docker" in state and running_containers():
        ok(f"Docker: {', '.join(running_containers())}")
    elif our_process(state):
        rss = process_rss_mb(state["pid"])
        up = int(time.time() - state.get("started", time.time()))
        ok(f"{state['engine']} server running (pid {state['pid']}, up {up // 60} min"
           + (f", RAM {rss} MB)" if rss else ")"))
    elif h:
        ok("A Kokoro server is running (not started by kokoro-reader)")
    else:
        info("No Kokoro server running. Start one: kokoro-reader start")
        return 3
    if h:
        ok(f"Health: http://127.0.0.1:{port}/health OK  ({describe(h)}"
           + (f", model {'loaded' if h.get('model_loaded') else 'unloaded (idle)'})" if "engine" in h else ")"))
    else:
        warn("Health: not answering yet")
    gpus = nvidia_gpus()
    if gpus:
        info(f"GPU memory: {gpus[0]['mem_used']} / {gpus[0]['mem_total']} MiB")
    return 0


def cmd_logs(args):
    state = read_state() or {}
    if "docker" in state or (not LOG_FILE.exists() and running_containers()):
        names = running_containers()
        if not names:
            raise CliError("No Docker server running.")
        return subprocess.run(["docker", "logs", "--tail", "50"] + (["-f"] if args.follow else []) + [names[0]],
                              stderr=subprocess.STDOUT).returncode  # the server logs to stderr; keep it pipeable
    if not LOG_FILE.exists():
        raise CliError("No log yet. Start the server: kokoro-reader start")
    print(tail(LOG_FILE, 50))
    if args.follow:
        with LOG_FILE.open(encoding="utf-8", errors="replace") as f:
            f.seek(0, os.SEEK_END)
            try:
                while True:
                    line = f.readline()
                    if line:
                        print(line, end="")
                    else:
                        time.sleep(0.3)
            except KeyboardInterrupt:
                pass
    return 0


# ----------------------------------------------------------------- doctor

def cmd_doctor(args):
    """Check everything the server needs; say exactly how to fix each problem."""
    problems = 0

    def check(good, label, fix=None):
        nonlocal problems
        if good is None:
            info(label)
        elif good:
            ok(label)
        else:
            fail(label + (f"\n    → {fix}" if fix else ""))
            problems += 1

    print(f"kokoro-reader {__version__}\n")
    print("Machine")
    ram = total_ram_gb()
    check(None, f"{platform.system()} {platform.release()} ({platform.machine()}), "
                f"{os.cpu_count()} CPU threads" + (f", {ram:.0f} GB RAM" if ram else ""))
    check(sys.version_info >= (3, 9), f"Python {platform.python_version()} (for this tool)", "Install Python 3.9 or newer")
    uv = shutil.which("uv")
    uv_version = subprocess.run([uv, "--version"], capture_output=True, text=True).stdout.strip() if uv else ""
    check(bool(uv), f"uv: {uv_version or 'not found'} (installs the engines)",
          "Install uv (no sudo): https://docs.astral.sh/uv/getting-started/installation/")
    free_gb = shutil.disk_usage(SERVER_DIR).free / 1e9
    check(free_gb > 3, f"Free disk: {free_gb:.0f} GB", "The gpu engine needs ~3 GB, lite ~0.5 GB")

    print("\nGPU")
    gpus = nvidia_gpus()
    if gpus:
        g = gpus[0]
        check(True, f"{g['name'] if g['name'].startswith('NVIDIA') else 'NVIDIA ' + g['name']}, {int(g['mem_total']) / 1024:.0f} GB, driver {g['driver']}, "
                    f"compute {g['compute_cap']}")
        if g["compute_cap"].startswith("6."):
            info("Pascal GPU: the gpu engine uses the fp32 model (Pascal is slow at fp16)")
    else:
        check(None, "No NVIDIA GPU found: the lite engine (CPU) is the one for this machine")

    print("\nEngines")
    best = best_engine()
    for engine in ("lite", "gpu"):
        tag = " ← best for this machine" if engine == best else ""
        if not env_python(engine).exists():
            check(None, f"{engine}: not installed{tag}  (kokoro-reader setup --engine {engine})")
            continue
        if engine == "lite":
            found = models.precisions_present()
            check(bool(found), f"lite: installed, models: {', '.join(found) or 'none'}{tag}",
                  "Download them: kokoro-reader setup --engine lite")
            for p in found:
                bad = models.verify(p)
                check(not bad, f"  {p} model files: checksums " + ("OK" if not bad else "WRONG: " + ", ".join(bad)),
                      "Delete them (kokoro-reader cache clear) and run setup again")
        else:
            used = gpu_probe()
            if used is None:
                check(False, "gpu: installed but ONNX Runtime doesn't load", "Reinstall: kokoro-reader setup --engine gpu")
            elif used == "no-model":
                check(None, f"gpu: installed{tag}; the fp32 model downloads on first start")
            else:
                check(used == "CUDAExecutionProvider" or not gpus, f"gpu: installed, ONNX Runtime runs on {used}{tag}",
                      "CUDA isn't usable: update the NVIDIA driver (535 or newer), then run setup again")
                bad = models.verify("fp32")
                check(not bad, "  fp32 model files: checksums " + ("OK" if not bad else "WRONG: " + ", ".join(bad)),
                      "Delete them (kokoro-reader cache clear) and run setup again")

    print(f"\nModel files: {models.data_dir() / 'models'}")
    print("\nDocker (optional)")
    if not shutil.which("docker"):
        check(None, "Docker not installed (only needed for --docker)")
    else:
        d = subprocess.run(["docker", "info", "--format", "{{json .Runtimes}}"], capture_output=True, text=True)
        if d.returncode != 0:
            check(False, "Docker installed but not reachable",
                  "Start Docker, and on Linux add yourself to the docker group")
        else:
            check(True, "Docker running")
            if gpus:
                check("nvidia" in d.stdout, "NVIDIA Container Toolkit (GPU in Docker)",
                      "Install it: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/")

    print("\nServer")
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    h = health(port)
    if h:
        check(True, f"Running on port {port} ({describe(h)})")
    elif port_in_use(port):
        check(False, f"Port {port} is used by another program", "Stop it, or use --port 8881")
    else:
        check(None, f"Not running (port {port} is free)")

    print()
    if problems:
        fail(f"{problems} problem(s) found, see → above")
        return 1
    ok("All good")
    return 0


# --------------------------------------------------------- voices/benchmark

def cmd_voices(args):
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    key = setting(args, "api_key", "KOKORO_API_KEY", "")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/voices",
                                 headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            voices = json.loads(r.read())["voices"]
    except (OSError, ValueError):
        from .voices import VOICES

        warn("Server not running: showing the built-in list")
        voices = VOICES
    from .voices import LANGUAGES

    groups: dict[str, list[str]] = {}
    for v in voices:
        vid = v["id"] if isinstance(v, dict) else v
        groups.setdefault(LANGUAGES.get(vid[:1], ("Other", ""))[0], []).append(vid)
    for language, ids in groups.items():
        print(f"{language} ({len(ids)}): {', '.join(ids)}")
    print(DIM("\nSecond letter: f = female, m = male. Best quality: af_heart, af_bella, bm_george."))
    return 0


def cmd_benchmark(args):
    port = int(setting(args, "port", "KOKORO_PORT", 8880))
    h = health(port)
    if not h:
        raise CliError("No server running. Start one first: kokoro-reader start")
    label = args.label or describe(h)
    cmd = [sys.executable, str(SERVER_DIR / "scripts" / "benchmark.py"),
           "--url", f"http://127.0.0.1:{port}", "--runs", str(args.runs), "--label", label]
    env = {**os.environ, "KOKORO_API_KEY": setting(args, "api_key", "KOKORO_API_KEY", "")}
    return subprocess.run(cmd, env=env).returncode


# ------------------------------------------------------------------ cache

def cmd_cache(args):
    size = models.disk_usage()
    if args.action == "clear":
        if not size:
            info("Nothing to delete.")
            return 0
        if not args.yes and not confirm(f"Delete {size / 1e6:.0f} MB of model files? They download again when needed."):
            info("Kept them.")
            return 0
        ok(f"Deleted the model files ({models.clear() / 1e6:.0f} MB)")
        return 0
    present = models.precisions_present()
    print(f"Model files: {models.model_dir()}")
    print(f"  {size / 1e6:.0f} MB" + (f" ({', '.join(present)})" if present else ""))
    print(DIM("Change the folder with KOKORO_DATA_DIR. Free the space: kokoro-reader cache clear"))
    return 0


def confirm(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def folder_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def cmd_uninstall(args):
    """Remove everything kokoro-reader added to this computer (not the repo itself)."""
    if health(int(setting(args, "port", "KOKORO_PORT", 8880))) or read_state():
        cmd_stop(args)
    targets = [(models.data_dir(), "model files"), (ENV_DIRS["lite"].parent, "lite engine"),
               (ENV_DIRS["gpu"].parent, "gpu engine"), (RUN_DIR, "logs and state")]
    targets = [(p, label, folder_size(p)) for p, label in targets if p.exists()]
    docker = []
    if shutil.which("docker"):
        images = subprocess.run(["docker", "images", "-q", "kokoro-reader"], capture_output=True, text=True).stdout.split()
        volume = subprocess.run(["docker", "volume", "ls", "-q", "--filter", "name=kokoro-reader_kokoro-data"],
                                capture_output=True, text=True).stdout.split()
        docker = [("image", i) for i in images] + [("volume", v) for v in volume]
    if not targets and not docker:
        ok("Nothing to remove.")
        return 0
    print("This removes:")
    for path, label, size in targets:
        print(f"  {label:16} {size / 1e6:8.0f} MB  {path}")
    for kind, name in docker:
        print(f"  Docker {kind:9} {name}")
    print(DIM("Not removed: this folder (the code), the Chrome extension, uv itself."))
    if not args.yes and not confirm("Remove all of it?"):
        info("Nothing removed.")
        return 0
    freed = 0
    for path, label, size in targets:
        shutil.rmtree(path, ignore_errors=True)
        freed += size
        ok(f"Removed {label}")
    for kind, name in docker:
        subprocess.run(["docker", "rmi" if kind == "image" else "volume", *(["rm"] if kind == "volume" else []), name],
                       capture_output=True)
        ok(f"Removed Docker {kind} {name}")
    ok(f"Freed {freed / 1e9:.1f} GB" + (" plus the Docker items" if docker else "")
       + ". Optional: `uv cache clean` frees uv's download cache.")
    return 0


# ------------------------------------------------------------------- main

def build_parser():
    p = argparse.ArgumentParser(prog="kokoro-reader", description="Local Kokoro text-to-speech server for Read Me, Kokoro.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", metavar="command")

    def add(name, func, help_text):
        sp = sub.add_parser(name, help=help_text, description=help_text)
        sp.set_defaults(func=func)
        sp.add_argument("--port", type=int, help="default 8880 (KOKORO_PORT)")
        return sp

    s = add("setup", cmd_setup, "install an engine (one time)")
    s.add_argument("--engine", choices=["auto", "gpu", "lite"], default="auto",
                   help="auto asks before the ~2.5 GB GPU install (default answer: lite)")
    s.add_argument("--precision", choices=PRECISIONS, help="model: lite fp16 (default), int8 (smallest), fp32; gpu fp32")

    s = add("start", cmd_start, "start the server in the background")
    s.add_argument("--engine", choices=["auto", "gpu", "lite"], help="default auto: gpu if this machine has one and it's installed")
    s.add_argument("--docker", action="store_true", help="run in Docker instead")
    s.add_argument("--host", help="default 127.0.0.1 (this computer only); anything else needs --api-key")
    s.add_argument("--api-key", help="require this key from clients (KOKORO_API_KEY)")
    s.add_argument("--precision", choices=PRECISIONS, help="model file (lite default fp16, gpu fp32)")
    s.add_argument("--foreground", action="store_true", help="run in this terminal (Ctrl+C stops it)")

    add("stop", cmd_stop, "stop the server and free its memory and port")
    add("status", cmd_status, "is it running, which engine, how much memory")
    s = add("logs", cmd_logs, "show the server log")
    s.add_argument("-f", "--follow", action="store_true", help="keep printing new lines")
    add("doctor", cmd_doctor, "check this machine and say how to fix problems")
    s = add("voices", cmd_voices, "list the voices")
    s.add_argument("--api-key")
    s = add("cache", cmd_cache, "show or delete the downloaded model files")
    s.add_argument("action", nargs="?", choices=["show", "clear"], default="show")
    s.add_argument("-y", "--yes", action="store_true", help="don't ask before deleting")
    s = add("uninstall", cmd_uninstall, "remove models, engines and Docker images to free all the space")
    s.add_argument("-y", "--yes", action="store_true", help="don't ask first")
    s = add("benchmark", cmd_benchmark, "measure the running server's speed")
    s.add_argument("--runs", type=int, default=3)
    s.add_argument("--label")
    s.add_argument("--api-key")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    args.env = read_env_file()
    try:
        return args.func(args) or 0
    except CliError as err:
        fail(str(err))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
