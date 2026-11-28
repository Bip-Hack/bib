# `engine/` — Plov Offline Computer-Use Preview Engine

100% offline local macOS Computer-Use backend running strictly on `127.0.0.1`.

## Architecture

1. **`engine/ax_helper.swift` -> `engine/bin/plov-ax`**
   - Batched `AXUIElementCopyMultipleAttributeValues` BFS capture (`<= 150` nodes, ~33–108 ms) with `AXEnhancedUserInterface` enabled for Chromium/Electron apps.
   - Outputs frontmost app, active window, and interactive elements (`id, role, title, x, y, w, h, enabled`) as compact JSON.
   - Executes `click`, `type`, `hotkey`, and `scroll` via `CGEvent` with built-in destructive action & AX hit-test safety guards (refuses destructive actions unless `--confirmed` is explicitly passed).
2. **`engine/server.py` (`127.0.0.1:8765`)**
   - Python 3.12 FastAPI + WebSocket daemon connecting `plov-ax` to local `/opt/homebrew/bin/llama-server` (`127.0.0.1:8080`, Metal GPU `-ngl 99 --flash-attn on --offline`, strict JSON schema, `enable_thinking: false`).
   - Endpoints:
     - `GET /health` — offline readiness, `llama-server` model status, AX permission, loaded skills
     - `GET /api/ax` — live batched AX tree dump
     - `GET /api/skills` & `POST /api/skills/reload` — hot-reloading open skill plugins
     - `POST /api/command` — `{prompt, dry_run?, confirmed?, skill?, mode?}` -> captures AX tree, runs local SLM, enforces safety guard, executes if safe & `!dry_run`, broadcasts live state
     - `WS /ws` — broadcasts `{state: "default"|"working"|"sleeping", beam: "idle"|"active"|"alert"|"done", action, target_rect, latency_ms, speech, model, ...}` to `buddy-ui` and the macOS `OverlayWindow`
3. **Open Skill Plugins (`engine/skills/*.json` and optional `skills/*.json`)**
   - Drop any `.json` plugin file to add a new creative skill (e.g., Chess Coach, Creative DJ) with zero server restart.

## Quick Commands

```bash
# Compile AX helper
mkdir -p engine/bin
swiftc -O engine/ax_helper.swift -o engine/bin/plov-ax

# Test live AX capture
./engine/bin/plov-ax dump

# Start the full local preview stack (llama-server :8080 + engine :8765 + buddy-ui :5173)
./start-sample.sh
```
