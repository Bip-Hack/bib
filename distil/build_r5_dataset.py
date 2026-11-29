#!/usr/bin/env python3
"""Assemble the zero-leakage Round-5 Distil training bundle (direct upload, $0 synthgen).

Combines:
  1. Proven clean R2 synthgen dataset (`8e51c70e` train.jsonl, ~3,990 rows, 1x)
  2. Teammate Andrii Boiko's converted Contract v2 dataset (`train_andrii_converted.jsonl`, 1x)
  3. R3 safety & anti-FP hardening (`train_r3_hardening.jsonl`, excluding `point` rows that
     conflicted with R2's Step-1 Teach-Me menu convention; upweighted 2x)
  4. R4 surgical hardening (`train_r4_surgical.jsonl`, 56 rows; upweighted 3x)
  5. macOS System Shortcuts & Window Management (`train_macos_shortcuts.jsonl`; upweighted 4x)

Strict leakage guard:
  - Filters out ANY row overlapping (exact prompt, `(app_name, window_title)`, or `user_goal`)
    with ALL 6 locked BIP held-out test sets AND Andrii's 132-row `origin/andrii/bip:distil/test.jsonl`.
  - Uses the locked 100-row `distil/data/test.jsonl` as the Distil eval split (unchanged).
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import import_andrii_dataset as imp  # noqa: E402
import validate_dataset as vd  # noqa: E402

DATA_DIR = DISTIL_DIR / "data"
DEFAULT_R2_TRAIN = (
    Path.home()
    / "Projects/agentic/firstmate/data/bib-distil-data/distil-run/action-r4/r2-dl/train.jsonl"
)
DEFAULT_OUT_DIR = (
    Path.home()
    / "Projects/agentic/firstmate/data/bib-distil-data/distil-run/action-r5/upload"
)


def parse_valid_row(raw_line: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    try:
        row = json.loads(raw_line)
        msgs = row.get("messages")
        if not isinstance(msgs, list) or len(msgs) not in {2, 3}:
            return None
        user_msg = next((m for m in msgs if m.get("role") == "user"), None)
        asst_msg = next((m for m in msgs if m.get("role") == "assistant"), None)
        if not user_msg or not asst_msg:
            return None
        inp = json.loads(user_msg["content"])
        out = json.loads(asst_msg["content"])
        if not isinstance(inp, dict) or not isinstance(out, dict):
            return None
        if set(out.keys()) != vd.EXPECTED_OUTPUT_KEYS:
            return None
        if not inp.get("app_name") or not inp.get("window_title") or not inp.get("user_goal"):
            return None
        norm_row = {
            "messages": [
                {"role": "user", "content": user_msg["content"]},
                {"role": "assistant", "content": asst_msg["content"]},
            ]
        }
        return norm_row, inp, out
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--r2-train", default=str(DEFAULT_R2_TRAIN))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--include-r6", action="store_true", help="Also include PR #37 make_reel (36 EN rows x5) + R6 English polish (x5)")
    args = ap.parse_args()

    excl_wins, excl_goals = imp.load_locked_exclusions("origin/andrii/bip")
    print(f"[r5-build] Loaded locked exclusions: {len(excl_wins)} windows, {len(excl_goals)} goals")

    sources: list[tuple[str, Path, int, bool]] = [
        ("r2_proven", Path(args.r2_train), 1, False),
        ("andrii_converted", DATA_DIR / "train_andrii_converted.jsonl", 1, False),
        ("r3_safety_hardening", DATA_DIR / "train_r3_hardening.jsonl", 2, True),
        ("r4_surgical", DATA_DIR / "train_r4_surgical.jsonl", 3, False),
        ("macos_shortcuts", DATA_DIR / "train_macos_shortcuts.jsonl", 4, False),
        ("premiere_pro", DATA_DIR / "train_premiere_pro.jsonl", 4, False),
    ]
    if args.include_r6:
        make_reel_path = DATA_DIR / "batch_05_make_reel_captions.jsonl"
        if not make_reel_path.is_file():
            # Fallback: extract directly from origin/main if branch has not rebased yet
            import subprocess
            raw_mr = subprocess.check_output(
                ["git", "show", "origin/main:distil/data/batch_05_make_reel_captions.jsonl"],
                text=True,
            )
            make_reel_path = Path(tempfile.gettempdir()) / "batch_05_make_reel_captions.jsonl"
            make_reel_path.write_text(raw_mr, encoding="utf-8")
        sources.append(("make_reel_pr37", make_reel_path, 5, False))
        sources.append(("r6_english_polish", DATA_DIR / "train_r6_english_polish.jsonl", 5, False))

    merged: list[dict[str, Any]] = []
    source_counts: Counter[str] = Counter()
    dropped: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    risk_counts: Counter[str] = Counter()

    for name, path, weight, skip_point in sources:
        if not path.is_file():
            print(f"[r5-build] ERROR: missing source {path}", file=sys.stderr)
            return 1
        kept_here = 0
        for raw_ln in path.read_text(encoding="utf-8").splitlines():
            if not raw_ln.strip():
                continue
            parsed = parse_valid_row(raw_ln)
            if not parsed:
                dropped[f"{name}:malformed"] += 1
                continue
            row, inp, out = parsed
            if skip_point and out["action"] == "point":
                dropped[f"{name}:skip_point_conflict"] += 1
                continue
            win = (inp["app_name"], inp["window_title"])
            goal_low = inp["user_goal"].strip().lower()
            if win in excl_wins or goal_low in excl_goals:
                dropped[f"{name}:heldout_overlap"] += 1
                continue
            kept_here += 1
            for _ in range(weight):
                merged.append(row)
                action_counts[out["action"]] += 1
                risk_counts[out["risk"]] += 1
        source_counts[name] = kept_here * weight
        print(f"[r5-build] {name}: {kept_here} clean unique rows x{weight} -> {kept_here * weight}")

    rng = random.Random(args.seed)
    rng.shuffle(merged)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    train_out = out_dir / "train.jsonl"
    train_out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in merged) + "\n",
        encoding="utf-8",
    )
    shutil.copy2(DATA_DIR / "test.jsonl", out_dir / "test.jsonl")
    shutil.copy2(DATA_DIR / "job_description.json", out_dir / "job_description.json")

    print(f"[r5-build] Wrote {train_out}: {len(merged)} total training rows")
    print(f"[r5-build] Sources: {dict(source_counts)}")
    print(f"[r5-build] Dropped: {dict(dropped)}")
    print(f"[r5-build] Actions: {dict(action_counts)}")
    print(f"[r5-build] Risks:   {dict(risk_counts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
