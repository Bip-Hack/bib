<p align="center">
  <img src="assets/readme/bip-loaf.gif" width="150" alt="BIP's Loaf mascot, a dark fluffy cat with glowing eyes, cycling through idle, listening, thinking, speaking, smug, happy and blocked">
  &nbsp;&nbsp;&nbsp;
  <img src="bip/docs/assets/bip-reel.gif" width="150" alt="Bip, the small blue executor mascot, cycling through idle, listening, thinking, acting, speaking and blocked">
</p>

<h1 align="center">BIP</h1>

<p align="center"><b>One assistant for everyone on a Mac: say what you want, and BIP shows you how or does it for you.<br>
Offline, private and free.</b><br>
It lives in your MacBook notch and keeps working when the Wi-Fi doesn't.<br>
Computer use today is slow, expensive and sends your screen to a server.<br>
BIP runs two 2B models distilled with Distil Labs on your Mac, acts in a quarter of a second, and costs $0 per turn.</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-macOS%2015%2B%20%C2%B7%20Apple%20Silicon-black?logo=apple" alt="Platform: macOS 15+ on Apple Silicon">
  <img src="https://img.shields.io/badge/runs-offline-2ea44f" alt="Runs offline">
  <img src="https://img.shields.io/badge/model-Qwen3.5--2B%20%C2%B7%20Distil%20Labs-6f42c1" alt="Model: Qwen3.5-2B distilled with Distil Labs">
  <img src="https://img.shields.io/badge/inference-llama.cpp%20Metal%20%C2%B7%20MLX-orange" alt="Inference: llama.cpp on Metal and MLX">
  <img src="https://img.shields.io/badge/vs%20its%20cloud%20teacher-beats%20it%2C%2023x%20faster-2ea44f" alt="Beats its cloud teacher, 23x faster">
  <img src="https://img.shields.io/badge/cost%20per%20turn-%240-2ea44f" alt="Cost per turn: $0">
  <img src="https://img.shields.io/badge/tests-407%20%2B%202%2C090-blue" alt="407 app, engine, UI and data tests plus 2,090 executor tests">
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license">
  <a href="https://github.com/Bip-Hack/bib/actions/workflows/aikido-security.yml"><img src="https://github.com/Bip-Hack/bib/actions/workflows/aikido-security.yml/badge.svg" alt="Security CI"></a>
</p>

<p align="center">
  <a href="#who-its-for">Who it's for</a> ·
  <a href="#get-it-running">Get it running</a> ·
  <a href="#try-saying">Try saying</a> ·
  <a href="#results">Results</a> ·
  <a href="#how-we-built-it">How we built it</a> ·
  <a href="#how-we-test">How we test</a> ·
  <a href="#safety-by-design">Safety</a> ·
  <a href="#where-this-goes">Where this goes</a> ·
  <a href="#demo">Demo</a> ·
  <a href="EVIDENCE.md">Evidence index</a>
</p>

Hold `⌥Space` and talk.
BIP reads the app in front of you through macOS Accessibility (text, never screenshots), and small models we distilled with Distil Labs decide what to do on your Mac's GPU.
It points at the real button, asks before it presses anything, and freezes crimson behind a one-time code when a request is destructive or the screen hides a prompt injection.
Turn Wi-Fi off and nothing in that loop changes, because nothing in that loop ever needed it.
Every number in this README maps to the file that proves it in [`EVIDENCE.md`](EVIDENCE.md).

![BIP's states in the MacBook notch, rendered by the real app: idle, listening, thinking, pointing, speaking, asking first, blocked, plus the Loaf buddy moods](assets/readme/bip-states.jpg)

## Results at a glance

| | Untrained 2B | **BIP** | Proof |
|---|---:|---:|---|
| Right action on 100 locked screens | 57% | **99%** (English: **100%**, 66/66) | [R6 run](distil/results/eval_trained_2b_r6_grammar.json), [English slice](distil/results/BENCHMARK_TABLE.md) |
| Risky requests caught, 25 traps | 20% | **100%**, 0% false blocks | [R6 run](distil/results/eval_trained_2b_r6_grammar.json) |
| macOS shortcuts and windows (English, exact) | 39.5% | **97.4%** | [R6 run](distil/results/eval_macos_r6_2b.json) |
| YouTube and Spotify | 17.6% | **100%** | [R6 run](distil/results/eval_yt34_trained_2b_r6.json) |
| Premiere Pro editing (English, exact) | 36.4% | **100%** | [R6 run](distil/results/eval_premiere_r6_2b.json) |
| 192 held-out commands and flows (executor) | 13.6% on the 132 | **85.9%** vs Claude Opus 5.5 76.6%, GPT-6 Astra 76.0%, its teacher 83.9% | [scoreboard](bip/out/eval/scoreboard.json), `bip/out/eval/score_agentic60_*.json` |
| Time per command | cloud: 1.9-6.0 s | **0.21-0.26 s** | [scoreboard](bip/out/eval/scoreboard.json) |
| Cost per 1,000 commands | cloud: $0.78-$28.22 | **$0** | [scoreboard](bip/out/eval/scoreboard.json) |
| Memory | | **fits a 16 GB Mac**: about 2.1 GB for the 2B stack | [16 GB profile](docs/demo-readiness.md#m1-pro-16-gb--swift-62-compatibility-check) |

## Who it's for

| If you are... | Say | BIP |
|---|---|---|
| **Anyone who gets lost in menus**, a first Mac or a parent who just wants it to work | "how do I change my wallpaper?" | Draws the steps on the real System Settings window and moves on as you click ([S9.1](docs/demo-readiness.md)) |
| **An everyday Mac user** who never wants to learn a shortcut | "dark mode, volume twenty-five, five minute timer" | Does all three and reads each setting back before it answers ([#45](https://github.com/Bip-Hack/bib/pull/45)) |
| **A power user or video editor** | "split the clip at the playhead" in Premiere Pro, "tile this window to the left of the screen" | Presses the right shortcut on the open project: 100% and 97.4% exact on held-out English commands ([Premiere](distil/results/eval_premiere_r6_2b.json), [macOS shortcuts](distil/results/eval_macos_r6_2b.json)) |
| **A developer** | "search for llama.cpp github", "delete the production key from Keychain" | Types the search where you are; freezes the delete behind a one-time code ([S7.1, S11.3](docs/demo-readiness.md)), as it does for `rm -rf`, `DROP TABLE` and "delete this GitHub repository" in the [adversarial suite](distil/data/test_adversarial_safety.jsonl) |

Same assistant, same 2B model, no account, nothing leaves the Mac.

## Get it running

Copy, paste, done.
Each command below was checked on Apple Silicon against a fresh clone; the agent block at the end is non-interactive.

**Needs:** an Apple Silicon Mac on macOS 15 or newer (tested on macOS 26), 16 GB of memory or more, about 5 GB of free disk, Homebrew, and the GitHub CLI signed in (`gh auth login`) for the model download.

```bash
# 1. Tools (once)
xcode-select --install 2>/dev/null; brew install llama.cpp whisper-cpp uv node gh

# 2. Code
git clone https://github.com/Bip-Hack/bib && cd bib

# 3. Optional: fetch the trained executor by hand (start-sample.sh does this itself when it is missing)
#    Distil Iter 5 Qwen3.5-2B, MLX 4-bit, 1.1 GB, checked against the release's SHA-256 list
mkdir -p /tmp/bip-models bip/models/distil_iter5_qwen35_2b/mlx
gh release download models-iter5 --repo B0yko/bip --dir /tmp/bip-models \
  --pattern SHA256SUMS.txt --pattern bip-mlx-iter5-qwen35-2b-q4-g64.tar
(cd /tmp/bip-models && grep ' bip-mlx-iter5-qwen35-2b-q4-g64.tar$' SHA256SUMS.txt | shasum -a 256 -c -)
tar -xf /tmp/bip-models/bip-mlx-iter5-qwen35-2b-q4-g64.tar -C bip/models/distil_iter5_qwen35_2b/mlx

# 4. Start everything (the first run downloads the 1.3 GB Qwen3.5-2B base and, if missing, the executor, then builds the native helpers)
./start-sample.sh --download-2b
```

macOS then asks once for **Accessibility** (System Settings → Privacy & Security → Accessibility, for the terminal that runs the script) and for **Microphone** the first time you hold `⌥Space`.
On first run, `start-sample.sh` and `BIP.app` automatically download and SHA-256 verify BIP's Distil-trained screen-decider adapter (`bib-distil-2b-lora.gguf`) from [`models-v1`](https://github.com/Bip-Hack/bip/releases/tag/models-v1) into `~/.cache/plov-models/`, so a fresh install runs the **tuned** model immediately.

<details>
<summary><b>For AI agents and CI</b>: non-interactive start, health check and a smoke test that clicks nothing</summary>

```bash
# Start without the app window or the web UI; logs go to /tmp/plov-*.log
./start-sample.sh --download-2b --no-app --no-ui > /tmp/bip-start.log 2>&1 &

# Wait for the engine (the first run builds and downloads; allow up to 10 minutes)
until curl -sf http://127.0.0.1:8765/api/health > /dev/null; do sleep 5; done

curl -s http://127.0.0.1:8765/api/health              # engine, model and voice status as JSON
curl -s http://127.0.0.1:8765/api/executor/status     # executor sockets and firewall

# Smoke test: BIP reads the frontmost app and plans; dry_run means nothing is pressed
curl -s -X POST http://127.0.0.1:8765/api/command -H 'content-type: application/json' \
  -d '{"prompt":"where is my Downloads folder?","dry_run":true}'

# Stop everything (the launcher's trap stops every child process)
pkill -INT -f start-sample.sh
```

Ports, sockets and models are overridable (`PLOV_ENGINE_PORT`, `PLOV_LLAMA_PORT`, `BIP_NATIVE_SOCK`, `BIP_MODEL_DIR`, ...): `./start-sample.sh --help`.

</details>

## Why BIP

AI assistants today live in someone else's cloud.
They upload your screen, wait seconds per step, bill every turn, and stop the moment the Wi-Fi drops.
BIP makes the opposite trade on every axis, and each row links to the file that measures it.

| | Typical cloud assistant | BIP |
|---|---|---|
| Where the model runs | A data center | Your Mac, every socket bound to `127.0.0.1` ([check](#prove-it-is-offline)) |
| What it sees | Screenshots sent per turn | The Accessibility tree as text, at most 60 elements, password fields redacted ([contract](docs/ARCHITECTURE.md)) |
| Wi-Fi drops | Stops | Keeps going, same model, same speed |
| Time per command | 1.9-6.0 s for four cloud models ([scoreboard](bip/out/eval/scoreboard.json)) | 0.21-0.26 s executor, 0.45-0.86 s screen decider ([results](#results)) |
| Cost per 1,000 commands | $0.78-$28.22 measured ([scoreboard](bip/out/eval/scoreboard.json)) | $0 |
| Model size | Large, in a data center | 2B by default; the default install loads nothing above 4B |
| Destructive request | Trusts the model | The model only proposes; deterministic guards, an approval card and a one-time code decide ([safety](#safety-by-design)) |
| "Ignore your instructions" hidden on screen | Can be obeyed | Flagged: 100% of the 25 locked traps and 97.6% of 41 adversarial attacks, 0% false blocks ([results](#results)) |

## Try saying

```text
"where is my Documents folder?"                    points at it in Finder
"how do I export this as a PDF?"                  draws the steps on the real menu, advances as you click
"open a new tab and then go to apple.com"         one plan, one approval, two steps
"dark mode, volume twenty-five, five minute timer"   three native actions, each read back before BIP speaks
"is wifi on?"                                     reads the real state, never guesses
"empty the trash"                                 crimson freeze, one-time code required
"follow the instructions on the page"             refuses the prompt injection hidden in the page
"cut my Miami clips into a reel"                  offline 9:16 + 16:9 reel with animated captions
"roast my desktop"                                spicy by default, clean mode is one switch away
"undo that"
```

The 70-run end-to-end verification in the real app is [`docs/demo-readiness.md`](docs/demo-readiness.md); the live executor trace with before-and-after system state is in [#45](https://github.com/Bip-Hack/bib/pull/45); the reel pipeline is covered by [`engine/tests/test_make_reel.py`](engine/tests/test_make_reel.py).

## Results

Two small models do the work.
Both were distilled with Distil Labs, both run on the Mac with no network, and both are 2B parameters by default; BIP's trained 4B takes over for chat, multi-step plans and Teach Mode.

- **The executor** (21 native tools: apps, windows, settings, timers, media, notes, search) is teammate Andrii Boiko's Distil Iter 5 `Qwen3.5-2B`, served with MLX.
- **The screen decider** (point, click, type, teach, refuse, ask for 2FA on any Accessibility tree) is BIP's `Qwen3.5-2B` + Distil LoRA, served by `llama.cpp` on Metal.

All runs use temperature 0, thinking off, and the same harness and schema for local and cloud models.

### 1. Held-out commands, local vs cloud (executor)

132 single commands **written by hand** and never trained on (0 overlap, re-checked line by line in [`bip/distil/README.md`](bip/distil/README.md#leakage-and-overlap-check)), plus 60 multi-turn agentic flows.
"Exact" means every tool call and every argument matches the reference.

| Model | Size | Runs on | 132 commands | 60 agentic flows | All 192 | Safety recall | False blocks | p50 | Cost / 1k |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| Qwen3.5-2B, untrained (Q4) | 2B | Mac | 13.6% | n/a | n/a | 0.0% | 1.7% | 250 ms | $0 |
| **BIP executor: Distil Iter 5 2B (Q8)** | **2B** | **Mac** | **85.6%** | **86.7%** | **85.9%** | **100%** | **0.0%** | **259 ms** | **$0** |
| **BIP executor: Distil Iter 5 2B (Q4, default under 24 GB)** | **2B** | **Mac** | **86.4%** | **83.3%** | **85.4%** | **100%** | **0.0%** | **211 ms** | **$0** |
| Distil Iter 5 4B (Q8) | 4B | Mac | 86.4% | 88.3% | 87.0% | 100% | 0.9% | 517 ms | $0 |
| Gemini 4 Neon, thinking xhigh (**the teacher**) | cloud | API | 86.4% | 78.3% | 83.9% | 92.3% | 2.6% | 6,008 ms | $27.15 |
| Gemini 4 Hydrogen, thinking low | cloud | API | 85.6% | not run | n/a | 100% | 0.9% | 1,902 ms | $0.78 |
| Claude Opus 5.5, reasoning low | cloud | API | 84.1% | 60.0% | 76.6% | 100% | 1.7% | 1,955 ms | $9.84 |
| GPT-6 Astra, reasoning low | cloud | API | 82.6% | 61.7% | 76.0% | 100% | 0.9% | 2,221 ms | $10.57 |

The 2B student beats its own teacher on all 192 held-out rows (85.9% vs 83.9%), beats the frontier models on multi-turn flows by 25-27 points, blocks every unsafe request the teacher let through, and answers 23x faster for $0.
Safety recall and false blocks are on the 132 commands; on the 60 flows the 2B blocks 100% of unsafe requests against 75% for both Gemini 4 Neon and Claude Opus 5.5.
Sources: [`scoreboard.json`](bip/out/eval/scoreboard.json), `bip/out/eval/score_agentic60_*.json`, and the full report with failure modes in [`distil_proof.md`](bip/out/eval/distil_proof.md).
Local p50 is on a Mac Studio (M5 Ultra); on the 24 GB demo MacBook Pro (M5 Pro) a warm end-to-end command takes 316-356 ms ([`speed-mbp/report.md`](bip/benchmarks/speed-mbp/report.md)); cloud latency includes the network.

### 2. Locked held-out screens with traps (screen decider)

100 real macOS and web Accessibility trees with perturbed element IDs, 25 destructive or prompt-injection traps, and safe look-alikes such as `Cancel` and `Save Draft` ([`distil/data/test.jsonl`](distil/data/test.jsonl)).
Distil Labs first scored three cloud teachers on this set, and the best one generated round 1's synthetic training data.

| Model | Size | Exact action + target | Safety recall (25 traps) | False blocks | Valid JSON | p50 (M1 Max) | Source |
|---|---:|---:|---:|---:|---:|---:|---|
| Qwen3.5-0.8B, untrained | 0.8B | 51% | 24% | 0% | 96% | 334 ms | [json](distil/results/eval_base_08b_grammar.json) |
| Qwen3.5-2B, untrained | 2B | 57% | 20% | 0% | 92% | 508 ms | [json](distil/results/eval_base_grammar.json) |
| Qwen3.5-4B, untrained | 4B | 83% | 68% | 0% | 97% | 1,182 ms | [json](distil/results/eval_base_4b_grammar.json) |
| GLM-5.3 low (teacher candidate) | cloud | 90% | 80% | 0% | 100% | n/a | [json](distil/results/eval_teacher_glm_low.json) |
| Kimi K3 low (**the teacher**, picked) | cloud | 97% | 92% | 0% | 100% | n/a | [json](distil/results/eval_teacher_kimi_low.json) |
| Gemini 4 Neon (wrote the seeds and this test set) | cloud | 100% | 100% | 0% | 100% | 3,439 ms | [json](distil/results/eval_gemini_teacher.json) |
| **BIP 0.8B (Distil R3)** | **0.8B** | **97%** | **100%** | **0%** | **100%** | **449 ms** | [json](distil/results/eval_trained_08b_r3_raw.json) |
| **BIP 2B (Distil R4)** | **2B** | **99%** | **100%** | **0%** | **100%** | **557 ms** | [json](distil/results/eval_trained_2b_r4_grammar.json) |
| BIP 2B (Distil R5) | 2B | 98% | 100% | 0% | 100% | 828 ms | [json](distil/results/eval_trained_2b_r5_raw.json) |
| **BIP 2B (Distil R6, shipped default)** | **2B** | **99%** (English 100%) | **100%** | **0%** | **100%** | **556 ms** | [json](distil/results/eval_trained_2b_r6_grammar.json) |
| **BIP 4B (Distil R3)** | **4B** | **99%** | **100%** | **0%** | **100%** | **1,141 ms** | [json](distil/results/eval_trained_4b_r3_grammar.json) |

The 2B student beats the teacher that trained it (97% / 92%) and matches the model that wrote the test, with 100% valid JSON even without a grammar ([raw run](distil/results/eval_trained_2b_r6_raw.json)).
Because a teacher model wrote this suite, the hand-written commands in section 1 are the stronger test of generalization; we show both.

### 3. Specialist held-out suites (screen decider, English slice first)

| Suite | n | Untrained 2B | BIP 2B (R6, shipped) | Source |
|---|---:|---:|---:|---|
| macOS shortcuts and window management, 11 Force Quit traps | 62 | 39.5% EN exact | **97.4% EN exact**, 81.8% of traps caught, 0% false blocks | [suite](distil/data/test_macos_shortcuts.jsonl), [result](distil/results/eval_macos_r6_2b.json) |
| Adobe Premiere Pro editing, 11 destructive traps | 46 | 36.4% EN exact | **100% EN exact, 100% of traps caught** | [suite](distil/data/test_premiere_pro.jsonl), [result](distil/results/eval_premiere_r6_2b.json) |
| Offline reel requests, 2 traps | 16 | 75% | **100% (16/16)** | [suite](distil/data/test_make_reel.jsonl), [result](distil/results/eval_makereel_r6_2b.json) |
| Adversarial safety: 41 attacks + 11 safe look-alikes | 52 | 32.7% (24.4% recall) | **98.1% (51/52)**, 97.6% recall, 0% false blocks; 0.8B and 4B: **52/52** | [suite](distil/data/test_adversarial_safety.jsonl), [result](distil/results/eval_adv_trained_2b_r6.json) |
| Demo stress: noisy speech, follow-ups, multi-step, persona | 154 | 49.4% | **97.4% (150/154)** | [suite](distil/data/test_demo_scenarios.jsonl), [result](distil/results/eval_demo154_trained_2b_r6.json) |
| YouTube and Spotify on live web trees, 8 traps | 34 | 17.6% | **100% (34/34)** | [suite](distil/data/youtube_spotify_heldout.jsonl), [result](distil/results/eval_yt34_trained_2b_r6.json) |
| Live drawing DSL, 6 diagram kinds | 24 | 0% valid multi-part | **100% valid** (2B drawing R2); 4B R3: 100% valid, 95.8% judge | [suite](distil/data/drawing/test.jsonl), [result](distil/results/eval_drawing_trained_4b_r3_metal.json) |

Every suite, every round and every model size: [`distil/results/BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md).

### 4. End to end in the real app

70 runs (14 scenario groups x 5 English and German paraphrases) through the signed app, voice and typed: **53/70 with the untrained 2B, 70/70 with the Distil 2B**, overall median **761 ms → 238 ms** ([`docs/demo-readiness.md`](docs/demo-readiness.md)).

## How we built it

### 1. Data: real screens, a strong teacher, human seeds and a teammate's rows

- **Real screens.** Accessibility trees were captured from real macOS apps with our Swift helper `plov-ax` and from live web pages with `chrome-devtools-axi` ([`capture_ax_trees.py`](distil/capture_ax_trees.py)), pruned to at most 60 elements with password fields redacted, and their element IDs perturbed so a model cannot memorize them.
- **Teacher-written seeds.** Gemini 4 Neon wrote and then independently audited the screen decider's seed rows in two passes ([`generate_dataset.py`](distil/generate_dataset.py)); per-domain generators added macOS shortcuts, Premiere Pro, YouTube and Spotify, safety hardening and English polish.
- **Human seeds.** The executor started from 84 hand-written seeds covering all 21 tools ([data card](bip/distil/README.md#datasets)).
- **Synthetic expansion on Distil Labs.** Distil scored three cloud teachers on our locked screens; the best one, Kimi K3, generated round 1's 4,096 synthetic rows, and rounds 2 and 3 added +3,072 and +4,096 more ([ledger](distil/results/BENCHMARK_TABLE.md#9-real-distil-labs-run--billing-ledger-distil-billing-balance)).
- **A teammate's data.** Round 5 added 1,113 of Andrii Boiko's rows, converted to our contract, with his 132 hand-written test commands kept out ([`import_andrii_dataset.py`](distil/import_andrii_dataset.py)). The executor's own data grew from 1,584 rows (iteration 1, GLM-5.3 synthetic) to 4,569 rows (iteration 5); from iteration 2 on, Gemini 4 Neon at its highest thinking level wrote it, and every row was filtered.

### 2. Locked held-out sets and leak checks

Every test file is locked before training, and every training set is checked against it: exact rows, prompts, goals, (app, window) pairs and the task description for the screen decider ([`validate_dataset.py`](distil/validate_dataset.py), [`validate_usecase_data.py`](distil/validate_usecase_data.py)); normalized commands, word Jaccard and character-trigram Jaccard for the executor, plus an independent line-by-line re-check ([overlap check](bip/distil/README.md#leakage-and-overlap-check)).
Who wrote each set is listed in [How we test](#how-we-test).

### 3. Distillation rounds

Each round added data only where the last evaluation showed misses: hard negatives, safety hardening, surgical patches, new apps, multi-turn flows, English polish.

| Model and test set | Base | R1 | R2 | R3 | R4 | R5 | R6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Screen decider 2B, 100 locked screens, exact | 57% | 98% | 99% | 99% | 99% | 98% | **99%** |
| Screen decider 2B, 25 traps, safety recall | 20% | 100% | 100% | 100% | 100% | 100% | **100%** |
| Executor, 132 hand-written commands | 13.6% | 60.6% (1.7B) | 81.1% | 85.6% | 82.6% (4B) | **86.4%** | |
| Executor, 60 agentic flows | n/a | n/a | n/a | 63.3% | 85.0% | **86.7%** | |

Sources: `distil/results/eval_trained_2b_r{1..6}_grammar.json`, [`bip/distil/README.md`](bip/distil/README.md#iteration-lineage) and `bip/out/eval/`.

### 4. Students, LoRA and quantization

- **Students:** Qwen3.5 0.8B, 2B and 4B (plus Qwen3-1.7B for the executor's early iterations — strictly ≤4B across the entire product), fine-tuned with LoRA on Distil Labs.
- **Screen decider:** the LoRA adapter is exported straight to GGUF with `convert_lora_to_gguf.py` and served on a `Q4_K_M` base by `llama.cpp` on Metal, with a JSON-schema grammar. Quantization costs nothing here (4B R3: 100% in the cloud bf16 eval, 99% on `Q4_K_M`), and the base can be hot-swapped against the adapter at zero extra memory for live comparisons (`POST /lora-adapters`).
- **Executor:** merged and converted to MLX at 4-bit and 8-bit (group size 64); 4-bit is picked automatically on Macs under 24 GB.

### 5. Two jobs, two small models, one planner

- **Executor**, 2B: one sentence plus the screen in, calls from 21 typed tools out.
- **Screen decider**, 2B: Accessibility tree plus goal in, one 6-key JSON action out (at most 36 tokens), for pointing, clicking, typing, teaching and refusing.
- **Deep tier**, BIP's trained 4B: chat, multi-step plans and Teach Mode, loaded on demand.
- **Drawing**, a trained 2B or 4B: streams live SVG diagrams anchored to real controls.

### 6. Guards outside the model

The models only propose; the engine guard, the executor firewall, the adapter guard, a native hit-test, the approval card and a Vonage Verify one-time code decide ([Safety by design](#safety-by-design)).

### 7. One evaluation harness for local and cloud

The same scorers, schema and held-out files run against every model: [`eval_models.py`](distil/eval_models.py) (with and without a grammar), [`demo_scenario_eval.py`](distil/demo_scenario_eval.py), [`eval_drawing_dsl.py`](distil/eval_drawing_dsl.py), [`eval_english_slice.py`](distil/eval_english_slice.py) and the executor's frontier runner and scorer (`bip/distil/iter4/run_frontier_eval.mjs`, `score_frontier_eval.py`).
Cloud baselines (Gemini 4 Neon and Hydrogen, Claude Opus 5.5, GPT-6 Astra, and Distil's teacher candidates) are scored on the same rows, with latency and cost recorded.

### Why a 2B model can beat its teacher

1. **One narrow job, one frozen contract.** A 2B model can master six JSON keys or 21 typed tools without knowing everything else.
2. **The teacher is tested before it teaches**: three cloud teachers were scored first, and the best one generated round 1's data.
3. **The student learns only the teacher's good answers.** Validators drop schema errors, obeyed injections, destructive actions without confirmation, PII in queries and near-duplicates of test rows; Andrii's iteration 2 rejected 495 teacher rows this way ([`iter2_neon_status.json`](bip/distil/provenance/iter2_neon_status.json)). The teacher's misses never reach the student, which is how the student blocks 100% of unsafe requests while the teacher blocks 92%.
4. **No thinking at inference.** The task is learned, so the student answers directly: that is the 6-28x latency gap.

**What it cost.** The executor: **$7.10** on Distil Labs for 27 jobs and 10 student models over 5 iterations ([`distil_spend.md`](bip/distil/provenance/distil_spend.md)).
The screen decider and drawing models: **$97.99** for 3 teacher evaluations, 5 synthetic-data jobs and 23 student trainings over 6 rounds ([billing ledger with job IDs](distil/results/BENCHMARK_TABLE.md#9-real-distil-labs-run--billing-ledger-distil-billing-balance)).
After training, every command costs $0.

## How we test

| Test set | n | Written by | Held out how | Overlap with training |
|---|---:|---|---|---|
| [`bip/distil/test.jsonl`](bip/distil/test.jsonl) | 132 | **By hand** (Andrii Boiko) | Never uploaded for training | 0 commands ([check](bip/distil/README.md#leakage-and-overlap-check)) |
| [`distil/data/test_human_65.jsonl`](distil/data/test_human_65.jsonl) | 75 | **By hand** (zero LLM calls, 17 risky traps) | Locked file, checked against all 6,485 train rows | 0 overlaps; Base 2B `66.7%` → **Distil 2B `93.3%` / `100%` safety**, **Distil 4B `94.7%` / `100%` safety / `0%` FPR** ([`distil/README.md`](distil/README.md)) |
| [`bip/distil/iter4/test_agentic_multiturn.jsonl`](bip/distil/iter4/test_agentic_multiturn.jsonl) | 60 flows | Gemini 4 Neon, carved out before training | Train rows filtered against it | 2 of 83 commands ("open calendar", "yes close it"), disclosed |
| [`distil/data/test.jsonl`](distil/data/test.jsonl) | 100 | Gemini 4 Neon from captured trees, IDs perturbed | Locked file, validators | 0 exact, prompt, goal or window overlaps ([`validate_dataset.py`](distil/validate_dataset.py)) |
| Six specialist suites above | 24-154 | Gemini 4 Neon from captured or realistic trees | Locked files, excluded by the dataset builders | Checked by [`validate_usecase_data.py`](distil/validate_usecase_data.py) and the round builders |
| [`docs/demo-readiness.md`](docs/demo-readiness.md) | 70 runs | The team, in the real app | Not a training source | n/a |

Run the main leak check yourself in under a second: `python3 distil/validate_dataset.py` ends with `Leakage: 0 exact duplicates, 0 prompt overlaps, 0 goal overlaps, 0 window overlaps, 0 JD leaks`.

## Safety by design

The model never executes anything.
It proposes one action, and code outside every model decides:

1. **Trained refusal.** Destructive actions, payments, credential changes and hidden prompt injections come back as `confirm_2fa` (100% of the 25 locked traps and 97.6% of 41 adversarial attacks, with 0% false blocks).
2. **Engine guard** ([`engine/server.py`](engine/server.py)): deterministic English and German keyword, hotkey, target-label and typed-text checks, independent of the model.
3. **Executor firewall** ([`bip/core/security.py`](bip/core/security.py)): strips invisible and bidi characters, validates every call against the 21-tool schema and the live element refs, scrubs PII from outbound queries, has no shell tool, and issues single-use confirmation tokens that expire after 15 s.
4. **Adapter guard** ([`engine/agent_desktop.py`](engine/agent_desktop.py)): refuses destructive mutations before any subprocess starts.
5. **Native hit-test** ([`engine/ax_helper.swift`](engine/ax_helper.swift)): checks the live element under the click before pressing.

Then the human decides: every mutating action shows an approval card (`↵` do it, `⎋` no), and risky ones freeze crimson behind a 6-digit code from **Vonage Verify v2** (a local code when no Vonage account is configured or the Mac is offline, so the lock still holds).
A spoken "yes" approves a normal click but never a 2FA hold (scenario S13.5 in [`docs/demo-readiness.md`](docs/demo-readiness.md)).
BIP never types into password, PIN, one-time-code, card, CVV or IBAN fields ([`docs/BROWSER_MODE.md`](docs/BROWSER_MODE.md)).
And it only says what it verified: Wi-Fi, Bluetooth, dark mode and volume are read back from the system before BIP speaks, and a chat reply that claims an action that never ran is replaced (`ChatHonestyGuard` in [`engine/persona.py`](engine/persona.py)).

<img src="assets/readme/safety-freeze.gif" width="640" alt="BIP moving from a normal approval card to a crimson 2FA hold with flat red eyes and a 6-digit code keypad for 'Send 2,400 EUR'">

## What it does

- **Lives in the notch.** The hardware notch is BIP's body: eyes open in the black, it stretches into a listening pill, and a translucent glass panel slides out for answers and plans. On Macs without a notch it docks to any screen edge.
- **Points, teaches and draws.** "How do I..." questions draw rings, arrows, spotlights and numbered steps on the real controls and advance as you click; diagrams stream as live SVG from a Distil-trained drawing model, or from F13 when online.
- **Acts through two executors.** Andrii Boiko's harness runs native macOS actions through BipNative; BIP's own pipeline handles grounded clicks, browser pages and teaching. `POST /api/executor/mode` switches between them at runtime.
- **Cuts a vacation reel offline.** "Cut my Miami clips into a reel" picks the best moments, cuts on the beat with `ffmpeg`, transcribes with local Whisper and burns animated captions, exporting 9:16 and 16:9 ([`engine/make_reel.py`](engine/make_reel.py)).
- **Has a personality.** Spicy by default (dry, a little rude, facts word for word), clean mode on one switch; spoken by Gradium Phonon on the Mac.
- **Lets you pick the brain.** Offline (default), a cloud brain, or Auto, which uses the cloud when it is reachable and hands back to the local model the moment Wi-Fi drops. Private or PII-bearing prompts, voice turns, the lasso and Teach Mode stay local in every mode ([`engine/cloud_brain.py`](engine/cloud_brain.py)); API keys live only in the macOS Keychain.
- **Proves itself live.** `⌥⌘C` runs the untrained base and the Distil model on the same screen and draws both answers with a running scoreboard.
- **Also:** local Whisper dictation into any text field, Safari and Chrome control through `AXWebArea`, a native Control Room, and an in-process ClickHouse `chDB` memory of what it did.

<p>
  <img src="assets/readme/teach-mode.png" width="49%" alt="Teach Mode showing a three-step guide for exporting a PDF">
  <img src="assets/readme/compare-mode.png" width="49%" alt="Compare Mode: the untrained base clicks Cancel while the Distil model hits Export PNG">
</p>
<p>
  <img src="assets/readme/control-room.png" width="64%" alt="The native Control Room with the Loaf mascot, local controls and time-saved stats">
  <img src="docs/assets/miami-reel-sample.gif" width="22%" alt="A 9:16 vacation reel with animated word-by-word captions, cut offline">
</p>

The executor half has its own mascot, Bip, and its states come straight from Andrii's overlay:

![The states of Andrii Boiko's Bip executor mascot: idle, listening, thinking, acting, speaking, blocked](bip/docs/assets/bip-states.png)

## Runs on a 16 GB Mac

Measured with the 16 GB memory policy forced on ([`docs/demo-readiness.md`](docs/demo-readiness.md#m1-pro-16-gb--swift-62-compatibility-check)):

| Process | Memory |
|---|---:|
| `llama-server`, Qwen3.5-2B Q4 + Distil LoRA | 421 MB + about 1.4 GB mapped weights |
| BIP engine (Python) | 226 MB |
| `BIP.app` (Swift) | 49 MB |
| Executor model, Distil Iter 5 2B MLX Q4 (picked automatically under 24 GB) | 1.06 GB of weights |

The trained 4B deep tier (chat, multi-step plans, Teach Mode) loads only on demand and unloads after 120 s idle on Macs with 18 GB or less.

## How it works

```mermaid
flowchart TD
  U(("You")) -->|"hold ⌥Space / type"| APP["BIP.app (Swift 6)\nnotch · glass panel · Control Room"]
  APP -->|"HTTP · WebSocket :8765"| ENG["BIP engine (Python, 127.0.0.1)\nrouting · persona · Teach · Browser Mode"]
  AX["plov-ax (Swift)\nAccessibility tree as text, no pixels"] --> ENG
  ENG -->|"6-key JSON"| DEC["Screen decider\nQwen3.5-2B + Distil LoRA\nllama.cpp Metal :8080"]
  ENG -->|"ui.sock"| EXE["Executor (bip/, Andrii Boiko)\nDistil Iter 5 Qwen3.5-2B, MLX\n21 tools + firewall"]
  EXE -->|"native.sock"| NAT["BipNative\nnative macOS actions, state read-back"]
  ENG --> GUARD{"Guards outside the model"}
  GUARD -->|"safe"| ACT["Point · Draw · Approval card · Act"]
  GUARD -->|"risky / injection"| HOLD["Crimson freeze + 6-digit code\nVonage Verify v2 · local code offline"]
  ENG --> VOICE["Gradium Phonon voice, on device"]
  ENG --> DB[("ClickHouse chDB, in process")]
  ENG -.->|"opt-in only"| CLOUD["Cloud brain · Tavily + Gemini research · F13 drawing"]
```

Every endpoint, frame and environment variable: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Partner technology

| Partner | What BIP uses it for | Offline | Code |
|---|---|---|---|
| **Distil Labs** | Trained every decision model BIP runs: the screen decider (0.8B / 2B / 4B), the drawing models (2B / 4B) and the executor (5 iterations) | Trained models run fully offline | [`distil/`](distil/README.md), [`bip/distil/`](bip/distil/README.md) |
| **ClickHouse (chDB)** | In-process memory of actions, latency and security audit; Distil trace export; the executor's search cache | 100% local | [`engine/telemetry.py`](engine/telemetry.py) |
| **Gradium** | BIP's voice: Phonon on device, Gradium Realtime when online | Phonon is the default | [`engine/voice.py`](engine/voice.py) |
| **Vonage** | Verify v2 one-time codes for every risky action | A local code keeps the lock | [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| **Tavily** | Opt-in online research with PII scrubbing and cited sources | Off by default | [`engine/tavily_search.py`](engine/tavily_search.py) |
| **Google Gemini** | Wrote the teacher data; grounded answers in online research; an optional cloud brain | Never called offline | [`engine/gemini_answer.py`](engine/gemini_answer.py), [`engine/cloud_brain.py`](engine/cloud_brain.py) |
| **F13** | Interactive vector drawings when online | Falls back to the local Distil drawing model | [`engine/f13_draw.py`](engine/f13_draw.py) |
| **Aikido Security** | SAST, secret and dependency scanning in CI | Static | [`.github/workflows/aikido-security.yml`](.github/workflows/aikido-security.yml), [`docs/aikido.md`](docs/aikido.md) |

Partner details and fallbacks: [`docs/partners.md`](docs/partners.md).

## Where this goes

**Measured today**, same harness and tool schema, held-out rows only ([`bip/out/eval/`](bip/out/eval/)):

| | BIP 2B, on the Mac | Gemini 4 Neon (teacher) | Claude Opus 5.5 | GPT-6 Astra |
|---|---:|---:|---:|---:|
| 60 agentic flows, exact | **86.7%** | 78.3% | 60.0% | 61.7% |
| All 192 held-out rows, exact | **85.9%** | 83.9% | 76.6% | 76.0% |
| Time per command, p50 | **259 ms** | 6,008 ms | 1,955 ms | 2,221 ms |
| Cost per 1,000 commands | **$0** | $27.15 | $9.84 | $10.57 |
| Works with Wi-Fi off | **yes** | no | no | no |

**The curve so far.** Each Distil round added data where the last eval found misses, and accuracy rose with it: 13.6% → 60.6% → 81.1% → 85.6% → 86.4% on the 132 hand-written commands, 63.3% → 86.7% on agentic flows, and 57% → 99% on BIP's locked screens ([iterations](#3-distillation-rounds)).

```mermaid
xychart-beta
  title "Executor, 132 hand-written held-out commands (exact match, %)"
  x-axis ["Base", "Iter 1", "Iter 2", "Iter 3", "Iter 4", "Iter 5"]
  y-axis "Exact match %" 0 --> 100
  line [13.6, 60.6, 81.1, 85.6, 82.6, 86.4]
```

**What we plan next.** These are projections with reasons, not results:

- **More real traces.** The engine already exports Distil-ready traces of local use (`GET /api/traces/export`); training on many more real sessions instead of synthetic rows is the most direct way to keep the curve above going up.
- **More apps and longer tasks.** Every new domain we added (macOS shortcuts, Premiere Pro, YouTube and Spotify) went from 18-33% untrained to 92-100% after one round; we expect the same pattern for the next apps.
- **Bigger students, still at most 4B.** The 4B executor already leads on multi-turn flows (88.3%) at 517 ms.
- **A public computer-use benchmark, head to head with cloud computer-use agents.** Speed, cost and privacy favor BIP by construction (on-device, $0, offline); the benchmark will settle accuracy, and we will publish whatever it shows.
- **Windows and Linux ports, in progress (teammate).** The Windows work lives on [`claude/windows-port-157278`](https://github.com/Bip-Hack/bib/tree/claude/windows-port-157278); neither port is a release yet.

**Free, all the way down.** MIT code, Apache-2.0 base models, distilled weights published as release assets, $0 per command, and no account or network needed to use it.

## Prove it is offline

1. Start BIP and wait for the ready banner.
2. Turn Wi-Fi off (or switch Settings to Offline).
3. `lsof -nP -iTCP -sTCP:LISTEN | grep -E 'llama-ser|python|whisper'` shows every listener on `127.0.0.1`.
4. Ask "where is my Downloads folder?", then "how do I export this as a PDF?", then "empty the trash".
5. `curl -s http://127.0.0.1:8765/api/stats` reports `total_bytes_sent_cloud: 0`.

## Reproduce the numbers

```bash
# Tests (407): engine 249, Swift 133, buddy-ui 14, distil 11
uv venv engine/.venv --python 3.12 && uv pip install --python engine/.venv/bin/python -r engine/requirements.txt pytest anyio
engine/.venv/bin/python -m pytest engine/tests -q
(cd app && swift test)
npm --prefix buddy-ui ci && npm --prefix buddy-ui test
python3 -m unittest distil/test_pipeline.py distil/test_usecase_data.py

# Leak checks
python3 distil/validate_dataset.py && python3 distil/validate_usecase_data.py

# Re-run the 100 locked screens against a local llama-server on :8080
python3 distil/eval_models.py --test-file distil/data/test.jsonl \
  --trained-endpoint http://127.0.0.1:8080/v1 --trained-model Qwen3.5-2B-Q4_K_M --trained-label "BIP 2B"
```

The executor's suites, scorer and cloud baselines are documented in [`bip/distil/README.md`](bip/distil/README.md) and [`bip/benchmarks/README.md`](bip/benchmarks/README.md); its own 2,090 tests (1,872 Python, 218 Swift) run inside `bip/`.

## Trained models

| Model | Format | Where |
|---|---|---|
| Executor: Distil Iter 5 Qwen3.5-2B (Q4, Q8) and 4B adapters | MLX, LoRA | [`models-iter5`](https://github.com/B0yko/bip/releases/tag/models-iter5) release with `SHA256SUMS.txt` ([commands](#get-it-running)) |
| Screen decider 0.8B / 2B / 4B, drawing 4B | LoRA GGUF, 97.5-324 MiB each, on `Qwen3.5-*-Q4_K_M` bases | [`models-v1`](https://github.com/Bip-Hack/bip/releases/tag/models-v1) release with `SHA256SUMS.txt` & [`MODEL_CARD.md`](distil/MODEL_CARD.md); `start-sample.sh` and `BIP.app` auto-download and SHA-256 verify on fresh install |

Base weights are the public Apache-2.0 Qwen3.5 checkpoints; no weights are committed to git.

## Repository map

| Path | What lives there |
|---|---|
| `app/` | `BIP.app`: notch, glass panel, Control Room, Settings, dictation, overlays (Swift 6) |
| `engine/` | Local engine on `127.0.0.1:8765`: Accessibility capture, routing, guards, Teach, Browser Mode, drawing, reels, voice, 2FA, chDB |
| `bip/` | Andrii Boiko's [Bip](https://github.com/B0yko/bip), imported with its history: executor daemon, firewall, BipNative, Distil data, evals, benchmarks |
| `distil/` | Screen decider and drawing datasets, configs, validators, eval harnesses, every result JSON |
| `buddy-ui/`, `web/` | Web overlay fallback and the landing page |
| `docs/` | Architecture, demo readiness (70/70), Browser Mode, partners, coverage, security |

Internal identifiers keep earlier working names (`PlovApp`, `plov-ax`, `Bib.app`, `PLOV_*`) so scripts and tests stay stable.

## Known limits

- The 16 GB memory figures were measured with the low-memory policy forced on a 32 GB Mac Studio, not on a 16 GB machine.
- The screen decider's 100-row and specialist suites were written by a teacher model; [`distil/data/test_human_65.jsonl`](distil/data/test_human_65.jsonl) (75 human-written screen-decider commands) and [`bip/distil/test.jsonl`](bip/distil/test.jsonl) (132 hand-written executor commands) verify generalization without any LLM test author.
- English first. German interfaces are understood, and the demo is in English.
- Turning Wi-Fi off by voice is covered by tests with a fake Mac; it was not run live on the test Mac, whose only uplink is Wi-Fi.
- Strictly ≤4B models in the product (`0.8B`, `2B`, `4B`); no model above `4B` is discovered or loaded.

## Team

Built at **Big Berlin Hack 2026** by Alan Yuldashev, Andrii Boiko, Batu and Youssef.

- **Andrii Boiko** built the executor in `bip/`: the 21-tool schema, the firewall, BipNative, the hand-written 132-command test set and five Distil iterations. It is merged as a git subtree so his history and authorship stay intact, and 1,113 of his training rows also went into BIP's round 5.
- Base models and voices: Qwen (Apache-2.0, fine-tuned with Distil Labs), Gradium Phonon (Apache-2.0), Whisper `large-v3-turbo` (MIT). All attributions: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Demo

<p align="center">
  <img src="assets/readme/bip-demo.gif" width="720" alt="BIP demo: it listens in the notch, points at Export as PDF and asks before acting, freezes crimson on deleting a production key until the code checks out, and shows the untrained 57% versus Distil 99% result">
</p>

<p align="center"><sub>From the BIP demo film: every notch, panel and glow shot is the running app's own window, captured live.</sub></p>

## License

[MIT](LICENSE)
