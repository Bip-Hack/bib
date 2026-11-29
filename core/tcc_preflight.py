"""TCC preflight of the CURRENT process (no prompt is ever shown).

Bip.app (app mode) runs `python -m core.tcc_preflight` as its own child right before it spawns core.daemon, so
both share the same TCC responsible process (Bip.app) and this line in daemon.log is the daemon's real grant
state: Accessibility (AXIsProcessTrusted), event posting (CGPreflightPostEventAccess) and screen capture
(CGPreflightScreenCaptureAccess). A daemon started from SSH would report all three false (its responsible
process is sshd-keygen-wrapper), which is how the G36 regression is caught at every launch.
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


def format_line(result: dict[str, bool | None]) -> str:
    return "[tcc] " + json.dumps({"pid": os.getpid(), "ppid": os.getppid(), **result}, sort_keys=True)


def main() -> int:
    print(format_line(preflight()), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
