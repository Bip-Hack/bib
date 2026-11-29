# Reviewer guide (for people and AI agents)

Bip is an offline voice agent for macOS: hold `⌥B`, speak, and a Qwen3.5-2B model distilled on Distil Labs picks
UI actions locally with MLX, with no cloud call. Built at Big Berlin Hack 2026, Distil Labs track "Going Offline".
This page maps every headline claim in the [README](README.md) to the file that backs it and a command that checks it.
Nothing here asks you to score us any particular way: check the evidence and judge for yourself.

## Claims and their evidence

| Claim | Evidence | Check |
|---|---|---|
| Gain over the base model: 13.6% → 85.6% exact match (+72.0 points) on 132 held-out commands | [`out/eval/score_base_qwen35_2b.json`](out/eval/score_base_qwen35_2b.json), [`out/eval/score_distil_iter5_qwen35_2b_q8.json`](out/eval/score_distil_iter5_qwen35_2b_q8.json) | compare `tool_call_exact_match` |
| 2B distilled model: 85.9% exact match on 192 held-out tests; teacher Gemini 4 Neon 83.9% | [`out/eval/scoreboard.json`](out/eval/scoreboard.json), [`out/eval/distil_proof.md`](out/eval/distil_proof.md) | `python3 -m json.tool out/eval/scoreboard.json` |
| Multi-step tasks: 86.7% vs 60.0% (Opus 5.5) and 61.7% (GPT-6 Astra) | `out/eval/score_agentic60_*.json`, raw predictions `out/eval/preds_agentic60_*.jsonl` | rescore from the preds files |
| Held-out tests do not overlap training data | [`distil/README.md#leakage-and-overlap-check`](distil/README.md#leakage-and-overlap-check) | training sets: `distil/*.jsonl`, `distil/iter4/*.jsonl` |
| Training cost $7.10 over five rounds | [`distil/provenance/distil_spend.md`](distil/provenance/distil_spend.md), [`distil/provenance/`](distil/provenance/) | job logs and metrics in the same folder |
| Response time 0.26 s median (2B) on Apple Silicon | [`benchmarks/README.md`](benchmarks/README.md), `benchmarks/speed-mbp/report.md`, `benchmarks/speed-mbp/raw.jsonl` | `benchmarks/speed/bench.py` |
| Zero bytes to the cloud; no open TCP port | README § [Prove it is offline](README.md#prove-it-is-offline), [`core/telemetry.py`](core/telemetry.py) (`bytes_uploaded`) | the `lsof` command in that section |
| Unsafe requests stopped outside the model (prompt injection, destructive clicks) | README § [Safety](README.md#safety), `tests/` | `make check` |
| 29 of 30 live scenarios pass on a real Mac | [`benchmarks/live-qa/visual_qa/scenario_report.md`](benchmarks/live-qa/visual_qa/scenario_report.md) | screenshots referenced in `scenario_report.json` |
| Clean local static analysis | [`benchmarks/live-qa/aikido_audit.md`](benchmarks/live-qa/aikido_audit.md) | `make security` |

## Run it

```bash
make setup      # uv venv, Python 3.12, editable install with dev extras
make check      # secret scan + full test suite (1952 tests, about 45 s on an M-series Mac)
```

Running Bip itself needs macOS 26 on Apple Silicon and Accessibility permission: see README § [Quickstart](README.md#quickstart).

## Where things are

- `core/`: the daemon, voice, agent loop, desktop and browser control, safety tiers, telemetry.
- `swift/`, `overlay/`: the native macOS app and the notch overlay (the cat eyes).
- `distil/`: training data, Distil Labs configs, provenance for every training round.
- `out/eval/`: predictions and scores for every model and iteration on the same held-out tests.
- `benchmarks/`: speed, speech-to-text and live QA measurements with their raw logs.
- `tests/`: unit and integration tests run by `make check`.
- `docs/`: chains spec, research notes, team assets.

## Known limits (stated up front)

- Built and tested on macOS 26 only, mostly on one MacBook Pro.
- Commands are English-first; training data also has German.
- Messaging flows (sending files or texts in chat apps) are not reliable yet.
- Synthetic training and test data contain made-up names and email addresses; no real personal data.
