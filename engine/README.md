# `engine/` — Plov Offline Computer-Use & Partner Stack Engine

100% offline-first local macOS Computer-Use backend running strictly on `127.0.0.1:8765`, backed by ClickHouse `chDB`, Gradium Hybrid Voice (offline Phonon + online Realtime WS), and Vonage Verify v2 2FA safety gating.

## Architecture

1. **`engine/ax_helper.swift` -> `engine/bin/plov-ax`**
   - Batched `AXUIElementCopyMultipleAttributeValues` BFS capture (`<= 150` nodes, ~33–108 ms) with `AXEnhancedUserInterface` enabled for Chromium/Electron apps.
   - Outputs frontmost app, active window, and interactive elements (`id, role, title, x, y, w, h, enabled`) as compact JSON.
   - Executes `click`, `type`, `hotkey`, and `scroll` via `CGEvent` with built-in destructive action & AX hit-test safety guards (refuses destructive actions unless `--confirmed` is explicitly passed).
2. **`engine/telemetry.py` — ClickHouse `chDB` Persistent Store (`engine/.plov_chdb/`)**
   - Keeps `chdb` imported once inside the persistent Python 3.12 FastAPI process so embedded ClickHouse MergeTree inserts and analytics run in ~2–5 ms with zero network calls (graceful SQLite fallback only if `chdb` is unavailable in tests).
   - Creates 3 MergeTree tables:
     - `agent_actions(ts, app_name, prompt, action, target_id, ax_ms, llm_ms, total_ms, model_mode, success, bytes_sent_cloud)`
     - `security_events(ts, prompt, action, risk, verdict, twofa_method, request_id)`
     - `distil_traces(ts, skill, prompt, ax_json, action_json, approved)`
   - Supports live SQL latency stats (`GET /api/stats`), Distil Labs JSONL streaming export (`GET /api/traces/export`), and optional ClickHouse Cloud batch sync (`POST /api/stats/sync` when `CLICKHOUSE_URL` + `CLICKHOUSE_PASSWORD` are set).
3. **`engine/voice.py` — Gradium Hybrid Voice Daemon**
   - **Offline default (Airplane Mode):** Preloads Gradium Phonon (`ptts`, `gradium/phonon-31m-en`, Apache 2.0) in-process for fast local synthesis via macOS `afplay` or WAV bytes.
   - **Online mode (Gradium Realtime Voice API):** Async WebSocket client (`wss://api.gradium.ai/api/speech/tts` and `wss://api.gradium.ai/api/speech/asr`) using `GRADIUM_API_KEY`, automatically falling back to offline Phonon whenever unconfigured or offline.
   - Endpoints: `GET /api/voice/status`, `POST /api/voice/mode` (`auto` | `offline_phonon` | `online_gradium`), `POST /api/voice/speak` (`{text, play, return_audio?}`). Non-blocking voice synthesis also triggers automatically on command completion/block when `voice_enabled=true`.
4. **`engine/vonage_2fa.py` — Vonage Verify v2 2FA Safety Gate**
   - Real Vonage Verify v2 REST integration (`https://api.nexmo.com/v2/verify` via `VONAGE_API_KEY`, `VONAGE_API_SECRET`, `VONAGE_TEST_NUMBER` / `VONAGE_DEMO_PHONE`) for `risk: high_2fa` destructive actions.
   - Offline/sandbox fallback (`demo_code` logged on server and returned in `sandbox_hint` **only** when `VONAGE_API_KEY` is unset).
   - Endpoints: `POST /api/2fa/start`, `POST /api/2fa/verify` — logs every challenge and verification attempt into `security_events` in `chDB` and broadcasts live `beam: "alert"` / `"done"` events over `WS /ws`.
5. **`engine/server.py` (`127.0.0.1:8765`)**
   - Python 3.12 FastAPI + WebSocket daemon connecting `plov-ax` to local `/opt/homebrew/bin/llama-server` (`127.0.0.1:8080`, Metal GPU `-ngl 99 --flash-attn on --offline`, strict JSON schema, `enable_thinking: false`).
   - Preserves all core endpoints (`/health`, `/api/ax`, `/api/skills`, `/api/skills/reload`, `/api/state`, `/api/command`, `WS /ws`) and adds the partner endpoints above.
6. **Open Skill Plugins (`engine/skills/*.json` and optional `skills/*.json`)**
   - Drop any `.json` plugin file to add a new creative skill (e.g., Chess Coach, Creative DJ) with zero server restart.

## Quick Commands

```bash
# Setup Python 3.12 venv with binary wheels (chdb + ptts)
(cd engine && uv venv --python 3.12 .venv \
  && uv pip install --python .venv/bin/python --only-binary=:all: chdb ptts \
  && uv pip install --python .venv/bin/python -r requirements.txt)

# Run focused partner unit tests
./engine/.venv/bin/pytest engine/tests/test_partners.py -v

# Compile AX helper
mkdir -p engine/bin
swiftc -O engine/ax_helper.swift -o engine/bin/plov-ax

# Test live AX capture
./engine/bin/plov-ax dump

# Start the full local preview stack (llama-server :8080 + engine :8765 + buddy-ui :5173)
./start-sample.sh
```
