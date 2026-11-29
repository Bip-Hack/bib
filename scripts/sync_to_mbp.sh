#!/usr/bin/env bash
set -euo pipefail

# Idempotent wake-up sync & stage-readiness script for Bip (`Air` -> `mbp`).
#
# Synchronizes:
#   1. 3-second SSH reachability check (exits cleanly if target Mac is asleep)
#   2. Bip code, tests, docs, eval proofs, stage dashboard, and voice manifest
#   3. Custom Gradium Studio voice `Playful Best Friend` (`CUBXfiuKCI89YAL4`)
#      157 studio WAVs (48 kHz) + offline Phonon `.safetensors` embedding
#   4. Winning Distil-Labs-trained MLX Q4/Q8 checkpoints (local `models/distil_*`
#      or remote `ai2`/`ai3:~/bip_distil_work/merged_distil/`, or `--model-dir`)
#   5. Release Swift builds (`BipOverlay` + signed `/Applications/Bip.app` via
#      `BipDevSign` if present so TCC grants persist)
#   6. Full stage verification on `mbp` (pytest, `run_bip_stage.sh --check`,
#      `verify_mbp_live.py --skip-online`, regenerate `out/stage_dashboard.html`)
#      and prints the exact 1-line stage launch command.

export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TARGET_HOST="mbp"
REMOTE_DIR_TILDE="~/Projects/bip"
VOICE_ID="${BIP_VOICE_ID:-CUBXfiuKCI89YAL4}"
MODEL_HOST="auto"      # auto | ai2 | ai3
MODEL_DIR=""           # optional explicit local or remote MLX model directory
DRY_RUN=0
SKIP_MODELS=0
SKIP_BUILD=0

SSH_OPTS=(-o ConnectTimeout=3 -o BatchMode=yes)
RSYNC_SSH="ssh -o ConnectTimeout=5 -o BatchMode=yes"
REMOTE_PATH_EXPORT='export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"'

usage() {
  cat <<'USAGE'
Bip Idempotent Wake-Up Sync to Demo MacBook Pro (mbp)

Usage:
  ./scripts/sync_to_mbp.sh [options]

Options:
  --host <ssh_host>         Target SSH host (default: mbp)
  --dry-run                 Preview all sync/build/verify steps without mutating target
  --skip-models             Skip Distil MLX checkpoint sync (still detects existing hero model)
  --skip-build              Skip Release Swift rebuild & Bip.app re-signing on target
  --model-host <ai2|ai3>    Pull Distil MLX checkpoints only from ai2 or ai3 (default: auto = local + ai2 + ai3)
  --model-dir <path>        Explicit local dir or remote `host:path` (or path on --model-host) of a Distil MLX checkpoint
  -h, --help                Show this help message

Examples:
  ./scripts/sync_to_mbp.sh --dry-run
  ./scripts/sync_to_mbp.sh
  ./scripts/sync_to_mbp.sh --skip-models --skip-build
  ./scripts/sync_to_mbp.sh --model-host ai2
  ./scripts/sync_to_mbp.sh --model-dir models/distil_iter2_qwen35_2b_q4
  ./scripts/sync_to_mbp.sh --model-dir ai2:~/bip_distil_work/merged_distil/distil_iter2_qwen35_2b_q4
USAGE
}

log_info() {
  printf '[sync] %s\n' "$1"
}

log_warn() {
  printf '[sync][WARN] %s\n' "$1" >&2
}

log_err() {
  printf '[sync][ERROR] %s\n' "$1" >&2
}

validate_safe_host() {
  local h="$1"
  local label="$2"
  if [[ ! "${h}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]]; then
    log_err "Invalid ${label} '${h}': must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$."
    exit 2
  fi
}

validate_safe_model_name() {
  local name="$1"
  if [[ -z "${name}" || "${name}" == "." || "${name}" == ".." || ! "${name}" =~ ^[A-Za-z0-9._-]+$ ]]; then
    log_err "Unsafe model directory name '${name}'."
    exit 2
  fi
}

# Parse CLI flags
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --skip-models)
      SKIP_MODELS=1
      shift
      ;;
    --skip-build)
      SKIP_BUILD=1
      shift
      ;;
    --host)
      if [[ $# -lt 2 ]]; then
        log_err "--host requires an SSH host argument."
        exit 2
      fi
      TARGET_HOST="$2"
      shift 2
      ;;
    --host=*)
      TARGET_HOST="${1#--host=}"
      shift
      ;;
    --model-host)
      if [[ $# -lt 2 ]]; then
        log_err "--model-host requires ai2 or ai3."
        exit 2
      fi
      MODEL_HOST="$2"
      shift 2
      ;;
    --model-host=*)
      MODEL_HOST="${1#--model-host=}"
      shift
      ;;
    --model-dir)
      if [[ $# -lt 2 ]]; then
        log_err "--model-dir requires a path argument."
        exit 2
      fi
      MODEL_DIR="$2"
      shift 2
      ;;
    --model-dir=*)
      MODEL_DIR="${1#--model-dir=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log_err "Unknown option: $1"
      usage >&2
      exit 2
      ;;
  esac
done

validate_safe_host "${TARGET_HOST}" "--host"
case "${MODEL_HOST}" in
  auto|ai2|ai3) ;;
  *)
    log_err "Invalid --model-host '${MODEL_HOST}': expected 'ai2' or 'ai3'."
    exit 2
    ;;
esac

if [[ -n "${MODEL_DIR}" && "${MODEL_DIR}" == *".."* ]]; then
  log_err "Path traversal ('..') is not allowed in --model-dir: ${MODEL_DIR}"
  exit 2
fi

ssh_host_reachable() {
  local host="$1"
  local probe=""
  probe="$(ssh "${SSH_OPTS[@]}" "${host}" 'echo ok' 2>/dev/null || true)"
  [[ "${probe}" == "ok" ]]
}

remote_dir_exists() {
  local host="$1"
  local dir_path="$2"
  ssh "${SSH_OPTS[@]}" "${host}" "python3 -c 'import pathlib, sys; raise SystemExit(0 if pathlib.Path(sys.argv[1]).expanduser().is_dir() else 1)' $(printf '%q' "${dir_path}")" 2>/dev/null
}

normalize_remote_rsync_path() {
  local p="${1%/}"
  if [[ "${p}" == "~/"* ]]; then
    printf '%s' "${p#\~/}"
  elif [[ "${p}" == "~" ]]; then
    printf '%s' "."
  else
    printf '%s' "${p}"
  fi
}

remote_exec() {
  local cmd="$1"
  ssh "${SSH_OPTS[@]}" "${TARGET_HOST}" "${REMOTE_PATH_EXPORT}; ${cmd}"
}

build_rsync_base_args() {
  RSYNC_BASE_ARGS=(
    -az
    -e "${RSYNC_SSH}"
    --exclude=.git
    --exclude=.venv
    --exclude=.build
    --exclude=__pycache__
    --exclude=runs
    --exclude=.pytest_cache
    --exclude=.ruff_cache
    --exclude=.DS_Store
    --exclude='*.pyc'
  )
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    RSYNC_BASE_ARGS+=(-n -i)
  fi
}

# List valid Distil MLX checkpoint subdirs in a local directory (excluding diag_* / dummy_*)
list_local_distil_models() {
  local base_dir="$1"
  if [[ ! -d "${base_dir}" ]]; then
    return 0
  fi
  python3 - "${base_dir}" <<'PY'
import pathlib, sys

base = pathlib.Path(sys.argv[1])
if not base.is_dir():
    raise SystemExit(0)

def is_mlx_dir(p: pathlib.Path) -> bool:
    if not p.is_dir():
        return False
    if not (p / "config.json").is_file():
        return False
    return any(p.glob("*.safetensors"))

for entry in sorted(base.iterdir()):
    name = entry.name
    if not entry.is_dir():
        continue
    if not name.startswith("distil_"):
        continue
    if name.startswith(("diag_", "dummy_")):
        continue
    if is_mlx_dir(entry) or any(is_mlx_dir(sub) for sub in entry.rglob("*") if sub.is_dir()):
        print(str(entry))
PY
}

# List valid Distil MLX checkpoint dirs under ~/bip_distil_work/merged_distil on ai2/ai3
list_remote_merged_distil_models() {
  local host="$1"
  ssh "${SSH_OPTS[@]}" "${host}" 'python3 - <<'\''PY'\''
import pathlib

root = pathlib.Path.home() / "bip_distil_work" / "merged_distil"
if not root.is_dir():
    raise SystemExit(0)

def is_mlx_dir(p: pathlib.Path) -> bool:
    if not p.is_dir():
        return False
    if not (p / "config.json").is_file():
        return False
    return any(p.glob("*.safetensors"))

for entry in sorted(root.iterdir()):
    name = entry.name
    if not entry.is_dir():
        continue
    if name.startswith(("diag_", "dummy_")):
        continue
    if is_mlx_dir(entry) or any(is_mlx_dir(sub) for sub in entry.rglob("*") if sub.is_dir()):
        print(name)
PY' 2>/dev/null || true
}

# Select hero Distil MLX checkpoint path from a models directory (runs either locally or on target)
detect_hero_model_remote() {
  local host="$1"
  local remote_models_dir="$2"
  local preferred_name="${3:-}"
  ssh "${SSH_OPTS[@]}" "${host}" "python3 - $(printf '%q' "${remote_models_dir}") $(printf '%q' "${preferred_name}")" <<'PY' 2>/dev/null || true
import pathlib, sys

models_root = pathlib.Path(sys.argv[1]).expanduser()
preferred = sys.argv[2].strip()
if not models_root.is_dir():
    raise SystemExit(0)

skip_top = {"voices", "whisper-large-v3-turbo", "whisper-large-v3-turbo-processor"}

def is_mlx_checkpoint(p: pathlib.Path) -> bool:
    if not p.is_dir():
        return False
    if not (p / "config.json").is_file():
        return False
    return any(p.glob("*.safetensors"))

candidates: list[pathlib.Path] = []
for top in sorted(models_root.iterdir()):
    if not top.is_dir():
        continue
    n_low = top.name.lower()
    if top.name in skip_top or n_low.startswith(("whisper", "sherpa", "diag_", "dummy_")):
        continue
    if is_mlx_checkpoint(top):
        candidates.append(top)
    else:
        for sub in sorted(top.rglob("*")):
            if sub.is_dir() and is_mlx_checkpoint(sub):
                candidates.append(sub)

if not candidates:
    raise SystemExit(0)

def score(p: pathlib.Path) -> tuple[int, int, int, int, float]:
    rel = str(p.relative_to(models_root)).lower()
    pref_hit = 1 if (preferred and preferred.lower() in rel) else 0
    if "iter3" in rel:
        iter_rank = 4
    elif "iter2" in rel:
        iter_rank = 3
    elif "iter1" in rel:
        iter_rank = 2
    elif "smoke" in rel:
        iter_rank = 1
    else:
        iter_rank = 2 if "distil" in rel else 0

    if "qwen35_2b" in rel or "qwen3.5-2b" in rel or "qwen35-2b" in rel or "_2b" in rel or "-2b" in rel:
        size_rank = 3
    elif "1_7b" in rel or "1.7b" in rel or "1-7b" in rel:
        size_rank = 2
    elif "4b" in rel:
        size_rank = 1
    else:
        size_rank = 0

    if "q8" in rel or "8bit" in rel:
        quant_rank = 2
    elif "q4" in rel or "4bit" in rel:
        quant_rank = 1
    else:
        quant_rank = 0

    try:
        mtime = p.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (pref_hit, iter_rank, size_rank, quant_rank, mtime)

candidates.sort(key=score, reverse=True)
print(str(candidates[0]))
PY
}

# Inspect local voice assets & local/remote models (used for both live summary and offline --dry-run preview)
print_local_inventory_preview() {
  local wav_dir="${BIP_ROOT}/assets/voice_pack/${VOICE_ID}"
  local wav_count=0
  local wav_size="0B"
  if [[ -d "${wav_dir}" ]]; then
    wav_count="$(find "${wav_dir}" -maxdepth 1 -type f -name '*.wav' | wc -l | tr -d ' ')"
    wav_size="$(du -sh "${wav_dir}" 2>/dev/null | awk '{print $1}')"
  fi

  local emb_file="${BIP_ROOT}/models/voices/${VOICE_ID}.safetensors"
  local emb_status="missing locally"
  if [[ -f "${emb_file}" ]]; then
    local emb_bytes
    emb_bytes="$(wc -c < "${emb_file}" | tr -d ' ')"
    emb_status="present (${emb_bytes} B)"
  fi

  echo "=== Bip Sync Inventory Preview (${BIP_ROOT} -> ${TARGET_HOST}:${REMOTE_DIR_TILDE}) ==="
  echo "  Code & proofs:   core/ distil/ swift/ overlay/ scripts/ tests/ docs/ out/ pyproject.toml Makefile README.md"
  echo "  Voice manifest:  assets/voice_pack/${VOICE_ID}/manifest.json"
  echo "  Voice WAV pack:  ${wav_count} clips (${wav_size}) in assets/voice_pack/${VOICE_ID}/"
  echo "  Voice embedding: models/voices/${VOICE_ID}.safetensors [${emb_status}]"

  if [[ "${SKIP_MODELS}" -eq 1 ]]; then
    echo "  Distil models:   SKIPPED (--skip-models)"
  elif [[ -n "${MODEL_DIR}" ]]; then
    echo "  Distil models:   explicit --model-dir=${MODEL_DIR}"
  else
    local local_models=""
    local_models="$(list_local_distil_models "${BIP_ROOT}/models" || true)"
    if [[ -n "${local_models}" ]]; then
      echo "  Local MLX models:"
      while IFS= read -r mpath; do
        [[ -n "${mpath}" ]] && echo "    - ${mpath}"
      done <<< "${local_models}"
    else
      echo "  Local MLX models: none in ${BIP_ROOT}/models/distil_*"
    fi

    local hosts_to_check=()
    if [[ "${MODEL_HOST}" == "auto" ]]; then
      hosts_to_check=(ai2 ai3)
    else
      hosts_to_check=("${MODEL_HOST}")
    fi

    local mh
    for mh in "${hosts_to_check[@]}"; do
      if ssh_host_reachable "${mh}"; then
        local remote_models=""
        remote_models="$(list_remote_merged_distil_models "${mh}" || true)"
        if [[ -n "${remote_models}" ]]; then
          echo "  Remote MLX models (${mh}:~/bip_distil_work/merged_distil/):"
          while IFS= read -r mname; do
            [[ -n "${mname}" ]] && echo "    - ${mh}:~/bip_distil_work/merged_distil/${mname}"
          done <<< "${remote_models}"
        else
          echo "  Remote MLX models (${mh}): none staged in ~/bip_distil_work/merged_distil/"
        fi
      else
        echo "  Remote MLX models (${mh}): unreachable (3s SSH check)"
      fi
    done
  fi

  if [[ "${SKIP_BUILD}" -eq 1 ]]; then
    echo "  Swift rebuild:   SKIPPED (--skip-build)"
  else
    echo "  Swift rebuild:   Release BipOverlay + BipNative (re-sign /Applications/Bip.app with BipDevSign if in login keychain)"
  fi
  echo "  Stage verify:    .venv/bin/pytest -q tests/ && ./scripts/run_bip_stage.sh --check && .venv/bin/python scripts/verify_mbp_live.py --skip-online && stage_dashboard.py"
}

# Sync a remote model directory (`src_host:src_path`) -> `TARGET_HOST:remote_models_dir/model_name/`
sync_remote_model_to_target() {
  local src_host="$1"
  local src_path_raw="$2"
  local model_name="$3"
  local target_models_dir="$4"

  validate_safe_host "${src_host}" "model host"
  validate_safe_model_name "${model_name}"
  local src_path
  src_path="$(normalize_remote_rsync_path "${src_path_raw}")"

  # Prefer direct target <- src_host rsync if target can SSH directly to src_host (faster LAN/Tailscale transfer)
  local target_can_reach_src=0
  if ssh "${SSH_OPTS[@]}" "${TARGET_HOST}" "ssh -o ConnectTimeout=3 -o BatchMode=yes $(printf '%q' "${src_host}") 'echo ok'" 2>/dev/null | grep -qx 'ok'; then
    target_can_reach_src=1
  fi

  if [[ "${target_can_reach_src}" -eq 1 ]]; then
    log_info "Direct rsync ${src_host}:${src_path}/ -> ${TARGET_HOST}:${target_models_dir}/${model_name}/"
    local dry_flag=""
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      dry_flag="-n -i"
    fi
    case "${dry_flag}" in
      "")
        remote_exec "mkdir -p $(printf '%q' "${target_models_dir}/${model_name}") && rsync -az --exclude='merged-hf/' -e 'ssh -o ConnectTimeout=5 -o BatchMode=yes' $(printf '%q' "${src_host}:${src_path}/") $(printf '%q' "${target_models_dir}/${model_name}/")"
        ;;
      "-n -i")
        remote_exec "mkdir -p $(printf '%q' "${target_models_dir}/${model_name}") && rsync -az --exclude='merged-hf/' -n -i -e 'ssh -o ConnectTimeout=5 -o BatchMode=yes' $(printf '%q' "${src_host}:${src_path}/") $(printf '%q' "${target_models_dir}/${model_name}/")"
        ;;
      *)
        log_err "Refused unexpected rsync dry_flag: ${dry_flag}"
        exit 2
        ;;
    esac
  else
    local stage_dir="${BIP_ROOT}/models/${model_name}"
    log_info "2-hop rsync ${src_host}:${src_path}/ -> local ${stage_dir}/ -> ${TARGET_HOST}:${target_models_dir}/${model_name}/"
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      rsync -az --exclude='merged-hf/' -n -i -e "${RSYNC_SSH}" "${src_host}:${src_path}/" "${stage_dir}/"
      log_info "[dry-run] Would then push ${stage_dir}/ -> ${TARGET_HOST}:${target_models_dir}/${model_name}/"
    else
      mkdir -p "${stage_dir}"
      rsync -az --exclude='merged-hf/' -e "${RSYNC_SSH}" "${src_host}:${src_path}/" "${stage_dir}/"
      remote_exec "mkdir -p $(printf '%q' "${target_models_dir}/${model_name}")"
      rsync -az --exclude='merged-hf/' -e "${RSYNC_SSH}" "${stage_dir}/" "${TARGET_HOST}:${target_models_dir}/${model_name}/"
    fi
  fi
}

# ============================================================================
# STEP 1: 3-second SSH reachability check
# ============================================================================
log_info "[1/6] Checking SSH reachability for '${TARGET_HOST}' (3s timeout)..."
if ! ssh_host_reachable "${TARGET_HOST}"; then
  echo ""
  echo "[ASLEEP] Host '${TARGET_HOST}' did not respond within 3s (likely asleep or offline)."
  echo ""
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    print_local_inventory_preview
    echo ""
    echo "[dry-run] Target '${TARGET_HOST}' is currently asleep; skipped remote rsync, build, and verification cleanly."
  else
    echo "Next step when you wake ${TARGET_HOST}:"
    echo "  1. Open the MacBook Pro lid and confirm Wi-Fi / Tailscale is connected."
    echo "  2. Re-run: ./scripts/sync_to_mbp.sh"
  fi
  exit 0
fi

REMOTE_HOME="$(remote_exec 'printf %s "$HOME"')"
if [[ -z "${REMOTE_HOME}" ]]; then
  log_err "Could not resolve remote \$HOME on '${TARGET_HOST}'."
  exit 1
fi
REMOTE_ROOT="${REMOTE_HOME}/Projects/bip"
REMOTE_MODELS_DIR="${REMOTE_ROOT}/models"
log_info "[1/6] '${TARGET_HOST}' is reachable (remote root: ${REMOTE_ROOT})."

if [[ "${DRY_RUN}" -eq 1 ]]; then
  print_local_inventory_preview
  echo ""
  log_info "Running live rsync dry-run against ${TARGET_HOST}:${REMOTE_ROOT}..."
fi

build_rsync_base_args

# ============================================================================
# STEP 2: Sync latest Bip code + eval proofs + stage dashboard
# ============================================================================
log_info "[2/6] Syncing Bip code, tests, docs, eval proofs, stage dashboard & voice manifest..."
if [[ "${DRY_RUN}" -eq 0 ]]; then
  remote_exec "mkdir -p $(printf '%q' "${REMOTE_ROOT}/assets/voice_pack/${VOICE_ID}") $(printf '%q' "${REMOTE_ROOT}/models/voices")"
fi

SYNC_ITEMS=(
  core
  distil
  swift
  overlay
  scripts
  tests
  docs
  out
  pyproject.toml
  Makefile
  README.md
)

EXISTING_ITEMS=()
for item in "${SYNC_ITEMS[@]}"; do
  if [[ -e "${BIP_ROOT}/${item}" ]]; then
    EXISTING_ITEMS+=("${BIP_ROOT}/${item}")
  else
    log_warn "Local path missing, skipping: ${item}"
  fi
done

if [[ "${#EXISTING_ITEMS[@]}" -gt 0 ]]; then
  rsync "${RSYNC_BASE_ARGS[@]}" "${EXISTING_ITEMS[@]}" "${TARGET_HOST}:${REMOTE_ROOT}/"
fi

VOICE_MANIFEST="${BIP_ROOT}/assets/voice_pack/${VOICE_ID}/manifest.json"
if [[ -f "${VOICE_MANIFEST}" ]]; then
  rsync "${RSYNC_BASE_ARGS[@]}" "${VOICE_MANIFEST}" "${TARGET_HOST}:${REMOTE_ROOT}/assets/voice_pack/${VOICE_ID}/"
else
  log_warn "Voice pack manifest not found locally: ${VOICE_MANIFEST}"
fi

# ============================================================================
# STEP 3: Sync custom Playful Best Friend (CUBXfiuKCI89YAL4) studio audio assets
# ============================================================================
log_info "[3/6] Syncing custom Gradium Studio voice '${VOICE_ID}' (WAV pack + offline Phonon .safetensors)..."
VOICE_WAV_DIR="${BIP_ROOT}/assets/voice_pack/${VOICE_ID}"
if [[ -d "${VOICE_WAV_DIR}" ]]; then
  WAV_COUNT="$(find "${VOICE_WAV_DIR}" -maxdepth 1 -type f -name '*.wav' | wc -l | tr -d ' ')"
  if [[ "${WAV_COUNT}" -gt 0 ]]; then
    log_info "Syncing ${WAV_COUNT} studio WAV clips (${VOICE_ID}) -> ${TARGET_HOST}:${REMOTE_ROOT}/assets/voice_pack/${VOICE_ID}/"
    rsync "${RSYNC_BASE_ARGS[@]}" --include='*.wav' --exclude='*' "${VOICE_WAV_DIR}/" "${TARGET_HOST}:${REMOTE_ROOT}/assets/voice_pack/${VOICE_ID}/"
  else
    log_warn "No .wav files found in ${VOICE_WAV_DIR}; skipping WAV sync."
  fi
else
  log_warn "Voice pack directory not found locally: ${VOICE_WAV_DIR}"
fi

VOICE_EMB="${BIP_ROOT}/models/voices/${VOICE_ID}.safetensors"
if [[ -f "${VOICE_EMB}" ]]; then
  log_info "Syncing offline Phonon voice embedding (${VOICE_ID}.safetensors) -> ${TARGET_HOST}:${REMOTE_ROOT}/models/voices/"
  rsync "${RSYNC_BASE_ARGS[@]}" "${VOICE_EMB}" "${TARGET_HOST}:${REMOTE_ROOT}/models/voices/"
else
  log_warn "Offline Phonon embedding not found locally (${VOICE_EMB}); skipping cleanly."
fi

# ============================================================================
# STEP 4: Sync winning Distil-Labs-trained MLX Q4/Q8 models
# ============================================================================
SYNCED_MODEL_COUNT=0
PREFERRED_MODEL_NAME=""

if [[ "${SKIP_MODELS}" -eq 1 ]]; then
  log_info "[4/6] Skipping Distil MLX model sync (--skip-models)."
else
  log_info "[4/6] Checking for merged Distil-Labs MLX Q4/Q8 checkpoints..."

  if [[ -n "${MODEL_DIR}" ]]; then
    if [[ -d "${MODEL_DIR}" ]]; then
      MODEL_ABS="$(cd "${MODEL_DIR}" && pwd)"
      MODEL_NAME="$(basename "${MODEL_ABS}")"
      validate_safe_model_name "${MODEL_NAME}"
      PREFERRED_MODEL_NAME="${MODEL_NAME}"
      log_info "Syncing local --model-dir ${MODEL_ABS}/ -> ${TARGET_HOST}:${REMOTE_MODELS_DIR}/${MODEL_NAME}/"
      if [[ "${DRY_RUN}" -eq 0 ]]; then
        remote_exec "mkdir -p $(printf '%q' "${REMOTE_MODELS_DIR}/${MODEL_NAME}")"
      fi
      rsync "${RSYNC_BASE_ARGS[@]}" "${MODEL_ABS}/" "${TARGET_HOST}:${REMOTE_MODELS_DIR}/${MODEL_NAME}/"
      SYNCED_MODEL_COUNT=$((SYNCED_MODEL_COUNT + 1))
    elif [[ "${MODEL_DIR}" == *:* ]]; then
      SRC_HOST="${MODEL_DIR%%:*}"
      SRC_PATH="${MODEL_DIR#*:}"
      MODEL_NAME="$(basename "${SRC_PATH%/}")"
      validate_safe_host "${SRC_HOST}" "--model-dir host"
      validate_safe_model_name "${MODEL_NAME}"
      PREFERRED_MODEL_NAME="${MODEL_NAME}"
      if ssh_host_reachable "${SRC_HOST}"; then
        if ! remote_dir_exists "${SRC_HOST}" "${SRC_PATH%/}"; then
          log_err "Remote --model-dir '${SRC_HOST}:${SRC_PATH%/}' does not exist."
          exit 1
        fi
        sync_remote_model_to_target "${SRC_HOST}" "${SRC_PATH%/}" "${MODEL_NAME}" "${REMOTE_MODELS_DIR}"
        SYNCED_MODEL_COUNT=$((SYNCED_MODEL_COUNT + 1))
      else
        log_err "Model host '${SRC_HOST}' is unreachable (3s SSH check)."
        exit 1
      fi
    else
      # Treat as a remote path on --model-host (or check ai2 then ai3)
      SEARCH_HOSTS=()
      if [[ "${MODEL_HOST}" == "auto" ]]; then
        SEARCH_HOSTS=(ai2 ai3)
      else
        SEARCH_HOSTS=("${MODEL_HOST}")
      fi
      FOUND_REMOTE=0
      for mh in "${SEARCH_HOSTS[@]}"; do
        if ssh_host_reachable "${mh}" && remote_dir_exists "${mh}" "${MODEL_DIR%/}"; then
          MODEL_NAME="$(basename "${MODEL_DIR%/}")"
          validate_safe_model_name "${MODEL_NAME}"
          PREFERRED_MODEL_NAME="${MODEL_NAME}"
          sync_remote_model_to_target "${mh}" "${MODEL_DIR%/}" "${MODEL_NAME}" "${REMOTE_MODELS_DIR}"
          SYNCED_MODEL_COUNT=$((SYNCED_MODEL_COUNT + 1))
          FOUND_REMOTE=1
          break
        fi
      done
      if [[ "${FOUND_REMOTE}" -ne 1 ]]; then
        log_err "Requested --model-dir '${MODEL_DIR}' was not found locally or on ${SEARCH_HOSTS[*]}."
        exit 1
      fi
    fi
  else
    # 4a. Auto-detect local Distil checkpoints in build/bip/models/distil_*
    LOCAL_MODELS="$(list_local_distil_models "${BIP_ROOT}/models" || true)"
    if [[ -n "${LOCAL_MODELS}" ]]; then
      while IFS= read -r local_mpath; do
        [[ -z "${local_mpath}" ]] && continue
        mname="$(basename "${local_mpath}")"
        validate_safe_model_name "${mname}"
        log_info "Syncing local Distil MLX checkpoint ${mname} -> ${TARGET_HOST}:${REMOTE_MODELS_DIR}/${mname}/"
        if [[ "${DRY_RUN}" -eq 0 ]]; then
          remote_exec "mkdir -p $(printf '%q' "${REMOTE_MODELS_DIR}/${mname}")" < /dev/null
        fi
        rsync "${RSYNC_BASE_ARGS[@]}" "${local_mpath}/" "${TARGET_HOST}:${REMOTE_MODELS_DIR}/${mname}/" < /dev/null
        SYNCED_MODEL_COUNT=$((SYNCED_MODEL_COUNT + 1))
      done <<< "${LOCAL_MODELS}"
    fi

    # 4b. Auto-detect merged Distil checkpoints on ai2 / ai3
    REMOTE_HOSTS=()
    if [[ "${MODEL_HOST}" == "auto" ]]; then
      REMOTE_HOSTS=(ai2 ai3)
    else
      REMOTE_HOSTS=("${MODEL_HOST}")
    fi

    for mh in "${REMOTE_HOSTS[@]}"; do
      if ! ssh_host_reachable "${mh}"; then
        log_warn "Model host '${mh}' unreachable (3s SSH check); skipping."
        continue
      fi
      REMOTE_MODEL_NAMES="$(list_remote_merged_distil_models "${mh}" || true)"
      if [[ -z "${REMOTE_MODEL_NAMES}" ]]; then
        log_info "No merged Distil checkpoints staged yet on ${mh}:~/bip_distil_work/merged_distil/."
        continue
      fi
      while IFS= read -r mname; do
        [[ -z "${mname}" ]] && continue
        validate_safe_model_name "${mname}"
        sync_remote_model_to_target "${mh}" "~/bip_distil_work/merged_distil/${mname}" "${mname}" "${REMOTE_MODELS_DIR}" < /dev/null
        SYNCED_MODEL_COUNT=$((SYNCED_MODEL_COUNT + 1))
      done <<< "${REMOTE_MODEL_NAMES}"
    done

    if [[ "${SYNCED_MODEL_COUNT}" -eq 0 ]]; then
      log_info "No merged Distil MLX checkpoints staged yet locally or on ${REMOTE_HOSTS[*]}; skipping cleanly."
    fi
  fi
fi

# ============================================================================
# STEP 5: Rebuild Release Swift binaries (`BipNative` + `BipOverlay`) on target
# ============================================================================
if [[ "${SKIP_BUILD}" -eq 1 ]]; then
  log_info "[5/6] Skipping Swift release builds & Bip.app signing (--skip-build)."
elif [[ "${DRY_RUN}" -eq 1 ]]; then
  log_info "[5/6] [dry-run] Would rebuild Release BipOverlay + BipNative on ${TARGET_HOST} and re-sign /Applications/Bip.app if 'BipDevSign' is in login keychain."
else
  log_info "[5/6] Building Release BipOverlay on ${TARGET_HOST}..."
  remote_exec "cd $(printf '%q' "${REMOTE_ROOT}/overlay") && swift build -c release"

  log_info "[5/6] Checking for 'BipDevSign' signing identity on ${TARGET_HOST}..."
  if remote_exec 'security find-identity -v -p codesigning | grep -Fq '\''"BipDevSign"'\'''; then
    log_info "[5/6] 'BipDevSign' found — building Release BipNative and re-signing /Applications/Bip.app cleanly (TCC grants preserved)..."
    remote_exec "cd $(printf '%q' "${REMOTE_ROOT}") && ./scripts/sign_and_bundle.sh"
  else
    log_warn "'BipDevSign' certificate not found in ${TARGET_HOST} login keychain; building BipNative release binary only without touching /Applications/Bip.app (preserves existing TCC grants)."
    remote_exec "cd $(printf '%q' "${REMOTE_ROOT}/swift") && swift build -c release --product BipNative"
  fi
fi

# ============================================================================
# STEP 6: Verify full stage readiness on target & print hero launch command
# ============================================================================
if [[ "${DRY_RUN}" -eq 1 ]]; then
  log_info "[6/6] [dry-run] Would verify on ${TARGET_HOST}:"
  echo "  - .venv/bin/pytest -q tests/"
  echo "  - ./scripts/run_bip_stage.sh --check"
  echo "  - .venv/bin/python scripts/verify_mbp_live.py --skip-online"
  echo "  - .venv/bin/python scripts/stage_dashboard.py --out out/stage_dashboard.html"
else
  log_info "[6/6] Running full stage verification on ${TARGET_HOST}..."

  log_info "  -> Running pytest suite..."
  remote_exec "cd $(printf '%q' "${REMOTE_ROOT}") && .venv/bin/pytest -q tests/"

  log_info "  -> Running stage preflight check..."
  remote_exec "cd $(printf '%q' "${REMOTE_ROOT}") && ./scripts/run_bip_stage.sh --check"

  log_info "  -> Running live hardware verification (--skip-online)..."
  remote_exec "cd $(printf '%q' "${REMOTE_ROOT}") && .venv/bin/python scripts/verify_mbp_live.py --skip-online"

  log_info "  -> Regenerating offline ClickHouse chDB stage dashboard..."
  remote_exec "cd $(printf '%q' "${REMOTE_ROOT}") && .venv/bin/python scripts/stage_dashboard.py --out out/stage_dashboard.html"
fi

HERO_MODEL_PATH="$(detect_hero_model_remote "${TARGET_HOST}" "${REMOTE_MODELS_DIR}" "${PREFERRED_MODEL_NAME}")"

echo ""
echo "============================================================================"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "Bip Sync Dry-Run Complete (${TARGET_HOST}:${REMOTE_ROOT})"
else
  echo "Bip Stage Sync & Verification Complete (${TARGET_HOST}:${REMOTE_ROOT})"
fi
echo "============================================================================"
if [[ -n "${HERO_MODEL_PATH}" ]]; then
  echo "Detected Hero Distil MLX Model: ${HERO_MODEL_PATH}"
  echo ""
  echo "1-Line Stage Launch Command (run on ${TARGET_HOST}, Wi-Fi OFF):"
  echo "  cd ~/Projects/bip && ./scripts/run_bip_stage.sh --offline --model \"${HERO_MODEL_PATH}\""
else
  echo "Detected Hero Distil MLX Model: (none staged yet — using cached Qwen3.5-2B-4bit)"
  echo ""
  echo "1-Line Stage Launch Command (run on ${TARGET_HOST}, Wi-Fi OFF):"
  echo "  cd ~/Projects/bip && ./scripts/run_bip_stage.sh --offline"
fi
echo ""
echo "Optional Stage Dashboard (offline projector view on ${TARGET_HOST}):"
echo "  open ~/Projects/bip/out/stage_dashboard.html"
echo "============================================================================"
