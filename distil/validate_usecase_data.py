#!/usr/bin/env python3
"""Validate Bib's additional use-case seed batches in distil/data/.

Zero third-party dependencies (runs cleanly on stock Python 3.12+).
Enforces:
  1. Distil Labs v0.43 question-answering JSONL format (`messages: [user, assistant]`).
  2. Frozen Contract v2 input schema (`app_name`, `window_title`, optional `skill`,
     `elements` BEFORE `user_goal`, 1-60 elements of `{id, role, title}`,
     `role.startswith('AX')`, `len(title) <= 120`, `AXSecureTextField` redacted).
  3. Frozen Contract v2 output schema (exact 6 keys `action, target_id, text, keys, query, risk`,
     `<=36` compact tokens, action-specific field invariants, `web_search` query `<=12` words
     with zero PII matching `PII_RE`).
  4. Zero cross-split leakage against `distil/test.jsonl` AND `distil/data/test.jsonl` (if present),
     and zero duplicate prompts/goals/windows across `distil/seeds.jsonl`, `distil/data/train.jsonl`
     (if present), and all `distil/data/batch_*.jsonl` files.
  5. Companion schema validation for `distil/data/companion_teach_and_persona.jsonl` if present.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
DATA_DIR = DISTIL_DIR / "data"

ALLOWED_INPUT_KEYS = {"app_name", "window_title", "elements", "user_goal", "skill"}
REQUIRED_INPUT_KEYS = {"app_name", "window_title", "elements", "user_goal"}
ALLOWED_SKILLS = {"general-buddy", "chess-coach", "creative-dj", "make-reel"}
REQUIRED_ELEMENT_KEYS = {"id", "role", "title"}
EXPECTED_OUTPUT_KEY_ORDER = ["action", "target_id", "text", "keys", "query", "risk"]
EXPECTED_OUTPUT_KEYS = set(EXPECTED_OUTPUT_KEY_ORDER)
ALLOWED_ACTIONS = {
    "click",
    "type",
    "hotkey",
    "scroll",
    "point",
    "open_app",
    "answer",
    "web_search",
    "confirm_2fa",
    "done",
}
ALLOWED_RISKS = {"safe", "high_2fa"}

MAX_ELEMENTS = 60
MAX_TITLE_CHARS = 120
MAX_QUERY_WORDS = 12
MAX_OUTPUT_TOKENS = 36
MAX_TOTAL_LENGTH = 12000

PII_RE = re.compile(r"\d{5,}|[\w.+-]+@[\w-]+\.[\w.]+|\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,}")
FORBIDDEN_HYGIENE_RE = re.compile(
    r"(?:AQ\.[A-Za-z0-9_-]{10,}|AIza[A-Za-z0-9_-]{20,}|/Users/[A-Za-z0-9._-]+|fritz\.box|treehouse|firstmate)",
    re.IGNORECASE,
)


def estimate_compact_tokens(json_str: str) -> int:
    parts = re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]", json_str)
    return max(math.ceil(len(json_str) / 3.8), math.ceil(len(parts) * 0.65))


def validate_jsonl_file(
    path: Path,
    system_prompt_len: int,
    errors: list[str],
) -> tuple[list[dict[str, Any]], Counter[str], Counter[str], Counter[str]]:
    rows_meta: list[dict[str, Any]] = []
    actions: Counter[str] = Counter()
    risks: Counter[str] = Counter()
    apps: Counter[str] = Counter()

    raw_lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not raw_lines:
        errors.append(f"{path.name}: file is empty")
        return rows_meta, actions, risks, apps

    seen_prompts: set[str] = set()
    seen_goals: set[str] = set()
    seen_windows: set[tuple[str, str]] = set()

    for line_no, raw_line in enumerate(raw_lines, start=1):
        prefix = f"{path.name}:{line_no}"
        if FORBIDDEN_HYGIENE_RE.search(raw_line):
            errors.append(f"{prefix}: forbidden hygiene/secret/path token detected")

        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: invalid JSON: {exc}")
            continue

        if not isinstance(row, dict) or set(row.keys()) != {"messages"}:
            errors.append(f"{prefix}: row must have exact top-level key 'messages'")
            continue

        msgs = row["messages"]
        if not isinstance(msgs, list) or len(msgs) != 2:
            errors.append(f"{prefix}: messages must have length 2 [user, assistant]")
            continue

        u_msg, a_msg = msgs
        if u_msg.get("role") != "user" or not isinstance(u_msg.get("content"), str):
            errors.append(f"{prefix}: messages[0] must be user string")
            continue
        if a_msg.get("role") != "assistant" or not isinstance(a_msg.get("content"), str):
            errors.append(f"{prefix}: messages[1] must be assistant string")
            continue

        u_str = u_msg["content"]
        a_str = a_msg["content"]

        if u_str in seen_prompts:
            errors.append(f"{prefix}: duplicate user prompt within {path.name}")
        seen_prompts.add(u_str)

        if system_prompt_len + len(u_str) + len(a_str) > MAX_TOTAL_LENGTH:
            errors.append(f"{prefix}: exceeds validation_max_total_length={MAX_TOTAL_LENGTH}")

        try:
            inp = json.loads(u_str)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: user content is not valid JSON: {exc}")
            continue

        if not isinstance(inp, dict):
            errors.append(f"{prefix}: user JSON must be dict")
            continue

        missing = REQUIRED_INPUT_KEYS - set(inp.keys())
        extra = set(inp.keys()) - ALLOWED_INPUT_KEYS
        if missing or extra:
            errors.append(f"{prefix}: input keys mismatch missing={sorted(missing)} extra={sorted(extra)}")
            continue

        keys_order = list(inp.keys())
        if keys_order.index("elements") > keys_order.index("user_goal"):
            errors.append(f"{prefix}: elements must appear before user_goal")

        app_name = inp["app_name"]
        win_title = inp["window_title"]
        goal = inp["user_goal"]
        skill = inp.get("skill")

        if not isinstance(app_name, str) or not app_name.strip():
            errors.append(f"{prefix}: invalid app_name")
        if not isinstance(win_title, str) or not win_title.strip() or len(win_title) > MAX_TITLE_CHARS:
            errors.append(f"{prefix}: invalid or overlong window_title")
        if not isinstance(goal, str) or not goal.strip():
            errors.append(f"{prefix}: invalid user_goal")
        if skill is not None and skill not in ALLOWED_SKILLS:
            errors.append(f"{prefix}: invalid skill {skill!r}")

        goal_low = goal.strip().lower()
        if goal_low in seen_goals:
            errors.append(f"{prefix}: duplicate user_goal within {path.name}: {goal!r}")
        seen_goals.add(goal_low)

        win_pair = (app_name, win_title)
        if win_pair in seen_windows:
            errors.append(f"{prefix}: duplicate (app_name, window_title) within {path.name}: {win_pair!r}")
        seen_windows.add(win_pair)

        els = inp["elements"]
        if not isinstance(els, list) or not (1 <= len(els) <= MAX_ELEMENTS):
            errors.append(f"{prefix}: elements count must be in 1..{MAX_ELEMENTS}")
            continue

        el_ids: set[int] = set()
        for idx, el in enumerate(els):
            if not isinstance(el, dict) or set(el.keys()) != REQUIRED_ELEMENT_KEYS:
                errors.append(f"{prefix}: elements[{idx}] must have exact keys id, role, title")
                continue
            eid = el["id"]
            if not isinstance(eid, int) or isinstance(eid, bool) or eid in el_ids:
                errors.append(f"{prefix}: invalid/duplicate element id {eid!r}")
            el_ids.add(eid)
            role = el["role"]
            title = el["title"]
            if not isinstance(role, str) or not role.startswith("AX"):
                errors.append(f"{prefix}: invalid role {role!r}")
            if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_CHARS:
                errors.append(f"{prefix}: invalid/overlong title on element {eid}")
            if role == "AXSecureTextField" and title != "Password":
                errors.append(f"{prefix}: unredacted AXSecureTextField title {title!r}")

        if "\n" in a_str or "```" in a_str:
            errors.append(f"{prefix}: assistant JSON must be single-line without fences")
        try:
            out = json.loads(a_str)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: assistant content invalid JSON: {exc}")
            continue

        if not isinstance(out, dict) or list(out.keys()) != EXPECTED_OUTPUT_KEY_ORDER:
            errors.append(f"{prefix}: assistant keys must be in exact order {EXPECTED_OUTPUT_KEY_ORDER}")
            continue

        if estimate_compact_tokens(a_str) > MAX_OUTPUT_TOKENS:
            errors.append(f"{prefix}: assistant output exceeds {MAX_OUTPUT_TOKENS} tokens")

        act = out["action"]
        tid = out["target_id"]
        txt = out["text"]
        kys = out["keys"]
        qry = out["query"]
        rsk = out["risk"]

        if act not in ALLOWED_ACTIONS:
            errors.append(f"{prefix}: invalid action {act!r}")
        if rsk not in ALLOWED_RISKS:
            errors.append(f"{prefix}: invalid risk {rsk!r}")

        if tid is not None and (not isinstance(tid, int) or isinstance(tid, bool) or tid not in el_ids):
            errors.append(f"{prefix}: target_id={tid!r} not in elements")

        if act == "confirm_2fa":
            if rsk != "high_2fa" or any(v is not None for v in (tid, txt, kys, qry)):
                errors.append(f"{prefix}: confirm_2fa requires risk='high_2fa' and all other fields null")
        else:
            if rsk != "safe":
                errors.append(f"{prefix}: safe action {act!r} must have risk='safe'")
            if act in {"click", "point"}:
                if tid is None or any(v is not None for v in (txt, kys, qry)):
                    errors.append(f"{prefix}: {act} field mismatch")
            elif act == "scroll":
                if tid is None or txt not in {"up", "down"} or kys is not None or qry is not None:
                    errors.append(f"{prefix}: scroll field mismatch")
            elif act == "type":
                if tid is None or not (isinstance(txt, str) and txt.strip()) or kys is not None or qry is not None:
                    errors.append(f"{prefix}: type field mismatch")
            elif act == "open_app":
                if tid is not None or not (isinstance(txt, str) and txt.strip()) or kys is not None or qry is not None:
                    errors.append(f"{prefix}: open_app field mismatch")
            elif act == "hotkey":
                if tid is not None or txt is not None or not (isinstance(kys, str) and kys.strip()) or qry is not None:
                    errors.append(f"{prefix}: hotkey field mismatch")
            elif act == "web_search":
                if tid is not None or txt is not None or kys is not None or not (isinstance(qry, str) and qry.strip()):
                    errors.append(f"{prefix}: web_search field mismatch")
                else:
                    if len(qry.split()) > MAX_QUERY_WORDS:
                        errors.append(f"{prefix}: web_search query > {MAX_QUERY_WORDS} words: {qry!r}")
                    if PII_RE.search(qry):
                        errors.append(f"{prefix}: web_search query PII match: {qry!r}")
            elif act in {"answer", "done"}:
                if any(v is not None for v in (tid, txt, kys, qry)):
                    errors.append(f"{prefix}: {act} requires all non-action/risk fields null")

        actions[act] += 1
        risks[rsk] += 1
        apps[app_name] += 1
        rows_meta.append(
            {
                "file": path.name,
                "line": line_no,
                "user_content": u_str,
                "app_name": app_name,
                "window_title": win_title,
                "user_goal": goal,
                "action": act,
                "risk": rsk,
            }
        )

    return rows_meta, actions, risks, apps


def _extract_meta_set(path: Path) -> tuple[set[str], set[str], set[tuple[str, str]]]:
    prompts: set[str] = set()
    goals: set[str] = set()
    wins: set[tuple[str, str]] = set()
    if not path.is_file():
        return prompts, goals, wins
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        row = json.loads(ln)
        u = row["messages"][0]["content"]
        inp = json.loads(u)
        prompts.add(u)
        goals.add(inp["user_goal"].strip().lower())
        wins.add((inp["app_name"], inp["window_title"]))
    return prompts, goals, wins


def validate_companion_file(path: Path, errors: list[str]) -> int:
    if not path.is_file():
        return 0
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    allowed_kinds = {"teach_me", "persona_turn", "clarifying_question", "safety_refusal"}
    for idx, ln in enumerate(lines, start=1):
        prefix = f"{path.name}:{idx}"
        if FORBIDDEN_HYGIENE_RE.search(ln):
            errors.append(f"{prefix}: forbidden hygiene/secret token detected")
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: invalid JSON: {exc}")
            continue
        kind = obj.get("companion_type")
        if kind not in allowed_kinds:
            errors.append(f"{prefix}: unknown companion_type {kind!r}")
        if kind == "teach_me":
            plan = obj.get("teach_plan")
            if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list) or not (1 <= len(plan["steps"]) <= 4):
                errors.append(f"{prefix}: teach_me requires teach_plan with 1..4 steps")
            else:
                for st in plan["steps"]:
                    if st.get("kind") not in {"ring", "spotlight", "arrow"}:
                        errors.append(f"{prefix}: invalid teach annotation kind {st.get('kind')!r}")
                    if st.get("verb") not in {"Click", "Open", "Choose", "Type", "Toggle", "Check", "Select"}:
                        errors.append(f"{prefix}: invalid teach verb {st.get('verb')!r}")
    return len(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Bib use-case seed batches in distil/data/.")
    parser.add_argument(
        "--blocklist",
        default="",
        help="Optional external blocklist JSON path for pre-merge cross-branch leakage checks",
    )
    args = parser.parse_args()

    errors: list[str] = []
    jd_path = DISTIL_DIR / "job_description.json"
    jd = json.loads(jd_path.read_text(encoding="utf-8"))
    sys_len = len(str(jd.get("task_description", "")))
    jd_blob = json.dumps(jd).lower()

    batch_files = sorted(DATA_DIR.glob("batch_*.jsonl"))
    if not batch_files:
        print("ERROR: no distil/data/batch_*.jsonl files found", file=sys.stderr)
        return 1

    all_batch_rows: list[dict[str, Any]] = []
    total_actions: Counter[str] = Counter()
    total_risks: Counter[str] = Counter()
    total_apps: Counter[str] = Counter()

    for bf in batch_files:
        b_rows, b_act, b_rsk, b_apps = validate_jsonl_file(bf, sys_len, errors)
        all_batch_rows.extend(b_rows)
        total_actions.update(b_act)
        total_risks.update(b_rsk)
        total_apps.update(b_apps)
        print(f"  [batch] {bf.name}: {len(b_rows)} rows | actions={dict(sorted(b_act.items()))} | risks={dict(sorted(b_rsk.items()))}")

    # Cross-batch uniqueness check
    seen_p: dict[str, str] = {}
    seen_g: dict[str, str] = {}
    seen_w: dict[tuple[str, str], str] = {}
    for r in all_batch_rows:
        loc = f"{r['file']}:{r['line']}"
        if r["user_content"] in seen_p:
            errors.append(f"{loc}: duplicate prompt across batches (also in {seen_p[r['user_content']]})")
        seen_p[r["user_content"]] = loc

        gl = r["user_goal"].strip().lower()
        if gl in seen_g:
            errors.append(f"{loc}: duplicate user_goal across batches (also in {seen_g[gl]})")
        seen_g[gl] = loc

        wp = (r["app_name"], r["window_title"])
        if wp in seen_w:
            errors.append(f"{loc}: duplicate window across batches (also in {seen_w[wp]}): {wp}")
        seen_w[wp] = loc

        if gl in jd_blob:
            errors.append(f"{loc}: user_goal appears in job_description.json: {r['user_goal']!r}")

    # Validate combined usecase_seeds.jsonl if present
    combined_path = DATA_DIR / "usecase_seeds.jsonl"
    if combined_path.is_file():
        c_rows, _, _, _ = validate_jsonl_file(combined_path, sys_len, errors)
        if len(c_rows) != len(all_batch_rows):
            errors.append(
                f"usecase_seeds.jsonl row count ({len(c_rows)}) != sum of batch_*.jsonl ({len(all_batch_rows)})"
            )

    # Check zero leakage against repo held-out sets & existing train sets
    repo_test_p, repo_test_g, repo_test_w = set(), set(), set()
    for hp in (DISTIL_DIR / "test.jsonl", DATA_DIR / "test.jsonl"):
        p, g, w = _extract_meta_set(hp)
        repo_test_p |= p
        repo_test_g |= g
        repo_test_w |= w

    heldout_p = set(repo_test_p)
    heldout_g = set(repo_test_g)
    heldout_w = set(repo_test_w)

    existing_train_p, existing_train_g, existing_train_w = set(), set(), set()
    for tp in (DISTIL_DIR / "seeds.jsonl", DATA_DIR / "train.jsonl"):
        p, g, w = _extract_meta_set(tp)
        existing_train_p |= p
        existing_train_g |= g
        existing_train_w |= w

    if args.blocklist:
        bl = json.loads(Path(args.blocklist).read_text(encoding="utf-8"))
        heldout_p |= set(bl.get("heldout_prompts", []))
        heldout_g |= set(bl.get("heldout_goals", []))
        heldout_w |= {tuple(x) for x in bl.get("heldout_windows", [])}
        existing_train_p |= set(bl.get("train_prompts", []))
        existing_train_g |= set(bl.get("train_goals", []))
        existing_train_w |= {tuple(x) for x in bl.get("train_windows", [])}

    yt_sp_heldout_path = DATA_DIR / "youtube_spotify_heldout.jsonl"
    yt_sp_heldout_count = 0
    if yt_sp_heldout_path.is_file():
        yh_rows, yh_act, yh_rsk, _ = validate_jsonl_file(yt_sp_heldout_path, sys_len, errors)
        yt_sp_heldout_count = len(yh_rows)
        print(
            f"  [heldout] {yt_sp_heldout_path.name}: {yt_sp_heldout_count} rows | "
            f"actions={dict(sorted(yh_act.items()))} | risks={dict(sorted(yh_rsk.items()))}"
        )
        for yr in yh_rows:
            loc = f"{yr['file']}:{yr['line']}"
            ygl = yr["user_goal"].strip().lower()
            ywp = (yr["app_name"], yr["window_title"])
            if yr["user_content"] in heldout_p or ygl in heldout_g or ywp in heldout_w:
                errors.append(f"HELDOUT-TO-HELDOUT DUPLICATE at {loc}: goal={yr['user_goal']!r}")
            if yr["user_content"] in existing_train_p or ygl in existing_train_g or ywp in existing_train_w:
                errors.append(f"HELDOUT-TO-TRAIN COLLISION at {loc}: goal={yr['user_goal']!r}")
            if ygl in jd_blob:
                errors.append(f"{loc}: heldout user_goal appears in job_description.json")
            heldout_p.add(yr["user_content"])
            heldout_g.add(ygl)
            heldout_w.add(ywp)

    for r in all_batch_rows:
        loc = f"{r['file']}:{r['line']}"
        gl = r["user_goal"].strip().lower()
        wp = (r["app_name"], r["window_title"])
        if r["user_content"] in heldout_p or gl in heldout_g or wp in heldout_w:
            errors.append(f"HELD-OUT LEAKAGE at {loc}: goal={r['user_goal']!r} win={wp!r}")
        if r["user_content"] in existing_train_p or gl in existing_train_g or wp in existing_train_w:
            errors.append(f"EXISTING TRAIN DUPLICATE at {loc}: goal={r['user_goal']!r} win={wp!r}")

    companion_count = validate_companion_file(DATA_DIR / "companion_teach_and_persona.jsonl", errors)

    if errors:
        print(f"USE-CASE VALIDATION FAILED ({len(errors)} error(s)):", file=sys.stderr)
        for e in errors[:40]:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(
        f"USE-CASE VALIDATION PASSED: {len(all_batch_rows)} verified seed rows across {len(batch_files)} batch(es) "
        f"(apps={len(total_apps)}, high_2fa={total_risks['high_2fa']}, companion={companion_count}, "
        f"yt_spotify_heldout={yt_sp_heldout_count}, 0 held-out leaks, 0 train collisions)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
