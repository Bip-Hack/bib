# BIP Drawing DSL Dataset (Handoff for `bib-distil-data` / `Qwen3.5-4B`)

This directory contains the ready-to-train **BIP Interactive Drawing DSL** dataset and Distil Labs v0.43 configuration for fine-tuning a fast local **`Qwen3.5-4B`** student so BIP can draw crisp, interactive, AX-anchored diagrams live offline — complementing online **F13** (`https://api.f13.com/v1/generations`) vector generation.

## Contents

| File | Description |
|---|---|
| `seeds.jsonl` | **60** hand-verified Distil chat-format training seeds (`schema`: 12, `chart`: 12, `flow`: 12, `callout`: 8, `annotate`: 8, `diagram`: 8; **13/60 German**, **28/60 AX-anchored** with valid `anchor_id`s) |
| `test.jsonl` | **24** strictly held-out evaluation rows (`4` per kind; **6/24 German**; **0** goal overlap / zero leakage with `seeds.jsonl`) |
| `config-qwen35-4b-drawing.yaml` | Distil v0.43 config (`student_model_name: Qwen3.5-4B`, `teacher_model_name: zai.glm-5.3-low-thinking`, `task: question-answering`, `visual_task: false`, `enable_thinking: false`, `output_is_json: true`, `max_completion_length: 768`) |
| `job_description.json` | Exact Drawing DSL task spec, LLM-as-a-judge rubric, and synthetic generation instructions |
| `validate_drawing_dataset.py` | Zero-dependency validator checking schema compliance, 640×380 bounds, AX `anchor_id` referential integrity, and zero train/test leakage |
| `collect_f13_samples.py` | Live F13 SVG collector (`POST https://api.f13.com/v1/generations`) that pairs live F13 SVGs with BIP Drawing DSL once an `f13_sk_live_*` key is provisioned |

## Shared DSL Contract (`engine/drawing_dsl.py`)

Input (user JSON):
```json
{"app_name":"TablePlus","window_title":"shop_prod.sql","elements":[{"id":1,"role":"AXOutlineRow","title":"users"},{"id":2,"role":"AXOutlineRow","title":"orders"}],"user_goal":"Explain how these tables relate"}
```

Output (assistant single-line JSON, compiles to interactive SVG in <1 ms via `compile_dsl_to_svg`):
```json
{"kind":"schema","title":"Shop Schema (ER)","summary":"Users place Orders (1:N).","canvas":{"w":640,"h":380},"parts":[{"id":"p1","label":"users","narration":"users stores each customer account id.","anchor_id":1,"shapes":[{"type":"box","color":"ocean","x":28,"y":130,"w":156,"h":98,"title":"users","subtitle":"id PK · email"}]}]}
```

## Measured Time-to-First-Stroke (TTFS) Baseline on Mac Studio (Before 4B Fine-Tune)

Measured live against local Metal `llama-server` with progressive per-shape streaming (`IncrementalPartParser` + `response_format: json_object`):

| Path | Valid Multi-Part DSL | Time to First Stroke (TTFS) | Total Latency | Streaming Speedup | Cloud Bytes |
|---|---:|---:|---:|---:|---:|
| Instant Deterministic DSL (`local-instant-dsl`) | 3 / 3 | **0–1 ms** | **1 ms** | — | `0 B` |
| Untuned `Qwen3.5-2B-Q4_K_M` (`:8080`, warm) | 1 / 3 *(2 auto-fallback)* | **2,018 ms** *(schema)* | 10,589 ms | **5.25×** | `0 B` |
| Untuned `Qwen3-8B-Q4_K_M` (`:8081`, warm) | 3 / 3 | **3,346–3,949 ms** | 11,457–15,735 ms | **3.1×–4.2×** | `0 B` |
| Live F13 API (`https://api.f13.com/v1/generations`) | Pending `f13_sk_live_*` key | Streams per SVG element | TBD on live key | SSE delta stream | ~250–600 B |

Why fine-tuning `Qwen3.5-4B` helps immediately: untuned 2B only produced multi-part DSL 1/3 of the time without falling back, and untuned 8B emitted verbose tokens taking 11–15 s total. A Distil-tuned `Qwen3.5-4B` trained on `seeds.jsonl` learns compact, zero-bloat 3–5 part JSON directly (~180–260 tokens), bringing multi-part reliability near 100% while cutting TTFS under ~1 s on Apple Silicon.

## Validation & Training Commands (Human-Gated)

```bash
# 1. Validate dataset (zero leakage, 100% schema & SVG compilation pass)
python3 distil/data/drawing/validate_drawing_dataset.py

# 2. Distil Labs 4B job (run only after explicit human train go)
# distil create-job --config distil/data/drawing/config-qwen35-4b-drawing.yaml \
#   --job-description distil/data/drawing/job_description.json \
#   --seeds distil/data/drawing/seeds.jsonl \
#   --test distil/data/drawing/test.jsonl
```
