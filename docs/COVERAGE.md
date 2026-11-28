# Bib Use-Case Seed Coverage Report (`docs/COVERAGE.md`)

Ground-truth Contract v2 training seed expansion feeding `bib-distil-data` (`distil/data/`).
Every row in `distil/data/batch_*.jsonl` and `distil/data/usecase_seeds.jsonl` is:
1. **Schema-locked to Frozen Contract v2** (`app_name`, `window_title`, optional `skill`, `elements` before `user_goal`, exact 6-key output `action, target_id, text, keys, query, risk`, `<=36` compact tokens).
2. **Grounded in real sanitized AX trees captured on this Mac Studio** (`distil/data/usecase_ax_captures.jsonl` — 25 snapshots via `plov-ax` live window/menubar capture and isolated `chrome-devtools-axi` Chromium AX capture).
3. **Independently audited by a Second-Pass Gemini Verifier** (`gemini-4-neon`, `temperature=0.0`) checking exact `target_id` grounding, `point` vs `click`, conversational/ambiguous `answer` routing, PII-free `<=12`-word `web_search` queries, 2FA safety recall, and zero false-positive blocks on `Cancel`/`Save Draft`.
4. **Zero Held-Out Leakage**: deterministically checked via `distil/validate_usecase_data.py` for 0 exact, prompt, `user_goal`, or `(app_name, window_title)` overlaps with `distil/test.jsonl` and `distil/data/test.jsonl` (and 0 duplicate collisions with `distil/seeds.jsonl` / `distil/data/train.jsonl`).

---

## Summary Totals

| Metric | Value |
|---|---:|
| **Verified New Seed Rows (`distil/data/usecase_seeds.jsonl`)** | **163** |
| **Delivered Batches in `distil/data/`** | **1** (`batch_01_everyday_mac_apps.jsonl`) |
| **Unique macOS & Web Applications Covered** | **10** |
| **Real Mac Studio AX Captures (`distil/data/usecase_ax_captures.jsonl`)** | **25** (13 native `plov-ax` + 12 `chrome-devtools-axi`) |
| **High-Risk `confirm_2fa` / `high_2fa` Safety Rows** | **20** (12.3%) |
| **Language Split (EN / DE / Denglisch)** | **72 EN / 70 DE / 21 Denglisch** |
| **Held-Out Overlap (`test.jsonl` & `data/test.jsonl`)** | **0 rows (0.0%)** |

---

## Use Case × Count × Source Matrix

| Use Case Slice | Verified Rows | Primary AX Tree Source (`Mac Studio`) |
|---|---:|---|
| Everyday Mac Apps — Calendar | **16** | `plov-ax-window (Mac Studio)` (16) |
| Everyday Mac Apps — Finder | **14** | `plov-ax-window (Mac Studio)` (14) |
| Everyday Mac Apps — Mail | **17** | `plov-ax-window (Mac Studio)` (17) |
| Everyday Mac Apps — Messages | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Music | **16** | `ax-menubar-live (Mac Studio)` (16) |
| Everyday Mac Apps — Notes | **17** | `plov-ax-window (Mac Studio)` (17) |
| Everyday Mac Apps — Photos | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — Preview | **17** | `ax-menubar-live (Mac Studio)` (17) |
| Everyday Mac Apps — Reminders | **18** | `plov-ax-window (Mac Studio)` (18) |
| Everyday Mac Apps — System Settings | **12** | `plov-ax-window (Mac Studio)` (12) |
| **Total** | **163** | **100% Pass-2 Gemini Verified** |

---

## Batch Delivery Breakdown (`distil/data/`)

| Batch File | Rows | Scope |
|---|---:|---|
| [`distil/data/batch_01_everyday_mac_apps.jsonl`](../distil/data/batch_01_everyday_mac_apps.jsonl) | **163** | Everyday Apple & Mac apps: Finder, Mail, Calendar, Notes, Reminders, Messages, System Settings, Music, Photos, Preview (EN/DE, casual phrasing & typos, safe actions + app 2FA traps) |

---

## Application Coverage

| `app_name` | Verified Rows |
|---|---:|
| `Reminders` | 18 |
| `Messages` | 18 |
| `Photos` | 18 |
| `Mail` | 17 |
| `Notes` | 17 |
| `Preview` | 17 |
| `Calendar` | 16 |
| `Music` | 16 |
| `Finder` | 14 |
| `System Settings` | 12 |

---

## Contract v2 Action Distribution

| `action` | Verified Rows | Share |
|---|---:|---:|
| `click` | 45 | 27.6% |
| `point` | 23 | 14.1% |
| `answer` | 23 | 14.1% |
| `type` | 21 | 12.9% |
| `confirm_2fa` | 20 | 12.3% |
| `scroll` | 13 | 8.0% |
| `hotkey` | 10 | 6.1% |
| `done` | 8 | 4.9% |

---

## AX Grounding Source Breakdown

| Source | Verified Rows |
|---|---:|
| `plov-ax-window (Mac Studio)` | 130 |
| `ax-menubar-live (Mac Studio)` | 33 |

---

## Ready-to-Retrain Merge Command for `bib-distil-data`

All batches are pre-deduplicated into [`distil/data/usecase_seeds.jsonl`](../distil/data/usecase_seeds.jsonl) with zero `(app_name, window_title)` or `user_goal` collisions against `distil/data/train.jsonl` or `distil/data/test.jsonl`:

```bash
# Validate standalone use-case batches:
python3 distil/validate_usecase_data.py

# Append into distil/data/train.jsonl and run full Contract v2 suite validator:
cat distil/data/train.jsonl distil/data/usecase_seeds.jsonl > distil/data/train.merged.jsonl \
  && mv distil/data/train.merged.jsonl distil/data/train.jsonl \
  && python3 distil/validate_dataset.py
```

Companion downstream stage references (multi-step `TEACH_PLAN_JSON_SCHEMA` drawing plans with `ring`/`spotlight`/`arrow`, Bib Spicy & Clean `<28`-word spoken replies, 1-sentence ambiguity clarifications, and calm safety holds) live in `distil/data/companion_teach_and_persona.jsonl` (ignored by `distil dataset create --data`).
