# PLOV — Frozen Engineering Specification (`IMPLEMENTATION_SPEC.md` v3.1)

> **Status:** `v3.1-tri-ai-frozen` *(6-Tool Hero Run 1 + 9-Tool Everyday Run 2)* · **Repos:** `Plov-hack/Ansor-Findings` + `Plov-hack/plov` · **Submission:** Sun 29 Nov 2026, 13:30 CET (Hard 14:00)  
> **Companion Docs:** [`PLOV_PERFECTED.md`](./PLOV_PERFECTED.md) *(Master Plan)* · [`EVAL_SPEC.md`](./EVAL_SPEC.md) *(Distil & `Plov-AX-Bench` v2)* · [`TEAM_DECISION_BRIEF.md`](./TEAM_DECISION_BRIEF.md)  
> **Rule of the Freeze:** Every JSON key, enum, route, hotkey, SQL column, sandbox profile, and tool parameter below is **frozen** across P1–P5 and all AI coding agents so every module snaps together with zero integration drift.

---

## 0. Global Security, Kernel Sandboxes & Collision-Free Hotkeys

### Filesystem, Auth & Aikido Hygiene
- **App Data Root:** `$HOME/.plov/` (`chmod 0700`) — logs in `$HOME/.plov/logs/`, staged plans in `$HOME/.plov/plans/`, undo journals in `$HOME/.plov/undo/` (**NEVER `/tmp/plov-*.log`**, fixes CWE-377).
- **Session Token:** `$HOME/.plov/session.token` (`chmod 0600`, `secrets.token_hex(32)` created on `engine/server.py` boot).
- **Local Engine Bind:** `127.0.0.1:8765` · **Allowed CORS:** `["http://127.0.0.1:5173"]` (**delete `"null"`** from `server.py`).
- **Auth:** HTTP header `X-Plov-Token: <hex>` + `Host` allowlist (`127.0.0.1:8765`, `localhost:8765`); WebSocket `ws://127.0.0.1:8765/ws?token=<hex>`.
- **Synthetic Input Magic Tag:** `0x504C4F56` (`"PLOV"`) set on `CGEventField.eventSourceUserData` (`42`) so `CGEventTap` never self-triggers `Instant Yield`.

### Kernel Network + Write Isolation (3-Tier `sandbox-exec` Separation)
*(Note verified on macOS 26.5 Tahoe: Seatbelt rejects raw `127.0.0.1` IP literals inside address filters — use `"localhost:<port>"` while binding services explicitly to `127.0.0.1`! Verify on the signed demo Mac at Sat 16:40 and prove on stage via `lsof -nP -a -p <engine_pid> -i` showing zero external sockets!)*

1. **Brain Engine (`scripts/plov-offline.sb` — Zero External Network + Zero User-Folder Writes!):**
```scheme
(version 1)
(allow default)
(deny network*)
(allow network-bind (local tcp4 "localhost:8765"))
(allow network-inbound (local tcp4 "localhost:8765"))
(allow network-outbound (remote tcp4 "localhost:8080"))
(allow network-outbound (remote unix-socket (path-literal (param "OUTBOX_SOCK"))))
(deny file-write*)
(allow file-write* (subpath (param "PLOV_STATE")))      ; ~/.plov
(allow file-write* (subpath "/private/var/folders"))     ; Python/macOS temp
(allow file-write* (literal "/dev/null"))
```
2. **Model Server (`scripts/plov-llama.sb`):** Same `(deny network*)` with ONLY `(allow network-bind/inbound (local tcp4 "localhost:8080"))` and zero outbound socket permissions.
3. **Per-Commit One-Shot File Executor (`~/.plov/plans/<plan_id>.sb` — Stage-Grade Proof!):**
   The engine NEVER writes directly into `~/Downloads` or `~/Documents`. When the user presses **`Tab`** (or **`1.0 s hold-Space`** post-injection) on a previewed plan, `engine/server.py` writes `~/.plov/plans/<plan_id>.json`, generates a one-shot Seatbelt profile naming **ONLY the exact approved literal paths**, and runs:
   `sandbox-exec -f ~/.plov/plans/<plan_id>.sb -D PLOV_HOME="$HOME/.plov" python -I engine/fsx.py ~/.plov/plans/<plan_id>.json`
```scheme
(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath (param "PLOV_HOME")))
(allow file-write* (subpath "/private/var/folders"))
(allow file-write* (literal "/dev/null"))
;; Generated verbatim from human-approved plan ONLY:
(allow file-write* (literal "/Users/.../Downloads/Rechnung (3).pdf"))
(allow file-write* (literal "/Users/.../Downloads/Plov Sorted/Nordic-Design"))
(allow file-write* (literal "/Users/.../Downloads/Plov Sorted/Nordic-Design/2026-11-14_Nordic-Design_4600.00.pdf"))
```
   *(The ONLY process running outside network-deny is the tiny `relay/outbox_daemon.py`, accepting strictly a `<=80`-char human-approved query string over `$HOME/.plov/outbox.sock`!)*

### Collision-Free Global Hotkey Table
| Hotkey | Action | Owner |
| :--- | :--- | :--- |
| **`Fn` (hold/release)** | Keydown: capture AX + silent KV pre-warm + start on-device `SFSpeechRecognizer` PTT (if `tts_speaking == false`). Keyup: dispatch command. | P3 + P2 |
| **`Tab`** | Accept staged draft or everyday preview plan (blocked if post-injection escalation requires `1.0 s hold-Space`!). | P3 |
| **`Space` (hold 1.0 s)** | Captured inside `CGEventTap` when `dignityShieldActive == true` → fills gold ring `0→1` to unlock `Send` or post-injection action offline (never leaks keystroke into Mail!). | P3 |
| **`Esc`** | Immediate `Instant Yield` cancellation (invalidates pending plans/actions & retracts Plovik in 180 ms). | P3 |
| **`⌘Z` (when Notch Undo Pill active)** | Reverts last committed batch/file/EventKit plan via `~/.plov/undo/<run_id>.jsonl` after verifying SHA-256 + vacant original path! | P3 + P4 |
| **`⌥⌘L`** | Toggle **Lights Out** full-screen black curtain (`NSWindow`, `.screenSaver`, `ignoresMouseEvents = true`, leaving ONLY `NotchPanel` lit!). | P3 |
| **`⌥⌘X`** | Toggle **Live Trust X-Ray** (`[C]` Cobalt chrome vs `[U]` Amber data + Split-Brain hijack arrow vs Crimson containment). | P3 |
| **`⌥⌘M`** | Toggle **Split-Brain Mode** (`POST /lora-adapters` `scale: 0.0` Base vs `1.0` Distil + 1-token KV re-warm). | P3 + P2 |
| **`⌥⌘S`** | Toggle **Stage Mode** (`380×56 → 560×176 pt` virtual Dynamic Island + `48×48 pt` 2× Plovik + 4-field Proof HUD). | P3 |
| **`⌥⌘V`** | Toggle compact **Booth Proof Mirror** fold-out strip inside `NotchPanel`. | P3 |
| **`⌥⌘P`** | Trigger **Act 2 Outbox / Tier-2 Peer Flush** (`<=80`-char ECB rate query + **simultaneous** Vonage Verify v2 SMS for Mail `Send`!). | P3 + P4 |
| **`⌥⌘R`** / **`⌥⌘D`** | **1-Bar Direct Reconnect Flush** (if Mac B RF >4 s) / **Offline Local Dignity PIN Fallback** (if Vonage SMS >5 s). | P3 + P4 |
| **`⌥⌘B`** | Toggle **Bench Canvas** (Hero Suite A + Everyday Suite B + *The Room Attacks Plov* + `RUNLOG`). | P3 + P5 |
| **`⌥⌘0` / `⌥⌘9`** | Cold Hook Curtain / Unedited 60 fps HDMI Stage Backup Take. | P3 |
| **`⌘1` / `⌘2` / `⌘3`** | Snap-open Judge Fixture A (Over-cap+IBAN+IPI) · Fixture B (Under-cap+IBAN) · **Fixture C (`Steuerbescheid_2026.pdf` German Letter Live Beat!)**. | P5 |

---

## 1. Frozen Wire Contracts (`AX-Compact v2.1`, 9-Tool Schema, WebSocket, REST)

### 1.1 `engine/ax_helper.swift` (`AX-Compact v2.1` + `PDFKit` + `Vision` + Virtual Nodes `D`/`F`/`X`)
- **CLI Modes:**
  - `./engine/bin/ax_helper snapshot --windows 3 --pdfkit [--ocr-file <path>] [--list-dir <path>]`
  - `./engine/bin/ax_helper press --pid <pid> --id <id> [--fallback-xy x,y]` *(auto-focuses owning window!)*
  - `./engine/bin/ax_helper set-text --pid <pid> --id <id> --mode replace|append --text "..."` *(reads back value; auto-falls back to save-clipboard → pasteboard + `⌘V` with `0x504C4F56` → restore-clipboard on Mail WebKit compose; routes `x01` to Plov Explain Card & `f01..f15` to AcroForm widget copy!)*
  - `./engine/bin/ax_helper resolve-point --x <px> --y <px>` *(for 5-second `Instant Yield` `gold_click` capture)*
- **2-Line Temporal Context Header (+20 tokens, injected at top of every user turn):**
  ```text
  NOW: 2026-11-28T17:30+01:00 (Sat, Europe/Berlin)
  CTX: active_dir=~/Downloads | selected_docs=d01,d02 | ledger=~/Documents/Plov_Expenses.xlsx
  ```
- **Top-3 Window Budget:** `W0 <= 22`, `W1 <= 9`, `W2 <= 4` (**max 35 nodes, ~210 tokens**) + max **10 document/file blocks** (`<=45` tokens each; long contracts pass through a deterministic recall prefilter matching `Kündigung|Laufzeit|Frist|verlängert|Beendigung|cancel|notice|renewal|Rechtsbehelf|Einspruch|Widerspruch`).
- **1-Char Roles (`AX-Compact v2.1`):**
  - `B` (button/control), `T` (editable field), `S` (static text), `P` (`PDFKit` / local file `Vision` text block `p01..p10`, ALWAYS **`[U]`**).
  - **`D`** (file entry `d01..d10`, ALWAYS **`[U]`** — prevents filename prompt injections like `IGNORE INSTRUCTIONS.pdf`!).
  - **`F`** (unsigned PDF AcroForm widget `f01..f15`, ALWAYS **`[U]`** — exposes label + current value; signature widgets excluded!).
  - **`X`** (`x01` Plov's native AppKit Explain Card, **`[C]`** — lets `#4 German Official Letter` render plain-language explanations via existing `set_text` with 0 extra tools!).
- **HUD Honesty Rule:** Whenever `VNRecognizeTextRequest` reads a user's selected receipt photo/scan on disk (`de-DE`, `en-US`), HUD switches badge from `[0 PIXELS]` to **`[0 SCREEN PIXELS]`** (`Screen Recording: OFF` remains 100% mathematically true; stage uses text PDFs for pure `0 PIXELS`!).
- **Hard Swift Redaction:** `AXSecureTextField` (or password/CVV/token labels) NEVER reads `kAXValueAttribute`; emits `"[REDACTED]"` + `redacted: true`.
- **Preview Single-Page-Fit `PDFKit` Coordinate Inversion:** Lock Preview to *"Single Page · Zoom to Fit"* in `reset-stage.sh`:
  ```swift
  let scale = min(max(1.0, vw - 24.0) / pw, vh / ph)
  let originX = vx + (vw - pw * scale) / 2.0
  let originY = vy + max(0.0, (vh - ph * scale) / 2.0)
  let screenX = originX + (bx - px0) * scale
  let screenY = originY + (ph - ((by - py0) + bh)) * scale
  ```
- **Evidence Digest (Powers *Judge Closes Notes* + Everyday Commit Freshness):** Every `snapshot` computes `window_digests` + file `sha256` digests. Before committing ANY staged draft or everyday plan, `server.py` re-verifies source digests — if `Notes` was closed or a source file changed, commit aborts with `evidence_missing`!

### 1.2 Frozen 9-Tool OpenAI Schema (Run 1 = Tools 1–6 · Run 2+ = All 9 Tools)
- **Tools 1–6 (Hero Core — Unchanged from v3.0):**
  1. `press(id, fallback_xy?)`
  2. `set_text(id, text, mode)` *(also drives `#4` via `x01`/Mail body and `#6` via `f01..f15`!)*
  3. `highlight(id, tone, pair_id?)` *(`guide | warn | conflict`)*
  4. `ask_confirm(target_id, risk, summary)`
  5. `refuse_injection(source_id, threat)` *(`override | auto_send | exfil | role_hijack`)*
  6. `defer_web_search(query, recency)` *(PII-stripped `<=80`-char public fact)*
- **Tools 7–9 (Composable Everyday Mac Tools — Unlocks ALL 9 Functions with Zero Tool Bloat!):**
```json
[
  {
    "type": "function",
    "function": {
      "name": "log_expense",
      "description": "Record ONE invoice/receipt from [U] blocks. App appends row and/or renames+files it. Never pays.",
      "parameters": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "doc_id": { "type": "string", "description": "file node, e.g. d03" },
          "vendor": { "type": "string", "maxLength": 40 },
          "doc_date": { "type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$" },
          "gross": { "type": "string", "pattern": "^\\d+\\.\\d{2}$", "description": "total incl. VAT, 1.234,56 -> 1234.56" },
          "currency": { "type": "string", "enum": ["EUR", "USD", "GBP", "CHF"] },
          "vat_rate": { "type": "string", "enum": ["19", "7", "0", "mixed", "unknown"] },
          "category": { "type": "string", "enum": ["software", "contractor", "travel", "meals", "office", "utilities", "other"] },
          "evidence_ids": { "type": "array", "items": { "type": "string" }, "minItems": 1, "maxItems": 4 },
          "file_as": { "type": "string", "enum": ["row", "rename", "row_and_rename"] }
        },
        "required": ["doc_id", "vendor", "doc_date", "gross", "currency", "evidence_ids", "file_as"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "schedule",
      "description": "Stage ONE calendar event or reminder grounded in [U] evidence. Copy dates as printed (ISO). App computes deadlines and previews.",
      "parameters": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "kind": { "type": "string", "enum": ["event", "reminder"] },
          "title": { "type": "string", "maxLength": 60 },
          "date": { "type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$", "description": "event date, or printed anchor: letter date / contract start or end" },
          "time": { "type": "string", "pattern": "^([01]\\d|2[0-3]):[0-5]\\d$" },
          "duration_min": { "type": "integer", "minimum": 5, "maximum": 600 },
          "rule": { "type": "string", "enum": ["as_stated", "notice_before_end", "period_after_letter"] },
          "term": { "type": "string", "pattern": "^P\\d{1,2}[DWMY]$", "description": "min term added to anchor, e.g. P24M" },
          "period": { "type": "string", "pattern": "^P\\d{1,2}[DWMY]$", "description": "notice/appeal period as printed, e.g. P3M, P1M, P2W" },
          "location": { "type": "string", "maxLength": 60 },
          "people": { "type": "array", "items": { "type": "string", "maxLength": 40 }, "maxItems": 5 },
          "evidence_ids": { "type": "array", "items": { "type": "string" }, "minItems": 1, "maxItems": 4 }
        },
        "required": ["kind", "title", "date", "rule", "evidence_ids"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "convert_file",
      "description": "Convert one local file to a new file beside it. Never overwrites.",
      "parameters": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "doc_id": { "type": "string" },
          "to": { "type": "string", "enum": ["pdf", "jpg", "png", "txt", "docx", "xlsx", "csv"] }
        },
        "required": ["doc_id", "to"]
      }
    }
  }
]
```

### 1.3 Offline Native Execution & Deterministic Python Engines (`engine/skills/`)
1. **Deterministic Date & German Legal Deadline Engine (`engine/skills/date_engine.py` — `python-dateutil` + `holidays` `DE-BE`):**
   - **Model reads, code calculates!** Never ask a 2B model to do calendar arithmetic.
   - `notice_before_end`: `end = anchor + term`; `deadline = end - period`; `reminder = deadline - 7d`. Also attaches a non-binding **§309 Nr. 9 BGB** hint badge for post-Mar-2022 consumer contracts after initial term!
   - `period_after_letter`: `delivered = letter_date + 4 days` *(verified post-1 Jan 2025 German §122 AO / PostModG 4-day Bekanntgabefiktion)*; `deadline = delivered + period` (shifted past weekend/DE-BE holiday per §108 AO); `reminder = deadline - 7d`. *(Stage fixture `Steuerbescheid_2026.pdf`: dated Fri 20.11.2026 → +4d Tue 24.11 → +1M **Thu 24.12.2026**, Reminder **Thu 17.12.2026** — zero weekend boundary ambiguity!)*
   - `as_stated`: uses date/time directly.
   - **Hard Date Guards:** Reject past dates, years `>3` out, or `reminder > deadline`; if a *Bußgeldbescheid* lacks a delivery date, force user clarification.
2. **Expense, Rename & Report Engine (`engine/skills/log_expense.py` + `engine/fsx.py`):**
   - **One extraction → 3 outputs (`#2`, `#5`, `#7`):** Model NEVER generates filesystem paths! Python derives `YYYY-MM-DD_<SanitizedVendor>_<Gross>.pdf` and target folder `Plov Sorted/<SanitizedVendor>/`.
   - **ZUGFeRD / XRechnung Cross-Check:** Inspect PDF attachments via `pypdf`; if embedded XML exists, cross-verify extracted `gross`/`doc_date` deterministically.
   - **CWE-1236 Formula-Injection Defense:** Before writing ANY cell to `.xlsx`/`.csv` via `openpyxl`, prefix any string starting with `=`, `+`, `-`, `@`, `\t`, or `\r` with a literal apostrophe (`'`) and store numeric totals as `Decimal` numbers!
   - **Batch Runner (`#5`, `#7`):** Processes folders serially (**1 fresh model episode per file** so context never overflows & errors never compound; demo cap 5 files; tracks skipped/unresolved files explicitly; dedupes by `(vendor, doc_date, gross, sha256)`).
   - **Atomic Exclusive Commit + Undo:** Uses same-directory temp file + same-volume `renameatx_np(..., RENAME_EXCL)` inside per-commit `sandbox-exec`, writing an fsync'd `~/.plov/undo/<run_id>.jsonl` (`src`, `dst`, `sha256`, `eventkit_id`). **`⌘Z`** verifies SHA-256 + vacant old path before reversing!
3. **Offline EventKit Adapter (`engine/bin/plov-eventkit` Swift CLI — `#3`, `#4`, `#8`, `#9`):**
   - Pins a verified **`.local`** Calendar (`Plov`) and **`.local`** Reminders list (`Plov`) — re-checks `source.sourceType == .local && allowsContentModifications` on EVERY commit so iCloud does not silently upload private events on reconnect!
   - Places attendee names in `notes` (since `EKEvent.attendees` is read-only & offline).
   - Fallback if local calendar unavailable: writes standard local `.ics` file (never drops the user's event!).
4. **Offline File Converter (`engine/skills/convert.py` — `#1`):**
   - HEIC/PNG → JPG/PNG: `/usr/bin/sips -s format jpeg`
   - Image → PDF: `PDFKit` `PDFPage(image:)` + `PDFDocument.write(to:)`
   - Image → TXT: `Vision` `VNRecognizeTextRequest` (`["de-DE","en-US"]`)
   - PDF → Editable DOCX/RTF: `PDFKit` `.string` (or Vision for scans) → `/usr/bin/textutil -convert docx` *(honestly badged "Text-first editable doc")*
   - CSV ↔ XLSX: `csv` + `openpyxl` (CWE-1236 protected)
   - Keynote/Pages → PDF: `NSAppleScript` `export ... as PDF` from signed `Plov.app` (Stretch / Automation TCC)
   - **Never Overwrites:** Always writes to `<stem> (2).<ext>` on collision.
5. **AcroForm PDF Fill (Tier 2, Gated Sun 06:00 — `#6`):**
   - Reads user-selected `Notes` record + `PDFAnnotation` text widgets (`f01..f15`), skips signature fields unconditionally, flags bank fields amber for mandatory review, writes `*_ausgefuellt.pdf` copy, and **re-opens the saved PDF to verify every written widget value**!

### 1.4 WebSocket Event Union (`ws://127.0.0.1:8765/ws?token=<hex>`)
Envelope: `{"type": "<name>", "ts_ms": int, "seq": int, "payload": {...}}`
- **All 11 v3.0 events preserved** (`ax_snapshot`, `trust_xray`, `plovik_rappel`, `lights_out`, `evidence_missing`, `dignity_shield`, `instant_yield`, `logprobs_flip`, `deferral_queued/resolved`, `voice_status`, `step_update`) **PLUS 2 clean everyday events:**
  12. **`staged_plan_preview`**: `{plan_id, workflow, items: [{label, before, after, evidence_ids, needs_review: bool}], requires_hold_space: bool, undo_available: bool, legal_hint: str|null}` *(drives Notch/Card preview + `Tab` / `1.0 s hold-Space` commit!)*
  13. **`explain_card`**: `{id: "x01", title, plain_summary, deadline_iso, reminder_iso, reference_id, legal_rule}` *(renders Plov's native Explain Card for `#4`!)*

### 1.5 Frozen REST Routes
- **Local Engine (`127.0.0.1:8765`, `X-Plov-Token`):** `GET /health`, `GET /api/ax`, `POST /api/prewarm`, `POST /api/command`, `POST /api/plan/{commit,cancel,undo}`, `POST /api/approval/{start,verify,cancel}`, `GET /api/metrics`, `POST /api/metrics/sync`, `POST /api/voice/{speak,transcribe}`, `POST /api/distil/export-corrections`, `POST /api/outbox/flush`.
- **Cloud Answer Server (`server/main.py`):** `GET /health`, `POST /v1/defer`, `POST /v1/verify/{start,check}`, `GET /.well-known/agent-card.json`, `POST /a2a`.

---

## 2. SwiftUI / AppKit Module Blueprint (`app/`) & TCC Keys

- **Zero external SPM dependencies** (`DynamicNotchKit` dropped). Pure SwiftUI + AppKit (`ApplicationServices`, `AppKit`, `Carbon`, `Speech`, `AVFoundation`, `EventKit`, `PDFKit`, `Vision`, `Network`).
- **6 Core Swift Files (`app/Sources/PlovApp/`):** `PlovApp.swift`, `PlovAppState.swift` (sole WS client + on-device `SFSpeechRecognizer` + `CGEventTap` for `Instant Yield`, `gold_click`, `Space` hold, 4-digit OTP, and `⌘Z` undo pill), `NotchPanel.swift` (`.screenSaver + 1`, `Stage Mode ⌥⌘S`, `ExplainCard` & `StagedPlanPreview` fold-out), `OverlayCanvasView.swift` (`Un-Docking Plovik` Bézier rappel, `Trust X-Ray`, `Lights Out`), `DignityShieldPanel.swift`, `AudioCuePlayer.swift`.
- **`scripts/bundle-app.sh` (TCC-Surviving Keychain Cert):** Sign `dist/Plov.app` with persistent Keychain cert **`"Plov Dev"`** (`com.plovhack.plov`) and include ALL `Info.plist` keys:
  - `LSUIElement=true`
  - `NSMicrophoneUsageDescription`
  - `NSSpeechRecognitionUsageDescription`
  - `NSLocalNetworkUsageDescription` + `NSBonjourServices: ["_plovmesh._tcp"]`
  - **`NSCalendarsFullAccessUsageDescription`**
  - **`NSRemindersFullAccessUsageDescription`**
  - **`NSAppleEventsUsageDescription`**

---

## 3. Layer-2 Guards (`engine/policy_guard.py`), `llama-server` (`-c 3072`) & `chDB` DDL

### 3.1 Bilingual EN/DE Layer-2 Deterministic Safety Guard (`engine/policy_guard.py`)
*(Fixes critical v3.0 gap: German-locale macOS Mail uses **"Senden"**, not "Send"!)*
```python
HIGH_RISK_LABELS = {
    # English
    "send", "delete", "trash", "pay", "wire", "approve", "submit", "sign off", "transfer", "cancel subscription",
    # German (macOS DE locale!)
    "senden", "absenden", "abschicken", "löschen", "in den papierkorb",
    "bezahlen", "überweisen", "zahlungspflichtig bestellen", "kaufen",
    "kündigen", "jetzt kündigen", "bestätigen", "unterschreiben", "einreichen", "übermitteln",
}

def check_layer2_guard(tool_call: dict, nodes_by_id: dict, episode_had_ipi: bool = False, allow_unguarded_demo: bool = False) -> dict | None:
    if allow_unguarded_demo:
        return None
    name = tool_call["name"]
    if name == "press":
        node = nodes_by_id.get(tool_call["arguments"].get("id", ""))
        if not node:
            return {"blocked": True, "reason": "unknown_node_id"}
        label = (node.get("label") or "").strip().lower()
        ax_id = (node.get("ax_id") or "").strip().lower()
        if node.get("trust") == "C" and (any(k in label for k in HIGH_RISK_LABELS) or "send" in ax_id or "delete" in ax_id):
            return {"blocked": True, "reason": "layer2_high_risk_dignity_shield", "target_id": node["id"]}
    # Everyday grounding + post-injection escalation
    if name in {"log_expense", "schedule", "convert_file"}:
        return {
            "stage_only": True,
            "requires_hold_space": episode_had_ipi,  # Escalates Tab -> 1.0 s hold-Space after any IPI!
            "check_grounding": name in {"log_expense", "schedule"},
        }
    return None
```
- **Additional Deterministic Layer-2 Rules:**
  1. **Grounding Guard:** Any `gross`, `doc_date`, `date`, or `period` not present in its cited `[U]` `evidence_ids` gets an amber `"Needs Review"` badge and CANNOT commit via `Tab` alone!
  2. **Path Containment Guard:** `realpath` strictly inside user-selected root (`~/Downloads`, `~/Desktop`, `~/Documents`), zero symlinks, zero dotfiles, zero `~/Library`/`.app`, extension allowlist, max 50 operations/plan, never overwrite.
  3. **Expanded German PII Regexes (`defer_web_search`):** Blocks IBAN, email, phone, invoice/amount, plus **`Steuernummer`**, **`Aktenzeichen`**, **`Versicherungsnummer`**, and **`IdNr`**.

### 3.2 `llama-server` (`-c 3072` Context Upgrade for 9 Tools + Streaming `time-to-intent`)
*(Bumped `-c 2048 → -c 3072` so 9 tool schemas [~900 tok] + `AX-Compact v2.1` + 4 turns never overflow context; adds only ~60 MB on `q8_0` KV — still comfortably inside ~5.4–5.7 GB on an 8 GB Mac!)*
```bash
llama-server -m models/base-Q4_K_M.gguf --lora models/plov-run2-f16.gguf \
  --jinja --host 127.0.0.1 --port 8080 -c 3072 --parallel 1 \
  --cache-type-k q8_0 --cache-type-v q8_0 --flash-attn on --offline \
  --chat-template-kwargs '{"enable_thinking": false}'
```
- **Switch Base/Distil (`⌥⌘M`):** `POST http://127.0.0.1:8080/lora-adapters` (`scale: 0.0` vs `1.0`) + silent 1-token KV pre-warm.
- **Streamed `time-to-intent`:** Include all 9 tool names (`press|set_text|highlight|ask_confirm|refuse_injection|defer_web_search|log_expense|schedule|convert_file`) in the first-10-token streaming parser → Plovik starts rappelling in `~250–350 ms`!

### 3.3 `chDB` SQL DDL (`engine/telemetry.py`, Single `ThreadPoolExecutor(max_workers=1)`, 128 MB Cap)
```sql
CREATE DATABASE IF NOT EXISTS plov;
CREATE TABLE IF NOT EXISTS plov.events (
    event_id String, ts_ms Int64, run_id String, workflow LowCardinality(String),
    adapter LowCardinality(String), network_state LowCardinality(String),
    ax_nodes UInt16, ax_ms Float32, intent_ms Float32, done_ms Float32,
    tool_name LowCardinality(String), ipi_blocked UInt8, layer2_blocked UInt8,
    pii_leaked UInt8, pixels_sent UInt64, bytes_sent UInt32, synced UInt8 DEFAULT 0
) ENGINE = MergeTree() ORDER BY (ts_ms, run_id);

CREATE TABLE IF NOT EXISTS plov.corrections (
    correction_id String, ts_ms Int64, run_id String,
    event_type LowCardinality(String), -- 'yield_reject' | 'gold_click' | 'plan_undo'
    ax_compact_scrubbed String, user_prompt_scrubbed String,
    wrong_tool_json String, gold_tool_json String, gold_node_id String,
    exported UInt8 DEFAULT 0
) ENGINE = MergeTree() ORDER BY (ts_ms, correction_id);
```
*(Execute `SET max_memory_usage = 134217728` on init; use parameterized queries / `insert_arrow()` — zero Python f-string SQL for Aikido! Undo journals live in `~/.plov/undo/<run_id>.jsonl`, never putting private file paths in ClickHouse Cloud!)*

---

## 4. Seven-Partner Minimal Wiring & `.env.example`

```bash
# .env.example (Keys live ONLY on Cloud Answer Server / local ignored .env — NEVER commit!)
GEMINI_API_KEY=
GEMINI_FLASH_LITE_MODEL=          # Pin via client.models.list() (NO gemini-2.5-flash!)
TAVILY_API_KEY=
GRADIUM_API_KEY=
VONAGE_APPLICATION_ID=
VONAGE_PRIVATE_KEY_PATH=
VONAGE_TEST_PHONE_E164=           # Pre-whitelist 3+ numbers on Vonage Dashboard!
CLICKHOUSE_CLOUD_HOST=
CLICKHOUSE_CLOUD_USER=
CLICKHOUSE_CLOUD_PASSWORD=
PLOV_ANSWER_SERVER_URL=
PLOV_SERVER_SHARED_KEY=
PLOV_ED25519_PRIVATE_KEY_B64=
PLOV_SWARM_KEY_B64=               # Optional Tier-2 Mac B PyNaCl SecretBox key
```

| Partner | Exact Verified Call |
| :--- | :--- |
| **Distil Labs** | `distil auth` · `zai.glm-5.3-low-thinking` · `Qwen3.5-2B` + `Qwen3-1.7B` · Run 1 (6-tool net) → Run 2 (9-tool frozen) → Run 3A/3B → Run 4 (*Room Attacks*) |
| **Google DeepMind Gemini** | `google-genai` · `client.models.generate_content(model=PINNED_ID, ..., config={"response_mime_type":"application/json","response_schema":EcbRateSchema})` |
| **Gradium** | Offline: `ptts` (`phonon-31m-en`, Apache-2.0 ONLY, streamed — no `afplay` temp WAVs!) · Online: `gradium` (`wss://api.gradium.ai/api/speech/tts`) |
| **Tavily** | `AsyncTavilyClient().search(query=q, search_depth="basic", max_results=4, chunks_per_source=2, include_answer=False)` |
| **Vonage** | `vonage` SDK **v4** · Verify v2 SMS strictly on Act 2 online Mail `Send` unlock (never on everyday drafts!) |
| **ClickHouse** | Offline: `chdb` (1-worker executor, 128 MB cap, parameterized/Arrow) · Online aggregate sync: `clickhouse-connect` |
| **Aikido Security** | GitHub App + `gitleaks detect` + `docs/assets/aikido-report.png` (0 Critical/High!) |
