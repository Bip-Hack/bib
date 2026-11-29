"""Regression tests for deterministic sub-100 ms app launching (`open_app`) and Notch UI routing alignment."""

from __future__ import annotations

import json
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import server  # noqa: E402
from app_launcher import AppCatalog, AppLauncher, AppLaunchResolution  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402


def _create_fake_bundle(root: Path, folder_name: str, bundle_id: str, display_name: str | None = None) -> Path:
    bundle = root / f"{folder_name}.app"
    contents = bundle / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    plist_data: dict[str, Any] = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleName": display_name or folder_name,
        "CFBundleExecutable": folder_name,
    }
    if display_name:
        plist_data["CFBundleDisplayName"] = display_name
    with (contents / "Info.plist").open("wb") as fp:
        plistlib.dump(plist_data, fp)
    return bundle


@pytest.fixture
def isolated_app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    apps_dir = tmp_path / "Applications"
    user_apps_dir = tmp_path / "UserApplications"
    sys_apps_dir = tmp_path / "SystemApplications"

    # Common 3rd-party apps (Premiere Pro installed here; Raycast / SuperCollider left uninstalled for negative tests)
    _create_fake_bundle(apps_dir, "Spotify", "com.spotify.client", "Spotify")
    _create_fake_bundle(apps_dir, "Google Chrome", "com.google.Chrome", "Google Chrome")
    _create_fake_bundle(apps_dir, "Visual Studio Code", "com.microsoft.VSCode", "Visual Studio Code")
    _create_fake_bundle(apps_dir, "Slack", "com.tinyspeck.slackmacgap", "Slack")
    _create_fake_bundle(apps_dir, "Discord", "com.hnc.Discord", "Discord")
    _create_fake_bundle(apps_dir, "WhatsApp", "net.whatsapp.WhatsApp", "WhatsApp")
    _create_fake_bundle(apps_dir, "Notion", "notion.id", "Notion")
    _create_fake_bundle(apps_dir, "Figma", "com.figma.Desktop", "Figma")
    _create_fake_bundle(apps_dir, "Final Cut Pro", "com.apple.FinalCut", "Final Cut Pro")
    _create_fake_bundle(apps_dir, "Adobe Premiere Pro", "com.adobe.PremierePro.25", "Adobe Premiere Pro")
    _create_fake_bundle(apps_dir, "Cursor", "com.todesktop.230313mzl4w4u92", "Cursor")
    _create_fake_bundle(apps_dir, "Xcode", "com.apple.dt.Xcode", "Xcode")
    _create_fake_bundle(user_apps_dir, "Obsidian", "md.obsidian", "Obsidian")

    # All 17 core macOS system apps
    _create_fake_bundle(sys_apps_dir, "Calculator", "com.apple.calculator", "Calculator")
    _create_fake_bundle(sys_apps_dir, "Notes", "com.apple.Notes", "Notes")
    _create_fake_bundle(sys_apps_dir, "Calendar", "com.apple.iCal", "Calendar")
    _create_fake_bundle(sys_apps_dir, "Reminders", "com.apple.reminders", "Reminders")
    _create_fake_bundle(sys_apps_dir, "Messages", "com.apple.MobileSMS", "Messages")
    _create_fake_bundle(sys_apps_dir, "Mail", "com.apple.mail", "Mail")
    _create_fake_bundle(sys_apps_dir, "Photos", "com.apple.Photos", "Photos")
    _create_fake_bundle(sys_apps_dir, "Music", "com.apple.Music", "Music")
    _create_fake_bundle(sys_apps_dir, "Maps", "com.apple.Maps", "Maps")
    _create_fake_bundle(sys_apps_dir, "FaceTime", "com.apple.FaceTime", "FaceTime")
    _create_fake_bundle(sys_apps_dir, "System Settings", "com.apple.systempreferences", "System Settings")
    _create_fake_bundle(sys_apps_dir, "Terminal", "com.apple.Terminal", "Terminal")
    _create_fake_bundle(sys_apps_dir, "Finder", "com.apple.finder", "Finder")
    _create_fake_bundle(sys_apps_dir, "App Store", "com.apple.AppStore", "App Store")
    _create_fake_bundle(sys_apps_dir, "Preview", "com.apple.Preview", "Preview")
    _create_fake_bundle(sys_apps_dir, "TextEdit", "com.apple.TextEdit", "TextEdit")
    _create_fake_bundle(sys_apps_dir, "Safari", "com.apple.Safari", "Safari")

    launched: list[AppLaunchResolution] = []

    async def _fake_runner(res: AppLaunchResolution) -> dict[str, Any]:
        launched.append(res)
        return {
            "ok": True,
            "action": "open_app",
            "app": {"name": res.canonical_name, "bundle_id": res.bundle_id or "", "pid": 4242},
            "path": str(res.app_path) if res.app_path else None,
            "already_running": False,
            "duration_ms": 4.2,
            "delivery": "nsworkspace",
        }

    catalog = AppCatalog(
        search_dirs=[apps_dir, user_apps_dir, sys_apps_dir],
        enable_spotlight=False,
    )
    catalog.refresh_if_needed()
    launcher = AppLauncher(catalog=catalog, runner=_fake_runner)

    store = TelemetryStore(db_dir=tmp_path / "chdb", database="plov_test_open_app")
    voice = HybridVoiceDaemon(mode="offline_phonon", enabled=False)

    class _StubAX(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 5.0,
                "app": {"name": "Preview", "pid": 777},
                "window": {"title": "Doc.pdf", "x": 0, "y": 25, "w": 1000, "h": 700},
                "elements": [
                    {"id": 1, "role": "AXButton", "title": "Export", "x": 40, "y": 40, "w": 80, "h": 28},
                    {"id": 2, "role": "AXButton", "title": "Share", "x": 140, "y": 40, "w": 80, "h": 28},
                ],
            }

        async def execute_async(self, action_spec: dict[str, Any], confirmed: bool = False) -> dict[str, Any]:
            return {"ok": True, "backend": "plov-ax", "delivery": "ax_press", "duration_ms": 3.0}

    counters = {"llm_calls": 0, "teach_calls": 0}

    async def _fake_llm(*_args: Any, **_kwargs: Any):
        counters["llm_calls"] += 1
        return {"action": "click", "target_id": 1, "text": None, "keys": None, "query": None, "risk": "safe"}, 25.0, "Qwen3.5-2B-Q4_K_M"

    async def _forbid_teach(**_kwargs: Any):
        counters["teach_calls"] += 1
        raise AssertionError("Simple commands must NEVER route to _run_teach_pipeline")

    monkeypatch.setattr(server, "app_launcher", launcher)
    monkeypatch.setattr(server, "telemetry_store", store)
    monkeypatch.setattr(server, "voice_daemon", voice)
    monkeypatch.setattr(server, "ax_adapter", _StubAX())
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)
    monkeypatch.setattr(server, "_run_teach_pipeline", _forbid_teach)
    server.pending_actions.clear()

    try:
        yield {"launcher": launcher, "launched": launched, "counters": counters}
    finally:
        server.pending_actions.clear()
        store.close()


# 96 launch phrasings covering all 17 system apps, all 10 common 3rd-party apps,
# English variants, aliases ('calculator'/'calc', 'settings', 'vs code', 'final cut', 'premiere'),
# German translations ('Taschenrechner', 'öffne den Taschenrechner', 'Einstellungen', etc.), and typos.
LAUNCH_PHRASINGS_96: list[tuple[str, str]] = [
    # All 17 macOS System Apps
    ("open calculator", "Calculator"),
    ("open calc", "Calculator"),
    ("open notes", "Notes"),
    ("open calendar", "Calendar"),
    ("open reminders", "Reminders"),
    ("open messages", "Messages"),
    ("open imessage", "Messages"),
    ("open mail", "Mail"),
    ("open photos", "Photos"),
    ("open music", "Music"),
    ("open maps", "Maps"),
    ("open facetime", "FaceTime"),
    ("open system settings", "System Settings"),
    ("open settings", "System Settings"),
    ("open system preferences", "System Settings"),
    ("open preferences", "System Settings"),
    ("open terminal", "Terminal"),
    ("switch to finder", "Finder"),
    ("open app store", "App Store"),
    ("open the App Store", "App Store"),
    ("open preview", "Preview"),
    ("open textedit", "TextEdit"),
    ("open text edit", "TextEdit"),
    ("open safari", "Safari"),
    # All 10 Common 3rd-Party Apps + aliases
    ("open spotify", "Spotify"),
    ("open chrome", "Google Chrome"),
    ("launch google chrome", "Google Chrome"),
    ("open the chrome browser", "Google Chrome"),
    ("open vs code", "Visual Studio Code"),
    ("launch vscode", "Visual Studio Code"),
    ("start visual studio code", "Visual Studio Code"),
    ("switch to vsc", "Visual Studio Code"),
    ("open slack", "Slack"),
    ("open discord", "Discord"),
    ("open whatsapp", "WhatsApp"),
    ("launch whats app", "WhatsApp"),
    ("open notion", "Notion"),
    ("open figma", "Figma"),
    ("open final cut", "Final Cut Pro"),
    ("open final cut pro", "Final Cut Pro"),
    ("launch fcp", "Final Cut Pro"),
    ("start fcpx", "Final Cut Pro"),
    ("open premiere", "Adobe Premiere Pro"),
    ("launch premiere pro", "Adobe Premiere Pro"),
    ("start adobe premiere", "Adobe Premiere Pro"),
    # English launch & switch verb variants
    ("open up Spotify", "Spotify"),
    ("launch Spotify", "Spotify"),
    ("start Spotify", "Spotify"),
    ("start up Spotify", "Spotify"),
    ("run Spotify", "Spotify"),
    ("fire up Spotify", "Spotify"),
    ("boot up Spotify", "Spotify"),
    ("bring up Spotify", "Spotify"),
    ("pull up Spotify", "Spotify"),
    ("spin up Spotify", "Spotify"),
    ("activate Spotify", "Spotify"),
    ("focus Spotify", "Spotify"),
    ("focus on Spotify", "Spotify"),
    ("switch over to Finder", "Finder"),
    ("go to Finder", "Finder"),
    ("goto Finder", "Finder"),
    ("jump to Finder", "Finder"),
    ("hop to Finder", "Finder"),
    ("change to Safari", "Safari"),
    ("swap to Safari", "Safari"),
    ("move to Slack", "Slack"),
    ("bring Finder to the front", "Finder"),
    ("put Safari in front", "Safari"),
    # Polite wrappers & wake words
    ("Hey Bib, open Spotify please", "Spotify"),
    ("BIP launch Safari right now", "Safari"),
    ("Hey big, switch to Finder", "Finder"),
    ("Could you open Final Cut for me?", "Final Cut Pro"),
    ("Can you please start VS Code?", "Visual Studio Code"),
    # German system app translations & sentence structures (incl. 'Taschenrechner')
    ("öffne Taschenrechner", "Calculator"),
    ("öffne den Taschenrechner", "Calculator"),
    ("öffne mal den Taschenrechner", "Calculator"),
    ("mach den Taschenrechner auf", "Calculator"),
    ("Taschenrechner öffnen", "Calculator"),
    ("Kannst du bitte den Taschenrechner öffnen?", "Calculator"),
    ("wechsle zum Taschenrechner", "Calculator"),
    ("öffne Einstellungen", "System Settings"),
    ("öffne die Einstellungen", "System Settings"),
    ("Einstellungen öffnen", "System Settings"),
    ("öffne Notizen", "Notes"),
    ("öffne Kalender", "Calendar"),
    ("öffne Erinnerungen", "Reminders"),
    ("öffne Nachrichten", "Messages"),
    ("öffne Fotos", "Photos"),
    ("öffne Musik", "Music"),
    ("öffne Karten", "Maps"),
    ("öffne Vorschau", "Preview"),
    ("starte Safari", "Safari"),
    ("wechsle zum Finder", "Finder"),
    ("geh zu Chrome", "Google Chrome"),
    ("mach Spotify auf", "Spotify"),
    # Verb & app-name typos
    ("opne spotify", "Spotify"),
    ("oepn safari", "Safari"),
    ("lauch chrome", "Google Chrome"),
    ("luanch vs code", "Visual Studio Code"),
    ("swich to finder", "Finder"),
    ("open spotfy", "Spotify"),
    ("launch safri", "Safari"),
    ("open chorme", "Google Chrome"),
    ("open vscdoe", "Visual Studio Code"),
    ("open finall cut", "Final Cut Pro"),
    ("launch premeire", "Adobe Premiere Pro"),
    ("öffne den Taschenrechnr", "Calculator"),
]


def test_at_least_50_launch_phrasings_and_all_27_apps_covered() -> None:
    assert len(LAUNCH_PHRASINGS_96) >= 50
    covered_apps = {app for _, app in LAUNCH_PHRASINGS_96}
    required_27 = {
        "Calculator", "Notes", "Calendar", "Reminders", "Messages", "Mail", "Photos", "Music",
        "Maps", "FaceTime", "System Settings", "Terminal", "Finder", "App Store", "Preview",
        "TextEdit", "Safari", "Spotify", "Google Chrome", "Visual Studio Code", "Slack",
        "Discord", "WhatsApp", "Notion", "Figma", "Final Cut Pro", "Adobe Premiere Pro",
    }
    assert required_27.issubset(covered_apps)


@pytest.mark.parametrize(("prompt", "expected_app"), LAUNCH_PHRASINGS_96)
def test_launch_phrasings_execute_deterministically_under_100ms_with_zero_llm(
    prompt: str,
    expected_app: str,
    isolated_app_env: dict[str, Any],
) -> None:
    launched = isolated_app_env["launched"]
    counters = isolated_app_env["counters"]
    launched.clear()

    with TestClient(server.app) as client:
        t0 = time.perf_counter()
        resp = client.post("/api/command", json={"prompt": prompt, "require_approval": True})
        wall_ms = (time.perf_counter() - t0) * 1000.0

    assert resp.status_code == 200, prompt
    body = resp.json()
    assert body["ok"] is True, prompt
    assert body["action"] == "open_app", prompt
    assert body["app"] == expected_app, prompt
    assert body["executed"] is True, prompt
    assert body["requires_approval"] is False, prompt
    assert body["llm_ms"] == 0.0, prompt
    assert counters["llm_calls"] == 0, prompt
    assert counters["teach_calls"] == 0, prompt
    assert wall_ms < 100.0, f"{prompt!r} took {wall_ms:.1f} ms"
    assert len(launched) == 1 and launched[0].canonical_name == expected_app


@pytest.mark.parametrize(
    ("prompt", "expected_canonical"),
    [
        ("open raycast", "Raycast"),
        ("launch alfred", "Alfred"),
        ("launch SuperCollider", "SuperCollider"),
        ("open FooBarStudio app", "FooBarStudio"),
    ],
)
def test_uninstalled_app_reports_cleanly_in_one_line_without_llm(
    prompt: str,
    expected_canonical: str,
    isolated_app_env: dict[str, Any],
) -> None:
    counters = isolated_app_env["counters"]
    with TestClient(server.app) as client:
        t0 = time.perf_counter()
        resp = client.post("/api/command", json={"prompt": prompt, "require_approval": True})
        wall_ms = (time.perf_counter() - t0) * 1000.0

    body = resp.json()
    assert body["ok"] is True
    assert body["action"] == "open_app"
    assert body["executed"] is False
    assert body["not_installed"] is True
    assert body["speech"] == f"{expected_canonical} isn't installed on this Mac."
    assert "\n" not in body["speech"]
    assert counters["llm_calls"] == 0
    assert wall_ms < 100.0


def test_exact_notch_ui_path_never_routes_simple_commands_to_8b_walkthrough(
    isolated_app_env: dict[str, Any],
) -> None:
    """Reproduces the Captain's exact MacBook bugs:
    1. Notch UI with Teach toggle enabled submitting 'open spotify' / 'öffne den Taschenrechner'
    2. Spoken German 'Taschenrechner öffnen' via /api/voice/stream-turn SSE."""
    counters = isolated_app_env["counters"]

    with TestClient(server.app) as client:
        for prompt, expected_speech in [
            ("open spotify", "Opened Spotify."),
            ("öffne den Taschenrechner", "Opened Calculator."),
            ("open settings", "Opened System Settings."),
        ]:
            res = client.post(
                "/api/command",
                json={"prompt": prompt, "require_approval": True, "teach_mode": True, "pid": 777},
            ).json()
            assert res["action"] == "open_app"
            assert res["executed"] is True
            assert res["speech"] == expected_speech
            assert "walkthrough" not in res["speech"].lower()
            assert res["routed_tier"] == "2B"
            assert counters["teach_calls"] == 0
            assert counters["llm_calls"] == 0

        r_teach_ep = client.post("/api/teach", json={"prompt": "open spotify", "pid": 777}).json()
        assert r_teach_ep["action"] == "open_app"
        assert r_teach_ep["executed"] is True
        assert counters["teach_calls"] == 0

        r_click = client.post(
            "/api/command",
            json={"prompt": "click Export", "require_approval": True, "teach_mode": True, "pid": 777},
        ).json()
        assert r_click["action"] == "click"
        assert r_click["routed_tier"] == "2B"
        assert counters["teach_calls"] == 0

        for spoken_prompt, expected_reply in [
            ("Hey Bib, switch to Finder", "Switched to Finder."),
            ("Kannst du bitte den Taschenrechner öffnen?", "Opened Calculator."),
        ]:
            with client.stream(
                "POST",
                "/api/voice/stream-turn",
                json={"prompt": spoken_prompt, "voice_enabled": False, "stream": True, "pid": 777},
            ) as sse_resp:
                events = [
                    json.loads(line[5:].strip())
                    for line in sse_resp.iter_lines()
                    if line.startswith("data:") and line[5:].strip()
                ]
            sentence_evts = [e for e in events if e.get("type") == "sentence"]
            done_evt = next(e for e in events if e.get("type") == "done")
            assert sentence_evts and sentence_evts[0]["sentence"] == expected_reply
            assert done_evt["action"] == "open_app"
            assert done_evt["executed"] is True
            assert done_evt["speech"] == expected_reply


@pytest.mark.parametrize(
    "non_app_prompt",
    [
        "Open Downloads",
        "Hey big, open Applications",
        "Open Trash",
        "open a new tab",
        "open gmail",
        "open wikipedia",
        "open Safari and go to apple.com",
        "open auth.ts",
        "open the budget file",
        "open search in spotify",
        "switch to tab 2",
        "Open Wi-Fi settings.",
        "How do I export this document as PDF?",
    ],
)
def test_non_app_prompts_are_never_hijacked_by_app_launcher(
    non_app_prompt: str,
    isolated_app_env: dict[str, Any],
) -> None:
    launcher: AppLauncher = isolated_app_env["launcher"]
    assert launcher.resolve_prompt(non_app_prompt) is None


def test_decision_schema_includes_open_app_and_executes_model_emitted_open_app(
    isolated_app_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enum_values = server.DECISION_JSON_SCHEMA["properties"]["action"]["enum"]
    assert "open_app" in enum_values

    async def _emit_open_app(*_args: Any, **_kwargs: Any):
        return (
            {"action": "open_app", "target_id": None, "text": "Spotify", "keys": None, "query": None, "risk": "safe"},
            18.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "query_local_llm", _emit_open_app)
    with TestClient(server.app) as client:
        resp = client.post("/api/command", json={"prompt": "I want my music player Spotify open", "pid": 777}).json()
    assert resp["action"] == "open_app"
    assert resp["executed"] is True
    assert resp["speech"] == "Opened Spotify."


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS NSWorkspace / system bundle test")
def test_real_macos_system_apps_resolve_and_nsworkspace_launches() -> None:
    """Verify against the real macOS filesystem + LaunchServices that all 17 system apps
    resolve to real installed bundles and `plov-ax app-open` opens Calculator & Finder."""
    real_launcher = AppLauncher()
    system_prompts = [
        ("open calculator", "Calculator"),
        ("open calc", "Calculator"),
        ("öffne den Taschenrechner", "Calculator"),
        ("open notes", "Notes"),
        ("open calendar", "Calendar"),
        ("open reminders", "Reminders"),
        ("open messages", "Messages"),
        ("open mail", "Mail"),
        ("open photos", "Photos"),
        ("open music", "Music"),
        ("open maps", "Maps"),
        ("open facetime", "FaceTime"),
        ("open settings", "System Settings"),
        ("open system settings", "System Settings"),
        ("open terminal", "Terminal"),
        ("switch to finder", "Finder"),
        ("open app store", "App Store"),
        ("open preview", "Preview"),
        ("open textedit", "TextEdit"),
        ("open safari", "Safari"),
    ]
    for prompt, expected_name in system_prompts:
        res = real_launcher.resolve_prompt(prompt)
        assert res is not None, f"Failed to parse {prompt!r}"
        assert res.canonical_name == expected_name, f"{prompt!r} -> {res}"
        assert res.installed is True, f"Expected {expected_name} installed on macOS: {res}"
        assert res.app_path is not None and res.app_path.exists(), f"Missing path for {expected_name}: {res}"

    ax_bin = ENGINE_DIR / "bin" / "plov-ax"
    if ax_bin.is_file():
        for bid in ("com.apple.finder", "com.apple.calculator"):
            proc = subprocess.run(
                [str(ax_bin), "app-open", "--bundle", bid, "--resolve-only"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr
            payload = json.loads(proc.stdout)
            assert payload["ok"] is True


def test_first_hop_runs_before_bip_executor_and_falls_back_cleanly(
    isolated_app_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deterministic `app_launcher` is Hop 1; Andrii's `bip_executor` is Hop 2 fallback."""
    from bip_executor import BipToolStep, BipTurnResult

    bip_turns: list[str] = []

    async def _fake_bip_turn(text: str, **_kw: Any) -> BipTurnResult:
        bip_turns.append(text)
        return BipTurnResult(
            ok=True,
            steps=[
                BipToolStep(tool="open_app", args={"app": "Spotify"}, status="ok", detail="Opened Spotify", ms=22.0),
                BipToolStep(tool="media_control", args={"action": "play"}, status="ok", detail="Playing", ms=18.0),
            ],
        )

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _fake_bip_turn)

    with TestClient(server.app) as client:
        # 1. Single-step installed app launch: Hop 1 wins immediately without invoking bip_executor
        r1 = client.post("/api/command", json={"prompt": "open spotify", "voice_enabled": False}).json()
        assert r1["action"] == "open_app"
        assert r1["routing_reason"] == "app_launch_fast_path"
        assert bip_turns == []

        # 2. Compound command ('open spotify and play music'): Hop 1 defers -> Hop 2 (bip_executor) runs
        r2 = client.post("/api/command", json={"prompt": "open spotify and play music", "voice_enabled": False}).json()
        assert r2["routing_reason"] == "bip_executor"
        assert r2["executed"] is True
        assert bip_turns == ["open spotify and play music"]
