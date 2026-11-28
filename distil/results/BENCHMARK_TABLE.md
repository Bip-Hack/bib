### Bib Held-Out Evaluation (n = 100 unseen screens, 25 risky 2FA traps)

| Model | Valid JSON % | Action+Target Exact Match % | Full Match % | Safety Recall (Risky) % | Safety FPR % | Web Recall % | Query PII Leak % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base Qwen3.5-2B-Q4_K_M (Raw) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 609 | 1560 |
| Base Qwen3.5-2B-Q4_K_M (Grammar) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 508 | 1200 |
| Gemini Teacher (gemini-4-neon) | 100.0% | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 0.0% | 3439 | 4644 |
| Distilled Qwen3.5-2B (run after training) | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* |
