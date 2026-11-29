#!/usr/bin/env python3
"""Convert a Distil (PEFT LoRA) adapter to a llama.cpp LoRA GGUF without PyTorch.

`distil slm download` returns `model-adapter/` (PEFT safetensors) for vLLM. llama.cpp's
`convert_lora_to_gguf.py` needs PyTorch; this script only needs numpy and llama.cpp's
`gguf-py` (put its folder on PYTHONPATH), and it checks every adapter tensor against the
base GGUF so a wrong name or shape fails loudly instead of loading silently.

Scope: adapters whose target modules are the attention q/k/v/o and MLP gate/up/down
projections. For Qwen3.5 these map 1:1 onto llama.cpp tensors; llama.cpp only reorders
the linear-attention (`linear_attn.*`) weights, which Distil's adapter does not touch.

Usage:
  PYTHONPATH=<llama.cpp>/gguf-py python distil/lora_to_gguf.py \
      --adapter-dir <model-adapter> --base-gguf Qwen3.5-2B-Q4_K_M.gguf --out bib-lora.gguf
"""

from __future__ import annotations

import argparse
import json
import re
import struct
from pathlib import Path

import numpy as np
import gguf

MODULE_TO_GGUF = {
    "self_attn.q_proj": "attn_q",
    "self_attn.k_proj": "attn_k",
    "self_attn.v_proj": "attn_v",
    "self_attn.o_proj": "attn_output",
    "mlp.gate_proj": "ffn_gate",
    "mlp.up_proj": "ffn_up",
    "mlp.down_proj": "ffn_down",
}
PEFT_NAME = re.compile(r"layers\.(\d+)\.(self_attn\.[qkvo]_proj|mlp\.(?:gate|up|down)_proj)\.lora_([AB])\.weight$")


def read_safetensors(path: Path) -> dict[str, np.ndarray]:
    """Minimal safetensors reader returning float32 arrays (numpy has no bfloat16)."""
    raw = path.read_bytes()
    header_len = struct.unpack("<Q", raw[:8])[0]
    header = json.loads(raw[8 : 8 + header_len])
    base = 8 + header_len
    tensors: dict[str, np.ndarray] = {}
    for name, meta in header.items():
        if name == "__metadata__":
            continue
        start, end = meta["data_offsets"]
        buf = raw[base + start : base + end]
        dtype = meta["dtype"]
        if dtype == "BF16":
            arr = (np.frombuffer(buf, dtype="<u2").astype(np.uint32) << 16).view(np.float32)
        elif dtype == "F16":
            arr = np.frombuffer(buf, dtype="<f2").astype(np.float32)
        elif dtype == "F32":
            arr = np.frombuffer(buf, dtype="<f4").copy()
        else:
            raise ValueError(f"{name}: unsupported dtype {dtype}")
        tensors[name] = arr.reshape(meta["shape"])
    return tensors


def convert(adapter_dir: Path, base_gguf: Path, out_path: Path) -> int:
    cfg = json.loads((adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
    rank, alpha = int(cfg["r"]), float(cfg["lora_alpha"])
    lora = read_safetensors(adapter_dir / "adapter_model.safetensors")

    reader = gguf.GGUFReader(base_gguf)
    arch = str(bytes(reader.fields["general.architecture"].parts[-1]), "utf-8")
    # ReaderTensor.shape is in ggml order: [in_features, out_features]
    base_shapes = {t.name: [int(x) for x in t.shape] for t in reader.tensors}

    pairs: dict[str, dict[str, np.ndarray]] = {}
    for name, arr in lora.items():
        m = PEFT_NAME.search(name)
        if not m:
            raise ValueError(f"unexpected adapter tensor {name}; only q/k/v/o and MLP projections are supported")
        layer, module, ab = m.groups()
        pairs.setdefault(f"blk.{layer}.{MODULE_TO_GGUF[module]}.weight", {})[ab] = arr

    writer = gguf.GGUFWriter(str(out_path), arch)
    writer.add_type(gguf.GGUFType.ADAPTER)
    writer.add_string(gguf.Keys.Adapter.TYPE, "lora")
    writer.add_float32(gguf.Keys.Adapter.LORA_ALPHA, alpha)

    for base_name in sorted(pairs, key=lambda n: (int(n.split(".")[1]), n)):
        a, b = pairs[base_name]["A"], pairs[base_name]["B"]  # A: [r, in], B: [out, r]
        if base_name not in base_shapes:
            raise ValueError(f"{base_name} not found in base GGUF")
        in_f, out_f = base_shapes[base_name][:2]
        if a.shape != (rank, in_f) or b.shape != (out_f, rank):
            raise ValueError(f"{base_name}: A{a.shape} B{b.shape} do not fit base [in={in_f}, out={out_f}] r={rank}")
        stem = base_name.removesuffix(".weight")
        writer.add_tensor(f"{stem}.weight.lora_a", a.astype(np.float16))
        writer.add_tensor(f"{stem}.weight.lora_b", b.astype(np.float16))

    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    print(f"wrote {out_path} | arch={arch} r={rank} alpha={alpha} | {len(pairs)} adapted tensors")
    return 0


def _self_check() -> None:
    m = PEFT_NAME.search("base_model.model.model.language_model.layers.3.self_attn.q_proj.lora_A.weight")
    assert m and m.groups() == ("3", "self_attn.q_proj", "A") and MODULE_TO_GGUF[m.group(2)] == "attn_q"
    assert PEFT_NAME.search("base_model.model.model.layers.0.linear_attn.in_proj_qkvz.lora_A.weight") is None
    one_bf16 = np.array([0x3F80], dtype="<u2")  # 1.0 in bfloat16
    assert (one_bf16.astype(np.uint32) << 16).view(np.float32)[0] == 1.0


def main() -> int:
    _self_check()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--adapter-dir", required=True, type=Path, help="Extracted model-adapter/ folder")
    parser.add_argument("--base-gguf", required=True, type=Path, help="Base model GGUF the adapter applies to")
    parser.add_argument("--out", required=True, type=Path, help="Output LoRA GGUF path")
    args = parser.parse_args()
    return convert(args.adapter_dir, args.base_gguf, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
