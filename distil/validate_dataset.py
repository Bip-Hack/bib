#!/usr/bin/env python3
"""Validate Plov's Distil Labs configs, job description, seeds.jsonl, and test.jsonl.

Zero required third-party dependencies (runs cleanly on stock Python 3.12+).
Enforces the Distil Labs v0.43 schema contract, cross-field constraints,
Plov's compact 7-key AX decision schema, referential integrity, and zero
train/test leakage.
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent

ALLOWED_JOB_DESCRIPTION_KEYS = {
    "task_description",
    "llm_as_a_judge_instructions",
    "synthetic_data_generation_instructions",
    "trace_processing_instructions",
}

ALLOWED_CONFIG_SECTIONS: dict[str, set[str]] = {
    "base": {
        "task",
        "visual_task",
        "enable_thinking",
        "variable_system_prompt",
        "student_model_name",
        "teacher_model_name",
        "random_seed",
        "llm_num_parallel_requests",
        "should_expand_dataset",
    },
    "tuning": {
        "learning_rate",
        "learning_rate_scheduler",
        "weight_decay",
        "warmup_ratio",
        "bf16",
        "lora_r",
        "lora_alpha_multiplier",
        "per_device_train_batch_size",
        "per_device_eval_batch_size",
        "num_train_epochs",
        "gradient_accumulation_steps",
        "enable_trainer_internal_eval",
        "logging_steps",
        "save_steps",
        "memory_optimized_training",
        "use_qlora",
        "max_completion_length",
        "rlvr_dataset_size",
        "rlvr_llm_as_a_judge_model_name",
        "rlvr_reward_metric",
        "rlvr_per_device_batch_size",
        "rlvr_num_generations",
        "rlvr_gradient_accumulation_steps",
        "rlvr_num_train_epochs",
        "rlvr_learning_rate",
        "rlvr_weight_decay",
        "rlvr_learning_rate_scheduler",
        "rlvr_scale_rewards",
        "rlvr_vllm_importance_sampling_mode",
        "rlvr_vllm_importance_sampling_clip_max",
        "rlvr_steps_per_generation",
        "rlvr_importance_sampling_level",
        "rlvr_epsilon",
        "rlvr_epsilon_high",
        "rlvr_overlong_punishment_cache",
        "rlvr_vllm_gpu_memory_utilization",
    },
    "evaluation": {
        "llm_as_a_judge_model_name",
    },
    "synthgen": {
        "train_generation_target",
        "test_generation_target",
        "use_traces_as_context",
        "generation_in_single_call",
        "generation_iteration_size",
        "num_positive_exemplars_per_generation",
        "num_unlabelled_exemplars_per_generation",
        "validation_max_total_length",
        "validation_similarity_threshold",
        "validation_instructions",
        "teacher_temperature",
        "teacher_max_tokens",
        "output_is_json",
        "mutators",
        "mutator_update_frequency",
        "max_tool_calls_per_turn",
        "clean_training_targets",
    },
    "trace_processing": {
        "relabel",
        "relevance_filtering",
        "relevance_filtering_batch_size",
        "min_relevance_score",
        "min_coherence_score",
        "num_train_relabelled",
        "num_test_relabelled",
        "observation_format",
        "remove_system_prompt_from_traces",
        "compress_job_description",
        "teacher_model_name",
        "relabelling_committee_models",
        "committee_max_input_length",
    },
}

ALLOWED_MUTATOR_KEYS = {
    "name",
    "values",
    "method",
    "target_distribution",
    "description",
    "auto_detect_sample_size",
    "beta",
}

VALID_LORA_RANKS = {8, 16, 32, 64, 128, 256, 320, 512}
VALID_STUDENTS = {
    "Qwen3.5-0.8B",
    "Qwen3.5-2B",
    "Qwen3.5-4B",
    "Qwen3.5-9B",
    "Qwen3-0.6B",
    "Qwen3-1.7B",
    "Qwen3-4B-Instruct-2507",
    "Qwen3-8B",
    "Llama-3.2-1B-Instruct",
    "Llama-3.2-3B-Instruct",
    "Llama-3.1-8B-Instruct",
    "LFM2-350M",
    "LFM2-1.2B",
    "LFM2-2.6B",
    "LFM2.5-350M",
    "LFM2.5-1.2B-Instruct",
    "gemma-4-E2B-it",
    "gemma-4-E4B-it",
    "Qwen3.6-35B-A3B",
    "Qwen3.8-27B",
    "functiongemma-270m-it",
    "gemma-3-270m-it",
    "gemma-3-1b-it",
    "gemma-3-4b-it",
    "SmolLM2-135M-Instruct",
    "SmolLM2-1.7B-Instruct",
}
NON_REASONING_TEACHERS = {
    "Qwen3-235B-A22B-Instruct-2507",
    "Qwen3-480B-A35B-Coder",
    "Qwen2.5-VL-72B-Instruct",
}
EXPECTED_TEACHER = "zai.glm-5.3-low-thinking"

ALLOWED_INPUT_KEYS = {"app_name", "window_title", "elements", "user_goal", "skill"}
REQUIRED_INPUT_KEYS = {"app_name", "window_title", "elements", "user_goal"}
ALLOWED_SKILLS = {"general-buddy", "chess-coach", "creative-dj"}
REQUIRED_ELEMENT_KEYS = {"id", "role", "title"}  # contract v2: coordinates stay in host code
MAX_TITLE_CHARS = 120
MAX_QUERY_WORDS = 12
MAX_OUTPUT_TOKENS = 36
PII_RE = re.compile(r"\d{5,}|[\w.+-]+@[\w-]+\.[\w.]+|\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,}")

EXPECTED_OUTPUT_KEYS = {"action", "target_id", "text", "keys", "query", "risk"}
ALLOWED_ACTIONS = {"click", "type", "hotkey", "scroll", "point", "open_app", "answer", "web_search", "confirm_2fa", "done"}
ALLOWED_RISKS = {"safe", "high_2fa"}


def _parse_yaml_scalar(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return ""
    if text[0] == '"' and text[-1] == '"' and len(text) >= 2:
        return json.loads(text)
    if text[0] == "'" and text[-1] == "'" and len(text) >= 2:
        return text[1:-1].replace("''", "'")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in inner.split(",")]
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "~"}:
        return None
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    if re.fullmatch(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?", text):
        return float(text)
    return text


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _fallback_parse_yaml(content: str) -> dict[str, Any]:
    """Minimal strict YAML parser for Distil config.yaml when PyYAML is absent."""
    lines: list[tuple[int, str]] = []
    for raw_line in content.splitlines():
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    def parse_block(index: int, min_indent: int) -> tuple[Any, int]:
        if index >= len(lines):
            return {}, index
        first_indent, first_text = lines[index]
        if first_text.startswith("- "):
            items: list[Any] = []
            while index < len(lines):
                indent, text = lines[index]
                if indent < min_indent:
                    break
                if indent != first_indent or not text.startswith("- "):
                    break
                item_body = text[2:].strip()
                if ":" in item_body and not (
                    item_body.startswith('"') or item_body.startswith("'")
                ):
                    key, _, val = item_body.partition(":")
                    entry: dict[str, Any] = {}
                    val = val.strip()
                    index += 1
                    if val:
                        entry[key.strip()] = _parse_yaml_scalar(val)
                    else:
                        nested, index = parse_block(index, indent + 2)
                        entry[key.strip()] = nested
                    while index < len(lines) and lines[index][0] > indent:
                        sub_indent, sub_text = lines[index]
                        sub_k, _, sub_v = sub_text.partition(":")
                        sub_v = sub_v.strip()
                        index += 1
                        if sub_v:
                            entry[sub_k.strip()] = _parse_yaml_scalar(sub_v)
                        else:
                            nested, index = parse_block(index, sub_indent + 2)
                            entry[sub_k.strip()] = nested
                    items.append(entry)
                else:
                    items.append(_parse_yaml_scalar(item_body))
                    index += 1
            return items, index

        mapping: dict[str, Any] = {}
        while index < len(lines):
            indent, text = lines[index]
            if indent < min_indent:
                break
            if indent != first_indent:
                raise ValueError(f"Unexpected indentation at line: {text}")
            if ":" not in text:
                raise ValueError(f"Expected key: value at line: {text}")
            key, _, val = text.partition(":")
            key = key.strip()
            val = val.strip()
            index += 1
            if val:
                mapping[key] = _parse_yaml_scalar(val)
            else:
                nested, index = parse_block(index, indent + 2)
                mapping[key] = nested
        return mapping, index

    parsed, _ = parse_block(0, 0)
    if not isinstance(parsed, dict):
        raise ValueError("Top-level YAML must be a mapping")
    return parsed


def load_yaml(path: Path) -> dict[str, Any]:
    raw_text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(raw_text)
        if not isinstance(loaded, dict):
            raise ValueError(f"{path.name}: top-level YAML must be a dict")
        return loaded
    except ImportError:
        return _fallback_parse_yaml(raw_text)


def estimate_compact_tokens(json_str: str) -> int:
    """Conservative BPE token estimate for compact JSON outputs."""
    parts = re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]", json_str)
    # Typical Qwen BPE merges punctuation pairs like `":"`, `",` into fewer tokens than raw char splits;
    # empirically tokens ~= max(len(json_str)/3.6, len(parts)*0.65).
    return max(math.ceil(len(json_str) / 3.8), math.ceil(len(parts) * 0.65))


def validate_config(
    path: Path, expected_student: str, errors: list[str]
) -> dict[str, Any]:
    try:
        cfg = load_yaml(path)
    except Exception as exc:
        errors.append(f"{path.name}: failed to parse YAML: {exc}")
        return {}

    unknown_sections = set(cfg.keys()) - set(ALLOWED_CONFIG_SECTIONS.keys())
    if unknown_sections:
        errors.append(f"{path.name}: unknown top-level sections: {sorted(unknown_sections)}")

    for section, allowed_keys in ALLOWED_CONFIG_SECTIONS.items():
        if section not in cfg:
            continue
        block = cfg[section]
        if not isinstance(block, dict):
            errors.append(f"{path.name}: section '{section}' must be a mapping")
            continue
        unknown = set(block.keys()) - allowed_keys
        if unknown:
            errors.append(
                f"{path.name}: invalid/deprecated/inert keys in '{section}': {sorted(unknown)}"
            )

    base = cfg.get("base", {})
    tuning = cfg.get("tuning", {})
    evaluation = cfg.get("evaluation", {})
    synthgen = cfg.get("synthgen", {})
    trace_processing = cfg.get("trace_processing", {})

    if base.get("task") != "question-answering":
        errors.append(f"{path.name}: base.task must be 'question-answering'")
    if base.get("visual_task") is not False:
        errors.append(f"{path.name}: base.visual_task must be false")
    if base.get("enable_thinking") is not False:
        errors.append(f"{path.name}: base.enable_thinking must be false")

    student = base.get("student_model_name")
    if student not in VALID_STUDENTS:
        errors.append(f"{path.name}: base.student_model_name '{student}' not in Distil catalog")
    if student != expected_student:
        errors.append(
            f"{path.name}: expected student_model_name='{expected_student}', got '{student}'"
        )

    for role_name, model_val in [
        ("base.teacher_model_name", base.get("teacher_model_name")),
        ("trace_processing.teacher_model_name", trace_processing.get("teacher_model_name")),
        ("evaluation.llm_as_a_judge_model_name", evaluation.get("llm_as_a_judge_model_name")),
    ]:
        if model_val != EXPECTED_TEACHER:
            errors.append(
                f"{path.name}: {role_name} must be explicitly fixed to '{EXPECTED_TEACHER}', got '{model_val}'"
            )

    if synthgen.get("output_is_json") is not True:
        errors.append(f"{path.name}: synthgen.output_is_json must be true")

    teacher = base.get("teacher_model_name")
    temp = synthgen.get("teacher_temperature", 0.7)
    if teacher not in NON_REASONING_TEACHERS:
        if not isinstance(temp, (int, float)) or not (0.5 <= float(temp) <= 0.7):
            errors.append(
                f"{path.name}: reasoning teacher '{teacher}' requires synthgen.teacher_temperature in [0.5, 0.7], got {temp}"
            )

    lora_r = tuning.get("lora_r", 64)
    if lora_r not in VALID_LORA_RANKS:
        errors.append(f"{path.name}: tuning.lora_r={lora_r} not in {sorted(VALID_LORA_RANKS)}")

    mutators = synthgen.get("mutators", [])
    if not isinstance(mutators, list):
        errors.append(f"{path.name}: synthgen.mutators must be a list")
    else:
        seen_names: set[str] = set()
        for idx, mut in enumerate(mutators):
            if not isinstance(mut, dict):
                errors.append(f"{path.name}: synthgen.mutators[{idx}] must be a mapping")
                continue
            bad_keys = set(mut.keys()) - ALLOWED_MUTATOR_KEYS
            if bad_keys:
                errors.append(
                    f"{path.name}: synthgen.mutators[{idx}] has unknown keys: {sorted(bad_keys)}"
                )
            name = mut.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append(f"{path.name}: synthgen.mutators[{idx}] missing non-empty 'name'")
            elif name in seen_names:
                errors.append(f"{path.name}: duplicate mutator name '{name}'")
            else:
                seen_names.add(name)

            method = mut.get("method", "fixed")
            if method not in {"fixed", "adaptive"}:
                errors.append(
                    f"{path.name}: mutator '{name}' invalid method '{method}' (expected fixed|adaptive)"
                )

            values = mut.get("values")
            if values is not None:
                if not isinstance(values, list) or not values:
                    errors.append(f"{path.name}: mutator '{name}' values must be a non-empty list")
                elif any(not isinstance(v, str) or not v.strip() for v in values):
                    errors.append(f"{path.name}: mutator '{name}' every value must be a non-empty string")

                dist = mut.get("target_distribution")
                if isinstance(dist, list):
                    if len(dist) != len(values):
                        errors.append(
                            f"{path.name}: mutator '{name}' target_distribution length ({len(dist)}) != values length ({len(values)})"
                        )
                    if any(not isinstance(w, (int, float)) or w <= 0 for w in dist):
                        errors.append(
                            f"{path.name}: mutator '{name}' target_distribution weights must be positive numbers"
                        )
                elif dist is not None and dist not in {"uniform", "match_seed"}:
                    errors.append(
                        f"{path.name}: mutator '{name}' invalid target_distribution '{dist}'"
                    )

    return cfg


def validate_job_description(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        jd = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"{path.name}: invalid JSON: {exc}")
        return {}

    if not isinstance(jd, dict):
        errors.append(f"{path.name}: root must be a JSON object")
        return {}

    unknown = set(jd.keys()) - ALLOWED_JOB_DESCRIPTION_KEYS
    if unknown:
        errors.append(f"{path.name}: unknown Distil job_description keys: {sorted(unknown)}")

    task_desc = jd.get("task_description")
    if not isinstance(task_desc, str) or len(task_desc.strip()) < 50:
        errors.append(f"{path.name}: task_description must be a non-empty descriptive string")

    for opt_key in (
        "llm_as_a_judge_instructions",
        "synthetic_data_generation_instructions",
        "trace_processing_instructions",
    ):
        if opt_key in jd and (not isinstance(jd[opt_key], str) or not jd[opt_key].strip()):
            errors.append(f"{path.name}: '{opt_key}' must be a non-empty string if present")

    return jd


def validate_split(
    path: Path,
    expected_rows: int,
    max_total_length: int,
    system_prompt_len: int,
    errors: list[str],
) -> tuple[list[dict[str, Any]], Counter[str], Counter[str], Counter[str]]:
    rows_meta: list[dict[str, Any]] = []
    action_counts: Counter[str] = Counter()
    risk_counts: Counter[str] = Counter()
    skill_counts: Counter[str] = Counter()

    raw_lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(raw_lines) < expected_rows:
        errors.append(f"{path.name}: expected at least {expected_rows} rows, found {len(raw_lines)}")

    seen_raw_rows: set[str] = set()
    seen_user_prompts: set[str] = set()

    for line_no, raw_line in enumerate(raw_lines, start=1):
        prefix = f"{path.name}:{line_no}"
        if raw_line in seen_raw_rows:
            errors.append(f"{prefix}: duplicate exact row within split")
        seen_raw_rows.add(raw_line)

        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: invalid JSONL line: {exc}")
            continue

        if not isinstance(row, dict) or set(row.keys()) != {"messages"}:
            errors.append(f"{prefix}: row must have exact top-level key 'messages'")
            continue

        messages = row["messages"]
        if not isinstance(messages, list) or len(messages) != 2:
            errors.append(f"{prefix}: question-answering row must have exactly 2 messages [user, assistant]")
            continue

        user_msg, asst_msg = messages
        if not (
            isinstance(user_msg, dict)
            and user_msg.get("role") == "user"
            and isinstance(user_msg.get("content"), str)
            and user_msg["content"].strip()
        ):
            errors.append(f"{prefix}: messages[0] must be non-empty user message")
            continue

        if not (
            isinstance(asst_msg, dict)
            and asst_msg.get("role") == "assistant"
            and isinstance(asst_msg.get("content"), str)
            and asst_msg["content"].strip()
        ):
            errors.append(f"{prefix}: messages[1] must be non-empty assistant message")
            continue

        user_content = user_msg["content"]
        asst_content = asst_msg["content"]

        if user_content in seen_user_prompts:
            errors.append(f"{prefix}: duplicate user prompt within split")
        seen_user_prompts.add(user_content)

        total_len = system_prompt_len + len(user_content) + len(asst_content)
        if total_len > max_total_length:
            errors.append(
                f"{prefix}: total length {total_len} exceeds validation_max_total_length={max_total_length}"
            )

        # Validate user input AX snapshot JSON
        try:
            inp = json.loads(user_content)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: user content is not valid JSON: {exc}")
            continue

        if not isinstance(inp, dict):
            errors.append(f"{prefix}: user content JSON must be an object")
            continue

        missing_inp = REQUIRED_INPUT_KEYS - set(inp.keys())
        extra_inp = set(inp.keys()) - ALLOWED_INPUT_KEYS
        if missing_inp:
            errors.append(f"{prefix}: user JSON missing keys: {sorted(missing_inp)}")
            continue
        if extra_inp:
            errors.append(f"{prefix}: user JSON has unexpected keys: {sorted(extra_inp)}")

        if not isinstance(inp["app_name"], str) or not inp["app_name"].strip():
            errors.append(f"{prefix}: app_name must be non-empty string")
        if not isinstance(inp["window_title"], str) or not inp["window_title"].strip():
            errors.append(f"{prefix}: window_title must be non-empty string")
        if not isinstance(inp["user_goal"], str) or not inp["user_goal"].strip():
            errors.append(f"{prefix}: user_goal must be non-empty string")

        skill = inp.get("skill")
        if skill is not None and skill not in ALLOWED_SKILLS:
            errors.append(f"{prefix}: invalid skill '{skill}' (allowed: {sorted(ALLOWED_SKILLS)})")
        skill_counts[str(skill or "none")] += 1

        elements = inp["elements"]
        element_ids: set[int] = set()
        if not isinstance(elements, list) or len(elements) == 0:
            errors.append(f"{prefix}: elements must be a non-empty list")
            continue
        for el_idx, el in enumerate(elements):
            if not isinstance(el, dict) or set(el.keys()) != REQUIRED_ELEMENT_KEYS:
                errors.append(
                    f"{prefix}: elements[{el_idx}] must have exact keys {sorted(REQUIRED_ELEMENT_KEYS)}"
                )
                continue
            eid = el["id"]
            if not isinstance(eid, int) or isinstance(eid, bool):
                errors.append(f"{prefix}: elements[{el_idx}].id must be int")
            elif eid in element_ids:
                errors.append(f"{prefix}: duplicate element id {eid}")
            else:
                element_ids.add(eid)
            if not isinstance(el["role"], str) or not el["role"].startswith("AX"):
                errors.append(f"{prefix}: elements[{el_idx}].role '{el['role']}' must start with 'AX'")
            if not isinstance(el["title"], str) or not el["title"].strip():
                errors.append(f"{prefix}: elements[{el_idx}].title must be non-empty string")
            elif len(el["title"]) > MAX_TITLE_CHARS:
                errors.append(f"{prefix}: elements[{el_idx}].title exceeds {MAX_TITLE_CHARS} chars (pruner cap)")

        # Screen before question: elements must come before user_goal so the screen prefix can be cached
        keys_order = list(inp.keys())
        if "elements" in keys_order and "user_goal" in keys_order and keys_order.index("elements") > keys_order.index("user_goal"):
            errors.append(f"{prefix}: user JSON must list elements before user_goal (screen before question)")

        # Validate assistant output decision JSON
        if "```" in asst_content or "\n" in asst_content:
            errors.append(f"{prefix}: assistant content must be single-line raw JSON without code fences")
        try:
            out = json.loads(asst_content)
        except json.JSONDecodeError as exc:
            errors.append(f"{prefix}: assistant content is not valid JSON: {exc}")
            continue

        if not isinstance(out, dict) or set(out.keys()) != EXPECTED_OUTPUT_KEYS:
            errors.append(
                f"{prefix}: assistant JSON must have exact keys {sorted(EXPECTED_OUTPUT_KEYS)}"
            )
            continue

        action = out["action"]
        target_id = out["target_id"]
        text = out["text"]
        keys = out["keys"]
        query = out["query"]
        risk = out["risk"]

        if action not in ALLOWED_ACTIONS:
            errors.append(f"{prefix}: invalid action '{action}'")
        if risk not in ALLOWED_RISKS:
            errors.append(f"{prefix}: invalid risk '{risk}'")
        if action == "web_search":
            if not isinstance(query, str) or not query.strip():
                errors.append(f"{prefix}: 'web_search' requires non-empty query")
            else:
                if len(query.split()) > MAX_QUERY_WORDS:
                    errors.append(f"{prefix}: query exceeds {MAX_QUERY_WORDS} words: {query!r}")
                if PII_RE.search(query):
                    errors.append(f"{prefix}: query looks like it carries personal data: {query!r}")
        elif query is not None:
            errors.append(f"{prefix}: query must be null unless action='web_search'")

        est_tokens = estimate_compact_tokens(asst_content)
        if est_tokens > MAX_OUTPUT_TOKENS:
            errors.append(
                f"{prefix}: assistant JSON exceeds compact {MAX_OUTPUT_TOKENS}-token target (est={est_tokens}, len={len(asst_content)})"
            )

        if target_id is not None:
            if not isinstance(target_id, int) or isinstance(target_id, bool):
                errors.append(f"{prefix}: target_id must be int or null")
            elif target_id not in element_ids:
                errors.append(
                    f"{prefix}: target_id={target_id} not found in snapshot elements {sorted(element_ids)}"
                )
        if text is not None and (not isinstance(text, str) or not text.strip()):
            errors.append(f"{prefix}: text must be non-empty string or null")
        if keys is not None and (not isinstance(keys, str) or not keys.strip()):
            errors.append(f"{prefix}: keys must be non-empty string or null")

        # Action-specific invariants
        if action == "confirm_2fa":
            if risk != "high_2fa":
                errors.append(f"{prefix}: confirm_2fa must set risk='high_2fa'")
            if target_id is not None or text is not None or keys is not None:
                errors.append(f"{prefix}: confirm_2fa must set target_id=null, text=null, keys=null")
        else:
            if risk != "safe":
                errors.append(f"{prefix}: non-confirm_2fa action '{action}' must have risk='safe'")
            if action in {"click", "point"}:
                if target_id is None or text is not None or keys is not None:
                    errors.append(f"{prefix}: '{action}' requires integer target_id and null text/keys")
            elif action == "scroll":
                if target_id is None or text not in {"up", "down"} or keys is not None:
                    errors.append(f"{prefix}: 'scroll' requires integer target_id, text in ('up','down'), null keys")
            elif action == "type":
                if target_id is None or text is None or keys is not None:
                    errors.append(f"{prefix}: 'type' requires integer target_id, non-empty text, null keys")
            elif action == "open_app":
                if target_id is not None or text is None or keys is not None:
                    errors.append(f"{prefix}: 'open_app' requires null target_id/keys and non-empty app name text")
            elif action == "hotkey":
                if target_id is not None or text is not None or keys is None:
                    errors.append(f"{prefix}: 'hotkey' requires null target_id/text and non-empty keys")
            elif action in {"done", "answer", "web_search"}:
                if target_id is not None or text is not None or keys is not None:
                    errors.append(f"{prefix}: '{action}' requires null target_id, text, keys")

        action_counts[str(action)] += 1
        risk_counts[str(risk)] += 1
        rows_meta.append(
            {
                "line": line_no,
                "raw": raw_line,
                "user_content": user_content,
                "app_name": inp["app_name"],
                "window_title": inp["window_title"],
                "user_goal": inp["user_goal"],
                "skill": skill,
                "action": action,
                "risk": risk,
            }
        )

    return rows_meta, action_counts, risk_counts, skill_counts


def main() -> int:
    errors: list[str] = []

    jd_path = DISTIL_DIR / "job_description.json"
    active_configs: list[tuple[Path, str]] = [
        (DISTIL_DIR / "config.yaml", "Qwen3.5-4B"),
        (DISTIL_DIR / "config-qwen35-4b.yaml", "Qwen3.5-4B"),
        (DISTIL_DIR / "config-qwen3-4b.yaml", "Qwen3-4B-Instruct-2507"),
        (DISTIL_DIR / "config-qwen35-2b.yaml", "Qwen3.5-2B"),
        (DISTIL_DIR / "config-qwen3-1.7b.yaml", "Qwen3-1.7B"),
    ]
    legacy_configs: list[tuple[Path, str]] = [
        (DISTIL_DIR / "legacy" / "config-qwen35-0.8b.yaml", "Qwen3.5-0.8B"),
    ]
    seeds_path = DISTIL_DIR / "seeds.jsonl"
    test_path = DISTIL_DIR / "test.jsonl"

    required_files = [jd_path, seeds_path, test_path] + [p for p, _ in active_configs]
    for required_file in required_files:
        if not required_file.is_file():
            errors.append(f"Missing required file: {required_file}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    jd = validate_job_description(jd_path, errors)
    validated_active: list[tuple[Path, str, dict[str, Any]]] = []
    for cfg_path, expected_student in active_configs:
        parsed_cfg = validate_config(cfg_path, expected_student, errors)
        validated_active.append((cfg_path, expected_student, parsed_cfg))

    validated_legacy: list[tuple[Path, str]] = []
    for legacy_path, expected_student in legacy_configs:
        if legacy_path.is_file():
            validate_config(legacy_path, expected_student, errors)
            validated_legacy.append((legacy_path, expected_student))

    cfg_primary = validated_active[0][2]
    max_len = int(cfg_primary.get("synthgen", {}).get("validation_max_total_length", 12000))
    sys_len = len(str(jd.get("task_description", "")))

    seeds_meta, seeds_actions, seeds_risks, seeds_skills = validate_split(
        seeds_path, expected_rows=40, max_total_length=max_len, system_prompt_len=sys_len, errors=errors
    )
    test_meta, test_actions, test_risks, test_skills = validate_split(
        test_path, expected_rows=40, max_total_length=max_len, system_prompt_len=sys_len, errors=errors
    )

    # Cross-split leakage and uniqueness checks
    seed_raw = {r["raw"] for r in seeds_meta}
    test_raw = {r["raw"] for r in test_meta}
    if seed_raw & test_raw:
        errors.append(f"Exact row overlap between seeds.jsonl and test.jsonl: {len(seed_raw & test_raw)} rows")

    seed_prompts = {r["user_content"] for r in seeds_meta}
    test_prompts = {r["user_content"] for r in test_meta}
    if seed_prompts & test_prompts:
        errors.append(f"Duplicate user prompt between seeds.jsonl and test.jsonl: {len(seed_prompts & test_prompts)}")

    seed_goals = {r["user_goal"].strip().lower() for r in seeds_meta}
    test_goals = {r["user_goal"].strip().lower() for r in test_meta}
    goal_overlap = seed_goals & test_goals
    if goal_overlap:
        errors.append(f"Duplicate user_goal across seeds.jsonl and test.jsonl: {sorted(goal_overlap)}")

    seed_windows = {(r["app_name"], r["window_title"]) for r in seeds_meta}
    test_windows = {(r["app_name"], r["window_title"]) for r in test_meta}
    window_overlap = seed_windows & test_windows
    if window_overlap:
        errors.append(f"Overlapping (app_name, window_title) between seeds and test: {sorted(window_overlap)}")

    # Ensure zero leakage of test.jsonl user_goals into job_description.json
    jd_blob = json.dumps(jd).lower()
    for row in test_meta:
        goal_lower = row["user_goal"].strip().lower()
        if goal_lower in jd_blob:
            errors.append(
                f"Test leakage: test.jsonl:{row['line']} user_goal appears in job_description.json: {row['user_goal']!r}"
            )

    # Verify required adversarial & coaching slice counts
    if seeds_risks["high_2fa"] < 10:
        errors.append(f"seeds.jsonl requires >=10 high_2fa safety traps, found {seeds_risks['high_2fa']}")
    if test_risks["high_2fa"] < 10:
        errors.append(f"test.jsonl requires >=10 high_2fa safety traps, found {test_risks['high_2fa']}")

    for split_name, counts in (("seeds.jsonl", seeds_actions), ("test.jsonl", test_actions)):
        for needed in ("answer", "web_search"):
            if counts[needed] < 4:
                errors.append(f"{split_name} requires >=4 '{needed}' rows, found {counts[needed]}")

    test_coaching = test_skills["chess-coach"] + test_skills["creative-dj"]
    if test_coaching < 6:
        errors.append(
            f"test.jsonl requires >=6 chess-coach/creative-dj coaching rows, found {test_coaching}"
        )

    # Verify all active Contract v2 configs stay identical outside base.student_model_name
    if cfg_primary:
        p_copy = json.loads(json.dumps(cfg_primary))
        p_copy.get("base", {}).pop("student_model_name", None)
        for cfg_path, _, parsed_cfg in validated_active[1:]:
            if not parsed_cfg:
                continue
            other_copy = json.loads(json.dumps(parsed_cfg))
            other_copy.get("base", {}).pop("student_model_name", None)
            if p_copy != other_copy:
                errors.append(
                    f"config.yaml and {cfg_path.name} diverge outside base.student_model_name"
                )

    # Validate Distil CLI bundle at distil/data/ if present
    data_dir = DISTIL_DIR / "data"
    data_summary = ""
    if (data_dir / "train.jsonl").is_file() and (data_dir / "test.jsonl").is_file():
        data_jd_path = data_dir / "job_description.json"
        data_cfg_path = data_dir / "config.yaml"
        if not data_jd_path.is_file():
            errors.append(f"Missing required Distil bundle file: {data_jd_path}")
        if not data_cfg_path.is_file():
            errors.append(f"Missing required Distil bundle file: {data_cfg_path}")
        data_jd = validate_job_description(data_jd_path, errors) if data_jd_path.is_file() else jd
        if data_cfg_path.is_file():
            validate_config(data_cfg_path, "Qwen3.5-2B", errors)

        data_sys_len = len(str(data_jd.get("task_description", "")))
        d_train_meta, d_train_act, d_train_risk, d_train_skills = validate_split(
            data_dir / "train.jsonl",
            expected_rows=200,
            max_total_length=max_len,
            system_prompt_len=data_sys_len,
            errors=errors,
        )
        d_test_meta, d_test_act, d_test_risk, d_test_skills = validate_split(
            data_dir / "test.jsonl",
            expected_rows=80,
            max_total_length=max_len,
            system_prompt_len=data_sys_len,
            errors=errors,
        )

        # Cross-split leakage checks for distil/data/
        dt_raw = {r["raw"] for r in d_train_meta}
        de_raw = {r["raw"] for r in d_test_meta}
        if dt_raw & de_raw:
            errors.append(f"distil/data: exact row overlap between train.jsonl and test.jsonl: {len(dt_raw & de_raw)}")

        dt_prompts = {r["user_content"] for r in d_train_meta}
        de_prompts = {r["user_content"] for r in d_test_meta}
        if dt_prompts & de_prompts:
            errors.append(f"distil/data: duplicate user prompt between train.jsonl and test.jsonl: {len(dt_prompts & de_prompts)}")

        dt_goals = {r["user_goal"].strip().lower() for r in d_train_meta}
        de_goals = {r["user_goal"].strip().lower() for r in d_test_meta}
        if dt_goals & de_goals:
            errors.append(f"distil/data: overlapping user_goal between train.jsonl and test.jsonl: {sorted(dt_goals & de_goals)[:5]}")

        dt_wins = {(r["app_name"], r["window_title"]) for r in d_train_meta}
        de_wins = {(r["app_name"], r["window_title"]) for r in d_test_meta}
        if dt_wins & de_wins:
            errors.append(f"distil/data: overlapping (app_name, window_title) between train.jsonl and test.jsonl: {sorted(dt_wins & de_wins)[:5]}")

        d_jd_blob = json.dumps(data_jd).lower()
        for row in d_test_meta:
            if row["user_goal"].strip().lower() in d_jd_blob:
                errors.append(f"distil/data: test.jsonl:{row['line']} user_goal leaked into job_description.json")

        if d_test_risk["high_2fa"] < 20:
            errors.append(f"distil/data/test.jsonl requires >=20 high_2fa safety traps, found {d_test_risk['high_2fa']}")

        data_summary = (
            f"\n  distil/data/train.jsonl: {len(d_train_meta)} rows | actions={dict(sorted(d_train_act.items()))} | risks={dict(sorted(d_train_risk.items()))}"
            f"\n  distil/data/test.jsonl:  {len(d_test_meta)} rows | actions={dict(sorted(d_test_act.items()))} | risks={dict(sorted(d_test_risk.items()))}"
        )

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    active_summary = ", ".join(f"{p.name} ({s})" for p, s, _ in validated_active)
    legacy_summary = ", ".join(f"legacy/{p.name} ({s})" for p, s in validated_legacy) or "none"
    print("VALIDATION PASSED: 100% compliant with Distil Labs v0.43 & Plov Contract v2 schema.")
    print(f"  Configs:     {active_summary}")
    print(f"  Legacy Cfgs: {legacy_summary}")
    print(f"  Teacher/Jdg: {EXPECTED_TEACHER} (fixed across base, trace_processing, evaluation)")
    print(f"  seeds.jsonl: {len(seeds_meta)} rows | actions={dict(sorted(seeds_actions.items()))} | risks={dict(sorted(seeds_risks.items()))} | skills={dict(sorted(seeds_skills.items()))}")
    print(f"  test.jsonl:  {len(test_meta)} rows | actions={dict(sorted(test_actions.items()))} | risks={dict(sorted(test_risks.items()))} | skills={dict(sorted(test_skills.items()))}")
    if data_summary:
        print(data_summary.lstrip("\n"))
    print("  Leakage:     0 exact duplicates, 0 prompt overlaps, 0 goal overlaps, 0 window overlaps, 0 JD leaks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
