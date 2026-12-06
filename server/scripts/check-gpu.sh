#!/usr/bin/env bash
# check-gpu.sh — confirm Docker containers can use the NVIDIA GPU.
#
# Runs four checks, from the host down into a container, so that when
# something fails you can see exactly which layer is broken.
#
# Usage: ./server/scripts/check-gpu.sh

set -uo pipefail

# Tiny public image; the NVIDIA toolkit injects nvidia-smi into it at run time,
# so we don't need a multi-GB CUDA image just to test GPU access.
TEST_IMAGE="ubuntu:24.04"

pass() { printf '  \033[32m✔\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✘\033[0m %s\n' "$1"; FAILED=1; }
FAILED=0

echo "1) Host GPU driver"
if gpu=$(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null); then
  pass "nvidia-smi: $gpu"
else
  fail "nvidia-smi not working — install/repair the NVIDIA driver first"
fi

echo "2) NVIDIA Container Toolkit"
if command -v nvidia-ctk >/dev/null 2>&1; then
  pass "$(nvidia-ctk --version 2>/dev/null | head -n1)"
else
  fail "nvidia-ctk not found — install nvidia-container-toolkit"
fi

echo "3) Docker engine"
# Docker Desktop on Linux runs in a VM and cannot pass the GPU through,
# so we insist on the native engine.
ctx=$(docker context show 2>/dev/null || echo "?")
if [[ "$ctx" == "desktop-linux" ]]; then
  fail "active context is Docker Desktop — run: docker context use default"
elif docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -q '"nvidia"'; then
  pass "context '$ctx' has the 'nvidia' runtime registered"
else
  fail "no 'nvidia' runtime in Docker — run: sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"
fi

echo "4) GPU visible inside a container"
if out=$(docker run --rm --gpus all "$TEST_IMAGE" \
          nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>&1); then
  pass "container sees: $out"
else
  fail "container could not access the GPU:"
  echo "$out" | sed 's/^/      /' | tail -n 5
fi

echo
if [[ $FAILED -eq 0 ]]; then
  echo "✅ GPU is ready for Docker."
else
  echo "❌ Some checks failed (see above)."
fi
exit $FAILED
