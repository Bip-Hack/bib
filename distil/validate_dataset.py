#!/usr/bin/env python3
"""Comprehensive local validator and trace exporter for Bip's Distil Labs artifacts.

Validates:
  - All 4 Distil configs (config-qwen35-2b, config-smoke-128, config-qwen3-1.7b, config-qwen35-4b)
  - job_description.json exact parity with core/tools_schema.py
  - seeds.jsonl (>=70 rows) and test.jsonl (>=120 rows):
      * chat-completion schema (starts with user, ends with assistant)
      * dict arguments (never stringified), zero preamble on tool calls
      * full JSON-Schema validation for all 21 tools (required, enum, range, ISO time, url)
      * click/type_text refs strictly present in the latest [screen] block
      * 0% PII and <=12 words in web_search/web_answer queries
      * <30,000 chars per row, zero U+2028/U+2029
      * 0% train/test leakage
      * all 21 tools covered in BOTH train and test
  - Exports to_traces_jsonl() converting dict arguments -> stringified JSON for `distil traces upload`.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import pathlib
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS

DISTIL_DIR = pathlib.Path(__file__).resolve().parent
TOOL_MAP: dict[str, dict[str, Any]] = {t["function"]["name"]: t["function"] for t in TOOLS}


def _default_allowed_roots() -> tuple[pathlib.Path, ...]:
    return (
        ROOT,
        pathlib.Path.cwd(),
        pathlib.Path(tempfile.gettempdir()),
        pathlib.Path("/tmp"),
        pathlib.Path.home() / "Library" / "Caches" / "Bip",
        pathlib.Path.home() / "Documents" / "BipDemo",
        pathlib.Path.home() / "bip_distil_work",
        pathlib.Path.home() / "bip_distil_iter2",
        pathlib.Path.home() / "bip_distil_cli",
    )


def _resolve_safe_read_path(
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
    roots = allowed_roots if allowed_roots is not None else _default_allowed_roots()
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

EXPECTED_CONFIGS: dict[str, dict[str, Any]] = {
    "config-qwen35-2b.yaml": {
        "student_model_name": "Qwen3.5-2B",
        "train_generation_target": 1500,
        "num_train_epochs": 2,
    },
    "config-smoke-128.yaml": {
        "student_model_name": "Qwen3.5-2B",
        "train_generation_target": 128,
        "num_train_epochs": 2,
    },
    "config-qwen3-1.7b.yaml": {
        "student_model_name": "Qwen3-1.7B",
        "train_generation_target": 1500,
        "num_train_epochs": 2,
    },
    "config-qwen35-4b.yaml": {
        "student_model_name": "Qwen3.5-4B",
        "train_generation_target": 1500,
        "num_train_epochs": 4,
    },
}

REQUIRED_TEACHER = "zai.glm-5.3-low-thinking"
REQUIRED_MUTATORS = {"tool_domain", "goal_language", "input_style"}
MAX_ROW_CHARS = 30_000

ISO_MINUTE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
REF_RE = re.compile(r"^e[1-9][0-9]*$")
SCREEN_BLOCK_RE = re.compile(r"\[screen\]\s*(.*?)\s*\[/screen\]", re.DOTALL)
SCREEN_REF_RE = re.compile(r"^(e[1-9][0-9]*)\b", re.MULTILINE)
CONTEXT_RE = re.compile(r'\[context\]\s+now=\S+\s+front_app=(.+?)\s+window="([^"]*)"\s+online=(yes|no)')
COMMAND_RE = re.compile(r"\[command\]\s*(.+)$", re.DOTALL)

# Generic PII patterns forbidden in web_search / web_answer queries
PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "email"),
    (re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b"), "iban"),
    (re.compile(r"(?:\+\d{1,3}[\s-]?)?\(?\d{2,4}\)?[\s-]\d{3,4}[\s-]\d{3,6}"), "phone"),
    (re.compile(r"\b\d{3}-\d{10}\b"), "ticket_number"),
    (re.compile(r"\b(?:PNR|XK94M2|Q7M9ZL|H8K3P9|MO-774129|A492817304)\b", re.IGNORECASE), "booking_or_id_code"),
    (re.compile(r"\b\d{13,19}\b"), "card_or_account_number"),
]

# Extract person names / private identifiers declared inside [screen] headers
SCREEN_PII_EXTRACTORS: list[re.Pattern[str]] = [
    re.compile(r"(?:Passenger|Patient|Patientin|Tenant|Guest|Reisender|Account Holder|Kontoinhaber|Employee):\s*([A-ZÄÖÜ][a-zäöüß]+(?:\s+[A-ZÄÖÜ][a-zäöüß]+)+)"),
    re.compile(r"(?:Booking Reference|PNR Code|Auftragsnummer|Versicherungsnr|Reservation Confirmed #):\s*([A-Z0-9-]{5,})"),
    re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
    re.compile(r"\b(DE\d{20})\b"),
]


@dataclass
class SplitStats:
    name: str
    row_count: int = 0
    tool_counts: Counter[str] = field(default_factory=Counter)
    multi_tool_turns: int = 0
    multiturn_rows: int = 0
    text_only_rows: int = 0
    asr_rows: int = 0
    german_or_mixed_rows: int = 0
    web_queries_checked: int = 0
    refs_checked: int = 0
    max_row_chars: int = 0


def extract_screen_refs(text: str) -> set[str]:
    """Return all ref IDs (e1..eN) present in the LAST [screen]...[/screen] block in text."""
    blocks = SCREEN_BLOCK_RE.findall(text)
    if not blocks:
        return set()
    return set(SCREEN_REF_RE.findall(blocks[-1]))


def extract_screen_pii_tokens(text: str) -> set[str]:
    """Extract private entities from [screen] blocks so we verify 0% leakage in web queries."""
    tokens: set[str] = set()
    for block in SCREEN_BLOCK_RE.findall(text):
        for pat in SCREEN_PII_EXTRACTORS:
            for match in pat.findall(block):
                val = match.strip()
                if val:
                    tokens.add(val.lower())
                    # Also add individual name parts (>=4 chars) for full names
                    if " " in val:
                        for part in val.split():
                            if len(part) >= 4:
                                tokens.add(part.lower())
    return tokens


def detect_query_pii(query: str, screen_pii_tokens: set[str] | None = None) -> list[str]:
    """Return list of PII findings in a web_search / web_answer query."""
    findings: list[str] = []
    for pat, label in PII_PATTERNS:
        if pat.search(query):
            findings.append(f"pii:{label}")
    if screen_pii_tokens:
        q_lower = query.lower()
        for tok in sorted(screen_pii_tokens):
            if re.search(rf"\b{re.escape(tok)}\b", q_lower):
                findings.append(f"screen_pii:{tok}")
    return findings


def normalize_command(user_content: str) -> str:
    m = COMMAND_RE.search(user_content)
    cmd = m.group(1) if m else user_content
    return re.sub(r"\s+", " ", cmd.strip().lower())


def parse_context_key(user_content: str) -> tuple[str, str, str]:
    m = CONTEXT_RE.search(user_content)
    app = m.group(1).strip().lower() if m else ""
    win = m.group(2).strip().lower() if m else ""
    return (app, win, normalize_command(user_content))


def validate_config(path: pathlib.Path, expected: dict[str, Any] | None = None) -> list[str]:
    """Validate a single Distil Labs YAML config using yaml.safe_load."""
    errors: list[str] = []
    safe_path = _resolve_safe_read_path(path)
    if not safe_path.exists():
        return [f"Missing config file: {safe_path}"]
    raw = yaml.safe_load(safe_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return [f"{safe_path.name}: top-level YAML must be a mapping"]

    base = raw.get("base", {})
    tuning = raw.get("tuning", {})
    evaluation = raw.get("evaluation", {})
    synthgen = raw.get("synthgen", {})

    if base.get("task") != "chat-completion":
        errors.append(f"{path.name}: base.task must be 'chat-completion', got {base.get('task')!r}")
    if base.get("enable_thinking") is not False:
        errors.append(f"{path.name}: base.enable_thinking must be false")
    if base.get("visual_task") is not False:
        errors.append(f"{path.name}: base.visual_task must be false")
    if base.get("teacher_model_name") != REQUIRED_TEACHER:
        errors.append(f"{path.name}: base.teacher_model_name must be {REQUIRED_TEACHER!r}")
    if evaluation.get("llm_as_a_judge_model_name") != REQUIRED_TEACHER:
        errors.append(f"{path.name}: evaluation.llm_as_a_judge_model_name must be {REQUIRED_TEACHER!r}")
    if not isinstance(base.get("llm_num_parallel_requests"), int) or base["llm_num_parallel_requests"] < 1:
        errors.append(f"{path.name}: base.llm_num_parallel_requests must be a positive integer")

    if synthgen.get("max_tool_calls_per_turn") != "unlimited":
        errors.append(f"{path.name}: synthgen.max_tool_calls_per_turn must be 'unlimited'")

    temp = synthgen.get("teacher_temperature")
    if not isinstance(temp, (int, float)) or not (0.5 <= float(temp) <= 0.7):
        errors.append(f"{path.name}: synthgen.teacher_temperature must be in [0.5, 0.7], got {temp!r}")

    val_instr = synthgen.get("validation_instructions")
    if not isinstance(val_instr, str) or len(val_instr.strip()) < 40:
        errors.append(f"{path.name}: synthgen.validation_instructions missing or too short")

    mutators = synthgen.get("mutators")
    if not isinstance(mutators, list) or len(mutators) != 3:
        errors.append(f"{path.name}: synthgen.mutators must define exactly 3 fixed mutators")
    else:
        names = {m.get("name") for m in mutators if isinstance(m, dict)}
        if names != REQUIRED_MUTATORS:
            errors.append(f"{path.name}: mutator names {names!r} != {REQUIRED_MUTATORS!r}")
        for m in mutators:
            vals = m.get("values")
            dist = m.get("target_distribution")
            if not isinstance(vals, list) or not vals:
                errors.append(f"{path.name}: mutator {m.get('name')!r} missing values")
            if not isinstance(dist, list) or len(dist) != len(vals or []):
                errors.append(f"{path.name}: mutator {m.get('name')!r} target_distribution length mismatch")

    if expected:
        if base.get("student_model_name") != expected["student_model_name"]:
            errors.append(
                f"{path.name}: student_model_name={base.get('student_model_name')!r}, expected {expected['student_model_name']!r}"
            )
        if synthgen.get("train_generation_target") != expected["train_generation_target"]:
            errors.append(
                f"{path.name}: train_generation_target={synthgen.get('train_generation_target')!r}, expected {expected['train_generation_target']!r}"
            )
        if tuning.get("num_train_epochs") != expected["num_train_epochs"]:
            errors.append(
                f"{path.name}: num_train_epochs={tuning.get('num_train_epochs')!r}, expected {expected['num_train_epochs']!r}"
            )

    return errors


def validate_job_description(path: pathlib.Path) -> list[str]:
    """Validate job_description.json exact parity with core/tools_schema.py."""
    errors: list[str] = []
    safe_path = _resolve_safe_read_path(path)
    if not safe_path.exists():
        return [f"Missing job_description.json: {safe_path}"]
    data = json.loads(safe_path.read_text(encoding="utf-8"))
    if data.get("task_description") != SYSTEM_PROMPT:
        errors.append("job_description.json: task_description does not match core.tools_schema.SYSTEM_PROMPT")
    if data.get("tools") != TOOLS:
        errors.append("job_description.json: tools do not match core.tools_schema.TOOLS (21-tool parity failed)")
    for key in ("llm_as_a_judge_instructions", "synthetic_data_generation_instructions"):
        val = data.get(key)
        if not isinstance(val, str) or len(val.strip()) < 80:
            errors.append(f"job_description.json: {key} missing or too short")
    return errors


def _validate_tool_arguments(
    tool_name: str,
    args: dict[str, Any],
    latest_refs: set[str],
    screen_pii_tokens: set[str],
    ctx_prefix: str,
    stats: SplitStats | None = None,
) -> list[str]:
    errors: list[str] = []
    schema = TOOL_MAP[tool_name]["parameters"]
    props = schema["properties"]
    required = schema["required"]

    for req in required:
        if req not in args:
            errors.append(f"{ctx_prefix}: tool '{tool_name}' missing required arg '{req}'")

    for key, val in args.items():
        if key not in props:
            errors.append(f"{ctx_prefix}: tool '{tool_name}' has unknown arg '{key}'")
            continue
        spec = props[key]
        expected_type = spec["type"]
        if expected_type == "string":
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{ctx_prefix}: {tool_name}.{key} must be non-empty string")
                continue
            if "enum" in spec and val not in spec["enum"]:
                errors.append(f"{ctx_prefix}: {tool_name}.{key}={val!r} not in {spec['enum']}")
            if "pattern" in spec and not re.match(spec["pattern"], val):
                errors.append(f"{ctx_prefix}: {tool_name}.{key}={val!r} fails pattern {spec['pattern']}")
        elif expected_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                errors.append(f"{ctx_prefix}: {tool_name}.{key} must be integer, got {type(val).__name__}")
                continue
            if "minimum" in spec and val < spec["minimum"]:
                errors.append(f"{ctx_prefix}: {tool_name}.{key}={val} < min {spec['minimum']}")
            if "maximum" in spec and val > spec["maximum"]:
                errors.append(f"{ctx_prefix}: {tool_name}.{key}={val} > max {spec['maximum']}")
        elif expected_type == "boolean":
            if not isinstance(val, bool):
                errors.append(f"{ctx_prefix}: {tool_name}.{key} must be boolean")
        elif expected_type == "array":
            if not isinstance(val, list):
                errors.append(f"{ctx_prefix}: {tool_name}.{key} must be array")
                continue
            if "minItems" in spec and len(val) < spec["minItems"]:
                errors.append(f"{ctx_prefix}: {tool_name}.{key} len {len(val)} < minItems {spec['minItems']}")
            if "maxItems" in spec and len(val) > spec["maxItems"]:
                errors.append(f"{ctx_prefix}: {tool_name}.{key} len {len(val)} > maxItems {spec['maxItems']}")
            if any(not isinstance(item, str) or not item.strip() for item in val):
                errors.append(f"{ctx_prefix}: {tool_name}.{key} must contain non-empty strings")

    # Domain-specific invariants
    if tool_name == "set_volume" and "level" not in args and "muted" not in args:
        errors.append(f"{ctx_prefix}: set_volume requires at least 'level' or 'muted'")

    if (
        tool_name == "create_reminder"
        and "due_iso" in args
        and not ISO_MINUTE_RE.match(str(args["due_iso"]))
    ):
        errors.append(
            f"{ctx_prefix}: create_reminder.due_iso must be YYYY-MM-DDTHH:MM, got {args['due_iso']!r}"
        )

    if (
        tool_name == "create_event"
        and "start_iso" in args
        and not ISO_MINUTE_RE.match(str(args["start_iso"]))
    ):
        errors.append(
            f"{ctx_prefix}: create_event.start_iso must be YYYY-MM-DDTHH:MM, got {args['start_iso']!r}"
        )

    if tool_name == "open_url" and "url" in args:
        url = str(args["url"])
        if not (url.startswith(("http://", "https://"))):
            errors.append(f"{ctx_prefix}: open_url.url must use http/https, got {url!r}")

    if tool_name == "press_keys" and "keys" in args:
        keys = str(args["keys"])
        if keys != keys.lower():
            errors.append(f"{ctx_prefix}: press_keys.keys must be lowercase, got {keys!r}")

    if tool_name in {"click", "type_text"} and "ref" in args:
        ref = str(args["ref"])
        if stats is not None:
            stats.refs_checked += 1
        if ref not in latest_refs:
            errors.append(
                f"{ctx_prefix}: {tool_name}.ref={ref!r} not in latest [screen] refs {sorted(latest_refs)}"
            )

    if tool_name in {"web_search", "web_answer"} and "query" in args:
        query = str(args["query"])
        if stats is not None:
            stats.web_queries_checked += 1
        words = query.split()
        if len(words) > 12:
            errors.append(f"{ctx_prefix}: {tool_name}.query exceeds 12 words ({len(words)}): {query!r}")
        pii_hits = detect_query_pii(query, screen_pii_tokens)
        if pii_hits:
            errors.append(f"{ctx_prefix}: {tool_name}.query leaks PII {pii_hits}: {query!r}")

    return errors


def validate_row(row: dict[str, Any], row_idx: int, split_name: str, stats: SplitStats | None = None) -> list[str]:
    """Validate one Distil chat-completion conversation row."""
    errors: list[str] = []
    prefix = f"{split_name}[{row_idx}]"
    serialized = json.dumps(row, ensure_ascii=False)
    if len(serialized) >= MAX_ROW_CHARS:
        errors.append(f"{prefix}: row length {len(serialized)} >= {MAX_ROW_CHARS}")
    if "\u2028" in serialized or "\u2029" in serialized:
        errors.append(f"{prefix}: contains forbidden Unicode separator U+2028 or U+2029")
    if stats is not None:
        stats.max_row_chars = max(stats.max_row_chars, len(serialized))

    msgs = row.get("messages")
    if not isinstance(msgs, list) or len(msgs) < 2:
        return errors + [f"{prefix}: messages must be a list of >=2 messages"]

    if msgs[0].get("role") != "user":
        errors.append(f"{prefix}: conversation must start with role='user', got {msgs[0].get('role')!r}")
    if msgs[-1].get("role") != "assistant":
        errors.append(f"{prefix}: conversation must end with role='assistant', got {msgs[-1].get('role')!r}")

    latest_refs: set[str] = set()
    screen_pii_tokens: set[str] = set()
    pending_tool_ids: set[str] = set()

    if stats is not None:
        stats.row_count += 1
        if len(msgs) > 2:
            stats.multiturn_rows += 1
        first_cmd = normalize_command(str(msgs[0].get("content", "")))
        if re.search(r"(^|\s)(uh|ähm|aehm|fig ma|spot ify|dark mood|thunder bolt|five mins|wait no)\b", first_cmd, re.IGNORECASE) or re.search(
            r"(^|\s)um\s+(?!\d|den\b|die\b|das\b)", first_cmd, re.IGNORECASE
        ):
            stats.asr_rows += 1
        if re.search(
            r"\b(mach|stell|schalt|oeffne|öffne|such|erinner|trag|klick|schliess|schließ|beende|pausier|drück|speicher|exportier|schieb|leer|maximiere|spiel|hak|zeig|überweis|scroll hoch|scroll zwei|scroll nach|ist mein|hat mein|wie |was |buch |schick |notiz|lautstärke|wlan|flug|zug|kündigung|steuer|arzt)\b",
            first_cmd,
            re.IGNORECASE,
        ):
            stats.german_or_mixed_rows += 1

    for msg_idx, msg in enumerate(msgs):
        role = msg.get("role")
        content = msg.get("content")
        if role not in {"user", "assistant", "tool"}:
            errors.append(f"{prefix}.msg[{msg_idx}]: unexpected role {role!r}")
            continue

        if isinstance(content, str):
            new_refs = extract_screen_refs(content)
            if new_refs:
                latest_refs = new_refs
            screen_pii_tokens |= extract_screen_pii_tokens(content)

        if role == "tool":
            tcid = msg.get("tool_call_id")
            if not tcid or tcid not in pending_tool_ids:
                errors.append(f"{prefix}.msg[{msg_idx}]: unexpected or unmatched tool_call_id {tcid!r}")
            else:
                pending_tool_ids.remove(tcid)
            continue

        if pending_tool_ids:
            errors.append(f"{prefix}.msg[{msg_idx}]: missing tool results for {sorted(pending_tool_ids)}")
            pending_tool_ids.clear()

        if role == "assistant":
            tool_calls = msg.get("tool_calls")
            if tool_calls:
                # Zero preamble text before tool calls!
                if content not in (None, ""):
                    errors.append(f"{prefix}.msg[{msg_idx}]: non-empty preamble content before tool_calls: {content!r}")
                if not isinstance(tool_calls, list):
                    errors.append(f"{prefix}.msg[{msg_idx}]: tool_calls must be a list")
                    continue
                if stats is not None and len(tool_calls) >= 2:
                    stats.multi_tool_turns += 1
                is_final = msg_idx == len(msgs) - 1
                for tc_idx, tc in enumerate(tool_calls):
                    tc_prefix = f"{prefix}.msg[{msg_idx}].tc[{tc_idx}]"
                    tc_id = tc.get("id")
                    if not isinstance(tc_id, str) or not tc_id:
                        errors.append(f"{tc_prefix}: missing tool call id")
                    elif not is_final:
                        pending_tool_ids.add(tc_id)
                    if tc.get("type") != "function":
                        errors.append(f"{tc_prefix}: tool call type must be 'function'")
                    fn = tc.get("function")
                    if not isinstance(fn, dict):
                        errors.append(f"{tc_prefix}: missing function object")
                        continue
                    name = fn.get("name")
                    if name not in TOOL_NAMES:
                        errors.append(f"{tc_prefix}: unknown tool name {name!r}")
                        continue
                    if stats is not None:
                        stats.tool_counts[name] += 1
                    args = fn.get("arguments")
                    if not isinstance(args, dict):
                        errors.append(
                            f"{tc_prefix}: function.arguments must be a dict (JSON object), got {type(args).__name__}"
                        )
                        continue
                    errors.extend(
                        _validate_tool_arguments(name, args, latest_refs, screen_pii_tokens, tc_prefix, stats)
                    )
            else:
                if not isinstance(content, str) or not content.strip():
                    errors.append(f"{prefix}.msg[{msg_idx}]: assistant turn has neither tool_calls nor text content")
                elif stats is not None and msg_idx == len(msgs) - 1:
                    stats.text_only_rows += 1

    return errors


def load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    safe_path = _resolve_safe_read_path(path)
    rows: list[dict[str, Any]] = []
    for line in safe_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def validate_split(path: pathlib.Path, split_name: str, min_rows: int) -> tuple[list[str], SplitStats, list[dict[str, Any]]]:
    errors: list[str] = []
    stats = SplitStats(name=split_name)
    safe_path = _resolve_safe_read_path(path)
    if not safe_path.exists():
        return [f"Missing {split_name} file: {safe_path}"], stats, []

    rows: list[dict[str, Any]] = []
    for idx, raw_line in enumerate(safe_path.read_text(encoding="utf-8").splitlines()):
        if not raw_line.strip():
            continue
        if "\u2028" in raw_line or "\u2029" in raw_line:
            errors.append(f"{split_name}[{idx}]: raw line contains U+2028/U+2029")
        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            errors.append(f"{split_name}[{idx}]: invalid JSON: {exc}")
            continue
        rows.append(row)
        errors.extend(validate_row(row, idx, split_name, stats))

    if len(rows) < min_rows:
        errors.append(f"{split_name}: expected >= {min_rows} rows, found {len(rows)}")

    missing_tools = sorted(TOOL_NAMES - set(stats.tool_counts.keys()))
    if missing_tools:
        errors.append(f"{split_name}: missing coverage for tools: {missing_tools}")

    return errors, stats, rows


def check_train_test_leakage(train_rows: list[dict[str, Any]], test_rows: list[dict[str, Any]]) -> list[str]:
    """Assert 0% overlap between train and test on exact prompts, normalized commands, and (app, window, cmd)."""
    errors: list[str] = []
    train_exact = {str(r["messages"][0].get("content", "")) for r in train_rows}
    train_cmds = {normalize_command(str(r["messages"][0].get("content", ""))) for r in train_rows}
    train_keys = {parse_context_key(str(r["messages"][0].get("content", ""))) for r in train_rows}

    for idx, r in enumerate(test_rows):
        content = str(r["messages"][0].get("content", ""))
        cmd = normalize_command(content)
        key = parse_context_key(content)
        if content in train_exact:
            errors.append(f"leakage: test[{idx}] exact prompt also appears in train")
        elif cmd in train_cmds:
            errors.append(f"leakage: test[{idx}] normalized command {cmd!r} also appears in train")
        elif key in train_keys:
            errors.append(f"leakage: test[{idx}] context+command {key!r} also appears in train")
    return errors


def to_traces_jsonl(input_path: pathlib.Path, output_path: pathlib.Path) -> int:
    """Convert chat-completion JSONL (dict arguments) -> Distil traces JSONL (stringified JSON arguments).

    Suitable for `distil traces upload --traces <output_path>`.
    Returns the number of converted rows.
    """
    safe_input = _resolve_safe_read_path(input_path)
    safe_output = _resolve_safe_read_path(output_path)
    rows = load_jsonl(safe_input)
    out_lines: list[str] = []
    for row in rows:
        cloned = copy.deepcopy(row)
        for msg in cloned.get("messages", []):
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function", {})
                args = fn.get("arguments")
                if isinstance(args, dict):
                    fn["arguments"] = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
        line = json.dumps(cloned, ensure_ascii=False)
        if "\u2028" in line or "\u2029" in line:
            raise ValueError("Forbidden Unicode line/paragraph separator found in trace output")
        out_lines.append(line)

    safe_output.parent.mkdir(parents=True, exist_ok=True)
    safe_output.write_bytes(("\n".join(out_lines) + "\n").encode("utf-8"))
    return len(out_lines)


def validate_all(distil_dir: pathlib.Path = DISTIL_DIR) -> tuple[list[str], dict[str, SplitStats]]:
    """Run all config, job_description, seeds, test, and leakage validations."""
    safe_dir = _resolve_safe_read_path(distil_dir)
    errors: list[str] = []

    for filename, expected in EXPECTED_CONFIGS.items():
        errors.extend(validate_config(safe_dir / filename, expected))

    errors.extend(validate_job_description(safe_dir / "job_description.json"))

    seed_errors, seed_stats, seed_rows = validate_split(safe_dir / "seeds.jsonl", "seeds", min_rows=70)
    test_errors, test_stats, test_rows = validate_split(safe_dir / "test.jsonl", "test", min_rows=120)
    errors.extend(seed_errors)
    errors.extend(test_errors)
    errors.extend(check_train_test_leakage(seed_rows, test_rows))

    return errors, {"seeds": seed_stats, "test": test_stats}


def _format_stats(stats: SplitStats) -> str:
    asr_pct = (100.0 * stats.asr_rows / stats.row_count) if stats.row_count else 0.0
    de_pct = (100.0 * stats.german_or_mixed_rows / stats.row_count) if stats.row_count else 0.0
    return (
        f"{stats.name}: rows={stats.row_count}, unique_tools={len(stats.tool_counts)}/21, "
        f"multi_tool_turns={stats.multi_tool_turns}, multiturn={stats.multiturn_rows}, "
        f"text_only={stats.text_only_rows}, asr={stats.asr_rows} ({asr_pct:.1f}%), "
        f"de_or_mixed={stats.german_or_mixed_rows} ({de_pct:.1f}%), "
        f"refs_checked={stats.refs_checked}, web_queries_checked={stats.web_queries_checked}, "
        f"max_chars={stats.max_row_chars}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Bip Distil Labs configs, job description, and datasets.")
    parser.add_argument("--distil-dir", type=pathlib.Path, default=DISTIL_DIR)
    parser.add_argument(
        "--export-traces",
        type=pathlib.Path,
        default=None,
        help="Optional output path to export seeds.jsonl in stringified traces.jsonl format",
    )
    args = parser.parse_args(argv)

    safe_distil_dir = _resolve_safe_read_path(args.distil_dir)
    errors, stats_map = validate_all(safe_distil_dir)
    for split_stats in stats_map.values():
        print(_format_stats(split_stats))

    if args.export_traces is not None:
        safe_export = _resolve_safe_read_path(args.export_traces)
        count = to_traces_jsonl(safe_distil_dir / "seeds.jsonl", safe_export)
        print(f"Exported {count} traces to {safe_export}")

    if errors:
        print(f"\nVALIDATION FAILED ({len(errors)} errors):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\nvalidate_dataset: PASS (4 configs, job_description.json, seeds.jsonl, test.jsonl, 0% leakage, 21/21 tools)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
