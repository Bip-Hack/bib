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
import re
import time
from collections.abc import Callable, Iterable, Sequence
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

    HAS_MLX = True
except Exception:  # pragma: no cover - optional in non-GPU CI/dev environments
    _mx = None
    mlx_lm = None
    _make_prompt_cache = None
    HAS_MLX = False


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
    r"(?:<parameter=ref>\s*|\"ref\"\s*:\s*\")([A-Za-z0-9_]*)$"
)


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


class RefConstraintLogitsProcessor:
    """Targeted logits processor restricting `ref` values strictly to active `{e1..eN}` tokens."""

    def __init__(self, tokenizer: Any, valid_refs: Iterable[str]) -> None:
        self._tokenizer = tokenizer
        self._valid_refs: tuple[str, ...] = tuple(sorted({str(r) for r in valid_refs if r}))
        self._token_text_cache: dict[int, str] = {}
        self._vocab_size: int = int(getattr(tokenizer, "vocab_size", 0) or 0)
        if self._vocab_size == 0 and hasattr(tokenizer, "get_vocab"):
            self._vocab_size = len(tokenizer.get_vocab())

    def _tok_str(self, tid: int) -> str:
        text = self._token_text_cache.get(tid)
        if text is None:
            text = self._tokenizer.decode([tid])
            self._token_text_cache[tid] = text
        return text

    def _allowed_token_ids(self, tail: str, vocab_size: int) -> list[int] | None:
        match = _REF_ANCHOR_RE.search(tail)
        if not match or not self._valid_refs:
            return None
        prefix = match.group(1)
        is_xml = "<parameter=ref>" in match.group(0)
        closers = ("</parameter>", "\n", "<") if is_xml else ('"',)
        allowed: list[int] = []
        for tid in range(vocab_size):
            piece = self._tok_str(tid)
            if not piece:
                continue
            if prefix in self._valid_refs and any(piece.startswith(c) for c in closers):
                allowed.append(tid)
                continue
            candidate = prefix + piece
            if any(ref.startswith(candidate) for ref in self._valid_refs):
                allowed.append(tid)
        return allowed if allowed else None

    def __call__(self, tokens: Any, logits: Any) -> Any:
        if not self._valid_refs:
            return logits
        tok_list = tokens.tolist() if hasattr(tokens, "tolist") else list(tokens)
        tail = self._tokenizer.decode(tok_list[-12:]) if tok_list else ""
        vocab_size = int(logits.shape[-1]) if hasattr(logits, "shape") else len(logits)
        allowed = self._allowed_token_ids(tail, vocab_size)
        if allowed is None:
            return logits

        if _mx is not None and isinstance(logits, _mx.array):
            mask = _mx.full(logits.shape, -math.inf, dtype=logits.dtype)
            idx = _mx.array(allowed)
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
        max_tokens: int = 256,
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
            turn_cache = copy.deepcopy(self.base_sys_cache)
            prefill_hidden_ms = 0.0
            prefix = build_turn_prefix(context, screen_text) if (context or screen_text) else ""
            full_prompt = self._format_full_user_prompt(prefix, command_text)
            if self._sys_prefix_text and full_prompt.startswith(self._sys_prefix_text):
                prompt_for_stream = full_prompt[len(self._sys_prefix_text) :]
            else:
                prompt_for_stream = full_prompt

        logits_processors: list[Any] = []
        if valid_refs:
            logits_processors.append(RefConstraintLogitsProcessor(self._tokenizer, valid_refs))

        parser = StreamingToolCallParser(on_tool_call=on_tool_call)
        raw_parts: list[str] = []

        stream_callable = self._stream_fn
        if stream_callable is None:
            if not HAS_MLX or mlx_lm is None:
                raise RuntimeError("mlx_lm.stream_generate unavailable without MLX runtime")
            stream_callable = mlx_lm.stream_generate

        gen = stream_callable(
            self._model,
            self._tokenizer,
            prompt=prompt_for_stream,
            max_tokens=self.max_tokens,
            prompt_cache=turn_cache,
            logits_processors=logits_processors or None,
        )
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
