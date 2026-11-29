"""One engine and condition per subprocess, resident model, one unscored warm-up."""
import ctypes as C,json,os,random,resource,sys,time
from pathlib import Path
from corpus import D,H,read,digest,np
from models import DATA
B=Path(__file__).resolve().parent; clock=time.perf_counter

def memory():
 # Darwin sys/resource.h rusage_info_v4: 16-byte uuid then uint64 fields 0..34.
 info=(C.c_uint64*37)(); f=C.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage
 if f(os.getpid(),4,C.byref(info))!=0:raise RuntimeError('proc_pid_rusage failed')
 return dict(peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,peak_footprint_bytes=info[2+28])

def runner(k):
 p=DATA/'models'/k
 if k=='parakeet':
  import mlx.core as mx
  from parakeet_mlx import from_pretrained
  from parakeet_mlx.audio import get_logmel
  m=from_pretrained(str(p)); mx.eval(m.parameters())
  def batch(x):return m.generate(get_logmel(mx.array(x),m.preprocessor_config))[0].text
 elif k=='whisper':
  import mlx_whisper
  def batch(x):return mlx_whisper.transcribe(x,path_or_hf_repo=str(p),language='en',temperature=0.,condition_on_previous_text=False,verbose=None)['text']
 elif k in ('nemotron','nemo35'):
  import sherpa_onnx as so
  m=so.OnlineRecognizer.from_transducer(tokens=str(p/'tokens.txt'),**{i:str(p/(i+'.int8.onnx')) for i in ('encoder','decoder','joiner')},enable_endpoint_detection=True,num_threads=4)
  def make():
   s=m.create_stream(); s.set_option('language','en'); s.accept_waveform(H,np.zeros(5120,dtype=np.float32)); drain(s); return s
  def drain(s):
   while m.is_ready(s):m.decode_stream(s)
  def feed(s,chunk):
   s.accept_waveform(H,chunk); drain(s); return m.is_endpoint(s)
  def finish(s):
   # Decoder right-context flush, as in sherpa's online-decode-files example.
   # Zeros are available immediately at key-up; charge all their compute to latency.
   s.accept_waveform(H,np.zeros(int(.66*H),dtype=np.float32)); s.input_finished(); drain(s); return m.get_result(s)
 elif k=='moonshine':
  from moonshine_voice.transcriber import Transcriber
  from moonshine_voice.moonshine_api import ModelArch
  m=Transcriber(str(DATA/(DATA/'moon-location.txt').read_text()),ModelArch.SMALL_STREAMING)
  def make():
   s=m.create_stream(); s.start(); return s
  def feed(s,chunk):s.add_audio(chunk.tolist(),H); return None
  def finish(s):
   r=s.stop()
   if r is None:raise RuntimeError('Moonshine stream stop returned None')
   return ' '.join(line.text for line in r.lines)
 else:raise ValueError(k)
 def run(x,paced):
  duration=len(x)/H; endpoint=False if k in ('nemotron','nemo35') else None
  if k in ('parakeet','whisper'):
   release=clock(); text=batch(x).strip(); end=clock(); active=end-release; submitted=release
  else:
   start=clock(); s=make(); active=clock()-start; release=start+duration if paced else None
   for i in range(0,len(x),2560):
    chunk=x[i:i+2560]; due=start+(i+len(chunk))/H
    if paced and (delay:=due-clock())>0:time.sleep(delay)
    submitted=clock(); signal=feed(s,chunk); endpoint=(endpoint or signal) if endpoint is not None else None; active+=clock()-submitted
   pre=clock(); text=finish(s).strip(); end=clock(); active+=end-pre
   if k=='moonshine':s.close()
   if release is None:release=submitted
  return dict(text=text,latency_ms=(end-release)*1000,from_submission_ms=(end-submitted)*1000,active_s=active,rtf=active/duration,endpoint_on_real_audio=endpoint)
 return run

def main():
 if os.environ.get('HF_HUB_OFFLINE')!='1':raise RuntimeError('HF_HUB_OFFLINE must be 1')
 k,condition=sys.argv[1:3]; smoke='--smoke' in sys.argv; m=runner(k); manifest=json.loads((D/'manifest.json').read_text()); print('warmup',k,m(read(D/'01-clean.wav'),False),flush=True)
 if smoke:return
 order=manifest.copy(); random.Random(781).shuffle(order); p=B/f'{k}-{condition}.jsonl'; tmp=p.with_suffix('.tmp'); size=sum(f.stat().st_size for f in (DATA/'models'/k).rglob('*') if f.is_file());
 with tmp.open('w') as out:
  for j,r in enumerate(order):
   path=D/f'{r["id"]}-{condition}.wav'; sha=digest(path)
   if sha!=str(r['sha256'][condition]).removeprefix('sha256:'):raise RuntimeError(f'Audio SHA mismatch for {path}')
   x=read(path); z=m(x,True); z.update(memory())
   if z['peak_footprint_bytes']<=0:raise RuntimeError('Invalid peak_footprint_bytes')
   z.update(engine=k,condition=condition,id=r['id'],voice=r['voice'],reference=r['reference'],entities=r['entities'],duration_s=len(x)/H,sha256=sha,model_bytes=size,offline=True); print(json.dumps(z,ensure_ascii=False),file=out,flush=True)
 tmp.replace(p); print('finished',k,condition,len(order),flush=True)
if __name__=='__main__':main()
