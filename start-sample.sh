#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$ROOT_DIR/engine"
BUDDY_UI_DIR="$ROOT_DIR/buddy-ui"
MODEL_CACHE_DIR="${PLOV_MODEL_DIR:-$HOME/.cache/plov-models}"
DEFAULT_MODEL_4B="$MODEL_CACHE_DIR/Qwen3.5-4B-Q4_K_M.gguf"
FALLBACK_MODEL_08B="$MODEL_CACHE_DIR/Qwen3.5-0.8B-Q4_K_M.gguf"
MODEL_PATH="${PLOV_MODEL_PATH:-}"
AX_BACKEND="${PLOV_AX_BACKEND:-auto}"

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

# 1. Verify / auto-discover local GGUF model (prefers cached 4B GGUF, falls back to 0.8B)
if [[ -z "$MODEL_PATH" || ! -f "$MODEL_PATH" ]]; then
    FOUND_4B="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*4b*.gguf' -o -iname '*qwen3*4b*.gguf' -o -iname '*4b*.gguf' \) 2>/dev/null | sort | head -n 1 || true)"
    if [[ -n "$FOUND_4B" ]]; then
        MODEL_PATH="$FOUND_4B"
    elif [[ -f "$FALLBACK_MODEL_08B" ]]; then
        MODEL_PATH="$FALLBACK_MODEL_08B"
    else
        FOUND_ANY="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f -name '*.gguf' 2>/dev/null | sort | head -n 1 || true)"
        if [[ -n "$FOUND_ANY" ]]; then
            MODEL_PATH="$FOUND_ANY"
        else
            echo "[plov] ERROR: No local GGUF model found in $MODEL_CACHE_DIR"
            echo "[plov] Recommended 4B model (~2.6 GB Q4_K_M):"
            echo "  mkdir -p \"$MODEL_CACHE_DIR\" && curl -fL -o \"$DEFAULT_MODEL_4B\" \"https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf\""
            echo "[plov] Lightweight 0.8B fallback (~508 MB Q4_K_M):"
            echo "  mkdir -p \"$MODEL_CACHE_DIR\" && curl -fL -o \"$FALLBACK_MODEL_08B\" \"https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf\""
            exit 1
        fi
    fi
fi

MODEL_BASENAME="$(basename "$MODEL_PATH")"
if echo "$MODEL_BASENAME" | grep -qiE '(^|[^0-9])4b([^a-z0-9]|$)'; then
    MODEL_TIER="4B"
elif echo "$MODEL_BASENAME" | grep -qiE '0\.8b'; then
    MODEL_TIER="0.8B (fallback)"
else
    MODEL_TIER="local"
fi

if [[ "$AX_BACKEND" != "plov-ax" ]] && command -v agent-desktop >/dev/null 2>&1; then
    ACTIVE_AX_BACKEND="agent-desktop (primary) + plov-ax (fallback)"
else
    ACTIVE_AX_BACKEND="plov-ax"
fi

if [[ ! -x "$LLAMA_BIN" ]]; then
    echo "[plov] ERROR: llama-server not found at $LLAMA_BIN (install via: brew install llama.cpp)"
    exit 1
fi

# 2. Ensure plov-ax Swift binary is compiled
mkdir -p "$ENGINE_DIR/bin"
if [[ ! -x "$ENGINE_DIR/bin/plov-ax" || "$ENGINE_DIR/ax_helper.swift" -nt "$ENGINE_DIR/bin/plov-ax" ]]; then
    echo "[plov] Compiling engine/bin/plov-ax..."
    swiftc -O "$ENGINE_DIR/ax_helper.swift" -o "$ENGINE_DIR/bin/plov-ax"
fi

# 3. Ensure Python 3.12 venv exists
if [[ ! -x "$ENGINE_DIR/.venv/bin/uvicorn" ]]; then
    echo "[plov] Creating Python 3.12 venv in engine/.venv..."
    (cd "$ENGINE_DIR" && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt)
fi

wait_for_http() {
    local url="$1"
    local label="$2"
    local max_tries="${3:-60}"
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

# 4. Launch offline Metal llama-server on 127.0.0.1:8080
echo "[plov] Starting offline llama-server on 127.0.0.1:$LLAMA_PORT ($(basename "$MODEL_PATH"))..."
"$LLAMA_BIN" \
    -m "$MODEL_PATH" \
    --host 127.0.0.1 \
    --port "$LLAMA_PORT" \
    -ngl 99 \
    --flash-attn on \
    --offline \
    --reasoning off \
    --reasoning-budget 0 \
    -c 4096 \
    --log-disable \
    >/tmp/plov-llama.log 2>&1 &
PIDS+=("$!")
wait_for_http "http://127.0.0.1:$LLAMA_PORT/health" "llama-server" 80

# 5. Launch Plov FastAPI + WebSocket engine on 127.0.0.1:8765
echo "[plov] Starting Plov engine on 127.0.0.1:$ENGINE_PORT..."
PLOV_LLAMA_URL="http://127.0.0.1:$LLAMA_PORT" \
PLOV_MODEL_PATH="$MODEL_PATH" \
PLOV_MODEL_NAME="$(basename "$MODEL_PATH" .gguf)" \
PLOV_AX_BACKEND="$AX_BACKEND" \
"$ENGINE_DIR/.venv/bin/uvicorn" server:app \
    --app-dir "$ENGINE_DIR" \
    --host 127.0.0.1 \
    --port "$ENGINE_PORT" \
    --log-level warning \
    >/tmp/plov-engine.log 2>&1 &
PIDS+=("$!")
wait_for_http "http://127.0.0.1:$ENGINE_PORT/health" "plov-engine" 40

# 6. Launch Buddy UI on 127.0.0.1:5173 (if present)
UI_STARTED=false
if [[ -f "$BUDDY_UI_DIR/package.json" ]]; then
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

echo ""
echo "=================================================================="
echo "  PLOV LOCAL PREVIEW STACK — 100% OFFLINE ON 127.0.0.1"
echo "=================================================================="
echo "  Local LLM (Metal):   http://127.0.0.1:$LLAMA_PORT  ($MODEL_BASENAME · $MODEL_TIER)"
echo "  AX Backend:          $ACTIVE_AX_BACKEND"
echo "  Plov Engine API:     http://127.0.0.1:$ENGINE_PORT/api/health"
echo "  Plov WebSocket:      ws://127.0.0.1:$ENGINE_PORT/ws"
if [[ "$UI_STARTED" == "true" ]]; then
echo "  Buddy UI (Preview):  http://127.0.0.1:$UI_PORT"
echo "  Buddy UI (Overlay):  http://127.0.0.1:$UI_PORT/?mode=overlay"
else
echo "  Buddy UI:            not started (waiting for buddy-ui/package.json)"
fi
echo ""
echo "  Optional macOS Clicky shell:  (cd \"$ROOT_DIR/app\" && swift run)"
echo "  Press Ctrl+C to stop all services cleanly."
echo "=================================================================="
echo ""

wait
