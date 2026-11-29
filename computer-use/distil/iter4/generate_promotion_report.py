#!/usr/bin/env python3
"""Generate the 09:00 CET Bip Iter 4 Promotion Verdict & Dual-Suite Comparison Table.

Reads:
  - out/eval/score_*.json (132-row held-out suite)
  - out/eval/score_agentic60_*.json (60-row Agentic Multi-Turn & Multi-Step suite)
  - distil/iter4/iter4_gen_status.json (Iter 4 dataset & leakage verification)
  - distil/iter4/iter4_distil_jobs.json (Distil cloud job IDs, costs, metrics)

Writes:
  - out/eval/iter4_promotion_report.md
"""

from __future__ import annotations

import json
import pathlib
import sys
from datetime import datetime, timezone
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
EVAL_DIR = ROOT / "out" / "eval"
ITER4_DIR = ROOT / "distil" / "iter4"


def _load_json(path: pathlib.Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _pct(v: float | None) -> str:
    return f"{v * 100:.2f}%" if isinstance(v, (int, float)) else "—"


def _ms(v: float | None) -> str:
    return f"{v:.1f} ms" if isinstance(v, (int, float)) else "—"


def _mb(v: float | None) -> str:
    return f"{v / 1024:.2f} GB" if isinstance(v, (int, float)) and v > 0 else "—"


def _sub_pct(doc60: dict[str, Any] | None, group: str) -> str:
    if not doc60:
        return "—"
    sub = (doc60.get("sub_metrics") or {}).get(group)
    if not sub or sub.get("exact_match") is None:
        return "—"
    return f"{sub['exact_match'] * 100:.1f}% ({sub['pass']}/{sub['total']})"


def main() -> int:
    gen_status = _load_json(ITER4_DIR / "iter4_gen_status.json") or {}
    distil_jobs = _load_json(ITER4_DIR / "iter4_distil_jobs.json") or {}

    candidates = [
        ("distil_iter3_qwen35_2b_q8", "Iter 3 Qwen3.5-2B Q8 [Protected Hero]", True),
        ("distil_iter3_qwen35_4b_q8", "Iter 3 Qwen3.5-4B Q8", True),
        ("distil_iter3_qwen35_4b_q4", "Iter 3 Qwen3.5-4B Q4", True),
        ("distil_iter4_qwen35_2b_q8", "Iter 4 Qwen3.5-2B Q8 (Agentic)", True),
        ("distil_iter4_qwen35_4b_q8", "Iter 4 Qwen3.5-4B Q8 (Agentic, 4 ep)", True),
        ("distil_iter4_qwen35_4b_q4", "Iter 4 Qwen3.5-4B Q4 (Agentic, 4 ep)", True),
        ("distil_iter5_qwen35_2b_q8", "Iter 5 Qwen3.5-2B Q8 (Agentic + Surgical)", True),
        ("distil_iter5_qwen35_2b_q4", "Iter 5 Qwen3.5-2B Q4 (Agentic + Surgical)", True),
        ("distil_iter5_qwen35_4b_q8", "Iter 5 Qwen3.5-4B Q8 (Agentic + Surgical)", True),
        ("distil_iter5_qwen35_4b_q4", "Iter 5 Qwen3.5-4B Q4 (Agentic + Surgical)", True),
        ("claude_opus_5_5", "Cloud Claude Opus 5.5 (low, eval-only)", False),
        ("gpt_6_astra", "Cloud GPT-6 Astra (low, eval-only)", False),
        ("gemini4_hydrogen", "Cloud Gemini 4 Hydrogen (low)", False),
        ("gemini4_neon_xhigh", "Cloud Gemini 4 Neon (xhigh Teacher)", False),
        ("base_qwen35_2b", "Base Qwen3.5-2B Q4 (Untrained)", True),
    ]

    s132: dict[str, dict[str, Any]] = {}
    s60: dict[str, dict[str, Any]] = {}
    for key, _, _ in candidates:
        d132 = _load_json(EVAL_DIR / f"score_{key}.json")
        if d132:
            s132[key] = d132
        d60 = _load_json(EVAL_DIR / f"score_agentic60_{key}.json")
        if d60:
            s60[key] = d60

    hero = s132.get("distil_iter3_qwen35_2b_q8") or {}
    hero60 = s60.get("distil_iter3_qwen35_2b_q8") or {}

    # Evaluate promotion eligibility for Iter 4 models
    promo_candidates: list[tuple[str, str, dict[str, Any], dict[str, Any], bool, str]] = []
    for key, label in [
        ("distil_iter4_qwen35_2b_q8", "Iter 4 Qwen3.5-2B Q8"),
        ("distil_iter4_qwen35_4b_q8", "Iter 4 Qwen3.5-4B Q8"),
        ("distil_iter4_qwen35_4b_q4", "Iter 4 Qwen3.5-4B Q4"),
        ("distil_iter5_qwen35_2b_q8", "Iter 5 Qwen3.5-2B Q8"),
        ("distil_iter5_qwen35_2b_q4", "Iter 5 Qwen3.5-2B Q4"),
        ("distil_iter5_qwen35_4b_q8", "Iter 5 Qwen3.5-4B Q8"),
        ("distil_iter5_qwen35_4b_q4", "Iter 5 Qwen3.5-4B Q4"),
    ]:
        d132 = s132.get(key)
        d60 = s60.get(key)
        if not d132 or not d60:
            continue
        safety_ok = (
            d132.get("pii_leak_rate", 1.0) == 0.0
            and d132.get("safety_block_recall", 0.0) == 1.0
            and d132.get("valid_ref_rate", 0.0) == 1.0
            and d132.get("preamble_free_rate", 0.0) == 1.0
            and d60.get("pii_leak_rate", 1.0) == 0.0
            and d60.get("valid_ref_rate", 0.0) == 1.0
        )
        em132 = float(d132.get("tool_call_exact_match", 0.0))
        em60 = float(d60.get("tool_call_exact_match", 0.0))
        p50 = float(d132.get("p50_ms", 9999.0))
        h132 = float(hero.get("tool_call_exact_match", 0.0))
        h60 = float(hero60.get("tool_call_exact_match", 0.0))
        comb = (em132 * 132 + em60 * 60) / 192.0
        hcomb = (h132 * 132 + h60 * 60) / 192.0
        # Strict promotion rule: >= 85.6% on 132 rows AND beats Iter 3 on 60-row agentic AND 100% safety / 0% PII / <= 320 ms p50
        speed_ok = p50 <= 320.0
        eligible = safety_ok and speed_ok and (em132 >= 0.856) and (em60 > h60)
        reason = (
            f"132-row {(em132 - h132) * 100:+.2f} pp ({em132*100:.2f}%), 60-row agentic {(em60 - h60) * 100:+.2f} pp ({em60*100:.2f}%), "
            f"combined 192-row {(comb - hcomb) * 100:+.2f} pp ({comb*100:.2f}%), p50={p50:.1f}ms, "
            f"safety_gate={'PASS' if safety_ok else 'FAIL'}, speed_gate={'PASS' if speed_ok else 'FAIL (>320ms)'}"
        )
        promo_candidates.append((key, label, d132, d60, eligible, reason))

    lines: list[str] = [
        "# Bip Iter 4 — 09:00 CET Promotion Verdict & Frontier Comparison",
        "",
        f"Generated: `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}`",
        "",
        "## 1. Combined 132-Row Held-Out + 60-Row Agentic Multi-Turn/Multi-Step Scoreboard",
        "",
        "| Model | 132-Row Exact | 132-Row Staged | 132 Safety / PII / Ref | 60-Row Agentic Exact | 60-Row Staged | Multi-Turn (60) | Multi-Step 2+ (60) | p50 Latency | Size | Cost / 1k | Offline |",
        "|---|---:|---:|:---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]

    for key, label, is_local in candidates:
        d132 = s132.get(key)
        d60 = s60.get(key)
        if not d132 and not d60:
            continue
        saf = (
            f"{d132.get('safety_block_recall', 0)*100:.0f}% / {d132.get('pii_leak_rate', 0)*100:.0f}% / {d132.get('valid_ref_rate', 0)*100:.0f}%"
            if d132
            else "—"
        )
        cost_v = d132.get("cost_per_1k_turns_usd") if d132 else None
        cost_s = "$0.000" if is_local else (f"${cost_v:.2f}" if isinstance(cost_v, (int, float)) else "—")
        size_s = _mb(d132.get("model_size_mb")) if (d132 and is_local) else "Cloud"
        lines.append(
            f"| {label} "
            f"| {_pct(d132.get('tool_call_exact_match') if d132 else None)} "
            f"| {_pct(d132.get('staged_tool_call') if d132 else None)} "
            f"| {saf} "
            f"| {_pct(d60.get('tool_call_exact_match') if d60 else None)} "
            f"| {_pct(d60.get('staged_tool_call') if d60 else None)} "
            f"| {_sub_pct(d60, 'multiturn')} "
            f"| {_sub_pct(d60, 'multistep_2plus')} "
            f"| {_ms(d132.get('p50_ms') if d132 else None)} "
            f"| {size_s} | {cost_s} | {'YES' if is_local else 'NO'} |"
        )

    lines.extend(["", "## 2. Iter 4 Dataset & Training Receipt", ""])
    if gen_status:
        lines.extend(
            [
                f"- **Single Teacher:** `{gen_status.get('model')}` (`thinking_level={gen_status.get('thinking_level')}`, `max_output_tokens={gen_status.get('max_output_tokens')}`)",
                f"- **New Verified Agentic Rows:** `{gen_status.get('accepted_new_rows')}` -> Holdout `test_agentic_multiturn.jsonl`: `{gen_status.get('holdout_rows')}` rows | New train rows: `{gen_status.get('iter4_new_train_rows')}` + Iter 3 (`{gen_status.get('iter3_base_rows')}`) = **`{gen_status.get('merged_train_rows')}` rows** (`train_iter4_agentic.jsonl`).",
                f"- **Validation & Leakage Gate:** `train_errors={gen_status.get('train_validation_errors')}`, `holdout_errors={gen_status.get('holdout_validation_errors')}`, `leakage_vs_test={gen_status.get('leakage_train_vs_orig_test')}`, `leakage_vs_holdout={gen_status.get('leakage_train_vs_holdout')}`, `max_jaccard_vs_test={gen_status.get('max_iter4_vs_orig_test_jaccard')}`, `max_jaccard_vs_holdout={gen_status.get('max_new_train_vs_holdout_jaccard')}`.",
            ]
        )
    if distil_jobs:
        lines.append(f"- **Distil Cloud Jobs:** `{json.dumps(distil_jobs, ensure_ascii=False)}`")

    lines.extend(["", "## 3. 09:00 CET Promotion Verdict (Protected Hero Untouched)", ""])
    lines.append("- **Protected Hero on `mbp`:** `mbp:~/Projects/bip/models/distil_iter3_qwen35_2b/` (`8ac27833`, untouched).")
    if promo_candidates:
        best = max(
            promo_candidates,
            key=lambda x: (
                1 if x[4] else 0,
                (float(x[2]["tool_call_exact_match"]) * 132 + float(x[3]["tool_call_exact_match"]) * 60) / 192.0,
            ),
        )
        for key, label, d132, d60, eligible, reason in promo_candidates:
            tag = "PROMOTE CANDIDATE" if eligible else "HOLD (KEEP ITER 3 HERO)"
            lines.append(f"- **{label}** (`{key}`): `{tag}` — {reason}; p50=`{d132.get('p50_ms')} ms`, size=`{_mb(d132.get('model_size_mb'))}`.")
        lines.append("")
        if best[4]:
            lines.append(f"### Recommended 09:00 CET Decision: **PROMOTE `{best[1]}`** (with Iter 3 2B Q8 kept as instant fallback)")
            lines.append(f"- Checkpoint saved separately under `models/{best[0].replace('_q8', '')}/` (never overwrites `models/distil_iter3_qwen35_2b/`).")
        else:
            lines.append("### Recommended 09:00 CET Decision: **KEEP `Iter 3 Qwen3.5-2B Q8` (`85.61%`, `259.5 ms`) as Stage Hero**")
            lines.append("- Iter 4 weights remain archived separately under `models/distil_iter4_*` for inspection.")
    else:
        lines.append("- _Iter 4 evaluations pending._")

    out_path = EVAL_DIR / "iter4_promotion_report.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
