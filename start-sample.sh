#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$ROOT_DIR/app"
ENGINE_DIR="$ROOT_DIR/engine"
BIP_DIR="$ROOT_DIR/bip"
BUDDY_UI_DIR="$ROOT_DIR/buddy-ui"
MODEL_CACHE_DIR="${PLOV_MODEL_DIR:-$HOME/.cache/plov-models}"
MODEL_8B_CACHE_DIR="${PLOV_8B_MODEL_DIR:-$HOME/.cache/plov/models}"
DEFAULT_MODEL_2B="$MODEL_CACHE_DIR/Qwen3.5-2B-Q4_K_M.gguf"
DEFAULT_MODEL_4B="$MODEL_CACHE_DIR/Qwen3.5-4B-Q4_K_M.gguf"
DEFAULT_MODEL_8B="$MODEL_8B_CACHE_DIR/Qwen3-8B-Q4_K_M.gguf"
FALLBACK_MODEL_08B="$MODEL_CACHE_DIR/Qwen3.5-0.8B-Q4_K_M.gguf"
MODEL_2B_URL="https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf"
MODEL_8B_URL="${PLOV_8B_MODEL_URL:-https://huggingface.co/unsloth/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf}"
MODEL_PATH="${PLOV_MODEL_PATH:-}"
MODEL_8B_PATH="${PLOV_8B_MODEL_PATH:-}"
MODEL_8B_PORT="${PLOV_8B_PORT:-8081}"
# On 16 GB Macs (e.g. M1 Pro), keep 8B strictly lazy and reclaim its ~5 GB sooner after Teach/Plan turns.
if [[ -z "${PLOV_8B_IDLE_UNLOAD_SEC:-}" ]]; then
    TOTAL_RAM_GB="$(( $(sysctl -n hw.memsize 2>/dev/null || echo 34359738368) / 1073741824 ))"
    if [[ "$TOTAL_RAM_GB" -le 18 ]]; then
        MODEL_8B_IDLE_UNLOAD_SEC="120"
    else
        MODEL_8B_IDLE_UNLOAD_SEC="300"
    fi
else
    MODEL_8B_IDLE_UNLOAD_SEC="$PLOV_8B_IDLE_UNLOAD_SEC"
fi
TRAINED_MODEL_PATH="${BIB_TRAINED_MODEL_PATH:-${PLOV_TRAINED_MODEL_PATH:-}}"
TRAINED_LORA_PATH="${BIB_TRAINED_LORA_PATH:-${PLOV_TRAINED_LORA_PATH:-}}"
DISABLE_DEFAULT_LORA="${BIB_DISABLE_DEFAULT_LORA:-0}"
TRAINED_PORT="${BIB_TRAINED_PORT:-${PLOV_TRAINED_PORT:-8082}}"
COMPARE_MODE="${BIB_COMPARE_MODE:-0}"
SPICY_MODE="${PLOV_SPICY_MODE:-1}"
AX_BACKEND="${PLOV_AX_BACKEND:-plov-ax}"
VOICE_ENABLED="${PLOV_VOICE_ENABLED:-1}"
VOICE_MODE="${PLOV_VOICE_MODE:-offline_phonon}"
LAUNCH_APP="${PLOV_LAUNCH_APP:-1}"
LAUNCH_UI="${PLOV_LAUNCH_UI:-1}"
BIP_HARNESS="${PLOV_BIP_HARNESS:-1}"
BIP_DOWNLOAD="${PLOV_BIP_DOWNLOAD:-1}"
BIP_OVERLAY="${PLOV_BIP_OVERLAY:-1}"
BIP_RELEASE_REPO="${BIP_RELEASE_REPO:-B0yko/bip}"
BIP_RELEASE_URL="${BIP_RELEASE_URL:-https://github.com/B0yko/bip/releases/download/models-iter5}"
BIP_CACHE_DIR="$HOME/Library/Caches/Bip"
BIP_NATIVE_SOCK="${BIP_NATIVE_SOCK:-$BIP_CACHE_DIR/native.sock}"
BIP_UI_SOCK="${BIP_UI_SOCK:-$BIP_CACHE_DIR/ui.sock}"
AUTO_DOWNLOAD_2B=0
AUTO_DOWNLOAD_8B=0

for arg in "$@"; do
    case "$arg" in
        --no-app)
            LAUNCH_APP=0
            ;;
        --no-ui)
            LAUNCH_UI=0
            ;;
        --download-2b)
            AUTO_DOWNLOAD_2B=1
            ;;
        --download-8b)
            AUTO_DOWNLOAD_8B=1
            ;;
        --clean)
            SPICY_MODE=0
            ;;
        --compare)
            COMPARE_MODE=1
            ;;
        -h|--help)
            cat <<'EOF'
Usage: ./start-sample.sh [--no-app] [--no-ui] [--download-2b] [--download-8b] [--clean] [--compare]

Starts the 100% local BIP Mac prototype stack on 127.0.0.1:
  1. llama-server (:8080) with always-warm fast Qwen3.5-2B GGUF + JSON-schema grammar
  2. Deep ~8B tier (:8081, started by engine/router.py: prewarmed for chat on Macs with >= 24 GB RAM,
     otherwise on demand; thinks with a bounded budget for Teach Mode and multi-step plans)
  3. plov-ax native macOS AX capture + AXPress helper
  4. BIP FastAPI + WebSocket engine (:8765) with BIP persona (Spicy ON by default)
  5. buddy-ui (:5173, unless --no-ui)
  6. BIP native macOS overlay + hotkey (Option+Space / Option+Cmd+P) + Approval Card (unless --no-app)

Environment overrides:
  PLOV_MODEL_PATH          Explicit 2B GGUF file path
  PLOV_MODEL_DIR           Fast model cache directory (default: ~/.cache/plov-models)
  PLOV_8B_MODEL_PATH       Explicit deep-tier GGUF (default: Qwen3.5-4B + newest BIP 4B LoRA, lazy on :8081)
  PLOV_8B_LORA_PATH        Explicit deep-tier LoRA (default: newest bib-qwen3.5-4b-r*/bib-4b-r* adapter)
  PLOV_DEEP_ALLOW_OVER_4B  0 (default: deep tier stays <= 4B) | 1 (allow an 8B/9B base)
  PLOV_8B_PORT             Lazy 8B llama-server port (default: 8081)
  PLOV_8B_IDLE_UNLOAD_SEC  Seconds before idle 8B tier unloads to free RAM (default: 300)
  PLOV_CHAT_TIER           auto (default: warm 8B for chat, instant 2B fallback) | 2b | 8b
  PLOV_8B_THINKING_BUDGET  Per-request 8B planner thinking tokens (default: 96)
  PLOV_SPICY_MODE          1 (default, Spicy ON) | 0 (Jury-Safe Clean mode)
  PLOV_AX_BACKEND          plov-ax (default) | auto | agent-desktop
  PLOV_VOICE_ENABLED       1 (default, ON) | 0 (muted)
  PLOV_VOICE_MODE          offline_phonon (default) | auto | online_gradium
  PLOV_LAUNCH_APP          1 (default) | 0
  PLOV_LAUNCH_UI           1 (default) | 0
  PLOV_BIP_HARNESS         1 (default: BipNative + Bip daemon executor from bip/) | 0
  PLOV_EXECUTOR            auto (default: Bip harness when up) | bip | plov
  BIP_MODEL_DIR            Explicit Distil MLX executor dir (default: Iter 5 2B, Q4 on <=16 GB, Q8 above)
  PLOV_BIP_DOWNLOAD        1 (default: fetch the Iter 5 2B MLX executor when missing: Q4 ~1.1 GB on 16 GB, Q8 ~2.0 GB on >= 24 GB; SHA256-checked) | 0
  PLOV_BIP_OVERLAY         1 (default: Andrii's BipOverlay draws pointing, highlights and mascot states) | 0
EOF
            exit 0
            ;;
        *)
            echo "[plov] Unknown option: $arg (use --help for usage)"
            exit 1
            ;;
    esac
done

LLAMA_BIN="${PLOV_LLAMA_BIN:-/opt/homebrew/bin/llama-server}"
LLAMA_PORT="${PLOV_LLAMA_PORT:-8080}"
ENGINE_PORT="${PLOV_ENGINE_PORT:-8765}"
UI_PORT="${PLOV_UI_PORT:-5173}"

PIDS=()

cleanup() {
    echo ""
    echo "[plov] Shutting down local services..."
    for pid in "${PIDS[@]:-}"; do
        if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
        fi
    done
    wait 2>/dev/null || true
    echo "[plov] Stopped cleanly."
}
trap cleanup EXIT INT TERM

# Optional one-flag download of base Qwen3.5-2B (~1.28 GB Q4_K_M)
if [[ "$AUTO_DOWNLOAD_2B" == "1" && ! -f "$DEFAULT_MODEL_2B" ]]; then
    mkdir -p "$MODEL_CACHE_DIR"
    echo "[plov] Downloading base Qwen3.5-2B-Q4_K_M.gguf (~1.28 GB)..."
    curl -fL -C - --progress-bar -o "${DEFAULT_MODEL_2B}.part" "$MODEL_2B_URL" \
        && mv "${DEFAULT_MODEL_2B}.part" "$DEFAULT_MODEL_2B"
fi

# Optional one-flag download of ~8B Qwen GGUF (~5 GB Q4_K_M) with >= 7 GB free-disk guard
if [[ "$AUTO_DOWNLOAD_8B" == "1" && ! -f "$DEFAULT_MODEL_8B" ]]; then
    mkdir -p "$MODEL_8B_CACHE_DIR"
    FREE_KB="$(df -k "$MODEL_8B_CACHE_DIR" | awk 'NR==2 {print $4}')"
    MIN_FREE_KB=$((7 * 1024 * 1024))
    if [[ -n "$FREE_KB" && "$FREE_KB" -ge "$MIN_FREE_KB" ]]; then
        echo "[plov] Downloading Qwen3-8B-Q4_K_M.gguf (~5.0 GB) into $MODEL_8B_CACHE_DIR..."
        curl -fL -C - --progress-bar -o "${DEFAULT_MODEL_8B}.part" "$MODEL_8B_URL" \
            && mv "${DEFAULT_MODEL_8B}.part" "$DEFAULT_MODEL_8B"
    else
        echo "[plov] Skipping 8B download: less than 7 GB free disk space; falling back to always-warm 2B."
    fi
fi

# Auto-discover optional lazy 8B GGUF (never starts at boot; engine/router.py spawns on demand).
# Explicitly exclude LoRA / adapter GGUFs so a trained 8B adapter is never launched as a base model.
# Judging rule: every default model is <= 4B. The deep tier (chat, multi-step planner, Teach) is our
# trained 4B: Qwen3.5-4B plus the newest BIP 4B Distil LoRA, which engine/router.py attaches on spawn.
# An 8B/9B base is only used with PLOV_DEEP_ALLOW_OVER_4B=1 or an explicit PLOV_8B_MODEL_PATH.
if [[ -z "$MODEL_8B_PATH" || ! -f "$MODEL_8B_PATH" ]]; then
    FOUND_8B="$(find "$MODEL_CACHE_DIR" "$MODEL_8B_CACHE_DIR" -maxdepth 2 -type f -iname '*qwen3.5*4b*.gguf' ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    if [[ -z "$FOUND_8B" && "${PLOV_DEEP_ALLOW_OVER_4B:-0}" == "1" ]]; then
        FOUND_8B="$(find "$MODEL_8B_CACHE_DIR" "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*8b*.gguf' -o -iname '*qwen3*8b*.gguf' -o -iname '*8b*.gguf' \) ! -iname '*0.8b*' ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    fi
    if [[ -n "$FOUND_8B" ]]; then
        MODEL_8B_PATH="$FOUND_8B"
    fi
fi

# 1. Verify / auto-discover local base GGUF model (prefers cached 2B -> 4B -> 0.8B; never picks LoRA adapters)
if [[ -z "$MODEL_PATH" || ! -f "$MODEL_PATH" ]]; then
    FOUND_2B="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*2b*.gguf' -o -iname '*qwen3*1.7b*.gguf' -o -iname '*2b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    FOUND_4B="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*4b*.gguf' -o -iname '*qwen3*4b*.gguf' -o -iname '*4b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    if [[ -n "$FOUND_2B" ]]; then
        MODEL_PATH="$FOUND_2B"
    elif [[ -n "$FOUND_4B" ]]; then
        MODEL_PATH="$FOUND_4B"
    elif [[ -f "$FALLBACK_MODEL_08B" ]]; then
        MODEL_PATH="$FALLBACK_MODEL_08B"
    else
        FOUND_ANY="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f -name '*.gguf' ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
        if [[ -n "$FOUND_ANY" ]]; then
            MODEL_PATH="$FOUND_ANY"
        else
            echo "[plov] ERROR: No local GGUF model found in $MODEL_CACHE_DIR"
            echo "[plov] Download base Qwen3.5-2B (~1.28 GB Q4_K_M) automatically via:"
            echo "  ./start-sample.sh --download-2b"
            echo "[plov] Or manually:"
            echo "  mkdir -p \"$MODEL_CACHE_DIR\" && curl -fL -o \"$DEFAULT_MODEL_2B\" \"$MODEL_2B_URL\""
            exit 1
        fi
    fi
fi

MODEL_BASENAME="$(basename "$MODEL_PATH")"
MODEL_SIZE_TAG=""
if echo "$MODEL_BASENAME" | grep -qiE '(^|[^0-9])2b([^a-z0-9]|$)'; then
    MODEL_TIER="2B (primary)"
    MODEL_SIZE_TAG="2b"
elif echo "$MODEL_BASENAME" | grep -qiE '(^|[^0-9])4b([^a-z0-9]|$)'; then
    MODEL_TIER="4B"
    MODEL_SIZE_TAG="4b"
elif echo "$MODEL_BASENAME" | grep -qiE '0\.8b'; then
    MODEL_TIER="0.8B (fallback)"
    MODEL_SIZE_TAG="0.8b"
else
    MODEL_TIER="local"
fi

# Auto-discover matching Distil-trained LoRA adapter for the chosen base model tier.
# Wired as the default local model on :8080 (with dynamic scale 0.0/1.0 toggling for Compare Mode).
DEFAULT_LORA_PATH=""
if [[ "$DISABLE_DEFAULT_LORA" != "1" ]]; then
    if [[ -n "$TRAINED_LORA_PATH" && -f "$TRAINED_LORA_PATH" ]]; then
        DEFAULT_LORA_PATH="$TRAINED_LORA_PATH"
    elif [[ -n "$MODEL_SIZE_TAG" ]]; then
        if [[ -f "$MODEL_CACHE_DIR/bib-distil-${MODEL_SIZE_TAG}-lora.gguf" ]]; then
            DEFAULT_LORA_PATH="$MODEL_CACHE_DIR/bib-distil-${MODEL_SIZE_TAG}-lora.gguf"
        else
            DEFAULT_LORA_PATH="$(find "$MODEL_CACHE_DIR" "$MODEL_CACHE_DIR/adapters" -maxdepth 1 -type f -iname "*${MODEL_SIZE_TAG}*distil*lora*.gguf" ! -name '*.part' 2>/dev/null | sort -r | head -n 1 || true)"
            if [[ -z "$DEFAULT_LORA_PATH" ]]; then
                DEFAULT_LORA_PATH="$(find "$MODEL_CACHE_DIR" "$MODEL_CACHE_DIR/adapters" -maxdepth 1 -type f -iname "*${MODEL_SIZE_TAG}*r2*lora*.gguf" ! -name '*.part' 2>/dev/null | sort -r | head -n 1 || true)"
            fi
        fi
    fi
fi
if [[ -n "$DEFAULT_LORA_PATH" && -z "$TRAINED_LORA_PATH" ]]; then
    TRAINED_LORA_PATH="$DEFAULT_LORA_PATH"
fi

if [[ "$AX_BACKEND" == "plov-ax" ]]; then
    ACTIVE_AX_BACKEND="plov-ax (native batched AX + AXPress)"
elif command -v agent-desktop >/dev/null 2>&1; then
    ACTIVE_AX_BACKEND="agent-desktop (primary) + plov-ax (AXPress fallback)"
else
    ACTIVE_AX_BACKEND="plov-ax (native batched AX + AXPress)"
fi

if [[ ! -x "$LLAMA_BIN" ]]; then
    echo "[plov] ERROR: llama-server not found at $LLAMA_BIN (install via: brew install llama.cpp)"
    exit 1
fi

# 2. Ensure plov-ax and plov-caption Swift binaries are compiled
mkdir -p "$ENGINE_DIR/bin"
if [[ ! -x "$ENGINE_DIR/bin/plov-ax" || "$ENGINE_DIR/ax_helper.swift" -nt "$ENGINE_DIR/bin/plov-ax" ]]; then
    echo "[plov] Compiling engine/bin/plov-ax..."
    swiftc -O "$ENGINE_DIR/ax_helper.swift" -o "$ENGINE_DIR/bin/plov-ax"
fi
if [[ -f "$ENGINE_DIR/caption_renderer.swift" ]] && [[ ! -x "$ENGINE_DIR/bin/plov-caption" || "$ENGINE_DIR/caption_renderer.swift" -nt "$ENGINE_DIR/bin/plov-caption" ]]; then
    echo "[plov] Compiling engine/bin/plov-caption..."
    swiftc -O "$ENGINE_DIR/caption_renderer.swift" -o "$ENGINE_DIR/bin/plov-caption"
fi

# 2b. Fail fast with a clear message if required loopback ports are already occupied
check_port_free() {
    local port="$1"
    local label="$2"
    local env_var="$3"
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
        echo "[plov] ERROR: Port $port ($label) is already in use."
        echo "[plov] Stop the existing process or override via: $env_var=<free_port> ./start-sample.sh"
        exit 1
    fi
}
check_port_free "$LLAMA_PORT" "llama-server" "PLOV_LLAMA_PORT"
check_port_free "$ENGINE_PORT" "bip-engine" "PLOV_ENGINE_PORT"
if [[ "$LAUNCH_UI" == "1" && -f "$BUDDY_UI_DIR/package.json" ]]; then
    check_port_free "$UI_PORT" "buddy-ui" "PLOV_UI_PORT"
fi

# 3. Ensure Python 3.12 venv exists
if [[ ! -x "$ENGINE_DIR/.venv/bin/uvicorn" ]]; then
    echo "[plov] Creating Python 3.12 venv in engine/.venv..."
    (cd "$ENGINE_DIR" && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt)
fi

wait_for_http() {
    local url="$1"
    local label="$2"
    local max_tries="${3:-80}"
    for ((i = 1; i <= max_tries; i++)); do
        if curl -sf "$url" >/dev/null 2>&1; then
            echo "[plov] $label ready ($url)"
            return 0
        fi
        sleep 0.25
    done
    echo "[plov] ERROR: $label did not become ready at $url"
    return 1
}

# 4. Launch offline Metal llama-server on 127.0.0.1:8080 (with Distil LoRA when cached)
LLAMA_ARGS=(
    -m "$MODEL_PATH"
    --host 127.0.0.1
    --port "$LLAMA_PORT"
    -ngl 99
    --flash-attn on
    --offline
    --reasoning off
    --reasoning-budget 0
    --parallel 1
    -c 4096
    --log-disable
)
ENGINE_MODEL_DISPLAY="$(basename "$MODEL_PATH" .gguf)"
if [[ -n "$DEFAULT_LORA_PATH" && -f "$DEFAULT_LORA_PATH" ]]; then
    LLAMA_ARGS+=(--lora "$DEFAULT_LORA_PATH")
    ENGINE_MODEL_DISPLAY="$(basename "$DEFAULT_LORA_PATH" .gguf)"
    echo "[plov] Starting offline llama-server on 127.0.0.1:$LLAMA_PORT ($MODEL_BASENAME + $(basename "$DEFAULT_LORA_PATH"))..."
else
    echo "[plov] Starting offline llama-server on 127.0.0.1:$LLAMA_PORT ($MODEL_BASENAME)..."
fi
"$LLAMA_BIN" "${LLAMA_ARGS[@]}" >/tmp/plov-llama.log 2>&1 &
PIDS+=("$!")
wait_for_http "http://127.0.0.1:$LLAMA_PORT/health" "llama-server" 120

# 4b. Bip execution harness (bip/, by Andrii Boiko): BipNative native actions on native.sock and the
#     Bip daemon (21-tool Distil Iter 5 2B MLX executor + firewall) on ui.sock. The daemon stays quiet
#     (--no-tts): every spoken reply comes from BIP's own voice in the engine.
discover_bip_model() {
    if [[ -n "${BIP_MODEL_DIR:-}" ]]; then
        echo "$BIP_MODEL_DIR"
        return
    fi
    local mem_gb order candidate
    mem_gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
    if (( mem_gb >= 24 )); then order="q8-g64 q4-g64"; else order="q4-g64 q8-g64"; fi
    for candidate in $order; do
        if [[ -f "$BIP_DIR/models/distil_iter5_qwen35_2b/mlx/$candidate/config.json" ]]; then
            echo "$BIP_DIR/models/distil_iter5_qwen35_2b/mlx/$candidate"
            return
        fi
    done
}

# Andrii's Distil Iter 5 2B executor from the B0yko/bip models-iter5 release: Q8 (~2.0 GB) on Macs
# with >= 24 GB, Q4 (~1.1 GB) on 16 GB Macs.
fetch_bip_model() {
    local mem_gb quant
    mem_gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
    if (( mem_gb >= 24 )); then quant="q8-g64"; else quant="q4-g64"; fi
    local name="bip-mlx-iter5-qwen35-2b-$quant.tar"
    local dest="$BIP_DIR/models/distil_iter5_qwen35_2b/mlx"
    local tmp="$BIP_DIR/models/.download"
    mkdir -p "$tmp" "$dest"
    echo "[plov] Downloading Bip executor model $name (${mem_gb} GB RAM)..."
    # B0yko/bip is private: an authenticated gh download first, then plain curl for a public mirror.
    local fetched=0
    if command -v gh >/dev/null 2>&1 && gh release download models-iter5 -R "${BIP_RELEASE_REPO}" \
        -p "$name" -p SHA256SUMS.txt -D "$tmp" --clobber 2>/dev/null; then
        fetched=1
    elif curl -fL -C - --progress-bar -o "$tmp/$name" "$BIP_RELEASE_URL/$name" \
        && curl -fsSL -o "$tmp/SHA256SUMS.txt" "$BIP_RELEASE_URL/SHA256SUMS.txt"; then
        fetched=1
    fi
    if [[ "$fetched" != "1" ]]; then
        echo "[plov] WARNING: Bip model download failed (B0yko/bip is private: run 'gh auth login' with access); the executor runs in rule mode."
        return 1
    fi
    if ! (cd "$tmp" && grep "  $name\$" SHA256SUMS.txt | shasum -a 256 -c - >/dev/null); then
        echo "[plov] WARNING: Bip model checksum mismatch; deleting the download."
        rm -f "$tmp/$name"
        return 1
    fi
    tar -xf "$tmp/$name" -C "$dest" && rm -f "$tmp/$name" && echo "[plov] Bip executor model ready."
}

if [[ "$BIP_HARNESS" == "1" && -d "$BIP_DIR/core" ]]; then
    mkdir -p "$BIP_CACHE_DIR" && chmod 700 "$BIP_CACHE_DIR"
    if [[ "$BIP_DOWNLOAD" == "1" && -z "$(discover_bip_model)" ]]; then
        fetch_bip_model || true
    fi
    BIP_NATIVE_BIN="$BIP_DIR/swift/.build/release/BipNative"
    if [[ ! -x "$BIP_NATIVE_BIN" ]]; then
        echo "[plov] Building BipNative (bip/swift)..."
        swift build -c release --package-path "$BIP_DIR/swift" >/tmp/plov-bipnative-build.log 2>&1 \
            || echo "[plov] WARNING: BipNative build failed (see /tmp/plov-bipnative-build.log)"
    fi
    if [[ ! -x "$BIP_DIR/.venv/bin/python" ]]; then
        echo "[plov] Creating Bip harness venv in bip/.venv (MLX, Silero VAD, Whisper MLX)..."
        (cd "$BIP_DIR" && uv sync --frozen) >/tmp/plov-bip-venv.log 2>&1 \
            || echo "[plov] WARNING: bip/.venv setup failed (see /tmp/plov-bip-venv.log)"
    fi
    if [[ -x "$BIP_NATIVE_BIN" && -x "$BIP_DIR/.venv/bin/python" ]]; then
        rm -f "$BIP_NATIVE_SOCK" "$BIP_UI_SOCK"
        "$BIP_NATIVE_BIN" --daemon-only --socket "$BIP_NATIVE_SOCK" >/tmp/plov-bipnative.log 2>&1 </dev/null &
        PIDS+=("$!")
        for _ in $(seq 1 40); do [[ -S "$BIP_NATIVE_SOCK" ]] && break; sleep 0.1; done
        BIP_MODEL="$(discover_bip_model)"
        BIP_DAEMON_ARGS=(--socket "$BIP_UI_SOCK" --native-socket "$BIP_NATIVE_SOCK" --no-mic --no-tts)
        if [[ -n "$BIP_MODEL" ]]; then
            BIP_DAEMON_ARGS+=(--model "$BIP_MODEL")
            echo "[plov] Starting Bip executor daemon ($(basename "$(dirname "$(dirname "$BIP_MODEL")")")/$(basename "$BIP_MODEL"))..."
        else
            echo "[plov] Starting Bip executor daemon in rule mode (no Distil MLX model under bip/models; see bip/README.md)..."
        fi
        (cd "$BIP_DIR" && PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 exec .venv/bin/python -m core.daemon "${BIP_DAEMON_ARGS[@]}") \
            >/tmp/plov-bip-daemon.log 2>&1 </dev/null &
        PIDS+=("$!")
        # BipOverlay draws the executor's cursor choreography, target highlights and mascot states from
        # ui.sock next to the notch. The notch keeps input and speech: no menu bar, no speech bubbles,
        # no push-to-talk or command-bar hotkeys (BIP_OVERLAY_HOTKEYS=0). It reconnects until ui.sock is up.
        if [[ "$BIP_OVERLAY" == "1" ]]; then
            BIP_OVERLAY_BIN="$BIP_DIR/overlay/.build/release/BipOverlay"
            if [[ ! -x "$BIP_OVERLAY_BIN" || "$BIP_DIR/overlay/Sources/BipOverlay/main.swift" -nt "$BIP_OVERLAY_BIN" ]]; then
                echo "[plov] Building BipOverlay (bip/overlay)..."
                swift build -c release --package-path "$BIP_DIR/overlay" >/tmp/plov-bipoverlay-build.log 2>&1 \
                    || echo "[plov] WARNING: BipOverlay build failed (see /tmp/plov-bipoverlay-build.log)"
            fi
            if [[ -x "$BIP_OVERLAY_BIN" ]]; then
                BIP_OVERLAY_HOTKEYS=0 "$BIP_OVERLAY_BIN" --socket "$BIP_UI_SOCK" --no-menu-bar --no-bubbles \
                    >/tmp/plov-bipoverlay.log 2>&1 </dev/null &
                PIDS+=("$!")
            fi
        fi
    else
        echo "[plov] Bip harness unavailable; the engine keeps its own executor."
    fi
fi

# 5. Launch Plov FastAPI + WebSocket engine on 127.0.0.1:8765
echo "[plov] Starting Plov engine on 127.0.0.1:$ENGINE_PORT..."
PLOV_LLAMA_URL="http://127.0.0.1:$LLAMA_PORT" \
PLOV_LLAMA_BIN="$LLAMA_BIN" \
PLOV_MODEL_PATH="$MODEL_PATH" \
PLOV_MODEL_NAME="$ENGINE_MODEL_DISPLAY" \
PLOV_8B_MODEL_PATH="$MODEL_8B_PATH" \
PLOV_8B_PORT="$MODEL_8B_PORT" \
PLOV_8B_IDLE_UNLOAD_SEC="$MODEL_8B_IDLE_UNLOAD_SEC" \
BIB_DEFAULT_LORA_PATH="$DEFAULT_LORA_PATH" \
BIB_TRAINED_MODEL_PATH="$TRAINED_MODEL_PATH" \
BIB_TRAINED_LORA_PATH="$TRAINED_LORA_PATH" \
BIB_TRAINED_PORT="$TRAINED_PORT" \
BIB_COMPARE_MODE="$COMPARE_MODE" \
PLOV_SPICY_MODE="$SPICY_MODE" \
PLOV_AX_BACKEND="$AX_BACKEND" \
PLOV_VOICE_ENABLED="$VOICE_ENABLED" \
PLOV_VOICE_MODE="$VOICE_MODE" \
BIP_NATIVE_SOCK="$BIP_NATIVE_SOCK" \
BIP_UI_SOCK="$BIP_UI_SOCK" \
"$ENGINE_DIR/.venv/bin/uvicorn" server:app \
    --app-dir "$ENGINE_DIR" \
    --host 127.0.0.1 \
    --port "$ENGINE_PORT" \
    --log-level warning \
    >/tmp/plov-engine.log 2>&1 &
PIDS+=("$!")
wait_for_http "http://127.0.0.1:$ENGINE_PORT/health" "plov-engine" 60

# 6. Launch Buddy UI on 127.0.0.1:5173 (if present and enabled)
UI_STARTED=false
if [[ "$LAUNCH_UI" == "1" && -f "$BUDDY_UI_DIR/package.json" ]]; then
    if [[ ! -d "$BUDDY_UI_DIR/node_modules" ]]; then
        echo "[plov] Installing buddy-ui dependencies..."
        (cd "$BUDDY_UI_DIR" && npm install --no-audit --no-fund)
    fi
    echo "[plov] Starting buddy-ui on 127.0.0.1:$UI_PORT..."
    (cd "$BUDDY_UI_DIR" && npm run dev -- --host 127.0.0.1 --port "$UI_PORT" --strictPort) \
        >/tmp/plov-buddy-ui.log 2>&1 &
    PIDS+=("$!")
    if wait_for_http "http://127.0.0.1:$UI_PORT" "buddy-ui" 40; then
        UI_STARTED=true
    fi
fi

# 7. Build, bundle & launch native Bib.app (hotkey -> AX capture -> point -> approval card -> AXPress)
# Launched through LaunchServices (`open`) as a signed bundle so macOS shows Bib's own
# Microphone + Speech Recognition prompts instead of silently denying a terminal child.
APP_STARTED=false
APP_BUNDLE="$APP_DIR/.build/Bib.app"
if [[ "$LAUNCH_APP" == "1" && -f "$APP_DIR/Package.swift" ]]; then
    echo "[plov] Building and signing native Bib.app..."
    if PLOV_APP_BUNDLE_PATH="$APP_BUNDLE" "$APP_DIR/make-bundle.sh" >/tmp/plov-app-build.log 2>&1; then
        APP_EXECUTABLE="$APP_BUNDLE/Contents/MacOS/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP_BUNDLE/Contents/Info.plist")"
        # Quit a Bib.app left over from an earlier run of this checkout (never other checkouts).
        pkill -f "^$APP_EXECUTABLE" 2>/dev/null || true
        echo "[plov] Starting Bib.app (menu bar + Option+Space hotkey + Approval Card)..."
        : >/tmp/plov-app.log
        open -n "$APP_BUNDLE" \
            --env "PLOV_ENGINE_URL=http://127.0.0.1:$ENGINE_PORT" \
            --env "PLOV_WS_URL=ws://127.0.0.1:$ENGINE_PORT/ws" \
            --env "PLOV_UI_BASE_URL=http://127.0.0.1:$UI_PORT" \
            --stdout /tmp/plov-app.log \
            --stderr /tmp/plov-app.log
        for _ in {1..40}; do
            APP_PID="$(pgrep -nf "^$APP_EXECUTABLE" || true)"
            [[ -n "$APP_PID" ]] && break
            sleep 0.25
        done
        if [[ -n "${APP_PID:-}" ]]; then
            PIDS+=("$APP_PID")
            APP_STARTED=true
        else
            echo "[plov] WARNING: Bib.app did not start (see /tmp/plov-app.log); engine and UI remain active."
        fi
    else
        echo "[plov] WARNING: Bib.app build failed (see /tmp/plov-app-build.log); engine and UI remain active."
    fi
fi

echo ""
echo "=================================================================="
echo "  BIP LOCAL MAC PROTOTYPE — 100% OFFLINE ON 127.0.0.1"
echo "=================================================================="
if [[ -n "$DEFAULT_LORA_PATH" && -f "$DEFAULT_LORA_PATH" ]]; then
echo "  Fast Tier (2B warm): http://127.0.0.1:$LLAMA_PORT  ($MODEL_BASENAME + $(basename "$DEFAULT_LORA_PATH") · Distil default)"
else
echo "  Fast Tier (2B warm): http://127.0.0.1:$LLAMA_PORT  ($MODEL_BASENAME · $MODEL_TIER)"
fi
if [[ -n "$MODEL_8B_PATH" && -f "$MODEL_8B_PATH" ]]; then
echo "  Deep Tier (planner): http://127.0.0.1:$MODEL_8B_PORT  ($(basename "$MODEL_8B_PATH") + newest BIP 4B LoRA · chat=${PLOV_CHAT_TIER:-auto}, idle unload ${MODEL_8B_IDLE_UNLOAD_SEC}s)"
else
echo "  Deep Tier (8B lazy): not cached (graceful 2B fallback; download via ./start-sample.sh --download-8b)"
fi
echo "  BIP Persona:         spicy_mode=$SPICY_MODE (1-click Clean toggle in UI / menu bar)"
echo "  AX Backend:          $ACTIVE_AX_BACKEND"
echo "  Voice TTS:           enabled=$VOICE_ENABLED (mode=$VOICE_MODE · Phonon offline / Gradium online)"
echo "  BIP Engine API:      http://127.0.0.1:$ENGINE_PORT/api/health"
echo "  BIP WebSocket:       ws://127.0.0.1:$ENGINE_PORT/ws"
if [[ "$UI_STARTED" == "true" ]]; then
echo "  Buddy UI (Preview):  http://127.0.0.1:$UI_PORT"
echo "  Buddy UI (Overlay):  http://127.0.0.1:$UI_PORT/?mode=overlay"
fi
if [[ "$APP_STARTED" == "true" ]]; then
echo "  macOS Shell:         BIP running in Menu Bar (signed bundle: macOS asks for Mic + Speech on first talk)"
echo "  Voice Push-to-Talk:  Hold Option+Space (>=220ms) or click Mic -> on-device STT -> BIP Phonon"
echo "  Live Command HUD:    Tap Option+Space (or Option+Cmd+P)"
echo "                       -> AX capture -> BIP points -> Approval Card -> AXPress"
else
echo "  macOS Shell:         not launched (run without --no-app or: \"$APP_DIR/make-bundle.sh\" && open \"$APP_BUNDLE\")"
fi
echo ""
echo "  Press Ctrl+C to stop all services cleanly."
echo "=================================================================="
echo ""

wait
