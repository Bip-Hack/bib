"""'write a note saying hello jury' writes it; 'a note with a funny message for the audience' gets a fresh line."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import server
from notes_lane import FALLBACK_LINES, clean_generated_line, parse_note_request


@pytest.mark.parametrize(
    ("prompt", "body"),
    [
        ("write a note saying hello jury", "hello jury"),
        ("create a note saying hello jury", "hello jury"),
        ("can you make a new note that says buy milk", "buy milk"),
        ("take a note: call mom at 6", "call mom at 6"),
        ("add a note with the text ship it.", "ship it"),
    ],
)
def test_literal_notes(prompt: str, body: str) -> None:
    req = parse_note_request(prompt)
    assert req is not None and not req.generate and req.body == body


@pytest.mark.parametrize(
    ("prompt", "audience"),
    [
        ("write a note with a funny message for the audience", "audience"),
        ("write a note with a funny message for the jury", "jury"),
        ("make a note for the judges", "judges"),
    ],
)
def test_generated_notes(prompt: str, audience: str) -> None:
    req = parse_note_request(prompt)
    assert req is not None and req.generate and req.audience == audience


@pytest.mark.parametrize("prompt", ["open notes", "what's in my notes?", "note to self, I'm tired", "dark mode"])
def test_not_notes(prompt: str) -> None:
    assert parse_note_request(prompt) is None


def test_generated_line_guard() -> None:
    assert clean_generated_line('"Dear jury, a 2B model just ate your cloud for lunch."') == "Dear jury, a 2B model just ate your cloud for lunch."
    assert clean_generated_line("word " * 60) == ""
    assert clean_generated_line("") == ""
    assert len(FALLBACK_LINES) == 8
    assert clean_generated_line("Tiny offline 2B model here, crushing cloud giants. You're welcome, fuckers.") == ""
    assert clean_generated_line("Tiny offline 2B, zero cloud, damn good.") == "Tiny offline 2B, zero cloud, damn good."


def test_note_turn_writes_literal_text_and_speaks_after(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[tuple[str, str]] = []

    async def _create(title: str, body: str, **_kw: Any) -> tuple[bool, str]:
        written.append((title, body))
        return True, "x-coredata://note/p1"

    async def _no_executor(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("notes are deterministic; the executor must not pick a tool")

    monkeypatch.setattr(server, "create_note", _create)
    monkeypatch.setattr(server.bip_executor, "run_turn", _no_executor)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "write a note saying hello jury", "voice_enabled": False, "spicy_mode": False}).json()
    assert body["routing_reason"] == "notes_lane" and body["executed"] is True
    assert written == [("hello jury", "hello jury")]
    assert body["speech"] == "Note's up in Notes"


def test_funny_note_uses_persona_line_or_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[str] = []

    async def _create(_title: str, body: str, **_kw: Any) -> tuple[bool, str]:
        written.append(body)
        return True, "id"

    async def _line(_note: Any, *, spicy: bool) -> tuple[str, str]:
        return "Jury, I'm 2B parameters of pure offline spite.", "bib-qwen3.5-4b-r3-lora"

    monkeypatch.setattr(server, "create_note", _create)
    monkeypatch.setattr(server, "_generate_note_line", _line)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "write a note with a funny message for the audience", "voice_enabled": False}).json()
    assert written == ["Jury, I'm 2B parameters of pure offline spite."]
    assert body["model"] == "bib-qwen3.5-4b-r3-lora" and body["note"]["title"] == "For Audience"
