# MacBook Pro M5 Pro: offline tool-call latency

**Speed pick: 2B MLX.** Ranked by the equally weighted A and B warm medians. This tests latency and output syntax, not whether the selected tool solves the task.

**Demo parser:** In 10/10 warm A responses, 2B MLX produced commentary before its valid calls. Parse the native tool-call blocks; if the demo requires call-only text, 2B llama.cpp produced it in all 20 warm responses.

**Comparison caveat:** All eight cells have 10 cold and 10 warm responses. Unlike the Air, the MBP collected one model/runtime at a time; the first three blocks were collected during staging. Treat the latency differences as observed, not a controlled chip-to-chip speedup.

## Warm end-to-end latency

Median milliseconds from request start to generation stop, excluding model load. A: voice command alone. B: a click request plus a synthetic accessibility tree. No microphone, screen capture, or real tool execution.

| Model and runtime | MBP A / B (ms) | Air A / B (ms) | MBP latency reduction A / B |
|---|---:|---:|---:|
| 2B MLX | 356 / 316 | 553 / 690 | 35.6% / 54.2% |
| 2B llama.cpp | 391 / 442 | 727 / 954 | 46.1% / 53.7% |
| 4B MLX | 585 / 1,193 | 1,201 / 2,665 | 51.2% / 55.2% |
| 4B llama.cpp | 773 / 985 | 1,520 / 2,274 | 49.2% / 56.7% |

## MacBook Pro measurements

Each entry is **cold / warm**, medians of 10 runs per phase per cell. TTFT is time to first token. Footprint is the lifetime process high-water mark and may exclude mapped GGUF weight pages.

| Model and runtime | Request | TTFT (ms) | End-to-end (ms) | Prefill (tok/s) | Decode (tok/s) | Footprint (GiB) | Output tokens | Valid calls | Call only |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2B MLX | A | 261 / 20 | 525 / 356 | 6,992 / 1,059 | 204 / 202 | 2.42 / 2.91 | 53 / 67 | 10/10 / 10/10 | 10/10 / 0/10 |
| 2B MLX | B | 423 / 181 | 558 / 316 | 7,238 / 6,876 | 206 / 206 | 2.50 / 3.64 | 27 / 27 | 10/10 / 10/10 | 10/10 / 10/10 |
| 2B llama.cpp | A | 352 / 39 | 720 / 391 | 5,029 / 546 | 143 / 148 | 0.29 / 0.33 | 53 / 53 | 10/10 / 10/10 | 10/10 / 10/10 |
| 2B llama.cpp | B | 604 / 266 | 785 / 442 | 4,951 / 4,681 | 144 / 147 | 0.29 / 0.33 | 27 / 27 | 10/10 / 10/10 | 10/10 / 10/10 |
| 4B MLX | A | 577 / 40 | 1,123 / 585 | 3,168 / 532 | 99 / 98 | 3.82 / 4.59 | 53 / 53 | 10/10 / 10/10 | 10/10 / 10/10 |
| 4B MLX | B | 945 / 412 | 1,709 / 1,193 | 3,218 / 3,016 | 97 / 96 | 3.94 / 5.51 | 73 / 74 | 10/10 / 10/10 | 0/10 / 0/10 |
| 4B llama.cpp | A | 826 / 86 | 1,513 / 773 | 2,140 / 246 | 76 / 76 | 0.46 / 0.56 | 53 / 53 | 10/10 / 10/10 | 10/10 / 10/10 |
| 4B llama.cpp | B | 1,398 / 622 | 1,763 / 985 | 2,138 / 2,001 | 74 / 75 | 0.47 / 0.57 | 28 / 28 | 10/10 / 10/10 | 10/10 / 10/10 |

## Comparability and verification

- MBP: Apple M5 Pro, 20 GPU cores, 24 GiB, macOS 26.5.2. At run start: Now drawing from 'Battery Power'. Air: M5, 10 GPU cores, 24 GiB, macOS 26.6.2, AC. No power or thermal lock; this is not a chip-only comparison.
- Same 43 Python package pins, Python 3.13.15, MLX 0.32.5 and mlx-lm 0.32.2. llama.cpp on the MBP: `version: 1.1.0 (build 12774, commit 171527522)`; Air: build 12359, commit `b1b770d90`.
- Same Air trial drivers, quantized weights, prompt token IDs and schemas, verified by SHA-256 before inference (`air-sha256.txt`, `checksums.log`). A: 1,765 tokens; B: 2,986. Each warm request reused exactly the 1,744-token system/tools prefix; cold reused zero.
- **Collection difference:** 80 fresh loads, each with a cold/warm pair, all inference serial. The 2B cells and 4B MLX used complete blocks collected during weight transfer; 4B llama.cpp ran after staging. Same trial code, settings and counts, but unlike the Air comparison the engines were grouped instead of rotating. Background network and disk load may affect this comparison.
- [Raw observations](raw.jsonl), [matrix and hash audit](verification.json), [2B HTTP smoke test](smoke.json). 160/160 schema-valid. Smoke returned HTTP 200 and its listener was stopped; no benchmark llama-server left running.

## Run on the MBP

Serve the tested 2B model on loopback (Ctrl-C to stop):

```sh
~/hack/runtime/bin/serve-2b
```

The launcher (`~/hack/runtime/bin/serve-2b`) sets offline mode, binds `127.0.0.1:8080` and disables thinking. `POST /v1/chat/completions` was checked with a real generation. To repeat the matrix without modifying these samples:

```sh
cd ~/hack/runtime
HOME="$PWD" XDG_CACHE_HOME="$PWD/.cache" HF_HUB_OFFLINE=1 data/bench-venv/bin/python -u out/speed-bench/bench.py --runs 10 --raw "out/speed-bench/replay-$(date +%s).jsonl"
```

## Transfer notes

The tailnet rsync missed its staging deadline. Completed bytes were kept; the missing ranges came from the revision-pinned Hugging Face URLs in the Air inventory. One overlapping partial was recovered using an independently calculated Air slice hash. The final model files match all four upstream weight SHA-256 values. Complete 10-pair blocks are used without cherry-picking; the preliminary single-response smoke/pilot tests are excluded. Homebrew finished its already-started install; no second install was run.

[Final server and temporary-file cleanup check](cleanup.json).
