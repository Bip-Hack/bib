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

// MARK: - TCC & Runtime Health Checker

public enum TCCHealthChecker {
    public static func isMacOS26Available() -> Bool {
        if #available(macOS 26.0, *) {
            return true
        }
        return false
    }

    public static func currentHealth(
        powerGuard: PowerGuard,
        networkMonitor: NetworkMonitor
    ) -> HealthStatus {
        let axTrusted = AXIsProcessTrusted()
        let micStatus = formatAVStatus(AVCaptureDevice.authorizationStatus(for: .audio))
        let remStatus = formatEKStatus(EKEventStore.authorizationStatus(for: .reminder))
        let calStatus = formatEKStatus(EKEventStore.authorizationStatus(for: .event))
        let screenTrusted = CGPreflightScreenCaptureAccess()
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
