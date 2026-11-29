# Bip - submission checklist

Tick each line before pressing submit.
Items marked **TODO** still need a value or a decision from the team.

## Required fields

| Field | Value | Status |
|---|---|---|
| Project name | Bip | ready |
| Track | Distil Labs: Going Offline | ready |
| One-liner | [`SUBMISSION.md` → One-liner](SUBMISSION.md#one-liner) | ready |
| Description (problem, solution, how it works) | [`SUBMISSION.md`](SUBMISSION.md) | ready |
| Team members | Andrii Boiko, Batu, Ansor Juraev, Alan Yuldashev, Youssef | **TODO: confirm roster and roles** |
| Partner technologies used | Distil Labs, Google Gemini 4, Gradium, ClickHouse chDB, Tavily, Aikido Security | ready |

## Links

| Link | URL | Status |
|---|---|---|
| Code repository (public) | https://github.com/B0yko/bip | **TODO: make it public** - both `B0yko/bip` and `Bip-Hack/bib` are private right now, so judges cannot open the repo or the releases |
| App release | https://github.com/B0yko/bip/releases/tag/v1.0.2 | ready once the repo is public |
| Model weights | https://github.com/B0yko/bip/releases/tag/models-iter5 | ready once the repo is public |
| Runtime build and third-party models | https://github.com/B0yko/bip/releases/tag/runtime-2026-11-29 | ready once the repo is public |
| Demo video | **TODO: paste the uploaded video URL** (unlisted YouTube or Drive, viewable without login) | **TODO** |
| Landing page | **TODO: paste the deployed URL** (no public deployment found; only a local dev server) | **TODO** |
| Distil Labs evidence | [`out/eval/distil_proof.md`](../../out/eval/distil_proof.md), [`distil/provenance/`](../../distil/provenance/) | ready |

## Pre-submit checks

- [ ] Repo README opens with the result line (85.9% vs 83.9% teacher, $7.10, 259 ms).
- [ ] Every number in the form matches [`README.md`](../../README.md); do not mix in older numbers from `docs/PITCH_SCRIPT.md` (it still says 835 tests and "ties Neon").
- [ ] Video plays logged out, has sound, and shows Wi-Fi off on screen.
- [ ] Release assets download without a GitHub login.
- [ ] No API keys in the repo (`make check` runs `scripts/check_secrets.py`).
- [ ] Demo Mac: Wi-Fi off, Bip launched, ⌥B works, fallback replay ready (see [`docs/PITCH_SCRIPT.md`](../PITCH_SCRIPT.md) pre-stage checklist).
