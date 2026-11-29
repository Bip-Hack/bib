import ApplicationServices
import AVFoundation
import CoreGraphics
import EventKit
import Foundation
import Network

// MARK: - Power Guard (Blocks App Nap)

/// Holds a latency-critical macOS activity assertion so App Nap never throttles Bip.
public final class PowerGuard: @unchecked Sendable {
    private let lock = NSLock()
    private var token: NSObjectProtocol?

    public init() {}

    public var isActive: Bool {
        lock.lock()
        defer { lock.unlock() }
        return token != nil
    }

    public func begin() {
        lock.lock()
        defer { lock.unlock() }
        guard token == nil else { return }
        token = ProcessInfo.processInfo.beginActivity(
            options: [.userInitiated, .latencyCritical, .idleSystemSleepDisabled],
            reason: "Bip native low-latency voice agent"
        )
    }

    public func end() {
        lock.lock()
        let active = token
        token = nil
        lock.unlock()
        if let active {
            ProcessInfo.processInfo.endActivity(active)
        }
    }

    deinit {
        end()
    }
}

// MARK: - Network Monitor (`NWPathMonitor`, <50 ms offline transitions)

public final class NetworkMonitor: @unchecked Sendable {
    private let lock = NSLock()
    private let monitor = NWPathMonitor()
    private let queue = DispatchQueue(label: "dev.plovhack.bip.network", qos: .userInteractive)
    private var started = false
    private var current: NetworkStateDTO
    private var onChange: (@Sendable (NetworkStateDTO) -> Void)?

    public init() {
        self.current = NetworkStateDTO(
            offline: false,
            interfaceType: "unknown",
            isExpensive: false,
            isConstrained: false,
            updatedAtIso: Self.isoNow()
        )
    }

    public func start(onChange: (@Sendable (NetworkStateDTO) -> Void)? = nil) {
        lock.lock()
        if let onChange {
            self.onChange = onChange
        }
        guard !started else {
            lock.unlock()
            return
        }
        started = true
        lock.unlock()

        monitor.pathUpdateHandler = { [weak self] path in
            guard let self else { return }
            let nextState = NetworkStateDTO(
                offline: path.status != .satisfied,
                interfaceType: Self.interfaceName(for: path),
                isExpensive: path.isExpensive,
                isConstrained: path.isConstrained,
                updatedAtIso: Self.isoNow()
            )
            self.lock.lock()
            let previous = self.current
            self.current = nextState
            let callback = self.onChange
            self.lock.unlock()

            if previous.offline != nextState.offline || previous.interfaceType != nextState.interfaceType {
                callback?(nextState)
            }
        }
        monitor.start(queue: queue)
    }

    public func stop() {
        lock.lock()
        let wasStarted = started
        started = false
        lock.unlock()
        if wasStarted {
            monitor.cancel()
        }
    }

    public func state() -> NetworkStateDTO {
        lock.lock()
        defer { lock.unlock() }
        return current
    }

    private static func interfaceName(for path: NWPath) -> String {
        if path.usesInterfaceType(.wifi) { return "wifi" }
        if path.usesInterfaceType(.wiredEthernet) { return "ethernet" }
        if path.usesInterfaceType(.cellular) { return "cellular" }
        if path.usesInterfaceType(.loopback) { return "loopback" }
        return path.status == .satisfied ? "other" : "none"
    }

    private static func isoNow() -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.string(from: Date())
    }
}

// MARK: - Screen Recording Live Access Probe (Pure + Zero-Prompt)

/// Lightweight window metadata snapshot used to verify real Screen Recording TCC access.
public struct ScreenCaptureProbeWindow: Equatable, Sendable {
    public let ownerPID: pid_t
    public let ownerName: String
    public let layer: Int
    public let name: String?

    public init(ownerPID: pid_t, ownerName: String = "", layer: Int, name: String?) {
        self.ownerPID = ownerPID
        self.ownerName = ownerName
        self.layer = layer
        self.name = name
    }
}

public enum ScreenCaptureAccessProbe {
    /// System UI owners that may still report titles even when Screen Recording TCC is denied.
    private static let ignoredSystemOwners: Set<String> = [
        "Window Server",
        "WindowServer",
        "Dock",
        "loginwindow",
        "SystemUIServer",
        "Control Center",
        "ControlCenter",
        "Notification Center",
        "NotificationCenter",
    ]

    /// Evaluates whether Screen Recording TCC is genuinely granted without triggering any user prompt.
    ///
    /// On macOS 15/26, `CGPreflightScreenCaptureAccess()` can return stale `true` even when
    /// ScreenCaptureKit denies capture (`"The user declined TCCs for application, window, display capture"`).
    /// macOS redacts `kCGWindowName` (returns `nil`) on other apps' normal layer-0 windows whenever
    /// Screen Recording TCC is actually denied.
    public static func evaluate(
        preflightGranted: Bool,
        currentPID: pid_t,
        windows: [ScreenCaptureProbeWindow],
        recentCaptureTCCDenied: Bool = false
    ) -> Bool {
        guard preflightGranted else { return false }
        if recentCaptureTCCDenied { return false }

        let otherAppNormalWindows = windows.filter { win in
            win.ownerPID != currentPID
                && win.layer == 0
                && !ignoredSystemOwners.contains(win.ownerName)
        }

        // If no third-party normal windows exist on screen (e.g. empty desktop), avoid false negatives.
        guard !otherAppNormalWindows.isEmpty else {
            return true
        }

        return otherAppNormalWindows.contains { win in
            guard let name = win.name else { return false }
            return !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
    }

    /// Returns `true` when an error thrown by ScreenCaptureKit indicates denied Screen Recording TCC.
    public static func isTCCDenialError(_ error: Error) -> Bool {
        let nsErr = error as NSError
        // SCStreamErrorDomain code -3801 == SCStreamError.userDeclined
        if nsErr.domain == "com.apple.ScreenCaptureKit.SCStreamErrorDomain" && nsErr.code == -3801 {
            return true
        }
        let desc = error.localizedDescription.lowercased()
        return desc.contains("declined tcc")
            || desc.contains("user declined")
            || desc.contains("screen_recording_permission_missing")
            || (desc.contains("tcc") && desc.contains("denied"))
    }
}

private final class ScreenCaptureProbeState: @unchecked Sendable {
    private let lock = NSLock()
    private var deniedAt: CFAbsoluteTime?
    private let denialTTLSec: TimeInterval = 30.0

    func recordDenied(now: CFAbsoluteTime = CFAbsoluteTimeGetCurrent()) {
        lock.lock()
        deniedAt = now
        lock.unlock()
    }

    func recordGranted() {
        lock.lock()
        deniedAt = nil
        lock.unlock()
    }

    func isRecentlyDenied(now: CFAbsoluteTime = CFAbsoluteTimeGetCurrent()) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let ts = deniedAt else { return false }
        if now - ts > denialTTLSec {
            deniedAt = nil
            return false
        }
        return true
    }
}

// MARK: - TCC & Runtime Health Checker

public enum TCCHealthChecker {
    private static let screenCaptureProbeState = ScreenCaptureProbeState()

    public static func isMacOS26Available() -> Bool {
        if #available(macOS 26.0, *) {
            return true
        }
        return false
    }

    /// Records a live ScreenCaptureKit TCC denial so health reports `screen_recording_trusted: false`
    /// even when `CGPreflightScreenCaptureAccess()` returns stale `true`.
    public static func recordScreenCaptureDenied() {
        screenCaptureProbeState.recordDenied()
    }

    /// Clears any cached ScreenCaptureKit denial after a successful capture.
    public static func recordScreenCaptureGranted() {
        screenCaptureProbeState.recordGranted()
    }

    /// Resets cached ScreenCaptureKit denial state (for unit tests).
    public static func resetScreenCaptureProbeStateForTesting() {
        screenCaptureProbeState.recordGranted()
    }

    /// Reads visible non-desktop windows via `CGWindowListCopyWindowInfo` (zero prompt, <2 ms).
    public static func liveProbeWindows() -> [ScreenCaptureProbeWindow] {
        guard let rawList = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements],
            kCGNullWindowID
        ) as? [[String: Any]] else {
            return []
        }

        var result: [ScreenCaptureProbeWindow] = []
        result.reserveCapacity(rawList.count)
        for entry in rawList {
            let pid = (entry[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? 0
            let ownerName = (entry[kCGWindowOwnerName as String] as? String) ?? ""
            let layer = (entry[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0
            let name = entry[kCGWindowName as String] as? String
            result.append(ScreenCaptureProbeWindow(
                ownerPID: pid,
                ownerName: ownerName,
                layer: layer,
                name: name
            ))
        }
        return result
    }

    /// Verifies actual Screen Recording capability without triggering any macOS permission prompt.
    public static func verifyScreenRecordingTrusted() -> Bool {
        let preflight = CGPreflightScreenCaptureAccess()
        guard preflight else { return false }
        let recentlyDenied = screenCaptureProbeState.isRecentlyDenied()
        if recentlyDenied { return false }
        let windows = liveProbeWindows()
        return ScreenCaptureAccessProbe.evaluate(
            preflightGranted: preflight,
            currentPID: ProcessInfo.processInfo.processIdentifier,
            windows: windows,
            recentCaptureTCCDenied: recentlyDenied
        )
    }

    public static func currentHealth(
        powerGuard: PowerGuard,
        networkMonitor: NetworkMonitor
    ) -> HealthStatus {
        let axTrusted = AXIsProcessTrusted()
        let micStatus = formatAVStatus(AVCaptureDevice.authorizationStatus(for: .audio))
        let remStatus = formatEKStatus(EKEventStore.authorizationStatus(for: .reminder))
        let calStatus = formatEKStatus(EKEventStore.authorizationStatus(for: .event))
        let screenTrusted = verifyScreenRecordingTrusted()
        let net = networkMonitor.state()

        let osVer = ProcessInfo.processInfo.operatingSystemVersion
        let versionStr = "\(osVer.majorVersion).\(osVer.minorVersion).\(osVer.patchVersion)"

        return HealthStatus(
            ok: true,
            macosVersion: versionStr,
            macos26Available: isMacOS26Available(),
            accessibilityTrusted: axTrusted,
            microphoneStatus: micStatus,
            remindersStatus: remStatus,
            calendarStatus: calStatus,
            screenRecordingTrusted: screenTrusted,
            appNapBlocked: powerGuard.isActive,
            offline: net.offline,
            interfaceType: net.interfaceType,
            pid: ProcessInfo.processInfo.processIdentifier
        )
    }

    private static func formatAVStatus(_ status: AVAuthorizationStatus) -> String {
        switch status {
        case .authorized: return "authorized"
        case .denied: return "denied"
        case .restricted: return "restricted"
        case .notDetermined: return "not_determined"
        @unknown default: return "unknown"
        }
    }

    private static func formatEKStatus(_ status: EKAuthorizationStatus) -> String {
        switch status {
        case .fullAccess: return "full_access"
        case .writeOnly: return "write_only"
        case .denied: return "denied"
        case .restricted: return "restricted"
        case .notDetermined: return "not_determined"
        @unknown default: return "unknown"
        }
    }
}
