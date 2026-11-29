"""Shared pytest setup.

The legacy daemon suites (test_core, test_daemon, test_voice_persona, ...) were written for the talkative voice:
they assert spoken acks such as "Cancelled." or persona lines. Production defaults to quiet (G38,
core/conversation.py), so those suites pin `BIP_VOICE_MODE=talkative`; tests/test_conversation.py sets the mode it
checks explicitly. They also turn off the v1.0.4 speech shaping (BIP_SPEECH_SHAPING=off), which production
never does: the legacy suites assert the raw lines of each path, the lane suite asserts what Bip actually says.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _legacy_suites_talkative_voice(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.module.__name__.endswith("test_conversation"):
        return
    monkeypatch.setenv("BIP_VOICE_MODE", "talkative")
    monkeypatch.setenv("BIP_SPEECH_SHAPING", "off")  # they assert the raw persona/ack lines of the old gate


@pytest.fixture(autouse=True)
def _no_real_chrome_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """core.chrome_profile reads `ps` to find the main Chrome; tests never see this Mac's own Chromes."""
    from core import chrome_profile

    monkeypatch.setattr(chrome_profile, "read_ps", lambda: "")
