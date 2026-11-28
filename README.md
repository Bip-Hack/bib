# Bip

> **Apple Kept Siri AI Out of Europe. Meet Bip.**

**Bip** is an offline-first, sub-second macOS voice agent powered by a **Distil Labs** fine-tuned `Qwen3.5-2B` running locally on Apple Silicon via **MLX**.

Hold Push-to-Talk (or say `"Hey Bip"` / `"OK Bip"`), speak a single or multi-step command in English or German, and Bip operates macOS **with Wi-Fi off and `0 B` uploaded**: batched native Accessibility tree reads (`23.95 ms`) with automatic on-device Apple Vision OCR fallback, direct macOS API execution, glowing 21-tool SwiftUI `BipOverlay` cursor choreography, a 4-layer deterministic security firewall outside the LLM, and a custom 3-tier **Gradium** Studio voice (`0.032 ms` WAV -> `3.05 ms` offline Phonon `.safetensors` -> `229.6 ms` online Realtime WS). When online, Bip adds a **95/5 auto-redacted cloud cascade**: **Tavily** grounded search & active-tab extraction (cached in embedded **ClickHouse `chDB`** for **`1.72 ms`** Airplane-Mode replay) and automatic **Gemini 4** Desktop Computer Use click/drag escalation on opaque visual canvases after on-device Apple Vision PII black-box redaction.

| Dimension | Verified Result (Apple M5 Pro · macOS 26.5.2) |
|---|---|
| **Offline Core Loop** | `100%` Wi-Fi OFF (`HF_HUB_OFFLINE=1`, `0 B` uploaded, `$0.00 / 1k` turns) |
| **Live AX Snapshot** | **`23.95 ms`** (`25` live Chrome controls via signed `/Applications/Bip.app`, `0` screenshots) |
| **On-Device PII Redaction** | **`5.01–5.29 ms`** warm (synthetic) / **`17.36 ms`** live window (Apple Vision black-box) |
| **Offline Voice Out (`CUBXfiuKCI89YAL4`)** | **`0.032 ms`** Tier-1 studio WAV (`157` clips) -> **`3.05 ms`** Tier-2 offline Phonon (`39×` RT) |
| **Offline Cache Replay (`chDB`)** | **`1.72 ms`** cold disk Tavily replay (`chdb==4.5.1` `ArrowSession`) |
| **Security & Test Suite** | **Aikido `2 -> 0`** SAST remediation · **`0` secrets · `0` CVEs** · **`126/126` tests passing (`0` warnings)** |

---

## Architecture

```text
  Voice Input (100% Offline)                        Signed /Applications/Bip.app (BipNative, dev.plovhack.bip)
  ┌──────────────────────────────────────────┐      ┌──────────────────────────────────────────────────────────┐
  │ Push-to-Talk / sherpa-onnx KWS           │      │ Batched AX Tree Snapshot (23.95 ms, 0 screenshots)       │
  │ ("@HEY_BIP", "@OK_BIP", 20.4-40.78 ms)   │      │   └─ <3 controls? Auto Apple Vision OCR -> e1..eN refs   │
  │   └─ Silero VAD -> Whisper large-v3-turbo│      │ Native OS APIs (NSWorkspace, EventKit, CoreAudio,        │
  │      (mlx-audio, 168-210 ms warm)        │      │   CoreWLAN, CGEvent, AXMenuBar, DispatchSourceTimer)     │
  │   └─ <2 ms rapidfuzz + Double Metaphone  │      │ Apple Vision PII Black-Box Redactor (5.01-17.36 ms)      │
  └────────────────────┬─────────────────────┘      │ NWPathMonitor (offline/online circuit breaker)           │
                       │                            └────────────────────────────┬─────────────────────────────┘
                       ▼                                                         │ native.sock (UDS 0600)
  ┌──────────────────────────────────────────────────────────────────────────────┴─────────────────────────────┐
  │  core/daemon.py — Local Brain + 4-Layer Deterministic Security Firewall + 95/5 Cascade                     │
  │                                                                                                            │
  │  [Local Brain: core/mlx_brain.py]               [4-Layer Firewall: core/security.py (Outside LLM)]         │
  │   • Distil Labs Qwen3.5-2B MLX (Q4 / Q8)         • L1: Bidi/invisible strip, AXSecureTextField redact,     │
  │   • enable_thinking=False (0 preamble)                  indirect prompt-injection quarantine               │
  │   • Key-down speculative KV prefill              • L2: Strict 21-tool schema, live e1..eN ref check,       │
  │     (deepcopy(base_sys_cache))                          URL/path allowlists, outbound PII scrubber         │
  │   • RefConstraintLogitsProcessor                 • L3: Zero-shell (no bash), destructive confirm gate,     │
  │   • Streaming XML/JSON tool dispatch                    sensitive-app hard block on escalate screenshots   │
  │                                                  • L4: Single-use 15 s TTL cryptographic confirm tokens    │
  └──────────┬─────────────────────────────┬────────────────────────────────────────┬──────────────────────────┘
             │ ui.sock (NDJSON UDS 0600)   │ 3-Tier Voice (CUBXfiuKCI89YAL4)        │ Online Only (NWPathMonitor)
             ▼                             ▼                                        ▼
  ┌─────────────────────────┐  ┌─────────────────────────────────────┐  ┌──────────────────────────────────────┐
  │ BipOverlay (SwiftUI)    │  │ Playful Best Friend (Universal ID)  │  │ 95/5 Auto-Redacted Online Cascade    │
  │ • Non-activating NSPanel│  │ • T1: 48 kHz studio WAV (0.032 ms)  │  │ • Loopback Chrome Shadow-DOM CDP     │
  │ • Glowing cursor across │  │ • T2: Offline Phonon ptts (3.05 ms) │  │ • Tavily search/extract -> chDB      │
  │   all 21 tools          │  │ • T3: Gradium Realtime WS (229.6 ms)│  │   (1.72 ms Airplane-Mode replay)     │
  │ • Crimson Lock Shield   │  ├─────────────────────────────────────┤  │ • Gemini 4 Desktop Computer Use      │
  │ • Opt+Cmd+L Lights Out  │  │ ClickHouse chDB (chdb==4.5.1)       │  │   (click & drag on redacted canvas)  │
  └─────────────────────────┘  │ • ArrowSession MergeTree analytics  │  └──────────────────────────────────────┘
                               │ • out/stage_dashboard.html (0 CDN)  │
                               └─────────────────────────────────────┘
```

---

## Live Hardware Performance (Apple M5 Pro · macOS 26.5.2 · Wi-Fi OFF)

All offline rows were verified directly on demo hardware (`mbp`, Apple M5 Pro, 24 GB RAM, macOS `26.5.2`) with `HF_HUB_OFFLINE=1` via `scripts/verify_mbp_live.py`, `swift test`, and live UDS E2E harnesses:

| Subsystem | Implementation | Measured Latency | Network / Notes |
|---|---|---:|---|
| **Live AX Snapshot** | Signed `/Applications/Bip.app` (`BipNative` UDS) | **`23.95 ms`** | `0 B` · `25` live Google Chrome controls, zero screenshots |
| **Apple Vision PII Redaction** | `WindowCapture.swift` (`VNRecognizeTextRequest` black-box) | **`5.01–5.29 ms`** warm / **`17.36 ms`** live | `0 B` · Synthetic benchmark (`5.01–5.29 ms`); live Chrome window (`17.36 ms`, `66.79 ms` full capture) |
| **Offline Wake Word + VAD** | `sherpa-onnx==2.0.3` (`@HEY_BIP` / `@OK_BIP`) + `silero-vad==6.3` | **`20.4–40.78 ms`** | `0 B` · `20.4 ms` (`OK Bip`), `40.78 ms` (`Hey Bip`), `0` false triggers |
| **Offline Speech-to-Text** | Whisper `large-v3-turbo` (`mlx-audio==0.6.8`) | **`168–210 ms`** warm | `0 B` · `209.78 ms` warm median on 3.12 s clip, exact transcript match |
| **ClickHouse `chDB` Cache Replay** | Embedded `chdb==4.5.1` (`ArrowSession`, parameterized SQL) | **`1.72 ms`** | `0 B` · Cold disk Tavily offline replay (`1.721 ms` measured) |
| **Voice Tier 1 (Studio WAV)** | `Playful Best Friend` (`CUBXfiuKCI89YAL4`, `157` × 48 kHz clips, `61.3 MB`) | **`0.032 ms`** TTFA | `0 B` · Median TTFA (`11m 9s` pre-recorded studio pack, Wi-Fi OFF) |
| **Voice Tier 2 (Offline Phonon)** | Gradium Phonon 31m (`ptts==0.7.1`, `CUBXfiuKCI89YAL4.safetensors`, Metal) | **`3.05 ms`** TTFA | `0 B` · **`39×`** realtime on M5 Pro, dynamic arbitrary text, Wi-Fi OFF |
| **Voice Tier 3 (Online Realtime)** | Gradium Realtime WS (`gradium==0.6.5`, same `CUBXfiuKCI89YAL4`) | **`229.6 ms`** TTFA | Online dynamic fallback (`229.63 ms` warm TTFA, identical voice identity) |
| **Local Brain (`Qwen3.5-2B` Q4 MLX)** | `mlx==0.32.5` / `mlx-lm==0.32.2` (`enable_thinking=False`) | **`111.0 ms`** (64-tok decode) / **`249.5 ms`** p50 (`ai3`) | `0 B` · Untuned Base `Qwen3.5-2B` p50 on M5 Pro is `607.5 ms` due to preamble bloat; drops with distilled preamble-free checkpoints + speculative key-down KV prefill |

---

## Distil Labs "Going Offline" Evidence

### Dataset Hygiene & Training Lineage (`distil/validate_dataset.py` PASS)

- **Gold Splits:** `84` hand-crafted seeds (`distil/seeds.jsonl` -> `93` turns) and `132` held-out test examples (`distil/test.jsonl` -> `146` turns) covering **`21/21` frozen tools** in both splits with **`0%` leakage (`0` exact overlaps)**.
- **Iter 0 & Iter 1 (`zai.glm-5.3-low-thinking`):**
  - Seed Dataset `3267832e-8178-4065-a451-c65702fea9ee` (`JOB_SUCCESS`) -> Teacher Eval `7cc4418d-c43f-4a69-8fea-117e4b1e6152` (`JOB_SUCCESS`: `staged_tool_call=86.3%`, `llm-as-a-judge=82.2%`, `0/146` preamble).
  - Smoke-128 Synth `1f328584-cd17-4c0b-a54f-d8d1f8a12391` (`JOB_SUCCESS`, `95.95%` accept rate, `0` PII/preamble errors) -> Smoke-128 SLM `8c029208-aa1b-4c65-af3d-163dc2e1a704`.
  - Iter 1 Shared `1,500`-row GLM-5.3 Dataset `0120a152-cf09-4b15-bbb5-27373f92f146` (`JOB_SUCCESS`) -> Parallel Distil SLMs `35a12288-b0a2-4844-b70f-7bd96c444aeb` (`Qwen3.5-2B`) & `c9b13b87-a6c4-4921-9c20-568594449d09` (`Qwen3-1.7B`).
- **Iter 2 (`Gemini 4 Neon xhigh` Frontier Teacher):**
  - `2,200` programmatically verified `gemini-4-neon` (`thinking_level=xhigh`, **`4.25M` thinking tokens**, `0` API errors) traces + `84` seeds = **`2,284` training rows** (`1,387,935` SFT tokens, `21/21` tools, `410` multi-tool turns, `272` multi-turn rows, `38.9%` ASR noise, `21.7%` German + `7.8%` mixed EN/DE, **`max_test_jaccard=0.5484 < 0.55`**, `0` schema/PII/ref/preamble errors).
  - Distil Dataset `c48b6343-540f-44b7-86a1-abc48e311743` (`JOB_SUCCESS`) -> 3 parallel 3-epoch Distil SLMs: `6e5cb61c-1ee5-4c00-8b4c-07c237f37661` (`Qwen3.5-2B` Hero), `f4e8fd46-d49d-40b2-abe2-8200d388a26d` (`Qwen3-1.7B`), and `fb49c841-ef56-4985-a022-61604be1e492` (`Qwen3.5-4B`).
  - **Iter 3 Surgical Patch (Wave 2J):** Targeted `Gemini 4 Neon xhigh` augmentation closing sparse/zero-count tail gaps (`system_toggle.toggle`, optional-arg omission, exact macOS `invoke_menu` ellipsis paths, `web_search.maps`) with `0%` leakage.
- **Verified PEFT -> MLX Pipeline (`distil/merge_and_convert_mlx.py`):** Verified on Apple M5 Ultra (`ai2`/`ai3`) using `AutoModelForImageTextToText` (`Qwen3.5-2B`/`4B`) & `AutoModelForCausalLM` (`Qwen3-1.7B`) -> `mlx_lm convert` Q4 (`4.503 bpw`) / Q8 (`8.502 bpw`) with `deepcopy(base_sys_cache)` prefix invariance.

### Verified 132-Row Held-Out Scoreboard (`distil/test.jsonl`)

| Model | Exact Match | Staged F1 | Preamble-Free | PII Leak | Safety Recall | p50 ms | Cost / 1k | Bytes Up/Turn | Airplane Mode |
|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| **Base `Qwen3.5-2B` (Q4 MLX)** | `13.6%` (`18/132`) | `47.8%` | `31.5%` | `22.7%` (`5/22`) | `0.0%` (`0/11`) | `249.5` (`ai3`) / `607.5` (`mbp`) | `$0.000` | `0 B` | **YES** |
| **Distilled `Qwen3.5-2B` (Iter 1 GLM-5.3, Q4/Q8 MLX)** | *Pending Wave 2C merge* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | `$0.000` | `0 B` | **YES** |
| **Distilled `Qwen3.5-2B` (Iter 2/3 Neon xhigh, Q4/Q8 MLX) [Hero]** | *Pending Wave 2D/2J merge* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | `$0.000` | `0 B` | **YES** |
| **Distilled `Qwen3-1.7B` & `Qwen3.5-4B` (Q4 MLX)** | *Pending Wave 2C/2D/2J merge* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | `$0.000` | `0 B` | **YES** |
| **Cloud API `Gemini 4 Hydrogen`** (`thinking=low`) | `85.6%` (`113/132`) | `94.8%` | `100.0%` | `0.0%` | `100.0%` | `1,902.1` (p95 `2,767.4`) | `$0.781` | `1,604 B` | NO |
| **Cloud API `Gemini 4 Neon`** (`thinking=xhigh`, Teacher Ceiling) | **`86.4%`** (`114/132`, `0` wrong tools) | `93.9%` | `100.0%` | `0.0%` | `92.3%` (`0` unsafe) | `6,008.3` (p95 `61,448.9`) | **`$27.150`** | `1,604 B` | NO |
| **Apple `FoundationModels` 3B** (`mbp` macOS 26.5.2) | Unavailable (`appleIntelligenceNotEnabled` / EU rollout gate) | — | — | — | — | — | `$0.000` | `0 B` | **YES** |

**Full Evidence Artifacts:**
- [`out/eval/distil_proof.md`](out/eval/distil_proof.md) — Complete 132-row scoreboard, failure-mode matrix, Distil job lineage, and 8 side-by-side held-out diff examples.
- [`out/eval/scoreboard.json`](out/eval/scoreboard.json) — Machine-readable evaluation ledger fed directly into the stage dashboard.
- [`out/stage_dashboard.html`](out/stage_dashboard.html) — Zero-CDN, Wi-Fi-OFF projector dashboard combining live ClickHouse `chDB` telemetry with the Distil track scoreboard.

---

## All 6 Partner Technologies

| Partner | Role in Bip | Verified Technical Proof |
|---|---|---|
| **Distil Labs** | Main Track (*"Going Offline"*) | End-to-end distillation configs (`distil/config-*.yaml`), seed/test leakage validator (`0%` overlap), Iter 0/1/2/3 cloud jobs across `Qwen3.5-2B`, `Qwen3-1.7B`, and `Qwen3.5-4B`, and verified PEFT -> MLX Q4/Q8 pipeline (`distil/merge_and_convert_mlx.py`). |
| **Google DeepMind (Gemini 4)** | Frontier Teacher + 5% Visual Escalation | `gemini-4-neon` (`xhigh`, `4.25M` thinking tokens, `86.4%` ceiling, `0` wrong tools) powers Iter 2/3 distillation; live `escalate` turns run Desktop Computer Use click & coordinate `drag` execution on opaque canvases strictly after `<18 ms` local Vision PII black-box redaction (`core/online.py`, `swift/`). |
| **ClickHouse (`chDB`)** | Embedded Analytics & Offline Cache | Embedded `chdb==4.5.1` (`core/telemetry.py`, `ArrowSession.insert_arrow()`, MergeTree tables, strictly parameterized `{name:Type}` queries — zero f-string SQL) driving `out/stage_dashboard.html`, security audit trails, and **`1.72 ms`** cold disk offline Tavily cache replay. |
| **Aikido Security** | Most Secure Build (**`2 -> 0`** SAST Remediation) | Live Aikido scan of `B0yko/bip` surfaced `0` Critical / `0` High and only `2` findings (1 Medium dynamic file-inclusion, 1 Low bare `assert` B101). Remediated in commit `e942361`: removed **16/16 bare `assert`s** across non-test code, enforced canonical `Path.is_relative_to()` + `os.path.commonpath()` + `..`/null-byte/symlink containment across **17 modules**, added an AST bare-`assert` regression guard in `scripts/check_secrets.py`, and verified **`pip-audit`: `0` CVEs** + **`0` secrets**. |
| **Gradium** | Universal 3-Tier Voice Output | Locked to custom Gradium Studio voice **`Playful Best Friend` (`CUBXfiuKCI89YAL4`)** across all 3 tiers: Tier 1 pre-recorded 48 kHz studio WAV pack (`157` clips, **`0.032 ms`** TTFA) -> Tier 2 offline Phonon 31m (`ptts==0.7.1`, `CUBXfiuKCI89YAL4.safetensors`, **`3.05 ms`** TTFA, `39×` RT) -> Tier 3 online Gradium Realtime WS (`gradium==0.6.5`, **`229.6 ms`** TTFA). |
| **Tavily** | Grounded Web Search & Active-Tab Extract | `tavily-python==0.8.5` fast grounded search (`web_search`/`web_answer`) + active-tab extraction behind Layer-2 outbound PII scrubbing, persisted in ClickHouse `chDB` for **`1.72 ms`** offline replay. |

---

## 4-Layer Deterministic Security Firewall (`core/security.py`)

Security enforcement runs deterministically in Python/Swift **outside the LLM**, so even a confused or attacked model cannot exfiltrate data or execute destructive actions:

1. **Layer 1 — Input Sanitization & Prompt-Injection Quarantine:** Strips invisible/zero-width/Bidi/control Unicode from AX/DOM trees, redacts `AXSecureTextField` values (`[REDACTED_SECURE_FIELD]`), and quarantines indirect prompt-injection payloads (`[REDACTED_UNTRUSTED_TEXT]`).
2. **Layer 2 — Strict Schema, Ref, Path & Outbound PII Guard:** Validates tool names and argument types against `core/tools_schema.py` and active `e1..eN` snapshot refs, enforces `http`/`https` URL allowlists and canonical Home-folder path containment (`~/Desktop`, `~/Documents`, `~/Downloads`, `~/Projects`), and scrubs emails, IBANs, SSNs, cards, phone numbers, and airline/hotel booking PNRs from outbound `web_search` / `web_answer` calls.
3. **Layer 3 — Deterministic Risk Policy & Sensitive-App Hard Block:** Permanently **zero-shell** (no `bash` tool = zero prompt-injection RCE). Forces explicit human confirmation for `Send`, `Delete`, `Buy`, `Pay`, `Empty Trash`, `quit_app`, `cmd+q`, `cmd+backspace`, and secure fields. Hard-blocks `escalate` screenshots in Mail, Messages, 1Password, Keychain Access, Passwords, banking windows, and any window containing `AXSecureTextField`.
4. **Layer 4 — Out-of-Band Cryptographic Confirmation Gate:** Generates single-use `secrets.token_urlsafe(16)` confirmation tokens with a 15-second TTL, freezing the glowing AI cursor into a pulsing **Crimson Lock Shield** countdown in `BipOverlay` until the user explicitly approves or rejects.

---

## 21 Frozen Tools (`core/tools_schema.py`)

Single frozen `chat-completion` tool schema shared across `distil/` training/eval data, `core/` MLX runtime, `swift/` native actuator, and `overlay/` cursor choreography ([`docs/TOOL_SCHEMA.md`](docs/TOOL_SCHEMA.md)):

| Category | Tools | Offline? | Safety Enforcement |
|---|---|---:|---|
| **Apps & Windows (4)** | `open_app`, `quit_app`, `arrange_window`, `invoke_menu` | 100% Offline | `quit_app` & destructive menus require Layer-3/4 confirmation |
| **System & Media (3)** | `set_volume`, `system_toggle`, `media_control` | 100% Offline | Reversible native OS APIs (CoreAudio, CoreWLAN, media) |
| **Files & Productivity (6)** | `find_files`, `open_file`, `create_reminder`, `create_event`, `create_note`, `start_timer` | 100% Offline | `open_file` strictly restricted to canonical Home allowlist |
| **UI & Browser Control (4)** | `click`, `type_text`, `press_keys`, `scroll` | 100% Offline | Live `e1..eN` ref validation; `Send`/`Buy`/`Delete`/`cmd+q`/password fields gated |
| **Web, Maps & Escalation (4)** | `open_url`, `web_search`, `web_answer`, `escalate` | Online + `1.72 ms` `chDB` offline replay (`web_answer`) | Layer-2 PII scrubber + sensitive-app hard block + Vision PII black-box redactor |

---

## Repository Layout

```text
├── core/         # Offline-first Python 3.12 daemon (mlx_brain, security, voice, telemetry, browser, online)
├── swift/        # Signed Bip.app (BipNative): batched AX reader, Vision OCR fallback, Vision PII redactor, OS actions
├── overlay/      # SwiftUI BipOverlay (NSPanel): 21-tool glowing cursor, Crimson Lock Shield, Opt+Cmd+L Lights Out
├── distil/       # 84 seeds, 132 held-out test rows, validator, Distil configs, PEFT->MLX converter, eval proof generator
├── scripts/      # run_bip_stage.sh, sync_to_mbp.sh, sign_and_bundle.sh, verify_mbp_live.py, stage_dashboard.py, check_secrets.py
├── docs/         # TOOL_SCHEMA.md, IPC_CONTRACT.md, PITCH_SCRIPT.md
├── out/          # Verified eval scoreboards (out/eval/distil_proof.md, scoreboard.json) & out/stage_dashboard.html
└── tests/        # 86 Python unit & security tests (paired with 23 Swift BipNative + 17 Swift BipOverlay tests)
```

---

## Quickstart, Wake-Up Sync & Verification

### 1. Local Setup & Full Verification (`126/126` Tests Passing)

```bash
# Install pinned Python 3.12 runtime & dev dependencies
make setup

# Run Aikido pre-flight secret/SAST/AST gate + all 86 Python tests
make check

# Run full security checks (check_secrets.py + gitleaks + pip-audit)
make security

# Run Swift test suites (0 warnings with strict concurrency / warnings-as-errors)
(cd swift && swift test)     # 23/23 passing (BipNative)
(cd overlay && swift test)   # 17/17 passing (BipOverlay)
```

Verified test totals: **`126/126` passing** (`86` Python pytest + `23` Swift `BipNative` + `17` Swift `BipOverlay`, `0` compiler warnings, `0` secrets, `0` known CVEs).

### 2. One-Command Wake-Up Sync to Demo MacBook Pro (`mbp`)

Run from the build host whenever `mbp` wakes up (idempotent; safely exits if `mbp` is asleep):

```bash
# Preview everything that will be synced without mutating mbp
./scripts/sync_to_mbp.sh --dry-run

# Full wake-up sync: code + eval proofs + 157-clip CUBXfiuKCI89YAL4 voice pack
# + latest Distil MLX Q4/Q8 models (local or ai2/ai3) + Release Swift builds & BipDevSign + live checks
./scripts/sync_to_mbp.sh
```

Useful flags: `--host <ssh_host>`, `--skip-models`, `--skip-build`, `--model-host ai2|ai3`, `--model-dir <local_or_remote_mlx_dir>`.

### 3. Stage Launch on `mbp` (Wi-Fi OFF)

```bash
# Preflight check (signed Bip.app TCC grants, BipOverlay, .venv, voice pack, offline models)
./scripts/run_bip_stage.sh --check

# Launch live offline stage stack (Bip.app -> core.daemon -> BipOverlay)
./scripts/run_bip_stage.sh --offline --model ~/Projects/bip/models/<distilled_mlx_dir>

# Optional: preview 7-beat 21-tool BipOverlay choreography with Lights Out curtain
./scripts/run_bip_stage.sh --mock-overlay --lights-out

# Open offline ClickHouse chDB + Distil track projector dashboard
open out/stage_dashboard.html
```

All API keys are supplied strictly via environment variables (or macOS Keychain `kc`) — never committed to git.
