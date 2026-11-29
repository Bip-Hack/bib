"""One fresh local server. Use /completion to see the actual first token, not a buffered tool-call delta."""
import contextlib, http.client, shlex, signal, socket, subprocess, sys, threading
from common import *

key, req = sys.argv[1:]
p = PROMPTS[req]
N = p['prefix_n']
model = next((MODELS / key).glob('*.gguf'))
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = int(s.getsockname()[1])
cmd = [
    '/opt/homebrew/bin/llama-server', '-m', str(model), '--host', '127.0.0.1', '--port', str(port),
    '--jinja', '--chat-template-kwargs', '{"enable_thinking":false}', '--reasoning', 'off',
    '-ngl', 'all', '-np', '1', '-c', '4096', '-b', '512', '-ub', '512',
    '--cache-reuse', '256', '--no-warmup', '--no-cache-idle-slots', '--cache-ram', '0',
]
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
ready = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
logs = D / 'logs'
logs.mkdir(exist_ok=True)


def reader():
    with (logs / f'{key}-{req}.log').open('w') as f:
        print(shlex.join(cmd), file=f, flush=True)
        for line in proc.stdout:
            f.write(line)
            f.flush()
            if 'listening on http://' in line:
                ready.set()
    ready.set()


th = threading.Thread(target=reader, daemon=True)
th.start()


@contextlib.contextmanager
def post(path, data):
    if not isinstance(path, str) or not path.startswith('/') or '\r' in path or '\n' in path:
        raise ValueError(f'Invalid loopback path: {path!r}')
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=90)
    try:
        conn.request('POST', path, body=json.dumps(data).encode('utf-8'), headers={'Content-Type': 'application/json'})
        resp = conn.getresponse()
        if resp.status != 200:
            raise RuntimeError(f'Loopback HTTP {resp.status} on {path}')
        yield resp
    finally:
        conn.close()


def run(phase):
    prime = phase == 'prime'
    ids = p['tokens'][:N] if prime else p['tokens']
    data = dict(
        prompt=ids, n_predict=1 if prime else LIMIT, temperature=0, seed=1,
        cache_prompt=not prime, id_slot=0, stream=not prime, return_tokens=True,
    )
    start = time.perf_counter()
    text = ''
    first = None
    x = {}
    with post('/completion', data) as r:
        if prime:
            return json.load(r)
        while True:
            line = r.readline()
            if not line:
                break
            if not line.startswith(b'data:'):
                continue
            x = json.loads(line[5:])
            text += x.get('content', '')
            if not x.get('stop') and first is None:
                first = time.perf_counter()
            if x.get('stop'):
                break
    end = time.perf_counter()
    t = x['timings']
    if not (x.get('stop') and first is not None):
        raise RuntimeError('Stream ended without stop or first token timestamp')
    rec = row(
        phase, p, t['prompt_n'], first, end, start, t['prompt_per_second'],
        t['predicted_per_second'], text, x.get('stop_type', ''), proc.pid, t['predicted_n'],
    )
    rec.update(timings=t, server_pid=proc.pid)
    return rec


try:
    if not ready.wait(45) or proc.poll() is not None:
        raise RuntimeError(f'startup failed; see logs/{key}-{req}.log')
    with post('/tokenize', dict(content=p['text'], add_special=False, parse_special=True)) as r:
        if json.load(r)['tokens'] != p['tokens']:
            raise RuntimeError('Server tokenization mismatch')
    cold = run('cold')
    run('prime')
    warm = run('warm')
    print(json.dumps([cold, warm]))
finally:
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    th.join(2)
