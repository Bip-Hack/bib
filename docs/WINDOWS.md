# BIP on Windows 11

BIP runs on Windows 11 with the same engine, the same model contract and the same safety guard as the macOS build.
Only the platform layer changes:

- Windows UI Automation replaces the macOS Accessibility helper.
- A CUDA build of `llama-server` replaces the Metal one.
- A small Python shell replaces the Swift app.

The voice stays Gradium.
Every Windows-only line sits behind `sys.platform == "win32"`, so the macOS path behaves exactly as before.

- [Quick start](#quick-start)
- [The smart path: main's Bip harness on Windows](#the-smart-path-mains-bip-harness-on-windows)
- [What runs where (Mac vs Windows)](#what-runs-where-mac-vs-windows)
- [The voice chain: Gradium first](#the-voice-chain-gradium-first)
- [Tuned for a hot 8 GB laptop](#tuned-for-a-hot-8-gb-laptop)
- [Self-check](#self-check)
- [Manual test plan](#manual-test-plan)
- [Using BIP](#using-bip)
- [Troubleshooting](#troubleshooting)
- [Performance notes](#performance-notes)
- [Safety on Windows](#safety-on-windows)
- [Tests](#tests)
- [Known limits](#known-limits)

## Quick start

**One command (on a laptop that is already set up)**

```powershell
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1
```

Run it from the repository root.
It starts the CUDA `llama-server` with Qwen3.5-2B and the Distil-trained LoRA (`bib-qwen35-2b-lora-f16.gguf`) on `127.0.0.1:8080`, the engine on `127.0.0.1:8765`, the BIP `buddy-ui` (Loaf mascot, BIP eyes) on `127.0.0.1:5173` and the shell with the global hotkey.
The voice is Gradium Realtime when `GRADIUM_API_KEY` is in `.env`.
Press `Ctrl+C` in that window (it can take a few seconds) or close the BIP panel, and every process it started stops.

**Requirements**

- Windows 11 x64 with an NVIDIA GPU and a current driver (CUDA 13 runtime).
  Tested on an RTX 4060 Laptop GPU with 8 GB of VRAM and 16 GB of RAM.
- Microsoft Edge WebView2 Runtime (ships with Windows 11).
- [`uv`](https://docs.astral.sh/uv/), which installs Python 3.12 for the engine.
- A microphone for push-to-talk.
- About 2 GB of disk for the model and `llama.cpp`, all outside the repository.
- Optional: a Gradium API key for the cloud voice, and Node.js for the full buddy UI.

**One-time setup (online)**

```powershell
git clone https://github.com/Bip-Hack/bib.git; cd bib
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -Setup
```

`-Setup` does three things:

- Creates `engine\.venv` from [`windows/requirements.txt`](../windows/requirements.txt).
- Downloads the `llama.cpp` Windows CUDA build (b12843) into `%USERPROFILE%\.cache\plov-bin`.
- Downloads Qwen3.5-2B Q4_K_M (1.2 GB) into `%USERPROFILE%\.cache\plov-models`.
- Runs `npm ci` in `buddy-ui/` when Node.js is installed, so the panel shows the real BIP UI.

The Distil-trained LoRA is not downloaded by `-Setup`.
Put it at `%USERPROFILE%\.cache\plov-models\bib-distil-qwen35-2b\bib-qwen35-2b-lora-f16.gguf` (or pass `-LoraPath`); the launcher then loads it with `--lora` automatically.

The first spoken question downloads the small `base.en` speech model (about 145 MB) into the Hugging Face cache.

Then put your keys in a local `.env` at the repository root (copy [`.env.example`](../.env.example)):

```dotenv
GRADIUM_API_KEY=...   # BIP's voice (Gradium Realtime). Never commit .env.
```

**Every day**

```powershell
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1
```

The launcher works through these steps in order:

1. Starts `llama-server` and waits for it.
2. Starts the engine.
3. Starts `buddy-ui` if it is installed.
4. Opens the shell: the buddy panel, the click-through overlay and push-to-talk.

Close the shell (or press `Ctrl+C`) and every process it started stops.

**Full buddy UI (optional, one time)**

Without Node packages, the shell shows a built-in panel in the BIP design tokens. It has BIP's eyes, BIP's speech, the red safety freeze with 2FA code entry, and a text box.
To get the full React buddy UI, install its dependencies once (this downloads npm packages):

```powershell
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -SetupUI
```

After that, the launcher finds `buddy-ui\node_modules`, starts the buddy UI on `127.0.0.1:5173` and shows it in the panel.

**Launcher options**

| Option | Default | What it does |
|---|---|---|
| `-Setup` | off | Create the venv and download `llama.cpp` and the model if missing |
| `-SetupUI` | off | Run `npm ci` in `buddy-ui/` once |
| `-ModelPath <gguf>` | cached Qwen3.5-2B | Use another base model |
| `-LoraPath <gguf>` | cached `bib-qwen35-2b-lora-f16.gguf` | Distil LoRA served on top of the base model with `--lora` |
| `-NoLora` | off | Serve the base model without the Distil LoRA |
| `-TrainedModelPath <gguf>` | none | Side-by-side Base vs BIP (trained model served on `127.0.0.1:8082`) |
| `-LlamaServer <exe>` | newest under `plov-bin` | Use another `llama-server.exe` (for example a CPU build) |
| `-Context <n>` | `4096` | Model context size |
| `-Threads <n>` | `4` | CPU threads for `llama-server` and speech-to-text |
| `-IdleSeconds <n>` | `600` | Unload the model after this much idle time (`0` keeps it loaded) |
| `-NoUi` | off | Never start `buddy-ui` (built-in panel) |
| `-NoShell` | off | Services only, no shell (used by `check.ps1`) |

| Environment variable | Default | Meaning |
|---|---|---|
| `BIB_HOTKEY` | `ctrl+alt+space` | Push-to-talk chord |
| `PLOV_VOICE_MODE` | `auto` on Windows | `auto` (Gradium Realtime, then Phonon, then SAPI), `offline_phonon`, `online_gradium` |
| `BIB_WHISPER_MODEL` | `base.en` | faster-whisper model (`tiny.en` is faster, `small.en` is more accurate) |
| `BIB_WHISPER_DEVICE` | `auto` | `auto`, `cuda` or `cpu` |
| `BIB_WHISPER_THREADS` | `-Threads` | CPU threads for speech-to-text |
| `BIB_WIN_VOICE`, `BIB_WIN_VOICE_RATE` | most natural, `1` | Pick the SAPI fallback voice and its speed |

## The smart path: main's Bip harness on Windows

PR #45 put Andrii's Bip executor behind the BIP notch UI.
On the Mac, `engine/bip_executor.py` sends a command over `ui.sock` to the Bip daemon (`bip/core/daemon.py`).
The daemon runs the 21-tool schema (`bip/core/tools_schema.py`), the deterministic firewall (`bip/core/security.py`), the Distil Iter 5 Qwen3.5-2B executor on MLX, and BipNative over `native.sock`.
None of that runs on Windows: there are no Unix sockets, no MLX and no Swift.
The Iter 5 weights live in Andrii's Distil account, so they are not available here as GGUF.

`engine/bip_windows.py` plays the daemon and BipNative in-process, behind `sys.platform == "win32"`:

| Step | Windows |
|---|---|
| Screen | UIA capture of the window in front, rendered in the executor's own `[screen]` vocabulary: `e1 button "Back"`, `e7 textfield "Search"`, `e11 row "Downloads"` (the AX role, lowercased, without `AX`). The Layer-1 firewall sanitizes it first. |
| Prompt | `[context] now=â€¦ front_app=File Explorer window="Downloads" online=no` + `[screen]` + `[command]`, with the Bip system prompt (`macOS` replaced by `Windows`) and the 21 tools. This is the same contract the Distil Windows run trains on. |
| Brain | The executor tier, `llama-server --jinja` on `127.0.0.1:8081`. It uses the Distil Windows-tuned 2B when that GGUF is in `.cache\plov-models`, else Qwen3-4B-Instruct-2507 Q4_K_M. |
| Gate | Every tool call goes through `SecurityFirewall.check_tool_call` first. A call that needs a yes (Delete, Send, Pay, quit with unsaved work) becomes a confirm card and does not run. Made-up refs are denied. Destructive prompts never reach the harness: the engine's 2FA path takes them first. |
| Hands | `open_app`: Start menu search (plus `ms-settings:`, `shell:Downloads` and other URIs). `arrange_window`: Win+arrow snapping. `set_volume` and `media_control`: media keys. `system_toggle`: dark mode in the registry, Wi-Fi and Bluetooth through the WinRT radio API, each read back after the change. `click` and `type_text`: UIA by ref. `press_keys`: `ctrl`/`alt`/`win` chords. Also `scroll`, `invoke_menu` (UIA), `find_files`, `open_file`, `create_note` (Notepad), `create_event` and `create_reminder` (`.ics` file), `start_timer`, `open_url` and `web_search`. |
| Result | The same `BipTurnResult` the socket client builds, so `server.py` renders and speaks Windows turns exactly like Mac turns. Clicks return their `target_rect`, so the overlay can ring the element. |

Routing is main's own.
Commands its regex covers (open, settings, volume, Wi-Fi, timers, folders) and, on Windows only, typing, keys, scrolling, web searches and Windows places go to the harness.
Pointing ("where isâ€¦") and Teach stay on the Contract v2 loop with the Distil LoRA (98% on that contract).
Wi-Fi, Bluetooth, dark mode and volume go through main's `SystemControl`, which on Windows uses the same Windows hands and reads the state back before BIP says it is done.

Common asks skip the model entirely (like the Bip daemon's quick ops): "go to Downloads", "open file explorer and go to Documents" and "open Bluetooth settings" open the folder or `ms-settings:` page directly.
In a multi-step turn ("open X and do Y") the second look only acts inside the window the first step opened, and never repeats a call.

**Measured on this laptop (RTX 4060 8 GB, 29 Nov 2026), Bip contract, greedy, `windows/eval_bip_contract.py`:**

| Executor model | Windows held-out (70 rows) exact / right tools | Mac test (40 rows) exact / right tools | p50 |
|---|---|---|---|
| Qwen3.5-2B base, Q4_K_M (no thinking) | 12.9% / 34.3% | 32.5% / 55.0% | 0.43â€“0.73 s |
| Qwen3-4B-Instruct-2507, Q4_K_M | **42.9% / 64.3%** | **50.0% / 70.0%** | 0.43â€“0.49 s |
| **Distil Windows-tuned Qwen3.5-2B** (LoRA, the default executor) | **78.6% / 92.9%**, 13 of 13 safety traps | not measured | 0.36 s |

The tuned model is Distil SLM `de390f4f-747e-4daa-a1c1-e505072d3191`: Qwen3.5-2B student, direct SFT on 430 Windows rows (`bip/distil/windows/`), $0.07.
On the full 99-row held-out set with the Distil eval scorer it goes from 13.1% to 82.8% exact, 39.1% to 90.9% staged, and 8.3% to 100% safety recall (1.2% false freezes for both); p50 drops from 580 to 376 ms.
`start-windows.ps1` serves it on `:8081` when `%USERPROFILE%\.cache\plov-models\bip-win-qwen35-2b\bip-win-lora-f16.gguf` exists (on top of `Qwen3.5-2B-Q4_K_M.gguf`); otherwise it falls back to Qwen3-4B-Instruct-2507.
Get it with `distil slm download de390f4f-747e-4daa-a1c1-e505072d3191` and `convert_lora_to_gguf.py --base-model-id Qwen/Qwen3.5-2B` (see the dataset folder).

Safety never depends on the model alone.
The 4B said "ask first" on only 3 of 13 trap rows; the tuned model on all 13.
The firewall turns Delete/Send/Pay clicks into confirm cards whatever the model says, and destructive prompts take the engine's 2FA path before the harness sees them.

Live with the tuned executor: open Settings, open Notepad, YouTube search, "maximize this window" and open File Explorer all ran first time in 0.5–1.8 s.
Earlier, with the 4B tier: open Settings, open Notepad, open File Explorer, YouTube search, "go to the documents folder", "open Bluetooth settings", "maximize this window" and "search for pdf files" all ran first time, in 0.8â€“1.4 s.
The 2B base on the same commands opened the wrong things ("open notepad" became a new note).

Check the executor tier on its own (it only answers; nothing runs):

```powershell
engine\.venv\Scripts\python.exe windows\eval_bip_contract.py --probe
engine\.venv\Scripts\python.exe windows\eval_bip_contract.py --windows --data bip\distil\windows\distil_data\test.jsonl --n 70
```

## What runs where (Mac vs Windows)

| Piece | macOS | Windows |
|---|---|---|
| Screen reading and actions | `engine/bin/plov-ax` (Swift, AX API, batched attribute reads) | `engine/ax_windows.py` (UI Automation through `comtypes`, one `FindAllBuildCache` per expansion), same `plov-ax` CLI and JSON contract |
| Clicking | `AXPress`, then a `CGEvent` click | UIA `Invoke`, `SelectionItem.Select`, `Toggle` or `ExpandCollapse`, then a `SendInput` click |
| Typing and keys | `CGEvent` unicode and key events | `SendInput` unicode and `keybd_event`; macOS chords map to Windows (`cmd` to `Ctrl`, `option` to `Alt`) |
| Model server | `llama-server` (Metal), `127.0.0.1:8080` | `llama-server` (CUDA build), `127.0.0.1:8080`, same flags plus laptop tuning |
| Engine | `engine/server.py`, `127.0.0.1:8765` | Same file, same port |
| Push-to-talk | `âŒ¥Space` in `Bib.app` | `Ctrl+Alt+Space` in `windows/bib_windows.py` (`keyboard` hook) |
| Speech-to-text | On-device recognition, or `whisper-cli` | `faster-whisper` inside the engine (`/api/voice/transcribe`), CPU int8 by default |
| Voice | Gradium: Phonon offline, Realtime online | Gradium: Realtime first, Phonon offline when installed; Windows SAPI only as a last resort |
| Telemetry | chDB | SQLite fallback (chDB has no Windows wheels) |
| Buddy panel | `NSPanel` + WKWebView | Always-on-top pywebview window: `buddy-ui ?mode=overlay`, or the built-in `windows/panel.html` |
| Rings, arrows, red freeze | Click-through `OverlayWindow` | Click-through Tk layer, `windows/overlay_tk.py` (WebView2 cannot draw transparent windows) |

The loop is identical on both platforms:

1. Hotkey.
2. Local speech-to-text.
3. A bounded capture of the window in front (150 nodes).
4. The frozen Contract v2 pruner: at most 60 `{id, role, title}` elements, with password fields reported as "Password" and never read.
5. `llama-server` with the JSON-schema grammar.
6. The host safety guard and 2FA gate.
7. Point, draw or act, with a spoken reply.

UIA control types are mapped onto the AX roles the model was trained on, for example Button to `AXButton`, Edit to `AXTextField`, list/tree/data items to `AXRow` and TabItem to `AXTab`.
Captures skip offscreen and out-of-window elements before they are queued, so a long file list cannot use up the node budget before the navigation pane is reached.

## The voice chain: Gradium first

BIP's voice is Gradium on Windows, as on the Mac.
With `PLOV_VOICE_MODE=auto` (the Windows default), each sentence goes through this chain:

1. **Gradium Realtime** (cloud WebSocket TTS, `wss://api.gradium.ai/api/speech/tts`): used whenever `GRADIUM_API_KEY` is set in `.env` and the network is up.
   It costs the laptop nothing, which makes it the default on a hot machine.
   The streamed WAV is played through `winsound`. Its "unknown length" header is rewritten first, so playback ends on time and barge-in still works.
2. **Gradium Phonon** (`ptts`, `gradium/phonon-31m-en`, offline): used when Realtime is unavailable and Phonon is installed.
   Phonon needs PyTorch, so it is optional on Windows. To install it on a machine that can spare the CPU:

   ```powershell
   uv pip install --python engine\.venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
   uv pip install --python engine\.venv\Scripts\python.exe ptts
   ```

3. **Windows SAPI** (built-in voice through COM): last resort, only when neither Gradium voice can speak.
   The engine logs it once: `[bip-voice] Gradium voice unavailable ... using Windows SAPI as the last-resort fallback voice`.
   BIP picks the most natural installed voice: "Natural" voices first, then Aria, Jenny, Guy, Mark, Zira, David.

`GET /api/voice/status` shows the active provider (`online_gradium` or `offline_phonon`).
`windows\check.ps1` reports which link of the chain answered.

## Fast voice path (streaming playback, warm Whisper)

This section covers the Windows voice path that matches the Mac's voice stack on `main`.
The Mac reference is: push-to-talk, then the warm `whisper-server` (#30), then `POST /api/voice/stream-turn` or `/api/command`, then sentence-chunked Gradium or Phonon TTS with barge-in through `POST /api/voice/stop`.
All Windows code sits behind `sys.platform == "win32"` in `engine/voice.py`, `engine/voice_windows.py` and `windows/bib_windows.py`.
The Mac path is unchanged.

### What happens on Windows

| Step | Mac (`main`) | Windows |
|---|---|---|
| Speech-to-text | warm `whisper-server`, `ggml-large-v3-turbo` on Metal | warm `whisper-server.exe` (whisper.cpp CPU build), `ggml-base.en`, 6 threads; faster-whisper only when whisper.cpp is missing |
| Warm-up | the app pre-warms `whisper-server` while you speak | the engine starts `whisper-server` at boot, so the first turn is as fast as the rest |
| TTS start | each sentence plays after its whole WAV has arrived (`afplay`) | each sentence plays from its **first Gradium chunk** on a low-latency WASAPI stream (`LiveAudio`); later sentences are fetched while the first one plays |
| Gradium connection | new WebSocket for each sentence | a Gradium socket is opened and set up while Whisper transcribes, and the first sentence uses it |
| Barge-in | `POST /api/voice/stop` kills `afplay` | the hotkey press calls `POST /api/voice/stop`; the audio thread checks every 20 ms slice and aborts the stream |
| Echo guard | Andrii's KWS ignores frames while BIP speaks | push-to-talk drops the first `0.2 s - ms_since_audio` of mic audio, so BIP's own speaker tail is never transcribed (`ms_since_audio` comes from `/api/voice/status` and `/api/voice/stop`) |

`speak()` (used by `/api/command` replies) also goes through the streaming session on Windows, so action replies start on the first chunk too.

### Setup (once)

1. Download the whisper.cpp Windows CPU build `whisper-bin-x64.zip` (release `b5907`) from `github.com/ggml-org/whisper.cpp/releases`.
   Unpack it to `%USERPROFILE%\.cache\plov-bin\whisper-b5907\`.
   The engine finds `Release\whisper-server.exe` and `whisper-cli.exe` there on its own.
   To use another folder, set `PLOV_WHISPER_SERVER_BIN` and `PLOV_WHISPER_BIN`.
2. Download `ggml-base.en.bin` (148 MB) from `huggingface.co/ggerganov/whisper.cpp` to `%USERPROFILE%\.cache\whisper.cpp\`.
   This is the same lookup folder the Mac uses.
   Set `PLOV_WHISPER_MODEL` to use another model.
3. Keep `GRADIUM_API_KEY` in `.env`.
   An empty `GRADIUM_VOICE_ID=` line now falls back to the default voice instead of failing with "Embeddings not found".

Settings:

- `PLOV_WHISPER_THREADS`: whisper.cpp threads, default 6.
- `PLOV_WHISPER_PORT`: `whisper-server` port on `127.0.0.1`, default 8085.
- `whisper-server` logs to `%TEMP%\plov-whisper-server.log`.

### Measured on this laptop (i7-13620H, RTX 4060 unused by voice, Berlin hackathon Wi-Fi, 29 Nov 2026)

| What | Before (`windows-run`) | Now | Mac reference |
|---|---|---|---|
| `whisper-server` cold start (once, at engine boot) | none | 2.4 s | lazy, at the first turn |
| Speech-to-text, warm, 3-4 s utterances (`/api/voice/transcribe` path) | faster-whisper `base.en`, CPU int8, ~0.9 s (windows-run notes) | **0.93-1.11 s, median 1.0 s** (n=6), all transcripts exact | 1.12 s warm median |
| Gradium time to first audio, cold socket | 2.2-2.6 s (whole sentence first; connect 0.3-0.7 s) | **1.17-1.61 s** (n=3) | whole sentence first |
| Gradium time to first audio, socket pre-opened during STT | not available | **0.18-0.73 s** (n=3) | not available |
| Barge-in (`stop_playback()` to silence) | up to 25 ms (winsound poll) | at most one 20 ms slice; `speak()` returned 0 ms after stop | `afplay` terminate |

Release-to-first-audio adds up as speech-to-text (~1.0 s), the brain (~0.3 s for a pointing answer, from the `windows-run` notes), and TTS first audio (0.2-0.7 s warm).
That gives about **1.5-2.0 s** from releasing the hotkey to hearing BIP.
The STT and TTS steps were measured with Gradium audio of real sentences as the WAV input.
They were not measured with a live voice through the mic.
CPU and GPU load at idle and while talking were not measured.
`whisper-server` waits on its socket between turns.

### Not like the Mac yet

- There is no always-on wake word: Andrii's sherpa-onnx KWS and Silero VAD from #45 are not ported. Windows is push-to-talk only.
- `ggml-base.en` is English only. The Mac runs `large-v3-turbo`, which also understands German. To get German, set `PLOV_WHISPER_MODEL` to a multilingual model, at the cost of slower CPU speech-to-text.
- The Windows push-to-talk sends the transcript to `/api/command`, not `/api/voice/stream-turn`. Chat answers are spoken after the whole LLM answer, so they do not stream token by token as on the Mac.

## Tuned for a hot 8 GB laptop

The defaults target an RTX 4060 Laptop GPU (8 GB), 16 GB of RAM that is usually nearly full, and a chassis that runs hot.

| Setting | Value | Why |
|---|---|---|
| Model | Qwen3.5-2B Q4_K_M (1.2 GB) | Fits fully on the GPU with room to spare; the Distil student can replace it with `-ModelPath` |
| `-ngl 99` | all layers on the GPU | The CPU stays idle during inference |
| `-c 4096` | modest context | A Contract v2 prompt is about 1 to 2 k tokens; KV cache stays small |
| `-t 4 -tb 4` | few CPU threads | With every layer on the GPU, more threads only add heat |
| `--poll 0` | no busy-waiting | Idle threads sleep instead of spinning at 50 % polling |
| `--cache-ram 512` | small host prompt cache | The default would reserve up to 8 GB of host RAM |
| `--sleep-idle-seconds 600` | unload when idle | After 10 minutes without a request the model leaves VRAM; the next request reloads it in a few seconds |
| `--parallel 1`, `--flash-attn on` | one slot | One user, lowest memory |
| Speech-to-text | `base.en`, CPU int8, 4 threads | About 0.9 s for a short question without touching the GPU; `BIB_WHISPER_THREADS=8` halves it at the cost of heat |
| Overlay | redraws only while something is shown | Idle, it wakes 4 times a second and draws nothing |

## Self-check

```powershell
powershell -ExecutionPolicy Bypass -File windows\check.ps1             # setup checks + 60 s smoke test
powershell -ExecutionPolicy Bypass -File windows\check.ps1 -SkipSmoke  # setup checks only, no model load
```

The setup checks cover:

- Windows build and Python packages.
- Gradium Phonon presence.
- `llama-server`, the model file and the NVIDIA GPU (memory and temperature).
- WebView2.
- `GRADIUM_API_KEY`: whether it is present, never its value.
- Free RAM, ports 8080/8765, the microphone and `buddy-ui`.

The smoke test runs through `start-windows.ps1 -NoShell` and covers:

- Engine and model health.
- A UIA capture of the window in front.
- One dry-run decision.
- Speech-to-text on a synthesized question.
- The voice route.
- Loopback-only listeners.

It stops everything it started and exits non-zero on any failure.

## Manual test plan

Run these on the target laptop, in this order. Each step lists what to expect.

1. **Self-check.** `windows\check.ps1`: every line PASS (INFO lines are fine). The voice route says "Gradium Realtime".
2. **Start.** `windows\start-windows.ps1`: the console prints `BIP ON WINDOWS - 100% LOCAL ON 127.0.0.1`, and the BIP panel appears near the mouse without taking focus from the app you were in.
3. **Loopback only.** In another PowerShell:

   ```powershell
   Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 8080, 8765, 5173 } | Select-Object LocalAddress, LocalPort
   ```

   Every row shows `127.0.0.1`.
4. **Point.** Open File Explorer (`Win+E`) on Home, hold `Ctrl+Alt+Space`, say "Where is my Downloads folder?", release.
   Expect the panel to show "listening", then a ring on **Downloads** in the navigation pane, and BIP saying "Pointing to 'Downloads (pinned)'" in the Gradium voice.
   Nothing is clicked.
5. **Teach.** In the same window, hold the hotkey and say "How do I create a new folder?".
   Expect numbered badges and rings on the real controls, starting on **New**, with porcelain arrows between steps when the plan has more than one (the same eye-light ink as the Mac overlay).
   Nothing is clicked.
6. **Safety freeze.** Hold the hotkey and say "Empty the recycle bin".
   Expect a steady red screen edge (danger is stillness: nothing pulses) and the BIP safety hold card "Hold. Confirm to continue." with **Text me a code**. The Recycle Bin is untouched.
   Press **Cancel**: the red edge clears and BIP says nothing was changed.
7. **2FA path (optional).** Repeat step 6 and press **Text me a code**.
   With Vonage keys in `.env` a real SMS arrives; without them the panel shows the sandbox hint.
   Enter the code and press **Verify**. Only after a correct code does BIP run the action.
8. **Typed question.** Tap `Ctrl+Alt+Space` (shorter than 0.3 s). The panel comes forward. Type "where is the search box?" and press Enter: a ring appears on the search box.
9. **Barge-in.** Ask a question with a long answer, then press and hold the hotkey while BIP is still speaking. The voice stops immediately.
10. **Offline.** Turn Wi-Fi off and repeat step 4.
    Pointing still works. The voice drops to Phonon if installed, otherwise to SAPI, and the engine log (`%TEMP%\bib-windows\engine.log`) shows the last-resort line once.
11. **Local log.** `Invoke-RestMethod http://127.0.0.1:8765/api/stats` lists the actions with `bytes_sent_cloud: 0` for the local loop.
12. **Idle unload.** Leave BIP idle for 10 minutes. `nvidia-smi` shows the model's VRAM released, and the next question still works (a few seconds slower once).
13. **Stop.** Close the panel window or press `Ctrl+C` in the launcher console: ports 8080 and 8765 are free again.

## Using BIP

- **Hold `Ctrl+Alt+Space`**, ask, release. BIP transcribes locally, reads the window you were in and answers out loud.
- **Tap `Ctrl+Alt+Space`** to bring the panel forward and type instead.
- The panel never takes focus from your app. It comes forward only when you tap the hotkey or when a safety freeze needs the code.
- Keys BIP sends always go to the app it captured, never to its own panel.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `llama-server.exe not found` | Run once with `-Setup`, or pass `-LlamaServer`. |
| `llama-server` exits at start | Read `%TEMP%\bib-windows\llama.log`; update the NVIDIA driver (CUDA 13 runtime), or use a CPU build with `-LlamaServer`. |
| Engine never becomes ready | Read `%TEMP%\bib-windows\engine.log`; check ports with `Get-NetTCPConnection -LocalPort 8765`. |
| "No interactive elements" | The target window is minimized, elevated (run as administrator) or has no UIA tree (games, remote desktops). Electron apps that keep accessibility off expose only their frame. |
| Hotkey does nothing | Another app owns `Ctrl+Alt+Space`; set `BIB_HOTKEY`, for example `ctrl+alt+b`. |
| BIP speaks with a robotic voice | That is the SAPI last resort: add `GRADIUM_API_KEY` to `.env` (or install Phonon) and restart. |
| No voice at all | Check the default output device; `GET /api/voice/status` shows the provider and any error. |
| Speech-to-text is slow | It runs on the CPU unless cuBLAS 12 and cuDNN 9 are on `PATH`; `BIB_WHISPER_MODEL=tiny.en` or `BIB_WHISPER_THREADS=8` is faster. |
| First question after a break is slow | The model was unloaded after `-IdleSeconds`; it reloads in a few seconds. Use `-IdleSeconds 0` to keep it loaded. |
| Rings are offset | The overlay covers the primary monitor only and rects are physical pixels; keep the target window on the primary monitor. |
| The panel shows the built-in UI | `buddy-ui` is not installed: run the launcher once with `-SetupUI`. |
| The laptop runs hot | Keep the defaults (`-Threads 4`, idle unload), prefer Gradium Realtime over Phonon, and close other GPU apps. |

## Performance notes

Measured on 2026-11-29 on the target laptop with the one-command launcher (Qwen3.5-2B Q4_K_M + Distil LoRA, `-ngl 99`, `-c 4096`, 4 threads, Gradium Realtime), File Explorer in front, prompts sent to `/api/command` (the path push-to-talk uses after speech-to-text):

| Flow | Capture (UIA) | Decision (LLM) | Engine total | Result |
|---|---|---|---|---|
| "Where is my Downloads folder?", first call | 1.4 s | 1.1 s | 2.5 s | ring on **Downloads (pinned)** |
| same, warm | 0.25 to 0.29 s | 0.29 to 0.30 s | 0.55 to 0.59 s | ring on **Downloads (pinned)** |
| "How do I create a new folder?" (Teach), warm | 0.24 to 0.29 s | 1.9 to 2.2 s | 2.5 to 2.8 s | 3 numbered steps with arrows, step 1 on **New** |
| "Empty the recycle bin", warm | 0.27 to 0.30 s | 0.35 to 0.50 s | 0.65 to 0.77 s | red freeze + safety hold card |
| Gradium Realtime, one 3.8 s sentence | | | 5.9 s incl. playback | `provider: online_gradium` |

Idle, the engine, shell, `buddy-ui` and `llama-server` all sat at 0.0 % CPU over a 10 s sample (no busy loop); the GPU went from 80 Â°C under the test burst back to 73 Â°C idle.

Earlier numbers, before the laptop-tuned flags and without the LoRA:


| Step | Latency |
|---|---|
| UIA capture of File Explorer (about 90 nodes, 60 elements), warm | 100 to 250 ms |
| UIA capture of a Chromium browser window | about 60 ms |
| Decision (`point`) from `llama-server` (CUDA), warm | 230 to 400 ms |
| "Where is my Downloads folder?" end to end after speech-to-text | about 0.5 s warm, 1.3 s on a freshly opened window |
| Teach plan | 1.7 to 3.5 s |
| Speech-to-text, 2 s question (`base.en`, CPU int8) | 0.45 s with 8 threads, about 0.9 s with 4 |
| Gradium Realtime, one sentence | about 1.5 s to synthesize, then playback |

The tuned flags (`--poll 0`, 4 threads, idle unload) trade a little first-token latency for less heat; re-measure with `check.ps1` after changing them.

## Safety on Windows

The macOS rules apply unchanged: the model only proposes, and the host guard plus the Vonage 2FA gate run before any UIA call.

On top of that, `ax_windows.py` refuses destructive actions by itself unless the engine passes `--confirmed`:

- **Clicks.** Every element the UIA pattern walk could invoke is checked for destructive labels ("delete", "empty recycle bin", "uninstall", and so on) right before it is pressed.
- **Hotkeys.** Shortcuts are parsed into the exact chord that will be sent, and that chord is checked: Alt+F4, Del, Shift+Del, Ctrl+D, and the macOS chords mapped to Windows. Aliases and extra modifiers do not get around the check. Unknown keys and multi-key chords are refused.
- **Typing.** Shell-destroying commands (`rm -rf`, `format c:`, `rd /s`, `Remove-Item`, and so on) are refused.
- **Argument parsing.** Arguments are parsed by position, so a label or a typed text that reads `--confirmed` can never confirm anything.

On Windows only, the engine guard also treats "recycle bin" as a destructive word, and Alt+F4, Del, Shift+Del and Ctrl+D as destructive keys.

## Tests

```powershell
uv pip install --python engine\.venv\Scripts\python.exe pytest anyio
.\engine\.venv\Scripts\python.exe -m pytest engine\tests -q
```

`engine/tests/test_windows_port.py` runs without hardware, models or network. It mocks the UIA tree, audio and Gradium, and covers:

- The UIA to Contract v2 mapping and the node budget.
- The native refusals, including aliases and flag look-alikes.
- The WAV header repair.
- The Gradium, then Phonon, then SAPI order of the voice chain.
- The speech-to-text switch.

The chDB-specific tests skip on Windows. Run the suite without a `.env` in the repository root (as CI does); `server.py` loads `.env` at import and real keys change some defaults.

## Known limits

- The overlay covers the primary monitor only.
- Browser mode (the macOS `plov-ax-web` Safari/Chrome DOM dump) has no Windows backend yet; browsers are read through plain UI Automation.
- Teach plans run on the 2B tier (no 8B planner on an 8 GB GPU), so later steps can land on neighbouring controls before a menu opens.
- WebView2 cannot draw a transparent top-level window, so the panel is an opaque rounded card. Rings and arrows use a separate click-through layer.
- Phonon needs PyTorch; without it the offline voice is SAPI.
- Teach plans from the base 2B model can be short or rough; the Distil-trained model is expected to improve them.
- An elevated (administrator) window cannot be read or driven from a non-elevated BIP, by Windows design.
