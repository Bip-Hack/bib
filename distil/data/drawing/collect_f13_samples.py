#!/usr/bin/env python3
"""Collect live F13 SVG generations and pair them with Bib Drawing DSL training rows.

Reads F13_API_KEY from env or `~/.config/f13/hack.key` (never logs the key).
Requires an `f13_sk_live_*` key for https://api.f13.com/v1/generations (or a custom
`F13_API_BASE_URL`). Saves raw F13 SVGs + latency metrics to an output directory and
optionally appends Distil-ready rows.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "engine"))

from f13_draw import F13DrawManager  # noqa: E402

DEFAULT_PROMPTS = [
    "Explain how users, orders, and line_items tables relate in SQL",
    "Chart monthly spending: Housing 1250 EUR, Food 460 EUR, Travel 290 EUR, Tools 140 EUR",
    "Diagram a FastAPI request flow from client through auth middleware to database",
    "Explain TCP 3-way handshake with SYN, SYN-ACK, and ACK arrows",
    "Compare Git rebase vs Git merge commit history",
    "Diagram React state update to virtual DOM diff and browser paint",
]


async def run_collect(out_dir: Path, prompts: list[str], mode: str) -> None:
    mgr = F13DrawManager()
    status = mgr.get_status()
    print(json.dumps({k: v for k, v in status.items() if "key" not in k or k.endswith("_status") or k.endswith("_source")}, indent=2))
    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for idx, prompt in enumerate(prompts):
        final = None
        async for ev in mgr.stream_generate(prompt, mode=mode, use_llm=False):
            if ev.get("event") == "complete":
                final = ev["drawing"]
        if final:
            svg_file = out_dir / f"sample_{idx + 1:02d}.svg"
            svg_file.write_text(final["svg"], encoding="utf-8")
            records.append(
                {
                    "prompt": prompt,
                    "provider": final["provider"],
                    "ttfs_ms": final["ttfs_ms"],
                    "total_ms": final["total_ms"],
                    "bytes_sent_cloud": final["bytes_sent_cloud"],
                    "parts_count": len(final.get("parts") or []),
                    "svg_file": str(svg_file),
                }
            )
            print(
                f"[{idx + 1}/{len(prompts)}] provider={final['provider']} "
                f"ttfs={final['ttfs_ms']}ms total={final['total_ms']}ms "
                f"parts={len(final.get('parts') or [])}"
            )
    (out_dir / "manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path(tempfile.gettempdir()) / "bib-f13-collected")
    parser.add_argument("--mode", choices=("auto", "f13", "local"), default="auto")
    args = parser.parse_args()
    asyncio.run(run_collect(args.out_dir, DEFAULT_PROMPTS, args.mode))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
