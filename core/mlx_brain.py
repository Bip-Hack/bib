"""Speculative key-down MLX Qwen3.5-2B brain with targeted ref logits masking
and streaming XML/JSON tool-call parsing.

Forces strictly offline HuggingFace behavior (`HF_HUB_OFFLINE=1`,
`TRANSFORMERS_OFFLINE=1`) and explicit `enable_thinking=False` on every turn.
"""

from __future__ import annotations

import copy
import json
import math
import os
import pathlib
import re
import time
import weakref
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# Enforce offline-only HuggingFace / Transformers model loading before any import.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from core.tools_schema import SYSTEM_PROMPT, TOOLS

try:
    import mlx.core as _mx  # type: ignore[import-not-found]
    import mlx_lm  # type: ignore[import-not-found]
    from mlx_lm.models.cache import make_prompt_cache as _make_prompt_cache  # type: ignore[import-not-found]
    from mlx_lm.sample_utils import make_sampler as _make_sampler  # type: ignore[import-not-found]

    HAS_MLX = True
except Exception:  # pragma: no cover - optional in non-GPU CI/dev environments
    _mx = None
    mlx_lm = None
    _make_prompt_cache = None
    _make_sampler = None
    HAS_MLX = False


DEFAULT_DISTIL_MODEL_CANDIDATES: tuple[str, ...] = (
    "models/distil_iter5_qwen35_2b/mlx/q8-g64",
    "models/distil_iter3_qwen35_2b/mlx/q8-g64",
    "models/distil_iter3_qwen35_4b/mlx/q8-g64",
    "models/distil_iter3_qwen3_1_7b/mlx/q8-g64",
    "models/distil_iter2_qwen35_2b/mlx/q8-g64",
    "models/distil_iter2_qwen3_1_7b/mlx/q8-g64",
    "models/distil_iter1_qwen3_1_7b/mlx/q8-g64",
    "models/distil_iter3_qwen35_2b/mlx/q4-g64",
    "models/distil_iter3_qwen35_4b/mlx/q4-g64",
    "models/distil_iter3_qwen3_1_7b/mlx/q4-g64",
    "models/distil_iter2_qwen35_2b/mlx/q4-g64",
    "models/distil_iter2_qwen3_1_7b/mlx/q4-g64",
    "models/distil_iter1_qwen3_1_7b/mlx/q4-g64",
)


def resolve_default_model_path(
    repo_root: str | pathlib.Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """Resolve the default local Distil MLX model directory.

    Precedence:
      1. Explicit `BIP_MODEL_DIR` or `BIP_MODEL_PATH` env override.
      2. Auto-discovery in `DEFAULT_DISTIL_MODEL_CANDIDATES` order
         (`distil_iter5_qwen35_2b/mlx/q8-g64` #1 -> `distil_iter3_qwen35_2b/mlx/q8-g64` #2 fallback).
    """
    env_map = os.environ if env is None else env
    for key in ("BIP_MODEL_DIR", "BIP_MODEL_PATH"):
        override = str(env_map.get(key, "") or "").strip()
        if override:
            return override

    root = (
        pathlib.Path(repo_root).expanduser().resolve()
        if repo_root is not None
        else pathlib.Path(__file__).resolve().parent.parent
    )
    for rel in DEFAULT_DISTIL_MODEL_CANDIDATES:
        candidate = root / rel
        if (candidate / "config.json").is_file():
            return str(candidate)
    return ""


_TOOL_PARAM_TYPES: dict[str, dict[str, str]] = {
    t["function"]["name"]: {
        pname: pspec.get("type", "string")
        for pname, pspec in t["function"]["parameters"].get("properties", {}).items()
    }
    for t in TOOLS
}

_XML_FUNC_RE = re.compile(
    r"<function\s*=\s*([A-Za-z0-9_.-]+)\s*>(.*?)</function>",
    re.DOTALL,
)
_XML_PARAM_RE = re.compile(
    r"<parameter\s*=\s*([A-Za-z0-9_.-]+)\s*>(.*?)</parameter>",
    re.DOTALL,
)
_REF_ANCHOR_RE = re.compile(
    r"(?:<parameter\s*=\s*ref>\s*|\"ref\"\s*:\s*\")([A-Za-z0-9_]*)$"
)
_XML_OPEN_REF_RE = re.compile(r"<parameter\s*=\s*ref>")
_LARGE_VOCAB_THRESHOLD = 4096
_XML_CLOSER_PREFIXES: tuple[str, ...] = ("</parameter>", "\n", "<")
_XML_CLOSER_RAW_CHARS: frozenset[str] = frozenset({"<", "\n", "\r", "\u010a"})
_XML_WS_RAW_STRINGS: frozenset[str] = frozenset({"\n", " ", "\t", "\u010a", "\u0120", "\u2581"})
_XML_WS_DECODED: frozenset[str] = frozenset({"\n", " ", "\t"})


@dataclass(slots=True)
class ParsedToolCall:
    name: str
    arguments: dict[str, Any]
    raw: str = ""
    format: str = "xml"


@dataclass(slots=True)
class GenerationResult:
    tool_calls: list[ParsedToolCall] = field(default_factory=list)
    plain_text: str = ""
    raw_output: str = ""
    llm_ms: float = 0.0
    prefill_hidden_ms: float = 0.0
    cache_hit: bool = False


def _coerce_param_value(tool_name: str, param_name: str, raw_val: str) -> Any:
    """Coerce XML string parameter values cleanly using TOOLS schema types."""
    val = raw_val.strip()
    expected_type = _TOOL_PARAM_TYPES.get(tool_name, {}).get(param_name)

    if expected_type == "string":
        return val
    if expected_type == "integer":
        try:
            return int(val)
        except ValueError:
            return val
    if expected_type == "boolean":
        low = val.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        return val
    if expected_type == "array":
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
        return [item.strip() for item in val.split(",") if item.strip()]

    # Unknown tool/param: attempt safe JSON literal decode for bool/int/list/dict
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if val.startswith(("[", "{")) or (val.lstrip("-").isdigit()):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            pass
    return val


def parse_tool_call_body(body: str) -> ParsedToolCall | None:
    """Parse inner content of a single <tool_call>...</tool_call> block (XML or JSON)."""
    stripped = body.strip()
    if not stripped:
        return None

    # 1. Qwen3 JSON format: {"name": "...", "arguments": {...}}
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None
        name = obj.get("name") or obj.get("function")
        if not isinstance(name, str) or not name.strip():
            return None
        raw_args = obj.get("arguments", obj.get("args", {}))
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except json.JSONDecodeError:
                raw_args = {}
        if not isinstance(raw_args, dict):
            raw_args = {}
        return ParsedToolCall(name=name.strip(), arguments=raw_args, raw=stripped, format="json")

    # 2. Qwen3.5 XML format: <function=name><parameter=k>v</parameter></function>
    func_match = _XML_FUNC_RE.search(stripped)
    if func_match is None:
        return None
    tool_name = func_match.group(1).strip()
    inner = func_match.group(2)
    args: dict[str, Any] = {}
    for pmatch in _XML_PARAM_RE.finditer(inner):
        pname = pmatch.group(1).strip()
        pval = _coerce_param_value(tool_name, pname, pmatch.group(2))
        args[pname] = pval
    return ParsedToolCall(name=tool_name, arguments=args, raw=stripped, format="xml")


class StreamingToolCallParser:
    """Incremental parser firing `on_tool_call` immediately upon closing `</tool_call>`."""

    OPEN_TAG = "<tool_call>"
    CLOSE_TAG = "</tool_call>"

    def __init__(self, on_tool_call: Callable[[ParsedToolCall], Any] | None = None) -> None:
        self._on_tool_call = on_tool_call
        self._buffer = ""
        self._in_tool_call = False
        self._plain_chunks: list[str] = []
        self.tool_calls: list[ParsedToolCall] = []

    def feed(self, chunk: str) -> list[ParsedToolCall]:
        """Feed a streamed text chunk and return any tool calls completed in this chunk."""
        if not chunk:
            return []
        self._buffer += chunk
        newly_parsed: list[ParsedToolCall] = []

        while True:
            if not self._in_tool_call:
                open_idx = self._buffer.find(self.OPEN_TAG)
                if open_idx == -1:
                    # Retain tail up to len(OPEN_TAG) - 1 in case tag splits across chunks.
                    keep = len(self.OPEN_TAG) - 1
                    if len(self._buffer) > keep:
                        self._plain_chunks.append(self._buffer[:-keep])
                        self._buffer = self._buffer[-keep:]
                    break
                if open_idx > 0:
                    self._plain_chunks.append(self._buffer[:open_idx])
                self._buffer = self._buffer[open_idx + len(self.OPEN_TAG) :]
                self._in_tool_call = True
            else:
                close_idx = self._buffer.find(self.CLOSE_TAG)
                if close_idx == -1:
                    break
                body = self._buffer[:close_idx]
                self._buffer = self._buffer[close_idx + len(self.CLOSE_TAG) :]
                self._in_tool_call = False
                parsed = parse_tool_call_body(body)
                if parsed is not None:
                    self.tool_calls.append(parsed)
                    newly_parsed.append(parsed)
                    if self._on_tool_call is not None:
                        self._on_tool_call(parsed)

        return newly_parsed

    def finalize(self) -> str:
        """Flush trailing plain text after generation finishes."""
        if not self._in_tool_call and self._buffer:
            self._plain_chunks.append(self._buffer)
            self._buffer = ""
        return "".join(self._plain_chunks).strip()

    @property
    def plain_text(self) -> str:
        return "".join(self._plain_chunks).strip()


def parse_tool_calls(text: str) -> tuple[list[ParsedToolCall], str]:
    """Convenience one-shot parser returning (tool_calls, plain_text)."""
    parser = StreamingToolCallParser()
    parser.feed(text)
    plain = parser.finalize()
    return parser.tool_calls, plain


@dataclass(slots=True)
class _TokenizerRefIndex:
    """Per-tokenizer precomputed token index for O(|valid_refs|) ref logits masking."""

    raw_vocab: dict[str, int] | None
    piece_to_tids: dict[str, tuple[int, ...]]
    xml_closer_tids: tuple[int, ...]
    json_closer_tids: tuple[int, ...]
    xml_leading_ws_tids: tuple[int, ...]
    tokenizer_vocab_limit: int


_TOKENIZER_REF_INDEX_CACHE: weakref.WeakKeyDictionary[Any, _TokenizerRefIndex] = (
    weakref.WeakKeyDictionary()
)


def _decode_single_token(tokenizer: Any, tid: int) -> str:
    try:
        return str(tokenizer.decode([tid]))
    except Exception:
        return ""


def _build_tokenizer_ref_index(tokenizer: Any) -> _TokenizerRefIndex:
    """Build a compact ref/closer token index once per tokenizer instance."""
    vocab_map: dict[str, int] | None = None
    if hasattr(tokenizer, "get_vocab"):
        try:
            raw = tokenizer.get_vocab()
            if isinstance(raw, dict) and raw:
                vocab_map = raw
        except Exception:
            vocab_map = None

    vocab_size = int(getattr(tokenizer, "vocab_size", 0) or 0)
    if vocab_map is not None:
        max_tid = max(vocab_map.values(), default=-1)
        limit = max(vocab_size, len(vocab_map), max_tid + 1)
    else:
        limit = vocab_size

    xml_closers: list[int] = []
    json_closers: list[int] = []
    xml_ws: list[int] = []
    piece_buckets: dict[str, list[int]] = {}

    if vocab_map is not None and len(vocab_map) > _LARGE_VOCAB_THRESHOLD:
        # Fast O(|closers|) scan for large BPE/SentencePiece vocabularies (e.g. 151k-248k Qwen):
        # only decode the ~700-900 candidate closer/whitespace tokens once at model load.
        seen_ws: set[int] = set()
        for tok_str, tid in vocab_map.items():
            if not tok_str or not isinstance(tid, int) or tid < 0:
                continue
            c0 = tok_str[0]
            if c0 in _XML_CLOSER_RAW_CHARS:
                piece = _decode_single_token(tokenizer, tid)
                if piece and piece.startswith(_XML_CLOSER_PREFIXES):
                    xml_closers.append(tid)
                if piece in _XML_WS_DECODED and tid not in seen_ws:
                    xml_ws.append(tid)
                    seen_ws.add(tid)
            elif c0 == '"':
                piece = _decode_single_token(tokenizer, tid)
                if piece and piece.startswith('"'):
                    json_closers.append(tid)
            elif tok_str in _XML_WS_RAW_STRINGS:
                piece = _decode_single_token(tokenizer, tid)
                if piece in _XML_WS_DECODED and tid not in seen_ws:
                    xml_ws.append(tid)
                    seen_ws.add(tid)

        # Ensure standard whitespace single-token IDs are present even on non-GPT2 BPE tokenizers.
        if hasattr(tokenizer, "encode"):
            for ws_char in ("\n", " "):
                try:
                    encoded = tokenizer.encode(ws_char, add_special_tokens=False)
                except TypeError:
                    encoded = tokenizer.encode(ws_char)
                except Exception:
                    encoded = []
                if len(encoded) == 1:
                    tid = int(encoded[0])
                    if tid >= 0 and tid not in seen_ws:
                        piece = _decode_single_token(tokenizer, tid)
                        if piece in _XML_WS_DECODED:
                            xml_ws.append(tid)
                            seen_ws.add(tid)
                            if piece.startswith(_XML_CLOSER_PREFIXES) and tid not in xml_closers:
                                xml_closers.append(tid)

        return _TokenizerRefIndex(
            raw_vocab=vocab_map,
            piece_to_tids={},
            xml_closer_tids=tuple(sorted(set(xml_closers))),
            json_closer_tids=tuple(sorted(set(json_closers))),
            xml_leading_ws_tids=tuple(sorted(seen_ws)),
            tokenizer_vocab_limit=limit,
        )

    # Small / mock tokenizer fallback (e.g. unit tests without get_vocab or <=4096 tokens).
    for tid in range(limit):
        piece = _decode_single_token(tokenizer, tid)
        if not piece:
            continue
        piece_buckets.setdefault(piece, []).append(tid)
        if piece.startswith(_XML_CLOSER_PREFIXES):
            xml_closers.append(tid)
        if piece.startswith('"'):
            json_closers.append(tid)
        if piece in _XML_WS_DECODED:
            xml_ws.append(tid)

    return _TokenizerRefIndex(
        raw_vocab=None,
        piece_to_tids={k: tuple(v) for k, v in piece_buckets.items()},
        xml_closer_tids=tuple(sorted(set(xml_closers))),
        json_closer_tids=tuple(sorted(set(json_closers))),
        xml_leading_ws_tids=tuple(sorted(set(xml_ws))),
        tokenizer_vocab_limit=limit,
    )


def _get_tokenizer_ref_index(tokenizer: Any) -> _TokenizerRefIndex:
    try:
        cached = _TOKENIZER_REF_INDEX_CACHE.get(tokenizer)
    except TypeError:
        cached = None
    if cached is not None:
        return cached
    index = _build_tokenizer_ref_index(tokenizer)
    try:
        _TOKENIZER_REF_INDEX_CACHE[tokenizer] = index
    except TypeError:
        pass
    return index


class RefConstraintLogitsProcessor:
    """Targeted logits processor restricting `ref` values strictly to active `{e1..eN}` tokens."""

    def __init__(
        self,
        tokenizer: Any,
        valid_refs: Iterable[str],
        *,
        vocab_index: _TokenizerRefIndex | None = None,
    ) -> None:
        self._tokenizer = tokenizer
        self._valid_refs: tuple[str, ...] = tuple(sorted({str(r) for r in valid_refs if r}))
        self._valid_ref_set: frozenset[str] = frozenset(self._valid_refs)
        self._index: _TokenizerRefIndex = (
            vocab_index if vocab_index is not None else _get_tokenizer_ref_index(tokenizer)
        )
        self._piece_tids_cache: dict[str, tuple[int, ...]] = {}
        self._allowed_cache: dict[tuple[bool, bool, str, int], list[int] | None] = {}
        self._mx_idx_cache: dict[tuple[bool, bool, str, int], Any] = {}

    def _tids_for_exact_piece(self, piece: str) -> tuple[int, ...]:
        cached = self._piece_tids_cache.get(piece)
        if cached is not None:
            return cached

        if self._index.raw_vocab is None:
            tids = self._index.piece_to_tids.get(piece, ())
            self._piece_tids_cache[piece] = tids
            return tids

        found: list[int] = []
        direct_tid = self._index.raw_vocab.get(piece)
        if isinstance(direct_tid, int) and direct_tid >= 0:
            if _decode_single_token(self._tokenizer, direct_tid) == piece:
                found.append(direct_tid)

        if not found and hasattr(self._tokenizer, "encode"):
            try:
                encoded = self._tokenizer.encode(piece, add_special_tokens=False)
            except TypeError:
                encoded = self._tokenizer.encode(piece)
            except Exception:
                encoded = []
            if len(encoded) == 1:
                cand_tid = int(encoded[0])
                if cand_tid >= 0 and _decode_single_token(self._tokenizer, cand_tid) == piece:
                    found.append(cand_tid)

        res = tuple(found)
        self._piece_tids_cache[piece] = res
        return res

    def _allowed_token_ids(self, tail: str, vocab_size: int) -> tuple[tuple[bool, bool, str, int] | None, list[int] | None]:
        match = _REF_ANCHOR_RE.search(tail)
        if not match or not self._valid_refs:
            return None, None
        prefix = match.group(1)
        matched_text = match.group(0)
        is_xml = _XML_OPEN_REF_RE.search(matched_text) is not None
        # Qwen3.5 emits `<parameter=ref>` and `\n` as separate tokens; allow one leading
        # newline/space immediately after `>` when no whitespace or ref chars exist yet.
        allow_leading_ws = bool(
            is_xml and not prefix and not matched_text.endswith(("\n", " ", "\t"))
        )
        cache_key = (is_xml, allow_leading_ws, prefix, vocab_size)
        if cache_key in self._allowed_cache:
            return cache_key, self._allowed_cache[cache_key]

        allowed_set: set[int] = set()
        if prefix in self._valid_ref_set:
            closers = self._index.xml_closer_tids if is_xml else self._index.json_closer_tids
            for tid in closers:
                if 0 <= tid < vocab_size:
                    allowed_set.add(tid)

        if allow_leading_ws:
            for tid in self._index.xml_leading_ws_tids:
                if 0 <= tid < vocab_size:
                    allowed_set.add(tid)

        needed_pieces: set[str] = set()
        plen = len(prefix)
        for ref in self._valid_refs:
            if ref.startswith(prefix) and len(ref) > plen:
                rem = ref[plen:]
                for end in range(1, len(rem) + 1):
                    needed_pieces.add(rem[:end])

        for piece in needed_pieces:
            for tid in self._tids_for_exact_piece(piece):
                if 0 <= tid < vocab_size:
                    allowed_set.add(tid)

        allowed = sorted(allowed_set) if allowed_set else None
        self._allowed_cache[cache_key] = allowed
        return cache_key, allowed

    def __call__(self, tokens: Any, logits: Any) -> Any:
        if not self._valid_refs:
            return logits
        if hasattr(tokens, "ndim") and int(tokens.ndim) > 1:
            tok_tail = tokens.reshape(-1)[-12:].tolist()
        elif hasattr(tokens, "tolist"):
            tok_tail = tokens[-12:].tolist()
        else:
            tok_tail = list(tokens)[-12:]
        tail = self._tokenizer.decode(tok_tail) if tok_tail else ""
        vocab_size = int(logits.shape[-1]) if hasattr(logits, "shape") else len(logits)
        cache_key, allowed = self._allowed_token_ids(tail, vocab_size)
        if allowed is None or cache_key is None:
            return logits

        if _mx is not None and isinstance(logits, _mx.array):
            idx = self._mx_idx_cache.get(cache_key)
            if idx is None:
                idx = _mx.array(allowed)
                self._mx_idx_cache[cache_key] = idx
            mask = _mx.full(logits.shape, -math.inf, dtype=logits.dtype)
            if logits.ndim == 2:
                mask[:, idx] = logits[:, idx]
            else:
                mask[idx] = logits[idx]
            return mask

        # NumPy array path (has both .shape and .copy) vs Python list path
        if hasattr(logits, "shape") and hasattr(logits, "copy"):
            masked = logits.copy()
            masked[...] = -math.inf
            masked[..., allowed] = logits[..., allowed]
            return masked
        allowed_set = set(allowed)
        return [logits[i] if i in allowed_set else -math.inf for i in range(vocab_size)]


def build_turn_prefix(context: str, screen_text: str) -> str:
    """Format `[context]` + `[screen]` prompt prefix for key-down KV caching."""
    parts = [f"[context] {context.strip()}"]
    cleaned_screen = screen_text.strip()
    if cleaned_screen:
        parts.append(f"[screen]\n{cleaned_screen}\n[/screen]")
    return "\n".join(parts) + "\n"


class MLXBrain:
    """Speculative key-down MLX Qwen3.5-2B inference server."""

    def __init__(
        self,
        model_path: str | os.PathLike[str] = "models/bip-qwen35-2b-q4",
        *,
        model: Any | None = None,
        tokenizer: Any | None = None,
        cache_factory: Callable[[Any], Any] | None = None,
        prefill_fn: Callable[[Any, Any, list[int]], None] | None = None,
        stream_fn: Callable[..., Iterable[Any]] | None = None,
        max_tokens: int = 512,
    ) -> None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

        self.model_path = str(model_path)
        self.max_tokens = max_tokens
        self._model = model
        self._tokenizer = tokenizer
        self._cache_factory = cache_factory or _make_prompt_cache
        self._prefill_fn = prefill_fn
        self._stream_fn = stream_fn

        self.base_sys_cache: Any | None = None
        self._sys_prefix_text: str = ""
        self._ref_vocab_index: _TokenizerRefIndex | None = None
        self._warm_cache: Any | None = None
        self._warm_window_id: int | str | None = None
        self._warm_prefix_text: str = ""
        self._warm_user_header: str = ""
        self._warm_prefill_ms: float = 0.0
        self._loaded = False

        if self._model is not None and self._tokenizer is not None:
            self._init_base_sys_cache()

    def load(self) -> None:
        """Load local merged MLX model and precompute immutable `base_sys_cache`."""
        if self._loaded:
            return
        if self._model is None or self._tokenizer is None:
            if not HAS_MLX or mlx_lm is None:
                raise RuntimeError("mlx / mlx-lm are not installed in this Python environment")
            if "\x00" in self.model_path or ".." in self.model_path.replace("\\", "/").split("/"):
                raise ValueError(f"Unsafe model_path rejected: {self.model_path!r}")
            self._model, self._tokenizer = mlx_lm.load(self.model_path)
        self._init_base_sys_cache()

    def _render_system_prefix(self) -> str:
        if self._tokenizer is None:
            raise RuntimeError("MLX tokenizer is not loaded")
        # Qwen3.5's Jinja chat template raises TemplateError ("No user query found")
        # when called with only a system message. Render [system, probe user] and split
        # right before `<|im_start|>user\n` so both Qwen3.5 and Qwen3 work identically.
        if hasattr(self._tokenizer, "apply_chat_template"):
            probe_marker = "<|im_start|>user\n"
            probe_messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "__BIP_SYSTEM_PREFIX_PROBE__"},
            ]
            rendered = str(
                self._tokenizer.apply_chat_template(
                    probe_messages,
                    tools=TOOLS,
                    tokenize=False,
                    add_generation_prompt=False,
                    enable_thinking=False,
                )
            )
            if probe_marker in rendered:
                return rendered.split(probe_marker, 1)[0]
            return rendered
        return f"<|im_start|>system\n{SYSTEM_PROMPT}\n<|im_end|>\n"

    def _encode(self, text: str) -> list[int]:
        if self._tokenizer is None:
            raise RuntimeError("MLX tokenizer is not loaded")
        try:
            encoded = self._tokenizer.encode(text, add_special_tokens=False)
        except TypeError:
            encoded = self._tokenizer.encode(text)
        return list(encoded) if not isinstance(encoded, list) else encoded

    def _run_prefill(self, cache: Any, token_ids: Sequence[int]) -> None:
        if not token_ids:
            return
        if self._prefill_fn is not None:
            self._prefill_fn(self._model, cache, list(token_ids))
            return
        if HAS_MLX and _mx is not None and self._model is not None:
            arr = _mx.array([list(token_ids)])
            self._model(arr, cache=cache)
            _mx.eval([c.state for c in cache if hasattr(c, "state")])

    def _init_base_sys_cache(self) -> None:
        if self._cache_factory is not None:
            self.base_sys_cache = self._cache_factory(self._model)
        else:
            self.base_sys_cache = {"tokens": []}
        self._sys_prefix_text = self._render_system_prefix()
        self._run_prefill(self.base_sys_cache, self._encode(self._sys_prefix_text))
        if self._tokenizer is not None:
            self._ref_vocab_index = _get_tokenizer_ref_index(self._tokenizer)
        # Warm up Metal small-sequence prefill kernels once at load time (eliminates the
        # ~480 ms first-turn GatedDeltaNet JIT spike on Qwen3.5 without mutating base_sys_cache).
        if (
            HAS_MLX
            and _mx is not None
            and self._model is not None
            and self._prefill_fn is None
            and self._stream_fn is None
        ):
            warm_probe = copy.deepcopy(self.base_sys_cache)
            probe_ids = self._encode("<|im_start|>user\n[context] ")
            if probe_ids:
                self._run_prefill(warm_probe, probe_ids)
        self._loaded = True

    def begin_speculative_prefill(
        self,
        context: str,
        screen_text: str,
        window_id: int | str,
    ) -> float:
        """Key-down speculative prefill: deepcopy immutable base cache + prefill [context]+[screen]."""
        if not self._loaded:
            self.load()
        t0 = time.perf_counter()
        turn_cache = copy.deepcopy(self.base_sys_cache)
        prefix_text = build_turn_prefix(context, screen_text)
        user_header = f"<|im_start|>user\n{prefix_text}"
        self._run_prefill(turn_cache, self._encode(user_header))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self._warm_cache = turn_cache
        self._warm_window_id = window_id
        self._warm_prefix_text = prefix_text
        self._warm_user_header = user_header
        self._warm_prefill_ms = elapsed_ms
        return elapsed_ms

    def _format_full_user_prompt(self, prefix_text: str, command_text: str) -> str:
        if self._tokenizer is None:
            raise RuntimeError("MLX tokenizer is not loaded")
        user_content = f"{prefix_text}[command] {command_text.strip()}"
        if hasattr(self._tokenizer, "apply_chat_template"):
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ]
            return str(
                self._tokenizer.apply_chat_template(
                    messages,
                    tools=TOOLS,
                    tokenize=False,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
            )
        return (
            f"<|im_start|>system\n{SYSTEM_PROMPT}\n<|im_end|>\n"
            f"<|im_start|>user\n{user_content}\n<|im_end|>\n<|im_start|>assistant\n"
        )

    def generate_tool_calls(
        self,
        command_text: str,
        window_id: int | str,
        *,
        valid_refs: Iterable[str] | None = None,
        on_tool_call: Callable[[ParsedToolCall], Any] | None = None,
        context: str = "",
        screen_text: str = "",
    ) -> GenerationResult:
        """Append `[command]` onto warm KV cache (or fresh deepcopy on window change) and stream tool calls."""
        if not self._loaded:
            self.load()
        if self._tokenizer is None:
            raise RuntimeError("MLX tokenizer is not loaded")

        t0 = time.perf_counter()
        cache_hit = self._warm_cache is not None and self._warm_window_id == window_id
        if cache_hit:
            turn_cache = self._warm_cache
            prefill_hidden_ms = self._warm_prefill_ms
            warm_prefix = self._warm_prefix_text
            warm_user_header = self._warm_user_header
            # Invalidate warm slot after consuming so cache state never leaks across turns
            self._warm_cache = None
            full_prompt = self._format_full_user_prompt(warm_prefix, command_text)
            already_prefilled = f"{self._sys_prefix_text}{warm_user_header}"
            if already_prefilled and full_prompt.startswith(already_prefilled):
                prompt_for_stream = full_prompt[len(already_prefilled) :]
            else:
                prompt_for_stream = f"[command] {command_text.strip()}<|im_end|>\n<|im_start|>assistant\n"
        else:
            prefill_hidden_ms = 0.0
            prefix = build_turn_prefix(context, screen_text) if (context or screen_text) else ""
            full_prompt = self._format_full_user_prompt(prefix, command_text)
            if self._sys_prefix_text and full_prompt.startswith(self._sys_prefix_text):
                turn_cache = copy.deepcopy(self.base_sys_cache)
                prompt_for_stream = full_prompt[len(self._sys_prefix_text) :]
            else:
                turn_cache = (
                    self._cache_factory(self._model)
                    if self._cache_factory is not None
                    else copy.deepcopy(self.base_sys_cache)
                )
                prompt_for_stream = full_prompt

        logits_processors: list[Any] = []
        if valid_refs:
            logits_processors.append(
                RefConstraintLogitsProcessor(
                    self._tokenizer,
                    valid_refs,
                    vocab_index=self._ref_vocab_index,
                )
            )

        parser = StreamingToolCallParser(on_tool_call=on_tool_call)
        raw_parts: list[str] = []

        if self._stream_fn is not None:
            gen = self._stream_fn(
                self._model,
                self._tokenizer,
                prompt=prompt_for_stream,
                max_tokens=self.max_tokens,
                prompt_cache=turn_cache,
                logits_processors=logits_processors or None,
            )
        else:
            if not HAS_MLX or mlx_lm is None:
                raise RuntimeError("mlx_lm.stream_generate unavailable without MLX runtime")
            # Pass exact pre-encoded token IDs (add_special_tokens=False) to mlx_lm.stream_generate
            # so no stray BOS token is ever injected mid-prompt after the cached prefix.
            prompt_tokens = self._encode(prompt_for_stream)
            stream_kwargs: dict[str, Any] = {
                "prompt": prompt_tokens if prompt_tokens else prompt_for_stream,
                "max_tokens": self.max_tokens,
                "prompt_cache": turn_cache,
                "logits_processors": logits_processors or None,
            }
            if _make_sampler is not None:
                stream_kwargs["sampler"] = _make_sampler(temp=0.0)
            gen = mlx_lm.stream_generate(self._model, self._tokenizer, **stream_kwargs)

        for response in gen:
            piece = response.text if hasattr(response, "text") else str(response)
            raw_parts.append(piece)
            parser.feed(piece)

        plain_text = parser.finalize()
        llm_ms = (time.perf_counter() - t0) * 1000.0

        return GenerationResult(
            tool_calls=list(parser.tool_calls),
            plain_text=plain_text,
            raw_output="".join(raw_parts),
            llm_ms=llm_ms,
            prefill_hidden_ms=prefill_hidden_ms,
            cache_hit=cache_hit,
        )
