"""One fresh local server. Use /completion to see the actual first token, not a buffered tool-call delta."""
from common import *
import signal, socket, subprocess, sys, threading, urllib.request, shlex
key,req=sys.argv[1:];p=PROMPTS[req];N=p['prefix_n'];model=next((MODELS/key).glob('*.gguf'))
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
url=f'http://127.0.0.1:{port}';cmd=['/opt/homebrew/bin/llama-server','-m',str(model),'--host','127.0.0.1','--port',str(port),'--jinja','--chat-template-kwargs','{"enable_thinking":false}','--reasoning','off','-ngl','all','-np','1','-c','4096','-b','512','-ub','512','--cache-reuse','256','--no-warmup','--no-cache-idle-slots','--cache-ram','0']
proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);ready=threading.Event()
signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
logs=D/'logs';logs.mkdir(exist_ok=True)
def reader():
    with (logs/f'{key}-{req}.log').open('w') as f:
        print(shlex.join(cmd),file=f,flush=True)
        for line in proc.stdout:
            f.write(line);f.flush()
            if 'listening on http://' in line:ready.set()
    ready.set()
th=threading.Thread(target=reader,daemon=True);th.start()
def post(path,data):
    return urllib.request.urlopen(urllib.request.Request(url+path,json.dumps(data).encode(),{'Content-Type':'application/json'}),timeout=90)  # nosec B310 nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected - fixed https or loopback URL
def run(phase):
    prime=phase=='prime';ids=p['tokens'][:N] if prime else p['tokens']; data=dict(prompt=ids,n_predict=1 if prime else LIMIT,temperature=0,seed=1,cache_prompt=not prime,id_slot=0,stream=not prime,return_tokens=True)
    start=time.perf_counter();text='';first=None
    with post('/completion',data) as r:
        if prime:return json.load(r)
        for line in r:
            if not line.startswith(b'data:'):continue
            x=json.loads(line[5:]);text+=x.get('content','')
            if not x.get('stop') and first is None:first=time.perf_counter()
            if x.get('stop'):break
    end=time.perf_counter();t=x['timings'];assert x['stop'] and first is not None;rec=row(phase,p,t['prompt_n'],first,end,start,t['prompt_per_second'],t['predicted_per_second'],text,x.get('stop_type',''),proc.pid,t['predicted_n']);rec.update(timings=t,server_pid=proc.pid);return rec
try:
    if not ready.wait(45) or proc.poll() is not None:raise RuntimeError(f'startup failed; see logs/{key}-{req}.log')
    with post('/tokenize',dict(content=p['text'],add_special=False,parse_special=True)) as r:assert json.load(r)['tokens']==p['tokens']
    cold=run('cold');run('prime');warm=run('warm');print(json.dumps([cold,warm]))
finally:
    proc.terminate()
    try:proc.wait(5)
    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    th.join(2)
