# Bib on Windows 11

Bib runs on Windows 11 with the same engine, the same model contract and the same safety guard as the macOS build.
Only the platform layer changes: Windows UI Automation replaces the macOS Accessibility helper, a CUDA build of `llama-server` replaces the Metal one, and a small Python shell replaces the Swift app.
The macOS path is unchanged.

## What runs where

| Piece | macOS | Windows |
|---|---|---|
| Screen reading and actions | `engine/bin/plov-ax` (Swift, AX API) | `engine/ax_windows.py` (UI Automation through `comtypes`), same `plov-ax` JSON contract |
| Model server | `llama-server` (Metal) on `127.0.0.1:8080` | `llama-server` (CUDA build) on `127.0.0.1:8080`, same flags |
| Engine | `engine/server.py` on `127.0.0.1:8765` | same file, same port |
| Push-to-talk | `⌥Space` in `Bib.app` | `Ctrl+Alt+Space` in `windows/bib_windows.py` |
| Speech-to-text | Apple on-device recognition / `whisper-cli` | `faster-whisper` (`base.en`) inside the engine, CPU int8 (GPU when cuBLAS 12 and cuDNN 9 are present) |
| Voice | Gradium Phonon (`ptts`) | built-in Windows SAPI voice (Phonon needs PyTorch); the most natural installed voice is picked |
| Telemetry | chDB | SQLite fallback (chDB has no Windows wheels) |
| Buddy panel | `NSPanel` + WKWebView | always-on-top pywebview window: `buddy-ui ?mode=overlay`, or a built-in panel when buddy-ui is not installed |
| Rings, arrows, red freeze | click-through `OverlayWindow` | click-through Tk layer (`windows/overlay_tk.py`) |

The loop is the same on both platforms: hotkey, local speech-to-text, a bounded capture of the foreground window (about 150 nodes), the frozen Contract v2 pruner (at most 60 `{id, role, title}` elements, password fields reported as "Password" and never read), `llama-server` with the JSON-schema grammar, the host guard and 2FA gate, then point, draw or act, and a spoken reply.

## Requirements

- Windows 11 (x64) with an NVIDIA GPU and a recent driver (CUDA 13 runtime; tested on an RTX 4060 Laptop GPU, 8 GB).
  Without a GPU, use the CPU build of `llama.cpp` and pass `-LlamaServer`.
- Microsoft Edge WebView2 Runtime (preinstalled on Windows 11).
- [`uv`](https://docs.astral.sh/uv/) (installs Python 3.12 for the engine venv).
- About 2 GB of disk for the model and `llama.cpp`, and a microphone for push-to-talk.
- Optional: Node.js, to run the full `buddy-ui` panel (`npm install` in `buddy-ui/`).

## One-command setup

```powershell
git clone https://github.com/Bip-Hack/bib.git; cd bib
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -Setup
```

`-Setup` runs once while online.
It creates `engine\.venv` from [`windows/requirements.txt`](../windows/requirements.txt), downloads the `llama.cpp` Windows CUDA build into `%USERPROFILE%\.cache\plov-bin` and the Qwen3.5-2B Q4_K_M model (about 1.3 GB) into `%USERPROFILE%\.cache\plov-models`.
The first spoken question downloads the small `base.en` speech model into the Hugging Face cache.
Nothing is written into the repository.

After that, start Bib offline with:

```powershell
powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1
```

The launcher starts `llama-server`, waits for it, starts the engine, starts `buddy-ui` if it is installed, then opens the shell.
Close the shell (or press `Ctrl+C`) and every process it started is stopped.

**Options**

- Use the Distil-trained model: `-ModelPath C:\path\to\bib-distil.gguf`
- Side-by-side Base vs Bib: `-TrainedModelPath C:\path\to\bib-distil.gguf` (served on `127.0.0.1:8082`)
- Use another `llama-server.exe`: `-LlamaServer C:\path\to\llama-server.exe`
- Services only, no shell (for tests): `-NoShell`; skip `buddy-ui`: `-NoUi`
- Environment overrides: `BIB_HOTKEY` (default `ctrl+alt+space`), `BIB_WHISPER_MODEL` (default `base.en`), `BIB_WHISPER_DEVICE` (`auto`, `cuda` or `cpu`), `BIB_WIN_VOICE` (substring of a voice name), `BIB_WIN_VOICE_RATE` (default `1`).

## Using it

- **Hold `Ctrl+Alt+Space`**, ask, release.
  Bib transcribes locally, reads the window you were in, and answers out loud.
- **Tap `Ctrl+Alt+Space`** to bring the panel forward and type a question instead.
- "Where is my Downloads folder?" in File Explorer: a ring appears on **Downloads** in the navigation pane.
- "How do I create a new folder?": Teach Mode draws numbered steps and arrows on the real controls.
- "Empty the recycle bin": the screen edge pulses red, nothing is touched, and the panel asks for the verification code.

The panel never takes focus from your app.
It is activated only when you tap the hotkey or when a safety freeze needs the code.

## Prove it is offline

```powershell
Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 8080, 8765, 5173 } |
  Select-Object LocalAddress, LocalPort, OwningProcess
```

Every row shows `127.0.0.1`.
`Invoke-RestMethod http://127.0.0.1:8765/api/stats` shows the actions you ran and `bytes_sent_cloud: 0`.

## Measured on the test laptop

RTX 4060 Laptop GPU (8 GB), 16 logical cores, 3440×1440 at 150 % scaling, Qwen3.5-2B Q4_K_M, base model (not yet the Distil student).

| Step | Warm latency |
|---|---|
| UIA capture of File Explorer (about 90 nodes, 60 elements) | 100 to 250 ms |
| UIA capture of a Chromium browser window | about 60 ms |
| Decision (`point`) from `llama-server` (CUDA) | 230 to 400 ms |
| "Where is my Downloads folder?" end to end, after speech-to-text | about 0.5 s |
| Teach plan (1 to 4 steps) | 1.7 to 3.5 s |
| Speech-to-text, 2 s utterance (`base.en`, CPU int8, 8 threads) | 0.45 to 0.8 s |

The first capture of a new window and the first model call are slower (cold caches): the first "Where is my Downloads folder?" on a freshly opened Explorer window took 1.6 s.

## Troubleshooting

- **`llama-server.exe not found`**: run once with `-Setup`, or pass `-LlamaServer`.
  If CUDA fails to load, check `%TEMP%\bib-windows\llama.log` and update the NVIDIA driver.
- **Engine does not start**: see `%TEMP%\bib-windows\engine.log`.
  Port 8765 or 8080 may already be in use (`Get-NetTCPConnection -LocalPort 8765`).
- **Bib answers "no interactive elements"**: the target window is minimized or is an app with no UI Automation tree (games, remote desktops).
  Electron apps that keep accessibility off expose only their frame.
- **Hotkey does nothing**: another app may own `Ctrl+Alt+Space`; set `BIB_HOTKEY` (for example `ctrl+alt+b`).
  An elevated (administrator) window cannot be read or driven from a non-elevated Bib.
- **No voice**: Settings → Time & language → Speech lists the installed voices; Bib picks the most natural one or the one named in `BIB_WIN_VOICE`.
- **Speech-to-text is slow**: it runs on the CPU unless cuBLAS 12 and cuDNN 9 DLLs are on `PATH`; `BIB_WHISPER_MODEL=tiny.en` is faster.
- **Rings are offset**: the overlay covers the primary monitor only, and rects are physical pixels; keep the target window on the primary monitor.
- **The panel shows the built-in UI**: `buddy-ui` is not installed; run `npm install` in `buddy-ui/` and restart.

## Tests

```powershell
.\engine\.venv\Scripts\python.exe -m pip install pytest anyio   # once, or: uv pip install --python engine\.venv\Scripts\python.exe pytest anyio
.\engine\.venv\Scripts\python.exe -m pytest engine\tests -q
```

`engine/tests/test_windows_port.py` covers the UIA to Contract v2 mapping on a mocked tree, the node budget, the native destructive-action refusals and the Windows voice and speech-to-text switches.
The chDB-specific tests are skipped on Windows because chDB is not installable there.

## Known limits

- The overlay covers the primary monitor only.
- WebView2 cannot draw a transparent top-level window, so the panel is an opaque rounded card; the rings and arrows use a separate click-through layer.
- The voice is SAPI, not Gradium Phonon, unless online Gradium is configured in `.env`.
- Teach plans from the base 2B model are rough; the Distil-trained model is expected to improve them.
