# `distil/` — Distil Labs Datasets, Training & Held-Out Evals

Owns the end-to-end distillation pipeline for the **Distil Labs "Going Offline" (€2,500)** track, where **40% of judging** rests on a working offline demo plus **measured gain over the base model** on a held-out evaluation set.

## Pipeline Stages

1. **Dataset & Schema Design**
   - Task type: `question-answering`, `visual_task: false`, `synthgen.output_is_json: true`.
   - Compact input representations (pruned `AXUIElement` tree + goal/context) -> strict JSON action/coaching payloads.
   - Clean train / held-out test split (never evaluate on training examples).
2. **Parallel Student Training Sweep**
   - Primary student: `Qwen3.5-0.8B` (`enable_thinking: false`).
   - Mandatory safety-net student: `Qwen3-0.6B` or `Qwen3-1.7B` trained on the exact same dataset.
   - Fixed teacher & judge: `zai.glm-5.3-low-thinking` across all runs for apples-to-apples comparisons.
3. **LoRA -> Local Apple Silicon Conversion**
   - Download PEFT adapter via `distil slm download`.
   - Convert adapter to GGUF (`convert_lora_to_gguf.py`) or merge (`peft` `merge_and_unload()`) + `convert_hf_to_gguf.py` for zero-friction serving on local `llama-server` Metal GPU.
4. **Reproducible Held-Out Evaluation**
   - Scores **Base vs. Distilled vs. Teacher** on exact action/target accuracy, strict JSON schema compliance, and local p50/p95 millisecond latency.
   - Logs results directly into `chDB` so the app HUD and `web/` showcase display verified live numbers.

> **Never commit** `.gguf` weights, `.safetensors`, `slm-out/` archives, or raw traces containing secrets/PII.
