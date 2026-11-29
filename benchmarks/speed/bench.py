"""Serial, rotating trials. Resumes only complete pairs in raw.jsonl. No concurrent inference."""
import argparse, collections, datetime, json, os, select, signal, subprocess, sys, time, traceback
from common import *
a=argparse.ArgumentParser();a.add_argument('--models',nargs='+',default=['mx2','gg2','mx4','gg4']);a.add_argument('--requests',nargs='+',choices=['A','B'],default=['A','B']);a.add_argument('--raw',type=Path,default=D/'raw.jsonl');a.add_argument('--runs',type=int,default=10);a.add_argument('--seconds',type=int,default=2100);args=a.parse_args();stop=time.monotonic()+args.seconds
raw=args.raw;raw.touch(exist_ok=True);counts=collections.Counter((x['model'],x['request']) for x in map(json.loads,raw.read_text().splitlines()) if x['phase']=='cold');disabled=set();logs=D/'logs';logs.mkdir(exist_ok=True)
def available(k):
    folder=MODELS/k
    if k.startswith('gg'):return any(folder.glob('*.gguf'))
    return all((folder/name).is_file() for name in ['config.json','tokenizer.json','tokenizer_config.json','chat_template.jinja','model.safetensors','model.safetensors.index.json'])
def waitfiles():
    from contextlib import closing
    with closing(select.kqueue()) as q:
        fds=[os.open(MODELS/k,os.O_RDONLY) for k in args.models];ev=[select.kevent(fd,filter=select.KQ_FILTER_VNODE,flags=select.KQ_EV_ADD,fflags=select.KQ_NOTE_WRITE) for fd in fds]
        try:q.control(ev,1,min(30,max(0,stop-time.monotonic())))
        finally:
            for fd in fds:os.close(fd)
def trial(k,r):
    cmd=[str(PY),str(D/('mlx_trial.py' if k.startswith('mx') else 'llama_trial.py')),k,r];env={**os.environ,'HF_HUB_OFFLINE':'1','HF_HOME':str(ROOT/'data/bench-hf'),'TOKENIZERS_PARALLELISM':'false','PYTHONDONTWRITEBYTECODE':'1'}
    with (logs/f'{k}-{r}-driver.log').open('w') as log:
        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=log,text=True,start_new_session=True,env=env)
        try:
            output,_=p.communicate(timeout=min(175,stop-time.monotonic()))
            if p.returncode!=0:raise RuntimeError(f'Trial process failed: {(p.returncode,log.name)}')
            return json.loads(output)
        finally:
            if p.poll() is None:
                os.killpg(p.pid,signal.SIGTERM)
                try:p.wait(5)
                except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
while time.monotonic()<stop:
    # Prefer the least sampled cell; alternate A/B and rotate size/runtime within each round.
    cells=[(k,r) for k in args.models for r in args.requests if k not in disabled and counts[k,r]<args.runs]
    if not cells:break
    ready=[c for c in cells if available(c[0])]
    if not ready:waitfiles();continue
    def rank(c):
        k,r=c;i=counts[c];j=args.models.index(k);return (i,((r=='B')+(i+j)%2)%2,(j+i)%len(args.models))
    k,r=min(ready,key=rank);i=counts[k,r]+1;start=datetime.datetime.now(datetime.timezone.utc).isoformat();print('START',start,k,r,i,flush=True)
    try:
        rows=trial(k,r)
        if [x['phase'] for x in rows]!=['cold','warm']:raise RuntimeError('Unexpected trial phases')
        if not (rows[0]['cached_tokens']==0 and 0<rows[1]['cached_tokens']<=PROMPTS[r]['prefix_n']):raise RuntimeError(f"Invalid cached_tokens: {[(x['phase'],x['cached_tokens']) for x in rows]}")
        for x in rows:
            if not (0<x['ttft_ms']<=x['e2e_ms'] and min(x['prefill_tps'],x['generation_tps'],x['output_tokens'])>0):raise RuntimeError('Invalid trial metrics')
            x.update(model=k,request=r,trial=i,started_at=start,model_file_bytes=next((MODELS/k).glob('*.gguf' if k.startswith('gg') else '*.safetensors')).stat().st_size)
        with raw.open('a') as f:f.write(''.join(json.dumps(x)+'\n' for x in rows));f.flush();os.fsync(f.fileno())
        counts[k,r]+=1;print('OK',k,r,i,[(round(x['ttft_ms']),round(x['e2e_ms']),x['cached_tokens'],x['well_formed']) for x in rows],flush=True)
    except Exception as e:
        print('ERROR',k,r,i,repr(e),flush=True);traceback.print_exc();disabled.add(k)
print('END',dict(counts),'disabled',sorted(disabled),flush=True);sys.exit(int(any(counts[k,r]!=args.runs for k in args.models for r in args.requests)))
