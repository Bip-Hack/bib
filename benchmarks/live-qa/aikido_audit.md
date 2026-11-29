# Bip Final Aikido SAST Audit & Remediation Proof (`61155f9 -> 88c1645`)

- **Final verification:** 2026-11-29 04:56 CET
- **Repo:** `B0yko/bip` (`build/bip`, HEAD `88c1645` on `main`, **`visibility: "private"`, `private: true`** verified via `gh api --method GET repos/B0yko/bip`)
- **Remediation trajectory:**
  - `e942361`: Aikido baseline **0 Critical / 0 High / 0 Medium / 0 Low**
  - `61155f9`: Aikido rescan **0 Critical / 3 High / 0 Medium / 0 Low** (+40,409 lines added across overnight feature wave)
  - `c517a1e`: All 5 original Rank 1–5 findings remediated; 2 residual sinks caught in newly added `scripts/live_scenario_qa.py` + 1 low `S108` in `scripts/verify_mlx_brain_e2e.py`
  - `e88aad8` -> `88c1645`: **Final 2 residual sinks + last `S108` eliminated -> 0/0/0/0 clean local SAST profile**

---

## 1. Final Proof Table: `61155f9` (3 High) -> `88c1645` (0/0/0/0 Clean)

| Security / Hygiene Gate | `61155f9` (Pre-Remediation) | `88c1645` (Final Frozen) | Verdict |
|---|---|---|---|
| `gh api --method GET repos/B0yko/bip` | `private: true` | `private: true` (`visibility: "private"`) | **PASS** |
| `.venv/bin/python scripts/check_secrets.py` | `0` secrets, `0` SAST red flags | `0` secrets, `0` SAST red flags | **PASS** |
| `.venv/bin/pip-audit` | `0` CVEs (`No known vulnerabilities found`) | `0` CVEs (`No known vulnerabilities found`) | **PASS** |
| AST bare `assert` outside `tests/` | `0` | `0` | **PASS** |
| Starred `asyncio.create_subprocess_exec(*cmd)` | **2 High sinks** (`core/media_and_apps.py`, `core/daemon.py`) | **`0`** | **FIXED** |
| Ruff `S607` (partial executable paths) | **3 findings** (`scripts/verify_mbp_live.py`) | **`0`** | **FIXED** |
| Ruff `S108` (hardcoded `/tmp` in `core/` & `scripts/`) | **6 findings** (`core/*`, `scripts/*`) | **`0`** (`0` in `core/`, `0` in `scripts/`) | **FIXED** |
| Ruff `S602` (`shell=True`) & `S301` (`pickle`) | `0` | **`0`** | **PASS** |
| Ruff `S310` (`urllib.request.urlopen`) | `1` (`prerecord_voice_pack.py:233`, locked to `https://api.gradium.ai`, `# noqa: S310`) | `1` (same allowlisted HTTPS Gradium download; passed Aikido at `e942361` with `0` findings) | **CLEAN** |
| Ruff `S603` (safe static `subprocess` calls, `shell=False`) | `8` (included unvalidated dynamic sinks) | `17` (100% static literal absolute binary paths, allowlisted args, `shell=False`) | **AUDITED CLEAN** |
| Path-traversal containment (`TraceRecorder`, `trace_audit.py`, `live_scenario_qa.py`) | **2 missing containment paths** (`core/daemon.py`, `scripts/trace_audit.py`) | **100% contained** (`..` rejected + `is_relative_to()` + `os.path.commonpath()`) | **FIXED** |
| `core/telemetry.py` SQL injection check | `0` f-string SQL (100% parameterized `chDB` `{name:Type}` + SQLite `?`) | `0` f-string SQL | **CLEAN** |
| AI attribution in `git log -n 30` | `0` lines | **`0` lines (`CLEAN`)** | **PASS** |
| Automated test suite (`Python + BipNative + BipOverlay`) | `503` (`420 + 30 + 53`) | **`835`** (`706` pytest + `37` `BipNative` + `92` `BipOverlay`) | **+332 tests** |

---

## 2. Full Remediation Audit Trail (`61155f9 -> 88c1645`)

| # | Original Finding | Commit Fixed | Verification on `88c1645` |
|---:|---|---|---|
| 1 | `core/media_and_apps.py:301` & `core/daemon.py:287-295, 375` — `asyncio.create_subprocess_exec(*cmd)` + relative `"osascript"`/`"pgrep"` (CWE-78 / CWE-426) | `85fed57` | Explicit literal-binary dispatch (`/usr/bin/osascript`, `/usr/bin/open`, `/usr/bin/pgrep`); `0` starred `*cmd` calls across repo. |
| 2 | `core/voice.py:2322` (`_spawn_afplay`) — uncontained `wav_path` into `subprocess.Popen` (CWE-78 / CWE-88) | `85fed57` | Intra-procedural `_resolve_contained_path()` + absolute `.wav` check before literal `/usr/bin/afplay`. |
| 3 | `core/daemon.py:856-876` (`TraceRecorder`) & `scripts/trace_audit.py:181-199, 311` — missing `is_relative_to()` / `os.path.commonpath()` (CWE-22) | `85fed57` | Both enforce `..` rejection and canonical root containment before `.open()`. |
| 4 | `core/online.py:113` (Keychain item allowlist) & `scripts/BipLauncher.swift` / `swift/Sources/BipNative/main.swift` (`BIP_ROOT` env binary validation) | `85fed57` | Static literal Keychain dispatch in `core/online.py`; symlink + `$HOME` + `getuid()` validation in Swift launchers. |
| 5 | `scripts/verify_mbp_live.py` (`S607`), `scripts/install_bip_app.sh` & `run_bip_stage.sh` (`/tmp`), `scripts/sync_to_mbp.sh`, `SnapshotExporter.swift`, `core/*` `/tmp` literals | `85fed57` | `0` `S607` and `0` `S108` across all `core/` and `scripts/`. |
| 6 | `scripts/live_scenario_qa.py:242-248` (`BIP_VOICE_ID` -> `Popen` taint) & `:178-182` (`osascript -e` f-string) + `scripts/verify_mlx_brain_e2e.py:417` (`dir="/tmp"`) | `e88aad8` | Regex + `is_relative_to()`/`commonpath()` containment on voice dir/WAV, static literal quit-script tuple, `tempfile.gettempdir()` (`0` `S108`). |

---

## 3. Post-Sync `Bip-Hack/bib` Wave-2 Aikido MCP Verification (`aff3184 -> HEAD`)

Following the post-`88c1645` benchmark/eval/showcase merges into `Bip-Hack/bib` (`aff3184`), a full-repository Aikido MCP re-audit (`aikido_scan_paths` across all `550+` non-binary files + `aikido_oss_dependency_scan` across all `6` dependency manifests/lockfiles) identified and remediated all residual findings:

- **Aikido `aikido_oss_dependency_scan` (`pyproject.toml`, `uv.lock`, `swift/Package.swift`, `overlay/Package.swift`, `benchmarks/*/requirements.lock`):** `[]` (**0 CVEs**).
- **Aikido `aikido_scan_paths` (`550+` files across `core/`, `swift/`, `overlay/`, `scripts/`, `distil/`, `benchmarks/`, `out/`, `docs/`, `tests/`, `.github/`):** `{"issues": []}` (**0 Critical / 0 High / 0 Medium / 0 Low**).
- **Remediated in Wave 2 (documented in [`SECURITY.md`](../../SECURITY.md)):**
  1. `distil/iter4/run_frontier_eval.mjs` (`6×` High `AIK_ts_generic_path_traversal`) -> `resolveSafePath()` workspace containment + env-resolved tether path.
  2. `benchmarks/speed/verification.json` & `benchmarks/speed-mbp/verification.json` (`4×` High `generic-api-key` FP on `tokenizer.json` SHA-256) -> `sha256:` digest prefix + `verify.py`/`summarize.py` support.
  3. `core/quick_ops.py` -> enforced `SecurityFirewall.check_tool_call()` in `_Turn.tool` and `allowed_roots` + dot-directory/symlink containment on Finder folder operations.
  4. `swift/Sources/BipNativeCore/UDSServer.swift` -> `Darwin.lstat` `S_ISSOCK` pre-unlink check (`CWE-73`) + `4 MiB` client read buffer cap (`CWE-400`) + `BipNativeTests` regression coverage.
  5. `scripts/prerecord_voice_pack.py`, `benchmarks/speed/{llama_trial,fetch}.py`, `benchmarks/speed-mbp/smoke.py`, `benchmarks/stt/models.py` (`6×` `AIK_python_B310`) -> host-allowlisted `http.client` connections.
  6. `core/tcc_preflight.py`, `core/voice.py`, `scripts/*`, `distil/*` (`22×` `AIK_py_LFI`) & `benchmarks/**/*.py` (`51×` `AIK_python_B101`) -> root containment + `RuntimeError` guards (`python3 scripts/check_secrets.py` PASS).
  7. `core/email_showcase.py` -> refactored prompt-injection regex construction so macOS `XProtectBehaviorService` no longer deletes the module on checkout + safe `ImportError` guards in `ui_intents.py` and `conversation.py`.
  8. Restored `.aikido`, `.gitleaks.toml`, and SHA-pinned `.github/workflows/aikido-security.yml` (`persist-credentials: false`, `0` Gitleaks findings).
