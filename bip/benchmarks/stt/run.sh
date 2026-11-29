#!/bin/bash
# Run after all models exist. Fresh serial processes ensure no overlapping inference.
set -euo pipefail
cd "$(dirname "$0")/../.."
B=out/stt-bench
for engine in parakeet whisper nemotron nemo35 moonshine; do
  printf 'START %s %s\n' "$engine" "$(date +%T)"
  for condition in clean noisy; do
    bash "$B/offline.sh" "$engine" "$condition" > "$B/$engine-$condition.log" 2>&1
  done
  printf 'DONE %s %s\n' "$engine" "$(date +%T)"
done
