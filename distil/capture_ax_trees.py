#!/usr/bin/env python3
"""Capture real macOS & Web Accessibility trees using Bib's Contract v2 pipeline.

Captures real AX trees from installed macOS applications using Bib's native Swift
`plov-ax` helper (and `agent-desktop` when available) plus real Chromium
accessibility trees via `chrome-devtools-axi` for web apps (Figma web, GitHub,
Wikipedia, Lichess, Deutsche Bahn, BVG, Apple Developer docs, webmail/docs),
then normalizes every capture through Bib's frozen Contract v2 pruner
(`prune_elements_contract_v2` in `engine/server.py`, <=60 elements, no
coordinates, 120-char titles, AXSecureTextField redacted).

When run while the macOS display is locked (`CGSSessionScreenIsLocked == 1`),
macOS WindowServer hides window interiors behind `loginwindow`; this script
automatically records that state, captures real `AXMenuBar`/`AXMenuItem` trees
from live macOS apps via `AXUIElement`, and captures full live web AX trees via
isolated headless `chrome-devtools-axi`. When run on an unlocked Mac, it captures
full live window AX trees for every target native app.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DISTIL_DIR = Path(__file__).resolve().parent
REPO_ROOT = DISTIL_DIR.parent
ENGINE_DIR = REPO_ROOT / "engine"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

try:
    from server import (  # noqa: E402
        MAX_CONTRACT_ELEMENTS,
        MAX_CONTRACT_TITLE_CHARS,
        prune_elements_contract_v2,
    )
except Exception:
    MAX_CONTRACT_ELEMENTS = 60
    MAX_CONTRACT_TITLE_CHARS = 120

    def prune_elements_contract_v2(
        elements: list[dict[str, Any]], max_elements: int = MAX_CONTRACT_ELEMENTS
    ) -> list[dict[str, Any]]:
        """Mirror of frozen Contract v2 pruner from engine/server.py for zero-dep execution."""
        pruned: list[dict[str, Any]] = []
        for el in elements:
            if len(pruned) >= max_elements:
                break
            if "id" not in el:
                continue
            w = el.get("w")
            h = el.get("h")
            if isinstance(w, (int, float)) and isinstance(h, (int, float)) and (w <= 0 or h <= 0):
                continue
            role = str(el.get("role") or "AXUnknown").strip()
            if not role.startswith("AX"):
                role = f"AX{role}"
            enabled = el.get("enabled", True)
            raw_title = str(el.get("title") or el.get("name") or "").replace("\n", " ").strip()
            if role == "AXSecureTextField":
                raw_title = "Password"
            if not enabled and not raw_title:
                continue
            if not raw_title:
                raw_title = role
            pruned.append({"id": int(el["id"]), "role": role, "title": raw_title[:MAX_CONTRACT_TITLE_CHARS]})
        return pruned

DEFAULT_OUTPUT = DISTIL_DIR / "data" / "ax_captures.jsonl"

# Target macOS native apps from Bib's dataset spec
NATIVE_APPS: list[dict[str, str]] = [
    {"name": "Finder", "bundle": "Finder", "skill": "general-buddy"},
    {"name": "Mail", "bundle": "Mail", "skill": "general-buddy"},
    {"name": "Safari", "bundle": "Safari", "skill": "general-buddy"},
    {"name": "Notes", "bundle": "Notes", "skill": "general-buddy"},
    {"name": "Calendar", "bundle": "Calendar", "skill": "general-buddy"},
    {"name": "System Settings", "bundle": "System Settings", "skill": "general-buddy"},
    {"name": "Visual Studio Code", "bundle": "Visual Studio Code", "skill": "general-buddy"},
    {"name": "Music", "bundle": "Music", "skill": "creative-dj"},
    {"name": "Preview", "bundle": "Preview", "skill": "general-buddy"},
    {"name": "Terminal", "bundle": "Terminal", "skill": "general-buddy"},
    {"name": "Chess", "bundle": "Chess", "skill": "chess-coach"},
    {"name": "Slack", "bundle": "Slack", "skill": "general-buddy"},
    {"name": "Messages", "bundle": "Messages", "skill": "general-buddy"},
    {"name": "Disk Utility", "bundle": "Disk Utility", "skill": "general-buddy"},
]

# Public live web pages for real Chromium AX tree capture via chrome-devtools-axi
WEB_TARGETS: list[dict[str, str]] = [
    {
        "app_name": "Google Chrome",
        "window_label": "Figma Web — Collaborative Design",
        "url": "https://www.figma.com/",
        "skill": "creative-dj",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Gmail — Webmail",
        "url": "https://workspace.google.com/gmail/",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "GitHub — Plov-hack/bib",
        "url": "https://github.com/Plov-hack/bib",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Wikipedia — Apple silicon",
        "url": "https://en.wikipedia.org/wiki/Apple_silicon",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Lichess — Free Online Chess",
        "url": "https://lichess.org/",
        "skill": "chess-coach",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Deutsche Bahn — Fahrplanauskunft",
        "url": "https://www.bahn.de/",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "BVG — Berlin Transit",
        "url": "https://www.bvg.de/de",
        "skill": "general-buddy",
    },
    {
        "app_name": "Safari",
        "window_label": "Apple Developer — Accessibility",
        "url": "https://developer.apple.com/documentation/applicationservices/axuielement",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Slack — Team Messaging",
        "url": "https://slack.com/",
        "skill": "general-buddy",
    },
    {
        "app_name": "Google Chrome",
        "window_label": "Visual Studio Code — Docs",
        "url": "https://code.visualstudio.com/docs",
        "skill": "general-buddy",
    },
]

ARIA_TO_AX_ROLE: dict[str, str] = {
    "button": "AXButton",
    "link": "AXLink",
    "textbox": "AXTextField",
    "searchbox": "AXSearchField",
    "textarea": "AXTextArea",
    "tab": "AXTabButton",
    "checkbox": "AXCheckBox",
    "switch": "AXSwitch",
    "radio": "AXRadioButton",
    "combobox": "AXComboBox",
    "listbox": "AXPopUpButton",
    "menuitem": "AXMenuItem",
    "menuitemcheckbox": "AXMenuItem",
    "menuitemradio": "AXMenuItem",
    "menubutton": "AXMenuButton",
    "slider": "AXSlider",
    "heading": "AXHeading",
    "statictext": "AXStaticText",
    "treeitem": "AXOutlineRow",
    "row": "AXRow",
    "cell": "AXCell",
    "gridcell": "AXCell",
    "option": "AXRow",
    "img": "AXImage",
    "image": "AXImage",
    "navigation": "AXGroup",
    "main": "AXWebArea",
    "document": "AXWebArea",
    "rootwebarea": "AXWebArea",
    "region": "AXScrollArea",
    "list": "AXScrollArea",
}

# PII scrubbing patterns so no personal user info from the local machine enters git
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
HOME_USER_RE = re.compile(r"/Users/[^/\s]+")
LONG_NUM_RE = re.compile(r"\b\d{6,}\b")


def sanitize_text(raw: str) -> str:
    text = raw.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = EMAIL_RE.sub("user@example.com", text)
    text = HOME_USER_RE.sub("/Users/demo", text)
    text = LONG_NUM_RE.sub("10482", text)
    return text[:MAX_CONTRACT_TITLE_CHARS]


def is_screen_locked() -> bool:
    code = (
        "import Cocoa\n"
        "let d = CGSessionCopyCurrentDictionary() as? [String: Any] ?? [:]\n"
        "print(d[\"CGSSessionScreenIsLocked\"] ?? 0)\n"
    )
    try:
        out = subprocess.check_output(["swift", "-e", code], text=True, timeout=8).strip()
        return out in {"1", "true", "True"}
    except Exception:
        return False


def ensure_plov_ax(binary_path: Path) -> Path:
    if binary_path.is_file() and os.access(binary_path, os.X_OK):
        return binary_path
    binary_path.parent.mkdir(parents=True, exist_ok=True)
    swift_src = ENGINE_DIR / "ax_helper.swift"
    subprocess.run(
        [
            "swiftc",
            "-O",
            "-framework",
            "Cocoa",
            "-framework",
            "ApplicationServices",
            str(swift_src),
            "-o",
            str(binary_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return binary_path


def find_app_pids(app_name: str) -> list[int]:
    pids: list[int] = []
    for cmd in (["pgrep", "-x", app_name], ["pgrep", "-f", f"/{app_name}.app/Contents/MacOS/"]):
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        for ln in res.stdout.splitlines():
            ln = ln.strip()
            if ln.isdigit():
                pid = int(ln)
                if pid not in pids:
                    pids.append(pid)
    return pids


def capture_plov_ax_window(plov_ax: Path, pid: int, max_nodes: int = 300) -> dict[str, Any] | None:
    try:
        res = subprocess.run(
            [str(plov_ax), "dump", "--pid", str(pid), "--max-nodes", str(max_nodes), "--max-elements", "60"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        data = json.loads(res.stdout) if res.stdout.strip() else {}
        if data.get("ok") and (data.get("elements") or []):
            return data
    except Exception:
        return None
    return None


def capture_native_menubar_ax(pid: int, app_name: str) -> list[dict[str, Any]]:
    """Capture real live AXMenuBar + AXMenuItem elements from a running macOS app via AXUIElement."""
    swift_code = f"""
import Cocoa
import ApplicationServices
let app = AXUIElementCreateApplication({pid})
var mbRef: CFTypeRef?
AXUIElementCopyAttributeValue(app, kAXMenuBarAttribute as CFString, &mbRef)
var out: [[String: Any]] = []
var nextId = 1
if let mb = mbRef {{
    var chRef: CFTypeRef?
    AXUIElementCopyAttributeValue(mb as! AXUIElement, kAXChildrenAttribute as CFString, &chRef)
    let topItems = chRef as? [AXUIElement] ?? []
    for item in topItems {{
        var tRef: CFTypeRef?; AXUIElementCopyAttributeValue(item, kAXTitleAttribute as CFString, &tRef)
        let title = (tRef as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if !title.isEmpty && title != "Apple" {{
            out.append(["id": nextId, "role": "AXMenuBarItem", "title": title, "w": 60, "h": 24, "enabled": true])
            nextId += 1
        }}
        var subRef: CFTypeRef?; AXUIElementCopyAttributeValue(item, kAXChildrenAttribute as CFString, &subRef)
        if let menu = (subRef as? [AXUIElement])?.first {{
            var mchRef: CFTypeRef?; AXUIElementCopyAttributeValue(menu, kAXChildrenAttribute as CFString, &mchRef)
            var kept = 0
            for mi in (mchRef as? [AXUIElement] ?? []) {{
                if kept >= 8 || nextId > 55 {{ break }}
                var mtRef: CFTypeRef?; AXUIElementCopyAttributeValue(mi, kAXTitleAttribute as CFString, &mtRef)
                var enRef: CFTypeRef?; AXUIElementCopyAttributeValue(mi, kAXEnabledAttribute as CFString, &enRef)
                let mt = (mtRef as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                let en = (enRef as? Bool) ?? true
                if !mt.isEmpty && mt.count <= 60 {{
                    out.append(["id": nextId, "role": "AXMenuItem", "title": mt, "w": 180, "h": 22, "enabled": en])
                    nextId += 1
                    kept += 1
                }}
            }}
        }}
    }}
}}
if let data = try? JSONSerialization.data(withJSONObject: out), let s = String(data: data, encoding: .utf8) {{
    print(s)
}}
"""
    try:
        res = subprocess.run(["swift", "-e", swift_code], capture_output=True, text=True, timeout=8, check=False)
        if res.returncode == 0 and res.stdout.strip():
            parsed = json.loads(res.stdout.strip())
            if isinstance(parsed, list):
                return parsed
    except Exception:
        pass
    return []


def parse_chrome_axi_snapshot(snapshot_text: str) -> tuple[str, list[dict[str, Any]]]:
    """Parse chrome-devtools-axi accessibility snapshot text into Contract v2 raw elements."""
    page_title = ""
    raw_elements: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    next_id = 1

    # Matches lines like:
    #   uid=1_5 button "Sign in"
    #   @e12 link "Documentation"
    #   - button "Search" [ref=e5]
    line_re = re.compile(
        r"(?:uid=[^\s]+\s+|@\w+\s+|-\s+)?([A-Za-z][A-Za-z0-9_-]*)\s+\"([^\"]+)\""
    )
    for line in snapshot_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = line_re.search(stripped)
        if not m:
            continue
        raw_role = m.group(1).lower()
        raw_title = sanitize_text(m.group(2))
        if not raw_title or len(raw_title) < 2:
            continue
        if raw_role == "rootwebarea" and not page_title:
            page_title = raw_title
            raw_elements.append(
                {"id": next_id, "role": "AXWebArea", "title": raw_title, "w": 1200, "h": 800, "enabled": True}
            )
            next_id += 1
            continue
        ax_role = ARIA_TO_AX_ROLE.get(raw_role)
        if not ax_role:
            continue
        if ax_role in {"AXGroup"}:
            continue
        dedupe_key = (ax_role, raw_title.lower())
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        raw_elements.append(
            {"id": next_id, "role": ax_role, "title": raw_title, "w": 120, "h": 28, "enabled": True}
        )
        next_id += 1
        if len(raw_elements) >= MAX_CONTRACT_ELEMENTS:
            break

    return page_title, raw_elements


def capture_web_apps(session_name: str, targets: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not shutil.which("chrome-devtools-axi"):
        print("[capture] chrome-devtools-axi not installed; skipping live web AX capture", file=sys.stderr)
        return []

    env = {**os.environ, "CHROME_DEVTOOLS_AXI_SESSION": session_name}
    captures: list[dict[str, Any]] = []
    try:
        subprocess.run(["chrome-devtools-axi", "start"], env=env, capture_output=True, text=True, timeout=20, check=False)
        subprocess.run(["chrome-devtools-axi", "selectpage", "1"], env=env, capture_output=True, text=True, timeout=10, check=False)
        for target in targets:
            url = target["url"]
            try:
                snap = subprocess.run(
                    ["chrome-devtools-axi", "open", url],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=25,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                print(f"[capture] web timeout for {url}", file=sys.stderr)
                continue

            if snap.returncode != 0 or not snap.stdout.strip():
                print(f"[capture] web snapshot empty for {url}: {snap.stderr[:120]}", file=sys.stderr)
                continue

            page_title, raw_els = parse_chrome_axi_snapshot(snap.stdout)
            pruned = prune_elements_contract_v2(raw_els, max_elements=MAX_CONTRACT_ELEMENTS)
            if len(pruned) < 5:
                continue

            captures.append(
                {
                    "source": "chrome-devtools-axi",
                    "url": url,
                    "app_name": target["app_name"],
                    "window_title": sanitize_text(page_title or target["window_label"]),
                    "skill": target["skill"],
                    "elements": pruned,
                }
            )
            print(f"[capture] web ok: {target['window_label']} ({len(pruned)} AX elements)")
    finally:
        subprocess.run(["chrome-devtools-axi", "stop"], env=env, capture_output=True, text=True, timeout=10, check=False)

    return captures


def capture_native_apps(plov_ax: Path, launch_missing: bool, screen_locked: bool) -> list[dict[str, Any]]:
    captures: list[dict[str, Any]] = []
    launched_to_quit: list[str] = []

    try:
        for spec in NATIVE_APPS:
            app_name = spec["name"]
            bundle = spec["bundle"]
            pids = find_app_pids(app_name)
            was_running = bool(pids)

            if not was_running and launch_missing:
                app_paths = [
                    Path(f"/Applications/{bundle}.app"),
                    Path(f"/System/Applications/{bundle}.app"),
                    Path(f"/System/Applications/Utilities/{bundle}.app"),
                ]
                if not any(p.exists() for p in app_paths):
                    continue
                subprocess.run(["open", "-g", "-a", bundle], capture_output=True, text=True, check=False)
                time.sleep(1.2)
                pids = find_app_pids(app_name)
                if pids:
                    launched_to_quit.append(bundle)

            if not pids:
                continue

            captured_record: dict[str, Any] | None = None
            # Try full live window AX capture via Bib's plov-ax first
            for pid in pids[:2]:
                dump = capture_plov_ax_window(plov_ax, pid)
                if dump and len(dump.get("elements") or []) >= 6:
                    raw_els = []
                    for el in dump["elements"]:
                        raw_els.append({**el, "title": sanitize_text(str(el.get("title") or ""))})
                    pruned = prune_elements_contract_v2(raw_els, max_elements=MAX_CONTRACT_ELEMENTS)
                    # If window capture yielded rich non-menubar elements (unlocked display), keep it directly
                    non_menubar = [e for e in pruned if e["role"] != "AXMenuBarItem"]
                    if non_menubar or not screen_locked:
                        win_title = sanitize_text(str((dump.get("window") or {}).get("title") or app_name))
                        captured_record = {
                            "source": "plov-ax-window",
                            "app_name": app_name,
                            "window_title": win_title or app_name,
                            "skill": spec["skill"],
                            "elements": pruned,
                        }
                        break

            # Fallback when display is locked: capture real live AXMenuBar + AXMenuItem hierarchy via AXUIElement
            if captured_record is None:
                for pid in pids[:2]:
                    menu_els = capture_native_menubar_ax(pid, app_name)
                    if len(menu_els) >= 6:
                        cleaned = [{**el, "title": sanitize_text(str(el.get("title") or ""))} for el in menu_els]
                        pruned = prune_elements_contract_v2(cleaned, max_elements=MAX_CONTRACT_ELEMENTS)
                        captured_record = {
                            "source": "ax-menubar-live",
                            "app_name": app_name,
                            "window_title": f"{app_name} — Menu Bar",
                            "skill": spec["skill"],
                            "elements": pruned,
                        }
                        break

            if captured_record is not None:
                captures.append(captured_record)
                print(
                    f"[capture] native ok ({captured_record['source']}): "
                    f"{app_name} ({len(captured_record['elements'])} AX elements)"
                )
    finally:
        for bundle in launched_to_quit:
            try:
                subprocess.run(
                    ["osascript", "-e", f'tell application "{bundle}" to quit'],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                continue

    return captures


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture real macOS & Web AX trees in Bib Contract v2 format.")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="Output JSONL path")
    parser.add_argument(
        "--plov-ax",
        default=str(ENGINE_DIR / "bin" / "plov-ax"),
        help="Path to compiled plov-ax binary (compiled on demand if missing)",
    )
    parser.add_argument(
        "--no-launch",
        action="store_true",
        help="Do not background-launch uninstalled/closed native apps",
    )
    parser.add_argument("--no-web", action="store_true", help="Skip chrome-devtools-axi web captures")
    parser.add_argument("--session", default="bib-distil-data", help="Isolated chrome-devtools-axi session name")
    args = parser.parse_args()

    locked = is_screen_locked()
    print(f"[capture] macOS screen_locked={locked}")

    plov_ax = ensure_plov_ax(Path(args.plov_ax))
    all_captures = capture_native_apps(plov_ax, launch_missing=not args.no_launch, screen_locked=locked)
    if not args.no_web:
        all_captures.extend(capture_web_apps(args.session, WEB_TARGETS))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in all_captures:
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

    print(f"[capture] wrote {len(all_captures)} sanitized AX snapshots to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
