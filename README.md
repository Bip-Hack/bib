# Bip

Offline-first, sub-second voice agent for macOS powered by a Distil Labs fine-tuned `Qwen3.5-2B` running locally on Apple Silicon MLX.

Hold Push-to-Talk (or say `"Hey Bip"`), speak a single or multi-step command, and Bip operates macOS in **~400 ms with Wi-Fi off**: direct native OS APIs, live Accessibility-tree clicks/typing inside native & Electron apps, deterministic prompt-injection & destructive-action gating, and 5 ms offline voice feedback via Gradium Phonon. When online, Bip adds viewport-trimmed Chrome CDP control, Tavily search & active-tab extraction (cached locally in ClickHouse `chDB` for `<10 ms` offline replay), Gradium Realtime Voice (shared voice identity), and Gemini 4 Desktop Computer Use escalation for opaque visual canvases.

## Architecture

- `swift/` — Signed `Bip.app` macOS 26 bundle owning all TCC permissions: batched `AXUIElementCopyMultipleAttributeValues` reader (`10–35 ms`), on-demand `AXMenuBar` miner (`invoke_menu`), native actions (`NSWorkspace`, `EventKit`, `CoreAudio`, `CoreWLAN`, `CGEvent`, HUD timer, `ScreenCaptureKit`), `NWPathMonitor`, Bluetooth-safe `AVCaptureSession`, and dual PTT hotkey.
- `core/` — Offline-first Python 3.12 daemon: `sherpa-onnx` wake word, `mlx-audio` Whisper `large-v3-turbo` + Silero VAD + phonetic entity resolver, speculative key-down MLX `Qwen3.5-2B` server, 4-layer deterministic safety firewall, `ptts` Phonon 31m offline TTS, `chdb` Arrow telemetry & offline cache, plus online circuit-breaker modules (Playwright CDP, Tavily, Gradium Realtime WS, Gemini 4 `escalate`).
- `distil/` — Seed & held-out datasets (`chat-completion`, 21 tools), validator, Distil Labs `config.yaml` (`Qwen3.5-2B` + `Qwen3-1.7B` safety net + `Qwen3.5-4B` eval), PEFT merge → MLX Q4/Q8 pipeline, and 5-way eval harness (Base 2B, Distil 2B, Distil 4B, Apple `FoundationModels` 3B, Gemini 4 AX + Desktop Computer Use).
- `docs/` — Frozen `TOOL_SCHEMA.md` and `IPC_CONTRACT.md`.

## Partner Technologies (6)

1. **Distil Labs** — Fine-tuned `Qwen3.5-2B` (and parallel `Qwen3-1.7B` / `Qwen3.5-4B`) offline tool-calling student.
2. **Gradium** — Offline Phonon 31m (`ptts==0.7.1`, custom Studio `.safetensors`) + Online Realtime Voice API (`gradium==0.6.5`, same `voice_id`).
3. **ClickHouse (`chDB`)** — Embedded `chdb==4.5.1` (`ArrowSession.insert_arrow()`) for sub-5 ms offline latency analytics, security audit log, and Tavily offline cache.
4. **Aikido Security** — Zero-findings SAST/SCA/secrets hygiene (`shell=False`, parameterized Arrow inserts, UDS `0600`, pre-commit scanning).
5. **Tavily** — `tavily-python==0.8.5` fast search + active-tab `extract`, persisted locally in `chDB`.
6. **Google DeepMind** — `gemini-4-hydrogen`/`neon` Desktop Computer Use + `gemini-decision-1` on trained `escalate` turns for opaque visual canvases.

## Quickstart

```bash
make setup
make check
make security
```

All API keys are supplied strictly via environment variables (or macOS Keychain `kc`) — never committed to git.
