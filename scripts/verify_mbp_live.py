#!/usr/bin/env python3
"""Live macOS hardware verification for Bip on Apple Silicon (mbp).

Verifies:
  1. Offline Gradium Phonon TTS (`ptts`, Metal GPU, shared `voice_id`, HF_HUB_OFFLINE=1)
  2. Offline Whisper `large-v3-turbo` (`mlx-audio`, warm STT latency + exact transcript)
  3. Offline `sherpa-onnx` Wake Word (`WakeWordEngine` + Silero VAD, HEY_BIP / OK_BIP + negative)
  4. Optional Online Gradium Realtime WS (`gradium`, only when `GRADIUM_API_KEY` env var is set)
  5. Live signed `/Applications/Bip.app` TCC `--health`, AX `--snapshot`, and UDS `capture_window`

Security:
  - Never prints, logs, or writes any API keys or secrets.
  - Uses safe list-arg subprocess invocations only and cleans up all temporary files and sockets.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import platform
import re
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from collections.abc import Sequence
from typing import Any

BIP_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(BIP_ROOT) not in sys.path:
    sys.path.insert(0, str(BIP_ROOT))

DEFAULT_SHARED_VOICE_ID = "CUBXfiuKCI89YAL4"  # Custom Gradium Studio voice "Playful Best Friend" (3-tier universal)
DEFAULT_SHARED_VOICE_NAME = "Playful Best Friend"
DEFAULT_PTTS_VOICES_DIR = BIP_ROOT / "models" / "voices"
DEFAULT_WHISPER_BUNDLE = BIP_ROOT / "models" / "whisper-large-v3-turbo"
DEFAULT_WHISPER_REPO = "mlx-community/whisper-large-v3-turbo"
DEFAULT_WHISPER_PROC_DIR = BIP_ROOT / "models" / "whisper-large-v3-turbo-processor"
DEFAULT_KWS_DIR = BIP_ROOT / "models" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
DEFAULT_BIP_APP = pathlib.Path("/Applications/Bip.app")

KWS_KEYWORDS_LINES = (
    "HH EY1 B IH1 P :1.5 #0.35 @HEY_BIP",
    "OW1 K EY1 B IH1 P :1.5 #0.35 @OK_BIP",
)

WHISPER_TEST_PHRASE = "Turn on dark mode and set volume to 25"
TTS_TEST_PHRASE = "Dark mode on. Volume twenty five percent."


def _default_allowed_roots() -> tuple[pathlib.Path, ...]:
    """Explicit allowlisted filesystem roots for Bip voice, model, temp, and report files."""
    return (
        BIP_ROOT,
        BIP_ROOT / "assets" / "voice_pack",
        BIP_ROOT / "models",
        DEFAULT_PTTS_VOICES_DIR,
        pathlib.Path.cwd(),
        pathlib.Path(tempfile.gettempdir()),
        pathlib.Path.home() / "Library" / "Caches" / "Bip",
        pathlib.Path.home() / "Projects",
    )


def _app_allowed_roots() -> tuple[pathlib.Path, ...]:
    """Allowlisted roots for signed Bip.app verification."""
    return (
        pathlib.Path("/Applications"),
        pathlib.Path.home() / "Applications",
        *_default_allowed_roots(),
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


def _normalize_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _resample_to_16k(samples: Any, src_sr: int, dst_sr: int = 16_000) -> Any:
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32)
    if src_sr == dst_sr or arr.size == 0:
        return arr
    n_out = int(round(arr.size * dst_sr / float(src_sr)))
    x_old = np.linspace(0.0, 1.0, arr.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
    return np.interp(x_new, x_old, arr).astype(np.float32)


def _write_wav_16k(
    path: pathlib.Path,
    samples_16k: Any,
    sr: int = 16_000,
    *,
    allowed_root: pathlib.Path | None = None,
) -> None:
    import numpy as np

    roots = (allowed_root,) if allowed_root is not None else _default_allowed_roots()
    safe_path = _resolve_contained_path(path, roots)
    safe_str = os.path.realpath(str(safe_path))
    if not any(
        safe_path.is_relative_to(r.expanduser().resolve())
        and os.path.commonpath([os.path.realpath(str(r.expanduser())), safe_str])
        == os.path.realpath(str(r.expanduser()))
        for r in roots
    ):
        raise ValueError(f"WAV output path outside allowed roots: {safe_path}")
    pcm16 = np.clip(np.asarray(samples_16k, dtype=np.float32) * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(safe_str, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())


def _pkg_version(module_name: str) -> str:
    try:
        import importlib.metadata as md

        for dist in (module_name, module_name.replace("_", "-")):
            try:
                return md.version(dist)
            except md.PackageNotFoundError:
                pass
        mod = __import__(module_name)
        return str(getattr(mod, "__version__", "installed"))
    except Exception:
        return "missing"


class _BoundVoiceTTS:
    """Thin adapter binding a registered custom `.safetensors` voice name for downstream `.stream(text)` calls."""

    def __init__(self, tts: Any, voice_name: str) -> None:
        self._tts = tts
        self._voice_name = voice_name
        self.sample_rate = int(tts.sample_rate)
        self.device = tts.device
        self.quant = tts.quant

    def stream(self, text: str) -> Any:
        return self._tts.stream(text, voice=self._voice_name)


def _resolve_custom_voice_embedding(voice_id: str) -> pathlib.Path | None:
    safe_voice_id = _validate_safe_filename(voice_id, label="voice_id")
    allowed_roots = _default_allowed_roots()
    env_path = os.environ.get("BIP_PTTS_VOICE_PATH", "").strip()
    if env_path:
        cand_env = _resolve_contained_path(env_path, allowed_roots)
        if cand_env.is_file():
            return cand_env
    safe_voices_dir = _resolve_contained_path(DEFAULT_PTTS_VOICES_DIR, allowed_roots)
    cand = _resolve_contained_path(safe_voices_dir / f"{safe_voice_id}.safetensors", (safe_voices_dir,))
    return cand if cand.is_file() else None


def verify_ptts_offline(voice_id: str) -> tuple[dict[str, Any], Any]:
    """Warm-benchmark offline Gradium Phonon (`ptts`) with HF_HUB_OFFLINE=1."""
    import numpy as np
    import ptts

    prev_offline = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        voice_embedding = _resolve_custom_voice_embedding(voice_id)
        t_load0 = time.perf_counter()
        if voice_embedding is not None:
            raw_tts = ptts.TTS(lang="en")
            raw_tts.add_voice(voice_id, str(voice_embedding))
            tts: Any = _BoundVoiceTTS(raw_tts, voice_id)
        else:
            tts = ptts.TTS(lang="en", voice=voice_id)
        load_ms = round((time.perf_counter() - t_load0) * 1000.0, 2)

        # Resolve human-friendly name from ptts catalog (local cache) or custom studio default
        voice_name = DEFAULT_SHARED_VOICE_NAME if voice_id == DEFAULT_SHARED_VOICE_ID else voice_id
        try:
            for item in ptts.catalog_voices():
                if item.get("voice_id") == voice_id:
                    voice_name = str(item.get("name") or voice_name)
                    break
        except Exception:
            pass

        # Cold warmup
        with tts.stream("Ready.") as warmup_stream:
            _ = list(warmup_stream)

        ttfa_runs: list[float] = []
        total_runs: list[float] = []
        last_chunks = 0
        last_dur_sec = 0.0

        for _ in range(3):
            t0 = time.perf_counter()
            ttfa_ms: float | None = None
            chunks: list[Any] = []
            with tts.stream(TTS_TEST_PHRASE) as audio_stream:
                for ch in audio_stream:
                    if ttfa_ms is None:
                        ttfa_ms = (time.perf_counter() - t0) * 1000.0
                    chunks.append(np.asarray(ch, dtype=np.float32))
            total_ms = (time.perf_counter() - t0) * 1000.0
            total_samples = sum(int(c.size) for c in chunks)
            ttfa_runs.append(round(ttfa_ms or 0.0, 2))
            total_runs.append(round(total_ms, 2))
            last_chunks = len(chunks)
            last_dur_sec = round(total_samples / float(tts.sample_rate), 3)

        med_ttfa = round(statistics.median(ttfa_runs), 2)
        med_total = round(statistics.median(total_runs), 2)
        rtf = round((last_dur_sec * 1000.0) / med_total, 2) if med_total > 0 else 0.0

        result = {
            "ok": True,
            "offline_verified": True,
            "model": str(ptts.DEFAULT_MODEL),
            "device": str(tts.device),
            "quant": str(tts.quant),
            "sample_rate": int(tts.sample_rate),
            "voice_id": voice_id,
            "voice_name": voice_name,
            "voice_embedding_path": str(voice_embedding) if voice_embedding is not None else "",
            "phrase": TTS_TEST_PHRASE,
            "load_ms": load_ms,
            "warm_ttfa_ms_runs": ttfa_runs,
            "warm_ttfa_ms_median": med_ttfa,
            "warm_total_ms_runs": total_runs,
            "warm_total_ms_median": med_total,
            "audio_duration_sec": last_dur_sec,
            "chunks": last_chunks,
            "realtime_factor": rtf,
        }
        return result, tts
    finally:
        if prev_offline is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = prev_offline


def verify_whisper_offline(
    tts: Any,
    whisper_bundle: pathlib.Path,
) -> dict[str, Any]:
    """Warm-benchmark offline mlx-audio Whisper large-v3-turbo with HF_HUB_OFFLINE=1."""
    import mlx_audio.stt
    import numpy as np
    from transformers import WhisperProcessor

    from core.voice import DEFAULT_INSTALLED_APPS, build_initial_prompt

    prev_offline = os.environ.get("HF_HUB_OFFLINE")
    prev_tf_offline = os.environ.get("TRANSFORMERS_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    safe_bundle = _resolve_contained_path(whisper_bundle, _default_allowed_roots())
    tmp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    tmp_wav: pathlib.Path | None = None
    try:
        # Generate clean 16 kHz spoken command clip locally (zero network)
        raw_24k = np.concatenate([np.asarray(c, dtype=np.float32) for c in tts.stream(WHISPER_TEST_PHRASE)])
        samples_16k = _resample_to_16k(raw_24k, int(tts.sample_rate), 16_000)
        audio_dur_sec = round(float(samples_16k.size) / 16_000.0, 3)

        fd, tmp_name = tempfile.mkstemp(prefix="bip_whisper_verify_", suffix=".wav", dir=str(tmp_root))
        os.close(fd)
        tmp_wav = _resolve_contained_path(tmp_name, (tmp_root,))
        _write_wav_16k(tmp_wav, samples_16k, 16_000, allowed_root=tmp_root)

        load_target = str(safe_bundle) if safe_bundle.exists() else DEFAULT_WHISPER_REPO
        t_load0 = time.perf_counter()
        model = mlx_audio.stt.load(load_target)
        if getattr(model, "_processor", None) is None:
            proc_src = (
                str(DEFAULT_WHISPER_PROC_DIR)
                if DEFAULT_WHISPER_PROC_DIR.exists()
                else "openai/whisper-large-v3-turbo"
            )
            model._processor = WhisperProcessor.from_pretrained(proc_src, local_files_only=True)
        load_ms = round((time.perf_counter() - t_load0) * 1000.0, 2)

        prompt = build_initial_prompt(
            apps=DEFAULT_INSTALLED_APPS,
            screen_labels=("Dark Mode", "Volume", "Bip"),
        )
        prompt_tokens = len(prompt.split())

        # Cold warmup run
        t_cold0 = time.perf_counter()
        out_cold = model.generate(
            str(tmp_wav),
            language="en",
            temperature=0.0,
            condition_on_previous_text=False,
            initial_prompt=prompt,
        )
        cold_ms = round((time.perf_counter() - t_cold0) * 1000.0, 2)
        _ = getattr(out_cold, "text", str(out_cold))

        # 3 warm runs
        warm_runs: list[float] = []
        transcript = ""
        for _ in range(3):
            t0 = time.perf_counter()
            out = model.generate(
                str(tmp_wav),
                language="en",
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=prompt,
            )
            warm_runs.append(round((time.perf_counter() - t0) * 1000.0, 2))
            transcript = str(getattr(out, "text", out)).strip()

        med_warm = round(statistics.median(warm_runs), 2)
        exact_match = _normalize_text(transcript) == _normalize_text(WHISPER_TEST_PHRASE)

        return {
            "ok": bool(transcript) and exact_match,
            "offline_verified": True,
            "model_id": DEFAULT_WHISPER_REPO,
            "load_target": load_target,
            "load_ms": load_ms,
            "audio_duration_sec": audio_dur_sec,
            "initial_prompt_tokens": prompt_tokens,
            "cold_ms": cold_ms,
            "warm_ms_runs": warm_runs,
            "warm_ms_median": med_warm,
            "expected_phrase": WHISPER_TEST_PHRASE,
            "transcript": transcript,
            "exact_match": exact_match,
        }
    finally:
        if tmp_wav is not None and tmp_wav.exists():
            tmp_wav.unlink(missing_ok=True)
        if prev_offline is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = prev_offline
        if prev_tf_offline is None:
            os.environ.pop("TRANSFORMERS_OFFLINE", None)
        else:
            os.environ["TRANSFORMERS_OFFLINE"] = prev_tf_offline


def verify_sherpa_kws(tts: Any, kws_dir: pathlib.Path) -> dict[str, Any]:
    """Verify sherpa-onnx KWS + Silero VAD + WakeWordEngine on HEY_BIP, OK_BIP & negative clip."""
    import numpy as np
    import ptts
    import sherpa_onnx
    import torch
    from silero_vad import load_silero_vad

    from core.voice import WakeWordEngine

    # Use a distinct offline-cached user speaker voice (Zoey) to simulate a human calling "Hey Bip"
    # rather than replaying Bip's own male assistant voice into the wake-word mic.
    probe_tts = tts
    prev_offline = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        probe_tts = ptts.TTS(lang="en", voice="NbpkqMVS3CJeq2j8")
    except Exception:
        probe_tts = tts
    finally:
        if prev_offline is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = prev_offline

    safe_kws_dir = _resolve_contained_path(kws_dir, _default_allowed_roots())
    kws_dir_str = os.path.realpath(str(safe_kws_dir))
    kw_path = _resolve_contained_path(safe_kws_dir / "keywords.txt", (safe_kws_dir,))
    safe_kw = pathlib.Path(os.path.realpath(str(kw_path)))
    if not safe_kw.is_relative_to(safe_kws_dir) or os.path.commonpath([kws_dir_str, str(safe_kw)]) != kws_dir_str:
        raise ValueError(f"Keywords path escapes KWS directory: {safe_kw}")
    safe_kw.write_text("\n".join(KWS_KEYWORDS_LINES) + "\n", encoding="utf-8")

    encoder_path = _resolve_contained_path(safe_kws_dir / "encoder-epoch-13-avg-2-chunk-8-left-64.onnx", (safe_kws_dir,))
    decoder_path = _resolve_contained_path(safe_kws_dir / "decoder-epoch-13-avg-2-chunk-8-left-64.onnx", (safe_kws_dir,))
    joiner_path = _resolve_contained_path(safe_kws_dir / "joiner-epoch-13-avg-2-chunk-8-left-64.onnx", (safe_kws_dir,))
    tokens_path = _resolve_contained_path(safe_kws_dir / "tokens.txt", (safe_kws_dir,))

    t_init0 = time.perf_counter()
    spotter = sherpa_onnx.KeywordSpotter(
        tokens=str(tokens_path),
        encoder=str(encoder_path),
        decoder=str(decoder_path),
        joiner=str(joiner_path),
        keywords_file=str(kw_path),
        num_threads=2,
        sample_rate=16_000,
        feature_dim=80,
        keywords_score=1.5,
        keywords_threshold=0.25,
    )
    kws_init_ms = round((time.perf_counter() - t_init0) * 1000.0, 2)

    t_vad0 = time.perf_counter()
    vad_model = load_silero_vad(onnx=False)
    vad_load_ms = round((time.perf_counter() - t_vad0) * 1000.0, 2)

    def _silero_vad_fn(frame: Any, sr: int) -> float:
        arr = np.asarray(frame, dtype=np.float32)
        if arr.size != 512:
            arr = np.pad(arr[:512], (0, max(0, 512 - arr.size)))
        with torch.no_grad():
            return float(vad_model(torch.from_numpy(arr), sr).item())

    def _make_clip(phrase: str) -> Any:
        raw_24k = np.concatenate([np.asarray(c, dtype=np.float32) for c in probe_tts.stream(phrase)])
        a16 = _resample_to_16k(raw_24k, int(probe_tts.sample_rate), 16_000)
        peak = float(np.max(np.abs(a16))) or 1.0
        a16 = (a16 / peak) * 0.7
        rng = np.random.default_rng(7)
        pre = rng.normal(0.0, 0.001, size=16_000).astype(np.float32)
        post = rng.normal(0.0, 0.001, size=16_000).astype(np.float32)
        return np.concatenate([pre, a16, post])

    cases = [
        ("hey_bip", "Hey Bip, turn on dark mode.", "HEY_BIP"),
        ("ok_bip", "OK Bip, open Notes.", "OK_BIP"),
        ("negative_control", "Turn on dark mode and set volume to 25.", None),
    ]

    case_results: dict[str, Any] = {}
    for key, phrase, expected_kw in cases:
        padded = _make_clip(phrase)
        vad_model.reset_states()
        engine = WakeWordEngine(enabled=True, kws_spotter=spotter, vad_fn=_silero_vad_fn)
        hits: list[dict[str, Any]] = []
        followup_speech = False
        t0 = time.perf_counter()
        for start in range(0, padded.size, 512):
            chunk = padded[start : start + 512]
            if chunk.size < 512:
                chunk = np.pad(chunk, (0, 512 - chunk.size))
            dec = engine.process_frame(chunk)
            if dec.triggered:
                hits.append(
                    {
                        "sec": round(start / 16_000.0, 3),
                        "keyword": dec.keyword,
                        "vad_prob": round(dec.vad_prob, 3),
                        "rms_db": round(dec.rms_db, 1),
                        "floor_db": round(dec.floor_db, 1),
                    }
                )
            if dec.gate_reason == "followup_speech":
                followup_speech = True
        proc_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if expected_kw is not None:
            passed = any(h["keyword"] == expected_kw for h in hits)
        else:
            passed = len(hits) == 0

        case_results[key] = {
            "phrase": phrase,
            "expected_keyword": expected_kw,
            "detected": bool(hits),
            "hits": hits,
            "followup_speech": followup_speech,
            "processing_ms": proc_ms,
            "passed": passed,
        }

    all_passed = all(c["passed"] for c in case_results.values())
    return {
        "ok": all_passed,
        "model_dir": str(safe_kws_dir),
        "encoder": encoder_path.name,
        "keywords_file": str(kw_path),
        "keywords_configured": list(KWS_KEYWORDS_LINES),
        "init_ms": kws_init_ms,
        "silero_vad_load_ms": vad_load_ms,
        "cases": case_results,
    }


async def verify_gradium_online_ws(voice_id: str, *, skip_online: bool) -> dict[str, Any]:
    """Verify Gradium Realtime WS (`gradium==0.6.5`) when GRADIUM_API_KEY env var is present."""
    if skip_online:
        return {
            "tested": False,
            "ok": True,
            "skipped_reason": "skip_online_flag",
            "voice_id": voice_id,
        }

    api_key = os.environ.get("GRADIUM_API_KEY", "").strip()
    if not api_key:
        return {
            "tested": False,
            "ok": True,
            "skipped_reason": "GRADIUM_API_KEY_not_set",
            "voice_id": voice_id,
        }

    import gradium

    client = gradium.GradiumClient(api_key=api_key)
    catalog_verified = False
    voice_name = DEFAULT_SHARED_VOICE_NAME if voice_id == DEFAULT_SHARED_VOICE_ID else voice_id
    online_catalog_count = 0
    try:
        v_meta = await client.voice_get(voice_id)
        if isinstance(v_meta, dict) and v_meta.get("uid") == voice_id:
            catalog_verified = True
            voice_name = str(v_meta.get("name") or voice_name)
    except Exception:
        pass
    try:
        online_catalog = await client.get("voices/", params={"include_catalog": "true"})
        if isinstance(online_catalog, list):
            online_catalog_count = len(online_catalog)
            if not catalog_verified:
                for v in online_catalog:
                    if isinstance(v, dict) and (v.get("uid") == voice_id or v.get("voice_id") == voice_id):
                        catalog_verified = True
                        voice_name = str(v.get("name") or voice_name)
                        break
    except Exception:
        pass

    setup = gradium.TTSSetup(voice_id=voice_id, output_format="pcm")

    async def _run_once() -> tuple[float, float, int, int, int]:
        t0 = time.perf_counter()
        stream = await client.tts_stream(setup, TTS_TEST_PHRASE)
        ttfa: float | None = None
        total_bytes = 0
        chunks = 0
        async for chunk in stream.iter_bytes():
            if ttfa is None:
                ttfa = (time.perf_counter() - t0) * 1000.0
            total_bytes += len(chunk)
            chunks += 1
        total_ms = (time.perf_counter() - t0) * 1000.0
        return (
            round(ttfa or 0.0, 2),
            round(total_ms, 2),
            total_bytes,
            chunks,
            int(getattr(stream, "sample_rate", 48_000) or 48_000),
        )

    cold_ttfa, cold_total, cold_bytes, cold_chunks, sample_rate = await _run_once()
    warm_ttfas: list[float] = []
    warm_totals: list[float] = []
    last_bytes = cold_bytes
    last_chunks = cold_chunks
    for _ in range(2):
        w_ttfa, w_total, w_bytes, w_chunks, sample_rate = await _run_once()
        warm_ttfas.append(w_ttfa)
        warm_totals.append(w_total)
        last_bytes = w_bytes
        last_chunks = w_chunks

    med_warm_ttfa = round(statistics.median(warm_ttfas), 2)
    med_warm_total = round(statistics.median(warm_totals), 2)

    return {
        "tested": True,
        "ok": last_bytes > 0 and med_warm_ttfa > 0,
        "ws_endpoint": "wss://api.gradium.ai/api/speech/tts",
        "voice_id": voice_id,
        "voice_name": voice_name,
        "shared_with_ptts": catalog_verified,
        "online_catalog_count": online_catalog_count,
        "output_format": "pcm",
        "sample_rate": sample_rate,
        "phrase": TTS_TEST_PHRASE,
        "cold_ttfa_ms": cold_ttfa,
        "cold_total_ms": cold_total,
        "warm_ttfa_ms_runs": warm_ttfas,
        "warm_ttfa_ms_median": med_warm_ttfa,
        "warm_total_ms_runs": warm_totals,
        "warm_total_ms_median": med_warm_total,
        "audio_bytes": last_bytes,
        "chunks": last_chunks,
    }


_ALLOWED_BIP_CLI_FLAGS: frozenset[str] = frozenset({"--health", "--snapshot"})


def _run_open_bip_cli(bip_app: pathlib.Path, cli_flag: str) -> dict[str, Any]:
    """Run signed Bip.app CLI via LaunchServices (`/usr/bin/open -W -g -n -a`) so TCC grants inherit cleanly."""
    if cli_flag not in _ALLOWED_BIP_CLI_FLAGS:
        raise ValueError(f"Refused non-allowlisted Bip CLI flag: {cli_flag!r}")
    safe_app = _resolve_contained_path(bip_app, _app_allowed_roots())
    tmp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    tmp_root_str = os.path.realpath(str(tmp_root))
    fd, tmp_name = tempfile.mkstemp(prefix="bip_cli_out_", suffix=".json", dir=tmp_root_str)
    os.close(fd)
    tmp_path = _resolve_contained_path(tmp_name, (tmp_root,))
    safe_tmp = pathlib.Path(os.path.realpath(str(tmp_path)))
    if not safe_tmp.is_relative_to(tmp_root) or os.path.commonpath([tmp_root_str, str(safe_tmp)]) != tmp_root_str:
        raise ValueError(f"Temp CLI output path escapes tempdir: {safe_tmp}")
    try:
        proc = subprocess.run(
            [
                "/usr/bin/open",
                "-W",
                "-g",
                "-n",
                "-a",
                str(safe_app),
                "--stdout",
                str(safe_tmp),
                "--args",
                cli_flag,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            shell=False,
        )
        raw = safe_tmp.read_text(encoding="utf-8", errors="replace").strip()
        if proc.returncode != 0 or not raw:
            return {
                "ok": False,
                "returncode": proc.returncode,
                "stderr": proc.stderr.strip(),
            }
        return json.loads(raw)
    finally:
        safe_tmp.unlink(missing_ok=True)


async def verify_bip_app_live(bip_app: pathlib.Path) -> dict[str, Any]:
    """Verify codesign, CLI --health, CLI --snapshot, and live UDS snapshot + WindowCapture."""
    from core.daemon import NativeUDSClient

    safe_app = _resolve_contained_path(bip_app, _app_allowed_roots())
    if not safe_app.exists():
        return {"ok": False, "error": f"{safe_app} not found"}

    # 1. Verify strict code signature
    cs = subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(safe_app)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        shell=False,
    )
    codesign_ok = cs.returncode == 0

    # 2. Run --health and --snapshot via `open -W -g -n -a /Applications/Bip.app`
    cli_health = _run_open_bip_cli(safe_app, "--health")
    cli_snap_raw = _run_open_bip_cli(safe_app, "--snapshot")
    cli_snapshot = {
        "front_app": cli_snap_raw.get("front_app", ""),
        "window_title": cli_snap_raw.get("window_title", ""),
        "window_id": cli_snap_raw.get("window_id", 0),
        "element_count": len(cli_snap_raw.get("elements", [])) if isinstance(cli_snap_raw.get("elements"), list) else 0,
        "ax_ms": cli_snap_raw.get("ax_ms", 0.0),
        "redacted_count": cli_snap_raw.get("redacted_count", 0),
        "quarantined_count": cli_snap_raw.get("quarantined_count", 0),
        "window_rect": cli_snap_raw.get("window_rect"),
    }

    # 3. Verify live UDS server (`health`, `snapshot`, and single-window `capture_window` + Vision PII redaction)
    tmp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    tmp_sock = _resolve_contained_path(tmp_root / f"bip_verify_native_{os.getpid()}.sock", (tmp_root,))
    tmp_sock.unlink(missing_ok=True)

    uds_health: dict[str, Any] = {}
    uds_snapshot: dict[str, Any] = {}
    uds_capture: dict[str, Any] = {}
    daemon_pid: int | None = None

    try:
        subprocess.run(
            ["/usr/bin/open", "-g", "-n", "-a", str(safe_app), "--args", "--socket", str(tmp_sock)],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            shell=False,
        )
        deadline = time.monotonic() + 5.0
        while not tmp_sock.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

        if tmp_sock.exists():
            client = NativeUDSClient(tmp_sock)
            try:
                uds_health = await client.health()
                raw_pid = uds_health.get("pid")
                if isinstance(raw_pid, int) and raw_pid > 0:
                    daemon_pid = raw_pid

                snap = await client.snapshot()
                uds_snapshot = {
                    "ok": bool(snap.get("ok", False)),
                    "front_app": snap.get("front_app", ""),
                    "window_title": snap.get("window_title", ""),
                    "window_id": snap.get("window_id", 0),
                    "element_count": len(snap.get("elements", [])) if isinstance(snap.get("elements"), list) else 0,
                    "ax_ms": snap.get("ax_ms", 0.0),
                    "redacted_count": snap.get("redacted_count", 0),
                    "quarantined_count": snap.get("quarantined_count", 0),
                }

                wid = int(snap.get("window_id") or 0)
                if wid > 0:
                    cap = await client.capture_window(wid, max_dimension=1280, include_base64=True)
                    b64 = cap.get("png_base64") or ""
                    uds_capture = {
                        "ok": bool(cap.get("ok", False)),
                        "window_id": cap.get("window_id", wid),
                        "app_name": cap.get("app_name", ""),
                        "width": cap.get("width", 0),
                        "height": cap.get("height", 0),
                        "ms": cap.get("ms", 0.0),
                        "redaction_ms": cap.get("redaction_ms", 0.0),
                        "redacted_pii_boxes": cap.get("redacted_pii_boxes", 0),
                        "png_base64_chars": len(b64),
                    }
                else:
                    uds_capture = {"ok": False, "skipped_reason": "no_active_window_id"}
            finally:
                await client.close()
    finally:
        if daemon_pid is not None:
            try:
                os.kill(daemon_pid, signal.SIGTERM)
                await asyncio.sleep(0.2)
            except ProcessLookupError:
                pass
        tmp_sock.unlink(missing_ok=True)

    tcc_ok = bool(cli_health.get("accessibility_trusted")) and bool(cli_health.get("screen_recording_trusted"))
    snap_ok = bool(cli_snapshot.get("front_app")) and cli_snapshot.get("element_count", 0) > 0
    uds_ok = bool(uds_health.get("accessibility_trusted")) and bool(uds_capture.get("ok"))

    return {
        "ok": codesign_ok and tcc_ok and snap_ok and uds_ok,
        "app_path": str(safe_app),
        "codesign_verified": codesign_ok,
        "tcc_launch_note": (
            "Launch via `open -g -n -a /Applications/Bip.app` so macOS LaunchServices "
            "preserves BipDevSign bundle TCC grants (direct SSH binary execution inherits sshd TCC)."
        ),
        "cli_health": cli_health,
        "cli_snapshot": cli_snapshot,
        "uds_health": uds_health,
        "uds_snapshot": uds_snapshot,
        "uds_window_capture": uds_capture,
    }


async def run_all(args: argparse.Namespace) -> dict[str, Any]:
    env_info = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "packages": {
            "mlx_audio": _pkg_version("mlx_audio"),
            "sherpa_onnx": _pkg_version("sherpa_onnx"),
            "ptts": _pkg_version("ptts"),
            "gradium": _pkg_version("gradium"),
            "silero_vad": _pkg_version("silero_vad"),
            "sounddevice": _pkg_version("sounddevice"),
            "numpy": _pkg_version("numpy"),
        },
    }

    safe_voice_id = _validate_safe_filename(str(args.voice_id).strip(), label="voice_id")
    allowed_roots = _default_allowed_roots()
    whisper_bundle = _resolve_contained_path(args.whisper_bundle, allowed_roots)
    kws_dir = _resolve_contained_path(args.kws_dir, allowed_roots)
    bip_app = _resolve_contained_path(args.bip_app, _app_allowed_roots())

    ptts_res, tts_engine = verify_ptts_offline(safe_voice_id)
    whisper_res = verify_whisper_offline(tts_engine, whisper_bundle)
    kws_res = verify_sherpa_kws(tts_engine, kws_dir)
    gradium_res = await verify_gradium_online_ws(safe_voice_id, skip_online=bool(args.skip_online))
    bip_app_res = await verify_bip_app_live(bip_app)

    overall_pass = all(
        [
            bool(ptts_res.get("ok")),
            bool(whisper_res.get("ok")),
            bool(kws_res.get("ok")),
            bool(gradium_res.get("ok")),
            bool(bip_app_res.get("ok")),
        ]
    )

    return {
        "overall_pass": overall_pass,
        "shared_voice_id": safe_voice_id,
        "shared_voice_name": ptts_res.get("voice_name", DEFAULT_SHARED_VOICE_NAME),
        "environment": env_info,
        "ptts_offline": ptts_res,
        "whisper_offline": whisper_res,
        "sherpa_kws": kws_res,
        "gradium_online_ws": gradium_res,
        "bip_app_live": bip_app_res,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bip mbp live audio, voice & signed Bip.app verifier")
    parser.add_argument("--output", default="", help="Write JSON report to this file path")
    parser.add_argument("--voice-id", default=DEFAULT_SHARED_VOICE_ID, help="Shared Gradium/ptts voice_id")
    parser.add_argument("--whisper-bundle", default=str(DEFAULT_WHISPER_BUNDLE), help="Local offline Whisper bundle dir")
    parser.add_argument("--kws-dir", default=str(DEFAULT_KWS_DIR), help="Local sherpa-onnx KWS model directory")
    parser.add_argument("--bip-app", default=str(DEFAULT_BIP_APP), help="Path to signed Bip.app")
    parser.add_argument("--skip-online", action="store_true", help="Skip online Gradium WS check")
    args = parser.parse_args(argv)

    report = asyncio.run(run_all(args))
    payload = json.dumps(report, indent=2) + "\n"

    if args.output:
        allowed_roots = _default_allowed_roots()
        out_path = _resolve_contained_path(args.output, allowed_roots)
        safe_out = pathlib.Path(os.path.realpath(str(out_path)))
        if not any(
            safe_out.is_relative_to(r.expanduser().resolve())
            and os.path.commonpath([os.path.realpath(str(r.expanduser())), str(safe_out)])
            == os.path.realpath(str(r.expanduser()))
            for r in allowed_roots
        ):
            raise ValueError(f"Output path outside allowed roots: {safe_out}")
        safe_out.parent.mkdir(parents=True, exist_ok=True)
        safe_out.write_text(payload, encoding="utf-8")

    print(payload, end="")
    return 0 if report["overall_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
