"""Independent artifact audit. Does not start inference or change the raw measurements."""
import datetime, hashlib, json, subprocess
from collections import Counter
from common import D, MODELS, PROMPTS, ROOT

sources = json.loads((D / 'sources.json').read_text())
digest = {}
for key, files in sources.items():
    for item in files:
        f = MODELS / key / item['name']
        if f.stat().st_size != item['bytes']:
            raise RuntimeError(f"Size mismatch for {f}: {f.stat().st_size} != {item['bytes']}")
        if item['sha256_lfs']:
            expected_sha = str(item['sha256_lfs']).removeprefix('sha256:')
            with f.open('rb') as fp:
                sha = hashlib.file_digest(fp, 'sha256').hexdigest()
            if sha != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch for {f}: {sha} != {expected_sha}")
            digest[f'{key}/{f.name}'] = sha

rows = list(map(json.loads, (D / 'raw.jsonl').read_text().splitlines()))
counts = Counter((r['model'], r['request'], r['phase']) for r in rows)
expected = {(k, r, p) for k in ['gg2', 'gg4', 'mx2', 'mx4'] for r in 'AB' for p in ['cold', 'warm']}
if counts != Counter({g: 10 for g in expected}):
    raise RuntimeError(f'Unexpected cell counts: {counts}')
if len({(r['model'], r['request'], r['phase'], r['trial']) for r in rows}) != 160:
    raise RuntimeError('Expected 160 unique timed trials')
if not all(r['cached_tokens'] == (0 if r['phase'] == 'cold' else PROMPTS[r['request']]['prefix_n']) for r in rows):
    raise RuntimeError('Cached token count mismatch')

allocated = 0
for f in [MODELS, D, *ROOT.glob('data/bench-*')]:
    allocated += int(subprocess.check_output(['du', '-sk', str(f)]).split()[0]) * 1024
if allocated >= 10_000_000_000:
    raise RuntimeError(f'Allocated benchmark bytes exceeded 10 GB: {allocated}')
if list(MODELS.rglob('*.part')):
    raise RuntimeError('Partial download files remain in MODELS')

pids = [
    int(x.split()[0])
    for x in subprocess.check_output(['ps', '-axo', 'pid=,command='], text=True).splitlines()
    if '/opt/homebrew/bin/llama-server -m ' + str(MODELS) + '/' in x
]
if pids:
    raise RuntimeError(f'Running benchmark server PIDs remain: {pids}')

raw_sha = hashlib.sha256((D / 'raw.jsonl').read_bytes()).hexdigest()
if (D / 'verification.json').is_file():
    prev = json.loads((D / 'verification.json').read_text())
    prev_raw = str(prev.get('raw_sha256', '')).removeprefix('sha256:')
    if prev_raw and prev_raw != raw_sha:
        raise RuntimeError(f'raw.jsonl digest changed from verification.json: {raw_sha} != {prev_raw}')
    for k_sha, v_sha in (prev.get('sha256') or {}).items():
        if k_sha in digest and digest[k_sha] != str(v_sha).removeprefix('sha256:'):
            raise RuntimeError(f'Model digest mismatch for {k_sha}')

record = dict(
    utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    host=subprocess.check_output(['sysctl', '-n', 'machdep.cpu.brand_string'], text=True).strip(),
    os=subprocess.check_output(['sw_vers', '-productVersion'], text=True).strip(),
    memory_bytes=int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'])),
    unique_timed_responses=len(rows),
    per_cell={','.join(g): counts[g] for g in sorted(counts)},
    valid=sum(x['well_formed'] for x in rows),
    allocated_benchmark_bytes=allocated,
    running_benchmark_server_pids=pids,
    sha256=digest,
    raw_sha256=raw_sha,
)
(D / 'verification.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps({k: v for k, v in record.items() if k not in ['sha256', 'per_cell']}, indent=2))
