"""One fresh MLX process/model load; one cold request, prime just system+tools, one warm request."""
from common import *
import sys
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models.cache import make_prompt_cache
key,req=sys.argv[1:];p=PROMPTS[req];N=p['prefix_n'];m,tok=load(str(MODELS/key));mx.eval(m.parameters())
if tok.encode(p['text'],add_special_tokens=False)!=p['tokens']:
    raise RuntimeError('MLX tokenizer output mismatch')
records=[]
for phase in ('cold','warm'):
    ids=p['tokens'];cache=None
    if phase=='warm':
        cache=make_prompt_cache(m);m(mx.array(ids[:N])[None],cache=cache);mx.eval([c.state for c in cache]);mx.synchronize();ids=ids[N:]
    first=None;text='';start=time.perf_counter()
    for x in stream_generate(m,tok,ids,prompt_cache=cache,max_tokens=LIMIT,prefill_step_size=512):
        if first is None:first=time.perf_counter()
        text+=x.text
    end=time.perf_counter();records.append(row(phase,p,x.prompt_tokens,first,end,start,x.prompt_tps,x.generation_tps,text,x.finish_reason,os.getpid(),x.generation_tokens))
print(json.dumps(records))
