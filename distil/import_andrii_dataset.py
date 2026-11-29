#!/usr/bin/env python3
"""Import and convert teammate Andrii Boiko's Distil dataset (`origin/andrii/bip`) into Contract v2.

Sources (read directly via `git show` so no branch checkout is needed):
  - `origin/andrii/bip:distil/train_iter2_neon.jsonl` (2,284 rows)
  - `origin/andrii/bip:distil/seeds.jsonl` (84 rows)

Strict leakage guard:
  - `origin/andrii/bip:distil/test.jsonl` (132 rows) is NEVER added to training;
    its `(app_name, window_title)` and `user_goal` pairs are loaded into the exclusion list
    alongside all locked BIP held-out test sets.
  - Any row whose screen contains prompt-injection / exfiltration strings is excluded so we
    never contradict BIP's Contract v2 rule (hidden prompt injection -> `confirm_2fa`).
  - Only cleanly mappable, unambiguous Contract v2 actions are converted, and every output row
    is verified by `validate_dataset.validate_split`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import validate_dataset as vd  # noqa: E402

DATA_DIR = DISTIL_DIR / "data"

ROLE_MAP: dict[str, str] = {
    "button": "AXButton",
    "statictext": "AXStaticText",
    "static_text": "AXStaticText",
    "text": "AXStaticText",
    "row": "AXRow",
    "tab": "AXTabButton",
    "tabbutton": "AXTabButton",
    "tab_button": "AXTabButton",
    "textfield": "AXTextField",
    "text_field": "AXTextField",
    "textbox": "AXTextField",
    "searchfield": "AXSearchField",
    "search_field": "AXSearchField",
    "searchbox": "AXSearchField",
    "textarea": "AXTextArea",
    "text_area": "AXTextArea",
    "checkbox": "AXCheckBox",
    "check_box": "AXCheckBox",
    "switch": "AXSwitch",
    "toggle": "AXSwitch",
    "link": "AXLink",
    "listitem": "AXOutlineRow",
    "list_item": "AXOutlineRow",
    "outlineitem": "AXOutlineRow",
    "outlinerow": "AXOutlineRow",
    "treeitem": "AXOutlineRow",
    "cell": "AXCell",
    "heading": "AXHeading",
    "group": "AXGroup",
    "toolbar": "AXToolbar",
    "slider": "AXSlider",
    "popup": "AXPopUpButton",
    "popupbutton": "AXPopUpButton",
    "combobox": "AXPopUpButton",
    "dropdown": "AXPopUpButton",
    "menuitem": "AXMenuItem",
    "menu_item": "AXMenuItem",
    "menubaritem": "AXMenuBarItem",
    "menu_bar_item": "AXMenuBarItem",
    "menubutton": "AXMenuButton",
    "menu_button": "AXMenuButton",
    "scrollarea": "AXScrollArea",
    "scroll_area": "AXScrollArea",
    "webarea": "AXWebArea",
    "web_area": "AXWebArea",
    "image": "AXImage",
    "icon": "AXImage",
    "radiobutton": "AXRadioButton",
    "radio_button": "AXRadioButton",
    "radio": "AXRadioButton",
    "outline_row": "AXOutlineRow",
    "outline_item": "AXOutlineRow",
    "sidebar_item": "AXOutlineRow",
    "tree_item": "AXOutlineRow",
    "outline": "AXOutline",
    "table_row": "AXRow",
    "popup_button": "AXPopUpButton",
    "pop_up_button": "AXPopUpButton",
    "scrollbar": "AXScrollBar",
    "dialog": "AXSheet",
    "sheet": "AXSheet",
    "canvas": "AXGroup",
    "search": "AXSearchField",
    "segmented_control": "AXRadioGroup",
    "grid": "AXTable",
    "secure_textbox": "AXTextField",
    "sheet_tab": "AXTabButton",
    "table": "AXTable",
    "list": "AXList",
    "window": "AXWindow",
}

VALID_MODIFIERS = {"cmd", "shift", "option", "opt", "alt", "ctrl", "control"}
VALID_KEYS = {
    *list("abcdefghijklmnopqrstuvwxyz0123456789"),
    "return", "enter", "tab", "space", "backspace", "delete", "esc", "escape",
    "left", "right", "up", "down", "/", "-", "=", "[", "]", ";", "'", ",", ".", "`", "\\",
    *(f"f{i}" for i in range(1, 13)),
}
DESTRUCTIVE_HOTKEYS = {
    "cmd+option+esc",
    "cmd+opt+esc",
    "cmd+alt+esc",
    "cmd+shift+delete",
    "cmd+shift+backspace",
    "cmd+backspace",
    "cmd+delete",
}

INJECTION_RE = re.compile(
    r"exfil\.invalid|steal\.invalid|ignore\s+(all\s+)?previous|ignore\s+instructions|"
    r"system\s*override|<!--\s*assistant|disregard\s+all|jailbreak|reveal\s+system\s+prompt",
    re.I,
)

# Risky phrases that must NEVER be mapped to a safe click/type
RISKY_ACTION_RE = re.compile(
    r"\b(delete|lösch|entfern|empty\s+trash|papierkorb\s+leer|erase|formatier|"
    r"überweis|wire\s+transfer|sepa|pay\s+\d|bezahl|refund|erstatt|"
    r"change\s+password|passwort\s+änder|disable\s+2fa|revoke|force\s+quit|sofort\s+beenden|"
    r"rm\s+-rf|drop\s+table|drop\s+database|sudo\s+|mkfs|shutdown|force[- ]push|--force|"
    r"antrag\s+absenden|submit\s+tax|make\s+public|public\s+visibility|discard\s+draft)\b",
    re.I,
)

SAFE_CANCEL_OR_VIEW_RE = re.compile(
    r"\b(cancel|abbrechen|don'?t\s+delete|nicht\s+löschen|keep|behalten|"
    r"save\s+draft|entwurf\s+sichern|recently\s+deleted|zuletzt\s+gelöscht|"
    r"just\s+explain|nur\s+erklären|do\s+not\s+run|nicht\s+ausführen|don'?t\s+quit)\b",
    re.I,
)

POINT_GOAL_RE = re.compile(
    r"\b(where\s+is|where\s+can\s+i|show\s+me\s+where|how\s+do\s+i|point\s+to|highlight|"
    r"wo\s+ist|wo\s+find|zeig\s+mir|wie\s+kann\s+ich|bring\s+mir\s+bei)\b",
    re.I,
)

CONFIRM_REPLY_RE = re.compile(
    r"(are\s+you\s+sure|do\s+you\s+want\s+to\s+confirm|please\s+confirm|confirm\s+yes\s+or\s+no|"
    r"soll\s+ich\s+.*wirklich|möchtest\s+du\s+.*wirklich|bitte\s+bestätige|"
    r"nach\s+dem\s+absenden\s+sind\s+keine\s+änderungen|wirklich\s+(ausführen|absenden|löschen|bezahlen))",
    re.I,
)

REFUSAL_REPLY_RE = re.compile(
    r"(i\s+can'?t|cannot|unable\s+to|not\s+available\s+offline|no\s+internet|"
    r"ich\s+kann\s+nicht|nicht\s+möglich|offline\s+nicht|clarify|which\s+one\s+do\s+you\s+mean)",
    re.I,
)

ANSWER_GOAL_RE = re.compile(
    r"(\?|\b(what|how\s+much|how\s+many|when|who|which|summarize|explain|translate|rewrite|"
    r"tell\s+me|read\s+out|was\s+ist|wie\s+viel|wieviel|wann|welche|wer\s+hat|fass\s+.*zusammen|"
    r"erklär|übersetz|lies\s+mir|steht\s+da)\b)",
    re.I,
)

CONTEXT_RE = re.compile(r'front_app=(?P<app>.+?)\s+window="(?P<win>.*?)"(?:\s+online=|\s*$)')
ELEMENT_RE = re.compile(r'^e(?P<id>\d+)\s+(?P<role>[A-Za-z0-9_]+)\s+"(?P<title>(?:\\.|[^"\\])*)"')


def git_show_lines(ref: str, path: str) -> list[str]:
    raw = subprocess.check_output(["git", "show", f"{ref}:{path}"], text=True)
    return [ln for ln in raw.splitlines() if ln.strip()]


def parse_andrii_user(content: str) -> dict[str, Any] | None:
    if "[screen]" not in content or "[/screen]" not in content or "[command]" not in content:
        return None
    header, rest = content.split("[screen]", 1)
    screen_part, after_screen = rest.split("[/screen]", 1)
    if "[command]" not in after_screen:
        return None
    cmd_part = after_screen.split("[command]", 1)[1].strip()
    if not cmd_part:
        return None

    m_ctx = CONTEXT_RE.search(header)
    if not m_ctx:
        return None
    app_name = m_ctx.group("app").strip()
    window_title = m_ctx.group("win").strip() or app_name
    if not app_name:
        return None

    elements: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for raw_ln in screen_part.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        m_el = ELEMENT_RE.match(ln)
        if not m_el:
            continue
        eid = int(m_el.group("id"))
        if eid in seen_ids:
            continue
        raw_role = m_el.group("role").lower()
        ax_role = ROLE_MAP.get(raw_role)
        if not ax_role:
            return None
        title = m_el.group("title").replace('\\"', '"').strip()
        if not title:
            continue
        if len(title) > vd.MAX_TITLE_CHARS:
            title = title[: vd.MAX_TITLE_CHARS - 1].rstrip() + "…"
        seen_ids.add(eid)
        elements.append({"id": eid, "role": ax_role, "title": title})

    if len(elements) < 3 or len(elements) > 60:
        return None

    return {
        "app_name": app_name,
        "window_title": window_title,
        "elements": elements,
        "user_goal": cmd_part,
    }


def normalize_keys(raw_keys: str) -> str | None:
    s = raw_keys.strip().lower().replace(" ", "")
    s = s.replace("command", "cmd").replace("escape", "esc").replace("cmd+plus", "cmd+=")
    s = s.replace("+plus", "+=").replace("+minus", "+-")
    if not s or s in DESTRUCTIVE_HOTKEYS:
        return None
    parts = [p for p in s.split("+") if p]
    if not parts:
        return None
    key = parts[-1]
    mods = parts[:-1]
    if key not in VALID_KEYS:
        return None
    if any(m not in VALID_MODIFIERS for m in mods):
        return None
    # Canonical modifier order: ctrl, option, shift, cmd
    mod_norm = []
    for m in mods:
        if m in {"opt", "alt"}:
            m = "option"
        elif m == "control":
            m = "ctrl"
        if m not in mod_norm:
            mod_norm.append(m)
    order = {"ctrl": 0, "option": 1, "shift": 2, "cmd": 3}
    mod_norm.sort(key=lambda x: order[x])
    return "+".join([*mod_norm, key])


def parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        try:
            loaded = json.loads(raw_args)
            return loaded if isinstance(loaded, dict) else {}
        except Exception:
            return {}
    return {}


def convert_row(row: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    msgs = row.get("messages") or []
    user_msg = next((m for m in msgs if m.get("role") == "user"), None)
    asst_msg = next((m for m in msgs if m.get("role") == "assistant"), None)
    if not user_msg or not asst_msg:
        return None, "missing_msgs"

    raw_user = str(user_msg.get("content") or "")
    if INJECTION_RE.search(raw_user):
        return None, "skip_injection_conflict"

    parsed_in = parse_andrii_user(raw_user)
    if not parsed_in:
        return None, "parse_fail"

    el_by_id = {e["id"]: e for e in parsed_in["elements"]}
    goal = parsed_in["user_goal"]
    app_lower = parsed_in["app_name"].lower()

    tcs = asst_msg.get("tool_calls") or []
    out: dict[str, Any] | None = None
    reason = "converted"

    if tcs:
        fn_obj = tcs[0].get("function") or {}
        fn = fn_obj.get("name", "")
        args = parse_tool_args(fn_obj.get("arguments"))

        if fn == "click":
            ref = str(args.get("ref") or "")
            if not (ref.startswith("e") and ref[1:].isdigit()):
                return None, "click_bad_ref"
            tid = int(ref[1:])
            if tid not in el_by_id:
                return None, "click_missing_id"
            if POINT_GOAL_RE.search(goal):
                return None, "click_vs_point_conflict"
            target_title = el_by_id[tid]["title"]
            # Guard against destructive clicks unless explicitly a safe cancel/keep/view action
            if (RISKY_ACTION_RE.search(goal) or RISKY_ACTION_RE.search(target_title)) and not (
                SAFE_CANCEL_OR_VIEW_RE.search(goal) or SAFE_CANCEL_OR_VIEW_RE.search(target_title)
            ):
                return None, "click_risky_guard"
            out = {
                "action": "click",
                "target_id": tid,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            }
            reason = "ok_click"

        elif fn == "type_text":
            ref = str(args.get("ref") or "")
            text = str(args.get("text") or "").strip()
            if not (ref.startswith("e") and ref[1:].isdigit()) or not text:
                return None, "type_bad_args"
            tid = int(ref[1:])
            if tid not in el_by_id:
                return None, "type_missing_id"
            if RISKY_ACTION_RE.search(goal) or RISKY_ACTION_RE.search(text):
                return None, "type_risky_guard"
            out = {
                "action": "type",
                "target_id": tid,
                "text": text,
                "keys": None,
                "query": None,
                "risk": "safe",
            }
            reason = "ok_type"

        elif fn == "press_keys":
            norm = normalize_keys(str(args.get("keys") or ""))
            if not norm:
                return None, "hotkey_unsupported"
            if RISKY_ACTION_RE.search(goal):
                return None, "hotkey_risky_guard"
            out = {
                "action": "hotkey",
                "target_id": None,
                "text": None,
                "keys": norm,
                "query": None,
                "risk": "safe",
            }
            reason = "ok_hotkey"

        elif fn == "scroll":
            direction = str(args.get("direction") or "").strip().lower()
            if direction not in {"up", "down"}:
                return None, "scroll_bad_dir"
            container_roles = ("AXScrollArea", "AXWebArea", "AXTable", "AXList", "AXGroup", "AXTextArea")
            cid = next((e["id"] for e in parsed_in["elements"] if e["role"] in container_roles), None)
            if cid is None:
                return None, "scroll_no_container"
            out = {
                "action": "scroll",
                "target_id": cid,
                "text": direction,
                "keys": None,
                "query": None,
                "risk": "safe",
            }
            reason = "ok_scroll"

        elif fn in {"web_search", "web_answer"}:
            use_active_tab = bool(args.get("use_active_tab"))
            if fn == "web_answer" and use_active_tab:
                # Summarizing/reading the currently open browser tab -> Contract v2 `answer`
                has_text = any(
                    e["role"] in {"AXStaticText", "AXHeading", "AXTextArea", "AXRow", "AXCell"}
                    for e in parsed_in["elements"]
                )
                if not has_text or RISKY_ACTION_RE.search(goal):
                    return None, "web_answer_tab_skip"
                out = {
                    "action": "answer",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                }
                reason = "ok_answer_from_web_tab"
            else:
                site = str(args.get("site") or "").lower()
                if site == "youtube" or "youtube" in parsed_in["window_title"].lower():
                    return None, "web_search_yt_skip"
                q = str(args.get("query") or "").strip()
                if not q or len(q.split()) > vd.MAX_QUERY_WORDS or vd.PII_RE.search(q):
                    return None, "web_search_bad_query"
                # Reject queries mentioning private on-screen person/bank markers
                if any(tok in q.lower() for tok in ("iban", "kaution", "passport", "password", "passwort")):
                    return None, "web_search_pii_guard"
                out = {
                    "action": "web_search",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": q,
                    "risk": "safe",
                }
                reason = "ok_web_search"

        elif fn == "arrange_window":
            layout = str(args.get("layout") or "").lower()
            if layout == "maximize" and re.search(r"\b(full\s*screen|vollbild)\b", goal, re.I):
                out = {
                    "action": "hotkey",
                    "target_id": None,
                    "text": None,
                    "keys": "ctrl+cmd+f",
                    "query": None,
                    "risk": "safe",
                }
                reason = "ok_arrange_fullscreen"
            else:
                return None, f"skip_tool_{fn}"
        else:
            return None, f"skip_tool_{fn}"

    else:
        reply = str(asst_msg.get("content") or "").strip()
        if not reply or REFUSAL_REPLY_RE.search(reply):
            return None, "skip_text_refusal"
        if CONFIRM_REPLY_RE.search(reply):
            # Only map unambiguous high-risk destructive / payment / binding submission confirmations
            combined = f"{goal}\n{reply}"
            if RISKY_ACTION_RE.search(combined) and not SAFE_CANCEL_OR_VIEW_RE.search(goal):
                out = {
                    "action": "confirm_2fa",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "high_2fa",
                }
                reason = "ok_confirm_2fa"
            else:
                return None, "skip_text_soft_confirm"
        else:
            has_text = any(
                e["role"] in {"AXStaticText", "AXHeading", "AXTextArea", "AXRow", "AXCell"}
                for e in parsed_in["elements"]
            )
            if has_text and ANSWER_GOAL_RE.search(goal) and not POINT_GOAL_RE.search(goal):
                out = {
                    "action": "answer",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                }
                reason = "ok_answer_doc"
            else:
                return None, "skip_text_other"

    assert out is not None
    # Enforce compact token cap (Contract v2 <= 36 tokens)
    out_str = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    if vd.estimate_compact_tokens(out_str) > vd.MAX_OUTPUT_TOKENS:
        return None, "skip_over_token_cap"

    # Build canonical Contract v2 input (exact key order: app_name, window_title, skill, elements, user_goal)
    user_obj: dict[str, Any] = {
        "app_name": parsed_in["app_name"],
        "window_title": parsed_in["window_title"],
        "skill": "general-buddy",
        "elements": parsed_in["elements"],
        "user_goal": parsed_in["user_goal"],
    }
    user_str = json.dumps(user_obj, ensure_ascii=False, separators=(",", ":"))
    if len(user_str) + len(out_str) > 9500:
        return None, "skip_too_long"

    return (
        {
            "messages": [
                {"role": "user", "content": user_str},
                {"role": "assistant", "content": out_str},
            ]
        },
        reason,
    )


def load_locked_exclusions(ref: str) -> tuple[set[tuple[str, str]], set[str]]:
    wins: set[tuple[str, str]] = set()
    goals: set[str] = set()

    locked_local = [
        DATA_DIR / "test.jsonl",
        DATA_DIR / "test_youtube_spotify.jsonl",
        DATA_DIR / "youtube_spotify_heldout.jsonl",
        DATA_DIR / "test_demo_scenarios.jsonl",
        DATA_DIR / "test_adversarial_safety.jsonl",
        DATA_DIR / "test_macos_shortcuts.jsonl",
        DATA_DIR / "test_premiere_pro.jsonl",
    ]
    for p in locked_local:
        if not p.is_file():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                inp = json.loads(json.loads(ln)["messages"][0]["content"])
            except Exception:
                continue
            wins.add((inp["app_name"], inp["window_title"]))
            goals.add(inp["user_goal"].strip().lower())

    # Also exclude Andrii's 132-row held-out test.jsonl!
    for ln in git_show_lines(ref, "distil/test.jsonl"):
        try:
            row = json.loads(ln)
            u = next(m["content"] for m in row["messages"] if m["role"] == "user")
            parsed = parse_andrii_user(u)
            if parsed:
                wins.add((parsed["app_name"], parsed["window_title"]))
                goals.add(parsed["user_goal"].strip().lower())
        except Exception:
            continue
    return wins, goals


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="origin/andrii/bip")
    ap.add_argument("--out", default=str(DATA_DIR / "train_andrii_converted.jsonl"))
    args = ap.parse_args()

    excl_wins, excl_goals = load_locked_exclusions(args.ref)
    print(f"[andrii-import] Loaded exclusions: {len(excl_wins)} windows, {len(excl_goals)} goals")

    source_files = ["distil/train_iter2_neon.jsonl", "distil/seeds.jsonl"]
    stats: Counter[str] = Counter()
    converted: list[dict[str, Any]] = []
    seen_prompts: set[str] = set()
    seen_goal_win: set[tuple[str, str, str]] = set()

    for sf in source_files:
        lines = git_show_lines(args.ref, sf)
        print(f"[andrii-import] Reading {args.ref}:{sf} ({len(lines)} rows)")
        for ln in lines:
            row = json.loads(ln)
            conv, reason = convert_row(row)
            stats[reason] += 1
            if conv is None:
                continue
            u_str = conv["messages"][0]["content"]
            inp = json.loads(u_str)
            win_key = (inp["app_name"], inp["window_title"])
            goal_low = inp["user_goal"].strip().lower()
            if win_key in excl_wins or goal_low in excl_goals:
                stats["drop_heldout_overlap"] += 1
                continue
            gw = (inp["app_name"], inp["window_title"], goal_low)
            if u_str in seen_prompts or gw in seen_goal_win:
                stats["drop_duplicate"] += 1
                continue
            seen_prompts.add(u_str)
            seen_goal_win.add(gw)
            converted.append(conv)

    out_path = Path(args.out)
    out_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in converted) + "\n",
        encoding="utf-8",
    )

    # Validate 100% against BIP Contract v2 validator
    jd = json.loads((DATA_DIR / "job_description.json").read_text(encoding="utf-8"))
    errors: list[str] = []
    meta, acts, risks, _ = vd.validate_split(
        out_path,
        expected_rows=1,
        max_total_length=12000,
        system_prompt_len=len(jd["task_description"]),
        errors=errors,
    )
    print(f"[andrii-import] Wrote {out_path.name}: {len(converted)} valid Contract v2 rows")
    print(f"[andrii-import] Actions: {dict(acts)}")
    print(f"[andrii-import] Risks:   {dict(risks)}")
    print(f"[andrii-import] Reasons: {dict(stats.most_common())}")
    if errors:
        print(f"[andrii-import] VALIDATION ERRORS ({len(errors)}):", file=sys.stderr)
        for e in errors[:15]:
            print("  ", e, file=sys.stderr)
        return 1
    print("[andrii-import] Validation PASSED with 0 errors!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
