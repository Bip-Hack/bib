"""Measure core/chat_brain.py on this Mac: load, first token, think tokens and total per prompt (offline).

Usage: .venv/bin/python scripts/bench_chat_brain.py [models/chat/<name>] [--runs 2]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chat_brain as cb

PROMPTS = ["tell me a joke", "why is the sky blue", "you're so cute", "what do you think about Berlin",
           "how are you today", "who are you"]


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?", default="")
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    path = Path(args.model) if args.model else cb.resolve_chat_model_path()
    if path is None:
        print("no chat model found")
        return 1
    brain = cb.ChatBrain(path, log=print)
    t0 = time.perf_counter()
    brain.start_warmup().result()
    print(f"model={path} ready={brain.ready()} load+warm={(time.perf_counter() - t0) * 1000:.0f} ms")
    ctx = {"front_app": "Finder", "window_title": "Desktop"}
    for _ in range(args.runs):
        for p in PROMPTS:
            t = time.perf_counter()
            out = await brain.answer(p, ctx, [])
            s = brain.last_stats
            print(f"{(time.perf_counter() - t) * 1000:6.0f} ms  ttft={s.get('first_token_ms', 0):4.0f}  "
                  f"think={s.get('think_tokens', 0):3.0f}  ans={s.get('answer_tokens', 0):3.0f}  {p!r} -> {out!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
