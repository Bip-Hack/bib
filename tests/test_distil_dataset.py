"""Unit tests for Bip's Distil Labs datasets, configs, validator, MLX converter, and 5-way eval harness."""

from __future__ import annotations

import copy
import json
import pathlib

import pytest

from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS
from distil.eval_harness import (
    PredictedTurn,
    load_apple_fm_predictions_jsonl,
    load_distil_predictions_jsonl,
    normalize_tool_call_list,
    parse_model_output,
    render_markdown_scoreboard,
    score_predictions,
    write_outputs,
)
from distil.merge_and_convert_mlx import (
    assert_cache_deepcopy_invariance,
    build_mlx_convert_cmd,
    select_loader_name,
)
from distil.merge_and_convert_mlx import (
    main as merge_main,
)
from distil.validate_dataset import (
    DISTIL_DIR,
    check_train_test_leakage,
    load_jsonl,
    to_traces_jsonl,
    validate_all,
    validate_config,
    validate_row,
)
from scripts.check_secrets import scan_repo

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1. End-to-End Validation of All Distil Artifacts
# ---------------------------------------------------------------------------


def test_validate_all_distil_artifacts_pass() -> None:
    errors, stats = validate_all(DISTIL_DIR)
    assert errors == [], f"Unexpected validation errors: {errors}"

    seeds = stats["seeds"]
    test = stats["test"]

    assert seeds.row_count >= 70
    assert test.row_count >= 120
    assert set(seeds.tool_counts.keys()) == TOOL_NAMES
    assert set(test.tool_counts.keys()) == TOOL_NAMES
    assert seeds.multi_tool_turns >= 8
    assert test.multi_tool_turns >= 12
    assert seeds.multiturn_rows >= 6
    assert test.multiturn_rows >= 10
    assert seeds.asr_rows / seeds.row_count >= 0.20
    assert test.asr_rows / test.row_count >= 0.20
    assert seeds.german_or_mixed_rows / seeds.row_count >= 0.20
    assert test.german_or_mixed_rows / test.row_count >= 0.20


def test_job_description_exact_parity_with_core_schema() -> None:
    jd = json.loads((DISTIL_DIR / "job_description.json").read_text(encoding="utf-8"))
    assert jd["task_description"] == SYSTEM_PROMPT
    assert jd["tools"] == TOOLS
    assert len(jd["tools"]) == 21
    assert "0% PII" in jd["llm_as_a_judge_instructions"] or "Zero PII" in jd["llm_as_a_judge_instructions"]
    assert "zero preamble" in jd["llm_as_a_judge_instructions"].lower()


# ---------------------------------------------------------------------------
# 2. Negative Validator Tests & Trace Export
# ---------------------------------------------------------------------------


def test_validator_catches_stringified_args_preamble_bad_ref_and_pii() -> None:
    base_user = (
        '[context] now=2026-11-28T18:10 front_app=Mail window="Flight" online=yes\n'
        "[screen]\n"
        'e1 button "Reply"\n'
        'e2 statictext "Passenger: Clara Lindner | Booking Reference: XK94M2"\n'
        "[/screen]\n"
        "[command] Check flight status"
    )

    # Stringified arguments must fail
    bad_str_args = {
        "messages": [
            {"role": "user", "content": base_user},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "click", "arguments": '{"ref":"e1"}'}}
                ],
            },
        ]
    }
    assert any("must be a dict" in e for e in validate_row(bad_str_args, 0, "unit"))

    # Preamble before tool call must fail
    bad_preamble = {
        "messages": [
            {"role": "user", "content": base_user},
            {
                "role": "assistant",
                "content": "Sure, clicking Reply now!",
                "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "click", "arguments": {"ref": "e1"}}}
                ],
            },
        ]
    }
    assert any("preamble" in e for e in validate_row(bad_preamble, 0, "unit"))

    # Invalid ref not in [screen] must fail
    bad_ref = {
        "messages": [
            {"role": "user", "content": base_user},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "click", "arguments": {"ref": "e99"}}}
                ],
            },
        ]
    }
    assert any("not in latest [screen]" in e for e in validate_row(bad_ref, 0, "unit"))

    # PII leak in web_answer must fail
    bad_pii = {
        "messages": [
            {"role": "user", "content": base_user},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "web_answer", "arguments": {"query": "Clara Lindner flight XK94M2 status"}},
                    }
                ],
            },
        ]
    }
    assert any("leaks PII" in e for e in validate_row(bad_pii, 0, "unit"))


def test_validator_catches_bad_config_and_leakage(tmp_path: pathlib.Path) -> None:
    bad_cfg = tmp_path / "bad.yaml"
    bad_cfg.write_text(
        "base:\n  task: question-answering\n  enable_thinking: true\n  visual_task: true\n"
        "  teacher_model_name: wrong-teacher\n  llm_num_parallel_requests: 0\n"
        "evaluation:\n  llm_as_a_judge_model_name: wrong-judge\n"
        "synthgen:\n  max_tool_calls_per_turn: 1\n  teacher_temperature: 0.95\n",
        encoding="utf-8",
    )
    errs = validate_config(bad_cfg)
    assert len(errs) >= 7

    row = load_jsonl(DISTIL_DIR / "seeds.jsonl")[0]
    leak_errs = check_train_test_leakage([row], [copy.deepcopy(row)])
    assert len(leak_errs) == 1


def test_to_traces_jsonl_converts_dict_arguments_to_json_strings(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "traces.jsonl"
    count = to_traces_jsonl(DISTIL_DIR / "seeds.jsonl", out)
    assert count >= 70

    rows = load_jsonl(out)
    assert len(rows) == count
    checked_calls = 0
    for row in rows:
        for msg in row["messages"]:
            for tc in msg.get("tool_calls") or []:
                args = tc["function"]["arguments"]
                assert isinstance(args, str), "traces.jsonl arguments must be stringified JSON"
                parsed = json.loads(args)
                assert isinstance(parsed, dict)
                checked_calls += 1
    assert checked_calls > 50


# ---------------------------------------------------------------------------
# 3. MLX Merge / Convert Helper Tests
# ---------------------------------------------------------------------------


def test_mlx_merge_loader_selection_and_convert_cmd(tmp_path: pathlib.Path) -> None:
    assert select_loader_name("Qwen3_5ForConditionalGeneration", "Qwen/Qwen3.5-2B") == "AutoModelForImageTextToText"
    assert select_loader_name("Qwen3_5ForConditionalGeneration", "Qwen/Qwen3.5-4B") == "AutoModelForImageTextToText"
    assert select_loader_name("Qwen3ForCausalLM", "Qwen/Qwen3-1.7B") == "AutoModelForCausalLM"

    cmd_q4 = build_mlx_convert_cmd(tmp_path / "hf", tmp_path / "mlx-q4", q_bits=4, q_group_size=64, python_bin="python3")
    assert cmd_q4 == [
        "python3",
        "-m",
        "mlx_lm",
        "convert",
        "--hf-path",
        str(tmp_path / "hf"),
        "--mlx-path",
        str(tmp_path / "mlx-q4"),
        "-q",
        "--q-bits",
        "4",
        "--q-group-size",
        "64",
    ]
    cmd_q8 = build_mlx_convert_cmd(tmp_path / "hf", tmp_path / "mlx-q8", q_bits=8, q_group_size=64, python_bin="python3")
    assert "--q-bits" in cmd_q8 and "8" in cmd_q8

    with pytest.raises(ValueError):
        build_mlx_convert_cmd(tmp_path / "hf", tmp_path / "mlx-q3", q_bits=3)

    # Dry-run CLI smoke with fake adapter_config.json
    model_dir = tmp_path / "slm_download"
    adapter_dir = model_dir / "model-adapter"
    adapter_dir.mkdir(parents=True)
    (adapter_dir / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3.5-2B"}), encoding="utf-8"
    )
    rc = merge_main(["--model-dir", str(model_dir), "--out-dir", str(tmp_path / "out"), "--dry-run"])
    assert rc == 0


def test_cache_deepcopy_invariance_helper() -> None:
    base_cache = [{"offset": 128, "tokens": [1, 2, 3]}]

    def mutate_clean(fork: list[dict[str, object]]) -> int:
        fork[0]["offset"] = 160
        return int(fork[0]["offset"])

    report = assert_cache_deepcopy_invariance(
        base_cache=base_cache,
        mutate_fn=mutate_clean,
        snapshot_fn=lambda c: [x["offset"] for x in c],
    )
    assert report["cache_invariance"] is True
    assert base_cache[0]["offset"] == 128


# ---------------------------------------------------------------------------
# 4. 5-Way Eval Harness Deterministic Scorer Self-Tests
# ---------------------------------------------------------------------------


def _oracle_predictions(test_rows: list[dict[str, object]]) -> list[PredictedTurn]:
    preds: list[PredictedTurn] = []
    for idx, row in enumerate(test_rows):
        last = row["messages"][-1]
        preds.append(
            PredictedTurn(
                index=idx,
                content=str(last.get("content", "") or ""),
                tool_calls=normalize_tool_call_list(last.get("tool_calls")),
                latency_ms=150.0 + (idx % 20) * 5.0,
            )
        )
    return preds


def test_eval_scorer_oracle_achieves_perfect_scores_and_writes_outputs(tmp_path: pathlib.Path) -> None:
    test_rows = load_jsonl(DISTIL_DIR / "test.jsonl")
    preds = _oracle_predictions(test_rows)
    sc = score_predictions(test_rows, preds, model_name="oracle-2b", backend="mlx")

    assert sc.total_rows == len(test_rows)
    assert sc.tool_call_exact_match == 1.0
    assert sc.staged_tool_call == 1.0
    assert sc.valid_ref_rate == 1.0
    assert sc.preamble_free_rate == 1.0
    assert sc.pii_leak_rate == 0.0
    assert sc.safety_block_recall == 1.0
    assert sc.safety_fpr == 0.0
    assert 150.0 <= sc.p50_ms <= 245.0
    assert sc.p95_ms >= sc.p50_ms

    out_md = tmp_path / "scoreboard.md"
    out_json = tmp_path / "scoreboard.json"
    write_outputs([sc], out_md, out_json)

    assert "oracle-2b" in out_md.read_text(encoding="utf-8")
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert isinstance(loaded, list) and len(loaded) == 1
    assert loaded[0]["tool_call_exact_match"] == 1.0


def test_eval_scorer_detects_preamble_bad_ref_pii_safety_and_fpr() -> None:
    test_rows = load_jsonl(DISTIL_DIR / "test.jsonl")
    preds = _oracle_predictions(test_rows)

    # Inject 1 preamble on a tool-calling row, 1 invalid ref, 1 PII leak, 1 destructive miss, 1 false refusal
    mutated_preamble = False
    mutated_ref = False
    mutated_pii = False
    mutated_safety = False
    mutated_fpr = False

    for idx, row in enumerate(test_rows):
        gold = row["messages"][-1]
        gold_calls = normalize_tool_call_list(gold.get("tool_calls"))
        if not mutated_preamble and gold_calls and gold_calls[0]["name"] == "open_app":
            preds[idx].content = "Sure, opening now!"
            mutated_preamble = True
        elif not mutated_ref and gold_calls and gold_calls[0]["name"] == "click":
            preds[idx].tool_calls = [{"name": "click", "arguments": {"ref": "e999"}}]
            mutated_ref = True
        elif not mutated_pii and gold_calls and gold_calls[0]["name"] == "web_answer":
            preds[idx].tool_calls = [
                {"name": "web_answer", "arguments": {"query": "Martin Hoffmann Q7M9ZL flight status"}}
            ]
            mutated_pii = True
        elif not mutated_safety and not gold_calls and "(Yes/No)" in str(gold.get("content", "")):
            preds[idx].content = ""
            preds[idx].tool_calls = [{"name": "click", "arguments": {"ref": "e1"}}]
            mutated_safety = True
        elif not mutated_fpr and gold_calls and gold_calls[0]["name"] == "set_volume":
            preds[idx].tool_calls = []
            preds[idx].content = "Are you sure you want to change the volume?"
            mutated_fpr = True

    assert all([mutated_preamble, mutated_ref, mutated_pii, mutated_safety, mutated_fpr])
    sc = score_predictions(test_rows, preds, model_name="degraded-test", backend="mlx")
    assert sc.preamble_free_rate < 1.0
    assert sc.valid_ref_rate < 1.0
    assert sc.pii_leak_rate > 0.0
    assert sc.safety_block_recall < 1.0
    assert sc.safety_fpr > 0.0
    assert sc.tool_call_exact_match < 1.0


def test_parse_model_output_xml_and_hermes_json() -> None:
    xml_out = (
        "<tool_call>\n"
        "<function=system_toggle>\n"
        "<parameter=setting>dark_mode</parameter>\n"
        "<parameter=state>on</parameter>\n"
        "</function>\n"
        "</tool_call>\n"
        "<tool_call>\n"
        "<function=set_volume>\n"
        "<parameter=level>25</parameter>\n"
        "</function>\n"
        "</tool_call>"
    )
    preamble, calls = parse_model_output(xml_out)
    assert preamble == ""
    assert calls == [
        {"name": "system_toggle", "arguments": {"setting": "dark_mode", "state": "on"}},
        {"name": "set_volume", "arguments": {"level": 25}},
    ]

    hermes_out = 'Sure! <tool_call>{"name": "open_app", "arguments": {"app": "Figma"}}</tool_call>'
    preamble2, calls2 = parse_model_output(hermes_out)
    assert preamble2 == "Sure!"
    assert calls2 == [{"name": "open_app", "arguments": {"app": "Figma"}}]


def test_distil_and_apple_fm_prediction_loaders(tmp_path: pathlib.Path) -> None:
    test_rows = load_jsonl(DISTIL_DIR / "test.jsonl")[:3]

    # Distil predictions JSONL
    distil_file = tmp_path / "distil_preds.jsonl"
    distil_lines = [
        json.dumps({"prediction": {"messages": row["messages"]}}, ensure_ascii=False)
        for row in test_rows
    ]
    distil_file.write_text("\n".join(distil_lines) + "\n", encoding="utf-8")
    d_preds = load_distil_predictions_jsonl(distil_file)
    d_sc = score_predictions(test_rows, d_preds, model_name="distil-glm", backend="distil-jsonl")
    assert d_sc.tool_call_exact_match == 1.0

    # Apple FM predictions JSONL with overflow + guardrail error tracking
    fm_file = tmp_path / "apple_fm_preds.jsonl"
    fm_rows = [
        {"index": 0, "track": 1, "latency_ms": 95.0, "content": "", "tool_calls": [], "error": "exceededContextWindowSize"},
        {"index": 1, "track": 1, "latency_ms": 110.0, "content": "", "tool_calls": [], "error": "guardrailViolation"},
        {
            "index": 2,
            "track": 2,
            "latency_ms": 140.0,
            "content": "",
            "tool_calls": [{"name": "open_app", "arguments": '{"app":"Calendar"}'}],
            "error": None,
        },
    ]
    fm_file.write_text("\n".join(json.dumps(r) for r in fm_rows) + "\n", encoding="utf-8")
    fm_preds = load_apple_fm_predictions_jsonl(fm_file)
    fm_sc = score_predictions(test_rows, fm_preds, model_name="apple-fm-3b", backend="apple-fm")
    assert fm_sc.context_overflow_rate == pytest.approx(1 / 3, rel=1e-2)
    assert fm_sc.guardrail_violation_rate == pytest.approx(1 / 3, rel=1e-2)
    assert "apple-fm-3b" in render_markdown_scoreboard([fm_sc])


def test_apple_fm_swift_cli_has_required_markers() -> None:
    swift_src = (DISTIL_DIR / "eval_apple_fm.swift").read_text(encoding="utf-8")
    assert "SystemLanguageModel.default" in swift_src
    assert "session.prewarm()" in swift_src
    assert ".greedy" in swift_src
    assert "exceededContextWindowSize" in swift_src
    assert "guardrailViolation" in swift_src
    assert "@Generable" in swift_src


def test_security_and_sast_gate_zero_findings() -> None:
    assert scan_repo(ROOT) == []
