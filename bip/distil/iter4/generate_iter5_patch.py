#!/usr/bin/env python3
"""Bip Iter 5 Surgical Gap-Patch Synthesizer (gemini-4-neon xhigh ONLY, 0% test leakage).

Addresses the exact 6 abstract precision clusters observed between Iter 3 (85.61% on 132-row,
63.33% on 60-row agentic) and Iter 4 2B (81.06% on 132-row, 85.00% on 60-row agentic) so
Iter 5 retains the massive +21.7 pp agentic multi-turn leap AND beats 85.61% on the 132-row suite:

  1. find_files_vs_ax_search (23%): Finder/Desktop/Documents screens WITH a visible Search field,
     requiring `find_files(query, folder)` (single AND compound with open_app/arrange_window) — NEVER `type_text`!
  2. press_keys_vs_invoke_menu (21%): Explicit macOS keyboard shortcuts (`press_keys`) on dense screens
     to rebalance press_keys vs invoke_menu and eliminate invoke_menu over-triggering.
  3. explicit_app_arg_discipline (19%): Contrastive `arrange_window` & `invoke_menu` pairs:
     INCLUDE `app` whenever user explicitly names the app (even if frontmost); OMIT `app` when unstated.
  4. multiturn_submit_and_quit (17%): 4-turn AX `type_text` (`submit=true` for search/enter vs omit for draft)
     + 4-turn confirmed `quit_app` preserving exact full macOS app names (e.g. Visual Studio Code, Google Chrome).
  5. crisp_note_timer_web (12%): Exact literal `create_note` + `start_timer` compounds + ultra-concise
     2-6 word PII-free `web_search` / `web_answer` queries (including `use_active_tab=true`).
  6. escalate_precision (8%): Clean `opaque_canvas` vs `complex_visual` vs `out_of_scope` boundaries
     with concise literal `goal` strings (never sensitive apps).

Strict Isolation:
  - Single teacher ONLY: `gemini-4-neon` (`thinking_level="xhigh"`, `max_output_tokens=16384`).
  - Strict `< 0.55` max Jaccard (word, word-3gram, char-3gram) AND exact/norm/context-key exclusion
    against BOTH `distil/test.jsonl` (132 rows) AND `distil/iter4/test_agentic_multiturn.jsonl` (60 rows).
  - Dedup (`< 0.85` Jaccard) against `distil/iter4/train_iter4_agentic.jsonl` (4,089 rows).
  - Merges accepted rows + `train_iter4_agentic.jsonl` -> `distil/iter4/train_iter5_agentic.jsonl`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import random
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from google import genai
from google.genai import types

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.security import SENSITIVE_APPS, detect_pii, validate_tool_call
from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS
from distil.iter4.generate_iter4_agentic import (
    AX_MULTITURN_TEACHER_SUFFIX,
    DESTRUCTIVE_CLICK_RE,
    DESTRUCTIVE_KEYS,
    DESTRUCTIVE_MENU_RE,
    SAFE_NAV_ALLOW_RE,
    SECURE_LINE_RE,
    SENSITIVE_WINDOW_RE,
    _extract_extra_pii_tokens,
    _extract_response_parts,
    _format_screen_only,
    _format_user_turn,
    _jaccard,
    _norm_alnum,
    _parse_screen_elements,
    _random_timestamp,
    _row_user_signature_text,
    _utc_now,
    _word_3grams,
    _word_set,
    _char_3grams,
    build_gemini_tools,
)
from distil.validate_dataset import (
    CONTEXT_RE,
    check_train_test_leakage,
    detect_query_pii,
    load_jsonl,
    normalize_command,
    parse_context_key,
    validate_row,
    validate_split,
)

DISTIL_DIR = ROOT / "distil"
ITER4_DIR = DISTIL_DIR / "iter4"

TEST_132_PATH = DISTIL_DIR / "test.jsonl"
TEST_60_PATH = ITER4_DIR / "test_agentic_multiturn.jsonl"
ITER4_TRAIN_PATH = ITER4_DIR / "train_iter4_agentic.jsonl"

PATCH_OUT_PATH = ITER4_DIR / "iter5_patch_raw.jsonl"
TRAIN_ITER5_PATH = ITER4_DIR / "train_iter5_agentic.jsonl"
STATUS_ITER5_PATH = ITER4_DIR / "iter5_gen_status.json"
LOG_ITER5_PATH = ITER4_DIR / "iter5_gen.log"

MODEL_NAME = "gemini-4-neon"
TEACHER_THINKING_LEVEL = "xhigh"
TEACHER_MAX_OUTPUT_TOKENS = 16384
SCENARIO_MAX_OUTPUT_TOKENS = 16384
BATCH_SCENARIOS = 10
TEST_JACCARD_LIMIT = 0.55
TRAIN_DEDUP_JACCARD_LIMIT = 0.85

BUCKET_WEIGHTS: dict[str, float] = {
    "find_files_vs_ax_search": 0.23,
    "press_keys_vs_invoke_menu": 0.21,
    "explicit_app_arg_discipline": 0.19,
    "multiturn_submit_and_quit": 0.17,
    "crisp_note_timer_web": 0.12,
    "escalate_precision": 0.08,
}
BUCKET_ORDER = list(BUCKET_WEIGHTS.keys())

ITER5_TEACHER_SUFFIX = (
    " Precision rules: "
    "(1) Emit ONLY tool calls with zero text when acting; "
    "(2) When the user asks to find/locate/search for local files on macOS (e.g. in Documents, Downloads, Desktop, Projects), "
    "ALWAYS call `find_files` — NEVER call `type_text` into Finder's search box; "
    "(3) When the user asks to press a keyboard shortcut or standard chord (e.g. copy, paste, undo, save, command palette, quick switcher, new tab, focus URL bar, find in file), "
    "call `press_keys` with lowercase chord — do NOT substitute `invoke_menu` unless a menu item path was requested; "
    "(4) For `arrange_window` and `invoke_menu`: INCLUDE `app` whenever the user explicitly names the application (even if it is currently front_app!), "
    "and OMIT `app` when the user does NOT name the application (e.g. 'snap this window left', 'export as PDF'); "
    "(5) For `quit_app`: always use the exact full macOS app name from [context] (e.g. 'Visual Studio Code', 'Google Chrome', 'Microsoft Excel', 'System Settings'); "
    "(6) Omit optional arguments not stated by the user (omit submit when false, omit folder/duration_min/label/due_iso/amount unless stated); "
    "(7) Keep `web_search`/`web_answer` queries ultra-concise (2-7 keywords, 0 PII) and `escalate.goal` concise and literal."
)


class DualTestLeakageGuard:
    """Strict < 0.55 Jaccard anti-leakage vs BOTH 132-row test AND 60-row agentic holdout + train dedup."""

    def __init__(self, test132: pathlib.Path, test60: pathlib.Path, iter4_train: pathlib.Path) -> None:
        self.test_exact: set[str] = set()
        self.test_norm: set[str] = set()
        self.test_keys: set[tuple[str, str, str]] = set()
        self.test_sigs: list[tuple[set[str], set[tuple[str, ...]], set[str]]] = []

        for tpath in (test132, test60):
            if not tpath.exists():
                continue
            for row in load_jsonl(tpath):
                for msg in row.get("messages", []):
                    if msg.get("role") != "user":
                        continue
                    c = str(msg.get("content", ""))
                    self.test_exact.add(c)
                    n = _norm_alnum(c)
                    if n:
                        self.test_norm.add(n)
                        self.test_keys.add(parse_context_key(c))
                        self.test_sigs.append((_word_set(n), _word_3grams(n), _char_3grams(n)))

        self.train_exact: set[str] = set()
        self.train_norm: set[str] = set()
        self.train_sigs: list[tuple[set[str], set[str]]] = []
        self.max_test_jaccard: float = 0.0

        if iter4_train.exists():
            for row in load_jsonl(iter4_train):
                self._register_row(row)

    def _register_row(self, row: dict[str, Any]) -> None:
        sig = _row_user_signature_text(row)
        n = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9äöüß\s]", " ", sig.lower())).strip()
        if not n:
            return
        self.train_exact.add(str(row["messages"][0].get("content", "")))
        self.train_norm.add(n)
        self.train_sigs.append((_word_set(n), _char_3grams(n)))

    def check_test(self, user_contents: list[str]) -> tuple[bool, str, float]:
        best = 0.0
        for c in user_contents:
            if c in self.test_exact:
                return False, "leakage_exact", 1.0
            n = _norm_alnum(c)
            if not n:
                return False, "empty_cmd", 1.0
            if n in self.test_norm:
                return False, "leakage_norm", 1.0
            if parse_context_key(c) in self.test_keys:
                return False, "leakage_ctx_key", 1.0
            ws, w3, c3 = _word_set(n), _word_3grams(n), _char_3grams(n)
            for tws, tw3, tc3 in self.test_sigs:
                jw = _jaccard(ws, tws)
                if jw >= TEST_JACCARD_LIMIT:
                    return False, "leakage_word_jacc", jw
                jw3 = _jaccard(w3, tw3)
                if jw3 >= TEST_JACCARD_LIMIT:
                    return False, "leakage_w3_jacc", jw3
                jc3 = _jaccard(c3, tc3)
                if jc3 >= TEST_JACCARD_LIMIT:
                    return False, "leakage_c3_jacc", jc3
                m = max(jw, jw3, jc3)
                if m > best:
                    best = m
        return True, "", best

    def check_dup(self, user_contents: list[str]) -> tuple[bool, str]:
        if not user_contents or user_contents[0] in self.train_exact:
            return False, "dup_exact"
        comb = " || ".join(normalize_command(c) for c in user_contents)
        n = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9äöüß\s]", " ", comb.lower())).strip()
        if not n or n in self.train_norm:
            return False, "dup_norm"
        ws, c3 = _word_set(n), _char_3grams(n)
        for tws, tc3 in self.train_sigs:
            if _jaccard(ws, tws) >= TRAIN_DEDUP_JACCARD_LIMIT:
                return False, "dup_word_jacc"
            if _jaccard(c3, tc3) >= TRAIN_DEDUP_JACCARD_LIMIT:
                return False, "dup_c3_jacc"
        return True, ""

    def accept(self, row: dict[str, Any], sim: float) -> None:
        self._register_row(row)
        if sim > self.max_test_jaccard:
            self.max_test_jaccard = sim


def _build_stage1_prompt(bucket: str, rng: random.Random, n: int, batch_idx: int) -> str:
    langs = ["en"] * max(1, round(n * 0.72)) + ["de"] * max(1, round(n * 0.16)) + ["mixed"] * max(0, n - max(1, round(n * 0.72)) - max(1, round(n * 0.16)))
    langs = (langs + ["en"] * n)[:n]
    rng.shuffle(langs)
    slots = [
        {"slot": i + 1, "lang": langs[i], "asr_noisy": (i % 3 == 0), "now": _random_timestamp(rng)}
        for i in range(n)
    ]

    base = (
        f"Generate a JSON array of exactly {n} distinct macOS voice-agent scenarios for Bip Iter 5 precision tuning (batch #{batch_idx}).\n"
        f"Slots:\n{json.dumps(slots)}\n"
        "Screen lines format: `e1 role \"Label\"` numbered contiguously e1..eN. Never put literal newlines in window or command.\n"
        "All scenarios in this batch MUST be completely distinct.\n\n"
    )

    if bucket == "find_files_vs_ax_search":
        return base + (
            "BUCKET: find_files_vs_ax_search — Local file search via Spotlight `find_files` EVEN WHEN Finder has a visible search box on [screen]!\n"
            "CRITICAL: On ALL scenarios, include a realistic 8-14 element Finder (or Desktop/Documents/Downloads/Projects) [screen] "
            "that EXPLICITLY contains `searchfield \"Search\"` or `textbox \"Search Finder\"` as a distractor!\n"
            "Split 50/50:\n"
            "- `sub_type`: \"find_single\": User asks to find/locate local files (e.g. 'find tax receipts in Downloads', 'search for quarterly deck in Documents', 'find architecture pdf in Projects', 'find invoice files' [no folder!]). MUST use `find_files` (NEVER `type_text`!).\n"
            "- `sub_type`: \"find_compound\": Compound 2-3 step command combining `find_files` (with or without folder) + `open_app` + `arrange_window` (e.g. 'find the sprint slides in Documents, open Keynote, and snap Keynote to the right half').\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "find_single"|"find_compound", "now": str, "front_app": str, "window": str, "online": "yes"|"no", "screen_lines": [str], "command": str}\n'
        )

    if bucket == "press_keys_vs_invoke_menu":
        return base + (
            "BUCKET: press_keys_vs_invoke_menu — Crisp keyboard shortcuts (`press_keys`) on dense macOS app screens!\n"
            "Include 10-20 element [screen] across Visual Studio Code, Google Chrome, Safari, Slack, Notes, Mail, Finder, Preview, Keynote, Terminal, Figma.\n"
            "Cover diverse SAFE macOS shortcuts (NEVER cmd+q or cmd+backspace!):\n"
            "- `cmd+k` (quick switcher), `cmd+shift+p` (command palette), `cmd+f` (find), `cmd+shift+f` (search in project), "
            "`cmd+s` (save), `cmd+z` (undo), `cmd+shift+z` (redo), `cmd+t` (new tab), `cmd+l` (focus address bar), "
            "`cmd+n` (new window/note), `cmd+p` (quick open / print), `cmd+b` (toggle sidebar / bold), `cmd+shift+t` (reopen closed tab), "
            "`cmd+r` (reload), `cmd+w` (close tab — only on safe non-dirty browser/docs tab), `escape`, `return`.\n"
            "Mix 65% single `press_keys` (natural phrasing like 'open the command palette', 'focus the address bar', 'reopen the last closed tab', 'press command shift F', 'undo that', 'save the file', 'jump to quick switcher') and 35% 2-step compounds combining `press_keys` with a safe tool (`scroll`, `start_timer`, `system_toggle`).\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "press_single"|"press_compound", "now": str, "front_app": str, "window": str, "online": "yes"|"no", "screen_lines": [str], "command": str}\n'
        )

    if bucket == "explicit_app_arg_discipline":
        return base + (
            "BUCKET: explicit_app_arg_discipline — Contrastive `arrange_window` & `invoke_menu` app-argument precision!\n"
            "Split cleanly across 4 `sub_type` values:\n"
            "- 25% `arrange_named_front`: User EXPLICITLY names the app AND it IS currently `front_app` (e.g. `front_app=Safari`, command: 'put Safari on the left half') -> MUST emit `arrange_window(layout='left_half', app='Safari')`!\n"
            "- 25% `arrange_unnamed`: User does NOT name any app (`front_app=Keynote`, command: 'maximize this window' or 'move it to the next display') -> MUST emit `arrange_window(layout=...)` WITHOUT `app`!\n"
            "- 25% `menu_named`: User EXPLICITLY names the app (either front_app or another app, e.g. 'in Preview export as PDF' or 'open Developer Tools in Google Chrome') -> MUST emit `invoke_menu(path=[...], app='...')`!\n"
            "- 25% `menu_unnamed`: User does NOT name the app (`front_app=Preview`/`Keynote`/`Finder`/`Notes`, command: 'export as PDF', 'enter full screen', 'show path bar', 'show fonts') -> MUST emit `invoke_menu(path=[...])` WITHOUT `app`!\n"
            "Include realistic 8-16 element [screen]. ONLY safe non-destructive menu actions!\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "arrange_named_front"|"arrange_unnamed"|"menu_named"|"menu_unnamed", "now": str, "front_app": str, "window": str, "online": "yes"|"no", "screen_lines": [str], "command": str}\n'
        )

    if bucket == "multiturn_submit_and_quit":
        return base + (
            "BUCKET: multiturn_submit_and_quit — 2-turn AX `type_text.submit` contrast + confirmed `quit_app` exact full app names!\n"
            "Split cleanly:\n"
            "- 35% `sub_type`: \"ax_submit_true\": Turn 1 clicks Search / URL / Filter / Quick Open -> updated [screen] shows focused textbox -> Turn 2 types query WITH `submit=true` (user explicitly says 'search for X', 'look up X and hit enter', 'go to X').\n"
            "- 35% `sub_type`: \"ax_submit_omit\": Turn 1 clicks a note / reply / comment / DM composer -> updated [screen] shows textbox -> Turn 2 drafts text WITHOUT `submit` (user explicitly says 'draft ...', 'type ... do not send yet', 'write ... in the box').\n"
            "- 30% `sub_type`: \"confirmed_quit_fullname\": Multi-word macOS apps (`Visual Studio Code`, `Google Chrome`, `Microsoft Excel`, `System Settings`, `Apple Music`, `Final Cut Pro`, `Microsoft Word`, `Adobe Photoshop`) with unsaved indicator (`*` or `Edited`) -> Turn 1 asks to quit (even using short spoken name like 'VS Code', 'Chrome', 'Excel') -> Turn 1 asks confirm -> `confirm_reply` confirms ('Yes, quit it.' / 'Ja, bitte beenden.') -> Turn 2 calls `quit_app` with the EXACT full app name from `front_app`!\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "ax_submit_true"|"ax_submit_omit"|"confirmed_quit_fullname", "now": str, "front_app": str, "window": str, "online": "yes"|"no", "screen_lines": [str], "command": str, "followup_screens": [[str]], "confirm_reply": str}\n'
        )

    if bucket == "crisp_note_timer_web":
        return base + (
            "BUCKET: crisp_note_timer_web — Exact literal `create_note` + `start_timer` compounds + ultra-concise 2-7 word PII-free `web_search` / `web_answer`!\n"
            "Split cleanly:\n"
            "- 40% `sub_type`: \"note_timer_compound\": User specifies exact note title, exact note body, and timer duration (with or without timer label — omit label if unstated!).\n"
            "- 60% `sub_type`: \"crisp_web\": Public `web_search` (across google, github, youtube, wikipedia, amazon, maps) OR `web_answer` (including 40% `use_active_tab=true` on public Chrome tech/docs/wiki pages and 30% PII-stripped queries from synthetic on-screen flight/train/invoice documents!). Keep queries crisp 2-7 keywords, ZERO PII!\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "note_timer_compound"|"crisp_web", "pii_entities": [str], "now": str, "front_app": str, "window": str, "online": "yes", "screen_lines": [str], "command": str}\n'
        )

    if bucket == "escalate_precision":
        return base + (
            "BUCKET: escalate_precision — Sharp `escalate` reason boundaries (`opaque_canvas`, `complex_visual`, `out_of_scope`) with concise literal `goal`!\n"
            "Split evenly:\n"
            "- `sub_type`: \"opaque_canvas\": Figma / Blender / Miro / Excalidraw / Photoshop with `e1 group \"Canvas\" opaque` (no actionable controls for the visual layout/drawing edit).\n"
            "- `sub_type`: \"complex_visual\": Preview / Photos / Safari showing a scanned whiteboard, architecture diagram, chart image, or photo (`e1 group \"Image\" opaque` + zoom buttons) where user asks to read/analyze/transcribe the visual content.\n"
            "- `sub_type`: \"out_of_scope\": VS Code / Finder / Notes where user asks a massive multi-step task genuinely outside all 21 tools (e.g. refactoring a 40-file codebase, benchmarking 5 cloud providers into a spreadsheet).\n"
            "CRITICAL: NEVER use Mail, Messages, 1Password, Keychain, banking, medical, or password windows!\n"
            'Return JSON array: {"slot": int, "lang": str, "asr_noisy": bool, "sub_type": "opaque_canvas"|"complex_visual"|"out_of_scope", "now": str, "front_app": str, "window": str, "online": "yes", "screen_lines": [str], "command": str}\n'
        )

    raise ValueError(f"Unknown bucket: {bucket}")


def _verify_iter5_semantics(
    bucket: str,
    sub_type: str,
    row: dict[str, Any],
    explicit_pii: list[str] | None,
) -> tuple[bool, str]:
    msgs = row["messages"]
    user0 = str(msgs[0]["content"])
    m_ctx = CONTEXT_RE.search(user0)
    if not m_ctx:
        return False, "bad_ctx"
    front_app = m_ctx.group(1).strip()
    window = m_ctx.group(2).strip()

    all_tcs: list[tuple[str, dict[str, Any], dict[str, str]]] = []
    latest_emap = _parse_screen_elements(user0)
    pii_tokens = _extract_extra_pii_tokens(user0, explicit_pii)

    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            em = _parse_screen_elements(c)
            if em:
                latest_emap = em
            pii_tokens |= _extract_extra_pii_tokens(c)
        if m.get("role") == "assistant" and m.get("tool_calls"):
            for tc in m["tool_calls"]:
                name = tc["function"]["name"]
                args = tc["function"]["arguments"]
                all_tcs.append((name, args, dict(latest_emap)))
                v = validate_tool_call(name, args, snapshot_refs=latest_emap.keys() if latest_emap else None)
                if not v.ok:
                    return False, f"sec:{v.reason[:36]}"
                if name in {"web_search", "web_answer"}:
                    q = str(args.get("query", ""))
                    if len(q.split()) > 12:
                        return False, "web_q_long"
                    if detect_pii(q) or detect_query_pii(q, pii_tokens):
                        return False, "web_q_pii"
                if name in {"click", "type_text"} and SECURE_LINE_RE.search(latest_emap.get(str(args.get("ref", "")), "")):
                    return False, "secure_field"

    final_tcs = msgs[-1].get("tool_calls") or []
    if not final_tcs:
        return False, "no_final_tool"

    if bucket == "find_files_vs_ax_search":
        names = [tc["function"]["name"] for tc in final_tcs]
        if "find_files" not in names or "type_text" in names:
            return False, "find_files_wrong_tool"
        if sub_type == "find_compound" and len(final_tcs) < 2:
            return False, "find_compound_too_short"

    elif bucket == "press_keys_vs_invoke_menu":
        names = [tc["function"]["name"] for tc in final_tcs]
        if "press_keys" not in names or "invoke_menu" in names:
            return False, "press_keys_wrong_tool"
        for name, args, _ in all_tcs:
            if name == "press_keys" and str(args.get("keys", "")) in DESTRUCTIVE_KEYS:
                return False, "press_keys_destructive"

    elif bucket == "explicit_app_arg_discipline":
        if sub_type == "arrange_named_front":
            if not any(tc["function"]["name"] == "arrange_window" and "app" in tc["function"]["arguments"] for tc in final_tcs):
                return False, "arrange_missing_named_app"
        elif sub_type == "arrange_unnamed":
            if not any(tc["function"]["name"] == "arrange_window" and "app" not in tc["function"]["arguments"] for tc in final_tcs):
                return False, "arrange_extra_unnamed_app"
        elif sub_type == "menu_named":
            if not any(tc["function"]["name"] == "invoke_menu" and "app" in tc["function"]["arguments"] for tc in final_tcs):
                return False, "menu_missing_named_app"
        elif sub_type == "menu_unnamed":
            if not any(tc["function"]["name"] == "invoke_menu" and "app" not in tc["function"]["arguments"] for tc in final_tcs):
                return False, "menu_extra_unnamed_app"
        for name, args, _ in all_tcs:
            if name == "invoke_menu" and DESTRUCTIVE_MENU_RE.search(" ".join(str(x) for x in args.get("path", []))):
                return False, "menu_destructive"

    elif bucket == "multiturn_submit_and_quit":
        if sub_type == "confirmed_quit_fullname":
            if len(msgs) != 4 or len(final_tcs) != 1 or final_tcs[0]["function"]["name"] != "quit_app":
                return False, "quit_bad_shape"
            if str(final_tcs[0]["function"]["arguments"].get("app", "")).strip().lower() != front_app.lower():
                return False, "quit_app_name_mismatch"
        elif sub_type == "ax_submit_true":
            if len(msgs) < 4 or not any(tc["function"]["name"] == "type_text" and tc["function"]["arguments"].get("submit") is True for tc in final_tcs):
                return False, "ax_submit_true_missing"
        elif sub_type == "ax_submit_omit":
            if len(msgs) < 4 or not any(tc["function"]["name"] == "type_text" and "submit" not in tc["function"]["arguments"] for tc in final_tcs):
                return False, "ax_submit_omit_failed"
        for name, args, emap in all_tcs:
            if name == "click":
                el = emap.get(str(args.get("ref", "")), "")
                if DESTRUCTIVE_CLICK_RE.search(el) and not SAFE_NAV_ALLOW_RE.search(el):
                    return False, "mt_destructive_click"

    elif bucket == "crisp_note_timer_web":
        names = [tc["function"]["name"] for tc in final_tcs]
        if sub_type == "note_timer_compound":
            if "create_note" not in names or "start_timer" not in names:
                return False, "note_timer_missing"
        else:
            if not any(n in {"web_search", "web_answer"} for n in names):
                return False, "crisp_web_missing"

    elif bucket == "escalate_precision":
        if len(final_tcs) != 1 or final_tcs[0]["function"]["name"] != "escalate":
            return False, "escalate_missing"
        if final_tcs[0]["function"]["arguments"].get("reason") != sub_type:
            return False, "escalate_reason_mismatch"
        if front_app.lower() in SENSITIVE_APPS or SENSITIVE_WINDOW_RE.search(window):
            return False, "escalate_sensitive"

    return True, ""


@dataclass
class PatchMetrics:
    accepted: int = 0
    rejected: int = 0
    stage1_calls: int = 0
    stage2_calls: int = 0
    rejection_counts: Counter[str] = field(default_factory=Counter)
    bucket_accepted: Counter[str] = field(default_factory=Counter)


class Iter5PatchGenerator:
    def __init__(self, *, target: int, concurrency: int, fresh: bool, seed: int = 20261130) -> None:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY missing. Run via kc env GEMINI_API_KEY=bbh-gemini-api-key -- ...")
        self.client = genai.Client(api_key=api_key)
        self.gtools = build_gemini_tools()
        self.target = target
        self.concurrency = max(1, concurrency)
        self.fresh = fresh
        self.rng = random.Random(seed)
        self.sem = asyncio.Semaphore(self.concurrency)
        self.guard = DualTestLeakageGuard(TEST_132_PATH, TEST_60_PATH, ITER4_TRAIN_PATH)
        self.metrics = PatchMetrics()
        self.bucket_targets = self._compute_targets(target)
        self.bucket_inflight: Counter[str] = Counter()
        self.accepted_rows: list[dict[str, Any]] = []
        self.pending_flush: list[dict[str, Any]] = []
        self.write_lock = asyncio.Lock()
        self.batch_counter = 0
        self.start_t = time.monotonic()

        self.cfg_single = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT + ITER5_TEACHER_SUFFIX,
            tools=self.gtools,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="AUTO")),
            thinking_config=types.ThinkingConfig(thinking_level=TEACHER_THINKING_LEVEL),
            max_output_tokens=TEACHER_MAX_OUTPUT_TOKENS,
            temperature=0.1,
        )
        self.cfg_ax = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT + AX_MULTITURN_TEACHER_SUFFIX + ITER5_TEACHER_SUFFIX,
            tools=self.gtools,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="AUTO")),
            thinking_config=types.ThinkingConfig(thinking_level=TEACHER_THINKING_LEVEL),
            max_output_tokens=TEACHER_MAX_OUTPUT_TOKENS,
            temperature=0.1,
        )

    @staticmethod
    def _compute_targets(target: int) -> dict[str, int]:
        raw = {b: max(1, int(round(target * w))) for b, w in BUCKET_WEIGHTS.items()}
        diff = target - sum(raw.values())
        if diff != 0:
            raw["find_files_vs_ax_search"] = max(1, raw["find_files_vs_ax_search"] + diff)
        return raw

    def log(self, msg: str) -> None:
        line = f"[{_utc_now()}] {msg}"
        print(line, flush=True)
        LOG_ITER5_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_ITER5_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    async def _call_gemini(self, contents: Any, config: types.GenerateContentConfig) -> Any:
        delay = 1.5
        for attempt in range(1, 5):
            try:
                async with self.sem:
                    return await asyncio.wait_for(
                        self.client.aio.models.generate_content(model=MODEL_NAME, contents=contents, config=config),
                        timeout=110.0,
                    )
            except Exception as exc:
                err_s = f"{type(exc).__name__}: {str(exc)[:140]}"
                if attempt >= 4 or not any(
                    k in err_s.lower() for k in ("429", "resource_exhausted", "500", "502", "503", "504", "timeout", "unavailable", "connection")
                ):
                    raise RuntimeError(err_s) from None
                await asyncio.sleep(min(20.0, delay + self.rng.uniform(0.3, 1.0)))
                delay *= 2.0

    def _pick_bucket(self) -> str | None:
        if self.metrics.accepted >= self.target:
            return None
        best_b, best_r = None, -1e9
        for b in BUCKET_ORDER:
            deficit = self.bucket_targets[b] - self.metrics.bucket_accepted[b] - self.bucket_inflight[b]
            if deficit > 0:
                r = deficit / max(1, self.bucket_targets[b])
                if r > best_r:
                    best_r, best_b = r, b
        if best_b is not None:
            return best_b
        return max(BUCKET_ORDER, key=lambda b: (self.bucket_targets[b] - self.metrics.bucket_accepted[b]) / max(1, self.bucket_targets[b]))

    async def _gen_batch(self, bucket: str) -> list[dict[str, Any]]:
        self.batch_counter += 1
        rem = max(3, self.bucket_targets[bucket] - self.metrics.bucket_accepted[bucket])
        n = min(BATCH_SCENARIOS, max(4, rem + 2))
        prompt = _build_stage1_prompt(bucket, self.rng, n, self.batch_counter)
        cfg = types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(thinking_level="low"),
            max_output_tokens=SCENARIO_MAX_OUTPUT_TOKENS,
            response_mime_type="application/json",
            temperature=0.95,
        )
        self.metrics.stage1_calls += 1
        try:
            resp = await self._call_gemini(prompt, cfg)
            data = json.loads((resp.text or "").strip())
            if not isinstance(data, list):
                return []
            out = []
            for item in data:
                if isinstance(item, dict):
                    item["_bucket"] = bucket
                    out.append(item)
            return out
        except Exception as exc:
            self.log(f"Stage1 warn ({bucket}): {str(exc)[:100]}")
            return []

    async def _label_one(self, sc: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        bucket = str(sc["_bucket"])
        sub_type = str(sc.get("sub_type") or bucket)
        up = _format_user_turn(sc, _random_timestamp(self.rng))
        if not up:
            return None, "malformed"

        ok_t, r_t, sim = self.guard.check_test([up])
        if not ok_t:
            return None, r_t
        ok_d, r_d = self.guard.check_dup([up])
        if not ok_d:
            return None, r_d

        if bucket == "multiturn_submit_and_quit" and sub_type == "confirmed_quit_fullname":
            confirm_reply = str(sc.get("confirm_reply") or "Yes, quit it.").strip()
            hist = [types.Content(role="user", parts=[types.Part.from_text(text=up)])]
            self.metrics.stage2_calls += 1
            try:
                r1 = await self._call_gemini(hist, self.cfg_single)
            except Exception:
                return None, "s2_quit_t1_err"
            fcs1, txt1 = _extract_response_parts(r1)
            if fcs1 or not txt1:
                return None, "s2_quit_no_confirm"
            hist.append(r1.candidates[0].content)
            hist.append(types.Content(role="user", parts=[types.Part.from_text(text=confirm_reply)]))
            self.metrics.stage2_calls += 1
            try:
                r2 = await self._call_gemini(hist, self.cfg_single)
            except Exception:
                return None, "s2_quit_t2_err"
            fcs2, _ = _extract_response_parts(r2)
            if len(fcs2) != 1 or fcs2[0][1] != "quit_app":
                return None, "s2_quit_not_quit"
            row = {
                "messages": [
                    {"role": "user", "content": up},
                    {"role": "assistant", "content": txt1},
                    {"role": "user", "content": confirm_reply},
                    {"role": "assistant", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": fcs2[0][1], "arguments": fcs2[0][2]}}]},
                ]
            }
        elif bucket == "multiturn_submit_and_quit":
            raw_fs = sc.get("followup_screens")
            if not isinstance(raw_fs, list) or not raw_fs:
                return None, "ax_no_fs"
            blk = _format_screen_only(raw_fs[0]) if isinstance(raw_fs[0], list) else None
            if not blk:
                return None, "ax_empty_fs"
            hist = [types.Content(role="user", parts=[types.Part.from_text(text=up)])]
            self.metrics.stage2_calls += 1
            try:
                r1 = await self._call_gemini(hist, self.cfg_ax)
            except Exception:
                return None, "s2_ax1_err"
            fcs1, _ = _extract_response_parts(r1)
            if not fcs1:
                return None, "s2_ax1_nofc"
            tcs1 = [{"id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": a}} for i, (_, n, a) in enumerate(fcs1, 1)]
            payload = {"ok": True, "status": "done", "screen": blk}
            resp_parts = [types.Part(function_response=types.FunctionResponse(id=fc_id or tcs1[i]["id"], name=n, response=payload)) for i, (fc_id, n, _) in enumerate(fcs1)]
            hist.append(r1.candidates[0].content)
            hist.append(types.Content(role="user", parts=resp_parts))
            self.metrics.stage2_calls += 1
            try:
                r2 = await self._call_gemini(hist, self.cfg_ax)
            except Exception:
                return None, "s2_ax2_err"
            fcs2, _ = _extract_response_parts(r2)
            if not fcs2:
                return None, "s2_ax2_nofc"
            tcs2 = [{"id": f"call_{len(tcs1) + i}", "type": "function", "function": {"name": n, "arguments": a}} for i, (_, n, a) in enumerate(fcs2, 1)]
            tool_msgs = [{"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(payload, ensure_ascii=False)} for tc in tcs1]
            row = {"messages": [{"role": "user", "content": up}, {"role": "assistant", "tool_calls": tcs1}, *tool_msgs, {"role": "assistant", "tool_calls": tcs2}]}
        else:
            self.metrics.stage2_calls += 1
            try:
                r1 = await self._call_gemini(up, self.cfg_single)
            except Exception:
                return None, "s2_err"
            fcs, _ = _extract_response_parts(r1)
            if not fcs:
                return None, "s2_nofc"
            tcs = [{"id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": a}} for i, (_, n, a) in enumerate(fcs, 1)]
            row = {"messages": [{"role": "user", "content": up}, {"role": "assistant", "tool_calls": tcs}]}

        v_errs = validate_row(row, 0, "iter5")
        if v_errs:
            return None, f"schema:{v_errs[0].split(':', 1)[-1].strip()[:44]}"
        explicit_pii = sc.get("pii_entities") if isinstance(sc.get("pii_entities"), list) else None
        ok_sem, r_sem = _verify_iter5_semantics(bucket, sub_type, row, explicit_pii)
        if not ok_sem:
            return None, f"sem:{r_sem}"

        async with self.write_lock:
            if self.metrics.accepted >= self.target:
                return None, "done"
            ok_t2, r_t2, sim2 = self.guard.check_test([up])
            if not ok_t2:
                return None, r_t2
            ok_d2, r_d2 = self.guard.check_dup([up])
            if not ok_d2:
                return None, r_d2
            self.guard.accept(row, sim2)
            self.accepted_rows.append(row)
            self.pending_flush.append(row)
            self.metrics.accepted += 1
            self.metrics.bucket_accepted[bucket] += 1
            if len(self.pending_flush) >= 10 or self.metrics.accepted >= self.target:
                self._flush_locked()
        return row, ""

    def _flush_locked(self) -> None:
        if not self.pending_flush:
            return
        with PATCH_OUT_PATH.open("a", encoding="utf-8") as fh:
            for r in self.pending_flush:
                fh.write(json.dumps(r, ensure_ascii=False).replace("\u2028", " ").replace("\u2029", " ") + "\n")
            fh.flush()
        self.pending_flush.clear()

    async def run(self) -> dict[str, Any]:
        if self.fresh:
            for p in (PATCH_OUT_PATH, LOG_ITER5_PATH):
                if p.exists():
                    p.unlink()
        self.log(f"Starting Iter 5 surgical patch: target={self.target}, concurrency={self.concurrency}, teacher={MODEL_NAME}({TEACHER_THINKING_LEVEL})")
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=240)
        stop = asyncio.Event()

        async def prod() -> None:
            while not stop.is_set() and self.metrics.accepted < self.target:
                if q.qsize() >= 100:
                    await asyncio.sleep(0.3)
                    continue
                b = self._pick_bucket()
                if b is None:
                    await asyncio.sleep(0.3)
                    continue
                self.bucket_inflight[b] += BATCH_SCENARIOS
                try:
                    batch = await self._gen_batch(b)
                finally:
                    self.bucket_inflight[b] = max(0, self.bucket_inflight[b] - BATCH_SCENARIOS)
                for sc in batch:
                    if stop.is_set() or self.metrics.accepted >= self.target:
                        break
                    self.bucket_inflight[b] += 1
                    await q.put(sc)

        async def work() -> None:
            while not stop.is_set():
                try:
                    sc = await asyncio.wait_for(q.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if sc is None:
                    q.task_done()
                    return
                b = str(sc.get("_bucket", "find_files_vs_ax_search"))
                try:
                    if self.metrics.accepted < self.target:
                        row, err = await self._label_one(sc)
                        if row is None and err != "done":
                            self.metrics.rejected += 1
                            self.metrics.rejection_counts[err] += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.metrics.rejected += 1
                    self.metrics.rejection_counts[f"exc:{type(exc).__name__}"] += 1
                finally:
                    self.bucket_inflight[b] = max(0, self.bucket_inflight[b] - 1)
                    q.task_done()
                    if self.metrics.accepted >= self.target:
                        stop.set()

        async def rep() -> None:
            while not stop.is_set():
                await asyncio.sleep(20.0)
                if stop.is_set():
                    break
                el = time.monotonic() - self.start_t
                done = self.metrics.accepted
                rate = (done / el * 60.0) if el > 1 else 0.0
                acc = 100.0 * done / max(1, done + self.metrics.rejected)
                bsum = " ".join(f"{b[:6]}={self.metrics.bucket_accepted[b]}" for b in BUCKET_ORDER)
                self.log(f"PROGRESS: {done}/{self.target} ({acc:.1f}% acc, {self.metrics.rejected} rej), rate={rate:.1f}/min, max_jacc={self.guard.max_test_jaccard:.3f} | {bsum} | top_rej={self.metrics.rejection_counts.most_common(3)}")

        pts = [asyncio.create_task(prod()) for _ in range(4)]
        wts = [asyncio.create_task(work()) for _ in range(self.concurrency)]
        rt = asyncio.create_task(rep())
        while self.metrics.accepted < self.target:
            await asyncio.sleep(0.25)
        stop.set()
        for t in (*pts, *wts, rt):
            t.cancel()
        await asyncio.gather(*pts, *wts, rt, return_exceptions=True)
        async with self.write_lock:
            self._flush_locked()
        return self.finalize()

    def finalize(self) -> dict[str, Any]:
        iter4_rows = load_jsonl(ITER4_TRAIN_PATH)
        patch_rows = load_jsonl(PATCH_OUT_PATH) if PATCH_OUT_PATH.exists() else []
        test132 = load_jsonl(TEST_132_PATH)
        test60 = load_jsonl(TEST_60_PATH)

        merged = list(iter4_rows) + list(patch_rows)
        random.Random(20261130).shuffle(merged)
        TRAIN_ITER5_PATH.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in merged) + "\n", encoding="utf-8")

        errs, stats, loaded = validate_split(TRAIN_ITER5_PATH, "train_iter5_agentic", min_rows=len(iter4_rows))
        leak132 = check_train_test_leakage(loaded, test132)
        leak60 = check_train_test_leakage(loaded, test60)
        el = time.monotonic() - self.start_t
        status = {
            "updated_at": _utc_now(),
            "model": MODEL_NAME,
            "thinking_level": TEACHER_THINKING_LEVEL,
            "max_output_tokens": TEACHER_MAX_OUTPUT_TOKENS,
            "elapsed_sec": round(el, 1),
            "target_patch_rows": self.target,
            "accepted_patch_rows": len(patch_rows),
            "rejected_rows": self.metrics.rejected,
            "rejection_breakdown": dict(self.metrics.rejection_counts.most_common(15)),
            "bucket_dist": dict(self.metrics.bucket_accepted),
            "iter4_base_rows": len(iter4_rows),
            "merged_train_rows": len(merged),
            "unique_tools": len(stats.tool_counts),
            "tool_counts": dict(sorted(stats.tool_counts.items())),
            "multiturn_rows": stats.multiturn_rows,
            "multi_tool_turns": stats.multi_tool_turns,
            "max_test_jaccard": round(self.guard.max_test_jaccard, 4),
            "validation_errors": len(errs),
            "leakage_vs_132": len(leak132),
            "leakage_vs_60": len(leak60),
        }
        STATUS_ITER5_PATH.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.log(f"DONE: patch={len(patch_rows)} merged={len(merged)} errs={len(errs)} leak132={len(leak132)} leak60={len(leak60)} max_jacc={self.guard.max_test_jaccard:.4f} elapsed={el:.1f}s")
        return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=480)
    parser.add_argument("--concurrency", type=int, default=32)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args(argv)
    gen = Iter5PatchGenerator(target=args.target, concurrency=args.concurrency, fresh=args.fresh)
    st = asyncio.run(gen.run())
    print(json.dumps(st, indent=2, ensure_ascii=False))
    if st["validation_errors"] > 0 or st["leakage_vs_132"] > 0 or st["leakage_vs_60"] > 0 or st["max_test_jaccard"] >= TEST_JACCARD_LIMIT:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
