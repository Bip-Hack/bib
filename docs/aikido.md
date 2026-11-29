# Aikido Security Setup & Scan Runbook (`Bip-Hack/bib`)

Aikido Security is a cloud-backed platform (even on its free Developer plan, `aikido-local-scanner` requires an API key from an Aikido workspace). This repository ships ready-to-run Aikido configuration, CI workflow automation, and verified local pre-scan results so any teammate with an Aikido account can attach and scan `Bip-Hack/bib` in under 2 minutes.

## What Is Already Configured in This Repo

1. **[`.aikido`](../.aikido)** — Official Aikido YAML repository config.
   - Keeps **all source trees strictly scanned**: `engine/`, `buddy-ui/src/`, `app/Sources/`, `distil/`, `web/src/`.
   - Excludes only local runtime/build caches (`engine/.venv`, `engine/.plov_chdb`, `engine/bin`, `app/.build`, `buddy-ui/dist`, `web/dist`, `slm-out`, `video/raw`, `video/exports`).
2. **[`.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml)** — Continuous security workflow:
   - **Always runs (zero secrets needed):** Gitleaks secret scan on the working tree, Python loopback/secret hygiene check (verifies zero hardcoded `tvly-`/`AQ.`/`sk-`/`AIza` keys and zero unsafe `0.0.0.0` server binds), and `npm audit --omit=dev` on `buddy-ui/`.
   - **Aikido Local Scanner job:** Automatically activates as soon as `AIKIDO_API_KEY` is added under GitHub Repository Secrets (`Settings → Secrets and variables → Actions`).

## How the Team Runs Aikido (Free Developer Plan — ~2 Minutes)

### Option A: Connect the GitHub App (Recommended for PR Gating & Final Report)
1. Sign in to [app.aikido.dev](https://app.aikido.dev/) with GitHub (Free Developer plan covers 2 users / 10 repos).
2. Click **Add Repositories → GitHub** and select **`Bip-Hack/bib`**.
3. Aikido automatically reads [`.aikido`](../.aikido) and runs SAST, SCA, secret detection, and IaC checks on `main` and every pull request.
4. Enable **PR Gating** in Aikido Dashboard so high/critical issues block merges, and export/screenshot the clean report for Big Berlin Hack judging.

### Option B: Run `aikido-local-scanner` Locally or in GitHub Actions
1. In Aikido Dashboard, go to **Settings → Integrations → Local Scanner** and generate an `AIKIDO_API_KEY`.
2. Add `AIKIDO_API_KEY` as a GitHub Actions secret to activate the `aikido-local-scanner` job in [`.github/workflows/aikido-security.yml`](../.github/workflows/aikido-security.yml), **or** run it locally via Docker (never commit the key):

```bash
export AIKIDO_API_KEY="<from-aikido-dashboard>"
docker run --rm \
  -v "$(pwd):/workspace" \
  -e AIKIDO_API_KEY \
  aikidosecurity/local-scanner:latest \
  scan /workspace \
  --apikey "$AIKIDO_API_KEY" \
  --repositoryname "Bip-Hack/bib" \
  --branchname "$(git branch --show-current)"
```

### Option C: Free Install-Time Malware Shield (`@aikidosec/safe-chain`, No Account Needed)
Aikido's open-source Safe Chain blocks malicious npm and Python packages at install time with zero API key:

```bash
npx @aikidosec/safe-chain setup
# Then normal npm / uv / pip installs are screened against Aikido's malware feed.
```

## Local Pre-Scan Verification (Run on This Worktree)

Before opening the PR, the following checks were executed locally against the repository:

| Check | Scope | Result |
|---|---|---|
| **Gitleaks working-tree secret scan** (`gitleaks dir . --redact`) | Entire repo HEAD | **0 real secrets** (only 2 benign `localStorage` key constant names: `F13_BUDDIES_STORAGE_KEY`, `OUTFIT_STORAGE_KEY`) |
| **Python loopback & static hygiene scan** | `engine/*.py`, `distil/*.py` (11 files) | **0 hardcoded API keys**, **0 unsafe `0.0.0.0` binds**, **0 `shell=True` calls** |
| **Production dependency audit** (`npm audit --omit=dev`) | `buddy-ui/` | **0 vulnerabilities** |

## Aikido-Clean Pass (2026-11-29)

Free local scanners approximating each Aikido category, run on `main` at `7bc5f1b` ("before"), on `main` + #25 + #29 merged, and on this branch ("after"). #45 then landed the `bip/` tree (`ccbad69`); it was scanned separately and has its own rows below. Aikido's own engine (Opengrep rules, SCA feed, AutoTriage) can still differ; the dashboard is the final word.

### Counts per category

| Category (Aikido) | Tool | Before (`main`) | `main` + #25 + #29 | After (this branch, merged after #25 + #29) |
|---|---|---|---|---|
| Secrets, working tree | `gitleaks detect --no-git` (v8.18.4, CI config) | 0 | 0 | 0 |
| Secrets, git history | `gitleaks detect` on `origin/main` | 3 (false positives, see below) | 3 | 3 |
| SAST | `semgrep --config p/default` | 12 (2 error-level CI/SQL, 10 warning) | 14 (adds 2 unpinned actions in #25's `engine-tests.yml`) | 0 on this branch, 2 left after #25 lands (see "Left for after #25") |
| SAST, Python | `bandit -r engine distil` (tests excluded) | 0 high, 33 medium, 147 low | same | 0 high, 12 medium (11 false positives, 1 fixed by #28), 148 low |
| SCA, Python | `pip-audit` on `engine/requirements.txt` resolved for Linux / Python 3.12 | 0 at newest versions; 1 package (starlette 0.38.6, 7 advisories) at the requirement floors | same | 0 at newest and at the floors |
| SCA, npm | `npm audit` (prod and dev) in `buddy-ui/`, `web/` | 0 / 0 | 0 / 0 | 0 / 0 |
| IaC / CI | semgrep GitHub Actions rules | 3 (2 mutable tags, 1 shell injection) | 5 | 0 on this branch |
| License / malware | lockfile and requirements review | 0 (MIT, ISC, BSD, Apache-2.0 only; no known-malicious packages) | 0 | 0 |
| `bip/` secrets, working tree | `gitleaks detect --no-git` | 0 on Linux CI (`ccbad69`); a Windows checkout shows 1 false positive on a model id in `bip/scripts/stage_dashboard.py` | - | same |
| `bip/` SAST | `semgrep --config p/default` (`bip/tests` excluded) | 9 warning | - | 0 (all marked, see below) |
| `bip/` SAST, Python | `bandit -r bip` | 0 high, 13 medium | - | 0 high, 13 medium (false positives / dev-only, see below) |
| `bip/` SCA | `pip-audit` on `uv export --all-extras` of `bip/uv.lock` (117 packages) | 0 | - | 0 |

### Fixed

- **CI shell injection** (`aikido-security.yml`): `${{ github.ref_name }}` and other GitHub context were expanded inside the `run:` script of the Aikido scanner step. Branch names are attacker-controlled on pull requests. They now pass through `env:` and are quoted as shell variables.
- **Unpinned actions**: `actions/checkout@v4` pinned to `11bd71901bbe5b1630ceea73d27597364c9af683` (v4.2.2) in both jobs.
- **Vulnerable dependency floor**: `engine/requirements.txt` allowed `fastapi>=0.115.0`, which resolves to starlette 0.38.6 with 7 published advisories. New floors: `fastapi>=0.133.0`, `starlette>=1.3.1` (the lowest pair with zero `pip-audit` advisories). A fresh install already got newer versions, so runtime behavior does not change.
- **SQL built with f-strings on the sqlite fallback** (`engine/telemetry.py`): the Distil trace filter and the ClickHouse export query were formatted into SQL. Both are now constant SQL with bound values; export table names come from a literal allow-list and unknown names raise `ValueError`.
- **Hardcoded `/tmp` paths** (bandit B108, 12 of 13 sites in `engine/` and `distil/`): replaced with `tempfile.gettempdir()`, which is the per-user `$TMPDIR` on macOS and also works on Windows. Engine logs for the lazy llama-servers and whisper-server now live in `$TMPDIR` (see `docs/ARCHITECTURE.md`). Distil checkpoint defaults moved too; pass `--checkpoint-dir /tmp/...` to resume an old run. The 13th site, `distil/generate_dataset.py --checkpoint-dir`, is left alone because #28 already moves it to a per-user directory and editing it here would conflict.
- **`urlopen` on dynamic URLs** (semgrep `dynamic-urllib-use-detected`, bandit B310): every call now refuses anything but `http://` / `https://` before opening, which blocks `file://` reads from a CLI-supplied URL in `engine/scripts/miami_footage.py`. The calls keep a narrow `# nosec B310 # nosemgrep: <rule-id>` marker because the rule fires on any non-literal URL even after the check.

### Marked or left as false positives

| Finding | Where | Why it is not a vulnerability |
|---|---|---|
| gitleaks `generic-api-key` (history only) | `buddy-ui/src/outfits.ts`, `buddy-ui/src/f13/f13Client.ts` in old commits `ab9eb694`, `9956c2a4`, `8f65dcda` | The "keys" are the `localStorage` key-name constants `OUTFIT_STORAGE_KEY` and `F13_BUDDIES_STORAGE_KEY`, whose values are plain storage slot names. Both files are gone from `main`; CI scans the working tree. No allowlist added here because #28 introduces `.gitleaks.toml`. |
| semgrep `react-dangerouslysetinnerhtml` | `buddy-ui/src/components/InteractiveDrawingCanvas.tsx` | The SVG comes from `sanitizeSvgMarkup` on the client and `sanitize_and_index_svg` in the engine; #29 turns both into allow-list sanitizers. The panel needs live DOM for part hit-testing, so it keeps inline SVG with a `// nosemgrep: <rule-id>` marker. **Merge #29 first**: on `main` alone the client sanitizer is still a block-list. |
| bandit B608, 10 sites | `engine/telemetry.py` chDB queries | Only the database identifier (validated by `_SAFE_IDENT_RE` in `__init__`), `int()`-bounded limits, and an internally generated UTC timestamp are formatted in. No request data reaches these strings. Moving them to chDB query parameters is a larger change than this pass. |
| bandit B314 | `engine/drawing_dsl.py` `ET.fromstring` | Python's ElementTree never fetches external entities, and expat 2.4+ (shipped with current Python 3.12 builds) limits entity-expansion amplification. Not edited here because #29 rewrites that exact hunk. |
| semgrep `dynamic-urllib-use-detected`, `insecure-request-object`, 6 sites | `bip/benchmarks/**`, `bip/scripts/prerecord_voice_pack.py` | Benchmark and asset scripts that call fixed `https://huggingface.co/api/...` or `https://api.gradium.ai` URLs (the latter host-checked first) or the loopback llama-server. Marked inline with `nosemgrep: <rule-id> - reason`. |
| semgrep `insecure-file-permissions`, 3 sites | `bip/core/ipc.py`, `bip/core/desktop_control.py`, `bip/core/camera_and_wallpaper.py` | `os.chmod(dir, 0o700)` makes private state and socket directories owner-only; the execute bit is required to enter a directory. Marked inline. |
| bandit B108, 8 sites | `bip/distil/*.py` | `/tmp` appears in allow-lists of permitted output roots (paths are checked against them) and in one documentation string; no file is created at a predictable `/tmp` name. |
| bandit B615, 5 sites | `bip/core/voice.py`, `bip/distil/merge_and_convert_mlx.py`, `bip/benchmarks/speed/prompts.py`, `bip/scripts/verify_mbp_live.py` | `from_pretrained` without a pinned revision. Dev and conversion tooling plus one voice-model load; pinning needs the exact model commits from the `bip/` owner. Follow-up, not edited here. |
| bandit B311 (random), B101, B110, B112, B404, B603, B607 (low) | dataset scripts, engine helpers | `random` only shuffles datasets and picks persona lines; subprocess calls use argument lists without `shell=True`; asserts are type narrowing. |

### Left for after #25 and #28

#25 adds `.github/workflows/engine-tests.yml` with `actions/checkout@v4` and `actions/setup-python@v5`. Pin them once #25 lands (semgrep `github-actions-mutable-action-tag`, likely an Aikido CI finding):

```yaml
uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0
```

### Reproduce the local pass

```bash
go install github.com/zricethezav/gitleaks/v8@v8.18.4
gitleaks detect --source . --no-git --no-banner --redact
uvx semgrep scan --config p/default --metrics off --exclude engine/tests .
uvx bandit -r engine distil -x engine/tests -q
uv pip compile engine/requirements.txt --python-platform x86_64-unknown-linux-gnu --python-version 3.12 --resolution lowest-direct -o /tmp/req.txt
uvx pip-audit -r /tmp/req.txt --no-deps --disable-pip
(cd buddy-ui && npm audit) && (cd web && npm audit)
```

## Final Report Screenshot (Aikido Side Challenge)

Merge order first: #25, then #29, then this PR, so the scan runs on the hardened tree.

1. Sign in at [app.aikido.dev](https://app.aikido.dev/) with the GitHub account that admins the `Bip-Hack` org (Free Developer plan).
2. **Repositories → Connect → GitHub**, authorize the Aikido GitHub App for the `Bip-Hack` org, select only `Bip-Hack/bib`.
3. Wait for the first scan to finish (a few minutes). Aikido reads `.aikido` and skips build caches only.
4. Open **Feed** (all open issues). If Aikido lists any item from the false-positive table above, open it, choose **Ignore**, and paste the reason from the table, so the report shows the triage instead of hiding it.
5. Trigger a rescan from the repository page after the last merge to `main`.
6. Screenshot the **Feed / Overview** with the open-issue count per severity visible, plus the repository row showing `Bip-Hack/bib` and the scan time. Submit that image.

Optional: add the scanner key as the `AIKIDO_API_KEY` Actions secret (repo **Settings → Secrets and variables → Actions**) so the `aikido-local-scanner` CI job also reports on every pull request.
