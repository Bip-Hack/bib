"""Gemini grounded answers for Bib's Online Research mode (answer server only).

When Online Research is on and Tavily returns sources, Gemini turns those sources
into the short spoken answer Bib says out loud. The offline loop never calls it.

- Reads `GEMINI_API_KEY`, `GEMINI_MODEL` and `GEMINI_FALLBACK_MODELS` from the
  environment only. The key goes in the `x-goog-api-key` header, never in a URL
  or a log line.
- Sends only the PII-scrubbed search query and the public Tavily snippets, never
  screen contents, so nothing private leaves the Mac.
- Falls back to the next model on 503. On 429 the project spend cap was hit:
  Gemini stays off for the rest of the session and the status says why, so a
  human can look (no retry loops against a paid model).
- Any failure returns `ok: False`, and the caller keeps Tavily's own answer.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx

GEMINI_API_BASE = os.environ.get(
    "GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta"
)
DEFAULT_MODEL = "gemini-4-neon"
DEFAULT_FALLBACK_MODELS = ("gemini-3.5-flash", "gemini-3.1-flash-lite")
DEFAULT_TIMEOUT_SEC = 8.0
MAX_SOURCES = 4
MAX_SNIPPET_CHARS = 400
MAX_ANSWER_CHARS = 360

SYSTEM_PROMPT = (
    "You are BIP, a fast, friendly desktop buddy. Answer the question in at most two short "
    "sentences that sound natural when spoken aloud. Use only the numbered sources. If they do "
    "not answer the question, say you could not find it. No markdown, no lists, no URLs."
)


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "enabled")


def _trim_spoken(text: str, max_chars: int = MAX_ANSWER_CHARS) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").replace("*", "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    last_stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if last_stop >= max_chars // 2:
        return cut[: last_stop + 1].strip()
    return cut.rsplit(" ", 1)[0].rstrip(" ,;:") + "..."


def build_grounded_prompt(query: str, sources: list[dict[str, Any]]) -> str:
    """Build the user turn: the scrubbed question plus numbered public snippets."""
    lines = [f"Question: {query.strip()}", "", "Sources:"]
    for index, source in enumerate(sources[:MAX_SOURCES], start=1):
        title = str(source.get("title") or source.get("domain") or "Source").strip()
        snippet = str(source.get("snippet") or "").strip()[:MAX_SNIPPET_CHARS]
        domain = str(source.get("domain") or "").strip()
        lines.append(f"[{index}] {title} ({domain}): {snippet}")
    return "\n".join(lines)


def extract_answer_text(data: dict[str, Any]) -> str:
    """Join the visible text parts of the first candidate, skipping thought parts."""
    candidates = data.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    texts = [
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and not part.get("thought")
    ]
    return "".join(texts).strip()


class GeminiAnswerClient:
    """Writes Bib's spoken answer from Tavily sources with Gemini (online only)."""

    def __init__(
        self,
        *,
        timeout_sec: float | None = None,
        api_key_provider: Any = None,
    ) -> None:
        self.enabled = _parse_bool_env("PLOV_GEMINI_ANSWERS", True)
        self.timeout_sec = float(
            timeout_sec
            if timeout_sec is not None
            else os.environ.get("GEMINI_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC)
        )
        self._api_key_provider = api_key_provider
        self._spend_cap_hit = False
        self._last_model: str | None = None
        self._last_latency_ms: float | None = None
        self._last_error: str | None = None

    @property
    def api_key(self) -> str:
        if callable(self._api_key_provider):
            provided = str(self._api_key_provider() or "").strip()
            if provided:
                return provided
        return os.environ.get("GEMINI_API_KEY", "").strip()

    @property
    def models(self) -> list[str]:
        primary = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
        raw_fallbacks = os.environ.get("GEMINI_FALLBACK_MODELS")
        fallbacks = (
            [m.strip() for m in raw_fallbacks.split(",") if m.strip()]
            if raw_fallbacks is not None
            else list(DEFAULT_FALLBACK_MODELS)
        )
        return [primary] + [m for m in fallbacks if m != primary]

    @property
    def is_ready(self) -> bool:
        return self.enabled and bool(self.api_key) and not self._spend_cap_hit

    def get_status(self) -> dict[str, Any]:
        return {
            "provider": "gemini",
            "enabled": self.enabled,
            "configured": bool(self.api_key),
            "ready": self.is_ready,
            "spend_cap_hit": self._spend_cap_hit,
            "models": self.models,
            "last_model": self._last_model,
            "last_latency_ms": self._last_latency_ms,
            "last_error": self._last_error,
        }

    def _fail(self, reason: str, *, bytes_sent: int = 0, latency_ms: float = 0.0) -> dict[str, Any]:
        self._last_error = reason
        return {
            "ok": False,
            "provider": "gemini",
            "answer": "",
            "model": None,
            "bytes_sent_cloud": bytes_sent,
            "latency_ms": latency_ms,
            "reason": reason,
        }

    async def answer(
        self,
        query: str,
        sources: list[dict[str, Any]],
        *,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        """Return a grounded spoken answer, or `ok: False` so the caller keeps Tavily's."""
        if not self.enabled:
            return self._fail("gemini_answers_disabled")
        if self._spend_cap_hit:
            return self._fail("gemini_spend_cap_hit")
        api_key = self.api_key
        if not api_key:
            return self._fail("gemini_api_key_unconfigured")
        if not (query or "").strip() or not sources:
            return self._fail("no_sources_to_ground")

        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": build_grounded_prompt(query, sources)}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024},
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=self.timeout_sec)
        bytes_sent = 0
        t0 = time.perf_counter()
        try:
            for model in self.models:
                url = f"{GEMINI_API_BASE}/models/{model}:generateContent"
                try:
                    resp = await http.post(url, content=body, headers=headers, timeout=self.timeout_sec)
                except Exception as exc:
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                    return self._fail(f"gemini_unreachable: {type(exc).__name__}", bytes_sent=bytes_sent, latency_ms=elapsed)
                bytes_sent += len(body)
                if resp.status_code == 503:
                    continue
                elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                if resp.status_code == 429:
                    self._spend_cap_hit = True
                    print("[plov-gemini] 429 from Gemini: spend cap hit, Gemini answers are off until a human checks the project budget.")
                    return self._fail("gemini_429_spend_cap_hit", bytes_sent=bytes_sent, latency_ms=elapsed)
                if resp.status_code != 200:
                    return self._fail(f"gemini_http_{resp.status_code}", bytes_sent=bytes_sent, latency_ms=elapsed)

                text = _trim_spoken(extract_answer_text(resp.json()))
                if not text:
                    return self._fail("gemini_empty_answer", bytes_sent=bytes_sent, latency_ms=elapsed)
                self._last_model = model
                self._last_latency_ms = elapsed
                self._last_error = None
                return {
                    "ok": True,
                    "provider": "gemini",
                    "answer": text,
                    "model": model,
                    "bytes_sent_cloud": bytes_sent,
                    "latency_ms": elapsed,
                }
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return self._fail("gemini_all_models_unavailable_503", bytes_sent=bytes_sent, latency_ms=elapsed)
        finally:
            if owns_client:
                await http.aclose()
