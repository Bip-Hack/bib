#!/usr/bin/env bash
# Starts BIP on Linux: llama-server (:8080, CUDA if present, else CPU) with the base
# Qwen3.5-2B Q4_K_M GGUF plus the Distil LoRA, the engine (:8765), the optional buddy-ui
# dev server (:5173) and the Linux shell (panel, click-through overlay, push-to-talk).
#
#   ./linux/start-linux.sh --setup      # first run: apt packages, venv, AT-SPI on, model download
#   ./linux/start-linux.sh              # every day
#   ./linux/start-linux.sh --no-lora    # base model only
#   ./linux/start-linux.sh --no-llm     # engine + shell only (reuse a llama-server elsewhere)
#
# Everything binds to 127.0.0.1. Keys (GRADIUM_API_KEY, ...) come from the repo's .env.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENGINE="$REPO/engine"
VENV="$ENGINE/.venv-linux"
MODEL_CACHE="${PLOV_MODEL_DIR:-$HOME/.cache/plov-models}"
BIN_CACHE="${PLOV_BIN_DIR:-$HOME/.cache/plov-bin}"
LOG_DIR="${XDG_RUNTIME_DIR:-/tmp}/bip-linux"
LLAMA_PORT="${PLOV_LLAMA_PORT:-8080}"
ENGINE_PORT="${PLOV_ENGINE_PORT:-8765}"
UI_PORT="${PLOV_UI_PORT:-5173}"
MODEL_PATH="${PLOV_MODEL_PATH:-$MODEL_CACHE/Qwen3.5-2B-Q4_K_M.gguf}"
MODEL_URL="https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf"
LORA_PATH="${BIB_TRAINED_LORA_PATH:-}"
LLAMA_BIN="${PLOV_LLAMA_BIN:-}"
SETUP=0 NO_LORA=0 NO_LLM=0 NO_SHELL=0

for arg in "$@"; do
    case "$arg" in
        --setup) SETUP=1 ;;
        --no-lora) NO_LORA=1 ;;
        --no-llm) NO_LLM=1 ;;
        --no-shell) NO_SHELL=1 ;;
        -h|--help) sed -n 2,11p "$0"; exit 0 ;;
        *) echo "[bip] Unknown option: $arg (use --help)"; exit 1 ;;
    esac
done

say() { echo "[bip] $*"; }
mkdir -p "$LOG_DIR"

wait_http() {  # url name seconds
    local deadline=$((SECONDS + $3))
    while (( SECONDS < deadline )); do
        curl -fsS -o /dev/null --max-time 2 "$1" 2>/dev/null && return 0
        sleep 1
    done
    say "ERROR: $2 did not answer at $1 (logs in $LOG_DIR)"
    return 1
}

port_busy() { curl -fsS -o /dev/null --max-time 1 "http://127.0.0.1:$1/health" 2>/dev/null; }

# --- 1. One-time setup ------------------------------------------------------------
if (( SETUP )); then
    if command -v apt-get >/dev/null; then
        say "Installing system packages (sudo apt-get)..."
        sudo apt-get update -qq
        # AT-SPI + GTK/WebKit for the panel and overlay, PipeWire/ALSA players, input tools, last-resort voice.
        sudo apt-get install -y --no-install-recommends \
            python3 python3-venv python3-pip python3-gi python3-gi-cairo gir1.2-atspi-2.0 \
            gir1.2-gtk-3.0 gir1.2-webkit2-4.1 at-spi2-core libportaudio2 \
            pulseaudio-utils alsa-utils xdotool espeak-ng curl \
            || say "Some packages failed; see docs/LINUX.md (Fedora/Arch package names)."
        if [[ "${XDG_SESSION_TYPE:-}" == "wayland" ]]; then
            sudo apt-get install -y --no-install-recommends ydotool || true
        fi
    else
        say "No apt-get: install the packages listed in docs/LINUX.md with your package manager."
    fi
    # --system-site-packages: gi (AT-SPI, GTK, WebKit) comes from the distro, not pip.
    python3 -m venv --system-site-packages "$VENV"
    "$VENV/bin/pip" install -q --upgrade pip
    "$VENV/bin/pip" install -q -r "$REPO/linux/requirements.txt"
    # GNOME (and Chromium/Electron apps that read this key) only expose AT-SPI trees when it is on.
    if command -v gsettings >/dev/null; then
        gsettings set org.gnome.desktop.interface toolkit-accessibility true 2>/dev/null || true
    fi
    if [[ ! -f "$MODEL_PATH" ]]; then
        mkdir -p "$MODEL_CACHE"
        say "Downloading base Qwen3.5-2B-Q4_K_M.gguf (~1.3 GB)..."
        curl -fL -C - --progress-bar -o "$MODEL_PATH.part" "$MODEL_URL" && mv "$MODEL_PATH.part" "$MODEL_PATH"
    fi
    if [[ -d "$REPO/buddy-ui" && ! -d "$REPO/buddy-ui/node_modules" ]] && command -v npm >/dev/null; then
        (cd "$REPO/buddy-ui" && npm ci --silent) || say "npm ci failed; the panel will wait for buddy-ui."
    fi
fi

[[ -x "$VENV/bin/python" ]] || { say "No venv at $VENV. Run: ./linux/start-linux.sh --setup"; exit 1; }
PY="$VENV/bin/python"

PIDS=()
cleanup() {
    trap - EXIT INT TERM
    for pid in "${PIDS[@]:-}"; do
        # Children run in their own process group (setsid), so npm's vite/node go too.
        [[ -n "${pid:-}" ]] && { kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true; }
    done
    wait 2>/dev/null || true
    say "Stopped."
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# Chromium/Electron build their web accessibility tree only when a screen reader is
# announced on the a11y bus (toolkit-accessibility alone is not enough). This flag does
# not start Orca and resets at logout.
gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
    --method org.freedesktop.DBus.Properties.Set org.a11y.Status ScreenReaderEnabled '<true>' \
    >/dev/null 2>&1 || say "Could not announce AT-SPI to Chromium apps (no a11y bus?); see docs/LINUX.md."

# --- 2. llama-server: CUDA if an NVIDIA GPU answers, else CPU ------------------------
if (( ! NO_LLM )); then
    if [[ -z "$LLAMA_BIN" ]]; then
        LLAMA_BIN="$(command -v llama-server || true)"
        [[ -z "$LLAMA_BIN" ]] && LLAMA_BIN="$(find "$BIN_CACHE" -name llama-server -type f -perm -u+x 2>/dev/null | sort -r | head -n1 || true)"
    fi
    [[ -x "$LLAMA_BIN" ]] || { say "llama-server not found. Build llama.cpp (docs/LINUX.md) or set PLOV_LLAMA_BIN."; exit 1; }
    [[ -f "$MODEL_PATH" ]] || { say "Model missing: $MODEL_PATH (run --setup or set PLOV_MODEL_PATH)."; exit 1; }
    if (( NO_LORA )); then
        LORA_PATH=""
    elif [[ -z "$LORA_PATH" ]]; then
        # Same lookup order as start-sample.sh: the cached Distil adapter for the 2B model.
        for candidate in "$MODEL_CACHE/bib-distil-qwen35-2b/bib-qwen35-2b-lora-f16.gguf" \
                         "$MODEL_CACHE/bib-distil-qwen35-2b-lora.gguf"; do
            [[ -f "$candidate" ]] && { LORA_PATH="$candidate"; break; }
        done
        [[ -z "$LORA_PATH" ]] && LORA_PATH="$(find "$MODEL_CACHE" "$MODEL_CACHE/adapters" -maxdepth 2 -type f -iname '*2b*distil*lora*.gguf' ! -name '*.part' 2>/dev/null | sort -r | head -n1 || true)"
    fi
    [[ -n "$LORA_PATH" && ! -f "$LORA_PATH" ]] && { say "LoRA not found: $LORA_PATH"; exit 1; }

    if port_busy "$LLAMA_PORT"; then
        say "Reusing llama-server already on 127.0.0.1:$LLAMA_PORT"
    else
        THREADS="$(( $(nproc) > 8 ? 8 : $(nproc) ))"
        LLAMA_ARGS=(-m "$MODEL_PATH" --host 127.0.0.1 --port "$LLAMA_PORT" --offline
                    --reasoning off --reasoning-budget 0 --parallel 1 -c 4096
                    -t "$THREADS" -tb "$THREADS" --poll 0 --cache-ram 512)
        if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then
            LLAMA_ARGS+=(-ngl 99 --flash-attn on); DEVICE="CUDA"
        else
            LLAMA_ARGS+=(-ngl 0); DEVICE="CPU"
        fi
        [[ -n "$LORA_PATH" ]] && LLAMA_ARGS+=(--lora "$LORA_PATH")
        say "Starting llama-server ($DEVICE) with $(basename "$MODEL_PATH")${LORA_PATH:+ + $(basename "$LORA_PATH")}..."
        setsid "$LLAMA_BIN" "${LLAMA_ARGS[@]}" >"$LOG_DIR/llama.log" 2>&1 &
        PIDS+=("$!")
        wait_http "http://127.0.0.1:$LLAMA_PORT/health" "llama-server" 180
    fi
fi

# --- 3. Engine ----------------------------------------------------------------------
if port_busy "$ENGINE_PORT"; then
    say "Reusing engine already on 127.0.0.1:$ENGINE_PORT"
else
    say "Starting BIP engine on 127.0.0.1:$ENGINE_PORT..."
    # Qt and Chromium/Electron apps started from this session expose their trees with these set.
    export QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 ACCESSIBILITY_ENABLED=1
    PLOV_LLAMA_URL="http://127.0.0.1:$LLAMA_PORT" \
    PLOV_MODEL_PATH="$MODEL_PATH" \
    PLOV_MODEL_NAME="$(basename "${LORA_PATH:-$MODEL_PATH}" .gguf)" \
    BIB_DEFAULT_LORA_PATH="$LORA_PATH" \
    PLOV_AX_BACKEND="plov-ax" \
    PLOV_VOICE_ENABLED="${PLOV_VOICE_ENABLED:-1}" \
    PLOV_VOICE_MODE="${PLOV_VOICE_MODE:-auto}" \
    setsid "$PY" -m uvicorn server:app --app-dir "$ENGINE" --host 127.0.0.1 --port "$ENGINE_PORT" \
        >"$LOG_DIR/engine.log" 2>&1 &
    PIDS+=("$!")
    wait_http "http://127.0.0.1:$ENGINE_PORT/health" "engine" 90
fi

# --- 4. buddy-ui (main's real BIP panel, ?mode=overlay) --------------------------------
if [[ -d "$REPO/buddy-ui/node_modules" ]] && ! curl -fsS -o /dev/null --max-time 1 "http://127.0.0.1:$UI_PORT/"; then
    (cd "$REPO/buddy-ui" && exec setsid npm run dev -- --host 127.0.0.1 --port "$UI_PORT" --strictPort >"$LOG_DIR/ui.log" 2>&1) &
    PIDS+=("$!")
    wait_http "http://127.0.0.1:$UI_PORT/" "buddy-ui" 60 || true
fi

# --- 5. Shell: panel + overlay + push-to-talk (foreground; Ctrl+C stops everything) ----
if (( NO_SHELL )); then
    say "Engine ready on http://127.0.0.1:$ENGINE_PORT (no shell). Ctrl+C to stop."
    wait
else
    "$PY" "$REPO/linux/bip_linux.py"
fi
