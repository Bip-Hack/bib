#!/usr/bin/env python3
"""Pre-record Bip's full warm static quote pack as 48 kHz studio WAVs via Gradium Cloud.

Generates Tier-1 (<1 ms, offline studio quality) WAV files and `manifest.json` under
`assets/voice_pack/<voice_id>/` using the locked universal signature voice
(`CUBXfiuKCI89YAL4` — `Playful Best Friend`). Optionally also downloads the matching
offline Phonon `.safetensors` voice embedding into `models/voices/<voice_id>.safetensors`.

Usage:
  kc env GRADIUM_API_KEY=bbh-gradium-api-key -- \\
    uv run --no-project --python 3.12 --with gradium==0.6.5 --with numpy --with rapidfuzz \\
    python scripts/prerecord_voice_pack.py

Security:
  - Reads `GRADIUM_API_KEY` from the environment only; never prints, logs, or writes it.
  - Only `manifest.json` is committed; `*.wav` and `*.safetensors` remain gitignored.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import http.client
import math
import os
import pathlib
import ssl
import struct
import sys
import tempfile
import time
import urllib.parse
import wave
from collections.abc import Sequence
from typing import Any

BIP_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(BIP_ROOT) not in sys.path:
    sys.path.insert(0, str(BIP_ROOT))

from core.voice import (  # noqa: E402
    DEFAULT_GRADIUM_VOICE_ID,
    DEFAULT_GRADIUM_VOICE_NAME,
    DEFAULT_PTTS_VOICES_DIR,
    DEFAULT_VOICE_PACK_DIR,
    DEFAULT_VOICE_PERSONA,
    GRADIUM_VOICE_EMBEDDING_URL_TEMPLATE,
    get_static_voice_pack_quotes,
    voice_text_sha256,
)

EXPECTED_SAMPLE_RATE = 48_000
EXPECTED_CHANNELS = 1
EXPECTED_SAMPWIDTH = 2
MIN_VALID_RMS = 0.002
MIN_VALID_DURATION_SEC = 0.15


def _default_allowed_roots() -> tuple[pathlib.Path, ...]:
    """Explicit allowlisted filesystem roots for prerecorded voice pack and model files."""
    return (
        BIP_ROOT,
        DEFAULT_VOICE_PACK_DIR,
        BIP_ROOT / "models",
        DEFAULT_PTTS_VOICES_DIR,
        pathlib.Path.cwd(),
        pathlib.Path(tempfile.gettempdir()),
        pathlib.Path.home() / "Library" / "Caches" / "Bip",
        pathlib.Path.home() / "Projects",
    )


def _validate_safe_filename(name: str, *, label: str = "filename") -> str:
    """Validate that `name` is a plain single basename with no separators, null bytes, or `..`."""
    if not isinstance(name, str):
        raise ValueError(f"Invalid {label}: expected str")
    clean = name.strip()
    if not clean or "\x00" in clean:
        raise ValueError(f"Invalid {label}: empty or contains null byte")
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"Invalid {label}: path traversal or separator not allowed")
    if os.path.basename(clean) != clean or pathlib.Path(clean).name != clean or clean in {".", ".."}:
        raise ValueError(f"Invalid {label}: must be a plain filename")
    return clean


def _resolve_contained_path(
    path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path],
) -> pathlib.Path:
    """Validate and canonicalize `path`, rejecting null bytes, `..` traversal, and root escapes."""
    raw_str = os.fspath(path)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError("Path must be a non-empty string or Path")
    if "\x00" in raw_str:
        raise ValueError("Null byte not allowed in path")
    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') not allowed: {raw_str}")
    resolved = raw_path.expanduser().resolve()
    resolved_str = os.path.realpath(str(resolved))
    for root in allowed_roots:
        try:
            root_resolved = root.expanduser().resolve()
            root_str = os.path.realpath(str(root_resolved))
            if resolved.is_relative_to(root_resolved) and os.path.commonpath([root_str, resolved_str]) == root_str:
                return resolved
        except (OSError, ValueError):
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")


def _inspect_wav(
    path: pathlib.Path,
    *,
    allowed_root: pathlib.Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Validate an existing RIFF WAV file for 48 kHz mono 16-bit PCM & non-zero RMS."""
    roots = (allowed_root,) if allowed_root is not None else _default_allowed_roots()
    try:
        safe_path = _resolve_contained_path(path, roots)
    except ValueError as exc:
        return False, {"reason": f"unsafe_path:{exc}"}

    safe_str = os.path.realpath(str(safe_path))
    if not any(
        safe_path.is_relative_to(r.expanduser().resolve())
        and os.path.commonpath([os.path.realpath(str(r.expanduser())), safe_str])
        == os.path.realpath(str(r.expanduser()))
        for r in roots
    ):
        return False, {"reason": "unsafe_path:outside_allowed_roots"}

    if not safe_path.is_file():
        return False, {"reason": "missing"}
    try:
        with wave.open(safe_str, "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            raw = wf.readframes(nframes)
    except Exception as exc:
        return False, {"reason": f"corrupt:{exc}"}

    if nchannels != EXPECTED_CHANNELS or sampwidth != EXPECTED_SAMPWIDTH or framerate != EXPECTED_SAMPLE_RATE:
        return False, {
            "reason": f"format_mismatch:{framerate}Hz/{nchannels}ch/{sampwidth * 8}bit",
        }
    dur_sec = nframes / float(framerate) if framerate > 0 else 0.0
    if dur_sec < MIN_VALID_DURATION_SEC or len(raw) < 2:
        return False, {"reason": f"too_short:{dur_sec:.3f}s"}

    count = len(raw) // 2
    try:
        import numpy as np  # type: ignore[import-not-found]

        arr = np.frombuffer(raw[: count * 2], dtype="<i2").astype(np.float32) * (1.0 / 32768.0)
        rms = float(np.sqrt(np.mean(np.square(arr)))) if arr.size else 0.0
    except Exception:
        vals = struct.unpack(f"<{count}h", raw[: count * 2])
        rms = math.sqrt(sum((v / 32768.0) ** 2 for v in vals) / max(1, count))

    if rms < MIN_VALID_RMS:
        return False, {"reason": f"silent_rms:{rms:.6f}"}

    return True, {
        "sample_rate": framerate,
        "channels": nchannels,
        "sampwidth": sampwidth,
        "duration_sec": round(dur_sec, 3),
        "size_bytes": safe_path.stat().st_size,
        "rms": round(rms, 4),
    }


def _write_wav_atomic(
    path: pathlib.Path,
    pcm_bytes: bytes,
    *,
    sample_rate: int = EXPECTED_SAMPLE_RATE,
    allowed_root: pathlib.Path | None = None,
) -> None:
    """Write 16-bit mono RIFF WAV atomically via temp file + rename."""
    roots = (allowed_root,) if allowed_root is not None else _default_allowed_roots()
    safe_path = _resolve_contained_path(path, roots)
    parent_dir = safe_path.parent.resolve()
    parent_str = os.path.realpath(str(parent_dir))
    parent_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".bip_wav_", suffix=".tmp", dir=parent_str)
    os.close(fd)
    tmp_path = _resolve_contained_path(tmp_name, (parent_dir,))
    tmp_str = os.path.realpath(str(tmp_path))
    if not tmp_path.is_relative_to(parent_dir) or os.path.commonpath([parent_str, tmp_str]) != parent_str:
        raise ValueError(f"Temp WAV path outside target directory: {tmp_path}")
    try:
        with wave.open(tmp_str, "wb") as wf:
            wf.setnchannels(EXPECTED_CHANNELS)
            wf.setsampwidth(EXPECTED_SAMPWIDTH)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        os.replace(tmp_str, os.path.realpath(str(safe_path)))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def download_ptts_voice_embedding(
    voice_id: str,
    voices_dir: pathlib.Path,
    api_key: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Download custom Gradium Studio `.safetensors` embedding for offline Phonon (`ptts`)."""
    safe_voice_id = _validate_safe_filename(voice_id, label="voice_id")
    safe_voices_dir = _resolve_contained_path(voices_dir, _default_allowed_roots())
    out_path = _resolve_contained_path(safe_voices_dir / f"{safe_voice_id}.safetensors", (safe_voices_dir,))
    if out_path.is_file() and out_path.stat().st_size > 1024 and not force:
        return {
            "path": str(out_path),
            "size_bytes": out_path.stat().st_size,
            "status": "cached",
        }

    url = GRADIUM_VOICE_EMBEDDING_URL_TEMPLATE.format(voice_id=urllib.parse.quote(safe_voice_id, safe=""))
    full_url = f"{url}?as_safetensors=1"
    parsed = urllib.parse.urlparse(full_url)
    if parsed.scheme != "https" or parsed.netloc != "api.gradium.ai" or not parsed.path.startswith("/"):
        raise ValueError(f"Refusing non-Gradium HTTPS URL: {full_url}")

    req_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    conn = http.client.HTTPSConnection("api.gradium.ai", 443, timeout=60, context=ssl.create_default_context())
    try:
        conn.request("GET", req_path, headers={"x-api-key": api_key})
        resp = conn.getresponse()
        data = resp.read()
        if resp.status < 200 or resp.status >= 300:
            raise RuntimeError(f"Gradium voice download failed with HTTP {resp.status}")
    finally:
        conn.close()

    if len(data) < 64:
        raise RuntimeError(f"Downloaded safetensors payload unexpectedly small ({len(data)} B)")
    hdr_len = struct.unpack("<Q", data[:8])[0]
    hdr = json.loads(data[8 : 8 + hdr_len].decode("utf-8"))
    if "speaker_wavs" not in hdr:
        raise RuntimeError(f"Safetensors payload missing 'speaker_wavs' tensor: {list(hdr.keys())}")

    voices_dir_str = os.path.realpath(str(safe_voices_dir))
    safe_voices_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".bip_emb_", suffix=".tmp", dir=voices_dir_str)
    os.close(fd)
    tmp_path = _resolve_contained_path(tmp_name, (safe_voices_dir,))
    safe_tmp = pathlib.Path(os.path.realpath(str(tmp_path)))
    if not safe_tmp.is_relative_to(safe_voices_dir) or os.path.commonpath([voices_dir_str, str(safe_tmp)]) != voices_dir_str:
        raise ValueError(f"Temp embedding path outside voices dir: {safe_tmp}")
    try:
        safe_tmp.write_bytes(data)
        os.replace(str(safe_tmp), os.path.realpath(str(out_path)))
    finally:
        if safe_tmp.exists():
            safe_tmp.unlink(missing_ok=True)

    return {
        "path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "shape": hdr["speaker_wavs"].get("shape"),
        "status": "downloaded",
    }


async def _record_one_quote(
    client: Any,
    setup: Any,
    *,
    quote_id: str,
    text: str,
    sha: str,
    voice_dir: pathlib.Path,
    sem: asyncio.Semaphore,
    force: bool,
    max_retries: int = 5,
) -> dict[str, Any]:
    safe_voice_dir = _resolve_contained_path(voice_dir, _default_allowed_roots())
    filename = _validate_safe_filename(f"{sha[:16]}.wav", label="wav_filename")
    wav_path = _resolve_contained_path(safe_voice_dir / filename, (safe_voice_dir,))

    if not force:
        ok, meta = _inspect_wav(wav_path, allowed_root=safe_voice_dir)
        if ok:
            return {
                "sha": sha,
                "status": "cached",
                "entry": {
                    "quote_id": quote_id,
                    "text": text,
                    "file": filename,
                    "sample_rate": meta["sample_rate"],
                    "duration_sec": meta["duration_sec"],
                    "size_bytes": meta["size_bytes"],
                    "rms": meta["rms"],
                },
            }

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            async with sem:
                t0 = time.perf_counter()
                stream = await asyncio.wait_for(client.tts_stream(setup, text), timeout=25.0)
                sr = int(getattr(stream, "sample_rate", EXPECTED_SAMPLE_RATE) or EXPECTED_SAMPLE_RATE)
                pcm = bytearray()
                async for chunk in stream.iter_bytes():
                    if chunk:
                        pcm.extend(chunk)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

            if len(pcm) < 2:
                raise RuntimeError("Empty PCM stream received from Gradium")
            _write_wav_atomic(wav_path, bytes(pcm), sample_rate=sr, allowed_root=safe_voice_dir)
            ok, meta = _inspect_wav(wav_path, allowed_root=safe_voice_dir)
            if not ok:
                raise RuntimeError(f"Recorded WAV failed validation: {meta}")

            return {
                "sha": sha,
                "status": "recorded",
                "elapsed_ms": elapsed_ms,
                "entry": {
                    "quote_id": quote_id,
                    "text": text,
                    "file": filename,
                    "sample_rate": meta["sample_rate"],
                    "duration_sec": meta["duration_sec"],
                    "size_bytes": meta["size_bytes"],
                    "rms": meta["rms"],
                },
            }
        except Exception as exc:
            last_err = exc
            if attempt < max_retries:
                backoff = 1.0 * attempt if "Concurrency limit" in str(exc) else 0.5 * (2 ** (attempt - 1))
                await asyncio.sleep(backoff)

    raise RuntimeError(f"Failed recording quote {quote_id!r} after {max_retries} attempts: {last_err}")


def _load_existing_manifest(
    manifest_path: pathlib.Path,
    voice_id: str,
    *,
    allowed_root: pathlib.Path | None = None,
) -> dict[str, dict[str, Any]]:
    roots = (allowed_root,) if allowed_root is not None else _default_allowed_roots()
    try:
        safe_manifest = _resolve_contained_path(manifest_path, roots)
    except ValueError:
        return {}
    safe_manifest = pathlib.Path(os.path.realpath(str(safe_manifest)))
    if not any(
        safe_manifest.is_relative_to(r.expanduser().resolve())
        and os.path.commonpath([os.path.realpath(str(r.expanduser())), str(safe_manifest)])
        == os.path.realpath(str(r.expanduser()))
        for r in roots
    ):
        return {}
    if not safe_manifest.is_file():
        return {}
    try:
        payload = json.loads(safe_manifest.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(payload, dict) or str(payload.get("voice_id", "")) != voice_id:
        return {}
    entries = payload.get("entries")
    if not isinstance(entries, dict):
        return {}
    return {str(k): dict(v) for k, v in entries.items() if isinstance(v, dict)}


async def run_prerecord(args: argparse.Namespace) -> dict[str, Any]:
    allowed_roots = _default_allowed_roots()
    voice_id = _validate_safe_filename(str(args.voice_id).strip(), label="voice_id")
    out_root = _resolve_contained_path(args.out_dir, allowed_roots)
    voice_dir = _resolve_contained_path(out_root / voice_id, (out_root,))
    manifest_path = _resolve_contained_path(voice_dir / "manifest.json", (voice_dir,))

    all_quotes = get_static_voice_pack_quotes()
    items = list(all_quotes.items())
    if args.limit is not None and args.limit > 0:
        items = items[: args.limit]

    if args.dry_run:
        return {
            "dry_run": True,
            "voice_id": voice_id,
            "out_dir": str(voice_dir),
            "selected_quotes": len(items),
            "total_library_quotes": len(all_quotes),
            "sample_quotes": [{"quote_id": qid, "text": txt, "sha256": voice_text_sha256(txt)} for qid, txt in items[:5]],
        }

    api_key = os.environ.get("GRADIUM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GRADIUM_API_KEY is not set. Run via: kc env GRADIUM_API_KEY=bbh-gradium-api-key -- python scripts/prerecord_voice_pack.py"
        )

    ptts_emb_info: dict[str, Any] | None = None
    if args.download_ptts_voice:
        safe_voices_dir = _resolve_contained_path(args.ptts_voices_dir, allowed_roots)
        ptts_emb_info = download_ptts_voice_embedding(
            voice_id,
            safe_voices_dir,
            api_key,
            force=bool(args.force),
        )

    import gradium  # type: ignore[import-not-found]

    client = gradium.GradiumClient(api_key=api_key)
    voice_name = DEFAULT_GRADIUM_VOICE_NAME if voice_id == DEFAULT_GRADIUM_VOICE_ID else voice_id
    try:
        meta = await client.voice_get(voice_id)
        if isinstance(meta, dict) and meta.get("name"):
            voice_name = str(meta["name"])
    except Exception:
        pass

    setup = gradium.TTSSetup(voice_id=voice_id, output_format="pcm")
    sem = asyncio.Semaphore(max(1, int(args.concurrency)))
    voice_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    tasks = [
        _record_one_quote(
            client,
            setup,
            quote_id=qid,
            text=txt,
            sha=voice_text_sha256(txt),
            voice_dir=voice_dir,
            sem=sem,
            force=bool(args.force),
        )
        for qid, txt in items
    ]
    results = await asyncio.gather(*tasks)
    wall_sec = round(time.perf_counter() - t0, 2)

    # Merge into manifest cleanly (keeping already-recorded valid WAVs if running with --limit)
    merged_entries: dict[str, dict[str, Any]] = {}
    if args.limit is not None and args.limit > 0:
        for old_sha, old_meta in _load_existing_manifest(manifest_path, voice_id, allowed_root=voice_dir).items():
            try:
                safe_old_name = _validate_safe_filename(str(old_meta.get("file", "")), label="manifest_file")
                old_file = _resolve_contained_path(voice_dir / safe_old_name, (voice_dir,))
            except ValueError:
                continue
            ok, _ = _inspect_wav(old_file, allowed_root=voice_dir)
            if ok:
                merged_entries[old_sha] = old_meta

    recorded_count = 0
    cached_count = 0
    for r in results:
        merged_entries[r["sha"]] = r["entry"]
        if r["status"] == "recorded":
            recorded_count += 1
        else:
            cached_count += 1

    # Stable ordering by quote_id for clean manifest diffs
    sorted_entries = dict(
        sorted(merged_entries.items(), key=lambda kv: (str(kv[1].get("quote_id", "")), kv[0]))
    )
    total_bytes = sum(int(e.get("size_bytes", 0)) for e in sorted_entries.values())
    total_duration_sec = round(sum(float(e.get("duration_sec", 0.0)) for e in sorted_entries.values()), 2)

    manifest = {
        "schema_version": 1,
        "voice_id": voice_id,
        "voice_name": voice_name,
        "persona": DEFAULT_VOICE_PERSONA,
        "sample_rate": EXPECTED_SAMPLE_RATE,
        "channels": EXPECTED_CHANNELS,
        "sampwidth": EXPECTED_SAMPWIDTH,
        "format": "wav_pcm16",
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "quote_count": len(sorted_entries),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024.0 * 1024.0), 2),
        "total_duration_sec": total_duration_sec,
        "entries": sorted_entries,
    }
    voice_dir_str = os.path.realpath(str(voice_dir))
    safe_manifest = pathlib.Path(os.path.realpath(str(manifest_path)))
    if not safe_manifest.is_relative_to(voice_dir) or os.path.commonpath([voice_dir_str, str(safe_manifest)]) != voice_dir_str:
        raise ValueError(f"Manifest path escapes voice dir: {safe_manifest}")
    safe_manifest.write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))

    summary: dict[str, Any] = {
        "ok": True,
        "voice_id": voice_id,
        "voice_name": voice_name,
        "manifest_path": str(manifest_path),
        "selected_quotes": len(items),
        "recorded_new": recorded_count,
        "reused_cached": cached_count,
        "manifest_quote_count": len(sorted_entries),
        "total_bytes": total_bytes,
        "total_mb": manifest["total_mb"],
        "total_duration_sec": total_duration_sec,
        "wall_sec": wall_sec,
    }
    if ptts_emb_info is not None:
        summary["ptts_voice_embedding"] = ptts_emb_info
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-record Bip 48 kHz Gradium studio WAV voice pack")
    parser.add_argument("--voice-id", default=DEFAULT_GRADIUM_VOICE_ID, help="Gradium voice_id (default: CUBXfiuKCI89YAL4)")
    parser.add_argument("--out-dir", default=str(DEFAULT_VOICE_PACK_DIR), help="Root voice_pack directory")
    parser.add_argument("--concurrency", type=int, default=6, help="Concurrent Gradium WS workers (default: 6)")
    parser.add_argument("--force", action="store_true", help="Re-record WAVs even if valid cached WAV exists")
    parser.add_argument("--limit", type=int, default=None, help="Record only first N quotes (smoke test)")
    parser.add_argument("--dry-run", action="store_true", help="Show quote plan without calling Gradium API")
    parser.add_argument(
        "--download-ptts-voice",
        action="store_true",
        help="Also download offline Phonon .safetensors voice embedding into --ptts-voices-dir",
    )
    parser.add_argument(
        "--ptts-voices-dir",
        default=str(DEFAULT_PTTS_VOICES_DIR),
        help="Directory for offline Phonon .safetensors voice embeddings",
    )
    args = parser.parse_args(argv)

    summary = asyncio.run(run_prerecord(args))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
