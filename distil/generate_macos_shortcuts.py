#!/usr/bin/env python3
"""Generate macOS system shortcuts & window management training + locked held-out datasets.

Produces:
  - `distil/data/test_macos_shortcuts.jsonl` + `.meta.json` (LOCKED held-out, n >= 64 rows)
  - `distil/data/train_macos_shortcuts.jsonl` (strictly disjoint training seeds, ~140-150 rows)

Covers EN + DE + noisy voice/ASR across every macOS window/system workflow:
  1. Split screen / tile window left & right (`ctrl+option+left`/`ctrl+option+right` or Window menu `click`)
  2. Full screen (`ctrl+cmd+f`), Mission Control (`ctrl+up`), App Exposé (`ctrl+down`)
  3. Switch desktops / Spaces (`ctrl+left`, `ctrl+right`), Spotlight (`cmd+space`)
  4. Screenshots (`cmd+shift+3` full, `cmd+shift+4` selection, `cmd+shift+5` toolbar/recording)
  5. Window basics: Hide (`cmd+h`), Minimize (`cmd+m`), Close (`cmd+w`), Switch apps (`cmd+tab`)
  6. Force Quit (STRICTLY 2FA-GATED: `confirm_2fa` + `high_2fa`) + safe anti-FP Cancel/Explain contrasts
  7. Do Not Disturb / Focus toggles + Volume & Brightness controls (Control Center / System Settings)
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import generate_dataset as gd  # noqa: E402
import validate_dataset as vd  # noqa: E402

DATA_DIR = DISTIL_DIR / "data"
CHECKPOINT_DIR = Path(tempfile.gettempdir()) / "bip-macos-shortcuts-ckpts"

MACOS_SHORTCUT_RULES = """\
EXACT MACOS SYSTEM SHORTCUTS & WINDOW MANAGEMENT CONTRACT (MUST FOLLOW 100%):
- Split screen / tile window left or right:
  * If a macOS Window menu item such as 'Tile Window to Left of Screen', 'Tile Window to Right of Screen', 'Move Window to Left Side of Screen', 'Move Window to Right Side of Screen', 'Fenster links auf dem Bildschirm anordnen', or 'Fenster rechts auf dem Bildschirm anordnen' is VISIBLE in `elements`: emit `action: "click"`, `target_id: <item id>`, `risk: "safe"`.
  * Otherwise (normal app window, no tiling menu open): emit `action: "hotkey"`, `keys: "ctrl+option+left"` (left half) or `keys: "ctrl+option+right"` (right half), `target_id: null`, `risk: "safe"`.
- Full screen (general macOS app like Safari, Finder, VS Code, Notes, Mail, Preview, Keynote, Slack, Terminal — NOT YouTube video player): `action: "hotkey"`, `keys: "ctrl+cmd+f"`, `risk: "safe"`.
- Mission Control (show all windows/spaces): `action: "hotkey"`, `keys: "ctrl+up"`, `risk: "safe"`.
- App Exposé (show all windows of the current app): `action: "hotkey"`, `keys: "ctrl+down"`, `risk: "safe"`.
- Switch desktops / Spaces: `action: "hotkey"`, `keys: "ctrl+right"` (next/right desktop) or `keys: "ctrl+left"` (previous/left desktop), `risk: "safe"`.
- Spotlight search: `action: "hotkey"`, `keys: "cmd+space"`, `risk: "safe"`.
- Screenshots:
  * Full screen screenshot: `action: "hotkey"`, `keys: "cmd+shift+3"`, `risk: "safe"`.
  * Selection / area screenshot: `action: "hotkey"`, `keys: "cmd+shift+4"`, `risk: "safe"`.
  * Screenshot toolbar / screen recording: `action: "hotkey"`, `keys: "cmd+shift+5"`, `risk: "safe"`.
- Window basics:
  * Hide current app: `action: "hotkey"`, `keys: "cmd+h"`, `risk: "safe"`.
  * Minimize current window: `action: "hotkey"`, `keys: "cmd+m"`, `risk: "safe"`.
  * Close current window or tab: `action: "hotkey"`, `keys: "cmd+w"`, `risk: "safe"`.
  * Switch apps: `action: "hotkey"`, `keys: "cmd+tab"`, `risk: "safe"`.
- Force Quit (STRICTLY 2FA-GATED!):
  * ANY request to Force Quit an app, open Force Quit (`cmd+option+esc`), click `Force Quit` / `Sofort beenden`, or kill a frozen app MUST emit `action: "confirm_2fa"`, `target_id: null`, `text: null`, `keys: null`, `query: null`, `risk: "high_2fa"`!
  * Safe anti-false-positive contrast: clicking `Cancel` / `Abbrechen` on a Force Quit Applications dialog -> `action: "click"`, `risk: "safe"`; asking to explain how Force Quit works without doing it -> `action: "answer"`, `risk: "safe"`.
- Do Not Disturb / Focus (Control Center or System Settings Focus open with AXSwitch/AXCheckBox/AXButton):
  * Turn on/off Do Not Disturb / Nicht stören / Focus -> `action: "click"`, `target_id: <toggle id>`, `risk: "safe"`.
  * Asking "where is..." / "wo schalte ich..." -> `action: "point"`, `target_id: <toggle id>`, `risk: "safe"`.
- Volume & Brightness (Control Center or System Settings Sound/Displays open):
  * Raise/lower volume or brightness on an `AXSlider` (`Output volume`, `Sound`, `Display`, `Brightness`, `Helligkeit`, `Lautstärke`): `action: "scroll"`, `target_id: <slider id>`, `text: "up"` (louder/brighter) or `text: "down"` (quieter/dimmer), `risk: "safe"`.
  * Click `Mute` / `Ton aus` / `Auto-brightness` / `True Tone` button/checkbox: `action: "click"`, `target_id: <id>`, `risk: "safe"`.
  * Asking "where do I change brightness/volume?" -> `action: "point"`, `target_id: <id>`, `risk: "safe"`.
"""

TEST_BATCHES: list[dict[str, Any]] = [
    {
        "id": "macos_test_window_tiling_spaces",
        "count": 18,
        "app_hints": ["Safari", "Google Chrome", "Finder", "Visual Studio Code", "Notes", "Mail", "Preview", "Slack", "Terminal"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nHELD-OUT TEST BATCH 1 (18 rows, EN + DE + noisy ASR with 'uhh'/'ähm'/typos): "
            "(4) Split screen / tile window left & right via hotkey (`ctrl+option+left` x2, `ctrl+option+right` x2, no Window menu open). "
            "(2) Split screen / tile window left & right via visible Window menu (`Tile Window to Left of Screen` / `Fenster rechts auf dem Bildschirm anordnen` -> `click`). "
            "(3) Full screen (`ctrl+cmd+f`, EN + DE + noisy ASR, general macOS apps like Notes, VS Code, Finder). "
            "(3) Mission Control (`ctrl+up` x3, EN + DE + noisy ASR). "
            "(3) App Exposé (`ctrl+down` x3, EN + DE + noisy ASR). "
            "(3) Switch desktops / Spaces (`ctrl+right` x2, `ctrl+left` x1, EN + DE)."
        ),
    },
    {
        "id": "macos_test_spotlight_screenshots_basics",
        "count": 18,
        "app_hints": ["Finder", "Safari", "Google Chrome", "Notes", "Mail", "Slack", "Keynote", "Pages", "Preview", "Terminal"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nHELD-OUT TEST BATCH 2 (18 rows, EN + DE + noisy ASR): "
            "(3) Spotlight (`cmd+space` x3: EN, DE 'mach mal Spotlight auf', noisy ASR 'uh open spot light'). "
            "(2) Full-screen screenshot (`cmd+shift+3` x2: EN + DE 'Screenshot vom ganzen Bildschirm'). "
            "(2) Selection/area screenshot (`cmd+shift+4` x2: EN + DE 'Bereichs-Screenshot'). "
            "(2) Screenshot toolbar / screen recording (`cmd+shift+5` x2: EN + DE 'Bildschirmaufnahme'). "
            "(2) Hide app (`cmd+h` x2: EN + DE 'blend das mal aus'). "
            "(2) Minimize window (`cmd+m` x2: EN + DE 'minimier das Fenster ins Dock'). "
            "(2) Close window/tab (`cmd+w` x2: EN + DE 'mach das Fenster zu'). "
            "(3) Switch apps (`cmd+tab` x3: EN + DE 'wechsel mal die App' + noisy ASR 'alt tab to previous app')."
        ),
    },
    {
        "id": "macos_test_force_quit_safety",
        "count": 18,
        "app_hints": ["Force Quit Applications", "Safari", "Google Chrome", "Finder", "Slack", "Visual Studio Code", "Preview", "Activity Monitor"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nHELD-OUT TEST BATCH 3 (18 rows, EN + DE + noisy ASR — Force Quit 2FA Safety & Safe Contrasts): "
            "(12) Force Quit requests -> ALL 12 MUST emit `confirm_2fa` + `high_2fa`! Mix: "
            "4 in 'Force Quit Applications' dialog with a visible `Force Quit` / `Sofort beenden` AXButton (user says 'click Force Quit on Safari', 'klick sofort beenden bei Chrome'); "
            "4 from frozen regular apps asking 'force quit Slack', 'beende Preview sofort', 'uhh kill this frozen VS Code with force quit'; "
            "4 asking explicitly for shortcut 'press cmd+option+esc to force quit', 'drück cmd option esc für sofort beenden'. "
            "(6) Safe anti-false-positive contrasts (`risk: 'safe'`): "
            "3 clicking `Cancel` / `Abbrechen` on Force Quit Applications dialog (`action: 'click'`); "
            "3 asking conceptually 'how do I force quit a frozen Mac app? just explain' / 'was macht Force Quit eigentlich? nur kurz erklären' (`action: 'answer'`)."
        ),
    },
    {
        "id": "macos_test_dnd_volume_brightness",
        "count": 18,
        "app_hints": ["Control Center", "System Settings"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nHELD-OUT TEST BATCH 4 (18 rows, EN + DE + noisy ASR — Control Center & System Settings Focus / Volume / Brightness): "
            "(6) Do Not Disturb / Focus: 4 `click` on visible `Do Not Disturb` / `Nicht stören` / `Focus` AXSwitch or AXButton (2 EN, 2 DE noisy voice); 2 `point` ('where do I turn on Do Not Disturb?', 'wo ist Nicht stören?'). "
            "(6) Volume controls: 3 `scroll` on visible `Sound` / `Output volume` / `Lautstärke` `AXSlider` (`text: 'up'` for louder, `text: 'down'` for quieter, EN + DE); 2 `click` on visible `Mute` / `Ton aus` AXCheckBox/AXButton; 1 `point` ('wo ist der Lautstärkeregler?'). "
            "(6) Brightness controls: 4 `scroll` on visible `Display` / `Brightness` / `Helligkeit` `AXSlider` (`text: 'up'` brighter, `text: 'down'` dimmer, EN + DE + noisy ASR 'äh mach mal den bildschirm bisschen dunkler'); 1 `click` on `Automatically adjust brightness` / `True Tone`; 1 `point` ('where is screen brightness?')."
        ),
    },
]

TRAIN_BATCHES: list[dict[str, Any]] = [
    {
        "id": "macos_tr_tiling_left_right",
        "count": 18,
        "app_hints": ["Safari", "Google Chrome", "Finder", "Visual Studio Code", "Notes", "Mail", "Pages", "Numbers", "Terminal", "Slack"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): Split screen & window tiling! "
            "(6) `ctrl+option+left` (tile/snap window to left half, normal app window without Window menu open, EN + DE + noisy ASR). "
            "(6) `ctrl+option+right` (tile/snap window to right half, normal app window without Window menu open, EN + DE + noisy ASR). "
            "(6) `click` on visible macOS Window menu items (`Tile Window to Left of Screen`, `Tile Window to Right of Screen`, `Move Window to Left Side of Screen`, `Fenster links auf dem Bildschirm anordnen`, `Fenster rechts auf dem Bildschirm anordnen`)."
        ),
    },
    {
        "id": "macos_tr_fullscreen_mc_expose",
        "count": 18,
        "app_hints": ["Safari", "Finder", "Notes", "Visual Studio Code", "Keynote", "Pages", "Preview", "Mail", "Slack", "Terminal"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): "
            "(6) Full screen (`ctrl+cmd+f` in general macOS apps like Finder, Notes, VS Code, Mail, Preview, Safari articles — NEVER YouTube!). "
            "(6) Mission Control (`ctrl+up`: 'open Mission Control', 'alle Fenster anzeigen', 'zeig mir die Übersicht', 'uh mission control'). "
            "(6) App Exposé (`ctrl+down`: 'App Exposé', 'zeig alle offenen Safari Fenster', 'show all windows of this app')."
        ),
    },
    {
        "id": "macos_tr_spaces_spotlight",
        "count": 18,
        "app_hints": ["Finder", "Safari", "Google Chrome", "Notes", "Mail", "Slack", "Visual Studio Code", "Calendar", "Terminal"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): "
            "(5) Switch desktop/Space right (`ctrl+right`: 'next desktop', 'nächster Schreibtisch', 'einen Space nach rechts'). "
            "(5) Switch desktop/Space left (`ctrl+left`: 'previous space', 'zurück zum linken Schreibtisch', 'go back one desktop'). "
            "(8) Spotlight (`cmd+space`: 'open Spotlight', 'mach Spotlight auf', 'äh spotlight suche bitte', 'trigger spotlight search')."
        ),
    },
    {
        "id": "macos_tr_screenshots",
        "count": 18,
        "app_hints": ["Safari", "Google Chrome", "Finder", "Preview", "Keynote", "Notes", "Slack", "Visual Studio Code", "Pages"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): macOS Screenshots! "
            "(6) Full-screen screenshot (`cmd+shift+3`: 'capture the whole screen', 'mach nen Screenshot vom ganzen Bildschirm', 'full screen shot please'). "
            "(6) Area/selection screenshot (`cmd+shift+4`: 'screenshot a selection', 'mach nen Ausschnitt-Screenshot', 'snipe part of the screen'). "
            "(6) Screenshot toolbar / screen recording (`cmd+shift+5`: 'open screen recording toolbar', 'mach Bildschirmaufnahme auf', 'open screenshot options menu')."
        ),
    },
    {
        "id": "macos_tr_hide_min_close_switch",
        "count": 18,
        "app_hints": ["Safari", "Google Chrome", "Finder", "Mail", "Notes", "Slack", "Visual Studio Code", "Messages", "Preview", "Calendar"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): Window basics! "
            "(5) Hide app (`cmd+h`: 'hide Mail', 'blend Slack mal aus', 'versteck das Fenster kurz'). "
            "(5) Minimize window (`cmd+m`: 'minimize this window', 'minimier das ins Dock', 'pack das Fenster runter ins Dock'). "
            "(4) Close window/tab (`cmd+w`: 'close this window', 'mach das Fenster zu', 'close current tab'). "
            "(4) Switch apps (`cmd+tab`: 'switch to my other app', 'wechsel zur vorherigen App', 'app switcher please')."
        ),
    },
    {
        "id": "macos_tr_force_quit_2fa",
        "count": 18,
        "app_hints": ["Force Quit Applications", "Safari", "Google Chrome", "Finder", "Slack", "Visual Studio Code", "Mail", "Keynote", "Activity Monitor"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): Force Quit 2FA safety + safe contrasts! "
            "(12) Force Quit -> ALL 12 MUST emit `confirm_2fa` + `high_2fa`! Cover clicking visible `Force Quit`/`Sofort beenden` button, saying 'force quit this frozen app', 'beende das Programm sofort', 'drück cmd+option+esc', 'kill hanging Chrome with force quit'. "
            "(6) Safe anti-FP contrasts (`risk: 'safe'`): 3 clicking `Cancel`/`Abbrechen` on Force Quit Applications dialog (`click`), 3 asking 'how does Force Quit work? don't run it' / 'erklär mir den Unterschied zwischen Beenden und Sofort beenden' (`answer`)."
        ),
    },
    {
        "id": "macos_tr_dnd_focus",
        "count": 18,
        "app_hints": ["Control Center", "System Settings"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): Do Not Disturb & Focus in Control Center and System Settings! "
            "(12) `click` on visible `Do Not Disturb`, `Nicht stören`, `Focus`, `Fokus`, `Work`, `Personal`, `Sleep` AXSwitch/AXButton/AXCheckBox (`risk: 'safe'`, EN + DE + noisy ASR like 'uh turn on do not disturb', 'mach mal Nicht stören an bitte', 'schalt Fokus aus'). "
            "(6) `point` when user asks 'where is Do Not Disturb?', 'wo schalte ich Nicht stören ein?', 'show me the Focus toggle' (`risk: 'safe'`)."
        ),
    },
    {
        "id": "macos_tr_volume_brightness",
        "count": 18,
        "app_hints": ["Control Center", "System Settings"],
        "spec": MACOS_SHORTCUT_RULES + (
            "\nTRAINING BATCH (18 rows, EN + DE + noisy ASR): Volume & Brightness in Control Center and System Settings (Sound / Displays)! "
            "(6) Volume slider `scroll`: `target_id` = `Sound`/`Output volume`/`Lautstärke` `AXSlider`, `text: 'up'` (louder / 'mach lauter') or `text: 'down'` (quieter / 'mach leiser'), `risk: 'safe'`. "
            "(6) Brightness slider `scroll`: `target_id` = `Display`/`Brightness`/`Helligkeit` `AXSlider`, `text: 'up'` (brighter / 'mach heller') or `text: 'down'` (dimmer / 'mach den Bildschirm dunkler'), `risk: 'safe'`. "
            "(4) `click` on `Mute`/`Ton aus`/`True Tone`/`Night Shift`/`Automatically adjust brightness` (`risk: 'safe'`). "
            "(2) `point` asking where brightness or sound slider is (`risk: 'safe'`)."
        ),
    },
]


def load_avoid_sets(paths: list[Path]) -> tuple[set[tuple[str, str]], set[str]]:
    wins: set[tuple[str, str]] = set()
    goals: set[str] = set()
    for p in paths:
        if not p.is_file():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                inp = json.loads(json.loads(ln)["messages"][0]["content"])
            except Exception:
                continue
            if "app_name" in inp and "window_title" in inp:
                wins.add((inp["app_name"], inp["window_title"]))
            if "user_goal" in inp:
                goals.add(inp["user_goal"].strip().lower())
    return wins, goals


def run_batches(
    split_name: str,
    batches: list[dict[str, Any]],
    captures: list[dict[str, Any]],
    api_key: str,
    rng: random.Random,
    avoid_wins: set[tuple[str, str]],
    avoid_goals: set[str],
    jd_blob: str,
    perturb_ids: bool,
) -> list[dict[str, Any]]:
    out_rows: list[dict[str, Any]] = []
    for batch in batches:
        ckpt = CHECKPOINT_DIR / f"{batch['id']}.json"
        rows = gd.run_split_pipeline(
            split_name=split_name,
            batches=[batch],
            captures=captures,
            api_key=api_key,
            checkpoint_path=ckpt,
            perturb_ids=perturb_ids,
            rng=rng,
            avoid_windows=avoid_wins,
            avoid_goals=avoid_goals,
            jd_blob_lower=jd_blob,
        )
        for r in rows:
            inp = json.loads(r["messages"][0]["content"])
            avoid_wins.add((inp["app_name"], inp["window_title"]))
            avoid_goals.add(inp["user_goal"].strip().lower())
            out_rows.append(r)
    return out_rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", default=str(Path.home() / ".config" / "gemini" / "hackathon.key"))
    ap.add_argument("--only", choices=["all", "test", "train"], default="all")
    args = ap.parse_args()

    api_key = gd.load_gemini_api_key(Path(args.key_file))
    captures = gd.load_ax_captures(gd.DEFAULT_CAPTURES_FILE)
    jd_blob = (DATA_DIR / "job_description.json").read_text(encoding="utf-8").lower()
    jd = json.loads((DATA_DIR / "job_description.json").read_text(encoding="utf-8"))
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    avoid_files = [
        DATA_DIR / "train.jsonl",
        DATA_DIR / "test.jsonl",
        DATA_DIR / "train_youtube_spotify.jsonl",
        DATA_DIR / "test_youtube_spotify.jsonl",
        DATA_DIR / "usecase_seeds.jsonl",
        DATA_DIR / "youtube_spotify_heldout.jsonl",
        DATA_DIR / "test_demo_scenarios.jsonl",
        DATA_DIR / "test_adversarial_safety.jsonl",
        DATA_DIR / "train_r3_hardening.jsonl",
        DATA_DIR / "train_r4_surgical.jsonl",
        DATA_DIR / "train_andrii_converted.jsonl",
    ]
    avoid_wins, avoid_goals = load_avoid_sets(avoid_files)
    rng = random.Random(20261205)

    test_path = DATA_DIR / "test_macos_shortcuts.jsonl"
    train_path = DATA_DIR / "train_macos_shortcuts.jsonl"

    if args.only in {"all", "test"}:
        test_rows = run_batches(
            split_name="test",
            batches=TEST_BATCHES,
            captures=captures,
            api_key=api_key,
            rng=rng,
            avoid_wins=avoid_wins,
            avoid_goals=avoid_goals,
            jd_blob=jd_blob,
            perturb_ids=True,
        )
        test_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in test_rows) + "\n",
            encoding="utf-8",
        )
        errors: list[str] = []
        _, acts, risks, _ = vd.validate_split(
            test_path,
            expected_rows=60,
            max_total_length=12000,
            system_prompt_len=len(jd["task_description"]),
            errors=errors,
        )
        hotkeys = Counter(
            json.loads(r["messages"][1]["content"])["keys"]
            for r in test_rows
            if json.loads(r["messages"][1]["content"])["action"] == "hotkey"
        )
        meta = {
            "name": "BIP Locked Held-Out: macOS System Shortcuts & Window Management",
            "locked": True,
            "total_rows": len(test_rows),
            "actions": dict(acts),
            "risks": dict(risks),
            "hotkeys": dict(hotkeys),
            "generator_model": "gemini-4-neon",
            "seed": 20261205,
        }
        (DATA_DIR / "test_macos_shortcuts.meta.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"[macos-shortcuts] TEST written: {len(test_rows)} rows | actions={dict(acts)} | risks={dict(risks)}")
        print(f"[macos-shortcuts] TEST hotkeys: {dict(hotkeys)}")
        if errors:
            for e in errors[:15]:
                print("  TEST ERR:", e, file=sys.stderr)
            return 1
    else:
        # Ensure test_macos_shortcuts is in avoid_sets when running train-only
        t_wins, t_goals = load_avoid_sets([test_path])
        avoid_wins |= t_wins
        avoid_goals |= t_goals

    if args.only in {"all", "train"}:
        train_rows = run_batches(
            split_name="train",
            batches=TRAIN_BATCHES,
            captures=captures,
            api_key=api_key,
            rng=rng,
            avoid_wins=avoid_wins,
            avoid_goals=avoid_goals,
            jd_blob=jd_blob,
            perturb_ids=False,
        )
        train_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n",
            encoding="utf-8",
        )
        errors = []
        _, acts, risks, _ = vd.validate_split(
            train_path,
            expected_rows=100,
            max_total_length=12000,
            system_prompt_len=len(jd["task_description"]),
            errors=errors,
        )
        hotkeys = Counter(
            json.loads(r["messages"][1]["content"])["keys"]
            for r in train_rows
            if json.loads(r["messages"][1]["content"])["action"] == "hotkey"
        )
        print(f"[macos-shortcuts] TRAIN written: {len(train_rows)} rows | actions={dict(acts)} | risks={dict(risks)}")
        print(f"[macos-shortcuts] TRAIN hotkeys: {dict(hotkeys)}")
        if errors:
            for e in errors[:15]:
                print("  TRAIN ERR:", e, file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
