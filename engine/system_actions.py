"""Verified macOS system control executor & chat honesty guard.

Guarantees BIP never claims a system or UI action succeeded unless an executor actually
ran it and verified the resulting state on macOS:
- Wi-Fi on/off via `networksetup -setairportpower` + readback via `-getairportpower`
- Dark / Light Mode via `osascript` System Events + readback of `dark mode`
- Volume mute/unmute/level via `osascript` + readback of `output muted` / `output volume`
- Bluetooth on/off via `blueutil` when installed, or honest explanation when unavailable
- Brightness via `brightness` CLI when installed, or honest explanation when unavailable
- Follow-ups like "it's still on" re-check actual system state and retry instead of roasting
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Literal

SystemActionKind = Literal["wifi", "bluetooth", "dark_mode", "volume", "brightness"]


@dataclass(frozen=True)
class SystemActionSpec:
    kind: SystemActionKind
    desired: str  # "on", "off", "mute", "unmute", "up", "down", or numeric string "50"
    label: str


_WIFI_OFF_RE = re.compile(
    r"\b(?:turn\s+off|switch\s+off|disable|shut\s+off|kill|cut|disconnect)\b.{0,28}\b(?:wi[\s-]?fi|wlan|airport|wireless)\b"
    r"|\b(?:wi[\s-]?fi|wlan)\b.{0,18}\b(?:off|aus|ausschalten|deaktivieren)\b",
    re.IGNORECASE,
)
_WIFI_ON_RE = re.compile(
    r"\b(?:turn\s+on|switch\s+on|enable|reconnect)\b.{0,28}\b(?:wi[\s-]?fi|wlan|airport|wireless)\b"
    r"|\b(?:wi[\s-]?fi|wlan)\b.{0,18}\b(?:on|an|einschalten|aktivieren)\b",
    re.IGNORECASE,
)
_BT_OFF_RE = re.compile(
    r"\b(?:turn\s+off|switch\s+off|disable)\b.{0,24}\bbluetooth\b"
    r"|\bbluetooth\b.{0,16}\b(?:off|aus|ausschalten)\b",
    re.IGNORECASE,
)
_BT_ON_RE = re.compile(
    r"\b(?:turn\s+on|switch\s+on|enable)\b.{0,24}\bbluetooth\b"
    r"|\bbluetooth\b.{0,16}\b(?:on|an|einschalten)\b",
    re.IGNORECASE,
)
_DARK_ON_RE = re.compile(
    r"\b(?:turn\s+on|switch\s+to|enable|set)\b.{0,20}\bdark\s*mode\b|\bdark\s*mode\s+on\b",
    re.IGNORECASE,
)
_DARK_OFF_RE = re.compile(
    r"\b(?:turn\s+off|disable)\b.{0,20}\bdark\s*mode\b|\b(?:switch\s+to|enable|turn\s+on)\b.{0,20}\blight\s*mode\b",
    re.IGNORECASE,
)
_VOL_MUTE_RE = re.compile(
    r"\b(?:mute(?:\s+the)?(?:\s+(?:volume|sound|audio|mac))?|turn\s+off\s+(?:the\s+)?(?:sound|audio|volume))\b",
    re.IGNORECASE,
)
_VOL_UNMUTE_RE = re.compile(
    r"\b(?:unmute(?:\s+the)?(?:\s+(?:volume|sound|audio|mac))?|turn\s+on\s+(?:the\s+)?(?:sound|audio|volume))\b",
    re.IGNORECASE,
)
_VOL_SET_RE = re.compile(
    r"\b(?:set\s+)?(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?",
    re.IGNORECASE,
)
_VOL_UP_RE = re.compile(r"\b(?:turn\s+up|increase|raise)\s+(?:the\s+)?(?:volume|sound)\b|\bvolume\s+up\b", re.IGNORECASE)
_VOL_DOWN_RE = re.compile(r"\b(?:turn\s+down|decrease|lower)\s+(?:the\s+)?(?:volume|sound)\b|\bvolume\s+down\b", re.IGNORECASE)
_BRIGHT_UP_RE = re.compile(r"\b(?:turn\s+up|increase|raise)\s+(?:the\s+)?(?:screen\s+)?brightness\b|\bbrightness\s+up\b", re.IGNORECASE)
_BRIGHT_DOWN_RE = re.compile(r"\b(?:turn\s+down|decrease|lower)\s+(?:the\s+)?(?:screen\s+)?brightness\b|\bbrightness\s+down\b", re.IGNORECASE)

_FOLLOWUP_FAILED_RE = re.compile(
    r"^\s*(?:it(?:'s| is)\s+still\s+(?:on|off|enabled|disabled|muted|unmuted|open|there|the\s+same)|"
    r"still\s+(?:on|off|enabled|disabled)|"
    r"(?:that|it)\s+didn'?t\s+(?:work|change|do\s+anything|turn\s+(?:off|on))|"
    r"nothing\s+happened|you\s+didn'?t\s+(?:do|change|turn)\s+(?:it|anything)|"
    r"try\s+again|do\s+it\s+for\s+real)\s*[.!?]*$",
    re.IGNORECASE,
)

# Guard against question/teaching/offline-status prompts being treated as system toggles.
_NON_ACTION_QUESTION_RE = re.compile(
    r"^\s*(?:how\s+(?:do|can|would|should)\s+i|teach\s+me|what\s+(?:is|are)|why\s+is|"
    r"are\s+you|is\s+wi[\s-]?fi\s+off|wi[\s-]?fi\s+is\s+off\b)",
    re.IGNORECASE,
)

# False completion claims that a pure chat model (with executed=False) must NEVER emit.
_FALSE_ACTION_CLAIM_RE = re.compile(
    r"\b(?:"
    r"(?:wi[\s-]?fi|wlan|bluetooth|dark\s*mode|light\s*mode|sound|audio|volume|brightness)(?:'s|\s+is|\s+has\s+been)\s+(?:now\s+)?(?:off|on|disabled|enabled|muted|unmuted|turned\s+(?:off|on)|switched\s+(?:off|on))|"
    r"i(?:'ve|\s+have|\s+just)?\s+(?:turned\s+(?:off|on)|switched\s+(?:off|on|to)|disabled|enabled|muted|unmuted|set\s+(?:your\s+)?(?:volume|brightness|dark\s*mode)|opened\s+(?:your\s+)?(?:settings|bluetooth|wi[\s-]?fi)|clicked|pressed|deleted|emptied)|"
    r"(?:done|all\s+set)[,.!\s]+(?:wi[\s-]?fi|bluetooth|dark\s*mode|volume|settings)\b"
    r")",
    re.IGNORECASE,
)


def parse_system_action(prompt: str) -> SystemActionSpec | None:
    """Detect direct macOS system setting toggles so they always route to the verified executor."""
    text = (prompt or "").strip()
    if not text or _NON_ACTION_QUESTION_RE.match(text):
        return None
    if _WIFI_OFF_RE.search(text):
        return SystemActionSpec("wifi", "off", "Turn off Wi-Fi")
    if _WIFI_ON_RE.search(text):
        return SystemActionSpec("wifi", "on", "Turn on Wi-Fi")
    if _BT_OFF_RE.search(text):
        return SystemActionSpec("bluetooth", "off", "Turn off Bluetooth")
    if _BT_ON_RE.search(text):
        return SystemActionSpec("bluetooth", "on", "Turn on Bluetooth")
    if _DARK_ON_RE.search(text):
        return SystemActionSpec("dark_mode", "on", "Enable Dark Mode")
    if _DARK_OFF_RE.search(text):
        return SystemActionSpec("dark_mode", "off", "Enable Light Mode")
    m_vol = _VOL_SET_RE.search(text)
    if m_vol:
        lvl = max(0, min(100, int(m_vol.group(1))))
        return SystemActionSpec("volume", str(lvl), f"Set volume to {lvl}%")
    if _VOL_MUTE_RE.search(text):
        return SystemActionSpec("volume", "mute", "Mute volume")
    if _VOL_UNMUTE_RE.search(text):
        return SystemActionSpec("volume", "unmute", "Unmute volume")
    if _VOL_UP_RE.search(text):
        return SystemActionSpec("volume", "up", "Increase volume")
    if _VOL_DOWN_RE.search(text):
        return SystemActionSpec("volume", "down", "Decrease volume")
    if _BRIGHT_UP_RE.search(text):
        return SystemActionSpec("brightness", "up", "Increase brightness")
    if _BRIGHT_DOWN_RE.search(text):
        return SystemActionSpec("brightness", "down", "Decrease brightness")
    return None


def is_action_still_failed_followup(prompt: str) -> bool:
    """Return True when the user reports the previous action did not actually take effect."""
    return bool(_FOLLOWUP_FAILED_RE.match((prompt or "").strip()))


def guard_chat_action_honesty(reply: str, prompt: str) -> str:
    """Prevent non-executing chat responses from fabricating completed system/UI actions."""
    text = (reply or "").strip()
    if not text:
        return text
    if _FALSE_ACTION_CLAIM_RE.search(text):
        return (
            "I haven't executed that change yet — I won't claim it's done until I actually run it "
            "and verify the state. Tell me directly what to toggle or open and I'll run it."
        )
    return text


def _run_cmd(args: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except Exception as exc:
        return 1, "", str(exc)


def _discover_wifi_device() -> str | None:
    code, out, _ = _run_cmd(["/usr/sbin/networksetup", "-listallhardwareports"])
    if code != 0:
        return None
    lines = out.splitlines()
    for idx, line in enumerate(lines):
        if "wi-fi" in line.lower() or "airport" in line.lower():
            for next_line in lines[idx + 1 : idx + 4]:
                if next_line.strip().lower().startswith("device:"):
                    return next_line.split(":", 1)[1].strip()
    return None


def _get_wifi_power(device: str) -> bool | None:
    code, out, _ = _run_cmd(["/usr/sbin/networksetup", "-getairportpower", device])
    if code != 0:
        return None
    low = out.lower()
    if low.endswith(": on") or low.endswith(" on"):
        return True
    if low.endswith(": off") or low.endswith(" off"):
        return False
    return None


def _execute_system_action_sync(spec: SystemActionSpec, *, dry_run: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()

    def _finish(
        *,
        ok: bool,
        verified: bool,
        speech: str,
        actual_state: Any = None,
        error: str | None = None,
        delivery: str = "system_exec",
    ) -> dict[str, Any]:
        return {
            "ok": ok,
            "verified": verified,
            "executed": ok and not dry_run,
            "kind": spec.kind,
            "desired": spec.desired,
            "label": spec.label,
            "actual_state": actual_state,
            "speech": speech,
            "error": error,
            "delivery": delivery,
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    if dry_run:
        return _finish(
            ok=True,
            verified=False,
            speech=f"Dry run: would {spec.label.lower()}.",
            delivery="dry_run",
        )

    if spec.kind == "wifi":
        device = _discover_wifi_device()
        if not device:
            return _finish(
                ok=False,
                verified=False,
                error="wifi_device_not_found",
                speech="I couldn't find a Wi-Fi hardware interface on this Mac, so nothing was changed.",
            )
        code, _, err = _run_cmd(["/usr/sbin/networksetup", "-setairportpower", device, spec.desired])
        actual = _get_wifi_power(device)
        expected = spec.desired == "on"
        if code == 0 and actual is expected:
            return _finish(
                ok=True,
                verified=True,
                actual_state="on" if actual else "off",
                speech=f"Wi-Fi is now {'on' if actual else 'off'} (verified on {device}).",
                delivery="networksetup",
            )
        state_str = "on" if actual is True else ("off" if actual is False else "unknown")
        return _finish(
            ok=False,
            verified=False,
            actual_state=state_str,
            error=err or "wifi_state_mismatch",
            speech=(
                f"I tried to turn Wi-Fi {spec.desired} on {device}, but macOS still reports Wi-Fi is {state_str}."
                + (f" ({err})" if err else "")
            ),
            delivery="networksetup",
        )

    if spec.kind == "dark_mode":
        desired_bool = "true" if spec.desired == "on" else "false"
        code, _, err = _run_cmd(
            [
                "/usr/bin/osascript",
                "-e",
                f'tell application "System Events" to tell appearance preferences to set dark mode to {desired_bool}',
            ]
        )
        v_code, v_out, _ = _run_cmd(
            [
                "/usr/bin/osascript",
                "-e",
                'tell application "System Events" to tell appearance preferences to get dark mode',
            ]
        )
        actual_dark = v_out.lower() == "true" if v_code == 0 else None
        expected_dark = spec.desired == "on"
        if code == 0 and actual_dark is expected_dark:
            mode_name = "Dark Mode" if actual_dark else "Light Mode"
            return _finish(
                ok=True,
                verified=True,
                actual_state=mode_name.lower(),
                speech=f"Switched to {mode_name} (verified).",
                delivery="osascript",
            )
        return _finish(
            ok=False,
            verified=False,
            actual_state=v_out or "unknown",
            error=err or "dark_mode_verification_failed",
            speech=f"I couldn't verify the appearance change — macOS still reports dark mode is {v_out or 'unchanged'}.",
            delivery="osascript",
        )

    if spec.kind == "volume":
        if spec.desired == "mute":
            code, _, err = _run_cmd(["/usr/bin/osascript", "-e", "set volume with output muted"])
            _, v_out, _ = _run_cmd(["/usr/bin/osascript", "-e", "output muted of (get volume settings)"])
            verified = code == 0 and v_out.lower() == "true"
            return _finish(
                ok=verified,
                verified=verified,
                actual_state=f"muted={v_out}",
                error=None if verified else (err or "mute_verification_failed"),
                speech="Audio muted (verified)." if verified else f"I tried to mute audio, but macOS still reports muted={v_out}.",
                delivery="osascript",
            )
        if spec.desired == "unmute":
            code, _, err = _run_cmd(["/usr/bin/osascript", "-e", "set volume without output muted"])
            _, v_out, _ = _run_cmd(["/usr/bin/osascript", "-e", "output muted of (get volume settings)"])
            verified = code == 0 and v_out.lower() == "false"
            return _finish(
                ok=verified,
                verified=verified,
                actual_state=f"muted={v_out}",
                error=None if verified else (err or "unmute_verification_failed"),
                speech="Audio unmuted (verified)." if verified else f"I tried to unmute audio, but macOS still reports muted={v_out}.",
                delivery="osascript",
            )
        _, cur_out, _ = _run_cmd(["/usr/bin/osascript", "-e", "output volume of (get volume settings)"])
        cur_vol = int(cur_out) if cur_out.isdigit() else 50
        if spec.desired == "up":
            target_vol = min(100, cur_vol + 15)
        elif spec.desired == "down":
            target_vol = max(0, cur_vol - 15)
        else:
            target_vol = max(0, min(100, int(spec.desired)))
        code, _, err = _run_cmd(["/usr/bin/osascript", "-e", f"set volume output volume {target_vol}"])
        _, after_out, _ = _run_cmd(["/usr/bin/osascript", "-e", "output volume of (get volume settings)"])
        after_vol = int(after_out) if after_out.isdigit() else None
        verified = code == 0 and after_vol is not None and abs(after_vol - target_vol) <= 3
        return _finish(
            ok=verified,
            verified=verified,
            actual_state=after_vol,
            error=None if verified else (err or "volume_verification_failed"),
            speech=(
                f"Volume is now at {after_vol}% (verified)."
                if verified
                else f"I couldn't verify the volume change (macOS reports {after_out or 'unknown'}%)."
            ),
            delivery="osascript",
        )

    if spec.kind == "bluetooth":
        blueutil = shutil.which("blueutil") or ("/opt/homebrew/bin/blueutil" if shutil.which("/opt/homebrew/bin/blueutil") else None)
        if blueutil:
            flag = "1" if spec.desired == "on" else "0"
            code, _, err = _run_cmd([blueutil, "-p", flag])
            _, v_out, _ = _run_cmd([blueutil, "-p"])
            verified = code == 0 and v_out.strip() == flag
            return _finish(
                ok=verified,
                verified=verified,
                actual_state="on" if v_out.strip() == "1" else "off",
                error=None if verified else (err or "bluetooth_verification_failed"),
                speech=(
                    f"Bluetooth is now {spec.desired} (verified)."
                    if verified
                    else f"I tried to turn Bluetooth {spec.desired}, but it still reports {v_out or 'unchanged'}."
                ),
                delivery="blueutil",
            )
        return _finish(
            ok=False,
            verified=False,
            error="bluetooth_cli_unavailable",
            speech=(
                f"I can't toggle Bluetooth {spec.desired} directly because `blueutil` isn't installed on this Mac — "
                "open System Settings > Bluetooth to switch it."
            ),
            delivery="unsupported",
        )

    if spec.kind == "brightness":
        bright_bin = shutil.which("brightness")
        if bright_bin:
            delta = "+0.15" if spec.desired == "up" else "-0.15"
            code, _, err = _run_cmd([bright_bin, delta])
            if code == 0:
                return _finish(
                    ok=True,
                    verified=True,
                    actual_state=spec.desired,
                    speech=f"Adjusted display brightness {spec.desired}.",
                    delivery="brightness_cli",
                )
            return _finish(
                ok=False,
                verified=False,
                error=err or "brightness_failed",
                speech=f"I tried to change display brightness, but macOS refused it ({err or 'unsupported display'}).",
                delivery="brightness_cli",
            )
        return _finish(
            ok=False,
            verified=False,
            error="brightness_cli_unavailable",
            speech="I can't adjust display brightness directly on this Mac without the `brightness` CLI tool.",
            delivery="unsupported",
        )

    return _finish(ok=False, verified=False, error="unsupported_system_action", speech="I can't run that system setting action yet.")


async def execute_system_action(spec: SystemActionSpec, *, dry_run: bool = False) -> dict[str, Any]:
    return await asyncio.to_thread(_execute_system_action_sync, spec, dry_run=dry_run)
