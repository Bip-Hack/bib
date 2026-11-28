# Plov — Audited Architecture & Product Recommendation

> Cross-checked audit synthesizing [`CLICKY_ARCHITECTURE.md`](CLICKY_ARCHITECTURE.md), [`CREATIVE_TASKS.md`](CREATIVE_TASKS.md), and [`CHESS_COACH.md`](CHESS_COACH.md) against our verified Apple M1 Max baseline ([`FEASIBILITY.md`](FEASIBILITY.md)) and Big Berlin Hack rules ([`JUDGING.md`](JUDGING.md)).

---

## 1. Recommended Build Choice: **Option B-Gated — "Chess-First Modular Plov Buddy"**

### Why Option B-Gated Beats Pure Standalone Chess (A) and Pure Standalone Wildcard (C)
- **Why not pure (A) Plov Chess alone:** 10/10 Distil proof and ship safety, but risks weaker *"30% usefulness"* scoring from B2B-leaning judges, underuses Clicky's cross-app `AXUIElement` + `BorderBeam`, and has a narrower Vonage 2FA narrative (tournament anti-cheat lock only).
- **Why not pure (C) Standalone Wildcard (`ShaderSprite` / `BeatSprite`):** `ShaderSprite` leans on F13 €2.5k whose exact track brief must still be confirmed in the portal/Discord, has a softer LLM-judged Distil metric (numeric clamping alone fixes bounds), and has weaker 2FA fit; `BeatSprite` introduces real-time CoreAudio stage risk.
- **Why Option B-Gated wins:**
  1. **Hours 0–10 (Sat 15:00 → Sun 01:00):** Commit **100% of team energy** to shipping **Cartridge #1: Plov Chess** at 10/10 polish on the shared HeyClicky + `BorderBeamKit` macOS shell — tying directly into today's **16:00 Big Berlin Hack Chess Tournament** and delivering an un-gameable programmatic `python-chess` Distil evaluation.
  2. **Hard Sun 02:00 Gate:** ONLY if Plov Chess MVP + Distil Eval #1 are completely green, activate **Cartridge #2: Live Mac Companion** (3–5 verified `AXUIElement` desktop actions + 1 destructive OS command frozen by Crimson Border Beam + Vonage Verify v2 2FA).
  3. **Zero Half-Baked Risk:** If time gets tight, hide pill #2 cleanly and ship an airtight 10/10 Plov Chess Buddy.

---

## 2. Top 3 Creative Picks (Ranked by 20h Shipability × Objective Distil Delta × Stage Wow)

1. **Grandmaster Cursor / Plov Chess (`10/10`)** — Deterministic `python-chess` + Stockfish 19 verifier (+50–65 pt gain over Base `0.8B`), visually obvious Base hallucination (illegal dashed red arrow), 16:00 tournament hook, `stockfish 19` arm64 Homebrew bottle (~15s install).
2. **ChromaSprite (`8.5/10`)** — Deterministic WCAG contrast + 8px grid math + `AXFrame` overlays; stronger objective Distil metric than `ShaderSprite` if scoped to a controlled canvas/tab.
3. **ShaderSprite (`8/10`)** — Highest pure graphics stage spectacle, worth elevating *only* if F13's exact track brief is confirmed to align. *(Honorable mention: BeatSprite — huge Berlin joy, higher live-audio risk.)*

---

## 3. Clicky UI & `libraries.dev/beam` Reuse Verdict: **REBUILD FRESH (MIT Patterns) — GO WITH 2 GUARDRAILS**

- Cleanly re-implement HeyClicky's proven patterns (`LSUIElement` `KeyablePanel`, per-`NSScreen` `.screenSaver` click-through `OverlayWindow`, listen-only `CGEvent` PTT, on-device `AppleSpeech`); drop Cloudflare/Anthropic/AssemblyAI/ElevenLabs/PostHog/Sparkle.
- Pair with [`BorderBeamKit`](https://libraries.dev/beam) (MIT, native SwiftUI+Metal) on macOS + `border-beam` (MIT, React) on `web/`.
- **2 Mandatory Guardrails:**
  1. **5-Minute Smoke Compile:** Smoke-compile `BorderBeamKit` in Xcode / signed `xcodebuild` (keep signing team consistent so macOS Accessibility TCC doesn't reset) right away — keep a 25-line `TimelineView + AngularGradient` fallback ready.
  2. **Max 2 Active Beams:** Scope beams to active window + target `AXFrame` (never an idle full-5K shader) so Metal GPU bandwidth stays wide open for `llama-server`.

---

## 4. Four Critical Build Traps & Concrete Fixes

| # | Build Trap | Concrete Fix (Apply Immediately) |
|---|---|---|
| **1** | **LoRA → GGUF & `/lora-adapters` assumption:** If `Qwen3.5-0.8B` (Gated DeltaNet) requires Path B (`peft` merge → single GGUF), `POST /lora-adapters` hot-swap won't work. | Build `PlovSLMClient` to support **both** `/lora-adapters` AND 2-port Base (`:8080`) / Distil (`:8081`) (~1.1 GB RAM total). Run the mandatory parallel `Qwen3-1.7B` sweep, and run `distil update && distil auth` immediately. |
| **2** | **Partial-JSON SSE streaming fragility:** Parsing an 8-field ~90-token streaming partial JSON object invites brittle edge-case crashes on stage. | Trim the chess coaching schema to **6 tight fields (~45 tokens)** → ~400 ms full valid JSON + ~25 ms Stockfish + ~20 ms Phonon = **~445 ms end-to-end** with standard `JSONDecoder` and zero partial-JSON hacks. |
| **3** | **Unverified F13 brief & gimmick 2FA:** Relying blindly on F13 €2.5k before verifying the brief, or using contrived "2FA to export" triggers. | Verify F13's exact track brief in the portal/Discord today. Keep Vonage Verify v2 authentic: **Tournament Anti-Cheat Lock** (#1) + **Destructive OS Action Freeze** (#2), choreographed **after** the Wi-Fi-OFF beat alongside Gradium Realtime Voice Q&A. |
| **4** | **Partner proof, disk budget & code freeze:** Missing Gradium Realtime in the video, running Aikido too late, or overflowing 22 GiB free SSD. | Demo **both** Gradium Phonon offline (`55 MB` `phonon-31m-en`, ungated) and Gradium Realtime API online; connect `Plov-hack/plov` to **Aikido today**; delete temporary HF fp16 weights after GGUF export (~3.5 GB net); enforce **Sun 11:30 code freeze** for **13:30** target submit. |
