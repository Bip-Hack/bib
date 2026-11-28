# Plov Chess — Offline Clicky-Style AI Chess Coach (Deep-Dive Plan)

- **Target:** Big Berlin Hack (Sat 28 Nov → Sun 29 Nov 11:30 code freeze / 14:00 submission)
- **Scope Alignment:** **macOS Desktop-first**, modeled cleanly on HeyClicky's `LSUIElement` floating buddy + click-through `OverlayWindow` + `BorderBeamKit` architecture with upgraded Apple Liquid Glass UI and 100% local offline Distil Labs models. *(iPhone `MultipeerConnectivity` remote is deferred to Phase 2 / post-MVP stretch.)*
- **Hardware Baseline (verified):** Apple M1 Max, 32 GB RAM, **22 GiB free `/`**, `/opt/homebrew/bin/llama-server 0.6.0` (Metal GPU, `Qwen3.5-0.8B-Q4_K_M` **239 ms warm / 116 tok/s**), `chDB 4.5.1` (**2.7 ms**), `Gradium Phonon` (**55.1 MB** offline, <20 ms TTFB) + Gradium Realtime API online, `AXIsProcessTrusted() == true`.
- **Live Venue Hook:** Big Berlin Hack hosts a live **Chess Tournament at 16:00 today** right at The Delta Campus — real participant blunders can seed our offline "Big Berlin Hack 2026 Blunder Pack" and anchor the stage story.

---

## Executive Verdict

**Plov Chess** is the **highest-signal Distil Labs + interactive macOS stage demo** we can build in 20 hours:
1. **Mathematically un-gameable Distil delta:** Stockfish 19 gives engine lines (`+3.42 Nf6+`), not human teaching. Fine-tuning `Qwen3.5-0.8B` (with `Qwen3-1.7B` parallel safety net) to translate `(FEN + last_move + Stockfish_eval_delta + top_PV + student_elo)` into strict coaching JSON produces a **verifiable +50 to +65 percentage-point jump** over the base model on programmatic `python-chess` metrics (tactical motif accuracy, legal-square grounding, zero hallucinated pieces).
2. **Unforgettable Wi-Fi-OFF macOS stage interactivity:** A judge drags a real move on the macOS Liquid Glass board → the floating Clicky-style Plov Buddy glides onto the blundered square inside the click-through `OverlayWindow`, lights up the Cobalt-Indigo Border Beam, draws glowing tactical arrows & threat heatmaps in **~400–450 ms**, speaks instant coaching via offline **Gradium Phonon**, then flips a **Base vs. Distil** HUD pill (`⌥⌘M`) showing the base model visibly hallucinating illegal arrows.
3. **Strategic recommendation (Option B-Gated):** Build **Plov Chess as the 100% ship-or-die Hero Cartridge (#1)** on our modular macOS Clicky + BorderBeam shell. Enforce a **hard Sun 02:00 gate**: ONLY if Chess MVP + Distil Eval #1 are completely green, activate Cartridge #2 (3–5 verified macOS `AXUIElement` autopilot actions + 1 destructive OS command frozen by Crimson Border Beam + Vonage 2FA). Otherwise hide pill #2 cleanly and ship an airtight 10/10 Chess Buddy.

---

## 0. Live Feasibility & Board-State Options (Verified on Apple M1 Max)

### Stockfish Availability (Live Checked)
- `brew info stockfish` → **`stockfish: stable 19 (bottled)`**, `deps: []`, native arm64 bottle (GPL-3.0 / CC0, ~50–70 MB binary with embedded NNUE).
- **Install cost:** `brew install stockfish` takes **~15–20 s** on venue Wi-Fi, **zero compilation**.
- **Runtime speed on M1 Max (10-core CPU):** Persistent UCI engine inside the Python 3.12 daemon at depth 14–16 (`MultiPV 3`, `Threads 4`) evaluates any position in **~15–45 ms**.

### Fast Offline Board-State Architecture (Built-In Primary vs. Browser Overlay)

| Option | Latency & Offline | Coordinate Accuracy | Hackathon Verdict |
|---|---|---|---|
| **A. Built-in Interactive SwiftUI + Canvas/Metal (or local WebGL `WKWebView`) Board + `python-chess` daemon** | **<1 ms** legal validation; **100% Wi-Fi OFF** | **Exact pixel `CGRect` per square (`a1..h8`)** → 120fps glowing arrows & buddy snap | **PRIMARY (Mandatory).** Zero TCC Screen Recording needed, zero DOM breakage, clean interactive graphics on macOS Desktop. |
| **B. PGN / FEN Paste & Local Study Loader** | **<2 ms**; **100% Wi-Fi OFF** | Exact via Built-in Board | **MVP INCLUDED (15 min work).** Lets anyone paste a FEN/PGN from today's 16:00 tournament or step through famous blunders offline. |
| **C. External Lichess / Chess.com AX (`AXUIElement`) / DOM Reader** | `33 ms` Chrome AX read, **requires internet** for live sites | Fragile (Chess.com uses Canvas/Shadow DOM; Lichess uses CSS transforms) | **POST-MVP OPTIONAL ONLY.** Never put external site scraping on the critical path of an offline demo. |

**Clean Single-Process Backend Architecture (Zero Startup Tax):**
Keep **one persistent Python 3.12 daemon** (`plov-chess-daemon`, local HTTP/WebSocket on `127.0.0.1:8765`) holding in memory:
- `python-chess` (~150 KB pure Python) for exact FEN, SAN/UCI legality, attacked/defended square maps, and deterministic hallucination checks (<1 ms).
- `stockfish 19` persistent UCI subprocess (~25 ms/eval).
- `chdb.session.Session` persistent MergeTree store (2.7 ms query; amortizes 4.98 s import once at boot).
- `ptts` (`gradium/phonon-31m-en`, 55.1 MB Q4) offline TTS + `gradium` Realtime WebSocket client online.
- Local `llama-server` (`127.0.0.1:8080`, Metal `-ngl 99`) for Distil SLM & Base SLM comparison (supporting both `/lora-adapters` AND 2-port `:8080`/`:8081` fallback if merged GGUF is used).

**Disk Budget Check (vs. 22 GiB free `/`):**
- `Qwen3.5-0.8B-Q4_K_M.gguf` (508 MB) + `Qwen3-1.7B` Q4 fallback (~1.1 GB) + `stockfish 19` (~65 MB) + `phonon-31m-en` (55 MB) + Python 3.12 `chdb`/`chess`/`gradium`/`ptts` venv (~570 MB) + shallow `llama.cpp` converter clone (~100 MB) + temporary HF base weights during LoRA merge (~1.5 GB, delete after GGUF export) = **~2.5–3.8 GB net** (leaves **>18 GiB free**).

---

## 1. Why Distil Labs Crushes Here (Problem, Schema, Training & Eval)

### The Real Problem Stockfish Cannot Solve
Stockfish 19 plays at 3600+ Elo, yet it is a **terrible teacher**:
- It outputs `-4.80 | PV: Nxe4 Qxe4 Bf5 Qxf5 Qxf2+`, which overwhelms a 900–1600 Elo student.
- It does **not** name the human tactical concept (`overloaded_defender`, `royal_fork`, `back_rank_mate`, `f7_weakness`), does **not** adapt language to student Elo, does **not** generate a non-spoiling Socratic nudge, and does **not** direct a visual UI (which squares to pulse, which arrow to draw, what 15-word cue to speak).

### Why Base Small Models Fail Visibly (Huge Measurable Delta)
Small general-purpose models (`Qwen3.5-0.8B`, `Qwen3-0.6B`, `Qwen3-1.7B`) break down dramatically on chess coaching from FEN + UCI:
1. **Phantom Pieces & Illegal Arrows:** Base models invent pieces on empty squares (*"Your bishop on c4 threatens f7"* when it is on `f1`) and draw illegal arrows.
2. **Generic Non-Tactical Fluff:** Instead of classifying the exact motif (`deflection`, `pin_skewer`, `discovered_attack`), base models say *"Improve piece activity and king safety"*.
3. **Spoiler / Verbosity Failure:** Base models either blurt out the exact best move (`"Play Qxf7#"`) ruining Socratic learning, or ramble for 80+ tokens instead of a crisp 15-word voice line.

### Exact Distil Labs Task & Training Design (Feasibility-Compliant)
- **Distil Config:** `base.task: question-answering` · **`base.visual_task: false`** · **`synthgen.output_is_json: true`** (unlocks full Distil synthetic data generation!).
- **Parallel Model Sweep (Mandatory Safety Net):** Train **`Qwen3.5-0.8B`** (`enable_thinking: false`) AND **`Qwen3-1.7B`** (or `Qwen3-0.6B`) concurrently on the **same Distil Dataset**. Dense `Qwen3ForCausalLM` guarantees a 100% proven `convert_lora_to_gguf.py` / `peft merge_and_unload()` → `convert_hf_to_gguf.py` path if `Qwen3.5`'s hybrid DeltaNet hits any LoRA conversion snag on macOS.
- **Teacher & Fixed Judge:** `zai.glm-5.3-low-thinking` pinned across teacher, trace processing, and judge.
- **Grounded Seed Dataset (Fast & Zero Hallucinated Labels):**
  - Generate **300–600 real chess blunder/tactic seeds** in ~2 minutes locally with `python-chess` + `stockfish 19` across 16 tactical motifs, 3 phases (`opening`, `middlegame`, `endgame`), and 3 student Elos (`800`, `1400`, `2000`) — including classic traps + today's 16:00 tournament games!
  - Feed **structured, pre-extracted ground-truth facts** from Stockfish + `python-chess` (~170 input tokens) so the SLM focuses 100% on tactical-concept synthesis, visual direction, and Elo-calibrated Socratic pedagogy:

```json
// INPUT (~170 tokens, KV-cached system prompt -> ~30 ms prefill)
{
  "fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4",
  "side_to_move": "white",
  "last_move_san": "Nf6??",
  "last_move_uci": "g8f6",
  "eval_delta_cp": 9974,
  "mate_in": 1,
  "top_pv_san": ["Qxf7#"],
  "top_pv_uci": ["h5f7"],
  "key_pieces": ["wQ@h5", "wB@c4", "bK@e8", "bP@f7", "bN@f6"],
  "student_elo": 1000
}
```

```json
// COMPACT MVP OUTPUT (Verifier-hardened 6 fields, ~45 tokens -> ~400 ms full valid JSON, zero partial-JSON parsing bugs!)
{
  "blunder_type": "blunder",
  "tactical_motif": "f7_weakness_mate",
  "highlight_squares": ["h5", "c4", "f7"],
  "arrow_from": "h5",
  "arrow_to": "f7",
  "spoken_hint_15w": "Black ignored f7! Your queen and bishop double-team the weakest pawn by their king."
}
```

### Latency Engineering (Verifier-Hardened, Zero Partial-JSON Hacks)
- By keeping the output schema tight to **6 fields (~45 tokens)** instead of an 8-field partial-JSON SSE parser:
  - Stockfish eval: `~25 ms`
  - Full valid JSON from `llama-server` (warm, 116 tok/s): `~400 ms`
  - Gradium Phonon offline TTS TTFB: `~20 ms`
  - **Total end-to-end offline reaction (Arrow + Border Beam + Spoken Coaching):** **`~445 ms`** with 100% rock-solid `JSONDecoder` parsing and zero fragile streaming edge cases!
- **Base vs. Distil Instant Toggle:** Support both `llama-server` `/lora-adapters` (`scale: 0.0` vs `1.0`) AND a 2-port fallback (`:8080` Base / `:8081` Distil, ~1.1 GB RAM total) so merged GGUF weights work seamlessly if LoRA GGUF conversion is bypassed.

### Bulletproof Held-Out Evaluation (40% of Distil Judging Criteria)
Evaluate **Base `0.8B` vs. Distil `0.8B` (and `1.7B`) vs. Teacher** on **100 held-out chess positions** using **programmatic `python-chess` verifiers** (not just LLM-as-judge!):

| Metric | How Verified (Deterministic) | Expected Base `0.8B` | Target Distil `0.8B` |
|---|---|---|---|
| **1. Tactical Motif Accuracy** | Exact match on 16-class taxonomy | ~25–35% | **85–92%** |
| **2. Legal Arrow Grounding** | `arrow_from+arrow_to` is legal in FEN & matches `top_pv_uci[0]` / refutation | ~30–45% | **94–99%** |
| **3. Highlight Square Validity** | All `highlight_squares` are occupied/key tactical squares in FEN | ~35–50% | **92–97%** |
| **4. Zero-Hallucination Piece Factuality** | Regex+FEN parser checks every named piece/square in text against board | ~40–55% | **93–98%** |
| **5. Socratic Brevity & Non-Spoiler** | `spoken_hint_15w <= 18 words` & hint doesn't leak exact UCI/SAN move | ~20–35% | **90–96%** |
| **6. Offline End-to-End Reaction** | Wall-clock M1 Max, Airplane Mode | ~445 ms | **~445 ms** |

---

## 2. Unforgettable 90-Second Wi-Fi-OFF macOS Stage Demo

**Setup:** MacBook on projector running our native macOS Liquid Glass Plov app (Clicky-style floating buddy + `BorderBeamKit` glow + click-through `OverlayWindow` + interactive Chess board). Pre-loaded with classic traps and **2–3 real blunders from today's 16:00 Big Berlin Hack Chess Tournament**.

1. **[0:00–0:10] Airplane Mode Proof + Tournament Hook:**
   - Click macOS Control Center → **Wi-Fi OFF**. Plov's floating `StageHUDPanel` pill flips via `NWPathMonitor` to **`OFFLINE · LOCAL METAL GPU · 0 CLOUD`**.
   - Pitch line: *"Yesterday at 4pm, half this room played in the Big Berlin Hack chess tournament. Stockfish tells you `-4.80`, not why you blundered. Watch what happens with zero internet."*
2. **[0:10–0:30] Live Judge Move on the macOS Board:**
   - Invite a judge to click/drag a piece on the glowing dark-glass macOS board — e.g. `Nf6??` leaving `f7` undefended, or walking into a Knight Fork.
3. **[0:30–0:48] Instant Clicky Buddy + Border Beam + Tactical Overlay (~445 ms):**
   - Stockfish 19 computes eval delta in `22 ms`.
   - Cobalt-Indigo **Border Beam** lights up the board edge, the Liquid Glass **Plov Buddy Orb** glides directly beside the blundered square, and the `OverlayWindow` paints a pulsing crimson danger ring, animated Bézier threat arrow, square-control heatmap, and 1-click **Ghost-Piece Refutation Preview**.
   - **Gradium Phonon (55 MB offline)** speaks: *"Careful — your knight just abandoned f7! Two white pieces are locked onto your king."*
4. **[0:48–1:08] The Knockout "Base vs. Distil" Live Flip (`⌥⌘M`):**
   - Flip the `StageHUDPanel` pill from **`Distil 0.8B` (Cobalt)** → **`Base 0.8B` (Amber)** on the exact same move and hit **Replay**.
   - **Base `0.8B`** visibly breaks on stage: Border Beam shifts Amber, buddy draws a **dashed red illegal arrow** (flagged automatically by our `python-chess` verifier badge: `ILLEGAL ARROW / HALLUCINATED PIECE`), and references a piece that isn't even on that square!
   - Toggle back to **`Distil 0.8B`** → crisp legal arrow, exact motif, clean spoken cue, and flash the **held-out 100-position benchmark bar (`Base ~32% → Distil ~92%`)**.
5. **[1:08–1:22] ClickHouse `chDB` Analytics + Online Upgrade (Vonage 2FA & Gradium Realtime):**
   - Open the slide-over **Personal Weakness Radar** (embedded `chDB` querying 10,000 local games in **2.7 ms**): *"Your #1 leak: Knight Forks on moves 10–18 (64% miss rate)"*.
   - Toggle Wi-Fi back ON for the online finale: trigger **Vonage Verify v2 2FA** ("Tournament Fair-Play Lock" — and if Cartridge #2 lands, Crimson Border Beam freezing a destructive OS action!), then hold push-to-talk (`Ctrl+Option`) to ask out loud via **Gradium Realtime Voice**: *"Wait, why doesn't pushing g6 save me?"* → Plov Buddy answers conversationally while animating the `Qxe5+` fork on the board!

---

## 3. Clean Partner Integration Matrix (5 Verified Core + Optional F13/Tavily)

| # | Partner & Track / Prize | Authentic Role in Plov Chess | Offline / Online | Verification / Caveat |
|---|---|---|---|---|
| **1** | **Distil Labs** — *"Going Offline"* (**€2,500** → €10k Final) | Fine-tuned offline Chess Pedagogical Coach SLM (`Qwen3.5-0.8B` + `Qwen3-1.7B` sweep, `visual_task: false`, `output_is_json: true`). | **100% Offline** (`llama-server` Metal) | Run `distil update && distil auth` immediately; programmatic `python-chess` eval guarantees massive delta over base. |
| **2** | **Gradium** — *"Best use of voice"* (**€500** + 1M credits + $2k fast-track) | **Hybrid Voice Character:** Offline **Gradium Phonon** (`phonon-31m-en`, 55.1 MB Q4, <20 ms TTFB) voices instant blunder cues with zero Wi-Fi; online **Gradium Realtime Voice API** (`wss://api.gradium.ai`) powers two-way spoken Q&A. | **Offline + Online Hybrid** | Show BOTH offline Phonon and online Realtime API in the 2-min demo video. |
| **3** | **ClickHouse** — *"Best Build"* (**€500** + $1k credits + Fulham shirts) | Embedded **`chDB` 4.5.1** (`MergeTree`, **2.7 ms** queries) stores played moves, centipawn loss, tactical motifs, response latency, and Base-vs-Distil eval runs — powering a live **Personal Blunder Heatmap & Motif Radar** offline (+ Cloud sync online). | **Offline (`chDB`) + Online Sync** | Keep `chDB` inside the persistent Python 3.12 daemon. |
| **4** | **Vonage** — *"Lock It Down with 2FA"* ($100 credits + Divoom MiniToo) | **Tournament Anti-Cheat / Fair-Play Lock** (and **Destructive OS Action Freeze** if Cartridge #2 lands) via **Vonage Verify v2** OTP before toggling restricted capabilities. | **Online Gate** (choreographed after Wi-Fi-OFF beat) | Whitelist team demo phone number(s) early. |
| **5** | **Aikido** — *"Most Secure Build"* (**€1,000**) | Connect public GitHub repo (`Plov-hack/plov`) to Aikido Dashboard today; resolve all SAST/SCA/secrets findings across Swift + Python + web; submit **0-vuln Aikido report screenshot**. | **Online CI/Scan** | Connect repo today — never leave Aikido to Sunday 13:30. |
| *(6)* | *(Verify Brief)* **F13** — *"Interactive Graphics"* (**€2,500** track) | GPU-accelerated real-time tactical visualization layer: 120fps animated Bézier arrows, dynamic square-control & king-danger heatmaps, ghost-piece PV playback, `BorderBeamKit` Metal shaders. | **100% Offline** | Confirm F13's exact track brief in the hackathon portal/Discord before banking on this €2,500 track prize. |
| *(7)* | *(Optional)* **Tavily** — *"Best use of Tavily"* | Online post-game **Opening Theory Fetcher** cached into `chDB`. | **Online Enrichment** | Pure stretch (30 min); skip if tight on time. |

---

## 4. Crisp 5-Person + Agents Execution Split (Sat 15:00 → Sun 11:30 Freeze)

| Owner | Lane | Critical-Path Deliverables |
|---|---|---|
| **Person 1 (ML / Distil)** | Distil Chess Coach SLM + Eval | `distil update && distil auth`; generate 500 Stockfish-verified chess tactic/blunder seeds (include 16:00 tournament games!); launch parallel `Qwen3.5-0.8B` + `Qwen3-1.7B` sweep by **16:30 Sat**; convert LoRA→GGUF; run 100-pos programmatic Base-vs-Distil eval table. |
| **Person 2 (macOS / SwiftUI / Graphics)** | Liquid Glass Clicky Buddy + BorderBeam + Chess Board | HeyClicky-modeled `LSUIElement` `KeyablePanel` + click-through `OverlayWindow` buddy orb + `BorderBeamKit` (smoke-compile first 5 min, fallback ready), 120fps SwiftUI/Canvas/Metal chess board, glowing Bézier arrows, threat heatmap, ghost-piece PV animation, `⌥⌘M` Base-vs-Distil toggle pill, `NWPathMonitor` Offline Shield. |
| **Person 3 (Backend / Engine / Voice / Data)** | Persistent Python 3.12 Daemon | `brew install stockfish` (v19); FastAPI/WS daemon wrapping `python-chess` + Stockfish 19 UCI + `chDB 4.5.1` (10k preloaded games + live weakness radar SQL) + Gradium Phonon offline (`55 MB`) + Gradium Realtime WebSocket Q&A online. |
| **Person 4 (Security / 2FA / Submission Ops)** | Vonage 2FA + Aikido + Demo Video/README | Vonage Verify v2 Tournament Anti-Cheat Lock; connect `Plov-hack/plov` to **Aikido** Sat evening & drive vulns to 0 (save clean screenshot); own 2-min demo video + README by Sun 11:30 freeze. |
| **Person 5 (or AI Swarm)** | Tournament Blunder Capture + Eval UI + Sun 02:00 Gate | Capture real blunder FENs at **16:00 Chess Tournament**; build the visual Base-vs-Distil eval dashboard + `web/` React `border-beam` page; ONLY if Chess MVP is green by Sun 02:00, wire Cartridge #2 (`AXUIElement` Mac Autopilot + Crimson Border Beam 2FA freeze). |
