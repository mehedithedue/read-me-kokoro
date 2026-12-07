"""Run the server:  python -m kokoro_reader --engine lite|gpu [--port 8880] [--host 127.0.0.1]

Settings come from flags, then environment variables (server/.env is read
by kokoro.sh), then defaults. The full `kokoro-reader` CLI (start/stop/
status/doctor...) is built on top of this in a later step.
"""

import argparse
import ipaddress
import logging
import os
import sys

from . import __version__


def env(name, default=""):
    return os.environ.get(name, default)


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="kokoro_reader", description="Kokoro Reader TTS server")
    p.add_argument("--engine", choices=["gpu", "lite"], default=env("KOKORO_ENGINE", "lite"))
    p.add_argument("--host", default=env("KOKORO_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(env("KOKORO_PORT", "8880")))
    p.add_argument("--api-key", default=env("KOKORO_API_KEY"), help="required when --host is not 127.0.0.1")
    p.add_argument("--device", default=env("KOKORO_DEVICE", "auto"), help="gpu engine: auto|cuda|mps|cpu")
    p.add_argument("--threads", type=int, default=int(env("KOKORO_THREADS", "0") or 0), help="lite engine: CPU threads")
    p.add_argument("--precision", default=env("KOKORO_LITE_PRECISION", "fp16"), choices=["int8", "fp16", "fp32"],
                   help="lite engine: model file to load")
    p.add_argument("--models-dir", default=env("KOKORO_LITE_MODELS") or None,
                   help="lite engine: use model files from this folder (default: the per-user data folder)")
    p.add_argument("--run-mode", default=env("KOKORO_RUN_MODE", "source"), choices=["source", "docker", "app"])
    p.add_argument("--unload-after", type=float, default=float(env("MODEL_AUTO_UNLOAD_TIMEOUT_SECONDS", "300")))
    p.add_argument("--default-voice", default=env("DEFAULT_VOICE", "af_heart"))
    p.add_argument("--log-level", default=env("API_LOG_LEVEL", "INFO").lower())
    p.add_argument("--version", action="version", version=__version__)
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    # PyTorch keeps compiled CUDA kernels there but won't create the parent folders.
    if os.environ.get("XDG_CACHE_HOME"):
        os.makedirs(os.path.join(os.environ["XDG_CACHE_HOME"], "torch", "kernels"), exist_ok=True)
    # Decision: anything wider than this machine needs an explicit host AND a key.
    # Exception: inside a container the server must listen on 0.0.0.0 to be
    # reachable at all; there, *publishing* the port decides who can connect
    # (our compose file publishes it on 127.0.0.1 only).
    if not is_loopback(args.host) and not args.api_key:
        if args.run_mode != "docker":
            sys.exit(f"Refusing to listen on {args.host} without an API key. "
                     "Set --api-key (or KOKORO_API_KEY), or keep the default host 127.0.0.1.")
        print("WARNING: no API key. Publish the port on 127.0.0.1 only "
              "(-p 127.0.0.1:8880:8880), or set KOKORO_API_KEY.", file=sys.stderr, flush=True)

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    import uvicorn

    from .app import Settings, create_app
    from .engines import create_engine

    engine = create_engine(args.engine, models_dir=args.models_dir, threads=args.threads,
                           device=args.device, precision=args.precision)
    settings = Settings(api_key=args.api_key, run_mode=args.run_mode,
                        default_voice=args.default_voice, unload_after=args.unload_after)
    app = create_app(engine, settings)
    # timeout_graceful_shutdown: on stop, give open streams 3 s, then close them,
    # so a listener paused mid-article can never keep the server (and its VRAM) alive.
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level,
                access_log=False, timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
