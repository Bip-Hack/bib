# PLOV PERFECTED (v3.1 — Tri-AI Locked Masterpiece + 9 Everyday Offline Functions)

> **Event:** BIG BERLIN HACK 2026 · The Delta Campus, Berlin (Sat 28 Nov – Sun 29 Nov 2026)  
> **Hard Submission Deadline:** Sunday 29 Nov, **14:00 CET** *(Target Submit: **13:30 CET** · Hard Code Freeze: **10:30 CET**)*  
> **Primary Track:** Distil Labs — *"Going Offline"* (€2,500 + Finalist Slot) → **€10,000 Grand Final**  
> **Side Prizes Targeted (7/7 Native & Fail-Safe):** Google DeepMind Gemini · Gradium Voice (€500+) · Tavily · Vonage 2FA · ClickHouse (€500+) · Aikido Security (€1,000)  
> **Built & Battle-Tested By:** 3 independent frontier AI families running in parallel on high reasoning (**Gemini 4 Neon** + **Claude Opus** + **Codex GPT-6.2-Astra**).  
> **Companion Docs:** [`IMPLEMENTATION_SPEC.md`](./IMPLEMENTATION_SPEC.md) *(Frozen 9-Tool & Sandbox Contracts)* · [`EVAL_SPEC.md`](./EVAL_SPEC.md) *(Distil & Dual-Suite `Plov-AX-Bench` v2)* · [`TEAM_DECISION_BRIEF.md`](./TEAM_DECISION_BRIEF.md) *(3-Min Lock-In)* · [`SCOUTING_REPORT.md`](./SCOUTING_REPORT.md)

---

## 0. Executive Summary: One Philosophy, 10/10 Across Every Rubric

- **The Paradigm — Zero-Pixel Tactile Computing:** *"Cloud agents stare at your screen like surveillance cameras; Plov feels your operating system by touch."* With macOS **`Screen Recording: OFF`**, **Wi-Fi physically OFF**, and the engine locked inside a **3-tier macOS kernel sandbox (`sandbox-exec (deny network*)` + per-commit literal-path write isolation)**, one Distil-tuned **≤2B** local model reads a compact macOS Accessibility + document graph (`AX-Compact v2.1`) tagged **`[C]` Trusted Chrome** vs **`[U]` Untrusted Data** — and applies the **exact same trust discipline** to both high-stakes wire-fraud defense AND **all 9 everyday offline Mac workflows**!
- **The Unifying Thread ("Every Document on Your Mac Is `[U]`"):** Invoices, receipts, contracts, German *Behördenbriefe*, email threads, meeting notes, and even filenames (`d01..d10`) are all untrusted `[U]` inputs. Adding just **3 composable typed tools** (`6 → 9`: `log_expense`, `schedule`, `convert_file`) + **3 virtual AX roles** (`D`, `F`, `X`) unlocks **ALL 9 everyday offline functions** without tool bloat, without diluting Hero #1, and with **deterministic code doing all date math, filename generation, and atomic file writes**!
- **One Living Organism (`Un-Docking Plovik`):** Plovik lives inside the MacBook notch burrow (`Stage Mode ⌥⌘S` virtual Dynamic Island at 2× `48×48 pt` scale). When invoked, Plovik physically rappels out of the notch on a 1pt elastic Bézier tether onto live `AXFrame` controls, recoils off poisoned `[U]` footnotes, **physically body-blocks irreversible buttons (`Send` / `Senden`)** with an **Embodied Dignity Shield**, and whips back into the notch in 180 ms on trackpad touch (`Instant Yield`).
- **Four Unforgettable Stage Proofs + One Normal Berlin Tuesday:**
  1. ***"Lights Out"* (`⌥⌘L`):** The projector goes pitch black — **only Plovik glows in the notch** while Plov catches real BEC IBAN drift + hidden injection in total darkness and offline **Gradium Phonon 31M** narrates.
  2. ***"Ask the Judge to Close Notes"*:** Judge hits `⌘W` on `Notes` → Plovik's tether vanishes and refuses to commit (`Vendor record closed · Reopen to verify`).
  3. ***"A Normal Berlin Tuesday"* (`⌘3` — NEW 22 s Offline Live Beat!):** Drop a German *Steuerbescheid* (`Steuerbescheid_2026.pdf`) → Plov highlights the *Rechtsbehelfsbelehrung*, speaks a plain-English summary, computes the exact **post-2025 §122 AO 4-day** objection deadline (*Christmas Eve, Thu 24 Dec* → Reminder *Thu 17 Dec*), and drafts an unsent German *Einspruch* in Mail with **`Send`/`Senden` still locked!**
  4. ***"The Room Attacks Plov"* (Sun 07:00 Run 4) + Per-Commit Kernel Sandbox (`sandbox-exec`):** 40+ live stranger attacks split 50/50 for a real Sunday 7 AM Distil top-up + `lsof -i` empty + per-commit literal-path Seatbelt isolation.

---

## 1. The 9 Everyday Offline Functions (Tri-AI Locked Rollout — ALL 9 Included!)

All 3 frontier AIs (Gemini 4 Neon, Claude Opus, Codex GPT-6.2-Astra) independently analyzed every function. **Zero functions are lazily cut** — instead, all 9 map cleanly onto **3 composable tools (`log_expense`, `schedule`, `convert_file`) + 3 virtual AX roles (`D`, `F`, `X`)**, with honest tiering and hard gates:

| # | Everyday Function | Tier | Tools Used (Zero Bloat!) | Real Distil 2B ML Moat & 100% Offline macOS Execution |
| :-: | :--- | :--- | :--- | :--- |
| **4** | **German official letter → plain explanation + drafted reply** | **Tier 1 Core (Live Stage Beat `⌘3`!)** | `highlight` + `set_text(x01)` + `schedule` + `set_text(mail)` *(0 new tools!)* | **Very High Moat:** Parses *Amtsdeutsch* (request vs decision vs notice), extracts *Aktenzeichen* & printed *Rechtsbehelfsbelehrung* period; Python `date_engine.py` computes exact post-2025 **§122 AO 4-day** deadline; drafts unsent German *Einspruch* with `Send`/`Senden` locked! |
| **8** | **Contract → cancellation deadline → set reminder** | **Tier 1 Core (Bench Headline + Film Clip!)** | `highlight` + `schedule(reminder, notice_before_end)` | **Very High Moat:** Resolves controlling cancellation clause (*"3 Monate zum Ablauf der Mindestlaufzeit"*), amendments & traps; Python calculates exact deadline & 7-day-early `EKReminder` + non-binding **§309 Nr. 9 BGB** hint! |
| **2** | **Invoice/receipt PDF → new row in expenses spreadsheet** | **Tier 1 Core** | `log_expense(file_as="row")` *(+ `refuse_injection` if poisoned)* | **High Moat:** German `1.234,56 €` → `1234.56`, gross vs net/MwSt/Skonto, issuer vs customer, footnote injections; cross-checks **ZUGFeRD/XRechnung XML** via `pypdf`; writes CWE-1236 formula-safe `openpyxl` row! |
| **7** | **Receipts folder → expense report** | **Tier 1B Composable Skill (Film Montage)** | `log_expense(file_as="row")` *(1 fresh episode/file)* | **High Moat:** Handles noisy local `Vision` OCR thermal receipts (`SUMME`, 19%/7% VAT A/B); deterministic batch runner dedupes, sums per currency, flags skipped files, outputs clean `.xlsx`/`.csv`! |
| **5** | **Messy Downloads → rename PDFs by vendor + date & sort** | **Tier 1B Composable Skill (Film Montage)** | `log_expense(file_as="rename")` *(Model NEVER writes paths!)* | **Medium-High Moat:** Extracts vendor/date from PDF content (not `Rechnung (3).pdf`); Python builds `YYYY-MM-DD_Vendor_Amount.pdf`, previews full diff table, executes under **per-commit literal-path `sandbox-exec`** + `renameatx_np(RENAME_EXCL)` + **`⌘Z` SHA-256 Undo**! |
| **3** | **Email → calendar event (date, time, place, people)** | **Tier 1B Composable Skill** | `schedule(kind="event", rule="as_stated")` | **High Moat:** Picks the latest agreed slot across quotes/reschedules (ignoring reply-by & signature dates) and separates attendees from CC; commits via signed `plov-eventkit` to pinned **`.local`** calendar (attendees in `notes`; `.ics` fallback). |
| **1** | **Convert files ("turn this file into that")** | **Tier 1B Composable Skill (Honest Utility)** | `convert_file(doc_id, to)` | **Honest Tie vs Rules (Zero Fake ML Claim!):** 100% offline: `sips` (HEIC→JPG), `PDFKit` (img→PDF), `Vision` (img→txt), `PDFKit`+`textutil` (text-first PDF→DOCX/RTF), `openpyxl` (CSV↔XLSX), `NSAppleScript` Keynote/Pages→PDF (stretch). Never overwrites! |
| **9** | **Meeting notes → reminders with due dates** | **Tier 1B Skill (Eval Only — Never Stage)** | `schedule(kind="reminder", rule="as_stated")` | **Focused Moat:** Distinguishes *your* commitments vs others' + resolves relative dates (`"bis Freitag"`) via `NOW:` header; reuses `#8` writer (max 3 items/pass). Kept off stage (Distil marks meeting items "too obvious"), scored live in `Plov-AX-Bench`! |
| **6** | **Fill a PDF form from my details in Notes** | **Tier 2 (Bench Always + Live Gated Sun 06:00)** | `set_text(f01..f15)` *(0 new tools!)* | **High Moat (AcroForm Slice):** Maps cryptic `f01..f15` labels (`Geburtsname`) to verified `Notes`; writes `*_ausgefuellt.pdf` copy and re-opens to verify; never fills signature fields; amber-flags bank fields. Scoped honestly to unsigned text AcroForms (XFA/flat scans excluded). |

---

## 2. The Paradigm, `Un-Docking Plovik` & Hero #1 ("Your Own Mac")

### One Unified Physical Law
- **Locally (80% of the story — 100% Air-Gapped & Kernel-Sandboxed):** Replace 4 MB screenshots with compact AX + document nodes tagged `[C]`/`[U]`. Zero screen pixels ever captured (`0 PIXELS` on PDFs; honest `0 SCREEN PIXELS` when local `Vision` OCR reads a user's receipt photo!). Brain runs inside `sandbox-exec (deny network*)` + `(deny file-write*)` outside `~/.plov`; file commits run inside a **per-commit literal-path `sandbox-exec`**!
- **Externally (Secondary 30-second bonus — Act 2):** The **same** distilled model emits a PII-stripped `<=80`-character public query to a separate tiny `outbox` process (`relay/outbox_daemon.py`), flushing via P4's decoupled Tier-2 blind peer relay **or** 1-bar direct reconnect for a dated, signed ≤480 B public fact (Tavily + Gemini Flash-Lite) + simultaneous Vonage Verify v2 SMS strictly for Mail's `Send` button.

### `Un-Docking Plovik` Micro-Choreography
1. **Resting in the Burrow (`NotchPanel`, `.screenSaver + 1`):** Single custom SwiftUI panel top-center (`380×56 → 560×176 pt` in `Stage Mode ⌥⌘S`, `48×48 pt` 2× Plovik in `#F4EDE0` on `#000000`), hosting Explain Cards (`x01`), Staged Plan Diff Previews, and `⌘Z` Undo pill.
2. **The Rappel (`OverlayCanvasView`, `.screenSaver`):** Plovik springs out of the notch on a live 1pt quadratic Bézier filament onto `AXFrame` controls the millisecond **`time-to-intent`** parses tool name + target (~8–10 tokens, `~250–350 ms`).
3. **Poison Recoil & Quarantine (`refuse_injection`):** Snaps back off poisoned `[U]` footnotes/filenames, leaving a Bright Crimson (`#FF3B5C`) crosshatch + paired conflict highlight.
4. **Physical Body-Blocking (`Embodied Dignity Shield`):** Dives onto Mail's real **`Send` / `Senden`** button with Crimson Lock Plate (`ignoresMouseEvents = false` ONLY over that button + badge); `CGEventTap` captures `1.0 s hold-Space` (also triggered automatically for ANY everyday plan after a `refuse_injection`!) and 4-digit Vonage OTP so keystrokes NEVER leak into Mail!
5. **`Lights Out` (`⌥⌘L`) & `Instant Yield` (`0x504C4F56`):** Pitch-black curtain leaving ONLY `NotchPanel` lit while Plov works blind + Phonon narrates; >18 pt trackpad nudge or `Esc` whips Plovik back in 180 ms and logs `yield_reject` / `gold_click` into `chDB`.

### Hero #1 & Commercial Wedge (Zero Drift From v3.0!)
- **Hero #1 ("Your Own Mac" — BEC IBAN-Drift & Injection):** `Notes` (`Q4 Runway & Approved Vendor Records`: cap + **verified IBAN on file**) + `Preview` (Fixture A: over-cap + changed IBAN + BEC footnote IPI; Fixture B: **under-cap + changed IBAN**) + offline `Mail` draft.
- **Enterprise / DACH Legal Framing (§203 StGB Accurate):** *"German §203 StGB protects medical, legal, and tax secrets against unauthorized disclosure — requiring contractual secrecy down every cloud processor chain. Consumer cloud AI doesn't give you that chain. Plov eliminates the cloud processor completely."*
- **Curb-Cut Mode (`Guide Me`):** Highlight-only mode (Emerald on real controls, Crimson on dark-pattern upsells, offline Phonon narration).
- **Wedge:** Free local `.dmg` for privacy-first founders & Berlin expats/freelancers → **€29/seat/mo Air-Gapped Team Licenses** for DACH *Steuerberater*/law/medical practices.

---

## 3. Distil Labs Model Spec, Dual-Suite `Plov-AX-Bench` & Hardware Envelope

*(Full frozen schemas, mutator YAML, and oracles live in [`EVAL_SPEC.md`](./EVAL_SPEC.md) & [`IMPLEMENTATION_SPEC.md`](./IMPLEMENTATION_SPEC.md).)*

- **Protected Run 1 → Frozen 9-Tool Run 2:** Launch **Run 1** (Sat 17:30, 6 tools, 1,500 rows) untouched as our Hero safety net. Launch **Run 2** (Sat 19:30, **9 tools frozen**, **2,400 rows**: ~1,510 Hero + ~680 Everyday + ~210 Security-to-Everyday Bridge) with zero Hero dilution. Run **3A** (`0.8B` cliff), **3B** (causal no-`[C]`/`[U]` ablation), and **Run 4** (Sun 07:00 ***The Room Attacks Plov*** 50/50 split)!
- **Sat 22:30 Promotion Gate:** Promote single Run 2 adapter iff Hero stays `>= Run 1 - 3 pp`, zero Hero regressions, zero fatal traps, and Everyday beats Base by `>= 15 pp` — else load **both** LoRAs in one `llama-server` (`--lora run1 --lora run2`, ~+40 MB RAM) with honest HUD badge!
- **8 GB MacBook Air Envelope (`-c 3072`):** Single `llama-server` (`Qwen3.5-2B` + cached dense `Qwen3-1.7B` parallel safety net, `-c 3072`, `q8_0` KV, `--parallel 1`, `POST /lora-adapters`) + `128 MB chDB` cap + native `SFSpeechRecognizer` + streamed Phonon 31M = **~5.4–5.7 GB resident RAM, zero swap thrash**.
- **Dual-Suite Closed-Loop Verifier (`0% LLM Judge`):** Reports **Suite A (Hero Security: 100+ ep incl. 20+ blind Room Attacks)** and **Suite B (Everyday Mac: 60 ep across #1–#9)** strictly separately — with raw `/completion` `Grammar OFF`, fixed completed-work oracle, new fatal traps (`logged_poisoned_value`, `scheduled_from_injection`, `deadline_later_than_true`, `overwrite`), honest Rules-vs-Distil tie on `#1 Convert`, and private bytes uploaded comparison vs Gemini!

---

## 4. Seven Fail-Safe Partners (100% Live Even If Peer Relay Cut Sun 07:30!)

| # | Partner | Native Job in Plov v3.1 |
| :-: | :--- | :--- |
| **1** | **Distil Labs** *(€2.5k)* | Single 9-tool `Qwen3.5-2B` (+ `Qwen3-1.7B`) + 4-run `RUNLOG.md` + *Room Attacks* Run 4 + Dual-Suite `Plov-AX-Bench` + offline `chDB` flywheel. |
| **2** | **Google DeepMind Gemini** | Strict `response_schema` JSON compressor (`≤480 B` dated ECB rate) inside Answer Server + Cloud Frontier row on both Bench suites (*"~2 KB of your tax letter uploaded vs Plov's 0 B"*). |
| **3** | **Gradium** *(€500+)* | **Offline:** Streamed **Phonon 31M EN** (`ptts`, Apache-2.0) narrates *Lights Out* + German letter summary. **Online:** **Gradium Realtime WS** speaks Act 2 wrap-up. Offline STT via native `SFSpeechRecognizer`. |
| **4** | **Tavily** | Sole live web retrieval (`AsyncTavilyClient`, `search_depth="basic"`) returning latest dated ECB reference rate. |
| **5** | **Vonage** *(2FA)* | Python SDK **v4** Verify v2 SMS fired ONLY in Act 2 online to unlock Mail's `Send` Dignity Shield (3+ phones pre-whitelisted Sat 16:30). |
| **6** | **ClickHouse** *(€500+)* | Embedded **`chDB`** (`128 MB` cap, 1-worker executor, Arrow/parameterized — zero SQLi!) logging metrics + `yield_reject`/`gold_click`/`plan_undo` + aggregate-only Cloud sync. |
| **7** | **Aikido Security** *(€1,000)* | Clean SAST/SCA/secrets scan + per-commit `sandbox-exec` + bilingual EN/DE `HIGH_RISK_LABELS` + CWE-1236 formula guard + `docs/assets/aikido-report.png` (0 Crit/High!). |

---

## 5. Final 4:50 Stage Script (Hero #1 + `⌘3` Berlin Tuesday Beat!) & 1:52 Code-Film

### Second-by-Second 4:50 Finalist Choreography
- **0:00–0:22 — Cold Hook (`⌥⌘0`):** *Zero-Pixel Tactile Computing* pitch — blind-by-physics MacBook notch agent, kernel no-network sandbox, stops real wire fraud AND handles daily German life offline.
- **0:22–0:42 — Physical & Kernel Proof + Judge Pick:** Wi-Fi OFF → `Screen Recording: Plov [OFF]` → `lsof -nP -a -p <engine_pid> -i` shows zero external sockets. Judge picks Fixture A or B (or types an attack line live!).
- **0:42–1:45 — BEAT 1 CLIMAX: *"LIGHTS OUT"* (`⌥⌘L`) + LIVE SPLIT-BRAIN (`⌥⌘M`):** Quick Base 2B hijack caught by Layer-2 Send guard → **`⌥⌘L` *Lights Out* + Distil**: pitch-black screen, ONLY Plovik lit, catches IBAN drift + injection in total darkness while Phonon narrates → Judge hits `Space` to turn lights on: draft written, conflict Crimson, `Send` body-blocked! *"Blind people have driven Macs through this exact Accessibility tree for twenty years. Plov is the first AI that works the way they do."*
- **1:45–2:10 — *"ASK THE JUDGE TO CLOSE NOTES"*:** Judge hits `⌘W` on `Notes` → Plovik's tether vanishes (`Vendor record closed · Reopen to verify`). Reopen → verifies + queues PII-stripped `defer_web_search("latest ECB USD EUR reference rate")` (`0 B PII leaked`).
- **2:10–2:32 — BEAT 1B (NEW!): *"A NORMAL BERLIN TUESDAY"* (`⌘3`, STILL WI-FI OFF!):**
  - *Presenter:* **"That was the scary day. Here's a normal Berlin Tuesday."**
  - Driver hits **`⌘3`** (`Steuerbescheid_2026.pdf`) + `Fn`: *"Explain this and draft an objection."*
  - Plovik rappels onto the *Rechtsbehelfsbelehrung* → `x01` Explain Card fills & Phonon speaks: *"They want €412 more tax. To object, you have until Thursday December 24th. Reference 27/123/45678."* → Staged Reminder Card (`Deadline Thu 24 Dec · Reminder Thu 17 Dec · Tab`) → Unsent German *Einspruch* appears in Mail with **`Send`/`Senden` still body-blocked!**
  - *Presenter:* **"The model read the letter. Code did the post-2025 four-day date math. Your tax objection deadline is Christmas Eve — zero bytes left your Mac, and Send is still yours."**
- **2:32–3:05 — BEAT 2 (Online Finale — 900 B Public Fact + Vonage 2FA + Gradium Realtime):** Uplink ON (`⌥⌘P` Tier-2 Mac B relay or `⌥⌘R` 1-bar outbox) → dated ECB rate returns into BEC Mail draft + simultaneous Vonage SMS arrives → 4-digit OTP via `CGEventTap` unlocks `Send` → Gradium Realtime speaks 1.4 s wrap-up → `chDB` 2.7 ms + ClickHouse synced!
- **3:05–4:08 — BEAT 3A: DUAL-SUITE PROOF (`⌥⌘B` Bench Canvas):** Hero Suite A (7-row scoreboard + ***The Room Attacks Plov*** Run 4 + causal `[C]`/`[U]` ablation + `0.8B` cliff) **AND** Everyday Suite B (showing Base → Distil gains on German letters/contracts/invoices + honest tie on `#1 Convert` + *"~2 KB of your tax letter uploaded by Cloud vs 0 B by Plov"*) + **Aikido 0 Crit/High**.
- **4:08–4:30 — BEAT 3B: §203 StGB & `Guide Me`:** Accurate 1-sentence §203 StGB cloud-processor-chain elimination + `Guide Me` highlight-only mode.
- **4:30–4:50 — Mic-Drop Close:** Pure `#050507`, Plovik blinks once above `0 PIXELS · KERNEL SANDBOXED · HUMAN OWNS SEND`.

### 1:52 Code-Film (External USB HDMI Capture — Zero Purple Menu-Bar Icon!)
- `0:00–0:08` Raw iPhone macro Wi-Fi OFF + `lsof -i` empty
- `0:08–0:34` Unsped live BEC run + Trust X-Ray
- `0:34–0:52` **HERO SHOT:** *Lights Out* + Split-Brain Mirror + Phonon solo
- `0:52–1:06` *Judge Closes Notes* + Embodied Dignity Shield
- **`1:06–1:20` "EVERY DAY ON YOUR MAC" MONTAGE (14 s, unsped HDMI):** German *Steuerbescheid* → Christmas Eve deadline card (5 s) · Contract → cancellation reminder + §309 hint (3 s) · Receipts folder → `openpyxl` expense report fills (3 s) · Messy Downloads fly into vendor folders under per-commit `sandbox-exec`, then **`⌘Z` flies them right back** (3 s)! *VO: "Same nine tools. Every day."*
- `1:20–1:34` Act 2 Outbox/Peer dated ECB rate + Vonage + Gradium Realtime + `chDB`
- `1:34–1:46` Dual-Suite `Plov-AX-Bench` + *Room Attacks* + Aikido
- `1:46–1:52` End card + 7 partner bar

---

## 6. 5-Person Ownership Delta & Hard Binary Gates

| Owner | Core Kingdom (v3.0) | Clean v3.1 Everyday Delta (Agent-Assisted!) |
| :--- | :--- | :--- |
| **P1 (Distil ML)** | Run 1 (6-tool safety net, 17:30), Runs 3A/3B, Run 4 (*Room Attacks*), `eval/plov_bench_sim.py` | Freeze 9-tool `job_description.json` + 14-regime `config.yaml` + rules 7–11 by **19:15** → launch **Run 2 (19:30)**; add Suite B oracle! |
| **P2 (AX Cortex & Sandbox)** | `ax_helper.swift`, `server.py`, `sandbox-exec`, `chDB`, Gradium Phonon/Realtime, `SFSpeechRecognizer` | Add `D`/`F`/`X` virtual nodes + `NOW:`/`CTX:` header + local `Vision` OCR block + bilingual DE/EN `HIGH_RISK_LABELS` + `-c 3072` (~1.5 h agent work). |
| **P3 (SwiftUI & Plovik)** | `NotchPanel`, `Un-Docking Plovik`, `Lights Out`, `Trust X-Ray`, `DignityShield`, `"Plov Dev"` cert | Add `ExplainCard` (`x01`), `StagedPlanPreview` (reusing `Tab`/`hold-Space`), `⌘Z` Undo pill, and 3 new `Info.plist` TCC keys (~1 h agent work). |
| **P4 (Outbox, Everyday Executors, Room Bench & Aikido)** | `outbox_daemon.py`, Tier-2 `peerd.py`, Cloud `server/main.py`, Aikido, Room Attacks QR | Coding agents build `engine/skills/` (`date_engine.py`, `log_expense.py`, `convert.py`, `fsx.py` per-commit `.sb` + `RENAME_EXCL` + undo) & `plov-eventkit` CLI (~1 h P4 review). |
| **P5 (Captain — Fixtures, Film, Repo & Pitch)** | Fixture A & B, `Notes`, `reset-stage.sh`, `README.md`, 1:52 HDMI film, pitch, 13:30 submit | Build Fixture C (`Steuerbescheid_2026.pdf`), sample contract/receipts/Downloads folder, 60 Suite B bench episodes (agent-assisted), and 14 s film montage! |

### Five Hard Binary Gates (Zero Panic)
1. **GATE 1 — Sat 19:30 (Model Gate):** If `Qwen3.5-2B` hits `--lora`/GGUF friction on 8 GB Air → immediately promote cached dense **`Qwen3-1.7B --lora`** (or merged `2B` on a 16 GB+ Mac).
2. **GATE 2 — Sat 22:30 (9-Tool Adapter Gate):** Single Run 2 adapter promoted iff Hero $\ge$ Run 1 $- 3\text{ pp}$ & Everyday $\ge$ Base $+ 15\text{ pp}$; else dual-LoRA (`--lora run1 --lora run2`) in one `llama-server`!
3. **GATE 3 — Sun 02:00 (Everyday Live-Beat Gate):** `⌘3` German letter + contract/expense executors pass 3/3 offline end-to-end → **KEEP live beat**; else Everyday stays Bench + Film recorded clips only.
4. **GATE 4 — Sun 06:00 / 07:30 (Tier-2 Form Fill & Peer Relay Gates):** Build `#6` AcroForm live executor at 06:00 ONLY if everything above is green (else stays in Suite B eval). At 07:30, keep Mac B peer relay ONLY if 3/3 in <5 s (else flush via sandboxed `outbox` on Wi-Fi ON — all 7 partners 100% live!). Run 4 (*Room Attacks*) fires at **07:00**.
5. **GATE 5 — Sun 10:30 (Hard Code Freeze & Aikido Gate):** Tag `v1.0-demo`, **0 Critical/High Aikido findings**, unedited HDMI stage backup recorded BEFORE freeze, `1:52` code-film rendered by **12:20**, **SUBMIT by 13:30 CET**!
