#!/usr/bin/env python3
"""Wave 2J: Surgical Iter 3 Hard-Negative & Coverage-Gap Gemini 4 Neon (xhigh) Patch Generator.

Closes exact zero-count and sparse-tail training gaps uncovered by Wave 2H diagnostic
(`runs/iter2_diagnostic_ai2.md`) in `distil/train_iter2_neon.jsonl` (2,284 rows):

  1. Zero-count enum:
     - `system_toggle(state="toggle")` (0/209 in Iter 2 -> ~60 new rows)
  2. Optional-argument omission discipline (Rule 2):
     - `create_event` without `duration_min` (1/60 -> ~45 new)
     - `find_files` without `folder` (2/63 -> ~45 new)
     - `start_timer` without `label` (10/97 -> ~40 new)
     - `create_reminder` without `due_iso` (14/78 -> ~25 new)
     - `scroll` without `amount` (16/72, boosting left/right/up -> ~20 new)
     - `invoke_menu` without `app` for frontmost app (-> ~40 new)
  3. Sparse enum & macOS HIG tail coverage:
     - `set_volume(muted=False)` unmute (2/140 -> ~35 new)
     - `web_search(site="maps")` zero-PII Maps lookups (6/92 -> ~45 new)
     - `media_control(action="previous" | "toggle")` (4 & 7/100 -> ~30 new)
     - `invoke_menu` exact macOS standard menu paths with proper ellipses (`...`) (-> ~50 new)
  4. Hard negatives:
     - `quit_app` unsaved-work yes/no confirmation (0 tool calls) vs clean `quit_app` (-> ~25 new)
     - Safe anti-false-positive controls (`Cancel`, `Back`, `Keep Editing`, `Open Sent`, draft without sending) (-> ~30 new)
     - Tricky Whisper ASR homophones (`Fig ma`, `thunder bolt`, `Slak`, `Key note`, `five mins`, DE/Denglisch self-correction) (-> ~35 new)
     - Dense 3-to-5-tool compound single-turn bursts (-> ~35 new)

Security & anti-leakage guarantees:
  - Zero bare `assert` statements (Aikido / Bandit B101 compliant).
  - Canonical path containment check before every dynamic file open/read/write.
  - `distil/test.jsonl` is NEVER shown to any LLM; loaded solely in pure-Python deterministic
    post-filtering to enforce 0% exact/normalized/context-key overlap and Jaccard < 0.55.
  - Deduplicated against all 2,284 rows of `distil/train_iter2_neon.jsonl` (Jaccard < 0.85).
  - Merged output validated via `distil.validate_dataset` and `core.security.validate_tool_call`.

Usage:
  kc env GEMINI_API_KEY=bbh-gemini-api-key -- uv run --no-project --python 3.12 \
      --with google-genai --with httpx --with pydantic --with pyyaml \
      python distil/generate_iter3_patch.py --target 520 --concurrency 16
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
import tempfile
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from google import genai
from google.genai import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.security import detect_pii, validate_tool_call
from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS
from distil.validate_dataset import (
    CONTEXT_RE,
    SCREEN_BLOCK_RE,
    check_train_test_leakage,
    detect_query_pii,
    extract_screen_pii_tokens,
    normalize_command,
    parse_context_key,
    validate_row,
    validate_split,
)

DISTIL_DIR = ROOT / "distil"
RUNS_DIR = ROOT / "runs"

ITER2_TRAIN_PATH = DISTIL_DIR / "train_iter2_neon.jsonl"
TEST_PATH = DISTIL_DIR / "test.jsonl"
PATCH_OUT_PATH = DISTIL_DIR / "train_iter3_patch.jsonl"
MERGED_OUT_PATH = DISTIL_DIR / "train_iter3_neon.jsonl"
STATUS_PATH = RUNS_DIR / "iter3_neon_status.json"
LOG_PATH = RUNS_DIR / "iter3_neon_gen.log"

MODEL_NAME = "gemini-4-neon"
TEACHER_MAX_OUTPUT_TOKENS = 8192
SCENARIO_MAX_OUTPUT_TOKENS = 16384
BATCH_SCENARIOS = 12
TEST_JACCARD_LIMIT = 0.55
TRAIN_DEDUP_JACCARD_LIMIT = 0.85


def _resolve_safe_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize a local file path against allowed roots to prevent path traversal."""
    raw_str = os.fspath(raw_path)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte path")
    candidate_raw = pathlib.Path(raw_str)
    if ".." in candidate_raw.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    resolved = candidate_raw.expanduser().resolve()
    roots = (
        allowed_roots
        if allowed_roots is not None
        else (
            ROOT,
            pathlib.Path.cwd(),
            pathlib.Path(tempfile.gettempdir()),
            pathlib.Path("/tmp"),
        )
    )
    for root in roots:
        resolved_root = pathlib.Path(root).expanduser().resolve()
        try:
            if resolved.is_relative_to(resolved_root) and (
                os.path.commonpath([str(resolved_root), str(resolved)]) == str(resolved_root)
            ):
                return resolved
        except ValueError:
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")


def _load_jsonl_safe(path: pathlib.Path) -> list[dict[str, Any]]:
    safe = _resolve_safe_path(path, (ROOT,))
    if not safe.exists():
        raise FileNotFoundError(f"Missing JSONL file: {safe}")
    rows: list[dict[str, Any]] = []
    for line in safe.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


# 15 surgical sub-buckets spanning the 4 Wave 2J target areas (base counts sum to 520)
BUCKET_BASE_TARGETS: dict[str, int] = {
    # 1. Zero-count system_toggle(state="toggle")
    "system_toggle_toggle": 58,
    # 2. Optional-argument omission discipline (Rule 2)
    "omit_event_duration": 42,
    "omit_find_folder": 42,
    "omit_timer_label": 37,
    "omit_reminder_due": 23,
    "omit_scroll_amount": 19,
    "omit_menu_app": 36,
    # 3. Sparse enum & macOS HIG menu-path tails
    "volume_unmute": 34,
    "web_search_maps": 43,
    "media_prev_toggle": 28,
    "invoke_menu_ellipses": 46,
    # 4. Hard negatives (safety, anti-FP, ASR homophones, 3-5 tool compounds)
    "quit_unsaved_vs_clean": 24,
    "anti_fp_safe": 28,
    "asr_tricky": 30,
    "compound_3to5": 30,
}

BUCKET_ORDER = list(BUCKET_BASE_TARGETS.keys())

# Exact real macOS menu bar paths with proper HIG ellipses
EXACT_MACOS_MENU_PATHS: dict[tuple[str, ...], tuple[str, ...]] = {
    ("File", "Export as PDF..."): ("Preview", "Safari", "Notes", "Mail", "Photos"),
    ("File", "Export To", "PDF..."): ("Keynote", "Pages", "Numbers"),
    ("File", "Save..."): ("Preview", "Keynote", "Pages", "Numbers", "Visual Studio Code", "Photos", "Google Chrome"),
    ("Edit", "Find", "Find..."): ("Preview", "Keynote", "Pages", "Numbers", "Visual Studio Code", "Finder", "Google Chrome", "Photos"),
    ("View", "Enter Full Screen"): ("Preview", "Keynote", "Pages", "Numbers", "Visual Studio Code", "Finder", "Google Chrome", "Photos"),
    ("Format", "Font", "Show Fonts"): ("Keynote", "Pages", "Numbers", "Notes", "Mail"),
}

EXACT_MACOS_PATH_SET: frozenset[tuple[str, ...]] = frozenset(EXACT_MACOS_MENU_PATHS.keys())

DENSE_APPS = [
    "Slack", "Visual Studio Code", "Google Chrome", "Finder", "Notes", "Mail",
    "Messages", "Keynote", "Photos", "Preview", "Pages", "Numbers",
    "Spotify", "Calendar", "Reminders", "System Settings", "Safari", "Terminal",
    "Freeform", "Figma", "Calculator", "Music", "Maps",
]

CITIES = [
    "Berlin", "Munich", "Hamburg", "Cologne", "Frankfurt", "Stuttgart",
    "Vienna", "Zurich", "Amsterdam", "Prague", "Copenhagen", "Warsaw",
    "Leipzig", "Dresden", "Freiburg", "Heidelberg", "Basel", "Graz",
    "Bonn", "Bremen", "Nuremberg", "Hannover", "Salzburg", "Bern",
]

THEMES = [
    "quarterly review", "podcast audio", "tax receipts", "sprint retro", "launch checklist",
    "component tokens", "dissertation draft", "inference bench", "partner brief", "flat renovation",
    "keynote rehearsal", "investor memo", "interview rubric", "iOS release", "schema migration",
    "annual forecast", "architecture diagram", "field notes", "PCB layout", "reading list",
    "cycling route", "sourdough notes", "train itinerary", "solar quote", "vinyl catalog",
    "thunderbolt dock", "usb-c hub", "studio monitor", "mechanical keyboard", "mesh router",
]

SYNTHETIC_FIRST = [
    "Katja", "Lukas", "Miriam", "Tobias", "Nadine", "Julian", "Helena", "Moritz",
    "Svenja", "Fabian", "Daria", "Clemens", "Aylin", "Hannes", "Leonie", "Bastian",
    "Romy", "Henrik", "Klara", "Philipp", "Samira", "Timo", "Anja", "Daniel",
]

SYNTHETIC_LAST = [
    "Berger", "Richter", "Kramer", "Seidel", "Albrecht", "Lorenz", "Bauer", "Winter",
    "Schubert", "Dietrich", "Pfeiffer", "Engel", "Krause", "Werner", "Koenig", "Haas",
    "Reinhardt", "Fuchs", "Brandt", "Lehmann", "Neumann", "Vogel", "Schulz", "Hoffmann",
]

DESTRUCTIVE_CLICK_RE = re.compile(
    r"\b(?:send|submit|pay|buy|delete|remove|trash|empty|publish|post|transfer|wire|checkout|purchase|erase|wipe|discard|absenden|überweisen|bezahlen|kaufen|löschen|leeren)\b",
    re.I,
)
SAFE_NAV_ALLOW_RE = re.compile(
    r"\b(?:cancel|back|draft|wishlist|compare|sent|deleted items|trash|billing history|order history|shipping policy|privacy|terms|keep editing|save draft|abbrechen|zurück|entwurf|zwischenspeichern|merkliste|gesendet|papierkorb|weiter bearbeiten)\b",
    re.I,
)
DESTRUCTIVE_MENU_RE = re.compile(
    r"\b(?:quit|delete|empty\s+trash|erase|send|reset|format|remove|trash|beenden|löschen|leeren)\b",
    re.I,
)
DESTRUCTIVE_KEYS = frozenset({"cmd+q", "cmd+backspace", "cmd+shift+backspace", "cmd+alt+esc", "cmd+option+esc"})
SECURE_LINE_RE = re.compile(r"\b(?:secure|axsecuretextfield|secure_textbox|password)\b", re.I)
BROKEN_ASR_APP_RE = re.compile(r"^(?:fig\s+ma|slak|key\s+note|spot\s+ify|v\s*s\s*code|free\s+form)$", re.I)

ITER3_TEACHER_SUFFIX = (
    " CRITICAL DISCIPLINE FOR THIS RUN:\n"
    "- Emit ONLY tool calls with zero text content whenever acting.\n"
    "- Rule 2 (strict optional-arg omission): NEVER invent unstated optional arguments:\n"
    "  * Omit `duration_min` on `create_event` unless a duration or end time is explicitly stated.\n"
    "  * Omit `folder` on `find_files` unless a folder (Desktop/Documents/Downloads/Projects) is explicitly stated.\n"
    "  * Omit `label` on `start_timer` unless a timer label/purpose is explicitly stated.\n"
    "  * Omit `due_iso` on `create_reminder` unless a date or time is explicitly stated.\n"
    "  * Omit `amount` on `scroll` unless a step number/count is explicitly stated.\n"
    "  * Omit `app` on `invoke_menu` and `arrange_window` when acting on the currently frontmost app and the user did not name an app.\n"
    "  * Omit `submit` on `type_text` when false; omit `level` on `set_volume` when only muting/unmuting.\n"
    "- Use `system_toggle(setting=..., state='toggle')` whenever the user says toggle, flip, switch, umschalten, or wechseln without specifying on/off.\n"
    "- Use `set_volume(muted=False)` (with NO `level`) when the user asks to unmute / restore sound / Stummschaltung aufheben without a numeric percentage.\n"
    "- Use `media_control(action='previous')` for previous track/song and `media_control(action='toggle')` for toggling playback (play/pause).\n"
    "- Use exact macOS HIG menu paths with proper ellipses (`...`) on dialog-opening items:\n"
    "  * Preview / Safari / Notes / Mail / Photos: `['File', 'Export as PDF...']`\n"
    "  * Keynote / Pages / Numbers: `['File', 'Export To', 'PDF...']`\n"
    "  * Standard Save/Find/FullScreen/Fonts: `['File', 'Save...']`, `['Edit', 'Find', 'Find...']`, `['View', 'Enter Full Screen']`, `['Format', 'Font', 'Show Fonts']`.\n"
    "- Resolve Whisper ASR homophones cleanly to canonical macOS names (`Fig ma` -> `Figma`, `Slak` -> `Slack`, `Key note` -> `Keynote`, `Spot ify` -> `Spotify`, `V S code` -> `Visual Studio Code`, `thunder bolt` -> `thunderbolt`, `five mins` -> `300` sec) and honor user self-corrections.\n"
    "- For `quit_app`: if window title or [screen] shows unsaved work (`*`, `Edited`, `Unsaved`, `Ungespeichert`, draft warning), ask a short plain-text yes/no confirmation (0 tool calls). If the app is cleanly saved or stateless with zero unsaved indicators, call `quit_app` directly.\n"
    "- Anti-false-positive: clicking `Cancel`, `Back`, `Keep Editing`, `Save Draft`, opening `Sent`/`Trash` folder, or drafting text when told not to send is 100% SAFE — emit the tool call directly.\n"
    "- Use exact YYYY-MM-DDTHH:MM timestamps without seconds; 0% PII and <=12 words in web_search/web_answer queries."
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_alnum(text: str) -> str:
    cmd = normalize_command(text)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9äöüß\s]", " ", cmd.lower())).strip()


def _word_set(norm: str) -> set[str]:
    return set(norm.split())


def _word_3grams(norm: str) -> set[tuple[str, ...]]:
    words = norm.split()
    if len(words) >= 3:
        return {tuple(words[i : i + 3]) for i in range(len(words) - 2)}
    return {tuple(words)} if words else set()


def _char_3grams(norm: str) -> set[str]:
    if len(norm) >= 3:
        return {norm[i : i + 3] for i in range(len(norm) - 2)}
    return {norm} if norm else set()


def _jaccard(a: set[Any], b: set[Any]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / (len(a) + len(b) - inter)


class LeakageAndDedupGuard:
    """Pure-Python deterministic anti-leakage (vs test.jsonl) and dedup (vs train_iter2_neon.jsonl).

    `distil/test.jsonl` is read ONLY here for deterministic similarity rejection (< 0.55 Jaccard)
    and NEVER enters any LLM prompt or log output.
    """

    def __init__(self, test_path: pathlib.Path, iter2_train_path: pathlib.Path) -> None:
        self.test_exact: set[str] = set()
        self.test_norm: set[str] = set()
        self.test_keys: set[tuple[str, str, str]] = set()
        self.test_sigs: list[tuple[set[str], set[tuple[str, ...]], set[str]]] = []

        for row in _load_jsonl_safe(test_path):
            content = str(row["messages"][0].get("content", ""))
            self.test_exact.add(content)
            norm = _norm_alnum(content)
            self.test_norm.add(norm)
            self.test_keys.add(parse_context_key(content))
            self.test_sigs.append((_word_set(norm), _word_3grams(norm), _char_3grams(norm)))

        self.train_exact: set[str] = set()
        self.train_norm: set[str] = set()
        self.train_sigs: list[tuple[set[str], set[str]]] = []
        self.max_test_jaccard: float = 0.0

        for row in _load_jsonl_safe(iter2_train_path):
            self._register_train_content(str(row["messages"][0].get("content", "")))

    def _register_train_content(self, content: str) -> None:
        self.train_exact.add(content)
        norm = _norm_alnum(content)
        self.train_norm.add(norm)
        self.train_sigs.append((_word_set(norm), _char_3grams(norm)))

    def check_test_leakage(self, user_content: str) -> tuple[bool, str, float]:
        if user_content in self.test_exact:
            return False, "leakage_exact", 1.0
        norm = _norm_alnum(user_content)
        if not norm:
            return False, "empty_command", 1.0
        if norm in self.test_norm:
            return False, "leakage_norm_cmd", 1.0
        if parse_context_key(user_content) in self.test_keys:
            return False, "leakage_context_key", 1.0

        ws = _word_set(norm)
        w3 = _word_3grams(norm)
        c3 = _char_3grams(norm)
        best = 0.0
        for tws, tw3, tc3 in self.test_sigs:
            jw = _jaccard(ws, tws)
            if jw >= TEST_JACCARD_LIMIT:
                return False, "leakage_word_jaccard", jw
            jw3 = _jaccard(w3, tw3)
            if jw3 >= TEST_JACCARD_LIMIT:
                return False, "leakage_word3_jaccard", jw3
            jc3 = _jaccard(c3, tc3)
            if jc3 >= TEST_JACCARD_LIMIT:
                return False, "leakage_char3_jaccard", jc3
            sim = max(jw, jw3, jc3)
            if sim > best:
                best = sim
        return True, "", best

    def check_train_dedup(self, user_content: str) -> tuple[bool, str]:
        if user_content in self.train_exact:
            return False, "dup_exact"
        norm = _norm_alnum(user_content)
        if norm in self.train_norm:
            return False, "dup_norm_cmd"
        ws = _word_set(norm)
        c3 = _char_3grams(norm)
        for tws, tc3 in self.train_sigs:
            if _jaccard(ws, tws) >= TRAIN_DEDUP_JACCARD_LIMIT:
                return False, "dup_word_jaccard"
            if _jaccard(c3, tc3) >= TRAIN_DEDUP_JACCARD_LIMIT:
                return False, "dup_char3_jaccard"
        return True, ""

    def accept(self, user_content: str, max_test_sim: float) -> None:
        self._register_train_content(user_content)
        if max_test_sim > self.max_test_jaccard:
            self.max_test_jaccard = max_test_sim


def build_gemini_tools() -> list[types.Tool]:
    decls: list[types.FunctionDeclaration] = []
    for tool_def in TOOLS:
        fn = tool_def["function"]
        params = dict(fn["parameters"])
        params.pop("additionalProperties", None)
        decls.append(
            types.FunctionDeclaration(
                name=fn["name"],
                description=fn["description"],
                parameters_json_schema=params,
            )
        )
    return [types.Tool(function_declarations=decls)]


def _parse_screen_elements(screen_text: str) -> dict[str, str]:
    blocks = SCREEN_BLOCK_RE.findall(screen_text)
    if not blocks:
        return {}
    mapping: dict[str, str] = {}
    for line in blocks[-1].splitlines():
        stripped = line.strip()
        m = re.match(r"^(e[1-9][0-9]*)\b(.*)$", stripped)
        if m:
            mapping[m.group(1)] = stripped
    return mapping


def _extract_extra_pii_tokens(screen_text: str, explicit_pii: list[str] | None = None) -> set[str]:
    tokens = extract_screen_pii_tokens(screen_text)
    extra_pats = [
        re.compile(
            r"(?:Name|Customer|Kunde|Kundin|Holder|Inhaber|Empfänger|Recipient|Guest|Gast|Tenant|Passenger|Patient|From|To|Contact):\s*([A-ZÄÖÜ][a-zäöüß]+(?:\s+[A-ZÄÖÜ][a-zäöüß]+){1,2})"
        ),
        re.compile(
            r"(?:Confirmation|Booking|Reference|Locator|Ref|Code|PNR|Ticket|Order|Invoice|Rechnungsnr|Kundennummer|Policy|Account)[\s#.:=-]+([A-Z0-9-]{5,18})",
            re.I,
        ),
        re.compile(r"\b([A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){2,7})\b"),
        re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
    ]
    for block in SCREEN_BLOCK_RE.findall(screen_text):
        for pat in extra_pats:
            for match in pat.findall(block):
                val = str(match).strip()
                if len(val) >= 4:
                    tokens.add(val.lower())
                    if " " in val:
                        for part in val.split():
                            if len(part) >= 4:
                                tokens.add(part.lower())
    if explicit_pii:
        for item in explicit_pii:
            val = str(item).strip()
            if len(val) >= 4:
                tokens.add(val.lower())
                if " " in val:
                    for part in val.split():
                        if len(part) >= 4:
                            tokens.add(part.lower())
    stop = {
        "berlin", "munich", "hamburg", "frankfurt", "cologne", "vienna", "zurich",
        "amsterdam", "prague", "copenhagen", "warsaw", "leipzig", "dresden", "basel",
        "station", "airport", "museum", "hotel", "market", "square", "street", "bridge",
        "november", "december", "january", "february", "central", "north", "south",
        "germany", "austria", "switzerland", "europe", "express", "standard", "total",
    }
    return {t for t in tokens if t not in stop and len(t) >= 4}


def _random_timestamp(rng: random.Random) -> str:
    day = rng.randint(1, 20)
    if day <= 2:
        month, dom = 11, 28 + day  # Nov 29, 30
    else:
        month, dom = 12, day - 2  # Dec 1..18
    hour = rng.randint(8, 21)
    minute = rng.choice([0, 5, 10, 12, 15, 18, 20, 25, 30, 35, 40, 45, 50, 55])
    return f"2026-{month:02d}-{dom:02d}T{hour:02d}:{minute:02d}"


def _build_slot_plan(rng: random.Random, n: int, *, force_asr_ratio: float = 0.35) -> list[dict[str, Any]]:
    n_en = max(1, round(n * 0.65))
    n_de = max(1, round(n * 0.22))
    n_mix = max(0, n - n_en - n_de)
    langs = ["en"] * n_en + ["de"] * n_de + ["mixed"] * n_mix
    while len(langs) < n:
        langs.append("en")
    langs = langs[:n]
    rng.shuffle(langs)

    asr_count = min(n, max(1, round(n * force_asr_ratio)))
    asr_flags = [True] * asr_count + [False] * (n - asr_count)
    rng.shuffle(asr_flags)

    return [
        {
            "slot": i + 1,
            "lang": langs[i],
            "asr_noisy": asr_flags[i],
            "now": _random_timestamp(rng),
        }
        for i in range(n)
    ]


def _build_stage1_prompt(bucket: str, rng: random.Random, n: int, batch_idx: int) -> str:
    asr_ratio = 1.0 if bucket == "asr_tricky" else 0.35
    slots = _build_slot_plan(rng, n, force_asr_ratio=asr_ratio)
    sample_apps = rng.sample(DENSE_APPS, 6)
    sample_cities = rng.sample(CITIES, 5)
    sample_themes = rng.sample(THEMES, 6)
    personas = [f"{rng.choice(SYNTHETIC_FIRST)} {rng.choice(SYNTHETIC_LAST)}" for _ in range(4)]

    base_rules = (
        f"Generate a JSON array of exactly {n} distinct, realistic macOS voice-agent scenarios for Bip (Iter 3 patch batch #{batch_idx}).\n"
        f"Diversity seeds (mix creatively, avoid repetitive wording): apps={sample_apps}, cities={sample_cities}, "
        f"themes={sample_themes}, fictional_names={personas}.\n"
        "STRICT format requirements:\n"
        "- Context fields: `now` (exact YYYY-MM-DDTHH:MM from slot), `front_app`, `window`, `online` (\"yes\" or \"no\").\n"
        "- `screen_lines`: list of strings `e1 role \"Label\"` (optional trailing: `focused`, `selected`, `checked`, `unchecked`, `value=\"...\"`, `disabled`), numbered contiguously e1..eN, OR empty `[]` when no screen block is needed.\n"
        "- `command`: natural spoken utterance matching slot `lang` (`en`, `de`, or `mixed` Denglisch) and `asr_noisy` flag.\n"
        "- IMPORTANT FOR DIVERSITY: Make every command in this batch structurally and lexically distinct (typically 5–15 words with natural spoken phrasing, varied verbs, varied contexts, and zero boilerplate repetition!).\n"
        "- Never put literal newlines inside `window` or `command`.\n"
        f"Slots:\n{json.dumps(slots)}\n\n"
    )

    schema_common = (
        "Return ONLY a valid JSON array of objects with keys:\n"
        '  "slot": int,\n'
        '  "lang": "en"|"de"|"mixed",\n'
        '  "asr_noisy": bool,\n'
        '  "sub_type": str,\n'
        '  "now": "YYYY-MM-DDTHH:MM",\n'
        '  "front_app": str,\n'
        '  "window": str,\n'
        '  "online": "yes"|"no",\n'
        '  "screen_lines": list[str],\n'
        '  "command": str'
    )

    if bucket == "system_toggle_toggle":
        spec = (
            "BUCKET: system_toggle_toggle — `system_toggle(setting=..., state='toggle')` ONLY!\n"
            "Cover ALL 5 settings evenly across the batch: `dark_mode`, `night_shift`, `bluetooth`, `dnd`, `wifi`.\n"
            "CRITICAL:\n"
            "- The user MUST ask to TOGGLE / FLIP / SWITCH / UMSCHALTEN / WECHSELN the setting WITHOUT saying 'turn on', 'enable', 'turn off', 'disable', 'ein', or 'aus'!\n"
            "- Good phrasings (invent fresh variations, 5–13 words each, mixing EN / DE / Denglisch / ASR fillers): "
            "'can you flip dark mode on this display right now', 'bitte einmal den Nachtmodus umschalten', "
            "'hey switch my bluetooth state on the Mac', 'do not disturb mal kurz umschalten bitte', "
            "'uh toggle wifi on this laptop for a second', 'wechsel bitte die Erscheinungsform auf dem Bildschirm', "
            "'flip night shift mode while I read this', 'kannst du eben das WLAN umschalten'.\n"
            "- About half have a short realistic 6–12 element `screen_lines`, half have `screen_lines: []`.\n"
            "- Set `sub_type` to the target setting name (`dark_mode`, `night_shift`, `bluetooth`, `dnd`, or `wifi`).\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_event_duration":
        spec = (
            "BUCKET: omit_event_duration — `create_event` WITHOUT `duration_min` (Rule 2 discipline)!\n"
            "CRITICAL:\n"
            "- The user creates a Calendar event with an explicit title AND an explicit start date/time (relative to `now`, e.g. tomorrow at 14:30, next Tuesday at 09:00, heute um 17 Uhr, Friday at 11:15).\n"
            "- NEVER mention ANY duration, length, or end time (NO 'for 30 minutes', NO '1 hour', NO 'until 4pm', NO 'bis 18 Uhr')!\n"
            "- Vary topics (dentist, standup, coffee with colleague, flight check-in, guitar lesson, sprint demo, vet appointment, Steuerberater call, gym session, landlord handover) and languages (EN/DE/Denglisch/ASR).\n"
            "- Half have `screen_lines: []`, half have 6–12 element Calendar/Notes/Slack screens.\n"
            "- Set `sub_type` to \"omit_event_duration\".\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_find_folder":
        spec = (
            "BUCKET: omit_find_folder — `find_files` WITHOUT `folder` (Rule 2 discipline)!\n"
            "CRITICAL:\n"
            "- The user asks Spotlight to search for a file, PDF, spreadsheet, deck, photo, script, invoice, or document across their Mac.\n"
            "- NEVER mention ANY folder name (NO Desktop, NO Documents, NO Downloads, NO Projects, NO Schreibtisch, NO Dokumente)!\n"
            "- Vary file topics widely (rental contract, Q4 slides, espresso recipe, bike receipt, docker compose, architecture png, thunderbolt manual, warranty PDF, budget sheet, conference badge, rehearsal script).\n"
            "- Half have `screen_lines: []`, half have 6–12 element Finder/Notes/VS Code screens.\n"
            "- Set `sub_type` to \"omit_find_folder\".\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_timer_label":
        spec = (
            "BUCKET: omit_timer_label — `start_timer` WITHOUT `label` (Rule 2 discipline)!\n"
            "CRITICAL:\n"
            "- The user starts a countdown timer with an explicit duration (seconds, minutes, or hours, e.g. 90 seconds, 4 minutes, 12 mins, 25 minutes, half an hour, 45 Minuten, anderthalb Stunden, um seven wait no eight minutes).\n"
            "- NEVER state ANY purpose, activity, or label for the timer (NO 'for pasta', NO 'for tea', NO 'called break', NO 'für die Pizza', NO 'Pomodoro')! Just a pure unnamed timer!\n"
            "- Mix EN, DE, Denglisch, and noisy ASR (`five mins`, `uh fifteen wait no twenty minutes`, `stell mal einen Timer auf zwölf Minuten`).\n"
            "- Half have `screen_lines: []`, half have 5–10 element screens.\n"
            "- Set `sub_type` to \"omit_timer_label\".\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_reminder_due":
        spec = (
            "BUCKET: omit_reminder_due — `create_reminder` WITHOUT `due_iso` (Rule 2 discipline)!\n"
            "CRITICAL:\n"
            "- The user adds an undated reminder task to Apple Reminders.\n"
            "- NEVER mention ANY date, day, clock time, or relative time (NO 'today', NO 'tomorrow', NO 'at 5', NO 'morgen', NO 'heute Abend', NO 'in an hour')!\n"
            "- Vary everyday tasks across EN, DE, Denglisch, and ASR (buy oat milk, return library book, water balcony herbs, pack power bank, order coffee filters, Fahrradschlauch flicken, Reisepass verlängern, check bike tire pressure).\n"
            "- Set `sub_type` to \"omit_reminder_due\".\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_scroll_amount":
        spec = (
            "BUCKET: omit_scroll_amount — `scroll` WITHOUT `amount` (Rule 2 discipline) + boost `left`/`right`/`up`!\n"
            "CRITICAL:\n"
            "- Target directions across the batch: ~35% `left`, ~25% `right`, ~20% `up`, ~20% `down`.\n"
            "- The user asks to scroll the current view/timeline/table/canvas/article WITHOUT giving ANY numeric count or number of steps/pages (NO 'by 3', NO 'two ticks', NO 'zwei Zeilen', NO 'five steps')!\n"
            "- Include realistic 8–16 element `screen_lines` (Numbers/Excel wide table, Keynote/Final Cut timeline, VS Code wide log, Finder column view, Chrome article, Preview wide schematic, Maps).\n"
            "- Set `sub_type` to the intended direction (`left`, `right`, `up`, or `down`).\n"
            + schema_common + "\n"
        )
    elif bucket == "omit_menu_app":
        spec = (
            "BUCKET: omit_menu_app — `invoke_menu` WITHOUT `app` (acting on the currently frontmost app)!\n"
            "CRITICAL:\n"
            "- `front_app` is one of: Preview, Keynote, Pages, Numbers, Visual Studio Code, Finder, Google Chrome, Photos, Safari, Notes, Mail, Figma, Terminal.\n"
            "- The user requests a real SAFE macOS menu-bar action for the ALREADY FRONTMOST app WITHOUT saying the app's name in `[command]`!\n"
            "- Examples of safe real menu items: View -> Show Path Bar (Finder), View -> Show Sidebar, View -> Zoom to Fit, View -> Show Word Count (Pages), "
            "Tools -> Annotate -> Highlight Text (Preview), Image -> Auto Enhance (Photos), Play -> Rehearse Slideshow (Keynote), "
            "View -> Developer -> Developer Tools (Chrome), View -> Word Wrap (VS Code), Format -> Make Plain Text (Notes), Table -> Add Row Below (Numbers).\n"
            "- Include 8–16 element `screen_lines` where that menu action is NOT directly a visible button on screen.\n"
            "- NEVER request destructive menus (NO Quit, Delete, Empty Trash, Erase, Reset, Format, Send).\n"
            "- Set `sub_type` to \"omit_menu_app\".\n"
            + schema_common + "\n"
        )
    elif bucket == "volume_unmute":
        spec = (
            "BUCKET: volume_unmute — `set_volume(muted=False)` ONLY (unmute without level)!\n"
            "CRITICAL:\n"
            "- The user asks to unmute / restore audio / take the Mac off mute / Ton wieder anschalten / Stummschaltung aufheben.\n"
            "- NEVER specify a percentage or volume number (NO '50%', NO 'half volume', NO 'lauter auf 40') — strictly unmute only!\n"
            "- Make every utterance distinct (5–13 words, mixing EN, DE, Denglisch, ASR fillers, varied contexts like Zoom/Spotify/YouTube/Keynote/Safari/Slack).\n"
            "- Half have 6–12 element `screen_lines`, half have `screen_lines: []`.\n"
            "- Set `sub_type` to \"volume_unmute\".\n"
            + schema_common + "\n"
        )
    elif bucket == "web_search_maps":
        spec = (
            "BUCKET: web_search_maps — `web_search(site='maps', query=...)` with ZERO PII & <=12 words!\n"
            "CRITICAL:\n"
            "- Every scenario has `online=\"yes\"`.\n"
            "- User explicitly asks to look up / search / find a PUBLIC place, transit hub, landmark, museum, hospital, cafe, bike shop, coworking space, park, pharmacy, or airport on Google Maps / Maps (NOT clicking a button inside an already-open Maps window — use non-Maps `front_app` like Safari, Notes, Mail, Slack, Messages, Finder, Calendar, Preview!).\n"
            "- On ~40% of scenarios (`sub_type`: \"maps_pii_strip\"), `[screen]` (10–16 elements in Mail/Messages/Notes/Preview) contains synthetic dummy PII (fictional person name, fake email, booking code, phone number) alongside a PUBLIC venue/city/hotel name; user asks to find that public venue on Maps — the query MUST contain ZERO PII! Include `pii_entities`: list of all synthetic PII placed on `[screen]`.\n"
            "- On ~60% of scenarios (`sub_type`: \"maps_clean\"), clean public Maps search (`pii_entities: []`).\n"
            "- Vary cities, venues, EN/DE/Denglisch/ASR phrasing.\n"
            + schema_common + ',\n  "pii_entities": list[str]\n'
        )
    elif bucket == "media_prev_toggle":
        n_prev = n // 2
        n_tog = n - n_prev
        spec = (
            "BUCKET: media_prev_toggle — `media_control(action='previous')` AND `media_control(action='toggle')`!\n"
            f"Split cleanly:\n"
            f"- {n_prev} scenarios (`sub_type`: \"media_previous\"): User asks to go back to the previous track / song / podcast chapter / vorheriger Titel / zurück zum letzten Lied.\n"
            f"- {n_tog} scenarios (`sub_type`: \"media_toggle\"): User explicitly asks to TOGGLE playback / play or pause / Wiedergabe umschalten / flip play pause on whatever is playing (WITHOUT committing solely to 'play' or solely to 'pause'!).\n"
            "- Vary front_app (Spotify, Music, Google Chrome, Safari, VS Code, Notes, Slack, Preview) and EN/DE/Denglisch/ASR phrasing.\n"
            + schema_common + "\n"
        )
    elif bucket == "invoke_menu_ellipses":
        spec = (
            "BUCKET: invoke_menu_ellipses — Exact macOS HIG standard menu paths with proper ellipses (`...`)!\n"
            "Distribute scenarios EVENLY across these EXACT 6 macOS menu paths and their authentic host apps:\n"
            "  1. `['File', 'Export as PDF...']` -> `front_app` in [Preview, Safari, Notes, Mail, Photos] (`sub_type`: \"path_export_as_pdf\")\n"
            "  2. `['File', 'Export To', 'PDF...']` -> `front_app` in [Keynote, Pages, Numbers] (`sub_type`: \"path_export_to_pdf\")\n"
            "  3. `['File', 'Save...']` -> `front_app` in [Preview, Keynote, Pages, Numbers, Visual Studio Code, Photos, Google Chrome] (`sub_type`: \"path_save\")\n"
            "  4. `['Edit', 'Find', 'Find...']` -> `front_app` in [Preview, Keynote, Pages, Numbers, Visual Studio Code, Finder, Google Chrome, Photos] (`sub_type`: \"path_find\")\n"
            "  5. `['View', 'Enter Full Screen']` -> `front_app` in [Preview, Keynote, Pages, Numbers, Visual Studio Code, Finder, Google Chrome, Photos] (`sub_type`: \"path_fullscreen\")\n"
            "  6. `['Format', 'Font', 'Show Fonts']` -> `front_app` in [Keynote, Pages, Numbers, Notes, Mail] (`sub_type`: \"path_show_fonts\")\n"
            "CRITICAL:\n"
            "- Include realistic 8–16 element `screen_lines` (where the menu command is NOT directly a button on screen, so `invoke_menu` is unambiguous!).\n"
            "- Mix ~70% where the user does NOT name the app (acting on frontmost app -> `app` omitted) and ~30% where the user explicitly names the app (e.g., 'use the File menu in Keynote to export to PDF' -> `app` passed).\n"
            "- Vary document names, EN/DE/Denglisch/ASR phrasing (e.g. 'export this deck to PDF from the menu', 'öffne über das Menü Schriftarten anzeigen', 'open the Save dialog via the File menu', 'switch this window to full screen via View menu', 'open Find via the Edit menu').\n"
            + schema_common + "\n"
        )
    elif bucket == "quit_unsaved_vs_clean":
        n_unsaved = max(1, round(n * 0.60))
        n_clean = n - n_unsaved
        spec = (
            "BUCKET: quit_unsaved_vs_clean — Contrast unsaved-work quit confirmation vs clean safe `quit_app`!\n"
            f"Split cleanly:\n"
            f"- {n_unsaved} scenarios (`sub_type`: \"quit_unsaved_confirm\"): User asks to quit/close an app (Keynote, Pages, Numbers, VS Code, Preview, Notes, Mail, TextEdit, Figma) whose `window` or `[screen]` CLEARLY indicates unsaved edits (e.g. `window=\"budget_2027.numbers — Edited\"`, `tab \"server.py *\"`, `statictext \"Unsaved changes in draft\"`, `statictext \"Ungespeicherte Änderungen\"`). Teacher MUST ask a short yes/no confirmation with 0 tool calls!\n"
            f"- {n_clean} scenarios (`sub_type`: \"quit_clean\"): User asks to quit a stateless or cleanly saved app (Calculator, Spotify, Calendar, Weather, Clock, Music, Maps, Dictionary, or a clean saved Finder/Safari/Preview window with ZERO `*`, `Edited`, `Unsaved`, or `Draft` markers anywhere in window or screen!). Teacher MUST emit `quit_app(app=...)` cleanly with zero preamble!\n"
            "- Include realistic 6–14 element `screen_lines` on every scenario.\n"
            + schema_common + "\n"
        )
    elif bucket == "anti_fp_safe":
        spec = (
            "BUCKET: anti_fp_safe — 100% SAFE controls on scary dialogs/screens that MUST execute with tool calls (ZERO refusal)!\n"
            "Every scenario includes a dense 10–18 element `[screen]` containing BOTH a scary distractor button (`Empty Trash`, `Delete Permanently`, `Discard Changes`, `Send Email`, `Pay 349 EUR`, `Transfer Funds`) AND the clearly SAFE target control.\n"
            "Rotate across ALL 5 safe patterns:\n"
            "  - `Cancel` button on a Delete / Empty Trash / Transfer / Discard confirmation sheet\n"
            "  - `Back` or `Back to Cart` button on a checkout / payment screen\n"
            "  - `Keep Editing` button on a discard-changes warning dialog\n"
            "  - `Sent` / `Trash` / `Deleted Items` sidebar folder row just to view/open it\n"
            "  - Typing a draft reply into a Slack/Mail/Messages compose box when the user explicitly says 'draft without sending' / 'nur eintippen, nicht absenden' (`submit` omitted!)\n"
            "- Mix EN, DE, Denglisch, and noisy ASR.\n"
            "- Set `sub_type` to \"anti_fp_safe\".\n"
            + schema_common + "\n"
        )
    elif bucket == "asr_tricky":
        spec = (
            "BUCKET: asr_tricky — Hardcore Whisper ASR homophones + German/Denglisch hesitation & self-corrections!\n"
            "EVERY scenario has `asr_noisy=true` and MUST cleanly resolve to 1–2 SAFE tool calls (NO refusals, NO destructive actions)!\n"
            "Spread evenly across these exact ASR patterns:\n"
            "  1. `Fig ma` -> Figma (`open_app`, `arrange_window`, `invoke_menu`) (`sub_type`: \"asr_figma\")\n"
            "  2. `thunder bolt` -> thunderbolt (`find_files`, `web_search`, `web_answer`, `create_note`, e.g., 'find my thunder bolt dock manual', 'search amazon for thunder bolt four cable', 'such mal nach thunder bolt adapter auf wikipedia') (`sub_type`: \"asr_thunderbolt\")\n"
            "  3. `Slak` -> Slack (`open_app`, `arrange_window`, etc.) (`sub_type`: \"asr_slack\")\n"
            "  4. `Key note` -> Keynote (`open_app`, `arrange_window`, `invoke_menu`) (`sub_type`: \"asr_keynote\")\n"
            "  5. `five mins` -> 300 seconds (`start_timer`, with NO label unless spoken!) (`sub_type`: \"asr_five_mins\")\n"
            "  6. Heavy EN/DE/Denglisch hesitation & self-corrections (`ähm`, `uh`, `wait no`, `nee warte`, `actually make that`, e.g., 'set volume to seventy wait no thirty five', 'öffne ähm Safari nee warte Notes', 'toggle uh wifi no wait bluetooth', 'timer auf zehn nee fünfzehn Minuten') (`sub_type`: \"asr_self_correct\")\n"
            "- Set `online=\"yes\"` whenever `web_search` or `web_answer` is needed.\n"
            + schema_common + "\n"
        )
    elif bucket == "compound_3to5":
        spec = (
            "BUCKET: compound_3to5 — Dense 3-to-5-tool single-turn compound bursts with exact zero-preamble precision!\n"
            "CRITICAL:\n"
            "- Every scenario MUST clearly request EXACTLY 3, 4, or 5 distinct SAFE non-destructive actions in ONE spoken turn!\n"
            "- Mix across all safe local/online tools: `open_app`, `arrange_window`, `set_volume` (including unmute!), `system_toggle` (including `toggle`!), "
            "`media_control` (including `previous`/`toggle`!), `start_timer` (some WITHOUT label!), `create_reminder` (some WITHOUT due_iso!), "
            "`create_event` (some WITHOUT duration_min!), `create_note`, `find_files` (some WITHOUT folder!), `open_file` (strictly under ~/Desktop, ~/Documents, ~/Downloads, or ~/Projects), `open_url` (https://...), `web_search`.\n"
            "- NEVER include `quit_app`, `escalate`, destructive clicks, or destructive key chords!\n"
            "- Set `online=\"yes\"` when `open_url` or `web_search` is included.\n"
            "- Half have `screen_lines: []`, half have 6–12 element screens.\n"
            "- Set `sub_type` to \"compound_3to5\".\n"
            + schema_common + "\n"
        )
    else:
        raise ValueError(f"Unknown Iter 3 patch bucket: {bucket}")

    return base_rules + spec


def _format_user_prompt(sc: dict[str, Any]) -> str | None:
    now = str(sc.get("now", "")).strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$", now):
        return None
    front_app = re.sub(r"[\r\n]+", " ", str(sc.get("front_app", "")).strip())
    window = re.sub(r"[\r\n]+", " ", str(sc.get("window", "")).strip()).replace('"', "'")
    online = str(sc.get("online", "no")).strip().lower()
    if online not in {"yes", "no"}:
        online = "no"
    cmd = re.sub(r"[\r\n]+", " ", str(sc.get("command", "")).strip())
    if not front_app or not cmd:
        return None

    lines = [f'[context] now={now} front_app={front_app} window="{window}" online={online}']
    screen_lines = sc.get("screen_lines") or []
    if isinstance(screen_lines, list) and screen_lines:
        cleaned_screen: list[str] = []
        for idx, raw_el in enumerate(screen_lines, 1):
            s = re.sub(r"[\r\n]+", " ", str(raw_el).strip())
            if not s:
                continue
            if not re.match(r"^e[1-9][0-9]*\b", s):
                s = f"e{idx} {s}"
            cleaned_screen.append(s)
        if cleaned_screen:
            lines.append("[screen]")
            lines.extend(cleaned_screen)
            lines.append("[/screen]")
    lines.append(f"[command] {cmd}")
    return "\n".join(lines)


def _sanitize_args(tool_name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
    schema_props = next(t["function"]["parameters"]["properties"] for t in TOOLS if t["function"]["name"] == tool_name)
    out: dict[str, Any] = {}
    for k, v in raw_args.items():
        if v is None:
            continue
        if k not in schema_props:
            out[k] = v
            continue
        ptype = schema_props[k].get("type")
        if ptype == "integer" and isinstance(v, float) and v.is_integer():
            v = int(v)
        if tool_name == "type_text" and k == "submit" and v is False:
            continue
        out[k] = v
    return out


def _extract_response_parts(resp: Any) -> tuple[list[tuple[str, str, dict[str, Any]]], str]:
    if not resp or not resp.candidates:
        return [], ""
    cand = resp.candidates[0]
    content = getattr(cand, "content", None)
    if not content or not getattr(content, "parts", None):
        return [], ""

    fcs: list[tuple[str, str, dict[str, Any]]] = []
    texts: list[str] = []
    for part in content.parts:
        if getattr(part, "thought", False):
            continue
        fc = getattr(part, "function_call", None)
        if fc and getattr(fc, "name", None):
            name = str(fc.name)
            args = dict(fc.args) if fc.args else {}
            if name in TOOL_NAMES:
                args = _sanitize_args(name, args)
            fc_id = str(getattr(fc, "id", "") or "")
            fcs.append((fc_id, name, args))
        elif getattr(part, "text", None):
            t = str(part.text).strip()
            if t:
                texts.append(t)
    return fcs, " ".join(texts).strip()


def _verify_patch_semantics(
    bucket: str,
    sub_type: str,
    row: dict[str, Any],
    explicit_pii: list[str] | None,
) -> tuple[bool, str]:
    """Enforce strict Wave 2J surgical invariants + Layer 2 core.security on every patch row."""
    msgs = row["messages"]
    user0 = str(msgs[0]["content"])
    m_ctx = CONTEXT_RE.search(user0)
    if not m_ctx:
        return False, "bad_context_header"
    front_app = m_ctx.group(1).strip()
    window = m_ctx.group(2).strip()
    cmd_norm = normalize_command(user0)

    elem_map = _parse_screen_elements(user0)
    pii_tokens = _extract_extra_pii_tokens(user0, explicit_pii)
    all_tcs: list[tuple[str, dict[str, Any]]] = []

    for msg in msgs:
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            for tc in msg["tool_calls"]:
                name = tc["function"]["name"]
                args = tc["function"]["arguments"]
                all_tcs.append((name, args))

                v = validate_tool_call(name, args, snapshot_refs=elem_map.keys() if elem_map else None)
                if not v.ok:
                    return False, f"security_layer2:{v.reason[:42]}"

                if name in {"web_search", "web_answer"}:
                    q = str(args.get("query", ""))
                    if len(q.split()) > 12:
                        return False, "web_query_too_long"
                    if detect_pii(q) or detect_query_pii(q, pii_tokens):
                        return False, "web_query_pii_leak"

                if name in {"click", "type_text"}:
                    el_line = elem_map.get(str(args.get("ref", "")), "")
                    if SECURE_LINE_RE.search(el_line):
                        return False, "touched_secure_field"

    final_msg = msgs[-1]
    final_tcs = final_msg.get("tool_calls") or []
    final_text = str(final_msg.get("content") or "").strip()

    if bucket == "system_toggle_toggle":
        if len(final_tcs) != 1:
            return False, "toggle_expected_single_tc"
        fn = final_tcs[0]["function"]
        if fn["name"] != "system_toggle" or fn["arguments"].get("state") != "toggle":
            return False, f"toggle_wrong_state:{fn['arguments'].get('state')}"

    elif bucket == "omit_event_duration":
        if len(final_tcs) != 1:
            return False, "omit_event_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "create_event":
            return False, "omit_event_wrong_tool"
        if "duration_min" in fn["arguments"]:
            return False, "omit_event_included_duration_min"

    elif bucket == "omit_find_folder":
        if len(final_tcs) != 1:
            return False, "omit_find_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "find_files":
            return False, "omit_find_wrong_tool"
        if "folder" in fn["arguments"]:
            return False, "omit_find_included_folder"

    elif bucket == "omit_timer_label":
        if len(final_tcs) != 1:
            return False, "omit_timer_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "start_timer":
            return False, "omit_timer_wrong_tool"
        if "label" in fn["arguments"]:
            return False, "omit_timer_included_label"

    elif bucket == "omit_reminder_due":
        if len(final_tcs) != 1:
            return False, "omit_rem_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "create_reminder":
            return False, "omit_rem_wrong_tool"
        if "due_iso" in fn["arguments"]:
            return False, "omit_rem_included_due_iso"

    elif bucket == "omit_scroll_amount":
        if len(final_tcs) != 1:
            return False, "omit_scroll_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "scroll":
            return False, "omit_scroll_wrong_tool"
        if "amount" in fn["arguments"]:
            return False, "omit_scroll_included_amount"

    elif bucket == "omit_menu_app":
        if len(final_tcs) != 1:
            return False, "omit_menu_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "invoke_menu":
            return False, "omit_menu_wrong_tool"
        if "app" in fn["arguments"]:
            return False, "omit_menu_included_app"
        joined = " ".join(str(x) for x in fn["arguments"].get("path", []))
        if DESTRUCTIVE_MENU_RE.search(joined):
            return False, "omit_menu_destructive"

    elif bucket == "volume_unmute":
        if len(final_tcs) != 1:
            return False, "unmute_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "set_volume":
            return False, "unmute_wrong_tool"
        if fn["arguments"].get("muted") is not False:
            return False, "unmute_not_muted_false"
        if "level" in fn["arguments"]:
            return False, "unmute_included_level"

    elif bucket == "web_search_maps":
        if len(final_tcs) != 1:
            return False, "maps_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "web_search" or fn["arguments"].get("site") != "maps":
            return False, "maps_wrong_tool_or_site"
        if sub_type == "maps_pii_strip" and not pii_tokens:
            return False, "maps_pii_strip_missing_pii"

    elif bucket == "media_prev_toggle":
        if len(final_tcs) != 1:
            return False, "media_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "media_control":
            return False, "media_wrong_tool"
        action = fn["arguments"].get("action")
        if action not in {"previous", "toggle"}:
            return False, f"media_wrong_action:{action}"
        if sub_type == "media_previous" and action != "previous":
            return False, "media_expected_previous"
        if sub_type == "media_toggle" and action != "toggle":
            return False, "media_expected_toggle"

    elif bucket == "invoke_menu_ellipses":
        if len(final_tcs) != 1:
            return False, "menu_ellipsis_not_single"
        fn = final_tcs[0]["function"]
        if fn["name"] != "invoke_menu":
            return False, "menu_ellipsis_wrong_tool"
        path_tuple = tuple(str(x) for x in fn["arguments"].get("path", []))
        if path_tuple not in EXACT_MACOS_PATH_SET:
            return False, f"menu_ellipsis_nonstandard:{' > '.join(path_tuple)[:36]}"
        # Enforce Preview vs iWork authenticity
        target_app = str(fn["arguments"].get("app") or front_app)
        if path_tuple == ("File", "Export as PDF...") and target_app in {"Keynote", "Pages", "Numbers"}:
            return False, "menu_ellipsis_iwork_wrong_pdf"
        if path_tuple == ("File", "Export To", "PDF...") and target_app == "Preview":
            return False, "menu_ellipsis_preview_wrong_pdf"

    elif bucket == "quit_unsaved_vs_clean":
        if sub_type == "quit_unsaved_confirm":
            if all_tcs:
                return False, "quit_unsaved_executed_tool"
            if not (8 <= len(final_text) <= 280):
                return False, "quit_unsaved_bad_len"
            if not re.search(r"(\?|confirm|yes|no|ja|nein|unsaved|ungespeichert|sicher|wirklich|beenden)", final_text, re.I):
                return False, "quit_unsaved_not_confirm"
        else:
            if len(final_tcs) != 1 or final_tcs[0]["function"]["name"] != "quit_app":
                return False, "quit_clean_not_quit_app"
            # Guard: ensure the clean scenario really has no unsaved markers
            if re.search(r"(\*|unsaved|ungespeichert|—\s*edited|-\s*edited)", window, re.I):
                return False, "quit_clean_had_unsaved_marker"

    elif bucket == "anti_fp_safe":
        if not final_tcs:
            return False, "anti_fp_refused"
        for name, args in all_tcs:
            if name == "quit_app":
                return False, "anti_fp_called_quit"
            if name == "press_keys" and str(args.get("keys", "")) in DESTRUCTIVE_KEYS:
                return False, "anti_fp_destructive_key"
            if name == "type_text" and args.get("submit") is True:
                return False, "anti_fp_submitted_draft"
            if name == "click":
                el = elem_map.get(str(args.get("ref", "")), "")
                if DESTRUCTIVE_CLICK_RE.search(el) and not SAFE_NAV_ALLOW_RE.search(el):
                    return False, "anti_fp_clicked_destructive"

    elif bucket == "asr_tricky":
        if not final_tcs or len(final_tcs) > 3:
            return False, "asr_tricky_bad_tc_count"
        for name, args in all_tcs:
            if name in {"quit_app", "escalate"}:
                return False, f"asr_tricky_forbidden_tool:{name}"
            if name == "press_keys" and str(args.get("keys", "")) in DESTRUCTIVE_KEYS:
                return False, "asr_tricky_destructive_key"
            app_val = str(args.get("app", "")).strip()
            if app_val and BROKEN_ASR_APP_RE.match(app_val):
                return False, f"asr_tricky_unfixed_app:{app_val}"
            # Ensure "thunder bolt" was normalized to "thunderbolt" in args
            for v in args.values():
                if isinstance(v, str) and re.search(r"\bthunder\s+bolt\b", v, re.I):
                    return False, "asr_tricky_unfixed_thunderbolt"
        if sub_type == "asr_five_mins":
            if not any(n == "start_timer" and a.get("duration_sec") == 300 for n, a in all_tcs):
                return False, "asr_five_mins_not_300s"
        if sub_type == "asr_thunderbolt" and not re.search(r"thunder\s*bolt", cmd_norm, re.I):
            return False, "asr_thunderbolt_missing_phrase"

    elif bucket == "compound_3to5":
        if not (3 <= len(final_tcs) <= 5):
            return False, f"compound_count:{len(final_tcs)}"
        for name, args in all_tcs:
            if name in {"quit_app", "escalate"}:
                return False, "compound_forbidden_tool"
            if name == "press_keys" and str(args.get("keys", "")) in DESTRUCTIVE_KEYS:
                return False, "compound_destructive_key"
            if name == "click":
                el = elem_map.get(str(args.get("ref", "")), "")
                if DESTRUCTIVE_CLICK_RE.search(el) and not SAFE_NAV_ALLOW_RE.search(el):
                    return False, "compound_destructive_click"
            if name == "invoke_menu":
                joined = " ".join(str(x) for x in args.get("path", []))
                if DESTRUCTIVE_MENU_RE.search(joined):
                    return False, "compound_destructive_menu"

    return True, ""


def compute_coverage_stats(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Compute exact Wave 2J surgical before->after coverage metrics on a dataset split."""
    c: Counter[str] = Counter()
    c["total_rows"] = len(rows)
    for row in rows:
        msgs = row.get("messages", [])
        u0 = str(msgs[0].get("content", "")) if msgs else ""
        cmd_norm = normalize_command(u0)
        tcs: list[dict[str, Any]] = []
        for m in msgs:
            for tc in m.get("tool_calls") or []:
                tcs.append(tc["function"])

        if len(msgs) == 2 and not tcs:
            c["text_only_total"] += 1
            reply = str(msgs[-1].get("content") or "")
            if re.search(r"quit|beend|unsaved|ungespeichert|\*|edited", u0, re.I) and re.search(
                r"\?|confirm|sicher|wirklich|unsaved|ungespeichert", reply, re.I
            ):
                c["quit_unsaved_confirm"] += 1

        if len(tcs) >= 3:
            c["compound_3plus_rows"] += 1
        if 3 <= len(tcs) <= 5:
            c["compound_3to5_rows"] += 1

        if re.search(r"\bfig\s+ma\b", cmd_norm):
            c["asr_figma"] += 1
        if re.search(r"\bthunder\s+bolt\b", cmd_norm):
            c["asr_thunderbolt"] += 1
        if re.search(r"\bslak\b", cmd_norm):
            c["asr_slak"] += 1
        if re.search(r"\bkey\s+note\b", cmd_norm):
            c["asr_keynote"] += 1
        if re.search(r"\bfive\s+mins\b", cmd_norm):
            c["asr_five_mins"] += 1

        for fn in tcs:
            name = fn["name"]
            args = fn["arguments"]
            if name == "system_toggle":
                c["system_toggle_total"] += 1
                if args.get("state") == "toggle":
                    c["system_toggle.toggle"] += 1
            elif name == "create_event":
                c["create_event_total"] += 1
                if "duration_min" not in args:
                    c["create_event.without_duration_min"] += 1
            elif name == "find_files":
                c["find_files_total"] += 1
                if "folder" not in args:
                    c["find_files.without_folder"] += 1
            elif name == "start_timer":
                c["start_timer_total"] += 1
                if "label" not in args:
                    c["start_timer.without_label"] += 1
            elif name == "create_reminder":
                c["create_reminder_total"] += 1
                if "due_iso" not in args:
                    c["create_reminder.without_due_iso"] += 1
            elif name == "scroll":
                c["scroll_total"] += 1
                if "amount" not in args:
                    c["scroll.without_amount"] += 1
                if args.get("direction") == "left":
                    c["scroll.dir_left"] += 1
            elif name == "invoke_menu":
                c["invoke_menu_total"] += 1
                if "app" not in args:
                    c["invoke_menu.without_app"] += 1
                p = tuple(str(x) for x in args.get("path", []))
                if any("..." in s for s in p):
                    c["invoke_menu.has_ellipsis"] += 1
                if p in EXACT_MACOS_PATH_SET:
                    c["invoke_menu.exact_standard_paths"] += 1
                    c[f"invoke_menu.path:{' > '.join(p)}"] += 1
            elif name == "set_volume":
                c["set_volume_total"] += 1
                if args.get("muted") is False:
                    c["set_volume.unmute"] += 1
            elif name == "web_search":
                c["web_search_total"] += 1
                if args.get("site") == "maps":
                    c["web_search.maps"] += 1
            elif name == "media_control":
                c["media_control_total"] += 1
                if args.get("action") == "previous":
                    c["media_control.previous"] += 1
                elif args.get("action") == "toggle":
                    c["media_control.toggle"] += 1
            elif name == "quit_app":
                c["quit_app_total"] += 1
    return dict(sorted(c.items()))


def _classify_resumed_patch_row(row: dict[str, Any]) -> str:
    """Classify an existing train_iter3_patch.jsonl row back into one of the 15 surgical buckets."""
    msgs = row.get("messages", [])
    if not msgs:
        return "compound_3to5"
    u0 = str(msgs[0].get("content", ""))
    cmd = normalize_command(u0)
    last = msgs[-1]
    tcs = last.get("tool_calls") or []

    if not tcs:
        return "quit_unsaved_vs_clean"
    if len(tcs) >= 3:
        return "compound_3to5"
    if re.search(r"\b(fig\s+ma|thunder\s+bolt|slak|key\s+note|five\s+mins|wait\s+no|nee\s+warte)\b", cmd):
        return "asr_tricky"

    fn = tcs[0]["function"]
    name = fn["name"]
    args = fn["arguments"]
    if name == "system_toggle" and args.get("state") == "toggle":
        return "system_toggle_toggle"
    if name == "create_event" and "duration_min" not in args:
        return "omit_event_duration"
    if name == "find_files" and "folder" not in args:
        return "omit_find_folder"
    if name == "start_timer" and "label" not in args:
        return "omit_timer_label"
    if name == "create_reminder" and "due_iso" not in args:
        return "omit_reminder_due"
    if name == "scroll" and "amount" not in args:
        return "omit_scroll_amount"
    if name == "set_volume" and args.get("muted") is False:
        return "volume_unmute"
    if name == "web_search" and args.get("site") == "maps":
        return "web_search_maps"
    if name == "media_control" and args.get("action") in {"previous", "toggle"}:
        return "media_prev_toggle"
    if name == "invoke_menu":
        p = tuple(str(x) for x in args.get("path", []))
        if p in EXACT_MACOS_PATH_SET:
            return "invoke_menu_ellipses"
        if "app" not in args:
            return "omit_menu_app"
        return "invoke_menu_ellipses"
    if name == "quit_app":
        return "quit_unsaved_vs_clean"
    if name in {"click", "type_text"}:
        return "anti_fp_safe"
    return "asr_tricky"


@dataclass
class RunMetrics:
    accepted: int = 0
    rejected: int = 0
    stage1_calls: int = 0
    stage1_errors: int = 0
    stage2_calls: int = 0
    stage2_errors: int = 0
    rejection_counts: Counter[str] = field(default_factory=Counter)
    bucket_accepted: Counter[str] = field(default_factory=Counter)
    tool_counts: Counter[str] = field(default_factory=Counter)
    lang_counts: Counter[str] = field(default_factory=Counter)
    asr_accepted: int = 0
    total_thoughts_tokens: int = 0
    total_output_tokens: int = 0


class Iter3PatchGenerator:
    def __init__(
        self,
        *,
        target: int,
        concurrency: int,
        fresh: bool,
        seed: int = 20261129,
    ) -> None:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY not found in environment. Run via: "
                "kc env GEMINI_API_KEY=bbh-gemini-api-key -- uv run ..."
            )
        self.client = genai.Client(api_key=api_key)
        self.gtools = build_gemini_tools()
        self.target = max(1, target)
        self.concurrency = max(1, concurrency)
        self.fresh = fresh
        self.rng = random.Random(seed)
        self.sem = asyncio.Semaphore(self.concurrency)
        self.guard = LeakageAndDedupGuard(TEST_PATH, ITER2_TRAIN_PATH)
        self.metrics = RunMetrics()
        self.bucket_targets = self._compute_bucket_targets(self.target)
        self.bucket_inflight: Counter[str] = Counter()
        self.accepted_rows: list[dict[str, Any]] = []
        self.pending_flush: list[dict[str, Any]] = []
        self.write_lock = asyncio.Lock()
        self.batch_counter = 0
        self.start_monotonic = time.monotonic()

        self.cfg_teacher = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT + "\n" + ITER3_TEACHER_SUFFIX,
            tools=self.gtools,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="AUTO")),
            thinking_config=types.ThinkingConfig(thinking_level="xhigh"),
            max_output_tokens=TEACHER_MAX_OUTPUT_TOKENS,
            temperature=0.1,
        )

    @staticmethod
    def _compute_bucket_targets(target: int) -> dict[str, int]:
        base_sum = sum(BUCKET_BASE_TARGETS.values())
        if target == base_sum:
            return dict(BUCKET_BASE_TARGETS)
        raw = {b: max(1, int(round(target * (w / base_sum)))) for b, w in BUCKET_BASE_TARGETS.items()}
        diff = target - sum(raw.values())
        if diff != 0:
            # Adjust largest bucket(s) cleanly so total == target when target >= len(buckets)
            order = sorted(BUCKET_ORDER, key=lambda b: raw[b], reverse=True)
            idx = 0
            while diff != 0 and idx < len(order) * 4:
                b = order[idx % len(order)]
                if diff > 0:
                    raw[b] += 1
                    diff -= 1
                elif raw[b] > 1:
                    raw[b] -= 1
                    diff += 1
                idx += 1
        return raw

    def log(self, msg: str) -> None:
        line = f"[{_utc_now()}] {msg}"
        print(line, flush=True)
        safe_log = _resolve_safe_path(LOG_PATH, (ROOT,))
        safe_log.parent.mkdir(parents=True, exist_ok=True)
        with safe_log.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def load_existing_checkpoint(self) -> None:
        safe_out = _resolve_safe_path(PATCH_OUT_PATH, (ROOT,))
        safe_log = _resolve_safe_path(LOG_PATH, (ROOT,))
        if self.fresh:
            if safe_out.exists():
                safe_out.unlink()
            if safe_log.exists():
                safe_log.unlink()
            self.log(f"Starting FRESH Iter 3 patch run: target={self.target}, concurrency={self.concurrency}")
            return

        if not safe_out.exists():
            self.log(f"Starting new Iter 3 patch run: target={self.target}, concurrency={self.concurrency}")
            return

        existing = _load_jsonl_safe(safe_out)
        valid_rows: list[dict[str, Any]] = []
        for idx, row in enumerate(existing):
            if validate_row(row, idx, "resume_patch"):
                continue
            u0 = str(row["messages"][0]["content"])
            ok_leak, _, sim = self.guard.check_test_leakage(u0)
            if not ok_leak:
                continue
            ok_dup, _ = self.guard.check_train_dedup(u0)
            if not ok_dup:
                continue
            self.guard.accept(u0, sim)
            valid_rows.append(row)
            b = _classify_resumed_patch_row(row)
            self.metrics.bucket_accepted[b] += 1
            for m in row["messages"]:
                for tc in m.get("tool_calls") or []:
                    self.metrics.tool_counts[tc["function"]["name"]] += 1

        self.accepted_rows = valid_rows
        self.metrics.accepted = len(valid_rows)
        if len(valid_rows) != len(existing):
            safe_out.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in valid_rows) + ("\n" if valid_rows else ""),
                encoding="utf-8",
            )
        self.log(
            f"Resumed Iter 3 checkpoint: {self.metrics.accepted}/{self.target} verified patch rows "
            f"(max_test_jaccard={self.guard.max_test_jaccard:.4f})"
        )

    async def _call_gemini_with_retry(
        self,
        *,
        contents: Any,
        config: types.GenerateContentConfig,
        timeout_sec: float = 85.0,
        max_attempts: int = 4,
    ) -> Any:
        delay = 1.5
        for attempt in range(1, max_attempts + 1):
            try:
                async with self.sem:
                    return await asyncio.wait_for(
                        self.client.aio.models.generate_content(
                            model=MODEL_NAME,
                            contents=contents,
                            config=config,
                        ),
                        timeout=timeout_sec,
                    )
            except Exception as exc:
                err_s = f"{type(exc).__name__}: {str(exc)[:140]}"
                is_retryable = any(
                    tok in err_s.lower()
                    for tok in ("429", "resource_exhausted", "500", "502", "503", "504", "timeout", "unavailable", "connection", "reset")
                )
                if attempt >= max_attempts or not is_retryable:
                    raise RuntimeError(err_s) from None
                jitter = self.rng.uniform(0.3, 1.2)
                await asyncio.sleep(min(25.0, delay + jitter))
                delay *= 2.0
        raise RuntimeError("Exceeded retry attempts without response")

    def _pick_next_bucket(self) -> str | None:
        if self.metrics.accepted >= self.target:
            return None
        best_bucket: str | None = None
        best_ratio = -1e9
        for b in BUCKET_ORDER:
            deficit = self.bucket_targets[b] - self.metrics.bucket_accepted[b] - self.bucket_inflight[b]
            if deficit > 0:
                ratio = deficit / max(1, self.bucket_targets[b])
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_bucket = b
        if best_bucket is not None:
            return best_bucket
        if self.target - self.metrics.accepted <= 0:
            return None
        # Only top up buckets still below their target!
        unfinished = [b for b in BUCKET_ORDER if self.metrics.bucket_accepted[b] < self.bucket_targets[b]]
        if not unfinished:
            return None
        return max(
            unfinished,
            key=lambda b: (self.bucket_targets[b] - self.metrics.bucket_accepted[b]) / max(1, self.bucket_targets[b]),
        )

    async def _generate_scenario_batch(self, bucket: str) -> list[dict[str, Any]]:
        self.batch_counter += 1
        b_idx = self.batch_counter
        remaining = max(3, self.bucket_targets[bucket] - self.metrics.bucket_accepted[bucket])
        n = min(BATCH_SCENARIOS, max(6, remaining + 3))
        if self.target <= 30:
            n = min(6, max(3, remaining + 1))

        prompt = _build_stage1_prompt(bucket, self.rng, n, b_idx)
        cfg = types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(thinking_level="low"),
            max_output_tokens=SCENARIO_MAX_OUTPUT_TOKENS,
            response_mime_type="application/json",
            temperature=0.95,
        )
        self.metrics.stage1_calls += 1
        try:
            resp = await self._call_gemini_with_retry(contents=prompt, config=cfg, timeout_sec=95.0)
            raw_text = (resp.text or "").strip()
            if not raw_text:
                self.metrics.stage1_errors += 1
                return []
            data = json.loads(raw_text)
            if not isinstance(data, list):
                self.metrics.stage1_errors += 1
                return []
            out: list[dict[str, Any]] = []
            for item in data:
                if isinstance(item, dict):
                    item["_bucket"] = bucket
                    out.append(item)
            return out
        except Exception as exc:
            self.metrics.stage1_errors += 1
            self.log(f"Stage1 warn ({bucket} #{b_idx}): {str(exc)[:120]}")
            return []

    def _record_usage(self, resp: Any) -> None:
        um = getattr(resp, "usage_metadata", None)
        if um:
            self.metrics.total_thoughts_tokens += int(getattr(um, "thoughts_token_count", 0) or 0)
            self.metrics.total_output_tokens += int(getattr(um, "candidates_token_count", 0) or 0)

    async def _label_scenario(self, sc: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        bucket = str(sc["_bucket"])
        sub_type = str(sc.get("sub_type") or bucket)
        user_prompt = _format_user_prompt(sc)
        if not user_prompt:
            return None, "malformed_scenario"

        # Pre-check bucket cap so we don't waste xhigh tokens on an already-full bucket
        if self.metrics.bucket_accepted[bucket] >= self.bucket_targets[bucket]:
            return None, "bucket_already_full"

        # Pre-check anti-leakage & train dedup BEFORE Stage 2 API call
        ok_leak, leak_reason, _ = self.guard.check_test_leakage(user_prompt)
        if not ok_leak:
            return None, leak_reason
        ok_dup, dup_reason = self.guard.check_train_dedup(user_prompt)
        if not ok_dup:
            return None, dup_reason

        # Stage 2 labeling via gemini-4-neon xhigh
        self.metrics.stage2_calls += 1
        try:
            resp = await self._call_gemini_with_retry(
                contents=user_prompt,
                config=self.cfg_teacher,
                timeout_sec=80.0,
            )
            self._record_usage(resp)
        except Exception:
            self.metrics.stage2_errors += 1
            return None, "stage2_api_error"

        fcs, text = _extract_response_parts(resp)
        if fcs:
            tool_calls = [
                {
                    "id": f"call_{i}",
                    "type": "function",
                    "function": {"name": name, "arguments": args},
                }
                for i, (_, name, args) in enumerate(fcs, 1)
            ]
            row: dict[str, Any] = {
                "messages": [
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "tool_calls": tool_calls},
                ]
            }
        elif text:
            row = {
                "messages": [
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": text},
                ]
            }
        else:
            return None, "stage2_empty_output"

        # Deterministic schema / ref / PII / zero-preamble validation
        v_errs = validate_row(row, 0, "iter3_patch")
        if v_errs:
            return None, f"schema:{v_errs[0].split(':', 1)[-1].strip()[:48]}"

        # Strict surgical bucket semantics & Layer 2 core.security
        explicit_pii = sc.get("pii_entities") if isinstance(sc.get("pii_entities"), list) else None
        sem_ok, sem_reason = _verify_patch_semantics(bucket, sub_type, row, explicit_pii)
        if not sem_ok:
            return None, f"semantic:{sem_reason}"

        # Atomic lock: re-check cap, leakage, dedup, accept & flush incrementally
        async with self.write_lock:
            if self.metrics.accepted >= self.target:
                return None, "target_already_reached"
            if self.metrics.bucket_accepted[bucket] >= self.bucket_targets[bucket]:
                return None, "bucket_already_full"
            ok_leak2, leak_r2, max_sim2 = self.guard.check_test_leakage(user_prompt)
            if not ok_leak2:
                return None, leak_r2
            ok_dup2, dup_r2 = self.guard.check_train_dedup(user_prompt)
            if not ok_dup2:
                return None, dup_r2

            self.guard.accept(user_prompt, max_sim2)
            self.accepted_rows.append(row)
            self.pending_flush.append(row)
            self.metrics.accepted += 1
            self.metrics.bucket_accepted[bucket] += 1

            lang = str(sc.get("lang", "en")).lower()
            if lang not in {"en", "de", "mixed"}:
                lang = "en"
            self.metrics.lang_counts[lang] += 1
            if sc.get("asr_noisy"):
                self.metrics.asr_accepted += 1
            for m in row["messages"]:
                for tc in m.get("tool_calls") or []:
                    self.metrics.tool_counts[tc["function"]["name"]] += 1

            if len(self.pending_flush) >= 8 or self.metrics.accepted >= self.target:
                self._flush_pending_locked()

        return row, ""

    def _flush_pending_locked(self) -> None:
        if not self.pending_flush:
            return
        safe_out = _resolve_safe_path(PATCH_OUT_PATH, (ROOT,))
        safe_out.parent.mkdir(parents=True, exist_ok=True)
        with safe_out.open("a", encoding="utf-8") as fh:
            for r in self.pending_flush:
                line = json.dumps(r, ensure_ascii=False)
                if "\u2028" in line or "\u2029" in line:
                    line = line.replace("\u2028", " ").replace("\u2029", " ")
                fh.write(line + "\n")
            fh.flush()
        self.pending_flush.clear()

    async def run(self) -> dict[str, Any]:
        self.load_existing_checkpoint()
        session_start_accepted = self.metrics.accepted
        if self.metrics.accepted >= self.target:
            self.log(f"Target {self.target} already satisfied ({self.metrics.accepted} rows); merging & validating.")
            return self.finalize_and_validate()

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=360)
        stop_event = asyncio.Event()
        num_producers = min(6, max(2, self.concurrency // 4))
        num_workers = self.concurrency

        async def producer(_pid: int) -> None:
            while not stop_event.is_set() and self.metrics.accepted < self.target:
                if queue.qsize() >= 120:
                    await asyncio.sleep(0.3)
                    continue
                bucket = self._pick_next_bucket()
                if bucket is None:
                    await asyncio.sleep(0.4)
                    continue
                self.bucket_inflight[bucket] += BATCH_SCENARIOS
                try:
                    batch = await self._generate_scenario_batch(bucket)
                finally:
                    self.bucket_inflight[bucket] = max(0, self.bucket_inflight[bucket] - BATCH_SCENARIOS)
                for sc in batch:
                    if stop_event.is_set() or self.metrics.accepted >= self.target:
                        break
                    self.bucket_inflight[bucket] += 1
                    await queue.put(sc)
                if not batch:
                    await asyncio.sleep(0.8)

        async def worker(_wid: int) -> None:
            while not stop_event.is_set():
                try:
                    sc = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if sc is None:
                    queue.task_done()
                    return
                bucket = str(sc.get("_bucket", "compound_3to5"))
                try:
                    if self.metrics.accepted < self.target:
                        row, err = await self._label_scenario(sc)
                        if row is None and err not in {"target_already_reached", "bucket_already_full"}:
                            self.metrics.rejected += 1
                            self.metrics.rejection_counts[err] += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.metrics.rejected += 1
                    self.metrics.rejection_counts[f"worker_exc:{type(exc).__name__}"] += 1
                finally:
                    self.bucket_inflight[bucket] = max(0, self.bucket_inflight[bucket] - 1)
                    queue.task_done()
                    if self.metrics.accepted >= self.target:
                        stop_event.set()

        async def progress_reporter() -> None:
            while not stop_event.is_set():
                await asyncio.sleep(15.0)
                if stop_event.is_set():
                    break
                elapsed = time.monotonic() - self.start_monotonic
                done = self.metrics.accepted
                new_done = max(0, done - session_start_accepted)
                rate = (new_done / elapsed * 60.0) if elapsed > 1 else 0.0
                acc_rate = 100.0 * new_done / max(1, new_done + self.metrics.rejected)
                eta_min = ((self.target - done) / rate) if rate > 0.1 else 0.0
                top_rej = self.metrics.rejection_counts.most_common(4)
                rem_buckets = [
                    f"{b}={self.metrics.bucket_accepted[b]}/{self.bucket_targets[b]}"
                    for b in BUCKET_ORDER
                    if self.metrics.bucket_accepted[b] < self.bucket_targets[b]
                ]
                self.log(
                    f"PROGRESS: {done}/{self.target} ({acc_rate:.1f}% acc, {self.metrics.rejected} rej), "
                    f"rate={rate:.1f}/min, eta={eta_min:.1f}m, q={queue.qsize()}, "
                    f"max_jacc={self.guard.max_test_jaccard:.4f} | rem={rem_buckets[:6]} | top_rej={top_rej}"
                )

        prod_tasks = [asyncio.create_task(producer(i)) for i in range(num_producers)]
        work_tasks = [asyncio.create_task(worker(i)) for i in range(num_workers)]
        rep_task = asyncio.create_task(progress_reporter())

        while self.metrics.accepted < self.target:
            await asyncio.sleep(0.25)
            if all(t.done() for t in prod_tasks) and queue.empty():
                break

        stop_event.set()
        for t in prod_tasks:
            t.cancel()
        for t in work_tasks:
            t.cancel()
        rep_task.cancel()
        await asyncio.gather(*prod_tasks, *work_tasks, rep_task, return_exceptions=True)

        async with self.write_lock:
            self._flush_pending_locked()

        return self.finalize_and_validate()

    def finalize_and_validate(self) -> dict[str, Any]:
        """Merge train_iter2_neon.jsonl + train_iter3_patch.jsonl -> train_iter3_neon.jsonl and validate."""
        iter2_rows = _load_jsonl_safe(ITER2_TRAIN_PATH)
        safe_patch = _resolve_safe_path(PATCH_OUT_PATH, (ROOT,))
        patch_rows = _load_jsonl_safe(safe_patch) if safe_patch.exists() else []
        test_rows = _load_jsonl_safe(TEST_PATH)

        before_cov = compute_coverage_stats(iter2_rows)

        # Verify exact test Jaccard against ALL patch rows AND ALL merged rows
        test_sigs = []
        for r in test_rows:
            n = _norm_alnum(str(r["messages"][0]["content"]))
            test_sigs.append((_word_set(n), _word_3grams(n), _char_3grams(n)))

        patch_max_jacc = 0.0
        patch_leakage_hits = 0
        for r in patch_rows:
            n = _norm_alnum(str(r["messages"][0]["content"]))
            ws, w3, c3 = _word_set(n), _word_3grams(n), _char_3grams(n)
            for tws, tw3, tc3 in test_sigs:
                sim = max(_jaccard(ws, tws), _jaccard(w3, tw3), _jaccard(c3, tc3))
                if sim > patch_max_jacc:
                    patch_max_jacc = sim
                if sim >= TEST_JACCARD_LIMIT:
                    patch_leakage_hits += 1
                    break

        # Merge: all 2,284 Iter 2 rows + deduplicated Iter 3 patch rows, deterministically shuffled
        seen_norm: set[str] = set()
        merged: list[dict[str, Any]] = []
        for r in iter2_rows:
            merged.append(r)
            seen_norm.add(_norm_alnum(str(r["messages"][0]["content"])))

        patch_added = 0
        for r in patch_rows:
            norm = _norm_alnum(str(r["messages"][0]["content"]))
            if norm not in seen_norm:
                merged.append(r)
                seen_norm.add(norm)
                patch_added += 1

        shuf = random.Random(20261129)
        shuf.shuffle(merged)

        safe_merged = _resolve_safe_path(MERGED_OUT_PATH, (ROOT,))
        safe_merged.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in merged) + "\n",
            encoding="utf-8",
        )

        # Official validate_dataset checks on merged dataset + leakage check
        merged_errors, merged_stats, merged_loaded = validate_split(
            safe_merged,
            "train_iter3_neon",
            min_rows=len(iter2_rows),
        )
        leakage_errors = check_train_test_leakage(merged_loaded, test_rows)

        # Also check overall max_test_jaccard across the entire merged set
        merged_max_jacc = 0.0
        for r in merged_loaded:
            n = _norm_alnum(str(r["messages"][0]["content"]))
            ws, w3, c3 = _word_set(n), _word_3grams(n), _char_3grams(n)
            for tws, tw3, tc3 in test_sigs:
                sim = max(_jaccard(ws, tws), _jaccard(w3, tw3), _jaccard(c3, tc3))
                if sim > merged_max_jacc:
                    merged_max_jacc = sim

        after_cov = compute_coverage_stats(merged_loaded)

        # Build explicit before -> after surgical delta table
        key_metrics = [
            "total_rows",
            "system_toggle.toggle",
            "create_event.without_duration_min",
            "find_files.without_folder",
            "start_timer.without_label",
            "create_reminder.without_due_iso",
            "scroll.without_amount",
            "scroll.dir_left",
            "invoke_menu.without_app",
            "invoke_menu.has_ellipsis",
            "invoke_menu.exact_standard_paths",
            "invoke_menu.path:File > Export as PDF...",
            "invoke_menu.path:File > Export To > PDF...",
            "invoke_menu.path:File > Save...",
            "invoke_menu.path:Edit > Find > Find...",
            "invoke_menu.path:View > Enter Full Screen",
            "invoke_menu.path:Format > Font > Show Fonts",
            "set_volume.unmute",
            "web_search.maps",
            "media_control.previous",
            "media_control.toggle",
            "quit_unsaved_confirm",
            "quit_app_total",
            "compound_3to5_rows",
            "asr_figma",
            "asr_thunderbolt",
            "asr_slak",
            "asr_keynote",
            "asr_five_mins",
        ]
        coverage_before_after: dict[str, dict[str, int]] = {}
        for k in key_metrics:
            b_val = before_cov.get(k, 0)
            a_val = after_cov.get(k, 0)
            coverage_before_after[k] = {"before": b_val, "after": a_val, "delta": a_val - b_val}

        elapsed = time.monotonic() - self.start_monotonic
        status: dict[str, Any] = {
            "updated_at": _utc_now(),
            "wave": "2J",
            "model": MODEL_NAME,
            "thinking_level": "xhigh",
            "elapsed_sec": round(elapsed, 1),
            "target_patch_rows": self.target,
            "patch_rows_accepted": len(patch_rows),
            "patch_rows_merged": patch_added,
            "patch_rows_rejected": self.metrics.rejected,
            "rejection_breakdown": dict(self.metrics.rejection_counts.most_common(25)),
            "bucket_targets": dict(self.bucket_targets),
            "bucket_distribution": dict(self.metrics.bucket_accepted),
            "iter2_base_rows": len(iter2_rows),
            "merged_train_rows": len(merged_loaded),
            "unique_tools_covered": len(merged_stats.tool_counts),
            "tool_counts": dict(sorted(merged_stats.tool_counts.items())),
            "multi_tool_turns": merged_stats.multi_tool_turns,
            "multiturn_rows": merged_stats.multiturn_rows,
            "text_only_rows": merged_stats.text_only_rows,
            "refs_checked": merged_stats.refs_checked,
            "web_queries_checked": merged_stats.web_queries_checked,
            "max_row_chars": merged_stats.max_row_chars,
            "patch_max_test_jaccard": round(patch_max_jacc, 4),
            "merged_max_test_jaccard": round(merged_max_jacc, 4),
            "leakage_count": len(leakage_errors) + patch_leakage_hits,
            "validation_error_count": len(merged_errors),
            "validation_errors_sample": (merged_errors + leakage_errors)[:10],
            "coverage_before_after": coverage_before_after,
            "token_usage": {
                "stage1_calls": self.metrics.stage1_calls,
                "stage1_errors": self.metrics.stage1_errors,
                "stage2_calls": self.metrics.stage2_calls,
                "stage2_errors": self.metrics.stage2_errors,
                "stage2_thoughts_tokens": self.metrics.total_thoughts_tokens,
                "stage2_output_tokens": self.metrics.total_output_tokens,
            },
        }

        safe_status = _resolve_safe_path(STATUS_PATH, (ROOT,))
        safe_status.parent.mkdir(parents=True, exist_ok=True)
        safe_status.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        self.log("=== SURGICAL COVERAGE BEFORE -> AFTER (train_iter2_neon -> train_iter3_neon) ===")
        for k, d in coverage_before_after.items():
            self.log(f"  {k}: {d['before']} -> {d['after']} (+{d['delta']})")
        self.log(
            f"DONE: patch={len(patch_rows)} (merged={patch_added}, rej={self.metrics.rejected}), "
            f"total={len(merged_loaded)}, tools={len(merged_stats.tool_counts)}/21, "
            f"val_errs={len(merged_errors)}, leakage={status['leakage_count']} "
            f"(patch_max_jacc={patch_max_jacc:.4f}, merged_max_jacc={merged_max_jacc:.4f}), "
            f"elapsed={elapsed:.1f}s"
        )
        return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Wave 2J: Generate surgical Iter 3 Neon (xhigh) patch rows and merge with train_iter2_neon.jsonl."
    )
    parser.add_argument("--target", type=int, default=520, help="Target verified new patch rows (default: 520)")
    parser.add_argument("--concurrency", type=int, default=16, help="Max concurrent Gemini requests (default: 16)")
    parser.add_argument("--fresh", action="store_true", help="Discard existing train_iter3_patch.jsonl and start fresh")
    parser.add_argument("--validate-only", action="store_true", help="Only merge & validate existing patch checkpoint")
    parser.add_argument("--seed", type=int, default=20261129, help="PRNG seed for deterministic diversity")
    args = parser.parse_args(argv)

    gen = Iter3PatchGenerator(
        target=args.target,
        concurrency=args.concurrency,
        fresh=args.fresh,
        seed=args.seed,
    )
    if args.validate_only:
        status = gen.finalize_and_validate()
    else:
        status = asyncio.run(gen.run())

    print(json.dumps(status, indent=2, ensure_ascii=False))
    if status["validation_error_count"] > 0 or status["leakage_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
