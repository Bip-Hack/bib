"""Download only needed files, with immutable revisions, size and sha256 checks."""
import concurrent.futures as cf, hashlib, json, subprocess, sys, urllib.request, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; DATA=ROOT/'data/stt'
MODELS={
 'parakeet':('mlx-community/parakeet-tdt-0.6b-v3','ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15', ['config.json','model.safetensors','tokenizer.model','tokenizer.vocab','vocab.txt']),
 'whisper':('mlx-community/whisper-large-v3-turbo','a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb',['config.json','weights.safetensors']),
 'nemotron':('csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-160ms-int8-2026-04-25','237e551abd7a411ef92d3595454d9f6ab5fe7d6c',['encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx','tokens.txt']),
 'nemo35':('csukuangfj2/sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11','b3a4dbde84fba1a13cb4270e6730b525ac6a2db6',['encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx','tokens.txt'])}
def get(k):
 repo,rev,files=MODELS[k]; dst=DATA/'models'/k; dst.mkdir(parents=True,exist_ok=True); start=time.monotonic()
 meta=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true',timeout=30)); assert meta['sha']==rev  # nosec B310 nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected - fixed https or loopback URL
 for name in files:
  item=next(x for x in meta['siblings'] if x['rfilename']==name); p=dst/name
  if not p.exists():
   part=p.with_suffix(p.suffix+'.partial'); subprocess.run(['curl','-fsSL','--retry','2','--max-time',str(max(1,int(520-(time.monotonic()-start)))),'-C','-','-o',str(part),f'https://huggingface.co/{repo}/resolve/{rev}/{name}'],check=True,timeout=max(1,540-(time.monotonic()-start))); assert part.stat().st_size==item['size']; part.rename(p)
  assert p.stat().st_size==item['size']; expected=item.get('lfs',{}).get('sha256');
  if expected:
   with p.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==expected
  print(k,name,p.stat().st_size,'OK',flush=True)
if __name__=='__main__':
 with cf.ThreadPoolExecutor(4) as pool:list(pool.map(get,sys.argv[1:] or MODELS))
