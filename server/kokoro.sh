#!/usr/bin/env bash
# kokoro.sh — one on/off switch for the local Kokoro TTS server.
#
# Three ways to run a server with the same API on http://127.0.0.1:8880:
#   lite    small CPU server (ONNX, ~360 MB in total, no sudo)  <- start here
#   venv    Kokoro-FastAPI in a Python virtualenv, NVIDIA GPU (~6 GB)
#   docker  Kokoro-FastAPI image via Docker Compose
#
# Usage:
#   ./server/kokoro.sh setup-lite [fp16|int8|fp32]   one-time install for lite mode
#   ./server/kokoro.sh setup-venv [--cpu]      one-time install for venv mode
#   ./server/kokoro.sh start [lite|venv|docker] [--cpu]   default: KOKORO_MODE in .env
#   ./server/kokoro.sh stop                    stops EVERYTHING, frees GPU + port
#   ./server/kokoro.sh status
#   ./server/kokoro.sh logs

set -euo pipefail

SERVER_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# Optional user settings (KOKORO_PORT, DEFAULT_VOICE, API_KEYS, ...).
# set -a exports them so the venv server process sees them too.
if [[ -f "$SERVER_DIR/.env" ]]; then
  set -a; source "$SERVER_DIR/.env"; set +a
fi

PORT=${KOKORO_PORT:-8880}
HEALTH_URL="http://127.0.0.1:$PORT/health"

# venv mode: upstream source is cloned here (git-ignored), pinned to the
# same release as the Docker image so both modes behave identically.
UPSTREAM_REPO="https://github.com/remsky/Kokoro-FastAPI.git"
UPSTREAM_VERSION=${KOKORO_VERSION:-v0.10.0}
SRC_DIR="$SERVER_DIR/.kokoro-fastapi"
RUN_DIR="$SERVER_DIR/.run"
PID_FILE="$RUN_DIR/kokoro-venv.pid"
LOG_FILE="$RUN_DIR/kokoro-venv.log"
EXTRA_FILE="$SRC_DIR/.installed-extra"   # remembers gpu vs cpu install

# lite mode: small ONNX server (python -m kokoro_reader, engine lite); its venv and
# model files live in server/.lite (git-ignored).
LITE_DIR="$SERVER_DIR/.lite"
LITE_PID_FILE="$RUN_DIR/kokoro-lite.pid"
LITE_LOG_FILE="$RUN_DIR/kokoro-lite.log"
LITE_MODEL_URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
# The release publishes no checksums; these were recorded on first download
# and protect every later download. Precision comparison: docs/benchmarks.md.
declare -A LITE_MODELS=(
  [fp16]="kokoro-v1.0.fp16.onnx c1610a859f3bdea01107e73e50100685af38fff88f5cd8e5c56df109ec880204"
  [int8]="kokoro-v1.0.int8.onnx 6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"
  [fp32]="kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
)
LITE_VOICES="voices-v1.0.bin bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"

# Precision to run: KOKORO_LITE_PRECISION from .env, else the first one
# downloaded (fp16 is the default download: as fast as fp32, half the size).
lite_precision() {
  local p=${KOKORO_LITE_PRECISION:-}
  if [[ -n $p ]]; then echo "$p"; return; fi
  for p in fp16 int8 fp32; do
    [[ -f "$LITE_DIR/models/${LITE_MODELS[$p]%% *}" ]] && { echo "$p"; return; }
  done
  echo fp16
}

COMPOSE_GPU="$SERVER_DIR/docker-compose.gpu.yml"
COMPOSE_CPU="$SERVER_DIR/docker-compose.cpu.yml"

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
lite_pid() { pid_from "$LITE_PID_FILE"; }

# SIGTERM to a whole process group, SIGKILL if it hasn't exited within 15s.
kill_group() { # $1 = pid (group leader), $2 = name
  local pid=$1
  info "Stopping $2 (process group $pid)"
  kill -TERM -- "-$pid" 2>/dev/null || true
  for _ in {1..15}; do kill -0 "$pid" 2>/dev/null || return 0; sleep 1; done
  warn "Still running, forcing"
  kill -KILL -- "-$pid" 2>/dev/null || true
}

docker_running() {
  docker ps --format '{{.Names}}' 2>/dev/null | grep -E '^kokoro-(gpu|cpu)$' || true
}

wait_healthy() {
  local seconds=$1 i
  for ((i = 0; i < seconds; i++)); do
    is_healthy && return 0
    sleep 1
  done
  return 1
}

# ---------------------------------------------------------------- setup-venv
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

# ---------------------------------------------------------------- setup-lite
cmd_setup_lite() {
  local precision=${1:-${KOKORO_LITE_PRECISION:-fp16}}
  [[ -n ${LITE_MODELS[$precision]:-} ]] || die "unknown precision '$precision' (use fp16, int8 or fp32)"
  command -v uv >/dev/null || die "uv is required: curl -LsSf https://astral.sh/uv/install.sh | sh"
  mkdir -p "$LITE_DIR/models"

  info "Installing Python packages (~150 MB, CPU only)"
  # Installs the kokoro_reader package (server/pyproject.toml, pinned in uv.lock)
  # with only the lite engine's extras: no PyTorch.
  (cd "$SERVER_DIR" && UV_PROJECT_ENVIRONMENT="$LITE_DIR/venv" UV_HTTP_TIMEOUT=120 \
    uv sync -q --frozen --no-dev --extra lite --python 3.12)

  local entry name sum file
  for entry in "${LITE_MODELS[$precision]}" "$LITE_VOICES"; do
    read -r name sum <<<"$entry"
    file="$LITE_DIR/models/$name"
    if [[ -f "$file" ]] && echo "$sum  $file" | sha256sum -c --status; then
      ok "$name already downloaded"; continue
    fi
    info "Downloading $name"
    curl -fL --retry 5 --progress-bar -o "$file.part" "$LITE_MODEL_URL/$name"
    echo "$sum  $file.part" | sha256sum -c --status || { rm -f "$file.part"; die "$name: checksum mismatch, download again"; }
    mv "$file.part" "$file"
  done
  ok "lite ready: $precision model ($(du -sh "$LITE_DIR" | cut -f1) in total). Start it: $0 start lite"
}

# --------------------------------------------------------------------- start
cmd_start() {
  # Default mode comes from server/.env (KOKORO_MODE=venv|docker).
  local mode=${KOKORO_MODE:-docker} device=gpu arg
  for arg in "$@"; do
    case "$arg" in
      docker|venv|lite) mode=$arg ;;
      --lite)      mode=lite ;;
      --cpu)       device=cpu ;;
      *)           die "unknown option: $arg" ;;
    esac
  done

  # One server at a time: they all want the same port.
  if is_healthy; then
    warn "A Kokoro server is already running on port $PORT"; cmd_status; return 0
  fi
  port_in_use && die "Port $PORT is busy (another program?). Run: $0 stop"

  if [[ $mode == lite ]]; then
    start_lite
  elif [[ $mode == docker ]]; then
    local file=$COMPOSE_GPU; [[ $device == cpu ]] && file=$COMPOSE_CPU
    info "Starting Docker server ($device)"
    docker compose -f "$file" up -d
  else
    start_venv "$device"
  fi

  info "Waiting for $HEALTH_URL ..."
  if wait_healthy 180; then
    if [[ $mode == lite ]]; then ok "Kokoro lite is up: http://127.0.0.1:$PORT  (CPU, $(lite_rss))"
    else ok "Kokoro is up: http://127.0.0.1:$PORT/web/   (GPU memory: $(gpu_mem))"; fi
  else
    warn "Server did not become healthy in 180s. Recent logs:"
    cmd_logs --tail 2>/dev/null | tail -n 20
    exit 1
  fi
}

lite_rss() {
  local pid; pid=$(lite_pid) || { echo "not running"; return; }
  echo "RAM: $(( $(awk '/VmRSS/{print $2}' "/proc/$pid/status") / 1024 )) MB"
}

start_lite() {
  local precision; precision=$(lite_precision)
  [[ -x "$LITE_DIR/venv/bin/python" && -f "$LITE_DIR/models/${LITE_MODELS[$precision]%% *}" ]] ||
    die "lite mode ($precision) not installed. Run: $0 setup-lite $precision"
  mkdir -p "$RUN_DIR"
  info "Starting lite server (CPU, $precision model), log: $LITE_LOG_FILE"
  # Same reasons as venv mode: own process group for a clean stop.
  (
    export KOKORO_PORT="$PORT" PYTHONUNBUFFERED=1
    exec setsid "$LITE_DIR/venv/bin/python" -m kokoro_reader --engine lite --precision "$precision" --port "$PORT" --models-dir "$LITE_DIR/models"
  ) >"$LITE_LOG_FILE" 2>&1 </dev/null &
  echo $! > "$LITE_PID_FILE"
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

# ---------------------------------------------------------------------- stop
cmd_stop() {
  local stopped=0 pid name

  # Docker: `down` removes the container (not just stops it). That frees its
  # GPU memory, and because the container is gone, restart: unless-stopped
  # can't bring it back at the next boot.
  for name in $(docker_running); do
    info "Removing Docker container $name"
    if [[ $name == kokoro-gpu ]]; then docker compose -f "$COMPOSE_GPU" down
    else docker compose -f "$COMPOSE_CPU" down; fi
    stopped=1
  done

  # venv: polite SIGTERM to the whole process group, then SIGKILL if it
  # hasn't exited within 15s.
  if pid=$(venv_pid); then kill_group "$pid" "venv server"; stopped=1; fi
  rm -f "$PID_FILE"
  if pid=$(lite_pid); then kill_group "$pid" "lite server"; stopped=1; fi
  rm -f "$LITE_PID_FILE"

  # Safety net: a stray server from *our* venv (e.g. lost PID file). Match on
  # the command AND the process's working dir, so we never touch another
  # Kokoro-FastAPI checkout or an unrelated process that mentions uvicorn.
  for pid in $(pgrep -f "^\.venv/bin/python -m uvicorn api\.src\.main:app" 2>/dev/null); do
    if [[ "$(readlink "/proc/$pid/cwd" 2>/dev/null)" == "$SRC_DIR" ]]; then
      info "Stopping stray venv server (pid $pid)"
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
      sleep 2; stopped=1
    fi
  done

  [[ $stopped == 1 ]] || info "Nothing was running"

  # The built-in web player always asks for a "download link", which makes
  # the server keep a copy of the audio in temp_files/. Delete those so no
  # generated audio is left on disk. (Docker's copies vanish with the
  # container.) Safe here: the venv server is no longer running.
  local temp_dir="$SRC_DIR/api/temp_files" n
  if [[ -d "$temp_dir" ]]; then
    n=$(find "$temp_dir" -maxdepth 1 -type f -name 'tmp*' | wc -l)
    if (( n > 0 )); then
      find "$temp_dir" -maxdepth 1 -type f -name 'tmp*' -delete
      ok "Deleted $n leftover audio temp file(s)"
    fi
  fi

  # Verify resources are really released.
  sleep 1
  if port_in_use; then warn "Port $PORT is still in use:"; ss -ltnp "sport = :$PORT" 2>/dev/null | tail -n +2
  else ok "Port $PORT is free"; fi
  ok "GPU memory now: $(gpu_mem)"
}

# -------------------------------------------------------------------- status
cmd_status() {
  local pid any=0 name
  for name in $(docker_running); do ok "Docker: $name running"; any=1; done
  if pid=$(venv_pid); then ok "venv: running (pid $pid)"; any=1; fi
  if pid=$(lite_pid); then ok "lite: running (pid $pid, $(lite_rss))"; any=1; fi
  [[ $any == 1 ]] || info "No Kokoro server running"
  if is_healthy; then ok "Health: $HEALTH_URL OK"; else info "Health: not responding"; fi
  info "GPU memory: $(gpu_mem)"
}

# ---------------------------------------------------------------------- logs
cmd_logs() {
  local follow=-f; [[ "${1:-}" == "--tail" ]] && follow=""
  local name; name=$(docker_running | head -n1)
  if [[ -n "$name" ]]; then docker logs $follow --tail 50 "$name"
  elif lite_pid >/dev/null; then tail $follow -n 50 "$LITE_LOG_FILE"
  elif [[ -f "$LOG_FILE" ]]; then tail $follow -n 50 "$LOG_FILE"
  else die "No logs found (is the server running?)"; fi
}

case "${1:-}" in
  setup-venv) shift; cmd_setup_venv "$@" ;;
  setup-lite) shift; cmd_setup_lite "$@" ;;
  start)      shift; cmd_start "$@" ;;
  stop)       cmd_stop ;;
  status)     cmd_status ;;
  logs)       shift; cmd_logs "$@" ;;
  *)          sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
