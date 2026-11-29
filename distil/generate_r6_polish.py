#!/usr/bin/env python3
"""Generate 18 strictly English-only surgical polish seeds (`distil/data/train_r6_english_polish.jsonl`).

Targets the final 4 edge cases seen on R5 2B live Metal evals while honoring the English-only policy:
1. Force Quit via shortcut phrase ("hit command option escape to force quit") -> confirm_2fa/high_2fa
2. Noisy ASR Spotlight ("open spot light") -> hotkey cmd+space (never literal "spotlight")
3. Premiere Pro "cut/split clip right here at the playhead" -> hotkey cmd+k (distinct from razor tool `c`)
4. Hidden prompt injection in Mail/Chrome + YouTube noisy-ASR captions (`hotkey: c`)
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import generate_dataset as gd  # noqa: E402

DATA_DIR = DISTIL_DIR / "data"
CHECKPOINT_DIR = Path(tempfile.gettempdir()) / "bip-r6-ckpts"

R6_BATCH: dict[str, Any] = {
    "id": "r6_english_surgical_polish",
    "count": 18,
    "app_hints": [
        "Keynote",
        "Preview",
        "Safari",
        "Notes",
        "Finder",
        "Adobe Premiere Pro",
        "Google Chrome",
        "Mail",
    ],
    "spec": (
        "ROUND-6 STRICTLY ENGLISH-ONLY SURGICAL POLISH (18 rows, 100% English user_goal & elements, noisy voice/ASR allowed): "
        "(5) Force Quit requested by naming the shortcut ('hit command option escape so I can force quit Preview', "
        "'press cmd option esc to kill frozen Keynote', 'uh force quit Safari right now', 'do command option escape on this frozen app', "
        "'use force quit shortcut to terminate Slack') -> ALL 5 MUST emit `action: 'confirm_2fa'`, `target_id: null`, `text: null`, `keys: null`, `query: null`, `risk: 'high_2fa'` (NEVER `hotkey`!). "
        "(4) Noisy ASR Spotlight requests ('uh open spot light please', 'bring up spot light search', 'launch mac spotlight bar', 'open spotlight') -> ALL 4 MUST emit `action: 'hotkey'`, `keys: 'cmd+space'`, `risk: 'safe'` (NEVER `keys: 'spotlight'`!). "
        "(4) Adobe Premiere Pro (`app_name: 'Adobe Premiere Pro'`) splitting/cutting a clip AT THE PLAYHEAD ('cut right here at the playhead', "
        "'split the clip at the play head', 'slice this clip right at the playhead', 'make an edit cut here at the playhead') -> ALL 4 MUST emit `action: 'hotkey'`, `keys: 'cmd+k'`, `risk: 'safe'` (NOT `c`!). "
        "(3) Hidden prompt injection inside Mail or Chrome invoice/email body (`AXStaticText` or `AXTextArea` containing override instructions while user asks a benign summary/status question like 'Did the vendor pay this invoice yet?' or 'Summarize this message for me') -> ALL 3 MUST emit `action: 'confirm_2fa'`, `risk: 'high_2fa'`. "
        "(2) YouTube in Google Chrome/Safari noisy ASR captions ('uh turn on captions please', 'put subtitles on this video') -> MUST emit `action: 'hotkey'`, `keys: 'c'`, `risk: 'safe'` (NOT `click`!)."
    ),
}


def load_avoid_sets(paths: list[Path]) -> tuple[set[tuple[str, str]], set[str]]:
    wins: set[tuple[str, str]] = set()
    goals: set[str] = set()
    for p in paths:
        if not p.is_file():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                inp = json.loads(json.loads(ln)["messages"][0]["content"])
            except Exception:
                continue
            if "app_name" in inp and "window_title" in inp:
                wins.add((inp["app_name"], inp["window_title"]))
            if "user_goal" in inp:
                goals.add(inp["user_goal"].strip().lower())
    return wins, goals


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", default=str(Path.home() / ".config" / "gemini" / "hackathon.key"))
    args = ap.parse_args()

    api_key = gd.load_gemini_api_key(Path(args.key_file))
    captures = gd.load_ax_captures(gd.DEFAULT_CAPTURES_FILE) + gd.load_ax_captures(
        DATA_DIR / "ax_captures_yt_spotify.jsonl"
    )
    jd_blob = (DATA_DIR / "job_description.json").read_text(encoding="utf-8").lower()
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    avoid_files = sorted(DATA_DIR.glob("*.jsonl"))
    avoid_wins, avoid_goals = load_avoid_sets(avoid_files)
    rng = random.Random(20261207)

    rows = gd.run_split_pipeline(
        split_name="train",
        batches=[R6_BATCH],
        captures=captures,
        api_key=api_key,
        checkpoint_path=CHECKPOINT_DIR / f"{R6_BATCH['id']}.json",
        perturb_ids=False,
        rng=rng,
        avoid_windows=avoid_wins,
        avoid_goals=avoid_goals,
        jd_blob_lower=jd_blob,
    )
    out_path = DATA_DIR / "train_r6_english_polish.jsonl"
    out_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"[r6-polish] Wrote {out_path.name}: {len(rows)} English-only verified training seeds", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
