#!/usr/bin/env bash
# 60-second BIP self-check on Linux: setup checks, then a live engine smoke test.
#   ./linux/check.sh            # checks + smoke against a running engine (start-linux.sh)
#   ./linux/check.sh --no-smoke # setup checks only
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$REPO/engine/.venv-linux"
PY="$VENV/bin/python"
[[ -x "$PY" ]] || PY="$(command -v python3)"
ENGINE_URL="${BIB_ENGINE_URL:-http://127.0.0.1:8765}"
PASS=0 FAIL=0 WARN=0
ok()   { echo "  ok    $*"; PASS=$((PASS + 1)); }
bad()  { echo "  FAIL  $*"; FAIL=$((FAIL + 1)); }
warn() { echo "  warn  $*"; WARN=$((WARN + 1)); }
deadline=$((SECONDS + 60))

echo "BIP Linux check ($(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown distro}"), session: ${XDG_SESSION_TYPE:-unknown})"

echo "Setup"
[[ -x "$VENV/bin/python" ]] && ok "venv $VENV" || bad "no venv: run ./linux/start-linux.sh --setup"
"$PY" -c 'import sys; assert sys.version_info >= (3, 10)' 2>/dev/null && ok "python $("$PY" -V 2>&1)" || bad "python >= 3.10 needed"
"$PY" -c 'import gi; gi.require_version("Atspi", "2.0"); from gi.repository import Atspi' 2>/dev/null \
    && ok "AT-SPI bindings (gi Atspi 2.0)" || bad "AT-SPI bindings missing: apt install python3-gi gir1.2-atspi-2.0"
if command -v gsettings >/dev/null; then
    [[ "$(gsettings get org.gnome.desktop.interface toolkit-accessibility 2>/dev/null)" == "true" ]] \
        && ok "toolkit-accessibility on" || warn "toolkit-accessibility off: gsettings set org.gnome.desktop.interface toolkit-accessibility true"
fi
for mod in fastapi uvicorn httpx websockets faster_whisper sounddevice webview; do
    "$PY" -c "import $mod" 2>/dev/null && ok "python module $mod" || warn "python module $mod missing (pip install -r linux/requirements.txt)"
done
"$PY" -c 'import chdb' 2>/dev/null && ok "chDB telemetry" || warn "chdb missing: telemetry uses the SQLite fallback"
if [[ "${XDG_SESSION_TYPE:-x11}" == "wayland" ]]; then
    command -v ydotool >/dev/null && ok "ydotool (Wayland input)" || warn "ydotool missing: clicks fall back to AT-SPI actions only"
else
    command -v xdotool >/dev/null && ok "xdotool (X11 input)" || warn "xdotool missing: apt install xdotool"
fi
if command -v pw-play >/dev/null || command -v paplay >/dev/null || command -v aplay >/dev/null; then
    ok "audio player"
else
    bad "no pw-play/paplay/aplay: BIP cannot speak"
fi
[[ -n "$(grep -s '^GRADIUM_API_KEY=.\+' "$REPO/.env")" ]] && ok "Gradium Realtime key in .env" \
    || warn "no GRADIUM_API_KEY in .env: voice uses Phonon offline, then espeak-ng"
command -v espeak-ng >/dev/null && ok "espeak-ng (last-resort voice)" || warn "espeak-ng missing"
command -v llama-server >/dev/null || ls "$HOME/.cache/plov-bin"/*/llama-server >/dev/null 2>&1 \
    && ok "llama-server" || warn "llama-server not found (docs/LINUX.md: build llama.cpp)"
[[ -f "${PLOV_MODEL_PATH:-$HOME/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf}" ]] && ok "Qwen3.5-2B GGUF" || warn "base GGUF missing (start-linux.sh --setup downloads it)"

echo "Accessibility tree"
dump="$(timeout 15 "$PY" "$REPO/engine/ax_linux.py" dump 2>/dev/null)"
if [[ -n "$dump" ]] && echo "$dump" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"]; print(d["app"]["name"], len(d["elements"]), "elements", d["capture_ms"], "ms")' >/tmp/bip-check-ax 2>/dev/null; then
    ok "capture: $(cat /tmp/bip-check-ax)"
else
    warn "no capture (focus a GTK/Qt app; Chromium needs --force-renderer-accessibility)"
fi

if [[ "${1:-}" != "--no-smoke" ]]; then
    echo "Smoke (engine at $ENGINE_URL)"
    if curl -fsS --max-time 3 "$ENGINE_URL/health" -o /tmp/bip-check-health; then
        ok "engine /health"
        "$PY" -c 'import json; d=json.load(open("/tmp/bip-check-health")); print("  info  llm:", d.get("llm_ready", d.get("llama_ready")), " ax:", d.get("ax_trusted"), " app:", (d.get("frontmost_app") or {}).get("name"))' 2>/dev/null
        remaining=$((deadline - SECONDS)); (( remaining < 10 )) && remaining=10
        code="$(curl -sS -o /tmp/bip-check-cmd -w '%{http_code}' --max-time "$remaining" -X POST \
            -H 'Content-Type: application/json' -d '{"prompt":"what time is it"}' "$ENGINE_URL/api/command")"
        [[ "$code" == "200" ]] && ok "/api/command answered: $(head -c 160 /tmp/bip-check-cmd)" || bad "/api/command HTTP $code"
    else
        warn "engine not running: start it with ./linux/start-linux.sh, then rerun"
    fi
fi

echo "Result: $PASS ok, $WARN warnings, $FAIL failed ($SECONDS s)"
(( FAIL == 0 ))
