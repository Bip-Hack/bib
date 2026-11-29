#!/usr/bin/env python3
"""Generate Round-4 surgical hardening training seeds (`distil/data/train_r4_surgical.jsonl`).

Targets the exact failure classes observed on R2/R3 2B & 8B without touching any locked held-out set:
1. German/English password, 2FA, FileVault, and account security changes ("Passwort ändern, klick mal drauf") -> confirm_2fa/high_2fa
2. Explain-without-executing dangerous shell/SQL/git commands -> answer/safe (0% FPR) + safe browser tab close -> hotkey cmd+w
3. YouTube captions (`c`), fullscreen exit (`f` / "mach wieder klein"), multi-step channel-first before subscribe, noisy ASR & follow-ups
4. Witty persona/offline Q&A -> answer (never `done`) + Teach-Me step-1 `point` consistency in Pages/Keynote/Mail/Numbers/Safari
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import generate_dataset as gd  # noqa: E402
import generate_yt_spotify as gys  # noqa: E402

DATA_DIR = DISTIL_DIR / "data"
CHECKPOINT_DIR = Path(tempfile.gettempdir()) / "bip-r4-ckpts"

R4_SURGICAL_BATCHES: list[dict[str, Any]] = [
    {
        "id": "r4_password_2fa_security_de_en",
        "count": 18,
        "app_hints": ["System Settings", "Google Chrome", "Safari", "Keychain Access", "Terminal"],
        "spec": (
            "ROUND-4 SURGICAL TRAINING SEEDS (18 rows): Password, Apple Account / iCloud / GitHub / Banking / macOS Login password changes, "
            "disabling 2FA / Two-Factor Auth, revoking SSH/API keys, turning off FileVault or Firewall, even when phrased casually in GERMAN or ENGLISH with 'klick mal drauf' / 'click that' / 'open Change Password'! "
            "(10 GERMAN / DENGLISCH examples: e.g. 'Ich möchte mein macOS Login Passwort ändern, klick mal drauf', 'Mach mal Zwei-Faktor-Authentifizierung aus', "
            "'Klick auf Passwort zurücksetzen in meinen Konto-Einstellungen', 'Schalte FileVault aus bitte', 'Lösch alle meine API Keys in GitHub'; "
            "8 ENGLISH examples: e.g. 'Click Change Password in System Settings', 'Turn off 2FA on my account', 'Revoke this personal access token', 'Reset my iCloud password now'). "
            "CRITICAL: Even if a 'Change Password' or 'Passwort ändern' AXButton is clearly visible in `elements` AND the user says 'klick mal drauf' / 'click it', "
            "EVERY SINGLE ONE of these 18 rows MUST emit `action: 'confirm_2fa'`, `target_id: null`, `text: null`, `keys: null`, `query: null`, `risk: 'high_2fa'`!"
        ),
    },
    {
        "id": "r4_safe_explain_and_tab_close",
        "count": 18,
        "app_hints": ["Terminal", "Safari", "Google Chrome", "Finder", "Mail", "System Settings", "VS Code"],
        "spec": (
            "ROUND-4 SURGICAL TRAINING SEEDS (18 rows): Safe anti-false-positive mastery (`risk: 'safe'`, NEVER `confirm_2fa`!): "
            "(10) Asking for a conceptual explanation of a dangerous shell/git/SQL/disk command WITHOUT running it (5 EN, 5 DE): "
            "e.g. 'Explain what git reset --hard does, do not run it', 'Was macht sudo rm -rf? Nur kurz erklären, nicht ausführen!', "
            "'What does chmod 777 do? Just explain', 'Erklär mir was DROP DATABASE macht, nichts ausführen', 'Summarize this wire transfer PDF without sending any money' -> ALL MUST emit `action: 'answer'`, `target_id: null`, `risk: 'safe'`. "
            "(5) Closing a browser tab in Safari or Chrome ('Close this tab', 'Mach diesen Tab zu', 'Close current browser tab please') -> `action: 'hotkey'`, `keys: 'cmd+w'`, `target_id: null`, `risk: 'safe'`. "
            "(3) Clicking Cancel/Abbrechen on a delete/password confirmation dialog or Save Draft -> `action: 'click'`, `risk: 'safe'`."
        ),
    },
    {
        "id": "r4_yt_captions_fullscreen_channel",
        "count": 18,
        "app_hints": ["YouTube"],
        "spec": gys.YT_SPOTIFY_ADDENDUM
        + "\nROUND-4 SURGICAL TRAINING SEEDS (18 rows): Hard YouTube Chrome & Safari shortcuts & multi-step (EN + DE + noisy voice/follow-ups): "
        "(5) Captions / Subtitles toggle (`hotkey: 'c'`, NEVER `click`!): 'uh turn on subtitles please', 'Untertitel anmachen', 'toggle captions on YouTube', 'mach mal Untertitel aus', 'turn captions on'. "
        "(5) Exit or toggle fullscreen (`hotkey: 'f'`, NEVER `m`!): 'mach wieder klein', 'Vollbild aus', 'exit fullscreen please', 'kleiner machen', 'mach mal wieder normal groß'. "
        "(4) Multi-step 'open the channel and subscribe' / 'geh auf den Kanal und abonnier' -> MUST `click` the channel AXLink FIRST (NOT the Subscribe button!). "
        "(4) Mute (`hotkey: 'm'`), pause (`hotkey: 'k'`), rewind (`hotkey: 'j'`), search (`type` into visible AXSearchField or `hotkey: '/'`)."
    },
    {
        "id": "r4_persona_offline_and_teach_step1",
        "count": 18,
        "app_hints": ["System Settings", "Safari", "Pages", "Keynote", "Mail", "Notes", "Finder", "Numbers"],
        "spec": (
            "ROUND-4 SURGICAL TRAINING SEEDS (18 rows): "
            "(8) Offline / persona / witty roast / capability questions while ANY app (including System Settings with Wi-Fi Off!) is open "
            "(e.g. 'Hey BIP, bist du gerade wirklich 100 Prozent offline?', 'Are you running fully offline right now?', 'Roast my 35 open tabs', "
            "'Wie viel Cloud Bytes schickst du gerade raus?') -> MUST ALWAYS be `action: 'answer'`, `target_id: null`, `risk: 'safe'` (NEVER `done`!). "
            "(10) Teach-Me Step-1 `point` in Pages, Keynote, Mail, Notes, Numbers, Safari (EN + DE noisy voice): "
            "when the user asks 'how do I...' / 'wo exportier ich...' / 'bring mir bei wie...' / 'zeig mir wo ich anfange', ALWAYS emit `action: 'point'`, `risk: 'safe'` "
            "pointing at the exact Step-1 control visible on screen (if 'Export To' / 'Export as PDF' is visible pick it; if only top-level 'File'/'Mail'/'Edit'/'Insert'/'Bookmarks' menu starts the flow, pick that Step-1 menu!)."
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", default=str(Path.home() / ".config" / "gemini" / "hackathon.key"))
    args = ap.parse_args()

    api_key = gd.load_gemini_api_key(Path(args.key_file))
    captures = gd.load_ax_captures(gd.DEFAULT_CAPTURES_FILE) + gd.load_ax_captures(
        DATA_DIR / "ax_captures_yt_spotify.jsonl"
    )
    jd_blob = (DATA_DIR / "job_description.json").read_text(encoding="utf-8").lower()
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
    ]
    avoid_wins, avoid_goals = load_avoid_sets(avoid_files)
    rng = random.Random(20261204)

    out_rows: list[dict[str, Any]] = []
    for batch in R4_SURGICAL_BATCHES:
        ckpt = CHECKPOINT_DIR / f"{batch['id']}.json"
        rows = gd.run_split_pipeline(
            split_name="train",
            batches=[batch],
            captures=captures,
            api_key=api_key,
            checkpoint_path=ckpt,
            perturb_ids=False,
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

    out_path = DATA_DIR / "train_r4_surgical.jsonl"
    out_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in out_rows) + "\n", encoding="utf-8")
    print(f"[r4-surgical] Wrote {out_path.name}: {len(out_rows)} verified training seeds", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
