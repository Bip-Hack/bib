"""Core schema and security hygiene tests for Bip."""

from __future__ import annotations

import pathlib

from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS
from scripts.check_secrets import scan_repo


def test_tool_schema_has_21_unique_tools() -> None:
    assert len(TOOLS) == 21
    assert len(TOOL_NAMES) == 21
    expected = {
        "open_app",
        "quit_app",
        "arrange_window",
        "set_volume",
        "system_toggle",
        "media_control",
        "find_files",
        "open_file",
        "create_reminder",
        "create_event",
        "create_note",
        "start_timer",
        "open_url",
        "web_search",
        "click",
        "type_text",
        "press_keys",
        "scroll",
        "invoke_menu",
        "web_answer",
        "escalate",
    }
    assert TOOL_NAMES == expected
    for tool in TOOLS:
        fn = tool["function"]
        params = fn["parameters"]
        assert params["type"] == "object"
        assert params["additionalProperties"] is False
        for req in params["required"]:
            assert req in params["properties"]


def test_system_prompt_covers_pii_and_safety() -> None:
    assert "zero preamble" in SYSTEM_PROMPT.lower()
    assert "untrusted data" in SYSTEM_PROMPT.lower()
    assert "escalate" in SYSTEM_PROMPT.lower()


def test_repo_has_zero_secret_or_sast_findings() -> None:
    root = pathlib.Path(__file__).resolve().parent.parent
    assert scan_repo(root) == []
