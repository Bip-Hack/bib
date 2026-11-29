"""Tavily Online-Only Factual Research Client for Bib (offline stays default).

- Offline is ALWAYS the default (`online_enabled=False` unless explicitly enabled
  via `POST /api/research/mode`, per-request `online_research=True`, or
  `PLOV_ONLINE_RESEARCH=1`).
- Reads `TAVILY_API_KEY` strictly from environment variables (loaded from local
  gitignored `.env`, never hardcoded or logged).
- Runs a deterministic PII scrubber before any query leaves the Mac, caps query
  length to 12 words / 160 chars, and tracks exact UTF-8 payload bytes sent so
  ClickHouse chDB records honest cloud egress alongside 0-byte offline actions.
- Degrades cleanly when offline, unreachable, or unconfigured so Bib never crashes
  with Wi-Fi OFF.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx

TAVILY_SEARCH_URL = os.environ.get("TAVILY_SEARCH_URL", "https://api.tavily.com/search")
MAX_QUERY_WORDS = 12
MAX_QUERY_CHARS = 160
DEFAULT_MAX_RESULTS = 4
DEFAULT_TIMEOUT_SEC = 6.5

# Deterministic PII scrubbers so personal data from the user's screen or prompt
# never leaves the Mac inside a Tavily search query.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_key", re.compile(r"\b(?:tvly|sk|ghp|gho|xox[baprs]|AIza|AQ\.[A-Za-z0-9_-]{8,})[-_A-Za-z0-9]{6,}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){3,6}\b")),
    ("card", re.compile(r"\b(?:\d[\s-]?){13,19}\b")),
    ("phone", re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{3,4}(?!\w)")),
    ("local_path", re.compile(r"(?:/Users/[^\s]+|/home/[^\s]+|[A-Za-z]:\\[^\s]+)")),
)

# Desktop / UI control intents that must ALWAYS stay local (never sent to Tavily).
_LOCAL_UI_INTENT_RE = re.compile(
    r"\b(?:click|press|tap|double[\s-]?click|type|enter|hotkey|shortcut|scroll|point\s+(?:at|to)|"
    r"highlight|on\s+(?:my\s+)?screen|this\s+(?:window|button|tab|app|page|dialog)|"
    r"export\s+png|empty\s+trash|finder|safari|chrome|figma|terminal|xcode|system\s+settings|"
    r"teach\s+me|walk\s+me\s+through|step[\s-]?by[\s-]?step|chess|knight|queen|rook|bishop|checkmate|"
    r"chord|bpm|garageband|logic\s+pro)\b",
    re.IGNORECASE,
)

# Self-memory / Bib meta questions stay 100% local via chDB or local persona.
_BIB_SELF_RE = re.compile(
    r"\b(?:bip|bib|plov|plovik)\b.*\b(?:saved|stats|memory|history|actions?|apps?|help|doing|working)\b"
    r"|\b(?:how\s+much\s+time|minutes?\s+saved|recent\s+actions?|which\s+apps?|my\s+stats|my\s+memory)\b",
    re.IGNORECASE,
)

# Explicit search commands or factual / current-info questions eligible for Tavily
# ONLY when Online Research mode is explicitly enabled.
_EXPLICIT_WEB_RE = re.compile(
    r"^\s*(?:search(?:\s+(?:the\s+)?web|\s+online|\s+for)?|look\s+up|web\s+search|google|tavily|suche\s+nach|recherchiere)\b",
    re.IGNORECASE,
)

_FACTUAL_QUESTION_RE = re.compile(
    r"^\s*(?:what(?:'s|\s+is|\s+are|\s+was|\s+were)|who(?:'s|\s+is|\s+are|\s+was|\s+won)|"
    r"when(?:'s|\s+is|\s+did|\s+was)|where\s+is\s+(?:the\s+)?(?!the\s+(?:button|menu|tab|search|export|send|settings|icon|field))|"
    r"how\s+(?:many|much|tall|far|old|long|big|fast|does|did|is\s+the\s+weather)|"
    r"which\s+(?:country|city|team|player|version|model|year)|"
    r"is\s+(?:there|it|the)\b|"
    r"latest|current|today(?:'s)?|weather\s+in|price\s+of|release\s+date|population\s+of|capital\s+of|"
    r"wer\s+(?:ist|war|hat|spielt)|was\s+(?:ist|sind|war)|wann\s+(?:ist|war)|wie\s+(?:viel|hoch|alt|wird\s+das\s+wetter))\b",
    re.IGNORECASE,
)

_CURRENT_TIME_RANGE_RE = re.compile(
    r"\b(?:today|tonight|right\s+now|heute|aktuell|breaking|live\s+score|weather|wetter)\b",
    re.IGNORECASE,
)
_WEEK_TIME_RANGE_RE = re.compile(
    r"\b(?:this\s+week|latest|recent|news|diese\s+woche|neuigkeiten)\b",
    re.IGNORECASE,
)


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "enabled")


def scrub_query_pii(raw_query: str) -> tuple[str, list[str]]:
    """Strip personal data from a search query and cap it to <= 12 words / 160 chars."""
    cleaned = re.sub(r"\s+", " ", (raw_query or "").strip())
    # Strip explicit leading search verbs like "search the web for ..."
    cleaned = re.sub(
        r"^(?:please\s+)?(?:search(?:\s+(?:the\s+)?web|\s+online)?\s+(?:for\s+)?|look\s+up\s+|web\s+search\s*:?\s*|tavily\s*:?\s*|suche\s+nach\s+)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()

    redacted: list[str] = []
    for label, pattern in _PII_PATTERNS:
        if pattern.search(cleaned):
            cleaned = pattern.sub("", cleaned)
            redacted.append(label)

    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-?!")
    words = cleaned.split()
    if len(words) > MAX_QUERY_WORDS:
        cleaned = " ".join(words[:MAX_QUERY_WORDS])
    if len(cleaned) > MAX_QUERY_CHARS:
        cleaned = cleaned[:MAX_QUERY_CHARS].rsplit(" ", 1)[0].strip()
    return cleaned, redacted


def is_factual_research_question(prompt: str) -> bool:
    """Return True when `prompt` is a factual/web question rather than a local UI command."""
    cleaned = (prompt or "").strip()
    if len(cleaned) < 4:
        return False
    if _BIB_SELF_RE.search(cleaned):
        return False
    if _EXPLICIT_WEB_RE.match(cleaned):
        return True
    if _LOCAL_UI_INTENT_RE.search(cleaned):
        return False
    if _FACTUAL_QUESTION_RE.match(cleaned):
        return True
    return False


def infer_time_range(query: str) -> str | None:
    """Optionally select Tavily `time_range` for time-sensitive factual questions."""
    if _CURRENT_TIME_RANGE_RE.search(query or ""):
        return "day"
    if _WEEK_TIME_RANGE_RE.search(query or ""):
        return "week"
    return None


def _extract_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _trim_answer(text: str, max_chars: int = 360) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    last_period = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if last_period >= max_chars // 2:
        return cut[: last_period + 1].strip()
    return cut.rsplit(" ", 1)[0].rstrip(" ,;:") + "..."


class TavilyResearchClient:
    """Opt-in online factual search client using Tavily REST API (offline stays default)."""

    def __init__(
        self,
        *,
        online_enabled: bool | None = None,
        search_url: str | None = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        if online_enabled is None:
            self.online_enabled = _parse_bool_env("PLOV_ONLINE_RESEARCH", False)
        else:
            self.online_enabled = bool(online_enabled)
        self.search_url = (search_url or TAVILY_SEARCH_URL).strip()
        self.timeout_sec = float(timeout_sec)
        self._last_latency_ms: float | None = None
        self._last_bytes_sent: int = 0
        self._last_query: str = ""
        self._last_error: str | None = None

    @property
    def api_key(self) -> str:
        return os.environ.get("TAVILY_API_KEY", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def set_online_enabled(self, enabled: bool) -> dict[str, Any]:
        self.online_enabled = bool(enabled)
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        return {
            "enabled": self.online_enabled,
            "configured": self.is_configured,
            "ready": self.online_enabled and self.is_configured,
            "provider": "tavily",
            "default_mode": "offline",
            "last_latency_ms": self._last_latency_ms,
            "last_bytes_sent": self._last_bytes_sent,
            "last_query": self._last_query,
            "last_error": self._last_error,
        }

    async def search(
        self,
        raw_query: str,
        *,
        client: httpx.AsyncClient | None = None,
        max_results: int = DEFAULT_MAX_RESULTS,
        time_range: str | None = None,
    ) -> dict[str, Any]:
        """Run a PII-scrubbed Tavily search; degrades cleanly when unconfigured or offline."""
        clean_query, pii_redacted = scrub_query_pii(raw_query)
        if not clean_query:
            return {
                "ok": False,
                "online": False,
                "provider": "tavily",
                "query": "",
                "answer": "",
                "sources": [],
                "bytes_sent_cloud": 0,
                "latency_ms": 0.0,
                "pii_redacted": pii_redacted,
                "reason": "empty_query_after_pii_scrub",
            }

        api_key = self.api_key
        if not api_key:
            self._last_error = "tavily_api_key_unconfigured"
            return {
                "ok": False,
                "online": False,
                "provider": "tavily",
                "query": clean_query,
                "answer": "",
                "sources": [],
                "bytes_sent_cloud": 0,
                "latency_ms": 0.0,
                "pii_redacted": pii_redacted,
                "reason": "tavily_api_key_unconfigured",
            }

        bounded_results = max(1, min(int(max_results), 6))
        payload: dict[str, Any] = {
            "query": clean_query,
            "search_depth": "basic",
            "include_answer": True,
            "include_images": False,
            "max_results": bounded_results,
        }
        inferred_range = time_range or infer_time_range(clean_query)
        if inferred_range in ("day", "week", "month", "year"):
            payload["time_range"] = inferred_range

        body_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        bytes_sent = len(body_bytes)

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=self.timeout_sec)
        t0 = time.perf_counter()
        try:
            resp = await http.post(
                self.search_url,
                content=body_bytes,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=self.timeout_sec,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if resp.status_code != 200:
                self._last_error = f"tavily_http_{resp.status_code}"
                return {
                    "ok": False,
                    "online": False,
                    "offline_fallback": True,
                    "provider": "tavily",
                    "query": clean_query,
                    "answer": "",
                    "sources": [],
                    "bytes_sent_cloud": bytes_sent,
                    "latency_ms": elapsed_ms,
                    "pii_redacted": pii_redacted,
                    "reason": f"tavily_http_{resp.status_code}",
                }

            data = resp.json()
            raw_results = data.get("results") or []
            sources: list[dict[str, Any]] = []
            for item in raw_results[:bounded_results]:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                title = str(item.get("title") or _extract_domain(url) or "Source").strip()
                snippet = _trim_answer(str(item.get("content") or ""), max_chars=180)
                if url:
                    sources.append(
                        {
                            "title": title[:110],
                            "url": url,
                            "domain": _extract_domain(url),
                            "snippet": snippet,
                        }
                    )

            raw_answer = str(data.get("answer") or "").strip()
            if raw_answer:
                answer = _trim_answer(raw_answer, max_chars=380)
            elif sources and sources[0].get("snippet"):
                answer = _trim_answer(sources[0]["snippet"], max_chars=320)
            else:
                answer = f"Found {len(sources)} online results for '{clean_query}'."

            self._last_latency_ms = elapsed_ms
            self._last_bytes_sent = bytes_sent
            self._last_query = clean_query
            self._last_error = None

            return {
                "ok": True,
                "online": True,
                "source_mode": "online",
                "source_label": "Online · Tavily",
                "provider": "tavily",
                "query": clean_query,
                "answer": answer,
                "sources": sources,
                "bytes_sent_cloud": bytes_sent,
                "latency_ms": elapsed_ms,
                "pii_redacted": pii_redacted,
                "time_range": inferred_range,
            }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._last_error = f"tavily_offline_fallback: {exc}"
            return {
                "ok": False,
                "online": False,
                "offline_fallback": True,
                "provider": "tavily",
                "query": clean_query,
                "answer": "",
                "sources": [],
                "bytes_sent_cloud": 0,
                "latency_ms": elapsed_ms,
                "pii_redacted": pii_redacted,
                "reason": f"tavily_unreachable: {exc}",
            }
        finally:
            if owns_client:
                await http.aclose()
