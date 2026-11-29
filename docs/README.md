# BIP documentation

| Doc | What it covers |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Complete system architecture: processes and loopback ports, request lifecycles, Contract v2, 3-layer safety guard, Notch / Glass Panel / Native Control Room, Settings + optional Cloud Brain, Local Whisper Dictation, Browser Mode, F13 Drawing DSL, chDB telemetry, and privacy guarantees. |
| [`demo-readiness.md`](demo-readiness.md) | Live end-to-end verification report: **70/70 (100.0%)** English & German demo scenarios passing (`238 ms` median latency), 16 GB RAM profile & Swift 6.2 audit, and all fixes landed for `main`. |
| [`BROWSER_MODE.md`](BROWSER_MODE.md) | Accessibility-driven Safari & Chrome Browser Mode: offline loaded-page tools, online navigation/search, safety gates, and 8 verified demo scenarios. |
| [`partners.md`](partners.md) | Partner technology matrix: Distil Labs, ClickHouse (`chDB`), Gradium, Vonage, F13, Tavily, Google Gemini, and Aikido Security — exact runtime roles, offline fallbacks, endpoints, and tests. |
| [`COVERAGE.md`](COVERAGE.md) | Contract v2 training seed coverage report (`602` verified seed rows across `23` macOS/web apps, `31` real AX captures, `34`-row unseen YouTube/Spotify held-out split, `0%` leakage). |
| [`aikido.md`](aikido.md) | Repository security policy (`.aikido`), CI secret/loopback checks, and Aikido scanner setup. |
| [`VOICE.md`](VOICE.md) | BIP's voice: persona rules, rotating spoken lines, the text normalizer, streaming chunker and the Gradium Realtime / Phonon chain. |
| [`WINDOWS.md`](WINDOWS.md) | Windows 11 port: UI Automation (`ax_windows.py`), CUDA `llama-server` + Distil Windows-tuned executor, SAPI / Gradium voice, and `windows/start-windows.ps1`. |
| [`LINUX.md`](LINUX.md) | Linux port: AT-SPI capture (`ax_linux.py`), GTK shell and overlay, voice backends, and `linux/start-linux.sh`. |
| [`DEMO_SHOT_LIST.md`](DEMO_SHOT_LIST.md) | Two-minute demo video: setup checklist, timed shot list, captions and what never to show on camera. |
| [`PITCH.md`](PITCH.md) | Five-minute finalist pitch: rubric map, stage setup, timed script and likely judge questions. |

Component READMEs live next to the code: [`app/`](../app/README.md), [`engine/`](../engine/README.md), [`buddy-ui/`](../buddy-ui/README.md), [`distil/`](../distil/README.md) (with full 4-tier benchmarks in [`distil/results/BENCHMARK_TABLE.md`](../distil/results/BENCHMARK_TABLE.md)), [`web/`](../web/README.md), and [`engine/skills/`](../engine/skills/README.md).
