import AppKit
import ApplicationServices
import Foundation

/// Bring an app to the front and prove it: the keyboard focus (AX system-wide focused app) must reach its pid.
///
/// 29.11 live (macOS 26): `NSRunningApplication.activate` called from BipNative (a background process) is only a
/// request under cooperative activation and was ignored while the T3 remote Chrome held focus; the keyboard
/// tools then posted text and Return through the HID tap into whatever had focus ("Pressed enter." while the
/// user's Chrome did nothing; "open Chrome" did nothing). An accessibility-trusted process may set the app
/// element's `AXFrontmost`, which the window server honours. Both are tried, then focus is polled.
public struct FrontActivation {
    public var focusedPid: () -> pid_t?
    public var requestActivate: (pid_t) -> Void
    public var setAXFrontmost: (pid_t) -> Bool
    public var sleepMs: (Int) -> Void
    public var polls: Int
    public var pollMs: Int

    public init(
        focusedPid: @escaping () -> pid_t?,
        requestActivate: @escaping (pid_t) -> Void,
        setAXFrontmost: @escaping (pid_t) -> Bool,
        sleepMs: @escaping (Int) -> Void,
        polls: Int = 25,
        pollMs: Int = 20
    ) {
        self.focusedPid = focusedPid
        self.requestActivate = requestActivate
        self.setAXFrontmost = setAXFrontmost
        self.sleepMs = sleepMs
        self.polls = polls
        self.pollMs = pollMs
    }

    /// The live implementation (NSRunningApplication + AX).
    public static var live: FrontActivation { FrontActivation(
        focusedPid: { AXReader.systemWideFocusedAppPid() ?? NSWorkspace.shared.frontmostApplication?.processIdentifier },
        requestActivate: { pid in
            guard let app = NSRunningApplication(processIdentifier: pid) else { return }
            if app.isHidden { app.unhide() }
            app.activate(options: [.activateAllWindows])
        },
        setAXFrontmost: { pid in
            let el = AXUIElementCreateApplication(pid)
            AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)
            return AXUIElementSetAttributeValue(el, kAXFrontmostAttribute as CFString, kCFBooleanTrue) == .success
        },
        sleepMs: { ms in if ms > 0 { usleep(UInt32(ms * 1000)) } }
    ) }

    /// True when `pid` holds keyboard focus on return. No-op (true) when it already does.
    @discardableResult
    public func bringToFront(_ pid: pid_t) -> Bool {
        if focusedPid() == pid { return true }
        requestActivate(pid)
        _ = setAXFrontmost(pid)
        for i in 0..<max(1, polls) {
            if focusedPid() == pid { return true }
            // Half way through, ask again: an activation request can be dropped while another app animates.
            if i == polls / 2 { _ = setAXFrontmost(pid) }
            sleepMs(pollMs)
        }
        return focusedPid() == pid
    }
}

/// What a keyboard tool (type_text, type_raw, press_keys) does when the T3 remote Chrome holds focus.
public enum RemoteChromeKeyGuard {
    public enum Decision: Equatable {
        /// Post the keys: focus is not in a remote (--user-data-dir) Chrome, or there is no user app to move to.
        case proceed
        /// The user's app (pid) was brought forward and now holds focus: post the keys.
        case movedTo(pid_t)
        /// The user's app would not come forward: refuse, never type into the T3 window.
        case refuse(pid_t)
    }

    public static func decide(
        focusedIsRemoteChrome: Bool,
        userAppPid: pid_t?,
        focusedPid: pid_t?,
        activation: FrontActivation
    ) -> Decision {
        guard focusedIsRemoteChrome, let target = userAppPid, target != focusedPid else { return .proceed }
        return activation.bringToFront(target) ? .movedTo(target) : .refuse(target)
    }
}
