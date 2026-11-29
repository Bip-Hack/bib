"""core.browser_route: 'open (google) chrome' -> the main Chrome (open_app), 'open <service> in chrome' and
not-installed web services -> the personal-profile launcher; never Google Drive for 'google chrome' (live 10:44)."""

from __future__ import annotations

import pathlib
import tempfile
from typing import Any

import pytest

from core import browser_route as br


@pytest.mark.parametrize("utt", ["Can you open Google Chrome", "Open Google Chrome", "open chrome", "Bip, launch chrome.",
                                 "can you please open the chrome browser"])
def test_open_chrome(utt: str) -> None:
    assert br.plan(utt) == ("open_chrome", "")


def test_service_in_chrome_and_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert br.plan("open Discord in Google Chrome") == ("open_url", "https://discord.com/app")
    assert br.plan("open notion in my browser") == ("open_url", "https://www.notion.so")
    assert br.plan("open example.com in chrome") == ("open_url", "https://example.com")
    monkeypatch.setattr(br, "app_installed", lambda _n: False)
    assert br.plan("open discord") == ("open_url", "https://discord.com/app")
    assert br.plan("can you open figma") == ("open_url", "https://www.figma.com")
    monkeypatch.setattr(br, "app_installed", lambda _n: True)
    assert br.plan("open discord") is None  # the installed app wins
    for utt in ("open Notes", "open my last email", "close chrome", "open a new tab", "open google drive"):
        assert br.plan(utt) is None, utt


class _Native:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def snapshot(self, *a: Any, **k: Any) -> dict[str, Any]:
        return {"ok": True, "front_app": "Finder", "elements": []}

    async def execute_tool(self, tool: str, args: dict[str, Any], snapshot_id: str | None = None) -> dict[str, Any]:
        self.calls.append((tool, dict(args)))
        return {"ok": not (tool == "open_app" and args.get("app") == "Discord"), "detail": ""}

    async def close(self) -> None:
        return None


@pytest.mark.parametrize("utt,tools,urls", [
    ("Can you open Google Chrome", [("open_app", {"app": "Google Chrome"})], []),
    ("Open Google Chrome", [("open_app", {"app": "Google Chrome"})], []),
    ("open Discord in Google Chrome", [], ["https://discord.com/app"]),
])
async def test_real_daemon_routes(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, utt: str,
                                  tools: list[Any], urls: list[str]) -> None:
    from core.daemon import BipDaemon
    from core.desktop_control import EpisodicContext
    from core.telemetry import TelemetryStore

    opened: list[str] = []

    async def fake_open(url: str) -> dict[str, Any]:
        opened.append(url)
        return {"ok": True}

    monkeypatch.setattr(br, "run_profile_open", fake_open)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_br_") as sd:
        tel = TelemetryStore(db_path=tmp_path / "t.sqlite3")
        native = _Native()
        d = BipDaemon(socket_path=pathlib.Path(sd) / "u.sock", telemetry=tel,
                      episodic=EpisodicContext(tmp_path / "e.json"), native_client=native,  # type: ignore[arg-type]
                      enable_pipelines=True, offline=True)
        await d.start()
        try:
            res = await d.handle_utterance(utt, refresh_context=False)
            assert res.get("route") == "quick_ops" and res.get("sub_action") == "browser_route", res
            assert native.calls == tools
            assert opened == urls
            assert not any("drive.google.com" in str(c) for c in native.calls)
        finally:
            await d.stop()
            tel.close()


def test_profile_launcher_argv_never_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import chrome_profile

    monkeypatch.setenv("BIP_CHROME_PROFILE", "Default")
    argv = chrome_profile.open_argv("https://discord.com/app")
    assert argv[4] == "--profile-directory=Profile 1" and chrome_profile.is_profile_open_argv(argv)


async def test_quick_op_turns_log_an_exec_line_and_never_fail_silently(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """29.11 live: 'open Chrome' and 'create a new note' (quick_ops) left no [exec] line; the note one came back
    'unverified' with no line and Bip said nothing."""
    import core
    from core import daemon as daemon_mod
    from core.daemon import BipDaemon
    from core.desktop_control import EpisodicContext
    from core.telemetry import TelemetryStore

    class _FakeQuickOps:
        @staticmethod
        async def try_quick_op(utterance: str, context: Any, daemon: Any) -> dict[str, Any] | None:
            if "note" in utterance:
                return {"status": "unverified", "sub_action": "note", "route": "quick_ops", "tools": ["press_keys"],
                        "spoken_ack": ""}
            return None

    monkeypatch.setattr(core, "quick_ops", _FakeQuickOps, raising=False)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_qo_") as sd:
        tel = TelemetryStore(db_path=tmp_path / "t.sqlite3")
        d = BipDaemon(socket_path=pathlib.Path(sd) / "u.sock", telemetry=tel,
                      episodic=EpisodicContext(tmp_path / "e.json"), native_client=_Native(),  # type: ignore[arg-type]
                      enable_pipelines=True, offline=True)
        logs: list[str] = []
        d._log = logs.append  # type: ignore[method-assign]
        await d.start()
        try:
            res = await d.handle_utterance("Can you create a new note", refresh_context=False)
            assert res["spoken_ack"] == daemon_mod.QUICK_OP_FAILED_LINE
            assert "[exec] quick_op note: press_keys -> unverified" in logs
            assert f"[bip] {daemon_mod.QUICK_OP_FAILED_LINE}" in logs
            logs.clear()
            res = await d.handle_utterance("open chrome", refresh_context=False)
            assert res.get("sub_action") == "browser_route"
            assert any(line.startswith("[exec] quick_op browser_route: open_app -> ok") for line in logs), logs
            assert not any(line.startswith("[bip] ") for line in logs)  # success stays silent
        finally:
            await d.stop()
            tel.close()
