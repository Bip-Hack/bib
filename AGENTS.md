# Plov - Agent Instructions

<!-- Single source of truth for AI coding agents working in this repository. CLAUDE.md points here. -->

## Project Overview

Plov is a **macOS Desktop-first, 100% offline AI cursor buddy** built for Big Berlin Hack 2026.
It adapts the clean menu bar companion pattern of [HeyClicky](https://github.com/farzaa/clicky) (MIT) and replaces cloud dependencies with a local Apple Silicon pipeline:

- **macOS App (`app/`)**: SwiftPM (`Package.swift`, macOS 14+) menu bar-only (`LSUIElement=true`) SwiftUI + AppKit app. Draggable floating `BuddyPanel` (`NSPanel` + transparent `WKWebView` hosting `buddy-ui/?mode=overlay`) and per-`NSScreen` click-through `OverlayWindow` rendering 60fps `BorderBeam` + `AXFrame` highlights.
- **Buddy UI (`buddy-ui/`)**: React + Vite + TypeScript UI using `bot-avatars` (with live Outfit Studio) and `border-beam` (state-coded Ocean/Amber/Crimson/Emerald), supporting both `:5173` full preview and `?mode=overlay`.
- **Local Engine (`engine/` + `start-sample.sh`)**: Persistent Python 3.12 daemon (`127.0.0.1:8765`) + compiled Swift `ax_helper.swift` (`plov-ax`) hosting local Metal `llama-server` (`:8080`, strict JSON schema), open `skills/*.json` plugin loader, embedded `chDB`, hybrid Gradium Voice, and Vonage Verify v2 2FA gating.
- **Distil Pipeline (`distil/`)**: Distil Labs fine-tuning (`visual_task: false`, `task: question-answering`, `output_is_json: true`), PEFT LoRA -> GGUF / merged GGUF conversion, and reproducible held-out evals comparing Base vs. Distilled models.
- **Web (`web/`)**: Demo showcase page. The 2-minute submission video plan is in `docs/notes/DEMO_VIDEO.md`.

Phase 2 / stretch only: iPhone `MultipeerConnectivity` remote. Keep Desktop rock-solid first.

---

## Core Architecture Contracts

1. **Desktop-First Local Loop**: All core inference runs against `127.0.0.1` (`llama-server` + `engine/`). Wi-Fi OFF must never crash the app; online-only integrations (Gradium Realtime, Vonage Verify, ClickHouse Cloud) must degrade cleanly when offline.
2. **Batched Accessibility Capture**: Always use batched `AXUIElementCopyMultipleAttributeValues` with bounded BFS node budgets (e.g., 150 nodes). Never do unbatched recursive AX DFS across large Chrome/Electron trees.
3. **Strict Compact JSON Actions**: Every local SLM decision call uses `enable_thinking: false` and `--json-schema` / OpenAI-compatible `response_format` JSON schema enforcement (only the lazy 8B planner for Teach Mode and multi-step plans thinks first, with a bounded per-request `thinking_budget_tokens`). Keep MVP schemas tight (5–6 fields, ~45 tokens -> ~400 ms full valid JSON) and parse with standard `JSONDecoder` - avoid fragile partial-JSON SSE hacks.
4. **Dual-Mode Base-vs-Distil Client**: `PlovSLMClient` must support **both** `llama-server` `POST /lora-adapters` (`scale: 0.0` vs `1.0`) AND a 2-port fallback (`:8080` Base / `:8081` Distil) in case `Qwen3.5-0.8B` requires a merged GGUF.
5. **Border Beam Restraint (`libraries.dev/beam`)**: Smoke-compile `BorderBeamKit` in Xcode / signed `xcodebuild` early and keep a 25-line `TimelineView + AngularGradient` fallback ready. Cap at **max 2 simultaneous beams** (active window + target `AXFrame`, zero idle full-5K shader) so Metal GPU stays clear for `llama-server`.
6. **Persistent `chDB` Process**: Never spawn a fresh Python subprocess per `chDB` query (`import chdb` takes ~5s). Keep `chDB` (and persistent `stockfish 19` UCI + `python-chess`) inside the single `engine/` Python 3.12 daemon so queries execute in ~2-5 ms.
7. **Hybrid Gradium Voice**: Use Gradium Realtime Voice API when online (satisfies partner challenge requirement) and fall back seamlessly to local Gradium Phonon (`ptts`, `gradium/phonon-31m-en`, Apache 2.0) when offline.
8. **Parallel Distil Student Safety Net**: Always train a standard dense `Qwen3-0.6B` or `Qwen3-1.7B` alongside `Qwen3.5-0.8B` so GGUF/LoRA conversion has a zero-risk fallback.

---

## Hard Security & Hygiene Rules

- **NEVER commit API keys, tokens, `.env` files, `*.key` files, or model weights (`*.gguf`, `*.bin`, `*.safetensors`).**
- **NEVER include personal contact info** (phone numbers, WhatsApp, home addresses, personal Apple team/device identifiers) in public docs, code, READMEs, or videos.
- **NEVER add an agent name as a Git commit `Co-Authored-By` trailer.**
- **NEVER include conversational greetings or direct human forms of address** in commits, code, comments, PRs, or documentation.
- **Do NOT run `xcodebuild` casually on signed TCC-trusted bundles** without checking whether it invalidates macOS Accessibility / Screen Recording permissions; prefer running from Xcode when testing TCC flows.
- **Keep disk usage lean**: avoid downloading multi-GB models (>1.5 GB) or duplicate Python venvs. Share one Python 3.12 venv.
- **Engine request guard (`engine/local_guard.py`)**: every engine request must carry a loopback `Host` (`127.0.0.1`, `localhost`, `[::1]`). Writes (`POST`/`PUT`/`PATCH`/`DELETE`) and `/ws` upgrades must send no `Origin` (native clients) or a loopback origin; `Origin: null` passes only on Windows (pywebview panel). New clients must follow these rules or they get HTTP 403.
- **2FA-guarded settings**: `POST /api/settings` ignores a change that re-points an already-set `vonage_phone` (after a 60 s edit window) or moves `approval_policy` from `always` to `risky_only`, unless the body carries a verified, single-use `twofa_request_id` from `/api/2fa/start` (with `action_id: "settings_change"`) + `/api/2fa/verify`. The phone check uses the effective number, so the `VONAGE_TEST_NUMBER` fallback counts as set. The first sync after engine start is trusted. Ignored fields are listed in the response's `requires_2fa`.

---

## Code Style & Conventions

### General Clarity (HeyClicky Style)
- Optimize for clarity over cleverness. Anyone joining mid-hackathon should understand a file in 30 seconds.
- Use descriptive, explicit variable and method names. Avoid single-letter names outside trivial loop counters.
- Keep comments focused on **why** (especially AppKit bridging, TCC quirks, and offline fallbacks), not narrating obvious syntax.

### Swift / SwiftUI (`app/`)
- Use SwiftUI for views; bridge to AppKit (`NSPanel`, `NSStatusItem`, `NSHostingView`) only where macOS requires it.
- Keep all UI state updates on `@MainActor`.
- Use `async/await` for async work; never block the main thread on AX capture or local HTTP calls.

### Python (`engine/`, `distil/`)
- Target **Python 3.12** (`uv`).
- Type-hint public functions and Pydantic/dataclass JSON schemas so Swift and Python contracts stay locked in sync.
- Bind local servers strictly to `127.0.0.1` (never `0.0.0.0` unless explicitly required and authenticated) to keep Aikido security scans clean.

---

## Build Plan and Rules for Coding Agents

- Read [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) before starting any task. It sets scope, owners, the frozen model contract and checkpoints.
- The model contract is frozen: one pruner (60 elements max) and one serializer, shared by `distil/` data and `engine/` runtime, with input order system, then Screen, then Question. Changing either requires regenerating the data.
- Model output is one JSON object (`action`, `target_id`, `text`, `keys`, `query`, `risk`). Speech and mood come from templates in code, not from the model.
- Serve with a JSON schema grammar in `llama-server`; do not use `--jinja` tool calling.
- Gemini: use `gemini-4-neon` (fallbacks `gemini-3.5-flash`, then `gemini-3.1-flash-lite` on 503). Read the model name only from `GEMINI_MODEL`. Gemini runs only on the answer server, never in the sub-second loop (about 4-5 s per call). In the engine it lives in `engine/gemini_answer.py` and runs only in opt-in Online Research mode, writing the spoken answer from Tavily sources.
- `GEMINI_API_KEY` lives only in a local `.env`. Never hardcode it, log it, or put it in a URL; send it as the `x-goog-api-key` header or let the SDK read the environment. The key uses the `AQ.` format; do not validate for `AIza`.
- On a Gemini 429 the project spend cap was hit: stop and report it to a human. No bulk loops or repeated test calls against paid models.
- Never start Distil training, synthetic generation or teacher evaluation without a human go.
- Scan for secrets (`git diff --cached`) before every commit.

## Key Documentation

- [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) — Source of truth: scope, model contract, owners, checkpoints, Gemini rules
- [`README.md`](README.md) — Overview, architecture, partner matrix, quickstart
- [`docs/notes/TEAM_WORKFLOW.md`](docs/notes/TEAM_WORKFLOW.md) — Open 5-person + agent workflow, `skills/*.json` plugins, and local preview run steps
- [`docs/notes/VERIFIER_AUDIT.md`](docs/notes/VERIFIER_AUDIT.md) — Audited build choice (Option B-Gated) and 4 critical build-trap fixes
- [`docs/notes/CLICKY_ARCHITECTURE.md`](docs/notes/CLICKY_ARCHITECTURE.md) — HeyClicky adaptation blueprint + Liquid Glass & `BorderBeamKit` UI spec
- [`docs/notes/CHESS_COACH.md`](docs/notes/CHESS_COACH.md) — Plov Chess MVP plan, Stockfish + Distil schema & programmatic eval
- [`docs/notes/CREATIVE_TASKS.md`](docs/notes/CREATIVE_TASKS.md) — 15 creative offline macOS buddy tasks & shortlist
- [`docs/notes/JUDGING.md`](docs/notes/JUDGING.md) — Exact Big Berlin Hack rules, tracks, prizes, and deadlines
- [`docs/notes/FEASIBILITY.md`](docs/notes/FEASIBILITY.md) — Live M1 Max benchmarks and verified pitfalls
- [`docs/notes/IDEAS_50.md`](docs/notes/IDEAS_50.md) — Researched offline use cases and shortlist
- [`docs/notes/USE_CASES.md`](docs/notes/USE_CASES.md) — 60 demo use cases for the 2-minute pitch + suggested pitch shape

## Keeping This File Current

Update `AGENTS.md` whenever you add a major module, change the local HTTP/JSON contract between `app/` and `engine/`, or change build/run commands.
