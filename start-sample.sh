#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$ROOT_DIR/app"
ENGINE_DIR="$ROOT_DIR/engine"
BIP_DIR="$ROOT_DIR/bip"
BUDDY_UI_DIR="$ROOT_DIR/buddy-ui"
MODEL_CACHE_DIR="${PLOV_MODEL_DIR:-$HOME/.cache/plov-models}"
MODEL_4B_CACHE_DIR="${PLOV_4B_MODEL_DIR:-$MODEL_CACHE_DIR}"
DEFAULT_MODEL_2B="$MODEL_CACHE_DIR/Qwen3.5-2B-Q4_K_M.gguf"
DEFAULT_MODEL_4B="$MODEL_4B_CACHE_DIR/Qwen3.5-4B-Q4_K_M.gguf"
FALLBACK_MODEL_08B="$MODEL_CACHE_DIR/Qwen3.5-0.8B-Q4_K_M.gguf"
MODEL_2B_URL="https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf"
MODEL_4B_URL="${PLOV_4B_MODEL_URL:-https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf}"

# BIP Distil-trained GGUF LoRA adapters (≤4B only, published in GitHub Release models-v1)
ADAPTER_RELEASE_REPO="${BIB_ADAPTER_RELEASE_REPO:-Bip-Hack/bip}"
ADAPTER_RELEASE_TAG="${BIB_ADAPTER_RELEASE_TAG:-models-v1}"
LORA_2B_DEST="$MODEL_CACHE_DIR/bib-distil-2b-lora.gguf"
LORA_2B_SHA256="a6ecc2df740dd0bad74d7307a433770a925d8001806a1d8f8be0567a9922b12a"
LORA_4B_DEST="$MODEL_CACHE_DIR/adapters/bib-qwen3.5-4b-r3-lora.gguf"
LORA_4B_SHA256="9e3f4d1926a60b8b72c22e1a2dca11e3eb763ce27c6c1fbef98fe416f53b129c"
LORA_DRAWING_4B_DEST="$MODEL_CACHE_DIR/adapters/drawing/bip-qwen3.5-4b-drawing-r3-lora.gguf"
LORA_DRAWING_4B_SHA256="620a30c7748ba3b08ca9a9508dd38a7ecd7ecd301038d2e376c7f5b625c268e6"
LORA_08B_DEST="$MODEL_CACHE_DIR/adapters/bib-qwen3.5-0.8b-r3-lora.gguf"
LORA_08B_SHA256="45aabbe75e9da59159af4abefc6b06205658912df28eb61c157b433cf5daff4a"

MODEL_PATH="${PLOV_MODEL_PATH:-}"
MODEL_4B_PATH="${PLOV_4B_MODEL_PATH:-}"
MODEL_4B_PORT="${PLOV_4B_PORT:-8081}"
TOTAL_RAM_GB="$(( $(sysctl -n hw.memsize 2>/dev/null || echo 34359738368) / 1073741824 ))"
if [[ -z "${PLOV_4B_IDLE_UNLOAD_SEC:-}" ]]; then
    if [[ "$TOTAL_RAM_GB" -le 18 ]]; then
        MODEL_4B_IDLE_UNLOAD_SEC="120"
    else
        MODEL_4B_IDLE_UNLOAD_SEC="300"
    fi
else
    MODEL_4B_IDLE_UNLOAD_SEC="$PLOV_4B_IDLE_UNLOAD_SEC"
fi

TRAINED_MODEL_PATH="${BIB_TRAINED_MODEL_PATH:-${PLOV_TRAINED_MODEL_PATH:-}}"
TRAINED_LORA_PATH="${BIB_TRAINED_LORA_PATH:-${PLOV_TRAINED_LORA_PATH:-}}"
DISABLE_DEFAULT_LORA="${BIB_DISABLE_DEFAULT_LORA:-0}"
NO_AUTO_DOWNLOAD="${BIB_NO_AUTO_DOWNLOAD:-0}"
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
AUTO_DOWNLOAD_4B=0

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
        --download-4b)
            AUTO_DOWNLOAD_4B=1
            ;;
        --offline)
            NO_AUTO_DOWNLOAD=1
            BIP_DOWNLOAD=0
            ;;
        --clean)
            SPICY_MODE=0
            ;;
        --compare)
            COMPARE_MODE=1
            ;;
        -h|--help)
            cat <<'EOF'
Usage: ./start-sample.sh [--no-app] [--no-ui] [--download-2b] [--download-4b] [--offline] [--clean] [--compare]

Starts the 100% local BIP Mac stack on 127.0.0.1 (strict ≤4B local model policy: 0.8B / 2B / 4B):
  1. llama-server (:8080) with always-warm Qwen3.5-2B + Distil LoRA (auto-downloaded & SHA256-verified)
  2. Lazy Distil 4B deep (:8081) & drawing (:8083) tiers (Qwen3.5-4B + Distil R3 LoRA, spawned on demand)
  3. plov-ax + BipNative/Bip executor harness (bip/)
  4. BIP FastAPI + WebSocket engine (:8765) with BIP persona (Spicy ON by default)
  5. buddy-ui (:5173, unless --no-ui)
  6. BIP.app native macOS notch shell + Option+Space hotkey + Approval Card (unless --no-app)

Environment overrides:
  PLOV_MODEL_PATH          Explicit ≤4B GGUF file path
  PLOV_MODEL_DIR           Model cache directory (default: ~/.cache/plov-models)
  PLOV_4B_MODEL_PATH       Explicit 4B GGUF file path (loaded lazily on :8081)
  PLOV_4B_LORA_PATH        Explicit Distil 4B LoRA GGUF path
  PLOV_4B_PORT             Lazy 4B llama-server port (default: 8081)
  PLOV_4B_IDLE_UNLOAD_SEC  Seconds before idle 4B tier unloads to free RAM (default: 300; 120 on <=18 GB)
  PLOV_CHAT_TIER           auto (default: warm Distil 4B for chat, instant 2B fallback) | 2b | 4b
  PLOV_4B_THINKING_BUDGET  Per-request 4B planner thinking tokens (default: 96)
  BIB_NO_AUTO_DOWNLOAD     1 to skip fresh-install model/adapter downloads
  PLOV_SPICY_MODE          1 (default, Spicy ON) | 0 (Jury-Safe Clean mode)
  PLOV_AX_BACKEND          plov-ax (default) | auto | agent-desktop
  PLOV_VOICE_ENABLED       1 (default, ON) | 0 (muted)
  PLOV_VOICE_MODE          offline_phonon (default) | auto | online_gradium
  PLOV_LAUNCH_APP          1 (default) | 0
  PLOV_LAUNCH_UI           1 (default) | 0
  PLOV_BIP_HARNESS         1 (default: BipNative + Bip daemon executor from bip/) | 0
  PLOV_EXECUTOR            auto (default: Bip harness when up) | bip | plov
  BIP_MODEL_DIR            Explicit Distil MLX executor dir (default: Iter 5 2B, Q4 on <=18 GB, Q8 above)
  PLOV_BIP_DOWNLOAD        1 (default: non-interactively fetch Iter 5 2B MLX executor when missing; SHA256-checked) | 0
  PLOV_BIP_OVERLAY         1 (default: BipOverlay draws pointing, highlights and mascot states) | 0
EOF
            exit 0
            ;;
        *)
            echo "[bip] Unknown option: $arg (use --help for usage)"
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
    echo "[bip] Shutting down local services..."
    for pid in "${PIDS[@]:-}"; do
        if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
        fi
    done
    wait 2>/dev/null || true
    echo "[bip] Stopped cleanly."
}
trap cleanup EXIT INT TERM

sha256_of() {
    shasum -a 256 "$1" | awk '{print $1}'
}

download_verified_release_asset() {
    local repo="$1"
    local tag="$2"
    local asset_name="$3"
    local dest_path="$4"
    local expected_sha="$5"

    if [[ -f "$dest_path" ]] && [[ "$(sha256_of "$dest_path")" == "$expected_sha" ]]; then
        return 0
    fi
    if [[ "$NO_AUTO_DOWNLOAD" == "1" ]]; then
        return 1
    fi

    mkdir -p "$(dirname "$dest_path")"
    local tmp_dir
    tmp_dir="$(mktemp -d "${dest_path}.dl.XXXXXX")"
    local part_file="$tmp_dir/$asset_name"
    local ok=0

    if [[ -n "${BIB_ADAPTER_RELEASE_BASE_URL:-}" ]] && command -v curl >/dev/null 2>&1; then
        if curl -fsSL -o "$part_file" "${BIB_ADAPTER_RELEASE_BASE_URL%/}/$asset_name" </dev/null 2>/dev/null; then
            ok=1
        fi
    fi

    if [[ "$ok" == "0" ]] && command -v gh >/dev/null 2>&1; then
        if gh release download "$tag" -R "$repo" -p "$asset_name" -D "$tmp_dir" --clobber </dev/null >/dev/null 2>&1; then
            ok=1
        fi
    fi

    if [[ "$ok" == "0" ]] && [[ -n "${GITHUB_TOKEN:-}" ]] && command -v curl >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
        local asset_id=""
        asset_id="$(curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" \
            "https://api.github.com/repos/$repo/releases/tags/$tag" </dev/null 2>/dev/null \
            | python3 -c 'import json,sys; n=sys.argv[1]; print(next((a["id"] for a in json.load(sys.stdin).get("assets", []) if a.get("name")==n), ""))' "$asset_name" 2>/dev/null || true)"
        if [[ -n "$asset_id" ]]; then
            if curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/octet-stream" \
                -o "$part_file" "https://api.github.com/repos/$repo/releases/assets/$asset_id" </dev/null 2>/dev/null; then
                ok=1
            fi
        fi
    fi

    if [[ "$ok" == "0" ]] && command -v curl >/dev/null 2>&1; then
        if curl -fsSL -o "$part_file" "https://github.com/$repo/releases/download/$tag/$asset_name" </dev/null 2>/dev/null; then
            ok=1
        fi
    fi

    if [[ "$ok" == "1" && -f "$part_file" ]]; then
        local got_sha
        got_sha="$(sha256_of "$part_file")"
        if [[ "$got_sha" == "$expected_sha" ]]; then
            mv "$part_file" "$dest_path"
            rm -rf "$tmp_dir"
            echo "[bip] Verified tuned adapter: $(basename "$dest_path") (sha256 ok)"
            return 0
        else
            echo "[bip] WARNING: SHA-256 mismatch for $asset_name (expected $expected_sha, got $got_sha)" >&2
        fi
    fi
    rm -rf "$tmp_dir"
    return 1
}

# Fresh-install auto-download of base Qwen3.5-2B (~1.28 GB) if no ≤4B base model exists yet (or --download-2b)
mkdir -p "$MODEL_CACHE_DIR"
EXISTING_BASE="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*2b*.gguf' -o -iname '*1.7b*.gguf' -o -iname '*4b*.gguf' -o -iname '*0.8b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -name '*.part' 2>/dev/null | head -n 1 || true)"
if [[ ( "$AUTO_DOWNLOAD_2B" == "1" || -z "$EXISTING_BASE" ) && ! -f "$DEFAULT_MODEL_2B" && "$NO_AUTO_DOWNLOAD" != "1" ]]; then
    FREE_KB="$(df -k "$MODEL_CACHE_DIR" | awk 'NR==2 {print $4}')"
    if [[ -n "$FREE_KB" && "$FREE_KB" -ge $((2 * 1024 * 1024)) ]]; then
        echo "[bip] Downloading base Qwen3.5-2B-Q4_K_M.gguf (~1.28 GB)..."
        curl -fL -C - --progress-bar -o "${DEFAULT_MODEL_2B}.part" "$MODEL_2B_URL" </dev/null \
            && mv "${DEFAULT_MODEL_2B}.part" "$DEFAULT_MODEL_2B"
    else
        echo "[bip] Skipping base 2B download: less than 2 GB free disk space."
    fi
fi

# Optional one-flag download of Qwen3.5-4B-Q4_K_M (~2.74 GB) + Distil 4B action & drawing LoRA adapters
if [[ "$AUTO_DOWNLOAD_4B" == "1" && "$NO_AUTO_DOWNLOAD" != "1" ]]; then
    mkdir -p "$MODEL_4B_CACHE_DIR"
    if [[ ! -f "$DEFAULT_MODEL_4B" ]]; then
        FREE_KB="$(df -k "$MODEL_4B_CACHE_DIR" | awk 'NR==2 {print $4}')"
        MIN_FREE_KB=$((5 * 1024 * 1024))
        if [[ -n "$FREE_KB" && "$FREE_KB" -ge "$MIN_FREE_KB" ]]; then
            echo "[bip] Downloading Qwen3.5-4B-Q4_K_M.gguf (~2.74 GB) into $MODEL_4B_CACHE_DIR..."
            curl -fL -C - --progress-bar -o "${DEFAULT_MODEL_4B}.part" "$MODEL_4B_URL" </dev/null \
                && mv "${DEFAULT_MODEL_4B}.part" "$DEFAULT_MODEL_4B"
        else
            echo "[bip] Skipping 4B base download: less than 5 GB free disk space; falling back to always-warm 2B."
        fi
    fi
    download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bib-qwen3.5-4b-r3-lora.gguf" "$LORA_4B_DEST" "$LORA_4B_SHA256" || true
    download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bip-qwen3.5-4b-drawing-r3-lora.gguf" "$LORA_DRAWING_4B_DEST" "$LORA_DRAWING_4B_SHA256" || true
fi

# Auto-discover optional lazy 4B GGUF (strictly ≤4B; never starts at boot; engine/router.py spawns on demand).
if [[ -z "$MODEL_4B_PATH" || ! -f "$MODEL_4B_PATH" ]]; then
    FOUND_4B_DEEP="$(find "$MODEL_4B_CACHE_DIR" "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*4b*.gguf' -o -iname '*qwen3*4b*.gguf' -o -iname '*4b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -iname '*7b*' ! -iname '*8b*' ! -iname '*9b*' ! -iname '*14b*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    if [[ -n "$FOUND_4B_DEEP" ]]; then
        MODEL_4B_PATH="$FOUND_4B_DEEP"
    fi
fi
if [[ -n "$MODEL_4B_PATH" && -f "$MODEL_4B_PATH" && "$DISABLE_DEFAULT_LORA" != "1" && "$NO_AUTO_DOWNLOAD" != "1" ]]; then
    FREE_KB="$(df -k "$MODEL_CACHE_DIR" | awk 'NR==2 {print $4}')"
    if [[ ! -f "$LORA_4B_DEST" && -n "$FREE_KB" && "$FREE_KB" -ge $((1024 * 1024)) ]]; then
        echo "[bip] Auto-downloading Distil 4B R3 LoRA adapter (~324 MiB)..."
        download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bib-qwen3.5-4b-r3-lora.gguf" "$LORA_4B_DEST" "$LORA_4B_SHA256" || true
    fi
    if [[ ! -f "$LORA_DRAWING_4B_DEST" && -n "$FREE_KB" && "$FREE_KB" -ge $((1024 * 1024)) ]]; then
        download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bip-qwen3.5-4b-drawing-r3-lora.gguf" "$LORA_DRAWING_4B_DEST" "$LORA_DRAWING_4B_SHA256" || true
    fi
fi

# 1. Verify / auto-discover local base GGUF model (strictly ≤4B: prefers cached 2B -> 4B -> 0.8B; never picks LoRA or >4B)
if [[ -z "$MODEL_PATH" || ! -f "$MODEL_PATH" ]]; then
    FOUND_2B="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*2b*.gguf' -o -iname '*qwen3*1.7b*.gguf' -o -iname '*2b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -iname '*7b*' ! -iname '*8b*' ! -iname '*9b*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    FOUND_4B="$(find "$MODEL_CACHE_DIR" -maxdepth 2 -type f \( -iname '*qwen3.5*4b*.gguf' -o -iname '*qwen3*4b*.gguf' -o -iname '*4b*.gguf' \) ! -iname '*lora*' ! -iname '*adapter*' ! -iname '*7b*' ! -iname '*8b*' ! -iname '*9b*' ! -name '*.part' 2>/dev/null | sort | head -n 1 || true)"
    if [[ -n "$FOUND_2B" ]]; then
        MODEL_PATH="$FOUND_2B"
    elif [[ -n "$FOUND_4B" ]]; then
        MODEL_PATH="$FOUND_4B"
    elif [[ -f "$FALLBACK_MODEL_08B" ]]; then
        MODEL_PATH="$FALLBACK_MODEL_08B"
    else
        echo "[bip] ERROR: No local ≤4B GGUF model found in $MODEL_CACHE_DIR"
        echo "[bip] Download Qwen3.5-2B + Distil LoRA automatically via:"
        echo "  ./start-sample.sh --download-2b"
        exit 1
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
    MODEL_TIER="0.8B (ultra-fast)"
    MODEL_SIZE_TAG="0.8b"
else
    MODEL_TIER="local"
fi

# Auto-download & discover matching Distil-trained LoRA adapter so fresh installs always run the TUNED model!
DEFAULT_LORA_PATH=""
if [[ "$DISABLE_DEFAULT_LORA" != "1" ]]; then
    if [[ -n "$TRAINED_LORA_PATH" && -f "$TRAINED_LORA_PATH" ]]; then
        DEFAULT_LORA_PATH="$TRAINED_LORA_PATH"
    elif [[ "$MODEL_SIZE_TAG" == "2b" ]]; then
        if [[ ! -f "$LORA_2B_DEST" ]]; then
            EXISTING_2B_LORA="$(find "$MODEL_CACHE_DIR" "$MODEL_CACHE_DIR/adapters" -maxdepth 1 -type f \( -iname '*2b*r6*lora*.gguf' -o -iname '*2b*r5*lora*.gguf' -o -iname '*2b*r4*lora*.gguf' -o -iname '*2b*distil*lora*.gguf' \) ! -iname '*drawing*' ! -iname '*humor*' ! -name '*.part' 2>/dev/null | sort -r | head -n 1 || true)"
            if [[ -n "$EXISTING_2B_LORA" ]]; then
                DEFAULT_LORA_PATH="$EXISTING_2B_LORA"
            else
                echo "[bip] Fresh install: auto-downloading Distil 2B LoRA adapter (bib-distil-2b-lora.gguf, ~166.5 MiB)..."
                if download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bib-distil-2b-lora.gguf" "$LORA_2B_DEST" "$LORA_2B_SHA256"; then
                    DEFAULT_LORA_PATH="$LORA_2B_DEST"
                fi
            fi
        else
            DEFAULT_LORA_PATH="$LORA_2B_DEST"
        fi
    elif [[ "$MODEL_SIZE_TAG" == "4b" ]]; then
        if [[ ! -f "$LORA_4B_DEST" ]]; then
            echo "[bip] Auto-downloading Distil 4B LoRA adapter (bib-qwen3.5-4b-r3-lora.gguf, ~324 MiB)..."
            download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bib-qwen3.5-4b-r3-lora.gguf" "$LORA_4B_DEST" "$LORA_4B_SHA256" || true
        fi
        [[ -f "$LORA_4B_DEST" ]] && DEFAULT_LORA_PATH="$LORA_4B_DEST"
    elif [[ "$MODEL_SIZE_TAG" == "0.8b" ]]; then
        if [[ ! -f "$LORA_08B_DEST" ]]; then
            echo "[bip] Auto-downloading Distil 0.8B LoRA adapter (bib-qwen3.5-0.8b-r3-lora.gguf, ~97.5 MiB)..."
            download_verified_release_asset "$ADAPTER_RELEASE_REPO" "$ADAPTER_RELEASE_TAG" "bib-qwen3.5-0.8b-r3-lora.gguf" "$LORA_08B_DEST" "$LORA_08B_SHA256" || true
        fi
        [[ -f "$LORA_08B_DEST" ]] && DEFAULT_LORA_PATH="$LORA_08B_DEST"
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
    echo "[bip] ERROR: llama-server not found at $LLAMA_BIN (install via: brew install llama.cpp)"
    exit 1
fi

# 2. Ensure plov-ax Swift binary is compiled
mkdir -p "$ENGINE_DIR/bin"
if [[ ! -x "$ENGINE_DIR/bin/plov-ax" || "$ENGINE_DIR/ax_helper.swift" -nt "$ENGINE_DIR/bin/plov-ax" ]]; then
    echo "[bip] Compiling engine/bin/plov-ax..."
    swiftc -O "$ENGINE_DIR/ax_helper.swift" -o "$ENGINE_DIR/bin/plov-ax"
fi

# 3. Ensure Python 3.12 venv exists
if [[ ! -x "$ENGINE_DIR/.venv/bin/uvicorn" ]]; then
    echo "[bip] Creating Python 3.12 venv in engine/.venv..."
    (cd "$ENGINE_DIR" && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt)
fi

wait_for_http() {
    local url="$1"
    local label="$2"
    local max_tries="${3:-80}"
    for ((i = 1; i <= max_tries; i++)); do
        if curl -sf "$url" >/dev/null 2>&1; then
            echo "[bip] $label ready ($url)"
            return 0
        fi
        sleep 0.25
    done
    echo "[bip] ERROR: $label did not become ready at $url"
    return 1
}

# 4. Launch offline Metal llama-server on 127.0.0.1:8080 (with Distil LoRA loaded by default)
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
    echo "[bip] Starting offline llama-server on 127.0.0.1:$LLAMA_PORT ($MODEL_BASENAME + $(basename "$DEFAULT_LORA_PATH"))..."
else
    echo "[bip] Starting offline llama-server on 127.0.0.1:$LLAMA_PORT ($MODEL_BASENAME)..."
fi
"$LLAMA_BIN" "${LLAMA_ARGS[@]}" >/tmp/plov-llama.log 2>&1 &
PIDS+=("$!")
wait_for_http "http://127.0.0.1:$LLAMA_PORT/health" "llama-server" 120

# 4b. Bip execution harness (bip/, by Andrii Boiko): BipNative native actions on native.sock and the
#     Bip daemon (21-tool Distil Iter 5 2B MLX executor + firewall) on ui.sock.
discover_bip_model() {
    if [[ -n "${BIP_MODEL_DIR:-}" ]]; then
        echo "$BIP_MODEL_DIR"
        return
    fi
    local mem_gb order candidate
    mem_gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
    if (( mem_gb > 18 )); then order="q8-g64 q4-g64"; else order="q4-g64 q8-g64"; fi
    for candidate in $order; do
        if [[ -f "$BIP_DIR/models/distil_iter5_qwen35_2b/mlx/$candidate/config.json" ]]; then
            echo "$BIP_DIR/models/distil_iter5_qwen35_2b/mlx/$candidate"
            return
        fi
    done
}

fetch_bip_model() {
    local mem_gb quant expected_sha min_free_kb free_kb
    mem_gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
    if (( mem_gb > 18 )); then
        quant="q8-g64"
        expected_sha="b7116889d04522bb4b0a6da5b50d861ff18c8abbc3e345111aa99019e4949ee9"
        min_free_kb=$((5 * 1024 * 1024))
    else
        quant="q4-g64"
        expected_sha="e5b6bc915ab4dbdc9ea64616480d227182c1c9bd3defc4183224ec853b9c1228"
        min_free_kb=$((3 * 1024 * 1024))
    fi
    local name="bip-mlx-iter5-qwen35-2b-$quant.tar"
    local dest="$BIP_DIR/models/distil_iter5_qwen35_2b/mlx"
    local tmp="$BIP_DIR/models/.download/$name"
    free_kb="$(df -k "$ROOT_DIR" | awk 'NR==2 {print $4}')"
    if [[ -n "$free_kb" && "$free_kb" -lt "$min_free_kb" ]]; then
        echo "[bip] Skipping Bip MLX download ($name): tight free disk space; executor runs in rule mode."
        return 1
    fi
    mkdir -p "$dest"
    echo "[bip] Downloading Bip executor model $name (${mem_gb} GB RAM)..."
    if ! download_verified_release_asset "${BIP_RELEASE_REPO}" "models-iter5" "$name" "$tmp" "$expected_sha"; then
        echo "[bip] WARNING: Bip model download failed; the executor runs in rule mode."
        return 1
    fi
    tar -xf "$tmp" -C "$dest" && rm -f "$tmp" && echo "[bip] Bip executor model ready ($quant)."
}

if [[ "$BIP_HARNESS" == "1" && -d "$BIP_DIR/core" ]]; then
    mkdir -p "$BIP_CACHE_DIR" && chmod 700 "$BIP_CACHE_DIR"
    if [[ "$BIP_DOWNLOAD" == "1" && "$NO_AUTO_DOWNLOAD" != "1" && -z "$(discover_bip_model)" ]]; then
        fetch_bip_model || true
    fi
    BIP_NATIVE_BIN="$BIP_DIR/swift/.build/release/BipNative"
    if [[ ! -x "$BIP_NATIVE_BIN" ]]; then
        echo "[bip] Building BipNative (bip/swift)..."
        swift build -c release --package-path "$BIP_DIR/swift" >/tmp/plov-bipnative-build.log 2>&1 \
            || echo "[bip] WARNING: BipNative build failed (see /tmp/plov-bipnative-build.log)"
    fi
    if [[ ! -x "$BIP_DIR/.venv/bin/python" ]]; then
        echo "[bip] Creating Bip harness venv in bip/.venv..."
        (cd "$BIP_DIR" && uv sync --frozen) >/tmp/plov-bip-venv.log 2>&1 \
            || echo "[bip] WARNING: bip/.venv setup failed (see /tmp/plov-bip-venv.log)"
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
            echo "[bip] Starting Bip executor daemon ($(basename "$(dirname "$(dirname "$BIP_MODEL")")")/$(basename "$BIP_MODEL"))..."
        else
            echo "[bip] Starting Bip executor daemon in rule mode..."
        fi
        (cd "$BIP_DIR" && PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 exec .venv/bin/python -m core.daemon "${BIP_DAEMON_ARGS[@]}") \
            >/tmp/plov-bip-daemon.log 2>&1 </dev/null &
        PIDS+=("$!")
        if [[ "$BIP_OVERLAY" == "1" ]]; then
            BIP_OVERLAY_BIN="$BIP_DIR/overlay/.build/release/BipOverlay"
            if [[ ! -x "$BIP_OVERLAY_BIN" || "$BIP_DIR/overlay/Sources/BipOverlay/main.swift" -nt "$BIP_OVERLAY_BIN" ]]; then
                echo "[bip] Building BipOverlay (bip/overlay)..."
                swift build -c release --package-path "$BIP_DIR/overlay" >/tmp/plov-bipoverlay-build.log 2>&1 \
                    || echo "[bip] WARNING: BipOverlay build failed (see /tmp/plov-bipoverlay-build.log)"
            fi
            if [[ -x "$BIP_OVERLAY_BIN" ]]; then
                BIP_OVERLAY_HOTKEYS=0 "$BIP_OVERLAY_BIN" --socket "$BIP_UI_SOCK" --no-menu-bar --no-bubbles \
                    >/tmp/plov-bipoverlay.log 2>&1 </dev/null &
                PIDS+=("$!")
            fi
        fi
    else
        echo "[bip] Bip harness unavailable; the engine keeps its own executor."
    fi
fi

# 5. Launch BIP FastAPI + WebSocket engine on 127.0.0.1:8765
echo "[bip] Starting BIP engine on 127.0.0.1:$ENGINE_PORT..."
PLOV_LLAMA_URL="http://127.0.0.1:$LLAMA_PORT" \
PLOV_LLAMA_BIN="$LLAMA_BIN" \
PLOV_MODEL_PATH="$MODEL_PATH" \
PLOV_MODEL_NAME="$ENGINE_MODEL_DISPLAY" \
PLOV_4B_MODEL_PATH="$MODEL_4B_PATH" \
PLOV_4B_LORA_PATH="${LORA_4B_DEST}" \
PLOV_DRAW_4B_LORA_PATH="${LORA_DRAWING_4B_DEST}" \
PLOV_4B_PORT="$MODEL_4B_PORT" \
PLOV_4B_IDLE_UNLOAD_SEC="$MODEL_4B_IDLE_UNLOAD_SEC" \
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
wait_for_http "http://127.0.0.1:$ENGINE_PORT/health" "bip-engine" 60

# 6. Launch Buddy UI on 127.0.0.1:5173 (if present and enabled)
UI_STARTED=false
if [[ "$LAUNCH_UI" == "1" && -f "$BUDDY_UI_DIR/package.json" ]]; then
    if [[ ! -d "$BUDDY_UI_DIR/node_modules" ]]; then
        echo "[bip] Installing buddy-ui dependencies..."
        (cd "$BUDDY_UI_DIR" && npm install --no-audit --no-fund)
    fi
    echo "[bip] Starting buddy-ui on 127.0.0.1:$UI_PORT..."
    (cd "$BUDDY_UI_DIR" && npm run dev -- --host 127.0.0.1 --port "$UI_PORT" --strictPort) \
        >/tmp/plov-buddy-ui.log 2>&1 &
    PIDS+=("$!")
    if wait_for_http "http://127.0.0.1:$UI_PORT" "buddy-ui" 40; then
        UI_STARTED=true
    fi
fi

# 7. Build, bundle & launch native BIP.app (bundle id dev.plov.app preserved so TCC permissions survive)
APP_STARTED=false
APP_BUNDLE="$APP_DIR/.build/BIP.app"
if [[ "$LAUNCH_APP" == "1" && -f "$APP_DIR/Package.swift" ]]; then
    echo "[bip] Building and signing native BIP.app..."
    if PLOV_APP_BUNDLE_PATH="$APP_BUNDLE" "$APP_DIR/make-bundle.sh" >/tmp/plov-app-build.log 2>&1; then
        APP_EXECUTABLE="$APP_BUNDLE/Contents/MacOS/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP_BUNDLE/Contents/Info.plist")"
        pkill -f "^$APP_EXECUTABLE" 2>/dev/null || true
        pkill -f "^$APP_DIR/.build/Bib.app/Contents/MacOS/" 2>/dev/null || true
        echo "[bip] Starting BIP.app (menu bar + Option+Space hotkey + Approval Card)..."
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
            echo "[bip] WARNING: BIP.app did not start (see /tmp/plov-app.log); engine and UI remain active."
        fi
    else
        echo "[bip] WARNING: BIP.app build failed (see /tmp/plov-app-build.log); engine and UI remain active."
    fi
fi

echo ""
echo "=================================================================="
echo "  BIP LOCAL MAC STACK — 100% OFFLINE ON 127.0.0.1 (≤4B ONLY)"
echo "=================================================================="
if [[ -n "$DEFAULT_LORA_PATH" && -f "$DEFAULT_LORA_PATH" ]]; then
echo "  Fast Tier (2B warm): http://127.0.0.1:$LLAMA_PORT  ($MODEL_BASENAME + $(basename "$DEFAULT_LORA_PATH") · Distil default)"
else
echo "  Fast Tier (2B warm): http://127.0.0.1:$LLAMA_PORT  ($MODEL_BASENAME · $MODEL_TIER)"
fi
if [[ -n "$MODEL_4B_PATH" && -f "$MODEL_4B_PATH" ]]; then
echo "  Deep Tier (4B):      http://127.0.0.1:$MODEL_4B_PORT  ($(basename "$MODEL_4B_PATH") + $(basename "$LORA_4B_DEST") · chat=${PLOV_CHAT_TIER:-auto}, idle unload ${MODEL_4B_IDLE_UNLOAD_SEC}s)"
else
echo "  Deep Tier (4B lazy): not cached (graceful 2B fallback; download via ./start-sample.sh --download-4b)"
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
echo "  macOS Shell:         BIP.app running in Menu Bar (signed bundle: macOS asks for Mic + Speech on first talk)"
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
