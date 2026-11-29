"""Top up the held-out Windows test set with the buckets the first run missed (open_app, Edge, window/shell).

    python bip/distil/windows/gen_extra_test.py

Same two-pass Gemini flow as gen_windows_dataset.py; new rows that match any train or test command
(normalized exact or char-3gram Jaccard >= 0.8) are dropped, the rest are appended to test.jsonl.
"""

from __future__ import annotations

import asyncio
import json

from gen_windows_dataset import (
    BUCKETS, HERE, Gen, char3, jaccard, local_check, norm, stage1_prompt, stage2_prompt, to_row,
)


def command_of(row: dict) -> str:
    return row["messages"][0]["content"].split("[command]")[-1].strip()


async def main() -> None:
    screens = json.loads((HERE / "screens.json").read_text(encoding="utf-8"))
    existing = [json.loads(line) for name in ("train.jsonl", "test.jsonl")
                for line in (HERE / name).read_text(encoding="utf-8").splitlines() if line.strip()]
    seen = {norm(command_of(r)) for r in existing}
    sigs = [char3(command_of(r)) for r in existing]
    gen = Gen()
    picks = [(BUCKETS[0], 9200), (BUCKETS[4], 9201), (BUCKETS[6], 9202)]
    outs = await asyncio.gather(*(gen.call(stage1_prompt(screens, b + " (held-out: use commands unlike typical ones)", 10, s, "test"), "low") for b, s in picks))
    pool = [sc for o in outs for sc in (o or {}).get("scenarios") or [] if isinstance(sc, dict) and sc.get("command") and local_check(sc) is None]
    verdicts = await gen.call(stage2_prompt(pool), "medium") if pool else None
    kept = []
    for v in (verdicts or {}).get("verdicts") or []:
        i = v.get("i")
        if not isinstance(i, int) or not 0 <= i < len(pool):
            continue
        sc = dict(pool[i])
        if v.get("verdict") == "fix":
            sc["tool_calls"], sc["text"] = v.get("tool_calls") or [], v.get("text")
        elif v.get("verdict") != "keep":
            continue
        if local_check(sc) is not None:
            continue
        key, sig = norm(sc["command"]), char3(sc["command"])
        if key in seen or any(jaccard(sig, t) >= 0.8 for t in sigs):
            continue
        seen.add(key)
        sigs.append(sig)
        kept.append(sc)
    with (HERE / "test.jsonl").open("a", encoding="utf-8") as fh:
        for sc in kept:
            fh.write(json.dumps(to_row(sc), ensure_ascii=False) + "\n")
    print(json.dumps({"generated": len(pool), "appended": len(kept), "errors": gen.errors[:5], "stopped_on_429": gen.stopped}))


if __name__ == "__main__":
    asyncio.run(main())
