# BIP on Linux

BIP runs on Linux with the same engine, the same Distil-trained model and the same safety
gate as on the Mac. Only the platform edges change:

| Piece | macOS | Linux |
|---|---|---|
| Screen reading | `plov-ax` (AXUIElement) | `engine/ax_linux.py` (AT-SPI, `gi.repository.Atspi`) |
| Clicks, typing, keys | CGEvent | AT-SPI Action / EditableText, then `xdotool` (X11) or `ydotool` (Wayland) |
| Model | Metal `llama-server` | `llama-server` with CUDA when an NVIDIA GPU answers, else CPU |
| Panel | notch app + buddy-ui | pywebview (GTK/WebKit2) window with buddy-ui `?mode=overlay` |
| Teach arrows, freeze | native overlay | click-through GTK overlay (`linux/overlay_gtk.py`) in BIP ink |
| Push-to-talk | notch hotkey | hold Ctrl+Alt+Space (X11) or a desktop shortcut (Wayland) |
| Speech-to-text | whisper.cpp | faster-whisper (local, CPU int8) |
| Voice | Gradium Realtime, then Phonon, then `say` | Gradium Realtime, then Phonon, then `espeak-ng` (labelled last resort) |
| Telemetry | chDB | chDB (Linux wheels), SQLite fallback |

`ax_linux.py` returns exactly what `plov-ax` and the Windows adapter return: the same
`dump` keys, at most 60 elements per capture, `{id, role, title}` after the frozen
Contract v2 pruner, screen rects, a bounded BFS of about 150 nodes, and password fields
labelled "Password" without ever reading their text. All Linux code sits behind
`sys.platform.startswith("linux")`, so the macOS and Windows paths are unchanged.

## Supported distros

- **Ubuntu 24.04 LTS (GNOME, Wayland or X11)**: first-class, the launcher's `--setup` uses apt.
- Debian 12+, Linux Mint 22, Pop!_OS 24.04: same apt packages, expected to work.
- Fedora 40+ and Arch: supported with manual packages (names below); not tested by the team.
- Python 3.10 or newer (3.12 recommended, as on the Mac).

## One-command setup

```bash
./linux/start-linux.sh --setup
```

This installs the system packages (apt), creates `engine/.venv-linux` with
`--system-site-packages` (the AT-SPI, GTK and WebKit bindings come from the distro),
installs `linux/requirements.txt`, turns on `toolkit-accessibility`, downloads the base
`Qwen3.5-2B-Q4_K_M.gguf` (~1.3 GB) and runs `npm ci` in `buddy-ui` when npm exists.

`llama-server` is not packaged by most distros. Build it once:

```bash
git clone --depth 1 https://github.com/ggml-org/llama.cpp ~/.cache/plov-bin/llama.cpp
cmake -S ~/.cache/plov-bin/llama.cpp -B ~/.cache/plov-bin/llama.cpp/build -DGGML_CUDA=ON   # drop -DGGML_CUDA=ON without an NVIDIA GPU
cmake --build ~/.cache/plov-bin/llama.cpp/build -j --target llama-server
```

The launcher finds it under `~/.cache/plov-bin`, on `PATH`, or via `PLOV_LLAMA_BIN`.
The Distil LoRA is picked up from `~/.cache/plov-models/bib-distil-qwen35-2b/` (same lookup
as `start-sample.sh`); `BIB_TRAINED_LORA_PATH` overrides it and `--no-lora` serves the base model.

Every day:

```bash
./linux/start-linux.sh          # llama-server :8080, engine :8765, buddy-ui :5173, BIP shell
./linux/check.sh                # 60-second self-check (setup + live smoke)
```

Everything binds to `127.0.0.1`. Keys (`GRADIUM_API_KEY`, ...) are read from the repo's
gitignored `.env`.

Package names for other distros:

| Purpose | Ubuntu / Debian | Fedora | Arch |
|---|---|---|---|
| AT-SPI bindings | `python3-gi gir1.2-atspi-2.0 at-spi2-core` | `python3-gobject at-spi2-core` | `python-gobject at-spi2-core` |
| Panel and overlay | `gir1.2-gtk-3.0 gir1.2-webkit2-4.1 python3-gi-cairo` | `gtk3 webkit2gtk4.1 python3-cairo` | `gtk3 webkit2gtk-4.1 python-cairo` |
| Audio | `libportaudio2 pulseaudio-utils alsa-utils` | `portaudio pulseaudio-utils alsa-utils` | `portaudio libpulse alsa-utils` |
| Input | `xdotool` (X11), `ydotool` (Wayland) | `xdotool ydotool` | `xdotool ydotool` |
| Last-resort voice | `espeak-ng` | `espeak-ng` | `espeak-ng` |
| Wayland overlay (wlroots, KDE) | `gir1.2-gtk-layer-shell-0.1` | `gtk-layer-shell` | `gtk-layer-shell` |

## Accessibility (AT-SPI)

BIP reads the screen through the AT-SPI accessibility bus, the same API screen readers use.

- **GNOME**: `--setup` runs `gsettings set org.gnome.desktop.interface toolkit-accessibility true`.
  Log out and back in once so already-running apps pick it up.
- **KDE Plasma**: System Settings > Accessibility; Qt apps also honour `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1`.
- **Chromium, Chrome, Electron (VS Code, Slack, Discord)**: they build their web tree only
  when a screen reader is announced. The launcher sets `org.a11y.Status.ScreenReaderEnabled`
  on the session bus on every start (this does not start Orca and resets at logout). Apps that
  were already open may need a restart, or `--force-renderer-accessibility` on their command line.
  To make Qt/Electron apps expose their trees in every session, add
  `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1` and `ACCESSIBILITY_ENABLED=1` to
  `~/.config/environment.d/90-bip-a11y.conf` and log in again.
- **Firefox, LibreOffice, GTK3/GTK4 apps**: expose AT-SPI out of the box.
- **Flatpak apps**: reach the a11y bus through the portal by default. They report their
  sandbox PID, so BIP names them by their AT-SPI app name instead of `/proc`.

Check what BIP sees with `engine/.venv-linux/bin/python engine/ax_linux.py dump` while
another app has focus.

How the capture stays fast and safe:

- one bounded BFS (150 nodes) over the active window; long lists and containers that
  manage their own descendants (Chromium grids, GTK tables) contribute a capped slice;
- hidden and off-window children are dropped before they are queued, leaf controls are not expanded;
- every AT-SPI call runs on one engine thread (libatspi is not thread-safe), each capture
  clears the client cache of the target window (no stale names), and D-Bus calls time out
  after 2 s, so a hung app cannot freeze BIP;
- destructive clicks, typed commands and hotkeys are refused in `ax_linux.py` unless the
  engine passes `--confirmed`, which it only does after the safety freeze and the Vonage 2FA
  gate. This is defense in depth: the engine guard and 2FA gate are unchanged, and there is
  no bypass. The native check reads the hit-tested element, its description and three
  ancestors, and falls back to the last capture when hit-testing fails.

## X11 vs Wayland

| | X11 | Wayland |
|---|---|---|
| Screen rects | global, exact | GTK3/Qt apps through XWayland: global. Native GTK4/Qt6/Chromium-Ozone apps report window-relative or zero rects |
| Clicks and keys | AT-SPI actions, then `xdotool` | AT-SPI actions, then `ydotool` (needs `ydotoold` and `/dev/uinput` access) |
| Push-to-talk | hold Ctrl+Alt+Space | bind a shortcut, see below |
| Overlay | always on top, click-through | layer-shell on wlroots/KDE; best effort on GNOME (Mutter has no layer-shell) |

Wayland notes:

- Native Wayland apps cannot know where their window sits on screen, so Teach arrows for
  them may be offset; actions still work because BIP prefers AT-SPI actions over pointer
  clicks. Running the app under XWayland (for Chromium/Electron: `--ozone-platform=x11`)
  gives exact rects.
- `ydotool` needs its daemon: `sudo systemctl enable --now ydotool` (or run `ydotoold` as a
  user service) and access to `/dev/uinput` (udev rule or the `input` group). Ubuntu 24.04
  ships ydotool 1.0; older 0.1.x builds use a different syntax and are not supported.
- Global hotkeys are not delivered to clients on Wayland. Bind a desktop shortcut
  (GNOME: Settings > Keyboard > Custom Shortcuts) to:

  ```bash
  sh -c 'kill -USR1 "$(cat "$XDG_RUNTIME_DIR/bip-linux/shell.pid")"'
  ```

  Press once to start talking, again to send.

## Voice chain

1. **Gradium Realtime** (cloud) when `GRADIUM_API_KEY` is in `.env` and the network is up.
2. **Gradium Phonon** (offline, `pip install ptts` into `engine/.venv-linux`; pulls PyTorch, ~1 GB).
3. **espeak-ng**, a labelled last resort: the engine logs
   `BIP voice: Gradium Realtime and Phonon unavailable, using espeak-ng (last resort)` once.

Gradium WAV is played through `pw-play` (PipeWire), `paplay` (PulseAudio) or `aplay`
(ALSA) as a subprocess, so barge-in stops it instantly, exactly like `afplay` on the Mac.
Speech-to-text is local faster-whisper (`base.en`, CPU int8; `BIP_WHISPER_MODEL`,
`BIP_WHISPER_DEVICE=cuda` to change).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `check.sh`: AT-SPI bindings missing | `sudo apt install python3-gi gir1.2-atspi-2.0`; recreate the venv with `--setup` |
| `dump` returns no elements for Chrome/VS Code | restart the app after `start-linux.sh` announced the screen reader, or launch it with `--force-renderer-accessibility` |
| `dump` says no active window | the focused app exposes no AT-SPI tree (some games, Java without the ATK bridge); focus another app |
| Clicks do nothing on Wayland | start `ydotoold`, check `/dev/uinput` permissions; BIP still uses AT-SPI actions where the app offers them |
| Panel is blank (NVIDIA + Wayland) | `WEBKIT_DISABLE_DMABUF_RENDERER=1 ./linux/start-linux.sh` |
| Overlay steals clicks | the WM ignored the input shape; restart the shell, or use an X11 session |
| BIP speaks with a robotic voice | Gradium is unreachable and Phonon is not installed; see the voice chain |
| Logs | `$XDG_RUNTIME_DIR/bip-linux/{llama,engine,ui}.log` |

## Performance notes

- CPU-only (8 threads, AVX2) runs the 2B Q4_K_M model at a few hundred ms per decision on a
  modern laptop; a CUDA build drops that below 100 ms. The launcher uses `-c 4096`,
  `--poll 0` (no busy spin when idle) and a 512 MB prompt cache.
- AT-SPI capture is one D-Bus round trip per property, so a 150-node capture costs tens of
  milliseconds on GTK apps and more on large Chromium pages; the node budget keeps it bounded.
- faster-whisper preloads in the background at engine start; the first transcription after
  a cold start includes the model load.
- The overlay redraws only while a pointer ring pulses; a frozen screen draws once and
  idles, and the idle overlay has no timer at all.

## What is still rough

- Chromium lists that virtualize their rows contribute only their first slice of children.
- Multi-monitor: the overlay covers the primary monitor only.
- Native Wayland apps: Teach arrows can be offset (window-relative rects), see above.
- The Linux build was smoke-tested in WSL Ubuntu (WSLg); a full desktop session with a GPU
  model server has not been run by the team yet.
