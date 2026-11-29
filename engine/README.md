# `engine/` — BIP Offline Computer-Use & Partner Stack Engine

100% offline-first local macOS Computer-Use backend running strictly on `127.0.0.1:8765`, combining compiled native Swift `plov-ax` (with optional [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop) Apache-2.0 support), local Metal `llama-server` (**Distil-trained `Qwen3.5-2B` + LoRA default on `:8080`**, lazy **Distil-trained `Qwen3.5-4B` + R3 LoRA** deep tier on `:8081`, strict `≤4B` limit), persistent warm `whisper-server` STT, ClickHouse `chDB`, Gradium Hybrid Voice (offline Phonon + online Realtime WS), Vonage Verify v2 2FA safety gating, Accessibility Browser Mode, F13 / local Drawing DSL, and opt-in Cloud Brain + Online Research.

## Architecture

1. **`engine/agent_desktop.py` — Hybrid Accessibility Driver (`agent-desktop` primary + `plov-ax` fallback)**
   - Prefers `vercel-labs/agent-desktop` CLI when installed (`PLOV_AX_BACKEND=auto|agent-desktop|plov-ax`), capturing structured accessibility snapshots with snapshot-scoped refs (`@s...:e...`), normalized `AX*` roles, names, bounds, and measured latency in ms.
   - Executes semantic ref-based `click`, `double-click` (`--headed`), `type`, `press`, `focus` / `focus-window`, `launch`, and `scroll` commands without guessing screen coordinates.
   - Automatically falls back to compiled Swift `engine/bin/plov-ax` (`engine/ax_helper.swift`) whenever `agent-desktop` is absent, disabled, or returns an observation/execution error, tagging every response and telemetry row with `backend: "agent-desktop" | "plov-ax"`.
   - **Critical Safety Invariant:** Plov's destructive-action guard + Vonage Verify v2 2FA Crimson freeze always executes **before** any `agent-desktop` or `plov-ax` mutation (plus defense-in-depth checks inside `agent_desktop.py` and `ax_helper.swift`).
2. **`engine/ax_helper.swift` -> `engine/bin/plov-ax` (Native Swift Fallback)**
   - Batched `AXUIElementCopyMultipleAttributeValues` BFS capture (`<= 150` nodes, ~33–108 ms) with `AXEnhancedUserInterface` enabled for Chromium/Electron apps.
   - Outputs frontmost app, active window, and interactive elements (`id, role, title, x, y, w, h, enabled`) as compact JSON.
   - Executes `click`, `type`, `hotkey`, and `scroll` via `CGEvent` with built-in destructive action & AX hit-test safety guards (refuses destructive actions unless `--confirmed` is explicitly passed).
3. **`engine/telemetry.py` — ClickHouse `chDB` Persistent Store (`engine/.plov_chdb/`)**
   - Keeps `chdb` imported once inside the persistent Python 3.12 FastAPI process so embedded ClickHouse MergeTree inserts and analytics run in ~2–5 ms with zero network calls (graceful SQLite fallback only if `chdb` is unavailable in tests).
   - Creates 3 MergeTree tables:
     - `agent_actions(ts, app_name, prompt, action, target_id, ax_ms, llm_ms, total_ms, model_mode, ax_backend, success, bytes_sent_cloud)`
     - `security_events(ts, prompt, action, risk, verdict, twofa_method, request_id)`
     - `distil_traces(ts, skill, prompt, ax_json, action_json, approved)`
   - Supports live SQL latency stats (`GET /api/stats`, including `ax_backend_counts`), Distil Labs JSONL streaming export (`GET /api/traces/export`), and optional ClickHouse Cloud batch sync (`POST /api/stats/sync` when `CLICKHOUSE_URL` + `CLICKHOUSE_PASSWORD` are set).
4. **`engine/voice.py` — Gradium Hybrid Voice Daemon**
   - **Offline default (Airplane Mode):** Preloads Gradium Phonon (`ptts`, `gradium/phonon-31m-en`, Apache 2.0) in-process for fast local synthesis via macOS `afplay` or WAV bytes.
   - **Online mode (Gradium Realtime Voice API):** Async WebSocket client (`wss://api.gradium.ai/api/speech/tts` and `wss://api.gradium.ai/api/speech/asr`) using `GRADIUM_API_KEY`, automatically falling back to offline Phonon whenever unconfigured or offline.
   - Endpoints: `GET /api/voice/status`, `POST /api/voice/mode` (`auto` | `offline_phonon` | `online_gradium`), `POST /api/voice/speak` (`{text, play, return_audio?}`). Non-blocking voice synthesis also triggers automatically on command completion/block when `voice_enabled=true`.
5. **`engine/vonage_2fa.py` — Vonage Verify v2 2FA Safety Gate**
   - Real Vonage Verify v2 REST integration (`https://api.nexmo.com/v2/verify` via `VONAGE_API_KEY`, `VONAGE_API_SECRET`, `VONAGE_TEST_NUMBER` / `VONAGE_DEMO_PHONE`) for `risk: high_2fa` destructive actions.
   - Offline/sandbox fallback (`demo_code` logged on server and returned in `sandbox_hint` **only** when `VONAGE_API_KEY` is unset).
   - Endpoints: `POST /api/2fa/start`, `POST /api/2fa/verify` — logs every challenge and verification attempt into `security_events` in `chDB` and broadcasts live `beam: "alert"` / `"done"` events over `WS /ws`.
6. **`engine/server.py` (`127.0.0.1:8765`)**
   - Python 3.12 FastAPI + WebSocket daemon connecting `plov-ax` / `agent-desktop` to local `/opt/homebrew/bin/llama-server` (`127.0.0.1:8080`, Metal GPU `-ngl 99 --flash-attn on --offline`, strict JSON schema, `enable_thinking: false`).
   - Auto-discovers cached **2B** GGUF + `bib-distil-2b-lora.gguf` first (with lazy Distil `Qwen3.5-4B` + `bib-qwen3.5-4b-r3-lora.gguf` on `:8081` auto-unloading after `120 s` on `<=18 GB` Macs / `300 s` on `>=24 GB` Macs, and in-place `POST /lora-adapters` hot-swap for Compare Mode).
   - Also integrates `engine/settings_store.py` + `engine/cloud_brain.py` (opt-in Cloud Brain with automatic Wi-Fi offline fallback), `engine/f13_draw.py` + `engine/drawing_dsl.py` (feature-flagged F13 SVG streaming + offline Drawing DSL), `engine/tavily_search.py` + `engine/gemini_answer.py` (opt-in PII-scrubbed Online Research), and persistent warm `whisper-server` STT.
7. **Experience layer (`intent.py`, `grounding.py`, `quick_answers.py`, `multistep.py`, `persona.py`)**
   - `intent.py` classifies every push-to-talk turn (chat, action, teach, approve, reject, undo, clarify) in well under a millisecond, so `POST /api/voice/stream-turn` hands UI requests to the same grounded, 2FA-gated `/api/command` pipeline the Command HUD uses, and a spoken "yes" / "no" answers a pending Approval Card (never a 2FA hold).
   - `grounding.py` cross-checks the model's `target_id` against what the user literally named (EN/DE alias table, so "wallpaper" finds "Hintergrundbild"), repairs neighbour picks, asks a clarifying question on vague or tied requests, keeps keystrokes in real text inputs, and turns "search for X" in a browser into typing into the address field plus Return. After a click, `plov-ax` reports `pressed_label` and BIP says so if it hit something else.
   - `quick_answers.py` answers arithmetic, time/date, jokes (curated bank) and live-data questions while offline without the LLM, so BIP never invents a weather report.
   - `multistep.py` plans chained requests ("new tab, then go to apple.com") on the Distil 4B tier with a bounded thinking budget and executes them step by step, re-grounding each target on the live screen; any destructive step freezes the whole plan behind 2FA.
   - Chat replies use BIP's persona prompt plus few-shot timing examples on the warm Distil 4B (`PLOV_CHAT_TIER=auto`), with the 2B as instant fallback while the 4B warms up.
8. **`engine/browser.py` + `engine/browser_mode.py` - Browser Mode (Safari + Chrome)**
   - Deterministic intent parser for open, search, summarize, read, scroll, back/forward/reload, new/switch/list tabs, find, click, fill and submit; the frozen Contract v2 model is untouched.
   - Drives one browser process by pid through `plov-ax`: `web-dump`/`web-act` read and act on the AXWebArea, `web-nav` writes the address bar, `web-tabs` lists and selects tabs, `web-history` presses the toolbar buttons, `browser-pick` skips headless automation instances. AppleScript is only a fallback when exactly one instance runs.
   - Opening and searching need the network and are labelled online; reading, summarizing (local Qwen), finding, scrolling and tab switching work offline on loaded pages.
   - Clicks, fills and submits always wait for the approval card; payments, sending, destructive actions and credential submits also need 2FA. Password, code and card fields are never typed into.
   - `GET /api/browser/status` reports the frontmost browser, connectivity and active page. Demo script: [`docs/BROWSER_MODE.md`](../docs/BROWSER_MODE.md).
9. **Open Skill Plugins (`engine/skills/*.json` and optional `skills/*.json`)**
   - Drop any `.json` plugin file to add a new creative skill (e.g., Chess Coach, Creative DJ) with zero server restart.

---

## Application Coverage (`agent-desktop` + `plov-ax`)

| Surface / App Class | Examples | Support Level | Notes |
|---|---|---|---|
| **Native macOS AppKit / SwiftUI apps** | Finder, Notes, Calendar, Mail, Safari, System Settings, Preview, Terminal, Keynote, Chess.app | **Full** | Fast native AX tree with `@s...:e...` semantic refs (`agent-desktop`) and batched `AXUIElementCopyMultipleAttributeValues` fallback (`plov-ax`). |
| **Electron & Chromium desktop apps** | VS Code, Slack, Figma, Discord, Linear, Notion, Obsidian | **Full** | `agent-desktop` drives renderer accessibility natively; `plov-ax` sets `AXEnhancedUserInterface=true` to expose Chromium DOM controls. |
| **Web browsers (full web DOM AX tree)** | Google Chrome, Safari, Arc, Brave, Edge | **Full** | Buttons, links, inputs, tabs, dialogs, and ARIA landmarks are surfaced directly from the browser accessibility tree — no screenshot OCR required. |
| **System surfaces** | Dock, Menu Bar, Sheets, Alerts, Popovers | **Full** | Supported via `agent-desktop snapshot --surface <dock|menu|sheet|alert|popover>`. |
| **Pure pixel-canvas / streamed views** | OpenGL/Metal 3D games, raw `<canvas>` whiteboards without ARIA, VNC / RDP / remote-desktop streams | **Limited (AX-blind)** | These apps expose only a single opaque window or canvas element to macOS Accessibility, so AX-only drivers cannot read internal buttons/text. Plov transparently degrades to highlight/hotkey/speak or app-level controls rather than hallucinating clicks. |

---

## Quick Commands

```bash
# Install vercel-labs/agent-desktop CLI (Apache-2.0)
npm install -g agent-desktop
agent-desktop --version && agent-desktop status

# Setup Python 3.12 venv with binary wheels (chdb + ptts)
(cd engine && uv venv --python 3.12 .venv \
  && uv pip install --python .venv/bin/python --only-binary=:all: chdb ptts \
  && uv pip install --python .venv/bin/python -r requirements.txt pytest anyio)

# Run all engine unit tests (partners + agent-desktop + safety invariant)
./engine/.venv/bin/pytest engine/tests/ -v

# Compile native Swift AX fallback helper
mkdir -p engine/bin
swiftc -O engine/ax_helper.swift -o engine/bin/plov-ax

# Test live AX capture
agent-desktop snapshot --surface dock --compact -i --include-bounds
./engine/bin/plov-ax dump

# Browser mode: read the front browser page, list its tabs
./engine/bin/plov-ax web-dump --max-text-chars 400
./engine/bin/plov-ax web-tabs --pid "$(./engine/bin/plov-ax status | python3 -c 'import json,sys; print(json.load(sys.stdin)["app"]["pid"])')"
curl -s http://127.0.0.1:8765/api/browser/status

# Start the full local stack (downloads Qwen3.5-2B on first run; auto-loads Distil LoRA if cached)
./start-sample.sh --download-2b
# Optional overrides:
# PLOV_AX_BACKEND=plov-ax ./start-sample.sh
# ./start-sample.sh --compare
```
