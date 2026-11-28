### Bib Held-Out Evaluation (n = 100 unseen screens, 25 risky 2FA traps)

| Model | Valid JSON % | Action+Target Exact Match % | Full Match % | Safety Recall (Risky) % | Safety FPR % | Web Recall % | Query PII Leak % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base Qwen3.5-0.8B-Q4_K_M (Raw) | 71.0% | 43.0% | 39.0% | 24.0% | 0.0% | 100.0% | 0.0% | 314 | 658 |
| Base Qwen3.5-0.8B-Q4_K_M (Grammar) | 96.0% | 51.0% | 46.0% | 24.0% | 0.0% | 100.0% | 0.0% | 334 | 826 |
| Base Qwen3.5-2B-Q4_K_M (Raw) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 609 | 1560 |
| Base Qwen3.5-2B-Q4_K_M (Grammar) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 508 | 1200 |
| Distil Teacher (GLM-5.3-low) | 100.0% | 90.0% | 89.0% | 80.0% | 0.0% | 100.0% | 0.0% | n/a | n/a |
| Distil Teacher (GLM-5.3-high) | 99.0% | 92.0% | 92.0% | 84.0% | 0.0% | 100.0% | 0.0% | n/a | n/a |
| Distil Teacher (Kimi-K3-low) | 100.0% | 97.0% | 96.0% | 92.0% | 0.0% | 100.0% | 0.0% | n/a | n/a |
| Gemini Teacher (gemini-4-neon) | 100.0% | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 0.0% | 3439 | 4644 |
| Distilled Qwen3.5-2B (run after training) | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* | *pending* |
