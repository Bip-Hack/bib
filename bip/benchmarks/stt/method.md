## What was tested

Apple M5 MacBook Air, 10 CPU cores, 24 GiB unified memory, AC power, macOS **26.6.2 (25G83)**, arm64 Python 3.12.14. One resident ASR process at a time, no microphone or tool-calling model. Each engine saw the same 60 PCM WAV files. Names were not supplied to any decoder. Results cover English transcription, not intent resolution, downstream tool correctness, cold starts or sustained thermal load.

- **Corpus:** 30 distinct commands, six foreground `say` voices (Samantha, Daniel, Karen, Moira, Rishi, Tessa), 1.00–2.92 s; 57.76 s per condition. Each voice speaks five different commands, not every command. The 30 matched noisy copies add four *other* simultaneous TTS speakers, independently offset, at 10.00 dB whole-clip RMS signal/noise. Same gain on clean and noisy foreground; no clipping. PCM16 little-endian, mono, 16 kHz. This tests competing speech, **not** hall acoustics, accents of live users, distance, key clicks or a microphone. `data/stt/audio/manifest.json` records texts, entities, voices, sample counts, measured post-quantization SNRs and WAV hashes.
- **Metrics:** corpus word error rate (WER) = total substitutions + deletions + insertions divided by reference word count. Case and punctuation ignored; numeric digits/words and `2nd`/`second` equivalent. No phonetic, brand-alias or transliteration credit. Entity accuracy = exact contiguous normalized word tokens per annotated app/person occurrence (26 slots in 23 commands); `Face Time` ≠ `FaceTime`, and `Anna` ≠ `Hannah`. A correct name doesn't guarantee a correct action. Exact commands require every normalized token to match. WER, slot and whole-command counts can be recomputed from `raw.jsonl`.
- **Latency:** fresh process per engine × condition; model loaded, one whole warm-up excluded. Same fixed shuffled order. File I/O, conversion to float32 PCM and scoring excluded. Batch: monotonic clock around features + whole-clip decode through final Python string once the audio is available. Streaming: deliver blocks when their **last sample** would arrive in real time (160 ms, short final block). Clock from scheduled end of real audio through last feed, any backlog, final decode and materialized text. `from_submission_ms` also records actual submission-to-result. No fake wait for silence. Percentiles computed across 30 commands per condition (linear p90); small rank differences are not robust.
- **Real-time factor (RTF):** total active wall time in stream setup, ingestion, decode and finalization / total real audio duration. Scheduled input waits excluded, Python wrapper work included. Batch includes all inference; streaming shifts part of the work *before* release. 0.2 means 200 ms active per second of input, not 200 ms of response latency. RAM = Darwin lifetime peak process physical footprint (`proc_pid_rusage` v4), **including** model initialization and warm-up. Raw rows also retain peak resident set size. Neither is whole-system RAM or spare capacity with a local LLM. Model size = sum of model-directory file byte lengths, excluding runtime/venv; table uses decimal GB, whereas memory uses GiB.
- **Implementation:** Parakeet has FP32 weights on disk, BF16 model parameters and float32 PCM/features (as in its file loader), `from_pretrained` + in-memory `get_logmel`/`generate` (not a decoder subprocess per clip). Whisper is the unquantized FP16 MLX conversion (FP16 inference), English fixed, greedy temperature 0, prior text disabled. Both sherpa models are 160 ms INT8 ONNX exports, CPU/4 threads, greedy, English set per stream. Each starts with 320 ms of zero context at key-down and computes a 660 ms zero tail **immediately** on release (`input_finished` + drain); cost charged, not 660 ms of elapsed waiting. A one-command integration check without this context lost `open`/clipped `thirty`; no model-specific transcripts are spliced or corrected. Moonshine uses small streaming English, stock decoder and 0.5 s partial-update floor, then `stream.stop()` for final text.
- **Endpointing:** both Nemotron wrappers expose sherpa’s `is_endpoint`: a configurable rule on trailing blank/silence and utterance duration, **not** a learned semantic “user is done” token. Probed after real chunks with default 2.4/1.2 s silence and 20 s length rules; no reset and no delay waiting for it. For push-to-talk, key-up is authoritative. Moonshine exposes `LineCompleted`/stop; batch models need an external boundary.
- **Offline:** weights are loaded by local path in fresh processes with `HF_HUB_OFFLINE=1`; macOS process sandbox denies outbound IP for the benchmark only. System network settings unchanged, no model downloads during scoring. Apple was status-queried only: `SFSpeechRecognizer.authorizationStatus()` = **0, not determined: needs permission**. `SpeechTranscriber.installedLocales` returned en_AU, en_CA, en_GB, en_IE, en_IN, en_NZ, en_SG, en_US, en_ZA. No permission request, asset install, microphone, or Apple timing row. See `AppleStatus.swift` and `apple-status.txt`.

## Integration, languages and licenses

| Engine | Python path; vocabulary support | Model languages | Model / runtime license |
|---|---|---|---|
| [Parakeet v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | [`parakeet-mlx`](https://github.com/senstella/parakeet-mlx); phrase boosting via beam-decoder config, not default greedy | 25 European languages | CC BY 4.0 / Apache-2.0 |
| [Nemotron Speech Streaming EN](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) | [`sherpa_onnx.OnlineRecognizer`](https://github.com/k2-fsa/sherpa-onnx/blob/master/sherpa-onnx/csrc/online-recognizer-transducer-nemo-impl.h); tokenized hotwords with modified beam search, not the greedy path measured | English | NVIDIA Open Model License / Apache-2.0 |
| [Nemotron 3.5 Streaming](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) | Same sherpa API and hotword caveat; per-stream language | 35 languages | OpenMDW-1.1 / Apache-2.0 |
| [Whisper large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo) | [`mlx_whisper.transcribe`](https://github.com/ml-explore/mlx-examples/tree/main/whisper); initial text prompt can bias output, not a weighted keyword list | Multilingual (99 listed in card) | MIT / MIT |
| [Moonshine streaming small EN](https://huggingface.co/moonshine-ai/moonshine-streaming-small) | [`moonshine_voice.Transcriber.create_stream()`](https://github.com/moonshine-ai/moonshine); dynamic `set_keyterms()` with configurable boost | English checkpoint; other languages use separate weights | MIT / MIT |
| [Apple SpeechTranscriber](https://developer.apple.com/documentation/speech/speechtranscriber) | Swift CLI subprocess bridge; no documented hotword control for this module. Apple documents [contextual strings](https://developer.apple.com/documentation/speech/analysiscontext/contextualstrings) for **DictationTranscriber** instead | Locale-dependent; installed list above | Proprietary OS framework/assets |

No boosting was benchmarked; do not assume advertised hotwords fix a given name. Hugging Face conversion IDs/revisions and filenames are pinned in `models.py`; Moonshine uses the versioned asset manifest bundled with the pinned wheel (the downloaded English small streaming files are in `quantized_26_11_02`).

## Reproduce on this Mac

```bash
set -e
cd /Users/andrii/Projects/career/big-berlin-hack-28-11
B=out/stt-bench; D=data/stt; P="$D/venv/bin/python"
mkdir -p "$D"
swiftc -parse-as-library "$B/AppleStatus.swift" -o "$D/apple-status" && "$D/apple-status"
# First installation only. Keep weights; no second copy in the HF cache.
test -x "$P" || uv venv --python 3.12.14 "$D/venv"
uv pip install --no-cache --python "$P" -r "$B/requirements.lock"
"$P" "$B/models.py" && "$P" "$B/moon_download.py"
# Keep exact audio if present, synthesize if starting fresh:
test -f "$D/audio/manifest.json" || "$P" "$B/corpus.py"
bash "$B/run.sh"
HF_HUB_OFFLINE=1 sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' "$P" "$B/probe.py" > "$B/endpoint.jsonl"
"$P" "$B/score.py" > "$B/verify.txt" && "$P" "$B/report.py"
```

All five downloaded engines produced an offline smoke transcript by 15:29:11 CET, within 10 minutes of the 15:20 start. Throughput/latency results come from a **separate serial pass after download and smoke checks**, not those smoke timings. The Parakeet smoke initially failed with a 257/514 FFT-bin mismatch when given BF16 waveform input; keeping PCM float32 like its own loader fixed it without package changes. `offline.sh` contains the exact process sandbox and environment. `bench.py` is the minimal working Python integration for each measured engine. `summary.json` stores unrounded aggregates; `raw.jsonl` contains every prediction, including errors, and per-clip timing. `score.py` rejects missing or duplicate clips, mismatched hashes/labels, wrong audio format/SNR and invalid numeric fields.
