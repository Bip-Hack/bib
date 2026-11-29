# Benchmarks

Measured results behind Bip's design choices. Each folder keeps its report, raw results and the scripts that produced
them; model weights, audio and binaries are not included. Training data and model quality: [`../distil/README.md`](../distil/README.md).

| Benchmark | Question it answers | Machine | Headline numbers | Link |
|---|---|---|---|---|
| Speed, Air | Which local runtime and size answers fastest? | MacBook Air M5, 24 GiB | Warm end-to-end, command alone / with screen: 2B MLX 553 / 690 ms, 2B llama.cpp 727 / 954 ms, 4B MLX 1,201 / 2,665 ms (medians of 10) | [speed/report.md](speed/report.md) |
| Speed, MBP | Same question on the demo laptop | MacBook Pro M5 Pro, 24 GB | Warm end-to-end: 2B MLX 356 / 316 ms, 2B llama.cpp 391 / 442 ms, 4B MLX 585 / 1,193 ms | [speed-mbp/report.md](speed-mbp/report.md) |
| Speech to text | Which offline recognizer for push-to-talk commands? | MacBook Air M5 | +10 dB competing speech, 30 commands: Whisper large-v3-turbo 23/30 exact, 350 ms p90 from key-up; Parakeet 17/30, 85 ms p90 | [stt/report.md](stt/report.md), [stt/decision.md](stt/decision.md) |
| Model eval | How well does each distilled student call tools, against cloud models? | Mac Studio ai2 / ai3 (M5 Ultra) | 132-suite exact match: base 2B 0.1364, iter 5 2B q4 0.8636, Gemini 4 Neon xhigh 0.8636 (p50 211.0 vs 6008.3 ms) | [../out/eval/](../out/eval/), [../out/eval/distil_proof.md](../out/eval/distil_proof.md) |
| Live scenarios | Does the installed app complete real desktop scenarios end to end? | MacBook Air | 29/30 passed in 70.3 s (2026-11-29 01:18 UTC) | [live-qa/visual_qa/scenario_report.md](live-qa/visual_qa/scenario_report.md) |
| Live MBP verify | Do TTS, Whisper, wake word and the app work on the demo laptop? | MacBook Pro | `overall_pass: true` | [live-qa/mbp_live_verify.json](live-qa/mbp_live_verify.json) |
| MLX brain end to end | Do the converted MLX models load and answer? | Mac Studio ai3 | `all_models_passed: true` | [live-qa/mlx_brain_live_e2e.json](live-qa/mlx_brain_live_e2e.json) |
| File actions QA | Do trash, restore, undo and find-files act on disk as reported? | Air, MBP, disposable HOME | Final freeze `58fe291`: `sources_match: true`, `stamp_stable: true` | [live-qa/qa-files-882f/](live-qa/qa-files-882f/) |
| Security scan | Any SAST findings, secrets or vulnerable dependencies? | repo | Aikido 0 Critical / 0 High / 0 Medium / 0 Low at `88c1645`; 0 secrets; 0 CVEs | [live-qa/aikido_audit.md](live-qa/aikido_audit.md) |
| Brain oracle | Does the brain route the 101 recorded and scenario commands and the voice chains correctly? | headless, iter 5 2B | `c682701`: 98/101 cases, CHAINS 8/14 (segments 116/120); final freeze `58fe291`: 93/101 | [testers/supervisor/](testers/supervisor/), [testers/tester-47175/STATUS.md](testers/tester-47175/STATUS.md) |
| UI tester | Do scripted desktop sweeps and chains pass on the live app? | MacBook Pro | Runbook and final runs | [testers/tester/TESTER.md](testers/tester/TESTER.md), [testers/tester/0857_s08_final/](testers/tester/0857_s08_final/) |
| Deploy tester | Did each deploy pass its smoke and the stage-mode replay? | MacBook Pro | Stage replay at `1c39ffb`: 2,021.61 ms, 1 timer started | [testers/tester-a222/](testers/tester-a222/) |

## Folder contents

| Folder | Contents | Source |
|---|---|---|
| `speed/` | report, `raw.jsonl`, chart, prompts, tools, sources, verification, synthetic screen, bench scripts, `requirements.lock`, non-empty logs | `out/speed-bench` |
| `speed-mbp/` | report, `raw.jsonl`, verification, power, GPU, smoke and serve checks, staging and checksum logs, transfer pilot | `out/speed-bench-mbp` |
| `stt/` | report, method, decision, `summary.json`, `raw.jsonl`, per-engine transcripts (`*-clean.jsonl`, `*-noisy.jsonl`), scripts, logs | `out/stt-bench` |
| `live-qa/` | scenario scorecard (json, md), MBP live verify, MLX end-to-end, file-action QA JSON reports, Aikido audit | `runs/` |
| `testers/` | tester runbook and final run results, deploy log summary and replays, brain oracle status and logs | `out/tester*`, `out/supervisor` |

## What is left out and why

| Excluded | Reason |
|---|---|
| STT audio (`data/stt/audio`) | Audio is not committed. The corpus is macOS `say` TTS voices (Samantha, Daniel, Karen, Moira, Rishi, Tessa), not a person's voice; transcripts and scores are kept |
| `runs/visual_qa/*.jpg` (7 screenshots) | They show a personal Spotify account name, the owner's Notes list and desktop file names |
| `runs/live_traces.jsonl`, `runs/conversation/`, `out/tester/traces/`, `out/tester/mined/` | Live usage of the owner's machine |
| `out/tester-47175/run-*.json` raw dumps, `out/tester-a222/deploy-*.log`, patches | Raw dumps that repeat the summaries |
| `runs/qa-files-882f/*.log`, `*.patch` | Gate logs that repeat the JSON reports |
| `out/stt-bench/moon-download.log` | Download progress only |
| `speed-bench-mbp/serve-2b` | Launcher script tied to one machine |

One live dictated utterance in the brain-oracle logs is replaced by `<live dictation, redacted>`.
