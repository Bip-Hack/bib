"""Render the MBP comparison from raw observations; refuse partial or copied evidence."""
import hashlib, json
from pathlib import Path
from statistics import median
from collections import Counter

D=Path(__file__).resolve().parent; air=D.parent/'speed-bench'
def rows(folder):return list(map(json.loads,(folder/'raw.jsonl').read_text().splitlines()))
mbp=rows(D); baseline=rows(air); keys=['mx2','gg2','mx4','gg4']; names={k:f"{k[-1]}B {'MLX' if k.startswith('mx') else 'llama.cpp'}" for k in keys}
fields=lambda t,k,r,p:[x for x in t if (x['model'],x['request'],x['phase'])==(k,r,p)]
def med(t,k,r,p,col='e2e_ms'):return median(x[col] for x in fields(t,k,r,p))
v=json.loads((D/'verification.json').read_text()); smoke=json.loads((D/'smoke.json').read_text()); gpu=json.loads((D/'gpu.json').read_text())
if not (v['host']=='Apple M5 Pro' and v['unique_timed_responses']==len(mbp)==160 and v['running_benchmark_server_pids']==[] and smoke['server_stopped'] and smoke['http']==200):
 raise RuntimeError('MBP verification or smoke invariants failed')
raw_digest=hashlib.sha256((D/'raw.jsonl').read_bytes()).hexdigest()
expected_raw=str(v['raw_sha256']).removeprefix('sha256:')
air_digest=hashlib.sha256((air/'raw.jsonl').read_bytes()).hexdigest()
if not (raw_digest==expected_raw and expected_raw!=air_digest):
 raise RuntimeError('raw.jsonl digest check failed')
for k in keys:
 for r in 'AB':
  for p in ['cold','warm']:
   g=fields(mbp,k,r,p)
   if sorted(x['trial'] for x in g)!=list(range(1,11)):raise RuntimeError(f'Incomplete trials for {k}/{r}/{p}')
   if not all(x['cached_tokens']==(1744 if p=='warm' else 0) and 0<x['ttft_ms']<=x['e2e_ms'] for x in g):raise RuntimeError(f'Metric invariant failed for {k}/{r}/{p}')
winner=min(keys,key=lambda k:sum(med(mbp,k,r,'warm') for r in 'AB'))
lines=['# MacBook Pro M5 Pro: offline tool-call latency','','**Speed pick: '+names[winner]+'.** Ranked by the equally weighted A and B warm medians. This tests latency and output syntax, not whether the selected tool solves the task.','','## Warm end-to-end latency','', 'Median milliseconds from request start to generation stop, excluding model load. A: voice command alone. B: a click request plus a synthetic accessibility tree. No microphone, screen capture, or real tool execution.','', '| Model and runtime | MBP A / B (ms) | Air A / B (ms) | MBP latency reduction A / B |','|---|---:|---:|---:|']
for k in keys:
 m=[med(mbp,k,r,'warm') for r in 'AB'];a=[med(baseline,k,r,'warm') for r in 'AB']; pair=lambda a:' / '.join(f'{x:,.0f}' for x in a)
 lines.append(f'| {names[k]} | {pair(m)} | {pair(a)} | '+ ' / '.join(f'{100*(1-x/y):.1f}%' for x,y in zip(m,a))+' |')
lines+=['','## MacBook Pro measurements','', 'Each entry is **cold / warm**, medians of 10 runs per phase per cell. TTFT is time to first token. Footprint is the lifetime process high-water mark and may exclude mapped GGUF weight pages.','', '| Model and runtime | Request | TTFT (ms) | End-to-end (ms) | Prefill (tok/s) | Decode (tok/s) | Footprint (GiB) | Output tokens | Valid calls | Call only |','|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
for k in keys:
 for r in 'AB':
  ph=('cold','warm'); metrics=[' / '.join(f'{med(mbp,k,r,p,c):,.0f}' for p in ph) for c in ['ttft_ms','e2e_ms','prefill_tps','generation_tps']];metrics+=[' / '.join(f'{med(mbp,k,r,p,"peak_footprint_bytes")/2**30:.2f}' for p in ph),' / '.join(f'{med(mbp,k,r,p,"output_tokens"):.0f}' for p in ph)];metrics+=[' / '.join(f'{sum(x[c] for x in fields(mbp,k,r,p))}/10' for p in ph) for c in ['well_formed','call_only']];lines+=['| '+' | '.join([names[k],r,*metrics])+' |']
version=(D/'llama-version.txt').read_text().splitlines()[0]; power=(D/'power.txt').read_text().strip()
if not (gpu['sppci_cores']=='20' and len((D/'checksums.log').read_text().splitlines())==25):
 raise RuntimeError('GPU cores or checksums.log line count mismatch')
lines+=['','## Comparability and verification','',f'- MBP: {v["host"]}, {gpu["sppci_cores"]} GPU cores, {v["memory_bytes"]/2**30:.0f} GiB, macOS {v["os"]}. At run start: {power}. Air: M5, 10 GPU cores, 24 GiB, macOS 26.6.2, AC. No power or thermal lock; this is not a chip-only comparison.',f'- Same 43 Python package pins, Python 3.13.15, MLX 0.32.5 and mlx-lm 0.32.2. llama.cpp on the MBP: `{version}`; Air: build 12359, commit `b1b770d90`.','- Same Air trial drivers, quantized weights, prompt token IDs and schemas, verified by SHA-256 before inference (`air-sha256.txt`, `checksums.log`). A: 1,765 tokens; B: 2,986. Each warm request reused exactly the 1,744-token system/tools prefix; cold reused zero.','- All 80 fresh model loads ran serially after staging. Each yielded one cold and one warm generation. Thinking off, greedy, 128-token cap, same round rotation. Cold means first generation, not empty filesystem cache. MLX uses in-process streaming; llama.cpp uses loopback streaming. Server transport is not included in MLX timing. See the [Air method](../speed-bench/report.md#method).',f'- [Raw observations](raw.jsonl), [matrix and hash audit](verification.json), [2B HTTP smoke test](smoke.json). {v["valid"]}/160 schema-valid. Smoke returned HTTP 200 and its listener was stopped; no benchmark llama-server left running.','','## Run on the MBP','','Serve the tested 2B model on loopback (Ctrl-C to stop):','','```sh','~/hack/runtime/bin/serve-2b','```','','The [launcher](serve-2b) sets offline mode, binds `127.0.0.1:8080` and disables thinking. `POST /v1/chat/completions` was checked with a real generation. To repeat the matrix without modifying these samples:','','```sh','cd ~/hack/runtime','HOME="$PWD" XDG_CACHE_HOME="$PWD/.cache" HF_HUB_OFFLINE=1 data/bench-venv/bin/python -u out/speed-bench/bench.py --runs 10 --raw "out/speed-bench/replay-$(date +%s).jsonl"','```']
lines+=['', '## Transfer notes', '', 'The tailnet rsync missed its staging deadline. Completed bytes were kept; the missing ranges came from the revision-pinned Hugging Face URLs in the Air inventory. One overlapping partial was recovered using an independently calculated Air slice hash. The final model files match all four upstream weight SHA-256 values. Diagnostic runs during transfer are excluded from the measured matrix. Homebrew finished its already-started install; no second install was run.']
if (D/'collection-mode.txt').exists() and (D/'collection-mode.txt').read_text().strip()=='staged':
    lines[3:3]=['', '**Comparison caveat:** All eight cells have 10 cold and 10 warm responses. Unlike the Air, the MBP collected one model/runtime at a time; the first three blocks were collected during staging. Treat the latency differences as observed, not a controlled chip-to-chip speedup.']
    ix=next(i for i,x in enumerate(lines) if x.startswith('- All 80 fresh model loads'))
    lines[ix]='- **Collection difference:** 80 fresh loads, each with a cold/warm pair, all inference serial. The 2B cells and 4B MLX used complete blocks collected during weight transfer; 4B llama.cpp ran after staging. Same trial code, settings and counts, but unlike the Air comparison the engines were grouped instead of rotating. Background network and disk load may affect this comparison.'
    lines[-1]=lines[-1].replace('Diagnostic runs during transfer are excluded from the measured matrix.','Complete 10-pair blocks are used without cherry-picking; the preliminary single-response smoke/pilot tests are excluded.')
warm_a=fields(mbp,'mx2','A','warm'); extra=sum(x['well_formed'] and not x['call_only'] for x in warm_a)
if extra:lines[3:3]=['',f'**Demo parser:** In {extra}/10 warm A responses, 2B MLX produced commentary before its valid calls. Parse the native tool-call blocks; if the demo requires call-only text, 2B llama.cpp produced it in all 20 warm responses.']
if (D/'cleanup.json').exists():lines+=['','[Final server and temporary-file cleanup check](cleanup.json).']
(D/'report.md').write_text('\n'.join(lines)+'\n');print('\n'.join(lines[:15]))
