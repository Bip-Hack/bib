"""Regression tests for deterministic sub-100 ms app launching (`open_app`) and Notch UI routing alignment."""

from __future__ import annotations

import json
import plistlib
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

    _create_fake_bundle(apps_dir, "Spotify", "com.spotify.client", "Spotify")
    _create_fake_bundle(apps_dir, "Google Chrome", "com.google.Chrome", "Google Chrome")
    _create_fake_bundle(apps_dir, "Visual Studio Code", "com.microsoft.VSCode", "Visual Studio Code")
    _create_fake_bundle(apps_dir, "Final Cut Pro", "com.apple.FinalCut", "Final Cut Pro")
    _create_fake_bundle(apps_dir, "Slack", "com.tinyspeck.slackmacgap", "Slack")
    _create_fake_bundle(apps_dir, "Cursor", "com.todesktop.230313mzl4w4u92", "Cursor")
    _create_fake_bundle(apps_dir, "Xcode", "com.apple.dt.Xcode", "Xcode")
    _create_fake_bundle(apps_dir, "Blender", "org.blenderfoundation.blender", "Blender")
    _create_fake_bundle(apps_dir, "Claude", "com.anthropic.claudefordesktop", "Claude")
    _create_fake_bundle(user_apps_dir, "Obsidian", "md.obsidian", "Obsidian")
    _create_fake_bundle(sys_apps_dir, "Safari", "com.apple.Safari", "Safari")
    _create_fake_bundle(sys_apps_dir, "Finder", "com.apple.finder", "Finder")
    _create_fake_bundle(sys_apps_dir, "Terminal", "com.apple.Terminal", "Terminal")
    _create_fake_bundle(sys_apps_dir, "Notes", "com.apple.Notes", "Notes")
    _create_fake_bundle(sys_apps_dir, "Calculator", "com.apple.calculator", "Calculator")
    _create_fake_bundle(sys_apps_dir, "Music", "com.apple.Music", "Music")
    _create_fake_bundle(sys_apps_dir, "System Settings", "com.apple.systempreferences", "System Settings")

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


# 64 launch phrasings covering English variants, aliases, polite wrappers, wake names, typos, and German.
LAUNCH_PHRASINGS_64: list[tuple[str, str]] = [
    # Core verbs & Captain's 4 live targets
    ("open spotify", "Spotify"),
    ("open safari", "Safari"),
    ("switch to finder", "Finder"),
    ("open final cut", "Final Cut Pro"),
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
    # Aliases ('chrome', 'vs code', 'final cut', 'calc', etc.)
    ("open chrome", "Google Chrome"),
    ("launch google chrome", "Google Chrome"),
    ("open the chrome browser", "Google Chrome"),
    ("open vs code", "Visual Studio Code"),
    ("launch vscode", "Visual Studio Code"),
    ("start visual studio code", "Visual Studio Code"),
    ("switch to vsc", "Visual Studio Code"),
    ("open final cut pro", "Final Cut Pro"),
    ("launch fcp", "Final Cut Pro"),
    ("start fcpx", "Final Cut Pro"),
    ("open calc", "Calculator"),
    ("open apple notes", "Notes"),
    ("open apple music", "Music"),
    ("open system preferences", "System Settings"),
    ("open system settings", "System Settings"),
    ("launch cursor ide", "Cursor"),
    ("open Spotify.app", "Spotify"),
    # Polite wrappers & wake words
    ("Hey Bib, open Spotify please", "Spotify"),
    ("BIP launch Safari right now", "Safari"),
    ("Hey big, switch to Finder", "Finder"),
    ("Could you open Final Cut for me?", "Final Cut Pro"),
    ("Can you please start VS Code?", "Visual Studio Code"),
    # Verb typos
    ("opne spotify", "Spotify"),
    ("oepn safari", "Safari"),
    ("opeen finder", "Finder"),
    ("lauch chrome", "Google Chrome"),
    ("luanch vs code", "Visual Studio Code"),
    ("lunch notes", "Notes"),
    ("strat terminal", "Terminal"),
    ("swich to finder", "Finder"),
    ("swtich to slack", "Slack"),
    # App-name typos
    ("open spotfy", "Spotify"),
    ("open spoitfy", "Spotify"),
    ("launch safri", "Safari"),
    ("switch to finer", "Finder"),
    ("open chorme", "Google Chrome"),
    ("open vscdoe", "Visual Studio Code"),
    ("open finall cut", "Final Cut Pro"),
    ("go to obsidan", "Obsidian"),
    # German phrasings
    ("öffne Spotify", "Spotify"),
    ("starte Safari", "Safari"),
    ("wechsle zu Finder", "Finder"),
    ("geh zu Chrome", "Google Chrome"),
    ("mach Spotify auf", "Spotify"),
]


def test_at_least_50_launch_phrasings_covered() -> None:
    assert len(LAUNCH_PHRASINGS_64) >= 50


@pytest.mark.parametrize(("prompt", "expected_app"), LAUNCH_PHRASINGS_64)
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
        ("open premiere", "Adobe Premiere Pro"),
        ("launch premiere pro", "Adobe Premiere Pro"),
        ("start adobe premiere", "Adobe Premiere Pro"),
        ("launch premeire", "Adobe Premiere Pro"),
        ("launch SuperCollider", "SuperCollider"),
        ("open Raycast", "Raycast"),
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
    """Reproduces the Captain's exact MacBook bug: Notch UI with Teach toggle enabled
    submitting 'open spotify' or 'click Export' must NEVER hit 8B / walkthrough."""
    counters = isolated_app_env["counters"]

    with TestClient(server.app) as client:
        # 1. Exact bug case: 'open spotify' even with teach_mode=True
        r_spotify = client.post(
            "/api/command",
            json={"prompt": "open spotify", "require_approval": True, "teach_mode": True, "pid": 777},
        ).json()
        assert r_spotify["action"] == "open_app"
        assert r_spotify["executed"] is True
        assert r_spotify["speech"] == "Opened Spotify."
        assert "walkthrough" not in r_spotify["speech"].lower()
        assert r_spotify["routed_tier"] == "2B"
        assert counters["teach_calls"] == 0
        assert counters["llm_calls"] == 0

        # 2. Direct /api/teach endpoint also fast-paths app launch without 8B
        r_teach_ep = client.post("/api/teach", json={"prompt": "open spotify", "pid": 777}).json()
        assert r_teach_ep["action"] == "open_app"
        assert r_teach_ep["executed"] is True
        assert counters["teach_calls"] == 0

        # 3. Non-launch simple UI command ('click Export') with teach_mode=True stays on 2B, never 8B walkthrough
        r_click = client.post(
            "/api/command",
            json={"prompt": "click Export", "require_approval": True, "teach_mode": True, "pid": 777},
        ).json()
        assert r_click["action"] == "click"
        assert r_click["routed_tier"] == "2B"
        assert counters["teach_calls"] == 0

        # 4. Spoken voice path (/api/voice/stream-turn SSE) responds and executes immediately
        with client.stream(
            "POST",
            "/api/voice/stream-turn",
            json={"prompt": "Hey Bib, switch to Finder", "voice_enabled": False, "stream": True, "pid": 777},
        ) as sse_resp:
            events = [
                json.loads(line[5:].strip())
                for line in sse_resp.iter_lines()
                if line.startswith("data:") and line[5:].strip()
            ]
        sentence_evts = [e for e in events if e.get("type") == "sentence"]
        done_evt = next(e for e in events if e.get("type") == "done")
        assert sentence_evts and sentence_evts[0]["sentence"] == "Switched to Finder."
        assert done_evt["action"] == "open_app"
        assert done_evt["executed"] is True
        assert done_evt["speech"] == "Switched to Finder."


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
        # Phrasing outside deterministic verb prefix that reaches the SLM and returns action='open_app'
        resp = client.post("/api/command", json={"prompt": "I want my music player Spotify open", "pid": 777}).json()
    assert resp["action"] == "open_app"
    assert resp["executed"] is True
    assert resp["speech"] == "Opened Spotify."
