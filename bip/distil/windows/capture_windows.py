"""Capture real Windows UIA trees and render them as Bip [screen] blocks.

Run from the repo root with the engine venv:
    engine\\.venv\\Scripts\\python.exe bip\\distil\\windows\\capture_windows.py

Opens File Explorer, Settings, Notepad and Edge, dumps the foreground window with
engine/ax_windows.py, maps Mac AX roles to Bip's lowercase vocabulary (AXButton -> button)
and writes bip/distil/windows/captures.json. Closes the windows it opened.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "engine"))

import ax_windows  # noqa: E402

OUT = Path(__file__).with_name("captures.json")

TARGETS = [
    ("explorer_downloads", ["explorer.exe", str(Path.home() / "Downloads")]),
    ("explorer_documents", ["explorer.exe", str(Path.home() / "Documents")]),
    ("settings_home", ["cmd", "/c", "start", "", "ms-settings:"]),
    ("settings_display", ["cmd", "/c", "start", "", "ms-settings:display"]),
    ("notepad", ["notepad.exe"]),
    ("edge_newtab", ["cmd", "/c", "start", "", "msedge", "--new-window", "about:blank"]),
]


def bip_role(ax_role: str) -> str:
    return ax_role.removeprefix("AX").lower() or "group"


def render(dump: dict) -> dict:
    lines = []
    for i, el in enumerate(dump.get("elements") or [], start=1):
        title = str(el.get("title") or "").replace('"', "'").strip()
        line = f'e{i} {bip_role(str(el.get("role") or ""))} "{title}"'
        if el.get("enabled") is False:
            line += " disabled"
        lines.append(line)
    return {
        "app": (dump.get("app") or {}).get("name"),
        "window": (dump.get("window") or {}).get("title"),
        "screen": "\n".join(lines),
        "n": len(lines),
    }


def main() -> None:
    captures = {}
    for name, cmd in TARGETS:
        subprocess.Popen(cmd, shell=False)
        time.sleep(3.0)
        dump = ax_windows._dump_sync(400, 35, None)
        if dump.get("ok"):
            captures[name] = render(dump)
            print(name, captures[name]["app"], "|", captures[name]["window"], "|", captures[name]["n"], "elements")
        else:
            print(name, "capture failed:", dump.get("error"))
        if name != "settings_home":
            # Close what we opened (Alt+F4 on the foreground window we just captured).
            ax_windows.run_command_sync(["hotkey", "alt+f4", "--confirmed"])
            time.sleep(0.8)
    OUT.write_text(json.dumps(captures, indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
