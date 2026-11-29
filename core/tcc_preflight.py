"""TCC preflight of the CURRENT process (no prompt is ever shown).

Bip.app (app mode) runs `python -m core.tcc_preflight` as its own child right before it spawns core.daemon, so
both share the same TCC responsible process (Bip.app) and this line in daemon.log is the daemon's real grant
state: Accessibility (AXIsProcessTrusted), event posting (CGPreflightPostEventAccess) and screen capture
(CGPreflightScreenCaptureAccess). A daemon started from SSH would report all three false (its responsible
process is sshd-keygen-wrapper), which is how the G36 regression is caught at every launch.

G37: it also reports the microphone and camera authorization of the same responsible process
(`+[AVCaptureDevice authorizationStatusForMediaType:]`, a pure status read that never shows a prompt), as
"authorized" / "not_determined" / "denied" / "restricted". Under the hardened runtime a missing
com.apple.security.device.audio-input entitlement makes tccd deny the mic silently; deploy_mbp.sh --stage refuses
anything but "authorized".

G21: a granted preflight is not a capture (29.11 08:08, 5079caf: CGPreflightScreenCaptureAccess said true for a
whole BipNative life while every capture was "declined"). So when the preflight says granted, it also takes one
real capture in this same TCC context: `screencapture -x` of a 1x1 pixel region into a private temp file that is
deleted at once (no pixels kept, never a prompt: it only runs after the grant is confirmed). Result:
"screencapture_ok" true / false, null when skipped. BIP_TCC_CAPTURE_PROBE=0 skips it (tests).

G42: with BIP_TCC_WARMUP=1 (set only by `deploy_mbp.sh --warmup`, run while Andrii is at the Mac) it also spawns
`core.tcc_warmup` detached, still a descendant of Bip.app, at most once per BipNative life.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable

_FRAMEWORKS = {
    "ApplicationServices": "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices",
    "CoreGraphics": "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics",
}
_OBJC = "/usr/lib/libobjc.A.dylib"
_AVFOUNDATION = "/System/Library/Frameworks/AVFoundation.framework/AVFoundation"
_AV_STATUS = {0: "not_determined", 1: "restricted", 2: "denied", 3: "authorized"}
_MEDIA = (("mic_status", "AVMediaTypeAudio"), ("camera_status", "AVMediaTypeVideo"))
_CHECKS = (
    ("ax_trusted", "ApplicationServices", "AXIsProcessTrusted"),
    ("post_event_trusted", "CoreGraphics", "CGPreflightPostEventAccess"),
    ("screen_capture_trusted", "CoreGraphics", "CGPreflightScreenCaptureAccess"),
)


def preflight() -> dict[str, bool | None]:
    """Return each grant as True/False, or None when the API is unavailable (non-macOS, test hosts)."""
    libs: dict[str, ctypes.CDLL | None] = {}
    out: dict[str, bool | None] = {}
    for key, lib_name, symbol in _CHECKS:
        if lib_name not in libs:
            try:
                libs[lib_name] = ctypes.cdll.LoadLibrary(_FRAMEWORKS[lib_name])
            except OSError:
                libs[lib_name] = None
        lib = libs[lib_name]
        fn = getattr(lib, symbol, None) if lib is not None else None
        if fn is None:
            out[key] = None
            continue
        fn.restype = ctypes.c_bool
        fn.argtypes = []
        out[key] = bool(fn())
    return out


def media_status() -> dict[str, str | None]:
    """Mic / camera authorization of this process's TCC responsible app; None when AVFoundation is unavailable."""
    out: dict[str, str | None] = {key: None for key, _ in _MEDIA}
    try:
        objc = ctypes.cdll.LoadLibrary(_OBJC)
        avf = ctypes.cdll.LoadLibrary(_AVFOUNDATION)
    except OSError:
        return out
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    cls = objc.objc_getClass(b"AVCaptureDevice")
    sel = objc.sel_registerName(b"authorizationStatusForMediaType:")
    if not cls or not sel:
        return out
    send = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
    for key, symbol in _MEDIA:
        try:
            media_type = ctypes.c_void_p.in_dll(avf, symbol).value
        except ValueError:
            continue
        if media_type:
            code = int(send(cls, sel, media_type))
            out[key] = _AV_STATUS.get(code, f"unknown_{code}")
    return out


Runner = Callable[[list[str]], int]


def _run_quiet(argv: list[str]) -> int:
    return subprocess.run(argv, capture_output=True, timeout=8, check=False).returncode


def screencapture_probe(trusted: bool | None, runner: Runner = _run_quiet) -> bool | None:
    """One real 1x1-pixel capture in this process's TCC context; None when the preflight did not say granted."""
    if trusted is not True:
        return None
    fd, path = tempfile.mkstemp(prefix="bip_tcc_probe_", suffix=".png")
    os.close(fd)
    os.unlink(path)  # screencapture must create it; a leftover empty file would read as success
    try:
        rc = runner(["/usr/sbin/screencapture", "-x", "-R0,0,1,1", "-t", "png", path])
        return rc == 0 and os.path.exists(path) and os.path.getsize(path) > 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        if os.path.exists(path):
            os.unlink(path)


WARMUP_MARKER = "~/Library/Caches/Bip/tcc_warmup.spawned"


def spawn_warmup(popen: Callable[..., object] = subprocess.Popen, marker: str = WARMUP_MARKER) -> str:
    """Start core.tcc_warmup detached unless it already ran for this BipNative (our parent)."""
    from pathlib import Path
    raw_marker = os.path.expanduser(marker)
    if "\x00" in raw_marker or ".." in Path(raw_marker).parts:
        raise ValueError(f"Invalid warmup marker path: {marker}")
    marker_path = Path(raw_marker).resolve()
    allowed_roots = (
        (Path.home() / "Library" / "Caches" / "Bip").resolve(),
        Path(tempfile.gettempdir()).resolve(),
        Path(os.path.realpath(tempfile.gettempdir())),
    )
    if not any(marker_path == r or marker_path.is_relative_to(r) for r in allowed_roots):
        raise ValueError(f"Warmup marker outside allowed cache/temp roots: {marker_path}")
    parent = str(os.getppid())
    try:
        if marker_path.read_bytes().decode("utf-8").strip() == parent:
            return "already_ran"
    except OSError:
        pass
    env = {k: v for k, v in os.environ.items() if k != "BIP_TCC_WARMUP"}
    popen([sys.executable, "-m", "core.tcc_warmup"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, start_new_session=True, cwd=os.getcwd(), env=env)
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_path.write_bytes(parent.encode("utf-8"))
    return "spawned"


def format_line(result: dict[str, bool | str | None]) -> str:
    return "[tcc] " + json.dumps({"pid": os.getpid(), "ppid": os.getppid(), **result}, sort_keys=True)


def main() -> int:
    res: dict[str, bool | str | None] = {**preflight(), **media_status()}
    if os.environ.get("BIP_TCC_CAPTURE_PROBE", "1") != "0":
        res["screencapture_ok"] = screencapture_probe(res.get("screen_capture_trusted"))  # type: ignore[arg-type]
    if os.environ.get("BIP_TCC_WARMUP") == "1":
        res["warmup"] = spawn_warmup()
    print(format_line(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
