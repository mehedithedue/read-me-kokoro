#!/usr/bin/env bash
# kokoro.sh — kept for backward compatibility. It's now a thin wrapper around
# the cross-platform `kokoro-reader` command (repo root), which runs the
# gpu and lite engines. Prefer that command:  ./kokoro-reader --help
#
#   ./server/kokoro.sh setup-lite [fp16|int8|fp32]    = kokoro-reader setup --engine lite
#   ./server/kokoro.sh setup-gpu                      = kokoro-reader setup --engine gpu
#   ./server/kokoro.sh start [auto|lite|gpu]          = kokoro-reader start --engine ...
#   ./server/kokoro.sh start docker [--cpu]           = kokoro-reader start --docker
#   ./server/kokoro.sh stop | status | logs | doctor  = kokoro-reader ...
#
# Legacy (deprecated, Linux only): Kokoro-FastAPI in a virtualenv.
#   ./server/kokoro.sh setup-venv [--cpu]   then   ./server/kokoro.sh start venv [--cpu]

set -euo pipefail

SERVER_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CLI="$SERVER_DIR/../kokoro-reader"

# Optional user settings (KOKORO_PORT, KOKORO_MODE, ...).
# set -a exports them so the legacy venv server process sees them too.
if [[ -f "$SERVER_DIR/.env" ]]; then
  set -a; source "$SERVER_DIR/.env"; set +a
fi

PORT=${KOKORO_PORT:-8880}
HEALTH_URL="http://127.0.0.1:$PORT/health"

# Legacy venv mode: upstream source is cloned here (git-ignored), pinned to
# the same release as its Docker image.
UPSTREAM_REPO="https://github.com/remsky/Kokoro-FastAPI.git"
UPSTREAM_VERSION=${KOKORO_VERSION:-v0.10.0}
SRC_DIR="$SERVER_DIR/.kokoro-fastapi"
RUN_DIR="$SERVER_DIR/.run"
PID_FILE="$RUN_DIR/kokoro-venv.pid"
LOG_FILE="$RUN_DIR/kokoro-venv.log"
LITE_PID_FILE="$RUN_DIR/kokoro-lite.pid"  # from kokoro.sh before v2; stop still cleans it up
EXTRA_FILE="$SRC_DIR/.installed-extra"   # remembers gpu vs cpu install

info() { printf '\033[36m▸\033[0m %s\n' "$*"; }
ok()   { printf '\033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\033[31m✘\033[0m %s\n' "$*" >&2; exit 1; }

port_in_use() { ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q .; }
is_healthy()  { curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; }

gpu_mem() {
  command -v nvidia-smi >/dev/null 2>&1 &&
    nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader 2>/dev/null ||
    echo "n/a"
}

# espeak-ng turns text into phonemes for Kokoro. The Docker image bundles it;
# venv mode needs it installed on the host.
espeak_data_dir() {
  local d
  for d in /usr/lib/x86_64-linux-gnu/espeak-ng-data /usr/lib/aarch64-linux-gnu/espeak-ng-data /usr/share/espeak-ng-data; do
    [[ -d "$d" ]] && { echo "$d"; return 0; }
  done
  return 1
}

pid_from() { # $1 = pid file
  [[ -f "$1" ]] || return 1
  local pid; pid=$(<"$1")
  kill -0 "$pid" 2>/dev/null && echo "$pid"
}
venv_pid() { pid_from "$PID_FILE"; }

# SIGTERM to a whole process group, SIGKILL if it hasn't exited within 15s.
kill_group() { # $1 = pid (group leader), $2 = name
  local pid=$1
  info "Stopping $2 (process group $pid)"
  kill -TERM -- "-$pid" 2>/dev/null || true
  for _ in {1..15}; do kill -0 "$pid" 2>/dev/null || return 0; sleep 1; done
  warn "Still running, forcing"
  kill -KILL -- "-$pid" 2>/dev/null || true
}

wait_healthy() {
  local seconds=$1 i
  for ((i = 0; i < seconds; i++)); do
    is_healthy && return 0
    sleep 1
  done
  return 1
}

# ------------------------------------------------------------ legacy: venv
cmd_setup_venv() {
  local extra=gpu
  [[ "${1:-}" == "--cpu" ]] && extra=cpu

  command -v git >/dev/null || die "git is required"
  command -v uv  >/dev/null || die "uv is required: curl -LsSf https://astral.sh/uv/install.sh | sh"

  if [[ -d "$SRC_DIR/.git" ]]; then
    info "Using existing source in $SRC_DIR"
    git -C "$SRC_DIR" fetch -q --depth 1 origin tag "$UPSTREAM_VERSION"
    git -C "$SRC_DIR" -c advice.detachedHead=false checkout -q "$UPSTREAM_VERSION"
  else
    info "Cloning Kokoro-FastAPI $UPSTREAM_VERSION"
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$UPSTREAM_VERSION" "$UPSTREAM_REPO" "$SRC_DIR"
  fi

  # --frozen installs exactly the versions in upstream's uv.lock — the same
  # ones the Docker image uses (torch 2.8.0+cu126 for gpu, which still
  # ships Pascal sm_61 kernels).
  info "Installing Python packages (extra: $extra) — several GB on first run"
  # The CUDA wheels are huge; a flaky connection can reset mid-download.
  # uv caches finished files, so each retry resumes instead of restarting.
  local attempt
  for attempt in 1 2 3 4 5; do
    (cd "$SRC_DIR" && UV_HTTP_TIMEOUT=120 uv sync --frozen --extra "$extra" --no-install-project --python 3.12) && break
    [[ $attempt == 5 ]] && die "Package install failed 5 times — check your connection and re-run"
    warn "Install attempt $attempt failed — retrying in 5s"
    sleep 5
  done

  info "Downloading Kokoro model weights"
  (cd "$SRC_DIR" && .venv/bin/python docker/scripts/download_model.py --output api/src/models/v1_0)

  echo "$extra" > "$EXTRA_FILE"
  ok "venv ready ($extra)"
  espeak_data_dir >/dev/null || warn "espeak-ng is missing — install it: sudo apt install -y espeak-ng"
}

start_venv() {
  local device=$1 espeak_dir
  [[ -x "$SRC_DIR/.venv/bin/python" ]] || die "venv not installed. Run: $0 setup-venv"
  [[ $device == gpu && "$(cat "$EXTRA_FILE" 2>/dev/null)" == cpu ]] &&
    die "venv was installed for CPU. Use --cpu, or re-run: $0 setup-venv"
  espeak_dir=$(espeak_data_dir) || die "espeak-ng is missing. Install it: sudo apt install -y espeak-ng"

  mkdir -p "$RUN_DIR"
  info "Starting venv server ($device), log: $LOG_FILE"

  # setsid gives the server its own process group, so `stop` can kill the
  # server *and* every child it spawned with one signal — nothing is left
  # holding the GPU or the port. Bound to 127.0.0.1 for the same reason as
  # the Docker setup: no auth by default.
  (
    cd "$SRC_DIR"
    export USE_GPU=$([[ $device == gpu ]] && echo true || echo false)
    export PYTHONPATH="$SRC_DIR:$SRC_DIR/api"
    export MODEL_DIR=src/models VOICES_DIR=src/voices/v1_0 WEB_PLAYER_PATH="$SRC_DIR/web"
    export ESPEAK_DATA_PATH="$espeak_dir" PHONEMIZER_ESPEAK_DATA="$espeak_dir"
    export API_LOG_LEVEL=${API_LOG_LEVEL:-INFO} PYTHONUNBUFFERED=1
    exec setsid .venv/bin/python -m uvicorn api.src.main:app --host 127.0.0.1 --port "$PORT"
  ) >"$LOG_FILE" 2>&1 </dev/null &
  echo $! > "$PID_FILE"
}


cmd_start() {
  # Default from server/.env: KOKORO_MODE=auto|lite|gpu|docker|venv
  local mode=${KOKORO_MODE:-auto} device=gpu arg
  for arg in "$@"; do
    case "$arg" in
      auto|lite|gpu|docker|venv) mode=$arg ;;
      --lite) mode=lite ;;
      --cpu)  device=cpu ;;
      *)      die "unknown option: $arg" ;;
    esac
  done
  case $mode in
    docker)
      local engine=gpu; [[ $device == cpu ]] && engine=lite
      exec "$CLI" start --docker --engine "$engine" ;;
    venv) start_venv_mode "$device" ;;
    *)    exec "$CLI" start --engine "$mode" ;;
  esac
}

start_venv_mode() {
  warn "venv mode (Kokoro-FastAPI) is deprecated: the gpu engine replaces it (./kokoro-reader setup --engine gpu)"
  if is_healthy; then warn "A Kokoro server is already running on port $PORT"; return 0; fi
  port_in_use && die "Port $PORT is busy (another program?). Run: $0 stop"
  start_venv "$1"
  info "Waiting for $HEALTH_URL ..."
  if wait_healthy 180; then ok "Kokoro is up: http://127.0.0.1:$PORT/web/   (GPU memory: $(gpu_mem))"
  else warn "Server did not become healthy in 180s. Recent logs:"; tail -n 20 "$LOG_FILE"; exit 1; fi
}

cmd_stop() {
  local pid
  # Legacy processes kokoro-reader doesn't know about.
  if pid=$(venv_pid); then kill_group "$pid" "venv server"; fi
  rm -f "$PID_FILE"
  if pid=$(pid_from "$LITE_PID_FILE"); then kill_group "$pid" "old lite server"; fi
  rm -f "$LITE_PID_FILE"

  # Safety net: a stray server from *our* venv (e.g. lost PID file). Match on
  # the command AND the process's working dir, so we never touch another
  # Kokoro-FastAPI checkout or an unrelated process that mentions uvicorn.
  for pid in $(pgrep -f "^\.venv/bin/python -m uvicorn api\.src\.main:app" 2>/dev/null); do
    if [[ "$(readlink "/proc/$pid/cwd" 2>/dev/null)" == "$SRC_DIR" ]]; then
      info "Stopping stray venv server (pid $pid)"
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
      sleep 2
    fi
  done

  # The legacy web player keeps audio in temp_files/; delete it so no
  # generated audio is left on disk.
  local temp_dir="$SRC_DIR/api/temp_files" n
  if [[ -d "$temp_dir" ]]; then
    n=$(find "$temp_dir" -maxdepth 1 -type f -name 'tmp*' | wc -l)
    if (( n > 0 )); then
      find "$temp_dir" -maxdepth 1 -type f -name 'tmp*' -delete
      ok "Deleted $n leftover audio temp file(s)"
    fi
  fi

  # Everything else (gpu/lite engines, Docker), plus the port/GPU check.
  exec "$CLI" stop
}

cmd_status() {
  local pid
  if pid=$(venv_pid); then ok "legacy venv server: running (pid $pid)"; fi
  exec "$CLI" status
}

cmd_logs() {
  if venv_pid >/dev/null; then tail -f -n 50 "$LOG_FILE"; else exec "$CLI" logs -f; fi
}

case "${1:-}" in
  setup-lite) shift; if [[ -n ${1:-} ]]; then exec "$CLI" setup --engine lite --precision "$1"; else exec "$CLI" setup --engine lite; fi ;;
  setup-gpu)  exec "$CLI" setup --engine gpu ;;
  setup-venv) shift; cmd_setup_venv "$@" ;;
  start)      shift; cmd_start "$@" ;;
  stop)       cmd_stop ;;
  status)     cmd_status ;;
  logs)       cmd_logs ;;
  doctor)     exec "$CLI" doctor ;;
  *)          sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
