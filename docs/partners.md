# BIP Partner Integrations

Every partner technology in **BIP** plays a concrete, user-visible role in the desktop product — never a dead stub or checkbox. **Offline execution on Apple Silicon is always the default** (`127.0.0.1`, 0 bytes egress); online partner features opt in cleanly and degrade gracefully when Wi-Fi is off.

## Summary Matrix

| Partner | Real Role in BIP | Default / Offline Behavior | Online Behavior | Key Code & Endpoints |
|---|---|---|---|---|
| **Distil Labs** | Fine-tuned 4-tier on-device `AX tree → 6-key JSON` decision SLMs (`0.8B`/`2B`/`4B`/`8B`, `2B` **99% vs 57% base**, `8B` **100%**, **100% safety**), `4B` Drawing DSL (**100% valid multi-part**), and reproducible held-out evals | 100% offline via local Metal `llama-server` (`:8080`, auto-loaded `bib-distil-2b-lora.gguf`) + strict JSON schema grammar | Distil CLI synthgen / training / eval (`$45.67` settled from `$350.00` balance) | [`distil/`](../distil/README.md), [`distil/results/BENCHMARK_TABLE.md`](../distil/results/BENCHMARK_TABLE.md), [`engine/server.py`](../engine/server.py) (`prune_elements_contract_v2`, `DECISION_JSON_SCHEMA`, `GET /api/traces/export`) |
| **F13** | Live interactive SVG explanations (ER tables, spending charts, code flows, lasso breakdowns) with animated draw-on reveal, hover/click part highlighting, and BIP pointing while speaking + SVG-to-3D buddy silhouettes | Fast offline **BIP Drawing DSL** streaming per-shape strokes from local Qwen (`IncrementalPartParser`, 0 cloud bytes) + <1 ms deterministic DSL fallback | Streams editable SVGs from `POST https://api.f13.com/v1/generations` (`Authorization: Bearer f13_sk_live_*`) consuming SSE `delta`, `diagram.parts`, `saved`, `done` frames | [`engine/f13_draw.py`](../engine/f13_draw.py), [`engine/drawing_dsl.py`](../engine/drawing_dsl.py), `POST /api/draw`, `POST /api/draw/stream`, [`InteractiveDrawingCanvas.tsx`](../buddy-ui/src/components/InteractiveDrawingCanvas.tsx) |
| **ClickHouse (`chDB`)** | Embedded local SQL action memory, time-saved analytics, top-apps insights, latency telemetry, 2FA audit log, and Distil trace store | 100% offline in-process `chdb` (`MergeTree`) in `engine/` (~2–5 ms queries) | Optional batch sync to ClickHouse Cloud (`POST /api/stats/sync`) | [`engine/telemetry.py`](../engine/telemetry.py), `GET /api/stats`, `GET /api/memory`, [`Rail.tsx`](../buddy-ui/src/components/Rail.tsx) |
| **Gradium** | Hybrid voice output & push-to-talk speech loop | 100% offline local **Phonon 31M** (`ptts`, `gradium/phonon-31m-en`) with sentence-chunked streaming playback | Gradium Realtime WS TTS (48 kHz `pcm`) & ASR (`pcm` 8–48 kHz), verified live with a TTS→ASR round trip; any error falls back to Phonon | [`engine/voice.py`](../engine/voice.py), `POST /api/voice/stream-turn`, `/api/voice/speak`, `/api/voice/mode`, `/api/voice/toggle`, `/api/voice/transcribe` |
| **Vonage** | Verify v2 2FA safety circuit-breaker for high-risk / destructive desktop actions | Offline Airplane Mode 6-digit sandbox gate (still blocks mutation until verified) | Live Vonage Verify v2 SMS OTP (`POST https://api.nexmo.com/v2/verify`) via `VONAGE_API_KEY` + `VONAGE_API_SECRET` | [`engine/vonage_2fa.py`](../engine/vonage_2fa.py), `POST /api/2fa/start`, `POST /api/2fa/verify`, [`SafetyHold.tsx`](../buddy-ui/src/components/SafetyHold.tsx), [`BipSafetyHoldCard.swift`](../app/Sources/PlovApp/ControlRoom/BipSafetyHoldCard.swift) |
| **Tavily** | Opt-in **Online Research Mode** for factual / current-info questions with PII scrubbing and source citations | **Offline stays default** (`online_research_enabled = false`, 0 bytes sent); falls back cleanly to local Qwen if Wi-Fi drops | Searches `POST https://api.tavily.com/search` (`TAVILY_API_KEY`), labels answer unmistakably as **`ONLINE · TAVILY`** with clickable sources & byte counter | [`engine/tavily_search.py`](../engine/tavily_search.py), `GET /api/research/status`, `POST /api/research/mode`, `POST /api/research/search`, [`Answer.tsx`](../buddy-ui/src/components/Answer.tsx) |
| **Google Gemini** | Writes BIP's spoken answer in Online Research mode, grounded only on the Tavily sources, and serves as an optional Cloud Brain provider (off by default) | Never called offline or with Online Research / Cloud Brain off (0 bytes); Tavily's own answer or local Qwen is used instead | `POST .../v1beta/models/{GEMINI_MODEL}:generateContent` (`x-goog-api-key` header), 503 fallback chain, 429 turns it off for the session, labelled **`ONLINE · TAVILY + GEMINI`** | [`engine/gemini_answer.py`](../engine/gemini_answer.py), [`engine/cloud_brain.py`](../engine/cloud_brain.py), `GET /api/research/status` (`gemini` block) |
| **Aikido Security** | Continuous repo SAST / SCA / secret hygiene & PR gating | `.aikido` repo policy + local secret/loopback/dependency pre-scans verified clean | Aikido GitHub App PR gating + CI `aikido-local-scanner` job when `AIKIDO_API_KEY` is set + free `@aikidosec/safe-chain` | [`.aikido`](../.aikido), [`.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml), [`docs/aikido.md`](aikido.md) |

---

## 1. Distil Labs — On-Device Decision SLM & Eval Harness

- **What it does:** Trains and evaluates BIP's compact local decision model (`visual_task: false`, `output_is_json: true`) that maps a pruned macOS Accessibility tree (`<= 60` elements, no coordinates, `AXSecureTextField` redacted) + user goal into a strict 6-key JSON action (`action`, `target_id`, `text`, `keys`, `query`, `risk`).
- **Shared frozen contract:** [`engine/server.py`](../engine/server.py) (`prune_elements_contract_v2`, `serialize_screen_contract_v2`, `DECISION_JSON_SCHEMA`) enforces the exact same input order (`Screen → Question`) and output grammar validated by [`distil/validate_dataset.py`](../distil/validate_dataset.py) and evaluated by [`distil/eval_models.py`](../distil/eval_models.py).
- **Trained 4-tier sweep + Drawing DSL:** All four action tiers (`0.8B` **97%**, `2B` **99%**, `4B` **99%**, `8B` **100%** on the locked 100-row held-out vs `51%–83%` base; `100%` safety recall / `0%` FPR; `18% → 100%` on YouTube/Spotify shortcuts) plus the `Qwen3.5-4B` Drawing DSL (`100%` valid multi-part, `95.8%` judge score) are exported as `Q4_K_M`-compatible LoRA GGUFs (`98–324 MB`). Full numbers and raw JSON reports: [`distil/results/BENCHMARK_TABLE.md`](../distil/results/BENCHMARK_TABLE.md).
- **Live trace flywheel:** Every desktop command logs a clean training trace into ClickHouse `chDB` (`distil_traces`), exportable anytime as Distil-compatible chat JSONL via `GET /api/traces/export`.

---

## 2. ClickHouse (`chDB`) — Local Action Memory & Analytics

- **What it does:** Runs ClickHouse **`chDB`** in-process inside the persistent Python 3.12 engine (`engine/.plov_chdb`) across three `MergeTree` tables:
  - `plov.agent_actions` — every action, app name, prompt, AX/LLM/total latency, model mode, backend, success flag, and exact `bytes_sent_cloud`.
  - `plov.security_events` — every destructive action hold and Vonage 2FA challenge/approval/denial.
  - `plov.distil_traces` — approved/unapproved AX-tree decision traces for Distil JSONL export.
- **User-facing memory & analytics (visible in the UI and queryable by BIP):**
  - **Time Saved Today:** ClickHouse SQL computes `actions_today`, `seconds_saved_today`, `minutes_saved_today`, and a natural headline such as *"BIP saved you 2.4 min today"*.
  - **Apps You Need Help With:** SQL `GROUP BY app_name` with `topK(1)(action)` ranks the macOS apps where the user leans on BIP most (e.g., Figma, Safari, Finder, Terminal), with proportional bars in the UI.
  - **Recent Action Memory:** Ordered live feed of recent actions with app pill, prompt, latency (`ms`), and an `ONLINE` pill whenever cloud egress (`bytes_sent_cloud > 0`) occurred.
  - **BIP Self-Memory Q&A (100% offline):** Asking BIP *"How much time did BIP save me today?"*, *"Which apps do I need help with most?"*, or *"Show my recent actions"* runs a direct local `chDB` SQL query (`TelemetryStore.answer_memory_question`) in ~2 ms with zero LLM hallucination and 0 cloud bytes.
  - **UI surfaces:** Both the native Control Room rail ([`BipControlRoomRail.swift`](../app/Sources/PlovApp/ControlRoom/BipControlRoomRail.swift)) and the web panel ([`Rail.tsx`](../buddy-ui/src/components/Rail.tsx)) pull live SQL results from `GET /api/stats` and `GET /api/memory`.
- **Optional Cloud sync:** `POST /api/stats/sync` pushes recent batches to ClickHouse Cloud when `CLICKHOUSE_URL` and `CLICKHOUSE_PASSWORD` are configured in `.env`, and cleanly no-ops offline.

---

## 3. Gradium — Hybrid Voice (Offline Phonon + Online Realtime)

- **What it does:** Gives BIP a fast, natural voice that works completely offline by default.
- **Offline default (Airplane Mode):** Preloads **Gradium Phonon 31M** (`ptts`, `gradium/phonon-31m-en`, Apache 2.0) in [`engine/voice.py`](../engine/voice.py). During streaming voice turns (`POST /api/voice/stream-turn`), `SentenceChunker` splits incoming local Qwen tokens on sentence/clause boundaries and pipelines `StreamingSpeechSession` playback via `afplay` with instant barge-in cancellation (`POST /api/voice/stop`).
- **Online Realtime (Gradium Realtime Voice API):** With `GRADIUM_API_KEY` in the local `.env` and voice mode `auto` or `online_gradium` (`POST /api/voice/mode`), every spoken sentence goes through the Realtime WebSocket. `offline_phonon` never opens a socket.
  - **TTS** (`wss://api.gradium.ai/api/speech/tts`, `HybridVoiceDaemon._synth_gradium_realtime`): sends `setup` with `voice_id` and `output_format: "pcm"`, waits for `ready`, sends one `text` message and `end_of_stream`, then collects base64 `audio` chunks until the server's `end_of_stream`. The raw PCM (16-bit mono at `ready.sample_rate`, 48 kHz) is wrapped in a WAV header with real sizes, so duration, the playback timeout and `audio_started` events are correct. Streamed `wav` output was dropped because its RIFF/data sizes are placeholders (Python `wave` read about 44,739 s).
  - **ASR** (`wss://api.gradium.ai/api/speech/asr`, `HybridVoiceDaemon.transcribe_gradium_asr`, the online fallback of `POST /api/voice/transcribe`): sends `setup` with `input_format` (`pcm` for 24 kHz, `pcm_8000` … `pcm_48000` otherwise) and the required `json_config.language` (`en` by default, `auto` maps to `any`). It streams 80 ms base64 `audio` chunks while reading replies, then joins the `text` messages until `end_of_stream`. The old setup had no `language` and an unknown `sample_rate` field, so the server dropped the socket ("no close frame received or sent").
  - **Fallback:** a Gradium `error` message, a closed socket or no network raises inside the call, and Bib speaks the same sentence with local Phonon. A live check with an invalid key fell back in about 0.3 s.
  - **Live proof (2026-11-29):** TTS→ASR round trip on three lines; ASR fed at 48, 24 and 16 kHz returned `open the settings window and turn on dark mode.`, `Bibb found three unread emails from your team.` and `the export finished, your file is on the desktop.` Each TTS clip was 48 kHz, about 3 s, with correct header sizes; each ASR call took about 1.8–2.0 s.
  - **Text rewriting:** Gradium enables `rewrite_rules` for the voice's language by default (`en` here), expanding numbers, currency, emails and URLs on the server. Bib does not send `json_config: {"rewrite_rules": "none"}`. The rules only touch digits and symbols, so text that Bib already normalized passes through unchanged, and the rules still catch anything a local normalizer misses. Send `"none"` only if double expansion ever shows up.
  - **Tests:** [`engine/tests/test_gradium_realtime.py`](../engine/tests/test_gradium_realtime.py) pins the TTS and ASR wire protocol, the WAV header and the Phonon fallback against a fake websocket (no network).

---

## 4. Vonage — Verify v2 2FA Circuit-Breaker

- **What it does:** Intercepts destructive or external macOS requests (`delete`, `empty trash`, `rm -rf`, `wire`, `transfer`, `force push`, `cmd+q`, or model-emitted `confirm_2fa` / `high_2fa`) **before** any `agent-desktop` or `plov-ax` mutation can fire.
- **Live mode:** [`engine/vonage_2fa.py`](../engine/vonage_2fa.py) calls Vonage Verify v2 (`POST https://api.nexmo.com/v2/verify` and `POST .../verify/{request_id}`) using `VONAGE_API_KEY`, `VONAGE_API_SECRET`, and `VONAGE_TEST_NUMBER` from `.env`, sending a real 6-digit SMS OTP branded `"Bib"`.
- **Offline sandbox fallback:** When offline or unconfigured, switches cleanly to a local 6-digit sandbox PIN so the Crimson `BorderBeam` freeze, [`BipSafetyHoldCard.swift`](../app/Sources/PlovApp/ControlRoom/BipSafetyHoldCard.swift) / [`SafetyHold.tsx`](../buddy-ui/src/components/SafetyHold.tsx), and ClickHouse `security_events` audit trail work reliably in Airplane Mode.

---

## 5. Tavily — Online-Only Factual Research Mode

- **Offline stays default:** BIP boots with `online_research_enabled = false` (`OFFLINE · 0 BYTES` in the HUD). Zero outbound search calls happen unless the user explicitly enables **Online Research** via the HUD toggle (`POST /api/research/mode`) or passes `online_research: true` on `POST /api/command`.
- **When it triggers:** With Online Research ON and `TAVILY_API_KEY` present in local `.env` (never committed), BIP routes factual / current-info questions (e.g., *"What is the population of Berlin?"*, *"Latest Python release"*, or local model `action: "web_search"`) to [`engine/tavily_search.py`](../engine/tavily_search.py) (`POST https://api.tavily.com/search`, `search_depth: "basic"`, `include_answer: true`, `max_results: 4`). Desktop UI commands and destructive requests never bypass local AX or Vonage 2FA.
- **Privacy & honesty:**
  - `scrub_query_pii()` strips emails, phone numbers, IBANs, credit card sequences, API keys, and local file paths before any query leaves the Mac, and caps queries to 12 words.
  - Exact UTF-8 request payload bytes are measured and recorded in ClickHouse `chDB` (`bytes_sent_cloud`), so the egress counter stays `0 B` offline and reflects honest bytes when Tavily is used.
  - Every Tavily answer is clearly labeled **`ONLINE · TAVILY`** (with byte count and clickable source links) in [`Answer.tsx`](../buddy-ui/src/components/Answer.tsx) and the native Control Room, and tagged `ONLINE` in the ClickHouse recent-actions feed.
  - If Wi-Fi is off or Tavily is unreachable, BIP falls back silently to local Qwen without crashing.

---

## 6. Google Gemini — Grounded Spoken Answers (Online Research)

- **Where it runs:** [`engine/gemini_answer.py`](../engine/gemini_answer.py), called from `POST /api/command` right after a successful Tavily search, both when BIP pre-routes a factual question and when the local model emits `web_search`.
- **What it does:** turns the Tavily snippets into a short answer (at most two sentences, no markdown or URLs) that BIP speaks through Gradium. If the sources do not answer the question, Gemini says so instead of guessing.
- **What leaves the Mac:** only the PII-scrubbed query (after `scrub_query_pii()`) and the public Tavily snippets. Screen contents, AX trees and local files are never sent. Request bytes are added to `bytes_sent_cloud` in chDB.
- **Models and limits:** the model is read from `GEMINI_MODEL` (default `gemini-4-neon`), and on `503` the client tries `GEMINI_FALLBACK_MODELS` in order. On `429` the project spend cap was hit: Gemini answers turn off for the session, `GET /api/research/status` reports `gemini.spend_cap_hit: true`, and BIP keeps using Tavily's answer. There are no retry loops.
- **Keys:** `GEMINI_API_KEY` comes from the local `.env` only and is sent as the `x-goog-api-key` header, never in a URL or a log. Set `PLOV_GEMINI_ANSWERS=0` to switch Gemini off.
- **Offline:** with Online Research off (the default) or the network down, Gemini is never called and BIP's answers stay 100% local.
- **Tests:** [`engine/tests/test_gemini_answer.py`](../engine/tests/test_gemini_answer.py) covers the header-only key, grounded prompt, 503 fallback, 429 shutoff and offline degrade with a mocked transport (no paid calls).

---

## 7. Aikido Security — Continuous Code & Secret Hygiene

- **What it does:** Protects the repository against leaked partner API keys, unsafe network binds, and vulnerable dependencies.
- **In-repo setup:**
  - [`.aikido`](../.aikido) excludes only local build/venv/model caches while keeping all Python, TypeScript, and Swift source code scanned.
  - [`.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml) runs automated secret scanning, loopback/bind checks, npm audit, and (once `AIKIDO_API_KEY` is added) `aikidosecurity/local-scanner`.
  - [`docs/aikido.md`](aikido.md) documents the 2-minute free Developer plan setup, Docker CLI scan command, free no-token `@aikidosec/safe-chain` install shield, and local pre-scan results (0 real secrets in HEAD, 0 unsafe `0.0.0.0` binds, 0 prod npm vulnerabilities in `buddy-ui/`).

---

## 8. F13 — Interactive Vector Graphics & Fast Local Drawing DSL

- **What it does:** Lets BIP draw live, editable vector diagrams (`schema`, `chart`, `flow`, `callout`, `annotate`, `diagram`) directly inside the glass answer panel and click-through macOS overlay — with animated stroke draw-on reveal, hover/click part highlighting, one-click Copy SVG, and BIP pointing at each part while narrating.
- **Official F13 Developer API (`https://docs.f13.com`):**
  - Endpoint: `POST https://api.f13.com/v1/generations` (`Content-Type: application/json`, `Idempotency-Key: <uuid>`) returning `text/event-stream` (`delta` SVG chunks, `diagram` metadata with named `parts`, `saved` asset, `done`, `error`).
  - **Required key type:** `https://api.f13.com` requires a workspace bearer key in **`f13_sk_live_<43 chars>`** format (`Authorization: Bearer f13_sk_live_...`, loaded at runtime via `F13_API_KEY` or `F13_KEY_PATH`, default `~/.config/f13/hack.key`; never logged or committed). Keys with an `f13_esp_*` prefix are rejected with `401 Invalid or expired access token` on `https://api.f13.com` unless pointed at a custom ESP endpoint via `F13_API_BASE_URL`.
  - **Feature flag:** `F13_ENABLED=auto` (default) automatically switches live F13 on as soon as a compatible `f13_sk_live_*` key (or custom `F13_API_BASE_URL`) is present; `POST /api/draw/mode` switches between `auto`, `f13`, and `local` at runtime.
- **Offline fallback & speed optimization:**
  - When offline, unconfigured, or on any F13 error/timeout, BIP falls back automatically to its compact **Drawing DSL** (`engine/drawing_dsl.py`), streaming individual shapes (`IncrementalPartParser`) from local Apple Silicon `llama-server` (`0 bytes` cloud egress, **3–5× faster Time-to-First-Stroke** than waiting for full JSON) with a **<1 ms** deterministic instant fallback.
  - Both F13 SVGs and compiled DSL SVGs pass through `sanitize_and_index_svg()` (stripping `<script>`, `<foreignObject>`, `on*`, and `javascript:` URIs) and share the same interactive `[data-part-id]` layer in `buddy-ui` and native Swift `app/`.
  - Training handoff for a dedicated fast **`Qwen3.5-4B`** drawing student lives in [`distil/data/drawing/`](../distil/data/drawing/README.md) (`60` seeds + `24` held-out test rows, validated with zero leakage).

---

## Verification & Tests

Run all automated partner unit and FastAPI integration tests locally (no external API keys required):

```bash
engine/.venv/bin/pytest -v engine/tests/test_partners.py
(cd buddy-ui && npm run typecheck && npm run build && npm test)
```

---

## Partner proof

One file, one endpoint or command, and one demo moment per partner.
Every endpoint is on the local engine at `http://127.0.0.1:8765`.

| Partner | Code | Check it | See it in the demo |
|---|---|---|---|
| **Distil Labs** | [`distil/`](../distil/README.md) (configs, seeds, locked `data/test.jsonl`, `eval_models.py`); [`engine/compare.py`](../engine/compare.py) | `python3 distil/validate_dataset.py` (0 overlap with training data); `python3 distil/eval_models.py` (see [`distil/README.md`](../distil/README.md)); `GET /api/compare/status` | `⌥⌘C`, then one command: a base marker and a BIP marker on the real screen, each with a verdict badge, and the scoreboard. The BIP side must not read "Base Fallback". |
| **ClickHouse chDB** | [`engine/telemetry.py`](../engine/telemetry.py) | `curl -s http://127.0.0.1:8765/api/stats` (shows `engine`, action counts and `bytes_sent_cloud`) | Ask "how much time did BIP save me today?" and get a SQL answer; the web panel's memory rail shows time saved, top apps and `0 bytes`. |
| **Gradium** | [`engine/voice.py`](../engine/voice.py) | `GET /api/voice/status` | BIP answers out loud with Wi-Fi off (Phonon). Online: Gradium Realtime TTS/ASR, verified live with a TTS to ASR round trip. |
| **Vonage** | [`engine/vonage_2fa.py`](../engine/vonage_2fa.py), [`SafetyHold.tsx`](../buddy-ui/src/components/SafetyHold.tsx) | `POST /api/2fa/start`, `POST /api/2fa/verify`; `blocked_high_risk` in `/api/stats` | "Empty the trash": red freeze, the SMS code arrives on the phone (Wi-Fi on, keys set), the action runs only after the code. |
| **Tavily** | [`engine/tavily_search.py`](../engine/tavily_search.py) | `POST /api/research/mode` then `GET /api/research/status` | Online Research on, ask a current-facts question: the answer's source line names Tavily and the bytes sent. |
| **Google Gemini** | [`engine/gemini_answer.py`](../engine/gemini_answer.py) | `GET /api/research/status` (`gemini` block) | Same question: the answer is labelled `Online · Tavily + Gemini`. |
| **Aikido** | [`.aikido`](../.aikido), [`.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml) | GitHub Actions run of "Aikido Security & Local Hygiene" | Screenshot of the Aikido dashboard report, attached to the submission form. |
| **F13** | [`engine/f13_draw.py`](../engine/f13_draw.py), [`engine/drawing_dsl.py`](../engine/drawing_dsl.py), [`interactiveDrawing.ts`](../buddy-ui/src/f13/interactiveDrawing.ts) | `GET /api/draw/status` (active mode: live F13 or local DSL), `GET /api/draw/samples` | Ask "draw how these tables relate" or "chart my spending": the diagram draws on, parts highlight on hover, and BIP points at each part while it speaks. Say which path drew it; live F13 needs an `f13_sk_live_*` key. |
