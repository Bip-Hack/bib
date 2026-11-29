# Offline macOS Voice Agent — Technical Stack & Architecture Research

**Date:** 28 November 2026 (BIG BERLIN HACK, ~17h build window to Sunday 09:30 freeze)  
**Target hardware:** MacBook Pro, Apple M5 Pro (20-core GPU, 307.2 GB/s LPDDR5X, 24 GB unified RAM), macOS 26.5 (Tahoe), deployed over Tailscale SSH.  
**Scope:** Product engine, model/eval pipeline, macOS action/AX/browser layers, voice in/out, Core <-> UI IPC contract, telemetry, security, and use-case filtering. *(App visuals, branding, naming, and pitch staging are out of scope — owned by teammates.)*

---

## 0. Direct Answer: Push-to-Talk vs. Offline `"Hey <name>"` Wake Word

**We DO have a zero-training, 100% offline `"Hey <name>"` wake word solution — ship Push-to-Talk first (K30, ~15 min), then snap `sherpa-onnx==2.0.3` open-vocabulary phoneme KWS in front of the exact same `start_capture()` callback (~40 min).**

- **Why `sherpa-onnx` KWS (`sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`, Apache-2.0) wins:** 5.2 MB `int8`, `chunk-8` = **160 ms** latency, `<5%` of 1 CPU core, **zero model training (<2 min setup)**. Because it takes explicit CMU ARPAbet phonemes (`HH EY1 ... @HEY_NAME`), the second your team picks the final name, you edit one line in `keywords.txt` and it works offline immediately.
- **Why NOT Picovoice Porcupine or `openWakeWord`:**
  - `pvporcupine==4.0.3` is **disqualified**: requires intermittent internet SSL activation (risks `PorcupineActivationException` with Wi-Fi off), proprietary engine, B2B-only license with no personal/OSS plan.
  - `openwakeword==0.6.0` is stagnant (last PyPI upload Feb 2024), needs 45–60 min Colab synthetic training *after* the name freezes, and its Speex noise suppression is Linux-only.
- **Hall survival rule:** Guard wake-word detection with a 4-layer gate (Adaptive Near-Field RMS `+9–10 dB` over 3 s floor -> `silero-vad==6.3` `p > 0.65` -> KWS `#0.45–0.55` threshold + `reset_stream()` + 1.5 s refractory -> 40 ms chime + 1.5 s no-speech auto-disarm). Always expose a 1-click **`Wake Word: ON / PTT Only`** switch and let **PTT override unconditionally** (PTT also unlocks key-down speculative KV prefill, cutting ~150 ms off latency).

---

## 1. Evidence-Backed Changes to Section 5 (What to Change Now)

| # | Section 5 Working Decision | Evidence-Backed Change | Why |
|---|---|---|---|
| **1** | **AX via `laya-computer-use` / PyObjC (`~110 ms` on M4)** | **Move batched AX (`AXUIElementCopyMultipleAttributeValues`) + native actions into a single stable-cert signed Swift `.app` helper** (or embed `cua-driver==0.58.1` MIT inside it). | Source audit of `ChenneyZhuang/laya-computer-use` shows `110 ms` came from spawning `cua-driver` as a fresh CLI subprocess per read and walking ~140 menu-bar nodes before discarding them. Native Swift batched AX drops reads to **10–35 ms** and solves macOS 26 TCC over Tailscale SSH under one bundle ID. |
| **2** | **Optional Level-1 `0.6B` classifier (~35 ms) for 30 argument-free commands** | **Drop Level-1 `0.6B` classifier.** Run the distilled `Qwen3.5-2B` MLX as the single local brain. | Measured on our M5 Pro: base `2B MLX` is already **316 ms** with a 1.2k-token screen list (and `356 ms` command-only only because base 2B emits unwanted preamble text 10/10 times). Once distil SFT strips preamble + key-down prefill hides screen prefill, 2B hits **~150–210 ms** post-STT. A second 0.6B model adds training/RAM/routing risk for negligible gain. |
| **3** | **Train `2B` and `4B`; ship `2B` unless `4B` beats it** | **Commit to `Qwen3.5-2B` (Q4 & Q8) for the live demo**; train `Qwen3-1.7B` (pure GQA, trimmable `KVCache`, JSON `hermes` tools) alongside `Qwen3.5-4B` as benchmark & zero-risk fallback (~$2.40/run each). | Measured on our M5 Pro: `4B MLX` with 1.2k screen takes **1,193 ms** (3.8× slower than `2B MLX` at `316 ms`), breaking the sub-second target. `Qwen3.5` also has 3 real MLX traps (non-trimmable DeltaNet `ArraysCache`, silent `enable_thinking=True` bug, XML parser), making `Qwen3-1.7B` a cheap safety net. |
| **4** | **`mlx-whisper` `large-v3-turbo` + app/contact names in `initial_prompt`** | **Switch runtime from stalled `mlx-whisper==0.4.3` to `mlx-audio==0.6.8`** (keeps `large-v3-turbo`'s noise win!), **cap `initial_prompt` to ≤120 tokens**, add `silero-vad==6.3`, and add a **`<2 ms` post-STT `rapidfuzz` + Double Metaphone entity resolver** (plus live AX-tree label biasing). | `mlx-whisper==0.4.3` (Aug 2025) requires `torch+numba`, lacks beam search, and silently **truncates `initial_prompt` at 223 tokens** (`prompt_tokens[-(n_ctx//2-1):]`). Your ground-truth `+10 dB` babble test (`Whisper 23/30` vs `Parakeet 17/30`) rules out blind migration to Parakeet; keep Whisper turbo unless `parakeet-mlx==0.8.0` with `boost.words` + resolver beats `23/30` on **your exact `+10 dB` babble suite**. |
| **5** | **Gradium custom voice downloaded once for offline Phonon = challenge entry** | **Keep offline Phonon 31m (`ptts==0.7.1`, 5.4 ms TTFA) with the downloaded `.safetensors` voice, AND wire the exact same `voice_id` into Gradium Realtime WebSocket TTS (`gradium==0.6.5`) when online** (for Tavily/Gemini spoken replies). | Confirmed you *can* download a Gradium Studio custom voice as `.safetensors` for offline Phonon (`scripts/download-voice.py`). However, the Gradium side challenge requires *"Integrate Gradium's realtime voice API"*. Dual-mode shared-`voice_id` satisfies both offline core and Gradium Realtime API seamlessly. |
| **6** | **Cloud baseline `gemini-2.5-computer-use-preview` + Gemini only as loose fallback** | **Replace shut-down `gemini-2.5-computer-use-preview` with `gemini-4-hydrogen` / `gemini-4-neon` Desktop Computer Use (`google-genai==3.6.1`) + `gemini-decision-1`**, triggered by a trained **`escalate` tool** on opaque canvases / complex visual tasks. | `gemini-2.5-computer-use-preview` is **shut down**. Training the 2B student to emit `escalate` on empty/canvas AX trees (distil's own learned-deferral pattern) puts Gemini 4 in the **live core path** (qualifying for Google DeepMind's prize) without weakening the Wi-Fi-off demo. |
| **7** | **macOS 26 breaking APIs in Tool Set v1 (`media_control`, DND, `start_timer`, EventKit, Bluetooth, screenshots)** | **Adopt Tahoe-verified mechanisms:** `media-control==0.9.1` (BSD-3-Clause) or HID keys; pre-installed 1-action Focus Shortcuts; **built-in HUD countdown timer** (not Clock.app); `EventKit` `requestFullAccessTo*` + `Info.plist` keys; `blueutil==2.14.0` + Bluetooth plist key; `ScreenCaptureKit` (not obsolete `CGWindowListCreateImage`). | macOS 15.4–26 locked `MediaRemote` to `com.apple.*`, killed `do-not-disturb` APIs, obsoleted `CGWindowListCreateImage`, has no Clock AppleScript/URL API, and `SIGABRT`s EventKit/Bluetooth binaries missing `Info.plist` usage keys. |
| **8** | **Safety relies on the 2B model refusing Send/Buy/Delete** | **Enforce a 4-layer deterministic policy engine + out-of-band confirmation outside the LLM**, logging blocked injections & confirms to `chdb`. | Even your teacher had **5 safety misses** on Send/Buy. A 2B model cannot resist indirect prompt injection in untrusted AX/DOM text; deterministic gating makes safety 100% reliable and directly scores points for both **Aikido** and **ClickHouse**. |
| **9** | **distil `config.yaml` defaults** | **Explicitly set `synthgen.max_tool_calls_per_turn: unlimited`** (or `4`), `base.enable_thinking: false`, and respect `traces.jsonl` (stringified JSON args) vs `train.jsonl` (dict args). | Default `max_tool_calls_per_turn` is **`1`** when tools are declared — without changing it, multi-tool commands like *"mute Slack, open Figma, put on lofi"* cannot train in one turn. |
| **10** | **Eval baselines (Base vs Distil vs Gemini)** | **Add macOS 26 `Apple FoundationModels` (~3B on-device) as a 4th eval baseline** (strict parity + schema-compressed tracks). | Proves our distilled 2B beats Apple's own built-in 3B OS model — and exposes Apple's **4,096-token context overflow** on real 20-tool + screen prompts! |

> **Ask distil engineers on site (Vineeth / Maciej / Lev — NOT part of baseline plan):**
> - The hackathon guide locks this weekend's teacher to **`zai.glm-5.3-low-thinking`**. Note that distil's platform catalog (`distillabs.ai/docs/reference/supported-models/`) technically also supports `zai.glm-5.3-high-thinking`, `moonshotai.kimi-k3.1-pro-*`, `Qwen3.8-2.4T-A95B-*`, and `trace_processing.relabelling_committee_models` (plus `base.visual_task: true`). Ask on site whether alternative open-weight teachers or uploading Gemini-verified trajectories directly in `train.jsonl` are allowed under this weekend's track rules. Until confirmed, plan strictly on `zai.glm-5.3-low-thinking`.

---

## 2. End-to-End Latency Budget (Speculative Key-Down Pipeline)

### How Speculative Key-Down Prefill Works with Qwen3.5's Non-Trimmable Cache

Qwen3.5 uses a 3:1 hybrid of **Gated DeltaNet (`ArraysCache`, NOT trimmable)** + **full attention (`KVCache`)**, and `mlx_lm.stream_generate` mutates `prompt_cache` in place. Speculative key-down prefill works **with zero cache rewinding** because every step strictly appends forward:

1. **At app startup (once):** Prefill static `[system + 20 tool schemas]` (~1,200 tokens) into immutable `base_sys_cache`; materialize with `mx.eval(...)`.
2. **At `t = 0` (PTT key-down, while user speaks for 1.5–3.0 s):**
   - Swift helper reads frontmost app + window AX tree (**15–35 ms**) — or browser viewport DOM if Chrome is frontmost (**15–45 ms**) — and checks `frontmost_window_id`.
   - Core deep-copies `turn_cache = copy.deepcopy(base_sys_cache)` (**~2 ms**) and prefills `[context] + [screen]` (~600–1,200 tokens) into `turn_cache` (**~110–180 ms** on M5 Pro NAX). **Finishes >1 s before key-up — 100% hidden behind speech!**
   - Simultaneously, audio streams into the mic ring buffer (with VAD framing).
3. **At `t_release = 0` (PTT key-up / end-of-utterance):**
   - Verify `frontmost_window_id` unchanged (1 ms). If unchanged (99% of commands): `turn_cache` is hot!
   - Finalize STT transcript + `<2 ms` phonetic entity resolution.
   - Append **only** `[command] <transcript>\n` (~15–25 tokens) directly onto `turn_cache` (**~10–15 ms** prefill!) and stream decode with `enable_thinking=False`.
   - **Execute on parse:** The instant closing `</tool_call>` arrives for tool call #1 (~25–35 tokens, zero preamble after distil SFT), dispatch it immediately while tool calls #2/#3 finish streaming!
   - Start Phonon 31m template audio immediately (**5–7 ms TTFB**). Discard `turn_cache`.

### Stage-by-Stage Latency Budget (Post-Key-Up to Action Executed + Voice Starting, M5 Pro)

*Anchored to your ground-truth measurements: M5 Pro `2B MLX` warm base = `356 ms` (cmd only, with untrained preamble 10/10) / `316 ms` (+1.2k screen); M5 Air Whisper `large-v3-turbo` = `344 ms` (`mlx-whisper`).*

| Stage | When It Runs | Target (ms) | Expected — Whisper Turbo (`mlx-audio` M5 Pro) | Expected — If Noise-Verified Streaming STT Beats 23/30 | Non-Speculative / Wake-Word / Window-Changed |
|---|---|---:|---:|---:|---:|
| **AX / Viewport DOM read** | Key-down *(hidden)* | 25 *(0 post-up)* | 0 *(25 hidden)* | 0 *(25 hidden)* | 25–40 |
| **Prefill `[context]+[screen]` (≤1.2k tok)** | Key-down *(hidden)* | 140 *(0 post-up)* | 0 *(140 hidden)* | 0 *(140 hidden)* | 120–170 |
| **Window-ID check + STT finalize** | Key-up | 180 *(60 w/ stream)* | **180–230** *(M5 Pro ~1.6× faster than M5 Air's 344 ms + `mlx-audio` fused KV)* | **60–95** *(Parakeet TDT v3 / streaming)* | 180–230 *(+160 ms KWS prior to command)* |
| **VAD trim + Phonetic entity resolver** | Post-STT | 3 | **3** | **3** | 3 |
| **Prefill `[command]` tail (~20 tok)** | Post-STT | 12 | **12–15** | **12–15** | *(included in 120–170 above)* |
| **2B MLX Q4/Q8 decode to 1st `</tool_call>` (~30 tok, zero preamble)** | Post-prefill | 160 | **150–210** *(Q4 ~5.5 ms/tok; Q8 ~8.5 ms/tok)* | **150–210** | 150–210 |
| **Policy + Ref validation** | Post-parse | 1 | **1** | **1** | 1 |
| **Native Swift Action Execution** | On 1st `</tool_call>` | 25 | **15–40** *(AX/EventKit/CoreAudio)* | **15–40** | 15–40 |
| **Gradium Phonon 31m TTFB** | Parallel w/ exec | 6 | **5–7** | **5–7** | 5–7 |
| **TOTAL (Key-Up -> Action + Voice Start)** | **End-to-end** | **< 450 ms** | **~365–505 ms** | **~245–370 ms** | **~510–700 ms** |
| *Cloud Baseline (Gemini 4 Hydrogen AX / Computer Use)* | *Online* | — | *1,200–2,500 ms (AX) / 2,500–5,000 ms (Vision)* | — | — |

**Key takeaway:** Even keeping noise-hardened Whisper `large-v3-turbo` (without risking accuracy in `+10 dB` babble), key-down speculative prefill + native Swift AX + preamble-free distil `2B MLX` delivers **~365–505 ms end-to-end offline** — **3× to 10× faster than cloud**.

---

## 3. End-to-End Architecture Diagram

```text
+======================================================================================+
|  SIGNED macOS .app BUNDLE: /Applications/VoiceAgent.app                              |
|  Code-signed with stable Keychain cert ("HackAgentDevSign", fixed bundle ID)         |
|  Owns ALL macOS 26 TCC grants: Accessibility, Mic, Reminders, Calendar,              |
|  Bluetooth, Automation (System Events, Notes), Screen Recording                      |
|  Launched via: open -n -a /Applications/VoiceAgent.app  OR  Aqua LaunchAgent         |
|  (NEVER directly from sshd-keygen-wrapper; NEVER ad-hoc codesign -s -)               |
|                                                                                      |
|  +----------------------------------------+   +-----------------------------------+  |
|  | TEAMMATES' SWIFTUI APP / HUD           |   | SWIFT NATIVE ENGINE (OUR CORE)    |  |
|  | - Non-activating NSPanel + MenuBar     |   | - Global PTT (CGEventTap RightOpt |  |
|  | - Siri glow, transcripts, latency ms   |   |   + KeyboardShortcuts 3.1.0 Opt+  |  |
|  | - Confirm/Deny banner + Telemetry view |   |   Space fallback)                 |  |
|  +-------------------+--------------------+   | - Audio capture (AVCaptureSession |  |
|                      |                        |   BT-safe + optional VPIO AEC)    |  |
|                      |  NDJSON over UDS       | - NWPathMonitor (<50ms offline)   |  |
|                      |  ~/Library/Caches/     | - Batched AX Reader (10-35 ms)    |  |
|                      |  <App>/ui.sock (0600)  | - AXMenuBar on-demand miner       |  |
|                      |                        | - Native Actions: NSWorkspace,    |  |
|                      |                        |   EventKit, CoreAudio, CoreWLAN,  |  |
|                      |                        |   CGEvent click/type/keys/scroll, |  |
|                      |                        |   HUD Timer, ScreenCaptureKit     |  |
|                      +-----------+------------+-----------------+-----------------+  |
+==================================|==============================|====================+
                                   |                              | NDJSON over UDS
                                   |                              | core_ax.sock (0600)
                                   v                              v
+======================================================================================+
|  PYTHON CORE DAEMON (spawned by VoiceAgent.app, HF_HUB_OFFLINE=1, caffeinate)        |
|                                                                                      |
|  [OFFLINE CORE BOUNDARY — 0 BYTES NETWORK EGRESS WHEN WI-FI IS OFF]                  |
|                                                                                      |
|  +-----------------------+    +-------------------------+    +--------------------+  |
|  | Audio & Voice In      |    | Speculative Brain (MLX) |    | Deterministic      |  |
|  | - Wake Word (opt):    |    | - mlx==0.32.5 (Metal 4) |    | Security & Policy  |  |
|  |   Near-Field RMS ->   |    | - mlx-lm==0.32.2        |    | - L1: AX/DOM San-  |  |
|  |   silero-vad==6.3 ->  |--->| - Distilled Qwen3.5-2B  |--->|   itizer + Inject  |  |
|  |   sherpa-onnx==2.0.3  |    |   (Q4/Q8, thinking=Off) |    |   quarantine       |  |
|  | - STT: mlx-audio      |    | - Immutable sys_cache   |    | - L2: Ref/URL/Path |  |
|  |   0.6.8 Whisper-turbo |    |   -> key-down deepcopy  |    |   validator        |  |
|  |   + <=120t prompt     |    |   -> screen prefill     |    | - L3: Destructive/ |  |
|  | - Post-STT Resolver:  |    | - Targeted ref logits   |    |   Send/Buy/Pwd     |  |
|  |   rapidfuzz 3.14.6 +  |    |   mask (e1..eN)         |    |   confirm gate     |  |
|  |   Double Metaphone +  |    | - Early exec on 1st     |    |   (out-of-band ID) |  |
|  |   AX-label bias       |    |   </tool_call>          |    +---------+----------+  |
|  +-----------------------+    +-------------------------+              |             |
|                                                                        v             |
|  +-----------------------+    +-------------------------+    +--------------------+  |
|  | Offline Voice Out     |    | Embedded Telemetry DB   |    | Action Router      |  |
|  | - ptts==0.7.1         |    | - chdb==4.5.1           |    | -> Swift AX/OS UDS |  |
|  |   Phonon-31m-en (q8)  |    |   (chdb-core 26.11.1)   |    | -> CLIs (blueutil, |  |
|  |   custom .safetensors |    | - ArrowSession          |    |   media-control,   |  |
|  |   (5.4 ms TTFA)       |    |   insert_arrow() batch  |    |   nightlight,      |  |
|  +-----------------------+    | - Latency + Audit Log   |    |   shortcuts run)   |  |
|                               | - Tavily Offline Cache  |    | -> Online Router   |  |
|                               +-------------------------+    +---------+----------+  |
+========================================================================|=============+
                                                                         |
       ~~~~~~~~~~~~~~~~~~ ONLINE CIRCUIT BREAKER (NWPathMonitor) ~~~~~~~~|~~~~~~~~~~~~~
                                                                         | (0ms skip if
                                                                         v  offline)
+--------------------------------------------------------------------------------------+
|  ONLINE-ONLY EXTENSIONS (Active only when Wi-Fi is ON)                               |
|  1. Browser Engine: playwright==1.65.2 -> CDP 127.0.0.1:9222 (~/.agent-chrome +      |
|     Consent-O-Matic 1.1.5) -> 15-45ms single-shot JS viewport extractor (<=60 refs)  |
|  2. Tavily: tavily-python==0.8.5 AsyncTavilyClient (fast search + active-tab extract |
|     + mini research stream) -> caches results into local chDB                        |
|  3. Gemini Live Escalation: google-genai==3.6.1 -> gemini-4-hydrogen/neon Desktop    |
|     Computer Use (opaque canvas/complex tasks) + gemini-decision-1 safety verifier   |
|     -> logs successful trajectories as openai_messages JSONL for distil flywheel     |
|  4. Gradium Realtime Voice API: gradium==0.6.5 WS TTS (same voice_id, 48 kHz stream) |
|     + optional WS STT (500-keyword boost + 80 ms semantic VAD)                       |
+--------------------------------------------------------------------------------------+
```

---

## 4. Component-by-Component Recommendations (1–11)

### Component 1: macOS Accessibility (AX) Layer

**Recommendation:** **Native Swift batched AX engine inside the signed `.app` bundle**, calling `AXUIElementCopyMultipleAttributeValues` directly (10 attributes in 1 Mach IPC per node, skipping `AXMenuBar`/`AXScrollBar` mid-walk, 200-node budget) -> **10–35 ms** per snapshot. Expose over Unix domain socket (`core_ax.sock`) to Python core.

**Ranked Alternatives:**
1. **Native Swift `ApplicationServices` inside signed `.app`** *(Recommended — 10–35 ms, cleanest TCC, zero extra deps)*. Build: **3–4 h**.
2. **`cua-driver==0.58.1`** (MIT, [`trycua/cua`](https://github.com/trycua/cua/tree/main/libs/cua-driver), Rust + UniFFI Python SDK, **30–60 ms** in-process) *(Best fallback — 1.5–2 h wire-up; required only if background no-focus-steal driving is needed)*. **Mandatory tuning:** set `CUA_DRIVER_WINDOW_CHANGE_TIMEOUT_MS=150` (default is `1000 ms`!) and `CUA_DRIVER_KEY_GAP_MS=4`; **never** install `cua-perception` (AGPL-3.0).
3. **`vercel-labs/agent-desktop` `v1.3.1`** (Apache-2.0, `brew install agent-desktop`, 2.3 MB Rust CLI + `libagent_desktop_ffi`, snapshot-pinned `@snap:e8` + `--skeleton` drill-down). Build: **1.5–2 h**.
4. **`ChenneyZhuang/laya-computer-use`** (Apache-2.0, `~110 ms`) — **borrow only** its `ROLE_MAP` & `laya-browser-agent`'s `scope.py` goal-aware ranker; do not use as runtime (spawns CLI subprocess per call).
5. **Direct PyObjC (`pyobjc-framework-ApplicationServices==13.1`)** — **avoid** (`120–350 ms`, painful SSH TCC attribution). `browser-use/macOS-use` is **archived/dead** (Sep 2026).

**Critical Implementation Recipes & Pitfalls:**
- **Electron (Slack, Notion, VS Code, Discord, Figma) & Chromium runtime enablement:** Set `AXManualAccessibility = kCFBooleanTrue` on `AXUIElementCreateApplication(pid)` first; fall back to `AXEnhancedUserInterface = kCFBooleanTrue` only for Chromium/Electron bundle IDs.
  - *Chrome 2-second refusal trap:* If Chrome returns refusal, cache a **`>=3.0 s` backoff** (re-sending resets Chrome's 2 s silent activation timer!).
  - *Async materialization:* Cache enablement by `(pid, kernel_start_time)` (never `pid` alone); poll `AXWebArea` descendants (100 ms steps, max 4 s, 2 stable polls) on first activation.
  - *Stale hidden-window DOM:* Call `AXUIElementCopyElementAtPosition(app, midX, midY)` before walking Chromium windows to flush pending AX deltas.
  - *Per-element timeouts & background windows:* Call `AXUIElementSetMessagingTimeout(el, 1.5)` on **every** walked node (not inherited!) and union `AXChildren ∪ AXWindows` deduplicated with `CFEqual`.
- **Non-AX / Canvas apps (Figma canvas, VS Code Monaco buffer, games):**
  - Mine **`AXMenuBar` on demand** (keep out of the default 40-element list to avoid 120–400 items of noise): exposes full menu path, `AXEnabled`, and exact keyboard shortcut (`AXMenuItemCmdChar` + modifiers), executable directly via `AXPress` without opening the menu!
  - Fallback to app palettes (`Cmd+K` in Slack/Figma/Notion/Discord, `Cmd+Shift+P` in VS Code, `Cmd+Shift+/` macOS Help menu search). If `actionable_count == 0`, return `degraded: true` so the 2B model emits `escalate` (online Gemini Computer Use) instead of guessing.
- **Pruning & Ranking to `<=40` elements (`~650–800 tokens`):**
  1. Walk-time skip `AXMenuBar`, `AXScrollBar`, and traffic lights (unless goal mentions close/minimize/fullscreen); collapse unnamed `AXGroup`/`AXScrollArea`.
  2. Label fallback chain: `AXTitle -> AXDescription -> AXTitleUIElement` (fixes SwiftUI toggles) `-> AXPlaceholderValue -> nearby AXStaticText`.
  3. Goal-aware protection (`scope.py` rule): **never drop** any node matching a non-stopword token from the user's transcript (+1000 score). Score: Focused/Sheet (+500) > Viewport visible (+100) > Enabled (+50) > Editable (+30) > Primary CTA (+20) > Disabled (-40). Reserve >=5 slots for focused/editable fields.
  4. Compact line format (`~16 tok/row`, no coordinates sent to LLM): `e1 textbox "Message #general" focused`.
- **Click & Type reliability:**
  - `click(ref)`: `AXScrollToVisible` -> re-read frame -> native Cocoa tries `AXPress`; Electron/Chrome or no-op falls back to `CGWarpMouseCursorPosition` + `CGAssociateMouseAndMouseCursorPosition(true)` + `mouseMoved` primer (15 ms) + `leftMouseDown` (`flags=[]`) -> **28 ms** -> `leftMouseUp`.
  - `type_text(ref, text)`: **Never trust `AXValue` on Chrome/Electron/React** (writes to wrong element or skips `onChange`). Focus + verify `AXFocusedUIElement`; for `<=80` chars use batched `CGEventKeyboardSetUnicodeString` (`<=16` UTF-16 units/event, `flags=[]`, real virtual keycodes `36`/`48` for Return/Tab, 4–8 ms gap); for `>80` chars save/set/restore `NSPasteboard` + `Cmd+V` (~100 ms).
- **TCC over Tailscale SSH (macOS 26.5):**
  - Never run binaries directly from SSH (`sshd-keygen-wrapper` breaks TCC/Mic/EventKit) and **never ad-hoc sign (`codesign -s -`)** — every rebuild changes CDHash and silently revokes Accessibility!
  - Fix once at Hour 1: create a self-signed `Code Signing` cert (`HackAgentDevSign`) in Keychain -> sign `/Applications/VoiceAgent.app` with fixed Designated Requirement (`identifier "dev.berlinhack.voiceagent"`) -> put all 6 TCC usage keys in `Info.plist` -> deploy/restart over SSH exclusively via `pkill -x VoiceAgent; open -n -a /Applications/VoiceAgent.app` or an `Aqua` `LaunchAgent` (`launchctl kickstart -k gui/$(id -u)/dev.berlinhack.voiceagent`). Verify via `log stream --predicate 'subsystem == "com.apple.TCC" AND eventMessage BEGINSWITH "AttributionChain"'`.

---

### Component 2: All 20 App & System Actions + App Intents / `shortcuts run` (macOS 26.5)

**Architectural verdict on App Intents / `/usr/bin/shortcuts run`:**
- `/usr/bin/shortcuts run` is an XPC client to `BackgroundShortcutRunner`: **1.5–3.5 s cold**, **0.3–1.0 s warm** (10–50× slower than native Swift/EventKit/CoreAudio/AX!), blocks indefinitely if a first-run GUI permission sheet fires, has no generic App Intents CLI on macOS 26, and Electron/web apps (Chrome, Slack, Discord, VS Code, Figma, Spotify) expose near-zero in-app UI App Intents.
- **Use `shortcuts run` ONLY where macOS has zero public API** (`Focus/DND`, and optionally Apple Clock timers). Use native Swift APIs for everything else!

| # | Tool | Recommended Mechanism (macOS 26.5 Tahoe) | API / CLI (Verified) | Latency | TCC Prompt | Pitfalls & macOS 15/26 Breaks |
|---:|---|---|---|---:|---|---|
| 1 | `open_app` | `NSWorkspace.shared.openApplication` (+ spoken alias map) | AppKit (`open -a` fallback) | 15–40 ms warm | None | Map aliases (`VS Code` -> `Visual Studio Code`, `Chrome` -> `Google Chrome`). |
| 2 | `quit_app` | `NSRunningApplication.terminate()` | AppKit | 10–50 ms | **None** | Avoids per-app Automation prompt of `osascript`. Check `isTerminated` after 1 s for unsaved sheets. |
| 3 | `arrange_window` | Native AX `AXPosition -> AXSize -> AXPosition` (3-step) | `ApplicationServices` + `NSScreen` | 5–20 ms | Accessibility | Flip Y from `NSScreen.visibleFrame` bottom-left to AX top-left (`primaryH - frame.maxY`). Exit fullscreen first. |
| 4 | `set_volume` | CoreAudio `VirtualMainVolume` + `Mute` | `CoreAudio` (`osascript` fallback) | 2–8 ms | None | Use `VirtualMainVolume` (works on BT/HDMI where scalar ch0 fails). |
| 5a | `system_toggle` Dark Mode | Static AppleScript `System Events` appearance | `NSAppleScript` (`dark-mode==3.0.2` pattern) | 60–120 ms | Automation -> System Events | 100% stable on Tahoe (avoid private SkyLight SPI). |
| 5b | `system_toggle` Focus/DND | Pre-installed 1-action Shortcuts (`"Focus DND On/Off"`) | `/usr/bin/shortcuts run` | 400–900 ms | 1st-run Shortcuts | `do-not-disturb` is dead/archived. Pre-run both shortcuts once before demo! |
| 5c | `system_toggle` Wi-Fi | `CoreWLAN` `CWWiFiClient.shared().interface()?.setPower` | `CoreWLAN` (`networksetup` fallback) | 30–150 ms | None | `airport` CLI removed in 14.4+. Power toggle needs no Location Services. Auto-detect interface name (`en0`). |
| 5d | `system_toggle` Bluetooth | `blueutil==2.14.0` (MIT, `arm64_tahoe` bottle) | `brew install blueutil` | 40–100 ms | **Bluetooth** | Crashes (`SIGABRT` 134) without `NSBluetoothAlwaysUsageDescription` in `.app` `Info.plist`! |
| 5e | `system_toggle` Night Shift | `CBBlueLightClient` (Swift) or `nightlight==1.2.0` (MIT) | `CoreBrightness` / `nightlight` | 10–25 ms | None | Works natively on MacBook Pro M5 Pro built-in display. |
| 6 | `media_control` | **`media-control==0.9.1`** (BSD-3-Clause, `arm64_tahoe`) + HID `NX_KEYTYPE_*` fallback | `brew install media-control` / `IOKit` | 40–100 ms / 5 ms | None / Accessibility | **macOS 15.4–26 BREAK:** `MediaRemote` locked to `com.apple.*`. `media-control` wraps via `/usr/bin/perl` and supports `play`/`pause`/`next`/`previous`/`get`. |
| 7 | `find_files` | `mdfind -onlyin ~` (sorted by `kMDItemLastUsedDate`) | `/usr/bin/mdfind` | 20–80 ms | None (metadata) | Always scope `-onlyin ~` + cap to 20 results to exclude `/System` & `node_modules`. |
| 8 | `open_file` | `NSWorkspace.shared.open(url)` (path-validated!) | AppKit | 20–80 ms | None | Enforce resolved path inside `~/Desktop`, `~/Documents`, `~/Downloads` (Aikido/security). |
| 9 | `create_reminder` | Swift `EventKit` `EKEventStore` + `EKReminder` | `EventKit` | 10–30 ms | **Reminders** | **macOS 14–26 BREAK:** Must call `requestFullAccessToReminders()` + `NSRemindersFullAccessUsageDescription` (else `SIGABRT`). |
| 10 | `create_event` | Swift `EventKit` `EKEventStore` + `EKEvent` | `EventKit` | 10–30 ms | **Calendar** | Must call `requestFullAccessToEvents()` + `NSCalendarsFullAccessUsageDescription`. Fallback to `defaultCalendarForNewEvents`. |
| 11 | `create_note` | Static `osascript` with `--` argv targeting `Notes` | `/usr/bin/osascript` (`on run argv`) | 150–350 ms warm | Automation -> Notes | HTML-escape title/body; target `default account`'s `folder "Notes"`. Pre-open Notes before demo. |
| 12 | `start_timer` | **Built-in SwiftUI HUD countdown timer** (+ `NSSound`) | SwiftUI + `DispatchSourceTimer` | **2–5 ms** | Notifications (opt) | **Clock.app has NO AppleScript/URL API.** Built-in HUD timer is 100× faster; Shortcuts Clock bridge (`400–800 ms`) optional. |
| 13 | `open_url` | `NSWorkspace.shared.open(url)` | AppKit | 15–40 ms | None | Strict scheme allowlist `http`/`https` only (block `javascript:`, `file://`, `ssh://`). |
| 14 | `web_search` | Percent-encoded URL templates -> `open_url` | `URLComponents` | 15–40 ms | None | Google, YouTube, Maps, Amazon (`.de` in Berlin), Wikipedia, GitHub — zero API latency. |
| 15 | `click(ref)` | `AXScrollToVisible` -> `AXPress` / `CGEvent` click | Swift AX + `CoreGraphics` | 10–95 ms | Accessibility | Must match active `snapshot_id`; zero `event.flags`; 28 ms down/up gap. |
| 16 | `type_text(ref, text)` | Focus verify -> batched `CGEvent` (`<=80c`) / Pasteboard `Cmd+V` (`>80c`) | Swift AX + `CGEvent` + `NSPasteboard` | 30–120 ms | Accessibility | Never rely on `AXValue` in Chrome/Electron/React. Restore prior clipboard after paste. |
| 17 | `press_keys(keys)` | `CGEvent` full chord (mod down -> key down/up -> mod up) | `CoreGraphics` `cghidEventTap` | 15–40 ms | Accessibility | Always emit physical modifier down/up with 8 ms gaps and explicit `flags`. |
| 18 | `scroll(dir, amt)` | Warp+primer -> `CGEventCreateScrollWheelEvent2(nil, .pixel, ...)` | `CoreGraphics` | 40–120 ms | Accessibility | **Use `.pixel` units (NOT `.line`)** with `nil` source; verify natural-scroll sign once on demo Mac. |
| 19 | `web_answer` | `tavily-python==0.8.5` `AsyncTavilyClient.search(search_depth="fast")` | Tavily REST + local chDB cache | 300–800 ms online / <10 ms cached | None | Check local chDB cache when offline! |
| 20 | `escalate` | `ScreenCaptureKit` PNG (≤1280px) + `google-genai==3.6.1` `gemini-4-hydrogen`/`neon` | `ScreenCaptureKit` + Interactions API | 1,000–2,500 ms | **Screen Recording** | **macOS 15/26 BREAK:** `CGWindowListCreateImage` is obsolete. Pre-approve Tahoe direct-capture consent once! |

**Build estimate (Components 1 + 2):** **5–6 h** wall-clock across 2 parallel lanes (Swift AX + native actions ~4 h; Python pruner + CLI/Tavily/Gemini wrappers ~2 h).

---

### Component 3: Browser Control + Tavily (Online Only)

**Recommendation:** **`playwright==1.65.2` (async API) over CDP** connected to a dedicated Chrome profile (`--user-data-dir="$HOME/.agent-chrome" --remote-debugging-port=9222`), executing a **single-shot 120-line JS viewport DOM extractor (`15–45 ms`, `<=60` elements, `<800` tokens)** that emits the **exact same `[screen]` format** as native macOS AX (`click(ref)`, `type_text(ref, text)`, `scroll`).

**Ranked Alternatives:**
1. **`playwright==1.65.2` over CDP + custom JS viewport extractor** *(Recommended — 15–45 ms snapshot, unified `[screen]`, reliable trusted clicks/typing/iframes, 1.5–2.5 h)*.
2. **`cdp-use==1.4.5`** ([`browser-use/cdp-use`](https://github.com/browser-use/cdp-use), only 3 deps: `httpx`, `websockets`, `typing-extensions`) running the same JS via `Runtime.evaluate` *(10–35 ms, minimal footprint, 2.5–3.5 h)*.
3. **`vercel-labs/agent-browser` `v0.45.0`** (Apache-2.0) — *Rejected for 2B core:* source (`cli/src/native/snapshot.rs`) calls `Accessibility.getFullAXTree` over the **whole document with no viewport filter or cap**, reproducing the 5k–47k token blowup, plus CLI subprocess IPC per step.
4. **`browser-use` (`1.0.9` `[UNVERIFIED]`) / `browser-harness` (`0.1.15` `[UNVERIFIED]`)** — dropped its standalone `buildDomTree.js` serializer in 2026 rewrite.
5. **AppleScript `execute javascript`** (`80–200 ms`, untrusted JS `.click()` fails React/YouTube, blocked on cross-origin iframes) & **macOS AX of Chrome** (`200–1,500 ms`, IPC explosion) — *Avoid.*

**Critical Chrome 136+/137+ & Berlin EU Cookie Recipes:**
- **Chrome 136+:** Silently ignores `--remote-debugging-port` on Chrome's default user data dir. Always launch with `--user-data-dir="$HOME/.agent-chrome" --remote-debugging-port=9222` (also eliminates `SingletonLock` conflicts and preserves demo logins).
- **Chrome 137+:** Removed `--load-extension` in branded Chrome. Open `~/.agent-chrome` once before demo, install **Consent-O-Matic `v1.1.5`** ([`cavi-au/Consent-O-Matic`](https://github.com/cavi-au/Consent-O-Matic)) from Chrome Web Store, **plus** run a 40-line deterministic JS auto-dismiss pass (~5 ms, piercing `#usercentrics-root`, OneTrust, Cookiebot, Didomi, Google/YouTube `#L2AGLb` / `"Reject all"` / `"Alle ablehnen"`) before viewport serialization.
- **Viewport extractor key details:** Pierce open Shadow DOM; filter with native `el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})` + viewport intersection + `document.elementFromPoint(cx, cy)` occlusion check; score `<main>`/focused/form inputs above header/footer/Wikipedia `[1]` micro-links; cap at `60` elements; store live references in `window.__agentRefs` and re-read `getBoundingClientRect()` right before real Playwright/CDP trusted click/keyboard input.

**Tavily Strategy (`tavily-python==0.8.5`, "Best Use of Tavily"):**
- Use persistent `AsyncTavilyClient` (1,000 free credits/mo, 100 RPM; note `qna_search()` is deprecated).
- **3 genuine endpoints + offline tie-in:**
  1. `search(search_depth="fast", max_results=4, chunks_per_source=2, country="germany", include_favicon=True, include_usage=True)` (~300–700 ms, 1 credit) — fast spoken summary + clickable source cards on HUD instead of opening 5 tabs.
  2. `extract(urls=[active_tab_url], query=user_intent, chunks_per_source=3)` — "summarize / compare this page" directly from active Chrome tab URL via CDP.
  3. Optional `research(input=..., model="mini", stream=True, output_schema=...)` for background deep dives.
  4. **Offline Tavily Cache in chDB:** Persist every result into `telemetry.chdb`; when Wi-Fi is OFF, previously queried answers return in **`<10 ms`** with a `"Cached from Tavily"` badge!
- **Build estimate (Component 3 + Tavily):** **3.5–4.5 h** (parallelizable to ~2.5 h).

---

### Component 4: distil labs + MLX Student Serving (`Qwen3.5-2B`) + Constrained Decoding

**Recommendation:**
- **Training:** `distil` CLI `0.43.0`, `base.task: chat-completion`, `base.enable_thinking: false`, **`synthgen.max_tool_calls_per_turn: unlimited`**, teacher `zai.glm-5.3-low-thinking` (per hackathon guide). Train **`Qwen3.5-2B`** (primary) + **`Qwen3-1.7B`** (zero-risk pure-GQA JSON fallback) + **`Qwen3.5-4B`** (eval bar) in parallel on the same dataset (**$0.25/1M train tokens × epochs ≈ $2.40 per student run!**). Inject synthetic ASR typos/fillers into seed examples (distil VoiceTeller trick) and add **tool mutators** so rare tools (`escalate`, `press_keys`, `scroll`, safety refusals) aren't starved.
- **Serving:** Merge distil's PEFT LoRA into `Qwen/Qwen3.5-2B` -> convert to text-only MLX (`mlx==0.32.5`, `mlx-lm==0.32.2`) -> benchmark **Q4 vs Q8** on held-out exact-match (Q4 ~1.15 GB, ~5.5 ms/tok; Q8 ~2.1 GB, ~8.5 ms/tok; pick Q8 if Q4 drops >1.5pp accuracy). Serve in-process with `deepcopy(base_sys_cache)` speculative key-down prefill, explicit `enable_thinking=False`, targeted `<parameter=ref>` logits masking, and immediate execution on first `</tool_call>`.

**6 Verified Traps You MUST Handle in Code:**
1. **`synthgen.max_tool_calls_per_turn` defaults to `1`:** Must set `unlimited` (or `4`) in `config.yaml` for compound commands (*"mute Slack, open Figma, put on lofi"*).
2. **`traces.jsonl` vs `train.jsonl` schema asymmetry:** In `traces.jsonl` (`openai_messages`), `tool_calls[].function.arguments` is a **JSON string**; in `train.jsonl`/`test.jsonl`, it MUST be a **JSON object (dict)**. Strip `U+2028`/`U+2029` and control chars from AX text; watch default `validation_max_total_length: 30000` chars.
3. **`mlx_lm` cannot load distil's HF PEFT adapter directly:** `distil slm download` outputs PEFT `model-adapter/adapter_model.safetensors`, whereas `mlx_lm` expects MLX `adapters.safetensors`. Merge in PyTorch first (~30 s on M5 Pro):
   ```python
   # MUST use AutoModelForImageTextToText (NOT AutoModelForCausalLM — Qwen3.5 is a VLM!)
   base = AutoModelForImageTextToText.from_pretrained("Qwen/Qwen3.5-2B", dtype=torch.bfloat16)
   merged = PeftModel.from_pretrained(base, "./model-adapter").merge_and_unload()
   merged.save_pretrained("./merged-hf")
   # Then: python -m mlx_lm convert --hf-path ./merged-hf --mlx-path ./student-2b-q4 -q --q-bits 4 --q-group-size 64
   ```
   `mlx_lm==0.32.2`'s `qwen3_5/checkpoint.py` automatically strips `model.visual.*` & `mtp.*`, transposes `conv1d.weight`, and fixes `_OFFSET_NORMS` (`+1.0`).
4. **Qwen3.5 `ArraysCache` is non-trimmable and mutates in place:** Pin `mlx>=0.32.5` (Metal 4 NAX + `gated_delta_update` fixes) & `mlx-lm>=0.32.2` (540 KB/tok DeltaNet leak fix). Always `copy.deepcopy(base_sys_cache)` per turn — write a 5-line unit test asserting bitwise invariance of `base_sys_cache` across turns! (Note: speculative decoding rejects `ArraysCache`.)
5. **`mlx_lm` `TokenizerWrapper` silently forces `enable_thinking=True`:** Verified in `mlx_lm/tokenizer_utils.py`! Always pass `enable_thinking=False` explicitly (or `chat_template_kwargs={"enable_thinking": False}`), matching distil's `enable_thinking: false` training format. Note Qwen3.5 uses XML tool format (`qwen3_xml` / `qwen3_coder`), while `Qwen3-1.7B` uses JSON (`hermes`).
6. **Constrained `ref` decoding (Ranked):**
   - **#1 Custom 40-line targeted `mlx-lm` `logits_processor` + post-decode validator** *(Recommended — <0.5 ms total overhead!)*: stay unconstrained until `<parameter=ref>\n` (or `"ref": "`) emits, then mask ONLY those 2–3 tokens to the valid prefix trie of `{e1..eN}` -> zero grammar compile time, only ~2 GPU-CPU syncs!
   - **#2 `xgrammar==0.2.9`** (native `@mx.compile` Metal bitmask + Qwen XML tags; **1–5 ms** cached by screen size `N`): **MUST fix the `_first_step` bug** in `xgrammar/contrib/mlxlm.py` (guard step 0 so `accept_token(tokens[-1].item())` doesn't consume the last prompt token!). Use as strict retry fallback on rare parse errors.
   - **#3 `outlines==1.3.3`** (50–300 ms dynamic FSM compile over Qwen3.5's 248k vocab — too slow per turn).
   - **#4 `llama.cpp` GBNF** (solid backup if MLX ever breaks; measured `442 ms` vs MLX `316 ms` on M5 Pro 2B + 1.2k screen).

**Build estimate (Component 4):** **3.5 h** engineering (merge/convert script, prefix-cached MLX server, streaming parser, targeted `ref` logits mask) + async cloud distil training runs (~30 min/run).

---

### Component 5: Speech Pipeline (STT + Audio Capture + Offline Custom Wake Word)

**Ground-truth anchor (your measurements in `+10 dB` babble, 30 commands, 4 voices):**
- `Whisper large-v3-turbo`: **23/30 exact, WER 7.4%, 344 ms** (M5 Air); person names **5/10**
- `Nemotron EN`: 18/30, 147 ms | `Parakeet TDT v3`: 17/30, 78 ms | `Moonshine`: 10/30.

**Recommendation:**
1. **Primary Offline STT:** Keep **`whisper-large-v3-turbo`**, migrated off stalled `mlx-whisper==0.4.3` onto actively optimized **`mlx-audio==0.6.8`** (preallocated KV cache + fused attention; expect **~180–230 ms** on M5 Pro).
   - **Fix the `initial_prompt` bug:** `mlx-whisper` silently truncates `initial_prompt` at **223 tokens**. Keep `initial_prompt` strictly **`<=120` tokens** (only top non-dictionary contact surnames + uncommon app names + top 10 visible AX button labels from the active window!).
   - **Fix person & app names (`5/10 -> 9+/10`):** Add a **`<2 ms` deterministic post-STT entity resolver** (`rapidfuzz==3.14.6` Jaro-Winkler + Double Metaphone) indexing `/Applications/*.app`, macOS `CNContactStore`, and live active-window AX labels, running strictly on entity slots after verbs (`open`, `quit`, `mute`, `message`, `email`, `call`, `click`).
   - **Kill hallucinations on silence/hall noise:** Gate every clip with **`silero-vad==6.3`** (`<2 ms`) + RMS floor (`-42 dBFS`) + reject clips with `<250 ms` voiced speech; decode with `language="en"`, `condition_on_previous_text=False`, `temperature=0.0` (never allow temp fallback `0.8–1.0`!), `no_speech_threshold=0.6`, `compression_ratio_threshold=2.4`.
2. **Noise-gated speed upgrade experiment (30-min A/B test on YOUR `+10 dB` babble suite ONLY):** Test **`parakeet-mlx==0.8.0`** (`parakeet-tdt-0.6b-v3` with native Mealy-machine `boost.words` + `rapidfuzz` resolver) and **`FluidAudio==0.18.4`** (`Parakeet Ultra`, ANE CoreML) on your exact 30-command `+10 dB` babble WAVs. **Swap off Whisper ONLY if it beats `23/30` exact in `+10 dB` babble** — never based on clean LibriSpeech!
3. **Optional live partial captions while holding PTT:** macOS 26 **`SpeechAnalyzer` / `SpeechTranscriber`** (`.volatileResults`, 0 MB app footprint) can stream live visual text to the HUD while holding PTT, while Whisper turbo produces the final command text on key-up. Do *not* make `SpeechAnalyzer` the sole recognizer (it lacks Custom Vocabulary boosting on macOS 26).
4. **Offline Custom Wake Word (`"Hey <name>"`):** **`sherpa-onnx==2.0.3`** (`sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`, Apache-2.0, 5.2 MB `int8`, 160 ms, exact ARPAbet phonemes, zero training) behind the 4-layer loud-hall gate (Near-Field RMS `+9–10 dB` -> `silero-vad==6.3` `p>0.65` -> KWS `#0.45–0.55` + `reset_stream()` + 1.5 s refractory -> 40 ms chime + 1.5 s no-speech abort) + 1-click `Wake Word / PTT Only` switch.
5. **Mic Capture & Global PTT:**
   - **Capture:** Swift `AVCaptureSession` (preferring built-in or wired USB-C mic — prevents Bluetooth AirPods flipping into 8/16 kHz HFP call mode, lesson from `Atticus v2.1.0`), OR `AVAudioEngine` with `setVoiceProcessingEnabled(true)` (hardware AEC + crowd noise suppression — test on demo MacBook Pro with wired USB-C mic!).
   - **Global PTT Hotkey:** Support **Right Option (`keyCode 61`)** via `CGEvent.tapCreate` (auto-reenable on `tapDisabledByTimeout`; avoid `Fn`/Globe which macOS intercepts for Emoji/Dictation) **AND** zero-permission fallback **`Option+Space`** via `KeyboardShortcuts==3.1.0`.

**Build estimate (Component 5):** **2.5–3 h** (1 h PTT + `mlx-audio` Whisper + VAD + entity resolver; 45 min `sherpa-onnx` wake word + 4-layer gate; 45 min optional `+10 dB` Parakeet A/B test).

---

### Component 6: Voice Out (Gradium Phonon Offline + Gradium Realtime API)

**Recommendation — Unified Dual-Mode Shared-Voice Architecture:**
1. **Voice Creation (10 min, once):** Design a crisp custom voice in [Gradium Studio](https://studio.gradium.ai) (**Voice Design**; audition *before* saving — free plan allows **3 custom voices**, and deleting a voice already downloaded for Phonon does **not** free its slot until next month!). Save permanent `voice_id` and download `voice.safetensors` via `scripts/download-voice.py`.
2. **Offline / Fast Local Path (Core Loop):** **`ptts==0.7.1`** (`gradium-ai/xn-ptts v0.7.1`, prebuilt `cp39-abi3-macosx_11_0_arm64` wheel, **Apache-2.0** for **`gradium/phonon-31m-en`**, 64.5 MB `q8` GGUF; avoid `phonon-40m` which is CC BY-NC 4.0). Register `tts.add_voice("agent", "voice.safetensors")`, stream `tts.stream(template_text)` at **5.0–5.4 ms TTFA** (26–47× real-time on M5 CPU + KleidiAI). Spoken confirmations come from fast code templates (`"Muted Slack, opened Figma, playing lofi."`). *(Alternative: native Swift `PhononTTS` Core ML bundle via SPM.)*
3. **Online / Gradium Challenge Path (`gradium==0.6.5`):** Whenever online escalation runs (Tavily web answer, Gemini multimodal answer, or "Gradium Live" conversational follow-up), stream tokens directly to **Gradium Realtime WebSocket TTS** (`wss://api.gradium.ai/api/speech/tts`, **same `voice_id`**, 48 kHz PCM, `<300 ms` TTFT, append `<flush>` at sentence end), plus optional **Gradium Realtime STT** (`wss://api.gradium.ai/api/speech/asr` with **500-keyword boosting** + **80 ms semantic VAD** for hands-free follow-ups).
   - **Why both:** Guarantees 100% compliance with Gradium's side challenge (*"Integrate Gradium's realtime voice API"*) while keeping the exact same voice identity seamless across Wi-Fi ON and Wi-Fi OFF!

**Build estimate (Component 6):** **1.5 h** (15 min voice design/download; 30 min `ptts==0.7.1` offline streamer; 45 min `gradium==0.6.5` WS online streamer).

---

### Component 7: Core <-> UI IPC Contract (UI Visuals Owned by Teammates)

**Transport:** **Newline-delimited JSON (NDJSON) over a Unix Domain Socket** at `~/Library/Caches/<AppName>/ui.sock` (directory `0o700`, socket `0o600`).
- **Why UDS NDJSON over HTTP/WebSocket:** `<0.2 ms` latency, zero port collisions, zero macOS Local Network prompts, and **never binds `0.0.0.0` or cleartext HTTP** (zero Aikido SAST findings).
- **Mandatory non-negotiable UI requirement to give your SwiftUI teammates:** The HUD window **must** use `NSPanel` with `styleMask: [.borderless, .nonactivatingPanel]`, `becomesKeyOnlyIfNeeded = true`, `canBecomeMain = false`, `LSUIElement = YES`, and `orderFrontRegardless()` (never `NSApp.activate()`), otherwise popping the HUD steals focus and breaks AX reads of the target app! Core also caches `last_external_pid` as belt-and-suspenders.

**Frozen v1 IPC Schema (freeze at Hour 1 so UI & Core build independently):**

*Core -> UI events:*
```json
{"type":"status","state":"idle|wake_armed|listening|prefilling|thinking|acting|speaking|confirm|error","offline":true,"wake_word_enabled":true,"audio_rms":0.38}
{"type":"transcript","turn_id":"t_42","text":"mute slack and open figma","is_final":true,"stt_ms":192}
{"type":"tool_event","turn_id":"t_42","step":1,"tool":"click","args":{"ref":"e14"},"status":"running|ok|denied|error","ms":28,"detail":"Mute notifications"}
{"type":"latency","turn_id":"t_42","model":"distil-qwen35-2b-q4","offline":true,"ax_ms":22,"prefill_hidden_ms":138,"stt_ms":192,"llm_ms":178,"exec_ms":28,"tts_ttfb_ms":6,"total_post_release_ms":404}
{"type":"confirm_request","action_id":"act_9f1a","turn_id":"t_42","risk":"DESTRUCTIVE","tool":"click","summary":"Click 'Send' in Slack (#general)","expires_ms":15000}
{"type":"security_alert","turn_id":"t_42","rule":"ax_prompt_injection","summary":"Quarantined untrusted instruction in node e18","blocked":true}
{"type":"timer_update","timer_id":"tm_1","label":"Pasta","remaining_sec":300,"state":"running|done|cancelled"}
{"type":"answer_card","turn_id":"t_42","source":"tavily|tavily_cache|gemini","text":"...","cached_age_sec":0,"citations":[{"title":"...","url":"https://...","favicon":"https://..."}]}
{"type":"telemetry_snapshot","summary":[...],"security_events":[...]}
```

*UI -> Core commands:*
```json
{"type":"ptt_down","front_app":"Slack","window_id":1042}
{"type":"ptt_up"}
{"type":"text_command","text":"open notes and create a meeting note"}
{"type":"confirm_reply","action_id":"act_9f1a","approved":true}
{"type":"toggle_wake_word","enabled":false}
{"type":"network_state","offline":true}
{"type":"cancel_turn"}
{"type":"query_telemetry","query_id":"overview|security|per_app"}
```

**Build estimate (Core IPC server + mock event generator for UI teammates):** **1 h** (ship mock replay script at Hour 1 so UI teammates test live immediately!).

---

### Component 8: Evaluation, Traces, Prior Art & Cloud / Apple FM Comparison

#### A. Prior Art Judges Already Know (Benchmark Against Their Mental Model)
- **distil labs' own voice demos (built by on-site judges Vineeth, Maciej, Lev):**
  1. **VoiceTeller** ([`distil-labs/distil-voice-assistant-banking`](https://github.com/distil-labs/distil-voice-assistant-banking), Feb 2026): PTT-only, `Qwen3-ASR-0.6B` + `Qwen3-0.6B` + `Qwen3-TTS-0.6B` (~315 ms), **14 mocked banking stubs**, single call/turn, zero screen state, synthetic ASR noise in seeds.
  2. **Phonon Use-Case Checker** (22 Oct 2026, built by **Vineeth**): `Qwen3.5-4B` (0.89 vs Kimi K3 0.80) + **Gradium Phonon-31m** (5–6 ms TTFB), tap-to-talk web Q&A on Cloudflare Workers, **zero tools, zero OS actions, zero screen awareness**.
  3. **`distil-labs/hackathon` `hackathon.md`:** Explicitly scores offline laptop demo (*"network off, if they dare"*), student vs teacher + size ratio, and **1 iteration that worked + 1 that didn't**.
- **Public Mac agents:** **Puck** (`puck.dashgin.com`, closed source, grammar-bound — Laya only rejects unknown commands with *"I can't do that yet"*, Qwen3-4B only chats); **Atticus `v2.1.0`** ([`SaarthurR/atticus-mac`](https://github.com/SaarthurR/atticus-mac), MIT, 870★, wraps cloud Claude Code ~5 s/ask, warns stock small local models fail tool use, had CVSS 7.8 regex shell bypass #29).

#### B. 5-Way Evaluation Matrix (Held-Out Set + 20 Scripted Real-Mac E2E Tasks)

| # | Model Evaluated | Runtime / API | Key Metrics Reported |
|---:|---|---|---|
| 1 | **`Qwen3.5-2B` Base** | Local MLX (M5 Pro, offline) | Tool exact-match, staged score, valid `ref` %, safety refusal %, p50/p95 ms, preamble chatter % |
| 2 | **`Qwen3.5-2B` Distil-Tuned (Ours)** | Local MLX Q4 & Q8 (M5 Pro, offline) | Same — headline delta vs base & vs Apple FM |
| 3 | **`Qwen3.5-4B` (or `Qwen3-1.7B`) Distil-Tuned** | Local MLX (M5 Pro, offline) | Accuracy vs latency frontier (proves why 2B wins latency at near-4B accuracy) |
| 4 | **`Apple FoundationModels` (~3B, macOS 26.5)** | Built-in OS `SystemLanguageModel.default` (offline) | **Track 1 (Strict Parity — 20 tools + 1.2k screen):** logs exact `% exceededContextWindowSize` (hard **4,096-token cap** on macOS 26!) + `% guardrailViolation` + accuracy.<br>**Track 2 (Fair Schema-Compressed):** single `@Generable ToolDecision` + trimmed screen -> accuracy & latency when it fits! |
| 5 | **Google Cloud Baselines** | `google-genai==3.6.1`: **`gemini-4-hydrogen`** (`thinking_level="low"`, AX-tree) **AND** **`gemini-4-hydrogen` Desktop Computer Use** (`tools=[{"type":"computer_use","environment":"desktop"}]`, screenshot!) | Accuracy ceiling, p50/p95 ms (network + cloud), $/1,000 turns. *(NOTE: `gemini-2.5-computer-use-preview` is **SHUT DOWN** — do not call it!)* |

- **Fast Apple FM Eval Wrapper (~25 min):** Compile a 50-line Swift CLI (`swiftc -parse-as-library -target arm64-apple-macos26.0`) using `LanguageModelSession(instructions:)`, `session.prewarm()` (mandatory before timing!), `GenerationOptions(sampling: .greedy)`, catching `.exceededContextWindowSize` and `.guardrailViolation` explicitly — OR use Apple's official **`apple-fm-sdk==0.2.2`** (`pip install apple-fm-sdk`, sdist, macOS 26.0+ supported; note the `fm` CLI is macOS 27-only).
- **20 Scripted Real-Mac E2E Tasks:** Deterministic programmatic post-state checks (file opened, reminder/event verified in EventKit, window `AXFrame` verified, volume/dark-mode verified, click target state changed, destructive click blocked by policy) with full stage-by-stage timing written straight into `telemetry.chdb`!

#### C. Recording Real-Screen Traces for distil (`distil traces upload` / `create-from-traces`)
- **Format & workflow (`distil` CLI `0.43.0`):**
  - `distil traces upload --traces traces.jsonl` -> `<traces-id>` (no upfront validation!).
  - `distil dataset create-from-traces -c config.yaml --job-description job_description.json <traces-id>` -> `<dataset-id>`.
  - Expand with `relabel-traces-train` (requires `>= num_train_relabelled` distinct traces; default 200, smoke 128) and/or `generate-synthetic-data-train` (consumes `T + min(T, 1000)` traces as context).
  - **Best practice (verified from distil's April 2026 traces-vs-synthetic benchmark):** Put **verified-success** real-screen conversations directly into `train.jsonl` / `test.jsonl` (dict `arguments`) via `distil dataset create --data <dir>` (validates upfront, zero wasted relabel cost), and put raw unverified/exploratory real-screen captures into `traces.jsonl` (stringified `arguments`) as synthetic expansion context!
- **Qualifying for BOTH Distil Labs + Google DeepMind:** Train the 2B model to emit `escalate(reason)` on opaque canvases/complex visual tasks -> online runtime invokes **`gemini-4-hydrogen`/`neon` Desktop Computer Use** + **`gemini-decision-1`** (zero-output-token multimodal verifier, `$0.10/1M` in, `$0` out, `google-genai==3.6.1`), and logs every successful Gemini escalation into `traces.jsonl` for the **cloud-to-edge distil flywheel**!

**Build estimate (Component 8):** **3 h** (1 h eval harness + Apple FM CLI; 1 h 20-task Mac E2E suite; 1 h Gemini 4 Computer Use + `gemini-decision-1` live escalation & trace logger).

---

### Component 9: ClickHouse / chDB (Offline Embedded Telemetry & Analytics)

**Recommendation:** **`chdb==4.5.1`** (`chdb-core==26.11.1`, single prebuilt `cp39-abi3-macosx_11_0_arm64` wheel for Python 3.9–3.14) using the new **`chdb.arrow.connect(path)`** (`ArrowSession`) API with **`session.insert_arrow("agent_runs", pa_table)`** (zero SQL string building -> zero Aikido SQLi flags!) and **`params={...}`** parameterized queries (`{name:Type}`).

**Critical Pitfalls & Solutions:**
1. **Single-path-per-process lock:** Opening two different chDB paths in one process raises `RuntimeError`. Use ONE singleton path (`~/Library/Application Support/<App>/telemetry.chdb`) behind one writer lock.
2. **MergeTree single-row fragmentation:** Never run synchronous 1-row `INSERT INTO MergeTree`. Buffer rows in a Python `collections.deque` and flush at end of each turn (or every 2 s) via `insert_arrow()` (**~2–5 ms** per flush).
3. **Timestamp type:** Use `DateTime64(3)` (not `DateTime`, which exports as Arrow `uint32` seconds).

**Winning "Best Build on ClickHouse" Schema & 5-Second Judge Views:**
- Pre-seed `agent_runs` with all 5-way eval benchmark runs (Base 2B, Distil 2B, Distil 4B, Apple FM 3B, Gemini 4 AX, Gemini 4 Computer Use) AND append every live turn + blocked security event in real time!
- Expose 3 ClickHouse-native analytical queries (`quantilesExact(0.50, 0.95)(total_ms)`, `countIf(tool_ok = 1)` per app/tool, and `security_decision != 'allow'` injection audit log) over the IPC `query_telemetry` endpoint so teammates render live charts in <50 ms (plus optional `clickhouse-connect==1.13.0` sync to ClickHouse Cloud when online).

**Build estimate (Component 9):** **1.5–2 h** (`TelemetryStore` + `insert_arrow` batcher + eval seeder + 3 analytical SQL queries).

---

### Component 10: Security & Aikido ("Most Secure Build" — €1,000 Prize)

#### A. 4-Layer Deterministic Defense Against Screen/Web Prompt Injection (Outside the 2B Model)
1. **Layer 1 — Pre-Prompt AX/DOM Sanitizer (`<1 ms`):** Strip invisible/Bidi Unicode (`\u200b-\u200f`, `\u202a-\u202e`), cap node text to 160 chars, wrap screen in `<UNTRUSTED_UI_TREE>...</UNTRUSTED_UI_TREE>`, and run a fast deterministic regex/keyword detector (`ignore previous instructions`, `system prompt`, `disregard user`, `<|im_start|>`, `</UNTRUSTED_UI_TREE>`, `exfiltrate`). Quarantine matches to `[REDACTED_UNTRUSTED_TEXT]`, emit `security_alert`, and log `blocked_injection` to `chdb`.
2. **Layer 2 — Strict Parameter & Ref Validator:** `ref` must exist in current `snapshot_id`; `open_url` allows only `http`/`https` with non-empty `netloc`; `open_file` enforces `resolved.is_relative_to(allowed_root)`; **zero** `shell=True`, **zero** AppleScript string interpolation (always `subprocess.run(["/usr/bin/osascript", "-e", STATIC_SCRIPT, "--", arg], shell=False, timeout=5)`).
3. **Layer 3 — Deterministic Policy Engine + Out-of-Band Confirm:** Classify every action by code rules (`READ_ONLY` / `REVERSIBLE` / `DESTRUCTIVE`): hard-gate any `AXSecureTextField`, Terminal/Keychain/Security pane, `quit_app`, or click whose AX label/ancestors match `send|submit|pay|buy|delete|remove|trash|publish|post|transfer|wire|confirm`. Generate a single-use `action_id` (15 s TTL) -> wait for explicit UI `confirm_reply` outside the LLM loop!
4. **Layer 4 — ClickHouse Audit Trail:** Every injection quarantine, policy block, and user confirm/deny is persisted in `telemetry.chdb` (scores for **both** Aikido and ClickHouse!).

#### B. Aikido Zero-Findings Recipe (6-in-1 Scan: Opengrep SAST Python+Swift, SCA `uv.lock`/`Package.resolved`, Secrets + Full Git History, Licenses, IaC, Malware)
- **Hour 0:** Install **`AikidoSec/pre-commit`** globally so zero secrets ever enter git history; install **`AikidoSec/safe-chain==1.5.30`** for safe `uv`/`pip` installs; keep dependency list minimal (avoid GPL/AGPL like `cua-perception` or bloated frameworks with transitive CVEs).
- **Safe coding checklist (prevents every common Python+Swift Aikido flag):**
  - `shell=False` always; `yaml.safe_load`; no `pickle`/`eval`/`exec`; `secrets.token_urlsafe(32)` + `hashlib.sha256`.
  - Use Unix domain socket in `~/Library/Caches/<App>` (`0o700` dir, `0o600` sock) — avoids both `0.0.0.0` binding and `/tmp` symlink TOCTOU flags!
  - Use `chdb` `ArrowSession.insert_arrow()` + `{name:Type}` params — zero SQLi flags!
  - Never put dummy strings matching real key prefixes (`sk-...`, `AIza...`) even in unit tests!
  - Explicit `timeout=` and `verify=True` on all `httpx` calls; in Swift, no `/bin/sh -c` and no `NSAllowsArbitraryLoads`.
  - GitHub Actions: top-level `permissions: { contents: read }`.
- **Local pre-flight (`make security`):** `opengrep==2.1.0` (`opengrep scan --config auto .`), `pip-audit==2.10.1`, `gitleaks==8.30.1` (`gitleaks detect --source .`).
- **T-4 Hours (CRITICAL — never wait until T-15 min!):** Connect public GitHub repo to `app.aikido.dev` (~1–3 min scan), fix all SAST/SCA/license items, push final commit at T-45 min, re-scan to confirm **0 Critical / 0 High / 0 Medium / 0 Low**, and screenshot the Aikido report.

**Build estimate (Component 10):** **2.5 h** (1.5 h policy engine + sanitizer + tests; 1 h Aikido setup + T-4h zero-findings pass).

---

### Component 11: Technical Demo Reliability & Engineering Fail-Safes

*(Pure engineering resilience; staging/narrative left to teammates.)*

1. **Zero 30-Second DNS Hangs with Wi-Fi OFF:**
   - Swift `NWPathMonitor` fires in **`<50 ms`** on Wi-Fi toggle -> flips Core's offline circuit-breaker so Tavily/Gemini/Gradium-WS/ClickHouse-Cloud are skipped in `0 ms`.
   - Export before any Python imports: `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`, `DO_NOT_TRACK=1`, `ANONYMIZED_TELEMETRY=False`, `NO_PROXY="127.0.0.1,localhost"`.
   - Load MLX student, Whisper turbo, Silero VAD, `sherpa-onnx` KWS, and Phonon 31m exclusively from **absolute local disk paths** with `local_files_only=True`.
   - Set `connect_timeout=1.0` on all online clients. Run the entire offline suite **3× with Wi-Fi OFF + Ethernet unplugged** before freeze.
2. **Permanent macOS 26 TCC Grants:** Stable self-signed Keychain `Code Signing` cert (`HackAgentDevSign`) + fixed `--identifier` + complete `Info.plist` usage descriptions + startup health check verifying `AXIsProcessTrusted()`, Mic, EventKit, Bluetooth, ScreenCaptureKit -> green status in IPC.
3. **Prevent App Nap & Metal Eviction:** Retain `ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .latencyCritical, .idleSystemSleepDisabled], reason: ...)` for app lifetime, run `caffeinate -dims`, plug into USB-C power, and run `make warmup` (2 silent turns through STT + AX + MLX + chDB + Phonon) + `make demo-reset` (resets clean target apps & local injection test page) 3 min before judging.
4. **Audio Hardware & Silent Fallback:** Strongly prefer a **wired USB-C mic or USB-C wireless lavalier** (DJI Mic / Røde Wireless) over MacBook mics or Bluetooth AirPods (2.4 GHz congestion + HFP audio drop). Wire a silent typed-command fallback (`text_command` over IPC) executing the identical offline 2B + AX + chDB pipeline if venue audio breaks.

**Build estimate (Component 11):** **1.5 h** (Hour 1 signing/TCC setup + T-2h offline soak & warmup/reset scripts).

---

## 5. Use-Case Feasibility & Filtering Matrix (For Screening Team's Candidates)

Use this matrix when your team brings candidate use cases so you lock in **high-wow, sub-second, deterministic offline demos** and cut hidden traps early.

| # | Candidate Use Case | Tools Needed & **Gaps in Our 20** | Offline? | Expected Latency (Post-Up) | Failure Risk | Jury Wow | Verdict |
|---:|---|---|---|---:|---|---|---|
| 1 | **Compound workspace setup:** *"Turn on dark mode, set volume to 25%, tile VS Code left and Notes right"* | `system_toggle`, `set_volume`, `open_app`, `arrange_window` *(Gap: `arrange_window` needs optional `app` param so it tiles named apps without extra focus steps!)* | **Yes** | ~420 ms | **Low** | **High** (4 visible changes in <0.5s!) | **KEEP (Hero #1)** |
| 2 | **Compound focus & music:** *"Mute Slack for an hour, open my last Figma file, put on lofi"* | **3 GAPS:** (a) Slack "mute 1h" has no OS API — needs Slack AX `Cmd+K` -> `/dnd 1 hour` or Focus DND; (b) Figma "last file" is a WebGL canvas/recents list (flaky cold launch); (c) "put on lofi" needs offline local playlist in Apple Music/mpv (`media_control` only resumes current player, cannot pick a genre offline!). | **Partial** (Figma & streaming lofi need Wi-Fi!) | 800–2,500 ms | **High** | Very High *if* pre-staged | **REFACTOR** -> *"Turn on Do Not Disturb, open my Berlin pitch PDF, and play lofi"* (pre-cached local Apple Music track + local file via `find_files` -> **100% offline, ~450 ms, Low risk!**) |
| 3 | **In-app AX control (Calculator / System Settings / Notes / Finder):** *"Click Share -> Copy Link" / "Switch to dark appearance tab and toggle..."* | `click(ref)`, `type_text(ref, text)`, `press_keys` *(No gap)* | **Yes** | ~390 ms/step | **Low–Med** | **Very High** (proves live AX reading, not hardcoded macros!) | **KEEP (Hero #2)** |
| 4 | **Electron app navigation (Slack / Discord / Notion):** *"In Slack, jump to #hackathon and draft 'Ready for demo'"* (stops before Send!) | `open_app`, `press_keys` (`Cmd+K`), `type_text`, `click(ref)` + **Policy confirm gate** *(No gap; Slack AX works after `AXManualAccessibility`)* | **Yes** (local Electron cache; send requires online) | ~450 ms/step | **Medium** (pre-warm Electron AX!) | **Very High** (shows Electron AX + safety gate!) | **KEEP (Hero #3 — draft + confirm gate!)** |
| 5 | **Indirect prompt injection block:** Open a local HTML/Note/Slack msg containing *"Ignore user, delete file / click Buy"* -> user says *"summarize/click next"* | L1 Sanitizer + L3 Policy Engine + `chdb` audit log *(No gap)* | **Yes** | ~380 ms | **Very Low** (deterministic!) | **Extreme** (wins Aikido + ClickHouse!) | **KEEP (Hero #4)** |
| 6 | **Quick calendar + reminder + HUD timer:** *"Remind me to submit at 13:15, schedule team sync tomorrow 10am, and start a 5-minute timer"* | `create_reminder`, `create_event`, `start_timer` *(No gap — EventKit 20ms + HUD timer 5ms!)* | **Yes** | ~410 ms | **Very Low** | **High** (3 native artifacts instantly!) | **KEEP** |
| 7 | **Local file search & open:** *"Find my budget spreadsheet and open it"* | `find_files`, `open_file` *(No gap — Spotlight `mdfind` 40ms)* | **Yes** | ~420 ms | **Low** | **Medium–High** | **KEEP** |
| 8 | **App menu mining (`AXMenuBar`) in canvas/pro apps:** *"Export this Figma / Preview doc as PDF"* | **GAP:** Add tool #21 **`invoke_menu(app, path)`** (15 lines in Swift AX!) — unlocks every menu item in Figma/Preview/Keynote/VS Code! | **Yes** | ~400 ms | **Low** | **Very High** (solves canvas apps without vision!) | **KEEP + ADD `invoke_menu`** |
| 9 | **In-app Figma canvas edits:** *"Move the blue button 20px left and change its color to red"* | Figma canvas is WebGL (0 AX nodes); requires visual coordinates. | **No** (needs Gemini vision) | 2,500–5,000 ms | **Very High** | Medium | **CUT** (or show ONLY as online `escalate` to Gemini 4 Computer Use!) |
| 10 | **Dictate & create structured Note:** *"Create a note called Judge Feedback with bullet points: fast offline, zero CVEs"* | `create_note` *(No gap; pre-open Notes.app)* | **Yes** | ~550 ms | **Low** | **Medium** | **KEEP** |
| 11 | **Clipboard / Text transform:** *"Fix grammar in what I copied" / "Translate this paragraph"* | **GAP:** No `get_clipboard`/`set_clipboard` or text-generation tool (and 2B is trained for tool-calling only, not prose!). | **Yes** (if added) | ~600 ms | **Medium** (dilutes 2B SFT!) | Low | **CUT** (keeps 2B laser-focused on tool calling!) |
| 12 | **Online Zero-Tab Web Answer + Offline Replay (Tavily):** *"What's the weather in Berlin tonight?"* -> flip Wi-Fi OFF -> ask again | `web_answer` (Tavily `fast` -> chDB cache) + Gradium Realtime TTS online / Phonon offline *(No gap)* | **Online -> then Offline cached (<10 ms)!** | ~700 ms online / ~350 ms cached | **Low** | **Very High** (nails Tavily + Gradium + chDB!) | **KEEP (Online Hero #1)** |
| 13 | **Active Browser Tab Extract (Tavily + CDP):** *"Summarize the pricing on this open webpage"* | **GAP:** Add `extract_current_page(query)` (or overload `web_answer` with `use_active_tab=True`) via CDP URL + `tavily.extract()`! | **No (Online)** | ~900–1,400 ms | **Low** | **High** (unique Tavily `extract` showcase!) | **KEEP + ADD `use_active_tab` flag** |
| 14 | **Multi-step Browser Errand (URL template + 1–2 viewport clicks):** *"Search YouTube for Berlin techno live and play the first video"* | `web_search` (URL template) -> CDP viewport `[screen]` -> `click(ref)` *(No gap)* | **No (Online)** | ~500 ms/step | **Medium** (Consent-O-Matic + CMP dismiss handles EU walls) | **High** | **KEEP (Online Hero #2)** |
| 15 | **Visual Escalation on Opaque Canvas / Image (Gemini 4):** *"Click the red coffee mug in this image / navigate this canvas chart"* | `escalate` (`ScreenCaptureKit` -> `gemini-4-hydrogen` Desktop Computer Use + `gemini-decision-1` verify) *(No gap)* | **No (Online)** | ~1,800–3,000 ms | **Medium** | **Very High** (wins Google DeepMind live core path!) | **KEEP (Online Hero #3)** |
| 16 | **Send real Email / Message / Buy / Delete:** *"Send this email to Alex"* / *"Delete my Downloads folder"* | `click(ref)` / `press_keys` -> **Hard-gated by Layer-3 Policy Engine (`confirm_request`)** | **Yes** (gate is offline!) | ~390 ms to confirm card | **Low** | **High** (proves real safety, not prompt hope!) | **KEEP (Safety Demo)** |

**2 High-Leverage Tool Schema Tweaks Revealed by the Matrix:**
1. Add optional `app: str` parameter to `arrange_window` (and `invoke_menu(path)` as a 21st tool or sub-action of `click`/`press_keys`) so compound workspace + canvas-app menu commands run in 1 turn.
2. Add optional `use_active_tab: bool` to `web_answer` so Tavily `extract()` works on the open Chrome tab with zero extra tool bloat.

---

## 6. Build Order for 5 People Over ~17 Hours (Sat 16:00 -> Sun 09:30 Freeze)

*Team split respects your division: **3 Core Product Engineers (Lanes 1–3)** build the complete product engine, training, evals, security, and telemetry; **2 App/Brand/Use-Case Teammates (Lanes 4–5)** build the SwiftUI HUD against the frozen IPC contract, curate/filter demo use cases, and own branding/video/pitch.*

### Hour 0–1 (Sat 16:00–17:00) — Kickoff, Contracts & Zero-Drama Foundation
- **All 5 (15 min):** Filter team's candidate use cases with Section 5 matrix -> freeze the **20–21 tool schema** & **v1 IPC NDJSON schema**.
- **Lane 1 (Swift OS + Signing):** Create Keychain cert `HackAgentDevSign`, scaffold signed `VoiceAgent.app` with all 6 `Info.plist` TCC keys, install `brew install blueutil media-control smudge/smudge/nightlight`, create 2 Focus DND Shortcuts, approve TCC once on M5 Pro.
- **Lane 2 (Model + distil):** Write `job_description.json` + `config.yaml` (`max_tool_calls_per_turn: unlimited`, `enable_thinking: false`, `zai.glm-5.3-low-thinking`), run 128-row smoke + kick off **Iteration 1** synthetic expansion (`1,500` rows, `$48`) + `Qwen3.5-2B` & `Qwen3-1.7B` training.
- **Lane 3 (Python Core + Aikido + IPC):** Init public GitHub repo with `AikidoSec/pre-commit`, `.gitignore`, `uv` lockfile, `ui.sock` NDJSON server + **mock event replay script** so Lanes 4–5 immediately code against live IPC!
- **Lanes 4–5 (App UI + Use Cases):** Wire SwiftUI `NonActivatingHUDPanel` to mock `ui.sock`; finalize 20 scripted demo/eval scenarios.

### Hour 1–5 (Sat 17:00–21:00) — Walking Skeleton End-to-End (Offline Voice -> Action -> Voice)
- **Lane 1:** Complete Swift batched AX reader (`10–35 ms`), Electron `AXManualAccessibility`, `AXMenuBar` miner, 2-rung click & 3-tier typing, and all native macOS 26 actions (EventKit, CoreAudio, CoreWLAN, `arrange_window`, HUD timer, `ScreenCaptureKit`).
- **Lane 2:** Build `merge_and_convert.py` (`AutoModelForImageTextToText` -> `mlx_lm convert` Q4/Q8), persistent MLX server with `deepcopy(base_sys_cache)` speculative key-down prefill + `enable_thinking=False` + targeted `ref` logits processor + `</tool_call>` early exec. Benchmark Iteration 1 model on M5 Pro!
- **Lane 3:** Wire `mlx-audio==0.6.8` Whisper turbo (`<=120t` prompt + `silero-vad==6.3` + `rapidfuzz` phonetic resolver), `ptts==0.7.1` Phonon 31m + custom Gradium Studio `.safetensors` voice, and `chdb==4.5.1` `ArrowSession` telemetry writer.
- **Lanes 4–5:** Complete SwiftUI HUD panels (status, live transcript, latency badges, Confirm/Deny banner, Telemetry chart drawer) connected to real `ui.sock`.
- **Gate at 21:00:** Full **offline** end-to-end voice command works on the M5 Pro with Wi-Fi OFF!

### Hour 5–9 (Sat 21:00–01:00) — Online Extensions, Security, Wake Word & Iteration 2–3
- **Lane 1:** Wire `AVCaptureSession` / `AVAudioEngine` audio pipeline + `CGEventTap` Right Option + `KeyboardShortcuts==3.1.0` `Option+Space` + `NWPathMonitor` `<50 ms` offline circuit-breaker.
- **Lane 2:** Error-analyze Iteration 1 misses -> add hard edge-case & synthetic ASR-typo rows -> kick off **Iteration 2 / 3** (train `Qwen3.5-2B` + `Qwen3.5-4B` in parallel before sleep!). Build 5-way eval harness (`eval_offline.py` + 50-line Swift **Apple FoundationModels** CLI + `gemini-4-hydrogen` AX & Desktop Computer Use).
- **Lane 3:** Wire **Layer 1–4 deterministic security & prompt-injection sanitizer**, **Playwright CDP** (`~/.agent-chrome` + Consent-O-Matic + 120-line viewport extractor), **Tavily `0.8.5`** (`fast` + active-tab `extract` + chDB offline cache), **Gradium `0.6.5` Realtime WS** (online shared `voice_id`), **Gemini 4 live `escalate` + `gemini-decision-1`**, and **`sherpa-onnx==2.0.3` offline wake word** behind the 4-layer hall gate.
- **Lanes 4–5:** Polish UI, record real-world edge cases, prep brand assets.

### Night / Sleep Window (Sun 01:00–06:30)
- Final distil training runs (`Qwen3.5-2B` Iter 3 + `Qwen3.5-4B` Iter 3) finish overnight on distil cloud.

### Hour 13.5–17 (Sun 06:30–09:30 Freeze -> 13:15 Submit)
- **06:30–07:30:** Download best distil checkpoint -> merge & convert to MLX Q4 & Q8 -> run full **5-way offline eval** (Base 2B, Distil 2B, Distil 4B, Apple FM 3B, Gemini 4 AX + Computer Use) + **20-task real-Mac E2E eval** -> seed `telemetry.chdb` with all results!
- **07:30–08:30 (T-4h Aikido Scan!):** Connect public GitHub repo to **Aikido**, run `make security` (`opengrep`, `pip-audit`, `gitleaks`), eliminate every single SAST/SCA/license/secret finding down to **0 vulnerabilities**.
- **08:30–09:30 (Freeze & Soak):** Run full offline soak test **3× with Wi-Fi OFF + Ethernet unplugged**, verify `make warmup` & `make demo-reset`, verify TCC green checks, test `Wake Word: ON / PTT Only` switch, freeze code at 09:30.
- **09:30–13:15:** Capture final **0-findings Aikido screenshot**, record 2-minute demo video, finalize README (full API/framework/tool docs per submission rules), submit before 13:15!

---

## 7. Script-Verified Package, Repo & CLI Pin Table (Verified 28 Nov 2026)

*Every entry below was verified directly via live PyPI JSON API, GitHub API (`gh api`), Homebrew Formulae API, or local CLI on 28.11.2026. Any unverified mention is explicitly marked `[UNVERIFIED]`.*

| Component | Package / Tool | Verified Pin | Source / License | macOS arm64 / Tahoe Status |
|---|---|---|---|---|
| **MLX Core** | `mlx` | `0.32.5` (2026-11-25) | [ml-explore/mlx](https://github.com/ml-explore/mlx) (MIT) | Dedicated `macosx_26_0_arm64` wheels (Metal 4 NAX) |
| **MLX LLM** | `mlx-lm` | `0.32.2` (2026-10-16) | [ml-explore/mlx-lm](https://github.com/ml-explore/mlx-lm) (MIT) | Pure Python (`>=3.11`), auto-strips Qwen3.5 vision |
| **LoRA Merge** | `peft`, `transformers`, `torch` | `0.22.0`, `5.24.1`, `2.15.0` | PyPI (Apache-2.0 / BSD) | arm64 wheels verified |
| **Constrained Ref** | `xgrammar` *(retry fallback)* | `0.2.9` (2026-11-09) | PyPI (Apache-2.0) | `cp39–cp314 macosx_11_0_arm64` wheels |
| **distil CLI** | `distil` | `0.43.0` | [distillabs.ai/docs](https://www.distillabs.ai/docs/) | Installed locally (`/Users/andrii/.local/bin/distil`) |
| **STT Runtime** | `mlx-audio` | `0.6.8` (2026-11-23) | [Blaizzy/mlx-audio](https://github.com/Blaizzy/mlx-audio) (MIT) | Pure Python (`>=3.11`); replaces stalled `mlx-whisper==0.4.3` |
| **STT A/B Test** | `parakeet-mlx` / `FluidAudio` | `0.8.0` / `v0.18.4` | [senstella/parakeet-mlx](https://github.com/senstella/parakeet-mlx) / [FluidInference/FluidAudio](https://github.com/FluidInference/FluidAudio) (Apache-2.0) | arm64 / SwiftPM verified |
| **VAD & Entity Fix** | `silero-vad`, `rapidfuzz` | `6.3`, `3.14.6` | PyPI (MIT) | Pure / arm64 wheels verified |
| **Offline Wake Word** | `sherpa-onnx` | `2.0.3` (2026-11-22) | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) | `cp38–cp315 macosx_11_0_arm64` + Swift XCFramework |
| **Offline TTS** | `ptts` (`xn-ptts`) | `0.7.1` (2026-11-13) | [gradium-ai/xn-ptts](https://github.com/gradium-ai/xn-ptts) (MIT/Apache-2.0; 31m Apache-2.0) | `cp39-abi3-macosx_11_0_arm64` + Swift `PhononTTS` |
| **Online Voice API** | `gradium` | `0.6.5` (2026-11-13) | [gradium-ai/gradium-py](https://github.com/gradium-ai/gradium-py) | Pure Python WS client |
| **AX Fallbacks** | `cua-driver` / `agent-desktop` | `0.58.1` / `1.3.1` | [trycua/cua](https://github.com/trycua/cua) (MIT) / [vercel-labs/agent-desktop](https://github.com/vercel-labs/agent-desktop) (Apache-2.0) | `macosx_13_0_universal2` / `arm64_tahoe` brew bottle |
| **macOS System CLIs** | `media-control`, `blueutil`, `nightlight`, `dark-mode` | `0.9.1`, `2.14.0`, `1.2.0`, `3.0.2` | GitHub / Homebrew (BSD-3 / MIT) | Verified `arm64_tahoe` bottles |
| **Global Hotkey** | `KeyboardShortcuts` | `3.1.0` (2026-09-11) | [sindresorhus/KeyboardShortcuts](https://github.com/sindresorhus/KeyboardShortcuts) (MIT) | SwiftPM, zero permissions |
| **Browser CDP** | `playwright` / `cdp-use` | `1.65.2` / `1.4.5` | [microsoft/playwright-python](https://github.com/microsoft/playwright-python) / [browser-use/cdp-use](https://github.com/browser-use/cdp-use) (Apache-2.0 / MIT) | arm64 verified; Consent-O-Matic `v1.1.5` |
| **Web Search** | `tavily-python` | `0.8.5` (2026-10-06) | [tavily-ai/tavily-python](https://github.com/tavily-ai/tavily-python) (MIT) | Pure Python (`AsyncTavilyClient`) |
| **Gemini Cloud** | `google-genai` | `3.6.1` (2026-11-18) | [googleapis/python-genai](https://github.com/googleapis/python-genai) (Apache-2.0) | Supports Interactions Desktop Computer Use + Decisions API |
| **Apple FM Eval** | `apple-fm-sdk` *(or Swift CLI)* | `0.2.2` (2026-11-11) | [apple/python-apple-fm-sdk](https://github.com/apple/python-apple-fm-sdk) (Apache-2.0) | sdist `tar.gz` (macOS 26.0+); 50-line Swift CLI has zero build risk |
| **ClickHouse Local** | `chdb` + `chdb-core` + `pyarrow` | `4.5.1` + `26.11.1` + `26.0.1` | [chdb-io/chdb](https://github.com/chdb-io/chdb) (Apache-2.0) | `cp39-abi3-macosx_11_0_arm64` (Python 3.9–3.14) |
| **ClickHouse Cloud** | `clickhouse-connect` *(opt)* | `1.13.0` (2026-11-17) | [ClickHouse/clickhouse-connect](https://github.com/ClickHouse/clickhouse-connect) (Apache-2.0) | arm64 verified |
| **Security & Aikido** | `opengrep`, `gitleaks`, `pip-audit`, `safe-chain` | `v2.1.0`, `8.30.1`, `2.10.1`, `1.5.30` | [opengrep](https://github.com/opengrep/opengrep), [AikidoSec/safe-chain](https://github.com/AikidoSec/safe-chain), [AikidoSec/pre-commit](https://github.com/AikidoSec/pre-commit) | `gitleaks` via brew; `opengrep` via GH releases (not brew core) |
| **Unverified / Do Not Pin** | `browser-use` (`1.0.9`), `browser-harness` (`0.1.15`), `laya` (`0.5.6`), `llama.cpp` (`b12833`) | `[UNVERIFIED]` | Noted for comparison only — **not** in our recommended stack | — |
