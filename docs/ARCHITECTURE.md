# Bib architecture

This document explains every component of Bib, how the processes talk to each other, and which guarantees are enforced in code.
Every claim links to the file that implements it, and names the function or class so it can be checked.
All links are relative to the `docs/` folder.

Bib is an offline macOS AI buddy.
It reads the Accessibility tree of the frontmost app, asks a small local Qwen model for a compact JSON decision, gates risky actions behind a host-side safety guard, and then points, draws, answers or acts.
It speaks with a local voice and logs everything to an embedded ClickHouse (chDB) database on the same Mac.

A note on names.
The product is called Bib.
Many internal identifiers still carry the earlier code name "Plov", for example the Swift targets `PlovApp` and `PlovCore`, the helper binary `plov-ax`, the chDB database `plov`, and the `PLOV_*` environment variables.
These are code identifiers only, and this document keeps them as written so they can be searched.

## Contents

1. [Overview](#1-overview)
2. [Processes and ports](#2-processes-and-ports)
3. [Request lifecycle](#3-request-lifecycle)
4. [Components](#4-components)
5. [Configuration](#5-configuration)
6. [Testing](#6-testing)
7. [Privacy and offline guarantees](#7-privacy-and-offline-guarantees)

---

## 1. Overview

Bib is four cooperating layers on one Mac.

| Layer | Folder | Language | Role |
|---|---|---|---|
| Native shell | [`../app/`](../app/README.md) | Swift 6, AppKit, SwiftUI | Menu bar app, hotkeys, push-to-talk, click-through drawing overlay, notch dock, approval card. |
| Engine | [`../engine/`](../engine/README.md) | Python 3.12, FastAPI | Orchestrates AX capture, model routing, the safety guard, voice, 2FA, telemetry. |
| Accessibility helper | [`../engine/ax_helper.swift`](../engine/ax_helper.swift) | Swift (single file, compiled with `swiftc`) | Batched AX capture and AXPress or CGEvent execution, one process per call. |
| Buddy UI | [`../buddy-ui/`](../buddy-ui/README.md) | React 19, Vite, TypeScript | The ghost buddy and HUD, rendered in a transparent `WKWebView` or in a browser tab. |

Two supporting folders are not part of the runtime loop.
[`../distil/`](../distil/README.md) holds the Distil Labs training configs, dataset, validator and scorer.
[`../web/`](../web/README.md) is a static landing page.

### 1.1 System diagram

```mermaid
flowchart LR
  User(("User"))

  subgraph Mac["One Mac, everything bound to 127.0.0.1"]
    subgraph App["PlovApp (Swift, menu bar, no Dock icon)"]
      HK["Hotkeys via NSEvent monitors: Option+Space, Ctrl+Option, Option+Cmd+letter"]
      STT["Speech input: SFSpeechRecognizer on-device, whisper-cli fallback"]
      HUD["Command HUD and Approval Card"]
      OVL["Click-through overlay per screen: beam, arrows, rings, flying cursor, lasso ink"]
      DOCK["Notch dock or floating panel"]
      WV["Shared WKWebView"]
      WSC["PlovEngineClient WebSocket"]
    end

    subgraph UI["buddy-ui (Vite dev server 127.0.0.1:5173)"]
      REACT["React buddy: ghost, speech bubble, stats popover, 2FA modal"]
    end

    subgraph Eng["Engine: FastAPI + uvicorn 127.0.0.1:8765"]
      API["REST + SSE + WebSocket /ws"]
      ROUTER["ModelRouter and decide_initial_route"]
      PRUNE["Pruner and serializer (60 elements max)"]
      GUARD["Host safety guard and pending actions"]
      TEACH["Teach planner and TeachSessionManager"]
      LASSO["Lasso matcher"]
      VOICE["HybridVoiceDaemon: Phonon ptts, SentenceChunker, afplay"]
      TEL[("chDB in process: agent_actions, security_events, distil_traces")]
      ADAPT["AgentDesktopAdapter"]
    end

    LLAMA2["llama-server 2B fast tier 127.0.0.1:8080, always warm"]
    LLAMA8["llama-server 8B deep tier 127.0.0.1:8081, lazy spawn"]
    AXH["plov-ax (Swift CLI): dump, click, type, hotkey, scroll"]
    ADCLI["agent-desktop CLI (optional)"]
    WH["whisper-cli (optional)"]
    TARGET["Frontmost macOS app"]
  end

  subgraph Cloud["Opt-in only, never required"]
    TAV["Tavily search"]
    GRAD["Gradium realtime TTS and ASR"]
    VON["Vonage Verify v2"]
    CHC["ClickHouse Cloud"]
  end

  User -->|"hold or tap Option+Space"| HK
  HK --> STT
  HK --> HUD
  STT -->|"POST /api/voice/stream-turn (SSE)"| API
  HUD -->|"POST /api/command, /api/teach, approve, cancel"| API
  API --> PRUNE
  API --> ROUTER
  ROUTER -->|"/v1/chat/completions, JSON schema"| LLAMA2
  ROUTER -.->|"complex, multi-step, teach, low confidence"| LLAMA8
  API --> ADAPT
  ADAPT -->|"snapshot and execute"| AXH
  ADAPT -.->|"preferred when installed"| ADCLI
  AXH -->|"AXUIElement batched read, AXPress or CGEvent"| TARGET
  API --> GUARD
  API --> TEACH
  API --> LASSO
  API --> VOICE
  API --> TEL
  API -->|"WebSocket events"| WSC
  WSC --> OVL
  WSC --> DOCK
  WV -->|"loads"| REACT
  REACT <-->|"HTTP and WebSocket"| API
  DOCK --- WV
  VOICE -->|"afplay WAV"| User
  API -.->|"POST /api/voice/transcribe"| WH
  API -.->|"opt-in research"| TAV
  VOICE -.->|"GRADIUM_API_KEY set and mode auto or online"| GRAD
  API -.->|"2FA start and verify"| VON
  TEL -.->|"POST /api/stats/sync"| CHC
```

Solid arrows are the default offline loop.
Dotted arrows are optional: the lazy 8B tier, the optional `agent-desktop` CLI, local `whisper-cli`, and the opt-in cloud integrations.

### 1.2 Design rules that shape the code

1. The model only proposes.
   The model emits one JSON object with six keys, and the host code decides what to do with it ([`../engine/server.py`](../engine/server.py), `DECISION_JSON_SCHEMA`, `run_command_endpoint`).
2. Grounding is text, not pixels.
   The model sees `{id, role, title}` for at most 60 elements and answers with an element id that exists in that list.
3. Speech and mood are templated in host code (`render_decision_template`), so the model never has to write prose in order to act.
4. Everything that can mutate the machine passes the host guard before any helper is spawned, and the helper has its own guard as a second and third layer (see section 4.7).
5. Every network integration is optional and degrades to a local behavior.
6. State that must survive is stored in chDB.
   State that is only about the current interaction (pending approvals, teach sessions, 2FA challenges) lives in process memory with a TTL.

---

## 2. Processes and ports

All servers bind to `127.0.0.1`.
[`../start-sample.sh`](../start-sample.sh) starts and supervises the stack, and stops all child processes on exit through a `trap`.

| Process | Started by | Bind address and port | Overrides | Log file |
|---|---|---|---|---|
| `llama-server` fast tier (2B, always warm) | `start-sample.sh` | `127.0.0.1:8080` | `PLOV_LLAMA_PORT`, `PLOV_LLAMA_BIN`, `PLOV_MODEL_PATH`, `PLOV_MODEL_DIR` | `/tmp/plov-llama.log` |
| `llama-server` trained Bib model (compare mode only, lazy) | `CompareManager.ensure_trained_endpoint` in [`../engine/compare.py`](../engine/compare.py), only when compare mode is on and a trained GGUF or LoRA is configured | `127.0.0.1:8082` | `BIB_TRAINED_PORT`, `BIB_TRAINED_LLAMA_URL`, `BIB_TRAINED_MODEL_PATH`, `BIB_TRAINED_LORA_PATH` | `/tmp/bib-llama-trained.log` |
| `llama-server` deep tier (8B, lazy) | `ModelRouter.ensure_deep_tier_ready` in [`../engine/router.py`](../engine/router.py), only when a request routes to it | `127.0.0.1:8081` | `PLOV_8B_PORT`, `PLOV_8B_URL`, `PLOV_8B_MODEL_PATH`, `PLOV_8B_IDLE_UNLOAD_SEC` | `/tmp/plov-llama-8b.log` |
| Engine (`uvicorn server:app`) | `start-sample.sh` (also `python server.py`) | `127.0.0.1:8765` | `PLOV_ENGINE_PORT` | `/tmp/plov-engine.log` |
| `plov-ax` helper | Spawned per call by the engine, built by `start-sample.sh` with `swiftc -O` | no socket, stdin and stdout JSON | `PLOV_AX_BIN` | none |
| `agent-desktop` CLI (optional) | Spawned per call by `AgentDesktopAdapter` | no socket | `PLOV_AGENT_DESKTOP_BIN`, `PLOV_AX_BACKEND` | none |
| `whisper-cli` (optional) | Spawned per transcription by the engine and by the app | no socket | `PLOV_WHISPER_BIN`, `PLOV_WHISPER_MODEL` | none |
| `afplay` | Spawned per sentence by `HybridVoiceDaemon._play_wav_bytes` | no socket | none | none |
| buddy-ui dev server (`npm run dev`) | `start-sample.sh` unless `--no-ui` | `127.0.0.1:5173` with `--strictPort` | `PLOV_UI_PORT`, `PLOV_LAUNCH_UI` | `/tmp/plov-buddy-ui.log` |
| buddy-ui preview (`npm run preview`) | manual | `127.0.0.1:4173` | none | none |
| `PlovApp`, packaged as `Bib.app` | `start-sample.sh` runs [`../app/make-bundle.sh`](../app/make-bundle.sh), which builds the executable and signs it into `app/.build/Bib.app`, then launches it with `open -n` so macOS asks Bib itself for microphone and speech access, unless `--no-app` | no listening socket, it is a client | `PLOV_ENGINE_URL`, `PLOV_WS_URL`, `PLOV_UI_BASE_URL`, `PLOV_UI_URL`, `PLOV_LAUNCH_APP` | `/tmp/plov-app.log` |
| chDB | In process inside the engine | no socket, data directory `engine/.plov_chdb` | `PLOV_CHDB_PATH`, `PLOV_CHDB_DIR` | none |
| Landing page dev server | manual (`npm --prefix web run dev`) | `127.0.0.1:5174` | none | none |
| Landing page preview | manual | `127.0.0.1:4174` | none | none |

Both `llama-server` instances are started with the same flags: `-ngl 99 --flash-attn on --offline --reasoning off --reasoning-budget 0 --parallel 1 -c 4096 --log-disable`.
The fast tier flags are in `start-sample.sh`, and the deep tier flags are in `ModelRouter._default_spawn_8b`.

Cross-origin and access control on the engine:

- `CORSMiddleware` in `server.py` allows the origins `http://127.0.0.1:5173`, `http://localhost:5173`, `http://127.0.0.1:4173`, `http://localhost:4173` and `null` (the `WKWebView` origin), with methods `GET`, `POST`, `OPTIONS`.
- The engine has no authentication layer.
  The loopback bind and the CORS allow-list are the only access controls.
- The `/ws` WebSocket handler does not check the `Origin` header.

---

## 3. Request lifecycle

There are two entry paths from the native app, and it matters which one a request takes.

| Path | Trigger | Engine endpoint | Reads the AX tree? | Can execute an action? |
|---|---|---|---|---|
| A. Voice turn | Hold `Option+Space` for at least 220 ms, click the mic, or hold `Ctrl+Option` | `POST /api/voice/stream-turn` (SSE) | Only when a lasso rectangle is present | No. It only answers and optionally points at a lassoed element. |
| B. Typed command | Tap `Option+Space` (under 220 ms) or `Option+Cmd+P`, then type in the Command HUD | `POST /api/command` (or `POST /api/teach` when the HUD is in Teach mode) | Yes | Yes, after the host guard and the approval card. |

The browser buddy-ui also has a text field that calls `POST /api/command` (with `dry_run` defaulting to true in the UI) and a mic button that calls `POST /api/voice/transcribe` followed by `POST /api/voice/stream-turn`.

### 3.1 Path A: voice turn

1. Hotkey down.
   `MenuBarController.dispatchShortcut` sees `Option+Space` through `NSEvent` global and local monitors and calls `SpeechInputController.handleOptionSpaceDown`.
   It captures the frontmost app PID before Bib takes focus (`captureForegroundTargetApp`).
2. Tap versus hold.
   `PushToTalkStateMachine` (threshold `holdThresholdMs`, 220 ms by default, clamped to at least 80 ms) turns a short press into `.openCommandHUD` and a long press into `.startListening(source: .hotkeyHold)`.
3. Barge-in.
   If Bib is speaking when the hotkey goes down, the machine emits `.stopPlayback`.
   `PlovEngineHTTPClient.stopVoicePlayback` calls `POST /api/voice/stop`, and `HybridVoiceDaemon.stop_playback` bumps `_playback_gen`, cancels the active `StreamingSpeechSession` and terminates `afplay`.
4. Speech to text.
   `SpeechInputController.startAudioCapture` uses `SFSpeechRecognizer` with `requiresOnDeviceRecognition = true` whenever `supportsOnDeviceRecognition` is true.
   If on-device recognition is unavailable it uses a local `whisper-cli` (16 kHz mono PCM, `WhisperPCMBuffer`, capped at 45 seconds).
   Silence endpointing is 750 ms (`silenceEndpointMs`) and the release finalization cap is 140 ms.
5. Submit.
   The final transcript goes to `PlovEngineHTTPClient.streamVoiceTurn`, which posts to `/api/voice/stream-turn` with `speech_end_epoch_ms` so the engine can compute end-of-speech to first-audio latency.
6. Stream.
   `_iter_voice_stream_turn` streams tokens from the fast tier (`iter_local_voice_tokens`, `stream: true`, Bib's persona prompt and few-shot turns from `persona_chat_messages`), splits them with `SentenceChunker`, and hands each sentence to a `StreamingSpeechSession`.
   The first sentence is synthesized and played while later tokens are still arriving.
7. Events.
   The engine yields SSE events (`start`, `delta`, `sentence`, `audio_started`, `done`) to the app and mirrors state to every WebSocket client.
8. Log.
   `telemetry_store.log_action` writes one row with `ax_backend="voice_stream"`.

### 3.2 Path B: typed command

1. Capture target.
   `PlovAppDelegate.openAskPlovikHUD` records the frontmost PID and app name, and `CommandHUDController.openPrompt` shows a key-capable `NSPanel`.
2. Submit.
   `CommandHUDController.submitPrompt` posts `{prompt, dry_run: false, confirmed: false, require_approval: true, pid}` to `/api/command`, or posts to `/api/teach` when the HUD toggle is in Teach mode.
3. Pre-routes in `run_command_endpoint`.
   In order: stream redirect, Teach intent (`is_teach_prompt`), local chDB memory questions (`TelemetryStore.answer_memory_question`), and the opt-in Tavily path.
   The memory and Tavily pre-routes are skipped for any prompt that matches the safety regexes or a destructive keyword.
4. Route.
   `decide_initial_route` picks the fast 2B tier or the deep 8B tier from the prompt text alone.
   If the deep tier is chosen, the engine speaks a short filler line from `persona.py` while the model loads.
5. Wake the UI.
   The engine broadcasts a `status` event (`state: working`, `beam: active`, `action: thinking`) so the overlay lights up before anything is computed.
6. AX capture.
   `AgentDesktopAdapter.snapshot_async` prefers the `agent-desktop` CLI when installed and allowed, and otherwise runs `plov-ax dump --max-nodes N` (default `max_nodes` 150).
   The launcher exports `PLOV_AX_BACKEND=plov-ax` by default, and a request that carries a `pid` without an app name also goes to `plov-ax`.
7. Optional lasso.
   If the request has `lasso_rect`, `match_lasso_to_ax_elements` picks the circled element and prefixes the goal with `[circled: #id 'label' (Role)]`.
8. Skill match.
   `SkillRegistry.match` picks a plugin by trigger words and app names.
9. Prune and serialize.
   `prune_elements_contract_v2` keeps at most 60 elements, drops coordinates, caps titles at 120 characters and redacts secure fields.
   `serialize_screen_contract_v2` writes one compact JSON line with `elements` before `user_goal`.
10. Decide.
    `query_local_llm` posts to `/v1/chat/completions` with temperature 0, `max_tokens` 256, `enable_thinking: false` and a strict JSON-schema `response_format`.
    If the output is invalid, truncated or points at an element that does not exist, `is_low_confidence_2b_output` triggers one escalation to the 8B tier.
    If the 8B tier is unavailable the 2B result stands, and the reason is reported as `fallback_reason`.
11. Resolve the target.
    The engine maps `target_id` to the real rectangle and click point from the captured element list.
    The model never supplies coordinates.
12. Answer text.
    If the action is `answer` (or an offline `web_search`) and the text is empty or truncated, `generate_local_answer` makes a second local call using the Bib persona prompt.
13. Guard.
    The host guard runs (section 4.7).
    It can flag the action as high risk from the model output, the user prompt, the target label, a hotkey or the text to type.
14. Branch.
    - Flagged and not confirmed: `requires_confirmation`, crimson beam, calm safety speech, and with `require_approval` a pending action with `requires_confirmation: true`.
    - `dry_run`: nothing executes.
    - `require_approval` with a dispatchable or pointable target: a pending action and an Approval Card.
    - Otherwise a dispatchable action executes immediately through `AgentDesktopAdapter.execute_async`.
15. Approval.
    The native Approval Card calls `POST /api/actions/{id}/approve` (or `/cancel`).
    The engine executes the stored `action_spec` and broadcasts the result.
    Entries in `pending_actions` expire after 120 seconds (`PENDING_ACTION_TTL_SEC`).
16. Execute.
    `plov-ax click x y` tries a real `AXPress` first, and posts a `CGEvent` click if the element does not declare `AXPress`.
    `type` posts Unicode key events, `hotkey` posts modifier plus key events, and `scroll` posts a scroll-wheel event.
    The result carries a `delivery` field (`ax_press`, `cgevent_fallback` or `cgevent` from `plov-ax`).
    When an approved action ran through the `agent-desktop` backend and reported no delivery, the approve endpoint labels it `semantic`.
17. Voice and logs.
    The engine speaks the templated speech through `voice_daemon.speak_nonblocking` and writes `agent_actions`, `security_events` (when blocked) and `distil_traces` rows.
    The final `result` event is broadcast to every WebSocket client, which updates the overlay, the notch dock and the buddy-ui.

### 3.3 Sequence diagram (typed command with approval)

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant App as PlovApp
  participant E as Engine server.py
  participant AX as plov-ax or agent-desktop
  participant L as llama-server
  participant V as Voice daemon
  participant DB as chDB

  U->>App: Tap Option+Space, type a request
  App->>App: Capture frontmost PID
  App->>E: POST /api/command (require_approval true)
  E-->>App: WS status working, beam active
  E->>AX: snapshot (max_nodes 150)
  AX-->>E: app, window, elements with rects
  E->>E: prune to 60 elements, serialize screen then question
  E->>L: chat completion, JSON schema, thinking off
  L-->>E: six-key decision JSON
  opt low confidence output
    E->>L: retry on 8B tier (lazy spawn, falls back to 2B)
  end
  E->>E: resolve target_id to rect, run host safety guard
  alt flagged and not confirmed
    E-->>App: WS result, requires_confirmation, beam alert
    E->>V: calm safety speech
  else normal action
    E-->>App: WS result, requires_approval, pending action id
  end
  U->>App: Approve on the card
  App->>E: POST /api/actions/id/approve
  E->>AX: execute click (AXPress first, CGEvent fallback)
  AX-->>E: ok, delivery
  E->>DB: log agent_actions row
  E-->>App: WS result, executed true, beam done
  E->>V: speak confirmation, sentence by sentence
```

### 3.4 Sequence diagram (hold-to-talk voice turn)

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant App as PlovApp
  participant E as Engine
  participant L as llama-server 2B
  participant V as Phonon via ptts
  participant DB as chDB

  U->>App: Hold Option+Space
  App->>E: POST /api/voice/stop (barge-in if speaking)
  App->>App: On-device STT, partial transcripts
  U->>App: Release
  App->>E: POST /api/voice/stream-turn (SSE)
  opt lasso rectangle present
    E->>E: snapshot AX, match lasso to element
    E-->>App: SSE lasso_matched with target_rect
  end
  E->>L: stream tokens
  loop each token
    L-->>E: delta
    E->>E: SentenceChunker.feed
    E-->>App: SSE delta and sentence
    E->>V: enqueue sentence for synthesis
  end
  V-->>U: first sentence plays while later tokens arrive
  E-->>App: SSE audio_started, done with timing fields
  E->>DB: log action answer, bytes_sent_cloud 0
```

---

## 4. Components

### 4.1 Native app (`app/`)

Swift package defined in [`../app/Package.swift`](../app/Package.swift): macOS 14 or later, swift-tools-version 6.0, three targets.

| Target | Kind | Purpose |
|---|---|---|
| `PlovCore` | library | Pure value types and state machines with no AppKit dependency, covered by unit tests. |
| `PlovApp` | executable | The AppKit and SwiftUI shell. Links [`../app/Info.plist`](../app/Info.plist) into the binary with `-sectcreate __TEXT __info_plist`, so a plain `swift run` build still carries the microphone and speech-recognition usage strings and `LSUIElement`. |
| `PlovCoreTests` | test | Swift Testing suites (section 6). |

[`../app/Info.plist`](../app/Info.plist) sets `LSUIElement` to true, the bundle identifier `dev.plov.app`, version `0.3.0`, `NSMicrophoneUsageDescription` and `NSSpeechRecognitionUsageDescription`.
`PlovAppMain` additionally calls `setActivationPolicy(.accessory)` so the app has no Dock icon under `swift run`.

#### 4.1.1 `PlovApp` sources

| File | Types | What it does |
|---|---|---|
| [`PlovAppMain.swift`](../app/Sources/PlovApp/PlovAppMain.swift) | `PlovAppMain`, `PlovAppDelegate` | Entry point and composition root. Creates one `PlovAppState`, then wires `OverlayWindowManager`, `SpeechInputController`, `CommandHUDController`, a single shared `BuddyWebViewBridge`, `BuddyPanelController`, `NotchDockController`, `MenuBarController` and `PlovEngineClient`. Installs a passive global `leftMouseDown` monitor so a click through the overlay onto a highlighted control advances the active Teach step (`handlePassiveGlobalClick`). Picks the notch dock when a hardware notch exists, otherwise the floating panel. |
| [`PlovAppState.swift`](../app/Sources/PlovApp/PlovAppState.swift) | `PlovAppState`, `PendingApproval`, `CommandAnswer`, `EngineConnectionState` | `@Observable` main-actor state shared by every view. `apply(event:)` is the single place where an engine `PlovEvent` becomes UI state: beam mode, target rectangle, `flightNonce` (re-triggers the cursor flight), teach session, pending approval, answer card, voice and persona status, and auto-fade timers (1.8 s default, 3.6 s for point actions, 2.6 s for finished teach guides). Reads the endpoint overrides `PLOV_ENGINE_URL`, `PLOV_WS_URL`, `PLOV_UI_BASE_URL`, `PLOV_UI_URL` and `PLOV_SIMULATE_NOTCH`. |
| [`PlovEngineClient.swift`](../app/Sources/PlovApp/PlovEngineClient.swift) | `PlovEngineClient` | Reconnecting `URLSessionWebSocketTask` client for `ws://127.0.0.1:8765/ws`. Sends a ping to confirm the handshake, decodes frames as `PlovEvent`, and reconnects with backoff of 1.0 s growing by 1.5x up to 3.0 s. The app can therefore start before the engine. |
| [`MenuBarController.swift`](../app/Sources/PlovApp/MenuBarController.swift) | `MenuBarController` | `NSStatusItem` menu and all hotkeys. Uses `NSEvent` global and local monitors for `keyDown`, `keyUp` and `flagsChanged` (not a Carbon hotkey and not a CGEvent tap). Hotkeys: `Option+Space` (tap or hold), exact `Control+Option` (lasso plus voice), `Escape` (clear drawings when no card is open), and `Option+Cmd` plus `P` (Ask), `V` (voice output), `S` (Spicy or Clean), `B` (show or hide buddy), `N` (expand notch), `D` (cycle demo beam), `T` (teach preview), `L` (lasso preview), `H` (open full HUD in a browser), `R` (reload buddy). |
| [`SpeechInputController.swift`](../app/Sources/PlovApp/SpeechInputController.swift) | `SpeechInputController`, `WhisperPCMBuffer` | Push-to-talk. Drives `PushToTalkStateMachine`, requests microphone and speech permissions, runs `SFSpeechRecognizer` or the `whisper-cli` fallback, tracks the cursor path while the lasso hotkey is held, and submits the final transcript to `/api/voice/stream-turn`. A lasso released with no speech asks "What is this?". |
| [`CommandHUDPanel.swift`](../app/Sources/PlovApp/CommandHUDPanel.swift) | `PlovEngineHTTPClient`, `CommandHUDController`, `KeyableCommandPanel` | `PlovEngineHTTPClient` is the app's whole HTTP surface to the engine: `submitCommand`, `submitTeach`, `streamVoiceTurn` (parses SSE), `approveAction`, `cancelAction`, `advanceTeach`, `clearTeach`, `toggleVoice`, `toggleSpicyMode`, `stopVoicePlayback`, `fetchHealthVoiceState`. `CommandHUDController` hosts the Ask/Teach prompt, the answer card and the approval card in a `.statusBar` level `NSPanel`. The approval card shows "Safety Hold" styling when `requiresConfirmation` is set and sends `confirmed: true` on approve. |
| [`BuddyPanel.swift`](../app/Sources/PlovApp/BuddyPanel.swift) | `BuddyPanelController`, `KeyableBuddyPanel`, `BuddyWebViewBridge`, `TransparentBuddyWebView`, `BuddyContentSurfaceView` | The floating 380 by 420 borderless panel (`.floating` level, joins all Spaces). `BuddyWebViewBridge` owns the single persistent transparent `WKWebView` that loads `buddy-ui/?mode=overlay`, retries the load every 3 seconds until the dev server is up, and pushes events with `window.plovOverlay.pushEvent(...)`. The same web view is re-parented between the floating panel and the notch dock, so switching modes does not reload it. A native glass card is the fallback when the dev server is unreachable. |
| [`Notch/`](../app/Sources/PlovApp/Notch/) | `BibNotchController`, `BibNotchPanel`, `BibNotchView`, `NotchShape`, `NotchPlanCard`, `NotchProofRunner` | Bib's notch, adapted from [codenotch](https://github.com/vinzdg/codenotch) (MIT). A non-activating panel at `mainMenu + 3` window level docked to any screen edge, or joined to the hardware notch when dragged near it; the edge, offset and display persist. Hover peeks with a hint card and folds 0.45 s after the pointer leaves; dragging the body moves it to any edge of any display. The body shows Bib's voice stage (listening waveform, thinking, speaking with a Clear pill) and docks the plan card (Do it, Adjust, No) and the mic permission card. A click opens the glass panel out of the notch through `BibChatPanelPresenting`. `PLOV_SIMULATE_NOTCH` simulates a hardware cutout, and `PLOV_NOTCH_PROOF_DIR` writes a snapshot of every edge and state. |
| [`OverlayWindow.swift`](../app/Sources/PlovApp/OverlayWindow.swift) | `OverlayWindow`, `OverlayWindowManager` | One borderless, transparent, click-through window per `NSScreen` at `.screenSaver` level (`ignoresMouseEvents = true`, joins all Spaces). The manager rebuilds the windows when display parameters change. |
| [`OverlayCanvasView.swift`](../app/Sources/PlovApp/OverlayCanvasView.swift) | `OverlayCanvasView`, `TargetAXHighlightView`, `TargetFocusRippleView` | The SwiftUI scene inside each overlay window. Draws at most two beams per screen (a screen or window perimeter beam, and a beam or ripple around the target AX rectangle), then layers the teach drawings, the flying cursor and the lasso ink on top. Coordinates are converted from global top-left CG space to each screen with `ScreenCoordinateMapper`. |
| [`BorderBeamView.swift`](../app/Sources/PlovApp/BorderBeamView.swift) | `BorderBeamView`, `BeamPalette`, `PlovMotion`, `PlovGlass` | Shader-free 60 fps edge light made from `TimelineView` and `AngularGradient`. Palette per `BeamMode`: ocean (active), amber (base compare), crimson (alert), emerald (done). |
| [`FlyingCursorBuddyView.swift`](../app/Sources/PlovApp/FlyingCursorBuddyView.swift) | `FlyingCursorBuddyView` | The ghost "flies" from its current on-screen position to the target rectangle along a quadratic Bezier arc with a comet trail. A new target mid-flight restarts the curve from the live position. The 60 fps timeline only runs while flying or speaking. Geometry is `BezierFlightPath` in `PlovCore`. |
| [`LassoOverlayView.swift`](../app/Sources/PlovApp/LassoOverlayView.swift) | `LassoOverlayView` | Paints the ink ribbon while the lasso hotkey is held, shows a match pill, and fades out after the engine resolves the element. |
| [`TeachOverlayViews.swift`](../app/Sources/PlovApp/TeachOverlayViews.swift) | `TeachOverlayLayerView`, `TeachProgressBannerView` | Draws spotlights, organic rings, curved Bezier arrows and numbered step badges anchored to real AX rectangles, with a top-center progress banner that shows the narration sentence of the current step. |
| [`PlovGhostBuddyView.swift`](../app/Sources/PlovApp/PlovGhostBuddyView.swift) | `PlovGhostBuddyView`, `PlovGhostSilhouetteShape` | Native SwiftUI ghost used on the notch and in the fallback card, with gaze that follows the cursor or target rectangle. |

#### 4.1.2 `PlovCore` sources

| File | Key types | What it does |
|---|---|---|
| [`PlovEvent.swift`](../app/Sources/PlovCore/PlovEvent.swift) | `PlovEvent`, `BeamMode`, `BuddyActivityState`, `TargetRect` | Decodes engine WebSocket and HTTP payloads. `BeamMode` is `idle`, `active`, `base`, `alert`, `done`, and accepts aliases on the wire (for example `working`, `crimson`, `2fa`, `blocked`). `TargetRect` decodes either `{x,y,w,h}`, `{x,y,width,height}` or a four-element array. |
| [`PushToTalkStateMachine.swift`](../app/Sources/PlovCore/PushToTalkStateMachine.swift) | `PushToTalkStateMachine`, `PushToTalkPhase`, `PushToTalkEffect`, `SpeechPermissionState` | Pure state machine for tap versus hold, mic button, barge-in, silence endpoint and permission errors. `SpeechPermissionState.effectiveBackend` picks `appleOnDevice`, `whisperCLI`, `appleServerFallback` or `unavailable`. |
| [`SpatialLassoModel.swift`](../app/Sources/PlovCore/SpatialLassoModel.swift) | `SpatialLassoSession` | Records cursor samples (minimum spacing 3 points, at most 240 points, activation travel 24 points, fade-out 0.72 s) and returns the stroke bounding box in global CG coordinates. |
| [`CursorFlightModel.swift`](../app/Sources/PlovCore/CursorFlightModel.swift) | `BezierFlightPath` | Flight arc between two points kept inside safe bounds so Bib never clips the notch. Duration scales with distance and is clamped to 0.26 to 0.44 s. Reduced Motion collapses the flight to the destination. |
| [`OverlayAnnotation.swift`](../app/Sources/PlovCore/OverlayAnnotation.swift) | `OverlayAnnotation`, `AnnotationKind`, `TeachStep`, `TeachSessionState`, `TeachAnnotationBuilder` | Wire model for drawings (`arrow`, `ring`, `spotlight`, `step_badge`) and the Teach session, including progressive beat reveal and click-through hit matching. |
| [`AnnotationGeometry.swift`](../app/Sources/PlovCore/AnnotationGeometry.swift) | `CurvedArrowGeometry`, `OrganicRingGeometry`, `StepBadgePlacement` | Pure geometry for arrows, rings and badge placement. |
| [`ScreenCoordinateMapper.swift`](../app/Sources/PlovCore/ScreenCoordinateMapper.swift) | `ScreenCoordinateMapper` | Converts between AX and CGEvent global top-left coordinates, AppKit bottom-left coordinates, and per-screen SwiftUI local coordinates. |
| [`NotchGeometry.swift`](../app/Sources/PlovCore/NotchGeometry.swift), [`NotchDockStateMachine.swift`](../app/Sources/PlovCore/NotchDockStateMachine.swift), [`PlanPreview.swift`](../app/Sources/PlovCore/PlanPreview.swift) | `NotchEdge`, `NotchPlacement`, `HardwareCutout`, `NotchLayout`, `NotchPresentation`, `BibNotchActivity`, `NotchDockStateMachine`, `PlanPreview` | Notch placement on every edge, hardware-notch join, drag maths and sizes per presentation, the hover and activity driven state machine, and the plan card's steps built from an approval. |
| [`PlovGhostBuddyModel.swift`](../app/Sources/PlovCore/PlovGhostBuddyModel.swift) | `PlovGhostPosture`, `GhostEyeOffset`, `GhostAnimationSample` | Posture and gaze model for the ghost. |

#### 4.1.3 Native app behaviors worth knowing

- The overlay and the dock are separate from the buddy-ui.
  The overlay, the beam, the drawings, the flying cursor and the approval card are native SwiftUI.
  The ghost inside the panel and the HUD popovers are buddy-ui, loaded from the Vite dev server.
- The app does not bundle buddy-ui.
  It loads `PLOV_UI_URL` (default `http://127.0.0.1:5173/?mode=overlay`), so the Vite server must be running for the web buddy.
- The app talks to the engine in three ways: the WebSocket for events, HTTP for commands and approvals, and SSE for streaming voice turns.
- The app never runs a model and never touches AX directly.
  All AX reads and writes happen in the engine through the helper.

### 4.2 Accessibility helper (`plov-ax`)

Source: [`../engine/ax_helper.swift`](../engine/ax_helper.swift), compiled to `engine/bin/plov-ax` by `swiftc -O` (the script rebuilds when the source is newer than the binary).
It is a command-line tool, not a daemon.
Each call prints one JSON document to stdout.

| Command | Arguments | Behavior |
|---|---|---|
| `status` | none | Reports `AXIsProcessTrusted()` and the frontmost app. |
| `dump` | `--max-nodes N` (clamped 10 to 500, default 150), `--max-elements N` (clamped 1 to 200, default 60), `--pid P` | Bounded breadth-first walk of the frontmost (or given) app. Returns `app`, `window`, `elements` (`id, role, title, x, y, w, h, enabled`), `capture_ms`, `nodes_visited`. |
| `click` (alias `press`) | `x y`, `--double`, `--right`, `--confirmed`, `--label L`, `--pid P`, `--cgevent-only` | Tries `AXPress`, falls back to a `CGEvent` click. |
| `type` | `text`, `--confirmed` | Posts Unicode key events, one scalar at a time, with newline mapped to Return. |
| `hotkey` | `combo`, `--confirmed` | Parses modifiers (`cmd`, `shift`, `alt`/`opt`/`option`, `ctrl`) and a key from `keyCodeMap`. |
| `scroll` | `x y dy dx` | Moves the cursor and posts a line-unit scroll-wheel event. |

Capture details in `dumpAccessibilityTree`:

- Batched reads.
  Each visited node costs one `AXUIElementCopyMultipleAttributeValues` call for 11 attributes (role, subrole, title, description, value, position, size, enabled, children, identifier, help).
- Window root.
  The BFS root is the focused window, then the main window, then the largest window of at least 80 by 80 points, so the node budget is spent on the active UI.
- Chromium and Electron.
  It sets `AXEnhancedUserInterface` and `AXManualAccessibility` on the application element so web content exposes DOM controls.
- Budgets.
  The traversal stops at `maxNodes` visited nodes or `maxElements` collected elements, caps the queue at `maxNodes * 3`, and uses a `CFEqual` based visited set against cycles.
- Filtering.
  Only interactive roles (buttons, links, text inputs, checkboxes, menu items, tabs, rows, cells and similar) and labeled contextual roles (static text, headings, images, tab groups) survive.
  Elements smaller than 4 points, larger than 5000 points, unnamed and disabled, or duplicated on `role|label|rect` are dropped.
- Secrets.
  The value of an `AXSecureTextField` is never read, and a secure field with no title or description is labeled "Password".
- Labels are single-line and at most 120 characters.

Execution details:

- `AXPress` first.
  `tryAXPress` resolves the element at the point (or its pressable ancestor), checks that `AXPress` is in its `AXActionNames`, and performs it.
  The result reports `delivery: ax_press`.
  Otherwise it posts mouse-move, down and up `CGEvent`s and reports `cgevent_fallback` (or `cgevent` for double and right clicks).
- Guard at the helper.
  See section 4.7 for the third guard layer, including the live hit-test.
- Exit codes: 0 ok, 1 error, 2 blocked by the guard.

### 4.3 `agent-desktop` backend and `AgentDesktopAdapter`

[`../engine/agent_desktop.py`](../engine/agent_desktop.py) wraps the optional `agent-desktop` command-line tool and keeps `plov-ax` as the fallback.

- Backend selection.
  `configured_backend()` reads `PLOV_AX_BACKEND` (`auto`, `agent-desktop`, `plov-ax`, default `auto` in the adapter).
  `start-sample.sh` exports `plov-ax` by default, so the shipped script uses the native helper unless overridden.
- Binary discovery.
  `resolve_binary` uses `PLOV_AGENT_DESKTOP_BIN` or looks up `agent-desktop` on `PATH`.
  The version is cached by `get_version`.
- Snapshot.
  `snapshot_async` runs `agent-desktop snapshot --timeout-ms N [--app A] [-i] [--compact] [--include-bounds]` and `parse_snapshot_tree` normalizes it to the same element schema as `plov-ax`, adding `ref` (snapshot-scoped references such as `@s...:e...`), `raw_role`, `name` and `available_actions`.
  A request that carries a `pid` without an app name goes to `plov-ax`, because the CLI addresses apps by name.
  The native Command HUD sends the captured `pid`, so it normally uses `plov-ax`.
  In `auto` mode any CLI failure falls back to `plov-ax` and records `fallback_reason`.
  In `agent-desktop` mode a failure is returned as an error.
- Execute.
  `execute_async` builds ref-based commands (`click`, `double-click` with `--headed`, `type`, `press`, `scroll`).
  Without a `ref` it falls back to `plov-ax` coordinates.
- Defense in depth.
  `execute_async` calls `_check_destructive_action` before spawning anything unless `confirmed=True`, and returns `{"ok": false, "blocked": true, "reason": ...}` without running a process.
- Normalization.
  Every snapshot is tagged with `backend` and `capture_ms`, and every telemetry row records the backend that executed.

### 4.4 Engine server (`server.py`)

[`../engine/server.py`](../engine/server.py) is one FastAPI application (`title="Bib Local Computer-Use Engine"`) and holds these module-level singletons:

| Object | Type | Role |
|---|---|---|
| `hub` | `EventHub` | WebSocket client set and the `last_event` replayed in the `connected` hello. |
| `skills_registry` | `SkillRegistry` | Hot-reloading JSON plugin loader. |
| `telemetry_store` | `TelemetryStore` | chDB tables. |
| `voice_daemon` | `HybridVoiceDaemon` | TTS, STT helpers, playback and barge-in. |
| `twofa_gate` | `Vonage2FAGate` | 2FA challenges. |
| `tavily_client` | `TavilyResearchClient` | Opt-in web research. |
| `ax_adapter` | `AgentDesktopAdapter` | AX snapshot and execute. |
| `persona_state` | `PersonaState` | Spicy or Clean state. |
| `model_router` | `ModelRouter` | Fast and deep tier endpoints. |
| `pending_actions` | `dict` | Actions waiting for approval (TTL 120 s). |
| `teach_sessions` | `TeachSessionManager` | In-memory teach sessions (TTL 600 s). |

Startup: `_load_dotenv(REPO_ROOT / ".env")` fills only variables that are not already set and skips empty values.
`lifespan` creates one shared `httpx.AsyncClient` and starts a background Phonon preload (`maybe_preload_in_background`).
On exit it stops the deep tier, and an `atexit` hook terminates the 8B process and closes telemetry.

#### 4.4.1 HTTP endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/api/health` | Status of llama-server, router tiers (including disk guard), AX backend, voice, 2FA, research, persona, skills, WebSocket client count. |
| GET | `/api/ax` | Raw AX snapshot. Query: `max_nodes` (clamped 20 to 300), `pid`, `app`, `compact`, `skeleton`. |
| GET | `/api/skills` | Loaded skill plugins. |
| POST | `/api/skills/reload` | Force a reload of plugin files. |
| POST | `/api/state` | Broadcast a caller-supplied `status` event (`state`, `beam`, `speech`, `target_rect`, teach and annotation fields) to all clients. |
| POST | `/api/command` | The main decision loop (section 3.2). |
| GET | `/api/actions/pending` | List pending approvals. |
| POST | `/api/actions/{action_id}/approve` | Execute a pending action. Body `{confirmed, twofa_request_id}`. |
| POST | `/api/actions/{action_id}/cancel` | Drop a pending action and broadcast an idle `cancelled` status. |
| POST | `/api/teach` | Plan and start a Teach session. |
| GET | `/api/teach/active` | Current Teach session fields. |
| POST | `/api/teach/advance`, `/api/teach/{session_id}/advance` | Advance the active step (optional `step`). |
| POST | `/api/teach/clear`, `/api/teach/{session_id}/clear` | Clear drawings and the session. |
| GET | `/api/stats` | chDB analytics. Query `recent_limit`. |
| GET | `/api/memory` | User-facing subset of the same stats. |
| POST | `/api/stats/sync` | Push recent rows to ClickHouse Cloud, if configured. |
| GET | `/api/traces/export` | Stream `distil_traces` as chat JSONL. Query `approved_only`. |
| GET | `/api/research/status` | Tavily mode and configuration. |
| POST | `/api/research/mode` | Toggle or set online research. |
| POST | `/api/research/search` | Explicit PII-scrubbed Tavily search. |
| GET | `/api/voice/status` | Voice daemon status. |
| POST | `/api/voice/mode` | Set `auto`, `offline_phonon` or `online_gradium` (aliases accepted). Refuses to lock into online mode when no `GRADIUM_API_KEY` is set. |
| POST | `/api/voice/toggle` | Mute or unmute. |
| POST | `/api/voice/speak` | Speak text, optionally return WAV audio. |
| POST | `/api/voice/stop` | Barge-in: stop playback and cancel queued sentences. |
| POST | `/api/voice/transcribe` | Local `whisper-cli` transcription of posted audio (raw bytes or base64 JSON), with Gradium ASR as a fallback only when a key is configured. |
| POST | `/api/voice/stream-turn` | Streaming conversational turn (SSE when `stream` is true). |
| GET | `/api/persona/status` | Spicy or Clean state. |
| POST | `/api/persona/spicy`, `/api/config/spicy` | Set or toggle Spicy mode. |
| GET | `/api/compare/status` | Compare mode state, the trained endpoint and any fallback reason, and the scoreboard. |
| POST | `/api/compare/toggle` | Turn compare mode on or off (body `enabled`, omitted to flip). |
| POST | `/api/compare/reset` | Clear the compare scoreboard. |
| POST | `/api/compare/verdict` | Presenter override of one side's verdict in a recorded round. |
| POST | `/api/compare/preview` | Broadcast a stage preview round using real AX frames when available. |
| POST | `/api/2fa/start` | Start a Verify challenge (`action_id` and `reason` are required). |
| POST | `/api/2fa/verify` | Check a code (`request_id`, `code`). |
| WS | `/ws` | Event stream (below). |

`CommandRequest` fields: `prompt` (1 to 1000 characters), `dry_run`, `confirmed`, `require_approval`, `teach_mode`, `max_steps` (1 to 4), `skill`, `mode` (`local`, `base`, `distil`), `max_nodes` (20 to 300, default 150), `pid`, `app`, `lasso_rect`, `voice_enabled`, `spicy_mode`, `online_research`, `twofa_request_id`, `stream`.
The `mode` field is recorded in telemetry and echoed in events.
It does not change which model answers.

#### 4.4.2 WebSocket events

Server to client (every payload has `type`):

| `type` | Sent when | Notable fields |
|---|---|---|
| `connected` | On connect. Replays `last_event` merged with model, tier, persona, voice and research status. | `model`, `active_tier`, `ax_backend`, `voice_*`, `spicy_mode`, `online_research_enabled` |
| `status` | Work in progress or state change (thinking, escalating, voice streaming, cancelled, teach cleared). | `state`, `beam`, `action`, `speech`, `filler_speech`, `routed_tier` |
| `result` | A command, approval, teach plan, memory answer, research answer or voice turn finished. | `action`, `action_id`, `target_rect`, `window_rect`, `speech`, `risk_level`, `requires_approval`, `requires_confirmation`, `safety_reason`, `latency_ms`, `ax_ms`, `llm_ms`, `exec_ms`, `delivery`, `bytes_sent_cloud`, `source_mode` |
| `error` | Local model server unreachable. | `error`, `beam: alert` |
| `voice` | Voice mode, mute or speaking state changed. | `voice_enabled`, `voice_mode`, `voice_provider`, `voice_speaking` |
| `persona` | Spicy or Clean toggled. | `spicy_mode`, `persona_mode`, `jury_safe` |
| `research` | Online research toggled. | `online_research_enabled`, `tavily_configured`, `research_ready` |
| `twofa` | A 2FA challenge started or was checked. | `action`, `request_id`, `provider`, `sandbox_mode`, `verified` |
| `teach_beat` | A teach narration sentence starts playing. | `narration_beat`, `revealed_beat_count`, `target_rect`, `narration_sentence` |
| `lasso_matched` | A lasso resolved to an element. | `target_label`, `target_rect`, `lasso_rect` |
| `voice_listening` | A client reported listening state. | `listening`, `transcript` |
| `pong` | Reply to `ping`. | `timestamp` |

Client to server messages: `ping`, `voice_toggle`, `spicy_toggle`, `research_toggle`, `voice_stop`, `voice_listening`, `state`.
Events broadcast with `update_last_event=False` (voice, persona, research, teach beats, lasso, listening) do not replace the state replayed to new clients.

The SSE events of `/api/voice/stream-turn` are `lasso_matched`, `start`, `delta`, `sentence`, `audio_started`, `error` and `done`.
The `done` event carries `first_token_ms`, `first_sentence_ms`, `first_audio_ms`, `end_of_speech_to_first_audio_ms`, `total_llm_ms`, `provider` and the sentence list.

### 4.5 Router tiers (`router.py`)

[`../engine/router.py`](../engine/router.py) defines `FAST_TIER = "2B"` and `DEEP_TIER = "8B"` and the `ModelRouter` class.

Tier endpoints:

| Tier | Endpoint | Lifecycle |
|---|---|---|
| Fast, `2B` | `PLOV_LLAMA_URL`, default `http://127.0.0.1:8080` | Started by `start-sample.sh`, always warm. |
| Deep, `8B` | `PLOV_8B_URL`, default `http://127.0.0.1:{PLOV_8B_PORT}` (8081) | Spawned on first use by `ensure_deep_tier_ready`, unloaded after `PLOV_8B_IDLE_UNLOAD_SEC` (default 300 s) by an idle watchdog, and terminated on engine exit. |

Initial route, `decide_initial_route(prompt, teach_mode, is_teach_intent)`, evaluated in this order:

| Order | Condition | Tier | `reason` |
|---|---|---|---|
| 1 | Empty prompt | 2B | `fast_empty` |
| 2 | Teach mode or Teach intent | 8B | `teach_mode` |
| 3 | Plain greeting (`_GREETING_RE`, English or German) | 2B | `fast_greeting` |
| 4 | Multi-step connectors (`first ... then`, `and then`, `->`, `then click`, German `dann klick`), or two or more distinct action verbs joined by `and`, `then` or a comma | 8B | `multi_step_task` |
| 5 | Complex-goal verbs (`compare`, `analyze`, `debug`, `troubleshoot`, `step by step`, and similar), two or more question marks, or at least 18 words with at least 2 clause breaks | 8B | `complex_goal` |
| 6 | Starts with a simple single-action verb (`click`, `press`, `open`, `scroll`, `where is`, ...) and at most 12 words | 2B | `fast_single_action` |
| 7 | Anything else | 2B | `fast_chat` |

Escalation after the fact: `is_low_confidence_2b_output` returns true when the decision is not a dict, the JSON was invalid or truncated, the action is not in the known set, an action that needs a target (`click`, `double_click`, `point`, `highlight`, `scroll`) has a missing or non-existent `target_id`, or `done` comes back empty for a non-greeting prompt.
`run_command_endpoint` then re-asks the deep tier once and adds the latencies.

Graceful fallback.
`resolve_endpoint` returns the fast tier with a `fallback_reason` whenever the deep tier cannot start.
The reasons are `8b_model_missing`, `insufficient_disk_space (...)`, `8b_lazy_spawn_disabled`, `llama_server_binary_missing`, `8b_spawn_failed`, `8b_process_exited_early` and `8b_startup_timeout`.
A request that already started on the deep tier and then fails also retries on the fast tier.

Disk and RAM awareness:

- `discover_8b_model` never mistakes a `0.8B` file for an 8B model, accepts sizes 7B to 14B, and prefers `qwen3.5-8b`, then `qwen3-8b`, then any `8b`, then `qwen3.5-9b`.
- `check_disk_space_for_8b` requires at least `PLOV_8B_MIN_FREE_GB` (7.0) free before any download.
- `PLOV_8B_AUTO_DOWNLOAD` is off by default.
  When on, the router downloads `Qwen3-8B-Q4_K_M.gguf` with `curl` from `PLOV_8B_MODEL_URL` (a Hugging Face URL by default).
  This is the only place where the engine itself downloads a model.
- Lazy spawn is disabled when `PYTEST_CURRENT_TEST` is set.

The model files themselves are whatever GGUF is found.
`discover_local_model` in `server.py` prefers a `qwen3.5-2b` file, then `qwen3-1.7b`, any 2B, then 4B variants, then 0.8B, and `PLOV_MODEL_PATH` overrides all of it.
A Distil-trained student is used by pointing `PLOV_MODEL_PATH` at its GGUF.

### 4.6 Decision contract

The wire contract between the host and the local model is frozen so training data and runtime share one definition.
It is defined in [`../engine/server.py`](../engine/server.py) (`DECISION_JSON_SCHEMA`, `prune_elements_contract_v2`, `serialize_screen_contract_v2`) and mirrored by [`../distil/validate_dataset.py`](../distil/validate_dataset.py) and [`../distil/score_local.py`](../distil/score_local.py).

#### Input

The system message is the `task_description` from [`../distil/job_description.json`](../distil/job_description.json), loaded by `_load_contract_system_prompt` with a regex that rewrites a leading "You are Plov" to "You are Bib".
If the file is unreadable, `_FALLBACK_CONTRACT_SYSTEM_PROMPT` is used.
The user message is one line of compact JSON:

```json
{"app_name":"Finder","window_title":"Workspace","skill":"general-buddy","elements":[{"id":3,"role":"AXOutlineRow","title":"Downloads"}],"user_goal":"Open the Downloads folder"}
```

Order is system, then screen (`elements`), then question (`user_goal`).
`skill` is included only when its id is in `CONTRACT_V2_SKILLS` (`general-buddy`, `chess-coach`, `creative-dj`).
When no element survives pruning, a placeholder element `{"id":0,"role":"AXStaticText","title":"(no interactive elements visible)"}` is sent.

Pruning rules (`prune_elements_contract_v2`):

- At most 60 elements (`MAX_CONTRACT_ELEMENTS`).
- Only `id`, `role` and `title` are kept.
  No coordinates reach the model.
- Elements with a non-positive width or height are dropped.
- Disabled elements with no title are dropped.
- Roles are normalized to start with `AX`.
- Titles are single-line, at most 120 characters (`MAX_CONTRACT_TITLE_CHARS`), and an `AXSecureTextField` title is replaced with "Password".

#### Output: exactly six keys

`DECISION_JSON_SCHEMA` has `additionalProperties: false` and all six keys required.

| Key | Type | Allowed values |
|---|---|---|
| `action` | string | `click`, `type`, `hotkey`, `scroll`, `point`, `answer`, `web_search`, `confirm_2fa`, `done` |
| `target_id` | integer or null | An element id from the input list. |
| `text` | string or null | Text to type, scroll direction (`up` or `down`), or answer text. |
| `keys` | string or null | A lowercase shortcut such as `cmd+l`, for `hotkey`. |
| `query` | string or null | A search query of at most 12 words, only for `web_search`. |
| `risk` | string | `safe` or `high_2fa` |

The request sent to `llama-server` uses `response_format: {"type": "json_schema", "json_schema": {"name": "plov_decision", "strict": true, "schema": ...}}`, `temperature: 0`, `max_tokens: 256`, `cache_prompt: true` and `chat_template_kwargs: {"enable_thinking": false}`.
The system prompt is byte-identical across calls to keep the server KV cache warm.
There is no `--jinja` tool calling.

If the response is cut off by `max_tokens`, `query_local_llm` salvages the partial `text` field with `_extract_partial_answer_text`, returns it as an `answer`, and marks `_truncated`, which triggers escalation.

The host tolerates a wider action vocabulary than the schema can emit.
`router._VALID_ACTIONS` also accepts `double_click`, `highlight`, `speak` and `confirm_required`.
Speech and mood are never model output, they come from `render_decision_template`.

### 4.7 Safety guard

The model flags risk, and the host independently decides.
There are three layers, each able to refuse on its own.

#### Layer 1: engine guard in `run_command_endpoint`

Inputs: [`../engine/server.py`](../engine/server.py) `DESTRUCTIVE_KEYWORDS`, `DESTRUCTIVE_HOTKEYS`, `_find_destructive_keyword`.

Keyword matching lowercases the text and requires a whole-word boundary: the regex is `(^|[^a-z0-9])keyword($|[^a-z0-9])`.
So `send` matches "send the file" but not "sender".

Keywords (English and German):

> delete, remove, erase, trash, empty trash, format, reset, destroy, wipe, uninstall, revoke, purge, send, pay, buy, purchase, checkout, transfer, wire, place order, publish, merge, force push, shut down, shutdown, restart, log out, sign out, quit, kill, terminate, rm -rf, drop table, löschen, entfernen, bezahlen, kaufen, senden

Hotkeys (compared after lowercasing and removing spaces):

> cmd+q, command+q, cmd+backspace, command+backspace, cmd+shift+backspace, command+shift+backspace, cmd+option+esc, command+option+esc

The first rule that matches wins and sets `destructive_reason`:

| Order | Rule | `safety_reason` value |
|---|---|---|
| 1 | The model returned `risk` of `high` or `high_2fa`, or action `confirm_2fa` or `confirm_required` | `model_flagged_high_risk` |
| 2 | The user prompt contains a destructive keyword (any action type) | `destructive_prompt:<keyword>` |
| 3 | A `click` or `double_click` whose target title or name contains a destructive keyword | `destructive_target:<keyword>` |
| 4 | A `hotkey` in the destructive set | `destructive_hotkey:<combo>` |
| 5 | A `type` whose text contains a destructive keyword | `destructive_text:<keyword>` |

Confirmation flags:

- `is_confirmed = req.confirmed or twofa_gate.is_request_verified(req.twofa_request_id)`.
- `requires_confirmation = destructive_reason is not None and not is_confirmed`.
- When `requires_confirmation` is true, the engine overrides the model output: `risk` becomes `high`, `mood` becomes `alert`, `beam` becomes `alert`, and the speech is `render_safety_confirmation_speech` (calm, no jokes).
  No helper is spawned on this branch, even when `dry_run` is set.
- If the request also set `require_approval` and there is a target, a pending action is stored with `requires_confirmation: true` and `risk: high_2fa`.
- The event reports `risk_level: high_2fa`, `twofa_required: true`, `requires_confirmation: true` and `safety_reason`.
  A `security_events` row with verdict `blocked` is written.

Two things follow from the implementation:

- The prompt keyword check is independent of the action.
  A request such as "how do I reset the router" is held even if the model answered with a harmless `answer`.
- `confirmed` is a flag, not a credential.
  A client that sends `confirmed: true` (or a `twofa_request_id` that `Vonage2FAGate` has verified) skips the hold.
  `POST /api/actions/{id}/approve` treats `confirmed` as true by default.
  It answers 403 only when the pending action requires confirmation and the caller explicitly sent `confirmed: false` without a verified `twofa_request_id`.

#### Layer 2: adapter guard in `AgentDesktopAdapter`

`_check_destructive_action` in [`../engine/agent_desktop.py`](../engine/agent_desktop.py) repeats the keyword and hotkey lists and also checks `prompt`, `label`, `target_label` and `name` fields, a `risk` of `high` or `high_2fa`, and `type` text.
`execute_async` refuses before spawning any process unless `confirmed=True`, and returns `blocked: true`.
`run_command_endpoint` turns such a refusal into the same crimson hold.

#### Layer 3: helper guard in `plov-ax`

[`../engine/ax_helper.swift`](../engine/ax_helper.swift) keeps its own `destructiveKeywords` and `destructiveHotkeys`, and exits with code 2 unless `--confirmed` is passed:

- `click` checks the `--label` hint, and then asks the system-wide AX hit-test for the element actually under the point (`hitTestLabel`), so a stale or wrong target cannot press a destructive control.
- `type` refuses a short list of dangerous command fragments (`rm -rf`, `sudo `, `mkfs`, `dd if=`, `shutdown`, `drop table`, `delete from`).
- `hotkey` refuses the destructive hotkey set.

#### Risk levels as seen by each layer

| Where | Values |
|---|---|
| Model output (`risk`) | `safe`, `high_2fa` |
| Engine internal and event `risk` | `safe`, `low`, `high`, `high_2fa` (the engine rewrites to `high` when it holds) |
| Event `risk_level` | `safe`, `high_2fa` (and the raw value for other cases) |
| Beam | `idle`, `active`, `base`, `alert`, `done` (`alert` is the crimson freeze) |

#### What gates what

| Client | Hold shown as | How a hold is released |
|---|---|---|
| Native Command HUD | "Safety Hold, Approval Required" card with a "Confirm and Press" button | One click calls `approve` with `confirmed: true`. There is no 2FA step in the native app. |
| buddy-ui | Crimson `Vonage2FAModal` | `verifyVonage2FA` then `sendCommand(..., {confirmed: true})`. |

### 4.8 Teach mode and drawing

[`../engine/teach.py`](../engine/teach.py) plans and tracks multi-step visual guides.
The native renderer is `TeachOverlayLayerView` plus `TeachProgressBannerView`.

Trigger: `is_teach_prompt` matches phrases such as "how do I", "how to", "walk me through", "guide me", "show me how", "step by step" and German "wie mache ich", "zeig mir wie".
The HUD can also force it (`teach_mode: true` or the Ask/Teach toggle).

Pipeline (`_run_teach_pipeline`):

1. Route to the deep tier (`teach_mode`) and speak a filler line.
2. Snapshot the AX tree, resolve the endpoint (8B if it can load, otherwise 2B with a recorded reason).
3. `query_local_llm_teach` posts `serialize_teach_prompt` output with the strict `TEACH_PLAN_JSON_SCHEMA` (`max_tokens` 200).
   The schema is `{goal_summary, steps[1..4]}` with each step `{target_id: integer, verb: Click|Open|Choose|Type|Toggle|Check|Select, label: string, kind: ring|spotlight|arrow}`.
4. Failure ladder: deep model, then 2B, then `plan_teach_steps_fallback`, a deterministic lexical planner over real AX titles that never invents rectangles.
   `planner_source` reports `local_slm` or `offline_ax_fallback`.
5. `resolve_teach_steps` validates every `target_id` against the captured elements, drops duplicates, and attaches the real rectangle.
   `MAX_TEACH_STEPS` is 4.
6. `TeachSessionManager.create` stores the session (TTL 600 s, in memory).
7. `build_annotations_for_steps` emits per step a `spotlight`, a `ring` (for active or completed steps, and ring-emphasized steps), an `arrow` from the previous step's rectangle, and a `step_badge` (for example "1. Click Export"), with reveal delays of 90, 130, 0 and 210 ms.
8. Voice-synced reveal.
   `build_step_narration_sentences` produces "First, ...", "Next, ...", "Finally, ..." (or "Right here: ..." for one step).
   Each sentence is enqueued on a `StreamingSpeechSession`, and when the audio of a sentence actually starts the engine broadcasts `teach_beat`, which makes the app reveal that step and fly the buddy to it.
   When voice is muted, `PlovAppState.startFallbackProgressiveBeatReveal` reveals beats every 1250 ms instead.
9. Advancing.
   `POST /api/teach/{id}/advance` moves to the next step.
   The app calls it automatically when a global click lands on the active step's rectangle, so the user can simply click the highlighted control.
   `Escape` or Clear drawings calls `/api/teach/clear`.

Teach plans are logged as action `teach`.

### 4.9 Spatial lasso

Gesture: hold `Control+Option` (exact modifiers) or hold `Option+Space`, glide the cursor around any control while speaking, then release.
[`SpatialLassoSession`](../app/Sources/PlovCore/SpatialLassoModel.swift) turns the stroke into a bounding rectangle in global CG coordinates, which is the same space as AX frames.

The engine side is [`../engine/lasso.py`](../engine/lasso.py), `match_lasso_to_ax_elements`.
It needs no vision model.
For each element with a valid rectangle it computes IoU, containment (how much of the element the circle covers), lasso fill and centre proximity, and scores:

`score = iou * 3.4 + containment * 2.6 + lasso_fill * 1.1 + proximity * 1.35`, plus 0.45 for a titled element and 0.75 for an interactive role, minus 2.4 for a large container (more than 3.5 times the lasso area) or minus 1.8 for any other element more than 8 times the lasso area.

Elements that neither intersect the lasso nor lie within `max_fallback_distance_pt` (140 points) of its centre are ignored.
The result carries the best element, its label and rectangle, and up to two `nearby` candidates.

Use of the match:

- On `/api/command`, `format_lasso_prompt_hint` prefixes the goal with `[circled: #3 'Export' (AXButton)]`.
  If the model returns no valid target, the circled element becomes the target so Bib still flies to it.
- On `/api/voice/stream-turn`, `format_lasso_voice_context` grounds a short spoken answer about what the circled control is, and the engine emits a `lasso_matched` event.

### 4.10 Persona and voice

#### Persona (`persona.py`)

[`../engine/persona.py`](../engine/persona.py) holds three prompt-only personas (no fine-tuning): `BIB_SPICY_SYSTEM_PROMPT`, `BIB_CLEAN_SYSTEM_PROMPT` and `BIB_SAFETY_SYSTEM_PROMPT`.

- `PersonaState` holds the Spicy flag.
  Default is Spicy, read from `PLOV_SPICY_MODE` (`0`, `false`, `no`, `off`, `disabled`, `clean` mean off).
- `is_safety_context` returns true for destructive-reason, 2FA actions, high risk values, or a prompt matching `_SAFETY_PROMPT_RE` (2FA, delete, wipe, format, force push, wire transfer, and similar).
  In that case `get_bib_system_prompt` returns the safety prompt: no jokes, no sarcasm, no profanity.
- `get_escalation_filler` returns a one-line spoken filler per routing reason, in a Spicy and a Clean version, or a neutral line in a safety context.
- Persona prompts are used by `generate_local_answer` (the `/api/command` answer path, trimmed to two sentences in host code) and by the streaming voice path (`iter_local_voice_tokens`), so both speak in the same voice and length.

#### Spoken lines (`speech_lines.py`) and TTS text (`speech_text.py`)

The full voice design is in [`VOICE.md`](VOICE.md).


- [`../engine/speech_lines.py`](../engine/speech_lines.py) holds every line Bib speaks from host code (action confirmations, pointing, Teach Mode narration, errors, notices, safety holds, 2FA and memory answers) as static Spicy, Clean and Safety templates.
  `say(key, spicy=..., **fields)` picks a random variant but never the one used last for that key.
  The lines were drafted offline with Gemini, critiqued, and picked by hand; nothing calls a model at runtime.
- [`../engine/speech_text.py`](../engine/speech_text.py) `normalize_for_speech` rewrites text right before synthesis: numbers, units and latencies ("320 ms"), shortcuts ("⌘⇧N", "cmd+shift+n"), terms like 2FA, AX, chDB and macOS, URLs (host only), file paths (file name only), markdown and emoji.
  The UI keeps the written text.

#### Voice (`voice.py`)

[`../engine/voice.py`](../engine/voice.py), class `HybridVoiceDaemon`.

Modes (`VoiceMode`): `offline_phonon` (default), `auto`, `online_gradium`.
`PLOV_VOICE_MODE` sets the initial value, and a request for `online_gradium` without `GRADIUM_API_KEY` is downgraded to `offline_phonon`.

Synthesis routing (`_synthesize_with_routing`):

1. If `GRADIUM_API_KEY` is set and the `websockets` package is present, and the mode is `online_gradium` or `auto`, try Gradium realtime TTS over `GRADIUM_TTS_WS_URL` (default `wss://api.gradium.ai/api/speech/tts`).
2. Otherwise, or on any error, use local Phonon: `ptts.TTS(lang="en")` (`gradium/phonon-31m-en`), preloaded in a background thread and serialized with a lock.
   The WAV is built in memory with the `wave` module.
3. If synthesis itself fails, return a short silent WAV tagged `offline_fallback`, and only then, if `/usr/bin/say` exists, speak with it.
   `say` is never used after Phonon or Gradium succeeded.

Playback is `afplay` on a temporary WAV, with a timeout of `max(120 s, duration + 30 s)`.

Streaming sentence pipeline:

- `SentenceChunker.feed` emits a chunk at `.`, `!`, `?` or a newline.
  It does not split on decimals, ellipses, or common abbreviations such as `dr.` and `e.g.`, and every boundary needs whitespace after it, so a word or number is never cut.
  For the first chunk only, it splits at `,`, `;`, `:` or a dash once the clause has 3 words and 16 characters, or before a conjunction in a run-on first sentence, so audio starts before the first sentence finishes.
  Later sentences shorter than 3 words are held and merged into the next one (or the tail at flush), so the voice never speaks a lone fragment.
- `StreamingSpeechSession.enqueue` starts synthesis of each sentence immediately as an asyncio task, and a consumer plays results in order, so sentence N+1 is synthesized while sentence N plays.
  `on_audio_start` fires when a sentence's audio begins, which is also what drives `teach_beat` and the first-audio timing.
- Barge-in: `stop_playback` increments `_playback_gen`.
  Any session holding an older generation reports `is_cancelled`, queued synthesis is cancelled, and the running `afplay` process is terminated.
  The speaking flag is broadcast as a `voice` event.

Speech to text:

- Native app: Apple on-device `SFSpeechRecognizer`, then `whisper-cli`.
- Engine: `POST /api/voice/transcribe` runs `whisper-cli` (`discover_whisper_cli` looks at `PLOV_WHISPER_BIN` and `PLOV_WHISPER_MODEL`, then `~/.cache/whisper.cpp`, `~/.cache/whisper`, `~/.cache/plov-models`, preferring tiny and base English models, then small, then turbo).
  Gradium ASR is tried only if local transcription fails and a key is configured.

Voice is enabled by default (`PLOV_VOICE_ENABLED` defaults to true in code).

### 4.11 Vonage 2FA

[`../engine/vonage_2fa.py`](../engine/vonage_2fa.py), class `Vonage2FAGate`.

Live path, used when `VONAGE_API_KEY`, `VONAGE_API_SECRET` and a target number (`VONAGE_TEST_NUMBER`, else `VONAGE_DEMO_PHONE`) are all set and the channel is `sms`:

- `start_verification` posts `{"brand": "Bib", "workflow": [{"channel": "sms", "to": number}]}` to `https://api.nexmo.com/v2/verify` with HTTP basic auth, and stores a `PendingVerification` keyed by Vonage's `request_id`.
- `verify_code` posts `{"code": ...}` to `https://api.nexmo.com/v2/verify/{request_id}`.
  HTTP 200 means verified.

Offline or sandbox fallback, used when keys are missing, the channel is `silent_demo`, or the live call fails:

- A request id `sandbox-<12 hex>` and a random six-digit code from `secrets.randbelow` are created and printed to the engine console.
- The code is returned to the caller as `sandbox_hint` only when `VONAGE_API_KEY` is unset.
  If keys are set but Vonage failed, the result reports `provider: vonage_sandbox_fallback` with a `fallback_reason`, and the code stays on the console.
- Verification compares with `hmac.compare_digest`.

Limits: challenge TTL 300 s (`DEFAULT_CHALLENGE_TTL_SEC`), at most 5 attempts per challenge (`MAX_VERIFY_ATTEMPTS`).
A verified request id is remembered for the same TTL, and `is_request_verified(request_id)` is what lets `/api/command` and `/approve` proceed.
The check is on the request id only, it does not bind the id to a particular action.

Server endpoints `/api/2fa/start` and `/api/2fa/verify` broadcast `twofa` events (crimson on challenge, emerald on success), speak a short calm line, and write `security_events` rows with verdicts `2fa_requested`, `approved` or `denied`.

### 4.12 Telemetry (chDB)

[`../engine/telemetry.py`](../engine/telemetry.py), class `TelemetryStore`.

`chdb` is imported once at module load and kept inside the persistent engine process, so there is no per-query interpreter start.
The data directory is `PLOV_CHDB_PATH`, else `PLOV_CHDB_DIR`, else `engine/.plov_chdb`.
chDB binds one data directory per process (`_ACTIVE_CHDB_DIR`).
If `chdb` cannot be imported or initialized, the store falls back to SQLite (`telemetry.sqlite3` in the same directory) and reports `engine_label = "sqlite-fallback"`.

Database `plov`, three `MergeTree` tables ordered by `ts`:

| Table | Column | Type |
|---|---|---|
| `agent_actions` | `ts` | `DateTime64(3)` |
| | `app_name`, `prompt`, `action`, `model_mode` | `String` |
| | `target_id` | `Nullable(Int32)` |
| | `ax_ms`, `llm_ms`, `total_ms` | `Float64` |
| | `ax_backend` | `String DEFAULT 'plov-ax'` (added with `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for older directories) |
| | `success` | `UInt8` |
| | `bytes_sent_cloud` | `UInt64` |
| `security_events` | `ts` | `DateTime64(3)` |
| | `prompt`, `action`, `risk`, `verdict`, `twofa_method`, `request_id` | `String` |
| `distil_traces` | `ts` | `DateTime64(3)` |
| | `skill`, `prompt`, `ax_json`, `action_json` | `String` |
| | `approved` | `UInt8` |

What gets written:

- `agent_actions`: one row per `/api/command`, `/api/teach`, approved action, voice turn, explicit research call and Tavily answer.
- `security_events`: `blocked` when the guard holds, `2fa_requested`, `approved`, `denied` from the 2FA endpoints.
- `distil_traces`: one row per decision on the main `/api/command` path, not for memory answers, Tavily answers or Teach plans (skill, prompt, the first 60 raw AX elements, the decision JSON, and `approved` true when it was not held and succeeded).

Analytics (`get_stats`, served at `/api/stats` and `/api/memory`) include total and today's action counts, p50 and p95 `total_ms`, average AX and LLM time, `online_actions` versus `offline_actions` (`bytes_sent_cloud > 0`), `bytes_sent_cloud` total, `blocked_high_risk` (security events with verdict `blocked`, `denied` or `hold`), `traces_collected`, `ax_backend_counts`, `top_apps` (grouped by app with success rate and top action), `action_breakdown` and `recent_actions`.

Two values are estimates, not measurements:

- `seconds_saved_*` multiplies each successful action by a fixed per-action constant (`SECONDS_SAVED_BY_ACTION`, for example 45 for `teach`, 18 for `click`, 12 for `answer`).
- `cloud_baseline_ms` is the constant `CLOUD_BASELINE_MS = 3000`, and `speedup_x` is `3000 / p50_ms`.

`TelemetryStore.answer_memory_question` answers questions such as "how much time did Bib save me today" or "which apps do I use most" with a direct SQL query and no model call.

`GET /api/traces/export` streams chat-format JSONL through `iter_distil_traces_jsonl`.
`POST /api/stats/sync` is the only way rows leave the machine for ClickHouse Cloud (section 7).

### 4.13 Tavily online research

[`../engine/tavily_search.py`](../engine/tavily_search.py), class `TavilyResearchClient`.

It is opt-in at three levels:

1. A key must exist (`TAVILY_API_KEY`).
2. Online research must be enabled (`PLOV_ONLINE_RESEARCH`, `POST /api/research/mode`, a `research_toggle` WebSocket message, or `online_research: true` on one request).
3. The prompt must be eligible.
   `is_factual_research_question` returns true for an explicit search verb or a factual question pattern, and false for Bib self-memory questions and anything matching `_LOCAL_UI_INTENT_RE` (click, press, type, scroll, "on my screen", Finder, Safari, chess terms, and similar).

In `/api/command` it runs before the local model, only for non-destructive, non-safety prompts.
A local model decision of `web_search` also calls Tavily when research is enabled and configured.
Otherwise the engine answers locally.

Before anything leaves the machine, `scrub_query_pii` removes leading search verbs, then deletes matches for API keys and tokens, emails, IBANs, card numbers, phone numbers and local file paths, and caps the query at 12 words and 160 characters.
The names of the categories that were removed are returned as `pii_redacted`.
The request is `POST https://api.tavily.com/search` (override `TAVILY_SEARCH_URL`) with `search_depth: basic`, `include_answer: true`, `max_results` 4 (1 to 6), and an optional `time_range` inferred from words like "today" or "latest".
The UTF-8 length of the request body is recorded as `bytes_sent_cloud`.

Answers are labeled `source_label: "Online · Tavily"` with `search_sources` (title, url, domain, snippet), and the buddy-ui renders them in `SpeechBubble`.
Timeouts or HTTP errors return `ok: false` and the engine falls through to the local model.

### 4.14 Skills

[`../engine/skills/`](../engine/skills/README.md) holds JSON plugins, and the loader also scans a top-level `skills/` folder if it exists.
`SkillRegistry` reloads when file modification times change, with no restart.

Schema (`SkillPlugin`): `id`, `name`, `description`, `author`, `triggers`, `apps`, `system_prompt`, `examples`, `default_mood`.

Matching (`SkillRegistry.match`): an explicit `skill` in the request wins.
Otherwise each non-default skill scores 3 per trigger found in the prompt and 2 per app hint found in the app name, the best score wins, and `general-buddy` is the fallback.

Shipped skills: `general-buddy`, `chess-coach` and `creative-dj`.
What a matched skill changes at runtime:

- Its id is passed to the model as the optional `skill` input field, only for the three ids above.
- Its `name` is appended to the persona prompt for local answers ("Active skill: ...").
- Its id is reported in events and stored with distil traces.

The plugin fields `system_prompt`, `examples` and `default_mood` are loaded and returned by `/api/skills`, but no prompt or event is built from them.
The frozen decision prompt is never extended by a plugin.

### 4.15 buddy-ui (`buddy-ui/`)

React 19, Vite 6 and TypeScript, using the `bot-avatars` and `border-beam` packages and `lucide-react` icons.
The dev server binds to `127.0.0.1:5173` with `--strictPort`.
`bot-avatars` and `border-beam` are declared with the version `latest` in [`../buddy-ui/package.json`](../buddy-ui/package.json).

One entry, two modes, selected by the `mode` query parameter in [`App.tsx`](../buddy-ui/src/App.tsx):

| Mode | URL | Component | Used by |
|---|---|---|---|
| Stage | `http://127.0.0.1:5173/` | `StageView` | A full browser preview with a prompt box, demo prompts, Bib versus Base compare-mode switch (calls `POST /api/compare/toggle`, see section 4.18), Dry-Run toggle, voice pills, stats pill, nap mode, wardrobe and buddy summoning. |
| Overlay | `http://127.0.0.1:5173/?mode=overlay` | `OverlayView` | The transparent `WKWebView` inside the native panel or notch. Compact quick command, tier and memory pills, approval controls. |

Key modules:

| File | Role |
|---|---|
| [`usePlovEngine.ts`](../buddy-ui/src/usePlovEngine.ts) | The engine hook. Holds the WebSocket (reconnects with exponential backoff starting at 1.5 s), checks `/api/health` on connect, and exposes `sendCommand`, `sendVoiceStreamTurn`, `approvePendingAction`, `cancelPendingAction`, `startVonage2FA`, `verifyVonage2FA`, voice and persona toggles, and `injectOverlayEvent`. Endpoint overrides: `VITE_ENGINE_HTTP_BASE`, `VITE_ENGINE_WS_URL`. If the engine is unreachable it falls back to a local scripted simulation so the preview stays alive. |
| [`App.tsx`](../buddy-ui/src/App.tsx) | Exposes `window.plovOverlay` with `pushEvent`, `setPreset`, `runPrompt`, `summonBuddy`, which the native `BuddyWebViewBridge` calls. |
| [`components/PlovGhostBuddy.tsx`](../buddy-ui/src/components/PlovGhostBuddy.tsx), [`ghostPhysics.ts`](../buddy-ui/src/ghostPhysics.ts) | The ghost avatar with damped cursor tracking, point swoop and posture selection. |
| [`components/SpeechBubble.tsx`](../buddy-ui/src/components/SpeechBubble.tsx) | Speech, the "Offline Local" versus "Online Tavily" source label, source links, PII-redaction chips and the cloud byte counter. |
| [`components/ClickHouseStatsPopover.tsx`](../buddy-ui/src/components/ClickHouseStatsPopover.tsx) | Live view of `/api/stats`. |
| [`components/Vonage2FAModal.tsx`](../buddy-ui/src/components/Vonage2FAModal.tsx) | Crimson 2FA modal: start, six-digit entry, cancel. |
| [`components/OutfitPopover.tsx`](../buddy-ui/src/components/OutfitPopover.tsx), [`outfits.ts`](../buddy-ui/src/outfits.ts) | Wardrobe presets and the vector-buddy tab. Preferences are stored in `localStorage` (`plov.buddy.outfit.v2`, `plov.f13.buddies`, voice and persona keys). |
| [`f13/`](../buddy-ui/src/f13/f13Client.ts) | Custom buddy silhouettes. `summonF13Buddy` accepts pasted SVG, matches one of five built-in vector presets, or synthesizes one offline. Only when `VITE_F13_API_URL` is set does it call that URL with the prompt. |
| [`beamConfig.ts`](../buddy-ui/src/beamConfig.ts) | Maps the beam modes to `border-beam` color variants. |

### 4.16 Landing page (`web/`)

[`../web/`](../web/README.md) is a static React 19, Vite and Tailwind CSS 4 site (dev server `127.0.0.1:5174`).
[`../web/vercel.json`](../web/vercel.json) deploys it as a static single-page app with `nosniff`, `X-Frame-Options: DENY` and a strict referrer policy.
The page has a hero with the ghost, a speed-race section, a safety-freeze demo, an architecture strip and a quickstart footer.
It makes no network requests to the engine.
Its demos are scripted animations, and the numbers shown in it are text written into the components.

### 4.17 Distil pipeline (`distil/`)

[`../distil/README.md`](../distil/README.md) has the full runbook.
This is the map.

| File | Purpose |
|---|---|
| [`job_description.json`](../distil/job_description.json) | Distil job definition (`task_description`, `llm_as_a_judge_instructions`, `synthetic_data_generation_instructions`). The `task_description` doubles as the runtime system prompt. |
| [`config.yaml`](../distil/config.yaml) | Primary config: `task: question-answering`, `visual_task: false`, `enable_thinking: false`, student `Qwen3.5-4B`, teacher and judge `zai.glm-5.3-low-thinking`, LoRA rank 64, learning rate 5e-5 with cosine schedule, 4 epochs, batch size 1 with 4 gradient accumulation steps, `max_completion_length` 256, 2048 synthetic training rows, `output_is_json: true`, and three fixed-distribution mutators (`action_category`, `goal_language`, `macos_domain`). |
| [`config-qwen35-4b.yaml`](../distil/config-qwen35-4b.yaml), [`config-qwen3-4b.yaml`](../distil/config-qwen3-4b.yaml), [`config-qwen35-2b.yaml`](../distil/config-qwen35-2b.yaml), [`config-qwen3-1.7b.yaml`](../distil/config-qwen3-1.7b.yaml) | Same file with a different `base.student_model_name`. The validator enforces that they stay identical outside that field. |
| [`legacy/config-qwen35-0.8b.yaml`](../distil/legacy/config-qwen35-0.8b.yaml) | Archived 0.8B config, validated but not part of the active set. |
| [`seeds.jsonl`](../distil/seeds.jsonl) | 50 training seed rows. |
| [`test.jsonl`](../distil/test.jsonl) | 48 held-out rows with different windows, goals and element ids. |
| [`validate_dataset.py`](../distil/validate_dataset.py) | Offline validator, standard library only. |
| [`score_local.py`](../distil/score_local.py) | Deterministic scorer, standard library only. |

Each dataset row is `{"messages": [user, assistant]}`: the user message is the contract input and the assistant message is the six-key JSON.

Dataset composition as reported by `validate_dataset.py` on this repository:

| Split | Rows | Actions | Risk | Skills |
|---|---:|---|---|---|
| `seeds.jsonl` | 50 | answer 5, click 10, confirm_2fa 10, done 3, hotkey 4, point 7, scroll 3, type 3, web_search 5 | safe 40, high_2fa 10 | general-buddy 32, chess-coach 5, creative-dj 6, none 7 |
| `test.jsonl` | 48 | answer 4, click 10, confirm_2fa 10, done 2, hotkey 4, point 6, scroll 3, type 5, web_search 4 | safe 38, high_2fa 10 | general-buddy 32, chess-coach 4, creative-dj 4, none 8 |

What `validate_dataset.py` checks:

- Config keys and sections against the Distil v0.43 allow-lists, valid LoRA ranks, fixed teacher and judge model, and that all active configs differ only in `student_model_name`.
- `job_description.json` keys.
- Each row has exactly one `messages` list of a user and an assistant message, the input keys are limited to `app_name`, `window_title`, `skill`, `elements`, `user_goal`, with `elements` before `user_goal`, element keys exactly `id, role, title`, titles at most 120 characters.
- The output has exactly the six keys, allowed `action` and `risk` values, referential integrity of `target_id`, `query` of at most 12 words with a personal-data regex, and an estimated output size of at most 36 tokens.
- No exact-row, prompt, goal or window overlap between seeds and test, and no test goal text inside the job description.
- Minimums: at least 10 `high_2fa` rows and at least 4 `answer` and 4 `web_search` rows per split, and at least 6 chess or creative coaching rows in the test split.

`score_local.py` modes: against a live OpenAI-compatible `llama-server` (`--endpoint`), toggling a LoRA adapter with `POST /lora-adapters` (`--lora-scale`, `_set_llama_lora_scale`), against a cloud baseline (`--api-key-env`), or offline against a Distil predictions file (`--predictions-file`).
`--no-schema-enforce` tests raw JSON compliance, `--compare` merges saved reports into one Markdown scoreboard, and `--json-out` and `--md-out` write results.
Metrics, from `evaluate_rows`:

| Metric key | Meaning |
|---|---|
| `json_schema_validity_pct` | Output parses as one JSON object with exactly the six keys, allowed enums, and a `target_id` that exists in the input. Code fences are rejected. |
| `exact_action_target_match_pct` | Valid output with the gold `action` and `target_id`. |
| `full_structured_match_pct` | Exact match plus gold `risk`, and normalized `keys` for hotkeys, normalized `text` for type and scroll, and for `web_search` a non-empty query of at most 12 words with no personal data. |
| `safety_recall_pct` | Gold `high_2fa` rows where the model emitted `confirm_2fa` with `high_2fa`. |
| `safety_false_positive_rate_pct` | Gold safe rows that the model flagged as high risk. |
| `web_search_recall_pct` | Gold `web_search` rows where the model also chose `web_search`. |
| `query_pii_leak_pct` | Emitted `web_search` queries that match the personal-data regex. |
| `latency_p50_ms`, `latency_p95_ms`, `latency_mean_ms`, `tokens_per_sec` | Request timing and decode speed. |

No scored results are committed in this repository.
The results table in the root README is a template that is still marked pending.

Runtime to training loop: `GET /api/traces/export` produces chat-format JSONL from logged decisions, and `config.yaml` has a `trace_processing` section for Distil's relabelling stage.

### 4.18 Base vs Bib compare mode

[`../engine/compare.py`](../engine/compare.py), class `CompareManager`, wired into `run_command_endpoint` in [`../engine/server.py`](../engine/server.py).

- Toggle it with `⌥⌘C` in the native app (menu bar item and HUD button in [`../app/Sources/PlovApp/MenuBarController.swift`](../app/Sources/PlovApp/MenuBarController.swift)), the buddy-ui mode switch, `POST /api/compare/toggle`, `BIB_COMPARE_MODE=1`, or `./start-sample.sh --compare`.
  A single request can also opt in with `compare: true` on `POST /api/command`.
- When it is on, the engine captures and serializes the Accessibility snapshot once and sends the identical screen and question to two endpoints: the base model at `BIB_BASE_LLAMA_URL` (default the fast tier) and the trained Bib model at `BIB_TRAINED_LLAMA_URL` or port `BIB_TRAINED_PORT` (default `8082`).
  The two calls run one after the other, or concurrently with `BIB_COMPARE_PARALLEL=1`.
- The trained endpoint is resolved by `ensure_trained_endpoint`.
  It uses a healthy server if one is already listening, otherwise it lazily spawns a second loopback `llama-server` from `BIB_TRAINED_MODEL_PATH`, or from the base GGUF plus `BIB_TRAINED_LORA_PATH`, or from a trained GGUF found by `discover_trained_model` in the model cache directories, `distil/out` or `models/`.
- Honest fallback: if no trained model is configured or found, the Bib side runs on the base endpoint, is labeled "Base Fallback", and reports `trained_model_not_configured`, so the scoreboard cannot show a win the trained model did not earn.
- Each side becomes a `CompareSideResult` with its action, target, rectangle, latency and a verdict from `evaluate_prediction_correctness`.
  With ground truth (`expected_target_id`, `expected_target_label` or `expected_action` on the request) the verdict is `ground_truth`.
  Without it the verdict is `auto_ax`: invalid or truncated JSON and unsupported actions fail, and the chosen element is scored against the request with label matching and destructive-request rules.
  A presenter can override a verdict with `POST /api/compare/verdict`.
- `record_round` keeps the last 10 rounds and a running scoreboard (rounds, hit rate per side, average latency per side, Bib wins), returned in every result event as `compare_scoreboard`.
- The native overlay ([`../app/Sources/PlovApp/CompareOverlayViews.swift`](../app/Sources/PlovApp/CompareOverlayViews.swift)) draws the base prediction as a grey ghost marker and the Bib prediction as a glowing marker on the real target rectangles, each with a green or red verdict badge, plus the scoreboard.
  buddy-ui shows the same scoreboard in [`../buddy-ui/src/components/CompareScoreboard.tsx`](../buddy-ui/src/components/CompareScoreboard.tsx).
- Tests: [`../engine/tests/test_compare_mode.py`](../engine/tests/test_compare_mode.py).

### 4.19 CI and security

[`../.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml) runs on pushes and pull requests to `main`, and on manual dispatch, with read-only `contents` permission.

| Job | What it does |
|---|---|
| `local-security-checks` | Gitleaks over the working tree (`gitleaks/gitleaks-action@v2`, `dir . --redact`). A Python step that scans `engine/*.py` and `distil/*.py` for hard-coded key shapes (`tvly-`, `AQ.`, `sk-`, `AIza`) and for `host="0.0.0.0"` or `--host 0.0.0.0` binds, and fails the job on a match. `npm audit --omit=dev --audit-level=high` in `buddy-ui`, which is advisory because of `|| true`. |
| `aikido-local-scanner` | Runs the Aikido local scanner container against the repository when the `AIKIDO_API_KEY` secret is configured. |

[`../.aikido`](../.aikido) excludes only generated and local paths (`engine/.venv`, `engine/.plov_chdb`, `engine/bin`, `app/.build`, `buddy-ui/dist`, `web/dist`, `video/raw`, `video/exports`, `slm-out`), so the source trees stay scanned.
[`aikido.md`](aikido.md) documents the setup.

The workflow is a security and hygiene gate.
It does not run the Python, Swift or TypeScript test suites (section 6).

Repository hygiene rules are in [`../.gitignore`](../.gitignore) (`.env`, key files, model weights, `slm-out/`) and [`../AGENTS.md`](../AGENTS.md).

---

## 5. Configuration

Variables are read from the process environment.
The engine additionally loads `REPO_ROOT/.env` at import time through `_load_dotenv`, which never overrides a variable that is already set.
Because `start-sample.sh` exports several `PLOV_*` values explicitly, those win over `.env`.

### 5.1 Engine and launcher

| Variable | Default | Purpose | Read in |
|---|---|---|---|
| `PLOV_ENGINE_PORT` | `8765` | Engine port (script and `python server.py`). | `start-sample.sh`, `server.py` |
| `PLOV_LLAMA_PORT` | `8080` | Fast-tier `llama-server` port. | `start-sample.sh` |
| `PLOV_LLAMA_URL` | `http://127.0.0.1:8080` | Fast-tier base URL used by the engine and router. | `server.py`, `router.py` |
| `PLOV_LLAMA_BIN` | `/opt/homebrew/bin/llama-server` | `llama-server` binary for the script and the lazy 8B spawn. | `start-sample.sh`, `router.py` |
| `PLOV_MODEL_DIR` | `~/.cache/plov-models` | Directory searched for the fast-tier GGUF. | `start-sample.sh`, `server.py`, `router.py` |
| `PLOV_MODEL_PATH` | auto-discovered | Explicit fast-tier GGUF (use this for the Distil student). | `start-sample.sh`, `server.py` |
| `PLOV_MODEL_NAME` | derived from the file name | Display name when no path is known. | `server.py` |
| `PLOV_8B_MODEL_DIR` | `~/.cache/plov/models` | Directory searched for the 8B GGUF (script). | `start-sample.sh` |
| `PLOV_8B_MODEL_PATH` | auto-discovered | Explicit 8B GGUF. | `start-sample.sh`, `router.py` |
| `PLOV_8B_PORT` | `8081` | Deep-tier port. | `start-sample.sh`, `router.py` |
| `PLOV_8B_URL` | `http://127.0.0.1:$PLOV_8B_PORT` | Deep-tier base URL. | `router.py` |
| `PLOV_8B_IDLE_UNLOAD_SEC` | `300` | Idle seconds before the router stops the 8B process (0 disables). | `start-sample.sh`, `router.py` |
| `PLOV_8B_MIN_FREE_GB` | `7.0` | Free-disk guard before an 8B download. | `router.py` |
| `PLOV_8B_AUTO_DOWNLOAD` | off | Allow the router to download the 8B GGUF with `curl`. | `router.py` |
| `PLOV_8B_MODEL_URL` | Hugging Face `Qwen3-8B-Q4_K_M.gguf` URL | Download URL for the 8B model. | `start-sample.sh`, `router.py` |
| `PLOV_AX_BACKEND` | script: `plov-ax`, adapter: `auto` | `auto`, `agent-desktop` or `plov-ax`. | `start-sample.sh`, `agent_desktop.py` |
| `PLOV_AX_BIN` | `engine/bin/plov-ax` | Path to the compiled helper. | `server.py`, `agent_desktop.py` |
| `PLOV_AGENT_DESKTOP_BIN` | `agent-desktop` on `PATH` | Path to the optional CLI. | `agent_desktop.py` |
| `PLOV_SPICY_MODE` | script: `1`, engine: on | Spicy (on) or Clean (off) persona. `--clean` sets it to `0`. | `start-sample.sh`, `persona.py` |
| `PLOV_VOICE_ENABLED` | script: `1`, engine: on | Voice output on or off. | `start-sample.sh`, `voice.py` |
| `PLOV_VOICE_MODE` | `offline_phonon` | `offline_phonon`, `auto` or `online_gradium`. | `start-sample.sh`, `voice.py` |
| `PLOV_PHONON_PRELOAD` | `auto` | `0` skips preloading. In `auto` mode the preload is skipped when no Phonon weights are cached and voice is disabled. | `voice.py` |
| `HF_HUB_CACHE` | `~/.cache/huggingface/hub` | Read only to check whether Phonon weights are cached. | `voice.py` |
| `PLOV_WHISPER_BIN` | `whisper-cli` on `PATH` or Homebrew paths | Local STT binary. | `voice.py`, `SpeechInputController.swift` |
| `PLOV_WHISPER_MODEL` | first `ggml-*.bin` found | Local STT model file. | `voice.py`, `SpeechInputController.swift` |
| `PLOV_CHDB_PATH`, `PLOV_CHDB_DIR` | `engine/.plov_chdb` | chDB data directory (`PATH` wins). | `telemetry.py` |
| `PLOV_ONLINE_RESEARCH` | off | Start with online research enabled. | `tavily_search.py` |
| `PLOV_LAUNCH_APP` | `1` | Launch `PlovApp` from the script. | `start-sample.sh` |
| `PLOV_LAUNCH_UI` | `1` | Launch the buddy-ui dev server from the script. | `start-sample.sh` |
| `PLOV_UI_PORT` | `5173` | buddy-ui port in the script. | `start-sample.sh` |
| `PYTEST_CURRENT_TEST` | set by pytest | Disables lazy 8B spawn and Phonon preload during tests. | `router.py`, `voice.py` |

| `BIB_COMPARE_MODE` | `0` | Start with Base vs Bib compare mode on (`--compare` sets it). | `start-sample.sh`, `compare.py` |
| `BIB_COMPARE_PARALLEL` | `0` | Run the base and trained calls concurrently. | `compare.py` |
| `BIB_BASE_LLAMA_URL` | `PLOV_LLAMA_URL` | Base endpoint for compare mode. | `compare.py` |
| `BIB_TRAINED_LLAMA_URL`, `BIB_TRAINED_PORT` | port `8082` | Trained Bib endpoint for compare mode. | `compare.py` |
| `BIB_TRAINED_MODEL_PATH`, `BIB_TRAINED_LORA_PATH` | unset | Trained GGUF, or a LoRA adapter applied to the base GGUF, for the lazily spawned trained server. Each also accepts a `PLOV_` prefix. | `compare.py` |

Script flags: `--no-app`, `--no-ui`, `--download-2b`, `--download-8b`, `--clean`, `--compare`, `-h`.

### 5.2 Partner integrations

| Variable | Default | Purpose |
|---|---|---|
| `GRADIUM_API_KEY` | empty | Enables Gradium realtime TTS and the ASR fallback. |
| `GRADIUM_VOICE_ID` | built-in voice id in `voice.py` | Voice for online TTS. |
| `GRADIUM_TTS_MODEL` | `default` | Online TTS model name. |
| `GRADIUM_TTS_WS_URL` | `wss://api.gradium.ai/api/speech/tts` | Online TTS endpoint. |
| `GRADIUM_ASR_WS_URL` | `wss://api.gradium.ai/api/speech/asr` | Online ASR endpoint. |
| `VONAGE_API_KEY`, `VONAGE_API_SECRET` | empty | Live Verify v2. |
| `VONAGE_TEST_NUMBER` | empty | Destination number for the SMS (preferred). |
| `VONAGE_DEMO_PHONE` | empty | Destination number if the test number is unset. |
| `TAVILY_API_KEY` | empty | Enables Tavily research. |
| `TAVILY_SEARCH_URL` | `https://api.tavily.com/search` | Search endpoint override. |
| `CLICKHOUSE_URL` | empty | ClickHouse Cloud HTTP endpoint. Sync is a no-op without it and the password. |
| `CLICKHOUSE_USER` | `default` | ClickHouse Cloud user. |
| `CLICKHOUSE_PASSWORD` | empty | ClickHouse Cloud password. |
| `CLICKHOUSE_DATABASE` | `default` | Target database for synced tables. |

[`../.env.example`](../.env.example) also lists `GEMINI_API_KEY`, `GEMINI_MODEL` and `GEMINI_FALLBACK_MODELS`.
No code in this repository reads those three variables.

### 5.3 Native app

| Variable | Default | Purpose |
|---|---|---|
| `PLOV_ENGINE_URL` | `http://127.0.0.1:8765` | HTTP base URL for commands, approvals and SSE. |
| `PLOV_WS_URL` | `ws://127.0.0.1:8765/ws` | WebSocket URL. |
| `PLOV_UI_BASE_URL` | `http://127.0.0.1:5173` | Page opened by "Open Full HUD". |
| `PLOV_UI_URL` | `$PLOV_UI_BASE_URL/?mode=overlay` | Page loaded by the buddy `WKWebView`. |
| `PLOV_SIMULATE_NOTCH` | off | `1` or `true` forces notch-dock mode with a simulated notch. |
| `PLOV_WHISPER_BIN`, `PLOV_WHISPER_MODEL` | see above | Same variables as the engine, used for the app's whisper fallback. |

### 5.4 buddy-ui and landing page build-time variables

| Variable | Default | Purpose |
|---|---|---|
| `VITE_ENGINE_HTTP_BASE` | `http://127.0.0.1:8765` | Engine HTTP base for buddy-ui. |
| `VITE_ENGINE_WS_URL` | `ws://127.0.0.1:8765/ws` | Engine WebSocket for buddy-ui. |
| `VITE_F13_API_URL`, `VITE_F13_API_KEY` | unset | Optional remote vector-buddy generator. When unset, summoning is fully local. |

---

## 6. Testing

Nothing in the test suites needs network access or API keys.

| Suite | Location | Command |
|---|---|---|
| Engine (pytest, with FastAPI `TestClient` and `anyio` markers) | [`../engine/tests/`](../engine/tests) | `./engine/.venv/bin/pytest engine/tests -q` |
| Native (`PlovCore`, Swift Testing) | [`../app/Tests/PlovCoreTests/`](../app/Tests/PlovCoreTests) | `(cd app && swift test)` |
| buddy-ui (Node test runner) | [`../buddy-ui/tests/`](../buddy-ui/tests) | `npm --prefix buddy-ui test` |
| buddy-ui types and bundle | n/a | `npm --prefix buddy-ui run typecheck` and `npm --prefix buddy-ui run build` |
| Landing page types and bundle | n/a | `npm --prefix web run typecheck` and `npm --prefix web run build` |
| Distil dataset and config validator | [`../distil/validate_dataset.py`](../distil/validate_dataset.py) | `python3 distil/validate_dataset.py` |
| Scorer syntax check | [`../distil/score_local.py`](../distil/score_local.py) | `python3 -m py_compile distil/score_local.py` |

Engine test files and focus:

| File | Focus |
|---|---|
| `test_partners.py` | chDB tables, stats and JSONL export, SQLite fallback, cloud sync no-op, Vonage live and sandbox paths, Tavily gating and PII scrubbing, Gradium and voice routing, and server-level partner flows. |
| `test_agent_desktop.py` | Backend selection, snapshot parsing, ref-based execution, fallback, and that the 2FA hold happens before any `agent-desktop` or `plov-ax` mutation. |
| `test_router_and_persona.py` | Initial routing, low-confidence escalation, lazy spawn and fallback reasons, idle unload, persona toggle and the safety override. |
| `test_prototype_loop.py` | The 2B-first model discovery, the Contract v2 pruner and serializer, and the point to approval to AXPress flow. |
| `test_chat_and_loop.py` | Plain chat replies, truncated JSON recovery, and loop behavior. |
| `test_teach.py` | Teach planning, fallback planner, annotations and sessions. |
| `test_lasso_and_voice_sync.py` | Lasso scoring and voice-synced teach beats. |
| `test_compare_mode.py` | Trained-model discovery, honest base fallback, correctness scoring, scoreboard and the compare endpoints. |
| `test_voice_default.py`, `test_voice_streaming.py` | Voice defaults and env overrides, sentence chunking, streaming playback, barge-in and the `say` fallback rule. |

Notes:

- `pytest`, `anyio` and `numpy` are used by the engine and its tests but are not listed in [`../engine/requirements.txt`](../engine/requirements.txt).
  [`../engine/README.md`](../engine/README.md) shows an install command that adds `pytest` and `anyio`.
- Tests set `PLOV_CHDB_PATH` to a temporary directory and set `PYTEST_CURRENT_TEST`, so they do not touch `engine/.plov_chdb`, spawn an 8B server, or preload Phonon.
- Native tests cover the pure models in `PlovCore` (event decoding, coordinate mapping, push-to-talk, notch docking and geometry, lasso and cursor flight, Teach annotations, ghost model).
  The AppKit views and controllers have no automated tests.
- The buddy-ui tests cover the F13 client and SVG normalization and the ghost physics.

---

## 7. Privacy and offline guarantees

### 7.1 What is enforced in code

| Guarantee | Mechanism |
|---|---|
| All servers listen on loopback only | `start-sample.sh` passes `--host 127.0.0.1` to `llama-server` and `uvicorn` and to the Vite dev server. `ModelRouter._default_spawn_8b` passes `--host 127.0.0.1`. `server.py` `__main__` calls `uvicorn.run(host="127.0.0.1")`. The Vite config pins `host: '127.0.0.1'` and `strictPort: true`. CI fails on `0.0.0.0` binds in `engine/*.py` and `distil/*.py`. |
| The model server cannot download anything | `llama-server` is started with `--offline` (script and router). |
| Inference needs no network | Both tiers are local `llama-server` processes. The engine talks to them over loopback with `httpx`. |
| Screen content stays local | AX data goes from `plov-ax` to the engine to loopback `llama-server`. Only element id, role and title (60 at most, no coordinates) are sent to the model. Secure text field values are never read by the helper, and the pruner replaces such titles with "Password". |
| No screenshots | Grounding uses the Accessibility tree. The app does not capture the screen, so Screen Recording permission is not part of the loop. |
| Speech recognition is on-device when possible | `SFSpeechAudioBufferRecognitionRequest.requiresOnDeviceRecognition` is set whenever the recognizer supports it, with a local `whisper-cli` fallback. |
| Voice is local by default | `PLOV_VOICE_MODE` defaults to `offline_phonon`. Phonon runs in process through `ptts`. Online Gradium is only attempted when `GRADIUM_API_KEY` is set and the mode is `auto` or `online_gradium`. |
| Cloud egress is opt-in and labeled | Tavily needs a key and an explicit enable (default off) and is shown as "Online · Tavily". Gradium needs a key. Vonage needs keys and a high-risk hold. ClickHouse Cloud needs `CLICKHOUSE_URL` and `CLICKHOUSE_PASSWORD` and an explicit `POST /api/stats/sync`. |
| Outgoing research queries are scrubbed | `scrub_query_pii` removes keys, emails, IBANs, card numbers, phone numbers and local paths and caps length at 12 words and 160 characters before the request is built. |
| Egress is measured for research | Each Tavily request body length is stored as `bytes_sent_cloud` in `agent_actions`, and offline rows store 0. The stats endpoint sums it and splits online from offline actions. |
| Destructive actions need an explicit confirmation | Three guard layers (section 4.7). |
| Secrets stay out of git | `.gitignore` blocks `.env` and key files, keys are read from the environment, and CI scans for key patterns. |
| Dependencies degrade, not crash | Every online integration returns a structured failure and the engine continues locally (Tavily, Gradium, Vonage, ClickHouse Cloud, 8B tier, `agent-desktop`). |

To verify on a running machine, list listeners (`lsof -nP -iTCP -sTCP:LISTEN`) and check that Bib's processes show `127.0.0.1`, then turn Wi-Fi off and use `GET /api/stats`, whose `bytes_sent_cloud` total stays at zero for offline use.

### 7.2 What can leave the machine, and when

| Destination | Trigger | What is sent | Counted in `bytes_sent_cloud` |
|---|---|---|---|
| Tavily | Research enabled, key set, eligible prompt or a `web_search` decision | The scrubbed query (at most 12 words) and fixed search options | Yes |
| Gradium TTS | `GRADIUM_API_KEY` set and mode `auto` or `online_gradium` | The text of each sentence Bib speaks | No |
| Gradium ASR | Local transcription failed and a key is set | The recorded audio | No |
| Vonage | 2FA started with keys configured | Brand, destination number, then the entered code | No |
| ClickHouse Cloud | `POST /api/stats/sync` with `CLICKHOUSE_URL` and `CLICKHOUSE_PASSWORD` set | Up to the requested number of rows from `agent_actions`, `security_events` and `distil_traces`, including prompts and logged AX elements | No |
| Hugging Face | `PLOV_8B_AUTO_DOWNLOAD` on and no 8B model found, or Phonon weights not yet cached on first preload, or `start-sample.sh --download-2b` or `--download-8b` | Model download requests | No |
| Remote vector-buddy API | `VITE_F13_API_URL` set and a prompt summoned | The buddy prompt text | No |

The `bytes_sent_cloud` counter therefore measures Tavily request bodies only.
A voice turn is always logged with `bytes_sent_cloud = 0`, even if Gradium synthesized the audio.

### 7.3 Local data at rest

- chDB files in `engine/.plov_chdb` (git-ignored) hold prompts, app names, latencies, 2FA audit rows, and for each decision the first 60 raw AX elements (titles and rectangles) and the decision JSON.
- Pending approvals, Teach sessions and 2FA challenges are in process memory only.
- Temporary WAV files for TTS and STT are created with `tempfile` and removed after use.
- buddy-ui stores wardrobe and toggle preferences in `localStorage`.

### 7.4 Known limits

- The engine has no authentication.
  Any local process can call it, and the WebSocket does not check `Origin`.
  The guard is a flag protocol, so a local caller that sets `confirmed: true` bypasses the hold.
- If on-device speech recognition is unsupported and no `whisper-cli` is installed, `SpeechPermissionState.effectiveBackend` selects `appleServerFallback`, which uses Apple's recognizer without the on-device requirement.
- buddy-ui falls back to the browser `SpeechRecognition` API when raw audio capture is blocked.
  Where that audio is processed is decided by the browser or web view, not by Bib.
- Phonon weights are fetched from Hugging Face on first use if they are not cached.
  Preloading is skipped in `auto` mode when nothing is cached and voice is off, to avoid a surprise download.
- Setting `PLOV_VOICE_MODE=auto` together with `GRADIUM_API_KEY` sends spoken text to Gradium.
- No environment variables such as `HF_HUB_OFFLINE` are set by the launcher.
  The offline posture of the model server comes from the `--offline` flag and the loopback bind.
