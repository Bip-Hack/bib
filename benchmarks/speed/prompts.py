"""Freeze identical Qwen Jinja token IDs for both runtimes; no user tokens in prefix."""
import json
from pathlib import Path
from transformers import AutoTokenizer
D=Path(__file__).resolve().parent
model=D.parents[1]/'data/speed-models/mx2'
t=AutoTokenizer.from_pretrained(model,local_files_only=True)
system='You control the Mac through the listed tools. Return only the tool calls for the requested actions, in order. For screen actions use the references visible on the current screen.'
tools=json.loads((D/'tools.json').read_text()); screen=(D/'screen.txt').read_text().strip()
requests={'A':'set volume to 30 and open Spotify','B':'click the second video\n\nCurrent screen:\n'+screen}
result={}
for k,user in requests.items():
    msgs=[dict(role='system',content=system),dict(role='user',content=user)]
    text=t.apply_chat_template(msgs,tools=tools,add_generation_prompt=True,enable_thinking=False,tokenize=False)
    prefix=text.split('<|im_start|>user\n')[0]; ids=t.encode(text,add_special_tokens=False); p=t.encode(prefix,add_special_tokens=False)
    if not (ids[:len(p)]==p and text.endswith('<think>\n\n</think>\n\n')):raise RuntimeError('Prompt prefix/suffix invariant failed')
    result[k]=dict(tokens=ids,prefix_n=len(p),text=text)
    print(k,'total',len(ids),'system+tools',len(p),'uncached suffix',len(ids)-len(p),'screen',len(t.encode(screen)))
if not (result['A']['prefix_n']==result['B']['prefix_n'] and 1500<=len(p)<=2000 and 1100<=len(t.encode(screen))<=1300):
    raise RuntimeError('Prompt token budget invariant failed')
(D/'prompts.json').write_text(json.dumps(result,indent=1)+'\n')
