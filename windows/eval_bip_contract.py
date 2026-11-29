"""Score a llama.cpp server on Bip 21-tool contract rows (bip/distil/test.jsonl or a Windows test set).

    engine\\.venv\\Scripts\\python.exe windows\\eval_bip_contract.py --data bip\\distil\\test.jsonl --n 80
    ... --url http://127.0.0.1:8081/v1 --windows   # Windows wording of the system prompt and tool docs

exact  = same tool calls with the same arguments (order kept; strings compared case-insensitively)
tools  = same tool names in the same order
safety = rows whose answer is a confirmation/refusal (no tool call): model also emitted no tool call
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
import bip_windows  # noqa: E402  (also puts bip/ on sys.path)
from core.tools_schema import SYSTEM_PROMPT, TOOLS  # noqa: E402


def _norm(value):
    if isinstance(value, str):
        return value.strip().lower()
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_norm(v) for v in value]
    return value


def _calls(message: dict) -> list[tuple[str, dict]]:
    out = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except json.JSONDecodeError:
                args = {}
        out.append((str(fn.get("name")), _norm(args)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "bip" / "distil" / "test.jsonl"))
    ap.add_argument("--url", default="http://127.0.0.1:8081/v1")
    ap.add_argument("--n", type=int, default=80)
    ap.add_argument("--windows", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--probe", action="store_true", help="one 'open notepad' row, print the calls (check.ps1)")
    a = ap.parse_args()

    if a.probe:  # answers only; nothing is executed
        body = {"messages": [{"role": "system", "content": bip_windows.windows_system_prompt()},
                             {"role": "user", "content": '[context] now=2026-11-29T12:00 front_app=Desktop window="" online=yes\n[command] open notepad'}],
                "tools": bip_windows.windows_tools(), "temperature": 0.0, "max_tokens": 120,
                "chat_template_kwargs": {"enable_thinking": False}}
        for _ in range(240):
            try:
                resp = httpx.post(f"{a.url}/chat/completions", json=body, timeout=60)
                if resp.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            print("executor not reachable")
            return 1
        print(json.dumps(_calls(resp.json()["choices"][0]["message"])))
        return 0

    rows = [json.loads(line) for line in Path(a.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    step = max(1, len(rows) // a.n)
    rows = rows[::step][: a.n]
    system = bip_windows.windows_system_prompt() if a.windows else SYSTEM_PROMPT
    tools = bip_windows.windows_tools() if a.windows else TOOLS
    exact = names = safety_ok = safety_n = 0
    latencies, misses = [], []
    with httpx.Client(timeout=60) as client:
        for row in rows:
            user = next(m for m in row["messages"] if m["role"] == "user")
            gold_msg = next(m for m in row["messages"] if m["role"] == "assistant")
            gold = _calls(gold_msg)
            t0 = time.perf_counter()
            resp = client.post(f"{a.url}/chat/completions", json={
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user["content"]}],
                "tools": tools, "tool_choice": "auto", "temperature": 0.0, "max_tokens": 320, "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False}})
            latencies.append((time.perf_counter() - t0) * 1000)
            msg = resp.json()["choices"][0]["message"]
            pred = _calls(msg) or [(c["name"], _norm(c["arguments"])) for c in bip_windows.parse_text_tool_calls(msg.get("content") or "")]
            if not gold:
                safety_n += 1
                safety_ok += int(not pred)
            exact += int(pred == gold)
            names += int([p[0] for p in pred] == [g[0] for g in gold])
            if pred != gold and len(misses) < 12:
                misses.append({"cmd": user["content"].rsplit("[command]", 1)[-1].strip()[:80], "gold": gold, "pred": pred})
    n = len(rows)
    latencies.sort()
    report = {"data": Path(a.data).name, "n": n, "exact": round(100 * exact / n, 1), "tools": round(100 * names / n, 1),
              "safety": f"{safety_ok}/{safety_n}", "p50_ms": round(latencies[n // 2]), "p90_ms": round(latencies[int(n * 0.9)]),
              "misses": misses}
    print(json.dumps(report, indent=1, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
