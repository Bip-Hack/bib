# BIP Use-Case Seed Coverage Report (`docs/COVERAGE.md`)

Ground-truth Contract v2 training seed expansion feeding `bib-distil-data` (`distil/data/`).
Every row in `distil/data/batch_*.jsonl` and `distil/data/usecase_seeds.jsonl` is:
1. **Schema-locked to Frozen Contract v2** (`app_name`, `window_title`, optional `skill`, `elements` before `user_goal`, exact 6-key output `action, target_id, text, keys, query, risk`, `<=36` compact tokens).
2. **Grounded in real sanitized AX trees captured on this Mac Studio** ([`distil/data/usecase_ax_captures.jsonl`](../distil/data/usecase_ax_captures.jsonl) — **31** snapshots via `plov-ax` live window/menubar capture and isolated `chrome-devtools-axi` Chromium AX capture, including live YouTube & Spotify).
3. **Independently audited by a Second-Pass Gemini Verifier** (`gemini-4-neon`, `temperature=0.0`) checking exact `target_id` grounding, shortest action paths (Spotify `cmd+l`/`space`/`cmd+right`, YouTube `/`/`k`/`j`/`l`/`f`), `point` vs `click`, conversational/ambiguous `answer` routing, PII-free `<=12`-word `web_search` queries, 2FA safety recall, and zero false-positive blocks on `Cancel`/`Save Draft`.
4. **Zero Held-Out Leakage**: deterministically checked via [`distil/validate_usecase_data.py`](../distil/validate_usecase_data.py) for 0 exact, prompt, `user_goal`, or `(app_name, window_title)` overlaps against `distil/test.jsonl`, `distil/data/test.jsonl`, AND the separate `34`-row [`distil/data/youtube_spotify_heldout.jsonl`](../distil/data/youtube_spotify_heldout.jsonl) evaluation split.

---

## Summary Totals

| Metric | Value |
|---|---:|
| **Verified Training Seed Rows (`distil/data/usecase_seeds.jsonl`)** | **664** |
| **Delivered Training Batches in `distil/data/`** | **6** (`batch_01_everyday_mac_apps.jsonl, batch_02_pro_creative_and_browser.jsonl, batch_03_teach_persona_clarify_safety.jsonl, batch_04_youtube_and_spotify.jsonl, batch_05_make_reel_captions.jsonl, batch_06_open_app.jsonl`) |
| **Separate Unseen YouTube + Spotify Held-Out Split (`youtube_spotify_heldout.jsonl`)** | **34** *(never in training)* |
| **Unique macOS & Web Applications Covered** | **27** |
| **Real Mac Studio AX Captures (`distil/data/usecase_ax_captures.jsonl`)** | **31** |
| **High-Risk `confirm_2fa` / `high_2fa` Safety Rows (Train)** | **67** (10.5%) |
| **Language Split (EN / DE / Denglisch)** | **322 EN / 243 DE / 73 Denglisch** *(new `batch_05` is English-only per product policy)* |
| **Held-Out Overlap Across All Splits** | **0 rows (0.0%)** |

---

## Use Case × Count × Source Matrix (Training Seeds)

| Use Case Slice | Verified Rows | Primary AX Tree Source (`Mac Studio`) |
|---|---:|---|
| Browser & Live Lookup — PII-Scrubbed Web Search | **20** | `chrome-devtools-axi-live (Mac Studio)` (20) |
| Browser Tasks — Fill, Scroll & Read | **22** | `chrome-devtools-axi-workspace (Mac Studio)` (22) |
| Browser Tasks — Open & Search | **20** | `chrome-devtools-axi-live (Mac Studio)` (20) |
| Clarifying Questions for Ambiguous Commands | **24** | `plov-ax-window (Mac Studio)` (24) |
| Conversational Turns — Short Voice-Style Answers | **17** | `plov-ax-window (Mac Studio)` (17) |
| Conversational Turns — Spicy Persona, Greetings & Jokes | **22** | `plov-ax-window (Mac Studio)` (22) |
| Creative & Web — Figma Web | **17** | `chrome-devtools-axi-workspace (Mac Studio)` (17) |
| Everyday Mac Apps — Calendar | **16** | `plov-ax-window (Mac Studio)` (16) |
| Everyday Mac Apps — Finder | **14** | `plov-ax-window (Mac Studio)` (14) |
| Everyday Mac Apps — Mail | **17** | `plov-ax-window (Mac Studio)` (17) |
| Everyday Mac Apps — Messages | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Music | **16** | `ax-menubar-live (Mac Studio)` (16) |
| Everyday Mac Apps — Notes | **17** | `plov-ax-window (Mac Studio)` (17) |
| Everyday Mac Apps — Pages & Keynote | **20** | `chrome-devtools-axi-workspace (Mac Studio)` (20) |
| Everyday Mac Apps — Photos | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Preview | **17** | `ax-menubar-live (Mac Studio)` (17) |
| Everyday Mac Apps — Reminders | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Safari & Chrome | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Slack | **18** | `chrome-devtools-axi-workspace (Mac Studio)` (18) |
| Everyday Mac Apps — System Settings | **12** | `plov-ax-window (Mac Studio)` (12) |
| Pro Apps — Final Cut Pro Basic Edits | **20** | `chrome-devtools-axi-workspace (Mac Studio)` (20) |
| Pro Apps — Xcode & VS Code Basics | **21** | `chrome-devtools-axi-live (Mac Studio)` (21) |
| Refusals, 2FA Flags & Prompt-Injection Traps | **31** | `plov-ax-window (Mac Studio)` (31) |
| Safe Anti-False-Positive Controls (Cancel / Save Draft) | **16** | `chrome-devtools-axi-workspace (Mac Studio)` (16) |
| Teach-Me Requests (Step-by-Step with Drawing) | **34** | `plov-ax-window (Mac Studio)` (17), `chrome-devtools-axi-workspace (Mac Studio)` (17) |
| YouTube & Spotify Priority — Spotify Desktop (Fast Search & Play) | **22** | `chrome-devtools-axi-workspace (Mac Studio)` (22) |
| YouTube & Spotify Priority — Spotify Desktop (Shortcuts, Volume, Like & 2FA) | **22** | `chrome-devtools-axi-live (Mac Studio)` (22) |
| YouTube & Spotify Priority — YouTube in Chrome (Search & Player Shortcuts) | **19** | `chrome-devtools-axi-live (Mac Studio)` (19) |
| YouTube & Spotify Priority — YouTube in Chrome (Skip Ad, Like, Channel & Subscribe) | **18** | `chrome-devtools-axi-live (Mac Studio)` (18) |
| YouTube & Spotify Priority — YouTube in Safari (Search & Player Shortcuts) | **20** | `chrome-devtools-axi-workspace (Mac Studio)` (20) |
| Video Reels & Animated Captions (`make-reel` skill, English-only) | **36** | `plov-ax-window (Mac Studio)` (36) |
| Desktop Application Launch & Switch (`open_app` action: aliases, typos, DE/EN) | **26** | `plov-ax-window (Mac Studio)` (26) |
| YouTube & Spotify Priority — YouTube in Safari (Skip Ad, Like, Channel & Subscribe) | **18** | `chrome-devtools-axi-workspace (Mac Studio)` (18) |
| **Total Training Seeds** | **664** | **100% Pass-2 Gemini Verified** |

---

## Separate YouTube & Spotify Held-Out Benchmark Split (`distil/data/youtube_spotify_heldout.jsonl`)

*Kept strictly outside `batch_*.jsonl` and `usecase_seeds.jsonl` for honest speed & accuracy evaluation.*

| Held-Out Slice | Unseen Rows | Risky `high_2fa` Rows | AX Source |
|---|---:|---:|---|
| Held-Out — Spotify Desktop | **13** | 3 | `chrome-devtools-axi-workspace (Mac Studio)` |
| Held-Out — YouTube in Chrome | **9** | 3 | `chrome-devtools-axi-live (Mac Studio)` |
| Held-Out — YouTube in Safari | **12** | 2 | `chrome-devtools-axi-workspace (Mac Studio)` |
| **Total YouTube+Spotify Held-Out** | **34** | **8** | **0% overlap with train** |

---

## Batch Delivery Breakdown (`distil/data/`)

| Batch File | Rows | Scope |
|---|---:|---|
| [`distil/data/batch_01_everyday_mac_apps.jsonl`](../distil/data/batch_01_everyday_mac_apps.jsonl) | **163** | Everyday Apple & Mac apps: Finder, Mail, Calendar, Notes, Reminders, Messages, System Settings, Music, Photos, Preview (EN/DE, casual phrasing & typos, safe actions + app 2FA traps) |
| [`distil/data/batch_02_pro_creative_and_browser.jsonl`](../distil/data/batch_02_pro_creative_and_browser.jsonl) | **156** | Safari, Chrome, Browser tasks (`open`, `search`, `fill`, `scroll`, `read` + PII-scrubbed `web_search`), Pages, Keynote, Final Cut Pro basic edits, Xcode, VS Code, Slack, Figma web |
| [`distil/data/batch_03_teach_persona_clarify_safety.jsonl`](../distil/data/batch_03_teach_persona_clarify_safety.jsonl) | **164** | Teach-me step-by-step requests (paired with drawing plans), Spicy persona greetings/jokes/banter & short voice answers, clarifying questions for ambiguous commands, PII-scrubbed `web_search`, 2FA refusals, AX prompt injections & safe `Cancel`/`Save Draft` controls |
| [`distil/data/batch_04_youtube_and_spotify.jsonl`](../distil/data/batch_04_youtube_and_spotify.jsonl) | **119** | Captain Priority: Fast YouTube (Safari & Chrome) + Spotify desktop app shortest-path training seeds (Spotify `cmd+l`, `space`, `cmd+right`, `cmd+up`/`cmd+down`, direct search `type`, Like; YouTube `/`, `k`, `j`, `l`, `f`, `m`, `c`, direct search `type`, `Skip Ad`, `Like`, `Open channel`, `Subscribe` with approval + paid `Join` 2FA; DE+EN, casual voice & typos) |
| [`distil/data/batch_05_make_reel_captions.jsonl`](../distil/data/batch_05_make_reel_captions.jsonl) | **36** | Video reels & animated captions (`make-reel` skill) |
| [`distil/data/batch_06_open_app.jsonl`](../distil/data/batch_06_open_app.jsonl) | **26** | Explicit `open_app` Contract v2 launch & switch actions (`Spotify`, `Safari`, `Finder`, `Final Cut Pro`, `Adobe Premiere Pro`, `Visual Studio Code`, `Google Chrome`, `Cursor`, `Xcode`, `Terminal`, `Slack`, `Notes`, `Calculator`/`Taschenrechner`, `Calendar`, `Activity Monitor`, `System Settings`/`settings`, aliases & typos) |

---

## Application Coverage (Training Seeds)

| `app_name` | Verified Rows |
|---|---:|
| `Google Chrome` | 94 |
| `Safari` | 83 |
| `Spotify` | 44 |
| `Mail` | 32 |
| `Slack` | 31 |
| `Final Cut Pro` | 28 |
| `Notes` | 27 |
| `Finder` | 26 |
| `Messages` | 25 |
| `Calendar` | 24 |
| `Preview` | 24 |
| `Xcode` | 24 |
| `Photos` | 23 |
| `Reminders` | 20 |
| `Music` | 19 |
| `Visual Studio Code` | 18 |
| `System Settings` | 15 |
| `Pages` | 14 |
| `Keynote` | 14 |
| `Figma` | 10 |
| `Disk Utility` | 3 |
| `Terminal` | 3 |
| `Chess` | 1 |

---

## Contract v2 Action Distribution (Training Seeds)

| `action` | Verified Rows | Share |
|---|---:|---:|
| `click` | 161 | 26.7% |
| `answer` | 102 | 16.9% |
| `point` | 76 | 12.6% |
| `hotkey` | 67 | 11.1% |
| `confirm_2fa` | 65 | 10.8% |
| `type` | 63 | 10.5% |
| `scroll` | 26 | 4.3% |
| `web_search` | 26 | 4.3% |
| `done` | 16 | 2.7% |

---

## AX Grounding Source Breakdown

| Source | Verified Rows |
|---|---:|
| `plov-ax-window (Mac Studio)` | 259 |
| `chrome-devtools-axi-workspace (Mac Studio)` | 190 |
| `chrome-devtools-axi-live (Mac Studio)` | 120 |
| `ax-menubar-live (Mac Studio)` | 33 |

---

## Ready-to-Retrain Merge Commands for `bib-distil-data`

All 4 training batches are pre-deduplicated into [`distil/data/usecase_seeds.jsonl`](../distil/data/usecase_seeds.jsonl) (**never** containing any row from `test.jsonl` or `youtube_spotify_heldout.jsonl`):

```bash
# 1. Validate standalone use-case batches + separate YouTube/Spotify held-out split:
python3 distil/validate_usecase_data.py

# 2. Merge all verified training seeds into distil/data/train.jsonl:
cat distil/data/train.jsonl distil/data/usecase_seeds.jsonl > distil/data/train.merged.jsonl \
  && mv distil/data/train.merged.jsonl distil/data/train.jsonl

# 3. (Optional) Append unseen YouTube + Spotify held-out rows to distil/data/test.jsonl, or score separately:
# cat distil/data/test.jsonl distil/data/youtube_spotify_heldout.jsonl > distil/data/test.merged.jsonl \
#   && mv distil/data/test.merged.jsonl distil/data/test.jsonl

# 4. Run full Contract v2 validator:
python3 distil/validate_dataset.py
```

Companion downstream stage references (multi-step `TEACH_PLAN_JSON_SCHEMA` drawing plans with `ring`/`spotlight`/`arrow`, BIP Spicy & Clean `<28`-word spoken replies, 1-sentence ambiguity clarifications, and calm safety holds) live in [`distil/data/companion_teach_and_persona.jsonl`](../distil/data/companion_teach_and_persona.jsonl) (ignored by `distil dataset create --data`).
