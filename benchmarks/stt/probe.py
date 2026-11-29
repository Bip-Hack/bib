"""Separate endpoint probe, not part of scored/timed corpus. No network/mic."""
import os,json
from pathlib import Path
import sherpa_onnx as so
from corpus import D,H,read,np
from models import DATA
if os.environ.get('HF_HUB_OFFLINE')!='1':
 raise RuntimeError('HF_HUB_OFFLINE must be 1')
for k in ('nemotron','nemo35'):
 p=DATA/'models'/k;m=so.OnlineRecognizer.from_transducer(tokens=str(p/'tokens.txt'),**{i:str(p/(i+'.int8.onnx')) for i in ('encoder','decoder','joiner')},enable_endpoint_detection=True,num_threads=4);s=m.create_stream();s.set_option('language','en')
 def feed(x):
  s.accept_waveform(H,x)
  while m.is_ready(s):m.decode_stream(s)
 feed(np.zeros(5120,np.float32));x=read(D/'01-clean.wav');
 for i in range(0,len(x),2560):feed(x[i:i+2560])
 endpoint=0 if m.is_endpoint(s) else None
 for j in range(1,33):
  if endpoint is not None:break
  feed(np.zeros(2560,np.float32))
  if m.is_endpoint(s):endpoint=j*160
 print(json.dumps(dict(model=k,id='01',extra_silence_ms_at_endpoint=endpoint,decoder_text=m.get_result(s))),flush=True);del s,m
