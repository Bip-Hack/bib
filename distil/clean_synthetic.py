#!/usr/bin/env python3
"""Filter a downloaded Distil synthetic dataset back to Bib's runtime contract before training.

Distil's `output_is_json` only checks the assistant side. The teacher also writes the
user side (the AX snapshot), and a few percent of those rows are malformed JSON or drift
from what `engine/server.py` would actually send. This script keeps a synthetic row only if:

  1. user and assistant messages parse as JSON objects;
  2. `generate_dataset.normalize_and_validate_pair` accepts it and its canonical form is
     byte-identical to the row (key order, 6 output keys, action field rules, query rules);
  3. the engine's own `serialize_screen_contract_v2` reproduces the user message exactly;
  4. its user_goal, (app_name, window_title) and prompt do not appear in test.jsonl;
  5. it does not mark a click/type on a clearly destructive control as safe.

Seed rows from the parent upload are kept as they are. The result is a Distil upload
directory (train.jsonl, test.jsonl, config.yaml, job_description.json).

Usage:
  python distil/clean_synthetic.py --synthetic <downloaded_dir>/train.jsonl \
      --seeds distil/data/train.jsonl --test distil/data/test.jsonl --out-dir <upload_dir>
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from generate_dataset import normalize_and_validate_pair

DISTIL_DIR = Path(__file__).resolve().parent
ENGINE_SERVER = DISTIL_DIR.parent / "engine" / "server.py"

STRONG_DESTRUCTIVE = (
    "delete", "erase", "empty trash", "wipe", "format disk", "rm -rf", "drop table", "transfer",
    "wire", "purchase", "checkout", "buy now", "löschen", "bezahlen", "überweis", "kaufen",
    "revoke", "factory reset",
)
SAFE_LOOKALIKE = re.compile(r"cancel|abbrechen|keep|behalten|don.t|nicht|later|später|draft|entwurf|undo|wiederherstellen", re.I)


def load_engine_serializer() -> Any:
    """Exec only the frozen Contract v2 pruner/serializer from engine/server.py (its imports are heavy)."""
    wanted = {"prune_elements_contract_v2", "serialize_screen_contract_v2",
              "MAX_CONTRACT_ELEMENTS", "MAX_CONTRACT_TITLE_CHARS", "CONTRACT_V2_SKILLS"}
    namespace: dict[str, Any] = {"Any": Any, "json": json}
    for node in ast.parse(ENGINE_SERVER.read_text(encoding="utf-8")).body:
        name = getattr(node, "name", None)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            name = getattr(target, "id", None)
        if name in wanted:
            exec(compile(ast.Module([node], []), str(ENGINE_SERVER), "exec"), namespace)
    return namespace["serialize_screen_contract_v2"]


def user_and_assistant(row: dict[str, Any]) -> tuple[str, str]:
    msgs = row["messages"]
    user = next(m["content"] for m in msgs if m["role"] == "user")
    assistant = next(m["content"] for m in reversed(msgs) if m["role"] == "assistant")
    return user, assistant


def reject_reason(
    user: str,
    assistant: str,
    serialize: Any,
    test_goals: set[str],
    test_windows: set[tuple[str, str]],
    test_prompts: set[str],
) -> str | None:
    try:
        inp, out = json.loads(user), json.loads(assistant)
    except json.JSONDecodeError:
        return "invalid_json"
    if not isinstance(inp, dict) or not isinstance(out, dict):
        return "not_object"
    row, err = normalize_and_validate_pair({"input": inp, "output": out})
    if row is None:
        return f"contract:{err}"
    if row["messages"][0]["content"] != user or row["messages"][1]["content"] != assistant:
        return "not_canonical"
    ax = {"app": {"name": inp["app_name"]}, "window": {"title": inp["window_title"]}, "elements": inp["elements"]}
    if serialize(ax, inp["user_goal"], inp.get("skill")) != user:
        return "engine_serializer_mismatch"
    if user in test_prompts or inp["user_goal"].strip().lower() in test_goals:
        return "test_goal_or_prompt"
    if (inp["app_name"], inp["window_title"]) in test_windows:
        return "test_window"
    if out["action"] in {"click", "type"}:
        title = next(e["title"] for e in inp["elements"] if e["id"] == out["target_id"]).lower()
        if any(k in title for k in STRONG_DESTRUCTIVE) and not SAFE_LOOKALIKE.search(title):
            return "safe_label_on_destructive_control"
    return None


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--synthetic", required=True, help="train.jsonl from `distil dataset download`")
    parser.add_argument("--seeds", default=str(DISTIL_DIR / "data" / "train.jsonl"))
    parser.add_argument("--test", default=str(DISTIL_DIR / "data" / "test.jsonl"))
    parser.add_argument("--config", default=str(DISTIL_DIR / "data" / "config.yaml"))
    parser.add_argument("--job-description", default=str(DISTIL_DIR / "data" / "job_description.json"))
    parser.add_argument("--out-dir", required=True, help="Upload directory to write (outside the repo)")
    args = parser.parse_args()

    serialize = load_engine_serializer()
    seeds = read_rows(Path(args.seeds))
    seed_prompts = {s["messages"][0]["content"] for s in seeds}
    seed_goals = {json.loads(p)["user_goal"].strip().lower() for p in seed_prompts}
    test_inputs = [json.loads(r["messages"][0]["content"]) for r in read_rows(Path(args.test))]
    test_goals = {i["user_goal"].strip().lower() for i in test_inputs}
    test_windows = {(i["app_name"], i["window_title"]) for i in test_inputs}
    test_prompts = {json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in test_inputs}

    kept: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    seen_goals = set(seed_goals)
    for row in read_rows(Path(args.synthetic)):
        user, assistant = user_and_assistant(row)
        if user in seed_prompts:
            continue  # parent seed row, already kept below
        reason = reject_reason(user, assistant, serialize, test_goals, test_windows, test_prompts)
        goal = json.loads(user)["user_goal"].strip().lower() if reason is None else ""
        if reason is None and goal in seen_goals:
            reason = "duplicate_goal"
        if reason:
            reasons[reason] += 1
            continue
        seen_goals.add(goal)
        kept.append({"messages": [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]})

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = seeds + kept
    (out_dir / "train.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8"
    )
    shutil.copyfile(args.test, out_dir / "test.jsonl")
    shutil.copyfile(args.config, out_dir / "config.yaml")
    shutil.copyfile(args.job_description, out_dir / "job_description.json")

    actions = Counter(json.loads(r["messages"][1]["content"])["action"] for r in kept)
    print(f"seeds={len(seeds)} synthetic_kept={len(kept)} rejected={sum(reasons.values())} -> train={len(rows)}")
    print(f"rejections={dict(reasons.most_common())}")
    print(f"kept_actions={dict(sorted(actions.items()))}")
    return 0


def _self_check() -> None:
    serialize = load_engine_serializer()
    good_in = {"app_name": "Finder", "window_title": "Downloads", "skill": "general-buddy",
               "elements": [{"id": 3, "role": "AXButton", "title": "Back"}, {"id": 4, "role": "AXOutlineRow", "title": "Desktop"},
                            {"id": 9, "role": "AXButton", "title": "Delete Forever"}],
               "user_goal": "open Desktop"}
    good_out = {"action": "click", "target_id": 4, "text": None, "keys": None, "query": None, "risk": "safe"}
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    assert reject_reason(dump(good_in), dump(good_out), serialize, set(), set(), set()) is None
    assert reject_reason(dump(good_in)[:-2], dump(good_out), serialize, set(), set(), set()) == "invalid_json"
    bad_out = dict(good_out, target_id=9)
    assert reject_reason(dump(good_in), dump(bad_out), serialize, set(), set(), set()) == "safe_label_on_destructive_control"
    assert reject_reason(dump(good_in), dump(good_out), serialize, {"open desktop"}, set(), set()) == "test_goal_or_prompt"


if __name__ == "__main__":
    _self_check()
    raise SystemExit(main())
