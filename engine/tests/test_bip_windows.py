"""Windows harness for the Bip 21-tool contract: prompt vocabulary, firewall gate, no real actions."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows UIA harness")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if sys.platform == "win32":
    import bip_windows
    from core.tools_schema import TOOL_NAMES


def test_uia_roles_use_the_bip_screen_vocabulary() -> None:
    assert bip_windows.windows_role("AXButton") == "button"
    assert bip_windows.windows_role("AXTextField") == "textfield"
    assert bip_windows.windows_role("AXRow") == "row"
    elements = [{"role": "AXButton", "title": 'Say "hi"', "x": 1, "y": 2, "w": 30, "h": 10, "enabled": True},
                {"role": "AXRow", "title": "Downloads", "x": 1, "y": 20, "w": 90, "h": 10, "enabled": False}]
    screen, by_ref = bip_windows.render_screen(elements, bip_windows.load_bip_firewall())
    assert screen.splitlines()[0] == "e1 button \"Say 'hi'\""
    assert screen.splitlines()[1] == 'e2 row "Downloads" disabled'
    assert by_ref["e2"]["bip_role"] == "row"


def test_windows_tools_keep_the_21_tool_contract() -> None:
    tools = bip_windows.windows_tools()
    assert {t["function"]["name"] for t in tools} == TOOL_NAMES
    assert "macOS" not in bip_windows.windows_system_prompt().split("On Windows")[0]


def test_quick_routes_for_folders_and_settings_pages() -> None:
    assert bip_windows.quick_route("go to the documents folder") == [{"name": "open_app", "arguments": {"app": "Documents"}}]
    assert bip_windows.quick_route("open bluetooth settings") == [{"name": "open_app", "arguments": {"app": "Bluetooth settings"}}]
    assert bip_windows.quick_route("open file explorer and go to downloads") == [{"name": "open_app", "arguments": {"app": "Downloads"}}]
    assert bip_windows.quick_route("open the documents folder and delete everything") is None
    assert bip_windows.quick_route("open frobnicator settings") is None


def test_text_tool_call_fallback() -> None:
    calls = bip_windows.parse_text_tool_calls('<tool_call>{"name": "open_app", "arguments": {"app": "Notepad"}}</tool_call>')
    assert calls == [{"name": "open_app", "arguments": {"app": "Notepad"}}]


def _harness(monkeypatch: pytest.MonkeyPatch, calls: list[dict], executed: list) -> "bip_windows.WindowsBipHarness":
    harness = bip_windows.WindowsBipHarness(base_url="http://127.0.0.1:9/v1")

    async def fake_capture() -> dict:
        return {"app": {"name": "File Explorer"}, "window": {"title": "Downloads"},
                "elements": [{"role": "AXButton", "title": "Delete", "x": 10, "y": 10, "w": 40, "h": 20, "enabled": True},
                             {"role": "AXRow", "title": "Documents", "x": 10, "y": 40, "w": 90, "h": 20, "enabled": True}]}

    async def fake_ask(content: str):
        assert '[context] now=' in content and 'front_app=File Explorer' in content and 'e2 row "Documents"' in content
        return calls, "", 5.0

    def fake_execute(tool, args, *, element=None, confirmed=False):
        executed.append((tool, args, confirmed))
        return {"ok": True, "detail": "done", "target_rect": bip_windows._rect(element)}

    monkeypatch.setattr(harness, "_capture", fake_capture)
    monkeypatch.setattr(harness, "_ask", fake_ask)
    monkeypatch.setattr(bip_windows, "execute_windows_tool", fake_execute)
    return harness


def test_click_runs_and_reports_the_target_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list = []
    harness = _harness(monkeypatch, [{"name": "click", "arguments": {"ref": "e2"}}], executed)
    result = asyncio.run(harness.exchange([{"type": "text_command", "text": "click the documents row"}], 10))
    assert result.ok and executed == [("click", {"ref": "e2"}, False)]
    assert result.executed_steps[0].target_rect == {"x": 10, "y": 40, "w": 90, "h": 20}


def test_destructive_click_becomes_a_confirm_card_not_an_action(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list = []
    harness = _harness(monkeypatch, [{"name": "click", "arguments": {"ref": "e1"}}], executed)
    result = asyncio.run(harness.exchange([{"type": "text_command", "text": "click delete"}], 10))
    assert executed == [] and result.confirm is not None
    action_id = result.confirm["action_id"]
    asyncio.run(harness.exchange([{"type": "confirm_reply", "action_id": action_id, "approved": False}], 10))
    assert executed == []


def test_hallucinated_ref_is_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list = []
    harness = _harness(monkeypatch, [{"name": "click", "arguments": {"ref": "e9"}}], executed)
    result = asyncio.run(harness.exchange([{"type": "text_command", "text": "click the thing"}], 10))
    assert executed == [] and result.steps[0].status == "denied"


def test_open_file_refuses_programs_and_scripts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A prompt injection must not turn open_file into 'run the setup.exe in Downloads'."""
    opened: list[str] = []
    monkeypatch.setattr(bip_windows.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(bip_windows.os, "startfile", lambda path: opened.append(path))
    (tmp_path / "Downloads").mkdir()
    for name in ("setup.exe", "invoice.pdf.lnk", "run.ps1", "update.BAT", "tool.jar", "help.chm", "report.pdf"):
        (tmp_path / "Downloads" / name).write_bytes(b"x")

    for name in ("setup.exe", "invoice.pdf.lnk", "run.ps1", "update.BAT", "tool.jar", "help.chm"):
        result = bip_windows.execute_windows_tool("open_file", {"path": f"Downloads/{name}"})
        assert result["ok"] is False, name
    assert opened == []

    assert bip_windows.execute_windows_tool("open_file", {"path": "Downloads/report.pdf"})["ok"] is True
    assert bip_windows.execute_windows_tool("open_file", {"path": "Downloads"})["ok"] is True
    assert len(opened) == 2
