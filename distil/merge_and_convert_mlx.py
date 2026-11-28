#!/usr/bin/env python3
"""Merge a Distil Labs PEFT LoRA adapter and convert to quantized MLX (Q4 / Q8).

Designed for Apple Silicon (local Mac or remote M5 Ultra ai2/ai3):
  1. Detects architecture: uses AutoModelForImageTextToText(..., dtype=torch.bfloat16)
     for Qwen3.5 VLM checkpoints (Qwen3_5ForConditionalGeneration) and
     AutoModelForCausalLM(..., dtype=torch.bfloat16) for dense Qwen3-1.7B.
  2. Merges PEFT LoRA via PeftModel.from_pretrained(...).merge_and_unload().
  3. Saves merged HF safetensors + tokenizer + chat_template.jinja.
  4. Runs `mlx_lm convert` (-q --q-bits 4 / 8 --q-group-size 64) with shell=False.
  5. Verifies `enable_thinking=False` prompt invariance and `deepcopy(base_sys_cache)`
     prefix-cache invariance on the converted MLX checkpoint.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.tools_schema import SYSTEM_PROMPT, TOOLS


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


def select_loader_name(arch_name: str, base_model_name: str = "") -> str:
    """Choose the exact HF AutoModel class for merging a Distil Labs LoRA adapter.

    Qwen3.5 checkpoints use Qwen3_5ForConditionalGeneration (a VLM architecture whose
    LoRA targets model.language_model.*), so they MUST load via AutoModelForImageTextToText.
    Dense causal LMs such as Qwen3-1.7B (Qwen3ForCausalLM) load via AutoModelForCausalLM.
    """
    arch_low = arch_name.lower()
    model_low = base_model_name.lower()
    if arch_name.endswith("ForConditionalGeneration") or "qwen3.5" in model_low or "qwen3_5" in arch_low:
        return "AutoModelForImageTextToText"
    return "AutoModelForCausalLM"


def resolve_adapter_dir(model_dir: pathlib.Path) -> pathlib.Path:
    """Accept either an extracted `distil slm download` folder or the model-adapter dir itself."""
    safe_dir = _resolve_safe_read_path(model_dir)
    candidate = safe_dir / "model-adapter"
    if (candidate / "adapter_config.json").exists():
        return candidate
    if (safe_dir / "adapter_config.json").exists():
        return safe_dir
    raise FileNotFoundError(
        f"adapter_config.json not found in {safe_dir} or {candidate}"
    )


def read_base_model_name(adapter_dir: pathlib.Path, override: str | None = None) -> str:
    if override:
        return override
    safe_adapter = _resolve_safe_read_path(adapter_dir)
    cfg_path = _resolve_safe_read_path(safe_adapter / "adapter_config.json", (safe_adapter,))
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    base_name = cfg.get("base_model_name_or_path")
    if not isinstance(base_name, str) or not base_name.strip():
        raise ValueError(f"Missing base_model_name_or_path in {cfg_path}")
    return base_name


def build_mlx_convert_cmd(
    hf_dir: pathlib.Path,
    mlx_out_dir: pathlib.Path,
    q_bits: int,
    q_group_size: int = 64,
    python_bin: str | None = None,
) -> list[str]:
    """Construct safe argv list for `mlx_lm convert` (always executed with shell=False)."""
    if q_bits not in {4, 8}:
        raise ValueError(f"Supported q_bits are 4 or 8, got {q_bits}")
    if q_group_size not in {32, 64, 128}:
        raise ValueError(f"Unexpected q_group_size {q_group_size}")
    py = python_bin or sys.executable
    return [
        py,
        "-m",
        "mlx_lm",
        "convert",
        "--hf-path",
        str(hf_dir),
        "--mlx-path",
        str(mlx_out_dir),
        "-q",
        "--q-bits",
        str(q_bits),
        "--q-group-size",
        str(q_group_size),
    ]


def merge_peft_adapter(
    model_dir: pathlib.Path,
    merged_out_dir: pathlib.Path,
    base_model_override: str | None = None,
) -> tuple[pathlib.Path, str, str]:
    """Merge Distil Labs LoRA adapter into its base model in bfloat16 and save safetensors."""
    import torch
    from peft import PeftModel
    from transformers import (
        AutoConfig,
        AutoModelForCausalLM,
        AutoModelForImageTextToText,
        AutoTokenizer,
    )

    safe_merged_out = _resolve_safe_read_path(merged_out_dir)
    adapter_dir = resolve_adapter_dir(model_dir)
    base_name = read_base_model_name(adapter_dir, override=base_model_override)
    cfg = AutoConfig.from_pretrained(base_name)
    arch_name = (cfg.architectures or [""])[0]
    loader_name = select_loader_name(arch_name, base_name)
    loader = AutoModelForImageTextToText if loader_name == "AutoModelForImageTextToText" else AutoModelForCausalLM

    print(f"[merge] base={base_name} arch={arch_name} loader={loader_name}")
    base_model = loader.from_pretrained(base_name, dtype=torch.bfloat16)
    merged = PeftModel.from_pretrained(base_model, str(adapter_dir)).merge_and_unload()

    safe_merged_out.mkdir(parents=True, exist_ok=True)
    merged.save_pretrained(str(safe_merged_out), safe_serialization=True)

    tok_src = adapter_dir if (adapter_dir / "tokenizer_config.json").exists() else base_name
    tokenizer = AutoTokenizer.from_pretrained(str(tok_src))
    tokenizer.save_pretrained(str(safe_merged_out))

    chat_tpl = adapter_dir / "chat_template.jinja"
    if chat_tpl.exists():
        shutil.copy2(chat_tpl, safe_merged_out / "chat_template.jinja")

    print(f"[merge] saved merged HF checkpoint to {safe_merged_out}")
    return safe_merged_out, base_name, loader_name


def convert_to_mlx(
    merged_hf_dir: pathlib.Path,
    mlx_root_dir: pathlib.Path,
    bits_list: list[int],
    q_group_size: int = 64,
    dry_run: bool = False,
) -> dict[int, pathlib.Path]:
    """Convert merged HF checkpoint to quantized MLX checkpoints (e.g. 4-bit and 8-bit)."""
    safe_hf_dir = _resolve_safe_read_path(merged_hf_dir)
    safe_mlx_root = _resolve_safe_read_path(mlx_root_dir)
    outputs: dict[int, pathlib.Path] = {}
    for bits in bits_list:
        out_dir = _resolve_safe_read_path(safe_mlx_root / f"q{bits}-g{q_group_size}", (safe_mlx_root,))
        cmd = build_mlx_convert_cmd(
            hf_dir=safe_hf_dir,
            mlx_out_dir=out_dir,
            q_bits=bits,
            q_group_size=q_group_size,
        )
        print(f"[convert] q{bits}: {' '.join(cmd)}")
        if not dry_run:
            if out_dir.exists():
                shutil.rmtree(out_dir)
            subprocess.run(cmd, shell=False, check=True)
        outputs[bits] = out_dir
    return outputs


def assert_cache_deepcopy_invariance(
    base_cache: Any,
    mutate_fn: Callable[[Any], Any],
    snapshot_fn: Callable[[Any], Any],
) -> dict[str, Any]:
    """Verify `copy.deepcopy(base_cache)` leaves `base_cache` untouched and yields deterministic forks."""
    before = snapshot_fn(base_cache)
    fork_a = copy.deepcopy(base_cache)
    result_a = mutate_fn(fork_a)
    after_a = snapshot_fn(base_cache)
    if before != after_a:
        raise AssertionError("base_sys_cache mutated after fork A (deepcopy isolation broken)")

    fork_b = copy.deepcopy(base_cache)
    result_b = mutate_fn(fork_b)
    after_b = snapshot_fn(base_cache)
    if before != after_b:
        raise AssertionError("base_sys_cache mutated after fork B (deepcopy isolation broken)")
    if result_a != result_b:
        raise AssertionError(f"Non-deterministic output across deepcopy forks: {result_a!r} != {result_b!r}")

    return {
        "cache_invariance": True,
        "deterministic_replay": True,
        "base_snapshot": before,
    }


def _snapshot_mlx_cache(cache: list[Any]) -> list[int]:
    return [int(getattr(layer, "offset", 0)) for layer in cache]


def verify_mlx_checkpoint(mlx_model_dir: pathlib.Path) -> dict[str, Any]:
    """Verify `enable_thinking=False` and `deepcopy(base_sys_cache)` invariance on an MLX checkpoint."""
    import mlx.core as mx
    from mlx_lm import generate, load
    from mlx_lm.models.cache import make_prompt_cache
    from mlx_lm.sample_utils import make_sampler

    safe_mlx_dir = _resolve_safe_read_path(mlx_model_dir)
    model, tokenizer = load(str(safe_mlx_dir))
    base_messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    probe_user = (
        '[context] now=2026-11-28T18:10 front_app=Finder window="Documents" online=no\n'
        "[command] Turn on dark mode"
    )
    full_messages = base_messages + [{"role": "user", "content": probe_user}]

    # 1. Verify enable_thinking=False does not leave an unclosed <think> block at prompt tail
    prompt_no_think = tokenizer.apply_chat_template(
        full_messages,
        tools=TOOLS,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    tail_after_assistant = prompt_no_think.rsplit("<|im_start|>assistant", 1)[-1]
    if "<think>" in tail_after_assistant and "</think>" not in tail_after_assistant:
        raise AssertionError("enable_thinking=False still emitted an unclosed <think> tag at prompt tail")

    # 2. Prefill base_sys_cache on system+tools prefix, then assert deepcopy invariance.
    # Render [system, user] and split on `<|im_start|>user\n` because Qwen3.5's Jinja
    # template raises TemplateError ("No user query found") on system-only messages.
    user_marker = "<|im_start|>user\n"
    if user_marker in prompt_no_think:
        prefix_text = prompt_no_think.split(user_marker, 1)[0]
    else:
        prefix_text = tokenizer.apply_chat_template(
            base_messages,
            tools=TOOLS,
            tokenize=False,
            add_generation_prompt=False,
            enable_thinking=False,
        )
    prefix_tokens = mx.array([tokenizer.encode(prefix_text)])
    base_sys_cache = make_prompt_cache(model)
    model(prefix_tokens, cache=base_sys_cache)
    mx.eval([c.state for c in base_sys_cache if hasattr(c, "state")])

    suffix_text = prompt_no_think[len(prefix_text) :]
    greedy = make_sampler(temp=0.0)

    def _run_fork(fork_cache: Any) -> str:
        return generate(
            model,
            tokenizer,
            prompt=suffix_text,
            max_tokens=48,
            sampler=greedy,
            prompt_cache=fork_cache,
            verbose=False,
        )

    cache_report = assert_cache_deepcopy_invariance(
        base_cache=base_sys_cache,
        mutate_fn=_run_fork,
        snapshot_fn=_snapshot_mlx_cache,
    )
    cache_report["enable_thinking_false_verified"] = True
    cache_report["mlx_model_dir"] = str(mlx_model_dir)
    return cache_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Merge Distil Labs PEFT LoRA adapter and convert to MLX Q4/Q8."
    )
    parser.add_argument(
        "--model-dir",
        type=pathlib.Path,
        required=True,
        help="Extracted `distil slm download` directory (containing model-adapter/)",
    )
    parser.add_argument(
        "--out-dir",
        type=pathlib.Path,
        required=True,
        help="Output root directory (creates merged-hf/ and mlx/q4-g64, q8-g64)",
    )
    parser.add_argument(
        "--base-model",
        type=str,
        default=None,
        help="Optional HF base model ID override (default: read from adapter_config.json)",
    )
    parser.add_argument(
        "--bits",
        type=int,
        nargs="+",
        default=[4, 8],
        help="Quantization bit widths to export (default: 4 8)",
    )
    parser.add_argument(
        "--group-size",
        type=int,
        default=64,
        help="Quantization group size (default: 64)",
    )
    parser.add_argument(
        "--skip-merge",
        action="store_true",
        help="Skip PyTorch PEFT merge (use existing <out-dir>/merged-hf)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run enable_thinking=False and deepcopy(base_sys_cache) MLX verification after convert",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved loader and mlx_lm convert commands without executing",
    )
    args = parser.parse_args(argv)

    merged_hf_dir = args.out_dir / "merged-hf"
    mlx_root_dir = args.out_dir / "mlx"

    if args.dry_run:
        adapter_dir = resolve_adapter_dir(args.model_dir)
        base_name = read_base_model_name(adapter_dir, override=args.base_model)
        loader_name = select_loader_name("", base_name)
        print(f"[dry-run] adapter={adapter_dir} base={base_name} loader={loader_name}")
        convert_to_mlx(merged_hf_dir, mlx_root_dir, args.bits, args.group_size, dry_run=True)
        return 0

    if not args.skip_merge:
        merge_peft_adapter(args.model_dir, merged_hf_dir, base_model_override=args.base_model)

    exported = convert_to_mlx(merged_hf_dir, mlx_root_dir, args.bits, args.group_size, dry_run=False)

    if args.verify:
        for bits, mlx_path in exported.items():
            report = verify_mlx_checkpoint(mlx_path)
            print(f"[verify q{bits}] {json.dumps(report)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
