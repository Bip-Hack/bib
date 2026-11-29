"""Refuse partial runs, score each hypothesis against the matching verified WAV."""
from collections import Counter
import json,re,unicodedata
from pathlib import Path
from corpus import D,digest,np,read,H
from models import DATA
B=Path(__file__).resolve().parent
SMALL='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split();TENS='zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split(); ORD='zeroth first second third fourth fifth sixth seventh eighth ninth tenth'.split()
def norm(s):
 s=unicodedata.normalize('NFKC',s).casefold().replace('’',"'"); s=re.sub(r'(?<=\w)[.\'’](?=\w)', '',s); s=re.sub(r'lo[-‐‑]fi','lofi',s); s=re.sub(r'\b(\d+)(?:st|nd|rd|th)\b',lambda m: ORD[int(m[1])] if int(m[1])<len(ORD) else m[0],s); tokens=re.findall(r'[^\W_]+',s); out=[];i=0
 while i<len(tokens):
  t=tokens[i];i+=1
  if t in SMALL:t=str(SMALL.index(t))
  elif t in TENS:
   n=10*TENS.index(t)
   if i<len(tokens) and tokens[i] in SMALL[1:10]:n+=SMALL.index(tokens[i]);i+=1
   t=str(n)
  out.append(t)
 return out
def edits(a,b):
 d=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  nxt=[i]
  for j,y in enumerate(b,1):nxt.append(min(d[j]+1,nxt[-1]+1,d[j-1]+(x!=y)))
  d=nxt
 return d[-1]
def has(entity,h):
 e=norm(entity);return any(h[i:i+len(e)]==e for i in range(len(h)))
def score(klist):
 manifest=json.loads((D/'manifest.json').read_text())
 if not (len({x['reference'] for x in manifest})==len(manifest)==30 and len({r['voice'] for r in manifest})>=4):
  raise RuntimeError('Manifest count or voice diversity invariant failed')
 ids={r['id']:r for r in manifest}; hashes={}
 for id,r in ids.items():
  c,n=(read(D/f'{id}-{s}.wav') for s in ('clean','noisy'))
  if not (len(c)==len(n)==r['samples'] and H<=len(c)<=5*H):raise RuntimeError(f'Sample length mismatch for {id}')
  if not (abs(10*np.log10(np.mean(c*c)/np.mean((n-c)**2))-10)<.01):raise RuntimeError(f'SNR mismatch for {id}')
  for s in ('clean','noisy'):
   hashes[id,s]=digest(D/f'{id}-{s}.wav')
   if hashes[id,s]!=str(r['sha256'][s]).removeprefix('sha256:'):raise RuntimeError(f'Audio SHA mismatch for {id}-{s}')
 if len(set(hashes.values()))!=60:raise RuntimeError('Expected 60 unique WAV digests')
 raw=[]; summary=[]
 for k in klist:
  for s in ('clean','noisy'):
   rows=[json.loads(l) for l in (B/f'{k}-{s}.jsonl').read_text().splitlines()]
   if not (len(rows)==30 and set(r['id'] for r in rows)==set(ids)):raise RuntimeError(f'Row set mismatch for {k}-{s}')
   for r in rows:
    tag=r['id']
    if not (r['sha256']==hashes[tag,s] and (r['engine'],r['condition'])==(k,s) and r['offline'] is True):raise RuntimeError(f'Row header mismatch for {tag}')
    a,b=norm(r['reference']),norm(r['text'])
    if not (r['reference']==ids[tag]['reference'] and r['entities']==ids[tag]['entities'] and r['duration_s']==ids[tag]['samples']/H):raise RuntimeError(f'Row reference mismatch for {tag}')
    if not all(0<r[x]<float('inf') for x in ('latency_ms','active_s','rtf','peak_rss_bytes','peak_footprint_bytes','model_bytes')):raise RuntimeError(f'Invalid numeric field for {tag}')
    r.update(errors=edits(a,b),words=len(a),hits=[e for e in r['entities'] if has(e,b)],norm_ref=a,norm_hyp=b); raw.append(r)
   total=lambda key:sum(r[key] for r in rows); allents=sum(len(r['entities']) for r in rows); hits=sum(len(r['hits']) for r in rows);lat=[r['latency_ms'] for r in rows];summary.append(dict(engine=k,condition=s,errors=total('errors'),words=total('words'),wer=total('errors')/total('words'),hits=hits,entities=allents,median_ms=float(np.median(lat)),p90_ms=float(np.percentile(lat,90)),rtf=total('active_s')/total('duration_s'),rss=max(r['peak_rss_bytes'] for r in rows),footprint=max(r['peak_footprint_bytes'] for r in rows),size=rows[0]['model_bytes'],exact=sum(r['errors']==0 for r in rows),endpoints=sum(r['endpoint_on_real_audio'] is True for r in rows),misses=dict(Counter(e for r in rows for e in r['entities'] if e not in r['hits']))))
 (B/'raw.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in raw));(B/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(f'PASS: {len(klist)} engines × 2 conditions × 30 commands = {len(raw)} rows; all 60 SHA-256 hashes, durations, labels, SNR and numeric fields verified.');return summary
if __name__=='__main__':
 import sys
 if not (norm("I’m 10 minutes late.")==norm("I'm ten minutes late") and norm('2nd')==norm('second') and norm('34')==norm('thirty-four')):raise RuntimeError('norm self-check failed')
 if not (not has('Anna',norm('Hannah')) and not has('FaceTime',norm('face time'))):raise RuntimeError('has self-check failed')
 if edits(['a','b'],['b','c'])!=2:raise RuntimeError('edits self-check failed')
 score(sys.argv[1:] or ['parakeet','nemotron','nemo35','whisper','moonshine'])
