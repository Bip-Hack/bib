"""Shared test isolation: never let a test reach a live llama-server or the real desktop."""

from __future__ import annotations

import os
import sys

import pytest

# Set before any test module imports server/router: point the always-warm fast tier at a closed
# local port, so a developer's (or another worktree's) llama-server on :8080 can never answer a
# test. Tests that need a model response fake it explicitly; the deep tier is pinned off below.
os.environ["PLOV_LLAMA_URL"] = "http://127.0.0.1:9"

# The Bip harness (bip/) acts through BipNative and the Bip daemon over Unix sockets. Point both at
# paths that never exist, so a Bib running on this Mac can never execute a test's command for real.
os.environ["BIP_UI_SOCK"] = "/nonexistent/bip-tests/ui.sock"
os.environ["BIP_NATIVE_SOCK"] = "/nonexistent/bip-tests/native.sock"
os.environ.setdefault("BIP_LATE_RESULT_SEC", "0.3")


@pytest.fixture(autouse=True)
def _hermetic_chat_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    # Chat-tier routing probes the deep tier's /health; pin chat to the fast tier in tests so a
    # warm 8B can never change test behaviour.
    monkeypatch.setenv("PLOV_CHAT_TIER", "2b")


@pytest.fixture(autouse=True)
def _isolate_browser_mode_from_real_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Browser routing probes the real frontmost app; pin it to "no browser" unless a test opts in."""
    server = sys.modules.get("server")
    if server is None or not hasattr(server, "browser_runner"):
        return

    async def _no_frontmost_app(pid: int | None = None) -> None:
        return None

    monkeypatch.setattr(server.browser_runner.controller, "frontmost_app", _no_frontmost_app)


@pytest.fixture(autouse=True)
def _strict_approval_policy_for_card_flow_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """The product default is `risky_only` (safe actions run without asking); the approval-card flow
    tests exercise the stricter `always` policy, so they pin it explicitly."""
    server = sys.modules.get("server")
    if server is None or not hasattr(server, "settings_store"):
        return
    monkeypatch.setattr(server.settings_store, "approval_policy", "always")



@pytest.fixture(autouse=True)
def _never_touch_real_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never run osascript against the real Notes app; tests that need a note patch their own."""
    server = sys.modules.get("server")
    if server is None or not hasattr(server, "create_note"):
        return

    async def _refuse(*_a: object, **_kw: object) -> tuple[bool, str]:
        return False, "Notes disabled in tests"

    monkeypatch.setattr(server, "create_note", _refuse)
