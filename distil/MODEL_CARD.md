# BIP Distil-Trained Local Model Cards (`models-v1`, ≤4B Apple Silicon Metal)

Release URL: <https://github.com/Bip-Hack/bip/releases/tag/models-v1>

BIP enforces a strict **≤4B parameter ceiling** across the entire product (`0.8B` ultra-fast, `2B` always-warm default, and `4B` lazy deep reasoning + offline Live-Drawing Vector DSL). No model above `4B` is shipped, discovered, or spawned.

On a fresh install, `./start-sample.sh` and `BIP.app` automatically download the Distil-trained GGUF LoRA adapters from `models-v1`, verify their SHA-256 digests before activation, and pass `--lora` to `llama-server` so every fresh install runs the **tuned BIP model** out of the box.

---

## Packaged GGUF Adapters (`models-v1`)

| ID | Asset File | Target Path (`~/.cache/plov-models/`) | Base `Q4_K_M` GGUF | Bytes | Size | SHA-256 |
|---|---|---|---|---:|---:|---|
| `distil_2b` | `bib-distil-2b-lora.gguf` | `bib-distil-2b-lora.gguf` | `Qwen3.5-2B-Q4_K_M.gguf` | `174,601,216` | `166.5 MiB` | `a6ecc2df740dd0bad74d7307a433770a925d8001806a1d8f8be0567a9922b12a` |
| `thinking_4b` | `bib-qwen3.5-4b-r3-lora.gguf` | `adapters/bib-qwen3.5-4b-r3-lora.gguf` | `Qwen3.5-4B-Q4_K_M.gguf` | `339,756,320` | `324.0 MiB` | `9e3f4d1926a60b8b72c22e1a2dca11e3eb763ce27c6c1fbef98fe416f53b129c` |
| `drawing_4b` | `bip-qwen3.5-4b-drawing-r3-lora.gguf` | `adapters/drawing/bip-qwen3.5-4b-drawing-r3-lora.gguf` | `Qwen3.5-4B-Q4_K_M.gguf` | `339,756,320` | `324.0 MiB` | `620a30c7748ba3b08ca9a9508dd38a7ecd7ecd301038d2e376c7f5b625c268e6` |
| `fast_08b` | `bib-qwen3.5-0.8b-r3-lora.gguf` | `adapters/bib-qwen3.5-0.8b-r3-lora.gguf` | `Qwen3.5-0.8B-Q4_K_M.gguf` | `102,249,472` | `97.5 MiB` | `45aabbe75e9da59159af4abefc6b06205658912df28eb61c157b433cf5daff4a` |

## Intended Use & Safety Boundaries

- **Input:** Pruned Accessibility snapshot (`≤60` elements, `AXSecureTextField` redacted, zero screenshots) + user goal.
- **Output:** Strict 6-key Contract v2 JSON (`action`, `target_id`, `text`, `keys`, `query`, `risk`) or Drawing Vector DSL JSON (`kind`, `title`, `summary`, `canvas`, `parts`).
- **Safety Gate:** Destructive file/disk mutations, financial transfers, credential edits, and prompt-injection strings emit `{"action":"confirm_2fa","risk":"high_2fa"}` and are independently gated by BIP's 3-layer host guard (`engine/server.py`, `engine/agent_desktop.py`, `engine/ax_helper.swift`) + runtime Vonage Verify v2 OTP.
- **License:** Apache-2.0 (matching `Qwen/Qwen3.5-{0.8B,2B,4B}`).
