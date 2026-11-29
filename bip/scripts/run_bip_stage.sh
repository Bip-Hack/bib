#!/usr/bin/env bash
set -euo pipefail

# 1-Command Stage Launcher for Bip on macOS (mbp).
#
# Modes:
#   Default (live stage): Starts signed /Applications/Bip.app (native.sock),
#                         waits up to 5s for native.sock, launches BipOverlay
#                         once ui.sock is ready, and runs core.daemon in the
#                         foreground TTY for live voice, [Enter] PTT & typing.
#   --mock-overlay:       Launches ONLY BipOverlay --mock (+ optional --lights-out / --loop).
#   --check:              Preflight verification of Bip.app, BipOverlay, .venv,
#                         ~/Documents/BipDemo, and cached offline models (no GUI).

export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

BIP_APP="/Applications/Bip.app"
OVERLAY_BIN="${BIP_ROOT}/overlay/.build/release/BipOverlay"
VENV_PY="${BIP_ROOT}/.venv/bin/python"
DEMO_DIR="${HOME}/Documents/BipDemo"
CACHE_DIR="${HOME}/Library/Caches/Bip"
NATIVE_SOCK="${CACHE_DIR}/native.sock"
UI_SOCK="${CACHE_DIR}/ui.sock"
HF_HUB_CACHE="${HF_HUB_CACHE:-${HOME}/.cache/huggingface/hub}"

MODE="live"          # live | mock | check
OFFLINE=0            # 0 = Auto Online/Offline (default), 1 = forced offline (--offline)
MODEL_PATH=""
LIGHTS_OUT=0
LOOP_MOCK=0
NO_MIC=0
NO_TTS=0

NATIVE_PID=""
DAEMON_PID=""
OVERLAY_PID=""
WATCHER_PID=""
OVERLAY_PID_FILE="${CACHE_DIR}/overlay.pid"
OVERLAY_LOG="${CACHE_DIR}/overlay.log"
CLEANED_UP=0
LIVE_STARTED=0

usage() {
  cat <<'USAGE'
Bip 1-Command Stage Launcher

Usage:
  ./scripts/run_bip_stage.sh [options]

Modes:
  (default)           Live stage mode: Bip.app -> foreground core.daemon -> BipOverlay
  --mock-overlay      Launch ONLY BipOverlay --mock (7-beat 21-tool choreography preview)
  --check             Preflight check without launching GUI windows

Options:
  --offline           Force strict offline mode (passes --offline to core.daemon)
  --online            Auto Online/Offline mode (default behavior; compatible alias)
  --model <path>      Local distilled MLX student model directory (sets BIP_MODEL_PATH)
  --no-mic            Disable live microphone capture (Terminal text input remains active)
  --no-tts            Disable speaker TTS audio playback
  --lights-out        Start BipOverlay with pitch-black Lights Out curtain (toggle: Opt+Cmd+L)
  --loop              Loop --mock-overlay choreography continuously
  --native-socket <p> Override BipNative socket path (default: ~/Library/Caches/Bip/native.sock)
  --ui-socket <p>     Override UI socket path (default: ~/Library/Caches/Bip/ui.sock)
  -h, --help          Show this help message
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mock-overlay)
      MODE="mock"
      shift
      ;;
    --check)
      MODE="check"
      shift
      ;;
    --offline)
      OFFLINE=1
      shift
      ;;
    --online)
      OFFLINE=0
      shift
      ;;
    --model)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --model requires a path argument" >&2
        exit 2
      fi
      MODEL_PATH="$2"
      shift 2
      ;;
    --model=*)
      MODEL_PATH="${1#--model=}"
      shift
      ;;
    --no-mic)
      NO_MIC=1
      shift
      ;;
    --no-tts)
      NO_TTS=1
      shift
      ;;
    --lights-out)
      LIGHTS_OUT=1
      shift
      ;;
    --loop)
      LOOP_MOCK=1
      shift
      ;;
    --native-socket)
      NATIVE_SOCK="$2"
      shift 2
      ;;
    --ui-socket)
      UI_SOCK="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

stop_pid_gracefully() {
  local pid="$1"
  local label="$2"
  if [[ -z "${pid}" ]]; then
    return 0
  fi
  if kill -0 "${pid}" 2>/dev/null; then
    kill -TERM "${pid}" 2>/dev/null || true
    local i=0
    while kill -0 "${pid}" 2>/dev/null && [[ "${i}" -lt 30 ]]; do
      sleep 0.05
      i=$((i + 1))
    done
    if kill -0 "${pid}" 2>/dev/null; then
      echo "[stage] Force-stopping ${label} (pid=${pid})..." >&2
      kill -KILL "${pid}" 2>/dev/null || true
    fi
  fi
}

cleanup() {
  if [[ "${CLEANED_UP}" -eq 1 ]]; then
    return 0
  fi
  CLEANED_UP=1

  if [[ -z "${OVERLAY_PID}" && -f "${OVERLAY_PID_FILE}" ]]; then
    OVERLAY_PID="$(cat "${OVERLAY_PID_FILE}" 2>/dev/null || true)"
  fi

  if [[ "${LIVE_STARTED}" -eq 1 ]] || [[ -n "${OVERLAY_PID}" ]] || [[ -n "${DAEMON_PID}" ]] || [[ -n "${NATIVE_PID}" ]] || [[ -n "${WATCHER_PID}" ]]; then
    echo ""
    echo "[stage] Shutting down Bip cleanly..."
    stop_pid_gracefully "${WATCHER_PID}" "overlay-watcher"
    stop_pid_gracefully "${OVERLAY_PID}" "BipOverlay"
    stop_pid_gracefully "${DAEMON_PID}" "core.daemon"
    stop_pid_gracefully "${NATIVE_PID}" "BipNative"
    if [[ "${LIVE_STARTED}" -eq 1 ]]; then
      rm -f "${UI_SOCK}" "${NATIVE_SOCK}" "${OVERLAY_PID_FILE}"
    fi
    echo "[stage] Shutdown complete."
  fi
}

trap cleanup EXIT INT TERM

# ---------------------------------------------------------------------------
# Preflight check mode (`--check`)
# ---------------------------------------------------------------------------

run_preflight_check() {
  local failures=0
  local pass_count=0

  ok_line() {
    pass_count=$((pass_count + 1))
    echo "  [OK]   $1"
  }
  fail_line() {
    failures=$((failures + 1))
    echo "  [FAIL] $1" >&2
  }
  warn_line() {
    echo "  [WARN] $1"
  }

  echo "=== Bip Stage Preflight Check (${BIP_ROOT}) ==="

  # 1. Signed /Applications/Bip.app + live TCC check (LSUIElement=true, no GUI)
  if [[ -d "${BIP_APP}" ]] && [[ -x "${BIP_APP}/Contents/MacOS/BipNative" ]]; then
    if codesign --verify --deep --strict "${BIP_APP}" 2>/dev/null; then
      ok_line "Signed ${BIP_APP} verified (codesign strict)"
    else
      fail_line "${BIP_APP} failed codesign --verify --deep --strict"
    fi

    local health_tmp
    health_tmp="$(mktemp "${TMPDIR:-/tmp}/bip_stage_health.XXXXXX")"
    if open -W -g -n -a "${BIP_APP}" --stdout "${health_tmp}" --args --health 2>/dev/null && [[ -s "${health_tmp}" ]]; then
      local tcc_summary
      if tcc_summary="$("${VENV_PY}" -c '
import json, sys
d = json.load(open(sys.argv[1]))
ax = bool(d.get("accessibility_trusted"))
sr = bool(d.get("screen_recording_trusted"))
ver = d.get("macos_version", "?")
print(f"macOS={ver} accessibility_trusted={ax} screen_recording_trusted={sr}")
sys.exit(0 if (ax and sr) else 1)
' "${health_tmp}" 2>/dev/null)"; then
        ok_line "Bip.app TCC grants live (${tcc_summary})"
      else
        fail_line "Bip.app TCC grants incomplete (${tcc_summary:-unreadable})"
      fi
    else
      warn_line "Could not query live Bip.app --health via LaunchServices"
    fi
    rm -f "${health_tmp}"
  else
    fail_line "Signed ${BIP_APP} not found (run ./scripts/sign_and_bundle.sh)"
  fi

  # 2. BipOverlay release binary
  if [[ -x "${OVERLAY_BIN}" ]]; then
    ok_line "BipOverlay release binary ready (${OVERLAY_BIN})"
  else
    fail_line "BipOverlay release binary missing at ${OVERLAY_BIN} (run: cd overlay && swift build -c release)"
  fi

  # 3. Python .venv and required runtime packages
  if [[ -x "${VENV_PY}" ]]; then
    local pkg_out
    if pkg_out="$("${VENV_PY}" -c '
mods = ["mlx_audio", "sherpa_onnx", "ptts", "gradium", "silero_vad", "sounddevice", "numpy"]
missing = []
for m in mods:
    try:
        __import__(m)
    except Exception:
        missing.append(m)
if missing:
    print("missing: " + ", ".join(missing))
    raise SystemExit(1)
print(", ".join(mods))
' 2>&1)"; then
      ok_line ".venv ready (${pkg_out})"
    else
      fail_line ".venv package check failed (${pkg_out})"
    fi
  else
    fail_line "Python .venv missing at ${VENV_PY}"
  fi

  # 4. Demo fixtures in ~/Documents/BipDemo
  if [[ -d "${DEMO_DIR}" ]]; then
    local demo_count
    demo_count="$(find "${DEMO_DIR}" -maxdepth 1 -type f | wc -l | tr -d ' ')"
    if [[ "${demo_count}" -ge 3 ]]; then
      ok_line "Demo fixtures present (${DEMO_DIR}, ${demo_count} files)"
    else
      fail_line "Demo fixtures incomplete in ${DEMO_DIR} (found ${demo_count} files)"
    fi
  else
    fail_line "Demo directory missing (${DEMO_DIR})"
  fi

  # 5. Offline cached models (Whisper, sherpa-onnx KWS, ptts Phonon, optional SLM)
  local whisper_bundle="${BIP_ROOT}/models/whisper-large-v3-turbo"
  local whisper_hf="${HF_HUB_CACHE}/models--mlx-community--whisper-large-v3-turbo"
  if [[ -f "${whisper_bundle}/weights.safetensors" && -f "${whisper_bundle}/tokenizer.json" ]]; then
    ok_line "Offline Whisper large-v3-turbo bundle cached (${whisper_bundle})"
  elif [[ -d "${whisper_hf}/snapshots" ]]; then
    ok_line "Whisper large-v3-turbo HF cache present (${whisper_hf})"
  else
    fail_line "Whisper large-v3-turbo not cached (run scripts/verify_mbp_live.py)"
  fi

  local kws_dir="${BIP_ROOT}/models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
  if [[ -f "${kws_dir}/keywords.txt" && -f "${kws_dir}/tokens.txt" && -f "${kws_dir}/encoder-epoch-13-avg-2-chunk-8-left-64.onnx" ]]; then
    ok_line "Offline sherpa-onnx KWS cached (${kws_dir})"
  else
    fail_line "sherpa-onnx KWS model or keywords.txt missing in ${kws_dir}"
  fi

  if [[ -d "${HF_HUB_CACHE}/models--gradium--phonon-31m-en" && -d "${HF_HUB_CACHE}/models--gradium--phonon-voices" ]]; then
    ok_line "Offline Gradium Phonon (ptts) weights + voice catalog cached"
  else
    fail_line "Offline Gradium Phonon (ptts) cache missing in ${HF_HUB_CACHE}"
  fi

  local voice_id="${BIP_VOICE_ID:-CUBXfiuKCI89YAL4}"
  local voice_pack_manifest="${BIP_ROOT}/assets/voice_pack/${voice_id}/manifest.json"
  if [[ -f "${voice_pack_manifest}" ]]; then
    local pack_summary
    if pack_summary="$("${VENV_PY}" -c '
import json, pathlib, sys
mp = pathlib.Path(sys.argv[1])
data = json.loads(mp.read_text(encoding="utf-8"))
entries = data.get("entries") or {}
present = sum(1 for m in entries.values() if isinstance(m, dict) and (mp.parent / str(m.get("file", ""))).is_file())
vid = data.get("voice_id", "?")
print(f"voice_id={vid} quotes={len(entries)} wavs_present={present}")
sys.exit(0 if present >= 140 else 1)
' "${voice_pack_manifest}" 2>/dev/null)"; then
      ok_line "Tier-1 studio WAV voice pack ready (${pack_summary})"
    else
      fail_line "Tier-1 studio WAV voice pack incomplete (${pack_summary:-unreadable})"
    fi
  else
    fail_line "Tier-1 studio WAV voice pack manifest missing (${voice_pack_manifest})"
  fi

  local voice_emb="${BIP_PTTS_VOICE_PATH:-${BIP_ROOT}/models/voices/${voice_id}.safetensors}"
  if [[ -f "${voice_emb}" ]]; then
    local emb_bytes
    emb_bytes="$(wc -c < "${voice_emb}" | tr -d ' ')"
    ok_line "Tier-2 offline Phonon custom voice embedding ready (${voice_emb}, ${emb_bytes} B)"
  else
    fail_line "Tier-2 offline Phonon voice embedding missing (${voice_emb})"
  fi

  if [[ -n "${MODEL_PATH}" ]]; then
    if [[ -e "${MODEL_PATH}" ]]; then
      ok_line "Distil MLX model ready (${MODEL_PATH})"
    else
      fail_line "Requested --model path not found (${MODEL_PATH})"
    fi
  elif [[ -d "${HF_HUB_CACHE}/models--mlx-community--Qwen3.5-2B-4bit" ]]; then
    ok_line "Base Qwen3.5-2B-4bit MLX model cached in HF hub"
  else
    warn_line "No --model passed and base Qwen3.5-2B-4bit not found in ${HF_HUB_CACHE}"
  fi

  echo "=== Preflight Summary: ${pass_count} passed, ${failures} failed ==="
  if [[ "${failures}" -gt 0 ]]; then
    return 1
  fi
  return 0
}

# Auto-discover highest-ranked Distil-Labs MLX checkpoint on disk (Iter 5 Q8 > Iter 3 Q8 > older)
discover_best_distil_model() {
  local models_dir="${BIP_ROOT}/models"
  local rel=""
  local -a candidates=(
    "distil_iter5_qwen35_2b/mlx/q8-g64"
    "distil_iter3_qwen35_2b/mlx/q8-g64"
    "distil_iter3_qwen35_4b/mlx/q8-g64"
    "distil_iter3_qwen3_1_7b/mlx/q8-g64"
    "distil_iter2_qwen35_2b/mlx/q8-g64"
    "distil_iter2_qwen3_1_7b/mlx/q8-g64"
    "distil_iter1_qwen3_1_7b/mlx/q8-g64"
    "distil_iter3_qwen35_2b/mlx/q4-g64"
    "distil_iter3_qwen35_4b/mlx/q4-g64"
    "distil_iter3_qwen3_1_7b/mlx/q4-g64"
    "distil_iter2_qwen35_2b/mlx/q4-g64"
    "distil_iter2_qwen3_1_7b/mlx/q4-g64"
    "distil_iter1_qwen3_1_7b/mlx/q4-g64"
  )
  for rel in "${candidates[@]}"; do
    if [[ -f "${models_dir}/${rel}/config.json" ]]; then
      printf '%s\n' "${models_dir}/${rel}"
      return 0
    fi
  done
  return 1
}

if [[ -z "${MODEL_PATH}" && -n "${BIP_MODEL_DIR:-}" ]]; then
  MODEL_PATH="${BIP_MODEL_DIR}"
fi
if [[ -z "${MODEL_PATH}" && -n "${BIP_MODEL_PATH:-}" ]]; then
  MODEL_PATH="${BIP_MODEL_PATH}"
fi
if [[ -z "${MODEL_PATH}" ]]; then
  MODEL_PATH="$(discover_best_distil_model || true)"
fi

if [[ "${MODE}" == "check" ]]; then
  run_preflight_check
  exit $?
fi

# ---------------------------------------------------------------------------
# Mock overlay preview mode (`--mock-overlay`)
# ---------------------------------------------------------------------------

if [[ "${MODE}" == "mock" ]]; then
  if [[ ! -x "${OVERLAY_BIN}" ]]; then
    echo "ERROR: BipOverlay binary not found at ${OVERLAY_BIN}" >&2
    exit 1
  fi
  OVERLAY_ARGS=(--mock)
  if [[ "${LIGHTS_OUT}" -eq 1 ]]; then
    OVERLAY_ARGS+=(--lights-out)
  fi
  if [[ "${LOOP_MOCK}" -eq 1 ]]; then
    OVERLAY_ARGS+=(--loop)
  fi
  echo "[stage] Launching BipOverlay preview: ${OVERLAY_BIN} ${OVERLAY_ARGS[*]}"
  echo "[stage] Press Ctrl+C to stop."
  "${OVERLAY_BIN}" "${OVERLAY_ARGS[@]}" &
  OVERLAY_PID=$!
  wait "${OVERLAY_PID}"
  exit $?
fi

# ---------------------------------------------------------------------------
# Live stage mode (default): Bip.app -> core.daemon -> BipOverlay
# ---------------------------------------------------------------------------

if [[ ! -d "${BIP_APP}" ]]; then
  echo "ERROR: Signed ${BIP_APP} not found. Run ./scripts/sign_and_bundle.sh first." >&2
  exit 1
fi
if [[ ! -x "${VENV_PY}" ]]; then
  echo "ERROR: Python .venv not found at ${VENV_PY}." >&2
  exit 1
fi
if [[ ! -x "${OVERLAY_BIN}" ]]; then
  echo "ERROR: BipOverlay binary not found at ${OVERLAY_BIN}." >&2
  exit 1
fi
if [[ -n "${MODEL_PATH}" && ! -e "${MODEL_PATH}" ]]; then
  echo "ERROR: --model path not found: ${MODEL_PATH}" >&2
  exit 1
fi

mkdir -p "${CACHE_DIR}"
chmod 0700 "${CACHE_DIR}"
rm -f "${NATIVE_SOCK}" "${UI_SOCK}"
LIVE_STARTED=1

# 1. Start signed /Applications/Bip.app via LaunchServices (`open -g -n -a`)
#    so macOS preserves BipDevSign TCC grants (Accessibility + Screen Recording).
echo "[stage 1/3] Starting signed ${BIP_APP} -> ${NATIVE_SOCK}..."
open -g -n -a "${BIP_APP}" --args --socket "${NATIVE_SOCK}" </dev/null

# Wait up to 5 seconds (100 * 50ms) for native.sock to appear
READY=0
for _ in $(seq 1 100); do
  if [[ -S "${NATIVE_SOCK}" ]]; then
    READY=1
    break
  fi
  sleep 0.05
done
if [[ "${READY}" -ne 1 ]]; then
  echo "ERROR: Timed out after 5s waiting for ${NATIVE_SOCK}" >&2
  exit 1
fi

# Query health RPC over native.sock to capture exact BipNative PID & confirm TCC grants
HEALTH_INFO="$("${VENV_PY}" - "${NATIVE_SOCK}" "${BIP_ROOT}" <<'PYEOF'
import asyncio, sys
sys.path.insert(0, sys.argv[2])
from core.daemon import NativeUDSClient

async def main():
    c = NativeUDSClient(sys.argv[1])
    try:
        h = await c.health()
    finally:
        await c.close()
    print(f"{h.get('pid', '')}|{h.get('accessibility_trusted', False)}|{h.get('screen_recording_trusted', False)}")

asyncio.run(main())
PYEOF
)" || true

IFS='|' read -r NATIVE_PID AX_TRUSTED SR_TRUSTED <<< "${HEALTH_INFO}"
echo "[stage 1/3] BipNative ready (pid=${NATIVE_PID:-unknown}, accessibility=${AX_TRUSTED:-?}, screen_recording=${SR_TRUSTED:-?})"

# 2. Configure Python core.daemon on ui.sock (runs in foreground TTY so Andrii sees live logs
#    and can press [Enter] for Push-to-Talk or type commands directly).
export PYTHONUNBUFFERED=1
export BIP_NATIVE_SOCK="${NATIVE_SOCK}"
export BIP_NATIVE_SOCKET="${NATIVE_SOCK}"
export BIP_VOICE_ID="${BIP_VOICE_ID:-CUBXfiuKCI89YAL4}"
if [[ -z "${BIP_PTTS_VOICE_PATH:-}" && -f "${BIP_ROOT}/models/voices/${BIP_VOICE_ID}.safetensors" ]]; then
  export BIP_PTTS_VOICE_PATH="${BIP_ROOT}/models/voices/${BIP_VOICE_ID}.safetensors"
fi

# Always keep local MLX / Whisper / ptts model loading strictly offline (zero HF network calls)
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1

DAEMON_ARGS=(-m core.daemon --socket "${UI_SOCK}" --native-socket "${NATIVE_SOCK}")
if [[ "${OFFLINE}" -eq 1 ]]; then
  export BIP_OFFLINE=1
  DAEMON_ARGS+=(--offline)
  MODE_LABEL="OFFLINE (forced, HF_HUB_OFFLINE=1)"
else
  export BIP_OFFLINE=0
  MODE_LABEL="AUTO ONLINE/OFFLINE (HF_HUB_OFFLINE=1)"
fi

if [[ -n "${MODEL_PATH}" ]]; then
  export BIP_MODEL_PATH="${MODEL_PATH}"
  DAEMON_ARGS+=(--model "${MODEL_PATH}")
  echo "[stage 2/3] Auto-selected Distil MLX model: ${MODEL_PATH}"
fi

if [[ "${NO_MIC}" -eq 1 ]]; then
  DAEMON_ARGS+=(--no-mic)
fi

if [[ "${NO_TTS}" -eq 1 ]]; then
  DAEMON_ARGS+=(--no-tts)
fi

# 3. Spawn background watcher that launches BipOverlay as soon as ui.sock appears.
#    If the user clicks "Quit Bip" in the macOS Menu Bar (BipOverlay exits cleanly),
#    propagate SIGTERM to this launcher so daemon + BipNative shut down with zero zombies.
OVERLAY_ARGS=(--socket "${UI_SOCK}")
if [[ "${LIGHTS_OUT}" -eq 1 ]]; then
  OVERLAY_ARGS+=(--lights-out)
fi

STAGE_MAIN_PID="$$"
rm -f "${OVERLAY_PID_FILE}"
(
  UI_READY=0
  for _ in $(seq 1 600); do
    if [[ -S "${UI_SOCK}" ]]; then
      UI_READY=1
      break
    fi
    sleep 0.05
  done
  if [[ "${UI_READY}" -eq 1 ]]; then
    "${OVERLAY_BIN}" "${OVERLAY_ARGS[@]}" </dev/null >"${OVERLAY_LOG}" 2>&1 &
    local_ov_pid=$!
    echo "${local_ov_pid}" > "${OVERLAY_PID_FILE}"
    echo "[stage 3/3] BipOverlay attached to ${UI_SOCK} (pid=${local_ov_pid})"
    wait "${local_ov_pid}"
    ov_rc=$?
    if [[ "${ov_rc}" -eq 0 ]]; then
      echo "[stage 3/3] BipOverlay exited cleanly (Quit Bip) — stopping daemon & BipNative..."
      kill -TERM "${STAGE_MAIN_PID}" 2>/dev/null || true
    fi
  else
    echo "[stage 3/3][WARN] Timed out waiting for ${UI_SOCK}; BipOverlay not launched." >&2
  fi
) </dev/null &
WATCHER_PID=$!

echo "[stage 2/3] Launching core.daemon in foreground [${MODE_LABEL}] -> ${UI_SOCK} (Ctrl+C or 'quit' to stop)..."
set +e
(
  cd "${BIP_ROOT}"
  exec "${VENV_PY}" "${DAEMON_ARGS[@]}"
) &
DAEMON_PID=$!
wait "${DAEMON_PID}"
DAEMON_RC=$?
set -e
exit "${DAEMON_RC}"
