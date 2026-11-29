"""Independent artifact audit. Does not start inference or change the raw measurements."""
import datetime, hashlib, json, os, subprocess, sys
from common import D,ROOT,MODELS,PROMPTS
from collections import Counter
sources=json.loads((D/'sources.json').read_text());digest={}
for key,files in sources.items():
    for item in files:
        f=MODELS/key/item['name']; assert f.stat().st_size==item['bytes']
        if item['sha256_lfs']:
            with f.open('rb') as fp: sha=hashlib.file_digest(fp,'sha256').hexdigest()
            assert sha==item['sha256_lfs'];digest[f'{key}/{f.name}']=sha
rows=list(map(json.loads,(D/'raw.jsonl').read_text().splitlines()));counts=Counter((r['model'],r['request'],r['phase']) for r in rows);expected={(k,r,p) for k in ['gg2','gg4','mx2','mx4'] for r in 'AB' for p in ['cold','warm']}
assert counts==Counter({g:10 for g in expected});assert len({(r['model'],r['request'],r['phase'],r['trial']) for r in rows})==160
assert all(r['cached_tokens']==(0 if r['phase']=='cold' else PROMPTS[r['request']]['prefix_n']) for r in rows)
allocated=0
for f in [MODELS,D,*ROOT.glob('data/bench-*')]:allocated+=int(subprocess.check_output(['du','-sk',str(f)]).split()[0])*1024
assert allocated<10_000_000_000;assert not list(MODELS.rglob('*.part'))
pids=[int(x.split()[0]) for x in subprocess.check_output(['ps','-axo','pid=,command='],text=True).splitlines() if '/opt/homebrew/bin/llama-server -m '+str(MODELS)+'/' in x];assert not pids,pids
record=dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),host=subprocess.check_output(['sysctl','-n','machdep.cpu.brand_string'],text=True).strip(),os=subprocess.check_output(['sw_vers','-productVersion'],text=True).strip(),memory_bytes=int(subprocess.check_output(['sysctl','-n','hw.memsize'])),unique_timed_responses=len(rows),per_cell={','.join(g):counts[g] for g in sorted(counts)},valid=sum(x['well_formed'] for x in rows),allocated_benchmark_bytes=allocated,running_benchmark_server_pids=pids,sha256=digest,raw_sha256=hashlib.sha256((D/'raw.jsonl').read_bytes()).hexdigest());(D/'verification.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps({k:v for k,v in record.items() if k not in ['sha256','per_cell']},indent=2))
