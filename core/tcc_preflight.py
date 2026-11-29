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
"""

from __future__ import annotations

import ctypes
import json
import os
import sys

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


def format_line(result: dict[str, bool | str | None]) -> str:
    return "[tcc] " + json.dumps({"pid": os.getpid(), "ppid": os.getppid(), **result}, sort_keys=True)


def main() -> int:
    print(format_line({**preflight(), **media_status()}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
