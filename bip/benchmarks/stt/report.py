"""Render scored results. Decision is a separate human-readable interpretation."""
import json,subprocess
from pathlib import Path
from models import DATA
B=Path(__file__).resolve().parent
NAMES={'parakeet':'Parakeet TDT v3','nemotron':'Nemotron EN','nemo35':'Nemotron 3.5','whisper':'Whisper turbo','moonshine':'Moonshine small'}
PEOPLE={'Anna','Maksym','Priya','Siobhan','Alex','Andrii','Marta','Chloe','Dmytro','Sofia'}
def render():
 s=json.loads((B/'summary.json').read_text());raw=[json.loads(l) for l in (B/'raw.jsonl').read_text().splitlines()]; noisy=[r for r in s if r['condition']=='noisy']; lines=['# Offline command recognition on the M5 MacBook Air','', (B/'decision.md').read_text().strip(),'','## Measurements','', 'All rows describe the same 30 commands per condition. Lower is better except for exact entities and exact commands. Apple is not ranked: **needs permission** (English assets already installed).','']
 for c in ('clean','noisy'):
  lines.extend(['### '+('Clean' if c=='clean' else 'Noisy: four background voices at +10 dB SNR'),'', '| Engine | WER (errors/words) | Exact entities | Exact commands | Key-up p50 / p90 | Active RTF | Peak RAM | Model disk |','|---|---:|---:|---:|---:|---:|---:|---:|'])
  for r in (v for v in s if v['condition']==c):
   lines.append(f"| {NAMES[r['engine']]} | {r['wer']:.1%} ({r['errors']}/{r['words']}) | {r['hits']}/{r['entities']} ({r['hits']/r['entities']:.0%}) | {r['exact']}/30 | {r['median_ms']:.0f} / {r['p90_ms']:.0f} ms | {r['rtf']:.3f} | {r['footprint']/2**30:.2f} GiB | {r['size']/1e9:.3f} GB |")
  lines.append('')
 lines.extend(['### Where names break','', '| Engine | Initial command verb | Noisy app slots | Noisy person slots | Missing exact forms on noisy clips |','|---|---:|---:|---:|---|'])
 for r in noisy:
  q=[x for x in raw if x['engine']==r['engine'] and x['condition']=='noisy'];totals=lambda people,key:sum(1 for x in q for e in x[key] if (e in PEOPLE)==people); misses=', '.join(sorted(r['misses'])) or 'None';lines.append(f"| {NAMES[r['engine']]} | {sum(x['norm_hyp'][:1]==x['norm_ref'][:1] for x in q)}/30 | {totals(False,'hits')}/{totals(False,'entities')} | {totals(True,'hits')}/{totals(True,'entities')} | {misses} |")
 lines.extend(['','Case is ignored but spelling is not: a plausible homophone may be an unsafe contact match. Confirm ambiguous recipients before sending. An app/person split is diagnostic only (10 person occurrences).','','**Endpoint observations before artificial tail:** '+ '; '.join(f"{NAMES[r['engine']]} {r['condition']}: {r['endpoints']}/30" for r in s if r['engine'] in ('nemotron','nemo35'))+'.','','**Evidence:** '+str(len(raw))+' scored inferences; see `raw.jsonl`, `summary.json`, `verify.txt`. Model directories and the Python environment were retained under `data/stt/`. Allocated task disk (`du -sk data/stt out/stt-bench`) is about '+f"{sum(int(l.split()[0]) for l in subprocess.check_output(['du','-sk',str(DATA),str(B)],text=True).splitlines())*1024/1e9:.2f} GB"+' including weights, environment, WAVs, logs and scripts (8 GB limit).','',(B/'method.md').read_text().strip(),'']); 
 if (B/'endpoint.jsonl').is_file():
  e=[json.loads(l) for l in (B/'endpoint.jsonl').read_text().splitlines()]; at=next(i for i,line in enumerate(lines) if line.startswith('**Endpoint observations')); lines[at]+=' Separate unscored silence probe on command 01, in 160 ms steps: '+', '.join(NAMES[v['model']]+': '+(str(v['extra_silence_ms_at_endpoint'])+' ms extra silence' if v['extra_silence_ms_at_endpoint'] is not None else 'no signal within 5.12 s') for v in e)+'. This is audio duration, not extra compute.'
 (B/'report.md').write_text('\n'.join(lines))
 style='<style>body{font-family:var(--font-sans);color:var(--foreground)}h3{margin:0 0 3px;font-size:16px}p{margin:0 0 12px;color:var(--muted-foreground);font-size:13px}.row{display:grid;grid-template-columns:minmax(94px,1fr) minmax(72px,1.45fr) 53px 43px;align-items:center;gap:7px;height:29px;font-size:13px}.bar{background:var(--chart-1);height:8px;border-radius:4px}.n{text-align:right;font-variant-numeric:tabular-nums}.head{color:var(--muted-foreground);font-size:11px}</style>'
 h=['<!doctype html><html><head><meta charset="utf-8">'+style+'</head><body><h3>After key release in babble noise</h3><p>Bar: p90 latency, shorter is faster. Names: exact app/person slots.</p><div class="row head"><span>Engine</span><span>p90 latency</span><span></span><span>Names</span></div>'];mx=max(x['p90_ms'] for x in noisy)
 for r in sorted(noisy,key=lambda x:x['p90_ms']):h.append(f'<div class="row"><span>{NAMES[r["engine"]]}</span><div class="bar" style="width:{r["p90_ms"]/mx*100:.2f}%"></div><span class="n">{r["p90_ms"]:.0f} ms</span><span class="n">{r["hits"]}/{r["entities"]}</span></div>')
 (B/'comparison.html').write_text(''.join(h)+'</body></html>')
if __name__=='__main__':render()
