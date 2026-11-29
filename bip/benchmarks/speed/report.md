# Local voice-agent model latency

Apple M5 MacBook Air (10 GPU cores) · 24 GiB unified memory · macOS 26.6.2 (25G83), AC power. Base **instruct** weights, text only, GGUF Q4_K_M vs MLX affine 4-bit (group size 64), greedy decoding, thinking disabled; no actions executed. Times exclude model loading, speech, UI automation and tool execution.

## Measured latency

Medians of 10 separate model loads per cell; **C / W = cold / warm**, TTFT = time to first token. A is the voice command alone; B includes the screen. End-to-end (E2E) ends at model stop, not the first parseable function. RAM is the median process high-water mark through each phase (warm includes prefix priming); file sizes exclude tokenizer metadata.

| Model | Runtime | Request | TTFT C / W (ms) | E2E C / W (ms) | Prefill C / W (tok/s) | Decode C / W (tok/s) | Peak footprint C / W (GiB) | Weights (GB) | Well-formed C / W |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| 2B | llama.cpp | A | 798 / 67 | 1,455 / 727 | 2,213 / 314 | 79 / 79 | 0.25 / 0.28 | 1.281 | 10/10 / 10/10 |
| 2B | llama.cpp | B | 1,382 / 622 | 1,715 / 954 | 2,161 / 1,999 | 78 / 78 | 0.25 / 0.29 | 1.281 | 10/10 / 10/10 |
| 2B | MLX | A | 561 / 33 | 1,077 / 553 | 3,195 / 643 | 104 / 103 | 2.27 / 2.63 | 1.059 | 10/10 / 10/10 |
| 2B | MLX | B | 942 / 425 | 1,209 / 690 | 3,198 / 2,927 | 105 / 105 | 2.35 / 3.34 | 1.059 | 10/10 / 10/10 |
| 4B | llama.cpp | A | 2,036 / 147 | 3,407 / 1,520 | 867 / 144 | 38 / 38 | 0.42 / 0.52 | 2.741 | 10/10 / 10/10 |
| 4B | llama.cpp | B | 3,532 / 1,554 | 4,251 / 2,274 | 846 / 799 | 38 / 38 | 0.42 / 0.52 | 2.741 | 10/10 / 10/10 |
| 4B | MLX | A | 1,411 / 81 | 2,532 / 1,201 | 1,274 / 286 | 48 / 48 | 3.64 / 4.36 | 2.367 | 10/10 / 10/10 |
| 4B | MLX | B | 2,391 / 1,064 | 3,983 / 2,665 | 1,275 / 1,175 | 47 / 47 | 3.67 / 5.13 | 2.367 | 10/10 / 10/10 |

**RAM sizing:** macOS physical footprint can exclude clean, file-backed GGUF weight pages. The 0.x GiB llama.cpp figures are not the total RAM needed to run the model. Allow roughly the peak warm footprint plus one resident GGUF: 1.48 GiB for 2B, 3.07 GiB for 4B. This is a sizing estimate, not a measured system-wide RAM delta. MLX peaks above are its measured process footprint.

## Choice for the hackathon

- **A, warm E2E:** 2B MLX 553 ms; 2B llama.cpp 727 ms; 4B MLX 1,201 ms; 4B llama.cpp 1,520 ms.
- **B, warm E2E:** 2B MLX 690 ms; 2B llama.cpp 954 ms; 4B llama.cpp 2,274 ms; 4B MLX 2,665 ms.

**Speed pick: 2B on MLX**, lowest mean of the A and B warm medians with equal request weight. Choose size on held-out tool-selection quality before fine-tuning; syntactic validity is not accuracy. Distillation can change response length and therefore end-to-end latency, even at unchanged token throughput.

4B MLX, request B: 10/10 warm replies added commentary before a valid call (median 74 output tokens). E2E includes that commentary; the decode-rate column separates token speed from response length.

## Workload and cache check

A: “set volume to 30 and open Spotify” (no screen). B: “click the second video” with the synthetic 1,221-token accessibility list. Both share 18 tool schemas and the same 1,744-token system+tools prefix. The cold and warm request have identical full context, but **no user tokens** are reused for warm. Real output lengths are reported, not padded to a target. A call can be well-formed even if the model adds spoken commentary first. The final column checks the stricter call-only response requested by the system prompt.

| Model/runtime | Request | Total prompt | Warm cached | Warm processed | Output tokens C / W | Call only C / W |
|---|---|---:|---:|---:|---:|---|
| 2B llama.cpp | A | 1,765 | 1,744 | 21 | 53 / 53 | 10/10 / 10/10 |
| 2B llama.cpp | B | 2,986 | 1,744 | 1,242 | 27 / 27 | 10/10 / 10/10 |
| 2B MLX | A | 1,765 | 1,744 | 21 | 53 / 53 | 10/10 / 10/10 |
| 2B MLX | B | 2,986 | 1,744 | 1,242 | 27 / 27 | 10/10 / 10/10 |
| 4B llama.cpp | A | 1,765 | 1,744 | 21 | 53 / 53 | 10/10 / 10/10 |
| 4B llama.cpp | B | 2,986 | 1,744 | 1,242 | 28 / 28 | 10/10 / 10/10 |
| 4B MLX | A | 1,765 | 1,744 | 21 | 53 / 53 | 10/10 / 10/10 |
| 4B MLX | B | 2,986 | 1,744 | 1,242 | 74 / 74 | 0/10 / 0/10 |

## Method

- Each trial starts a new process and loads the model; the first **generation** request is cold. OS file cache and compiled Metal kernels may already be warm. All measured inference is serial. Sample collection restarted from zero after all four downloads finished. Each round runs all eight cells once with rotating model order and alternating A/B priority. The download-overlapping setup samples in `logs/download-pilot.jsonl` are excluded from every median. No temperature or power lock; normal host load and thermal variation remain.
- To measure the model step, render Qwen’s Jinja template once with `enable_thinking=False`. Assert on each trial that the runtime tokenizer agrees on the entire prompt. Feed identical pretokenized input to both; chat templating, tokenization and downstream parsing are outside the timers.
- llama.cpp build 12359 (`b1b770d90`), Metal, one slot, full GPU offload, `--jinja --cache-reuse 256 --no-warmup`. Loopback `/completion` SSE exposes the first sampled token rather than a buffered OpenAI tool-call object. Prime the slot with only the shared prefix (one throwaway prediction); use `prompt_n` to verify the warm request actually skipped prefix tokens. The server explicitly disables `--cache-reuse 256` (arbitrary chunk shifting is unsupported by this hybrid context); ordinary contiguous prefix caching still works. `--cache-ram 0` disables the separate host prompt-cache pool, not reuse inside the active slot. Exact invocation in `llama_trial.py` and each `logs/gg*-*.log`.
- MLX-LM 0.32.2, MLX 0.32.5, Python 3.13.15; `stream_generate`, greedy, Metal. Fresh prompt cache constructed with a forward pass over only the prefix; synchronize before timing. The new request supplies all remaining user and assistant-header tokens.
- TTFT: client start to first sampled token event, including local transport for llama.cpp only. E2E: same start to end of generation; limit 128 tokens. Prefill/decode are each runtime’s native counters; MLX prompt throughput includes its first sampled token. Warm prefill rate for a very short suffix is not sustained throughput.
- Darwin `proc_pid_rusage` lifetime peak physical footprint, read after each response, same metric for both engines. Not total system RAM or a sum of mapped weights and GPU allocations. Well-formed = one or two complete native calls parse to declared names with schema-valid arguments, with no token-limit truncation; Qwen permits prose before its first call. Call-only additionally disallows preceding prose. Neither checks semantic accuracy.

## Reproduce

From the project root (a fresh checkout or a new output destination for a fresh run; the driver resumes completed samples if `raw.jsonl` is present):

```sh
cd /Users/andrii/Projects/career/big-berlin-hack-28-11
uv venv --python 3.13 data/bench-venv
uv pip install --no-cache --python data/bench-venv -r out/speed-bench/requirements.lock
python3 out/speed-bench/fetch.py
python3 out/speed-bench/fixtures.py
data/bench-venv/bin/python out/speed-bench/prompts.py
python3 -u out/speed-bench/bench.py --runs 10
data/bench-venv/bin/python out/speed-bench/score.py
data/bench-venv/bin/python out/speed-bench/report.py
python3 out/speed-bench/verify.py
python3 out/speed-bench/chart.py
```

Exact per-row driver command: `python3 -u out/speed-bench/bench.py --models KEY --runs 10` runs A and B. `gg2`, `gg4` = llama.cpp; `mx2`, `mx4` = MLX. Individual untallied cold/warm pair: `data/bench-venv/bin/python out/speed-bench/{llama_trial.py|mlx_trial.py} KEY {A|B}` (choose the corresponding file and one request). `sources.json` records revision URLs, file sizes and upstream LFS SHA-256 digests, checked by `fetch.py`. `requirements.lock` pins all Python packages.

## Evidence

`raw.jsonl`: 160 timed responses. `prompts.json`: both exact rendered prompts and token IDs. `tools.json`, `screen.txt`: synthetic fixtures. `logs/`: last startup and execution diagnostics per cell.

**Retained model sources:**
- gg2: [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae)
- gg4: [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523)
- mx2: [bobkitchen/Qwen3.5-2B-Text-4bit](https://huggingface.co/bobkitchen/Qwen3.5-2B-Text-4bit/tree/d72a43eff6c8c52e805e7b9a5c84e349baf78a5f)
- mx4: [bobkitchen/Qwen3.5-4B-Text-4bit](https://huggingface.co/bobkitchen/Qwen3.5-4B-Text-4bit/tree/bbad837ea6c860d8258fdee0cf31ed48165d64fd)

`verification.json` records the independent counts, hashes, allocated disk and server cleanup check. `warm-latency.html` plots the warm E2E columns.

### Replay one specific row

The following commands write to separate replay files and leave the measured `raw.jsonl` intact. As above, run from the project root.

```sh
python3 -u out/speed-bench/bench.py --models gg2 --requests A --runs 10 --raw out/speed-bench/replay-gg2-A.jsonl
python3 -u out/speed-bench/bench.py --models gg2 --requests B --runs 10 --raw out/speed-bench/replay-gg2-B.jsonl
python3 -u out/speed-bench/bench.py --models mx2 --requests A --runs 10 --raw out/speed-bench/replay-mx2-A.jsonl
python3 -u out/speed-bench/bench.py --models mx2 --requests B --runs 10 --raw out/speed-bench/replay-mx2-B.jsonl
python3 -u out/speed-bench/bench.py --models gg4 --requests A --runs 10 --raw out/speed-bench/replay-gg4-A.jsonl
python3 -u out/speed-bench/bench.py --models gg4 --requests B --runs 10 --raw out/speed-bench/replay-gg4-B.jsonl
python3 -u out/speed-bench/bench.py --models mx4 --requests A --runs 10 --raw out/speed-bench/replay-mx4-A.jsonl
python3 -u out/speed-bench/bench.py --models mx4 --requests B --runs 10 --raw out/speed-bench/replay-mx4-B.jsonl
```
