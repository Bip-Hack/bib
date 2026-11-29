"""Synthesize locally, deterministic offsets. No device input or output."""
import hashlib,json,subprocess,wave
import numpy as np
from models import DATA
D=DATA/'audio'; H=16000; V=['Samantha','Daniel','Karen','Moira','Rishi','Tessa']
# Slots are literal app/person names, fixed before inference. No prompts or hints.
CMDS=[('open Spotify and set volume to thirty','Spotify'),('mute Slack for an hour','Slack'),('open my last Figma file','Figma'),("reply to Anna saying I\'m ten minutes late",'Anna'),('click the second video',''),('search YouTube for lofi beats','YouTube'),('create a reminder to call Maksym tomorrow at nine','Maksym'),('switch to dark mode',''),('find the invoice PDF from last week',''),('open Notion','Notion'),('close all Telegram windows','Telegram'),('send Priya the meeting notes','Priya'),('launch Firefox in a private window','Firefox'),('call Siobhan on FaceTime','Siobhan|FaceTime'),('open the shared folder in Dropbox','Dropbox'),('ask Alex to join the meeting','Alex'),('pause the song in Apple Music','Apple Music'),('turn down the screen brightness',''),('show messages from Andrii in Slack','Andrii|Slack'),('search Safari for train times','Safari'),('start a timer for five minutes',''),('open the calendar for tomorrow',''),('send Marta the link in Signal','Marta|Signal'),('bring Zoom to the front','Zoom'),('look up the address for Chloe','Chloe'),('find the notes from yesterday',''),('save this screenshot to Finder','Finder'),('open Visual Studio Code','Visual Studio Code'),('tell Dmytro the build is ready','Dmytro'),('schedule lunch with Sofia at twelve','Sofia')]
BG=[('Fred','The next talk starts after lunch. There are a few empty chairs at the table near the stairs.'),('Aman','People were looking for a quiet place to sit and have coffee before the evening session.'),('Kathy','We went outside to meet the others and then came back to see what everyone had made.'),('Flo (English (UK))','I think the blue signs are over by the entrance where the visitors are coming in.')]
def read(p):
 with wave.open(str(p),'rb') as w:
  _check((w.getframerate(),w.getnchannels(),w.getsampwidth())==(H,1,2),'unexpected wav format'); return np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768

def say(p,v,t,rate):
 subprocess.run(['say','-v',v,'-r',str(rate),'-o',str(p),'--file-format=WAVE','--data-format=LEI16@16000',t],check=True); return read(p)
def wav(p,x):
 with wave.open(str(p),'wb') as w:
  w.setparams((1,2,H,0,'NONE','not compressed')); w.writeframes(np.rint(x*32768).astype('<i2').tobytes())
def _check(ok,msg):
 if not ok: raise ValueError(msg)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def generate():
 D.mkdir(parents=True,exist_ok=True); rng=np.random.default_rng(28112026); tmp=D/'synthesis.wav'; bg=[say(tmp,v,t,168+3*i) for i,(v,t) in enumerate(BG)]; clips=[]
 for i,(text,ents) in enumerate(CMDS):
  voice=V[i%len(V)]; x=say(tmp,voice,text,[166,179,172,159,181][i%5]); active=np.where(abs(x)>0.005)[0]; x=x[max(0,active[0]-480):active[-1]+1]; x=np.pad(x,(0,max(1280,H-len(x)))); _check(H<=len(x)<=5*H,'clip length out of range')
  n=sum(np.roll(b,rng.integers(len(b)))[:len(x)]/np.sqrt(np.mean(b*b)) for b in bg); n=n*np.sqrt(np.mean(x*x)/(10*np.mean(n*n))); scale=.9/max(np.max(abs(x+n)),np.max(abs(x))); x=x*scale; n=n*scale; ident=f'{i+1:02}'; c=D/f'{ident}-clean.wav'; b=D/f'{ident}-noisy.wav'; wav(c,x); wav(b,x+n); clean=read(c); noisy=read(b); snr=float(10*np.log10(np.mean(clean**2)/np.mean((noisy-clean)**2))); _check(abs(snr-10)<.01,'snr not 10 dB')
  clips.append(dict(id=ident,reference=text,entities=ents.split('|') if ents else [],voice=voice,samples=len(x),snr_db=snr,sha256=dict(clean=digest(c),noisy=digest(b))))
 tmp.unlink(); (D/'manifest.json').write_text(json.dumps(clips,indent=2)+'\n'); print(f'{len(clips)} pairs; {len(V)} voices, {sum(r["samples"] for r in clips)/H:.2f}s per condition; 10 dB checked from written WAVs')
if __name__=='__main__':generate()
