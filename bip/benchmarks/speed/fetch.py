"""Download pinned public, text-only weights directly into data; no Hub cache."""
import concurrent.futures, hashlib, json, os, subprocess, urllib.request
from pathlib import Path
OUT = Path(__file__).resolve().parent
DEST = OUT.parents[1] / 'data/speed-models'
REPOS = {'gg2':('unsloth/Qwen3.5-2B-GGUF','f6d5376be1edb4d416d56da11e5397a961aca8ae'), 'gg4':('unsloth/Qwen3.5-4B-GGUF','e87f176479d0855a907a41277aca2f8ee7a09523'), 'mx2':('bobkitchen/Qwen3.5-2B-Text-4bit','d72a43eff6c8c52e805e7b9a5c84e349baf78a5f'), 'mx4':('bobkitchen/Qwen3.5-4B-Text-4bit','bbad837ea6c860d8258fdee0cf31ed48165d64fd')}
def get(key):
    repo,rev=REPOS[key]; folder=DEST/key;folder.mkdir(parents=True,exist_ok=True)
    meta=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true')); inventory=[]  # nosec B310 nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected - fixed https or loopback URL
    for x in meta['siblings']:
        name=x['rfilename']; f=folder/name
        if not (name.endswith('Q4_K_M.gguf') if key.startswith('gg') else name.endswith(('.json','.jinja','.safetensors'))):continue
        url=f'https://huggingface.co/{repo}/resolve/{rev}/{name}'; tmp=f.with_suffix(f.suffix+'.part')
        if not f.exists():
            subprocess.run(['curl','-fsSL','--retry','3','-C','-','-o',str(tmp),url],check=True); assert tmp.stat().st_size==x['size'];tmp.replace(f)
        assert f.stat().st_size==x['size']; sha=x.get('lfs',{}).get('sha256');
        if sha:
            with f.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==sha
        inventory.append({'name':name,'bytes':x['size'],'sha256_lfs':sha,'url':url});print(key,name,x['size'],flush=True)
    return key,inventory
if __name__=='__main__':
    with concurrent.futures.ThreadPoolExecutor(4) as p:(OUT/'sources.json').write_text(json.dumps(dict(p.map(get,REPOS)),indent=2)+'\n')
