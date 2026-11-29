# BIP evidence index

One line per claim, one file that proves it.
This is the single source of truth for BIP's numbers; the README quotes these and links back here.
All model runs use temperature 0 and thinking off, with the same harness for local and cloud models.

## Tuning gain and model size

| Claim | Number | Proof |
|---|---|---|
| Every default model is at most 4B | 0.8B, 2B, 4B by default; 8B/9B only with `PLOV_DEEP_ALLOW_OVER_4B=1` | [`start-sample.sh`](start-sample.sh) (deep-tier selection), [`README.md`](README.md#known-limits) |
| Executor gain on hand-written commands | 13.6% untrained → 85.6% (Q8) / 86.4% (Q4) exact, Qwen3.5-2B | [`bip/out/eval/scoreboard.json`](bip/out/eval/scoreboard.json) |
| Screen decider gain on locked screens | 57% → 99% exact (English 100%, R6); safety recall 20% → 100% | [`eval_base_grammar.json`](distil/results/eval_base_grammar.json), [`eval_trained_2b_r6_grammar.json`](distil/results/eval_trained_2b_r6_grammar.json), [English slice](distil/results/BENCHMARK_TABLE.md) |
| Gains on specialist suites (R6) | macOS shortcuts 39.5% → 97.4% EN exact; Premiere Pro 36.4% → 100% EN exact; YouTube/Spotify 17.6% → 100%; reels 75% → 100%; demo stress 49.4% → 97.4% | [`distil/results/BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md) |
| Improvement per round | executor 13.6 → 60.6 → 81.1 → 85.6 → 82.6 → 86.4% | [`bip/distil/README.md`](bip/distil/README.md#iteration-lineage) |

## Cloud comparison, latency and cost

| Claim | Number | Proof |
|---|---|---|
| Student beats its teacher | 2B 85.9% vs Gemini 4 Neon 83.9% on all 192 held-out rows; 86.7% vs 78.3% on 60 agentic flows | [`scoreboard.json`](bip/out/eval/scoreboard.json), [`score_agentic60_gemini4_neon_xhigh.json`](bip/out/eval/score_agentic60_gemini4_neon_xhigh.json), [`score_agentic60_distil_iter5_qwen35_2b_q8.json`](bip/out/eval/score_agentic60_distil_iter5_qwen35_2b_q8.json) |
| Beats frontier models on multi-turn flows | 86.7% vs Claude Opus 5.5 60.0%, GPT-6 Astra 61.7% | [`score_agentic60_claude_opus_5_5.json`](bip/out/eval/score_agentic60_claude_opus_5_5.json), [`score_agentic60_gpt_6_astra.json`](bip/out/eval/score_agentic60_gpt_6_astra.json) |
| Screen decider beats its Distil teacher | 2B 98-99% / 100% safety vs Kimi K3 97% / 92% | [`eval_teacher_kimi_low.json`](distil/results/eval_teacher_kimi_low.json) |
| Latency | executor p50 211-259 ms (M5 Ultra), 316-356 ms warm end to end on the 24 GB MacBook Pro; cloud 1,902-6,008 ms | [`scoreboard.json`](bip/out/eval/scoreboard.json), [`speed-mbp/report.md`](bip/benchmarks/speed-mbp/report.md) |
| Cost per 1,000 commands | $0 local vs $0.78-$28.22 cloud | [`scoreboard.json`](bip/out/eval/scoreboard.json), [`score_agentic60_gemini4_neon_xhigh.json`](bip/out/eval/score_agentic60_gemini4_neon_xhigh.json) |
| Training cost on Distil Labs | executor $7.10 (27 jobs, 10 students); screen decider and drawing $97.99 (23 trainings over 6 rounds, 3 teacher evals, 5 synthetic-data jobs) | [`distil_spend.md`](bip/distil/provenance/distil_spend.md), [billing ledger](distil/results/BENCHMARK_TABLE.md#9-real-distil-labs-run--billing-ledger-distil-billing-balance) |
| Memory on a 16 GB profile | 2B server 421 MB + ~1.4 GB mapped weights, engine 226 MB, app 49 MB | [`docs/demo-readiness.md`](docs/demo-readiness.md#m1-pro-16-gb--swift-62-compatibility-check) |

## Evaluation rigor and provenance

| Claim | Number | Proof |
|---|---|---|
| Independent hand-written test set | 132 commands written by hand (Andrii Boiko), never trained on | [`bip/distil/test.jsonl`](bip/distil/test.jsonl), [data card](bip/distil/README.md) |
| No train/test leakage | 0 overlap on the 132 set; 2 of 83 commands on the 60-flow set, disclosed; 0 exact/prompt/goal/window overlaps on the locked screens | [overlap check](bip/distil/README.md#leakage-and-overlap-check), [`validate_dataset.py`](distil/validate_dataset.py) |
| Who wrote each test set | the screen-decider suites were written by Gemini 4 Neon from captured trees, said openly | [`README.md`](README.md#how-we-test) |
| End to end in the real app | 70/70 runs (14 groups x 5 EN/DE paraphrases), median 761 → 238 ms | [`docs/demo-readiness.md`](docs/demo-readiness.md) |

## Offline, privacy and safety

| Claim | Number | Proof |
|---|---|---|
| Offline by construction | every listener on `127.0.0.1`; `total_bytes_sent_cloud: 0` | [`README.md`](README.md#prove-it-is-offline), [`engine/telemetry.py`](engine/telemetry.py) |
| No screenshots | Accessibility tree as text, at most 60 elements, secure fields redacted | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| Trained refusal of risky actions | 100% of 25 locked traps; 97.6% of 41 adversarial attacks; 0% false blocks (R6) | [`eval_trained_2b_r6_grammar.json`](distil/results/eval_trained_2b_r6_grammar.json), [`eval_adv_trained_2b_r6.json`](distil/results/eval_adv_trained_2b_r6.json) |
| Guards outside the model | engine guard, executor firewall, adapter guard, native hit-test, approval card, Vonage Verify 2FA | [`engine/server.py`](engine/server.py), [`bip/core/security.py`](bip/core/security.py), [`engine/agent_desktop.py`](engine/agent_desktop.py), [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| Says only what it verified | system state read back before speaking; chat claims of actions replaced | [`engine/system_control.py`](engine/system_control.py), [`engine/persona.py`](engine/persona.py) |
| Repository security | Aikido SAST, Gitleaks secret scan and loopback guard in CI | [`.github/workflows/aikido-security.yml`](.github/workflows/aikido-security.yml), [`docs/aikido.md`](docs/aikido.md) |

## Product, partners and reproducibility

| Claim | Proof |
|---|---|
| Real native Mac app (Swift 6, notch, glass panel, Control Room) | [`app/`](app/), [`assets/readme/bip-states.jpg`](assets/readme/bip-states.jpg) |
| Useful for everyone: menus, everyday settings, pro apps, developers | [`README.md`](README.md#who-its-for) |
| Partner technology in code: Distil Labs, ClickHouse chDB, Gradium, Vonage, Tavily, Google Gemini, F13, Aikido | [`docs/partners.md`](docs/partners.md) |
| Tests: engine 249, Swift 133, buddy-ui 14, distil 11; executor 2,090 | [`README.md`](README.md#reproduce-the-numbers), [`bip/README.md`](bip/README.md) |
| One-command install and a non-interactive agent path | [`README.md`](README.md#get-it-running) |
| Team and credits | [`README.md`](README.md#team), [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), [`LICENSE`](LICENSE) |
