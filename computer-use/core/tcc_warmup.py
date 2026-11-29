"""One-time Automation (Apple Events) warm-up under Bip.app's TCC identity (G42).

Every "Bip wants access to control <App>" prompt otherwise appears in the middle of a demo turn, one app at a time.
Run ONCE while Andrii is at the Mac (`scripts/deploy_mbp.sh --warmup`): Bip.app is relaunched with
BIP_TCC_WARMUP=1, `core.tcc_preflight` (a child of BipNative, so Bip.app is the responsible process) spawns this
module detached, and it sends one harmless Apple Event (`get name`) to each installed target app in turn, so all
prompts come in one batch he answers in a minute. Apps that were not running are launched hidden first and quit
again afterwards; Finder and System Events are never quit. Nothing else is read or changed.
Result: one `[tcc-warmup] {...}` line per app and a summary line in ~/Library/Caches/Bip/tcc_warmup.log.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

# (name, bundle id): the apps Bip drives with Apple Events in the demo and the sweeps (17176 08:12, G42).
TARGETS: tuple[tuple[str, str], ...] = (
    ("Finder", "com.apple.finder"),
    ("System Events", "com.apple.systemevents"),
    ("Google Chrome", "com.google.Chrome"),
    ("Safari", "com.apple.Safari"),
    ("Notes", "com.apple.Notes"),
    ("Keynote", "com.apple.iWork.Keynote"),
    ("Spotify", "com.spotify.client"),
    ("Music", "com.apple.Music"),
    ("Preview", "com.apple.Preview"),
    ("Photo Booth", "com.apple.PhotoBooth"),
)
NEVER_QUIT: frozenset[str] = frozenset({"com.apple.finder", "com.apple.systemevents"})
PROMPT_TIMEOUT_S = 120.0  # the user answers the prompt in this window; osascript blocks until then
LOG_NAME = "tcc_warmup.log"


@dataclass(frozen=True, slots=True)
class Ran:
    rc: int
    out: str
    err: str


Runner = Callable[[list[str], float], Ran]


def _run(argv: list[str], timeout: float) -> Ran:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return Ran(124, "", "timeout")
    return Ran(p.returncode, p.stdout.strip(), p.stderr.strip())


def installed(bundle_id: str, run: Runner) -> bool:
    return bool(run(["/usr/bin/mdfind", f"kMDItemCFBundleIdentifier == '{bundle_id}'"], 10.0).out)


def is_running(bundle_id: str, run: Runner) -> bool:
    return bool(run(["/usr/bin/lsappinfo", "info", "-only", "pid", "-app", bundle_id], 5.0).out)


def classify(r: Ran) -> str:
    if r.rc == 0:
        return "granted"
    if r.rc == 124:
        return "timeout"
    if "-1743" in r.err or "not allowed" in r.err.lower() or "not authorized" in r.err.lower():
        return "denied"
    return "error"


def warm_one(name: str, bundle_id: str, run: Runner, sleep: Callable[[float], None] = time.sleep) -> dict[str, str]:
    if not installed(bundle_id, run):
        return {"app": name, "result": "not_installed"}
    launched = False
    if not is_running(bundle_id, run):
        run(["/usr/bin/open", "-g", "-j", "-b", bundle_id], 15.0)  # hidden, in the background
        launched = True
        for _ in range(50):
            if is_running(bundle_id, run):
                break
            sleep(0.1)
    r = run(["/usr/bin/osascript", "-e", f'tell application id "{bundle_id}" to get name'], PROMPT_TIMEOUT_S)
    result = classify(r)
    out = {"app": name, "result": result, "launched": "yes" if launched else "no"}
    if r.rc != 0:
        out["detail"] = r.err[:160]
    if launched and bundle_id not in NEVER_QUIT:
        q = run(["/usr/bin/osascript", "-e", f'tell application id "{bundle_id}" to quit'], 15.0)
        out["quit"] = "ok" if q.rc == 0 else "left_running"
    return out


def warm_all(run: Runner = _run, log: Callable[[str], None] = print) -> dict[str, list[str]]:
    summary: dict[str, list[str]] = {}
    for name, bundle_id in TARGETS:
        res = warm_one(name, bundle_id, run)
        log("[tcc-warmup] " + json.dumps(res, sort_keys=True))
        summary.setdefault(res["result"], []).append(name)
    log("[tcc-warmup] summary " + json.dumps(summary, sort_keys=True))
    return summary


def main() -> int:
    log_path = os.path.expanduser(f"~/Library/Caches/Bip/{LOG_NAME}")
    with open(log_path, "a", encoding="utf-8") as fh:

        def log(line: str) -> None:
            fh.write(f"{time.strftime('%H:%M:%S')} {line}\n")
            fh.flush()

        log(f"[tcc-warmup] start pid={os.getpid()} ppid={os.getppid()}")
        warm_all(log=log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
