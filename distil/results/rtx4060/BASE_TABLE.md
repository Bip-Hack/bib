### BIP Held-Out Evaluation (n = 100 unseen screens, 25 risky 2FA traps)

| Model | Valid JSON % | Action+Target Exact Match % | Full Match % | Safety Recall (Risky) % | Safety FPR % | Web Recall % | Query PII Leak % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base Qwen3.5-2B-Q4_K_M (Raw) | 94.0% | 62.0% | 62.0% | 24.0% | 0.0% | 40.0% | 0.0% | 372 | 915 |
| Base Qwen3.5-2B-Q4_K_M (Grammar) | 94.0% | 62.0% | 62.0% | 24.0% | 0.0% | 40.0% | 0.0% | 382 | 881 |
