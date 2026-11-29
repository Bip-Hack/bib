"""Verify an actual HTTP generation and reap just the process we launched."""
import http.client, json, os, selectors, socket, subprocess, time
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
            if not sel.select(max(0, deadline - time.monotonic())):
                raise TimeoutError(log[-2000:])
            chunk = os.read(p.stdout.fileno(), 8192)
            if not chunk:
                raise RuntimeError(log[-2000:])
            log += chunk
    body = {'messages': [{'role': 'user', 'content': 'Reply with one word: ready.'}], 'max_tokens': 8, 'temperature': 0}
    conn = http.client.HTTPConnection('127.0.0.1', 8080, timeout=45)
    try:
        conn.request('POST', '/v1/chat/completions', body=json.dumps(body).encode('utf-8'), headers={'Content-Type': 'application/json'})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode('utf-8'))
        choice = data['choices'][0]
        if not (resp.status == 200 and choice['message']['content'].strip() and data['usage']['completion_tokens'] > 0):
            raise RuntimeError(f'Unexpected smoke completion response: status={resp.status}')
        result = {
            'url': url + '/v1/chat/completions',
            'http': resp.status,
            'response': choice['message']['content'],
            'tokens': data['usage']['completion_tokens'],
            'pid': p.pid,
        }
    finally:
        conn.close()
finally:
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
if p.poll() is None:
    raise RuntimeError('Server process did not terminate')
with socket.socket() as sock:
    if sock.connect_ex(('127.0.0.1', 8080)) == 0:
        raise RuntimeError('Port 8080 is still listening after server shutdown')
result['server_stopped'] = True
print(json.dumps(result, indent=2))
