# Built with Gemini 4 + Firstmate Multi-Agent Fleets

Bib was engineered at **Big Berlin Hack 2026** using a parallel multi-agent software factory powered by **Google DeepMind Gemini 4 (Neon + Carbon)** orchestrated through **Firstmate multi-worktree fleets** and **`agy` swarms** running live on an **Apple M1 Max** workstation.

Instead of treating AI as a single chat window taking turns on one file at a time, the 5-person Bib team split the entire desktop AI stack — native macOS Swift 6 shell, React `bot-avatars` / `border-beam` HUD, Python 3.12 Computer-Use engine, Distil Labs 4B dataset pipeline, and showcase landing page — into isolated, concurrently executing specialist lanes with continuous PR verification and hardware-in-the-loop testing.

---

## Gemini in the Running Product

Gemini is not only a build tool: it sits in Bib's live answer path whenever Online Research is on.

```text
question ──► local safety + intent check ──► Tavily search (PII-scrubbed query, ≤12 words)
                                                   │ sources
                                                   ▼
                       Gemini (GEMINI_MODEL, default gemini-4-neon) writes a ≤2-sentence answer
                       grounded only on the numbered sources
                                                   │
                                                   ▼
                       Bib speaks it (Gradium) · labelled "Online · Tavily + Gemini" · bytes logged in chDB
```

| | |
|---|---|
| Code | [`engine/gemini_answer.py`](../../engine/gemini_answer.py), called from `POST /api/command` in [`engine/server.py`](../../engine/server.py) |
| Model | `GEMINI_MODEL` (default `gemini-4-neon`), with fallbacks from `GEMINI_FALLBACK_MODELS` on `503` |
| Input | Scrubbed query plus public Tavily snippets only; no screen content, AX tree or files |
| Output | Plain spoken text, at most 2 sentences, trimmed to 360 characters |
| Limits | `429` means the spend cap was hit, so Gemini turns off for the session (`GET /api/research/status` → `gemini.spend_cap_hit`); no retry loops |
| Key handling | `GEMINI_API_KEY` from the local `.env` only, sent as the `x-goog-api-key` header, never logged or put in a URL |
| Offline | Never called; Bib answers locally with 0 bytes sent |
| Tests | [`engine/tests/test_gemini_answer.py`](../../engine/tests/test_gemini_answer.py) (mocked transport, no paid calls) |

Gemini is also the teacher for Bib's training data: a two-pass Gemini generate-then-verify flow builds the Distil seed and held-out sets (see [`distil/`](../../distil/README.md) and the Contract v2 dataset PR).

---

## Dual-Model Specialization: Gemini 4 Neon + Gemini 4 Carbon

We paired two complementary Gemini 4 variants so every lane ran on the model tuned for its craft:

| Model | Role in the Bib Fleet | Deliverables Owned |
|---|---|---|
| **Gemini 4 Neon** | Systems architect, low-level macOS & ML engineer, PR reviewer | Swift 6 `@MainActor` AppKit/SwiftUI shell (`app/`), `vercel-labs/agent-desktop` + batched `AXUIElement` (`plov-ax`) hybrid driver, Python 3.12 FastAPI engine (`engine/`), persistent ClickHouse `chDB` MergeTree telemetry, Vonage Verify v2 Crimson 2FA circuit-breaker, Distil Labs v0.43 4B dataset & leakage validator (`distil/`), originality audits, and automated PR code review |
| **Gemini 4 Carbon** | High-velocity visual & interaction designer | Floating `buddy-ui/` React + Vite overlay (`bot-avatars` Outfit Studio, state-coded `border-beam` Ocean/Amber/Crimson/Emerald edges, F13 SVG-to-3D summon), interactive Lavish visual design boards, and the Apple-grade `web/` showcase landing page |

This split prevented visual polish from blocking systems work and prevented low-level macOS Accessibility debugging from stalling UI craft.

---

## Fleet Orchestration Architecture

Every engineering lane runs inside its own disposable **treehouse git worktree** on an isolated branch (`fm/*`), communicating with the orchestrator through structured briefs, status ledgers, and GitHub pull requests:

```mermaid
flowchart TD
    H["5-Person Bib Team (Big Berlin Hack 2026)"] --> FM["Firstmate Fleet Orchestrator + agy Swarms"]

    FM --> L1["Lane 1 · Gemini 4 Neon (Treehouse Worktree #1)\nSwift 6 macOS Shell + BorderBeam Overlay (app/)"]
    FM --> L2["Lane 2 · Gemini 4 Neon (Treehouse Worktree #2)\nagent-desktop + plov-ax + 4B Engine + chDB/Voice/2FA"]
    FM --> L3["Lane 3 · Gemini 4 Neon (Treehouse Worktree #3)\nDistil Labs 4B Dataset + Schema Validator + Eval Harness"]
    FM --> L4["Lane 4 · Gemini 4 Carbon (Treehouse Worktree #4)\nBuddy UI (bot-avatars, Outfit Studio, F13 3D, HUD)"]
    FM --> L5["Lane 5 · Gemini 4 Carbon (Treehouse Worktree #5)\nShowcase Landing Page (web/) + Design Boards"]

    L1 --> HW["Apple M1 Max Hardware-in-the-Loop Verification\nLive agent-desktop / AXUIElement · Metal llama-server · chDB · Gradium Phonon"]
    L2 --> HW
    L3 --> HW
    L4 --> HW
    L5 --> HW

    HW --> PR["GitHub Issues & Pull Request Review Pipeline\npytest · swift test · validate_dataset.py · Originality Audit"]
    PR --> MAIN["Bip-Hack/bib (main)"]
```

---

## Four Engineering Practices That Made the Fleet Fly

### 1. Parallel Isolated Treehouse Worktrees
Every worker executes in a dedicated git worktree with its own branch, build cache, and test isolation (`PLOV_CHDB_DIR` per test process, non-overlapping file ownership). Four or five PRs can be built, compiled, tested, and reviewed simultaneously without a single `git stash` collision or broken `main` branch.

### 2. Request-Budget Architectural Briefs
Rather than micro-managing agents across dozens of back-and-forth turns, each lane receives a dense, self-contained architectural brief that packs:
- Exact file contracts and HTTP/WebSocket JSON schemas between `app/`, `buddy-ui/`, `engine/`, and `distil/`.
- Hard safety invariants (for example: *never allow any destructive `agent-desktop` or `plov-ax` mutation to bypass the Crimson Vonage Verify v2 2FA gate*).
- Explicit verification commands (`pytest`, `python3 distil/validate_dataset.py`, `swift test`, live CLI smoke tests) that must pass before opening a PR.

Workers batch independent file reads, parallel edits, and chained validation commands, shipping cohesive multi-file subsystems in a handful of high-signal turns.

### 3. Hardware-in-the-Loop Verification on Apple M1 Max
Mock-only hackathon demos break on stage. Every engine and macOS lane verifies directly against real local Apple Silicon hardware:
- **Live Accessibility Trees:** Real `agent-desktop` CLI snapshots (`@s...:e...` qualified refs) and compiled Swift `engine/bin/plov-ax` batched `AXUIElementCopyMultipleAttributeValues` dumps.
- **Local Metal Inference:** Real `/opt/homebrew/bin/llama-server` (`-ngl 99 --flash-attn on --offline --reasoning off`) running quantized GGUF weights with strict JSON schema decoding.
- **Persistent Embedded Analytics:** Real `chdb` ClickHouse MergeTree sessions inside the Python 3.12 FastAPI daemon measuring millisecond SQL aggregations (`p50`, `p95`, `ax_backend_counts`, `bytes_sent_cloud = 0`).
- **Offline Speech Synthesis:** Real Gradium Phonon (`ptts`, 55 MB Apache-2.0) audio generation verified with Wi-Fi disabled.

### 4. Strict Originality & Hygiene Audits
Every pull request enforces clean-room originality and hackathon security discipline:
- **Zero copied third-party app code:** Bib adapts the floating cursor-buddy UX concept while every Swift, TypeScript, and Python file in `app/`, `buddy-ui/`, `engine/`, and `web/` is written from scratch.
- **Zero secret leaks or weight commits:** `.env` files, API tokens, and `.gguf` weights stay strictly outside git; all local daemons bind exclusively to `127.0.0.1`.
- **Zero unapproved cloud spend:** Distil Labs 4B configs and held-out datasets are validated locally (`distil/validate_dataset.py`, 0% train/test leakage) before any cloud training run is triggered.

---

## Verified Milestone Timeline (PRs Built by the Fleet)

- **Native macOS Shell & Click-Through Overlay (`app/`):** Swift 6 SwiftPM package with `NSStatusItem`, non-activating transparent `WKWebView` `BuddyPanel`, and per-`NSScreen` `BorderBeam` highlight rings.
- **Interactive Buddy UI & F13 3D Summon (`buddy-ui/`):** `bot-avatars` Outfit Studio, state-coded Ocean/Amber/Crimson/Emerald beams, live ClickHouse stats popover, and Vonage 2FA modal.
- **Partner Stack Engine (`engine/`):** Persistent ClickHouse `chDB` telemetry + Distil JSONL exporter, hybrid Gradium Voice (offline Phonon + online Realtime WS), and Vonage Verify v2 safety gate.
- **Hybrid `agent-desktop` Computer Use & 4B Model Tier (`engine/` + `distil/`):** `vercel-labs/agent-desktop` ref-based AX adapter with automatic `plov-ax` fallback, 4B-first GGUF discovery (`Qwen3.5-4B` / `Qwen3-4B-Instruct-2507`), and full Distil Labs v0.43 4B dataset validation.
- **Apple-Grade Showcase (`web/`):** Interactive landing page with live speed-race visualization, Crimson safety-freeze demo, and architecture explorer.
