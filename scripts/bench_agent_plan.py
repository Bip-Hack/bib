"""Measure agent-mode planning with the local smart model on this Mac (offline).

Usage: .venv/bin/python scripts/bench_agent_plan.py [models/chat/<name>]
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import agent_mode as am
from core import chat_brain as cb

REQUESTS = ["find a good pizza place nearby and open it in maps", "help me write an email to my landlord",
            "compare the iPhone 17 and the Pixel 10", "figure out how to turn on dark mode"]


async def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else cb.resolve_chat_model_path()
    if path is None:
        print("no chat model found")
        return 1
    brain = cb.ChatBrain(path, log=print)
    cb.install(brain)
    t0 = time.perf_counter()
    brain.start_warmup().result()
    print(f"model={path.name} load+warm={(time.perf_counter() - t0) * 1000:.0f} ms")
    for req in REQUESTS:
        t = time.perf_counter()
        raw = await cb.complete(am._plan_messages(req, {"front_app": "Finder"}, None),
                                think_budget=am.PLAN_THINK_BUDGET, max_tokens=am.PLAN_MAX_TOKENS, timeout=15)
        s = brain.last_stats
        steps, say = am.parse_plan(raw or "")
        print(f"{(time.perf_counter() - t) * 1000:6.0f} ms think={s.get('think_tokens', 0):.0f} "
              f"out={s.get('answer_tokens', 0):.0f} {req!r}\n    {steps} say={say!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
