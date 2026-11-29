# `engine/` — Bib Offline Computer-Use & Partner Stack Engine

100% offline-first local macOS Computer-Use backend running strictly on `127.0.0.1:8765`, combining [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop) (Apache-2.0) with Bib's native Swift `plov-ax` fallback, local Metal `llama-server` (always-warm Qwen3.5-2B on `:8080`, lazy Qwen3-8B on `:8081`), ClickHouse `chDB`, Gradium Hybrid Voice (offline Phonon + online Realtime WS), and Vonage Verify v2 2FA safety gating.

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
   - Keeps `chdb` imported once inside the persistent Python 3.12 FastAPI process, so MergeTree inserts and analytics stay in-process with zero network calls (a persistent insert plus aggregate measured 2.7 ms on day one, against about 5 s for a fresh `import chdb`; see [`docs/notes/FEASIBILITY.md`](../docs/notes/FEASIBILITY.md)).
   - Falls back to SQLite with the same API when `chdb` cannot be imported (for example on a platform without a `chdb` wheel); `/api/stats` reports which backend is active.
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
   - Python 3.12 FastAPI + WebSocket daemon connecting `agent_desktop` / `plov-ax` to local `/opt/homebrew/bin/llama-server` (`127.0.0.1:8080`, Metal GPU `-ngl 99 --flash-attn on --offline`, strict JSON schema, `enable_thinking: false`).
   - Resolves the model as explicit `PLOV_MODEL_PATH`, then a cached 2B, then 4B, then `Qwen3.5-0.8B-Q4_K_M.gguf` in `~/.cache/plov-models/` (`discover_local_model`; `start-sample.sh` uses the same order).
   - [`router.py`](router.py) adds the deep tier: Qwen3-8B on `127.0.0.1:8081` (`PLOV_8B_PORT`), started lazily for multi-step, Teach and invalid fast-tier output, prewarmed for chat on Macs with at least 24 GB RAM (`PLOV_8B_PREWARM_MIN_RAM_GB`), and unloaded after 300 idle seconds (`PLOV_8B_IDLE_UNLOAD_SEC`). Planner calls think with a per-request budget (`PLOV_8B_THINKING_BUDGET`) under the server ceiling (`PLOV_8B_REASONING_BUDGET`, default 384).
   - [`compare.py`](compare.py) runs Base vs Bib: the trained model loads lazily on `127.0.0.1:8082` (`BIB_TRAINED_PORT`) from `BIB_TRAINED_MODEL_PATH` or `BIB_TRAINED_LORA_PATH`; endpoints `GET /api/compare/status`, `POST /api/compare/toggle|reset|verdict|preview`.
   - Exposes `llama_model`, `model_file`, `model_tier`, `model_quant`, `ax_backend`, `agent_desktop_available`, and `agent_desktop_version` on `/health`, `/api/health`, and the `WS /ws` hello event.
7. **Experience layer (`intent.py`, `grounding.py`, `quick_answers.py`, `multistep.py`, `persona.py`)**
   - `intent.py` classifies every push-to-talk turn (chat, action, teach, approve, reject, undo, clarify) in well under a millisecond, so `POST /api/voice/stream-turn` hands UI requests to the same grounded, 2FA-gated `/api/command` pipeline the Command HUD uses, and a spoken "yes" / "no" answers a pending Approval Card (never a 2FA hold).
   - `grounding.py` cross-checks the model's `target_id` against what the user literally named (EN/DE alias table, so "wallpaper" finds "Hintergrundbild"), repairs neighbour picks, asks a clarifying question on vague or tied requests, keeps keystrokes in real text inputs, and turns "search for X" in a browser into typing into the address field plus Return. After a click, `plov-ax` reports `pressed_label` and Bib says so if it hit something else.
   - `quick_answers.py` answers arithmetic, time/date, jokes (curated bank) and live-data questions while offline without the LLM, so Bib never invents a weather report.
   - `multistep.py` plans chained requests ("new tab, then go to apple.com") on the 8B tier with a bounded thinking budget and executes them step by step, re-grounding each target on the live screen; any destructive step freezes the whole plan behind 2FA.
   - Chat replies use Bib's persona prompt plus few-shot timing examples on the warm 8B (`PLOV_CHAT_TIER=auto`), with the 2B as instant fallback while the 8B warms up.
8. **`engine/browser.py` + `engine/browser_mode.py` - Browser Mode (Safari + Chrome)**
   - Deterministic intent parser for open, search, summarize, read, scroll, back/forward/reload, new/switch/list tabs, find, click, fill and submit; the frozen Contract v2 model is untouched.
   - Drives one browser process by pid through `plov-ax`: `web-dump`/`web-act` read and act on the AXWebArea, `web-nav` writes the address bar, `web-tabs` lists and selects tabs, `web-history` presses the toolbar buttons, `browser-pick` skips headless automation instances. AppleScript is only a fallback when exactly one instance runs.
   - Opening and searching need the network and are labelled online; reading, summarizing (local Qwen), finding, scrolling and tab switching work offline on loaded pages.
   - Clicks, fills and submits always wait for the approval card; payments, sending, destructive actions and credential submits also need 2FA. Password, code and card fields are never typed into.
   - `GET /api/browser/status` reports the frontmost browser, connectivity and active page. Demo script: [`docs/BROWSER_MODE.md`](../docs/BROWSER_MODE.md).
9. **`engine/settings_store.py` + `engine/cloud_brain.py` - Settings and optional Cloud Brain**
   - The macOS Settings window keeps preferences in `UserDefaults` and cloud keys in the Keychain, and pushes the active configuration to `POST /api/settings` (`GET /api/settings` reads it back with the phone number masked).
   - Settings cover the approval policy (`always` by default, or `risky_only`), dry run, offline-only kill switch, Spicy mode, the 2FA phone number and Cloud Brain routing; `GET /api/models/status` lists the local model inventory.
   - Cloud Brain (Anthropic Claude Opus 5.5 or Gemini) is off by default. Clicks, typing, Teach Mode, voice and private prompts always stay local, screen context goes out only with `allow_screen_context_to_cloud`, and a failed cloud call hands the turn back to the local models (`handoff_status: offline_fallback`).
   - Keys reach the engine through `POST /api/cloud/key` (or the local `.env`), live in memory only and are never returned by a GET. The app reports Wi-Fi changes from `NWPathMonitor` to `POST /api/cloud/network`, which drives the handoff, and `POST /api/cloud/test` checks the configured provider.
   - `GET /api/history` and `POST /api/memory/clear` back the History tab.
10. **Open Skill Plugins (`engine/skills/*.json` and optional `skills/*.json`)**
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

# Start the full local preview stack (picks a cached 2B GGUF, then 4B, then 0.8B)
./start-sample.sh
# Optional overrides:
# PLOV_AX_BACKEND=plov-ax ./start-sample.sh
# PLOV_MODEL_PATH="$HOME/.cache/plov-models/Qwen3.5-4B-Q4_K_M.gguf" ./start-sample.sh
```
