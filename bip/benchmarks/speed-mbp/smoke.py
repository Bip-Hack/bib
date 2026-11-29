"""Verify an actual HTTP generation and reap just the process we launched."""
import json, os, selectors, socket, subprocess, time, urllib.request
from pathlib import Path

root = Path.cwd()
url = 'http://127.0.0.1:8080'
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 8080))  # Never test somebody else's listener.
p = subprocess.Popen([root / 'bin/serve-2b'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
try:
    deadline = time.monotonic() + 90
    log = b''
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        while b'Starting httpd at 127.0.0.1 on port 8080' not in log:
            if not sel.select(max(0, deadline-time.monotonic())): raise TimeoutError(log[-2000:])
            chunk = os.read(p.stdout.fileno(), 8192)
            if not chunk: raise RuntimeError(log[-2000:])
            log += chunk
    body = {'messages':[{'role':'user','content':'Reply with one word: ready.'}], 'max_tokens':8, 'temperature':0}
    req = urllib.request.Request(url+'/v1/chat/completions', data=json.dumps(body).encode(), headers={'Content-Type':'application/json'})  # nosemgrep: python.lang.security.audit.insecure-transport.urllib.insecure-request-object.insecure-request-object - loopback llama-server URL
    with urllib.request.urlopen(req, timeout=45) as resp:  # nosec B310 nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected - fixed https or loopback URL
        data = json.load(resp); choice=data['choices'][0]
        assert resp.status == 200 and choice['message']['content'].strip() and data['usage']['completion_tokens'] > 0
        result = {'url':url+'/v1/chat/completions','http':resp.status,'response':choice['message']['content'],'tokens':data['usage']['completion_tokens'],'pid':p.pid}
finally:
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
assert p.poll() is not None
with socket.socket() as sock: assert sock.connect_ex(('127.0.0.1',8080)) != 0
result['server_stopped'] = True
print(json.dumps(result, indent=2))
