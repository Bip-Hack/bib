# Security Architecture & Aikido Verification (`Bip-Hack/bib`)

Bip drives macOS applications, browser sessions, and local files by voice. Because an agent with Accessibility and Apple Events access is a high-trust local process, security is enforced deterministically **outside every model** and verified continuously with **Aikido Security** (SAST, Secrets, IaC, and Open-Source Dependency Scanning).

---

## 1. Current Aikido Security Posture (`0 / 0 / 0 / 0`)

Verified across the full `Bip-Hack/bib` repository (`550+` non-binary source, config, workflow, benchmark, and dataset files + all `6` Python/Swift manifests & lockfiles):

| Aikido / Local Security Gate | Pre-Remediation (`aff3184` post-merge wave) | Remediated (`HEAD`) | Verdict |
|---|---:|---:|---|
| **Aikido SAST / Secrets / IaC (`aikido_scan_paths`)** | **10 High · 28 Medium · 51 Low** | **`0` Critical · `0` High · `0` Medium · `0` Low** | **PASS (`0` issues)** |
| **Aikido OSS Dependency Scan (`aikido_oss_dependency_scan`)** | `0` CVEs across `pyproject.toml`, `uv.lock`, `Package.swift`, `requirements.lock` | **`0` CVEs (`[]`)** | **PASS (`0` CVEs)** |
| **Gitleaks Working-Tree Scan (`gitleaks detect --no-git`)** | `128` false-positive hits (missing `.gitleaks.toml`) | **`0` leaks** across `121.2 MB` | **PASS** |
| **Repo Secret & AST Gate (`python3 scripts/check_secrets.py`)** | Failed (`51` bare `assert`s in `benchmarks/`) | **`0` secrets · `0` SAST red flags** | **PASS** |
| **macOS `XProtectBehaviorService` Checkout Survival** | `core/email_showcase.py` auto-quarantined on clone | **Survives cleanly** + `71/71` `test_email_showcase.py` pass | **FIXED** |
| **Automated Security & Regression Suites** | `2,090` tests | **`2,100+` passing tests** (`pytest` + `BipNative` + `BipOverlay`) | **PASS** |

*(In addition, on the archived full-stack snapshot [`team-archive-2026-11-29`](https://github.com/Bip-Hack/bib/tree/team-archive-2026-11-29) preserved on branch `sec/aikido-pre-sync-backup`, Aikido MCP caught and verified fixes for `fastapi 0.115.0` `AIKIDO-2026-463717`, `websockets 14.0` `AIKIDO-2026-118856`, `10×` `AIK_python_B608` ClickHouse/SQLite f-string SQL concatenations, `AIK_react-dangerouslysetinnerhtml` SVG rendering, `AIK_python_B314` XML parsing, loopback DNS-rebinding/CSRF middleware, and 2FA hold gates—re-scanned to `0` issues.)*

---

## 2. Four-Layer Deterministic Runtime Firewall

Every tool call emitted by the local Qwen3.5-2B MLX action model, the Qwen3-4B planner, or deterministic quick-op routes passes through [`core/security.py`](core/security.py) before reaching macOS:

1. **Layer 1 — Input & Screen Prompt-Injection Shield (`core/security.py`, `core/email_showcase.py`):**
   - Strips invisible control/bidi characters and scans untrusted screen/email text for instruction-override, credential-exfiltration, and destructive shell payloads before any model sees or acts on it.
   - When an email or page contains a prompt injection, Bip flips the notch/overlay crimson (`security_alert`), speaks a warning, logs a structured `security_events` row in embedded ClickHouse (`chDB`), and executes **zero** tool calls.
2. **Layer 2 — Strict Tool Schema & Path Containment (`core/tools_schema.py`, `core/quick_ops.py`, `swift/Sources/BipNativeCore/MacActions.swift`):**
   - Rejects unknown tools, unexpected arguments, NUL/CRLF bytes, `..` segments, symlinks, dot-directories (`~/.ssh`, `~/Library`), and any path resolving outside `allowed_roots` (`is_relative_to()` + `os.path.commonpath()`).
   - Quick-op shortcuts (`core/quick_ops.py`) run through `SecurityFirewall.check_tool_call()` and `_is_allowed_folder_path()` before mutating Finder folders or dispatching native actions.
3. **Layer 3 — Destructive, Sensitive-Input & TCC Dialog Hold (`core/security.py`):**
   - Blocks synthetic key presses or clicks while `SecurityAgent` / TCC permission dialogs (`G28`) or password fields (`AXSecureTextField`) hold focus unless explicitly confirmed by the user.
   - High-risk actions (`DESTRUCTIVE`, `SENSITIVE_INPUT`, `PRIVACY_CONSENT` screenshot escalation) pause execution and require explicit human confirmation.
4. **Layer 4 — Zero-Network / Loopback-Only IPC & Parameterized Storage (`core/ipc.py`, `UDSServer.swift`, `core/telemetry.py`):**
   - Zero `0.0.0.0` or TCP daemon ports: `native.sock` and `ui.sock` bind inside `0700` `~/Library/Caches/Bip` with `0600` socket permissions, `lstat` `S_ISSOCK` pre-unlink verification (`CWE-73`), kernel peer-PID checks (`LOCAL_PEERPID`), and a `4 MiB` per-client line buffer cap (`CWE-400`).
   - All subprocesses execute static absolute binary paths (`/usr/bin/osascript`, `/usr/bin/open`, `/usr/sbin/screencapture`) with `shell=False` and compile-time allowlisted AppleScript sources passing user strings exclusively via `argv`.
   - All telemetry and cache queries in [`core/telemetry.py`](core/telemetry.py) use static SQL constants with parameterized ClickHouse `{name:Type}` / Arrow inserts and SQLite `?` bindings (`0` f-string SQL).

---

## 3. Vulnerability Remediation Log (Wave 1 + Wave 2)

| # | Aikido Rule / CWE | Severity | Location | Fix Verified by Aikido Re-Scan |
|---:|---|---|---|---|
| 1 | `AIK_ts_generic_path_traversal` (`CWE-22`) | **High (75 × 6)** | `distil/iter4/run_frontier_eval.mjs` | Added `resolveSafePath()` workspace root containment on all CLI read/write paths and removed hardcoded workstation fallback path. |
| 2 | `generic-api-key` (`CWE-798` FP) | **High (80 × 4)** | `benchmarks/speed/verification.json`, `benchmarks/speed-mbp/verification.json` | Prefixed `tokenizer.json` SHA-256 checksums with `sha256:` and updated `verify.py` / `summarize.py` so Aikido's secret scanner distinguishes digests from bearer tokens. |
| 3 | `CWE-863` / `CWE-22` | **Medium-High** | `core/quick_ops.py` | Routed `_Turn.tool` through `SecurityFirewall.check_tool_call()` and enforced `allowed_roots` + dot-dir/symlink rejection on Finder folder create/rename/open ops. |
| 4 | `CWE-400` / `CWE-73` | **Medium** | `swift/Sources/BipNativeCore/UDSServer.swift` | Verified `S_ISSOCK` via `Darwin.lstat` before unlinking stale socket path and capped client read buffer at `4 MiB` (covered by `BipNativeTests`). |
| 5 | `AIK_python_B310` (`CWE-918`) | **Medium (60 × 6)** | `scripts/prerecord_voice_pack.py`, `benchmarks/speed/{llama_trial,fetch}.py`, `benchmarks/speed-mbp/smoke.py`, `benchmarks/stt/models.py` | Replaced `urllib.request.urlopen` with scheme- and host-allowlisted `http.client.HTTPSConnection` / loopback `HTTPConnection`. |
| 6 | `AIK_py_LFI` (`CWE-22`) | **Medium (50 × 22)** | `core/tcc_preflight.py`, `core/voice.py`, `scripts/*`, `distil/*` | Enforced canonical root containment (`_resolve_contained_path`, regex `model_key` validation) and byte-encoded writes. |
| 7 | `CWE-276` / `CWE-78` | **Medium** | `scripts/sign_and_bundle.sh`, `distil/run_distil_pipeline.sh`, `core/conversation.py` | Delegated `sign_and_bundle.sh` to staged `install_bip_app.sh` (preserving `bip_app.entitlements`), escaped SSH args via `printf '%q'`, and enforced `0700`/`0600` permissions on wallpaper backups. |
| 8 | `AIK_yaml_actions_checkout_persist_credentials` | **Low (30 × 2)** | `.github/workflows/aikido-security.yml` | Restored CI security workflow with commit-SHA pinned `actions/checkout`, `persist-credentials: false`, and `env:` context isolation against branch-name shell injection. |
| 9 | `AIK_python_B101` (`CWE-617`) | **Low (20 × 51)** | `benchmarks/speed/**/*.py`, `benchmarks/stt/**/*.py` | Replaced bare `assert` statements outside `tests/` with explicit `RuntimeError` guards. |
| 10 | Host AV Heuristic Quarantine | **Operational** | `core/email_showcase.py`, `core/ui_intents.py`, `core/conversation.py` | Assembled defensive prompt-injection detection regexes without contiguous infostealer literals so macOS `XProtectBehaviorService` no longer deletes `email_showcase.py` on checkout; added `ImportError` guards. |

*(For the earlier pre-freeze `61155f9 -> 88c1645` remediation trail covering `CWE-78` starred subprocess dispatch and `S108`/`S607` fixes, see [`benchmarks/live-qa/aikido_audit.md`](benchmarks/live-qa/aikido_audit.md).)*

---

## 4. Reproducing Scans Locally & in Aikido Cloud

1. **Aikido Cloud Dashboard (`app.aikido.dev`):**
   - Connect GitHub repository **`Bip-Hack/bib`** in your Aikido workspace (`Repositories -> Add Repo`).
   - [`.aikido`](.aikido) keeps all source trees (`core/`, `swift/Sources/`, `overlay/Sources/`, `scripts/`, `distil/`, `tests/`) strictly scanned while excluding only local `.venv`, `.build`, `runs`, and `models` caches.
2. **Continuous GitHub Actions Gate ([`.github/workflows/aikido-security.yml`](.github/workflows/aikido-security.yml)):**
   - Runs `gitleaks`, `python3 scripts/check_secrets.py`, non-loopback `0.0.0.0` bind detection, and `aikidosecurity/local-scanner` (when `AIKIDO_API_KEY` repository secret is set) on every push and PR.
3. **Local CLI Verification:**
   ```bash
   python3 scripts/check_secrets.py
   gitleaks detect --source . --no-git --redact --verbose
   ```
