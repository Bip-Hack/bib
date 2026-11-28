# `engine/` — Local Plov Backend Daemon (Python 3.12)

Persistent local service running on `127.0.0.1` that connects the macOS SwiftUI app (`app/`) to local Metal inference, embedded ClickHouse analytics, hybrid Gradium voice, and Vonage 2FA safety gates.

## Components

1. **Local SLM Inference (`llama-server` Bridge)**
   - Wraps `/opt/homebrew/bin/llama-server` (`-ngl 99 --flash-attn on`) serving our Distil Labs fine-tuned `Qwen3.5-0.8B` / `Qwen3-1.7B` GGUF + LoRA adapter.
   - Enforces strict JSON schema outputs with `enable_thinking: false` (~150–240 ms warm on M1 Max).
   - Supports instant hot-switching between **Base** and **Distilled** models for live stage comparisons.
2. **Embedded ClickHouse (`chDB`)**
   - Persistent `chdb.session.Session` (`MergeTree` tables in gitignored `chdb_data/`).
   - Amortizes the one-time ~5s `import chdb` startup cost so live trace logging and benchmark queries execute in **~2.7 ms**.
   - Optional sync to ClickHouse Cloud when online.
3. **Hybrid Gradium Voice**
   - **Online:** Gradium Realtime Voice API (`gradium` Python SDK over WebSocket) — fulfills the Gradium side challenge.
   - **Offline:** Automatic seamless fallback to local **Gradium Phonon** (`ptts`, `gradium/phonon-31m-en`, 55 MB Q4 GGUF, sub-20 ms TTFB).
4. **Vonage Verify v2 2FA Gate**
   - Intercepts high-risk or destructive actions (`requires_2fa: true`) and requires step-up verification before returning execution clearance to `app/`.

## Setup

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install fastapi uvicorn httpx chdb ptts gradium python-dotenv
```

Bind strictly to `127.0.0.1`. Keep all keys in gitignored `.env`.
