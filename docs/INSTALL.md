# Installing Bip from a fresh clone

Git holds the code. The models and the prebuilt app live in two GitHub Releases of this repo, and one script
downloads them, checks them and puts each file where the code looks for it:

| Release | What it holds |
|---|---|
| [`runtime-2026-11-29`](https://github.com/B0yko/bip/releases/tag/runtime-2026-11-29) | prebuilt `Bip.app` + `BipOverlay`, the third-party models (Whisper, the wake word model, Phonon TTS, the Qwen3 chat model) |
| [`models-iter5`](https://github.com/B0yko/bip/releases/tag/models-iter5) | the distilled Bip tool-calling models (fused MLX + LoRA adapters) and the voice pack |

## Requirements

- A Mac with Apple Silicon (M1 or later). MLX does not run on Intel Macs.
- macOS 15 or later (`LSMinimumSystemVersion` 15.0). The release build came from macOS 26.6.2 with Xcode 27.2 and Swift 6.4.2.
- RAM: 16 GB recommended. Everything loaded at once (Whisper, the Distil 2B Q8, the chat model, Phonon) takes about 7 GB.
- Disk: about 6.5 GB for a full install, about 4 GB with `--minimal`. Allow 2.5 GB more while the archives
  unpack (each archive is deleted once it is extracted).
- Tools: `git`, [`uv`](https://docs.astral.sh/uv/) (it fetches Python 3.12), an authenticated
  [`gh`](https://cli.github.com/) (`gh auth login`; the repo is private), and Xcode or the Command Line Tools if you
  build the app yourself.

## One command

```bash
git clone https://github.com/B0yko/bip.git && cd bip
make setup && scripts/fetch_release_assets.sh --app --smoke
```

- `make setup`: creates `.venv` (Python 3.12) and installs the pinned packages from `pyproject.toml`.
- `scripts/fetch_release_assets.sh`: downloads every asset, checks its sha256 against the release's SHA256SUMS
  file, joins split parts, extracts, and prints a table of what is installed. Running it again skips every asset
  whose installed sha256 stamp (`models/.bip-assets/`) still matches, so it is safe to re-run after a failure or an
  interruption.
- `--app`: also installs the prebuilt app (`dist/Bip.app` and `overlay/.build/release/BipOverlay`).
- `--smoke`: then loads every installed model offline (Whisper with its processor, the wake word spotter, Phonon
  with one synthesized line, the voice pack manifest, the Distil model that `core/mlx_brain.py` would pick, the
  chat model) and prints one line per model with its load time.
- `--minimal`: only the shipped path: Distil 2B Q8, Whisper and its processor, the wake word model, Phonon and
  the voice pack. No chat model (questions and jokes then use canned lines) and no Q4 build.
- `--adapters`: also fetches the LoRA adapters into `models/adapters/`. They are training artifacts and the app does
  not load them; fuse one with `distil/merge_and_convert_mlx.py` (see the `models-iter5` release notes).
- `--keep-downloads`: keeps the verified archives in `models/.downloads/<tag>/`.
- Without `gh`: set `GITHUB_TOKEN` (a token with read access to the repo) and the script uses `curl` and `python3`.

Exit codes: `0` everything required installed and verified, `3` a required component is missing (the table says
which; usually a release that is still uploading: re-run later), `1` a download, checksum, extraction or smoke step
failed, `2` a bad flag.

Then run the checks and start Bip:

```bash
make check                                   # secret scan + the test suite
open dist/Bip.app --args --app               # or build and install your own: scripts/install_bip_app.sh
scripts/run_bip_stage.sh --check             # preflight of app, overlay, venv, models and voice pack
```

## What lands where

| Component | Path | Read by | Size |
|---|---|---|---|
| Distil iter5 Qwen3.5-2B, MLX Q8 (default) | `models/distil_iter5_qwen35_2b/mlx/q8-g64/` | `core/mlx_brain.py` (`DEFAULT_DISTIL_MODEL_CANDIDATES` #1), `BipNative` | 2.0 GB |
| Distil iter5 Qwen3.5-2B, MLX Q4 (full install only) | `models/distil_iter5_qwen35_2b/mlx/q4-g64/` | select with `BIP_MODEL_DIR=models/distil_iter5_qwen35_2b/mlx/q4-g64` | 1.1 GB |
| Whisper large-v3-turbo (MLX) + tokenizer files | `models/whisper-large-v3-turbo/` | `core/voice.py` `OfflineSTT` (needs `weights.safetensors` and `tokenizer.json`) | 1.6 GB |
| Whisper processor | `models/whisper-large-v3-turbo-processor/` | `core/voice.py` (`WhisperProcessor`, offline) | 4 MB |
| Wake word model (sherpa-onnx KWS) + `keywords.txt` | `models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/` | `core/voice.py` `WakeWordEngine.from_local_models` | 39 MB |
| Phonon TTS (`gradium/phonon-31m-en`, `gradium/phonon-voices`, the revisions `ptts` 0.7.1 pins) | `${HF_HUB_CACHE:-~/.cache/huggingface/hub}` | `ptts` (Tier 2 offline voice) | 250 MB |
| Chat model Qwen3-4B 4bit (full install only) | `models/chat/qwen3-4b-4bit/` | `core/chat_brain.py` | 2.3 GB |
| Voice pack (233 WAV + manifest) | `assets/voice_pack/CUBXfiuKCI89YAL4/` | `core/voice.py` Tier 1 | 58 MB |
| LoRA adapters (`--adapters` only) | `models/adapters/` | `distil/merge_and_convert_mlx.py` | 0.06-0.36 GB each |
| Bip.app (`--app`) | `dist/Bip.app` | you (`open dist/Bip.app --args --app`) | 1.4 MB |
| BipOverlay (`--app`) | `overlay/.build/release/BipOverlay` | started by `Bip.app` from the repo root | 3 MB |

Silero VAD needs no download: its weights ship inside the `silero-vad` package that `make setup` installs.

Not included: the custom Phonon voice embedding `models/voices/CUBXfiuKCI89YAL4.safetensors`. Gradium's terms do
not allow redistributing it. Without it the pre-rendered voice pack still speaks every canned line, and dynamic
lines use the Phonon catalog voice "Micah". With your own Gradium key:
`GRADIUM_API_KEY=... .venv/bin/python scripts/prerecord_voice_pack.py --download-ptts-voice`.

## The app and its permissions

- The prebuilt app has an ad hoc signature (no Developer ID, not notarized). `--app` writes your clone's path into
  `dist/Bip.app/Contents/Info.plist` (`BipProjectRoot`; otherwise the app falls back to `BIP_ROOT`, then
  `~/Projects/bip`), re-signs it ad hoc with `scripts/bip_app.entitlements` and removes the quarantine flag.
  If Gatekeeper still blocks it: `xattr -dr com.apple.quarantine dist/Bip.app`.
- For a stable signature (the permissions you grant survive rebuilds), build it yourself:
  `scripts/install_bip_app.sh` signs with a local code-signing identity named `BipDevSign` and installs to
  `/Applications/Bip.app`; `--allow-adhoc` if you have no such identity, `--dest <path>` to install elsewhere.
- Bip asks for Microphone, Accessibility, Screen Recording and Automation (Apple Events), and for Reminders and
  Calendars when you use them. Grant them to Bip in System Settings > Privacy & Security. An ad hoc signature
  changes with every rebuild, so macOS may ask again after a rebuild.
- Start the app with `open`, never from an SSH shell: TCC then attributes Bip to `sshd` and every Apple Event and
  synthetic key press is refused (see `docs/DEPLOY.md`).

## Offline install

Every model runs offline once installed (`HF_HUB_OFFLINE=1` is set by the code). To install on a Mac without
GitHub access, download the assets of both releases into one folder on a connected machine:

```bash
mkdir bip-assets && cd bip-assets
gh release download runtime-2026-11-29 -R B0yko/bip
gh release download models-iter5 -R B0yko/bip
```

Copy the folder over, then in the clone: `scripts/fetch_release_assets.sh --from /path/to/bip-assets --app`.
The same sha256 checks apply. `make setup` needs the Python packages: run it while online, or point `uv` at a
local wheel cache.

To join the split chat archive by hand: `cat bip-model-chat-qwen3-4b-4bit.tar.part-* > bip-model-chat-qwen3-4b-4bit.tar`,
check it with `shasum -a 256 -c SHA256SUMS-runtime.txt --ignore-missing`, then `tar -xf bip-model-chat-qwen3-4b-4bit.tar`
at the repo root.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `need an authenticated gh` | `gh auth login`, or export `GITHUB_TOKEN`, or use `--from DIR` |
| `release ... not found` | No access to the private repo with this account or token |
| `sha256 mismatch for X` | The bad download is deleted; re-run. A second mismatch means the asset changed upstream: get the current script with `git pull` |
| Exit 3, `MISSING (release models-iter5 not ready)` | The release is still uploading or the asset name changed; re-run later. The script matches its assets by name (`*voice*pack*`, `bip-mlx-iter<N>-<model>-<quant>.tar`) |
| `only N GB free` | Free disk space; `--minimal` needs about 4 GB |
| Smoke `Whisper ... local bundle not picked up` | `models/whisper-large-v3-turbo/` lacks `weights.safetensors` or `tokenizer.json`: delete `models/.bip-assets/bip-model-whisper-large-v3-turbo.tar.sha256` and re-run |
| Smoke `Phonon ... not in hf://gradium/...` | `ptts` was upgraded and pins another revision; download it once online (`.venv/bin/python -c 'import ptts; ptts.TTS(lang="en")'`) |
| Bip.app starts but the overlay is missing | `overlay/.build/release/BipOverlay` is absent: re-run with `--app`, or `cd overlay && swift build -c release` |
| No microphone input, no prompt | The signature lost its entitlements: re-run with `--app`, or rebuild with `scripts/install_bip_app.sh` |
| An asset is half-installed after a crash | Delete its stamp in `models/.bip-assets/` and re-run; the script re-extracts it |
