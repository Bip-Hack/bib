"""Rescore stored output only; leave all timings, output, order and counters unchanged."""
from common import D,score
import json
raw=D/'raw.jsonl';rows=list(map(json.loads,raw.read_text().splitlines()))
if len(rows)!=160:raise RuntimeError(f'Expected 160 rows, got {len(rows)}')
for x in rows:
    x['well_formed'],x['call_only'],x['calls']=score(x['output'],x['finish'])
contents=''.join(json.dumps(x)+'\n' for x in rows)
if contents!=raw.read_text():
    stage=raw.with_suffix('.scored');stage.write_text(contents);stage.replace(raw)
print('Well-formed, call-only, total:',sum(x['well_formed'] for x in rows),sum(x['call_only'] for x in rows),len(rows))
