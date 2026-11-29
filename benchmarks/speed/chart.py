"""Render the warm E2E medians, without external libraries or network requests."""
import json
from statistics import median
from common import D
rows=list(map(json.loads,(D/'raw.jsonl').read_text().splitlines()));cells={}
for k in ['mx2','gg2','mx4','gg4']:
    for r in 'AB':
        g=[x['e2e_ms'] for x in rows if x['model']==k and x['request']==r and x['phase']=='warm']
        if len(g)!=10:raise RuntimeError(f'Expected 10 warm trials for {k}/{r}, got {len(g)}')
        cells[k,r]=median(g)
parts=['''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font:14px var(--font-sans);color:var(--foreground);margin:0}h3{font-size:16px;margin:0 0 6px}p{margin:0 0 13px;color:var(--muted-foreground)}.group{display:grid;grid-template-columns:90px minmax(90px,1fr) 62px;gap:3px 8px;margin:9px 0;align-items:center}strong{grid-row:span 2}.track{height:9px;background:var(--secondary);border-radius:3px;overflow:hidden}.bar{height:9px;background:var(--chart-1)}.screen{background:var(--chart-2)}small{font-variant-numeric:tabular-nums;text-align:right}.legend{display:inline-block;width:9px;height:9px;margin:0 4px 0 10px}.legend:first-child{margin-left:0}</style><h3>Time to finish a tool-call response</h3><p>Warm cache · median of 10 · lower is better</p><div><i class="legend bar"></i>Voice only <i class="legend screen"></i>Voice + screen</div>''']
for k in sorted({k for k,r in cells},key=lambda k:cells[k,'A']+cells[k,'B']):
    parts.append(f'<div class="group"><strong>{k[-1]}B {"MLX" if k.startswith("mx") else "llama.cpp"}</strong>')
    for r in 'AB':
        v=cells[k,r];parts.append(f'<div class="track"><div class="bar {"screen" if r=="B" else ""}" style="width:{100*v/max(cells.values()):.2f}%"></div></div><small>{v:,.0f} ms</small>')
    parts.append('</div>')
(D/'warm-latency.html').write_text(''.join(parts))
