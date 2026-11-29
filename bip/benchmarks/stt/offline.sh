#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export HF_HOME="$PWD/data/stt/hf" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false TORCH_HOME="$PWD/data/stt/torch" NUMBA_CACHE_DIR="$PWD/data/stt/numba" PYTHONDONTWRITEBYTECODE=1
# Process-local IPv4/IPv6 egress denial; leaves system and other processes alone.
exec sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' data/stt/venv/bin/python out/stt-bench/bench.py "$@"
