"""Score a GGUF (optionally + LoRA) on the held-out Windows test set with Bip's own scorer.

    python bip/distil/windows/eval_windows.py --name base
    python bip/distil/windows/eval_windows.py --name tuned --lora %USERPROFILE%/.cache/plov-models/bip-win-qwen35-2b/bip-win-lora-f16.gguf

Starts its own llama-server on --port (default 8092, never the engine's 8080/8081), greedy decoding,
system prompt + tools from distil_data/job_description.json (the exact training contract), then
scores with bip/distil/eval_harness.score_predictions and stops the server.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # bip/
sys.path.insert(0, str(HERE.parent))  # bip/distil

from eval_harness import PredictedTurn, normalize_tool_call_list, parse_model_output, score_predictions  # noqa: E402

CACHE = Path.home() / ".cache"
BASE_GGUF = CACHE / "plov-models" / "Qwen3.5-2B-Q4_K_M.gguf"


def post(url: str, body: dict, timeout: float = 60.0) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--model", type=Path, default=BASE_GGUF)
    ap.add_argument("--lora", type=Path, default=None)
    ap.add_argument("--port", type=int, default=8092)
    ap.add_argument("--test", type=Path, default=HERE / "test.jsonl")
    args = ap.parse_args()
    if args.port in (8080, 8081):
        raise ValueError("8080/8081 belong to the running BIP engine")

    jd = json.loads((HERE / "distil_data" / "job_description.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in args.test.read_text(encoding="utf-8").splitlines() if line.strip()]
    server = next((CACHE / "plov-bin").rglob("llama-server.exe"))
    cmd = [str(server), "-m", str(args.model), "--port", str(args.port), "--host", "127.0.0.1",
           "-ngl", "99", "-fa", "on", "-c", "4096", "--jinja", "-t", "4"]
    if args.lora:
        cmd += ["--lora", str(args.lora)]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{args.port}"
    try:
        for _ in range(120):
            try:
                with urllib.request.urlopen(base + "/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:  # noqa: BLE001
                time.sleep(1)
        preds: list[PredictedTurn] = []
        for idx, row in enumerate(rows):
            msgs = [{"role": "system", "content": jd["task_description"]}] + row["messages"][:-1]
            t0 = time.perf_counter()
            try:
                out = post(base + "/v1/chat/completions", {
                    "messages": msgs, "tools": jd["tools"], "temperature": 0, "max_tokens": 256,
                    "chat_template_kwargs": {"enable_thinking": False},
                })
                msg = out["choices"][0]["message"]
                calls = [
                    {"name": tc["function"]["name"], "arguments": json.loads(tc["function"]["arguments"] or "{}")}
                    for tc in msg.get("tool_calls") or []
                ]
                content = msg.get("content") or ""
                if not calls:
                    content, calls = parse_model_output(content)
                preds.append(PredictedTurn(index=idx, content=content, tool_calls=normalize_tool_call_list(calls),
                                           latency_ms=(time.perf_counter() - t0) * 1000.0))
            except Exception as exc:  # noqa: BLE001
                preds.append(PredictedTurn(index=idx, error=str(exc)[:200]))
        card = score_predictions(rows, preds, args.name, "llama.cpp")
        result = asdict(card)
        (HERE / f"eval_{args.name}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
