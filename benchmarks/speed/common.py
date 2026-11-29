import ctypes, json, re, time, os
from pathlib import Path
D=Path(__file__).resolve().parent; ROOT=D.parents[1]; MODELS=ROOT/'data/speed-models'; PY=ROOT/'data/bench-venv/bin/python'
PROMPTS=json.loads((D/'prompts.json').read_text()); TOOLS={x['function']['name']:x['function']['parameters'] for x in json.loads((D/'tools.json').read_text())}
LIMIT=128

def ram(pid):
    # Darwin rusage_info_v4: 16-byte UUID, then uint64 fields; max footprint is field 28 (zero based).
    buf=(ctypes.c_uint64*60)(); ret=ctypes.CDLL('/usr/lib/libproc.dylib',use_errno=True).proc_pid_rusage(pid,4,ctypes.byref(buf))
    if ret:raise OSError(ctypes.get_errno(),'proc_pid_rusage')
    if not (buf[30]>=buf[9]>0):raise RuntimeError(f'Invalid rusage footprint: {(buf[30],buf[9])}')
    return buf[30]

def validate(text):
    # Strict whole-response native Qwen tool syntax; the benchmark never executes calls.
    import jsonschema
    try:
        blocks=text.strip().split('</tool_call>');out=[]
        if blocks.pop() or not 1<=len(blocks)<=2:return False,[]
        for block in blocks:
            matched=re.fullmatch(r'\s*<tool_call>\s*<function=(\w+)>(.*?)</function>\s*',block,re.S)
            if not matched:return False,[]
            name,body=matched.groups();props={};schema=TOOLS[name];body=body.strip()
            while body:
                param=re.match(r'<parameter=(\w+)>(.*?)</parameter>',body,re.S)
                if not param:return False,[]
                k,v=param.groups();v=v.strip();body=body[param.end():].strip()
                if k in props or re.search(r'</?(?:tool_call|function|parameter)[=>]',v):return False,[]
                props[k]=int(v) if schema['properties'][k]['type']=='integer' else v
            jsonschema.validate(props,schema);out.append({'name':name,'arguments':props})
        return True,out
    except (KeyError,AssertionError,ValueError,jsonschema.ValidationError):return False,[]

def score(text,reason):
    # Native Qwen permits conversational content before its first structured call.
    head,tag,body=text.partition('<tool_call>')
    if not tag or any(s in head for s in ('</tool_call>','<function=','<parameter=')):return False,False,[]
    valid,calls=validate(tag+body);ok=valid and reason not in ('length','limit')
    return ok,ok and not head.strip(),calls

def row(phase,p,n,first,end,start,prefill,gen,text,reason,pid,nout):
    ok,only,calls=score(text,reason);return dict(phase=phase,total_tokens=len(p['tokens']),prefill_tokens=n,cached_tokens=len(p['tokens'])-n,output_tokens=nout,ttft_ms=(first-start)*1000,e2e_ms=(end-start)*1000,prefill_tps=prefill,generation_tps=gen,peak_footprint_bytes=ram(pid),finish=reason,well_formed=ok,call_only=only,calls=calls,output=text)
