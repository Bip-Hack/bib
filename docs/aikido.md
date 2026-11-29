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
