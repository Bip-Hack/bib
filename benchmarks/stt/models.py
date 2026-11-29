"""Download only needed files, with immutable revisions, size and sha256 checks."""
import concurrent.futures as cf, hashlib, http.client, json, re, ssl, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/stt'
MODELS = {
    'parakeet': ('mlx-community/parakeet-tdt-0.6b-v3', 'ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15', ['config.json', 'model.safetensors', 'tokenizer.model', 'tokenizer.vocab', 'vocab.txt']),
    'whisper': ('mlx-community/whisper-large-v3-turbo', 'a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb', ['config.json', 'weights.safetensors']),
    'nemotron': ('csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-160ms-int8-2026-04-25', '237e551abd7a411ef92d3595454d9f6ab5fe7d6c', ['encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt']),
    'nemo35': ('csukuangfj2/sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11', 'b3a4dbde84fba1a13cb4270e6730b525ac6a2db6', ['encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt']),
}


def _fetch_hf_json(repo: str, rev: str) -> dict:
    if not re.fullmatch(r'[A-Za-z0-9._-]+/[A-Za-z0-9._-]+', repo) or not re.fullmatch(r'[0-9a-f]{40}', rev):
        raise ValueError(f'Invalid Hugging Face repo/revision: {repo}@{rev}')
    conn = http.client.HTTPSConnection('huggingface.co', 443, timeout=30, context=ssl.create_default_context())
    try:
        conn.request('GET', f'/api/models/{repo}/revision/{rev}?blobs=true')
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            raise RuntimeError(f'Hugging Face API returned HTTP {resp.status}')
        return json.loads(body.decode('utf-8'))
    finally:
        conn.close()


def get(k):
    repo, rev, files = MODELS[k]
    dst = DATA / 'models' / k
    dst.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    meta = _fetch_hf_json(repo, rev)
    if meta.get('sha') != rev:
        raise RuntimeError(f"Revision SHA mismatch: {meta.get('sha')} != {rev}")
    for name in files:
        if '/' in name or '..' in name:
            raise ValueError(f'Unsafe model filename: {name!r}')
        item = next(x for x in meta['siblings'] if x['rfilename'] == name)
        p = dst / name
        if not p.exists():
            part = p.with_suffix(p.suffix + '.partial')
            subprocess.run(
                [
                    'curl', '-fsSL', '--retry', '2',
                    '--max-time', str(max(1, int(520 - (time.monotonic() - start)))),
                    '-C', '-', '-o', str(part),
                    f'https://huggingface.co/{repo}/resolve/{rev}/{name}',
                ],
                check=True,
                timeout=max(1, 540 - (time.monotonic() - start)),
            )
            if part.stat().st_size != item['size']:
                raise RuntimeError(f"Partial size mismatch for {part}: {part.stat().st_size} != {item['size']}")
            part.rename(p)
        if p.stat().st_size != item['size']:
            raise RuntimeError(f"Size mismatch for {p}: {p.stat().st_size} != {item['size']}")
        expected = item.get('lfs', {}).get('sha256')
        if expected:
            expected_sha = str(expected).removeprefix('sha256:')
            with p.open('rb') as f:
                if hashlib.file_digest(f, 'sha256').hexdigest() != expected_sha:
                    raise RuntimeError(f'SHA-256 mismatch for {p}')
        print(k, name, p.stat().st_size, 'OK', flush=True)


if __name__ == '__main__':
    with cf.ThreadPoolExecutor(4) as pool:
        list(pool.map(get, sys.argv[1:] or MODELS))
