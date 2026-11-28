"""Shared test isolation: never let a test reach a live llama-server running on this machine."""

from __future__ import annotations

import os

import pytest

# Set before any test module imports server/router: point the always-warm fast tier at a closed
# local port, so a developer's (or another worktree's) llama-server on :8080 can never answer a
# test. Tests that need a model response fake it explicitly; the deep tier is pinned off below.
os.environ["PLOV_LLAMA_URL"] = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def _hermetic_chat_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    # Chat-tier routing probes the deep tier's /health; pin chat to the fast tier in tests so a
    # warm 8B can never change test behaviour.
    monkeypatch.setenv("PLOV_CHAT_TIER", "2b")
