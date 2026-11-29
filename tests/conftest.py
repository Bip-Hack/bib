"""Shared pytest setup.

The legacy daemon suites (test_core, test_daemon, test_voice_persona, ...) were written for the talkative voice:
they assert spoken acks such as "Cancelled." or persona lines. Production defaults to quiet (G38,
core/conversation.py), so those suites pin `BIP_VOICE_MODE=talkative`; tests/test_conversation.py sets the mode it
checks explicitly.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _legacy_suites_talkative_voice(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.module.__name__.endswith("test_conversation"):
        return
    monkeypatch.setenv("BIP_VOICE_MODE", "talkative")
